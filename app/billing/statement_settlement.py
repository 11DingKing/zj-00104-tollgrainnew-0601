from dataclasses import dataclass
from typing import List, Optional, Tuple

from sqlalchemy import extract

from app import db
from app.models import (
    DryingOrder,
    MonthlyStatement,
    CustomerAccount,
    AccountTransaction,
)
from app.routes.account import (
    _get_account_for_update,
    _atomic_add_outstanding,
    _atomic_deduct_deposit,
    _atomic_reduce_outstanding,
)


ELIGIBLE_ORDER_STATUSES_FOR_STATEMENT = [
    DryingOrder.STATUS_COMPLETED,
    DryingOrder.STATUS_CHARGED,
    DryingOrder.STATUS_SETTLED,
]

EXCLUDED_ORDER_STATUSES_FOR_STATEMENT = [
    DryingOrder.STATUS_CANCELLED,
    DryingOrder.STATUS_REFUNDED,
]


@dataclass
class StatementPaymentInput:
    amount: float
    use_deposit_first: bool = True
    remark: Optional[str] = None


@dataclass
class StatementPaymentResult:
    deposit_used: float
    cash_payment: float
    total_amount: float


def is_order_eligible_for_statement(order: DryingOrder) -> bool:
    """
    判断订单是否应计入对账单
    规则与原 statement.generate_statement 中的查询条件完全一致：
    - 状态不在 [cancelled, refunded]
    - 且状态在 [completed, charged, settled]
    """
    if order.status in EXCLUDED_ORDER_STATUSES_FOR_STATEMENT:
        return False
    if order.status not in ELIGIBLE_ORDER_STATUSES_FOR_STATEMENT:
        return False
    return True


def query_orders_for_statement(customer_id: int, year: int, month: int):
    """
    查询指定客户在指定年月内应计入对账单的所有订单
    计入范围规则：按进仓时间 in_time 所在年月过滤，状态符合 is_order_eligible_for_statement
    """
    return DryingOrder.query.filter(
        DryingOrder.customer_id == customer_id,
        extract('year', DryingOrder.in_time) == year,
        extract('month', DryingOrder.in_time) == month,
        DryingOrder.status.notin_(EXCLUDED_ORDER_STATUSES_FOR_STATEMENT),
        DryingOrder.status.in_(ELIGIBLE_ORDER_STATUSES_FOR_STATEMENT),
    ).all()


def _get_previous_month(year: int, month: int) -> Tuple[int, int]:
    prev_year = year
    prev_month = month - 1
    if prev_month == 0:
        prev_month = 12
        prev_year = year - 1
    return prev_year, prev_month


def _get_next_month(year: int, month: int) -> Tuple[int, int]:
    next_year = year
    next_month = month + 1
    if next_month > 12:
        next_month = 1
        next_year = year + 1
    return next_year, next_month


def _get_previous_statement(customer_id: int, year: int, month: int) -> Optional[MonthlyStatement]:
    prev_year, prev_month = _get_previous_month(year, month)
    return MonthlyStatement.query.filter_by(
        customer_id=customer_id, year=prev_year, month=prev_month
    ).first()


def get_previous_statement_outstanding(customer_id: int, year: int, month: int) -> float:
    """
    获取上月滚入本月的欠款金额
    规则与原 statement._get_uncarried_outstanding 完全一致：
    - 无上月对账单 → 0
    - 上月已结清 (closed 且 outstanding <= 0) → 0
    - 上月已 closed 且已做过结转 (存在 TYPE_CARRY_OVER 交易) → 0
    - 否则取上月 outstanding（若 > 0，否则 0）
    """
    prev_stmt = _get_previous_statement(customer_id, year, month)
    if not prev_stmt:
        return 0.0
    if prev_stmt.status == 'closed' and prev_stmt.outstanding <= 0:
        return 0.0
    if prev_stmt.status == 'closed':
        carry_over_tx = AccountTransaction.query.filter_by(
            related_statement_id=prev_stmt.id,
            transaction_type=AccountTransaction.TYPE_CARRY_OVER
        ).first()
        if carry_over_tx:
            return 0.0
    return prev_stmt.outstanding if prev_stmt.outstanding > 0 else 0.0


def auto_charge_orders(account: CustomerAccount, orders: List[DryingOrder]) -> None:
    """
    月结自动出账：对还未出账的订单依次执行出账 + 预存抵扣
    规则与原 statement.generate_statement 中 auto_charge 分支完全一致。
    注意：调用方需负责外层异常捕获和回滚。
    """
    uncharged_orders = [o for o in orders if not o.is_charged]
    for order in uncharged_orders:
        total_fee = order.total_fee

        _atomic_add_outstanding(
            account,
            total_fee,
            AccountTransaction.TYPE_CHARGE,
            related_order_id=order.id,
            remark=f'烘干单 {order.order_no} 出账（月结自动）'
        )

        deposit_deducted = _atomic_deduct_deposit(
            account,
            total_fee,
            related_order_id=order.id,
            remark=f'烘干单 {order.order_no} 预存抵扣（月结自动）'
        )

        outstanding = round(total_fee - deposit_deducted, 2)

        order.deposit_deducted = deposit_deducted
        order.outstanding_amount = outstanding
        order.is_charged = True
        order.status = DryingOrder.STATUS_CHARGED


def apply_statement_payment(
    account: CustomerAccount,
    stmt: MonthlyStatement,
    payment: StatementPaymentInput,
) -> StatementPaymentResult:
    """
    对账单付款：按规则冲抵预存和欠款
    规则与原 statement.record_payment 完全一致：
    - use_deposit_first=True 且预存 > 0：先用预存抵扣，剩余用现金
    - 预存抵扣走 _atomic_deduct_deposit
    - 现金部分走 _atomic_reduce_outstanding (TYPE_PAYMENT)
    - 更新 stmt.deposit_deducted / paid_amount / outstanding
    - outstanding <= 0 则对账单 closed，关联订单全部 settled
    注意：调用方需负责外层异常捕获和回滚。
    """
    remaining_payment = payment.amount
    deposit_used = 0.0
    cash_payment = 0.0

    if payment.use_deposit_first and account.pre_deposit > 0:
        deposit_used = _atomic_deduct_deposit(
            account,
            remaining_payment,
            related_statement_id=stmt.id,
            remark=payment.remark or f'{stmt.year}年{stmt.month}月对账单预存抵扣'
        )
        remaining_payment = round(remaining_payment - deposit_used, 2)

    if remaining_payment > 0:
        cash_payment = remaining_payment
        _atomic_reduce_outstanding(
            account,
            cash_payment,
            AccountTransaction.TYPE_PAYMENT,
            related_statement_id=stmt.id,
            remark=payment.remark or f'{stmt.year}年{stmt.month}月对账单收款'
        )

    stmt.deposit_deducted = round(stmt.deposit_deducted + deposit_used, 2)
    stmt.paid_amount = round(stmt.paid_amount + cash_payment, 2)
    stmt.outstanding = round(stmt.outstanding - payment.amount, 2)

    if stmt.outstanding <= 0:
        stmt.outstanding = 0
        stmt.status = 'closed'
        for order in stmt.orders:
            order.status = DryingOrder.STATUS_SETTLED

    return StatementPaymentResult(
        deposit_used=deposit_used,
        cash_payment=cash_payment,
        total_amount=payment.amount,
    )


def carry_over_statement_outstanding(
    account: CustomerAccount,
    stmt: MonthlyStatement,
) -> Tuple[float, Tuple[int, int]]:
    """
    将对账单欠款结转至下月
    规则与原 statement.carry_over_outstanding 完全一致：
    - 已 closed 且有 TYPE_CARRY_OVER 交易 → 已结转过，抛出错误由调用方处理
    - carry_amount = stmt.outstanding
    - _atomic_add_outstanding (TYPE_CARRY_OVER)
    - stmt.outstanding = 0, stmt.status = closed
    返回: (结转金额, (下一年, 下一月))
    注意：调用方需负责外层异常捕获和回滚。
    """
    next_period = _get_next_month(stmt.year, stmt.month)
    carry_amount = stmt.outstanding

    _atomic_add_outstanding(
        account,
        carry_amount,
        AccountTransaction.TYPE_CARRY_OVER,
        related_statement_id=stmt.id,
        remark=f'{stmt.year}年{stmt.month}月对账单欠款结转至{next_period[0]}年{next_period[1]}月'
    )

    stmt.outstanding = 0
    stmt.status = 'closed'

    return carry_amount, next_period
