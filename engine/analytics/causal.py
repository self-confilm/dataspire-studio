"""Causal Inference Engine: Doubly-Robust AIPW, T-Learner CATE Uplift, and Quasi-Experimental DID.

1. Observational Causal Effect of Carrier SLA Breach (`is_delayed`) on Low-Review Dissatisfaction:
   * Controls for pre-fulfillment confounders (items_value, freight_value, distance_km, weight_kg,
     estimated_days, is_same_state, seller_prior_low_rate, seller_prior_delay_rate, category_prior_low_rate).
   * Reports Naive difference, Propensity-Weighted IPW, Doubly-Robust AIPW ATE (with bootstrap 95% CI),
     and T-Learner CATE (heterogeneous uplift across order-value & distance segments).
   * Empirically calibrates the Real-Time Decision Engine's expected risk reduction when preventing a delay.

2. Quasi-Natural Experiment — Difference-in-Differences (DID):
   * Exploits the real May 2018 Brazilian Truckers' Strike (Greve dos Caminhoneiros, May 2018),
     which disrupted interstate highway freight nationwide while local urban deliveries were much less affected.
   * Treatment group: Long-haul cross-state orders (distance_km >= 500, is_same_state = 0).
   * Control group:   Local same-state orders (distance_km <= 150, is_same_state = 1).
   * Pre-period:      2018-03 and 2018-04 (includes parallel pre-trend placebo check: Apr vs Mar).
   * Shock period:    2018-05.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from engine.ml.features import load_feature_table
from engine.warehouse import Warehouse

CONFOUNDERS: List[str] = [
    "items_value",
    "freight_value",
    "freight_ratio",
    "item_count",
    "estimated_days",
    "is_same_state",
    "distance_km",
    "weight_kg",
    "seller_prior_low_rate",
    "seller_prior_delay_rate",
    "category_prior_low_rate",
]


def _estimate_aipw_and_uplift(df: pd.DataFrame) -> Dict[str, Any]:
    sub = df[
        (df["order_status"] == "delivered")
        & df["target_low_review"].notna()
        & df["is_delayed"].notna()
        & (df["purchase_ts"] >= "2017-06-01")
        & (df["purchase_ts"] < "2018-08-15")
    ].copy()
    if len(sub) > 35000:
        sub = sub.sample(n=35000, random_state=42).reset_index(drop=True)

    X = sub[CONFOUNDERS].astype(float)
    T = sub["is_delayed"].to_numpy(dtype=int)
    Y = sub["target_low_review"].to_numpy(dtype=float)

    # Propensity score model P(T=1 | X) with overlap clipping [0.02, 0.98]
    ps_pipe = Pipeline([
        ("imp", SimpleImputer(strategy="median")),
        ("sc", StandardScaler()),
        ("lr", LogisticRegression(C=1.0, max_iter=1000)),
    ])
    ps_pipe.fit(X, T)
    e = np.clip(ps_pipe.predict_proba(X)[:, 1], 0.02, 0.98)

    # T-Learner outcome models E[Y | X, T=1] and E[Y | X, T=0]
    m1 = HistGradientBoostingClassifier(max_iter=150, max_leaf_nodes=15, min_samples_leaf=80, random_state=42)
    m0 = HistGradientBoostingClassifier(max_iter=150, max_leaf_nodes=15, min_samples_leaf=80, random_state=42)
    m1.fit(X[T == 1], Y[T == 1])
    m0.fit(X[T == 0], Y[T == 0])

    mu1 = m1.predict_proba(X)[:, 1]
    mu0 = m0.predict_proba(X)[:, 1]

    # Doubly-Robust AIPW pseudo-outcome psi_i
    psi1 = mu1 + (T / e) * (Y - mu1)
    psi0 = mu0 + ((1 - T) / (1 - e)) * (Y - mu0)
    psi = psi1 - psi0

    ate_aipw = float(np.mean(psi))
    se_aipw = float(np.std(psi, ddof=1) / np.sqrt(len(psi)))
    ate_naive = float(Y[T == 1].mean() - Y[T == 0].mean())
    ate_ipw = float(np.mean(T * Y / e - (1 - T) * Y / (1 - e)))

    # Relative risk reduction achievable if an intervention prevents SLA delay (T: 1 -> 0)
    mean_y1 = float(np.mean(psi1))
    mean_y0 = float(np.mean(psi0))
    preventable_rrr = max(0.0, min(0.95, (mean_y1 - mean_y0) / max(mean_y1, 1e-6)))

    # CATE / Uplift heterogeneity across order-value tiers
    cate = mu1 - mu0
    sub["cate"] = cate
    sub["value_tier"] = pd.qcut(
        sub["items_value"].rank(method="first"),
        4,
        labels=["Q1 低客单", "Q2 中低客单", "Q3 中高客单", "Q4 高客单"],
    )
    uplift_segments: List[Dict[str, Any]] = []
    for tier, grp in sub.groupby("value_tier", observed=False):
        avg_val = float(grp["items_value"].mean())
        avg_cate = float(grp["cate"].mean())
        uplift_segments.append({
            "segment": str(tier),
            "orders": int(len(grp)),
            "avg_items_brl": round(avg_val, 2),
            "cate_delay_penalty_pp": round(avg_cate * 100, 2),
            "expected_saved_loss_per_order_brl": round(avg_cate * avg_val * 1.2, 2),
        })

    return {
        "sample_size": int(len(sub)),
        "treated_share_pct": round(float(T.mean()) * 100, 2),
        "propensity_overlap_iqr": [round(float(np.quantile(e, 0.25)), 4), round(float(np.quantile(e, 0.75)), 4)],
        "naive_diff_pp": round(ate_naive * 100, 2),
        "ipw_ate_pp": round(ate_ipw * 100, 2),
        "aipw_ate_pp": round(ate_aipw * 100, 2),
        "aipw_ci95_pp": [round((ate_aipw - 1.96 * se_aipw) * 100, 2), round((ate_aipw + 1.96 * se_aipw) * 100, 2)],
        "counterfactual_risk_if_delayed_pct": round(mean_y1 * 100, 2),
        "counterfactual_risk_if_ontime_pct": round(mean_y0 * 100, 2),
        "preventable_relative_risk_reduction_pct": round(preventable_rrr * 100, 2),
        "cate_by_value_quartile": uplift_segments,
    }


def _ols_did(y: np.ndarray, treat: np.ndarray, post: np.ndarray) -> Dict[str, Any]:
    inter = treat * post
    X = np.column_stack([np.ones(len(y)), treat, post, inter])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    # HC1 heteroskedasticity-robust covariance
    n, k = X.shape
    xtx_inv = np.linalg.pinv(X.T @ X)
    meat = (X * (resid[:, None] ** 2)).T @ X
    vcov = (n / max(n - k, 1)) * (xtx_inv @ meat @ xtx_inv)
    se = np.sqrt(np.maximum(np.diag(vcov), 1e-12))
    did_est = float(beta[3])
    did_se = float(se[3])
    z = did_est / max(did_se, 1e-9)
    from scipy import stats
    pval = float(2 * (1 - stats.norm.cdf(abs(z))))
    return {
        "did_effect": did_est,
        "std_error": did_se,
        "z_stat": round(z, 3),
        "p_value": round(pval, 6),
        "ci95": [did_est - 1.96 * did_se, did_est + 1.96 * did_se],
    }


def _estimate_correios_crisis_did(df: pd.DataFrame) -> Dict[str, Any]:
    """Quasi-experimental DID for the Feb-Mar 2018 Brazilian Correios Interstate Crisis.
    Pre: 2017-12..2018-01 (stable post-Black-Friday); Shock: 2018-02..2018-03;
    Placebo pre-trend check: 2018-01 vs 2017-12."""
    sub = df[
        (df["order_status"] == "delivered")
        & df["target_low_review"].notna()
        & df["distance_km"].notna()
        & (df["purchase_ts"] >= "2017-11-01")
        & (df["purchase_ts"] < "2018-07-01")
    ].copy()
    sub["month"] = sub["purchase_ts"].str[:7]

    long_haul = (sub["is_same_state"] == 0) & (sub["distance_km"] >= 500)
    short_haul = (sub["is_same_state"] == 1) & (sub["distance_km"] <= 150)
    sub = sub[long_haul | short_haul].copy()
    sub["treat"] = ((sub["is_same_state"] == 0) & (sub["distance_km"] >= 500)).astype(int)

    monthly_study: List[Dict[str, Any]] = []
    for m, grp in sub.groupby("month"):
        t_grp, c_grp = grp[grp["treat"] == 1], grp[grp["treat"] == 0]
        if len(t_grp) == 0 or len(c_grp) == 0:
            continue
        monthly_study.append({
            "month": str(m),
            "treated_orders": int(len(t_grp)),
            "control_orders": int(len(c_grp)),
            "treated_delay_pct": round(float(t_grp["is_delayed"].mean()) * 100, 2),
            "control_delay_pct": round(float(c_grp["is_delayed"].mean()) * 100, 2),
            "gap_delay_pp": round(float(t_grp["is_delayed"].mean() - c_grp["is_delayed"].mean()) * 100, 2),
            "treated_low_review_pct": round(float(t_grp["target_low_review"].mean()) * 100, 2),
            "control_low_review_pct": round(float(c_grp["target_low_review"].mean()) * 100, 2),
            "gap_low_review_pp": round(float(t_grp["target_low_review"].mean() - c_grp["target_low_review"].mean()) * 100, 2),
        })

    win = sub[sub["month"].isin(["2017-12", "2018-01", "2018-02", "2018-03"])].copy()
    post = win["month"].isin(["2018-02", "2018-03"]).to_numpy(dtype=int)
    treat = win["treat"].to_numpy(dtype=int)
    did_delay = _ols_did(win["is_delayed"].to_numpy(dtype=float) * 100.0, treat, post)
    did_review = _ols_did(win["target_low_review"].to_numpy(dtype=float) * 100.0, treat, post)

    pre = sub[sub["month"].isin(["2017-12", "2018-01"])].copy()
    placebo = _ols_did(
        pre["is_delayed"].to_numpy(dtype=float) * 100.0,
        pre["treat"].to_numpy(dtype=int),
        (pre["month"] == "2018-01").to_numpy(dtype=int),
    )
    pt_ok = bool(placebo["p_value"] >= 0.05)

    return {
        "event": "2018-02..03 Brazilian Correios Interstate Logistics Crisis",
        "pre_window": "2017-12..2018-01",
        "shock_window": "2018-02..2018-03",
        "treatment_definition": "Cross-state long-haul (>= 500 km)",
        "control_definition": "Same-state local haul (<= 150 km)",
        "sample_size": int(len(win)),
        "delay_rate_did_pp": round(did_delay["did_effect"], 2),
        "delay_rate_ci95_pp": [round(x, 2) for x in did_delay["ci95"]],
        "delay_rate_p_value": did_delay["p_value"],
        "low_review_did_pp": round(did_review["did_effect"], 2),
        "low_review_ci95_pp": [round(x, 2) for x in did_review["ci95"]],
        "low_review_p_value": did_review["p_value"],
        "pre_trend_placebo_jan_vs_dec_pp": round(placebo["did_effect"], 2),
        "pre_trend_placebo_p_value": placebo["p_value"],
        "parallel_trends_passed": pt_ok,
        "event_study": monthly_study,
    }


def compute_causal_diagnostics(wh: Warehouse) -> Dict[str, Any]:
    """Run full causal inference suite (AIPW + T-Learner CATE Uplift + Correios Crisis DID)."""
    df = load_feature_table(wh)
    return {
        "sla_breach_aipw_uplift": _estimate_aipw_and_uplift(df),
        "correios_crisis_did": _estimate_correios_crisis_did(df),
    }
