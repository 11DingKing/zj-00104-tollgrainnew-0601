from app import db
from datetime import datetime


class PricingTier(db.Model):
    __tablename__ = 'pricing_tier'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    moisture_min = db.Column(db.Float, nullable=False)
    moisture_max = db.Column(db.Float, nullable=False)
    price_per_jin = db.Column(db.Float, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'moisture_min': self.moisture_min,
            'moisture_max': self.moisture_max,
            'price_per_jin': self.price_per_jin,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class CustomerAgreement(db.Model):
    __tablename__ = 'customer_agreement'

    TYPE_DISCOUNT = 'discount'
    TYPE_FLAT = 'flat'

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False)
    agreement_no = db.Column(db.String(50), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)

    agreement_type = db.Column(db.String(20), nullable=False)
    discount_rate = db.Column(db.Float)
    flat_price_per_jin = db.Column(db.Float)
    min_quantity = db.Column(db.Float)
    max_quantity = db.Column(db.Float)

    effective_date = db.Column(db.Date, nullable=False)
    expiry_date = db.Column(db.Date)
    is_active = db.Column(db.Boolean, default=True, nullable=False)

    remark = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = db.relationship('Customer', backref='agreements')

    def to_dict(self):
        return {
            'id': self.id,
            'customer_id': self.customer_id,
            'customer_name': self.customer.name if self.customer else None,
            'agreement_no': self.agreement_no,
            'name': self.name,
            'agreement_type': self.agreement_type,
            'discount_rate': self.discount_rate,
            'flat_price_per_jin': self.flat_price_per_jin,
            'min_quantity': self.min_quantity,
            'max_quantity': self.max_quantity,
            'effective_date': self.effective_date.isoformat() if self.effective_date else None,
            'expiry_date': self.expiry_date.isoformat() if self.expiry_date else None,
            'is_active': self.is_active,
            'remark': self.remark,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class FeeTemplate(db.Model):
    __tablename__ = 'fee_template'

    CHARGE_TYPE_PER_UNIT = 'per_unit'
    CHARGE_TYPE_FLAT = 'flat'

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(200))
    charge_type = db.Column(db.String(20), nullable=False)
    default_amount = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(20))
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'name': self.name,
            'description': self.description,
            'charge_type': self.charge_type,
            'default_amount': self.default_amount,
            'unit': self.unit,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class OrderFee(db.Model):
    __tablename__ = 'order_fee'

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('drying_order.id'), nullable=False)
    fee_template_id = db.Column(db.Integer, db.ForeignKey('fee_template.id'))
    fee_code = db.Column(db.String(30), nullable=False)
    fee_name = db.Column(db.String(50), nullable=False)
    charge_type = db.Column(db.String(20), nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    quantity = db.Column(db.Float, default=1.0)
    subtotal = db.Column(db.Float, nullable=False)
    remark = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    fee_template = db.relationship('FeeTemplate')
    order = db.relationship('DryingOrder', backref='fees')

    def to_dict(self):
        return {
            'id': self.id,
            'order_id': self.order_id,
            'fee_template_id': self.fee_template_id,
            'fee_code': self.fee_code,
            'fee_name': self.fee_name,
            'charge_type': self.charge_type,
            'unit_price': self.unit_price,
            'quantity': self.quantity,
            'subtotal': self.subtotal,
            'remark': self.remark,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class CustomerAccount(db.Model):
    __tablename__ = 'customer_account'

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), unique=True, nullable=False)
    pre_deposit = db.Column(db.Float, default=0.0, nullable=False)
    total_outstanding = db.Column(db.Float, default=0.0, nullable=False)
    last_statement_id = db.Column(db.Integer, db.ForeignKey('monthly_statement.id'))
    version = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = db.relationship('Customer', backref='account')
    transactions = db.relationship('AccountTransaction', backref='account', lazy='dynamic')

    def to_dict(self):
        return {
            'id': self.id,
            'customer_id': self.customer_id,
            'customer_name': self.customer.name if self.customer else None,
            'pre_deposit': self.pre_deposit,
            'total_outstanding': self.total_outstanding,
            'last_statement_id': self.last_statement_id,
            'net_balance': round(self.pre_deposit - self.total_outstanding, 2),
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class AccountTransaction(db.Model):
    __tablename__ = 'account_transaction'

    TYPE_DEPOSIT = 'deposit'
    TYPE_CHARGE = 'charge'
    TYPE_DEPOSIT_DEDUCT = 'deposit_deduct'
    TYPE_PAYMENT = 'payment'
    TYPE_CARRY_OVER = 'carry_over'
    TYPE_ADJUST = 'adjust'

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, db.ForeignKey('customer_account.id'), nullable=False)
    transaction_type = db.Column(db.String(30), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    balance_after = db.Column(db.Float, nullable=False)
    outstanding_after = db.Column(db.Float, nullable=False)
    related_order_id = db.Column(db.Integer, db.ForeignKey('drying_order.id'))
    related_statement_id = db.Column(db.Integer, db.ForeignKey('monthly_statement.id'))
    remark = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    order = db.relationship('DryingOrder')
    statement = db.relationship('MonthlyStatement')

    def to_dict(self):
        return {
            'id': self.id,
            'account_id': self.account_id,
            'transaction_type': self.transaction_type,
            'amount': self.amount,
            'balance_after': self.balance_after,
            'outstanding_after': self.outstanding_after,
            'related_order_id': self.related_order_id,
            'related_statement_id': self.related_statement_id,
            'remark': self.remark,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class Customer(db.Model):
    __tablename__ = 'customer'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    address = db.Column(db.String(200))
    contact_person = db.Column(db.String(50))
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    orders = db.relationship('DryingOrder', backref='customer', lazy='dynamic')

    def to_dict(self, include_account=False):
        data = {
            'id': self.id,
            'name': self.name,
            'phone': self.phone,
            'address': self.address,
            'contact_person': self.contact_person,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_account and self.account:
            data['account'] = self.account[0].to_dict() if isinstance(self.account, list) else self.account.to_dict()
        return data


class DryingOrder(db.Model):
    __tablename__ = 'drying_order'

    STATUS_DRYING = 'drying'
    STATUS_COMPLETED = 'completed'
    STATUS_CHARGED = 'charged'
    STATUS_SETTLED = 'settled'
    STATUS_CANCELLED = 'cancelled'
    STATUS_REFUNDED = 'refunded'

    id = db.Column(db.Integer, primary_key=True)
    order_no = db.Column(db.String(30), unique=True, nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False)

    wet_gross_weight = db.Column(db.Float, nullable=False)
    impurity_deduction = db.Column(db.Float, default=0.0)
    net_weight = db.Column(db.Float, nullable=False)
    in_moisture = db.Column(db.Float, nullable=False)

    pricing_tier_id = db.Column(db.Integer, db.ForeignKey('pricing_tier.id'))
    agreement_id = db.Column(db.Integer, db.ForeignKey('customer_agreement.id'))

    standard_price_per_jin = db.Column(db.Float, nullable=False)
    price_per_jin = db.Column(db.Float, nullable=False)
    drying_fee = db.Column(db.Float, nullable=False)
    misc_fee = db.Column(db.Float, default=0.0, nullable=False)
    total_fee = db.Column(db.Float, nullable=False)
    discount_amount = db.Column(db.Float, default=0.0, nullable=False)

    deposit_deducted = db.Column(db.Float, default=0.0, nullable=False)
    outstanding_amount = db.Column(db.Float, default=0.0, nullable=False)
    is_charged = db.Column(db.Boolean, default=False, nullable=False)

    out_weight = db.Column(db.Float)
    out_moisture = db.Column(db.Float)
    moisture_drop = db.Column(db.Float)
    weight_loss = db.Column(db.Float)

    status = db.Column(db.String(20), default=STATUS_DRYING, nullable=False)

    in_time = db.Column(db.DateTime, default=datetime.utcnow)
    out_time = db.Column(db.DateTime)

    remark = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    pricing_tier = db.relationship('PricingTier')
    agreement = db.relationship('CustomerAgreement')

    def to_dict(self, include_fees=False):
        data = {
            'id': self.id,
            'order_no': self.order_no,
            'customer_id': self.customer_id,
            'customer_name': self.customer.name if self.customer else None,
            'wet_gross_weight': self.wet_gross_weight,
            'impurity_deduction': self.impurity_deduction,
            'net_weight': self.net_weight,
            'in_moisture': self.in_moisture,
            'pricing_tier_id': self.pricing_tier_id,
            'pricing_tier_name': self.pricing_tier.name if self.pricing_tier else None,
            'agreement_id': self.agreement_id,
            'agreement_name': self.agreement.name if self.agreement else None,
            'standard_price_per_jin': self.standard_price_per_jin,
            'price_per_jin': self.price_per_jin,
            'discount_per_jin': round(self.standard_price_per_jin - self.price_per_jin, 4),
            'drying_fee': self.drying_fee,
            'misc_fee': self.misc_fee,
            'total_fee': self.total_fee,
            'discount_amount': self.discount_amount,
            'deposit_deducted': self.deposit_deducted,
            'outstanding_amount': self.outstanding_amount,
            'is_charged': self.is_charged,
            'out_weight': self.out_weight,
            'out_moisture': self.out_moisture,
            'moisture_drop': self.moisture_drop,
            'weight_loss': self.weight_loss,
            'status': self.status,
            'in_time': self.in_time.isoformat() if self.in_time else None,
            'out_time': self.out_time.isoformat() if self.out_time else None,
            'remark': self.remark,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_fees:
            data['fees'] = [f.to_dict() for f in self.fees]
        return data


class MonthlyStatement(db.Model):
    __tablename__ = 'monthly_statement'

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customer.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)

    previous_outstanding = db.Column(db.Float, default=0.0, nullable=False)
    total_net_weight = db.Column(db.Float, default=0.0, nullable=False)
    drying_fee = db.Column(db.Float, default=0.0, nullable=False)
    misc_fee_total = db.Column(db.Float, default=0.0, nullable=False)
    discount_amount = db.Column(db.Float, default=0.0, nullable=False)
    current_month_total = db.Column(db.Float, default=0.0, nullable=False)
    total_fee = db.Column(db.Float, default=0.0, nullable=False)

    deposit_deducted = db.Column(db.Float, default=0.0, nullable=False)
    paid_amount = db.Column(db.Float, default=0.0, nullable=False)
    outstanding = db.Column(db.Float, default=0.0, nullable=False)

    status = db.Column(db.String(20), default='open')

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = db.relationship('Customer')
    orders = db.relationship('DryingOrder', secondary='statement_order', backref='statements')

    __table_args__ = (db.UniqueConstraint('customer_id', 'year', 'month'),)

    def to_dict(self, include_breakdown=False):
        data = {
            'id': self.id,
            'customer_id': self.customer_id,
            'customer_name': self.customer.name if self.customer else None,
            'year': self.year,
            'month': self.month,
            'previous_outstanding': self.previous_outstanding,
            'total_net_weight': self.total_net_weight,
            'drying_fee': self.drying_fee,
            'misc_fee_total': self.misc_fee_total,
            'discount_amount': self.discount_amount,
            'current_month_total': self.current_month_total,
            'total_fee': self.total_fee,
            'deposit_deducted': self.deposit_deducted,
            'paid_amount': self.paid_amount,
            'outstanding': self.outstanding,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_breakdown:
            data['misc_breakdown'] = self._get_misc_breakdown()
            data['order_ids'] = [o.id for o in self.orders]
        return data

    def _get_misc_breakdown(self):
        from collections import defaultdict
        breakdown = defaultdict(lambda: {'count': 0, 'total': 0.0})
        for order in self.orders:
            for fee in order.fees:
                key = fee.fee_code
                breakdown[key]['name'] = fee.fee_name
                breakdown[key]['count'] += 1
                breakdown[key]['total'] = round(breakdown[key]['total'] + fee.subtotal, 2)
        return [
            {
                'fee_code': k,
                'fee_name': v['name'],
                'count': v['count'],
                'total': v['total']
            } for k, v in breakdown.items()
        ]


class StatementOrder(db.Model):
    __tablename__ = 'statement_order'

    id = db.Column(db.Integer, primary_key=True)
    statement_id = db.Column(db.Integer, db.ForeignKey('monthly_statement.id'), nullable=False)
    order_id = db.Column(db.Integer, db.ForeignKey('drying_order.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (db.UniqueConstraint('statement_id', 'order_id'),)
