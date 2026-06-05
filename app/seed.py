from datetime import datetime, date
from app import db
from app.models import (
    PricingTier, Customer, DryingOrder, MonthlyStatement,
    CustomerAgreement, FeeTemplate, CustomerAccount, OrderFee
)


def seed_data():
    if PricingTier.query.first():
        return

    tiers = [
        PricingTier(name='低水分档', moisture_min=12.0, moisture_max=15.9, price_per_jin=0.03),
        PricingTier(name='中水分档', moisture_min=16.0, moisture_max=20.9, price_per_jin=0.05),
        PricingTier(name='高水分档', moisture_min=21.0, moisture_max=25.9, price_per_jin=0.06),
        PricingTier(name='超高水分档', moisture_min=26.0, moisture_max=35.0, price_per_jin=0.08),
    ]
    db.session.add_all(tiers)
    db.session.flush()

    fee_templates = [
        FeeTemplate(code='weighing', name='过磅费', description='车辆过磅费用',
                    charge_type='flat', default_amount=5.0, unit='次'),
        FeeTemplate(code='drying', name='晾晒费', description='自然晾晒费用，按重量计费',
                    charge_type='per_unit', default_amount=0.02, unit='斤'),
        FeeTemplate(code='storage', name='仓储过夜费', description='粮仓存储过夜费用',
                    charge_type='flat', default_amount=50.0, unit='天'),
        FeeTemplate(code='loading', name='装卸费', description='装车卸车费用',
                    charge_type='flat', default_amount=30.0, unit='次'),
        FeeTemplate(code='cleaning', name='清杂费', description='清理杂质费用，按重量计费',
                    charge_type='per_unit', default_amount=0.01, unit='斤'),
        FeeTemplate(code='transport', name='短途运输费', description='场内短途转运费用',
                    charge_type='flat', default_amount=100.0, unit='车'),
    ]
    db.session.add_all(fee_templates)
    db.session.flush()

    customers = [
        Customer(name='丰源粮食购销', phone='13800001111', address='城东工业园', contact_person='李明'),
        Customer(name='金穗农业合作社', phone='13900002222', address='南郊镇', contact_person='王芳'),
        Customer(name='恒信粮油贸易', phone='13700003333', address='西环路88号', contact_person='赵强'),
    ]
    db.session.add_all(customers)
    db.session.flush()

    agreements = [
        CustomerAgreement(
            customer_id=customers[1].id,
            agreement_no='XY202606010001',
            name='金穗合作社年度折扣协议',
            agreement_type='discount',
            discount_rate=0.85,
            min_quantity=50000,
            effective_date=date(2026, 1, 1),
            expiry_date=date(2026, 12, 31),
            remark='年烘干量5万斤以上享85折',
        ),
        CustomerAgreement(
            customer_id=customers[2].id,
            agreement_no='XY202606010002',
            name='恒信粮油包仓协议',
            agreement_type='flat',
            flat_price_per_jin=0.045,
            min_quantity=100000,
            max_quantity=500000,
            effective_date=date(2026, 4, 1),
            expiry_date=date(2027, 3, 31),
            remark='包仓价0.045元/斤，年烘干量10-50万斤',
        ),
    ]
    db.session.add_all(agreements)
    db.session.flush()

    accounts = [
        CustomerAccount(customer_id=customers[0].id, pre_deposit=0.0, total_outstanding=0.0),
        CustomerAccount(customer_id=customers[1].id, pre_deposit=5000.0, total_outstanding=457.0),
        CustomerAccount(customer_id=customers[2].id, pre_deposit=10000.0, total_outstanding=0.0),
    ]
    db.session.add_all(accounts)
    db.session.flush()

    orders_data = [
        {
            'customer_id': customers[0].id,
            'wet_gross_weight': 12000, 'impurity_deduction': 200,
            'net_weight': 11800, 'in_moisture': 14.5,
            'pricing_tier_id': tiers[0].id,
            'standard_price_per_jin': 0.03, 'price_per_jin': 0.03,
            'drying_fee': 354.0, 'misc_fee': 35.0, 'total_fee': 389.0,
            'discount_amount': 0.0, 'deposit_deducted': 0.0,
            'outstanding_amount': 0.0, 'is_charged': True,
            'out_weight': 10200, 'out_moisture': 13.0,
            'in_time': datetime(2026, 5, 3, 8, 30), 'out_time': datetime(2026, 5, 4, 16, 0),
            'status': 'settled',
        },
        {
            'customer_id': customers[0].id,
            'wet_gross_weight': 15000, 'impurity_deduction': 300,
            'net_weight': 14700, 'in_moisture': 22.0,
            'pricing_tier_id': tiers[2].id,
            'standard_price_per_jin': 0.06, 'price_per_jin': 0.06,
            'drying_fee': 882.0, 'misc_fee': 159.0, 'total_fee': 1041.0,
            'discount_amount': 0.0, 'deposit_deducted': 0.0,
            'outstanding_amount': 0.0, 'is_charged': True,
            'out_weight': 11800, 'out_moisture': 13.5,
            'in_time': datetime(2026, 5, 10, 9, 0), 'out_time': datetime(2026, 5, 12, 10, 0),
            'status': 'settled',
        },
        {
            'customer_id': customers[1].id,
            'wet_gross_weight': 20000, 'impurity_deduction': 400,
            'net_weight': 19600, 'in_moisture': 18.0,
            'pricing_tier_id': tiers[1].id,
            'agreement_id': agreements[0].id,
            'standard_price_per_jin': 0.05, 'price_per_jin': 0.0425,
            'drying_fee': 833.0, 'misc_fee': 151.0, 'total_fee': 984.0,
            'discount_amount': 147.0, 'deposit_deducted': 984.0,
            'outstanding_amount': 0.0, 'is_charged': True,
            'out_weight': 16800, 'out_moisture': 13.2,
            'in_time': datetime(2026, 5, 5, 7, 0), 'out_time': datetime(2026, 5, 7, 14, 0),
            'status': 'settled',
        },
        {
            'customer_id': customers[1].id,
            'wet_gross_weight': 8000, 'impurity_deduction': 100,
            'net_weight': 7900, 'in_moisture': 28.0,
            'pricing_tier_id': tiers[3].id,
            'agreement_id': agreements[0].id,
            'standard_price_per_jin': 0.08, 'price_per_jin': 0.068,
            'drying_fee': 537.2, 'misc_fee': 189.8, 'total_fee': 727.0,
            'discount_amount': 94.8, 'deposit_deducted': 270.0,
            'outstanding_amount': 457.0, 'is_charged': True,
            'out_weight': 5800, 'out_moisture': 12.8,
            'in_time': datetime(2026, 5, 15, 10, 0), 'out_time': datetime(2026, 5, 17, 16, 0),
            'status': 'charged',
        },
        {
            'customer_id': customers[2].id,
            'wet_gross_weight': 25000, 'impurity_deduction': 500,
            'net_weight': 24500, 'in_moisture': 20.0,
            'pricing_tier_id': tiers[1].id,
            'agreement_id': agreements[1].id,
            'standard_price_per_jin': 0.05, 'price_per_jin': 0.045,
            'drying_fee': 1102.5, 'misc_fee': 395.0, 'total_fee': 1497.5,
            'discount_amount': 122.5, 'deposit_deducted': 1497.5,
            'outstanding_amount': 0.0, 'is_charged': True,
            'out_weight': 20500, 'out_moisture': 13.0,
            'in_time': datetime(2026, 5, 8, 8, 0), 'out_time': datetime(2026, 5, 10, 12, 0),
            'status': 'settled',
        },
        {
            'customer_id': customers[2].id,
            'wet_gross_weight': 10000, 'impurity_deduction': 150,
            'net_weight': 9850, 'in_moisture': 16.5,
            'pricing_tier_id': tiers[1].id,
            'agreement_id': agreements[1].id,
            'standard_price_per_jin': 0.05, 'price_per_jin': 0.045,
            'drying_fee': 443.25, 'misc_fee': 131.5, 'total_fee': 574.75,
            'discount_amount': 49.25, 'deposit_deducted': 0.0,
            'outstanding_amount': 0.0, 'is_charged': False,
            'out_weight': 8600, 'out_moisture': 13.1,
            'in_time': datetime(2026, 5, 20, 9, 30), 'out_time': datetime(2026, 5, 22, 9, 0),
            'status': 'completed',
        },
    ]

    order_objs = []
    for i, od in enumerate(orders_data):
        od['moisture_drop'] = round(od['in_moisture'] - od['out_moisture'], 2)
        od['weight_loss'] = round(od['net_weight'] - od['out_weight'], 2)
        od['order_no'] = f'DH2026050{i + 1:04d}'
        order = DryingOrder(**od)
        db.session.add(order)
        order_objs.append(order)

    db.session.flush()

    order_fees = [
        {'order_idx': 0, 'fee_code': 'weighing', 'fee_name': '过磅费', 'charge_type': 'flat',
         'unit_price': 5.0, 'quantity': 2, 'subtotal': 10.0, 'remark': '进出过磅'},
        {'order_idx': 0, 'fee_code': 'loading', 'fee_name': '装卸费', 'charge_type': 'flat',
         'unit_price': 25.0, 'quantity': 1, 'subtotal': 25.0, 'remark': '卸车'},
        {'order_idx': 1, 'fee_code': 'weighing', 'fee_name': '过磅费', 'charge_type': 'flat',
         'unit_price': 5.0, 'quantity': 2, 'subtotal': 10.0, 'remark': '进出过磅'},
        {'order_idx': 1, 'fee_code': 'loading', 'fee_name': '装卸费', 'charge_type': 'flat',
         'unit_price': 30.0, 'quantity': 1, 'subtotal': 30.0, 'remark': '卸车'},
        {'order_idx': 1, 'fee_code': 'storage', 'fee_name': '仓储过夜费', 'charge_type': 'flat',
         'unit_price': 50.0, 'quantity': 2, 'subtotal': 100.0, 'remark': '等待装车2天'},
        {'order_idx': 1, 'fee_code': 'drying', 'fee_name': '晾晒费', 'charge_type': 'per_unit',
         'unit_price': 0.01, 'quantity': 1900, 'subtotal': 19.0, 'remark': '场内自然晾晒'},
        {'order_idx': 2, 'fee_code': 'weighing', 'fee_name': '过磅费', 'charge_type': 'flat',
         'unit_price': 5.0, 'quantity': 2, 'subtotal': 10.0, 'remark': '进出过磅'},
        {'order_idx': 2, 'fee_code': 'loading', 'fee_name': '装卸费', 'charge_type': 'flat',
         'unit_price': 30.0, 'quantity': 1, 'subtotal': 30.0, 'remark': '卸车'},
        {'order_idx': 2, 'fee_code': 'cleaning', 'fee_name': '清杂费', 'charge_type': 'per_unit',
         'unit_price': 0.01, 'quantity': 8000, 'subtotal': 80.0, 'remark': '清理麦壳杂质'},
        {'order_idx': 2, 'fee_code': 'transport', 'fee_name': '短途运输费', 'charge_type': 'flat',
         'unit_price': 31.0, 'quantity': 1, 'subtotal': 31.0, 'remark': '合作社到烘干中心'},
        {'order_idx': 3, 'fee_code': 'weighing', 'fee_name': '过磅费', 'charge_type': 'flat',
         'unit_price': 5.0, 'quantity': 2, 'subtotal': 10.0, 'remark': '进出过磅'},
        {'order_idx': 3, 'fee_code': 'loading', 'fee_name': '装卸费', 'charge_type': 'flat',
         'unit_price': 30.0, 'quantity': 1, 'subtotal': 30.0, 'remark': '卸车'},
        {'order_idx': 3, 'fee_code': 'storage', 'fee_name': '仓储过夜费', 'charge_type': 'flat',
         'unit_price': 50.0, 'quantity': 2, 'subtotal': 100.0, 'remark': '存仓2天'},
        {'order_idx': 3, 'fee_code': 'drying', 'fee_name': '晾晒费', 'charge_type': 'per_unit',
         'unit_price': 0.02, 'quantity': 2490, 'subtotal': 49.8, 'remark': '高水分粮预晾晒'},
        {'order_idx': 4, 'fee_code': 'weighing', 'fee_name': '过磅费', 'charge_type': 'flat',
         'unit_price': 5.0, 'quantity': 2, 'subtotal': 10.0, 'remark': '进出过磅'},
        {'order_idx': 4, 'fee_code': 'loading', 'fee_name': '装卸费', 'charge_type': 'flat',
         'unit_price': 30.0, 'quantity': 2, 'subtotal': 60.0, 'remark': '卸车+装车'},
        {'order_idx': 4, 'fee_code': 'storage', 'fee_name': '仓储过夜费', 'charge_type': 'flat',
         'unit_price': 50.0, 'quantity': 1, 'subtotal': 50.0, 'remark': '待运1天'},
        {'order_idx': 4, 'fee_code': 'cleaning', 'fee_name': '清杂费', 'charge_type': 'per_unit',
         'unit_price': 0.01, 'quantity': 24500, 'subtotal': 245.0, 'remark': '深度清杂精选'},
        {'order_idx': 4, 'fee_code': 'transport', 'fee_name': '短途运输费', 'charge_type': 'flat',
         'unit_price': 30.0, 'quantity': 1, 'subtotal': 30.0, 'remark': '贸易公司到烘干中心'},
        {'order_idx': 5, 'fee_code': 'weighing', 'fee_name': '过磅费', 'charge_type': 'flat',
         'unit_price': 5.0, 'quantity': 2, 'subtotal': 10.0, 'remark': '进出过磅'},
        {'order_idx': 5, 'fee_code': 'loading', 'fee_name': '装卸费', 'charge_type': 'flat',
         'unit_price': 30.0, 'quantity': 1, 'subtotal': 30.0, 'remark': '卸车'},
        {'order_idx': 5, 'fee_code': 'drying', 'fee_name': '晾晒费', 'charge_type': 'per_unit',
         'unit_price': 0.01, 'quantity': 9150, 'subtotal': 91.5, 'remark': '轻微晾晒降水'},
    ]

    for of in order_fees:
        order = order_objs[of['order_idx']]
        db.session.add(OrderFee(
            order_id=order.id,
            fee_code=of['fee_code'],
            fee_name=of['fee_name'],
            charge_type=of['charge_type'],
            unit_price=of['unit_price'],
            quantity=of['quantity'],
            subtotal=of['subtotal'],
            remark=of.get('remark'),
        ))

    db.session.flush()

    stmt_data = [
        {
            'customer_id': customers[0].id, 'year': 2026, 'month': 5,
            'previous_outstanding': 0.0, 'total_net_weight': 26500,
            'drying_fee': 1236.0, 'misc_fee_total': 194.0,
            'discount_amount': 0.0, 'current_month_total': 1430.0,
            'total_fee': 1430.0, 'deposit_deducted': 0.0,
            'paid_amount': 1430.0, 'outstanding': 0.0, 'status': 'closed',
        },
        {
            'customer_id': customers[1].id, 'year': 2026, 'month': 5,
            'previous_outstanding': 0.0, 'total_net_weight': 27500,
            'drying_fee': 1370.2, 'misc_fee_total': 340.8,
            'discount_amount': 241.8, 'current_month_total': 1711.0,
            'total_fee': 1711.0, 'deposit_deducted': 1254.0,
            'paid_amount': 0.0, 'outstanding': 457.0, 'status': 'open',
        },
        {
            'customer_id': customers[2].id, 'year': 2026, 'month': 5,
            'previous_outstanding': 0.0, 'total_net_weight': 34350,
            'drying_fee': 1545.75, 'misc_fee_total': 526.5,
            'discount_amount': 171.75, 'current_month_total': 2072.25,
            'total_fee': 2072.25, 'deposit_deducted': 1497.5,
            'paid_amount': 574.75, 'outstanding': 0.0, 'status': 'closed',
        },
    ]
    for sd in stmt_data:
        db.session.add(MonthlyStatement(**sd))

    db.session.commit()
