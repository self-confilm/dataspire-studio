"""GMV Variance Decomposition & Category Mix Attribution Engine (LMDI / Oaxaca-style)."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd

from engine.warehouse import Warehouse


def compute_gmv_attribution(
    wh: Warehouse,
    base_month: str = "2017-10",
    target_month: str = "2017-11",
) -> Dict[str, Any]:
    """Decompose GMV delta between two months into Order Volume Effect, AOV Effect, and Category Contributors."""
    df = wh.query_df(
        """
        SELECT
            order_month,
            primary_category AS category,
            COUNT(*) AS orders,
            SUM(payment_total) AS gmv
        FROM dwd_order_fact
        WHERE order_month IN (?, ?)
          AND order_status NOT IN ('canceled', 'unavailable')
        GROUP BY order_month, primary_category
        """,
        (base_month, target_month),
    )
    if df.empty:
        return {"base_month": base_month, "target_month": target_month, "error": "No data for selected months"}

    p0 = df[df["order_month"] == base_month]
    p1 = df[df["order_month"] == target_month]

    v0, g0 = int(p0["orders"].sum()), float(p0["gmv"].sum())
    v1, g1 = int(p1["orders"].sum()), float(p1["gmv"].sum())
    aov0 = g0 / max(v0, 1)
    aov1 = g1 / max(v1, 1)
    total_delta = g1 - g0

    # Exact symmetric Shapley decomposition of GMV = Volume * AOV
    volume_effect = (v1 - v0) * 0.5 * (aov0 + aov1)
    aov_effect = (aov1 - aov0) * 0.5 * (v0 + v1)

    # Category-level contribution bridge
    merged = pd.merge(
        p0[["category", "orders", "gmv"]],
        p1[["category", "orders", "gmv"]],
        on="category",
        how="outer",
        suffixes=("_base", "_target"),
    ).fillna(0.0)
    merged["gmv_delta"] = merged["gmv_target"] - merged["gmv_base"]
    merged["order_delta"] = merged["orders_target"] - merged["orders_base"]
    merged["contrib_pct"] = (
        merged["gmv_delta"] * 100.0 / (abs(total_delta) if abs(total_delta) > 1e-6 else 1.0)
    )

    top_positive = merged.sort_values("gmv_delta", ascending=False).head(8)
    top_negative = merged.sort_values("gmv_delta", ascending=True).head(5)

    def _fmt(sub: pd.DataFrame) -> List[Dict[str, Any]]:
        return [
            {
                "category": str(r["category"]),
                "base_gmv": round(float(r["gmv_base"]), 2),
                "target_gmv": round(float(r["gmv_target"]), 2),
                "gmv_delta": round(float(r["gmv_delta"]), 2),
                "order_delta": int(r["order_delta"]),
                "contribution_pct": round(float(r["contrib_pct"]), 2),
            }
            for _, r in sub.iterrows()
        ]

    return {
        "base_month": base_month,
        "target_month": target_month,
        "summary": {
            "base_gmv": round(g0, 2),
            "target_gmv": round(g1, 2),
            "total_delta": round(total_delta, 2),
            "growth_pct": round(total_delta * 100.0 / max(g0, 1e-6), 2),
            "base_orders": v0,
            "target_orders": v1,
            "base_aov": round(aov0, 2),
            "target_aov": round(aov1, 2),
            "volume_effect_brl": round(volume_effect, 2),
            "aov_effect_brl": round(aov_effect, 2),
            "volume_share_pct": round(volume_effect * 100.0 / (total_delta if abs(total_delta) > 1e-6 else 1.0), 2),
            "aov_share_pct": round(aov_effect * 100.0 / (total_delta if abs(total_delta) > 1e-6 else 1.0), 2),
        },
        "top_positive_categories": _fmt(top_positive),
        "top_negative_categories": _fmt(top_negative),
    }
