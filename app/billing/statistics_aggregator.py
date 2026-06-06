from typing import List, Dict, Any

from sqlalchemy import func

from app import db
from app.models import (
    DryingOrder,
    PricingTier,
    MonthlyStatement,
)
from .statement_settlement import (
    ELIGIBLE_ORDER_STATUSES_FOR_STATEMENT,
    EXCLUDED_ORDER_STATUSES_FOR_STATEMENT,
)


ELIGIBLE_ORDER_STATUSES_FOR_STATS = ELIGIBLE_ORDER_STATUSES_FOR_STATEMENT
EXCLUDED_ORDER_STATUSES_FOR_STATS = EXCLUDED_ORDER_STATUSES_FOR_STATEMENT


def is_order_eligible_for_stats(order: DryingOrder) -> bool:
    """
    判断订单是否应计入统计（与对账单计入范围使用同一口径）
    """
    if order.status in EXCLUDED_ORDER_STATUSES_FOR_STATS:
        return False
    if order.status not in ELIGIBLE_ORDER_STATUSES_FOR_STATS:
        return False
    return True


def filter_eligible_orders_query(query):
    """
    给 SQLAlchemy query 追加"有效订单"过滤条件
    统一三处统计接口 (moisture-distribution / revenue-by-tier / summary) 以及对账单生成的口径
    """
    return query.filter(
        DryingOrder.status.notin_(EXCLUDED_ORDER_STATUSES_FOR_STATS),
        DryingOrder.status.in_(ELIGIBLE_ORDER_STATUSES_FOR_STATS),
    )


def compute_moisture_distribution() -> List[Dict[str, Any]]:
    """
    含水量区间分布统计
    规则与原 statistics.moisture_distribution 完全一致：
    - 按每个激活档位统计
    - 每个档位聚合：订单数、净重合计、总金额合计
    - 最后计算各档重量占比
    """
    tiers = PricingTier.query.filter_by(is_active=True).order_by(PricingTier.moisture_min).all()
    results = []
    for tier in tiers:
        orders_query = DryingOrder.query.filter(DryingOrder.pricing_tier_id == tier.id)
        orders_query = filter_eligible_orders_query(orders_query)
        orders = orders_query.all()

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

    return results


def compute_revenue_by_tier() -> List[Dict[str, Any]]:
    """
    各档收入贡献统计
    规则与原 statistics.revenue_by_tier 完全一致：
    - JOIN PricingTier + DryingOrder，按档位分组
    - 聚合：订单数、净重合计、总金额合计
    - 最后计算各档收入占比
    """
    rows = db.session.query(
        PricingTier.id,
        PricingTier.name,
        PricingTier.moisture_min,
        PricingTier.moisture_max,
        PricingTier.price_per_jin,
        func.count(DryingOrder.id),
        func.sum(DryingOrder.net_weight),
        func.sum(DryingOrder.total_fee),
    ).join(
        DryingOrder, DryingOrder.pricing_tier_id == PricingTier.id
    )
    rows = filter_eligible_orders_query(rows).filter(
        PricingTier.is_active == True,
    ).group_by(
        PricingTier.id
    ).order_by(
        PricingTier.moisture_min
    ).all()

    results = []
    grand_fee = 0
    for tier_id, name, m_min, m_max, ppj, cnt, w_sum, f_sum in rows:
        f_sum = f_sum or 0
        w_sum = w_sum or 0
        grand_fee += f_sum
        results.append({
            'tier_id': tier_id,
            'tier_name': name,
            'moisture_range': f'{m_min}%~{m_max}%',
            'price_per_jin': ppj,
            'order_count': cnt,
            'total_weight': round(w_sum, 2),
            'total_fee': round(f_sum, 2),
        })
    for r in results:
        r['revenue_pct'] = round(r['total_fee'] / grand_fee * 100, 2) if grand_fee > 0 else 0

    return results


def compute_overall_summary() -> Dict[str, Any]:
    """
    全局汇总统计
    规则与原 statistics.summary 完全一致
    """
    base_count_q = filter_eligible_orders_query(DryingOrder.query)
    total_orders = base_count_q.count()

    total_weight = filter_eligible_orders_query(
        db.session.query(func.sum(DryingOrder.net_weight))
    ).scalar() or 0

    total_fee = filter_eligible_orders_query(
        db.session.query(func.sum(DryingOrder.total_fee))
    ).scalar() or 0

    total_paid = db.session.query(func.sum(MonthlyStatement.paid_amount)).scalar() or 0
    total_outstanding = db.session.query(func.sum(MonthlyStatement.outstanding)).scalar() or 0

    return {
        'total_orders': total_orders,
        'total_weight': round(total_weight, 2),
        'total_fee': round(total_fee, 2),
        'total_paid': round(total_paid, 2),
        'total_outstanding': round(total_outstanding, 2),
    }
