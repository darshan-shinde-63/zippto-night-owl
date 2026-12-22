import sys
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
from scipy import stats

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB_PATH = Path("data/zippto.duckdb")
OUT_FILE = Path("data/experiment_and_bonus_results.txt")
lines: list[str] = []


def log(text: str = "") -> None:
    print(text)
    lines.append(str(text))


def diff_summary(name: str, trt: np.ndarray, ctrl: np.ndarray, n_boot: int = 2000, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    m_t, m_c = float(np.mean(trt)), float(np.mean(ctrl))
    diff = m_t - m_c
    rel = (diff / m_c * 100.0) if m_c != 0 else np.nan
    t_stat, p_val = stats.ttest_ind(trt, ctrl, equal_var=False)

    # Normal approx 95% CI
    se = np.sqrt(np.var(trt, ddof=1) / len(trt) + np.var(ctrl, ddof=1) / len(ctrl))
    ci_lo, ci_hi = diff - 1.96 * se, diff + 1.96 * se

    # Bootstrap 95% CI (robust to skew / zero inflation)
    idx_t = rng.integers(0, len(trt), size=(n_boot, len(trt)))
    idx_c = rng.integers(0, len(ctrl), size=(n_boot, len(ctrl)))
    boot_diffs = trt[idx_t].mean(axis=1) - ctrl[idx_c].mean(axis=1)
    b_lo, b_hi = np.percentile(boot_diffs, [2.5, 97.5])

    return {
        "metric": name,
        "control": round(m_c, 4),
        "free_delivery": round(m_t, 4),
        "abs_diff": round(diff, 4),
        "rel_lift_pct": round(rel, 2) if pd.notna(rel) else np.nan,
        "ci95_low": round(ci_lo, 4),
        "ci95_high": round(ci_hi, 4),
        "boot95_low": round(b_lo, 4),
        "boot95_high": round(b_hi, 4),
        "p_value": p_val,
    }


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)

    # =========================================================================
    # 1. M2 DEEP DIVE: HOURLY STORE-COST ALLOCATION & CITY x ARM ECONOMICS
    # =========================================================================
    log("=== 1. M2 DEEP DIVE: HOURLY NIGHT MARGIN (STORE COST = ₹575/STORE-HR) ===")
    hr_true = con.execute("""
        WITH hr_orders AS (
            SELECT
                hour_ist,
                COUNT(*) AS orders,
                SUM(gmv) AS gmv,
                SUM(discount) AS discount,
                SUM(delivery_fee) AS delivery_fee,
                SUM(refund_gmv) AS refund_gmv,
                SUM(rider_cost) AS rider_cost,
                SUM(packaging_cost) AS pkg_cost,
                AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) * 100 AS on_time_pct
            FROM fact_orders
            WHERE is_post_launch AND is_night
            GROUP BY 1
        ),
        store_hr_cost AS (
            SELECT SUM(night_store_cost) / 4.0 AS fixed_cost_per_hour_band
            FROM fact_store_nights
        )
        SELECT
            h.hour_ist,
            h.orders,
            ROUND(100.0 * h.orders / SUM(h.orders) OVER (), 1) AS order_share_pct,
            ROUND((0.22 * (h.gmv - h.discount) + h.delivery_fee - h.rider_cost - h.pkg_cost) / h.orders, 2) AS cm1_variable,
            ROUND(c.fixed_cost_per_hour_band / h.orders, 2) AS hourly_store_cost_per_ord,
            ROUND((0.22 * (h.gmv - h.discount) + h.delivery_fee - h.rider_cost - h.pkg_cost - c.fixed_cost_per_hour_band) / h.orders, 2) AS cm2_hourly_alloc,
            ROUND(0.22 * (h.gmv - h.discount) + h.delivery_fee - h.rider_cost - h.pkg_cost - c.fixed_cost_per_hour_band, 0) AS total_cm2_inr
        FROM hr_orders h
        CROSS JOIN store_hr_cost c
        ORDER BY 1
    """).df()
    log(hr_true.to_string(index=False))

    log("\n=== 2. CITY x EXPERIMENT ARM NIGHT UNIT ECONOMICS ===")
    city_arm = con.execute("""
        SELECT
            city,
            experiment_group,
            COUNT(*) AS orders,
            ROUND(AVG(gmv), 2) AS aov,
            ROUND(AVG(delivery_fee), 2) AS avg_fee,
            ROUND(AVG(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost), 2) AS cm1_var_per_ord,
            ROUND(AVG(allocated_night_store_cost), 2) AS alloc_store_per_ord,
            ROUND(AVG(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost - allocated_night_store_cost), 2) AS cm2_per_ord
        FROM fact_orders
        WHERE is_post_launch AND is_night
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).df()
    log(city_arm.to_string(index=False))

    log("\n=== 3. STORE-LEVEL NIGHT PERFORMANCE (ALL 16 NIGHT STORES) ===")
    store_perf = con.execute("""
        WITH ord AS (
            SELECT
                store_id,
                COUNT(*) AS orders,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS total_cm1,
                AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) * 100 AS on_time_pct,
                100.0 * SUM(refund_gmv) / SUM(gmv) AS refund_pct
            FROM fact_orders
            WHERE is_post_launch AND is_night
            GROUP BY 1
        ),
        sn AS (
            SELECT store_id, city, COUNT(*) AS nights, SUM(night_store_cost) AS total_fixed_cost
            FROM fact_store_nights
            GROUP BY 1, 2
        )
        SELECT
            sn.city,
            sn.store_id,
            o.orders,
            ROUND(o.orders * 1.0 / sn.nights, 1) AS ord_per_night,
            ROUND(o.total_cm1 / o.orders, 2) AS cm1_per_ord,
            ROUND((o.total_cm1 - sn.total_fixed_cost) / o.orders, 2) AS cm2_per_ord,
            ROUND(o.total_cm1 - sn.total_fixed_cost, 0) AS total_cm2_inr,
            ROUND(o.on_time_pct, 1) AS on_time_pct,
            ROUND(o.refund_pct, 2) AS refund_pct
        FROM sn
        JOIN ord o ON sn.store_id = o.store_id
        ORDER BY cm2_per_ord DESC
    """).df()
    log(store_perf.to_string(index=False))

    # =========================================================================
    # 2. M4 EXPERIMENT READOUT (SRM, PRE-LAUNCH BALANCE, ITT, CUPED, NOVELTY)
    # =========================================================================
    log("\n=== 4. M4 EXPERIMENT: RANDOMISATION & SRM CHECK ===")
    users = con.execute("""
        WITH pre AS (
            SELECT
                customer_id,
                COUNT(*) AS pre_orders,
                SUM(gmv) AS pre_gmv,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS pre_cm
            FROM fact_orders
            WHERE NOT is_post_launch
            GROUP BY 1
        ),
        post_night AS (
            SELECT
                customer_id,
                COUNT(*) AS night_orders,
                SUM(gmv) AS night_gmv,
                SUM(discount) AS night_discount,
                SUM(delivery_fee) AS night_fee,
                SUM(refund_gmv) AS night_refund_gmv,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS night_cm1,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost - allocated_night_store_cost) AS night_cm2
            FROM fact_orders
            WHERE is_post_launch AND is_night
            GROUP BY 1
        ),
        post_day AS (
            SELECT
                customer_id,
                COUNT(*) AS day_orders,
                SUM(gmv) AS day_gmv,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS day_cm1
            FROM fact_orders
            WHERE is_post_launch AND NOT is_night
            GROUP BY 1
        )
        SELECT
            e.customer_id,
            e.experiment_group,
            c.city,
            DATE_DIFF('day', c.signup_date, DATE '2026-09-28') AS tenure_days_at_launch,
            COALESCE(p.pre_orders, 0) AS pre_orders,
            COALESCE(p.pre_gmv, 0.0) AS pre_gmv,
            COALESCE(p.pre_cm, 0.0) AS pre_cm,
            COALESCE(pn.night_orders, 0) AS night_orders,
            CASE WHEN COALESCE(pn.night_orders, 0) > 0 THEN 1 ELSE 0 END AS night_converted,
            COALESCE(pn.night_gmv, 0.0) AS night_gmv,
            COALESCE(pn.night_fee, 0.0) AS night_fee,
            COALESCE(pn.night_refund_gmv, 0.0) AS night_refund_gmv,
            COALESCE(pn.night_cm1, 0.0) AS night_cm1,
            COALESCE(pn.night_cm2, 0.0) AS night_cm2,
            COALESCE(pd.day_orders, 0) AS post_day_orders,
            COALESCE(pd.day_gmv, 0.0) AS post_day_gmv,
            COALESCE(pd.day_cm1, 0.0) AS post_day_cm1,
            COALESCE(pn.night_orders, 0) + COALESCE(pd.day_orders, 0) AS post_total_orders,
            COALESCE(pn.night_cm1, 0.0) + COALESCE(pd.day_cm1, 0.0) AS post_total_cm1
        FROM dim_experiment e
        JOIN dim_customers c ON e.customer_id = c.customer_id
        LEFT JOIN pre p ON e.customer_id = p.customer_id
        LEFT JOIN post_night pn ON e.customer_id = pn.customer_id
        LEFT JOIN post_day pd ON e.customer_id = pd.customer_id
    """).df()

    n_trt = int((users["experiment_group"] == "free_delivery").sum())
    n_ctrl = int((users["experiment_group"] == "control").sum())
    chi2_srm, p_srm = stats.chisquare([n_trt, n_ctrl], f_exp=[len(users) / 2, len(users) / 2])
    log(f"Assigned users: free_delivery={n_trt:,} ({n_trt/len(users)*100:.3f}%) | control={n_ctrl:,} ({n_ctrl/len(users)*100:.3f}%)")
    log(f"SRM Chi-Square = {chi2_srm:.4f}, p-value = {p_srm:.4f} -> {'PASS (balanced 50/50)' if p_srm >= 0.01 else 'FAIL (SRM detected)'}")

    # City balance check
    ct_city = pd.crosstab(users["city"], users["experiment_group"])
    chi2_city, p_city, _, _ = stats.chi2_contingency(ct_city)
    log("\nCity x Experiment Group balance:")
    log(ct_city.to_string())
    log(f"City independence Chi-Square = {chi2_city:.4f}, p-value = {p_city:.4f}")

    # Pre-launch covariate balance (Weeks 1-8)
    trt_u = users[users["experiment_group"] == "free_delivery"]
    ctrl_u = users[users["experiment_group"] == "control"]
    pre_rows = [
        diff_summary("pre_orders (W1-8)", trt_u["pre_orders"].to_numpy(), ctrl_u["pre_orders"].to_numpy()),
        diff_summary("pre_gmv (W1-8)", trt_u["pre_gmv"].to_numpy(), ctrl_u["pre_gmv"].to_numpy()),
        diff_summary("tenure_days_at_launch", trt_u["tenure_days_at_launch"].to_numpy(), ctrl_u["tenure_days_at_launch"].to_numpy()),
    ]
    log("\nPre-launch Covariate Balance (Weeks 1-8):")
    log(pd.DataFrame(pre_rows)[["metric", "control", "free_delivery", "abs_diff", "rel_lift_pct", "p_value"]].to_string(index=False))

    # Core ITT Experiment Readout
    log("\n=== 5. M4 EXPERIMENT: CORE ITT & CONDITIONAL METRICS ===")
    itt_rows = [
        diff_summary("Night Conversion Rate (ITT)", trt_u["night_converted"].to_numpy(), ctrl_u["night_converted"].to_numpy()),
        diff_summary("Night Orders / Assigned User (ITT)", trt_u["night_orders"].to_numpy(), ctrl_u["night_orders"].to_numpy()),
        diff_summary("Night Orders / Active Night Buyer", trt_u.loc[trt_u["night_orders"] > 0, "night_orders"].to_numpy(), ctrl_u.loc[ctrl_u["night_orders"] > 0, "night_orders"].to_numpy()),
        diff_summary("Night GMV / Assigned User (ITT)", trt_u["night_gmv"].to_numpy(), ctrl_u["night_gmv"].to_numpy()),
        diff_summary("Night Variable CM1 / Assigned User (ITT)", trt_u["night_cm1"].to_numpy(), ctrl_u["night_cm1"].to_numpy()),
        diff_summary("Night Net CM2 / Assigned User (ITT)", trt_u["night_cm2"].to_numpy(), ctrl_u["night_cm2"].to_numpy()),
        diff_summary("Post-Launch DAY Orders / User (Halo/Cannib)", trt_u["post_day_orders"].to_numpy(), ctrl_u["post_day_orders"].to_numpy()),
        diff_summary("Post-Launch TOTAL Orders / User (Day+Night)", trt_u["post_total_orders"].to_numpy(), ctrl_u["post_total_orders"].to_numpy()),
        diff_summary("Post-Launch TOTAL Variable CM1 / User", trt_u["post_total_cm1"].to_numpy(), ctrl_u["post_total_cm1"].to_numpy()),
    ]
    # Order-level AOV & CM1 comparison
    night_ord = con.execute("""
        SELECT experiment_group, gmv,
               0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost AS cm1,
               0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost - allocated_night_store_cost AS cm2
        FROM fact_orders
        WHERE is_post_launch AND is_night
    """).df()
    itt_rows.append(
        diff_summary(
            "Night AOV (Order-level GMV)",
            night_ord.loc[night_ord["experiment_group"] == "free_delivery", "gmv"].to_numpy(),
            night_ord.loc[night_ord["experiment_group"] == "control", "gmv"].to_numpy(),
        )
    )
    itt_rows.append(
        diff_summary(
            "Night CM1 / Order (Order-level)",
            night_ord.loc[night_ord["experiment_group"] == "free_delivery", "cm1"].to_numpy(),
            night_ord.loc[night_ord["experiment_group"] == "control", "cm1"].to_numpy(),
        )
    )
    itt_df = pd.DataFrame(itt_rows)
    log(itt_df.to_string(index=False))

    # CUPED variance reduction on Night Orders / User using pre_orders
    cov = np.cov(users["night_orders"], users["pre_orders"])[0, 1]
    var_x = np.var(users["pre_orders"], ddof=1)
    theta = cov / var_x if var_x > 0 else 0.0
    users["night_orders_cuped"] = users["night_orders"] - theta * (users["pre_orders"] - users["pre_orders"].mean())
    cuped_res = diff_summary(
        "Night Orders / User (CUPED-adjusted)",
        users.loc[users["experiment_group"] == "free_delivery", "night_orders_cuped"].to_numpy(),
        users.loc[users["experiment_group"] == "control", "night_orders_cuped"].to_numpy(),
    )
    var_red = (1 - np.var(users["night_orders_cuped"]) / np.var(users["night_orders"])) * 100
    log(f"\nCUPED check: theta={theta:.4f}, variance reduction={var_red:.2f}%")
    log(pd.DataFrame([cuped_res]).to_string(index=False))

    # Cost per Incremental Night Order (CPIO)
    inc_orders_per_user = trt_u["night_orders"].mean() - ctrl_u["night_orders"].mean()
    inc_cm1_per_user = trt_u["night_cm1"].mean() - ctrl_u["night_cm1"].mean()
    inc_orders_total = inc_orders_per_user * n_trt
    fee_waived_total = n_trt * (trt_u["night_orders"].mean() * 25.0)
    log(f"\nIncremental Night Economics (Treatment group):")
    log(f"  Incremental night orders/user: +{inc_orders_per_user:.4f} (total ~{inc_orders_total:,.0f} extra night orders)")
    log(f"  Incremental Night CM1/user:    ₹{inc_cm1_per_user:+.2f}")
    log(f"  CM1 change per incremental night order: ₹{inc_cm1_per_user / inc_orders_per_user:+.2f}")
    log(f"  Total delivery fee waived (@₹25/order): ₹{fee_waived_total:,.0f} (₹{fee_waived_total / inc_orders_total:.2f} fee waived per incremental order)")

    # =========================================================================
    # 3. NOVELTY EFFECT CHECK (WEEK-BY-WEEK WEEKS 9-16)
    # =========================================================================
    log("\n=== 6. M4 NOVELTY EFFECT: WEEKLY TREATMENT LIFT (WEEKS 9-16) ===")
    wk_exp = con.execute("""
        WITH grp_sizes AS (
            SELECT experiment_group, COUNT(*) AS n_users
            FROM dim_experiment
            GROUP BY 1
        ),
        wk AS (
            SELECT
                o.week_num,
                o.experiment_group,
                COUNT(*) AS night_orders,
                COUNT(DISTINCT o.customer_id) AS active_night_users,
                AVG(o.gmv) AS aov
            FROM fact_orders o
            WHERE o.is_post_launch AND o.is_night
            GROUP BY 1, 2
        )
        SELECT
            w.week_num,
            w.week_num - 8 AS launch_week,
            MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders END) AS ctrl_orders,
            MAX(CASE WHEN w.experiment_group = 'free_delivery' THEN w.night_orders END) AS trt_orders,
            ROUND(MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders * 1.0 / g.n_users END), 5) AS ctrl_opu,
            ROUND(MAX(CASE WHEN w.experiment_group = 'free_delivery' THEN w.night_orders * 1.0 / g.n_users END), 5) AS trt_opu,
            ROUND(
                100.0 * (
                    MAX(CASE WHEN w.experiment_group = 'free_delivery' THEN w.night_orders * 1.0 / g.n_users END)
                    - MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders * 1.0 / g.n_users END)
                ) / MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders * 1.0 / g.n_users END),
                2
            ) AS lift_pct
        FROM wk w
        JOIN grp_sizes g ON w.experiment_group = g.experiment_group
        GROUP BY 1, 2
        ORDER BY 1
    """).df()
    log(wk_exp.to_string(index=False))

    # Linear trend test on weekly lift %
    slope, intercept, r_val, p_trend, _ = stats.linregress(wk_exp["launch_week"], wk_exp["lift_pct"])
    log(f"Weekly Lift % linear slope: {slope:+.3f} percentage points/week (R²={r_val**2:.3f}, p={p_trend:.4f})")

    # City-level experiment lift heterogeneity
    log("\n=== 7. EXPERIMENT LIFT BY CITY (HETEROGENEITY CHECK) ===")
    city_exp = users.groupby(["city", "experiment_group"]).agg(
        users=("customer_id", "size"),
        conv=("night_converted", "mean"),
        opu=("night_orders", "mean"),
        cm1_pu=("night_cm1", "mean"),
    ).unstack("experiment_group")
    out_ce = pd.DataFrame({
        "ctrl_opu": city_exp[("opu", "control")].round(4),
        "trt_opu": city_exp[("opu", "free_delivery")].round(4),
        "lift_pct": ((city_exp[("opu", "free_delivery")] - city_exp[("opu", "control")]) / city_exp[("opu", "control")] * 100).round(2),
        "ctrl_cm1_pu": city_exp[("cm1_pu", "control")].round(2),
        "trt_cm1_pu": city_exp[("cm1_pu", "free_delivery")].round(2),
    })
    log(out_ce.to_string())

    # =========================================================================
    # 4. WALKTHROUGH KILL-SHOT: RIDER CONTENTION / SUTVA CHECK
    # =========================================================================
    log("\n=== 8. RIDER CONTENTION & SUTVA INTERFERENCE CHECK ===")
    sutva = con.execute("""
        WITH sn_load AS (
            SELECT
                store_id,
                order_date_ist,
                COUNT(*) AS store_night_orders,
                AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) * 100 AS on_time_pct,
                AVG(delivered_minutes) AS avg_deliv_min,
                100.0 * SUM(refund_gmv) / SUM(gmv) AS refund_pct
            FROM fact_orders
            WHERE is_post_launch AND is_night
            GROUP BY 1, 2
        )
        SELECT
            CASE
                WHEN store_night_orders < 25 THEN '1_Low (<25)'
                WHEN store_night_orders < 40 THEN '2_Med (25-39)'
                WHEN store_night_orders < 55 THEN '3_High (40-54)'
                ELSE '4_Peak (55+)'
            END AS load_bucket,
            COUNT(*) AS store_nights,
            ROUND(AVG(store_night_orders), 1) AS avg_orders,
            ROUND(AVG(avg_deliv_min), 2) AS avg_deliv_min,
            ROUND(AVG(on_time_pct), 2) AS on_time_pct,
            ROUND(AVG(refund_pct), 2) AS refund_pct
        FROM sn_load
        GROUP BY 1
        ORDER BY 1
    """).df()
    log(sutva.to_string(index=False))

    # =========================================================================
    # 5. BONUS 1: DO NIGHT USERS ORDER MORE DURING THE DAY? (NAIVE vs DiD vs RCT)
    # =========================================================================
    log("\n=== 9. BONUS 1: DAYTIME HALO EFFECT (NAIVE vs DiD vs RANDOMIZED RCT) ===")
    users["is_night_user"] = users["night_orders"] > 0
    users["day_order_delta"] = users["post_day_orders"] - users["pre_orders"]
    halo_tbl = users.groupby("is_night_user").agg(
        n_users=("customer_id", "size"),
        pre_day_orders=("pre_orders", "mean"),
        post_day_orders=("post_day_orders", "mean"),
        delta_day_orders=("day_order_delta", "mean"),
    ).round(4)
    log(halo_tbl.to_string())

    did_res = diff_summary(
        "DiD: (Post-Pre Day Orders) Night Adopters vs Non-Adopters",
        users.loc[users["is_night_user"], "day_order_delta"].to_numpy(),
        users.loc[~users["is_night_user"], "day_order_delta"].to_numpy(),
    )
    log("\nDiD statistical test:")
    log(pd.DataFrame([did_res])[["metric", "control", "free_delivery", "abs_diff", "ci95_low", "ci95_high", "p_value"]].rename(
        columns={"control": "non_night_users", "free_delivery": "night_users"}
    ).to_string(index=False))

    # Also check by night order intensity (0, 1, 2-4, 5+)
    users["night_tier"] = pd.cut(users["night_orders"], bins=[-1, 0, 1, 4, 1000], labels=["0_None", "1_Once", "2_4_Repeat", "5+_Power"])
    log("\nDaytime pre vs post orders by Night Order Tier:")
    log(users.groupby("night_tier", observed=False).agg(
        users=("customer_id", "size"),
        pre_day=("pre_orders", "mean"),
        post_day=("post_day_orders", "mean"),
        delta_day=("day_order_delta", "mean"),
        pct_change=("day_order_delta", lambda s: np.nan),
    ).assign(pct_change=lambda d: ((d["post_day"] - d["pre_day"]) / d["pre_day"] * 100).round(2)).round(3).to_string())

    # =========================================================================
    # 6. BONUS 2: 4-WEEK NIGHT DEMAND FORECAST (SEASONAL + TREND + BACKTEST)
    # =========================================================================
    log("\n=== 10. BONUS 2: 4-WEEK NIGHT DEMAND FORECAST & 2-WEEK BACKTEST ===")
    daily = con.execute("""
        SELECT
            order_date_ist AS dt,
            EXTRACT(DOW FROM order_date_ist)::INTEGER AS dow,
            COUNT(*) AS night_orders
        FROM fact_orders
        WHERE is_post_launch AND is_night
        GROUP BY 1, 2
        ORDER BY 1
    """).df()
    daily["t"] = np.arange(len(daily))

    def fit_predict_seasonal_trend(train_df: pd.DataFrame, pred_df: pd.DataFrame) -> tuple[np.ndarray, float]:
        # Simple, explainable OLS: y = intercept + beta * t + DOW dummies
        X_tr = pd.get_dummies(train_df[["t", "dow"]], columns=["dow"], drop_first=True, dtype=float)
        X_tr.insert(0, "const", 1.0)
        y_tr = train_df["night_orders"].to_numpy(dtype=float)
        beta, _, _, _ = np.linalg.lstsq(X_tr.to_numpy(), y_tr, rcond=None)
        resid_std = float(np.std(y_tr - X_tr.to_numpy() @ beta, ddof=X_tr.shape[1]))

        X_pr = pd.get_dummies(pred_df[["t", "dow"]], columns=["dow"], drop_first=True, dtype=float)
        X_pr.insert(0, "const", 1.0)
        X_pr = X_pr.reindex(columns=X_tr.columns, fill_value=0.0)
        return X_pr.to_numpy() @ beta, resid_std

    # Backtest: train Weeks 9-14 (first 42 days), validate Weeks 15-16 (last 14 days)
    tr_bt, va_bt = daily.iloc[:42].copy(), daily.iloc[42:].copy()
    bt_pred, _ = fit_predict_seasonal_trend(tr_bt, va_bt)
    mae = float(np.mean(np.abs(va_bt["night_orders"].to_numpy() - bt_pred)))
    mape = float(np.mean(np.abs((va_bt["night_orders"].to_numpy() - bt_pred) / va_bt["night_orders"].to_numpy())) * 100)
    log(f"2-Week Rolling Backtest (Days 43-56): MAE = {mae:.1f} orders/night | MAPE = {mape:.2f}%")

    # Full fit on all 56 days -> forecast next 28 days (Weeks 17-20)
    future_dates = pd.date_range(pd.Timestamp(daily["dt"].max()) + pd.Timedelta(days=1), periods=28, freq="D")
    fut = pd.DataFrame({
        "dt": future_dates.date,
        "dow": ((future_dates.dayofweek + 1) % 7),  # match DuckDB DOW: 0=Sun..6=Sat
        "t": np.arange(len(daily), len(daily) + 28),
        "forecast_week": np.repeat([17, 18, 19, 20], 7),
    })
    fut_pred, resid_std = fit_predict_seasonal_trend(daily, fut)
    fut["pred_orders"] = fut_pred
    fut["lo95"] = np.maximum(0, fut_pred - 1.96 * resid_std)
    fut["hi95"] = fut_pred + 1.96 * resid_std

    wk_fc = fut.groupby("forecast_week").agg(
        start_date=("dt", "min"),
        end_date=("dt", "max"),
        forecast_night_orders=("pred_orders", "sum"),
        ci95_low=("lo95", "sum"),
        ci95_high=("hi95", "sum"),
    ).round(0)
    log("\n4-Week Night Demand Forecast (Weeks 17-20):")
    log(wk_fc.to_string())
    log(f"Total 4-week forecast: {fut['pred_orders'].sum():,.0f} night orders (daily residual std = {resid_std:.1f})")

    OUT_FILE.write_text("\n".join(lines), encoding="utf-8")
    log(f"\nSaved results to: {OUT_FILE.resolve()}")
    con.close()


if __name__ == "__main__":
    main()