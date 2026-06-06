from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any
from datetime import datetime

from app import db
from app.models import (
    PricingTier,
    CustomerAgreement,
    FeeTemplate,
)


@dataclass
class FeeItemInput:
    fee_template_id: Optional[int] = None
    fee_code: Optional[str] = None
    fee_name: Optional[str] = None
    charge_type: Optional[str] = None
    unit_price: Optional[float] = None
    quantity: Optional[float] = None
    remark: Optional[str] = None


@dataclass
class FeeItemResult:
    fee_template_id: Optional[int]
    fee_code: str
    fee_name: str
    charge_type: str
    unit_price: float
    quantity: float
    subtotal: float
    remark: Optional[str] = None


@dataclass
class OrderPricingInput:
    customer_id: int
    in_moisture: float
    net_weight: float
    wet_gross_weight: Optional[float] = None
    impurity_deduction: Optional[float] = None
    force_tier: bool = False
    fees: List[FeeItemInput] = field(default_factory=list)
    pricing_date: Optional[datetime] = None


@dataclass
class OrderPricingResult:
    pricing_tier: Optional[PricingTier]
    agreement: Optional[CustomerAgreement]
    standard_price_per_jin: float
    price_per_jin: float
    discount_per_jin: float
    discount_amount: float
    drying_fee: float
    fee_items: List[FeeItemResult]
    misc_fee: float
    total_fee: float

    def to_api_dict(self):
        return {
            'pricing_tier': self.pricing_tier.to_dict() if self.pricing_tier else None,
            'agreement': self.agreement.to_dict() if self.agreement else None,
            'standard_price_per_jin': self.standard_price_per_jin,
            'price_per_jin': self.price_per_jin,
            'discount_per_jin': self.discount_per_jin,
            'discount_amount': self.discount_amount,
            'drying_fee': self.drying_fee,
            'misc_fee': self.misc_fee,
            'total_fee': self.total_fee,
            'fees': [
                {
                    'fee_template_id': f.fee_template_id,
                    'fee_code': f.fee_code,
                    'fee_name': f.fee_name,
                    'charge_type': f.charge_type,
                    'unit_price': f.unit_price,
                    'quantity': f.quantity,
                    'subtotal': f.subtotal,
                    'remark': f.remark,
                }
                for f in self.fee_items
            ],
        }


@dataclass
class WeightLossResult:
    out_weight: float
    out_moisture: float
    moisture_drop: float
    weight_loss: float
    warnings: List[str]


def resolve_pricing_tier(moisture: float) -> Optional[PricingTier]:
    """
    Step 1: 按含水量落档定价
    规则与原 drying_order._resolve_tier / pricing.match_tier 完全一致：
    - 取激活档位中 moisture_min <= moisture <= moisture_max
    - 多个匹配时按 moisture_min 降序，取水分更高的档位
    """
    return PricingTier.query.filter(
        PricingTier.is_active == True,
        PricingTier.moisture_min <= moisture,
        PricingTier.moisture_max >= moisture,
    ).order_by(PricingTier.moisture_min.desc()).first()


def match_customer_agreement(
    customer_id: int,
    net_weight: Optional[float],
    as_of_date: Optional[datetime] = None,
) -> Optional[CustomerAgreement]:
    """
    Step 2: 套客户协议价
    规则与原 drying_order._match_agreement 完全一致：
    - 找该客户激活中、在生效期内的协议，按创建时间倒序
    - 校验数量范围、协议参数合法性，返回第一个匹配的
    """
    today = (as_of_date or datetime.utcnow()).date()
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


def calculate_unit_price(
    customer_id: int,
    net_weight: float,
    moisture: float,
    force_tier: bool = False,
    as_of_date: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Step 1 + Step 2: 计算每斤单价及折扣
    规则与原 drying_order._calculate_price 完全一致。
    返回: {tier, agreement, price_per_jin, discount_amount, discount_per_jin, standard_price_per_jin}
    """
    tier = resolve_pricing_tier(moisture)
    if not tier:
        return {
            'tier': None,
            'agreement': None,
            'price_per_jin': 0.0,
            'discount_amount': 0.0,
            'discount_per_jin': 0.0,
            'standard_price_per_jin': 0.0,
        }

    standard_price = tier.price_per_jin
    agreement = None
    price_per_jin = standard_price

    if not force_tier:
        agreement = match_customer_agreement(customer_id, net_weight, as_of_date)
        if agreement:
            if agreement.agreement_type == CustomerAgreement.TYPE_DISCOUNT:
                price_per_jin = round(standard_price * agreement.discount_rate, 4)
            elif agreement.agreement_type == CustomerAgreement.TYPE_FLAT:
                price_per_jin = agreement.flat_price_per_jin

    discount_per_jin = round(standard_price - price_per_jin, 4)
    weight = net_weight if net_weight and net_weight > 0 else 0.0
    discount_amount = round(discount_per_jin * weight, 2)

    return {
        'tier': tier,
        'agreement': agreement,
        'price_per_jin': price_per_jin,
        'discount_amount': discount_amount,
        'discount_per_jin': discount_per_jin,
        'standard_price_per_jin': standard_price,
    }


def process_fee_items(
    fees_data: List[FeeItemInput],
    net_weight: float,
) -> tuple[List[FeeItemResult], float]:
    """
    Step 3: 加过磅晾晒仓储等杂费
    规则与原 drying_order._process_fees 完全一致：
    - per_unit 类型数量默认取净重量，flat 类型默认 1
    - subtotal = round(unit_price * quantity, 2)
    - 累计 misc_fee 每次都 round(..., 2)
    """
    fee_items: List[FeeItemResult] = []
    misc_fee = 0.0

    for fee_data in fees_data:
        template = None
        if fee_data.fee_template_id:
            template = FeeTemplate.query.get(fee_data.fee_template_id)

        fee_code = fee_data.fee_code
        fee_name = fee_data.fee_name
        charge_type = fee_data.charge_type
        unit_price = fee_data.unit_price
        quantity = fee_data.quantity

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

        fee_items.append(FeeItemResult(
            fee_template_id=template.id if template else None,
            fee_code=fee_code,
            fee_name=fee_name,
            charge_type=charge_type or FeeTemplate.CHARGE_TYPE_FLAT,
            unit_price=unit_price,
            quantity=quantity,
            subtotal=subtotal,
            remark=fee_data.remark,
        ))

    return fee_items, misc_fee


def calculate_weight_loss(
    net_weight: float,
    in_moisture: float,
    out_weight: float,
    out_moisture: float,
) -> WeightLossResult:
    """
    Step 4: 扣损耗（出仓过磅时计算）
    规则与原 drying_order.weigh_out 完全一致：
    - moisture_drop = round(in - out, 2)
    - 出仓重量 > 进仓净重：损耗按 0，记异常警告
    - 否则 weight_loss = round(net - out, 2)
    - 出仓含水率高于进仓：记警告
    """
    moisture_drop = round(in_moisture - out_moisture, 2)

    warnings = []
    if out_weight > net_weight:
        weight_loss = 0.0
        warnings.append(
            f'异常：出仓重量({out_weight}斤)大于进仓净重({net_weight}斤)，'
            f'可能是含水返潮或数据录入错误，损耗已按0计，请核实磅单数据'
        )
    else:
        weight_loss = round(net_weight - out_weight, 2)

    if moisture_drop < 0:
        warnings.append(
            f'异常：出仓含水率({out_moisture}%)高于进仓含水率({in_moisture}%)，'
            f'降水幅度为负，请核实数据'
        )

    return WeightLossResult(
        out_weight=out_weight,
        out_moisture=out_moisture,
        moisture_drop=moisture_drop,
        weight_loss=weight_loss,
        warnings=warnings,
    )


def build_order_pricing_result(
    customer_id: int,
    in_moisture: float,
    net_weight: float,
    force_tier: bool = False,
    fees_data: Optional[List[FeeItemInput]] = None,
    as_of_date: Optional[datetime] = None,
) -> OrderPricingResult:
    """
    串起整条计费流水线：落档 → 套协议 → 加杂费 → 算烘干费/总费
    作为开单、预览、出仓等各处统一的"一单该收多少"的权威入口。
    """
    if fees_data is None:
        fees_data = []

    price_info = calculate_unit_price(
        customer_id=customer_id,
        net_weight=net_weight,
        moisture=in_moisture,
        force_tier=force_tier,
        as_of_date=as_of_date,
    )
    tier = price_info['tier']
    agreement = price_info['agreement']
    standard_price_per_jin = price_info['standard_price_per_jin']
    price_per_jin = price_info['price_per_jin']
    discount_per_jin = price_info['discount_per_jin']
    discount_amount = price_info['discount_amount']

    weight = net_weight if net_weight and net_weight > 0 else 0.0
    drying_fee = round(price_per_jin * weight, 2)

    fee_items, misc_fee = process_fee_items(fees_data, net_weight)
    total_fee = round(drying_fee + misc_fee, 2)

    return OrderPricingResult(
        pricing_tier=tier,
        agreement=agreement,
        standard_price_per_jin=standard_price_per_jin,
        price_per_jin=price_per_jin,
        discount_per_jin=discount_per_jin,
        discount_amount=discount_amount,
        drying_fee=drying_fee,
        fee_items=fee_items,
        misc_fee=misc_fee,
        total_fee=total_fee,
    )
