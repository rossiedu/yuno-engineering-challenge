"""
load_raw.py
Loads the generated CSV into DuckDB's raw schema so dbt can read it.
Run this once after generate_data.py and before `dbt run`.
"""

from pathlib import Path
import duckdb

ROOT = Path(__file__).parent
DB_PATH  = ROOT / "data" / "solara.duckdb"
CSV_PATH = ROOT / "data" / "raw" / "transactions.csv"


def load() -> None:
    if not CSV_PATH.exists():
        raise FileNotFoundError(
            f"CSV not found at {CSV_PATH}. Run `python generate_data.py` first."
        )

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH))
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute(f"""
        CREATE OR REPLACE TABLE raw.transactions AS
        SELECT *
        FROM read_csv_auto('{CSV_PATH}', header=true)
    """)

    count = con.execute("SELECT COUNT(*) FROM raw.transactions").fetchone()[0]
    con.close()
    print(f"Loaded {count:,} rows into raw.transactions → {DB_PATH}")


if __name__ == "__main__":
    load()
