import sys
from pathlib import Path
import duckdb

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB_PATH = Path("data/zippto.duckdb")
SQL_CLEAN = Path("sql/02_clean_pipeline.sql")
CLEAN_DIR = Path("data/clean")
OUT_PREVIEW = Path("data/warehouse_preview.txt")
lines: list[str] = []


def log(text: str = "") -> None:
    print(text)
    lines.append(str(text))


def main() -> None:
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    con = duckdb.connect(str(DB_PATH))
    con.execute(SQL_CLEAN.read_text(encoding="utf-8"))

    # Export clean compact parquet files (used by notebooks + Streamlit app)
    for tbl in ["fact_orders", "fact_store_nights", "dim_customers", "dim_experiment", "dim_stores", "dim_rider_cost"]:
        out_p = CLEAN_DIR / f"{tbl}.parquet"
        con.execute(f"COPY {tbl} TO '{out_p.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")

    log("=== M1: DATA QUALITY AUDIT SUMMARY ===")
    audit = con.execute("""
        SELECT '01_raw_rows' AS step, COUNT(*) AS rows FROM raw_orders
        UNION ALL SELECT '02_raw_utc_rows (Q11)', COUNT(*) FROM raw_orders WHERE created_at LIKE '%Z'
        UNION ALL SELECT '03_raw_non_standard_city', COUNT(*) FROM stg_orders_normalized WHERE raw_city <> city
        UNION ALL SELECT '04_duplicate_rows_removed (Q10)', (SELECT COUNT(*) FROM raw_orders) - (SELECT COUNT(*) FROM stg_orders_dedup)
        UNION ALL SELECT '05_rows_after_dedup', COUNT(*) FROM stg_orders_dedup
        UNION ALL SELECT '06_test_rows_removed_after_dedup', COUNT(*) FROM stg_orders_dedup WHERE is_test
        UNION ALL SELECT '07_cancelled_rows_excluded', COUNT(*) FROM stg_orders_dedup WHERE NOT is_test AND status = 'CANCELLED'
        UNION ALL SELECT '08_refund_rows_linked_to_parent', COUNT(*) FROM clean_refunds
        UNION ALL SELECT '09_clean_delivered_orders (Q1)', COUNT(*) FROM fact_orders
        UNION ALL SELECT '10_store_nights_spine (16x56)', COUNT(*) FROM fact_store_nights
        UNION ALL SELECT '11_zero_order_store_nights', COUNT(*) FROM fact_store_nights WHERE night_orders = 0
    """).df()
    log(audit.to_string(index=False))

    log("\n=== PREVIEW: Q1-Q12 (USING CLEAN fact_orders) ===")

    q1 = con.execute("SELECT COUNT(*) AS delivered_orders_all_16w FROM fact_orders").df()
    log("\n[Q1] Delivered orders (all 16 weeks):\n" + q1.to_string(index=False))

    q2 = con.execute("""
        SELECT
            ROW_NUMBER() OVER (ORDER BY SUM(net_gmv) DESC) AS rank,
            city,
            COUNT(*) AS orders,
            ROUND(SUM(gmv), 2) AS gross_gmv,
            ROUND(SUM(refund_gmv), 2) AS refunded_gmv,
            ROUND(SUM(net_gmv), 2) AS net_gmv
        FROM fact_orders
        WHERE is_post_launch
        GROUP BY city
        ORDER BY net_gmv DESC
    """).df()
    log("\n[Q2] Net GMV by city since launch:\n" + q2.to_string(index=False))

    q3 = con.execute("""
        SELECT
            COUNT(*) AS total_post_launch_orders,
            SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
            ROUND(100.0 * AVG(CASE WHEN is_night THEN 1.0 ELSE 0.0 END), 4) AS night_order_share_pct
        FROM fact_orders
        WHERE is_post_launch
    """).df()
    log("\n[Q3] Night share of orders since launch (%):\n" + q3.to_string(index=False))

    q4_q5_q9 = con.execute("""
        SELECT
            CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
            COUNT(*) AS orders,
            ROUND(AVG(gmv), 2) AS aov_gross_gmv,
            ROUND(AVG(net_gmv), 2) AS aov_net_gmv,
            ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
            ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_rate_pct
        FROM fact_orders
        WHERE is_post_launch
        GROUP BY 1
        ORDER BY 1 DESC
    """).df()
    log("\n[Q4, Q5, Q9] AOV, On-Time %, Refund Rate (post-launch):\n" + q4_q5_q9.to_string(index=False))

    # Compare 3 margin accounting definitions for Q6 & Q7
    q6_compare = con.execute("""
        WITH base AS (
            SELECT
                CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS shift,
                COUNT(*) AS orders,
                SUM(gmv) AS gross_gmv,
                SUM(refund_gmv) AS refund_gmv,
                SUM(discount) AS discount,
                SUM(delivery_fee) AS delivery_fee,
                SUM(rider_cost) AS rider_cost,
                SUM(packaging_cost) AS packaging_cost,
                SUM(allocated_night_store_cost) AS store_cost,
                MAX(gross_margin_rate) AS gm_rate
            FROM fact_orders
            WHERE is_post_launch
            GROUP BY 1
        )
        SELECT
            shift,
            orders,
            -- Definition A: Literal cost_sheet (no refund deduction in net_rev)
            ROUND((gm_rate * (gross_gmv - discount) + delivery_fee - rider_cost - packaging_cost - store_cost) / orders, 2) AS cm_A_no_refund,
            -- Definition B: Net GMV basis (22% of (GMV - refunds - discount) + fee - costs)
            ROUND((gm_rate * (gross_gmv - refund_gmv - discount) + delivery_fee - rider_cost - packaging_cost - store_cost) / orders, 2) AS cm_B_margin_on_net_gmv,
            -- Definition C: Full refund loss (22% of (GMV - discount) + fee - refunds - costs)
            ROUND((gm_rate * (gross_gmv - discount) + delivery_fee - refund_gmv - rider_cost - packaging_cost - store_cost) / orders, 2) AS cm_C_full_refund_hit,
            -- Breakdown per order
            ROUND(gm_rate * (gross_gmv - discount) / orders, 2) AS gross_margin_per_ord,
            ROUND(delivery_fee / orders, 2) AS deliv_fee_per_ord,
            ROUND(refund_gmv / orders, 2) AS refund_per_ord,
            ROUND(rider_cost / orders, 2) AS rider_per_ord,
            ROUND(packaging_cost / orders, 2) AS pkg_per_ord,
            ROUND(store_cost / orders, 2) AS store_per_ord
        FROM base
        ORDER BY 1 DESC
    """).df()
    log("\n[Q6] Contribution Margin per Order Comparison (Definitions A / B / C):\n" + q6_compare.to_string(index=False))

    q7_city = con.execute("""
        WITH base AS (
            SELECT
                city,
                COUNT(*) AS night_orders,
                SUM(gmv) AS gross_gmv,
                SUM(refund_gmv) AS refund_gmv,
                SUM(discount) AS discount,
                SUM(delivery_fee) AS delivery_fee,
                SUM(rider_cost) AS rider_cost,
                SUM(packaging_cost) AS packaging_cost,
                SUM(allocated_night_store_cost) AS store_cost,
                MAX(gross_margin_rate) AS gm_rate
            FROM fact_orders
            WHERE is_post_launch AND is_night
            GROUP BY 1
        )
        SELECT
            city,
            night_orders,
            ROUND(gross_gmv / night_orders, 2) AS night_aov,
            ROUND(store_cost / night_orders, 2) AS store_cost_per_ord,
            ROUND((gm_rate * (gross_gmv - discount) + delivery_fee - rider_cost - packaging_cost - store_cost) / night_orders, 2) AS cm_A_no_refund,
            ROUND((gm_rate * (gross_gmv - refund_gmv - discount) + delivery_fee - rider_cost - packaging_cost - store_cost) / night_orders, 2) AS cm_B_margin_on_net_gmv,
            ROUND((gm_rate * (gross_gmv - discount) + delivery_fee - refund_gmv - rider_cost - packaging_cost - store_cost) / night_orders, 2) AS cm_C_full_refund_hit
        FROM base
        ORDER BY cm_A_no_refund ASC
    """).df()
    log("\n[Q7] Night Contribution Margin by City (Definitions A / B / C):\n" + q7_city.to_string(index=False))

    q8 = con.execute("""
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
        FROM cust_night
    """).df()
    log("\n[Q8] Night Repeat Rate:\n" + q8.to_string(index=False))

    q12 = con.execute("""
        WITH exp_orders AS (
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
        agg AS (
            SELECT
                experiment_group,
                COUNT(*) AS assigned_users,
                SUM(night_orders) AS total_night_orders,
                AVG(night_orders) AS night_orders_per_user
            FROM exp_orders
            GROUP BY 1
        )
        SELECT
            experiment_group,
            assigned_users,
            total_night_orders,
            ROUND(night_orders_per_user, 6) AS night_orders_per_user
        FROM agg
        ORDER BY experiment_group
    """).df()
    log("\n[Q12] Experiment Night Orders per Assigned User:\n" + q12.to_string(index=False))
    ctrl = q12.loc[q12["experiment_group"] == "control", "night_orders_per_user"].iloc[0]
    trt = q12.loc[q12["experiment_group"] == "free_delivery", "night_orders_per_user"].iloc[0]
    log(f"Experiment % Lift (free_delivery vs control): {(trt - ctrl) / ctrl * 100:.2f}%")

    # Also preview night margin by hour (00, 01, 02, 03)
    hr_preview = con.execute("""
        SELECT
            hour_ist,
            COUNT(*) AS orders,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
            ROUND(100.0 * SUM(refund_gmv) / SUM(gmv), 2) AS refund_pct,
            ROUND((0.22 * SUM(gmv - discount) + SUM(delivery_fee) - SUM(rider_cost) - SUM(packaging_cost) - SUM(allocated_night_store_cost)) / COUNT(*), 2) AS cm_A,
            ROUND((0.22 * SUM(gmv - refund_gmv - discount) + SUM(delivery_fee) - SUM(rider_cost) - SUM(packaging_cost) - SUM(allocated_night_store_cost)) / COUNT(*), 2) AS cm_B,
            ROUND((0.22 * SUM(gmv - discount) + SUM(delivery_fee) - SUM(refund_gmv) - SUM(rider_cost) - SUM(packaging_cost) - SUM(allocated_night_store_cost)) / COUNT(*), 2) AS cm_C
        FROM fact_orders
        WHERE is_post_launch AND is_night
        GROUP BY 1
        ORDER BY 1
    """).df()
    log("\n=== BONUS PREVIEW: NIGHT METRICS BY HOUR (00-03 IST) ===\n" + hr_preview.to_string(index=False))

    OUT_PREVIEW.write_text("\n".join(lines), encoding="utf-8")
    log(f"\nSaved preview to: {OUT_PREVIEW.resolve()}")
    con.close()


if __name__ == "__main__":
    main()