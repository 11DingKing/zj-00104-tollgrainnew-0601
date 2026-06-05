from flask import Blueprint, request, jsonify
from app import db
from app.models import PricingTier

pricing_bp = Blueprint('pricing', __name__)


@pricing_bp.route('/', methods=['GET'])
def list_tiers():
    only_active = request.args.get('active', '0') == '1'
    query = PricingTier.query
    if only_active:
        query = query.filter_by(is_active=True)
    tiers = query.order_by(PricingTier.moisture_min).all()
    return jsonify([t.to_dict() for t in tiers])


@pricing_bp.route('/<int:tier_id>', methods=['GET'])
def get_tier(tier_id):
    tier = PricingTier.query.get_or_404(tier_id)
    return jsonify(tier.to_dict())


@pricing_bp.route('/', methods=['POST'])
def create_tier():
    data = request.get_json()
    tier = PricingTier(
        name=data['name'],
        moisture_min=data['moisture_min'],
        moisture_max=data['moisture_max'],
        price_per_jin=data['price_per_jin'],
        is_active=data.get('is_active', True),
    )
    db.session.add(tier)
    db.session.commit()
    return jsonify(tier.to_dict()), 201


@pricing_bp.route('/<int:tier_id>', methods=['PUT'])
def update_tier(tier_id):
    tier = PricingTier.query.get_or_404(tier_id)
    data = request.get_json()
    if 'name' in data:
        tier.name = data['name']
    if 'moisture_min' in data:
        tier.moisture_min = data['moisture_min']
    if 'moisture_max' in data:
        tier.moisture_max = data['moisture_max']
    if 'price_per_jin' in data:
        tier.price_per_jin = data['price_per_jin']
    if 'is_active' in data:
        tier.is_active = data['is_active']
    db.session.commit()
    return jsonify(tier.to_dict())


@pricing_bp.route('/<int:tier_id>', methods=['DELETE'])
def delete_tier(tier_id):
    tier = PricingTier.query.get_or_404(tier_id)
    tier.is_active = False
    db.session.commit()
    return jsonify({'message': '已停用'})


@pricing_bp.route('/match', methods=['GET'])
def match_tier():
    moisture = request.args.get('moisture', type=float)
    if moisture is None:
        return jsonify({'error': '缺少 moisture 参数'}), 400
    tier = PricingTier.query.filter(
        PricingTier.is_active == True,
        PricingTier.moisture_min <= moisture,
        PricingTier.moisture_max >= moisture,
    ).order_by(PricingTier.moisture_min.desc()).first()
    if not tier:
        return jsonify({'error': f'含水量 {moisture}% 无匹配档位'}), 404
    return jsonify(tier.to_dict())
