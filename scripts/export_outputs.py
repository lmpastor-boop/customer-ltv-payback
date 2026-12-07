"""Export the dbt marts and audit tables to outputs/ as CSV (for notebooks, Tableau and review)."""
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
con = duckdb.connect(str(ROOT / "data/warehouse.duckdb"), read_only=True)
out = ROOT / "outputs"
out.mkdir(exist_ok=True)
for t in ["exclusion_waterfall", "fct_orders", "fct_return_lines", "dim_customers", "cohort_retention"]:
    con.execute(f"copy (select * from {t}) to '{out / (t + '.csv')}' (header)")
    print(f"wrote outputs/{t}.csv")
