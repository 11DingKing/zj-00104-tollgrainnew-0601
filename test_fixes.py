import sys
import os
import threading
import time
import json
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app, db
from app.models import (
    Customer, CustomerAccount, DryingOrder, PricingTier,
    MonthlyStatement, AccountTransaction
)

app = create_app()
client = app.test_client()


def test_concurrent_charge():
    """测试并发扣款：模拟同一客户同时结算两个订单"""
    print("\n" + "=" * 60)
    print("测试1：并发扣款 - 验证同一笔预存不会被重复扣减")
    print("=" * 60)

    with app.app_context():
        customer = Customer.query.filter_by(name='张三').first()
        if not customer:
            customer = Customer(name='张三', phone='13800138000')
            db.session.add(customer)
            db.session.commit()

        account = CustomerAccount.query.filter_by(customer_id=customer.id).first()
        if not account:
            account = CustomerAccount(customer_id=customer.id, pre_deposit=0, total_outstanding=0)
            db.session.add(account)
        account.pre_deposit = 1000.0
        account.total_outstanding = 0.0
        db.session.commit()

        customer_id = customer.id
        account_id = account.id

        print(f"初始预存余额: {account.pre_deposit} 元")

        tier = PricingTier.query.first()
        if not tier:
            tier = PricingTier(
                name='测试档位', moisture_min=0, moisture_max=30,
                price_per_jin=0.5, is_active=True
            )
            db.session.add(tier)
            db.session.commit()
        tier_id = tier.id

        order1 = DryingOrder(
            order_no=f'TEST{int(time.time())}A',
            customer_id=customer_id,
            wet_gross_weight=2000,
            impurity_deduction=0,
            net_weight=2000,
            in_moisture=20,
            pricing_tier_id=tier_id,
            standard_price_per_jin=0.5,
            price_per_jin=0.5,
            drying_fee=1000,
            total_fee=1000,
            status=DryingOrder.STATUS_COMPLETED
        )
        order2 = DryingOrder(
            order_no=f'TEST{int(time.time())}B',
            customer_id=customer_id,
            wet_gross_weight=2000,
            impurity_deduction=0,
            net_weight=2000,
            in_moisture=20,
            pricing_tier_id=tier_id,
            standard_price_per_jin=0.5,
            price_per_jin=0.5,
            drying_fee=1000,
            total_fee=1000,
            status=DryingOrder.STATUS_COMPLETED
        )
        db.session.add_all([order1, order2])
        db.session.commit()

        order1_id = order1.id
        order2_id = order2.id

    results = [None, None]
    errors = [None, None]

    def charge_order_thread(order_id, index):
        try:
            resp = client.post(f'/api/drying-orders/{order_id}/charge')
            results[index] = json.loads(resp.data) if resp.status_code == 200 else None
            errors[index] = json.loads(resp.data).get('error') if resp.status_code != 200 else None
        except Exception as e:
            errors[index] = str(e)

    t1 = threading.Thread(target=charge_order_thread, args=(order1_id, 0))
    t2 = threading.Thread(target=charge_order_thread, args=(order2_id, 1))

    print("开始并发结算两个订单（各1000元）...")
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    with app.app_context():
        account = CustomerAccount.query.get(account_id)
        order1 = DryingOrder.query.get(order1_id)
        order2 = DryingOrder.query.get(order2_id)

        print(f"\n订单1预存抵扣: {order1.deposit_deducted} 元")
        print(f"订单2预存抵扣: {order2.deposit_deducted} 元")
        print(f"总预存抵扣: {order1.deposit_deducted + order2.deposit_deducted} 元")
        print(f"剩余预存余额: {account.pre_deposit} 元")
        print(f"总欠款: {account.total_outstanding} 元")

        if errors[0]:
            print(f"订单1错误: {errors[0]}")
        if errors[1]:
            print(f"订单2错误: {errors[1]}")

        total_deducted = order1.deposit_deducted + order2.deposit_deducted
        expected_outstanding = 2000 - min(1000, total_deducted)

        if account.pre_deposit >= 0 and total_deducted <= 1000.01:
            print("\n✅ 测试通过：并发扣款正确，预存余额未出现负数，同一笔预存未被重复扣减")
            return True
        else:
            print(f"\n❌ 测试失败：预存余额为 {account.pre_deposit} 元，总抵扣 {total_deducted} 元，超过初始余额1000元")
            return False


def test_carry_over():
    """测试欠款结转：验证已结转的欠款不会重复滚入下月"""
    print("\n" + "=" * 60)
    print("测试2：欠款结转 - 验证已结转欠款不会重复滚入")
    print("=" * 60)

    with app.app_context():
        customer = Customer.query.filter_by(name='李四').first()
        if not customer:
            customer = Customer(name='李四', phone='13900139000')
            db.session.add(customer)
            db.session.commit()
        customer_id = customer.id

        account = CustomerAccount.query.filter_by(customer_id=customer_id).first()
        if not account:
            account = CustomerAccount(customer_id=customer_id, pre_deposit=0, total_outstanding=0)
            db.session.add(account)
        account.pre_deposit = 0.0
        account.total_outstanding = 0.0
        db.session.commit()

        tier = PricingTier.query.first()
        tier_id = tier.id

        order = DryingOrder(
            order_no=f'TEST{int(time.time())}C',
            customer_id=customer_id,
            wet_gross_weight=1000,
            impurity_deduction=0,
            net_weight=1000,
            in_moisture=20,
            pricing_tier_id=tier_id,
            standard_price_per_jin=0.5,
            price_per_jin=0.5,
            drying_fee=500,
            total_fee=500,
            status=DryingOrder.STATUS_COMPLETED,
            in_time=datetime(2026, 4, 15)
        )
        db.session.add(order)
        db.session.commit()

    print("生成4月对账单（欠款500元）...")
    resp = client.post('/api/statements/generate', json={
        'customer_id': customer_id,
        'year': 2026,
        'month': 4,
        'auto_charge': True
    })
    stmt_apr = json.loads(resp.data)
    stmt_apr_id = stmt_apr['id']
    print(f"4月对账单欠款: {stmt_apr['outstanding']} 元")

    print("\n结转4月欠款至5月...")
    resp = client.post(f'/api/statements/{stmt_apr_id}/carry-over')
    if resp.status_code != 200:
        err = json.loads(resp.data)
        print(f"结转失败: {err.get('error', '未知错误')}")
        return False

    carry_result = json.loads(resp.data)
    print(f"结转金额: {carry_result['carry_over_amount']} 元")

    with app.app_context():
        account = CustomerAccount.query.filter_by(customer_id=customer_id).first()
        print(f"结转后账户欠款: {account.total_outstanding} 元")

    print("\n尝试再次结转4月欠款（应失败）...")
    resp = client.post(f'/api/statements/{stmt_apr_id}/carry-over')
    if resp.status_code == 400:
        err = json.loads(resp.data)
        print(f"✅ 重复结转被拦截: {err.get('error', '未知错误')}")
    else:
        print("❌ 重复结转未被拦截！")
        return False

    print("\n生成5月对账单...")
    resp = client.post('/api/statements/generate', json={
        'customer_id': customer_id,
        'year': 2026,
        'month': 5,
        'auto_charge': True
    })
    stmt_may = json.loads(resp.data)
    print(f"5月对账单上月滚入: {stmt_may['previous_outstanding']} 元")
    print(f"5月对账单总金额: {stmt_may['total_fee']} 元")

    if stmt_may['previous_outstanding'] == 0:
        print("\n✅ 测试通过：已结转的欠款没有重复滚入下月对账单")
        return True
    else:
        print(f"\n❌ 测试失败：已结转的欠款 {stmt_may['previous_outstanding']} 元重复滚入了")
        return False


def test_weight_loss():
    """测试损耗计算：验证出仓重量异常时不会产生负损耗"""
    print("\n" + "=" * 60)
    print("测试3：损耗计算 - 验证出仓重量异常时不会产生负损耗")
    print("=" * 60)

    with app.app_context():
        customer = Customer.query.filter_by(name='王五').first()
        if not customer:
            customer = Customer(name='王五', phone='13700137000')
            db.session.add(customer)
            db.session.commit()
        customer_id = customer.id

        tier = PricingTier.query.first()
        tier_id = tier.id

        order = DryingOrder(
            order_no=f'TEST{int(time.time())}D',
            customer_id=customer_id,
            wet_gross_weight=1000,
            impurity_deduction=0,
            net_weight=1000,
            in_moisture=25,
            pricing_tier_id=tier_id,
            standard_price_per_jin=0.5,
            price_per_jin=0.5,
            drying_fee=500,
            total_fee=500,
            status=DryingOrder.STATUS_DRYING
        )
        db.session.add(order)
        db.session.commit()
        order_id = order.id

        print(f"进仓净重: {order.net_weight} 斤")
        print(f"进仓含水率: {order.in_moisture}%")

    print("出仓过磅：出仓1100斤（比进仓重，含水返潮），含水率18%...")
    resp = client.put(f'/api/drying-orders/{order_id}/weigh-out', json={
        'out_weight': 1100,
        'out_moisture': 18
    })
    result = json.loads(resp.data)

    with app.app_context():
        order = DryingOrder.query.get(order_id)
        print(f"\n计算损耗: {order.weight_loss} 斤")
        print(f"降水幅度: {order.moisture_drop}%")
        print(f"返回警告: {result.get('warnings', [])}")
        print(f"订单备注: {order.remark}")

        warnings = result.get('warnings', [])
        if order.weight_loss == 0 and len(warnings) > 0:
            print("\n✅ 测试通过：出仓重量异常时损耗设为0，并给出警告提示")
            return True
        elif order.weight_loss < 0:
            print(f"\n❌ 测试失败：出现负损耗 {order.weight_loss} 斤")
            return False
        else:
            print(f"\n❌ 测试失败：未正确处理异常情况，损耗={order.weight_loss}，警告={warnings}")
            return False


def test_moisture_anomaly():
    """测试水分异常：出仓含水率高于进仓时给出警告"""
    print("\n" + "=" * 60)
    print("测试4：水分异常 - 验证出仓含水率高于进仓时的警告")
    print("=" * 60)

    with app.app_context():
        customer = Customer.query.filter_by(name='赵六').first()
        if not customer:
            customer = Customer(name='赵六', phone='13600136000')
            db.session.add(customer)
            db.session.commit()
        customer_id = customer.id

        tier = PricingTier.query.first()
        tier_id = tier.id

        order = DryingOrder(
            order_no=f'TEST{int(time.time())}E',
            customer_id=customer_id,
            wet_gross_weight=1000,
            impurity_deduction=0,
            net_weight=1000,
            in_moisture=18,
            pricing_tier_id=tier_id,
            standard_price_per_jin=0.5,
            price_per_jin=0.5,
            drying_fee=500,
            total_fee=500,
            status=DryingOrder.STATUS_DRYING
        )
        db.session.add(order)
        db.session.commit()
        order_id = order.id

        print(f"进仓含水率: {order.in_moisture}%")

    print("出仓过磅：出仓900斤，含水率22%（比进仓还高）...")
    resp = client.put(f'/api/drying-orders/{order_id}/weigh-out', json={
        'out_weight': 900,
        'out_moisture': 22
    })
    result = json.loads(resp.data)

    with app.app_context():
        order = DryingOrder.query.get(order_id)
        print(f"\n计算损耗: {order.weight_loss} 斤")
        print(f"降水幅度: {order.moisture_drop}%")
        print(f"返回警告: {result.get('warnings', [])}")

        warnings = result.get('warnings', [])
        moisture_warnings = [w for w in warnings if '含水率' in w]
        if order.moisture_drop < 0 and len(moisture_warnings) > 0:
            print("\n✅ 测试通过：水分异常时给出了警告提示")
            return True
        else:
            print(f"\n❌ 测试失败：未正确检测水分异常，降水幅度={order.moisture_drop}，警告={warnings}")
            return False


def cleanup_test_data():
    """清理测试数据"""
    with app.app_context():
        for name in ['张三', '李四', '王五', '赵六']:
            customer = Customer.query.filter_by(name=name).first()
            if customer:
                from app.models import StatementOrder
                StatementOrder.query.filter(
                    StatementOrder.order_id.in_(
                        db.session.query(DryingOrder.id).filter_by(customer_id=customer.id)
                    )
                ).delete(synchronize_session=False)
                DryingOrder.query.filter_by(customer_id=customer.id).delete()
                MonthlyStatement.query.filter_by(customer_id=customer.id).delete()
                account = CustomerAccount.query.filter_by(customer_id=customer.id).first()
                if account:
                    AccountTransaction.query.filter_by(account_id=account.id).delete()
                    db.session.delete(account)
                db.session.delete(customer)
        db.session.commit()
        print("\n测试数据已清理")


if __name__ == '__main__':
    print("开始验证修复...")

    try:
        results = []

        results.append(('并发扣款', test_concurrent_charge()))
        time.sleep(1)
        results.append(('欠款结转', test_carry_over()))
        time.sleep(1)
        results.append(('负损耗防护', test_weight_loss()))
        time.sleep(1)
        results.append(('水分异常', test_moisture_anomaly()))

        print("\n" + "=" * 60)
        print("测试总结")
        print("=" * 60)
        for name, passed in results:
            status = "✅ 通过" if passed else "❌ 失败"
            print(f"{name}: {status}")

        all_passed = all(p for _, p in results)
        if all_passed:
            print("\n🎉 所有测试通过！")
        else:
            print(f"\n⚠️  部分测试失败，请检查代码")

        cleanup_test_data()

    except Exception as e:
        print(f"\n❌ 测试执行出错: {e}")
        import traceback
        traceback.print_exc()
        cleanup_test_data()
