from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from scipy import stats
import streamlit as st

from chat_engine import PRESET_QUESTIONS, answer_question

st.set_page_config(
    page_title="Zippto Night Owl | Unit Economics & Experiment Dashboard",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Clean, minimalist executive styling
st.markdown(
    """
    <style>
        .block-container { padding-top: 1.4rem; padding-bottom: 2rem; }
        div[data-testid="stMetric"] {
            background-color: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
            padding: 12px 16px;
        }
        div[data-testid="stMetricLabel"] { font-size: 0.85rem; color: #475569; }
        .verdict-banner {
            background: linear-gradient(90deg, #0f172a 0%, #1e293b 100%);
            color: #f8fafc;
            padding: 14px 20px;
            border-radius: 10px;
            margin-bottom: 1rem;
            border-left: 5px solid #f59e0b;
        }
        .verdict-banner strong { color: #fbbf24; }
    </style>
    """,
    unsafe_allow_html=True,
)

CLEAN_DIR = Path(__file__).resolve().parent.parent / "data" / "clean"
NIGHT_HOUR_BANDS = ["00:00-01:00", "01:00-02:00", "02:00-03:00", "03:00-04:00"]
ALL_HOUR_BANDS = NIGHT_HOUR_BANDS + [
    "06:00-12:00 (Morning)",
    "12:00-18:00 (Afternoon)",
    "18:00-22:00 (Evening)",
    "22:00-24:00 (Late Eve)",
]
COLORS = {
    "Night": "#1e293b",
    "Day": "#0ea5e9",
    "free_delivery": "#f59e0b",
    "control": "#0f766e",
    "pos": "#16a34a",
    "neg": "#dc2626",
}


@st.cache_resource
def get_duckdb_connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    for tbl in [
        "fact_orders",
        "fact_store_nights",
        "dim_customers",
        "dim_experiment",
        "dim_stores",
        "dim_rider_cost",
    ]:
        p = (CLEAN_DIR / f"{tbl}.parquet").as_posix()
        con.execute(f"CREATE VIEW {tbl} AS SELECT * FROM read_parquet('{p}')")
    return con


@st.cache_data
def load_core_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    con = get_duckdb_connection()
    orders = con.execute("SELECT * FROM fact_orders").df()
    store_nights = con.execute("SELECT * FROM fact_store_nights").df()
    exp = con.execute("SELECT * FROM dim_experiment").df()
    return orders, store_nights, exp


@st.cache_data
def compute_experiment_and_bonus_tables() -> dict:
    con = get_duckdb_connection()
    users = con.execute("""
        WITH pre AS (
            SELECT customer_id, COUNT(*) AS pre_orders, SUM(gmv) AS pre_gmv
            FROM fact_orders WHERE NOT is_post_launch GROUP BY 1
        ),
        pn AS (
            SELECT
                customer_id,
                COUNT(*) AS night_orders,
                SUM(gmv) AS night_gmv,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS night_cm1
            FROM fact_orders WHERE is_post_launch AND is_night GROUP BY 1
        ),
        pd_ord AS (
            SELECT
                customer_id,
                COUNT(*) AS post_day_orders,
                SUM(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost) AS post_day_cm1
            FROM fact_orders WHERE is_post_launch AND NOT is_night GROUP BY 1
        )
        SELECT
            e.customer_id,
            e.experiment_group,
            c.city,
            COALESCE(p.pre_orders, 0) AS pre_orders,
            COALESCE(p.pre_gmv, 0.0) AS pre_gmv,
            COALESCE(pn.night_orders, 0) AS night_orders,
            CASE WHEN COALESCE(pn.night_orders, 0) > 0 THEN 1 ELSE 0 END AS night_converted,
            COALESCE(pn.night_gmv, 0.0) AS night_gmv,
            COALESCE(pn.night_cm1, 0.0) AS night_cm1,
            COALESCE(pd_ord.post_day_orders, 0) AS post_day_orders,
            COALESCE(pn.night_orders, 0) + COALESCE(pd_ord.post_day_orders, 0) AS post_total_orders,
            COALESCE(pn.night_cm1, 0.0) + COALESCE(pd_ord.post_day_cm1, 0.0) AS post_total_cm1
        FROM dim_experiment e
        JOIN dim_customers c ON e.customer_id = c.customer_id
        LEFT JOIN pre p ON e.customer_id = p.customer_id
        LEFT JOIN pn ON e.customer_id = pn.customer_id
        LEFT JOIN pd_ord ON e.customer_id = pd_ord.customer_id
    """).df()

    wk_novelty = con.execute("""
        WITH grp AS (SELECT experiment_group, COUNT(*) AS n_users FROM dim_experiment GROUP BY 1),
        wk AS (
            SELECT week_num, experiment_group, COUNT(*) AS night_orders
            FROM fact_orders WHERE is_post_launch AND is_night GROUP BY 1, 2
        )
        SELECT
            w.week_num,
            w.week_num - 8 AS launch_week,
            MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders END) AS ctrl_orders,
            MAX(CASE WHEN w.experiment_group = 'free_delivery' THEN w.night_orders END) AS trt_orders,
            MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders * 1.0 / g.n_users END) AS ctrl_opu,
            MAX(CASE WHEN w.experiment_group = 'free_delivery' THEN w.night_orders * 1.0 / g.n_users END) AS trt_opu,
            100.0 * (
                MAX(CASE WHEN w.experiment_group = 'free_delivery' THEN w.night_orders * 1.0 / g.n_users END)
                - MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders * 1.0 / g.n_users END)
            ) / MAX(CASE WHEN w.experiment_group = 'control' THEN w.night_orders * 1.0 / g.n_users END) AS lift_pct
        FROM wk w
        JOIN grp g ON w.experiment_group = g.experiment_group
        GROUP BY 1, 2
        ORDER BY 1
    """).df()

    sutva = con.execute("""
        WITH sn_load AS (
            SELECT
                store_id, order_date_ist,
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
                WHEN store_night_orders < 25 THEN 'Low (<25)'
                WHEN store_night_orders < 40 THEN 'Medium (25-39)'
                WHEN store_night_orders < 55 THEN 'High (40-54)'
                ELSE 'Peak (55+)'
            END AS load_bucket,
            MIN(store_night_orders) AS sort_k,
            COUNT(*) AS store_nights,
            ROUND(AVG(avg_deliv_min), 2) AS avg_deliv_min,
            ROUND(AVG(on_time_pct), 2) AS on_time_pct,
            ROUND(AVG(refund_pct), 2) AS refund_pct
        FROM sn_load
        GROUP BY 1
        ORDER BY sort_k
    """).df()

    daily_night = con.execute("""
        SELECT
            order_date_ist AS dt,
            EXTRACT(DOW FROM order_date_ist)::INTEGER AS dow,
            COUNT(*) AS night_orders
        FROM fact_orders
        WHERE is_post_launch AND is_night
        GROUP BY 1, 2
        ORDER BY 1
    """).df()

    return {
        "users": users,
        "wk_novelty": wk_novelty,
        "sutva": sutva,
        "daily_night": daily_night,
    }


def compute_cm_fixed_cost(
    df_filt: pd.DataFrame,
    sn_df: pd.DataFrame,
    sel_cities: list[str],
    sel_weeks: tuple[int, int],
    sel_hour_bands: list[str],
    sel_exp_groups: list[str],
    shift_mode: str,
) -> tuple[float, str]:
    """Compute exact night store fixed cost consistent with active dashboard filters."""
    if df_filt.empty or shift_mode == "Day Only":
        return 0.0, "No night-store fixed cost applied (Day shift only)."

    sel_night_bands = [h for h in sel_hour_bands if h in NIGHT_HOUR_BANDS]
    if not sel_night_bands or not df_filt["is_night"].any():
        return 0.0, "No night hours in current selection."

    # Single experiment arm -> use order-allocated store cost so we don't double-charge fixed overhead
    if len(sel_exp_groups) < 2:
        cost = float(df_filt["allocated_night_store_cost"].sum())
        return cost, "Store cost allocated per order (single experiment arm selected)."

    sn_sub = sn_df[
        (sn_df["city"].isin(sel_cities))
        & (sn_df["week_num"] >= sel_weeks[0])
        & (sn_df["week_num"] <= sel_weeks[1])
    ]
    full_cost = float(sn_sub["night_store_cost"].sum())
    if len(sel_night_bands) == 4:
        return full_cost, "Exact store-night fixed cost (₹2,300 × night-enabled store-nights, incl. 0-order nights)."

    # Subset of night hours -> pro-rata ₹575/store-hour
    prorata_cost = full_cost * (len(sel_night_bands) / 4.0)
    return prorata_cost, f"Pro-rata night store cost ({len(sel_night_bands)}/4 night hours × ₹575/store-hour)."


def build_itt_table(users: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    trt = users[users["experiment_group"] == "free_delivery"]
    ctrl = users[users["experiment_group"] == "control"]

    def row(label: str, a: np.ndarray, b: np.ndarray, fmt: str = "num") -> dict:
        ma, mb = float(np.mean(a)), float(np.mean(b))
        diff = ma - mb
        lift = (diff / mb * 100.0) if mb != 0 else np.nan
        se = np.sqrt(np.var(a, ddof=1) / len(a) + np.var(b, ddof=1) / len(b))
        _, p = stats.ttest_ind(a, b, equal_var=False)
        return {
            "Metric": label,
            "Control (₹25 Fee)": round(mb, 4),
            "Free Delivery (₹0)": round(ma, 4),
            "Abs Diff": round(diff, 4),
            "95% CI": f"[{diff - 1.96*se:+.4f}, {diff + 1.96*se:+.4f}]",
            "Rel Lift %": f"{lift:+.2f}%" if pd.notna(lift) else "—",
            "p-value": "<0.0001" if p < 1e-4 else f"{p:.4f}",
        }

    night_ord = orders[orders["is_post_launch"] & orders["is_night"]]
    rows = [
        row("Night Conversion Rate (ITT)", trt["night_converted"].to_numpy(), ctrl["night_converted"].to_numpy()),
        row("Night Orders / Assigned User (ITT)", trt["night_orders"].to_numpy(), ctrl["night_orders"].to_numpy()),
        row(
            "Night Orders / Active Night Buyer",
            trt.loc[trt["night_orders"] > 0, "night_orders"].to_numpy(),
            ctrl.loc[ctrl["night_orders"] > 0, "night_orders"].to_numpy(),
        ),
        row(
            "Night AOV (Order GMV, ₹)",
            night_ord.loc[night_ord["experiment_group"] == "free_delivery", "gmv"].to_numpy(),
            night_ord.loc[night_ord["experiment_group"] == "control", "gmv"].to_numpy(),
        ),
        row("Night Variable CM1 / Assigned User (₹)", trt["night_cm1"].to_numpy(), ctrl["night_cm1"].to_numpy()),
        row("Post-Launch Day Orders / User (Halo Check)", trt["post_day_orders"].to_numpy(), ctrl["post_day_orders"].to_numpy()),
        row("Post-Launch Total Orders / User (Day+Night)", trt["post_total_orders"].to_numpy(), ctrl["post_total_orders"].to_numpy()),
        row("Post-Launch Total Variable CM1 / User (₹)", trt["post_total_cm1"].to_numpy(), ctrl["post_total_cm1"].to_numpy()),
    ]
    return pd.DataFrame(rows)


def main() -> None:
    orders, store_nights, _ = load_core_frames()
    con = get_duckdb_connection()

    # =========================================================================
    # HEADER & EXECUTIVE VERDICT BANNER
    # =========================================================================
    st.title("🦉 Zippto Night Owl — Unit Economics & Experiment Control Room")
    st.markdown(
        """
        <div class="verdict-banner">
            <strong>Executive Verdict (Modify, Don't Kill):</strong>
            Night orders are <strong>variable-margin positive (+₹48.71/order)</strong>, but fixed dark-store overhead (₹2,300/night) creates a
            <strong>-₹21.52/order (-₹6.32L)</strong> loss — concentrated in <strong>2–4 AM (99% of losses)</strong> and
            <strong>Hyderabad / Gurugram</strong>. Free delivery lift decayed from <strong>+36.6% → -0.03%</strong> by Week 8.
            <strong>Action:</strong> End free delivery (restore ₹25 fee), trim hours to 12–2 AM, and pause/consolidate Gurugram & Hyderabad.
        </div>
        """,
        unsafe_allow_html=True,
    )

    # =========================================================================
    # SIDEBAR FILTERS (M5 REQUIRED FILTERS)
    # =========================================================================
    with st.sidebar:
        st.header("Global Filters")
        period = st.radio(
            "Time Window",
            ["Since Launch (Weeks 9–16)", "All 16 Weeks (Weeks 1–16)", "Pre-Launch (Weeks 1–8)"],
            index=0,
        )
        shift_mode = st.radio("Shift", ["All Shifts", "Night Only (00:00–04:00)", "Day Only (06:00–24:00)"], index=0)

        all_cities = sorted(orders["city"].unique().tolist())
        sel_cities = st.multiselect("City", all_cities, default=all_cities)

        default_weeks = (9, 16) if period == "Since Launch (Weeks 9–16)" else ((1, 8) if period == "Pre-Launch (Weeks 1–8)" else (1, 16))
        min_w, max_w = default_weeks
        sel_weeks = st.slider("Week Number", min_value=min_w, max_value=max_w, value=(min_w, max_w))

        avail_bands = NIGHT_HOUR_BANDS if shift_mode == "Night Only (00:00–04:00)" else (
            [h for h in ALL_HOUR_BANDS if h not in NIGHT_HOUR_BANDS] if shift_mode == "Day Only (06:00–24:00)" else ALL_HOUR_BANDS
        )
        sel_hour_bands = st.multiselect("Hour Band (IST)", avail_bands, default=avail_bands)

        all_groups = ["control", "free_delivery"]
        sel_exp_groups = st.multiselect("Experiment Group", all_groups, default=all_groups)

        st.divider()
        st.caption(
            "**Data Source:** Cleaned DuckDB warehouse (`316,981` delivered orders across 16 weeks; "
            "`3,702` duplicates & `900` test rows removed; `102,224` UTC rows converted to IST)."
        )

    # Apply global filters
    mask = (
        orders["city"].isin(sel_cities)
        & (orders["week_num"] >= sel_weeks[0])
        & (orders["week_num"] <= sel_weeks[1])
        & orders["hour_band"].isin(sel_hour_bands)
        & orders["experiment_group"].isin(sel_exp_groups)
    )
    if shift_mode == "Night Only (00:00–04:00)":
        mask &= orders["is_night"]
    elif shift_mode == "Day Only (06:00–24:00)":
        mask &= ~orders["is_night"]

    df = orders.loc[mask].copy()

    # =========================================================================
    # TABS
    # =========================================================================
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📊 1. Overview & Drill-Down",
        "💰 2. Unit Economics & What-If Simulator",
        "🧪 3. A/B Experiment & Novelty",
        "📈 4. Bonus: Halo & 4-Wk Forecast",
        "💬 5. Bonus: Ask the Data (SQL)",
    ])

    # -------------------------------------------------------------------------
    # TAB 1: OVERVIEW & DRILL-DOWN (M5)
    # -------------------------------------------------------------------------
    with tab1:
        if df.empty:
            st.warning("No orders match the current filter selection. Widen your sidebar filters.")
        else:
            n_orders = len(df)
            gross_gmv = float(df["gmv"].sum())
            refund_gmv = float(df["refund_gmv"].sum())
            net_gmv = float(df["net_gmv"].sum())
            aov = gross_gmv / n_orders
            cm1_total = float(
                (0.22 * (df["gmv"] - df["discount"]) + df["delivery_fee"] - df["rider_cost"] - df["packaging_cost"]).sum()
            )
            fixed_cost, cost_note = compute_cm_fixed_cost(
                df, store_nights, sel_cities, sel_weeks, sel_hour_bands, sel_exp_groups, shift_mode
            )
            cm1_per_ord = cm1_total / n_orders
            cm2_per_ord = (cm1_total - fixed_cost) / n_orders
            on_time_pct = float(df["is_on_time"].mean() * 100.0)
            refund_rate = (refund_gmv / gross_gmv * 100.0) if gross_gmv > 0 else 0.0
            cust_counts = df.groupby("customer_id").size()
            repeat_rate = float((cust_counts >= 2).mean() * 100.0) if len(cust_counts) > 0 else 0.0

            c1, c2, c3, c4, c5, c6 = st.columns(6)
            c1.metric("Delivered Orders", f"{n_orders:,}")
            c2.metric("Net GMV (₹)", f"₹{net_gmv / 1e6:.2f}M", f"Gross ₹{gross_gmv / 1e6:.2f}M")
            c3.metric("Avg Order Value", f"₹{aov:.2f}", f"Refund {refund_rate:.2f}%")
            c4.metric(
                "Margin / Order (CM2)",
                f"₹{cm2_per_ord:+.2f}",
                f"Var CM1 ₹{cm1_per_ord:+.2f}",
                delta_color="normal" if cm2_per_ord >= 0 else "inverse",
            )
            c5.metric("Repeat Rate", f"{repeat_rate:.2f}%", f"{len(cust_counts):,} buyers")
            c6.metric("On-Time %", f"{on_time_pct:.2f}%")
            st.caption(f"Fixed night-store cost method: {cost_note}")

            col_l, col_r = st.columns(2)

            # Weekly trend chart
            wk_df = (
                df.assign(shift=np.where(df["is_night"], "Night", "Day"))
                .groupby(["week_num", "shift"], as_index=False)
                .agg(orders=("order_id", "count"), gmv=("gmv", "sum"))
            )
            fig_wk = px.bar(
                wk_df,
                x="week_num",
                y="orders",
                color="shift",
                barmode="group",
                color_discrete_map=COLORS,
                title="Delivered Orders by Week & Shift",
                labels={"week_num": "Week", "orders": "Delivered Orders", "shift": "Shift"},
            )
            fig_wk.update_layout(height=360, legend_title_text="")
            col_l.plotly_chart(fig_wk, use_container_width=True)

            # City margin chart
            city_rows = []
            for c_name, grp in df.groupby("city"):
                c_cm1 = float(
                    (0.22 * (grp["gmv"] - grp["discount"]) + grp["delivery_fee"] - grp["rider_cost"] - grp["packaging_cost"]).sum()
                )
                c_fixed, _ = compute_cm_fixed_cost(
                    grp, store_nights, [c_name], sel_weeks, sel_hour_bands, sel_exp_groups, shift_mode
                )
                city_rows.append({
                    "City": c_name,
                    "Orders": len(grp),
                    "Net GMV (₹M)": grp["net_gmv"].sum() / 1e6,
                    "AOV (₹)": grp["gmv"].mean(),
                    "CM1 / Ord (₹)": c_cm1 / len(grp),
                    "CM2 / Ord (₹)": (c_cm1 - c_fixed) / len(grp),
                    "On-Time %": grp["is_on_time"].mean() * 100,
                    "Refund %": grp["refund_gmv"].sum() / grp["gmv"].sum() * 100,
                })
            city_df = pd.DataFrame(city_rows).sort_values("CM2 / Ord (₹)", ascending=True)
            fig_city = px.bar(
                city_df,
                x="CM2 / Ord (₹)",
                y="City",
                orientation="h",
                text=city_df["CM2 / Ord (₹)"].map(lambda v: f"₹{v:+.2f}"),
                color=city_df["CM2 / Ord (₹)"] >= 0,
                color_discrete_map={True: COLORS["pos"], False: COLORS["neg"]},
                title="Contribution Margin per Order (CM2) by City",
            )
            fig_city.update_layout(height=360, showlegend=False)
            col_r.plotly_chart(fig_city, use_container_width=True)

            # Drill-Down: City -> Dark Store Table
            st.subheader("Interactive Drill-Down: City → Store Performance")
            drill_city = st.selectbox("Drill into City (or view All selected cities)", ["All Selected Cities"] + sorted(df["city"].unique().tolist()))
            drill_df = df if drill_city == "All Selected Cities" else df[df["city"] == drill_city]
            store_rows = []
            for (c_name, s_id), g in drill_df.groupby(["city", "store_id"]):
                s_cm1 = float(
                    (0.22 * (g["gmv"] - g["discount"]) + g["delivery_fee"] - g["rider_cost"] - g["packaging_cost"]).sum()
                )
                s_fixed = float(g["allocated_night_store_cost"].sum()) if g["is_night"].any() else 0.0
                store_rows.append({
                    "City": c_name,
                    "Store ID": s_id,
                    "Night Enabled": bool(g["night_enabled"].iloc[0]),
                    "Orders": len(g),
                    "Net GMV (₹)": round(g["net_gmv"].sum(), 0),
                    "AOV (₹)": round(g["gmv"].mean(), 2),
                    "CM1 / Ord (₹)": round(s_cm1 / len(g), 2),
                    "CM2 / Ord (₹)": round((s_cm1 - s_fixed) / len(g), 2),
                    "Total CM2 (₹)": round(s_cm1 - s_fixed, 0),
                    "On-Time %": round(g["is_on_time"].mean() * 100, 1),
                    "Refund %": round(g["refund_gmv"].sum() / g["gmv"].sum() * 100, 2),
                })
            st.dataframe(
                pd.DataFrame(store_rows).sort_values("CM2 / Ord (₹)", ascending=False),
                use_container_width=True,
                hide_index=True,
            )

    # -------------------------------------------------------------------------
    # TAB 2: UNIT ECONOMICS & CFO WHAT-IF SIMULATOR (M2 + SIGNATURE)
    # -------------------------------------------------------------------------
    with tab2:
        st.subheader("M2: Night vs. Day Unit Economics Waterfall (Post-Launch)")
        pl = orders[orders["is_post_launch"]].copy()
        pl_night = pl[pl["is_night"]].copy()

        col_w1, col_w2 = st.columns(2)

        # Night Waterfall Chart
        n_cnt = len(pl_night)
        gm_po = float((0.22 * (pl_night["gmv"] - pl_night["discount"])).sum() / n_cnt)
        fee_po = float(pl_night["delivery_fee"].sum() / n_cnt)
        rider_po = -float(pl_night["rider_cost"].sum() / n_cnt)
        pkg_po = -float(pl_night["packaging_cost"].sum() / n_cnt)
        cm1_po = gm_po + fee_po + rider_po + pkg_po
        store_po = -float(store_nights["night_store_cost"].sum() / n_cnt)
        cm2_po = cm1_po + store_po

        fig_wf = go.Figure(
            go.Waterfall(
                orientation="v",
                measure=["relative", "relative", "relative", "relative", "total", "relative", "total"],
                x=["Goods Margin (22%)", "Delivery Fee", "Rider Cost", "Packaging", "Variable CM1", "Night Store Fixed", "Final CM2"],
                y=[gm_po, fee_po, rider_po, pkg_po, cm1_po, store_po, cm2_po],
                text=[f"₹{v:+.2f}" for v in [gm_po, fee_po, rider_po, pkg_po, cm1_po, store_po, cm2_po]],
                textposition="outside",
                increasing={"marker": {"color": COLORS["pos"]}},
                decreasing={"marker": {"color": COLORS["neg"]}},
                totals={"marker": {"color": "#1e293b"}},
            )
        )
        fig_wf.update_layout(title="Night Order Margin Waterfall (₹ / Order)", height=390, yaxis_title="INR (₹)")
        col_w1.plotly_chart(fig_wf, use_container_width=True)

        # Hourly Night Economics (Pro-Rata ₹575/store-hour)
        hr_df = (
            pl_night.groupby("hour_ist", as_index=False)
            .agg(
                orders=("order_id", "count"),
                cm1_total=("gmv", lambda s: 0.0),  # placeholder
            )
        )
        pl_night["cm1"] = 0.22 * (pl_night["gmv"] - pl_night["discount"]) + pl_night["delivery_fee"] - pl_night["rider_cost"] - pl_night["packaging_cost"]
        hr_df = pl_night.groupby("hour_ist", as_index=False).agg(orders=("order_id", "count"), cm1_total=("cm1", "sum"))
        fixed_per_hr = float(store_nights["night_store_cost"].sum() / 4.0)
        hr_df["Hour"] = hr_df["hour_ist"].map({0: "00:00–01:00", 1: "01:00–02:00", 2: "02:00–03:00", 3: "03:00–04:00"})
        hr_df["CM2 / Order (₹)"] = (hr_df["cm1_total"] - fixed_per_hr) / hr_df["orders"]
        hr_df["Total CM2 (₹)"] = hr_df["cm1_total"] - fixed_per_hr

        fig_hr = px.bar(
            hr_df,
            x="Hour",
            y="Total CM2 (₹)",
            text=hr_df.apply(lambda r: f"₹{r['Total CM2 (₹)']/1e5:+.2f}L<br>(₹{r['CM2 / Order (₹)']:+.0f}/ord)", axis=1),
            color=hr_df["Total CM2 (₹)"] >= 0,
            color_discrete_map={True: COLORS["pos"], False: COLORS["neg"]},
            title="8-Week Night Profit/Loss by Hour Band (Pro-Rata ₹575/store-hr)",
        )
        fig_hr.update_layout(height=390, showlegend=False, yaxis_title="8-Week Net CM2 (₹)")
        col_w2.plotly_chart(fig_hr, use_container_width=True)

        st.divider()
        st.subheader("🎛️ Interactive CFO 'What-If' Policy Simulator")
        st.caption(
            "Test concrete operational levers against the actual 8-week post-launch baseline (-₹6.32L across 29,343 night orders). "
            "Includes both **pro-rata hourly** and **indivisible ₹2,300/night** store-cost accounting."
        )

        preset = st.radio(
            "Quick Scenario Preset",
            [
                "Recommended Playbook (BLR + MUM, 12–2 AM, ₹25 Fee)",
                "Conservative (BLR + MUM, 12–4 AM, ₹25 Fee — Indivisible Cost Safe)",
                "All 4 Cities, 12–2 AM, ₹25 Fee + 2 Hubs in GUR/HYD",
                "Current Baseline (All 4 Cities, 12–4 AM, 50% Free Delivery)",
            ],
            horizontal=False,
        )

        if preset.startswith("Recommended"):
            p_cities, p_hours, p_fee, p_stores_t2 = ["Bengaluru", "Mumbai"], 2, 25, 4
        elif preset.startswith("Conservative"):
            p_cities, p_hours, p_fee, p_stores_t2 = ["Bengaluru", "Mumbai"], 4, 25, 4
        elif preset.startswith("All 4 Cities"):
            p_cities, p_hours, p_fee, p_stores_t2 = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"], 2, 25, 2
        else:
            p_cities, p_hours, p_fee, p_stores_t2 = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"], 4, 12, 4

        sc1, sc2, sc3, sc4 = st.columns(4)
        sim_cities = sc1.multiselect("Active Night Cities", ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"], default=p_cities)
        sim_hours = sc2.slider("Night Window (Hours from Midnight)", 1, 4, p_hours, help="2 = 00:00–02:00 IST; 4 = 00:00–04:00 IST")
        sim_fee = sc3.slider("Night Delivery Fee (₹)", 0, 35, p_fee, step=1)
        sim_t2_stores = sc4.slider("Stores/City in GUR & HYD (if active)", 1, 4, p_stores_t2, help="Consolidating 4→2 dark stores cuts fixed overhead by 50%.")

        sc5, sc6 = st.columns(2)
        cost_mode = sc5.radio(
            "Night Store Cost Behavior When Trimming Hours",
            ["Pro-Rata Staffing (₹575/store-hour)", "Indivisible Shift (₹2,300/store-night even if open <4 hrs)"],
            index=0,
        )
        fee_elasticity = sc6.slider(
            "Volume Impact on Former Free-Delivery Users (%)",
            min_value=-15.0,
            max_value=0.0,
            value=0.0,
            step=0.5,
            help="Week 8 lift decayed to -0.03% (0% long-run impact). Slide toward -12.9% to stress-test full 8-week average reversal.",
        )

        # Compute simulated economics directly from post-launch night orders
        base_cm2_total = float(pl_night["cm1"].sum() - store_nights["night_store_cost"].sum())
        sim_sub = pl_night[pl_night["city"].isin(sim_cities) & (pl_night["hour_ist"] < sim_hours)].copy()

        if sim_sub.empty:
            st.info("Select at least one active city to run the simulation.")
        else:
            # Apply elasticity only to free_delivery arm orders if fee > 0
            vol_mult = np.where(
                (sim_sub["experiment_group"] == "free_delivery") & (sim_fee > 0),
                1.0 + (fee_elasticity / 100.0),
                1.0,
            )
            sim_orders = float(vol_mult.sum())
            sim_order_cm1 = (
                0.22 * (sim_sub["gmv"] - sim_sub["discount"])
                + float(sim_fee)
                - sim_sub["rider_cost"]
                - sim_sub["packaging_cost"]
            )
            sim_total_cm1 = float((sim_order_cm1 * vol_mult).sum())

            n_stores_active = sum(4 if c in ["Bengaluru", "Mumbai"] else sim_t2_stores for c in sim_cities)
            hr_factor = (sim_hours / 4.0) if cost_mode.startswith("Pro-Rata") else 1.0
            sim_fixed = n_stores_active * 56 * 2300.0 * hr_factor
            sim_total_cm2 = sim_total_cm1 - sim_fixed
            sim_cm2_po = sim_total_cm2 / sim_orders
            cash_saved = sim_total_cm2 - base_cm2_total

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Projected 8-Wk Night Orders", f"{sim_orders:,.0f}", f"{sim_orders / len(pl_night) * 100:.1f}% of baseline")
            k2.metric("Projected Night CM2 / Order", f"₹{sim_cm2_po:+.2f}", f"vs ₹-21.52 baseline")
            k3.metric("Projected 8-Wk Net Profit", f"₹{sim_total_cm2 / 1e5:+.2f}L", f"Fixed Cost ₹{sim_fixed / 1e5:.2f}L")
            k4.metric("8-Wk Cash Swing vs Baseline", f"₹{cash_saved / 1e5:+.2f}L", f"Annualized ₹{cash_saved * 6.5 / 1e5:+.1f}L/yr")

    # -------------------------------------------------------------------------
    # TAB 3: EXPERIMENT & NOVELTY (M4 + SUTVA)
    # -------------------------------------------------------------------------
    with tab3:
        exp_data = compute_experiment_and_bonus_tables()
        users_df = exp_data["users"]
        wk_nov = exp_data["wk_novelty"]
        sutva_df = exp_data["sutva"]

        st.subheader("M4: Free-Delivery Experiment Audit (n = 42,000 Assigned Users)")
        b1, b2, b3, b4 = st.columns(4)
        b1.metric("SRM Check (50/50 Split)", "PASS", "50.23% vs 49.77% (p = 0.339)")
        b2.metric("City Balance Check", "PASS", "Chi-sq p = 0.493")
        b3.metric("Pre-Launch Orders (W1–8)", "PASS", "-0.19% diff (p = 0.826)")
        b4.metric("Cost / Incremental Order", "₹193.29 fee", "CM1 impact: -₹129.20/inc ord")

        st.markdown("#### Full Intent-to-Treat (ITT) & Order-Level Readout")
        itt_df = build_itt_table(users_df, orders)
        st.dataframe(itt_df, use_container_width=True, hide_index=True)

        ec1, ec2 = st.columns(2)

        # Novelty decay chart
        slope, intercept, r_val, p_tr, _ = stats.linregress(wk_nov["launch_week"], wk_nov["lift_pct"])
        wk_nov["trend"] = intercept + slope * wk_nov["launch_week"]
        fig_nov = go.Figure()
        fig_nov.add_trace(
            go.Scatter(
                x=wk_nov["launch_week"],
                y=wk_nov["lift_pct"],
                mode="lines+markers+text",
                text=wk_nov["lift_pct"].map(lambda v: f"{v:+.1f}%"),
                textposition="top center",
                name="Observed Weekly Lift %",
                line={"color": COLORS["free_delivery"], "width": 3},
            )
        )
        fig_nov.add_trace(
            go.Scatter(
                x=wk_nov["launch_week"],
                y=wk_nov["trend"],
                mode="lines",
                name=f"Linear Decay ({slope:.2f} pp/wk, R²={r_val**2:.2f})",
                line={"color": COLORS["neg"], "dash": "dash"},
            )
        )
        fig_nov.add_hline(y=0, line_color="#64748b", line_dash="dot")
        fig_nov.update_layout(
            title="Novelty Effect: Weekly Night Order Lift (Launch Weeks 1–8)",
            xaxis_title="Launch Week (1 = Week 9, 8 = Week 16)",
            yaxis_title="Treatment Lift vs Control (%)",
            height=380,
            legend={"orientation": "h", "y": -0.22},
        )
        ec1.plotly_chart(fig_nov, use_container_width=True)

        # SUTVA / Rider Contention Audit
        fig_sutva = px.bar(
            sutva_df,
            x="load_bucket",
            y="on_time_pct",
            text=sutva_df.apply(lambda r: f"{r['on_time_pct']:.1f}%<br>({r['store_nights']} nts)", axis=1),
            title="Walkthrough Check: Rider Contention / SUTVA Load Audit",
            labels={"load_bucket": "Store-Night Order Volume Bucket", "on_time_pct": "On-Time Delivery %"},
            color_discrete_sequence=["#0f766e"],
        )
        fig_sutva.update_yaxes(range=[70, 86])
        fig_sutva.update_layout(height=380)
        ec2.plotly_chart(fig_sutva, use_container_width=True)

        st.info(
            "**Could the experiment result be wrong?** Three specific caveats we tested: "
            "(1) **Novelty decay** makes the 8-week average (+14.85%) overstate steady-state lift (Week 8 was -0.03%). "
            "(2) **Shared rider/store fleet (SUTVA):** On-time % holds steady (~80.3%) up to 54 orders/store-night and dips slightly to 78.5% at 55+ orders — low interference today, but a real constraint if consolidating stores. "
            "(3) **Allocated CM2 bias:** Evaluating A/B arms on CM2 penalizes treatment for absorbing more fixed store cost; variable **CM1 (-₹12.48/user)** is the unbiased causal profitability metric."
        )

    # -------------------------------------------------------------------------
    # TAB 4: BONUS — HALO EFFECT (DiD/RCT) & 4-WEEK FORECAST
    # -------------------------------------------------------------------------
    with tab4:
        exp_data = compute_experiment_and_bonus_tables()
        users_df = exp_data["users"].copy()
        daily = exp_data["daily_night"].copy()

        st.subheader("Bonus 1: Do Night Users Order More During the Day?")
        h1, h2 = st.columns(2)

        users_df["Segment"] = np.where(users_df["night_orders"] > 0, "Night Adopters (n=8,968)", "Non-Night Users (n=33,032)")
        did_plot = (
            users_df.groupby("Segment", as_index=False)
            .agg(Pre_Launch_W1_8=("pre_orders", "mean"), Post_Launch_Day_W9_16=("post_day_orders", "mean"))
            .melt(id_vars="Segment", var_name="Period", value_name="Avg Daytime Orders / User")
        )
        did_plot["Period"] = did_plot["Period"].map({
            "Pre_Launch_W1_8": "Pre-Launch (W1–8)",
            "Post_Launch_Day_W9_16": "Post-Launch Day (W9–16)",
        })
        fig_did = px.bar(
            did_plot,
            x="Segment",
            y="Avg Daytime Orders / User",
            color="Period",
            barmode="group",
            text=did_plot["Avg Daytime Orders / User"].map(lambda v: f"{v:.3f}"),
            color_discrete_sequence=["#94a3b8", "#0ea5e9"],
            title="Difference-in-Differences: Pre vs. Post Daytime Orders",
        )
        fig_did.update_yaxes(range=[3.0, 3.65])
        fig_did.update_layout(height=360)
        h1.plotly_chart(fig_did, use_container_width=True)

        h2.markdown("#### Causal Verdict on Growth's 'Habit Halo' Claim")
        h2.markdown(
            """
            * **Randomized Test (RCT — Gold Standard):** Free-delivery users placed `3.4539` post-launch day orders vs. `3.4213` in control (`+0.0326`, **p = 0.275 — not significant**).
            * **Difference-in-Differences (DiD):** Night adopters actually saw daytime orders slip **-0.0148** post-launch while non-night users edged up **+0.0382** (`DiD = -0.053`, **p = 0.089**).
            * **Takeaway:** Night Owl does **not** cannibalize daytime orders (total orders/user rose `+3.17%`), but it also creates **zero measurable daytime halo**. Night delivery must stand on its own unit economics.
            """
        )

        st.divider()
        st.subheader("Bonus 2: 4-Week Night Demand Forecast (Weeks 17–20)")

        daily["t"] = np.arange(len(daily))

        def fit_predict(tr: pd.DataFrame, pr: pd.DataFrame) -> tuple[np.ndarray, float]:
            X_tr = pd.get_dummies(tr[["t", "dow"]], columns=["dow"], drop_first=True, dtype=float)
            X_tr.insert(0, "const", 1.0)
            y_tr = tr["night_orders"].to_numpy(dtype=float)
            beta, _, _, _ = np.linalg.lstsq(X_tr.to_numpy(), y_tr, rcond=None)
            resid_std = float(np.std(y_tr - X_tr.to_numpy() @ beta, ddof=X_tr.shape[1]))
            X_pr = pd.get_dummies(pr[["t", "dow"]], columns=["dow"], drop_first=True, dtype=float)
            X_pr.insert(0, "const", 1.0)
            X_pr = X_pr.reindex(columns=X_tr.columns, fill_value=0.0)
            return X_pr.to_numpy() @ beta, resid_std

        # 2-week backtest
        bt_pred, _ = fit_predict(daily.iloc[:42], daily.iloc[42:])
        mae = float(np.mean(np.abs(daily.iloc[42:]["night_orders"].to_numpy() - bt_pred)))
        mape = float(np.mean(np.abs((daily.iloc[42:]["night_orders"].to_numpy() - bt_pred) / daily.iloc[42:]["night_orders"].to_numpy())) * 100)

        # 28-day forecast
        fut_dates = pd.date_range(pd.Timestamp(daily["dt"].max()) + pd.Timedelta(days=1), periods=28, freq="D")
        fut = pd.DataFrame({
            "dt": fut_dates.date,
            "dow": ((fut_dates.dayofweek + 1) % 7),
            "t": np.arange(len(daily), len(daily) + 28),
            "Week": np.repeat([17, 18, 19, 20], 7),
        })
        fut_pred, r_std = fit_predict(daily, fut)
        fut["pred"] = fut_pred
        fut["lo95"] = np.maximum(0, fut_pred - 1.96 * r_std)
        fut["hi95"] = fut_pred + 1.96 * r_std

        f1, f2, f3 = st.columns(3)
        f1.metric("Model", "DOW Seasonal + Trend OLS", "Explainable & backtested")
        f2.metric("2-Week Backtest Accuracy", f"{mape:.2f}% MAPE", f"MAE = {mae:.1f} orders/night")
        f3.metric("4-Week Forecast Total", f"{fut['pred'].sum():,.0f} orders", "Weeks 17–20 (status quo)")

        fig_fc = go.Figure()
        fig_fc.add_trace(
            go.Scatter(x=daily["dt"], y=daily["night_orders"], mode="lines+markers", name="Actual Night Orders", line={"color": COLORS["Night"]})
        )
        fig_fc.add_trace(
            go.Scatter(x=fut["dt"], y=fut["hi95"], mode="lines", line={"width": 0}, showlegend=False)
        )
        fig_fc.add_trace(
            go.Scatter(
                x=fut["dt"],
                y=fut["lo95"],
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(245, 158, 11, 0.22)",
                name="95% Prediction Band",
            )
        )
        fig_fc.add_trace(
            go.Scatter(x=fut["dt"], y=fut["pred"], mode="lines+markers", name="Forecast (Weeks 17–20)", line={"color": COLORS["free_delivery"], "width": 2.5})
        )
        fig_fc.update_layout(title="Daily Night Orders: Actuals (W9–16) + 4-Week Forecast (W17–20)", yaxis_title="Night Orders / Night", height=370)
        st.plotly_chart(fig_fc, use_container_width=True)

        wk_fc = fut.groupby("Week", as_index=False).agg(
            Start_Date=("dt", "min"),
            End_Date=("dt", "max"),
            Forecast_Orders=("pred", "sum"),
            CI_95_Low=("lo95", "sum"),
            CI_95_High=("hi95", "sum"),
        )
        for c in ["Forecast_Orders", "CI_95_Low", "CI_95_High"]:
            wk_fc[c] = wk_fc[c].round(0).astype(int)
        st.dataframe(wk_fc, use_container_width=True, hide_index=True)

    # -------------------------------------------------------------------------
    # TAB 5: BONUS — GLASS-BOX ASK THE DATA CHAT (ZERO API KEY, LIVE SQL)
    # -------------------------------------------------------------------------
    with tab5:
        st.subheader("Bonus 3: 'Glass-Box' Ask the Data Assistant (Live DuckDB SQL)")
        st.caption(
            "Ask a business question in plain English — or paste any read-only `SELECT` SQL query against "
            "`fact_orders`, `fact_store_nights`, `dim_experiment`, `dim_stores`, or `dim_customers`. "
            "Runs 100% locally on DuckDB with zero external API keys, so it works reliably in incognito mode."
        )

        if "chat_history" not in st.session_state:
            st.session_state.chat_history = []

        st.markdown("**Quick Questions (click to run live SQL):**")
        chip_cols = st.columns(2)
        clicked_q = None
        for idx, pq in enumerate(PRESET_QUESTIONS):
            if chip_cols[idx % 2].button(pq, key=f"preset_{idx}", use_container_width=True):
                clicked_q = pq

        typed_q = st.chat_input("Ask about Zippto Night Owl (e.g., 'Night profit in Bengaluru' or 'SELECT city, COUNT(*) FROM fact_orders GROUP BY 1')")
        active_q = clicked_q or typed_q

        if active_q:
            res = answer_question(con, active_q)
            st.session_state.chat_history.append({"q": active_q, "res": res})

        for item in reversed(st.session_state.chat_history):
            with st.chat_message("user"):
                st.write(item["q"])
            with st.chat_message("assistant"):
                st.markdown(item["res"]["summary"])
                if not item["res"]["df"].empty:
                    st.dataframe(item["res"]["df"], use_container_width=True, hide_index=True)
                with st.expander("🔍 View Executed DuckDB SQL", expanded=False):
                    st.code(item["res"]["sql"], language="sql")


if __name__ == "__main__":
    main()