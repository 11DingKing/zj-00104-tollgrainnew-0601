from flask import Blueprint, jsonify
from app.billing.statistics_aggregator import (
    compute_moisture_distribution,
    compute_revenue_by_tier,
    compute_overall_summary,
)

statistics_bp = Blueprint('statistics', __name__)


@statistics_bp.route('/moisture-distribution', methods=['GET'])
def moisture_distribution():
    return jsonify(compute_moisture_distribution())


@statistics_bp.route('/revenue-by-tier', methods=['GET'])
def revenue_by_tier():
    return jsonify(compute_revenue_by_tier())


@statistics_bp.route('/summary', methods=['GET'])
def summary():
    return jsonify(compute_overall_summary())
