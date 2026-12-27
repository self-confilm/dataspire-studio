"""Geographic logistics analytics: seller→customer state flows and a gridded delivery heatmap."""

from __future__ import annotations

from typing import Any, Dict

from engine.warehouse import Warehouse


def compute_geo_logistics(wh: Warehouse, grid_deg: float = 1.0, min_orders: int = 30) -> Dict[str, Any]:
    flows = wh.query_records(
        """
        SELECT
            primary_seller_state AS origin,
            customer_state AS destination,
            COUNT(*) AS orders,
            ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
            ROUND(AVG(is_delayed) * 100.0, 2) AS delay_rate_pct,
            ROUND(AVG(freight_total), 2) AS avg_freight,
            ROUND(AVG(review_score), 3) AS avg_review
        FROM dwd_order_fact
        WHERE order_status = 'delivered' AND primary_seller_state IS NOT NULL
        GROUP BY origin, destination
        HAVING COUNT(*) >= ?
        ORDER BY orders DESC
        LIMIT 40
        """,
        (min_orders,),
    )
    g = float(grid_deg)
    grid = wh.query_records(
        f"""
        SELECT
            ROUND(CAST(geo.geolocation_lat / {g} AS INTEGER) * {g}, 2) AS lat,
            ROUND(CAST(geo.geolocation_lng / {g} AS INTEGER) * {g}, 2) AS lng,
            COUNT(*) AS orders,
            ROUND(AVG(f.delivery_days), 2) AS avg_delivery_days,
            ROUND(AVG(f.is_delayed) * 100.0, 2) AS delay_rate_pct,
            ROUND(AVG(f.review_score), 3) AS avg_review
        FROM dwd_order_fact f
        JOIN ods_customers c ON f.customer_id = c.customer_id
        JOIN ods_geolocation geo ON c.customer_zip_code_prefix = geo.geolocation_zip_code_prefix
        WHERE f.order_status = 'delivered'
          AND geo.geolocation_lat BETWEEN -34 AND 6
          AND geo.geolocation_lng BETWEEN -74 AND -34
        GROUP BY lat, lng
        HAVING COUNT(*) >= ?
        """,
        (min_orders,),
    )
    corridor = wh.query_records(
        """
        SELECT
            CASE WHEN is_same_state = 1 THEN 'same_state' ELSE 'cross_state' END AS corridor,
            COUNT(*) AS orders,
            ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
            ROUND(AVG(is_delayed) * 100.0, 2) AS delay_rate_pct,
            ROUND(AVG(freight_total), 2) AS avg_freight
        FROM dwd_order_fact
        WHERE order_status = 'delivered'
        GROUP BY corridor
        """
    )
    return {"grid_deg": g, "flows": flows, "heat_grid": grid, "corridors": corridor}
