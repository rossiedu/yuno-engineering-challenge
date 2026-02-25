# Solara Market – Transaction Drop Detective

A full-stack data analytics pipeline that ingests raw payment transaction data and surfaces actionable insights about where and why checkouts are failing across Solara Market's three-country operation (Brazil, Colombia, Mexico).

The pipeline answers four core business questions:

- Are certain **PSPs** declining more than they used to?
- Are specific **payment methods** failing at higher rates?
- Is there a **geographic pattern** in transaction drops?
- Are there **time-of-day** failure spikes?

---

## Architecture

```
generate_data.py
    └── data/raw/transactions.csv
            └── load_raw.py ──► DuckDB  raw.transactions
                                    └── dbt run ──► staging → intermediate → marts
                                                        └── anomaly_detection.py ──► anomalies.csv
                                                                └── hypothesis_engine.py ──► hypotheses.json
                                                                        └── dashboard.py  ──► http://localhost:8050
```

| Layer | Tool | Output |
|---|---|---|
| Synthetic data | `generate_data.py` | `data/raw/transactions.csv` — 12,000 rows |
| Landing | `load_raw.py` | `raw.transactions` table in DuckDB |
| Staging | dbt `stg_transactions` | Typed, cleaned records |
| Intermediate | dbt `int_transaction_events` | Business logic flags |
| Marts | dbt `mart_*` | Aggregated metrics by dimension |
| Anomaly detection | `anomaly_detection.py` | `data/anomalies.csv` |
| Root cause engine | `hypothesis_engine.py` | `data/hypotheses.json` |
| Dashboard | `dashboard.py` (Dash) | Interactive 6-tab analytics app |

---

## Local Setup

### Prerequisites

- Python 3.10 or later
- pip
- If using dbt-duckdb on a machine with Anaconda/Miniconda: ensure you use the **dbt-core** binary from your venv (not `dbt-fusion`, which does not support DuckDB adapters)

### Step 1 — Clone and enter the project

```bash
git clone <repo-url>
cd solara-market-analytics
```

### Step 2 — Create a virtual environment

```bash
python3 -m venv .venv
```

Activate it:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

### Step 3 — Install dependencies

```bash
pip install -r requirements.txt
```

This installs: `dbt-duckdb`, `duckdb`, `pandas`, `numpy`, `dash`, `plotly`.

### Step 4 — Generate synthetic transaction data

```bash
python generate_data.py
```

Creates `data/raw/transactions.csv` with 12,000 transactions spanning November–December 2024 across three countries, four PSPs, and five payment methods. Three hidden anomalies are baked into the data for the pipeline to discover.

### Step 5 — Load raw data into DuckDB

```bash
python load_raw.py
```

Creates (or overwrites) `data/solara.duckdb` and populates the `raw.transactions` table.

### Step 6 — Run dbt transformations

```bash
cd dbt_project
dbt run
cd ..
```

> **Note for Anaconda/Miniconda users:** if running `dbt` calls the system `dbt-fusion` binary instead of the venv one, call it explicitly:
> ```bash
> cd dbt_project
> ../.venv/bin/dbt run
> cd ..
> ```

This builds four mart tables in DuckDB:

| Model | Grain | Key columns |
|---|---|---|
| `mart_psp_performance` | PSP × week | `total_attempts`, `approved_count`, `decline_count`, `fail_count` |
| `mart_country_metrics` | Country × date | `total_attempts`, `success_count`, `drop_count` |
| `mart_payment_method_metrics` | Method × week × country | `total_attempts`, `approved_count` |
| `mart_time_series` | Hour × day-of-week | `total_attempts`, `fail_count`, `drop_count`, `success_count` |

### Step 7 — Run anomaly detection

```bash
python anomaly_detection.py
```

Uses Z-score analysis to flag statistical outliers. Writes results to `data/anomalies.csv` and prints a summary to the console.

### Step 8 — Generate root cause hypotheses

```bash
python hypothesis_engine.py
```

Reads the anomalies file and produces natural-language hypotheses stored in `data/hypotheses.json`. These appear on the **Anomalies & Insights** tab of the dashboard.

### Step 9 — Launch the dashboard

```bash
python dashboard.py
```

Open [http://localhost:8050](http://localhost:8050) in your browser. The app loads all data from DuckDB at startup and serves a fully interactive multi-tab dashboard.

---

## Running the full pipeline in one shot

```bash
source .venv/bin/activate
python generate_data.py && \
python load_raw.py && \
(cd dbt_project && dbt run) && \
python anomaly_detection.py && \
python hypothesis_engine.py && \
python dashboard.py
```

---

## Dashboard Tabs

| Tab | What you'll find |
|---|---|
| **Overview** | Global KPI cards (attempts, captured, dropped, conversion rate), daily conversion rate trend, conversion rate by country over time, and a **Key Findings** section with auto-computed insight cards |
| **Transaction Lifecycle** | Per-status counts (Captured, Authorized, Declined, Failed), captured vs lost amounts per country/currency, transaction funnel, volume breakdown by country and status |
| **PSP Analysis** | Overall approval rate per PSP, PSP × country heatmap, weekly approval rate trend |
| **Payment Methods** | Approval rate ranking, method × country heatmap, weekly trend for all five payment methods |
| **Time Patterns** | Failure rate by hour of day, failure rate heatmap (hour × day of week) |
| **Anomalies & Insights** | Flagged anomaly table with severity badges, root cause hypothesis cards |

### Key Findings section (Overview tab)

Four insight cards are dynamically computed from the data each time the dashboard starts:

| Card | Answers |
|---|---|
| PSP Health | Which PSP's approval rate dropped the most (early vs late period comparison) |
| Payment Methods | Which method has the lowest overall approval rate |
| Geography | Which country lags the most, and the conversion gap vs the leader |
| Time of Day | Which hour has the peak failure rate |

---

## Key Metrics

| Metric | Formula |
|---|---|
| Conversion rate | `Captured / total_attempted × 100` |
| Approval rate | `(Authorized + Captured) / total_attempted × 100` |
| Decline rate | `Declined / total_attempted × 100` |
| Failure rate | `Failed / total_attempted × 100` |

All metrics are computed across every dimension: PSP, country, payment method, and time window.

---

## Findings from the Synthetic Dataset

Three anomalies are planted in the data and discovered by the pipeline:

### Finding 1 — PSP-Beta Colombia Underperformance
PSP-Beta's approval rate in Colombia is ~25 pp lower than all other PSPs (~55% vs ~80%). Credit Card and PSE payments are most affected. Likely causes: routing misconfiguration, stricter fraud rules applied only to Colombian traffic, or an active processor issue with Colombia's banking network.

### Finding 2 — PIX via PSP-Alpha Declining Trend
PIX payments processed through PSP-Alpha show a continuous decline from ~82% to ~62% approval over 60 days (~3.3 pp/week). The degradation is linear, suggesting a systemic issue rather than a one-time event. PSP-Beta, PSP-Gamma, and PSP-Delta do not show the same PIX decline, confirming the problem is PSP-Alpha-specific.

### Finding 3 — 8–10 pm Failure Spike
Transaction failure rates spike across all PSPs between 20:00–22:00, averaging +15 pp above the daily baseline. The pattern repeats daily, indicating a structural infrastructure capacity issue rather than an isolated incident.

---

## Project Structure

```
solara-market-analytics/
├── README.md
├── requirements.txt
├── generate_data.py          # Synthetic data generation (12,000 rows, 3 planted anomalies)
├── load_raw.py               # CSV → DuckDB raw schema
├── anomaly_detection.py      # Z-score statistical anomaly detection
├── hypothesis_engine.py      # Root cause hypothesis generation
├── dashboard.py              # Dash analytics dashboard (6 tabs)
├── data/
│   ├── raw/
│   │   └── transactions.csv  # Generated by generate_data.py (gitignored)
│   ├── solara.duckdb         # DuckDB database (gitignored)
│   ├── anomalies.csv         # Detected anomalies (gitignored)
│   └── hypotheses.json       # Generated hypotheses (gitignored)
└── dbt_project/
    ├── dbt_project.yml
    ├── profiles.yml
    └── models/
        ├── sources.yml
        ├── staging/
        │   └── stg_transactions.sql
        ├── intermediate/
        │   └── int_transaction_events.sql
        └── marts/
            ├── mart_psp_performance.sql
            ├── mart_country_metrics.sql
            ├── mart_payment_method_metrics.sql
            └── mart_time_series.sql
```

---

## Troubleshooting

**`dbt run` fails with "command not found"**
Make sure the virtual environment is activated (`source .venv/bin/activate`) before running dbt. If `dbt` still resolves to a system binary, use the explicit path: `.venv/bin/dbt run` from inside `dbt_project/`.

**`dbt run` fails with "dbt-fusion does not support DuckDB"**
Your shell is picking up Anaconda's `dbt-fusion` binary. Use `/opt/miniconda3/bin/dbt run` or the venv path above.

**Dashboard shows an empty tab or crashes on load**
The most common cause is missing data files. Confirm that steps 4–8 all ran without errors and that `data/solara.duckdb`, `data/anomalies.csv`, and `data/hypotheses.json` all exist before launching the dashboard.

**Port 8050 already in use**
Kill the existing process before restarting:
```bash
pkill -f "python dashboard.py"
python dashboard.py
```

**`ModuleNotFoundError` when running any script**
The virtual environment is not activated. Run `source .venv/bin/activate` first.
