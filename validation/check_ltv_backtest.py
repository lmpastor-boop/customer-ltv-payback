"""Independent pandas re-check of the LTV backtest (scripts/run_ltv_backtest.py).

Starts from the raw source file, not from dbt or ltv_model.py: re-applies the cleaning rules in plain
pandas, rebuilds orders and netted returns, then recomputes
  1. calibration summaries per customer (frequency, recency, T, mean net repeat value) by hand
  2. actual holdout net revenue and purchase days per customer, and the past-average baseline
  3. headline metrics: totals, total error %, MAE, top-20% capture, decile sums
  4. BG/NBD expected holdout purchases and Gamma-Gamma spend from the closed-form formulas
     (Fader, Hardie & Lee 2005 eq. 10; Fader & Hardie 2013 eq. 5) with scipy's hyp2f1, using
     posterior-mean parameters from outputs/ltv_model_params.json. The model script averages the
     prediction over posterior draws, so these differ slightly (Jensen); tolerance 1% on totals.
  5. 12-month new-customer purchases per tier (closed form) and the 2010-cohort actuals
Exits non-zero on any mismatch.

Usage: python validation/check_ltv_backtest.py   (after scripts/run_ltv_backtest.py)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.special import gammaln, hyp2f1

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from load_raw import read_source  # noqa: E402  (file reader only; cleaning below is separate)
from currency import USD_PER_GBP  # noqa: E402

OUT = ROOT / "outputs"
COLS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "CustomerID", "Country"]
NON_PRODUCT = set(pd.read_csv(ROOT / "dbt/seeds/non_product_stock_codes.csv")["stock_code"].str.upper())
CAL_END, HOLD_START, END = pd.Timestamp("2011-06-30"), pd.Timestamp("2011-07-01"), pd.Timestamp("2011-12-09")
failures = []


def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        failures.append(name)


# ---- raw -> clean lines -> orders and netted returns ----
src = next(p for p in [ROOT / "data/raw/online_retail_II.xlsx", ROOT / "data/raw/onlineretail2.rda"] if p.exists())
raw = read_source(src)
raw["Price"] = raw.Price * USD_PER_GBP      # all money in US dollars, as in dbt
raw = raw[~((raw.source_sheet == 1) & (raw.InvoiceDate >= "2010-12-01"))]
is_canc = raw.Invoice.astype(str).str.upper().str.startswith("C")
canc = raw[is_canc & raw.CustomerID.notna() & (raw.Quantity < 0) & (raw.Price > 0)
           & ~raw.StockCode.astype(str).str.strip().str.upper().isin(NON_PRODUCT)].drop_duplicates(subset=COLS)
df = raw[~is_canc]
df = df[(df.Quantity > 0) & df.CustomerID.notna() & (df.Price > 0)]
df = df[~df.StockCode.astype(str).str.strip().str.upper().isin(NON_PRODUCT)]
df = df.drop_duplicates(subset=COLS)
df["rev"] = df.Quantity * df.Price
orders = df.groupby("Invoice").agg(cust=("CustomerID", "first"), ts=("InvoiceDate", "min"), rev=("rev", "sum")).reset_index()
orders["cust"] = orders.cust.astype(float).astype(int)
orders["date"] = orders.ts.dt.normalize()
df["sku"] = df.StockCode.astype(str).str.strip().str.upper()
canc = canc.assign(sku=canc.StockCode.astype(str).str.strip().str.upper())
canc = canc.join(df.groupby(["CustomerID", "sku"]).InvoiceDate.min().rename("first_buy"), on=["CustomerID", "sku"])
ret = canc[canc.first_buy <= canc.InvoiceDate].copy()
ret["cust"] = ret.CustomerID.astype(float).astype(int)
ret["rtn"] = -(ret.Quantity * ret.Price)
ret["date"] = ret.InvoiceDate.dt.normalize()
first_order = orders.groupby("cust").ts.min()
tier = pd.cut(orders.sort_values(["ts", "Invoice"]).groupby("cust").rev.first(),
              [-np.inf, 300 * USD_PER_GBP, 1000 * USD_PER_GBP, 2000 * USD_PER_GBP, np.inf], right=False, labels=["small", "mid", "large", "wholesale"])
print(f"rebuilt {len(orders):,} orders, {len(ret):,} netted returns from {src.name}\n")


def day_table(end):
    """Customer-days to `end`, gross, and net with each return taken off the latest purchase day <= it.
    Written with a per-customer searchsorted loop (the model uses merge_asof)."""
    o = orders[orders.date <= end].groupby(["cust", "date"]).rev.sum().reset_index()
    o["returned"] = 0.0
    r = ret[ret.date <= end]
    idx = {c: g for c, g in o.groupby("cust")}
    for c, g in r.groupby("cust"):
        days = idx[c].date.values
        pos = np.searchsorted(days, g.date.values, side="right") - 1
        assert (pos >= 0).all()
        sums = pd.Series(g.rtn.values).groupby(pos).sum()
        o.loc[idx[c].index[sums.index], "returned"] += sums.values
    o["net"] = o.rev - o.returned
    return o


# ---- 1. calibration summaries ----
dc = day_table(CAL_END)
g = dc.groupby("cust")
cal = pd.DataFrame({"frequency": g.size() - 1,
                    "recency": (g.date.max() - g.date.min()).dt.days,
                    "T": (CAL_END - g.date.min()).dt.days})
rep = dc[dc.date > dc.cust.map(g.date.min())]
cal["monetary_value"] = rep.groupby("cust").net.mean().reindex(cal.index).fillna(0.0)

bt = pd.read_csv(OUT / "ltv_backtest_customers.csv").set_index("customer_id")
check("calibration customers", set(bt.index) == set(cal.index), f"pandas={len(cal):,} model={len(bt):,}")
cal = cal.loc[bt.index]
for col in ["frequency", "recency", "T"]:
    d = np.abs(cal[col] - bt[col]).max()
    check(f"{col}, max abs diff", d == 0, f"{d}")
d = np.abs(cal.monetary_value - bt.monetary_value).max()
check("mean net repeat value, max abs diff ($)", d < 1e-6, f"{d:.2e}")
check("acquisition tier", (tier.loc[bt.index].astype(str) == bt.tier).all(), "first-order value bands")

# ---- 2. actuals and baseline ----
hg = orders[orders.date >= HOLD_START].groupby("cust").rev.sum()
hr = ret[ret.date >= HOLD_START].groupby("cust").rtn.sum()
actual = hg.sub(hr, fill_value=0).reindex(bt.index).fillna(0.0)
d = np.abs(actual - bt.actual_net).max()
check("actual holdout net revenue per customer, max abs diff ($)", d < 1e-6, f"{d:.2e}; total ${actual.sum():,.0f}")
pdays = orders[orders.date >= HOLD_START].groupby("cust").date.nunique().reindex(bt.index).fillna(0)
check("actual holdout purchase days", (pdays == bt.actual_purchase_days).all(), f"total {int(pdays.sum()):,}")
net_cal = orders[orders.date <= CAL_END].groupby("cust").rev.sum().sub(
    ret[ret.date <= CAL_END].groupby("cust").rtn.sum(), fill_value=0).reindex(bt.index).fillna(0)
months = ((CAL_END - first_order.dt.normalize().loc[bt.index]).dt.days + 1) / (365.25 / 12)
base = net_cal / months.clip(lower=1) * ((END - CAL_END).days / (365.25 / 12))
d = np.abs(base - bt.baseline_net).max()
check("past-average baseline per customer, max abs diff ($)", d < 1e-6, f"{d:.2e}; total ${base.sum():,.0f}")

# ---- 3. headline metrics ----
met = pd.read_csv(OUT / "ltv_backtest_metrics.csv").set_index(["group", "model"])
for model, pred in [("bgnbd_gg", bt.predicted_net), ("past_average", base)]:
    err_pct = 100 * (pred.sum() - actual.sum()) / actual.sum()
    mae = np.abs(pred - actual).mean()
    top = pred.rank(ascending=False, method="first") <= 0.2 * len(pred)
    cap = 100 * actual[top].sum() / actual.sum()
    row = met.loc[("all", model)]
    check(f"{model}: total error %", abs(err_pct - row.total_error_pct) < 1e-9, f"{err_pct:.2f}%")
    check(f"{model}: MAE", abs(mae - row.mae) < 1e-6, f"${mae:,.2f}")
    check(f"{model}: top-20% capture", abs(cap - row.top20_capture_pct) < 1e-9, f"{cap:.2f}%")
dec = pd.read_csv(OUT / "ltv_backtest_deciles.csv")
# 1,194 customers share a prediction with someone else (e.g. one-time buyers with the same T). The model ranks
# ties by file position (rank(method="first")), so the later row ranks higher; sort the same way here.
pos = np.arange(len(bt))
order = actual.values[np.lexsort((-pos, -bt.predicted_net.values))]
edges = np.cumsum([0] + dec.customers.tolist())   # decile sizes from the CSV (5016 does not split evenly)
my_dec = [order[edges[i]:edges[i + 1]] for i in range(10)]
d = max(abs(a.sum() - b) for a, b in zip(my_dec, dec.actual_net))
check("actual net revenue per decile, max abs diff ($)", d < 1.0, f"{d:.2e}")

# ---- 4. closed-form BG/NBD and Gamma-Gamma at posterior means ----
P = json.loads((OUT / "ltv_model_params.json").read_text())
r_, al, a, b = (P["bgnbd"][k] for k in ["r", "alpha", "a", "b"])
x, tx, T = cal.frequency.values, cal.recency.values.astype(float), cal["T"].values.astype(float)
t = float((END - CAL_END).days)


def bgnbd_conditional(x, tx, T, t):
    # Fader, Hardie & Lee (2005) eq. 10
    hyp = hyp2f1(r_ + x, b + x, a + b + x - 1, t / (al + T + t))
    first = (a + b + x - 1) / (a - 1) * (1 - ((al + T) / (al + T + t)) ** (r_ + x) * hyp)
    log_ratio = np.log(a) - np.log(b + np.maximum(x, 1) - 1) + (r_ + x) * np.log((al + T) / (al + tx))
    denom = 1 + (x > 0) * np.exp(log_ratio)
    return first / denom


ep = bgnbd_conditional(x, tx, T, t)
d = abs(ep.sum() / bt.expected_purchases.sum() - 1)
check("BG/NBD expected holdout purchases, total vs model (<1%)", d < 0.01,
      f"closed form {ep.sum():,.0f} vs model {bt.expected_purchases.sum():,.0f}")
check("BG/NBD per-customer correlation (>0.999)", np.corrcoef(ep, bt.expected_purchases)[0, 1] > 0.999,
      f"{np.corrcoef(ep, bt.expected_purchases)[0, 1]:.5f}")
p, q, v = (P["gamma_gamma"][k] for k in ["p", "q", "v"])
m = np.clip(cal.monetary_value.values, 0, None)
w = p * x / (p * x + q - 1)
spend = (1 - w) * v * p / (q - 1) + w * m
spend[(x > 0) & (cal.monetary_value.values <= 0)] = 0
d = abs((ep * spend).sum() / bt.predicted_net.sum() - 1)
check("predicted holdout net revenue, total vs model (<1%)", d < 0.01,
      f"closed form ${(ep * spend).sum():,.0f} vs model ${bt.predicted_net.sum():,.0f}")

# ---- 5. new customers: 12-month repeat purchases per tier, 2010-cohort actuals ----
new = pd.read_csv(OUT / "ltv_12m_new_customer_by_tier.csv").set_index("tier")
for tr, pars in P["per_tier_bgnbd_new_customers"].items():
    r1, al1, a1, b1 = (pars[k] for k in ["r", "alpha", "a", "b"])
    en = (a1 + b1 - 1) / (a1 - 1) * (1 - (al1 / (al1 + 365)) ** r1 * hyp2f1(r1, b1, a1 + b1 - 1, 365 / (al1 + 365)))
    model_v = new.loc[tr, "expected_repeat_purchases_12m"]
    tol = 0.025 if tr == "wholesale" else 0.01   # 61 customers: wide posterior, so mean-of-draws vs plug-in differs more
    check(f"{tr}: new-customer 12m repeat purchases (<{tol:.1%})", abs(en / model_v - 1) < tol, f"closed form {en:.3f} vs model {model_v:.3f}")
dall = day_table(END)
c10 = first_order[(first_order >= "2010-01-01") & (first_order < "2010-12-01")].dt.normalize()
dd = dall[dall.cust.isin(c10.index)].copy()
dd["k"] = (dd.date - dd.cust.map(c10)).dt.days
win = dd[dd.k <= 365]
o12 = orders[orders.cust.isin(c10.index)].assign(k=lambda z: (z.date - z.cust.map(c10)).dt.days)
r12 = ret[ret.cust.isin(c10.index)].assign(k=lambda z: (z.date - z.cust.map(c10)).dt.days)
v12 = o12[o12.k <= 365].groupby("cust").rev.sum().sub(r12[r12.k <= 365].groupby("cust").rtn.sum(), fill_value=0)
v12 = v12.reindex(c10.index).fillna(0)
reps = win[win.k > 0].groupby("cust").size().reindex(c10.index).fillna(0)
for tr in ["small", "mid", "large", "wholesale"]:
    ids = tier.loc[c10.index][tier.loc[c10.index] == tr].index
    check(f"{tr}: 2010-cohort actual 12m net per customer", abs(v12.loc[ids].mean() - new.loc[tr, "actual_12m_net_2010_cohorts"]) < 1e-6,
          f"${v12.loc[ids].mean():,.2f} ({len(ids)} customers)")
    check(f"{tr}: 2010-cohort actual 12m repeat purchase days", abs(reps.loc[ids].mean() - new.loc[tr, "actual_repeat_purchases_12m_2010"]) < 1e-9,
          f"{reps.loc[ids].mean():.3f}")

# scaled LTV (fed to the CAC grid): one pooled factor = 2010 actual / model repeat days, weighted by cohort size
n10 = tier.loc[c10.index].astype(str).value_counts()
act_days = sum(reps.loc[tier.loc[c10.index][tier.loc[c10.index] == tr].index].sum() for tr in new.index)
mod_days = sum(n10[tr] * new.loc[tr, "expected_repeat_purchases_12m"] for tr in new.index)
k = act_days / mod_days
check("repeat scale factor", abs(k - new.repeat_scale_factor.iloc[0]) < 1e-9, f"{k:.4f}")
for tr in new.index:
    v = new.loc[tr, "first_order_net"] + k * new.loc[tr, "expected_repeat_purchases_12m"] * new.loc[tr, "expected_repeat_spend_net"]
    check(f"{tr}: scaled 12m LTV", abs(v - new.loc[tr, "ltv_12m_net_scaled"]) < 1e-6, f"${v:,.2f}")

print()
if failures:
    print(f"{len(failures)} check(s) failed: {failures}")
    sys.exit(1)
print("All LTV backtest checks passed.")
