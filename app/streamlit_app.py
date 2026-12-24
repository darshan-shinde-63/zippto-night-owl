import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import duckdb
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from scipy import stats
import streamlit as st

from chat_engine import PRESET_QUESTIONS, answer_question

st.set_page_config(
    page_title="Zippto Night Owl | Analytics & CFO Control Room",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Minimalist executive theme
st.markdown(
    """
    <style>
        .block-container { padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1400px; }
        div[data-testid="stMetric"] {
            background-color: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
            padding: 12px 16px;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
        }
        div[data-testid="stMetricLabel"] { font-size: 0.82rem; color: #64748b; font-weight: 600; }
        .verdict-box {
            background: linear-gradient(90deg, #0f172a 0%, #1e293b 100%);
            color: #f8fafc;
            padding: 14px 20px;
            border-radius: 10px;
            margin-bottom: 1rem;
            border-left: 5px solid #f59e0b;
            font-size: 0.95rem;
            line-height: 1.5;
        }
        .verdict-box strong { color: #fbbf24; }
        .takeaway {
            background-color: #f8fafc;
            border-left: 4px solid #0ea5e9;
            padding: 10px 14px;
            border-radius: 0 8px 8px 0;
            margin-bottom: 0.8rem;
            font-size: 0.92rem;
            color: #1e293b;
        }
        .pill-pass {
            background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46;
            padding: 8px 12px; border-radius: 8px; font-size: 0.85rem; text-align: center;
        }
        .pill-warn {
            background: #fffbeb; border: 1px solid #fde68a; color: #92400e;
            padding: 8px 12px; border-radius: 8px; font-size: 0.85rem; text-align: center;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

CLEAN_DIR = APP_DIR.parent / "data" / "clean"
NIGHT_HOUR_BANDS = ["00:00-01:00", "01:00-02:00", "02:00-03:00", "03:00-04:00"]
ALL_HOUR_BANDS = NIGHT_HOUR_BANDS + [
    "06:00-12:00 (Morning)",
    "12:00-18:00 (Afternoon)",
    "18:00-22:00 (Evening)",
    "22:00-24:00 (Late Eve)",
]
PALETTE = {
    "Night": "#1e293b",
    "Day": "#0ea5e9",
    "free_delivery": "#f59e0b",
    "control": "#0f766e",
    "pos": "#16a34a",
    "neg": "#dc2626",
    "muted": "#94a3b8",
}


def style_fig(fig: go.Figure, height: int = 360) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        height=height,
        margin=dict(t=52, b=36, l=24, r=20),
        title_font=dict(size=15, color="#0f172a"),
        font=dict(size=12, color="#334155"),
        legend=dict(orientation="h", yanchor="bottom", y=-0.24, xanchor="center", x=0.5, title_text=""),
    )
    return fig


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
def load_core_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    con = get_duckdb_connection()
    orders = con.execute("SELECT * FROM fact_orders").df()
    store_nights = con.execute("SELECT * FROM fact_store_nights").df()
    orders["cm1"] = (
        0.22 * (orders["gmv"] - orders["discount"])
        + orders["delivery_fee"]
        - orders["rider_cost"]
        - orders["packaging_cost"]
    )
    return orders, store_nights


@st.cache_data
def compute_analytics_tables() -> dict:
    con = get_duckdb_connection()
    users = con.execute("""
        WITH pre AS (
            SELECT customer_id, COUNT(*) AS pre_orders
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
                AVG(delivered_minutes) AS avg_deliv_min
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
            ROUND(AVG(on_time_pct), 2) AS on_time_pct,
            ROUND(AVG(avg_deliv_min), 2) AS avg_deliv_min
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

    city_arm = con.execute("""
        SELECT
            city,
            experiment_group,
            COUNT(*) AS orders,
            ROUND(AVG(0.22 * (gmv - discount) + delivery_fee - rider_cost - packaging_cost - allocated_night_store_cost), 2) AS cm2_per_ord
        FROM fact_orders
        WHERE is_post_launch AND is_night
        GROUP BY 1, 2
        ORDER BY 1, 2
    """).df()

    return {
        "users": users,
        "wk_novelty": wk_novelty,
        "sutva": sutva,
        "daily_night": daily_night,
        "city_arm": city_arm,
    }


def compute_fixed_cost(
    df_filt: pd.DataFrame,
    sn_df: pd.DataFrame,
    sel_cities: list[str],
    sel_weeks: tuple[int, int],
    sel_hour_bands: list[str],
    sel_exp_groups: list[str],
    shift_mode: str,
) -> tuple[float, str]:
    if df_filt.empty or shift_mode == "Day Only":
        return 0.0, "Day shift only (₹0 night-store overhead)."

    sel_night_bands = [h for h in sel_hour_bands if h in NIGHT_HOUR_BANDS]
    if not sel_night_bands or not df_filt["is_night"].any():
        return 0.0, "No night hours selected."

    if len(sel_exp_groups) < 2:
        return float(df_filt["allocated_night_store_cost"].sum()), "Order-allocated store cost (single experiment arm)."

    sn_sub = sn_df[
        (sn_df["city"].isin(sel_cities))
        & (sn_df["week_num"] >= sel_weeks[0])
        & (sn_df["week_num"] <= sel_weeks[1])
    ]
    full_cost = float(sn_sub["night_store_cost"].sum())
    if len(sel_night_bands) == 4:
        return full_cost, "Full night-store fixed cost (₹2,300/store-night, incl. 0-order nights)."
    return full_cost * (len(sel_night_bands) / 4.0), f"Pro-rata fixed cost ({len(sel_night_bands)}/4 night hrs × ₹575/store-hr)."


def build_itt_table(users: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    trt = users[users["experiment_group"] == "free_delivery"]
    ctrl = users[users["experiment_group"] == "control"]

    def metric_row(label: str, a: np.ndarray, b: np.ndarray) -> dict:
        ma, mb = float(np.mean(a)), float(np.mean(b))
        diff = ma - mb
        lift = (diff / mb * 100.0) if mb != 0 else np.nan
        se = np.sqrt(np.var(a, ddof=1) / len(a) + np.var(b, ddof=1) / len(b))
        _, p = stats.ttest_ind(a, b, equal_var=False)
        return {
            "Metric": label,
            "Control (₹25)": round(mb, 4),
            "Free Delivery (₹0)": round(ma, 4),
            "Diff (95% CI)": f"{diff:+.4f} [{diff - 1.96*se:+.4f}, {diff + 1.96*se:+.4f}]",
            "Lift %": f"{lift:+.2f}%" if pd.notna(lift) else "—",
            "p-value": "<0.0001" if p < 1e-4 else f"{p:.4f}",
        }

    night_ord = orders[orders["is_post_launch"] & orders["is_night"]]
    return pd.DataFrame([
        metric_row("Night Conversion Rate (ITT)", trt["night_converted"].to_numpy(), ctrl["night_converted"].to_numpy()),
        metric_row("Night Orders / Assigned User (ITT)", trt["night_orders"].to_numpy(), ctrl["night_orders"].to_numpy()),
        metric_row(
            "Night Orders / Active Buyer",
            trt.loc[trt["night_orders"] > 0, "night_orders"].to_numpy(),
            ctrl.loc[ctrl["night_orders"] > 0, "night_orders"].to_numpy(),
        ),
        metric_row(
            "Night AOV (GMV, ₹)",
            night_ord.loc[night_ord["experiment_group"] == "free_delivery", "gmv"].to_numpy(),
            night_ord.loc[night_ord["experiment_group"] == "control", "gmv"].to_numpy(),
        ),
        metric_row("Night Variable CM1 / User (₹)", trt["night_cm1"].to_numpy(), ctrl["night_cm1"].to_numpy()),
        metric_row("Post-Launch Day Orders / User", trt["post_day_orders"].to_numpy(), ctrl["post_day_orders"].to_numpy()),
        metric_row("Post-Launch Total Orders / User", trt["post_total_orders"].to_numpy(), ctrl["post_total_orders"].to_numpy()),
        metric_row("Post-Launch Total CM1 / User (₹)", trt["post_total_cm1"].to_numpy(), ctrl["post_total_cm1"].to_numpy()),
    ])


def main() -> None:
    orders, store_nights = load_core_frames()
    con = get_duckdb_connection()

    st.title("🦉 Zippto Night Owl — Executive Decision Dashboard")
    st.markdown(
        """
        <div class="verdict-box">
            <strong>Decision — Modify, Don't Kill:</strong>
            Night orders earn <strong>+₹48.71 variable margin (CM1)</strong> per order, but fixed dark-store overhead (₹2,300/night)
            causes a <strong>-₹21.52/order (-₹6.32L)</strong> loss — driven by <strong>2–4 AM (99% of losses)</strong> and low-density
            <strong>Hyderabad &amp; Gurugram</strong>. Free delivery lift faded from <strong>+36.6% → -0.03%</strong> by Week 8.
            <strong>Playbook:</strong> Restore ₹25 fee · Trim hours to 12–2 AM · Pause or consolidate Gurugram &amp; Hyderabad.
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Sidebar Filters (M5)
    with st.sidebar:
        st.header("Filter Controls")
        period = st.radio(
            "Period",
            ["Since Launch (Weeks 9–16)", "All 16 Weeks", "Pre-Launch (Weeks 1–8)"],
            index=0,
        )
        shift_mode = st.radio("Shift", ["Night Only (00:00–04:00)", "All Shifts", "Day Only (06:00–24:00)"], index=0)

        all_cities = sorted(orders["city"].unique().tolist())
        sel_cities = st.multiselect("City", all_cities, default=all_cities)

        w_bounds = (9, 16) if period == "Since Launch (Weeks 9–16)" else ((1, 8) if period == "Pre-Launch (Weeks 1–8)" else (1, 16))
        sel_weeks = st.slider("Week Range", min_value=w_bounds[0], max_value=w_bounds[1], value=w_bounds)

        avail_bands = (
            NIGHT_HOUR_BANDS
            if shift_mode == "Night Only (00:00–04:00)"
            else ([h for h in ALL_HOUR_BANDS if h not in NIGHT_HOUR_BANDS] if shift_mode == "Day Only (06:00–24:00)" else ALL_HOUR_BANDS)
        )
        sel_hour_bands = st.multiselect("Hour Band (IST)", avail_bands, default=avail_bands)
        sel_exp_groups = st.multiselect("Experiment Group", ["control", "free_delivery"], default=["control", "free_delivery"])

        st.divider()
        st.caption(
            "**Single Source of Truth:** 316,981 cleaned delivered orders (3,702 duplicates & 900 test orders removed; "
            "102,224 UTC rows shifted to IST; 10,005 refunds linked to parent orders)."
        )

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

    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📊 1. Overview & Drill-Down",
        "💰 2. Unit Economics & CFO Simulator",
        "🧪 3. A/B Experiment & Novelty",
        "📈 4. Bonus: Halo & Forecast",
        "💬 5. Bonus: Ask the Data",
    ])

    # =========================================================================
    # TAB 1: OVERVIEW & DRILL-DOWN (M5)
    # =========================================================================
    with tab1:
        if df.empty:
            st.warning("No orders match the selected filters. Adjust the sidebar controls.")
        else:
            n_orders = len(df)
            gross_gmv = float(df["gmv"].sum())
            net_gmv = float(df["net_gmv"].sum())
            refund_gmv = float(df["refund_gmv"].sum())
            aov = gross_gmv / n_orders
            cm1_total = float(df["cm1"].sum())
            fixed_cost, cost_note = compute_fixed_cost(
                df, store_nights, sel_cities, sel_weeks, sel_hour_bands, sel_exp_groups, shift_mode
            )
            cm1_po = cm1_total / n_orders
            cm2_po = (cm1_total - fixed_cost) / n_orders
            on_time_pct = float(df["is_on_time"].mean() * 100.0)
            refund_pct = (refund_gmv / gross_gmv * 100.0) if gross_gmv > 0 else 0.0
            cust_cnt = df.groupby("customer_id").size()
            repeat_pct = float((cust_cnt >= 2).mean() * 100.0) if len(cust_cnt) > 0 else 0.0

            c1, c2, c3, c4, c5, c6 = st.columns(6)
            c1.metric("Delivered Orders", f"{n_orders:,}")
            c2.metric("Net GMV", f"₹{net_gmv / 1e6:.2f}M", f"Gross ₹{gross_gmv / 1e6:.2f}M")
            c3.metric("AOV (GMV)", f"₹{aov:.2f}", f"Refund {refund_pct:.2f}%")
            c4.metric(
                "Margin / Order (CM2)",
                f"₹{cm2_po:+.2f}",
                f"Var CM1 ₹{cm1_po:+.2f}",
                delta_color="normal" if cm2_po >= 0 else "inverse",
            )
            c5.metric("Repeat Rate", f"{repeat_pct:.2f}%", f"{len(cust_cnt):,} customers")
            c6.metric("On-Time %", f"{on_time_pct:.2f}%")
            st.caption(f"Sidebar filters active · {cost_note}")

            col_l, col_r = st.columns(2)

            # Chart 1: City Margin
            city_rows = []
            for cname, g in df.groupby("city"):
                c_cm1 = float(g["cm1"].sum())
                c_fix, _ = compute_fixed_cost(
                    g, store_nights, [cname], sel_weeks, sel_hour_bands, sel_exp_groups, shift_mode
                )
                city_rows.append({
                    "City": cname,
                    "Orders": len(g),
                    "CM2 / Order (₹)": (c_cm1 - c_fix) / len(g),
                })
            city_df = pd.DataFrame(city_rows).sort_values("CM2 / Order (₹)")
            fig_city = px.bar(
                city_df,
                x="CM2 / Order (₹)",
                y="City",
                orientation="h",
                text=city_df["CM2 / Order (₹)"].map(lambda v: f"₹{v:+.2f}"),
                color=city_df["CM2 / Order (₹)"] >= 0,
                color_discrete_map={True: PALETTE["pos"], False: PALETTE["neg"]},
                title="Contribution Margin per Order (CM2) by City",
            )
            fig_city.add_vline(x=0, line_color="#64748b", line_width=1)
            fig_city.update_traces(textposition="outside", cliponaxis=False)
            style_fig(fig_city, height=340)
            fig_city.update_layout(showlegend=False)
            col_l.plotly_chart(fig_city, use_container_width=True)

            # Chart 2: Weekly Volume Trend
            wk_df = (
                df.assign(Shift=np.where(df["is_night"], "Night", "Day"))
                .groupby(["week_num", "Shift"], as_index=False)
                .agg(Orders=("order_id", "count"))
            )
            fig_wk = px.bar(
                wk_df,
                x="week_num",
                y="Orders",
                color="Shift",
                barmode="group",
                color_discrete_map=PALETTE,
                title="Weekly Order Volume",
                labels={"week_num": "Week"},
            )
            style_fig(fig_wk, height=340)
            col_r.plotly_chart(fig_wk, use_container_width=True)

            # Store Drill-Down
            st.subheader("Store-Level Drill-Down")
            d1, _ = st.columns([1, 2])
            drill_city = d1.selectbox("Filter Drill-Down by City", ["All Selected Cities"] + sorted(df["city"].unique().tolist()))
            ddf = df if drill_city == "All Selected Cities" else df[df["city"] == drill_city]
            s_rows = []
            for (cname, sid), g in ddf.groupby(["city", "store_id"]):
                s_cm1 = float(g["cm1"].sum())
                s_fix = float(g["allocated_night_store_cost"].sum()) if g["is_night"].any() else 0.0
                s_rows.append({
                    "City": cname,
                    "Store": sid,
                    "Orders": len(g),
                    "Ord / Day": round(len(g) / max(1, g["order_date_ist"].nunique()), 1),
                    "AOV (₹)": round(g["gmv"].mean(), 2),
                    "CM1 / Ord (₹)": round(s_cm1 / len(g), 2),
                    "CM2 / Ord (₹)": round((s_cm1 - s_fix) / len(g), 2),
                    "Net CM2 (₹)": round(s_cm1 - s_fix, 0),
                    "On-Time %": round(g["is_on_time"].mean() * 100, 1),
                    "Refund %": round(g["refund_gmv"].sum() / g["gmv"].sum() * 100, 2),
                })
            st.dataframe(
                pd.DataFrame(s_rows).sort_values("CM2 / Ord (₹)", ascending=False),
                use_container_width=True,
                hide_index=True,
            )

    # =========================================================================
    # TAB 2: UNIT ECONOMICS & CFO SIMULATOR (M2)
    # =========================================================================
    with tab2:
        ana = compute_analytics_tables()
        pl_night = orders[orders["is_post_launch"] & orders["is_night"]].copy()

        st.markdown(
            """
            <div class="takeaway">
                <strong>Key Economic Insight:</strong> Every night order makes <strong>+₹48.71 variable profit</strong>.
                Losses come purely from fixed night-store overhead (₹2,300/night) spread over too few orders in
                <strong>2–4 AM</strong> and in <strong>Gurugram / Hyderabad</strong> — plus waiving the ₹25 delivery fee.
            </div>
            """,
            unsafe_allow_html=True,
        )

        w1, w2 = st.columns(2)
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
                x=["22% Goods Margin", "Delivery Fee", "Rider", "Packaging", "Var. CM1", "Store Fixed", "Final CM2"],
                y=[gm_po, fee_po, rider_po, pkg_po, cm1_po, store_po, cm2_po],
                text=[f"₹{v:+.1f}" for v in [gm_po, fee_po, rider_po, pkg_po, cm1_po, store_po, cm2_po]],
                textposition="outside",
                increasing={"marker": {"color": PALETTE["pos"]}},
                decreasing={"marker": {"color": PALETTE["neg"]}},
                totals={"marker": {"color": PALETTE["Night"]}},
            )
        )
        fig_wf.update_layout(title="Night Order Margin Waterfall (₹ / Order)", yaxis_title="INR (₹)")
        style_fig(fig_wf, height=360)
        w1.plotly_chart(fig_wf, use_container_width=True)

        # Money Chart: City x Arm CM2
        ca = ana["city_arm"].copy()
        ca["Arm"] = ca["experiment_group"].map({"control": "Control (₹25 Fee)", "free_delivery": "Free Delivery (₹0)"})
        fig_ca = px.bar(
            ca,
            x="city",
            y="cm2_per_ord",
            color="Arm",
            barmode="group",
            text=ca["cm2_per_ord"].map(lambda v: f"₹{v:+.1f}"),
            color_discrete_map={"Control (₹25 Fee)": PALETTE["control"], "Free Delivery (₹0)": PALETTE["free_delivery"]},
            title="Proof: Bengaluru & Mumbai Are Profitable at ₹25 Fee",
            labels={"city": "", "cm2_per_ord": "Night CM2 / Order (₹)"},
        )
        fig_ca.add_hline(y=0, line_color="#475569", line_width=1.2)
        fig_ca.update_traces(textposition="outside", cliponaxis=False)
        style_fig(fig_ca, height=360)
        w2.plotly_chart(fig_ca, use_container_width=True)

        # Hourly breakdown chart
        hr_df = pl_night.groupby("hour_ist", as_index=False).agg(orders=("order_id", "count"), cm1_total=("cm1", "sum"))
        fixed_per_hr = float(store_nights["night_store_cost"].sum() / 4.0)
        hr_df["Hour"] = hr_df["hour_ist"].map({0: "00:00–01:00", 1: "01:00–02:00", 2: "02:00–03:00", 3: "03:00–04:00"})
        hr_df["CM2 / Order (₹)"] = (hr_df["cm1_total"] - fixed_per_hr) / hr_df["orders"]
        hr_df["Total CM2 (₹L)"] = (hr_df["cm1_total"] - fixed_per_hr) / 1e5
        hr_df["Share %"] = hr_df["orders"] / hr_df["orders"].sum() * 100

        fig_hr = px.bar(
            hr_df,
            x="Hour",
            y="Total CM2 (₹L)",
            text=hr_df.apply(lambda r: f"₹{r['Total CM2 (₹L)']:+.2f}L · {r['Share %']:.0f}% vol", axis=1),
            color=hr_df["Total CM2 (₹L)"] >= 0,
            color_discrete_map={True: PALETTE["pos"], False: PALETTE["neg"]},
            title="8-Week Night Profit by Hour Band (Pro-Rata ₹575/store-hr) — 2–4 AM Drives 99% of Losses",
            labels={"Total CM2 (₹L)": "8-Week Net CM2 (₹ Lakhs)", "Hour": ""},
        )
        fig_hr.add_hline(y=0, line_color="#475569", line_width=1)
        fig_hr.update_traces(textposition="outside", cliponaxis=False)
        style_fig(fig_hr, height=310)
        fig_hr.update_layout(showlegend=False)
        st.plotly_chart(fig_hr, use_container_width=True)

        # Interactive CFO What-If Simulator
        st.divider()
        st.subheader("🎛️ CFO 'What-If' Policy Simulator")
        presets = {
            "1. Recommended (BLR + MUM, 12–2 AM, ₹25 Fee)": (["Bengaluru", "Mumbai"], 2, 25, 4),
            "2. Conservative (BLR + MUM, 12–4 AM, ₹25 Fee — No Proration Needed)": (["Bengaluru", "Mumbai"], 4, 25, 4),
            "3. 4-City Hub Model (All Cities, 12–2 AM, ₹25 Fee, 2 Hubs in GUR/HYD)": (["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"], 2, 25, 2),
            "4. Current Baseline (All 4 Cities, 12–4 AM, 50% Free Delivery)": (["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"], 4, 12, 4),
        }
        preset_name = st.selectbox("Choose a Policy Preset (or customize sliders below)", list(presets.keys()), index=0)
        p_cities, p_hrs, p_fee, p_t2 = presets[preset_name]
        pk = preset_name[:1]

        s1, s2, s3, s4 = st.columns(4)
        sim_cities = s1.multiselect("Active Cities", ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"], default=p_cities, key=f"c_{pk}")
        sim_hrs = s2.slider("Hours Open (from Midnight)", 1, 4, p_hrs, key=f"h_{pk}")
        sim_fee = s3.slider("Night Delivery Fee (₹)", 0, 35, p_fee, key=f"f_{pk}")
        sim_t2 = s4.slider("GUR/HYD Active Stores/City", 1, 4, p_t2, key=f"t_{pk}")

        o1, o2 = st.columns(2)
        cost_mode = o1.radio(
            "Store Cost Assumption When Cutting Hours",
            ["Pro-Rata (₹575/store-hour)", "Indivisible Shift (₹2,300/store-night flat)"],
            horizontal=True,
        )
        elasticity = o2.slider(
            "Volume Drop on Former Free-Delivery Users (%)",
            min_value=-15.0,
            max_value=0.0,
            value=0.0,
            step=0.5,
            help="Week 8 lift decayed to -0.03% (0% steady-state loss). Slide to -13% to stress-test full average reversal.",
        )

        base_cm2 = float(pl_night["cm1"].sum() - store_nights["night_store_cost"].sum())
        sim_sub = pl_night[pl_night["city"].isin(sim_cities) & (pl_night["hour_ist"] < sim_hrs)].copy()

        if sim_sub.empty:
            st.info("Select at least one city to simulate.")
        else:
            vol_mult = np.where((sim_sub["experiment_group"] == "free_delivery") & (sim_fee > 0), 1.0 + elasticity / 100.0, 1.0)
            sim_orders = float(vol_mult.sum())
            sim_cm1_ord = 0.22 * (sim_sub["gmv"] - sim_sub["discount"]) + float(sim_fee) - sim_sub["rider_cost"] - sim_sub["packaging_cost"]
            sim_cm1 = float((sim_cm1_ord * vol_mult).sum())
            n_stores = sum(4 if c in ["Bengaluru", "Mumbai"] else sim_t2 for c in sim_cities)
            hr_mult = (sim_hrs / 4.0) if cost_mode.startswith("Pro-Rata") else 1.0
            sim_fixed = n_stores * 56 * 2300.0 * hr_mult
            sim_cm2 = sim_cm1 - sim_fixed
            swing = sim_cm2 - base_cm2

            res_l, res_r = st.columns([1.4, 1])
            with res_l:
                r1, r2 = st.columns(2)
                r1.metric("Simulated 8-Wk Net Profit", f"₹{sim_cm2 / 1e5:+.2f}L", f"Swing ₹{swing / 1e5:+.2f}L vs Baseline")
                r2.metric("Simulated CM2 / Order", f"₹{sim_cm2 / sim_orders:+.2f}", "Baseline: ₹-21.52")
                r3, r4 = st.columns(2)
                r3.metric("Retained Night Volume", f"{sim_orders:,.0f} orders", f"{sim_orders / len(pl_night) * 100:.1f}% of baseline")
                r4.metric("Annualized Cash Impact", f"₹{swing * 6.5 / 1e5:+.1f}L / yr", f"8-Wk Fixed: ₹{sim_fixed / 1e5:.2f}L")

            with res_r:
                comp_df = pd.DataFrame({
                    "Scenario": ["Baseline (Actual)", "Simulated Policy"],
                    "8-Wk Profit (₹ Lakhs)": [base_cm2 / 1e5, sim_cm2 / 1e5],
                })
                fig_sim = px.bar(
                    comp_df,
                    x="Scenario",
                    y="8-Wk Profit (₹ Lakhs)",
                    text=comp_df["8-Wk Profit (₹ Lakhs)"].map(lambda v: f"₹{v:+.2f}L"),
                    color=comp_df["8-Wk Profit (₹ Lakhs)"] >= 0,
                    color_discrete_map={True: PALETTE["pos"], False: PALETTE["neg"]},
                    title="8-Week Net Profit: Before vs. After",
                )
                fig_sim.add_hline(y=0, line_color="#475569", line_width=1)
                fig_sim.update_traces(textposition="outside", cliponaxis=False)
                style_fig(fig_sim, height=250)
                fig_sim.update_layout(showlegend=False, xaxis_title="")
                st.plotly_chart(fig_sim, use_container_width=True)

    # =========================================================================
    # TAB 3: A/B EXPERIMENT & NOVELTY (M4)
    # =========================================================================
    with tab3:
        ana = compute_analytics_tables()
        users_df, wk_nov, sutva_df = ana["users"], ana["wk_novelty"], ana["sutva"]

        st.markdown(
            """
            <div class="takeaway">
                <strong>Experiment Verdict:</strong> Randomisation passed cleanly (SRM p = 0.339), and overall night orders rose
                <strong>+14.85%</strong> — but <strong>conversion was flat (+1.67%, p = 0.377)</strong>, the lift decayed to
                <strong>-0.03% by Week 8</strong>, and every incremental order destroyed <strong>-₹129.20 of variable margin</strong>.
            </div>
            """,
            unsafe_allow_html=True,
        )

        p1, p2, p3, p4 = st.columns(4)
        p1.markdown('<div class="pill-pass"><strong>SRM Check: PASS</strong><br>50.23% vs 49.77% (p = 0.339)</div>', unsafe_allow_html=True)
        p2.markdown('<div class="pill-pass"><strong>Pre-Launch Balance: PASS</strong><br>Orders -0.19% (p = 0.826)</div>', unsafe_allow_html=True)
        p3.markdown('<div class="pill-warn"><strong>Novelty Decay: CONFIRMED</strong><br>+36.6% (W1) → -0.03% (W8)</div>', unsafe_allow_html=True)
        p4.markdown('<div class="pill-warn"><strong>Subsidy Cost: UNPROFITABLE</strong><br>₹193 fee waived / inc. order</div>', unsafe_allow_html=True)

        st.markdown("#### Intent-to-Treat (ITT) Readout (n = 42,000 Assigned Users)")
        st.dataframe(build_itt_table(users_df, orders), use_container_width=True, hide_index=True)

        c_nov, c_sutva = st.columns(2)

        slope, intercept, r_val, _, _ = stats.linregress(wk_nov["launch_week"], wk_nov["lift_pct"])
        wk_nov["trend"] = intercept + slope * wk_nov["launch_week"]
        fig_nov = go.Figure()
        fig_nov.add_trace(
            go.Scatter(
                x=wk_nov["launch_week"],
                y=wk_nov["lift_pct"],
                mode="lines+markers+text",
                text=wk_nov["lift_pct"].map(lambda v: f"{v:+.1f}%"),
                textposition="top center",
                name="Weekly Lift %",
                line={"color": PALETTE["free_delivery"], "width": 3},
            )
        )
        fig_nov.add_trace(
            go.Scatter(
                x=wk_nov["launch_week"],
                y=wk_nov["trend"],
                mode="lines",
                name=f"Decay Trend ({slope:.2f} pp/wk, R²={r_val**2:.2f})",
                line={"color": PALETTE["neg"], "dash": "dash"},
            )
        )
        fig_nov.add_hline(y=0, line_color="#64748b", line_dash="dot")
        fig_nov.update_layout(
            title="Novelty Decay: Free-Delivery Lift Vanishes by Week 8",
            xaxis_title="Launch Week (1 = W9, 8 = W16)",
            yaxis_title="Lift vs Control (%)",
        )
        style_fig(fig_nov, height=350)
        c_nov.plotly_chart(fig_nov, use_container_width=True)

        fig_sutva = px.bar(
            sutva_df,
            x="load_bucket",
            y="on_time_pct",
            text=sutva_df.apply(lambda r: f"{r['on_time_pct']:.1f}% ({r['store_nights']} nts)", axis=1),
            title="SUTVA / Rider-Contention Audit (On-Time % vs. Store Load)",
            labels={"load_bucket": "Orders per Store-Night", "on_time_pct": "On-Time %"},
            color_discrete_sequence=[PALETTE["control"]],
        )
        fig_sutva.update_yaxes(range=[72, 85])
        fig_sutva.update_traces(textposition="outside")
        style_fig(fig_sutva, height=350)
        c_sutva.plotly_chart(fig_sutva, use_container_width=True)

    # =========================================================================
    # TAB 4: BONUS — HALO EFFECT & 4-WEEK FORECAST
    # =========================================================================
    with tab4:
        ana = compute_analytics_tables()
        users_df, daily = ana["users"].copy(), ana["daily_night"].copy()

        st.markdown(
            """
            <div class="takeaway">
                <strong>Bonus Insights:</strong> (1) <strong>No daytime halo</strong> — night delivery neither boosts daytime orders
                (RCT p = 0.275; DiD = -0.053, p = 0.089) nor cannibalizes them. (2) Under status quo, night demand is forecast at
                <strong>13,433 orders over Weeks 17–20</strong> (backtested at <strong>4.61% MAPE</strong>), drifting down gently as novelty fades.
            </div>
            """,
            unsafe_allow_html=True,
        )

        b_left, b_right = st.columns([1, 1.25])

        users_df["Segment"] = np.where(users_df["night_orders"] > 0, "Night Adopters (8,968)", "Non-Night Users (33,032)")
        did_df = (
            users_df.groupby("Segment", as_index=False)
            .agg(Pre=("pre_orders", "mean"), Post=("post_day_orders", "mean"))
            .melt(id_vars="Segment", var_name="Period", value_name="Day Orders / User")
        )
        did_df["Period"] = did_df["Period"].map({"Pre": "Pre-Launch (W1–8)", "Post": "Post-Launch Day (W9–16)"})
        fig_did = px.bar(
            did_df,
            x="Segment",
            y="Day Orders / User",
            color="Period",
            barmode="group",
            text=did_df["Day Orders / User"].map(lambda v: f"{v:.3f}"),
            color_discrete_sequence=[PALETTE["muted"], PALETTE["Day"]],
            title="Bonus 1: Daytime Halo DiD Check (No Causal Lift)",
        )
        fig_did.update_yaxes(range=[3.1, 3.62])
        fig_did.update_traces(textposition="outside")
        style_fig(fig_did, height=370)
        b_left.plotly_chart(fig_did, use_container_width=True)

        # Bonus 2: 4-week seasonal + trend forecast
        daily["t"] = np.arange(len(daily))

        def fit_predict(tr: pd.DataFrame, pr: pd.DataFrame) -> tuple[np.ndarray, float]:
            X_tr = pd.get_dummies(tr[["t", "dow"]], columns=["dow"], drop_first=True, dtype=float)
            X_tr.insert(0, "const", 1.0)
            y_tr = tr["night_orders"].to_numpy(dtype=float)
            beta, _, _, _ = np.linalg.lstsq(X_tr.to_numpy(), y_tr, rcond=None)
            r_std = float(np.std(y_tr - X_tr.to_numpy() @ beta, ddof=X_tr.shape[1]))
            X_pr = pd.get_dummies(pr[["t", "dow"]], columns=["dow"], drop_first=True, dtype=float)
            X_pr.insert(0, "const", 1.0)
            X_pr = X_pr.reindex(columns=X_tr.columns, fill_value=0.0)
            return X_pr.to_numpy() @ beta, r_std

        bt_pred, _ = fit_predict(daily.iloc[:42], daily.iloc[42:])
        mape = float(np.mean(np.abs((daily.iloc[42:]["night_orders"].to_numpy() - bt_pred) / daily.iloc[42:]["night_orders"].to_numpy())) * 100)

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

        fig_fc = go.Figure()
        fig_fc.add_trace(go.Scatter(x=daily["dt"], y=daily["night_orders"], mode="lines", name="Actual (W9–16)", line={"color": PALETTE["Night"], "width": 2}))
        fig_fc.add_trace(go.Scatter(x=fut["dt"], y=fut["hi95"], mode="lines", line={"width": 0}, showlegend=False))
        fig_fc.add_trace(
            go.Scatter(
                x=fut["dt"], y=fut["lo95"], mode="lines", line={"width": 0},
                fill="tonexty", fillcolor="rgba(245, 158, 11, 0.22)", name="95% Band",
            )
        )
        fig_fc.add_trace(go.Scatter(x=fut["dt"], y=fut["pred"], mode="lines+markers", name="Forecast (W17–20)", line={"color": PALETTE["free_delivery"], "width": 2.5}))
        fig_fc.update_layout(title=f"Bonus 2: 4-Week Night Demand Forecast (2-Wk Backtest MAPE: {mape:.2f}%)", yaxis_title="Night Orders / Night")
        style_fig(fig_fc, height=370)
        b_right.plotly_chart(fig_fc, use_container_width=True)

        wk_fc = fut.groupby("Week", as_index=False).agg(
            Start=("dt", "min"),
            End=("dt", "max"),
            Forecast_Orders=("pred", "sum"),
            CI_95_Low=("lo95", "sum"),
            CI_95_High=("hi95", "sum"),
        )
        for col in ["Forecast_Orders", "CI_95_Low", "CI_95_High"]:
            wk_fc[col] = wk_fc[col].round(0).astype(int)
        st.dataframe(wk_fc, use_container_width=True, hide_index=True)

    # =========================================================================
    # TAB 5: BONUS — GLASS-BOX ASK THE DATA
    # =========================================================================
    with tab5:
        st.markdown(
            """
            <div class="takeaway">
                <strong>Glass-Box SQL Chat:</strong> Click any executive question below, ask in plain English, or type any
                read-only <code>SELECT</code> SQL query. Runs directly on cleaned DuckDB tables — zero API keys, zero hallucinations.
            </div>
            """,
            unsafe_allow_html=True,
        )

        if "chat_history" not in st.session_state:
            st.session_state.chat_history = []

        chip_cols = st.columns(2)
        clicked = None
        for idx, pq in enumerate(PRESET_QUESTIONS):
            if chip_cols[idx % 2].button(pq, key=f"q_{idx}", use_container_width=True):
                clicked = pq

        typed = st.chat_input("Ask a question (e.g., 'Night profit in Bengaluru') or run a SELECT query...")
        active_q = clicked or typed
        if active_q:
            st.session_state.chat_history.append({"q": active_q, "res": answer_question(con, active_q)})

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