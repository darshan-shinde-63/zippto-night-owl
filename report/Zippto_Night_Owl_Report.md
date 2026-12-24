# Zippto Night Owl: Executive Report & CFO Decision Memo

* **Author:** Darshan Yogesh Shinde  
* **GitHub Repository:** https://github.com/darshan-shinde-63/zippto-night-owl  
* **Live Interactive Dashboard:** https://zippto-night-owl-3wvyg84dhcazxc7pvaxues.streamlit.app/  
* **Dataset Scope:** 340,249 raw order rows across 16 weeks (3 Aug 2026 – 22 Nov 2026); 316,981 cleaned delivered orders (173,726 post-launch; 29,343 night orders).

---

## CFO Decision Memo (1 Page)

**TO:** Chief Financial Officer & Head of Growth, Zippto  
**DATE:** 24 December 2026  
**SUBJECT:** Night Owl (00:00–04:00 IST) Verdict — **MODIFY, DO NOT KILL**

### The Decision
**Keep Night Owl live, but immediately restructure pricing, operating hours, and city footprint:**
1. **End free night delivery immediately** and restore the ₹25 night delivery fee across all users.
2. **Trim Night Owl hours from 00:00–04:00 IST to 00:00–02:00 IST** (capturing 71.9% of night volume while eliminating the unprofitable 2–4 AM tail).
3. **Pause night operations in Hyderabad and Gurugram** (or run a 4-week consolidation pilot reducing 4 dark stores → 2 central night hubs per city, gated on maintaining ≥75% on-time SLA).

*Projected Impact:* Moves Night Owl from an **8-week loss of -₹6.32L (-₹21.52/order)** to a **profitable +₹1.06L to +₹3.24L** depending on whether store shift costs are fixed or pro-rata by hour — an **annualized cash swing of +₹48L to +₹62L**.

### Three Pieces of Evidence
1. **Night orders are variable-margin positive (+₹48.71/order); losses come from fixed store density and the ₹25 fee waiver.**  
   Each night order yields ₹102.13 goods gross margin + ₹11.58 delivery fee minus ₹58.00 rider and ₹7.00 packaging costs = **+₹48.71 CM1**. Only the ₹2,300/store-night fixed store cost (₹70.23/order blended) drags CM2 to **-₹21.52/order**. In the **control arm (paying ₹25 fee)**, **Bengaluru (+₹10.58/order)** and **Mumbai (+₹4.31/order)** are *already profitable* after store costs. By contrast, **Hyderabad (-₹52.14 blended / -₹38.24 control)** and **Gurugram (-₹50.65 blended / -₹37.14 control)** average only 22.6–23.4 orders/store-night — well below the ~37 orders/store-night break-even threshold at ₹25 fee.
2. **Hours 02:00–04:00 IST drive 99% of total night losses while generating only 28% of orders.**  
   Allocating night-store overhead pro-rata (₹575/store-hour), **00:00–01:00 IST is already profitable (+₹6.90/order, +₹84.8K)** and **01:00–02:00 IST (-₹10.38/order)** turns strongly positive once the ₹25 fee is restored. Meanwhile, **02:00–03:00 (-₹2.56L)** and **03:00–04:00 (-₹3.69L)** account for **-₹6.25L (99.0%)** of the entire -₹6.32L loss.
3. **Free delivery created novelty-driven frequency, not durable habit or daytime halo — at an unsustainable cost.**  
   While overall night orders/assigned user rose **+14.85%** (0.7467 vs 0.6501, p < 0.0001), **night conversion did not move** (21.53% vs 21.18%, p = 0.377). Weekly treatment lift decayed linearly at **-4.26 pp/week** (R² = 0.814, p = 0.0022), falling from **+36.57% in Launch Week 1 to -0.03% by Week 8**. Waiving ₹3.94L in fees bought ~2,038 temporary incremental orders — destroying **-₹129.20 of variable margin per incremental order**. Growth's daytime halo hypothesis also failed both causal checks (RCT daytime orders p = 0.275; pre/post DiD = -0.053 orders/user, p = 0.089).

### Key Risks & Mitigations
* **Indivisible Shift Costs:** If the ₹2,300/night store staffing cost cannot be prorated when closing at 2 AM, trimming hours alone saves nothing. *Mitigation:* Keeping **Bengaluru + Mumbai open 12–4 AM at ₹25 fee** is still profit-positive (+₹1.06L over 8 weeks) even with zero shift-cost proration.
* **Volume Reversal When Restoring the ₹25 Fee:** Former free-delivery users may temporarily dip in order frequency. *Mitigation:* Week 8 lift already reached -0.03% (suggesting minimal steady-state elasticity), and our dashboard's What-If Simulator shows Bengaluru + Mumbai remain profitable even under a -13% stress test.
* **Elevated Night Refund Rate & Peak SLA Risk:** Night refund rate (**2.72%**) is 50% higher than day (**1.81%**), trimming true economics by ₹2.84–₹12.92/order depending on inventory recovery, and on-time % dips slightly from 80.3% to 78.5% above 55 orders/store-night. *Mitigation:* Audit night picker accuracy/missing items before any store consolidation in Gurugram/Hyderabad.

---

## M1: Data Quality Audit & Cleaning Lineage

All cleaning is executed deterministically in `sql/02_clean_pipeline.sql` (DuckDB SQL).

| Step / Planted Issue | Rows Affected | Exact Fix Applied | Resulting Row Count |
| :--- | ---: | :--- | ---: |
| Raw `orders.csv` ingested | — | Forced `VARCHAR` on `created_at` to prevent OS timezone auto-casting | 340,249 |
| **Mixed UTC & IST timestamps (Q11)** | **102,224** | All `legacy_pos` rows end in `Z` (UTC); converted via `+ INTERVAL 330 MINUTE` to IST. Flipped **17,710 raw rows** across the 00:00–04:00 IST boundary. | 340,249 |
| **Non-standard city spellings** | **102,359** | Standardized 13 variants (`Bangalore`, `BLR`, `bengaluru `, `Bombay`, `mumbai`, `Gurgaon`, `gurugram`, `Hyd`, `hyderabad `) to 4 canonical cities. | 340,249 |
| **Duplicate order rows (Q10)** | **3,702** | Deduplicated on `order_id` **after** city & IST normalization (`1,133` exact raw duplicates + `2,569` cross-system/spelling duplicates verified 100% identical post-normalization). | 336,547 |
| **Test orders (`is_test = True`)** | **900** (917 raw) | Removed `T...` / `C_TEST_QA` / ₹1 GMV QA orders. | 335,647 |
| **Cancelled orders** | **8,661** | Excluded from delivered-order KPIs per brief definitions. | 326,986 |
| **Negative refund rows (`-R`)** | **10,005** | Linked 1-to-1 to parent `DELIVERED` order via `REPLACE(order_id, '-R', '')`. Caught a **fixed 360-min (6-hr) refund lag** that shifted 4,303 refunds across midnight, 33 across launch date, and 36 into Week 17 (`2026-11-23`). | 316,981 |
| **Final Cleaned Delivered Orders (Q1)** | — | Verified 112 active days (`2026-08-03` to `2026-11-22`); 56 post-launch nights × 16 night-enabled stores = **896 store-nights** (0 zero-order nights; explicit spine retained). | **316,981** |

---

## M2: Unit Economics & Contribution Margin Build-Up

**Formula (`cost_sheet.json`):** `Net Revenue = 0.22 × (GMV − Discount) + Delivery Fee` | `CM1 = Net Revenue − Rider − Packaging` | `CM2 = CM1 − Night Store Cost (₹2,300/store-night)`.

### 1. Night vs. Day Margin Waterfall (Post-Launch, ₹ per Order)

| Component | Night (n = 29,343) | Day (n = 144,383) |
| :--- | ---: | ---: |
| Gross GMV (AOV) | ₹475.08 | ₹575.30 |
| Goods Gross Margin — 22% of (GMV − Discount) | +₹102.13 | +₹123.99 |
| Delivery Fee Collected | +₹11.58 | +₹15.00 |
| **Net Revenue per Order** | **₹113.71** | **₹138.99** |
| Rider Cost (`cost_rider_by_hour.csv`) | -₹58.00 | -₹34.81 |
| Packaging Cost | -₹7.00 | -₹7.00 |
| **Variable Contribution Margin (CM1)** | **+₹48.71** | **+₹97.17** |
| Fixed Night Store Cost (896 store-nights × ₹2,300) | -₹70.23 | ₹0.00 |
| **Final Contribution Margin (CM2 — Q6)** | **-₹21.52** | **+₹97.17** |
| *Sensitivity: CM2 on Net GMV (22% refund margin loss)* | *-₹24.36* | *+₹94.88* |
| *Sensitivity: CM2 with 100% refund cash write-off* | *-₹34.44* | *+₹86.76* |

### 2. Night Economics by City & Experiment Arm

| City | Night Orders | Orders / Store-Night | Blended CM2 / Ord | Control (₹25 Fee) CM2 | Free Delivery (₹0) CM2 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Bengaluru** | 10,070 | 45.0 | -₹1.77 | **+₹10.58** | -₹12.72 |
| **Mumbai** | 8,973 | 40.1 | -₹9.41 | **+₹4.31** | -₹20.78 |
| **Gurugram** | 5,239 | 23.4 | -₹50.65 | -₹37.14 | -₹61.95 |
| **Hyderabad** | 5,061 | 22.6 | **-₹52.14** | -₹38.24 | -₹64.74 |

### 3. Night Economics by Hour Band (Pro-Rata ₹575 / Store-Hour)

| Hour Band (IST) | Night Orders | Volume Share | CM1 / Ord | Store Cost / Ord | CM2 / Ord | 8-Wk Net Profit |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **00:00–01:00** | 12,281 | 41.9% | +₹48.85 | -₹41.95 | **+₹6.90** | **+₹84,758** |
| **01:00–02:00** | 8,796 | 30.0% | +₹48.20 | -₹58.57 | -₹10.38 | -₹91,267 |
| **02:00–03:00** | 5,303 | 18.1% | +₹48.93 | -₹97.15 | -₹48.22 | -₹255,710 |
| **03:00–04:00** | 2,963 | 10.1% | +₹49.24 | -₹173.88 | -₹124.64 | -₹369,294 |

---

## M3: The 12 Business Questions (Verified Answer Table)

Exact SQL queries for every row are stored in `sql/04_12_questions.sql` and auto-verified in `report/12_answers_table.md`.

| # | Question | Verified Answer | SQL Reference |
| :-: | :--- | :--- | :--- |
| **Q1** | Delivered orders after cleaning (all 16 weeks) | **316,981** | `sql/04_12_questions.sql` `[Q1]` |
| **Q2** | Net GMV (GMV − refunds) by city since launch, ranked | **1. Bengaluru:** ₹32,123,771.74 · **2. Mumbai:** ₹29,164,027.49 · **3. Gurugram:** ₹17,017,372.66 · **4. Hyderabad:** ₹16,815,852.52 | `sql/04_12_questions.sql` `[Q2]` |
| **Q3** | Share of orders since launch that are night orders (%) | **16.89%** (29,343 / 173,726) | `sql/04_12_questions.sql` `[Q3]` |
| **Q4** | Average order value (GMV) of night and day orders since launch | **Night:** ₹475.08 · **Day:** ₹575.30 | `sql/04_12_questions.sql` `[Q4]` |
| **Q5** | On-time % (delivered ≤ promised minutes) since launch | **Night:** 80.31% (15-min SLA) · **Day:** 66.58% (10-min SLA) | `sql/04_12_questions.sql` `[Q5]` |
| **Q6** | Contribution margin per order since launch (incl. 0-order store-nights) | **Night:** -₹21.52 · **Day:** +₹97.17 | `sql/04_12_questions.sql` `[Q6]` |
| **Q7** | City with most negative contribution margin per night order | **Hyderabad** (-₹52.14/order) | `sql/04_12_questions.sql` `[Q7]` |
| **Q8** | Night repeat rate (% of night buyers with 2+ night orders) | **85.72%** (7,687 / 8,968 night buyers) | `sql/04_12_questions.sql` `[Q8]` |
| **Q9** | Refund rate (refunded GMV as % of GMV) since launch | **Night:** 2.72% · **Day:** 1.81% | `sql/04_12_questions.sql` `[Q9]` |
| **Q10** | Duplicate order rows removed | **3,702** (340,249 → 336,547) | `sql/04_12_questions.sql` `[Q10]` |
| **Q11** | Raw rows stamped in UTC | **102,224** (all `legacy_pos` rows) | `sql/04_12_questions.sql` `[Q11]` |
| **Q12** | Experiment: night orders/assigned user & % lift | **Free Delivery:** 0.7467 · **Control:** 0.6501 · **Lift: +14.85%** | `sql/04_12_questions.sql` `[Q12]` |

---

## M4: Experiment Readout (Free Delivery vs. Control)

* **Randomisation & SRM Audit:** 42,000 assigned users (`21,098` free_delivery = 50.233% vs `20,902` control = 49.767%). Chi-square SRM = 0.9147 (**p = 0.3389 — PASS**). City distribution balanced (p = 0.4925). Pre-launch orders (-0.19%, p = 0.826) and GMV (-0.56%, p = 0.534) balanced. *(One minor covariate imbalance: signup tenure differed by -2.95 days / -1.15%, p = 0.0088; practically negligible.)*

| Metric (Intent-to-Treat across all 42,000 users unless noted) | Control (₹25) | Free Delivery (₹0) | Abs Diff [95% CI] | Rel Lift | p-value |
| :--- | ---: | ---: | :--- | ---: | ---: |
| Night Conversion Rate (ITT) | 21.18% | 21.53% | +0.35 pp [-0.43, +1.14] | +1.67% | 0.3773 |
| **Night Orders / Assigned User (ITT)** | **0.6501** | **0.7467** | **+0.0966 [+0.0670, +0.1262]** | **+14.85%** | **<0.0001** |
| Night Orders / Active Night Buyer | 3.0703 | 3.4685 | +0.3982 [+0.3291, +0.4674] | +12.97% | <0.0001 |
| Night AOV (Order-Level GMV) | ₹474.54 | ₹475.54 | +₹0.99 [-4.19, +6.18] | +0.21% | 0.7072 |
| **Night Variable CM1 / Assigned User** | **₹40.30** | **₹27.82** | **-₹12.48 [-14.16, -10.80]** | **-30.96%** | **<0.0001** |
| Post-Launch Day Orders / User | 3.4213 | 3.4539 | +0.0326 [-0.0260, +0.0912] | +0.95% | 0.2752 |
| Post-Launch Total Orders / User | 4.0714 | 4.2006 | +0.1292 [+0.0635, +0.1949] | +3.17% | 0.0001 |
| Post-Launch Total Variable CM1 / User | ₹371.84 | ₹364.37 | -₹7.47 [-13.77, -1.16] | -2.01% | 0.0204 |

* *Bootstrap & CUPED Verification:* Non-parametric 2,000-sample bootstrap 95% CI (`[+0.0679, +0.1265]`) and CUPED-adjusted lift (`+14.86%`) confirm robustness against zero inflation and skew.
* **Novelty Decay (Launch Weeks 1–8):** Weekly lift fell monotonically from **+36.57% (W1)** → **+27.19% (W2)** → **+12.05% (W3)** → **+14.42% (W4)** → **+10.19% (W5)** → **+12.51% (W6)** → **+7.47% (W7)** → **-0.03% (W8)** (linear slope = **-4.26 pp/week**, R² = 0.814, p = 0.0022).
* **Threats to Validity (SUTVA / Interference):** Both arms share the same 16 dark stores and 240 riders. Testing store-night load buckets shows on-time % stays steady at **80.32%–80.37%** up to 54 orders/store-night and dips slightly to **78.54%** on the 24 peak store-nights (55+ orders) — minimal distortion today, but an operational risk if consolidating hubs.

---

## M5: Live Interactive Dashboard

Deployed publicly with zero login required at **https://zippto-night-owl-3wvyg84dhcazxc7pvaxues.streamlit.app/**:
* **Tab 1 (Overview & Drill-Down):** Cross-filtered Orders, Net/Gross GMV, AOV, CM2/CM1 Margin, Repeat Rate, and On-Time % across City, Hour Band, Week, Shift, and Experiment Group + City → Store drill-down.
* **Tab 2 (Unit Economics & CFO What-If Simulator):** CM1→CM2 waterfall, City × Arm profitability proof, hourly loss breakdown, and interactive policy sliders (with pro-rata vs. indivisible store cost toggle).
* **Tab 3 (A/B Experiment & Novelty):** SRM/balance badges, full ITT table, novelty decay curve, and SUTVA load audit.
* **Tab 4 (Bonus Halo & Forecast)** and **Tab 5 (Bonus Glass-Box Ask the Data SQL Chat)**.

---

## M7: AI Judgment (Specific & Honest Reflection)

* **Where AI helped:** Accelerated schema profiling (`src/inspect_raw.py`), generated clean DuckDB SQL boilerplates (`+ INTERVAL 330 MINUTE` timezone normalization), structured the statistical validation suite (SRM, bootstrap CIs, CUPED, DiD), and scaffolded the Plotly/Streamlit dashboard.
* **How I independently verified every output:** (1) Reconciled row counts at every transformation stage (`340,249 → 336,547 → 316,981`) so zero rows disappeared silently; (2) cross-checked all 12 SQL answers in DuckDB against independent Pandas aggregations; (3) audited raw duplicate pairs, `-R` refund timestamps, and experiment delivery-fee assignments directly on sample rows.
* **Concrete places where AI got it wrong (and how I caught & fixed them):**
  1. **Hourly fixed-cost allocation distortion:** The first-pass hourly SQL query allocated `allocated_night_store_cost` equally per order across the whole night, making all four night hours look nearly identical (`-₹21.24` to `-₹21.84`/order). Because 00:00–01:00 has 4.1× the volume of 03:00–04:00 (12,281 vs. 2,963 orders), that masked the core business insight. Re-allocating the ₹2,300 store-night cost pro-rata per operating hour (`₹575/store-hour`) revealed that **00:00–01:00 is profitable (+₹6.90/order)** while **03:00–04:00 loses -₹124.64/order** — completely sharpening the CFO recommendation.
  2. **Q12 rounding drift:** Computing `% lift` in Python from rounded SQL display means (`0.746706` vs `0.650129`) initially produced `14.86%`, whereas computing directly inside SQL at full double precision gives the exact **`14.85%`**. I locked all 12 calculations inside `sql/04_12_questions.sql` with rounding applied only at the final output.

---

## Bonus Analyses

1. **Daytime Halo Effect (Do night users order more during the day?):**  
   * **RCT Check:** Free-delivery users placed 3.4539 daytime orders vs. 3.4213 in control (+0.0326, p = 0.275 — not significant).  
   * **Difference-in-Differences (DiD):** Comparing Weeks 1–8 vs. Weeks 9–16 daytime orders, night adopters shifted **-0.0148** while non-night users shifted **+0.0382** (DiD = **-0.053**, 95% CI `[-0.1141, +0.0081]`, p = 0.089).  
   * **Conclusion:** No daytime halo and no daytime cannibalization — night delivery is net incremental in volume (+3.17% total orders/user) but must earn its keep on standalone night margins.
2. **4-Week Night Demand Forecast (Weeks 17–20):**  
   * Built an interpretable Day-of-Week Seasonal + Linear Trend OLS model on the 56 post-launch nights.
   * **2-Week Rolling Backtest (Days 43–56):** `MAE = 23.6 orders/night`, **`MAPE = 4.61%`**.
   * **Forecast (Status Quo):** Week 17: **3,436** (`[3,086–3,785]`) · Week 18: **3,384** · Week 19: **3,332** · Week 20: **3,281** → **13,433 total night orders** (gently declining as launch novelty subsides).
3. **"Glass-Box" Ask the Data Chat:**  
   * Embedded in Tab 5 of the live Streamlit app — runs live read-only DuckDB SQL with 10 one-click executive prompts, natural-language routing, custom `SELECT` execution, and a transparent **"View Executed DuckDB SQL"** drawer (zero API keys, zero hallucinations).