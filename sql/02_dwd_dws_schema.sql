-- ============================================================================
-- DataSpire Studio | Layer 2: DWD (Detail) & DWS (Summary Mart) Materialization
-- Builds wide analytical fact tables & pre-aggregated domain marts from ODS.
-- ============================================================================

DROP TABLE IF EXISTS dwd_order_fact;
DROP TABLE IF EXISTS dwd_item_fact;
DROP TABLE IF EXISTS dws_daily_gmv;
DROP TABLE IF EXISTS dws_category_perf;
DROP TABLE IF EXISTS dws_seller_scorecard;
DROP TABLE IF EXISTS dws_state_logistics;
DROP TABLE IF EXISTS dws_customer_profile;
DROP TABLE IF EXISTS meta_etl_runs;

CREATE TABLE meta_etl_runs (
    run_id           TEXT PRIMARY KEY,
    started_at       TEXT NOT NULL,
    finished_at      TEXT,
    schema_version   TEXT NOT NULL,
    source_mode      TEXT NOT NULL,
    total_orders     INTEGER,
    total_items      INTEGER,
    total_customers  INTEGER,
    quality_score    REAL,
    audit_json       TEXT
);

-- 1. DWD: Order-level analytical wide table
CREATE TABLE dwd_order_fact AS
WITH item_agg AS (
    SELECT
        oi.order_id,
        COUNT(*) AS item_count,
        COUNT(DISTINCT oi.product_id) AS distinct_products,
        COUNT(DISTINCT oi.seller_id) AS distinct_sellers,
        ROUND(SUM(oi.price), 2) AS items_gmv,
        ROUND(SUM(oi.freight_value), 2) AS freight_total,
        MIN(oi.seller_id) AS primary_seller_id,
        MIN(oi.product_id) AS primary_product_id
    FROM ods_order_items oi
    GROUP BY oi.order_id
),
pay_agg AS (
    SELECT
        op.order_id,
        ROUND(SUM(op.payment_value), 2) AS payment_total,
        MAX(op.payment_installments) AS max_installments,
        COUNT(*) AS payment_splits,
        (
            SELECT op2.payment_type
            FROM ods_order_payments op2
            WHERE op2.order_id = op.order_id
            ORDER BY op2.payment_value DESC, op2.payment_sequential ASC
            LIMIT 1
        ) AS primary_payment_type
    FROM ods_order_payments op
    GROUP BY op.order_id
),
rev_agg AS (
    SELECT
        order_id,
        ROUND(AVG(review_score), 2) AS review_score,
        MAX(CASE WHEN review_comment_message IS NOT NULL AND LENGTH(TRIM(review_comment_message)) > 0 THEN 1 ELSE 0 END) AS has_comment
    FROM ods_order_reviews
    GROUP BY order_id
)
SELECT
    o.order_id,
    o.customer_id,
    c.customer_unique_id,
    c.customer_city,
    c.customer_state,
    o.order_status,
    o.order_purchase_timestamp,
    SUBSTR(o.order_purchase_timestamp, 1, 10) AS order_date,
    SUBSTR(o.order_purchase_timestamp, 1, 7) AS order_month,
    CAST(strftime('%w', o.order_purchase_timestamp) AS INTEGER) AS purchase_dow,
    CAST(strftime('%H', o.order_purchase_timestamp) AS INTEGER) AS purchase_hour,
    o.order_approved_at,
    o.order_delivered_carrier_date,
    o.order_delivered_customer_date,
    o.order_estimated_delivery_date,
    COALESCE(ia.item_count, 0) AS item_count,
    COALESCE(ia.distinct_products, 0) AS distinct_products,
    COALESCE(ia.distinct_sellers, 0) AS distinct_sellers,
    COALESCE(ia.items_gmv, 0.0) AS items_gmv,
    COALESCE(ia.freight_total, 0.0) AS freight_total,
    COALESCE(pa.payment_total, COALESCE(ia.items_gmv, 0.0) + COALESCE(ia.freight_total, 0.0)) AS payment_total,
    COALESCE(pa.max_installments, 1) AS max_installments,
    COALESCE(pa.payment_splits, 1) AS payment_splits,
    COALESCE(pa.primary_payment_type, 'unknown') AS primary_payment_type,
    ia.primary_seller_id,
    ia.primary_product_id,
    COALESCE(p.product_weight_g, 1000.0) AS primary_product_weight_g,
    s.seller_state AS primary_seller_state,
    COALESCE(ct.product_category_name_english, p.product_category_name, 'other') AS primary_category,
    CASE
        WHEN c.customer_state IS NOT NULL AND s.seller_state IS NOT NULL AND c.customer_state = s.seller_state THEN 1
        ELSE 0
    END AS is_same_state,
    CASE
        WHEN o.order_approved_at IS NOT NULL THEN
            ROUND((julianday(o.order_approved_at) - julianday(o.order_purchase_timestamp)) * 24.0, 2)
        ELSE NULL
    END AS approval_hours,
    CASE
        WHEN o.order_delivered_customer_date IS NOT NULL THEN
            ROUND(julianday(o.order_delivered_customer_date) - julianday(o.order_purchase_timestamp), 2)
        ELSE NULL
    END AS delivery_days,
    CASE
        WHEN o.order_estimated_delivery_date IS NOT NULL THEN
            ROUND(julianday(o.order_estimated_delivery_date) - julianday(o.order_purchase_timestamp), 2)
        ELSE NULL
    END AS estimated_days,
    CASE
        WHEN o.order_delivered_customer_date IS NOT NULL AND o.order_estimated_delivery_date IS NOT NULL THEN
            ROUND(julianday(o.order_delivered_customer_date) - julianday(o.order_estimated_delivery_date), 2)
        ELSE NULL
    END AS delay_days,
    CASE
        WHEN o.order_delivered_customer_date IS NOT NULL
         AND o.order_estimated_delivery_date IS NOT NULL
         AND julianday(o.order_delivered_customer_date) > julianday(o.order_estimated_delivery_date)
        THEN 1 ELSE 0
    END AS is_delayed,
    ra.review_score,
    COALESCE(ra.has_comment, 0) AS has_comment,
    CASE WHEN ra.review_score IS NOT NULL AND ra.review_score <= 2 THEN 1 ELSE 0 END AS is_low_review
FROM ods_orders o
LEFT JOIN ods_customers c ON o.customer_id = c.customer_id
LEFT JOIN item_agg ia ON o.order_id = ia.order_id
LEFT JOIN pay_agg pa ON o.order_id = pa.order_id
LEFT JOIN rev_agg ra ON o.order_id = ra.order_id
LEFT JOIN ods_sellers s ON ia.primary_seller_id = s.seller_id
LEFT JOIN ods_products p ON ia.primary_product_id = p.product_id
LEFT JOIN ods_category_translation ct ON p.product_category_name = ct.product_category_name;

CREATE INDEX idx_dwd_order_id ON dwd_order_fact(order_id);
CREATE INDEX idx_dwd_order_date ON dwd_order_fact(order_date);
CREATE INDEX idx_dwd_order_month ON dwd_order_fact(order_month);
CREATE INDEX idx_dwd_order_cust_u ON dwd_order_fact(customer_unique_id);
CREATE INDEX idx_dwd_order_cat ON dwd_order_fact(primary_category);
CREATE INDEX idx_dwd_order_state ON dwd_order_fact(customer_state);
CREATE INDEX idx_dwd_order_status ON dwd_order_fact(order_status);

-- 2. DWD: Item-level analytical fact table
CREATE TABLE dwd_item_fact AS
SELECT
    oi.order_id,
    oi.order_item_id,
    f.order_date,
    f.order_month,
    f.order_status,
    f.customer_unique_id,
    f.customer_state,
    oi.product_id,
    COALESCE(ct.product_category_name_english, p.product_category_name, 'other') AS category,
    oi.seller_id,
    s.seller_state,
    oi.price,
    oi.freight_value,
    ROUND(oi.price + oi.freight_value, 2) AS line_total,
    ROUND(CASE WHEN oi.price > 0 THEN oi.freight_value * 1.0 / oi.price ELSE 0 END, 4) AS freight_ratio,
    p.product_weight_g,
    p.product_photos_qty,
    f.delivery_days,
    f.delay_days,
    f.is_delayed,
    f.review_score
FROM ods_order_items oi
JOIN dwd_order_fact f ON oi.order_id = f.order_id
LEFT JOIN ods_products p ON oi.product_id = p.product_id
LEFT JOIN ods_category_translation ct ON p.product_category_name = ct.product_category_name
LEFT JOIN ods_sellers s ON oi.seller_id = s.seller_id;

CREATE INDEX idx_dwd_item_cat ON dwd_item_fact(category);
CREATE INDEX idx_dwd_item_seller ON dwd_item_fact(seller_id);
CREATE INDEX idx_dwd_item_month ON dwd_item_fact(order_month);

-- 3. DWS: Daily GMV & SLA Mart
CREATE TABLE dws_daily_gmv AS
SELECT
    order_date,
    order_month,
    COUNT(*) AS order_count,
    SUM(CASE WHEN order_status = 'delivered' THEN 1 ELSE 0 END) AS delivered_orders,
    SUM(CASE WHEN order_status IN ('canceled', 'unavailable') THEN 1 ELSE 0 END) AS canceled_orders,
    COUNT(DISTINCT customer_unique_id) AS active_customers,
    ROUND(SUM(payment_total), 2) AS gmv,
    ROUND(SUM(items_gmv), 2) AS net_items_gmv,
    ROUND(SUM(freight_total), 2) AS freight_revenue,
    ROUND(AVG(payment_total), 2) AS aov,
    ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(CASE WHEN order_status = 'delivered' THEN is_delayed * 100.0 END), 2) AS delay_rate_pct,
    ROUND(AVG(review_score), 3) AS avg_review_score,
    ROUND(AVG(CASE WHEN review_score IS NOT NULL THEN is_low_review * 100.0 END), 2) AS low_review_rate_pct
FROM dwd_order_fact
GROUP BY order_date, order_month
ORDER BY order_date;

CREATE INDEX idx_dws_daily_date ON dws_daily_gmv(order_date);

-- 4. DWS: Category Performance Mart
CREATE TABLE dws_category_perf AS
SELECT
    category,
    COUNT(DISTINCT order_id) AS order_count,
    COUNT(*) AS units_sold,
    COUNT(DISTINCT product_id) AS sku_count,
    COUNT(DISTINCT seller_id) AS seller_count,
    ROUND(SUM(price), 2) AS revenue,
    ROUND(SUM(freight_value), 2) AS freight_total,
    ROUND(AVG(price), 2) AS avg_unit_price,
    ROUND(AVG(freight_ratio) * 100.0, 2) AS avg_freight_ratio_pct,
    ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(is_delayed) * 100.0, 2) AS delay_rate_pct,
    ROUND(AVG(review_score), 3) AS avg_review_score
FROM dwd_item_fact
WHERE order_status NOT IN ('canceled', 'unavailable')
GROUP BY category
ORDER BY revenue DESC;

-- 5. DWS: Seller SLA Scorecard Mart
CREATE TABLE dws_seller_scorecard AS
SELECT
    seller_id,
    seller_state,
    COUNT(DISTINCT order_id) AS order_count,
    COUNT(*) AS items_sold,
    COUNT(DISTINCT category) AS category_breadth,
    ROUND(SUM(price), 2) AS seller_gmv,
    ROUND(AVG(price), 2) AS avg_item_price,
    ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(delay_days), 2) AS avg_delay_days,
    ROUND(AVG(is_delayed) * 100.0, 2) AS delay_rate_pct,
    ROUND(AVG(review_score), 3) AS avg_review_score,
    ROUND(AVG(CASE WHEN review_score <= 2 THEN 100.0 ELSE 0.0 END), 2) AS low_review_rate_pct
FROM dwd_item_fact
WHERE order_status = 'delivered'
GROUP BY seller_id, seller_state
ORDER BY seller_gmv DESC;

CREATE INDEX idx_dws_seller_id ON dws_seller_scorecard(seller_id);

-- 6. DWS: State Logistics & Demand Mart
CREATE TABLE dws_state_logistics AS
SELECT
    customer_state AS state,
    COUNT(*) AS order_count,
    COUNT(DISTINCT customer_unique_id) AS unique_customers,
    ROUND(SUM(payment_total), 2) AS gmv,
    ROUND(AVG(payment_total), 2) AS aov,
    ROUND(AVG(freight_total), 2) AS avg_freight,
    ROUND(AVG(is_same_state) * 100.0, 2) AS same_state_fulfillment_pct,
    ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(delay_days), 2) AS avg_delay_days,
    ROUND(AVG(CASE WHEN order_status = 'delivered' THEN is_delayed * 100.0 END), 2) AS delay_rate_pct,
    ROUND(AVG(review_score), 3) AS avg_review_score
FROM dwd_order_fact
GROUP BY customer_state
ORDER BY gmv DESC;

-- 7. DWS: Customer 360 Profile Mart (for RFM & Churn ML)
CREATE TABLE dws_customer_profile AS
WITH ref AS (
    SELECT MAX(order_purchase_timestamp) AS max_ts FROM dwd_order_fact
)
SELECT
    f.customer_unique_id,
    MIN(f.customer_state) AS customer_state,
    MIN(f.order_purchase_timestamp) AS first_order_ts,
    MAX(f.order_purchase_timestamp) AS last_order_ts,
    SUBSTR(MIN(f.order_purchase_timestamp), 1, 7) AS cohort_month,
    ROUND(julianday((SELECT max_ts FROM ref)) - julianday(MAX(f.order_purchase_timestamp)), 1) AS recency_days,
    COUNT(*) AS frequency,
    ROUND(SUM(f.payment_total), 2) AS monetary,
    ROUND(AVG(f.payment_total), 2) AS avg_order_value,
    SUM(f.item_count) AS total_items,
    ROUND(AVG(f.freight_total), 2) AS avg_freight,
    ROUND(AVG(f.max_installments), 2) AS avg_installments,
    ROUND(AVG(f.delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(f.delay_days), 2) AS avg_delay_days,
    SUM(f.is_delayed) AS delayed_orders,
    ROUND(AVG(f.review_score), 3) AS avg_review_score,
    SUM(f.is_low_review) AS low_review_orders,
    CASE WHEN COUNT(*) >= 2 THEN 1 ELSE 0 END AS is_repeat_buyer
FROM dwd_order_fact f
WHERE f.order_status NOT IN ('canceled', 'unavailable')
GROUP BY f.customer_unique_id;

CREATE INDEX idx_dws_cust_uid ON dws_customer_profile(customer_unique_id);
CREATE INDEX idx_dws_cust_cohort ON dws_customer_profile(cohort_month);
