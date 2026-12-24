# 🦉 Zippto Night Owl: Unit Economics & Experiment Analysis

**India AI Open 2026 — Round 2 (Data Analyst · Gen AI Build)**  
*Settling the CFO vs. Growth debate on midnight-to-4 AM grocery delivery across 340,249 order records.*

* **Live Dashboard (No Login Required):** https://zippto-night-owl-3wvyg84dhcazxc7pvaxues.streamlit.app/
* **Executive Report & 1-Page CFO Memo:** [View Report](report/Zippto_Night_Owl_Report.md)
* **Verified 12 Business Question Answers & SQL:** [12_answers_table.md](report/12_answers_table.md)
* **Walkthrough Defense & AI Judgment Log:** [DECISION_LOG.md](DECISION_LOG.md)

---

## Executive Summary (Verdict: Modify, Don't Kill)

| Metric (Post-Launch, Weeks 9–16) | Night (00:00–04:00 IST) | Day (06:00–24:00 IST) |
| :--- | ---: | ---: |
| Delivered Orders (cleaned) | 29,343 (16.89% share) | 144,383 |
| Average Order Value (GMV) | ₹475.08 | ₹575.30 |
| On-Time Delivery % | 80.31% (15-min SLA) | 66.58% (10-min SLA) |
| Refund Rate (% of GMV) | 2.72% | 1.81% |
| Variable Margin (CM1 / Order) | **+₹48.71** | **+₹97.17** |
| Contribution Margin (CM2 / Order) | **-₹21.52** | **+₹97.17** |

* **Root Cause:** Night orders make **+₹48.71 variable margin**, so unit pricing isn't broken — **fixed dark-store density (₹2,300/store-night)** is. In the control arm (₹25 delivery fee), **Bengaluru (+₹10.58/order)** and **Mumbai (+₹4.31/order)** are already profitable, while **Hyderabad (-₹52.14 blended)** and **Gurugram (-₹50.65)** lack order density (~23 orders/store-night vs. ~37 break-even). Hours **02:00–04:00** generate **99% of total night losses**.
* **A/B Experiment Verdict:** Free delivery lifted night orders/assigned user by **+14.85%** (0.7467 vs 0.6501, p < 0.0001), but conversion stayed flat (p = 0.377), lift decayed from **+36.57% (W1) → -0.03% (W8)**, variable CM1 dropped **-₹12.48/user** (-₹129.20 per incremental order), and daytime halo was zero (RCT p = 0.275; DiD p = 0.089).
* **Recommended Playbook:** Restore the ₹25 night fee, trim hours to **00:00–02:00 IST**, and pause or run a 2-hub consolidation pilot in Gurugram and Hyderabad.

---

## Repository Structure

```text
zippto-night-owl/
├── sql/
│   ├── 01_data_audit.sql           # M1: Before/after data quality & planted-bug queries
│   ├── 02_clean_pipeline.sql       # Deterministic DuckDB cleaning & store-night spine
│   ├── 03_unit_economics.sql       # M2: Waterfall, city break-even, hourly & arm splits
│   └── 04_12_questions.sql         # M3: Exact reproducible SQL for Q1–Q12
├── src/
│   ├── inspect_raw.py              # Raw schema & file profiler
│   ├── audit_deep.py               # Deep anomaly discovery (UTC, duplicates, -R refunds)
│   ├── audit_edge_cases.py         # Edge-case verification (6-hr refund lag, 56 nights)
│   ├── build_warehouse.py          # Builds DuckDB + compact Parquet warehouse
│   ├── verify_sql_answers.py       # Auto-runs Q1–Q12 and generates report table
│   └── run_experiment_and_bonus.py # M4 stats (SRM, ITT, bootstrap, CUPED, SUTVA) + Bonus
├── app/
│   ├── streamlit_app.py            # M5 + Bonus: 5-tab executive dashboard & CFO Simulator
│   └── chat_engine.py              # Bonus: Glass-Box Ask-the-Data DuckDB SQL assistant
├── data/clean/                     # Compact cleaned Parquet tables (7.9 MB total)
├── report/
│   ├── Zippto_Night_Owl_Report.md  # Full report + 1-page CFO Memo (M1–M7 + Bonus)
│   └── 12_answers_table.md         # Auto-verified answers + SQL queries for Q1–Q12
├── DECISION_LOG.md                 # Walkthrough defense & interview prep notes
└── requirements.txt

pip install -r requirements.txt
# Place unzipped raw files in data/raw/, then rebuild warehouse & verify all 12 SQL answers:
python src/build_warehouse.py
python src/verify_sql_answers.py
python src/run_experiment_and_bonus.py
# Launch dashboard locally (uses pre-cleaned Parquet files in data/clean/):
streamlit run app/streamlit_app.py