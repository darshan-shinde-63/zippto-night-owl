-- [Q1] How many delivered orders are there after cleaning (all 16 weeks)?
SELECT
    COUNT(*) AS delivered_orders_all_16_weeks
FROM fact_orders;

-- [Q2] What is the net GMV (GMV minus refunds) by city since launch? Rank the cities.
SELECT
    ROW_NUMBER() OVER (ORDER BY SUM(net_gmv) DESC) AS city_rank,
    city,
    COUNT(*) AS delivered_orders,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(refund_gmv), 2) AS refunded_gmv_inr,
    ROUND(SUM(net_gmv), 2) AS net_gmv_inr
FROM fact_orders
WHERE is_post_launch
GROUP BY city
ORDER BY net_gmv_inr DESC;

-- [Q3] What share of orders since launch are night orders (%)?
SELECT
    COUNT(*) AS total_orders_since_launch,
    SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders_since_launch,
    ROUND(100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / COUNT(*), 2) AS night_order_share_pct
FROM fact_orders
WHERE is_post_launch;

-- [Q4] What is the average order value (GMV) of night orders and of day orders since launch?
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS aov_gmv_inr
FROM fact_orders
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;

-- [Q5] What is the on-time % (delivered within the promised minutes) for night and for day orders since launch?
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
    COUNT(*) AS orders,
    SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END) AS on_time_orders,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct
FROM fact_orders
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;

-- [Q6] Contribution margin per order for night and day orders since launch (incl. 0-order store-nights)
WITH ord AS (
    SELECT
        CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
        COUNT(*) AS orders,
        SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS total_cm1
    FROM fact_orders
    WHERE is_post_launch
    GROUP BY 1
),
fixed_costs AS (
    SELECT 'Night' AS shift, SUM(night_store_cost) AS store_cost FROM fact_store_nights
    UNION ALL
    SELECT 'Day' AS shift, 0.0 AS store_cost
)
SELECT
    o.shift,
    o.orders,
    ROUND(o.total_cm1 / o.orders, 2) AS cm1_variable_per_order_inr,
    ROUND(f.store_cost / o.orders, 2) AS store_cost_per_order_inr,
    ROUND((o.total_cm1 - f.store_cost) / o.orders, 2) AS contribution_margin_per_order_inr
FROM ord o
JOIN fixed_costs f ON o.shift = f.shift
ORDER BY 1 DESC;

-- [Q7] Which city has the most negative contribution margin per night order?
WITH ord AS (
    SELECT
        city,
        COUNT(*) AS night_orders,
        SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS total_cm1
    FROM fact_orders
    WHERE is_post_launch AND is_night
    GROUP BY 1
),
fixed_costs AS (
    SELECT city, SUM(night_store_cost) AS store_cost
    FROM fact_store_nights
    GROUP BY 1
)
SELECT
    o.city,
    o.night_orders,
    ROUND((o.total_cm1 - f.store_cost) / o.night_orders, 2) AS night_cm_per_order_inr
FROM ord o
JOIN fixed_costs f ON o.city = f.city
ORDER BY night_cm_per_order_inr ASC;

-- [Q8] Night repeat rate: of customers with at least one night order since launch, what % placed 2 or more?
WITH cust_night AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM fact_orders
    WHERE is_post_launch AND is_night
    GROUP BY 1
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN night_orders >= 2 THEN 1 ELSE 0 END) AS repeat_night_customers,
    ROUND(100.0 * AVG(CASE WHEN night_orders >= 2 THEN 1.0 ELSE 0.0 END), 2) AS night_repeat_rate_pct
FROM cust_night;

-- [Q9] Refund rate (refunded GMV as % of GMV) for night and for day orders since launch?
SELECT
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(refund_gmv), 2) AS refunded_gmv_inr,
    ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_rate_pct
FROM fact_orders
WHERE is_post_launch
GROUP BY 1
ORDER BY 1 DESC;

-- [Q10] How many duplicate order rows did you remove?
SELECT
    (SELECT COUNT(*) FROM raw_orders) AS raw_rows,
    (SELECT COUNT(*) FROM stg_orders_dedup) AS deduplicated_rows,
    (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM stg_orders_dedup) AS duplicate_rows_removed;

-- [Q11] How many raw rows have timestamps stamped in UTC?
SELECT
    COUNT(*) AS raw_rows_in_utc
FROM raw_orders
WHERE created_at LIKE '%Z';

-- [Q12] Experiment: night orders per assigned user in free-delivery vs control since launch, and % lift
WITH user_night AS (
    SELECT
        e.experiment_group,
        e.customer_id,
        COUNT(o.order_id) AS night_orders
    FROM dim_experiment e
    LEFT JOIN fact_orders o
        ON e.customer_id = o.customer_id
       AND o.is_post_launch
       AND o.is_night
    GROUP BY 1, 2
),
grp AS (
    SELECT
        experiment_group,
        COUNT(*) AS assigned_users,
        SUM(night_orders) AS total_night_orders,
        AVG(night_orders) AS opu
    FROM user_night
    GROUP BY 1
)
SELECT
    MAX(CASE WHEN experiment_group = 'control' THEN assigned_users END) AS control_users,
    ROUND(MAX(CASE WHEN experiment_group = 'control' THEN opu END), 4) AS control_night_orders_per_user,
    MAX(CASE WHEN experiment_group = 'free_delivery' THEN assigned_users END) AS free_delivery_users,
    ROUND(MAX(CASE WHEN experiment_group = 'free_delivery' THEN opu END), 4) AS free_delivery_night_orders_per_user,
    ROUND(
        100.0 * (
            MAX(CASE WHEN experiment_group = 'free_delivery' THEN opu END)
            - MAX(CASE WHEN experiment_group = 'control' THEN opu END)
        ) / MAX(CASE WHEN experiment_group = 'control' THEN opu END),
        2
    ) AS pct_lift
FROM grp;