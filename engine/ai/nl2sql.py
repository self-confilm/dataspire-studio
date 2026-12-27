"""NL2SQL Engine with self-healing SQLite auto-retry loop & offline intent fallback."""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, List, Optional

from engine.warehouse import SQLSandboxError, Warehouse

SQL_BLOCK_RE = re.compile(r"```(?:sql)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)

OFFLINE_TEMPLATES = [
    (["延迟", "物流", "州", "delay", "state", "logistics"],
     "SELECT state, order_count, gmv, delay_rate_pct, avg_delivery_days, avg_review_score "
     "FROM dws_state_logistics ORDER BY delay_rate_pct DESC LIMIT 15"),
    (["品类", "类目", "category", "营收", "gmv"],
     "SELECT category, order_count, revenue, delay_rate_pct, avg_review_score "
     "FROM dws_category_perf ORDER BY revenue DESC LIMIT 15"),
    (["商家", "卖家", "seller", "差评"],
     "SELECT seller_id, seller_state, order_count, seller_gmv, delay_rate_pct, low_review_rate_pct, avg_review_score "
     "FROM dws_seller_scorecard WHERE order_count >= 30 ORDER BY low_review_rate_pct DESC LIMIT 15"),
    (["月", "趋势", "month", "trend", "增长"],
     "SELECT order_month, order_count, active_customers, gmv, aov, delay_rate_pct, avg_review_score "
     "FROM vw_monthly_kpi ORDER BY order_month"),
    (["支付", "分期", "payment", "installment"],
     "SELECT * FROM vw_payment_mix"),
    (["漏斗", "履约", "funnel"],
     "SELECT * FROM vw_fulfillment_funnel"),
]


def _extract_sql(text: str) -> str:
    m = SQL_BLOCK_RE.search(text or "")
    sql = (m.group(1) if m else (text or "")).strip()
    return sql.rstrip(";").strip()


def _schema_prompt(wh: Warehouse) -> str:
    lines = []
    for t in wh.list_schema():
        if t["layer"] in ("DWD", "DWS", "ADS") or t["name"] == "ml_order_features":
            cols = ", ".join(c["name"] for c in t["columns"][:20])
            lines.append(f"- {t['name']} ({t['row_count']} rows): {cols}")
    return "\n".join(lines)


def _offline_match_sql(question: str) -> str:
    q = question.lower()
    for keywords, sql in OFFLINE_TEMPLATES:
        if any(k in q for k in keywords):
            return sql
    return (
        "SELECT category, order_count, revenue, delay_rate_pct, avg_review_score "
        "FROM dws_category_perf ORDER BY revenue DESC LIMIT 10"
    )


class NL2SQLEngine:
    """Translates natural language to safe read-only SQLite SQL with auto-healing retry."""

    def __init__(self, wh: Warehouse) -> None:
        self.wh = wh

    def generate_and_execute(
        self,
        question: str,
        llm_caller: Optional[Callable[[List[Dict[str, str]]], str]] = None,
        max_retries: int = 3,
        limit: int = 100,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        attempts: List[Dict[str, Any]] = []

        if llm_caller is None:
            sql = _offline_match_sql(question)
            res = self.wh.execute_sandbox_query(sql, limit=limit)
            attempts.append({"attempt": 1, "sql": sql, "status": "ok"})
            return {
                "mode": "offline_template_router",
                "question": question,
                "sql": sql,
                "healed": False,
                "attempts": attempts,
                "result": res,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

        schema_ctx = _schema_prompt(self.wh)
        messages: List[Dict[str, str]] = [
            {
                "role": "system",
                "content": (
                    "You are a SQLite SQL expert for the Olist e-commerce warehouse.\n"
                    "Return ONLY a single valid read-only SELECT/WITH SQLite query inside ```sql ... ```.\n"
                    f"Available tables & views:\n{schema_ctx}"
                ),
            },
            {"role": "user", "content": question},
        ]

        last_err = ""
        for idx in range(1, max_retries + 1):
            raw = llm_caller(messages)
            sql = _extract_sql(raw)
            try:
                res = self.wh.execute_sandbox_query(sql, limit=limit)
                attempts.append({"attempt": idx, "sql": sql, "status": "ok"})
                return {
                    "mode": "deepseek_nl2sql",
                    "question": question,
                    "sql": sql,
                    "healed": idx > 1,
                    "attempts": attempts,
                    "result": res,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
            except SQLSandboxError as exc:
                last_err = str(exc)
                attempts.append({"attempt": idx, "sql": sql, "status": "error", "error": last_err})
                messages.append({"role": "assistant", "content": f"```sql\n{sql}\n```"})
                messages.append({
                    "role": "user",
                    "content": (
                        f"Execution failed with error: {last_err}\n"
                        "Fix the column/table names or SQLite syntax using ONLY the schema above. "
                        "Return ONLY the corrected read-only SELECT/WITH SQL."
                    ),
                })

        return {
            "mode": "deepseek_nl2sql_failed",
            "question": question,
            "sql": attempts[-1]["sql"] if attempts else "",
            "healed": False,
            "attempts": attempts,
            "error": last_err,
            "result": None,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
