"""
hypothesis_engine.py
Reads flagged anomalies from data/anomalies.csv and generates
data-driven root cause hypotheses in natural language.

Outputs:
  - Console: formatted hypothesis report
  - data/hypotheses.json: machine-readable hypotheses
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT       = Path(__file__).parent
ANOMALY_CSV = ROOT / "data" / "anomalies.csv"
OUT_JSON    = ROOT / "data" / "hypotheses.json"


# ── Hypothesis templates per anomaly type ────────────────────────────────────

def _psp_approval_drop_hypothesis(row: pd.Series) -> dict:
    delta   = abs(row["delta_pp"])
    current = row["current_value"]
    base    = row["baseline_value"]
    psp     = row["psp"]
    country = row["country"]
    method  = row["payment_method"]
    period  = row["period"]
    sev     = row["severity"]

    causes = []
    if delta >= 20:
        causes.append("major processor instability or service outage")
        causes.append("bulk routing rule change directing traffic to a degraded endpoint")
    elif delta >= 10:
        causes.append("intermittent processor connectivity issues")
        causes.append("change in fraud/risk scoring rules by the PSP")
        causes.append("new card-issuer restrictions in the country")
    else:
        causes.append("minor routing degradation or PSP configuration change")
        causes.append("temporary increase in fraud flags for this payment method")

    recommendation = (
        f"Investigate {psp} processor logs for {country} during {period}. "
        f"Consider temporarily routing {method} traffic in {country} to an "
        f"alternative PSP to restore conversion while investigating."
    )

    return {
        "id":             f"H-{psp}-{country}-{method}-approval",
        "severity":       sev,
        "anomaly_type":   row["anomaly_type"],
        "title":          f"{psp} approval rate degradation for {method} in {country}",
        "finding":        (
            f"{psp}'s approval rate for {method} payments in {country} dropped "
            f"{delta:.1f}pp to {current:.1f}% (historical baseline {base:.1f}%) "
            f"during week of {period}."
        ),
        "likely_causes":  causes,
        "recommendation": recommendation,
    }


def _time_of_day_hypothesis(row: pd.Series) -> dict:
    hour    = row["period"].replace("hour_", "")
    current = row["current_value"]
    base    = row["baseline_value"]
    delta   = row["delta_pp"]
    sev     = row["severity"]

    hour_int  = int(hour)
    hour_label = f"{hour_int:02d}:00–{hour_int+1:02d}:00"

    causes = [
        f"PSP infrastructure capacity constraints during peak hours ({hour_label})",
        "Increased transaction volume exceeding processor throughput limits",
        "Scheduled maintenance or batch processing jobs running during this window",
    ]

    return {
        "id":             f"H-time-hour-{hour}",
        "severity":       sev,
        "anomaly_type":   row["anomaly_type"],
        "title":          f"Elevated failure rate at {hour_label}",
        "finding":        (
            f"Transaction failure rate spikes to {current:.1f}% at {hour_label}, "
            f"compared to the daily average of {base:.1f}% "
            f"(+{delta:.1f}pp above baseline)."
        ),
        "likely_causes":  causes,
        "recommendation": (
            f"Review PSP infrastructure scaling policies for the {hour_label} window. "
            f"Consider load balancing across multiple PSPs during peak hours or "
            f"pre-scaling processor capacity before the daily traffic surge."
        ),
    }


def _declining_trend_hypothesis(row: pd.Series) -> dict:
    method  = row["payment_method"]
    psp     = row["psp"]
    country = row["country"]
    current = row["current_value"]
    base    = row["baseline_value"]
    period  = row["period"]
    slope   = row["z_score"]  # stored slope pp/week
    sev     = row["severity"]

    causes = [
        f"Gradual degradation in {psp}'s {method} processing capability for {country}",
        "Progressive accumulation of misconfigured routing rules",
        f"Increasing {method} fraud/chargebacks causing stricter auto-decline rules",
        "Underlying bank or payment network changes affecting approval criteria",
    ]

    return {
        "id":             f"H-{psp}-{country}-{method}-trend",
        "severity":       sev,
        "anomaly_type":   row["anomaly_type"],
        "title":          f"Declining {method} approval trend via {psp} in {country}",
        "finding":        (
            f"{method} payments via {psp} in {country} show a continuous decline "
            f"from {base:.1f}% to {current:.1f}% approval rate over the period "
            f"{period} ({slope:.1f}pp/week slope). "
            f"This pattern suggests a systemic issue rather than a one-time event."
        ),
        "likely_causes":  causes,
        "recommendation": (
            f"Urgently engage {psp}'s technical account team to diagnose the "
            f"{method} routing degradation in {country}. "
            f"Activate failover routing to PSP-Alpha or PSP-Gamma for {method} "
            f"in {country} as an immediate mitigation."
        ),
    }


# ── Dispatcher ───────────────────────────────────────────────────────────────

GENERATORS = {
    "psp_approval_drop":        _psp_approval_drop_hypothesis,
    "time_of_day_failure_spike": _time_of_day_hypothesis,
    "declining_trend":          _declining_trend_hypothesis,
}


def generate_hypotheses(anomalies: pd.DataFrame) -> list[dict]:
    hypotheses = []
    for _, row in anomalies.iterrows():
        gen = GENERATORS.get(row["anomaly_type"])
        if gen:
            hypotheses.append(gen(row))
    return hypotheses


# ── Formatting ────────────────────────────────────────────────────────────────

def print_report(hypotheses: list[dict]) -> None:
    print("\n" + "=" * 80)
    print("ROOT CAUSE HYPOTHESIS REPORT")
    print(f"Total hypotheses generated: {len(hypotheses)}")
    print("=" * 80)

    sev_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    for h in sorted(hypotheses, key=lambda x: sev_order.get(x["severity"], 9)):
        print(f"\n[{h['severity']}] {h['title']}")
        print(f"  Finding: {h['finding']}")
        print("  Likely causes:")
        for c in h["likely_causes"]:
            print(f"    • {c}")
        print(f"  Recommendation: {h['recommendation']}")

    print("\n" + "=" * 80)


# ── Main ──────────────────────────────────────────────────────────────────────

def run() -> list[dict]:
    if not ANOMALY_CSV.exists():
        raise FileNotFoundError(
            f"Anomaly CSV not found at {ANOMALY_CSV}. "
            "Run anomaly_detection.py first."
        )

    anomalies = pd.read_csv(ANOMALY_CSV)
    print(f"Loaded {len(anomalies)} anomalies from {ANOMALY_CSV}")

    hypotheses = generate_hypotheses(anomalies)

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_JSON, "w") as f:
        json.dump(hypotheses, f, indent=2)
    print(f"Saved {len(hypotheses)} hypotheses → {OUT_JSON}")

    print_report(hypotheses)
    return hypotheses


if __name__ == "__main__":
    run()
