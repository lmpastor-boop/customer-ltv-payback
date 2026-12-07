"""Independent re-check of the CAC payback grid (scripts/cac_payback_grid.py).

1. Rebuilds each tier's month-by-month scaled net value of a new customer from the closed-form BG/NBD
   new-customer formula (scipy hyp2f1, posterior-mean parameters from outputs/ltv_model_params.json),
   the scale factor and spend from outputs/ltv_12m_new_customer_by_tier.csv (those are re-checked from raw
   in check_ltv_backtest.py). Tolerance vs the model curve: 1% (2.5% for the 61-customer wholesale fit).
2. Recomputes every grid cell (LTV:CAC, 3:1 flag, payback month) and the summary table with a plain loop
   over the model's curve. Exact match required.
Exits non-zero on any mismatch.
"""
import json
import sys
from pathlib import Path

import pandas as pd
from scipy.special import hyp2f1

OUT = Path(__file__).resolve().parents[1] / "outputs"
failures = []


def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        failures.append(name)


P = json.loads((OUT / "ltv_model_params.json").read_text())
new = pd.read_csv(OUT / "ltv_12m_new_customer_by_tier.csv").set_index("tier")
curve = pd.read_csv(OUT / "ltv_new_customer_curve_by_tier.csv")
grid = pd.read_csv(OUT / "cac_payback_grid.csv")
summ = pd.read_csv(OUT / "cac_max_by_tier.csv")
k = P["repeat_scale_factor"]

# 1. curve from closed form
for tier, pars in P["per_tier_bgnbd_new_customers"].items():
    r, al, a, b = (pars[x] for x in ["r", "alpha", "a", "b"])
    tol = 0.025 if tier == "wholesale" else 0.01
    worst = 0.0
    for month in range(13):
        t = month * 365 / 12
        en = 0.0 if month == 0 else (a + b - 1) / (a - 1) * (1 - (al / (al + t)) ** r * hyp2f1(r, b, a + b - 1, t / (al + t)))
        mine = new.loc[tier, "first_order_net"] + k * en * new.loc[tier, "expected_repeat_spend_net"]
        model = curve[(curve.tier == tier) & (curve.month == month)].cumulative_net_scaled.item()
        worst = max(worst, abs(mine / model - 1))
    check(f"{tier}: value curve months 0-12, max rel diff (<{tol:.1%})", worst < tol, f"{worst:.3%}")
    m12 = curve[(curve.tier == tier) & (curve.month == 12)].cumulative_net_scaled.item()
    check(f"{tier}: month-12 curve = scaled 12m LTV", abs(m12 - new.loc[tier, "ltv_12m_net_scaled"]) < 1e-6, f"£{m12:,.2f}")

# 2. grid cells and summary, plain loops
bad = 0
for _, row in grid.iterrows():
    c = curve[curve.tier == row.tier].sort_values("month")
    vals = [row.margin * v for v in c.cumulative_net_scaled]
    ltv = vals[12]
    pay = next((i for i, v in enumerate(vals) if v >= row.cac), None)
    ok = (abs(ltv - row.ltv_12m_contribution) < 1e-9 and abs(ltv / row.cac - row.ltv_to_cac) < 1e-9
          and bool(ltv / row.cac >= 3) == bool(row.meets_3_to_1)
          and ((pay is None and pd.isna(row.payback_month)) or pay == row.payback_month))
    bad += not ok
check("grid cells (LTV, LTV:CAC, 3:1 flag, payback month)", bad == 0, f"{len(grid) - bad}/{len(grid)} match")
bad = 0
for _, row in summ.iterrows():
    c = curve[curve.tier == row.tier].sort_values("month")
    vals = [row.margin * v for v in c.cumulative_net_scaled]
    mx = vals[12] / 3
    pay = next((i for i, v in enumerate(vals) if v >= mx), None)
    ok = (abs(mx - row.max_cac_3_to_1) < 1e-9 and pay == row.payback_month_at_max_cac
          and abs(vals[3] - row.max_cac_payback_3m) < 1e-9 and abs(vals[6] - row.max_cac_payback_6m) < 1e-9)
    bad += not ok
check("summary rows (max CAC at 3:1, payback at max, max CAC for 3/6-month payback)", bad == 0, f"{len(summ) - bad}/{len(summ)} match")

print()
if failures:
    print(f"{len(failures)} check(s) failed: {failures}")
    sys.exit(1)
print("All CAC grid checks passed.")
