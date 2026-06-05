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


def _resolve_tier(moisture):
    tier = PricingTier.query.filter(
        PricingTier.is_active == True,
        PricingTier.moisture_min <= moisture,
        PricingTier.moisture_max >= moisture,
    ).order_by(PricingTier.moisture_min.desc()).first()
    return tier


def _match_agreement(customer_id, net_weight):
    today = datetime.utcnow().date()
    query = CustomerAgreement.query.filter(
        CustomerAgreement.customer_id == customer_id,
        CustomerAgreement.is_active == True,
        CustomerAgreement.effective_date <= today,
        (CustomerAgreement.expiry_date == None) | (CustomerAgreement.expiry_date >= today)
    )
    agreements = query.order_by(CustomerAgreement.created_at.desc()).all()

    for ag in agreements:
        if net_weight is not None:
            if ag.min_quantity and net_weight < ag.min_quantity:
                continue
            if ag.max_quantity and net_weight > ag.max_quantity:
                continue
        if ag.agreement_type == CustomerAgreement.TYPE_DISCOUNT:
            if not ag.discount_rate or ag.discount_rate <= 0 or ag.discount_rate > 1:
                continue
        elif ag.agreement_type == CustomerAgreement.TYPE_FLAT:
            if not ag.flat_price_per_jin or ag.flat_price_per_jin <= 0:
                continue
        else:
            continue
        return ag
    return None


def _calculate_price(customer_id, net_weight, moisture, force_tier=False):
    tier = _resolve_tier(moisture)
    if not tier:
        return None, None, None, 0.0, 0.0

    standard_price = tier.price_per_jin
    agreement = None
    price_per_jin = standard_price

    if not force_tier:
        agreement = _match_agreement(customer_id, net_weight)
        if agreement:
            if agreement.agreement_type == CustomerAgreement.TYPE_DISCOUNT:
                price_per_jin = round(standard_price * agreement.discount_rate, 4)
            elif agreement.agreement_type == CustomerAgreement.TYPE_FLAT:
                price_per_jin = agreement.flat_price_per_jin

    discount_per_jin = round(standard_price - price_per_jin, 4)
    weight = net_weight if net_weight and net_weight > 0 else 0.0
    discount_amount = round(discount_per_jin * weight, 2)
    return tier, agreement, price_per_jin, discount_amount, discount_per_jin


def _process_fees(order, fees_data, net_weight):
    misc_fee = 0.0
    for fee_data in fees_data:
        template = None
        if 'fee_template_id' in fee_data and fee_data['fee_template_id']:
            template = FeeTemplate.query.get(fee_data['fee_template_id'])

        fee_code = fee_data.get('fee_code')
        fee_name = fee_data.get('fee_name')
        charge_type = fee_data.get('charge_type')
        unit_price = fee_data.get('unit_price')
        quantity = fee_data.get('quantity')

        if template:
            fee_code = fee_code or template.code
            fee_name = fee_name or template.name
            charge_type = charge_type or template.charge_type
            unit_price = unit_price if unit_price is not None else template.default_amount

        if charge_type == FeeTemplate.CHARGE_TYPE_PER_UNIT:
            quantity = quantity if quantity is not None else net_weight
        else:
            quantity = quantity if quantity is not None else 1.0

        if not fee_code or not fee_name or unit_price is None:
            continue

        subtotal = round(unit_price * quantity, 2)
        misc_fee = round(misc_fee + subtotal, 2)

        fee = OrderFee(
            order_id=order.id,
            fee_template_id=template.id if template else None,
            fee_code=fee_code,
            fee_name=fee_name,
            charge_type=charge_type or FeeTemplate.CHARGE_TYPE_FLAT,
            unit_price=unit_price,
            quantity=quantity,
            subtotal=subtotal,
            remark=fee_data.get('remark'),
        )
        db.session.add(fee)

    return misc_fee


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

    tier, agreement, price_per_jin, discount_amount, discount_per_jin = _calculate_price(
        customer_id, net_weight or 0, moisture, force_tier
    )
    if not tier:
        return jsonify({'error': f'含水量 {moisture}% 无匹配收费档位'}), 404

    drying_fee = round(price_per_jin * (net_weight or 0), 2) if net_weight else None

    return jsonify({
        'pricing_tier': tier.to_dict(),
        'agreement': agreement.to_dict() if agreement else None,
        'standard_price_per_jin': tier.price_per_jin,
        'price_per_jin': price_per_jin,
        'discount_per_jin': discount_per_jin,
        'discount_amount': discount_amount,
        'drying_fee': drying_fee,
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

    tier, agreement, price_per_jin, discount_amount, discount_per_jin = _calculate_price(
        customer_id, net_weight, in_moisture, force_tier
    )
    if not tier:
        return jsonify({'error': f'含水量 {in_moisture}% 无匹配收费档位'}), 400

    standard_price_per_jin = tier.price_per_jin
    drying_fee = round(price_per_jin * net_weight, 2)

    order = DryingOrder(
        order_no=_generate_order_no(),
        customer_id=customer_id,
        wet_gross_weight=wet_gross_weight,
        impurity_deduction=impurity_deduction,
        net_weight=net_weight,
        in_moisture=in_moisture,
        pricing_tier_id=tier.id,
        agreement_id=agreement.id if agreement else None,
        standard_price_per_jin=standard_price_per_jin,
        price_per_jin=price_per_jin,
        drying_fee=drying_fee,
        misc_fee=0.0,
        total_fee=drying_fee,
        discount_amount=discount_amount,
        deposit_deducted=0.0,
        outstanding_amount=0.0,
        status=DryingOrder.STATUS_DRYING,
        remark=data.get('remark'),
    )
    db.session.add(order)
    db.session.flush()

    fees_data = data.get('fees', [])
    if fees_data:
        misc_fee = _process_fees(order, fees_data, net_weight)
        order.misc_fee = misc_fee
        order.total_fee = round(drying_fee + misc_fee, 2)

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
    misc_fee = _process_fees(order, fees_data, order.net_weight)

    order.misc_fee = round(order.misc_fee + misc_fee, 2)
    order.total_fee = round(order.drying_fee + order.misc_fee, 2)
    if order.is_charged:
        order.outstanding_amount = round(order.total_fee - order.deposit_deducted, 2)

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

    moisture_drop = round(order.in_moisture - out_moisture, 2)

    warnings = []
    if out_weight > order.net_weight:
        weight_loss = 0.0
        warnings.append(
            f'异常：出仓重量({out_weight}斤)大于进仓净重({order.net_weight}斤)，'
            f'可能是含水返潮或数据录入错误，损耗已按0计，请核实磅单数据'
        )
    else:
        weight_loss = round(order.net_weight - out_weight, 2)

    if moisture_drop < 0:
        warnings.append(
            f'异常：出仓含水率({out_moisture}%)高于进仓含水率({order.in_moisture}%)，'
            f'降水幅度为负，请核实数据'
        )

    order.out_weight = out_weight
    order.out_moisture = out_moisture
    order.moisture_drop = moisture_drop
    order.weight_loss = weight_loss
    order.out_time = datetime.utcnow()
    order.status = DryingOrder.STATUS_COMPLETED

    if warnings:
        existing_remark = order.remark or ''
        warning_text = '\n'.join([f'[过磅异常] {datetime.utcnow().strftime("%Y-%m-%d %H:%M")} {w}' for w in warnings])
        order.remark = f'{existing_remark}\n{warning_text}'.strip() if existing_remark else warning_text

    db.session.commit()

    response = {
        **order.to_dict(include_fees=True),
        'warnings': warnings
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
