from flask import Blueprint, request, jsonify
from app import db
from app.models import FeeTemplate

fee_template_bp = Blueprint('fee_template', __name__)


@fee_template_bp.route('/', methods=['GET'])
def list_templates():
    only_active = request.args.get('active', '0') == '1'
    query = FeeTemplate.query
    if only_active:
        query = query.filter_by(is_active=True)
    templates = query.order_by(FeeTemplate.id).all()
    return jsonify([t.to_dict() for t in templates])


@fee_template_bp.route('/<int:template_id>', methods=['GET'])
def get_template(template_id):
    template = FeeTemplate.query.get_or_404(template_id)
    return jsonify(template.to_dict())


@fee_template_bp.route('/code/<code>', methods=['GET'])
def get_template_by_code(code):
    template = FeeTemplate.query.filter_by(code=code).first_or_404()
    return jsonify(template.to_dict())


@fee_template_bp.route('/', methods=['POST'])
def create_template():
    data = request.get_json()
    code = data['code']
    if FeeTemplate.query.filter_by(code=code).first():
        return jsonify({'error': f'费用编码 {code} 已存在'}), 400

    charge_type = data.get('charge_type', FeeTemplate.CHARGE_TYPE_FLAT)
    if charge_type not in [FeeTemplate.CHARGE_TYPE_PER_UNIT, FeeTemplate.CHARGE_TYPE_FLAT]:
        return jsonify({'error': '计费类型必须是 per_unit 或 flat'}), 400

    template = FeeTemplate(
        code=code,
        name=data['name'],
        description=data.get('description'),
        charge_type=charge_type,
        default_amount=data['default_amount'],
        unit=data.get('unit'),
        is_active=data.get('is_active', True),
    )
    db.session.add(template)
    db.session.commit()
    return jsonify(template.to_dict()), 201


@fee_template_bp.route('/<int:template_id>', methods=['PUT'])
def update_template(template_id):
    template = FeeTemplate.query.get_or_404(template_id)
    data = request.get_json()

    if 'code' in data:
        existing = FeeTemplate.query.filter_by(code=data['code']).first()
        if existing and existing.id != template_id:
            return jsonify({'error': f'费用编码 {data["code"]} 已存在'}), 400
        template.code = data['code']
    if 'name' in data:
        template.name = data['name']
    if 'description' in data:
        template.description = data['description']
    if 'charge_type' in data:
        if data['charge_type'] not in [FeeTemplate.CHARGE_TYPE_PER_UNIT, FeeTemplate.CHARGE_TYPE_FLAT]:
            return jsonify({'error': '计费类型必须是 per_unit 或 flat'}), 400
        template.charge_type = data['charge_type']
    if 'default_amount' in data:
        template.default_amount = data['default_amount']
    if 'unit' in data:
        template.unit = data['unit']
    if 'is_active' in data:
        template.is_active = data['is_active']

    db.session.commit()
    return jsonify(template.to_dict())


@fee_template_bp.route('/<int:template_id>', methods=['DELETE'])
def delete_template(template_id):
    template = FeeTemplate.query.get_or_404(template_id)
    template.is_active = False
    db.session.commit()
    return jsonify({'message': '已停用'})
