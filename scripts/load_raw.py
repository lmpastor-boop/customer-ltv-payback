"""Load UCI Online Retail II into DuckDB as raw.online_retail.

Accepts either source:
  * the UCI Excel file (online_retail_II.xlsx, two sheets: "Year 2009-2010", "Year 2010-2011")
  * the CRAN/GitHub mirror onlineretail2.rda (same 1,067,371 rows, both sheets stacked in order)

Adds source_row_id (file order) and source_sheet (1 or 2). The two Excel sheets overlap
on 2010-12-01..2010-12-09; source_sheet lets the staging model drop the duplicated copy.

Usage: python scripts/load_raw.py [--source data/raw/online_retail_II.xlsx] [--db data/warehouse.duckdb]
"""
import argparse
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SHEET1_ROWS = 525_461  # rows in "Year 2009-2010"
TOTAL_ROWS = 1_067_371
COLS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "CustomerID", "Country"]


def read_source(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in {".xlsx", ".xls"}:
        sheets = pd.read_excel(path, sheet_name=None, dtype={"Invoice": str, "StockCode": str})
        frames = []
        for i, (name, df) in enumerate(sheets.items(), start=1):
            df = df.rename(columns={"Customer ID": "CustomerID"})[COLS]
            df["source_sheet"] = i
            frames.append(df)
        df = pd.concat(frames, ignore_index=True)
    elif path.suffix.lower() == ".rda":
        import pyreadr

        df = next(iter(pyreadr.read_r(str(path)).values()))[COLS].copy()
        df["source_sheet"] = 1
        df.loc[SHEET1_ROWS:, "source_sheet"] = 2
    else:
        raise ValueError(f"Unsupported source: {path}")
    if len(df) != TOTAL_ROWS:
        raise ValueError(f"Expected {TOTAL_ROWS:,} rows, got {len(df):,}")
    df["source_row_id"] = range(1, len(df) + 1)
    df["Invoice"] = df["Invoice"].astype(str)
    df["StockCode"] = df["StockCode"].astype(str)
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    default_src = next((p for p in [ROOT / "data/raw/online_retail_II.xlsx", ROOT / "data/raw/onlineretail2.rda"] if p.exists()), None)
    ap.add_argument("--source", type=Path, default=default_src)
    ap.add_argument("--db", type=Path, default=ROOT / "data/warehouse.duckdb")
    args = ap.parse_args()
    if args.source is None:
        raise SystemExit("No source file found in data/raw/. Download Online Retail II first.")
    df = read_source(args.source)
    con = duckdb.connect(str(args.db))
    con.execute("create schema if not exists raw")
    con.register("df", df)
    con.execute("create or replace table raw.online_retail as select * from df order by source_row_id")
    n = con.execute("select count(*) from raw.online_retail").fetchone()[0]
    print(f"Loaded {n:,} rows from {args.source.name} into {args.db}:raw.online_retail")


if __name__ == "__main__":
    main()
