"""Price elasticity of demand via two-way fixed-effects log-log regression.

log(units_{p,m}) = beta * log(price_{p,m}) + alpha_p + gamma_m + e

Identification comes from within-product price changes over time (product FE remove level
differences, month FE remove seasonality/marketplace growth). Standard errors are clustered by
product. Prices are not randomized, so estimates are descriptive (endogeneity caveat).
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd

from engine.warehouse import Warehouse


def _two_way_demean(df: pd.DataFrame, cols: List[str], a: str, b: str, iters: int = 30) -> pd.DataFrame:
    out = df[cols].copy()
    for _ in range(iters):
        out = out - out.groupby(df[a]).transform("mean")
        out = out - out.groupby(df[b]).transform("mean")
    return out


def _fe_slope(df: pd.DataFrame) -> Dict[str, float]:
    d = _two_way_demean(df, ["ly", "lp"], "product_id", "month")
    x, y = d["lp"].to_numpy(), d["ly"].to_numpy()
    sxx = float(np.sum(x * x))
    if sxx <= 1e-9:
        return {}
    beta = float(np.sum(x * y) / sxx)
    resid = y - beta * x
    # Cluster-robust (by product) variance of the slope.
    score = pd.Series(x * resid).groupby(df["product_id"].to_numpy()).sum().to_numpy()
    g = len(score)
    n = len(x)
    corr = (g / max(g - 1, 1)) * ((n - 1) / max(n - 2, 1))
    se = float(np.sqrt(corr * np.sum(score ** 2)) / sxx)
    return {"elasticity": round(beta, 3), "std_error": round(se, 3),
            "ci95": [round(beta - 1.96 * se, 3), round(beta + 1.96 * se, 3)],
            "products": int(g), "observations": int(n)}


def compute_price_elasticity(wh: Warehouse, min_months: int = 3, top_categories: int = 10) -> Dict[str, Any]:
    raw = wh.query_df(
        """
        SELECT product_id, category, order_month AS month, COUNT(*) AS units, AVG(price) AS price
        FROM dwd_item_fact
        WHERE order_status NOT IN ('canceled', 'unavailable') AND price > 0
          AND order_month BETWEEN '2017-01' AND '2018-08'
        GROUP BY product_id, category, order_month
        """
    )
    stats = raw.groupby("product_id").agg(n=("month", "nunique"), cv=("price", lambda s: s.std() / s.mean() if s.mean() else 0))
    eligible = stats[(stats["n"] >= min_months) & (stats["cv"] > 0.02)].index
    df = raw[raw["product_id"].isin(eligible)].copy()
    df["ly"] = np.log(df["units"])
    df["lp"] = np.log(df["price"])

    pooled = _fe_slope(df)
    by_cat: List[Dict[str, Any]] = []
    for cat, sub in df.groupby("category"):
        if sub["product_id"].nunique() < 25:
            continue
        res = _fe_slope(sub)
        if res:
            res["category"] = cat
            by_cat.append(res)
    by_cat.sort(key=lambda r: -r["observations"])
    return {
        "method": "two-way FE (product, month) log-log OLS, product-clustered SE",
        "eligible_products": int(len(eligible)),
        "pooled": pooled,
        "by_category": by_cat[:top_categories],
        "notes": [
            "Only products sold in >=3 months with >2% price variation are used.",
            "Observational prices: interpret as association, not a randomized causal elasticity.",
        ],
    }
