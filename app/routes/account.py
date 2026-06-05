from flask import Blueprint, request, jsonify
from datetime import datetime
from sqlalchemy import desc
from app import db
from app.models import CustomerAccount, AccountTransaction, Customer, MonthlyStatement

account_bp = Blueprint('account', __name__)


def _get_or_create_account(customer_id):
    account = CustomerAccount.query.filter_by(customer_id=customer_id).first()
    if not account:
        account = CustomerAccount(
            customer_id=customer_id,
            pre_deposit=0.0,
            total_outstanding=0.0,
        )
        db.session.add(account)
        db.session.flush()
    return account


def _get_account_for_update(customer_id):
    account = CustomerAccount.query.filter_by(
        customer_id=customer_id
    ).with_for_update().first()
    if not account:
        account = CustomerAccount(
            customer_id=customer_id,
            pre_deposit=0.0,
            total_outstanding=0.0,
            version=0,
        )
        db.session.add(account)
        db.session.flush()
    return account


def _atomic_deduct_deposit(account, amount, related_order_id=None,
                           related_statement_id=None, remark=None):
    if amount <= 0:
        return 0.0
    if account.pre_deposit <= 0:
        return 0.0

    max_retries = 3
    for attempt in range(max_retries):
        current = CustomerAccount.query.filter_by(id=account.id).with_for_update().first()
        if current.pre_deposit <= 0:
            return 0.0

        deduct_amount = min(current.pre_deposit, amount)
        if deduct_amount <= 0:
            return 0.0

        new_pre_deposit = round(current.pre_deposit - deduct_amount, 2)
        new_outstanding = round(current.total_outstanding - deduct_amount, 2)

        result = db.session.execute(
            db.text(
                "UPDATE customer_account "
                "SET pre_deposit = :new_pre, "
                "    total_outstanding = :new_out, "
                "    version = version + 1 "
                "WHERE id = :account_id AND version = :version"
            ),
            {
                "new_pre": new_pre_deposit,
                "new_out": new_outstanding,
                "account_id": account.id,
                "version": current.version
            }
        )
        db.session.flush()

        if result.rowcount > 0:
            db.session.refresh(account)
            tx = AccountTransaction(
                account_id=account.id,
                transaction_type=AccountTransaction.TYPE_DEPOSIT_DEDUCT,
                amount=deduct_amount,
                balance_after=account.pre_deposit,
                outstanding_after=account.total_outstanding,
                related_order_id=related_order_id,
                related_statement_id=related_statement_id,
                remark=remark,
            )
            db.session.add(tx)
            return deduct_amount

    raise Exception("并发冲突，请重试")


def _atomic_add_outstanding(account, amount, transaction_type,
                            related_order_id=None, related_statement_id=None,
                            remark=None):
    if amount <= 0:
        return

    max_retries = 3
    for attempt in range(max_retries):
        current = CustomerAccount.query.filter_by(id=account.id).with_for_update().first()
        new_outstanding = round(current.total_outstanding + amount, 2)

        result = db.session.execute(
            db.text(
                "UPDATE customer_account "
                "SET total_outstanding = :new_out, "
                "    version = version + 1 "
                "WHERE id = :account_id AND version = :version"
            ),
            {
                "new_out": new_outstanding,
                "account_id": account.id,
                "version": current.version
            }
        )
        db.session.flush()

        if result.rowcount > 0:
            db.session.refresh(account)
            tx = AccountTransaction(
                account_id=account.id,
                transaction_type=transaction_type,
                amount=amount,
                balance_after=account.pre_deposit,
                outstanding_after=account.total_outstanding,
                related_order_id=related_order_id,
                related_statement_id=related_statement_id,
                remark=remark,
            )
            db.session.add(tx)
            return

    raise Exception("并发冲突，请重试")


def _atomic_reduce_outstanding(account, amount, transaction_type,
                               related_order_id=None, related_statement_id=None,
                               remark=None):
    if amount <= 0:
        return 0.0

    max_retries = 3
    for attempt in range(max_retries):
        current = CustomerAccount.query.filter_by(id=account.id).with_for_update().first()
        if current.total_outstanding <= 0:
            return 0.0

        actual_reduce = min(current.total_outstanding, amount)
        if actual_reduce <= 0:
            return 0.0

        new_outstanding = round(current.total_outstanding - actual_reduce, 2)

        result = db.session.execute(
            db.text(
                "UPDATE customer_account "
                "SET total_outstanding = :new_out, "
                "    version = version + 1 "
                "WHERE id = :account_id AND version = :version"
            ),
            {
                "new_out": new_outstanding,
                "account_id": account.id,
                "version": current.version
            }
        )
        db.session.flush()

        if result.rowcount > 0:
            db.session.refresh(account)
            tx = AccountTransaction(
                account_id=account.id,
                transaction_type=transaction_type,
                amount=actual_reduce,
                balance_after=account.pre_deposit,
                outstanding_after=account.total_outstanding,
                related_order_id=related_order_id,
                related_statement_id=related_statement_id,
                remark=remark,
            )
            db.session.add(tx)
            return actual_reduce

    raise Exception("并发冲突，请重试")


def _atomic_add_deposit(account, amount, related_order_id=None,
                        related_statement_id=None, remark=None):
    if amount <= 0:
        return

    max_retries = 3
    for attempt in range(max_retries):
        current = CustomerAccount.query.filter_by(id=account.id).with_for_update().first()
        new_pre_deposit = round(current.pre_deposit + amount, 2)

        result = db.session.execute(
            db.text(
                "UPDATE customer_account "
                "SET pre_deposit = :new_pre, "
                "    version = version + 1 "
                "WHERE id = :account_id AND version = :version"
            ),
            {
                "new_pre": new_pre_deposit,
                "account_id": account.id,
                "version": current.version
            }
        )
        db.session.flush()

        if result.rowcount > 0:
            db.session.refresh(account)
            tx = AccountTransaction(
                account_id=account.id,
                transaction_type=AccountTransaction.TYPE_DEPOSIT,
                amount=amount,
                balance_after=account.pre_deposit,
                outstanding_after=account.total_outstanding,
                related_order_id=related_order_id,
                related_statement_id=related_statement_id,
                remark=remark,
            )
            db.session.add(tx)
            return

    raise Exception("并发冲突，请重试")


def _create_transaction(account, transaction_type, amount, related_order_id=None,
                        related_statement_id=None, remark=None):
    if transaction_type in [AccountTransaction.TYPE_DEPOSIT, AccountTransaction.TYPE_PAYMENT]:
        balance_after = round(account.pre_deposit + amount, 2)
        outstanding_after = account.total_outstanding
    elif transaction_type == AccountTransaction.TYPE_DEPOSIT_DEDUCT:
        balance_after = round(account.pre_deposit - amount, 2)
        outstanding_after = round(account.total_outstanding - amount, 2)
    elif transaction_type == AccountTransaction.TYPE_CHARGE:
        balance_after = account.pre_deposit
        outstanding_after = round(account.total_outstanding + amount, 2)
    elif transaction_type == AccountTransaction.TYPE_CARRY_OVER:
        balance_after = account.pre_deposit
        outstanding_after = round(account.total_outstanding + amount, 2)
    elif transaction_type == AccountTransaction.TYPE_ADJUST:
        balance_after = account.pre_deposit
        outstanding_after = round(account.total_outstanding + amount, 2)
    else:
        balance_after = account.pre_deposit
        outstanding_after = account.total_outstanding

    tx = AccountTransaction(
        account_id=account.id,
        transaction_type=transaction_type,
        amount=amount,
        balance_after=balance_after,
        outstanding_after=outstanding_after,
        related_order_id=related_order_id,
        related_statement_id=related_statement_id,
        remark=remark,
    )
    db.session.add(tx)
    return tx


@account_bp.route('/', methods=['GET'])
def list_accounts():
    accounts = CustomerAccount.query.order_by(CustomerAccount.id).all()
    return jsonify([a.to_dict() for a in accounts])


@account_bp.route('/customer/<int:customer_id>', methods=['GET'])
def get_customer_account(customer_id):
    Customer.query.get_or_404(customer_id)
    account = _get_or_create_account(customer_id)
    db.session.commit()
    return jsonify(account.to_dict())


@account_bp.route('/customer/<int:customer_id>/deposit', methods=['POST'])
def deposit(customer_id):
    Customer.query.get_or_404(customer_id)
    data = request.get_json()
    amount = data.get('amount', 0)
    if amount <= 0:
        return jsonify({'error': '充值金额必须大于0'}), 400

    try:
        account = _get_account_for_update(customer_id)
        _atomic_add_deposit(
            account,
            amount,
            remark=data.get('remark', '预存充值')
        )
        db.session.commit()
        return jsonify({
            'message': '充值成功',
            'account': account.to_dict(),
        })
    except Exception as e:
        db.session.rollback()
        if '并发冲突' in str(e):
            return jsonify({
                'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                'retryable': True
            }), 409
        raise


@account_bp.route('/customer/<int:customer_id>/transactions', methods=['GET'])
def get_transactions(customer_id):
    Customer.query.get_or_404(customer_id)
    account = _get_or_create_account(customer_id)

    tx_type = request.args.get('type')
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)

    query = AccountTransaction.query.filter_by(account_id=account.id)
    if tx_type:
        query = query.filter_by(transaction_type=tx_type)

    total = query.count()
    transactions = query.order_by(desc(AccountTransaction.created_at), desc(AccountTransaction.id)) \
        .offset((page - 1) * per_page).limit(per_page).all()

    return jsonify({
        'total': total,
        'page': page,
        'per_page': per_page,
        'transactions': [tx.to_dict() for tx in transactions],
    })


@account_bp.route('/customer/<int:customer_id>/adjust', methods=['POST'])
def adjust_balance(customer_id):
    Customer.query.get_or_404(customer_id)
    data = request.get_json()
    adjust_type = data.get('adjust_type', 'outstanding')
    amount = data.get('amount', 0)
    remark = data.get('remark', '余额调整')

    try:
        account = _get_account_for_update(customer_id)

        if adjust_type == 'deposit':
            if amount >= 0:
                _atomic_add_deposit(account, amount, remark=remark)
            else:
                _atomic_deduct_deposit(account, -amount, remark=remark)
        elif adjust_type == 'outstanding':
            if amount >= 0:
                _atomic_add_outstanding(account, amount, AccountTransaction.TYPE_ADJUST, remark=remark)
            else:
                _atomic_reduce_outstanding(account, -amount, AccountTransaction.TYPE_ADJUST, remark=remark)
        else:
            return jsonify({'error': '调整类型必须是 deposit 或 outstanding'}), 400

        db.session.commit()
        return jsonify({
            'message': '调整成功',
            'account': account.to_dict(),
        })
    except Exception as e:
        db.session.rollback()
        if '并发冲突' in str(e):
            return jsonify({
                'error': '系统繁忙，该客户账户正在被其他操作占用，请稍后重试',
                'retryable': True
            }), 409
        raise


@account_bp.route('/<int:account_id>', methods=['GET'])
def get_account(account_id):
    account = CustomerAccount.query.get_or_404(account_id)
    return jsonify(account.to_dict())


@account_bp.route('/summary', methods=['GET'])
def get_summary():
    total_deposit = db.session.query(db.func.sum(CustomerAccount.pre_deposit)).scalar() or 0.0
    total_outstanding = db.session.query(db.func.sum(CustomerAccount.total_outstanding)).scalar() or 0.0
    account_count = CustomerAccount.query.count()
    customer_count = Customer.query.count()

    return jsonify({
        'account_count': account_count,
        'customer_count': customer_count,
        'accounts_without_balance': customer_count - account_count,
        'total_pre_deposit': round(total_deposit, 2),
        'total_outstanding': round(total_outstanding, 2),
        'net_position': round(total_deposit - total_outstanding, 2),
    })
