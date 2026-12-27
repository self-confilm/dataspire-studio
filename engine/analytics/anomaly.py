"""Time-Series Anomaly Detection Engine (Rolling Z-Score + EWMA + Root-Cause Drilldown)."""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd

from engine.warehouse import Warehouse


def detect_daily_anomalies(
    wh: Warehouse,
    metric: str = "gmv",
    window: int = 21,
    z_threshold: float = 2.8,
) -> Dict[str, Any]:
    """Detect statistical spikes/drops in daily GMV, order_count, or delay_rate_pct with root-cause attribution."""
    allowed_metrics = {"gmv", "order_count", "delay_rate_pct", "aov", "low_review_rate_pct"}
    if metric not in allowed_metrics:
        metric = "gmv"

    df = wh.query_df(
        f"""
        SELECT order_date, order_count, gmv, aov, delay_rate_pct, low_review_rate_pct, avg_review_score
        FROM dws_daily_gmv
        WHERE order_date >= '2017-01-15' AND order_date <= '2018-08-25'
        ORDER BY order_date
        """
    )
    if len(df) < window + 5:
        return {"metric": metric, "anomalies": [], "series": []}

    s = df[metric].astype(float)
    rolling_mean = s.rolling(window=window, min_periods=7).mean()
    rolling_std = s.rolling(window=window, min_periods=7).std().replace(0, np.nan)
    ewma = s.ewm(span=14, adjust=False).mean()
    z_score = ((s - rolling_mean) / rolling_std).fillna(0.0)

    df["rolling_mean"] = rolling_mean.fillna(s).round(2)
    df["ewma"] = ewma.round(2)
    df["upper_band"] = (rolling_mean + z_threshold * rolling_std).fillna(s).round(2)
    df["lower_band"] = (rolling_mean - z_threshold * rolling_std).clip(lower=0).fillna(0).round(2)
    df["z_score"] = z_score.round(2)
    df["is_anomaly"] = df["z_score"].abs() >= z_threshold

    anomaly_rows = df[df["is_anomaly"]].sort_values("z_score", key=lambda x: x.abs(), ascending=False).head(15)

    anomalies: List[Dict[str, Any]] = []
    for _, row in anomaly_rows.iterrows():
        dt = row["order_date"]
        # Root-cause drilldown: top 3 contributing categories on that anomaly date
        top_cats = wh.query_records(
            """
            SELECT primary_category AS category, COUNT(*) AS orders, ROUND(SUM(payment_total), 2) AS gmv
            FROM dwd_order_fact
            WHERE order_date = ?
            GROUP BY primary_category
            ORDER BY gmv DESC
            LIMIT 3
            """,
            (dt,),
        )
        direction = "SPIKE" if float(row["z_score"]) > 0 else "DROP"
        anomalies.append({
            "date": dt,
            "direction": direction,
            "value": round(float(row[metric]), 2),
            "expected": round(float(row["rolling_mean"]), 2),
            "z_score": float(row["z_score"]),
            "order_count": int(row["order_count"]),
            "gmv": round(float(row["gmv"]), 2),
            "delay_rate_pct": round(float(row["delay_rate_pct"] or 0), 2),
            "top_drivers": top_cats,
        })

    series = [
        {
            "date": r["order_date"],
            "value": round(float(r[metric]), 2),
            "ewma": float(r["ewma"]),
            "upper_band": float(r["upper_band"]),
            "lower_band": float(r["lower_band"]),
            "z_score": float(r["z_score"]),
            "is_anomaly": bool(r["is_anomaly"]),
        }
        for _, r in df.iterrows()
    ]

    return {
        "metric": metric,
        "window_days": window,
        "z_threshold": z_threshold,
        "total_days": len(df),
        "anomaly_count": int(df["is_anomaly"].sum()),
        "anomalies": anomalies,
        "series": series,
    }
