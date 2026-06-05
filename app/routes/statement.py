from flask import Blueprint, request, jsonify
from sqlalchemy import func, extract
from app import db
from app.models import (
    DryingOrder, Customer, MonthlyStatement, StatementOrder,
    CustomerAccount, AccountTransaction
)
from app.routes.account import (
    _get_or_create_account, _get_account_for_update, _create_transaction,
    _atomic_deduct_deposit, _atomic_add_outstanding, _atomic_reduce_outstanding,
    _atomic_add_deposit
)

statement_bp = Blueprint('statement', __name__)


def _get_previous_statement(customer_id, year, month):
    prev_year = year
    prev_month = month - 1
    if prev_month == 0:
        prev_month = 12
        prev_year = year - 1
    return MonthlyStatement.query.filter_by(
        customer_id=customer_id, year=prev_year, month=prev_month
    ).first()


def _get_uncarried_outstanding(prev_stmt):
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


@statement_bp.route('/', methods=['GET'])
def list_statements():
    query = MonthlyStatement.query
    customer_id = request.args.get('customer_id', type=int)
    year = request.args.get('year', type=int)
    month = request.args.get('month', type=int)
    status = request.args.get('status')
    if customer_id:
        query = query.filter_by(customer_id=customer_id)
    if year:
        query = query.filter_by(year=year)
    if month:
        query = query.filter_by(month=month)
    if status:
        query = query.filter_by(status=status)
    stmts = query.order_by(MonthlyStatement.year.desc(), MonthlyStatement.month.desc()).all()
    include_breakdown = request.args.get('include_breakdown', '0') == '1'
    return jsonify([s.to_dict(include_breakdown=include_breakdown) for s in stmts])


@statement_bp.route('/<int:statement_id>', methods=['GET'])
def get_statement(statement_id):
    stmt = MonthlyStatement.query.get_or_404(statement_id)
    include_breakdown = request.args.get('include_breakdown', '0') == '1'
    include_orders = request.args.get('include_orders', '0') == '1'
    data = stmt.to_dict(include_breakdown=include_breakdown)
    if include_orders:
        data['orders'] = [o.to_dict(include_fees=True) for o in stmt.orders]
    return jsonify(data)


@statement_bp.route('/generate', methods=['POST'])
def generate_statement():
    data = request.get_json()
    customer_id = data['customer_id']
    year = data['year']
    month = data['month']
    auto_charge = data.get('auto_charge', True)

    Customer.query.get_or_404(customer_id)

    existing = MonthlyStatement.query.filter_by(
        customer_id=customer_id, year=year, month=month
    ).first()
    if existing:
        StatementOrder.query.filter_by(statement_id=existing.id).delete()
        db.session.delete(existing)
        db.session.flush()

    orders = DryingOrder.query.filter(
        DryingOrder.customer_id == customer_id,
        extract('year', DryingOrder.in_time) == year,
        extract('month', DryingOrder.in_time) == month,
        DryingOrder.status.not_in([DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]),
        DryingOrder.status.in_([DryingOrder.STATUS_COMPLETED, DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED]),
    ).all()

    uncharged_orders = [o for o in orders if not o.is_charged]
    if auto_charge and uncharged_orders:
        try:
            account = _get_account_for_update(customer_id)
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
        except Exception as e:
            db.session.rollback()
            if '并发冲突' in str(e):
                return jsonify({
                    'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                    'retryable': True
                }), 409
            raise

    total_net_weight = sum(o.net_weight for o in orders)
    drying_fee = sum(o.drying_fee for o in orders)
    misc_fee_total = sum(o.misc_fee for o in orders)
    discount_amount = sum(o.discount_amount for o in orders)
    current_month_total = round(drying_fee + misc_fee_total, 2)
    total_fee_orders = sum(o.total_fee for o in orders)

    prev_stmt = _get_previous_statement(customer_id, year, month)
    previous_outstanding = _get_uncarried_outstanding(prev_stmt)

    total_fee = round(previous_outstanding + total_fee_orders, 2)

    stmt = MonthlyStatement(
        customer_id=customer_id,
        year=year,
        month=month,
        previous_outstanding=previous_outstanding,
        total_net_weight=round(total_net_weight, 2),
        drying_fee=round(drying_fee, 2),
        misc_fee_total=round(misc_fee_total, 2),
        discount_amount=round(discount_amount, 2),
        current_month_total=current_month_total,
        total_fee=total_fee,
        deposit_deducted=0.0,
        paid_amount=0.0,
        outstanding=total_fee,
        status='open',
    )
    db.session.add(stmt)
    db.session.flush()

    for order in orders:
        so = StatementOrder(statement_id=stmt.id, order_id=order.id)
        db.session.add(so)

    account = _get_or_create_account(customer_id)
    account.last_statement_id = stmt.id

    db.session.commit()
    return jsonify(stmt.to_dict(include_breakdown=True)), 201


@statement_bp.route('/<int:statement_id>/pay', methods=['PUT'])
def record_payment(statement_id):
    stmt = MonthlyStatement.query.get_or_404(statement_id)
    data = request.get_json()
    amount = data.get('amount', 0)
    use_deposit_first = data.get('use_deposit_first', True)
    remark = data.get('remark')

    if amount <= 0:
        return jsonify({'error': '付款金额必须大于0'}), 400

    try:
        account = _get_account_for_update(stmt.customer_id)
        remaining_payment = amount
        deposit_used = 0.0
        cash_payment = 0.0

        if use_deposit_first and account.pre_deposit > 0:
            deposit_used = _atomic_deduct_deposit(
                account,
                remaining_payment,
                related_statement_id=stmt.id,
                remark=remark or f'{stmt.year}年{stmt.month}月对账单预存抵扣'
            )
            remaining_payment = round(remaining_payment - deposit_used, 2)

        if remaining_payment > 0:
            cash_payment = remaining_payment
            _atomic_reduce_outstanding(
                account,
                cash_payment,
                AccountTransaction.TYPE_PAYMENT,
                related_statement_id=stmt.id,
                remark=remark or f'{stmt.year}年{stmt.month}月对账单收款'
            )

        stmt.deposit_deducted = round(stmt.deposit_deducted + deposit_used, 2)
        stmt.paid_amount = round(stmt.paid_amount + cash_payment, 2)
        stmt.outstanding = round(stmt.outstanding - amount, 2)

        if stmt.outstanding <= 0:
            stmt.outstanding = 0
            stmt.status = 'closed'
            for order in stmt.orders:
                order.status = DryingOrder.STATUS_SETTLED

        db.session.commit()
        return jsonify({
            'statement': stmt.to_dict(include_breakdown=True),
            'account': account.to_dict(),
            'payment_details': {
                'total_amount': amount,
                'deposit_used': deposit_used,
                'cash_payment': cash_payment,
            }
        })
    except Exception as e:
        db.session.rollback()
        if '并发冲突' in str(e):
            return jsonify({
                'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                'retryable': True
            }), 409
        raise


@statement_bp.route('/<int:statement_id>/carry-over', methods=['POST'])
def carry_over_outstanding(statement_id):
    stmt = MonthlyStatement.query.get_or_404(statement_id)
    if stmt.status == 'closed':
        existing_carry = AccountTransaction.query.filter_by(
            related_statement_id=stmt.id,
            transaction_type=AccountTransaction.TYPE_CARRY_OVER
        ).first()
        if existing_carry:
            return jsonify({'error': '该对账单已结转，无需重复操作'}), 400
        if stmt.outstanding <= 0:
            return jsonify({'error': '该对账单已结清，无欠款可结转'}), 400
    if stmt.outstanding <= 0:
        return jsonify({'error': '无欠款可结转'}), 400

    carry_over_tx = AccountTransaction.query.filter_by(
        related_statement_id=stmt.id,
        transaction_type=AccountTransaction.TYPE_CARRY_OVER
    ).first()
    if carry_over_tx:
        return jsonify({'error': '该对账单已结转，无需重复操作'}), 400

    next_year = stmt.year
    next_month = stmt.month + 1
    if next_month > 12:
        next_month = 1
        next_year = stmt.year + 1

    carry_amount = stmt.outstanding

    try:
        account = _get_account_for_update(stmt.customer_id)

        _atomic_add_outstanding(
            account,
            carry_amount,
            AccountTransaction.TYPE_CARRY_OVER,
            related_statement_id=stmt.id,
            remark=f'{stmt.year}年{stmt.month}月对账单欠款结转至{next_year}年{next_month}月'
        )

        stmt.outstanding = 0
        stmt.status = 'closed'
        db.session.commit()
        return jsonify({
            'message': '结转成功',
            'carry_over_amount': carry_amount,
            'next_period': f'{next_year}年{next_month}月',
            'statement': stmt.to_dict(),
        })
    except Exception as e:
        db.session.rollback()
        if '并发冲突' in str(e):
            return jsonify({
                'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                'retryable': True
            }), 409
        raise
