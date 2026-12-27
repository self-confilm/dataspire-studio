-- ============================================================================
-- DataSpire Studio | Layer 1: ODS (Operational Data Store) Schema
-- Source: Olist Brazilian E-Commerce Public Dataset (9 Relational Tables)
-- ============================================================================

PRAGMA foreign_keys = OFF;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

DROP TABLE IF EXISTS ods_order_reviews;
DROP TABLE IF EXISTS ods_order_payments;
DROP TABLE IF EXISTS ods_order_items;
DROP TABLE IF EXISTS ods_orders;
DROP TABLE IF EXISTS ods_customers;
DROP TABLE IF EXISTS ods_products;
DROP TABLE IF EXISTS ods_sellers;
DROP TABLE IF EXISTS ods_category_translation;
DROP TABLE IF EXISTS ods_geolocation;

CREATE TABLE ods_customers (
    customer_id              TEXT PRIMARY KEY,
    customer_unique_id       TEXT NOT NULL,
    customer_zip_code_prefix TEXT,
    customer_city            TEXT,
    customer_state           TEXT
);

CREATE TABLE ods_sellers (
    seller_id              TEXT PRIMARY KEY,
    seller_zip_code_prefix TEXT,
    seller_city            TEXT,
    seller_state           TEXT
);

CREATE TABLE ods_category_translation (
    product_category_name         TEXT PRIMARY KEY,
    product_category_name_english TEXT NOT NULL
);

CREATE TABLE ods_products (
    product_id                 TEXT PRIMARY KEY,
    product_category_name      TEXT,
    product_name_lenght        INTEGER,
    product_description_lenght INTEGER,
    product_photos_qty         INTEGER,
    product_weight_g           REAL,
    product_length_cm          REAL,
    product_height_cm          REAL,
    product_width_cm           REAL
);

CREATE TABLE ods_orders (
    order_id                      TEXT PRIMARY KEY,
    customer_id                   TEXT NOT NULL,
    order_status                  TEXT NOT NULL,
    order_purchase_timestamp      TEXT NOT NULL,
    order_approved_at             TEXT,
    order_delivered_carrier_date  TEXT,
    order_delivered_customer_date TEXT,
    order_estimated_delivery_date TEXT
);

CREATE TABLE ods_order_items (
    order_id            TEXT NOT NULL,
    order_item_id       INTEGER NOT NULL,
    product_id          TEXT NOT NULL,
    seller_id           TEXT NOT NULL,
    shipping_limit_date TEXT,
    price               REAL NOT NULL,
    freight_value       REAL NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);

CREATE TABLE ods_order_payments (
    order_id             TEXT NOT NULL,
    payment_sequential   INTEGER NOT NULL,
    payment_type         TEXT NOT NULL,
    payment_installments INTEGER,
    payment_value        REAL NOT NULL,
    PRIMARY KEY (order_id, payment_sequential)
);

CREATE TABLE ods_order_reviews (
    review_id               TEXT NOT NULL,
    order_id                TEXT NOT NULL,
    review_score            INTEGER NOT NULL,
    review_comment_title    TEXT,
    review_comment_message  TEXT,
    review_creation_date    TEXT,
    review_answer_timestamp TEXT
);

CREATE TABLE ods_geolocation (
    geolocation_zip_code_prefix TEXT PRIMARY KEY,
    geolocation_lat             REAL,
    geolocation_lng             REAL,
    geolocation_city            TEXT,
    geolocation_state           TEXT
);

CREATE INDEX idx_ods_orders_purchase ON ods_orders(order_purchase_timestamp);
CREATE INDEX idx_ods_orders_customer ON ods_orders(customer_id);
CREATE INDEX idx_ods_orders_status ON ods_orders(order_status);
CREATE INDEX idx_ods_items_order ON ods_order_items(order_id);
CREATE INDEX idx_ods_items_product ON ods_order_items(product_id);
CREATE INDEX idx_ods_items_seller ON ods_order_items(seller_id);
CREATE INDEX idx_ods_payments_order ON ods_order_payments(order_id);
CREATE INDEX idx_ods_reviews_order ON ods_order_reviews(order_id);
CREATE INDEX idx_ods_customers_unique ON ods_customers(customer_unique_id);
CREATE INDEX idx_ods_customers_state ON ods_customers(customer_state);
