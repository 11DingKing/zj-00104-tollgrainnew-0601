from flask import Blueprint, request, jsonify
from app import db
from app.models import Customer

customer_bp = Blueprint('customer', __name__)


@customer_bp.route('/', methods=['GET'])
def list_customers():
    only_active = request.args.get('active', '0') == '1'
    query = Customer.query
    if only_active:
        query = query.filter_by(is_active=True)
    customers = query.order_by(Customer.id).all()
    return jsonify([c.to_dict() for c in customers])


@customer_bp.route('/<int:customer_id>', methods=['GET'])
def get_customer(customer_id):
    c = Customer.query.get_or_404(customer_id)
    return jsonify(c.to_dict())


@customer_bp.route('/', methods=['POST'])
def create_customer():
    data = request.get_json()
    c = Customer(
        name=data['name'],
        phone=data.get('phone'),
        address=data.get('address'),
        contact_person=data.get('contact_person'),
    )
    db.session.add(c)
    db.session.commit()
    return jsonify(c.to_dict()), 201


@customer_bp.route('/<int:customer_id>', methods=['PUT'])
def update_customer(customer_id):
    c = Customer.query.get_or_404(customer_id)
    data = request.get_json()
    if 'name' in data:
        c.name = data['name']
    if 'phone' in data:
        c.phone = data['phone']
    if 'address' in data:
        c.address = data['address']
    if 'contact_person' in data:
        c.contact_person = data['contact_person']
    if 'is_active' in data:
        c.is_active = data['is_active']
    db.session.commit()
    return jsonify(c.to_dict())


@customer_bp.route('/<int:customer_id>', methods=['DELETE'])
def delete_customer(customer_id):
    c = Customer.query.get_or_404(customer_id)
    c.is_active = False
    db.session.commit()
    return jsonify({'message': '已停用'})
