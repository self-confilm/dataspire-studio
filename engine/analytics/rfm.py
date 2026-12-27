"""RFM Customer Segmentation & K-Means Behavioral Clustering Engine."""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from engine.warehouse import Warehouse


def compute_rfm_segmentation(wh: Warehouse, n_clusters: int = 5) -> Dict[str, Any]:
    """Compute quantile RFM scores + K-Means customer personas on DWS customer profile."""
    df = wh.query_df(
        """
        SELECT
            customer_unique_id,
            customer_state,
            recency_days,
            frequency,
            monetary,
            avg_order_value,
            avg_delivery_days,
            delayed_orders,
            avg_review_score,
            is_repeat_buyer
        FROM dws_customer_profile
        WHERE monetary > 0 AND recency_days IS NOT NULL
        """
    )
    if df.empty:
        return {"total_customers": 0, "segments": [], "silhouette_score": 0.0}

    # Log-transform skewed monetary & frequency for clustering
    features = pd.DataFrame({
        "recency": np.log1p(df["recency_days"].clip(lower=0)),
        "frequency": np.log1p(df["frequency"].clip(lower=1)),
        "monetary": np.log1p(df["monetary"].clip(lower=0)),
    })
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(features)

    k = min(max(3, n_clusters), len(df))
    km = KMeans(n_clusters=k, random_state=42, n_init=10)
    labels = km.fit_predict(X_scaled)
    df["cluster_id"] = labels

    # Subsample for fast exact silhouette computation on ~95K customers
    sample_n = min(5000, len(df))
    sil = float(silhouette_score(X_scaled, labels, sample_size=sample_n, random_state=42))

    # Rank clusters by composite business value (high monetary, high frequency, low recency)
    cluster_stats = df.groupby("cluster_id").agg(
        customers=("customer_unique_id", "count"),
        total_gmv=("monetary", "sum"),
        avg_recency=("recency_days", "mean"),
        avg_frequency=("frequency", "mean"),
        avg_monetary=("monetary", "mean"),
        avg_review=("avg_review_score", "mean"),
        repeat_rate=("is_repeat_buyer", "mean"),
        delayed_rate=("delayed_orders", lambda s: (s > 0).mean()),
    ).reset_index()

    # Composite value score to assign deterministic business persona names
    norm_m = (cluster_stats["avg_monetary"] - cluster_stats["avg_monetary"].min()) / (
        float(np.ptp(cluster_stats["avg_monetary"].to_numpy())) + 1e-9
    )
    norm_f = (cluster_stats["avg_frequency"] - cluster_stats["avg_frequency"].min()) / (
        float(np.ptp(cluster_stats["avg_frequency"].to_numpy())) + 1e-9
    )
    norm_r = 1.0 - (cluster_stats["avg_recency"] - cluster_stats["avg_recency"].min()) / (
        float(np.ptp(cluster_stats["avg_recency"].to_numpy())) + 1e-9
    )
    cluster_stats["value_index"] = 0.45 * norm_m + 0.30 * norm_f + 0.25 * norm_r
    cluster_stats = cluster_stats.sort_values("value_index", ascending=False).reset_index(drop=True)

    persona_catalog = [
        ("Champions / 核心高价值", "高频或高客单近期活跃用户，优先提供 VIP 物流与专属权益"),
        ("Loyal & Growing / 潜力成长", "近期消费稳定、客单价中上，适合交叉销售与会员转化"),
        ("Promising Recent / 新近首购", "最近下单的新客群体，黄金 30 天内推送二单复购券"),
        ("At-Risk Value / 流失预警", "历史消费较高但久未复购，需定向召回并排查历史延迟体验"),
        ("Hibernating / 沉睡长尾", "长周期低频低额用户，低成本触达或大促节点批量唤醒"),
    ]

    total_cust = int(len(df))
    total_gmv = float(df["monetary"].sum())
    segments: List[Dict[str, Any]] = []

    for idx, row in cluster_stats.iterrows():
        p_name, p_action = persona_catalog[idx] if idx < len(persona_catalog) else (f"Segment {idx + 1}", "常规运营")
        segments.append({
            "segment_rank": int(idx + 1),
            "persona": p_name,
            "recommended_strategy": p_action,
            "customers": int(row["customers"]),
            "customer_share_pct": round(float(row["customers"]) * 100.0 / total_cust, 2),
            "total_gmv": round(float(row["total_gmv"]), 2),
            "gmv_share_pct": round(float(row["total_gmv"]) * 100.0 / max(total_gmv, 1e-9), 2),
            "avg_recency_days": round(float(row["avg_recency"]), 1),
            "avg_frequency": round(float(row["avg_frequency"]), 3),
            "avg_monetary": round(float(row["avg_monetary"]), 2),
            "avg_review_score": round(float(row["avg_review"]), 3) if pd.notna(row["avg_review"]) else None,
            "repeat_rate_pct": round(float(row["repeat_rate"]) * 100.0, 2),
            "delayed_experience_pct": round(float(row["delayed_rate"]) * 100.0, 2),
        })

    return {
        "total_customers": total_cust,
        "total_gmv": round(total_gmv, 2),
        "n_clusters": k,
        "silhouette_score": round(sil, 4),
        "segments": segments,
    }
