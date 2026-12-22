-- =============================================================================
-- M2: Unit Economics & Contribution Margin Waterfall (Post-Launch Delivered)
-- Formula (cost_sheet.json):
--   Net Revenue = 0.22 * (GMV - discount) + delivery_fee
--   CM1 (Variable Margin) = Net Revenue - rider_cost - packaging_cost
--   CM2 (Contribution Margin) = CM1 - night_store_cost (incl. 0-order store-nights)
-- =============================================================================

-- 1. Night vs. Day Waterfall (Per Order & Totals, plus Refund-Adjusted Sensitivity)
WITH ord AS (
    SELECT
        CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
        COUNT(*) AS orders,
        SUM(gmv) AS gross_gmv,
        SUM(refund_gmv) AS refund_gmv,
        SUM(discount) AS discount,
        SUM(delivery_fee) AS delivery_fee,
        SUM(0.22 * (gmv - discount)) AS goods_gross_margin,
        SUM(0.22 * (gmv - discount) + delivery_fee) AS net_revenue,
        SUM(rider_cost) AS rider_cost,
        SUM(packaging_cost) AS packaging_cost
    FROM fact_orders
    WHERE is_post_launch
    GROUP BY 1
),
store_fixed AS (
    SELECT 'Night' AS shift, SUM(night_store_cost) AS night_store_cost FROM fact_store_nights
    UNION ALL
    SELECT 'Day' AS shift, 0.0 AS night_store_cost
)
SELECT
    o.shift,
    o.orders,
    ROUND(o.gross_gmv / o.orders, 2) AS aov_gmv,
    ROUND(o.discount / o.orders, 2) AS discount_per_ord,
    ROUND(o.goods_gross_margin / o.orders, 2) AS gross_margin_22pct,
    ROUND(o.delivery_fee / o.orders, 2) AS delivery_fee_per_ord,
    ROUND(o.net_revenue / o.orders, 2) AS net_revenue_per_ord,
    ROUND(o.rider_cost / o.orders, 2) AS rider_cost_per_ord,
    ROUND(o.packaging_cost / o.orders, 2) AS packaging_per_ord,
    ROUND((o.net_revenue - o.rider_cost - o.packaging_cost) / o.orders, 2) AS cm1_variable_per_ord,
    ROUND(sf.night_store_cost / o.orders, 2) AS night_store_cost_per_ord,
    ROUND((o.net_revenue - o.rider_cost - o.packaging_cost - sf.night_store_cost) / o.orders, 2) AS cm2_per_ord,
    ROUND((0.22 * (o.gross_gmv - o.refund_gmv - o.discount) + o.delivery_fee - o.rider_cost - o.packaging_cost - sf.night_store_cost) / o.orders, 2) AS cm2_net_of_refund_margin,
    ROUND(o.net_revenue - o.rider_cost - o.packaging_cost - sf.night_store_cost, 2) AS total_cm2_inr
FROM ord o
JOIN store_fixed sf ON o.shift = sf.shift
ORDER BY 1 DESC;

-- 2. Night Contribution Margin & Break-Even Orders/Store-Night by City
WITH ord AS (
    SELECT
        city,
        COUNT(*) AS night_orders,
        SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS total_cm1,
        AVG(gmv) AS aov
    FROM fact_orders
    WHERE is_post_launch AND is_night
    GROUP BY 1
),
sn AS (
    SELECT
        city,
        COUNT(*) AS store_nights,
        SUM(night_store_cost) AS total_store_cost
    FROM fact_store_nights
    GROUP BY 1
)
SELECT
    sn.city,
    o.night_orders,
    sn.store_nights,
    ROUND(o.night_orders * 1.0 / sn.store_nights, 2) AS actual_orders_per_store_night,
    ROUND(o.total_cm1 / o.night_orders, 2) AS cm1_per_ord,
    ROUND(2300.0 / (o.total_cm1 / o.night_orders), 1) AS breakeven_orders_per_store_night,
    ROUND(sn.total_store_cost / o.night_orders, 2) AS store_cost_per_ord,
    ROUND((o.total_cm1 - sn.total_store_cost) / o.night_orders, 2) AS cm2_per_ord,
    ROUND(o.total_cm1 - sn.total_store_cost, 2) AS total_cm2_inr
FROM sn
JOIN ord o ON sn.city = o.city
ORDER BY cm2_per_ord DESC;

-- 3. Unit Economics by Hour Band (Hourly Fixed Cost = ₹575/store-hour for Night)
WITH hr AS (
    SELECT
        hour_band,
        MIN(hour_ist) AS sort_hr,
        BOOL_OR(is_night) AS is_night_band,
        COUNT(*) AS orders,
        SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS total_cm1,
        AVG(gmv) AS aov,
        AVG(rider_cost) AS avg_rider_cost
    FROM fact_orders
    WHERE is_post_launch
    GROUP BY 1
),
night_hr_cost AS (
    SELECT SUM(night_store_cost) / 4.0 AS fixed_cost_per_night_hour
    FROM fact_store_nights
)
SELECT
    h.hour_band,
    h.orders,
    ROUND(h.aov, 2) AS aov,
    ROUND(h.avg_rider_cost, 2) AS rider_cost,
    ROUND(h.total_cm1 / h.orders, 2) AS cm1_variable_per_ord,
    ROUND(CASE WHEN h.is_night_band THEN c.fixed_cost_per_night_hour / h.orders ELSE 0.0 END, 2) AS hourly_store_cost_per_ord,
    ROUND((h.total_cm1 - CASE WHEN h.is_night_band THEN c.fixed_cost_per_night_hour ELSE 0.0 END) / h.orders, 2) AS cm2_per_ord,
    ROUND(h.total_cm1 - CASE WHEN h.is_night_band THEN c.fixed_cost_per_night_hour ELSE 0.0 END, 2) AS total_cm2_inr
FROM hr h
CROSS JOIN night_hr_cost c
ORDER BY h.sort_hr;

-- 4. Night Unit Economics by City x Experiment Arm (Proves Bengaluru & Mumbai Control are Profitable)
SELECT
    city,
    experiment_group,
    COUNT(*) AS night_orders,
    ROUND(AVG(delivery_fee), 2) AS avg_delivery_fee,
    ROUND(AVG(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost), 2) AS cm1_variable_per_ord,
    ROUND(AVG(allocated_night_store_cost), 2) AS store_cost_per_ord,
    ROUND(AVG(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost - allocated_night_store_cost), 2) AS cm2_per_ord
FROM fact_orders
WHERE is_post_launch AND is_night
GROUP BY 1, 2
ORDER BY 1, 2;