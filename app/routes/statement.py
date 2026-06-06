from flask import Blueprint, request, jsonify
from app import db
from app.models import (
    DryingOrder, Customer, MonthlyStatement, StatementOrder,
    CustomerAccount, AccountTransaction
)
from app.routes.account import (
    _get_or_create_account, _get_account_for_update,
)
from app.billing.statement_settlement import (
    query_orders_for_statement,
    get_previous_statement_outstanding,
    auto_charge_orders,
    apply_statement_payment,
    carry_over_statement_outstanding,
    StatementPaymentInput,
)

statement_bp = Blueprint('statement', __name__)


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

    orders = query_orders_for_statement(customer_id, year, month)

    if auto_charge:
        uncharged_orders = [o for o in orders if not o.is_charged]
        if uncharged_orders:
            try:
                account = _get_account_for_update(customer_id)
                auto_charge_orders(account, orders)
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

    previous_outstanding = get_previous_statement_outstanding(customer_id, year, month)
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
        payment_input = StatementPaymentInput(
            amount=amount,
            use_deposit_first=use_deposit_first,
            remark=remark,
        )
        payment_result = apply_statement_payment(account, stmt, payment_input)

        db.session.commit()
        return jsonify({
            'statement': stmt.to_dict(include_breakdown=True),
            'account': account.to_dict(),
            'payment_details': {
                'total_amount': payment_result.total_amount,
                'deposit_used': payment_result.deposit_used,
                'cash_payment': payment_result.cash_payment,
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

    try:
        account = _get_account_for_update(stmt.customer_id)
        carry_amount, next_period = carry_over_statement_outstanding(account, stmt)

        db.session.commit()
        return jsonify({
            'message': '结转成功',
            'carry_over_amount': carry_amount,
            'next_period': f'{next_period[0]}年{next_period[1]}月',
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
