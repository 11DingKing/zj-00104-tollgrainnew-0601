from flask import Blueprint, request, jsonify
from datetime import datetime
from app import db
from app.models import CustomerAgreement, Customer, PricingTier

agreement_bp = Blueprint('agreement', __name__)


def _generate_agreement_no():
    today = datetime.utcnow().strftime('%Y%m%d')
    last = CustomerAgreement.query.filter(
        CustomerAgreement.agreement_no.like(f'XY{today}%')
    ).order_by(CustomerAgreement.id.desc()).first()
    seq = 1
    if last:
        seq = int(last.agreement_no[-4:]) + 1
    return f'XY{today}{seq:04d}'


def _parse_date(date_str):
    if date_str is None:
        return None
    if isinstance(date_str, str):
        return datetime.strptime(date_str, '%Y-%m-%d').date()
    return date_str


@agreement_bp.route('/', methods=['GET'])
def list_agreements():
    query = CustomerAgreement.query
    customer_id = request.args.get('customer_id', type=int)
    only_active = request.args.get('active', '0') == '1'
    if customer_id:
        query = query.filter_by(customer_id=customer_id)
    if only_active:
        today = datetime.utcnow().date()
        query = query.filter(
            CustomerAgreement.is_active == True,
            CustomerAgreement.effective_date <= today,
            (CustomerAgreement.expiry_date == None) | (CustomerAgreement.expiry_date >= today)
        )
    agreements = query.order_by(CustomerAgreement.id.desc()).all()
    return jsonify([a.to_dict() for a in agreements])


@agreement_bp.route('/<int:agreement_id>', methods=['GET'])
def get_agreement(agreement_id):
    agreement = CustomerAgreement.query.get_or_404(agreement_id)
    return jsonify(agreement.to_dict())


@agreement_bp.route('/customer/<int:customer_id>/match', methods=['GET'])
def match_agreement(customer_id):
    moisture = request.args.get('moisture', type=float)
    net_weight = request.args.get('net_weight', type=float)
    today = datetime.utcnow().date()

    query = CustomerAgreement.query.filter(
        CustomerAgreement.customer_id == customer_id,
        CustomerAgreement.is_active == True,
        CustomerAgreement.effective_date <= today,
        (CustomerAgreement.expiry_date == None) | (CustomerAgreement.expiry_date >= today)
    )

    agreements = query.order_by(CustomerAgreement.created_at.desc()).all()

    if not agreements:
        return jsonify({'matched': False, 'agreement': None})

    for ag in agreements:
        if net_weight is not None:
            if ag.min_quantity and net_weight < ag.min_quantity:
                continue
            if ag.max_quantity and net_weight > ag.max_quantity:
                continue

        tier = None
        if moisture is not None:
            tier = PricingTier.query.filter(
                PricingTier.is_active == True,
                PricingTier.moisture_min <= moisture,
                PricingTier.moisture_max >= moisture,
            ).order_by(PricingTier.moisture_min.desc()).first()
            if not tier:
                return jsonify({'matched': False, 'agreement': None, 'error': '无匹配含水量档位'}), 400

        result = ag.to_dict()
        if tier:
            result['standard_price'] = tier.price_per_jin
            if ag.agreement_type == CustomerAgreement.TYPE_DISCOUNT and ag.discount_rate and 0 < ag.discount_rate <= 1:
                result['agreed_price'] = round(tier.price_per_jin * ag.discount_rate, 4)
                result['discount_per_jin'] = round(tier.price_per_jin - result['agreed_price'], 4)
            elif ag.agreement_type == CustomerAgreement.TYPE_FLAT and ag.flat_price_per_jin and ag.flat_price_per_jin > 0:
                result['agreed_price'] = ag.flat_price_per_jin
                result['discount_per_jin'] = round(tier.price_per_jin - ag.flat_price_per_jin, 4)

        return jsonify({'matched': True, 'agreement': result})

    return jsonify({'matched': False, 'agreement': None})


@agreement_bp.route('/', methods=['POST'])
def create_agreement():
    data = request.get_json()
    customer_id = data['customer_id']
    Customer.query.get_or_404(customer_id)

    agreement_type = data['agreement_type']
    if agreement_type not in [CustomerAgreement.TYPE_DISCOUNT, CustomerAgreement.TYPE_FLAT]:
        return jsonify({'error': '协议类型必须是 discount 或 flat'}), 400

    if agreement_type == CustomerAgreement.TYPE_DISCOUNT:
        if 'discount_rate' not in data:
            return jsonify({'error': '折扣协议必须提供 discount_rate'}), 400
        if not 0 < data['discount_rate'] <= 1:
            return jsonify({'error': '折扣率必须在 (0, 1] 之间'}), 400

    if agreement_type == CustomerAgreement.TYPE_FLAT:
        if 'flat_price_per_jin' not in data:
            return jsonify({'error': '包仓协议必须提供 flat_price_per_jin'}), 400

    agreement = CustomerAgreement(
        agreement_no=_generate_agreement_no(),
        customer_id=customer_id,
        name=data['name'],
        agreement_type=agreement_type,
        discount_rate=data.get('discount_rate'),
        flat_price_per_jin=data.get('flat_price_per_jin'),
        min_quantity=data.get('min_quantity'),
        max_quantity=data.get('max_quantity'),
        effective_date=_parse_date(data['effective_date']),
        expiry_date=_parse_date(data.get('expiry_date')),
        is_active=data.get('is_active', True),
        remark=data.get('remark'),
    )
    db.session.add(agreement)
    db.session.commit()
    return jsonify(agreement.to_dict()), 201


@agreement_bp.route('/<int:agreement_id>', methods=['PUT'])
def update_agreement(agreement_id):
    agreement = CustomerAgreement.query.get_or_404(agreement_id)
    data = request.get_json()

    if 'name' in data:
        agreement.name = data['name']
    if 'agreement_type' in data:
        if data['agreement_type'] not in [CustomerAgreement.TYPE_DISCOUNT, CustomerAgreement.TYPE_FLAT]:
            return jsonify({'error': '协议类型必须是 discount 或 flat'}), 400
        agreement.agreement_type = data['agreement_type']
    if 'discount_rate' in data:
        if not 0 < data['discount_rate'] <= 1:
            return jsonify({'error': '折扣率必须在 (0, 1] 之间'}), 400
        agreement.discount_rate = data['discount_rate']
    if 'flat_price_per_jin' in data:
        agreement.flat_price_per_jin = data['flat_price_per_jin']
    if 'min_quantity' in data:
        agreement.min_quantity = data['min_quantity']
    if 'max_quantity' in data:
        agreement.max_quantity = data['max_quantity']
    if 'effective_date' in data:
        agreement.effective_date = _parse_date(data['effective_date'])
    if 'expiry_date' in data:
        agreement.expiry_date = _parse_date(data.get('expiry_date'))
    if 'is_active' in data:
        agreement.is_active = data['is_active']
    if 'remark' in data:
        agreement.remark = data['remark']

    db.session.commit()
    return jsonify(agreement.to_dict())


@agreement_bp.route('/<int:agreement_id>', methods=['DELETE'])
def delete_agreement(agreement_id):
    agreement = CustomerAgreement.query.get_or_404(agreement_id)
    agreement.is_active = False
    db.session.commit()
    return jsonify({'message': '已停用'})
