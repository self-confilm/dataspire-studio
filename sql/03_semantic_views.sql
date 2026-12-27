-- ============================================================================
-- DataSpire Studio | Layer 3: Semantic Views (ADS)
-- Reusable analytical views for REST API, SQL Workbench, and ML pipelines.
-- ============================================================================

DROP VIEW IF EXISTS vw_monthly_kpi;
CREATE VIEW vw_monthly_kpi AS
WITH m AS (
    SELECT
        order_month,
        COUNT(*) AS order_count,
        SUM(CASE WHEN order_status = 'delivered' THEN 1 ELSE 0 END) AS delivered_orders,
        COUNT(DISTINCT customer_unique_id) AS active_customers,
        ROUND(SUM(payment_total), 2) AS gmv,
        ROUND(AVG(payment_total), 2) AS aov,
        ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
        ROUND(AVG(CASE WHEN order_status = 'delivered' THEN is_delayed * 100.0 END), 2) AS delay_rate_pct,
        ROUND(AVG(review_score), 3) AS avg_review_score,
        ROUND(AVG(CASE WHEN review_score IS NOT NULL THEN is_low_review * 100.0 END), 2) AS low_review_rate_pct
    FROM dwd_order_fact
    GROUP BY order_month
)
SELECT
    order_month,
    order_count,
    delivered_orders,
    active_customers,
    gmv,
    aov,
    avg_delivery_days,
    delay_rate_pct,
    avg_review_score,
    low_review_rate_pct,
    ROUND((gmv - LAG(gmv) OVER (ORDER BY order_month)) * 100.0 / NULLIF(LAG(gmv) OVER (ORDER BY order_month), 0), 2) AS gmv_mom_pct,
    ROUND((order_count - LAG(order_count) OVER (ORDER BY order_month)) * 100.0 / NULLIF(LAG(order_count) OVER (ORDER BY order_month), 0), 2) AS orders_mom_pct,
    ROUND(SUM(gmv) OVER (ORDER BY order_month ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 2) AS cumulative_gmv
FROM m
ORDER BY order_month;

DROP VIEW IF EXISTS vw_fulfillment_funnel;
CREATE VIEW vw_fulfillment_funnel AS
SELECT
    COUNT(*) AS stage_created,
    SUM(CASE WHEN order_approved_at IS NOT NULL THEN 1 ELSE 0 END) AS stage_approved,
    SUM(CASE WHEN order_delivered_carrier_date IS NOT NULL THEN 1 ELSE 0 END) AS stage_shipped,
    SUM(CASE WHEN order_delivered_customer_date IS NOT NULL AND order_status = 'delivered' THEN 1 ELSE 0 END) AS stage_delivered,
    SUM(CASE WHEN order_status = 'delivered' AND is_delayed = 0 THEN 1 ELSE 0 END) AS stage_on_time,
    SUM(CASE WHEN order_status = 'delivered' AND review_score >= 4 THEN 1 ELSE 0 END) AS stage_satisfied
FROM dwd_order_fact;

DROP VIEW IF EXISTS vw_payment_mix;
CREATE VIEW vw_payment_mix AS
SELECT
    primary_payment_type AS payment_type,
    COUNT(*) AS order_count,
    ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS order_share_pct,
    ROUND(SUM(payment_total), 2) AS gmv,
    ROUND(SUM(payment_total) * 100.0 / SUM(SUM(payment_total)) OVER (), 2) AS gmv_share_pct,
    ROUND(AVG(payment_total), 2) AS aov,
    ROUND(AVG(max_installments), 2) AS avg_installments,
    ROUND(AVG(review_score), 3) AS avg_review_score
FROM dwd_order_fact
GROUP BY primary_payment_type
ORDER BY gmv DESC;

DROP VIEW IF EXISTS vw_review_delay_curve;
CREATE VIEW vw_review_delay_curve AS
SELECT
    CASE
        WHEN delay_days <= -10 THEN '1. Early 10d+'
        WHEN delay_days <= -3  THEN '2. Early 3-10d'
        WHEN delay_days <= 0   THEN '3. On-Time (0-3d early)'
        WHEN delay_days <= 3   THEN '4. Late 1-3d'
        WHEN delay_days <= 7   THEN '5. Late 4-7d'
        WHEN delay_days <= 14  THEN '6. Late 8-14d'
        ELSE '7. Late 15d+'
    END AS delay_bucket,
    COUNT(*) AS order_count,
    ROUND(AVG(review_score), 3) AS avg_review_score,
    ROUND(AVG(CASE WHEN review_score <= 2 THEN 100.0 ELSE 0.0 END), 2) AS low_review_pct,
    ROUND(AVG(CASE WHEN review_score = 5 THEN 100.0 ELSE 0.0 END), 2) AS five_star_pct,
    ROUND(AVG(payment_total), 2) AS avg_order_value
FROM dwd_order_fact
WHERE order_status = 'delivered' AND delay_days IS NOT NULL AND review_score IS NOT NULL
GROUP BY delay_bucket
ORDER BY delay_bucket;
