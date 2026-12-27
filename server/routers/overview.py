"""Executive overview, KPI snapshot, monthly trends, and Pareto endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from engine.config import PROTOCOL_VERSION, SCHEMA_VERSION
from server.deps import get_services

router = APIRouter(prefix="/api/overview", tags=["Overview"])


@router.get("/health")
def health_check():
    svc = get_services()
    wh = svc.warehouse
    etl_meta = []
    if wh.exists():
        etl_meta = wh.query_records(
            "SELECT run_id, finished_at, total_orders, total_items, total_customers, quality_score "
            "FROM meta_etl_runs ORDER BY finished_at DESC LIMIT 1"
        )
    return {
        "status": "ok" if wh.exists() else "warehouse_missing",
        "schema_version": SCHEMA_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "deepseek_live_configured": svc.deepseek.is_live_enabled(),
        "latest_etl": etl_meta[0] if etl_meta else None,
    }


@router.get("/kpis")
def executive_kpis():
    svc = get_services()

    def _compute():
        wh = svc.warehouse
        summary = wh.query_records(
            """
            SELECT
                COUNT(*) AS total_orders,
                COUNT(DISTINCT customer_unique_id) AS unique_customers,
                ROUND(SUM(payment_total), 2) AS total_gmv,
                ROUND(AVG(payment_total), 2) AS avg_order_value,
                ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
                ROUND(AVG(CASE WHEN order_status = 'delivered' THEN is_delayed * 100.0 END), 2) AS delay_rate_pct,
                ROUND(AVG(review_score), 3) AS avg_review_score,
                ROUND(AVG(CASE WHEN review_score IS NOT NULL THEN is_low_review * 100.0 END), 2) AS low_review_rate_pct
            FROM dwd_order_fact
            """
        )[0]
        repeat_rate = wh.query_scalar(
            "SELECT ROUND(AVG(is_repeat_buyer) * 100.0, 2) FROM dws_customer_profile"
        )
        summary["repeat_buyer_rate_pct"] = repeat_rate

        monthly = wh.query_records("SELECT * FROM vw_monthly_kpi WHERE order_count >= 100")
        top_categories = wh.query_records(
            """
            SELECT category, order_count, revenue, avg_unit_price, delay_rate_pct, avg_review_score,
                   ROUND(revenue * 100.0 / SUM(revenue) OVER (), 2) AS share_pct
            FROM dws_category_perf
            ORDER BY revenue DESC
            LIMIT 12
            """
        )
        top_states = wh.query_records(
            "SELECT * FROM dws_state_logistics ORDER BY gmv DESC LIMIT 12"
        )
        payment_mix = wh.query_records("SELECT * FROM vw_payment_mix")
        return {
            "summary": summary,
            "monthly": monthly,
            "top_categories": top_categories,
            "top_states": top_states,
            "payment_mix": payment_mix,
        }

    return svc.cached("overview_kpis", _compute)
