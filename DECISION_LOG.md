# Decision Log & Walkthrough Defense Guide

Prepared specifically for the 3 walkthrough evaluation topics: **(1) Cleaning decisions**, **(2) Margin calculation**, and **(3) Whether the experiment result could be wrong**.

## 1. Cleaning Decisions (How to Defend M1)
* **Why normalize cities & UTC timestamps *before* deduplicating?**  
  Only `1,133` raw rows were exact duplicates, yet `3,702` rows shared duplicate `order_id`s. Auditing the extra `2,569` pairs proved they were the exact same orders logged twice across `app` (IST) and `legacy_pos` (UTC) or with inconsistent city strings (`Bangalore` vs. `Bengaluru`). Standardizing first proved 100% field equality across all `3,702` duplicate pairs.
* **Why convert `legacy_pos` UTC strings with `+ INTERVAL 330 MINUTE`?**  
  100% of `legacy_pos` rows (`102,224`) end in `Z` (UTC) while 100% of `app` rows (`238,025`) are naive IST. India observes a fixed UTC+05:30 offset with no daylight saving time, so adding 330 minutes guarantees identical IST timestamps across Windows and Linux cloud servers — flipping `17,710` raw rows across the midnight/4 AM shift boundary.
* **Why join `REFUNDED` rows to parent orders instead of filtering by refund timestamp?**  
  Every one of the `10,005` unique `-R` rows is timestamped **exactly 360 minutes (6 hours) after** its parent `DELIVERED` order. Filtering refunds on their own timestamp misclassifies `4,303` refunds across night/day shifts, `33` across launch date, and `36` into Nov 23 (Week 17).

## 2. How Margin Was Computed (How to Defend M2 & Q6)
* **Exact formula from `cost_sheet.json`:**  
  `CM1 (Variable) = 0.22 × (GMV - discount) + delivery_fee - rider_cost - packaging_cost`  
  `CM2 (Final) = CM1 - night_store_cost`
* **Fixed store-night spine:** Built an explicit cross-join of all `16` night-enabled stores × `56` post-launch nights (`896` store-nights × `₹2,300` = `₹20,60,800` total fixed overhead, or `₹70.23/order` across `29,343` night orders). Even though zero-order store-nights happened to be `0`, the spine guarantees zero-order nights are always charged in filtered slices.
* **Refund sensitivity:** Reported the literal cost-sheet figure (`-₹21.52`) as the primary Q6 answer and explicitly disclosed refund-adjusted sensitivity (`-₹24.36` on net GMV margin / `-₹34.44` assuming 100% unrecoverable inventory loss).
* **Hourly nuance:** Allocating ₹2,300 equally per order hides the 2–4 AM cash bleed; allocating pro-rata (`₹575/store-hour`) exposes that 00:00–01:00 is profitable (`+₹6.90/order`) while 02:00–04:00 creates 99% of losses.

## 3. Could the Experiment Result Be Wrong? (How to Defend M4)
1. **The headline `+14.85%` lift overstates long-run impact due to novelty decay:** Weekly lift dropped from `+36.57%` in Week 1 to `-0.03%` in Week 8 (`-4.26 pp/week`, p = 0.0022). Acting on the 8-week average would be a classic mistake.
2. **Shared marketplace interference (SUTVA):** Treatment and control users share the same 16 dark stores and 240 riders. Heavy treatment demand could theoretically slow deliveries for control users; our store-load audit shows on-time % stayed steady (~80.3%) up to 54 orders/store-night and dipped slightly to 78.5% at 55+ orders (minor today, watch-out if consolidating stores).
3. **Metric-choice trap (CM1 vs. allocated CM2):** Evaluating the A/B test on allocated CM2 (`-₹19.17/user`) double-penalizes the treatment arm because more treatment orders absorb a larger share of a fixed store cost. Variable **CM1 (`-₹12.48/user`)** is the unbiased causal margin impact.
4. **Minor baseline tenure imbalance:** Treatment users had 2.95 fewer tenure days at launch (253.6 vs. 256.6 days, p = 0.0088), though pre-launch orders (p = 0.826) and GMV (p = 0.534) were tightly balanced and CUPED adjustment left lift unchanged at `+14.86%`.