-- =============================================================================
-- M1: Data Quality Audit Queries (Before vs. After Counts & Planted Issues)
-- =============================================================================

-- 1. End-to-End Cleaning Funnel (Row Lineage)
SELECT '01_raw_order_rows' AS audit_step, COUNT(*) AS row_count FROM raw_orders
UNION ALL SELECT '02_raw_utc_timestamps_legacy_pos', COUNT(*) FROM raw_orders WHERE created_at LIKE '%Z'
UNION ALL SELECT '03_raw_non_standard_city_spellings', COUNT(*) FROM stg_orders_normalized WHERE raw_city <> city
UNION ALL SELECT '04_duplicate_order_rows_removed', (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM stg_orders_dedup)
UNION ALL SELECT '05_unique_order_rows_after_dedup', COUNT(*) FROM stg_orders_dedup
UNION ALL SELECT '06_test_orders_removed_after_dedup', COUNT(*) FROM stg_orders_dedup WHERE is_test
UNION ALL SELECT '07_cancelled_orders_excluded', COUNT(*) FROM stg_orders_dedup WHERE NOT is_test AND status = 'CANCELLED'
UNION ALL SELECT '08_refund_rows_linked_to_parent', COUNT(*) FROM clean_refunds
UNION ALL SELECT '09_clean_delivered_orders', COUNT(*) FROM fact_orders;

-- 2. City Spelling Variants Detected in Raw Data
SELECT
    raw_city,
    city AS standardized_city,
    COUNT(*) AS raw_rows
FROM stg_orders_normalized
GROUP BY 1, 2
ORDER BY 2, 3 DESC;

-- 3. Mixed Timestamp Impact: UTC Rows Flipping Across Midnight (00:00-04:00 IST)
WITH tz_check AS (
    SELECT
        source_system,
        is_utc_raw,
        EXTRACT(HOUR FROM CAST(REPLACE(REPLACE(raw_created_at, 'T', ' '), 'Z', '') AS TIMESTAMP)) AS raw_hour,
        EXTRACT(HOUR FROM created_at_ist) AS ist_hour
    FROM stg_orders_normalized
)
SELECT
    source_system,
    COUNT(*) AS raw_rows,
    SUM(CASE WHEN is_utc_raw THEN 1 ELSE 0 END) AS utc_rows,
    SUM(CASE WHEN (raw_hour BETWEEN 0 AND 3) <> (ist_hour BETWEEN 0 AND 3) THEN 1 ELSE 0 END) AS night_day_boundary_flips
FROM tz_check
GROUP BY 1
ORDER BY 1;

-- 4. Duplicate Breakdown (Exact Raw vs Cross-System/Spelling Duplicates)
WITH exact_raw AS (
    SELECT COUNT(*) - COUNT(DISTINCT (
        order_id, customer_id, store_id, rider_id, city, created_at,
        source_system, status, gmv, discount, delivery_fee, promo_code,
        promised_minutes, delivered_minutes, is_test
    )) AS exact_raw_dups
    FROM raw_orders
),
id_dups AS (
    SELECT COUNT(*) - COUNT(DISTINCT order_id) AS total_id_dups
    FROM raw_orders
)
SELECT
    exact_raw_dups,
    total_id_dups - exact_raw_dups AS cross_system_or_city_variant_dups,
    total_id_dups
FROM exact_raw, id_dups;

-- 5. Refund Timestamp 6-Hour Lag Audit (Why Parent-Order Join Matters)
SELECT
    COUNT(*) AS total_refunds,
    SUM(CASE WHEN (EXTRACT(HOUR FROM refund_created_at_ist) BETWEEN 0 AND 3) <> o.is_night THEN 1 ELSE 0 END) AS refunds_crossing_night_boundary,
    SUM(CASE WHEN (refund_created_at_ist >= TIMESTAMP '2026-09-28 00:00:00') <> o.is_post_launch THEN 1 ELSE 0 END) AS refunds_crossing_launch_date,
    SUM(CASE WHEN CAST(refund_created_at_ist AS DATE) > DATE '2026-11-22' THEN 1 ELSE 0 END) AS refunds_spilling_into_week_17
FROM clean_refunds r
JOIN fact_orders o ON r.parent_order_id = o.order_id;