"""
anomaly_detection.py
Reads mart tables from DuckDB and flags statistical anomalies in payment performance.

Detection logic:
  - PSP × country × payment_method combinations where approval_rate drops
    > 10pp vs the previous 7-day window  OR  > 2 std deviations from 30-day mean
  - Hour-of-day buckets where failure_rate is > 2 std deviations above hourly mean
  - Payment method trends where approval_rate shows a declining linear slope

Outputs:
  - data/anomalies.csv    (structured table for hypothesis_engine and dashboard)
  - Console summary table
"""

from __future__ import annotations

from pathlib import Path
import duckdb
import pandas as pd
import numpy as np

ROOT    = Path(__file__).parent
DB_PATH = ROOT / "data" / "solara.duckdb"
OUT_CSV = ROOT / "data" / "anomalies.csv"


def connect() -> duckdb.DuckDBPyConnection:
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"DuckDB not found at {DB_PATH}. "
            "Run generate_data.py → load_raw.py → dbt run first."
        )
    return duckdb.connect(str(DB_PATH), read_only=True)


# ── Anomaly 1: PSP × Country approval rate drop ──────────────────────────────

def detect_psp_approval_drops(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """
    Detects PSP × country × method combos where weekly approval_rate
    dropped significantly compared to prior period or historical baseline.
    """
    df = con.execute("""
        SELECT tx_week, psp, country, payment_method,
               approval_rate, total_attempts
        FROM main.mart_psp_performance
        ORDER BY psp, country, payment_method, tx_week
    """).df()

    anomalies = []

    MIN_ATTEMPTS = 30  # ignore weeks with too few samples

    for (psp, country, method), grp in df.groupby(["psp", "country", "payment_method"]):
        grp = grp[grp["total_attempts"] >= MIN_ATTEMPTS].sort_values("tx_week").reset_index(drop=True)
        if len(grp) < 3:
            continue

        rates = grp["approval_rate"].values

        # Rolling baseline: mean and std of all weeks
        mean_rate = rates.mean()
        std_rate  = rates.std(ddof=1) if len(rates) > 1 else 1.0

        for i in range(1, len(grp)):
            current  = rates[i]
            previous = rates[i - 1]
            delta    = current - previous            # negative = drop
            z_score  = (current - mean_rate) / (std_rate + 1e-9)

            if delta < -10.0 or z_score < -2.0:
                anomalies.append({
                    "anomaly_type":   "psp_approval_drop",
                    "psp":            psp,
                    "country":        country,
                    "payment_method": method,
                    "period":         str(grp.loc[i, "tx_week"])[:10],
                    "metric":         "approval_rate",
                    "current_value":  round(current, 2),
                    "baseline_value": round(mean_rate, 2),
                    "delta_pp":       round(delta, 2),
                    "z_score":        round(z_score, 2),
                    "severity":       "HIGH" if (delta < -15 or z_score < -3) else "MEDIUM",
                    "total_attempts": int(grp.loc[i, "total_attempts"]),
                    "description": (
                        f"{psp} approval rate in {country} ({method}) "
                        f"dropped {abs(delta):.1f}pp to {current:.1f}% "
                        f"(baseline {mean_rate:.1f}%)"
                    ),
                })

    return pd.DataFrame(anomalies)


# ── Anomaly 2: Time-of-day failure spikes ────────────────────────────────────

def detect_time_of_day_spikes(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """
    Detects hours where the aggregate failure_rate is > 2 std above the daily mean.
    """
    df = con.execute("""
        SELECT hour_of_day, SUM(fail_count) AS fail_count,
               SUM(total_attempts) AS total_attempts
        FROM main.mart_time_series
        GROUP BY hour_of_day
        ORDER BY hour_of_day
    """).df()

    df["failure_rate"] = 100.0 * df["fail_count"] / df["total_attempts"]

    mean_fr = df["failure_rate"].mean()
    std_fr  = df["failure_rate"].std(ddof=1)

    anomalies = []
    for _, row in df.iterrows():
        z = (row["failure_rate"] - mean_fr) / (std_fr + 1e-9)
        if z > 2.0:
            anomalies.append({
                "anomaly_type":   "time_of_day_failure_spike",
                "psp":            "ALL",
                "country":        "ALL",
                "payment_method": "ALL",
                "period":         f"hour_{int(row['hour_of_day']):02d}",
                "metric":         "failure_rate",
                "current_value":  round(row["failure_rate"], 2),
                "baseline_value": round(mean_fr, 2),
                "delta_pp":       round(row["failure_rate"] - mean_fr, 2),
                "z_score":        round(z, 2),
                "severity":       "HIGH" if z > 3 else "MEDIUM",
                "total_attempts": int(row["total_attempts"]),
                "description": (
                    f"Failure rate spikes to {row['failure_rate']:.1f}% "
                    f"at hour {int(row['hour_of_day']):02d}:00 "
                    f"(daily avg {mean_fr:.1f}%, z={z:.1f})"
                ),
            })

    return pd.DataFrame(anomalies)


# ── Anomaly 3: Declining payment method trend ────────────────────────────────

def detect_declining_trends(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """
    Detects payment_method × PSP combos with a significant negative linear slope
    in weekly approval_rate (> 3pp/week over the observation period).
    """
    df = con.execute("""
        SELECT tx_week, payment_method, psp, country,
               approval_rate, total_attempts
        FROM main.mart_payment_method_metrics
        ORDER BY payment_method, psp, country, tx_week
    """).df()

    anomalies = []

    MIN_ATTEMPTS = 30

    for (method, psp, country), grp in df.groupby(["payment_method", "psp", "country"]):
        grp = grp[grp["total_attempts"] >= MIN_ATTEMPTS].sort_values("tx_week").reset_index(drop=True)
        if len(grp) < 4:
            continue

        x     = np.arange(len(grp), dtype=float)
        rates = grp["approval_rate"].values

        # Linear regression slope (pp per week)
        slope = float(np.polyfit(x, rates, 1)[0])

        if slope < -2.0:  # dropping more than 2pp per week (catches ~20pp over 60d)
            first_rate = rates[0]
            last_rate  = rates[-1]
            anomalies.append({
                "anomaly_type":   "declining_trend",
                "psp":            psp,
                "country":        country,
                "payment_method": method,
                "period":         f"{str(grp['tx_week'].iloc[0])[:10]} → {str(grp['tx_week'].iloc[-1])[:10]}",
                "metric":         "approval_rate_trend",
                "current_value":  round(last_rate, 2),
                "baseline_value": round(first_rate, 2),
                "delta_pp":       round(last_rate - first_rate, 2),
                "z_score":        round(slope, 2),
                "severity":       "HIGH" if slope < -5.0 else "MEDIUM",
                "total_attempts": int(grp["total_attempts"].sum()),
                "description": (
                    f"{method} via {psp} in {country}: approval rate declining "
                    f"from {first_rate:.1f}% to {last_rate:.1f}% "
                    f"({slope:.1f}pp/week slope)"
                ),
            })

    return pd.DataFrame(anomalies)


# ── Main ──────────────────────────────────────────────────────────────────────

def run() -> pd.DataFrame:
    con = connect()

    print("Running anomaly detection...\n")
    frames = []

    psp_anomalies   = detect_psp_approval_drops(con)
    time_anomalies  = detect_time_of_day_spikes(con)
    trend_anomalies = detect_declining_trends(con)

    for name, frame in [
        ("PSP Approval Drops", psp_anomalies),
        ("Time-of-Day Spikes", time_anomalies),
        ("Declining Trends",   trend_anomalies),
    ]:
        print(f"── {name}: {len(frame)} anomaly(ies) found")
        if not frame.empty:
            frames.append(frame)

    con.close()

    if not frames:
        print("\nNo anomalies detected.")
        return pd.DataFrame()

    all_anomalies = pd.concat(frames, ignore_index=True)
    all_anomalies.sort_values(["severity", "anomaly_type"], ascending=[True, True], inplace=True)

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    all_anomalies.to_csv(OUT_CSV, index=False)
    print(f"\nSaved {len(all_anomalies)} anomalies → {OUT_CSV}\n")

    print("=" * 80)
    print("FLAGGED ANOMALIES")
    print("=" * 80)
    for _, row in all_anomalies.iterrows():
        print(f"[{row['severity']}] {row['description']}")
    print("=" * 80)

    return all_anomalies


if __name__ == "__main__":
    run()
