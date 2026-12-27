"""Point-in-time (leakage-free) feature store for order-level risk modeling.

Every historical aggregate attached to an order is computed ONLY from information that was
observable strictly before that order's purchase timestamp:

* seller / category / customer / state review history uses `review_creation_date` as the event
  time (a review cannot influence a prediction before it exists);
* customer order history uses prior purchase timestamps;
* static attributes (price, freight, estimated delivery date, product metadata, geo distance)
  are all known at checkout.

The previous v2 model used full-period seller scorecards and full-period repeat-buyer flags,
both of which contain the target order's own outcome (label leakage). This module replaces them.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from engine.warehouse import Warehouse

logger = logging.getLogger("dataspire.features")

FEATURE_TABLE = "ml_order_features"

NUMERIC_FEATURES: List[str] = [
    "items_value",
    "freight_value",
    "freight_ratio",
    "item_count",
    "distinct_sellers",
    "installments",
    "estimated_days",
    "is_same_state",
    "distance_km",
    "weight_kg",
    "photos_qty",
    "description_len",
    "purchase_hour",
    "purchase_dow",
    "is_boleto",
    "seller_prior_orders_log",
    "seller_prior_low_rate",
    "seller_prior_delay_rate",
    "category_prior_low_rate",
    "state_prior_delay_rate",
    "customer_prior_orders",
    "customer_prior_low_rate",
]

# Smoothing strength (pseudo-observations) for Bayesian-shrunk historical rates.
SMOOTHING_ALPHA = 20.0


def _haversine_km(lat1, lng1, lat2, lng2) -> np.ndarray:
    r = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = p2 - p1
    dlmb = np.radians(lng2) - np.radians(lng1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlmb / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _load_base_frame(wh: Warehouse) -> pd.DataFrame:
    df = wh.query_df(
        """
        SELECT
            f.order_id,
            f.order_purchase_timestamp AS purchase_ts,
            f.customer_unique_id,
            COALESCE(f.primary_seller_id, '__none__') AS seller_id,
            COALESCE(f.primary_category, 'other') AS category,
            COALESCE(f.customer_state, '__') AS customer_state,
            f.order_status,
            f.items_gmv AS items_value,
            f.freight_total AS freight_value,
            f.payment_total,
            f.item_count,
            f.distinct_sellers,
            f.max_installments AS installments,
            f.primary_payment_type,
            f.estimated_days,
            f.is_same_state,
            f.primary_product_weight_g,
            f.is_delayed,
            f.delivery_days,
            f.review_score,
            f.is_low_review,
            r.review_creation_date,
            p.product_photos_qty AS photos_qty,
            p.product_description_lenght AS description_len,
            gc.geolocation_lat AS c_lat, gc.geolocation_lng AS c_lng,
            gs.geolocation_lat AS s_lat, gs.geolocation_lng AS s_lng
        FROM dwd_order_fact f
        LEFT JOIN (
            SELECT order_id, MIN(review_creation_date) AS review_creation_date
            FROM ods_order_reviews GROUP BY order_id
        ) r ON f.order_id = r.order_id
        LEFT JOIN ods_customers c ON f.customer_id = c.customer_id
        LEFT JOIN ods_geolocation gc ON c.customer_zip_code_prefix = gc.geolocation_zip_code_prefix
        LEFT JOIN ods_sellers s ON f.primary_seller_id = s.seller_id
        LEFT JOIN ods_geolocation gs ON s.seller_zip_code_prefix = gs.geolocation_zip_code_prefix
        LEFT JOIN ods_products p ON f.primary_product_id = p.product_id
        """
    )
    df["purchase_ts"] = pd.to_datetime(df["purchase_ts"], errors="coerce")
    df["review_creation_date"] = pd.to_datetime(df["review_creation_date"], errors="coerce")
    df = df.dropna(subset=["purchase_ts"]).reset_index(drop=True)
    return df


def _point_in_time_rates(
    left: pd.DataFrame,
    events: pd.DataFrame,
    key: str,
    value_cols: Dict[str, float],
    prefix: str,
) -> pd.DataFrame:
    """Attach smoothed historical rates using only events strictly before each left row's purchase_ts.

    `events` must contain columns [key, 'event_ts', *value_cols]. `value_cols` maps a binary
    outcome column to its global prior rate used for Bayesian shrinkage.
    """
    ev = events[[key, "event_ts", *value_cols.keys()]].dropna(subset=["event_ts"]).copy()
    ev = ev.sort_values("event_ts", kind="mergesort")
    grp = ev.groupby(key, sort=False)
    ev[f"{prefix}_n"] = grp.cumcount() + 1
    for col in value_cols:
        ev[f"{prefix}_{col}_sum"] = grp[col].cumsum()
    keep = [key, "event_ts", f"{prefix}_n", *[f"{prefix}_{c}_sum" for c in value_cols]]
    ev = ev[keep]

    lf = left[["_row", key, "purchase_ts"]].sort_values("purchase_ts", kind="mergesort")
    merged = pd.merge_asof(
        lf,
        ev,
        left_on="purchase_ts",
        right_on="event_ts",
        by=key,
        direction="backward",
        allow_exact_matches=False,
    )
    merged[f"{prefix}_n"] = merged[f"{prefix}_n"].fillna(0.0)
    out = pd.DataFrame({"_row": merged["_row"], f"{prefix}_n": merged[f"{prefix}_n"]})
    for col, prior in value_cols.items():
        s = merged[f"{prefix}_{col}_sum"].fillna(0.0)
        out[f"{prefix}_{col}_rate"] = (s + SMOOTHING_ALPHA * prior) / (merged[f"{prefix}_n"] + SMOOTHING_ALPHA)
    return out.sort_values("_row").reset_index(drop=True)


def build_feature_frame(wh: Warehouse, prior_cutoff: str = "2018-01-01") -> pd.DataFrame:
    """Build the full leakage-free order feature frame (one row per order)."""
    df = _load_base_frame(wh)
    df["_row"] = np.arange(len(df))

    # Global priors estimated on the training window only (no test-period information).
    train_mask = (df["purchase_ts"] < pd.Timestamp(prior_cutoff)) & df["review_score"].notna()
    prior_low = float(df.loc[train_mask, "is_low_review"].mean())
    delivered_train = train_mask & (df["order_status"] == "delivered")
    prior_delay = float(df.loc[delivered_train, "is_delayed"].mean())

    reviewed = df[df["review_creation_date"].notna()].copy()
    reviewed["event_ts"] = reviewed["review_creation_date"]
    reviewed["low"] = reviewed["is_low_review"].astype(float)
    reviewed["delayed"] = np.where(reviewed["order_status"] == "delivered", reviewed["is_delayed"], 0).astype(float)

    seller = _point_in_time_rates(df, reviewed, "seller_id", {"low": prior_low, "delayed": prior_delay}, "seller")
    category = _point_in_time_rates(df, reviewed, "category", {"low": prior_low}, "cat")
    state = _point_in_time_rates(df, reviewed, "customer_state", {"delayed": prior_delay}, "state")
    customer_rev = _point_in_time_rates(df, reviewed, "customer_unique_id", {"low": prior_low}, "cust")

    df = df.sort_values("_row").reset_index(drop=True)
    df["seller_prior_orders_log"] = np.log1p(seller["seller_n"].to_numpy())
    df["seller_prior_low_rate"] = seller["seller_low_rate"].to_numpy()
    df["seller_prior_delay_rate"] = seller["seller_delayed_rate"].to_numpy()
    df["category_prior_low_rate"] = category["cat_low_rate"].to_numpy()
    df["state_prior_delay_rate"] = state["state_delayed_rate"].to_numpy()
    df["customer_prior_low_rate"] = customer_rev["cust_low_rate"].to_numpy()

    # Prior purchases by the same customer (strictly earlier purchase timestamps).
    order_sorted = df.sort_values(["customer_unique_id", "purchase_ts"], kind="mergesort")
    order_sorted["customer_prior_orders"] = order_sorted.groupby("customer_unique_id").cumcount()
    df["customer_prior_orders"] = order_sorted.sort_values("_row")["customer_prior_orders"].to_numpy()

    df["distance_km"] = _haversine_km(df["c_lat"], df["c_lng"], df["s_lat"], df["s_lng"])
    df["freight_ratio"] = df["freight_value"] / df["items_value"].where(df["items_value"] > 0)
    df["weight_kg"] = df["primary_product_weight_g"] / 1000.0
    df["purchase_hour"] = df["purchase_ts"].dt.hour
    df["purchase_dow"] = df["purchase_ts"].dt.dayofweek
    df["is_boleto"] = (df["primary_payment_type"] == "boleto").astype(int)

    for col in NUMERIC_FEATURES:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["target_low_review"] = df["is_low_review"].astype(float)
    df.loc[df["review_score"].isna(), "target_low_review"] = np.nan
    df["purchase_ts"] = df["purchase_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")

    keep = [
        "order_id", "purchase_ts", "customer_unique_id", "seller_id", "category", "customer_state",
        "order_status", "payment_total", "review_score", "is_delayed", "delivery_days",
        *NUMERIC_FEATURES, "target_low_review",
    ]
    logger.info("Built %d point-in-time feature rows (prior_low=%.4f, prior_delay=%.4f)", len(df), prior_low, prior_delay)
    return df[keep]


def materialize_feature_table(wh: Warehouse) -> Tuple[int, Dict[str, float]]:
    """Persist the feature frame into SQLite so it is queryable from the SQL workbench."""
    frame = build_feature_frame(wh)
    with wh.connect(readonly=False) as conn:
        conn.execute(f"DROP TABLE IF EXISTS {FEATURE_TABLE}")
        frame.to_sql(FEATURE_TABLE, conn, index=False, chunksize=5000)
        conn.execute(f"CREATE INDEX idx_{FEATURE_TABLE}_ts ON {FEATURE_TABLE}(purchase_ts)")
        conn.execute(f"CREATE INDEX idx_{FEATURE_TABLE}_oid ON {FEATURE_TABLE}(order_id)")
        conn.commit()
    coverage = {c: round(float(frame[c].notna().mean()) * 100.0, 2) for c in NUMERIC_FEATURES}
    return len(frame), coverage


def load_feature_table(wh: Warehouse) -> pd.DataFrame:
    exists = wh.query_scalar(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?", (FEATURE_TABLE,)
    )
    if not exists:
        materialize_feature_table(wh)
    return wh.query_df(f"SELECT * FROM {FEATURE_TABLE}")
