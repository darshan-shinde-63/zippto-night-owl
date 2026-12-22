import sys
from pathlib import Path
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RAW = Path("data/raw")
OUT = Path("data/deep_audit.txt")
lines: list[str] = []


def log(text: str = "") -> None:
    print(text)
    lines.append(str(text))


def main() -> None:
    log("=== 1. cost_sheet.json (raw) ===")
    log((RAW / "cost_sheet.json").read_text(encoding="utf-8"))

    log("\n=== 2. cost_rider_by_hour.csv (full) ===")
    rider_cost = pd.read_csv(RAW / "cost_rider_by_hour.csv")
    log(rider_cost.to_string(index=False))

    log("\n=== 3. stores.csv (full) ===")
    stores = pd.read_csv(RAW / "stores.csv")
    log(stores.to_string(index=False))
    log("\nNight-enabled stores by city:")
    log(pd.crosstab(stores["city"], stores["night_enabled"]).to_string())

    orders = pd.read_csv(
        RAW / "orders.csv",
        dtype={
            "order_id": str,
            "customer_id": str,
            "store_id": str,
            "rider_id": str,
            "city": str,
            "created_at": str,
            "source_system": str,
            "status": str,
            "promo_code": str,
        },
        low_memory=False,
    )
    customers = pd.read_csv(RAW / "customers.csv", dtype=str)
    exp = pd.read_csv(RAW / "experiment_assignment.csv", dtype=str)
    riders = pd.read_csv(RAW / "riders.csv", dtype=str)

    log(f"\n=== 4. TIMESTAMP FORMATS x SOURCE_SYSTEM (rows={len(orders):,}) ===")
    orders["ts_shape"] = orders["created_at"].str.replace(r"\d", "d", regex=True)
    log(pd.crosstab(orders["source_system"], orders["ts_shape"], margins=True).to_string())
    log("\nSamples where created_at ends with Z:")
    log(orders[orders["created_at"].str.endswith("Z", na=False)].head(3)[
        ["order_id", "source_system", "status", "created_at", "is_test"]
    ].to_string(index=False))
    log("\nSamples where created_at does NOT end with Z:")
    log(orders[~orders["created_at"].str.endswith("Z", na=False)].head(3)[
        ["order_id", "source_system", "status", "created_at", "is_test"]
    ].to_string(index=False))

    log("\n=== 5. DUPLICATE & ORDER_ID INVESTIGATION ===")
    log(f"Exact dup rows (all 15 raw cols): {orders.duplicated().sum():,}")
    orig_cols = [c for c in orders.columns if c != "ts_shape"]
    no_city = [c for c in orig_cols if c != "city"]
    log(f"Exact dup rows ignoring city: {orders.duplicated(subset=no_city).sum():,}")
    log(f"Dup rows on (order_id, status): {orders.duplicated(subset=['order_id', 'status']).sum():,}")
    log("\nDup (order_id, status) excess rows by status:")
    log(orders[orders.duplicated(subset=["order_id", "status"], keep="first")]["status"].value_counts().to_string())
    log("\nDup (order_id, status) excess rows by is_test:")
    log(orders[orders.duplicated(subset=["order_id", "status"], keep="first")]["is_test"].value_counts().to_string())

    # Check exact dup vs non-exact same (order_id, status)
    non_exact_mask = orders.duplicated(subset=["order_id", "status"], keep=False) & ~orders.duplicated(subset=orig_cols, keep=False)
    log(f"\nRows sharing (order_id, status) that are NOT exact raw duplicates: {non_exact_mask.sum():,}")
    if non_exact_mask.any():
        sample_oids = orders.loc[non_exact_mask, "order_id"].unique()[:3]
        log(orders[orders["order_id"].isin(sample_oids)][orig_cols].sort_values(["order_id", "status"]).to_string(index=False))

    # Status combinations per order_id
    log("\n=== 6. STATUS COMBINATIONS PER order_id ===")
    piv = (
        orders[["order_id", "status"]]
        .drop_duplicates()
        .assign(flag=1)
        .pivot(index="order_id", columns="status", values="flag")
        .fillna(0)
        .astype(int)
    )
    log(piv.groupby(list(piv.columns)).size().reset_index(name="n_order_ids").to_string(index=False))

    log("\norder_id prefix patterns by status:")
    orders["oid_pattern"] = orders["order_id"].str.replace(r"\d", "d", regex=True)
    log(pd.crosstab(orders["status"], orders["oid_pattern"]).to_string())

    log("\nSample REFUNDED rows (first 8):")
    ref_sample = orders[orders["status"] == "REFUNDED"].head(8)[
        ["order_id", "customer_id", "created_at", "source_system", "status", "gmv", "discount", "delivery_fee", "promo_code", "is_test"]
    ]
    log(ref_sample.to_string(index=False))

    # Show paired DELIVERED + REFUNDED rows if any exist
    if {"DELIVERED", "REFUNDED"}.issubset(piv.columns):
        paired = piv[(piv["DELIVERED"] == 1) & (piv["REFUNDED"] == 1)].index[:5]
        if len(paired) > 0:
            log("\nSample paired DELIVERED + REFUNDED order_ids:")
            log(orders[orders["order_id"].isin(paired)][orig_cols].sort_values(["order_id", "status"]).to_string(index=False))

    log("\n=== 7. GMV, DISCOUNT, DELIVERY FEE, PROMO CHECKS ===")
    for st, g in orders.groupby("status"):
        log(f"status={st}: rows={len(g):,} | gmv min={g['gmv'].min()} max={g['gmv'].max()} sum={g['gmv'].sum():,.2f} | neg_gmv={(g['gmv'] < 0).sum():,} | zero_gmv={(g['gmv'] == 0).sum():,}")
    log("\nDiscount summary by promo_code (including NaN):")
    log(orders.assign(promo=orders["promo_code"].fillna("NONE")).groupby(["status", "promo"])["discount"].agg(["count", "min", "median", "max"]).to_string())
    log("\nDelivery fee value counts by status:")
    log(pd.crosstab(orders["status"], orders["delivery_fee"]).to_string())

    log("\n=== 8. is_test OVERLAPS ===")
    log(pd.crosstab(orders["is_test"], orders["status"], margins=True).to_string())
    log(f"is_test=True rows that are exact duplicates: {orders[orders.duplicated(subset=orig_cols, keep='first')]['is_test'].sum():,}")
    log(f"is_test=True rows with created_at ending in Z: {orders[orders['is_test']]['created_at'].str.endswith('Z').sum():,}")
    log("Sample is_test=True rows:")
    log(orders[orders["is_test"]].head(5)[["order_id", "customer_id", "store_id", "city", "created_at", "status", "gmv"]].to_string(index=False))

    log("\n=== 9. TIMESTAMP RANGE & NIGHT WINDOW AUDIT (assuming Z/offset=UTC -> IST) ===")
    has_tz = orders["created_at"].str.contains(r"(Z|[+-]\d\d:?\d\d)$", regex=True, na=False)
    log(f"Rows with explicit UTC/tz suffix: {has_tz.sum():,}")
    ts_ist = pd.Series(pd.NaT, index=orders.index, dtype="datetime64[ns]")
    ts_ist.loc[has_tz] = pd.to_datetime(orders.loc[has_tz, "created_at"], utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    ts_ist.loc[~has_tz] = pd.to_datetime(orders.loc[~has_tz, "created_at"], format="mixed", errors="coerce")
    log(f"Unparsed timestamps: {ts_ist.isna().sum():,}")
    log(f"Min IST timestamp: {ts_ist.min()} | Max IST timestamp: {ts_ist.max()}")

    orders["ts_ist"] = ts_ist
    orders["hour_ist"] = ts_ist.dt.hour
    orders["date_ist"] = ts_ist.dt.date
    orders["post_launch"] = ts_ist >= pd.Timestamp("2026-09-28 00:00:00")
    orders["is_night_ist"] = orders["hour_ist"].isin([0, 1, 2, 3])
    orders["week_num"] = ((ts_ist - pd.Timestamp("2026-08-03 00:00:00")).dt.days // 7) + 1

    log("\nOrders by week_num (raw, IST-converted):")
    log(orders.groupby(["week_num", "is_night_ist"]).size().unstack(fill_value=0).to_string())

    log("\nHourly distribution (DELIVERED, non-test, post-launch vs pre-launch):")
    dnt = orders[(orders["status"] == "DELIVERED") & (~orders["is_test"])]
    log(pd.crosstab(dnt["hour_ist"], dnt["post_launch"]).to_string())

    # Night orders on night_enabled=False stores?
    dnt_s = dnt.merge(stores[["store_id", "night_enabled"]], on="store_id", how="left")
    log("\nDELIVERED non-test night orders (00-03 IST) by post_launch x store.night_enabled:")
    log(pd.crosstab(dnt_s[dnt_s["is_night_ist"]]["post_launch"], dnt_s[dnt_s["is_night_ist"]]["night_enabled"].astype(str)).to_string())

    # Delivery fee vs experiment group post-launch night orders
    dnt_e = dnt.merge(exp[["customer_id", "experiment_group"]], on="customer_id", how="left")
    log("\nPost-launch night DELIVERED orders: delivery_fee x experiment_group:")
    pl_night = dnt_e[dnt_e["post_launch"] & dnt_e["is_night_ist"]]
    log(pd.crosstab(pl_night["experiment_group"].fillna("MISSING"), pl_night["delivery_fee"]).to_string())

    # Promo code by night/day & pre/post
    log("\nPromo code x (post_launch, is_night_ist) on DELIVERED non-test:")
    log(pd.crosstab([dnt["post_launch"], dnt["is_night_ist"]], dnt["promo_code"].fillna("NONE")).to_string())

    # How many orders flip across the midnight boundary (night vs day) due to UTC->IST?
    naive_hr = pd.to_datetime(orders.loc[has_tz, "created_at"], utc=True).dt.hour
    ist_hr = ts_ist.loc[has_tz].dt.hour
    flips = (naive_hr.isin([0, 1, 2, 3]) != ist_hr.isin([0, 1, 2, 3])).sum()
    log(f"\nUTC-stamped raw rows that FLIP night<->day when converted to IST: {flips:,}")

    log("\n=== 10. REFERENTIAL INTEGRITY & CITY CONSISTENCY ===")
    city_map = {
        "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
        "mumbai": "Mumbai", "bombay": "Mumbai",
        "gurugram": "Gurugram", "gurgaon": "Gurugram",
        "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    }
    orders["city_clean"] = orders["city"].str.strip().str.lower().map(city_map)
    log(f"Unmapped cities in orders: {orders['city_clean'].isna().sum():,}")
    log(f"Orders missing from customers.csv: {(~orders['customer_id'].isin(customers['customer_id'])).sum():,}")
    log(f"Orders missing from experiment_assignment.csv: {(~orders['customer_id'].isin(exp['customer_id'])).sum():,}")
    log(f"Orders missing from stores.csv: {(~orders['store_id'].isin(stores['store_id'])).sum():,}")
    log(f"Orders missing from riders.csv: {(~orders['rider_id'].isin(riders['rider_id'])).sum():,}")

    # City mismatch checks
    m_s = orders[["city_clean", "store_id"]].merge(stores[["store_id", "city"]], on="store_id", how="left")
    m_c = orders[["city_clean", "customer_id"]].merge(customers[["customer_id", "city"]], on="customer_id", how="left")
    m_r = orders[["city_clean", "rider_id"]].merge(riders[["rider_id", "city"]], on="rider_id", how="left")
    log(f"Order city != Store city: {(m_s['city_clean'] != m_s['city']).sum():,}")
    log(f"Order city != Customer city: {(m_c['city_clean'] != m_c['city']).sum():,}")
    log(f"Order city != Rider city: {(m_r['city_clean'] != m_r['city']).sum():,}")

    # Check if customer signup_date ever after order date
    oc = orders[["customer_id", "ts_ist"]].merge(customers[["customer_id", "signup_date"]], on="customer_id", how="left")
    oc["signup_dt"] = pd.to_datetime(oc["signup_date"])
    log(f"Orders placed before customer signup_date: {(oc['ts_ist'] < oc['signup_dt']).sum():,}")

    # On-time & promised_minutes quick check
    log("\npromised_minutes x (post_launch, is_night_ist) on DELIVERED non-test:")
    log(pd.crosstab([dnt["post_launch"], dnt["is_night_ist"]], dnt["promised_minutes"]).to_string())

    # Check zero-order store-nights count & date range for stores
    log("\nDistinct post-launch dates in dataset:")
    pl_dates = pd.Series(orders.loc[orders["post_launch"], "date_ist"].dropna().unique()).sort_values()
    log(f"Count={len(pl_dates)} | first={pl_dates.iloc[0]} | last={pl_dates.iloc[-1]}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    log(f"\nSaved deep audit to: {OUT.resolve()}")


if __name__ == "__main__":
    main()