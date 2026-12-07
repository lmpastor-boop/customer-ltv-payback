"""Step 6: CAC payback grid by acquisition tier.

Reads outputs/ltv_new_customer_curve_by_tier.csv (scaled month-by-month net value of a new customer,
from scripts/run_ltv_backtest.py; scaled to 2010-cohort repeat purchases, as decided by Larry 2026-12-07).

Definitions
- Contribution = gross margin x net revenue (returns netted). Margins 30%, 40%, 50% (plan).
- 12-month LTV (contribution) = margin x scaled 12-month net value.
- Max CAC at 3:1 = LTV / 3.
- Payback month = first month k (0..12) where margin x cumulative net value by month k >= CAC.
  Month 0 = the first order pays it back. Month k = k x 365/12 days after the first order.
  Beyond month 12 is reported as ">12" (the model is only scaled and checked to 12 months).
- All money in US dollars (converted from GBP once, at the start of the dbt pipeline; scripts/currency.py).
- Wholesale (first order >= $3,150 = £2,000) is fitted on 61 customers: indicative only.

Writes outputs/cac_payback_grid.csv (long), outputs/cac_max_by_tier.csv (summary),
outputs/charts/cac_payback_grid.png.
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
TIERS = ["small", "mid", "large", "wholesale"]
# "\\$" stops matplotlib reading text between two dollar signs as math.
TIER_LABEL = {"small": "Small (<\\$473)", "mid": "Mid (\\$473-1,575)",
              "large": "Large (\\$1,575-3,150)", "wholesale": "Wholesale (≥\\$3,150)*"}
MARGINS = [0.30, 0.40, 0.50]
CACS = [25, 50, 75, 100, 150, 200, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 5000, 7500]  # US dollars
TARGET_RATIO = 3.0


def payback_month(cum_contrib: pd.Series, cac: float):
    """First month index whose cumulative contribution covers CAC, or None (beyond 12 months)."""
    hit = cum_contrib[cum_contrib >= cac]
    return int(hit.index.min()) if len(hit) else None


def max_cac_within(cum_contrib: pd.Series, month: int) -> float:
    return float(cum_contrib.loc[month])


def main():
    curve = pd.read_csv(OUT / "ltv_new_customer_curve_by_tier.csv")
    rows, summary = [], []
    for t in TIERS:
        c = curve[curve.tier == t].set_index("month").cumulative_net_scaled.sort_index()
        for mg in MARGINS:
            contrib = mg * c
            ltv = float(contrib.loc[12])
            for cac in CACS:
                pm = payback_month(contrib, cac)
                rows.append({"tier": t, "margin": mg, "cac": cac, "ltv_12m_contribution": ltv,
                             "ltv_to_cac": ltv / cac, "meets_3_to_1": ltv / cac >= TARGET_RATIO,
                             "payback_month": pm, "payback_label": str(pm) if pm is not None else ">12",
                             "indicative": t == "wholesale"})
            max_cac = ltv / TARGET_RATIO
            summary.append({"tier": t, "margin": mg,
                            "ltv_12m_net_revenue": float(c.loc[12]), "ltv_12m_contribution": ltv,
                            "max_cac_3_to_1": max_cac,
                            "payback_month_at_max_cac": payback_month(contrib, max_cac),
                            "max_cac_payback_3m": max_cac_within(contrib, 3),
                            "max_cac_payback_6m": max_cac_within(contrib, 6),
                            "max_cac_payback_12m": ltv,
                            "first_order_contribution": float(contrib.loc[0]),
                            "indicative": t == "wholesale"})
    grid = pd.DataFrame(rows)
    summ = pd.DataFrame(summary)
    grid.to_csv(OUT / "cac_payback_grid.csv", index=False)
    summ.to_csv(OUT / "cac_max_by_tier.csv", index=False)
    print(summ.round(1).to_string())

    # Chart: payback month heatmap, one panel per margin. Sequential blue, darker = longer;
    # ">12" in neutral gray. Cells that also meet 3:1 are outlined.
    blues = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
    bounds = [-0.5, 0.5, 2.5, 4.5, 6.5, 8.5, 10.5, 12.5]
    cmap = ListedColormap(blues)
    cmap.set_bad("#e4e4e4")
    norm = BoundaryNorm(bounds, cmap.N)
    fig, axes = plt.subplots(3, 1, figsize=(12, 8.6), sharex=True)
    for ax, mg in zip(axes, MARGINS):
        g = grid[grid.margin == mg].pivot(index="tier", columns="cac", values="payback_month").loc[TIERS]
        ok = grid[grid.margin == mg].pivot(index="tier", columns="cac", values="meets_3_to_1").loc[TIERS]
        vals = np.ma.masked_invalid(g.values.astype(float))
        ax.imshow(vals, cmap=cmap, norm=norm, aspect="auto")
        for i in range(len(TIERS)):
            for j in range(len(CACS)):
                v = g.values[i, j]
                lab = ">12" if pd.isna(v) else f"{int(v)}"
                dark = not pd.isna(v) and v >= 4.5
                ax.text(j, i, lab, ha="center", va="center", fontsize=8.5,
                        color="white" if dark else "#2b2b2b")
                if ok.values[i, j]:
                    ax.add_patch(plt.Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, ec="#2b2b2b", lw=2.2, zorder=5))
        ax.set_yticks(range(len(TIERS)), [TIER_LABEL[t] for t in TIERS], fontsize=9)
        ax.set_title(f"{int(mg * 100)}% gross margin", loc="left", fontsize=10)
        ax.set_xticks(range(len(CACS)), [f"\\${c:,}" for c in CACS], fontsize=8.5)
        ax.tick_params(length=0)
        for s in ax.spines.values():
            s.set_visible(False)
        ax.set_xticks(np.arange(-0.5, len(CACS)), minor=True)
        ax.set_yticks(np.arange(-0.5, len(TIERS)), minor=True)
        ax.grid(which="minor", color="white", lw=2)
        ax.tick_params(which="minor", length=0)
    axes[-1].set_xlabel("Customer acquisition cost (CAC), US dollars")
    fig.suptitle("Months to pay back CAC from gross margin, by first-order tier", x=0.01, ha="left", fontsize=12)
    fig.text(0.01, 0.005, "Number = months after first order until cumulative margin covers CAC (0 = first order). "
             "Gray = not within 12 months. Outlined = 12-month LTV:CAC ≥ 3:1.\n"
             "12-month LTV from BG/NBD + Gamma-Gamma, repeat purchases scaled to 2010 cohorts. "
             "*Wholesale: 61 customers, indicative only. "
             "Source prices in GBP, converted at \\$1.575 per £ (2010-11 average).", fontsize=8, color="#555555")
    fig.tight_layout(rect=(0, 0.05, 1, 0.97))
    fig.savefig(OUT / "charts" / "cac_payback_grid.png", dpi=150)


if __name__ == "__main__":
    main()
