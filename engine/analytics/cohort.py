"""Monthly Cohort Retention Matrix & Cumulative LTV Curve Engine."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd

from engine.warehouse import Warehouse


def compute_cohort_retention(wh: Warehouse, max_months: int = 12) -> Dict[str, Any]:
    """Build monthly acquisition cohort retention rates and cumulative LTV progression."""
    df = wh.query_df(
        """
        SELECT
            f.customer_unique_id,
            p.cohort_month,
            f.order_month,
            f.payment_total
        FROM dwd_order_fact f
        JOIN dws_customer_profile p ON f.customer_unique_id = p.customer_unique_id
        WHERE f.order_status NOT IN ('canceled', 'unavailable')
          AND p.cohort_month >= '2017-01'
          AND p.cohort_month <= '2018-06'
        """
    )
    if df.empty:
        return {"cohorts": [], "summary": {}}

    # Convert YYYY-MM to integer month index
    def _ym_to_int(s: pd.Series) -> pd.Series:
        parts = s.str.split("-", expand=True)
        return parts[0].astype(int) * 12 + parts[1].astype(int)

    df["period_offset"] = _ym_to_int(df["order_month"]) - _ym_to_int(df["cohort_month"])
    df = df[(df["period_offset"] >= 0) & (df["period_offset"] <= max_months)]

    cohort_sizes = (
        df[df["period_offset"] == 0]
        .groupby("cohort_month")["customer_unique_id"]
        .nunique()
    )
    # Keep meaningful cohorts (>= 500 users)
    valid_cohorts = cohort_sizes[cohort_sizes >= 500].index.tolist()
    df = df[df["cohort_month"].isin(valid_cohorts)]

    active_pivot = (
        df.groupby(["cohort_month", "period_offset"])["customer_unique_id"]
        .nunique()
        .unstack(fill_value=0)
    )
    rev_pivot = (
        df.groupby(["cohort_month", "period_offset"])["payment_total"]
        .sum()
        .unstack(fill_value=0.0)
    )

    cohorts: List[Dict[str, Any]] = []
    m1_rates: List[float] = []
    m3_rates: List[float] = []

    for cohort in sorted(active_pivot.index):
        base = int(active_pivot.loc[cohort, 0])
        if base <= 0:
            continue
        retention: Dict[str, float] = {}
        cum_ltv: Dict[str, float] = {}
        running_rev = 0.0
        for m in range(max_months + 1):
            if m in active_pivot.columns:
                rate = round(float(active_pivot.loc[cohort, m]) * 100.0 / base, 2)
                running_rev += float(rev_pivot.loc[cohort, m])
                retention[f"M{m}"] = rate
                cum_ltv[f"M{m}"] = round(running_rev / base, 2)
                if m == 1 and rate > 0:
                    m1_rates.append(rate)
                if m == 3 and rate > 0:
                    m3_rates.append(rate)
        cohorts.append({
            "cohort_month": cohort,
            "cohort_size": base,
            "retention_pct": retention,
            "cumulative_ltv": cum_ltv,
        })

    return {
        "max_months": max_months,
        "cohort_count": len(cohorts),
        "summary": {
            "avg_m1_retention_pct": round(sum(m1_rates) / max(len(m1_rates), 1), 2),
            "avg_m3_retention_pct": round(sum(m3_rates) / max(len(m3_rates), 1), 2),
            "total_tracked_users": int(sum(c["cohort_size"] for c in cohorts)),
        },
        "cohorts": cohorts,
    }
