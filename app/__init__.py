from flask import Flask
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
import os

db = SQLAlchemy()

def create_app():
    app = Flask(__name__)
    CORS(app)

    base_dir = os.path.abspath(os.path.dirname(__file__))
    data_dir = os.path.join(base_dir, 'data')
    os.makedirs(data_dir, exist_ok=True)
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(data_dir, 'tollgrain.db')
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    db.init_app(app)

    from .routes.pricing import pricing_bp
    from .routes.customer import customer_bp
    from .routes.drying_order import drying_order_bp
    from .routes.statement import statement_bp
    from .routes.statistics import statistics_bp
    from .routes.agreement import agreement_bp
    from .routes.fee_template import fee_template_bp
    from .routes.account import account_bp

    app.register_blueprint(pricing_bp, url_prefix='/api/pricing')
    app.register_blueprint(customer_bp, url_prefix='/api/customers')
    app.register_blueprint(drying_order_bp, url_prefix='/api/drying-orders')
    app.register_blueprint(statement_bp, url_prefix='/api/statements')
    app.register_blueprint(statistics_bp, url_prefix='/api/statistics')
    app.register_blueprint(agreement_bp, url_prefix='/api/agreements')
    app.register_blueprint(fee_template_bp, url_prefix='/api/fee-templates')
    app.register_blueprint(account_bp, url_prefix='/api/accounts')

    with app.app_context():
        from . import models
        db.create_all()
        from .seed import seed_data
        seed_data()

    return app
