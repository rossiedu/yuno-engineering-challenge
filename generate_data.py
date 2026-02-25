"""
generate_data.py
Generates realistic synthetic transaction data for Solara Market.

Built-in patterns (to be discovered by the pipeline):
  1. PSP-Beta in Colombia: ~25pp worse approval rate vs other PSPs
  2. PIX via PSP-Alpha: approval rate declines from 82% to 62% over 60 days
  3. All PSPs: failure rate spikes +15pp during 8-10pm local time
"""

import csv
import random
import uuid
from datetime import datetime, timedelta
from pathlib import Path

random.seed(42)

# ── Configuration ────────────────────────────────────────────────────────────

START_DATE = datetime(2024, 11, 1)
END_DATE   = datetime(2024, 12, 31, 23, 59, 59)
N_TRANSACTIONS = 12_000

PSPS = ["PSP-Alpha", "PSP-Beta", "PSP-Gamma", "PSP-Delta"]

COUNTRY_CONFIG = {
    "Brazil": {
        "currency": "BRL",
        "methods": ["Credit Card", "Debit Card", "PIX"],
        "method_weights": [0.40, 0.25, 0.35],
        "amount_range": (50, 1500),
        "psp_weights": [0.35, 0.25, 0.25, 0.15],
    },
    "Colombia": {
        "currency": "COP",
        "methods": ["Credit Card", "Debit Card", "PSE"],
        "method_weights": [0.45, 0.25, 0.30],
        "amount_range": (30_000, 500_000),
        "psp_weights": [0.30, 0.30, 0.25, 0.15],
    },
    "Mexico": {
        "currency": "MXN",
        "methods": ["Credit Card", "Debit Card", "OXXO"],
        "method_weights": [0.45, 0.30, 0.25],
        "amount_range": (200, 8_000),
        "psp_weights": [0.30, 0.25, 0.30, 0.15],
    },
}

COUNTRY_WEIGHTS = [0.40, 0.35, 0.25]  # Brazil, Colombia, Mexico

ERROR_CODES = {
    "Declined": ["INSUFFICIENT_FUNDS", "CARD_BLOCKED", "FRAUD_SUSPICION",
                 "INVALID_CARD", "LIMIT_EXCEEDED", "DO_NOT_HONOR"],
    "Failed":   ["TIMEOUT", "PROCESSOR_UNAVAILABLE", "NETWORK_ERROR",
                 "INTERNAL_ERROR", "CONFIGURATION_ERROR"],
}

# ── Approval-rate helpers ────────────────────────────────────────────────────

def base_approval_rate(psp: str, country: str, method: str) -> float:
    """Baseline approval rate with planted anomalies baked in."""
    rate = 0.80  # healthy baseline

    # Pattern 1: PSP-Beta in Colombia is underperforming
    if psp == "PSP-Beta" and country == "Colombia":
        rate = 0.55

    # PSP-Delta is slightly worse everywhere (realistic noise)
    if psp == "PSP-Delta":
        rate -= 0.05

    # OXXO (cash) has inherently lower real-time capture rate
    if method == "OXXO":
        rate -= 0.08

    return max(0.30, min(0.95, rate))


def pix_alpha_approval_rate(tx_date: datetime) -> float:
    """Pattern 2: PIX via PSP-Alpha declines linearly over 60 days."""
    days_elapsed = (tx_date - START_DATE).days
    total_days   = (END_DATE - START_DATE).days
    # 82% at day 0 → 62% at day 60
    return 0.82 - 0.20 * (days_elapsed / total_days)


def hour_failure_bump(hour: int) -> float:
    """Pattern 3: Failure rate spikes +15pp between 20-22 (8-10pm)."""
    if 20 <= hour < 22:
        return 0.15
    return 0.0


# ── Status assignment ────────────────────────────────────────────────────────

def assign_status(psp: str, country: str, method: str,
                  tx_dt: datetime) -> tuple[str, str | None]:
    """
    Returns (status, error_code).
    Status flow simplified: every attempt is either Captured, Declined, or Failed.
    A small fraction stay as Authorized (not yet settled).
    """
    hour = tx_dt.hour

    # Determine approval rate for this combination
    if method == "PIX" and psp == "PSP-Alpha":
        approval = pix_alpha_approval_rate(tx_dt)
    else:
        approval = base_approval_rate(psp, country, method)

    # Failure probability (technical errors)
    base_failure = 0.05
    failure_prob = base_failure + hour_failure_bump(hour)

    r = random.random()

    if r < failure_prob:
        error = random.choice(ERROR_CODES["Failed"])
        return "Failed", error

    if r < failure_prob + (1 - approval):
        error = random.choice(ERROR_CODES["Declined"])
        return "Declined", error

    # Successful path: ~5% stay Authorized (not yet captured)
    if random.random() < 0.05:
        return "Authorized", None

    return "Captured", None


# ── Timestamp generator ──────────────────────────────────────────────────────

def random_timestamp() -> datetime:
    """
    Generate a timestamp with realistic intra-day distribution.
    Business hours (9am–11pm) are 5x more likely than off-hours.
    """
    total_seconds = int((END_DATE - START_DATE).total_seconds())
    while True:
        delta = timedelta(seconds=random.randint(0, total_seconds))
        dt = START_DATE + delta
        # weight by hour
        hour = dt.hour
        if 9 <= hour < 23:
            return dt
        # off-hours: accept with 20% probability
        if random.random() < 0.20:
            return dt


# ── Main generation ──────────────────────────────────────────────────────────

def generate(n: int, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    countries = list(COUNTRY_CONFIG.keys())
    rows: list[dict] = []

    for _ in range(n):
        country  = random.choices(countries, weights=COUNTRY_WEIGHTS, k=1)[0]
        cfg      = COUNTRY_CONFIG[country]
        psp      = random.choices(PSPS, weights=cfg["psp_weights"], k=1)[0]
        method   = random.choices(cfg["methods"], weights=cfg["method_weights"], k=1)[0]
        tx_dt    = random_timestamp()
        amount   = round(random.uniform(*cfg["amount_range"]), 2)
        status, error_code = assign_status(psp, country, method, tx_dt)

        rows.append({
            "transaction_id": str(uuid.uuid4()),
            "created_at":     tx_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "country":        country,
            "psp":            psp,
            "payment_method": method,
            "status":         status,
            "amount":         amount,
            "currency":       cfg["currency"],
            "customer_id":    f"CUST-{random.randint(1, 5000):05d}",
            "error_code":     error_code or "",
        })

    # Sort by timestamp for natural ordering
    rows.sort(key=lambda r: r["created_at"])

    fieldnames = ["transaction_id", "created_at", "country", "psp",
                  "payment_method", "status", "amount", "currency",
                  "customer_id", "error_code"]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Generated {len(rows):,} transactions → {output_path}")

    # Quick summary
    from collections import Counter
    status_counts = Counter(r["status"] for r in rows)
    print("\nStatus distribution:")
    for s, c in sorted(status_counts.items()):
        print(f"  {s:<12} {c:>6,}  ({100*c/len(rows):.1f}%)")


if __name__ == "__main__":
    out = Path(__file__).parent / "data" / "raw" / "transactions.csv"
    generate(N_TRANSACTIONS, out)
