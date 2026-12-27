"""DeepSeek Function-Calling tool specifications & dispatcher (8 warehouse/ML/causal tools)."""

from __future__ import annotations

from typing import Any, Dict, List

from engine.warehouse import SQLSandboxError, Warehouse

DEEPSEEK_TOOLS_SPEC: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_warehouse_schema",
            "description": "List all SQL tables and semantic views in the DataSpire Olist warehouse with columns and row counts.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_readonly_sql",
            "description": "Execute a safe read-only SQLite SELECT/WITH query on the Olist warehouse and return rows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "Valid SQLite SELECT or WITH query"},
                    "limit": {"type": "integer", "description": "Max rows (1-200)", "default": 50},
                },
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_executive_kpi_snapshot",
            "description": "Get top-level KPIs: total orders, unique buyers, GMV, AOV, delay rate, and low-review rate.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_forecast_summary",
            "description": "Get 28-day daily GMV demand forecast, champion model, and rolling-origin backtest sMAPE/skill.",
            "parameters": {
                "type": "object",
                "properties": {"horizon_days": {"type": "integer", "default": 28}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_causal_findings",
            "description": "Get causal inference results: Doubly-Robust AIPW SLA breach ATE, CATE uplift tiers, and 2018 Correios Crisis DID.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_price_elasticity",
            "description": "Get two-way fixed-effects log-log price elasticity overall and top elastic/inelastic categories.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_risk_model_leaderboard",
            "description": "Get v3 leakage-free risk model comparison (LogReg vs HistGBDT vs LightGBM), calibration ECE, and top SHAP features.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "score_order_decision",
            "description": "Run real-time Decision Engine scoring on an order_id (or latest sample) with local SHAP and counterfactual EV.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string", "description": "Optional Olist order_id"}},
                "required": [],
            },
        },
    },
]


def dispatch_tool(wh: Warehouse, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one registered tool safely and return JSON-serializable summary."""
    if name == "list_warehouse_schema":
        schema = wh.list_schema()
        return {"tables": [{"name": t["name"], "layer": t["layer"], "row_count": t["row_count"], "columns": [c["name"] for c in t["columns"][:18]]} for t in schema]}

    if name == "run_readonly_sql":
        try:
            return wh.execute_sandbox_query(str(arguments.get("sql", "")), limit=min(int(arguments.get("limit", 50)), 200))
        except SQLSandboxError as exc:
            return {"error": str(exc)}

    if name == "get_executive_kpi_snapshot":
        return wh.query_records(
            "SELECT COUNT(*) AS total_orders, COUNT(DISTINCT customer_unique_id) AS unique_customers, "
            "ROUND(SUM(payment_total), 2) AS total_gmv_brl, ROUND(AVG(payment_total), 2) AS avg_order_value_brl, "
            "ROUND(AVG(delivery_days), 2) AS avg_delivery_days, "
            "ROUND(AVG(CASE WHEN order_status='delivered' THEN is_delayed*100.0 END), 2) AS delay_rate_pct, "
            "ROUND(AVG(review_score), 3) AS avg_review_score, "
            "ROUND(AVG(CASE WHEN review_score IS NOT NULL THEN is_low_review*100.0 END), 2) AS low_review_rate_pct "
            "FROM dwd_order_fact"
        )[0]

    if name == "get_forecast_summary":
        from engine.analytics.forecasting import run_forecast
        res = run_forecast(wh, metric=str(arguments.get("metric", "gmv")), horizon=int(arguments.get("horizon_days", 28)))
        total_fc = round(sum(float(p["value"]) for p in res["forecast"]), 2)
        return {
            "metric": res["metric"],
            "champion": res["champion"],
            "skill_vs_seasonal_naive_pct": res["skill_vs_seasonal_naive_pct"],
            "backtest": [{k: v for k, v in b.items() if k != "folds"} for b in res["backtest"]],
            "forecast_total": total_fc,
            "horizon_days": res["horizon_days"],
        }

    if name == "get_causal_findings":
        from engine.analytics.causal import compute_causal_diagnostics
        res = compute_causal_diagnostics(wh)
        return {"aipw": res["sla_breach_aipw_uplift"], "did": {k: v for k, v in res["correios_crisis_did"].items() if k != "event_study"}}

    if name == "get_price_elasticity":
        from engine.analytics.elasticity import compute_price_elasticity
        res = compute_price_elasticity(wh)
        return {"pooled": res["pooled"], "by_category": res["by_category"][:10]}

    if name == "get_risk_model_leaderboard":
        from engine.ml.training import RiskModelService
        m = RiskModelService(wh).get_metadata()
        return {"champion": m["champion"], "roc_auc": m["roc_auc"], "pr_auc": m["pr_auc"], "ece": m["ece"], "comparison": m["model_comparison"], "top_shap": m["feature_importances"][:8]}

    if name == "score_order_decision":
        from engine.ml.decision_engine import DecisionEngine
        from engine.ml.training import RiskModelService
        from engine.protocol import LiveOrderFrame
        oid = arguments.get("order_id")
        sql = (
            "SELECT order_id, items_value, freight_value, item_count, installments, estimated_days, "
            "is_same_state, weight_kg, seller_prior_delay_rate, seller_prior_low_rate, customer_prior_orders "
            "FROM ml_order_features WHERE " + ("order_id = ?" if oid else "target_low_review IS NOT NULL LIMIT 1")
        )
        rows = wh.query_records(sql, (str(oid),) if oid else ())
        if not rows:
            return {"error": f"Order not found: {oid}"}
        r = rows[0]
        frame = LiveOrderFrame(
            order_id=str(r["order_id"]),
            order_value=float((r["items_value"] or 0) + (r["freight_value"] or 0)),
            freight_value=float(r["freight_value"] or 0),
            item_count=int(r["item_count"] or 1),
            installments=int(r["installments"] or 1),
            estimated_days=float(r["estimated_days"] or 14.0),
            is_same_state=int(r["is_same_state"] or 0),
            product_weight_g=float((r["weight_kg"] or 1.0) * 1000.0),
            seller_delay_rate_pct=float((r["seller_prior_delay_rate"] or 0.06) * 100.0),
            seller_avg_review=max(1.0, min(5.0, 5.0 - float(r["seller_prior_low_rate"] or 0.13) / 0.22)),
            is_repeat_buyer=int((r["customer_prior_orders"] or 0) > 0),
        )
        res = DecisionEngine(RiskModelService(wh)).evaluate(frame, include_shap=True)
        return res.model_dump() if hasattr(res, "model_dump") else res.dict()

    return {"error": f"Unknown tool: {name}"}
