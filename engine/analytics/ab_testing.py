"""Frequentist & Bayesian A/B Testing Evaluation and ROI Decision Engine."""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
from scipy import stats

from engine.protocol import ABTestRequest


def evaluate_ab_test(req: ABTestRequest) -> Dict[str, Any]:
    """Run two-proportion Z-test, Bayesian Beta-Binomial probability-to-beat, power & net ROI."""
    n_c, x_c = req.control_visitors, min(req.control_conversions, req.control_visitors)
    n_v, x_v = req.variant_visitors, min(req.variant_conversions, req.variant_visitors)

    p_c = x_c / n_c
    p_v = x_v / n_v
    abs_lift = p_v - p_c
    rel_lift = abs_lift / max(p_c, 1e-9)

    # Pooled two-proportion Z-test
    p_pool = (x_c + x_v) / (n_c + n_v)
    se_pool = np.sqrt(max(p_pool * (1.0 - p_pool) * (1.0 / n_c + 1.0 / n_v), 1e-12))
    z_stat = abs_lift / se_pool
    p_value = float(2.0 * (1.0 - stats.norm.cdf(abs(z_stat))))

    # Unpooled 95% CI for difference
    se_diff = np.sqrt(max(p_c * (1.0 - p_c) / n_c + p_v * (1.0 - p_v) / n_v, 1e-12))
    z_crit = float(stats.norm.ppf(1.0 - req.alpha / 2.0))
    ci_low = abs_lift - z_crit * se_diff
    ci_high = abs_lift + z_crit * se_diff

    # Post-hoc statistical power
    power = float(
        1.0 - stats.norm.cdf(z_crit - abs(abs_lift) / se_diff)
        + stats.norm.cdf(-z_crit - abs(abs_lift) / se_diff)
    )

    # Bayesian Beta(1 + x, 1 + n - x) Monte Carlo probability B > A
    rng = np.random.default_rng(42)
    draws_c = rng.beta(1 + x_c, 1 + n_c - x_c, size=25000)
    draws_v = rng.beta(1 + x_v, 1 + n_v - x_v, size=25000)
    prob_variant_better = float(np.mean(draws_v > draws_c))
    expected_loss_if_ship = float(np.mean(np.maximum(draws_c - draws_v, 0.0)))

    # Revenue per visitor (RPV) & net incremental ROI
    rpv_c = p_c * req.control_avg_order_value
    rpv_v = p_v * (req.variant_avg_order_value - req.subsidy_cost_per_order)
    rpv_delta = rpv_v - rpv_c
    projected_100k_net_brl = rpv_delta * 100_000.0

    # Required sample size per arm for 80% power at observed lift
    if abs(abs_lift) > 1e-4:
        z_beta = float(stats.norm.ppf(0.80))
        req_n = int(
            np.ceil(
                ((z_crit * np.sqrt(2 * p_pool * (1 - p_pool)) + z_beta * np.sqrt(p_c * (1 - p_c) + p_v * (1 - p_v)))
                 / abs(abs_lift)) ** 2
            )
        )
    else:
        req_n = 999999

    significant = p_value < req.alpha
    if significant and rpv_delta > 0:
        verdict = "SHIP_VARIANT"
        verdict_cn = "建议全量上线实验组（统计显著且单访客净收益为正）"
    elif significant and rpv_delta <= 0:
        verdict = "REJECT_NEGATIVE_ROI"
        verdict_cn = "转化率有变化但补贴后单访客净收益为负，不建议全量"
    else:
        verdict = "KEEP_RUNNING_OR_HOLD"
        verdict_cn = "尚未达到统计显著性，建议继续扩样或保持对照组"

    return {
        "control_rate_pct": round(p_c * 100.0, 3),
        "variant_rate_pct": round(p_v * 100.0, 3),
        "absolute_lift_pp": round(abs_lift * 100.0, 3),
        "relative_lift_pct": round(rel_lift * 100.0, 2),
        "z_stat": round(float(z_stat), 3),
        "p_value": round(p_value, 6),
        "significant": significant,
        "ci_95_pp": [round(ci_low * 100.0, 3), round(ci_high * 100.0, 3)],
        "statistical_power_pct": round(min(max(power, 0.0), 1.0) * 100.0, 2),
        "bayesian_prob_variant_better_pct": round(prob_variant_better * 100.0, 2),
        "bayesian_expected_loss_pp": round(expected_loss_if_ship * 100.0, 4),
        "rpv_control_brl": round(rpv_c, 2),
        "rpv_variant_net_brl": round(rpv_v, 2),
        "rpv_delta_brl": round(rpv_delta, 2),
        "projected_100k_visitors_net_brl": round(projected_100k_net_brl, 2),
        "required_sample_per_arm_80pct_power": req_n,
        "verdict": verdict,
        "verdict_cn": verdict_cn,
    }
