"""Independent pandas re-calculation of the dbt outputs.

Reads the source file directly (not the DuckDB raw table), re-applies the cleaning rules
in plain pandas, and compares counts, revenue and the cohort retention matrix against
the dbt models in data/warehouse.duckdb. Exits non-zero on any mismatch.

Usage: python validation/independent_checks.py
"""
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from load_raw import read_source  # noqa: E402  (same file reader, separate cleaning logic)
from currency import USD_PER_GBP  # noqa: E402

NON_PRODUCT = set(pd.read_csv(ROOT / "dbt/seeds/non_product_stock_codes.csv")["stock_code"].str.upper())
COLS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "CustomerID", "Country"]

src = next(p for p in [ROOT / "data/raw/online_retail_II.xlsx", ROOT / "data/raw/onlineretail2.rda"] if p.exists())
df = read_source(src)
# All money in US dollars, as in dbt: convert the GBP source price once, keep the GBP price for the tier check.
df["price_gbp"] = df.Price
df["Price"] = df.Price * USD_PER_GBP
con = duckdb.connect(str(ROOT / "data/warehouse.duckdb"), read_only=True)
failures = []


def scalar(sql):
    return con.execute(sql).fetchall()[0][0]


def check(name, mine, theirs, tol=1e-6):
    ok = np.isclose(mine, theirs, rtol=0, atol=tol) if isinstance(mine, float) else mine == theirs
    print(f"{'PASS' if ok else 'FAIL'}  {name}: pandas={mine:,} dbt={theirs:,}")
    if not ok:
        failures.append(name)


import re  # noqa: E402
dbt_rate = float(re.search(r"usd_per_gbp:\s*([0-9.]+)", (ROOT / "dbt/dbt_project.yml").read_text()).group(1))
check("USD per GBP: scripts/currency.py = dbt var usd_per_gbp", USD_PER_GBP, dbt_rate)

# --- waterfall, applied in the same order as dbt but written independently ---
overlap = (df.source_sheet == 1) & (df.InvoiceDate >= "2010-12-01")
canc = df.Invoice.str.upper().str.startswith("C")
negq = df.Quantity <= 0
nocust = df.CustomerID.isna()
nonprod = df.StockCode.str.strip().str.upper().isin(NON_PRODUCT)
noprice = df.Price <= 0
dup = df[~overlap].duplicated(subset=COLS, keep="first").reindex(df.index, fill_value=False)

remaining = pd.Series(True, index=df.index)
mine = {}
for rule, mask in [("sheet_overlap", overlap), ("cancellation", canc), ("negative_quantity", negq),
                   ("missing_customer_id", nocust), ("postage_and_fees", nonprod),
                   ("nonpositive_price", noprice), ("exact_duplicate", dup)]:
    hit = remaining & mask
    mine[rule] = int(hit.sum())
    remaining &= ~mask

wf = con.sql("select rule, rows_removed from exclusion_waterfall").fetchdf().set_index("rule")["rows_removed"]
for rule, n in mine.items():
    check(f"rows removed by {rule}", n, int(wf[rule]))

clean = df[remaining].copy()
clean["rev"] = clean.Quantity * clean.Price
check("clean lines", len(clean), scalar("select count(*) from stg_transactions"))
check("clean revenue", round(float(clean.rev.sum()), 2), round(scalar("select sum(line_revenue) from stg_transactions"), 2), tol=0.01)

# --- returns netting: cancellation lines matched to an earlier purchase of the same item by the same customer ---
dup_all = df[~overlap].duplicated(subset=COLS, keep="first").reindex(df.index, fill_value=False)
c = df[canc & ~overlap & df.CustomerID.notna() & ~nonprod & (df.Quantity < 0) & (df.Price > 0) & ~dup_all].copy()
c["StockCode"] = c.StockCode.str.strip().str.upper()
first_buy = clean.assign(StockCode=clean.StockCode.str.strip().str.upper()).groupby(["CustomerID", "StockCode"]).InvoiceDate.min().rename("first_buy")
c = c.join(first_buy, on=["CustomerID", "StockCode"])
netted = c[c.first_buy <= c.InvoiceDate]
check("netted return lines", len(netted), scalar("select count(*) from fct_return_lines where return_status = 'netted'"))
check("unmatched return lines", len(c) - len(netted), scalar("select count(*) from fct_return_lines where return_status = 'unmatched'"))
ret_val = float(-(netted.Quantity * netted.Price).sum())
check("netted return value", round(ret_val, 2), round(scalar("select sum(returns_value) from dim_customers"), 2), tol=0.01)
check("net revenue", round(float(clean.rev.sum()) - ret_val, 2), round(scalar("select sum(net_revenue) from dim_customers"), 2), tol=0.01)

# --- orders and customers ---
orders = clean.groupby("Invoice").agg(cust=("CustomerID", "first"), ts=("InvoiceDate", "min"), rev=("rev", "sum")).reset_index()
check("orders", len(orders), scalar("select count(*) from fct_orders"))
check("customers", orders.cust.nunique(), scalar("select count(*) from dim_customers"))
check("repeat buyers", int((orders.groupby("cust").size() > 1).sum()),
      scalar("select count(*) from dim_customers where is_repeat_buyer"))
cal = orders[orders.ts < "2011-07-01"]
check("customers active in calibration (to 2011-06-30)", cal.cust.nunique(),
      scalar("select count(*) from dim_customers where n_orders_calibration > 0"))

# --- acquisition tier (first-order value bands; thresholds mirror dbt vars tier_* / wholesale_first_order_min) ---
first_order = orders.sort_values(["ts", "Invoice"]).groupby("cust").rev.first()
bands_usd = [-np.inf, 300 * USD_PER_GBP, 1000 * USD_PER_GBP, 2000 * USD_PER_GBP, np.inf]
tier_cust = pd.cut(first_order, bands_usd, right=False, labels=["small", "mid", "large", "wholesale"])
tier_pd = tier_cust.value_counts()
# the cutoffs were chosen in GBP (300 / 1,000 / 2,000): same customers in each tier either way
clean["rev_gbp"] = clean.Quantity * clean.price_gbp
o_gbp = clean.groupby("Invoice").agg(cust=("CustomerID", "first"), ts=("InvoiceDate", "min"), rev=("rev_gbp", "sum")).reset_index()
first_gbp = o_gbp.sort_values(["ts", "Invoice"]).groupby("cust").rev.first()
tier_gbp = pd.cut(first_gbp, [-np.inf, 300, 1000, 2000, np.inf], right=False, labels=["small", "mid", "large", "wholesale"])
check("customers whose tier differs between GBP and USD cutoffs", int((tier_gbp.astype(str) != tier_cust.loc[tier_gbp.index].astype(str)).sum()), 0)
tier_db = con.sql("select acquisition_tier, count(*) n from dim_customers group by 1").fetchdf().set_index("acquisition_tier")["n"]
for t in ["small", "mid", "large", "wholesale"]:
    check(f"customers in acquisition tier {t}", int(tier_pd[t]), int(tier_db.get(t, 0)))

# --- cohort retention matrix ---
orders["month"] = orders.ts.dt.to_period("M")
first = orders.groupby("cust").month.min().rename("cohort")
o = orders.join(first, on="cust")
o["k"] = (o.month - o.cohort).apply(lambda x: x.n)
size = first.value_counts()
active = o.groupby(["cohort", "k"]).cust.nunique()
ret_pd = (active / size.reindex(active.index.get_level_values(0)).values).rename("pd")
ret_pd.index = ret_pd.index.set_levels(ret_pd.index.levels[0].to_timestamp(), level=0)

ret_db = con.sql("select cohort_month, months_since_first, retention_rate from cohort_retention where active_customers > 0").fetchdf()
ret_db["cohort_month"] = pd.to_datetime(ret_db.cohort_month)
ret_db = ret_db.set_index(["cohort_month", "months_since_first"])["retention_rate"]
joined = pd.concat([ret_pd, ret_db.rename("db")], axis=1)
check("cohort x month cells with activity", int(joined.pd.notna().sum()), int(joined.db.notna().sum()))
check("max abs retention difference", float(np.nanmax(np.abs(joined.pd - joined.db))), 0.0, tol=1e-12)

print()
if failures:
    print(f"{len(failures)} check(s) failed: {failures}")
    sys.exit(1)
print("All independent checks passed.")
