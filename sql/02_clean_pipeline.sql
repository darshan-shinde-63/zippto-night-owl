-- =============================================================================
-- Zippto Night Owl: Deterministic Cleaning & Fact-Table Pipeline (DuckDB SQL)
-- =============================================================================

-- 1. Load raw tables (force VARCHAR on created_at & IDs so DuckDB never applies
--    the local machine's timezone before we explicitly convert UTC -> IST)
CREATE OR REPLACE TABLE raw_orders AS
SELECT *
FROM read_csv_auto(
    'data/raw/orders.csv',
    header = TRUE,
    types = {
        'order_id': 'VARCHAR',
        'customer_id': 'VARCHAR',
        'store_id': 'VARCHAR',
        'rider_id': 'VARCHAR',
        'city': 'VARCHAR',
        'created_at': 'VARCHAR',
        'source_system': 'VARCHAR',
        'status': 'VARCHAR',
        'promo_code': 'VARCHAR'
    }
);

CREATE OR REPLACE TABLE dim_customers AS
SELECT
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(city AS VARCHAR) AS city,
    CAST(signup_date AS DATE) AS signup_date
FROM read_csv_auto('data/raw/customers.csv', header = TRUE);

CREATE OR REPLACE TABLE dim_stores AS
SELECT
    CAST(store_id AS VARCHAR) AS store_id,
    CAST(city AS VARCHAR) AS city,
    CAST(night_enabled AS BOOLEAN) AS night_enabled
FROM read_csv_auto('data/raw/stores.csv', header = TRUE);

CREATE OR REPLACE TABLE dim_riders AS
SELECT
    CAST(rider_id AS VARCHAR) AS rider_id,
    CAST(city AS VARCHAR) AS city
FROM read_csv_auto('data/raw/riders.csv', header = TRUE);

CREATE OR REPLACE TABLE dim_experiment AS
SELECT
    CAST(customer_id AS VARCHAR) AS customer_id,
    CAST(experiment_group AS VARCHAR) AS experiment_group,
    CAST(assigned_at AS DATE) AS assigned_at
FROM read_csv_auto('data/raw/experiment_assignment.csv', header = TRUE);

CREATE OR REPLACE TABLE dim_rider_cost AS
SELECT
    CAST(hour AS INTEGER) AS hour_ist,
    CAST(rider_cost_per_order AS DOUBLE) AS rider_cost
FROM read_csv_auto('data/raw/cost_rider_by_hour.csv', header = TRUE);

CREATE OR REPLACE TABLE dim_cost_sheet AS
SELECT
    CAST(gross_margin_on_goods AS DOUBLE) AS gross_margin_rate,
    CAST(packaging_cost_per_order AS DOUBLE) AS packaging_cost,
    CAST(night_store_cost_per_store_per_night_inr AS DOUBLE) AS night_store_cost_per_night
FROM read_json_auto('data/raw/cost_sheet.json');

-- 2. Standardize city spellings & convert UTC (legacy_pos '...Z') -> naive IST
--    IST has no daylight saving time (fixed UTC + 05:30 = +330 minutes).
CREATE OR REPLACE TABLE stg_orders_normalized AS
SELECT
    order_id,
    customer_id,
    store_id,
    rider_id,
    city AS raw_city,
    CASE LOWER(TRIM(city))
        WHEN 'bengaluru' THEN 'Bengaluru'
        WHEN 'bangalore' THEN 'Bengaluru'
        WHEN 'blr'       THEN 'Bengaluru'
        WHEN 'mumbai'    THEN 'Mumbai'
        WHEN 'bombay'    THEN 'Mumbai'
        WHEN 'gurugram'  THEN 'Gurugram'
        WHEN 'gurgaon'   THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad'
        WHEN 'hyd'       THEN 'Hyderabad'
        ELSE 'UNKNOWN'
    END AS city,
    created_at AS raw_created_at,
    source_system,
    (created_at LIKE '%Z') AS is_utc_raw,
    CASE
        WHEN created_at LIKE '%Z' THEN
            CAST(REPLACE(REPLACE(created_at, 'T', ' '), 'Z', '') AS TIMESTAMP)
            + INTERVAL 330 MINUTE
        ELSE
            CAST(created_at AS TIMESTAMP)
    END AS created_at_ist,
    status,
    CAST(gmv AS DOUBLE) AS gmv,
    CAST(discount AS DOUBLE) AS discount,
    CAST(delivery_fee AS DOUBLE) AS delivery_fee,
    NULLIF(TRIM(promo_code), '') AS promo_code,
    CAST(promised_minutes AS INTEGER) AS promised_minutes,
    CAST(delivered_minutes AS DOUBLE) AS delivered_minutes,
    CAST(is_test AS BOOLEAN) AS is_test
FROM raw_orders;

-- 3. Deduplicate on order_id AFTER city + IST normalization.
--    All normalized fields are 100% identical across duplicate pairs;
--    we deterministically prefer source_system = 'app' as tie-breaker.
CREATE OR REPLACE TABLE stg_orders_dedup AS
WITH ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY
                CASE WHEN source_system = 'app' THEN 0 ELSE 1 END,
                raw_created_at,
                raw_city
        ) AS rn
    FROM stg_orders_normalized
)
SELECT * EXCLUDE (rn)
FROM ranked
WHERE rn = 1;

-- 4. Split clean refunds (linked to parent delivered order_id by stripping '-R')
CREATE OR REPLACE TABLE clean_refunds AS
SELECT
    order_id AS refund_order_id,
    REPLACE(order_id, '-R', '') AS parent_order_id,
    created_at_ist AS refund_created_at_ist,
    ABS(gmv) AS refund_gmv
FROM stg_orders_dedup
WHERE NOT is_test
  AND status = 'REFUNDED';

-- 5. Clean delivered orders (non-test, deduplicated, IST-enriched, refund-linked)
CREATE OR REPLACE TABLE clean_delivered_orders AS
SELECT
    o.order_id,
    o.customer_id,
    o.store_id,
    o.rider_id,
    o.city,
    o.created_at_ist,
    CAST(o.created_at_ist AS DATE) AS order_date_ist,
    EXTRACT(HOUR FROM o.created_at_ist)::INTEGER AS hour_ist,
    EXTRACT(DOW FROM o.created_at_ist)::INTEGER AS dow_ist,
    CAST(((CAST(o.created_at_ist AS DATE) - DATE '2026-08-03') // 7) + 1 AS INTEGER) AS week_num,
    (o.created_at_ist >= TIMESTAMP '2026-09-28 00:00:00') AS is_post_launch,
    (EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 0 AND 3) AS is_night,
    CASE
        WHEN EXTRACT(HOUR FROM o.created_at_ist) = 0 THEN '00:00-01:00'
        WHEN EXTRACT(HOUR FROM o.created_at_ist) = 1 THEN '01:00-02:00'
        WHEN EXTRACT(HOUR FROM o.created_at_ist) = 2 THEN '02:00-03:00'
        WHEN EXTRACT(HOUR FROM o.created_at_ist) = 3 THEN '03:00-04:00'
        WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 6 AND 11 THEN '06:00-12:00 (Morning)'
        WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 12 AND 17 THEN '12:00-18:00 (Afternoon)'
        WHEN EXTRACT(HOUR FROM o.created_at_ist) BETWEEN 18 AND 21 THEN '18:00-22:00 (Evening)'
        ELSE '22:00-24:00 (Late Eve)'
    END AS hour_band,
    o.source_system,
    o.is_utc_raw,
    o.gmv,
    o.discount,
    o.delivery_fee,
    o.promo_code,
    o.promised_minutes,
    o.delivered_minutes,
    (o.delivered_minutes <= o.promised_minutes) AS is_on_time,
    (r.parent_order_id IS NOT NULL) AS is_refunded,
    COALESCE(r.refund_gmv, 0.0) AS refund_gmv,
    (o.gmv - COALESCE(r.refund_gmv, 0.0)) AS net_gmv,
    r.refund_created_at_ist,
    s.night_enabled,
    c.signup_date,
    e.experiment_group,
    rc.rider_cost,
    cs.packaging_cost,
    cs.gross_margin_rate
FROM stg_orders_dedup o
LEFT JOIN clean_refunds r      ON o.order_id = r.parent_order_id
LEFT JOIN dim_stores s         ON o.store_id = s.store_id
LEFT JOIN dim_customers c      ON o.customer_id = c.customer_id
LEFT JOIN dim_experiment e     ON o.customer_id = e.customer_id
LEFT JOIN dim_rider_cost rc    ON EXTRACT(HOUR FROM o.created_at_ist)::INTEGER = rc.hour_ist
CROSS JOIN dim_cost_sheet cs
WHERE NOT o.is_test
  AND o.status = 'DELIVERED';

-- 6. Explicit Store-Night Spine (every night-enabled store x every post-launch night)
--    Ensures fixed night-store costs include store-nights with 0 orders if any occur.
CREATE OR REPLACE TABLE fact_store_nights AS
WITH post_launch_dates AS (
    SELECT DISTINCT order_date_ist AS night_date
    FROM clean_delivered_orders
    WHERE is_post_launch
),
night_counts AS (
    SELECT
        store_id,
        order_date_ist AS night_date,
        COUNT(*) AS night_orders
    FROM clean_delivered_orders
    WHERE is_post_launch AND is_night
    GROUP BY 1, 2
)
SELECT
    s.store_id,
    s.city,
    d.night_date,
    CAST(((d.night_date - DATE '2026-08-03') // 7) + 1 AS INTEGER) AS week_num,
    COALESCE(nc.night_orders, 0) AS night_orders,
    cs.night_store_cost_per_night AS night_store_cost
FROM dim_stores s
CROSS JOIN post_launch_dates d
CROSS JOIN dim_cost_sheet cs
LEFT JOIN night_counts nc
    ON s.store_id = nc.store_id AND d.night_date = nc.night_date
WHERE s.night_enabled;

-- 7. Final enriched fact table with allocated night_store_cost per night order
CREATE OR REPLACE TABLE fact_orders AS
SELECT
    o.*,
    CASE
        WHEN o.is_post_launch AND o.is_night AND sn.night_orders > 0
            THEN sn.night_store_cost / sn.night_orders
        ELSE 0.0
    END AS allocated_night_store_cost
FROM clean_delivered_orders o
LEFT JOIN fact_store_nights sn
    ON o.store_id = sn.store_id
   AND o.order_date_ist = sn.night_date
   AND o.is_post_launch
   AND o.is_night;