import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app, db
from app.models import (
    DryingOrder, MonthlyStatement, Customer,
    CustomerAccount, FeeTemplate
)


def migrate_existing_orders():
    print("开始迁移现有烘干单数据...")

    orders = DryingOrder.query.all()
    count = 0
    for order in orders:
        if order.standard_price_per_jin is None:
            order.standard_price_per_jin = order.price_per_jin
        if order.drying_fee is None:
            order.drying_fee = order.total_fee
        if order.misc_fee is None:
            order.misc_fee = 0.0
        if order.discount_amount is None:
            order.discount_amount = 0.0
        if order.deposit_deducted is None:
            order.deposit_deducted = 0.0
        if order.outstanding_amount is None:
            order.outstanding_amount = order.total_fee if order.status == DryingOrder.STATUS_COMPLETED else 0.0
        if order.is_charged is None:
            order.is_charged = (order.status == DryingOrder.STATUS_SETTLED)
        if order.status == DryingOrder.STATUS_SETTLED:
            order.outstanding_amount = 0.0
            order.is_charged = True
        count += 1

    print(f"已迁移 {count} 条烘干单记录")
    return count


def migrate_existing_statements():
    print("开始迁移现有对账单数据...")

    stmts = MonthlyStatement.query.all()
    count = 0
    for stmt in stmts:
        if stmt.previous_outstanding is None:
            stmt.previous_outstanding = 0.0
        if stmt.drying_fee is None:
            stmt.drying_fee = stmt.total_fee
        if stmt.misc_fee_total is None:
            stmt.misc_fee_total = 0.0
        if stmt.discount_amount is None:
            stmt.discount_amount = 0.0
        if stmt.current_month_total is None:
            stmt.current_month_total = stmt.total_fee
        if stmt.deposit_deducted is None:
            stmt.deposit_deducted = 0.0
        count += 1

    print(f"已迁移 {count} 条对账单记录")
    return count


def ensure_customer_accounts():
    print("确保所有客户都有账户...")

    customers = Customer.query.all()
    count = 0
    for customer in customers:
        account = CustomerAccount.query.filter_by(customer_id=customer.id).first()
        if not account:
            account = CustomerAccount(
                customer_id=customer.id,
                pre_deposit=0.0,
                total_outstanding=0.0,
            )
            db.session.add(account)
            count += 1

    print(f"为 {count} 位客户创建了账户")
    return count


def seed_default_fee_templates():
    print("初始化默认杂费模板...")

    default_fees = [
        {'code': 'weighing', 'name': '过磅费', 'charge_type': 'flat', 'default_amount': 5.0, 'unit': '次', 'description': '车辆过磅费用'},
        {'code': 'drying', 'name': '晾晒费', 'charge_type': 'per_unit', 'default_amount': 0.02, 'unit': '斤', 'description': '自然晾晒费用，按重量计费'},
        {'code': 'storage', 'name': '仓储过夜费', 'charge_type': 'flat', 'default_amount': 50.0, 'unit': '天', 'description': '粮仓存储过夜费用'},
        {'code': 'loading', 'name': '装卸费', 'charge_type': 'flat', 'default_amount': 30.0, 'unit': '次', 'description': '装车卸车费用'},
        {'code': 'cleaning', 'name': '清杂费', 'charge_type': 'per_unit', 'default_amount': 0.01, 'unit': '斤', 'description': '清理杂质费用，按重量计费'},
        {'code': 'transport', 'name': '短途运输费', 'charge_type': 'flat', 'default_amount': 100.0, 'unit': '车', 'description': '场内短途转运费用'},
    ]

    count = 0
    for fee_data in default_fees:
        existing = FeeTemplate.query.filter_by(code=fee_data['code']).first()
        if not existing:
            template = FeeTemplate(**fee_data)
            db.session.add(template)
            count += 1

    print(f"创建了 {count} 个杂费模板")
    return count


def run_migration():
    app = create_app()
    with app.app_context():
        print("=" * 60)
        print("数据库迁移脚本 - 计费结算系统升级")
        print("=" * 60)
        print(f"迁移时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print()

        try:
            migrate_existing_orders()
            migrate_existing_statements()
            ensure_customer_accounts()
            seed_default_fee_templates()

            db.session.commit()
            print()
            print("=" * 60)
            print("✓ 数据库迁移完成！")
            print("=" * 60)
            return True
        except Exception as e:
            db.session.rollback()
            print(f"\n✗ 迁移失败: {e}")
            import traceback
            traceback.print_exc()
            return False


if __name__ == '__main__':
    success = run_migration()
    sys.exit(0 if success else 1)
