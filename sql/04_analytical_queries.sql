-- ============================================================================
-- DataSpire Studio | Curated Analytical SQL Library (10 Production Queries)
-- Each query is tagged with -- @name: and -- @desc: for the SQL Workbench & API.
-- ============================================================================

-- @name: q01_monthly_growth_trajectory
-- @desc: 月度 GMV、订单量、MoM 环比增速与 3 个月滚动均值趋势
SELECT
    order_month,
    order_count,
    active_customers,
    gmv,
    aov,
    gmv_mom_pct,
    ROUND(AVG(gmv) OVER (ORDER BY order_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS gmv_ma3,
    delay_rate_pct,
    avg_review_score
FROM vw_monthly_kpi
WHERE order_count >= 100
ORDER BY order_month;

-- @name: q02_category_pareto_80_20
-- @desc: 品类帕累托集中度分析（80/20 法则与累计营收贡献）
WITH ranked AS (
    SELECT
        category,
        order_count,
        units_sold,
        revenue,
        avg_unit_price,
        delay_rate_pct,
        avg_review_score,
        ROUND(revenue * 100.0 / SUM(revenue) OVER (), 2) AS revenue_share_pct,
        ROUND(SUM(revenue) OVER (ORDER BY revenue DESC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
              * 100.0 / SUM(revenue) OVER (), 2) AS cumulative_share_pct,
        DENSE_RANK() OVER (ORDER BY revenue DESC) AS rev_rank
    FROM dws_category_perf
)
SELECT * FROM ranked
WHERE rev_rank <= 20
ORDER BY rev_rank;

-- @name: q03_state_logistics_sla
-- @desc: 各州 GMV、跨州履约比例、平均时效、延迟率与口碑矩阵
SELECT
    state,
    order_count,
    unique_customers,
    gmv,
    aov,
    avg_freight,
    same_state_fulfillment_pct,
    avg_delivery_days,
    delay_rate_pct,
    avg_review_score,
    DENSE_RANK() OVER (ORDER BY gmv DESC) AS gmv_rank
FROM dws_state_logistics
ORDER BY gmv DESC
LIMIT 15;

-- @name: q04_delay_impact_on_nps
-- @desc: 物流履约延迟分箱对差评率（1-2星）与五星率的非线性冲击
SELECT * FROM vw_review_delay_curve;

-- @name: q05_top_risk_sellers
-- @desc: 高交易额但高延迟/高差评风险商家预警榜单（订单量 >= 50）
SELECT
    seller_id,
    seller_state,
    order_count,
    seller_gmv,
    avg_delivery_days,
    delay_rate_pct,
    avg_review_score,
    low_review_rate_pct,
    ROUND(delay_rate_pct * 0.6 + low_review_rate_pct * 0.4, 2) AS sla_risk_index
FROM dws_seller_scorecard
WHERE order_count >= 50
ORDER BY sla_risk_index DESC
LIMIT 20;

-- @name: q06_payment_installment_behavior
-- @desc: 支付方式结构与分期期数对客单价的拉动效应
SELECT * FROM vw_payment_mix;

-- @name: q07_hourly_dow_heatmap
-- @desc: 下单时段（星期 × 小时）流量分布与客单价特征
SELECT
    purchase_dow,
    purchase_hour,
    COUNT(*) AS order_count,
    ROUND(SUM(payment_total), 2) AS gmv,
    ROUND(AVG(payment_total), 2) AS aov
FROM dwd_order_fact
GROUP BY purchase_dow, purchase_hour
ORDER BY purchase_dow, purchase_hour;

-- @name: q08_freight_ratio_sensitivity
-- @desc: 运费占比分箱对订单转化口碑与客单价的影响
SELECT
    CASE
        WHEN freight_ratio < 0.10 THEN '1. <10% (Low)'
        WHEN freight_ratio < 0.20 THEN '2. 10-20%'
        WHEN freight_ratio < 0.35 THEN '3. 20-35%'
        WHEN freight_ratio < 0.50 THEN '4. 35-50%'
        ELSE '5. >=50% (Heavy)'
    END AS freight_ratio_bucket,
    COUNT(*) AS item_count,
    ROUND(AVG(price), 2) AS avg_price,
    ROUND(AVG(freight_value), 2) AS avg_freight,
    ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(review_score), 3) AS avg_review_score
FROM dwd_item_fact
WHERE order_status = 'delivered' AND review_score IS NOT NULL
GROUP BY freight_ratio_bucket
ORDER BY freight_ratio_bucket;

-- @name: q09_repeat_buyer_cohort_summary
-- @desc: 复购用户与首购用户的消费规模、时效与评分对比
SELECT
    CASE WHEN is_repeat_buyer = 1 THEN 'Repeat Buyer (2+)' ELSE 'One-Time Buyer' END AS buyer_type,
    COUNT(*) AS customer_count,
    ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS customer_share_pct,
    ROUND(SUM(monetary), 2) AS total_gmv,
    ROUND(SUM(monetary) * 100.0 / SUM(SUM(monetary)) OVER (), 2) AS gmv_share_pct,
    ROUND(AVG(monetary), 2) AS avg_ltv,
    ROUND(AVG(avg_order_value), 2) AS avg_aov,
    ROUND(AVG(avg_review_score), 3) AS avg_review_score
FROM dws_customer_profile
GROUP BY buyer_type;

-- @name: q10_same_vs_cross_state_sla
-- @desc: 同州履约 vs 跨州履约在运费、时效、延迟率与口碑上的全方位对比
SELECT
    CASE WHEN is_same_state = 1 THEN 'Same-State Fulfillment' ELSE 'Cross-State Fulfillment' END AS fulfillment_scope,
    COUNT(*) AS order_count,
    ROUND(AVG(freight_total), 2) AS avg_freight,
    ROUND(AVG(delivery_days), 2) AS avg_delivery_days,
    ROUND(AVG(delay_days), 2) AS avg_delay_days,
    ROUND(AVG(is_delayed) * 100.0, 2) AS delay_rate_pct,
    ROUND(AVG(review_score), 3) AS avg_review_score,
    ROUND(AVG(is_low_review) * 100.0, 2) AS low_review_rate_pct
FROM dwd_order_fact
WHERE order_status = 'delivered'
GROUP BY fulfillment_scope;


-- @name: interstate_corridor_bottlenecks
-- @title: 跨州物流走廊履约瓶颈 Top 15
-- @description: 基于 ml_order_features 统计高单量跨州路线（卖家州->买家州）的平均距离、延迟率与差评率
SELECT
    f.primary_seller_state || ' -> ' || f.customer_state AS corridor,
    COUNT(*) AS orders,
    ROUND(AVG(m.distance_km), 1) AS avg_distance_km,
    ROUND(AVG(m.is_delayed) * 100.0, 2) AS delay_rate_pct,
    ROUND(AVG(m.target_low_review) * 100.0, 2) AS low_review_pct
FROM ml_order_features m
JOIN dwd_order_fact f ON m.order_id = f.order_id
WHERE m.order_status = 'delivered' AND m.is_same_state = 0 AND m.distance_km IS NOT NULL
GROUP BY corridor
HAVING orders >= 300
ORDER BY delay_rate_pct DESC
LIMIT 15;

-- @name: correios_crisis_event_study
-- @title: 2018 Correios 物流危机月度事件研究（长途跨州 vs 同州短途）
-- @description: 准实验 DID 原始面板：对比长途跨州 (>=500km) 与同州短途 (<=150km) 各月延迟率与差评率差值
SELECT
    substr(purchase_ts, 1, 7) AS order_month,
    CASE WHEN is_same_state = 0 AND distance_km >= 500 THEN 'Long-Haul (>=500km)'
         ELSE 'Local (<=150km)' END AS haul_group,
    COUNT(*) AS orders,
    ROUND(AVG(is_delayed) * 100.0, 2) AS delay_rate_pct,
    ROUND(AVG(target_low_review) * 100.0, 2) AS low_review_pct
FROM ml_order_features
WHERE order_status = 'delivered'
  AND target_low_review IS NOT NULL
  AND distance_km IS NOT NULL
  AND purchase_ts BETWEEN '2017-11-01' AND '2018-07-01'
  AND ((is_same_state = 0 AND distance_km >= 500) OR (is_same_state = 1 AND distance_km <= 150))
GROUP BY order_month, haul_group
ORDER BY order_month, haul_group;

-- @name: ml_feature_drift_monthly
-- @title: 风控特征与目标基线月度漂移监控
-- @description: 监控 2017-2018 订单量、平均客单、预估送达天数、距离覆盖率与差评基线漂移（用于模型重训告警）
SELECT
    substr(purchase_ts, 1, 7) AS order_month,
    COUNT(*) AS orders,
    ROUND(AVG(items_value + freight_value), 2) AS avg_order_brl,
    ROUND(AVG(estimated_days), 1) AS avg_estimated_days,
    ROUND(AVG(CASE WHEN distance_km IS NOT NULL THEN 100.0 ELSE 0.0 END), 2) AS geo_coverage_pct,
    ROUND(AVG(target_low_review) * 100.0, 2) AS low_review_base_pct
FROM ml_order_features
WHERE purchase_ts >= '2017-01-01'
GROUP BY order_month
HAVING orders >= 100
ORDER BY order_month;

-- @name: seller_prior_risk_stratification
-- @title: 点在时刻（Point-in-Time）历史商家风险分层验证
-- @description: 按下单前历史延迟率分桶验证未来订单真实差评率单调性（无未来泄漏）
SELECT
    CASE
        WHEN seller_prior_delay_rate < 0.04 THEN '1_Low (<4%)'
        WHEN seller_prior_delay_rate < 0.08 THEN '2_Normal (4-8%)'
        WHEN seller_prior_delay_rate < 0.14 THEN '3_Elevated (8-14%)'
        ELSE '4_High (>=14%)'
    END AS prior_delay_tier,
    COUNT(*) AS orders,
    ROUND(AVG(is_delayed) * 100.0, 2) AS realized_delay_pct,
    ROUND(AVG(target_low_review) * 100.0, 2) AS realized_low_review_pct
FROM ml_order_features
WHERE target_low_review IS NOT NULL AND purchase_ts >= '2018-04-01'
GROUP BY prior_delay_tier
ORDER BY prior_delay_tier;

-- @name: high_value_cross_category_pairs
-- @title: 同订单跨品类组合高频搭售 Top 15
-- @description: 识别同一订单内同时购买不同品类的搭售对，用于关联规则与打包推荐
WITH order_cats AS (
    SELECT DISTINCT order_id, category AS cat
    FROM dwd_item_fact
    WHERE category IS NOT NULL AND category <> 'unknown'
)
SELECT
    a.cat AS category_a,
    b.cat AS category_b,
    COUNT(*) AS co_orders
FROM order_cats a
JOIN order_cats b ON a.order_id = b.order_id AND a.cat < b.cat
GROUP BY a.cat, b.cat
HAVING co_orders >= 5
ORDER BY co_orders DESC
LIMIT 15;
