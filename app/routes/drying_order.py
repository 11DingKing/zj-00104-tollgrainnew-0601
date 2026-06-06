from flask import Blueprint, request, jsonify
from datetime import datetime
from app import db
from app.models import (
    DryingOrder, PricingTier, Customer, CustomerAgreement,
    OrderFee, FeeTemplate, CustomerAccount, AccountTransaction
)
from app.routes.account import (
    _get_or_create_account, _get_account_for_update, _create_transaction,
    _atomic_deduct_deposit, _atomic_add_outstanding, _atomic_reduce_outstanding,
    _atomic_add_deposit
)
from app.billing.order_pricing import (
    resolve_pricing_tier,
    match_customer_agreement,
    calculate_unit_price,
    process_fee_items,
    calculate_weight_loss,
    build_order_pricing_result,
    FeeItemInput,
)

drying_order_bp = Blueprint('drying_order', __name__)


def _generate_order_no():
    today = datetime.utcnow().strftime('%Y%m%d')
    last = DryingOrder.query.filter(
        DryingOrder.order_no.like(f'DH{today}%')
    ).order_by(DryingOrder.id.desc()).first()
    seq = 1
    if last:
        seq = int(last.order_no[-4:]) + 1
    return f'DH{today}{seq:04d}'


def _fees_data_to_inputs(fees_data):
    inputs = []
    for fd in fees_data:
        inputs.append(FeeItemInput(
            fee_template_id=fd.get('fee_template_id'),
            fee_code=fd.get('fee_code'),
            fee_name=fd.get('fee_name'),
            charge_type=fd.get('charge_type'),
            unit_price=fd.get('unit_price'),
            quantity=fd.get('quantity'),
            remark=fd.get('remark'),
        ))
    return inputs


def _persist_fee_items(order, fee_items):
    for fi in fee_items:
        fee = OrderFee(
            order_id=order.id,
            fee_template_id=fi.fee_template_id,
            fee_code=fi.fee_code,
            fee_name=fi.fee_name,
            charge_type=fi.charge_type,
            unit_price=fi.unit_price,
            quantity=fi.quantity,
            subtotal=fi.subtotal,
            remark=fi.remark,
        )
        db.session.add(fee)


@drying_order_bp.route('/', methods=['GET'])
def list_orders():
    query = DryingOrder.query
    customer_id = request.args.get('customer_id', type=int)
    status = request.args.get('status')
    is_charged = request.args.get('is_charged')
    if customer_id:
        query = query.filter_by(customer_id=customer_id)
    if status:
        query = query.filter_by(status=status)
    if is_charged is not None:
        query = query.filter_by(is_charged=is_charged == '1')
    orders = query.order_by(DryingOrder.id.desc()).all()
    include_fees = request.args.get('include_fees', '0') == '1'
    return jsonify([o.to_dict(include_fees=include_fees) for o in orders])


@drying_order_bp.route('/<int:order_id>', methods=['GET'])
def get_order(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    include_fees = request.args.get('include_fees', '0') == '1'
    return jsonify(order.to_dict(include_fees=include_fees))


@drying_order_bp.route('/preview-price', methods=['GET'])
def preview_price():
    customer_id = request.args.get('customer_id', type=int)
    moisture = request.args.get('moisture', type=float)
    net_weight = request.args.get('net_weight', type=float)
    force_tier = request.args.get('force_tier', '0') == '1'

    if moisture is None:
        return jsonify({'error': '缺少 moisture 参数'}), 400
    if customer_id:
        Customer.query.get_or_404(customer_id)

    pricing_result = build_order_pricing_result(
        customer_id=customer_id,
        in_moisture=moisture,
        net_weight=net_weight or 0,
        force_tier=force_tier,
    )
    if not pricing_result.pricing_tier:
        return jsonify({'error': f'含水量 {moisture}% 无匹配收费档位'}), 404

    return jsonify({
        'pricing_tier': pricing_result.pricing_tier.to_dict(),
        'agreement': pricing_result.agreement.to_dict() if pricing_result.agreement else None,
        'standard_price_per_jin': pricing_result.standard_price_per_jin,
        'price_per_jin': pricing_result.price_per_jin,
        'discount_per_jin': pricing_result.discount_per_jin,
        'discount_amount': pricing_result.discount_amount,
        'drying_fee': pricing_result.drying_fee if net_weight else None,
    })


@drying_order_bp.route('/', methods=['POST'])
def create_order():
    data = request.get_json()
    customer_id = data['customer_id']
    Customer.query.get_or_404(customer_id)

    wet_gross_weight = data['wet_gross_weight']
    impurity_deduction = data.get('impurity_deduction', 0.0)
    net_weight = data.get('net_weight')
    if net_weight is None:
        net_weight = wet_gross_weight - impurity_deduction

    in_moisture = data['in_moisture']
    force_tier = data.get('force_tier', False)
    fees_data = data.get('fees', [])

    fee_inputs = _fees_data_to_inputs(fees_data)
    pricing_result = build_order_pricing_result(
        customer_id=customer_id,
        in_moisture=in_moisture,
        net_weight=net_weight,
        force_tier=force_tier,
        fees_data=fee_inputs,
    )

    if not pricing_result.pricing_tier:
        return jsonify({'error': f'含水量 {in_moisture}% 无匹配收费档位'}), 400

    tier = pricing_result.pricing_tier
    agreement = pricing_result.agreement

    order = DryingOrder(
        order_no=_generate_order_no(),
        customer_id=customer_id,
        wet_gross_weight=wet_gross_weight,
        impurity_deduction=impurity_deduction,
        net_weight=net_weight,
        in_moisture=in_moisture,
        pricing_tier_id=tier.id,
        agreement_id=agreement.id if agreement else None,
        standard_price_per_jin=pricing_result.standard_price_per_jin,
        price_per_jin=pricing_result.price_per_jin,
        drying_fee=pricing_result.drying_fee,
        misc_fee=pricing_result.misc_fee,
        total_fee=pricing_result.total_fee,
        discount_amount=pricing_result.discount_amount,
        deposit_deducted=0.0,
        outstanding_amount=0.0,
        status=DryingOrder.STATUS_DRYING,
        remark=data.get('remark'),
    )
    db.session.add(order)
    db.session.flush()

    if pricing_result.fee_items:
        _persist_fee_items(order, pricing_result.fee_items)

    db.session.commit()
    return jsonify(order.to_dict(include_fees=True)), 201


@drying_order_bp.route('/<int:order_id>/fees', methods=['GET'])
def list_order_fees(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    return jsonify([f.to_dict() for f in order.fees])


@drying_order_bp.route('/<int:order_id>/fees', methods=['POST'])
def add_order_fee(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    if order.is_charged:
        return jsonify({'error': '已出账的订单不能再添加费用'}), 400

    data = request.get_json()
    fees_data = [data] if isinstance(data, dict) else data
    fee_inputs = _fees_data_to_inputs(fees_data)

    fee_items, misc_fee = process_fee_items(fee_inputs, order.net_weight)

    order.misc_fee = round(order.misc_fee + misc_fee, 2)
    order.total_fee = round(order.drying_fee + order.misc_fee, 2)
    if order.is_charged:
        order.outstanding_amount = round(order.total_fee - order.deposit_deducted, 2)

    _persist_fee_items(order, fee_items)

    db.session.commit()
    return jsonify(order.to_dict(include_fees=True))


@drying_order_bp.route('/<int:order_id>/fees/<int:fee_id>', methods=['DELETE'])
def remove_order_fee(order_id, fee_id):
    order = DryingOrder.query.get_or_404(order_id)
    if order.is_charged:
        return jsonify({'error': '已出账的订单不能删除费用'}), 400

    fee = OrderFee.query.get_or_404(fee_id)
    if fee.order_id != order_id:
        return jsonify({'error': '费用不属于该订单'}), 400

    order.misc_fee = round(order.misc_fee - fee.subtotal, 2)
    order.total_fee = round(order.drying_fee + order.misc_fee, 2)
    if order.is_charged:
        order.outstanding_amount = round(order.total_fee - order.deposit_deducted, 2)

    db.session.delete(fee)
    db.session.commit()
    return jsonify({'message': '已删除', 'order': order.to_dict(include_fees=True)})


@drying_order_bp.route('/<int:order_id>/weigh-out', methods=['PUT'])
def weigh_out(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    if order.status != DryingOrder.STATUS_DRYING:
        return jsonify({'error': '只有烘干中的单子才能出仓过磅'}), 400

    data = request.get_json()
    out_weight = data['out_weight']
    out_moisture = data['out_moisture']

    if out_weight <= 0:
        return jsonify({'error': '出仓重量必须大于0'}), 400
    if out_moisture < 0 or out_moisture > 100:
        return jsonify({'error': '出仓含水率必须在0-100之间'}), 400

    loss_result = calculate_weight_loss(
        net_weight=order.net_weight,
        in_moisture=order.in_moisture,
        out_weight=out_weight,
        out_moisture=out_moisture,
    )

    order.out_weight = loss_result.out_weight
    order.out_moisture = loss_result.out_moisture
    order.moisture_drop = loss_result.moisture_drop
    order.weight_loss = loss_result.weight_loss
    order.out_time = datetime.utcnow()
    order.status = DryingOrder.STATUS_COMPLETED

    if loss_result.warnings:
        existing_remark = order.remark or ''
        warning_text = '\n'.join([f'[过磅异常] {datetime.utcnow().strftime("%Y-%m-%d %H:%M")} {w}' for w in loss_result.warnings])
        order.remark = f'{existing_remark}\n{warning_text}'.strip() if existing_remark else warning_text

    db.session.commit()

    response = {
        **order.to_dict(include_fees=True),
        'warnings': loss_result.warnings
    }
    return jsonify(response)


@drying_order_bp.route('/<int:order_id>/charge', methods=['POST'])
def charge_order(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    if order.status == DryingOrder.STATUS_DRYING:
        return jsonify({'error': '烘干中的订单不能出账'}), 400
    if order.is_charged:
        return jsonify({'error': '该订单已出账'}), 400

    try:
        account = _get_account_for_update(order.customer_id)
        total_fee = order.total_fee

        _atomic_add_outstanding(
            account,
            total_fee,
            AccountTransaction.TYPE_CHARGE,
            related_order_id=order.id,
            remark=f'烘干单 {order.order_no} 出账'
        )

        deposit_deducted = _atomic_deduct_deposit(
            account,
            total_fee,
            related_order_id=order.id,
            remark=f'烘干单 {order.order_no} 预存抵扣'
        )

        outstanding = round(total_fee - deposit_deducted, 2)

        order.deposit_deducted = deposit_deducted
        order.outstanding_amount = outstanding
        order.is_charged = True
        order.status = DryingOrder.STATUS_CHARGED

        db.session.commit()
        return jsonify({
            'message': '出账成功',
            'order': order.to_dict(include_fees=True),
            'account': account.to_dict(),
        })
    except Exception as e:
        db.session.rollback()
        if '并发冲突' in str(e):
            return jsonify({
                'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                'retryable': True
            }), 409
        raise


@drying_order_bp.route('/<int:order_id>', methods=['PUT'])
def update_order(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    data = request.get_json()
    if 'remark' in data:
        order.remark = data['remark']
    if 'status' in data:
        if data['status'] == DryingOrder.STATUS_SETTLED:
            order.status = DryingOrder.STATUS_SETTLED
    db.session.commit()
    return jsonify(order.to_dict(include_fees=True))


@drying_order_bp.route('/<int:order_id>/cancel', methods=['POST'])
def cancel_order(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    if order.status in [DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]:
        return jsonify({'error': '该订单已作废或已退单'}), 400
    if order.status == DryingOrder.STATUS_SETTLED:
        return jsonify({'error': '已结清的订单不能作废'}), 400

    data = request.get_json() or {}
    reason = data.get('reason', '')

    if order.is_charged:
        try:
            account = _get_account_for_update(order.customer_id)
            reverse_amount = order.total_fee - order.deposit_deducted
            if reverse_amount > 0:
                _atomic_reduce_outstanding(
                    account,
                    reverse_amount,
                    AccountTransaction.TYPE_ADJUST,
                    related_order_id=order.id,
                    remark=f'烘干单 {order.order_no} 作废，冲销出账{("：" + reason) if reason else ""}'
                )
            if order.deposit_deducted > 0:
                _atomic_add_deposit(
                    account,
                    order.deposit_deducted,
                    related_order_id=order.id,
                    remark=f'烘干单 {order.order_no} 作废，退回预存抵扣'
                )
            else:
                _create_transaction(
                    account,
                    AccountTransaction.TYPE_ADJUST,
                    -order.total_fee,
                    related_order_id=order.id,
                    remark=f'烘干单 {order.order_no} 作废，冲销出账{("：" + reason) if reason else ""}'
                )
        except Exception as e:
            db.session.rollback()
            if '并发冲突' in str(e):
                return jsonify({
                    'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                    'retryable': True
                }), 409
            raise

    order.status = DryingOrder.STATUS_CANCELLED
    order.remark = (order.remark or '') + f'\n[作废] {datetime.utcnow().strftime("%Y-%m-%d %H:%M")} {reason}'
    db.session.commit()
    return jsonify({'message': '作废成功', 'order': order.to_dict(include_fees=True)})


@drying_order_bp.route('/<int:order_id>/refund', methods=['POST'])
def refund_order(order_id):
    order = DryingOrder.query.get_or_404(order_id)
    if order.status in [DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]:
        return jsonify({'error': '该订单已作废或已退单'}), 400
    if order.status not in [DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED]:
        return jsonify({'error': '只有已出账或已结清的订单才能退单'}), 400

    data = request.get_json() or {}
    reason = data.get('reason', '')
    refund_amount = data.get('refund_amount', order.total_fee)
    if refund_amount <= 0 or refund_amount > order.total_fee:
        return jsonify({'error': '退单金额必须大于0且不超过订单总金额'}), 400

    try:
        account = _get_account_for_update(order.customer_id)
        _atomic_add_deposit(
            account,
            refund_amount,
            related_order_id=order.id,
            remark=f'烘干单 {order.order_no} 退单退款{("：" + reason) if reason else ""}'
        )

        order.status = DryingOrder.STATUS_REFUNDED
        order.remark = (order.remark or '') + f'\n[退单] {datetime.utcnow().strftime("%Y-%m-%d %H:%M")} 退款{refund_amount}元 {reason}'
        db.session.commit()
        return jsonify({'message': '退单成功', 'order': order.to_dict(include_fees=True), 'refund_amount': refund_amount})
    except Exception as e:
        db.session.rollback()
        if '并发冲突' in str(e):
            return jsonify({
                'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                'retryable': True
            }), 409
        raise
