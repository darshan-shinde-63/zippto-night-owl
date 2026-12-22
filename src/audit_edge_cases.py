import sys
from pathlib import Path
import pandas as pd
import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RAW = Path("data/raw")
OUT = Path("data/edge_cases.txt")
lines: list[str] = []


def log(text: str = "") -> None:
    print(text)
    lines.append(str(text))


def main() -> None:
    orders = pd.read_csv(
        RAW / "orders.csv",
        dtype={
            "order_id": str, "customer_id": str, "store_id": str, "rider_id": str,
            "city": str, "created_at": str, "source_system": str, "status": str,
            "promo_code": str,
        },
        low_memory=False,
    )
    stores = pd.read_csv(RAW / "stores.csv")

    # Standardize city & convert UTC -> IST
    city_map = {
        "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
        "mumbai": "Mumbai", "bombay": "Mumbai",
        "gurugram": "Gurugram", "gurgaon": "Gurugram",
        "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    }
    orders["city_clean"] = orders["city"].str.strip().str.lower().map(city_map)
    has_tz = orders["created_at"].str.endswith("Z", na=False)
    ts_ist = pd.Series(pd.NaT, index=orders.index, dtype="datetime64[ns]")
    ts_ist.loc[has_tz] = (
        pd.to_datetime(orders.loc[has_tz, "created_at"], utc=True)
        .dt.tz_convert("Asia/Kolkata")
        .dt.tz_localize(None)
    )
    ts_ist.loc[~has_tz] = pd.to_datetime(orders.loc[~has_tz, "created_at"], format="mixed")
    orders["ts_ist"] = ts_ist
    orders["date_ist"] = ts_ist.dt.date
    orders["hour_ist"] = ts_ist.dt.hour
    orders["is_night"] = orders["hour_ist"].isin([0, 1, 2, 3])
    orders["post_launch"] = orders["ts_ist"] >= pd.Timestamp("2026-09-28 00:00:00")

    log("=== 1. DUPLICATE CONSISTENCY AFTER CITY + IST NORMALIZATION ===")
    check_cols = [
        "order_id", "customer_id", "store_id", "rider_id", "city_clean",
        "ts_ist", "status", "gmv", "discount", "delivery_fee",
        "promo_code", "promised_minutes", "delivered_minutes", "is_test",
    ]
    exact_after_norm = orders.duplicated(subset=check_cols).sum()
    oid_dups = orders.duplicated(subset=["order_id"]).sum()
    log(f"Total dup rows on order_id: {oid_dups:,}")
    log(f"Exact dup rows on ALL normalized fields (excl. source_system/raw city/raw ts): {exact_after_norm:,}")
    if oid_dups != exact_after_norm:
        diff_mask = orders.duplicated(subset=["order_id"], keep=False) & ~orders.duplicated(subset=check_cols, keep=False)
        log(f"CONFLICTING duplicate order_ids: {orders.loc[diff_mask, 'order_id'].nunique():,}")
        log(orders.loc[diff_mask, check_cols + ["source_system"]].sort_values("order_id").head(10).to_string(index=False))

    # Dedup on order_id (keep first, since all fields match)
    dedup = orders.drop_duplicates(subset=["order_id"], keep="first").copy()
    log(f"\nDeduplicated rows (all statuses, incl test): {len(dedup):,}")
    log(f"Test rows after dedup: {dedup['is_test'].sum():,}")
    non_test = dedup[~dedup["is_test"]].copy()
    log("Non-test deduplicated rows by status:")
    log(non_test["status"].value_counts().to_string())

    log("\n=== 2. WEEK 17 / DATE RANGE BY STATUS (NON-TEST, DEDUP) ===")
    for st, g in non_test.groupby("status"):
        log(f"{st:10s} | min={g['ts_ist'].min()} | max={g['ts_ist'].max()} | distinct_dates={g['date_ist'].nunique()}")
    log("\nAll rows on 2026-11-23 (non-test, dedup) by status & hour_ist:")
    nov23 = non_test[non_test["date_ist"] == pd.Timestamp("2026-11-23").date()]
    if not nov23.empty:
        log(pd.crosstab(nov23["hour_ist"], nov23["status"]).to_string())
    else:
        log("None")

    log("\n=== 3. REFUND LINKAGE & FULL vs PARTIAL CHECK ===")
    deliv = non_test[non_test["status"] == "DELIVERED"].copy()
    canc = non_test[non_test["status"] == "CANCELLED"].copy()
    ref = non_test[non_test["status"] == "REFUNDED"].copy()
    ref["parent_id"] = ref["order_id"].str.replace(r"-R$", "", regex=True)

    log(f"Unique REFUNDED rows: {len(ref):,}")
    log(f"Unique parent_ids in REFUNDED: {ref['parent_id'].nunique():,}")
    log(f"Matches a DELIVERED order_id: {ref['parent_id'].isin(deliv['order_id']).sum():,}")
    log(f"Matches a CANCELLED order_id: {ref['parent_id'].isin(canc['order_id']).sum():,}")
    log(f"Unmatched REFUNDED rows: {(~ref['parent_id'].isin(deliv['order_id']) & ~ref['parent_id'].isin(canc['order_id'])).sum():,}")

    rj = ref.merge(
        deliv[["order_id", "customer_id", "store_id", "city_clean", "ts_ist", "is_night", "post_launch", "gmv", "discount", "delivery_fee"]],
        left_on="parent_id", right_on="order_id", suffixes=("_ref", "_ord"), how="left"
    )
    rj["abs_ref_gmv"] = rj["gmv_ref"].abs()
    rj["ref_ratio"] = rj["abs_ref_gmv"] / rj["gmv_ord"]
    rj["lag_mins"] = (rj["ts_ist_ref"] - rj["ts_ist_ord"]).dt.total_seconds() / 60.0

    log(f"Refund ratio (abs(ref_gmv)/parent_gmv): min={rj['ref_ratio'].min():.4f}, median={rj['ref_ratio'].median():.4f}, max={rj['ref_ratio'].max():.4f}")
    log(f"Full refunds (ratio >= 0.999): {(rj['ref_ratio'] >= 0.999).sum():,} | Partial refunds: {(rj['ref_ratio'] < 0.999).sum():,}")
    log(f"Refund timestamp lag (minutes): min={rj['lag_mins'].min():.1f}, median={rj['lag_mins'].median():.1f}, max={rj['lag_mins'].max():.1f}")
    log(f"Refund is_night != Parent is_night: {(rj['is_night_ref'] != rj['is_night_ord']).sum():,}")
    log(f"Refund post_launch != Parent post_launch: {(rj['post_launch_ref'] != rj['post_launch_ord']).sum():,}")
    log(f"Refund city != Parent city: {(rj['city_clean_ref'] != rj['city_clean_ord']).sum():,}")
    log("\nSample 5 joined refund->parent rows:")
    log(rj[["order_id_ref", "ts_ist_ord", "ts_ist_ref", "gmv_ord", "gmv_ref", "ref_ratio", "is_night_ord", "is_night_ref"]].head(5).to_string(index=False))

    log("\n=== 4. ZERO-ORDER STORE-NIGHTS CHECK (POST-LAUNCH DELIVERED) ===")
    pl_deliv = deliv[deliv["post_launch"]].copy()
    pl_night = pl_deliv[pl_deliv["is_night"]].copy()
    night_stores = stores[stores["night_enabled"]]["store_id"].tolist()
    all_pl_dates = pd.date_range(pl_deliv["date_ist"].min(), pl_deliv["date_ist"].max(), freq="D").date
    log(f"Post-launch DELIVERED date span: {all_pl_dates[0]} to {all_pl_dates[-1]} ({len(all_pl_dates)} days)")
    grid = pd.MultiIndex.from_product([night_stores, all_pl_dates], names=["store_id", "date_ist"]).to_frame(index=False)
    cnts = pl_night.groupby(["store_id", "date_ist"]).size().reset_index(name="n_orders")
    grid = grid.merge(cnts, on=["store_id", "date_ist"], how="left").fillna({"n_orders": 0})
    grid = grid.merge(stores[["store_id", "city"]], on="store_id", how="left")
    log(f"Total possible store-nights (16 stores x {len(all_pl_dates)} nights): {len(grid):,}")
    log(f"Store-nights with ZERO night orders: {(grid['n_orders'] == 0).sum():,}")
    log("\nZero-order store-nights & avg night orders/store-night by city:")
    log(
        grid.groupby("city").agg(
            total_store_nights=("n_orders", "size"),
            zero_order_nights=("n_orders", lambda s: int((s == 0).sum())),
            total_night_orders=("n_orders", "sum"),
            avg_orders_per_store_night=("n_orders", "mean"),
        ).to_string()
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    log(f"\nSaved edge cases to: {OUT.resolve()}")


if __name__ == "__main__":
    main()