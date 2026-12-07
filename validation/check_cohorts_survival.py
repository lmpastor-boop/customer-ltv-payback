"""Independent pandas re-check of notebook 01 (cohort retention and time to second purchase).

Starts from the raw source file, not from dbt: re-applies the cleaning rules in plain pandas, rebuilds
orders, then recomputes
  1. every cell of the cohort retention grid (including zero cells) vs outputs/cohort_retention.csv
  2. cumulative gross and net revenue per customer for every cell vs outputs/cohort_retention.csv
     (net = minus cancellation lines matched to an earlier purchase of the same item by the same customer)
  3. the Kaplan-Meier curve of time to second purchase, with a hand-written product-limit estimator
     (no lifelines), vs outputs/km_time_to_second_purchase.csv from the notebook
Exits non-zero on any mismatch.

Usage: python validation/check_cohorts_survival.py   (after running notebooks/01_cohorts_survival.ipynb)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from load_raw import read_source  # noqa: E402  (file reader only; cleaning below is separate)
from currency import USD_PER_GBP  # noqa: E402

OUT = ROOT / "outputs"
COLS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "CustomerID", "Country"]
NON_PRODUCT = set(pd.read_csv(ROOT / "dbt/seeds/non_product_stock_codes.csv")["stock_code"].str.upper())
failures = []


def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        failures.append(name)


# ---- clean lines -> orders, straight from the source file ----
src = next(p for p in [ROOT / "data/raw/online_retail_II.xlsx", ROOT / "data/raw/onlineretail2.rda"] if p.exists())
raw = read_source(src)
raw["Price"] = raw.Price * USD_PER_GBP      # all money in US dollars, as in dbt
raw = raw[~((raw.source_sheet == 1) & (raw.InvoiceDate >= "2010-12-01"))]       # sheet overlap
is_canc = raw.Invoice.astype(str).str.upper().str.startswith("C")
canc = raw[is_canc & raw.CustomerID.notna() & (raw.Quantity < 0) & (raw.Price > 0)
           & ~raw.StockCode.astype(str).str.strip().str.upper().isin(NON_PRODUCT)].drop_duplicates(subset=COLS)
df = raw[~is_canc]                                                             # cancellations
df = df[(df.Quantity > 0) & df.CustomerID.notna() & (df.Price > 0)]            # neg qty, no customer, price
df = df[~df.StockCode.astype(str).str.strip().str.upper().isin(NON_PRODUCT)]   # postage and fees
df = df.drop_duplicates(subset=COLS)                                           # exact duplicate lines
df["rev"] = df.Quantity * df.Price
orders = (df.groupby("Invoice")
            .agg(cust=("CustomerID", "first"), ts=("InvoiceDate", "min"), rev=("rev", "sum"))
            .reset_index())
orders["cust"] = orders.cust.astype(float).astype(int)
orders["date"] = orders.ts.dt.normalize()
orders["month"] = orders.ts.dt.to_period("M")
print(f"rebuilt {len(orders):,} orders for {orders.cust.nunique():,} customers from {src.name}\n")

# ---- 1 and 2. cohort grid, every cell including zeros ----
cohort = orders.groupby("cust").month.min().rename("cohort")
o = orders.join(cohort, on="cust")
o["k"] = (o.month - o.cohort).map(lambda x: x.n)
last = orders.month.max()
size = cohort.value_counts()
grid = pd.DataFrame([(c, k) for c in size.index for k in range((last - c).n + 1)], columns=["cohort", "k"])
act = o.groupby(["cohort", "k"]).agg(active=("cust", "nunique"), rev=("rev", "sum")).reset_index()
# returns: match each cancellation line to an earlier (or same-time) purchase of the item by the customer
df["sku"] = df.StockCode.astype(str).str.strip().str.upper()
canc = canc.assign(sku=canc.StockCode.astype(str).str.strip().str.upper())
first_buy = df.groupby(["CustomerID", "sku"]).InvoiceDate.min().rename("first_buy")
canc = canc.join(first_buy, on=["CustomerID", "sku"])
netted = canc[canc.first_buy <= canc.InvoiceDate].copy()
netted["cust"] = netted.CustomerID.astype(float).astype(int)
netted["rtn"] = -(netted.Quantity * netted.Price)
netted = netted.join(cohort, on="cust")
netted["k"] = (netted.InvoiceDate.dt.to_period("M") - netted.cohort).map(lambda x: x.n)
rets = netted.groupby(["cohort", "k"]).rtn.sum().reset_index()
print(f"netted {len(netted):,} return lines worth ${netted.rtn.sum():,.0f}\n")
grid = grid.merge(act, how="left").merge(rets, how="left").fillna({"active": 0, "rev": 0, "rtn": 0})
grid["size"] = grid.cohort.map(size)
grid["ret"] = grid.active / grid["size"]
grid = grid.sort_values(["cohort", "k"])
grid["cum_rev_pc"] = grid.groupby("cohort").rev.cumsum() / grid["size"]
grid["net"] = grid.rev - grid.rtn
grid["cum_net_pc"] = grid.groupby("cohort").net.cumsum() / grid["size"]
grid["cohort_month"] = grid.cohort.dt.to_timestamp()

db = pd.read_csv(OUT / "cohort_retention.csv", parse_dates=["cohort_month"])
m = grid.merge(db, left_on=["cohort_month", "k"], right_on=["cohort_month", "months_since_first"], how="outer", indicator=True)
check("cohort grid cells", (m._merge == "both").all() and len(m) == len(db), f"pandas={len(grid)} dbt={len(db)}")
d_ret = np.abs(m.ret - m.retention_rate).max()
check("retention rate, max abs diff (all cells)", d_ret < 1e-12, f"{d_ret:.2e}")
d_cum = np.abs(m.cum_rev_pc - m.cumulative_revenue_per_customer).max()
check("cumulative gross revenue per customer, max abs diff ($)", d_cum < 1e-6, f"{d_cum:.2e}")
d_ret_v = np.abs(m.rtn - m.returns).max()
check("netted returns per cell, max abs diff ($)", d_ret_v < 1e-6, f"{d_ret_v:.2e}")
d_net = np.abs(m.cum_net_pc - m.cumulative_net_revenue_per_customer).max()
check("cumulative net revenue per customer, max abs diff ($)", d_net < 1e-6, f"{d_net:.2e}")

# ---- 3. Kaplan-Meier, hand-written product-limit estimator ----
end = orders.date.max()
first = orders.groupby("cust").date.min()
later = orders[orders.date > orders.cust.map(first)]          # later calendar day only (GUESS 1)
second = later.groupby("cust").date.min()
t = pd.DataFrame({"first": first, "second": second.reindex(first.index)})
t = t[t["first"] >= "2010-01-01"]                               # drop Dec 2009 cohort (GUESS 2)
t["event"] = t.second.notna()
t["days"] = (t.second.fillna(end) - t["first"]).dt.days         # censor at last day (GUESS 3)

surv, s, rows = len(t), 1.0, []
for day, g in t.groupby("days"):
    d = int(g.event.sum())
    if d:
        s *= 1 - d / surv
    rows.append((day, s))
    surv -= len(g)
mine = pd.Series(dict(rows))

nb = pd.read_csv(OUT / "km_time_to_second_purchase.csv").set_index("days")["survival"]
nb = nb[nb.index > 0] if 0 not in mine.index else nb
both = pd.concat([mine.rename("pandas"), nb.rename("lifelines")], axis=1).ffill().dropna()
d_km = np.abs(both.pandas - both.lifelines).max()
check("KM survival curve, max abs diff over all event times (CSV stores 5 dp)", d_km <= 5e-6 + 1e-12, f"{d_km:.2e} over {len(both)} time points")
check("KM customers", len(t) == 4901, f"{len(t):,}")
for h in [30, 90, 180, 365]:
    mine_h = 1 - mine[mine.index <= h].iloc[-1]
    nb_h = 1 - nb[nb.index <= h].iloc[-1]
    check(f"repeat rate by day {h}", abs(mine_h - nb_h) < 1e-5, f"pandas={mine_h:.2%} lifelines={nb_h:.2%}")
med_mine = mine[mine <= 0.5].index.min()
med_nb = pd.read_csv(OUT / "km_sensitivity.csv").median_days.iloc[0]
check("median days to second purchase", med_mine == med_nb, f"pandas={med_mine} lifelines={med_nb:.0f}")

print()
if failures:
    print(f"{len(failures)} check(s) failed: {failures}")
    sys.exit(1)
print("All cohort and survival checks passed.")
