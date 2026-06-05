from flask import Blueprint, jsonify
from sqlalchemy import func
from app import db
from app.models import DryingOrder, PricingTier

statistics_bp = Blueprint('statistics', __name__)


@statistics_bp.route('/moisture-distribution', methods=['GET'])
def moisture_distribution():
    tiers = PricingTier.query.filter_by(is_active=True).order_by(PricingTier.moisture_min).all()
    results = []
    for tier in tiers:
        orders = DryingOrder.query.filter(
            DryingOrder.pricing_tier_id == tier.id,
            DryingOrder.status.not_in([DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]),
            DryingOrder.status.in_([DryingOrder.STATUS_COMPLETED, DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED]),
        ).all()
        total_weight = sum(o.net_weight for o in orders)
        total_fee = sum(o.total_fee for o in orders)
        order_count = len(orders)
        results.append({
            'tier_id': tier.id,
            'tier_name': tier.name,
            'moisture_range': f'{tier.moisture_min}%~{tier.moisture_max}%',
            'price_per_jin': tier.price_per_jin,
            'order_count': order_count,
            'total_weight': round(total_weight, 2),
            'total_fee': round(total_fee, 2),
        })
    grand_weight = sum(r['total_weight'] for r in results)
    for r in results:
        r['weight_pct'] = round(r['total_weight'] / grand_weight * 100, 2) if grand_weight > 0 else 0
    return jsonify(results)


@statistics_bp.route('/revenue-by-tier', methods=['GET'])
def revenue_by_tier():
    rows = db.session.query(
        PricingTier.name,
        PricingTier.moisture_min,
        PricingTier.moisture_max,
        PricingTier.price_per_jin,
        func.count(DryingOrder.id),
        func.sum(DryingOrder.net_weight),
        func.sum(DryingOrder.total_fee),
    ).join(
        DryingOrder, DryingOrder.pricing_tier_id == PricingTier.id
    ).filter(
        DryingOrder.status.not_in([DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]),
        DryingOrder.status.in_([DryingOrder.STATUS_COMPLETED, DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED]),
        PricingTier.is_active == True,
    ).group_by(
        PricingTier.id
    ).order_by(
        PricingTier.moisture_min
    ).all()

    results = []
    grand_fee = 0
    for name, m_min, m_max, ppj, cnt, w_sum, f_sum in rows:
        f_sum = f_sum or 0
        w_sum = w_sum or 0
        grand_fee += f_sum
        results.append({
            'tier_name': name,
            'moisture_range': f'{m_min}%~{m_max}%',
            'price_per_jin': ppj,
            'order_count': cnt,
            'total_weight': round(w_sum, 2),
            'total_fee': round(f_sum, 2),
        })
    for r in results:
        r['revenue_pct'] = round(r['total_fee'] / grand_fee * 100, 2) if grand_fee > 0 else 0
    return jsonify(results)


@statistics_bp.route('/summary', methods=['GET'])
def summary():
    total_orders = DryingOrder.query.filter(
        DryingOrder.status.not_in([DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]),
        DryingOrder.status.in_([DryingOrder.STATUS_COMPLETED, DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED])
    ).count()
    total_weight = db.session.query(func.sum(DryingOrder.net_weight)).filter(
        DryingOrder.status.not_in([DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]),
        DryingOrder.status.in_([DryingOrder.STATUS_COMPLETED, DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED])
    ).scalar() or 0
    total_fee = db.session.query(func.sum(DryingOrder.total_fee)).filter(
        DryingOrder.status.not_in([DryingOrder.STATUS_CANCELLED, DryingOrder.STATUS_REFUNDED]),
        DryingOrder.status.in_([DryingOrder.STATUS_COMPLETED, DryingOrder.STATUS_CHARGED, DryingOrder.STATUS_SETTLED])
    ).scalar() or 0
    from app.models import MonthlyStatement
    total_paid = db.session.query(func.sum(MonthlyStatement.paid_amount)).scalar() or 0
    total_outstanding = db.session.query(func.sum(MonthlyStatement.outstanding)).scalar() or 0

    return jsonify({
        'total_orders': total_orders,
        'total_weight': round(total_weight, 2),
        'total_fee': round(total_fee, 2),
        'total_paid': round(total_paid, 2),
        'total_outstanding': round(total_outstanding, 2),
    })
