"""Fulfillment Funnel & Logistics SLA Delay Attribution Engine."""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from scipy import stats

from engine.warehouse import Warehouse


def compute_funnel_and_sla(wh: Warehouse) -> Dict[str, Any]:
    """Compute 6-stage fulfillment funnel, delay-vs-NPS curve, and statistical SLA attribution."""
    funnel_row = wh.query_records("SELECT * FROM vw_fulfillment_funnel")[0]
    total = max(int(funnel_row["stage_created"]), 1)

    stage_defs = [
        ("stage_created", "1. 订单创建 (Created)"),
        ("stage_approved", "2. 支付审核通过 (Approved)"),
        ("stage_shipped", "3. 交运揽收 (Handed to Carrier)"),
        ("stage_delivered", "4. 客户签收 (Delivered)"),
        ("stage_on_time", "5. 准时达 (On-Time SLA)"),
        ("stage_satisfied", "6. 4-5星好评 (Satisfied)"),
    ]
    funnel: List[Dict[str, Any]] = []
    prev_cnt = total
    for key, label in stage_defs:
        cnt = int(funnel_row[key])
        funnel.append({
            "stage": key,
            "label": label,
            "count": cnt,
            "conversion_from_start_pct": round(cnt * 100.0 / total, 2),
            "step_conversion_pct": round(cnt * 100.0 / max(prev_cnt, 1), 2),
            "drop_off_count": max(0, prev_cnt - cnt),
        })
        prev_cnt = cnt

    delay_curve = wh.query_records("SELECT * FROM vw_review_delay_curve")

    # Statistical significance test: On-Time vs Delayed review score & low-review odds ratio
    sample_df = wh.query_df(
        """
        SELECT is_delayed, review_score, is_low_review, delay_days, delivery_days, is_same_state
        FROM dwd_order_fact
        WHERE order_status = 'delivered' AND review_score IS NOT NULL AND delay_days IS NOT NULL
        """
    )
    on_time = sample_df[sample_df["is_delayed"] == 0]
    delayed = sample_df[sample_df["is_delayed"] == 1]

    t_stat, p_val = stats.ttest_ind(
        on_time["review_score"].to_numpy(),
        delayed["review_score"].to_numpy(),
        equal_var=False,
    )
    on_time_low = float(on_time["is_low_review"].mean())
    delayed_low = float(delayed["is_low_review"].mean())
    risk_multiplier = round(delayed_low / max(on_time_low, 1e-6), 2)

    # Pearson correlation between delay_days (capped [-20, 30]) and review_score
    clipped_delay = np.clip(sample_df["delay_days"].to_numpy(), -20, 30)
    corr_r, corr_p = stats.pearsonr(clipped_delay, sample_df["review_score"].to_numpy())

    state_sla = wh.query_records(
        """
        SELECT state, order_count, gmv, avg_delivery_days, delay_rate_pct,
               same_state_fulfillment_pct, avg_review_score
        FROM dws_state_logistics
        ORDER BY gmv DESC
        LIMIT 12
        """
    )

    return {
        "funnel": funnel,
        "delay_curve": delay_curve,
        "sla_statistical_test": {
            "on_time_orders": int(len(on_time)),
            "delayed_orders": int(len(delayed)),
            "on_time_avg_review": round(float(on_time["review_score"].mean()), 3),
            "delayed_avg_review": round(float(delayed["review_score"].mean()), 3),
            "review_drop_points": round(float(on_time["review_score"].mean() - delayed["review_score"].mean()), 3),
            "on_time_low_review_pct": round(on_time_low * 100.0, 2),
            "delayed_low_review_pct": round(delayed_low * 100.0, 2),
            "low_review_risk_multiplier": risk_multiplier,
            "welch_t_stat": round(float(t_stat), 2),
            "p_value": float(f"{p_val:.3e}"),
            "delay_review_pearson_r": round(float(corr_r), 4),
        },
        "top_states_sla": state_sla,
    }
