"""Step 4-5: fit BG/NBD + Gamma-Gamma through 2011-06-30, predict 2011-07-01..2011-12-09, compare
with actual net revenue and a past-average baseline. Then refit on all data for 12-month LTV by tier.

Usage: python scripts/run_ltv_backtest.py [--map]   (--map = fast point estimates for development)
Writes outputs/ltv_*.csv and outputs/charts/ltv_*.png.
"""
from __future__ import annotations

import json
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
import ltv_model as m  # noqa: E402

METHOD = "map" if "--map" in sys.argv else "mcmc"
CAL_END = pd.Timestamp("2011-06-30")
HOLD_START = pd.Timestamp("2011-07-01")
DATA_END = pd.Timestamp("2011-12-09")          # last day in the source file
HOLD_DAYS = (DATA_END - CAL_END).days          # 162 days, about 5.3 months (Dec 2011 is partial)
DAYS_PER_MONTH = 365.25 / 12
CHARTS = m.OUT / "charts"


def baseline(summary_net_cal: pd.Series, first_date: pd.Series) -> pd.Series:
    """Past average: calibration net revenue per month since first purchase x holdout months.
    GUESS: at least one month of tenure, so a customer who joined on 29 June is not scaled up 30x."""
    tenure_m = ((CAL_END - first_date).dt.days + 1) / DAYS_PER_MONTH
    return summary_net_cal / tenure_m.clip(lower=1.0) * (HOLD_DAYS / DAYS_PER_MONTH)


def metrics(actual, pred) -> dict:
    err = pred - actual
    return {
        "mae": float(np.abs(err).mean()),
        "rmse": float(np.sqrt((err ** 2).mean())),
        "median_abs_error": float(np.abs(err).median()),
        "total_actual": float(actual.sum()),
        "total_predicted": float(pred.sum()),
        "total_error_pct": float(100 * (pred.sum() - actual.sum()) / actual.sum()),
        "spearman": float(spearmanr(actual, pred).statistic),
        "pearson": float(np.corrcoef(actual, pred)[0, 1]),
        "top20_capture_pct": float(100 * actual[pred.rank(ascending=False, method="first") <= 0.2 * len(pred)].sum() / actual.sum()),
    }


def main():
    orders, returns, customers = m.load()
    tiers = customers.set_index("customer_id").acquisition_tier

    # ---------------- Backtest -----------------
    daily_cal = m.daily_transactions(orders, returns, CAL_END)
    daily = m.daily_transactions(orders, returns, DATA_END)
    summ = m.rfm(daily_cal, CAL_END)
    summ = summ.merge(tiers.rename("tier"), left_on="customer_id", right_index=True)
    print("corr(frequency, monetary) among repeaters:",
          round(summ[summ.frequency > 0][["frequency", "monetary_value"]].corr().iloc[0, 1], 3))

    bg, gg = m.fit_models(summ, method=METHOD)
    pred = m.predict(bg, gg, summ, HOLD_DAYS)
    df = summ.merge(pred, on="customer_id")

    first = customers.set_index("customer_id").first_order_ts.dt.normalize()
    net_cal = m.window_net_revenue(orders, returns, "2009-12-01", CAL_END)
    df["net_revenue_calibration"] = df.customer_id.map(net_cal).fillna(0.0)
    df["baseline_net"] = baseline(df.net_revenue_calibration, df.customer_id.map(first))
    act = m.window_net_revenue(orders, returns, HOLD_START, DATA_END)
    df["actual_net"] = df.customer_id.map(act).fillna(0.0)
    act_orders = orders[(orders.order_date >= HOLD_START)].groupby("customer_id").order_date.nunique()
    df["actual_purchase_days"] = df.customer_id.map(act_orders).fillna(0).astype(int)
    df.to_csv(m.OUT / "ltv_backtest_customers.csv", index=False)

    # Totals and per-customer metrics, all customers and by tier
    rows = []
    for name, sub in [("all", df), ("all_excl_wholesale", df[df.tier != "wholesale"])] + \
            [(t, df[df.tier == t]) for t in m.TIERS]:
        for model, col in [("bgnbd_gg", "predicted_net"), ("past_average", "baseline_net")]:
            r = {"group": name, "model": model, "customers": len(sub), **metrics(sub.actual_net, sub[col])}
            rows.append(r)
        rows.append({"group": name, "model": "purchases_bgnbd", "customers": len(sub),
                     "total_actual": float(sub.actual_purchase_days.sum()),
                     "total_predicted": float(sub.expected_purchases.sum()),
                     "total_error_pct": float(100 * (sub.expected_purchases.sum() / sub.actual_purchase_days.sum() - 1))})
    met = pd.DataFrame(rows)
    met.to_csv(m.OUT / "ltv_backtest_metrics.csv", index=False)
    print(met.round(3).to_string())

    # Deciles by model prediction (1 = highest predicted)
    df["decile"] = 10 - pd.qcut(df.predicted_net.rank(method="first"), 10, labels=False)
    dec = df.groupby("decile").agg(customers=("customer_id", "size"),
                                   predicted_net=("predicted_net", "sum"),
                                   baseline_net=("baseline_net", "sum"),
                                   actual_net=("actual_net", "sum")).reset_index()
    df["baseline_decile"] = 10 - pd.qcut(df.baseline_net.rank(method="first"), 10, labels=False)
    dec["actual_net_if_ranked_by_baseline"] = df.groupby("baseline_decile").actual_net.sum().values
    dec.to_csv(m.OUT / "ltv_backtest_deciles.csv", index=False)
    print(dec.round(0).to_string())

    # Chart: decile comparison
    fig, ax = plt.subplots(figsize=(9, 5))
    x = dec.decile.values
    w = 0.27
    ax.bar(x - w, dec.actual_net / dec.customers, w, label="Actual", color="#2b2b2b")
    ax.bar(x, dec.predicted_net / dec.customers, w, label="BG/NBD + Gamma-Gamma", color="#3b7dd8")
    ax.bar(x + w, dec.baseline_net / dec.customers, w, label="Past average", color="#c9a227")
    ax.set_xticks(x)
    ax.set_xlabel("Decile of predicted value (1 = highest)")
    ax.set_ylabel("Net revenue per customer, Jul 1 - Dec 9 2011 (US$)")
    ax.set_title("Backtest by decile: fitted through 30 Jun 2011")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(CHARTS / "ltv_backtest_deciles.png", dpi=150)

    # Chart: cumulative weekly repeat purchases, actual vs predicted
    weeks = pd.date_range(HOLD_START, DATA_END, freq="7D")
    days_since = np.unique([(w - CAL_END).days for w in weeks] + [HOLD_DAYS])
    exp_cum = [float(bg.expected_purchases(data=summ, future_t=int(t)).mean(("chain", "draw")).sum()) for t in days_since]
    hold_daily = daily[(daily.order_date >= HOLD_START) & daily.customer_id.isin(summ.customer_id)]
    act_cum = [int((hold_daily.order_date <= CAL_END + pd.Timedelta(days=int(t))).sum()) for t in days_since]
    pd.DataFrame({"days_after_calibration": days_since, "expected_cumulative_purchases": exp_cum,
                  "actual_cumulative_purchases": act_cum}).to_csv(m.OUT / "ltv_backtest_cumulative_purchases.csv", index=False)
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.plot(days_since, act_cum, color="#2b2b2b", label="Actual")
    ax.plot(days_since, exp_cum, color="#3b7dd8", ls="--", label="BG/NBD expected")
    ax.set_xlabel("Days after 30 Jun 2011")
    ax.set_ylabel("Cumulative purchase days, calibration customers")
    ax.set_title("Holdout purchases: actual vs BG/NBD")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(CHARTS / "ltv_backtest_cumulative_purchases.png", dpi=150)

    params = {"method": METHOD, "holdout_days": HOLD_DAYS, "calibration_end": str(CAL_END.date()),
              "bgnbd": m.params(bg), "gamma_gamma": m.params(gg)}

    # ---------------- 12-month LTV, refit on all data -----------------
    full = m.rfm(daily, DATA_END).merge(tiers.rename("tier"), left_on="customer_id", right_index=True)
    bg_f, gg_f = m.fit_models(full, method=METHOD)
    p12 = m.predict(bg_f, gg_f, full, 365)
    full = full.merge(p12, on="customer_id")
    full = full.rename(columns={"predicted_net": "ltv12_next_net"})
    full.to_csv(m.OUT / "ltv_12m_existing_customers.csv", index=False)

    # New customer of each tier: first order (net) + expected repeat value in the 365 days after it.
    # Fitted on customers acquired from Jan 2010 (GUESS: the Dec 2009 cohort is left-censored; its
    # long-standing customers look brand new to the model and inflated new-customer purchases by 35-80%).
    # Purchases: a separate BG/NBD per tier (a single population BG/NBD gives every tier the same count).
    # Spend: one pooled Gamma-Gamma (per-tier fits for large/wholesale had q < 1, i.e. no finite mean);
    # a tier's repeat spend = average conditional expected spend of that tier's repeat customers.
    fresh = full[~full.customer_id.isin(customers[customers.is_left_censored_cohort].customer_id)]
    _, gg_fresh = m.fit_models(fresh, method=METHOD)
    rep = fresh[fresh.frequency > 0].assign(monetary_value=lambda x: x.monetary_value.clip(lower=0))
    rep_spend = pd.Series(gg_fresh.expected_customer_spend(data=rep).mean(("chain", "draw")).values,
                          index=rep.index).groupby(rep.tier).mean()
    first_day_net = daily.sort_values("order_date").groupby("customer_id").net_revenue.first()
    new_rows, curve_rows = [], []
    for t in m.TIERS:
        sub = fresh[fresh.tier == t][["customer_id", "frequency", "recency", "T", "monetary_value"]]
        bg_t, _ = m.fit_models(sub, method=METHOD, spend=False)
        n_purch = float(bg_t.expected_purchases_new_customer(t=365).mean())
        spend = float(rep_spend[t])
        first_net = first_day_net[first_day_net.index.isin(sub.customer_id)].mean()
        months = np.arange(0, 13)  # month k = k x 365/12 days, so month 12 = the 365-day LTV horizon
        curve_purch = [float(bg_t.expected_purchases_new_customer(t=float(k * 365 / 12)).mean()) if k else 0.0 for k in months]
        curve_rows.extend({"tier": t, "month": int(k), "expected_repeat_purchases": cp,
                           "first_order_net": first_net, "expected_repeat_spend_net": spend} for k, cp in zip(months, curve_purch))
        new_rows.append({"tier": t, "customers_in_fit": len(sub),
                         "first_order_net": first_net, "expected_repeat_purchases_12m": n_purch,
                         "expected_repeat_spend_net": spend,
                         "repeat_value_12m_net": n_purch * spend,
                         "ltv_12m_net": first_net + n_purch * spend,
                         "bgnbd": m.params(bg_t)})
    new = pd.DataFrame(new_rows)

    # In-sample sanity check: actual first-12-month net revenue of customers acquired in 2010
    # (Dec 2009 cohort left out: left-censored). Every 2010 customer has a full 12 months by 2011-12-09.
    c10 = customers[(customers.first_order_ts >= "2010-01-01") & (customers.first_order_ts < "2010-12-01")]
    actual12 = []
    for _, c in c10.iterrows():
        s = c.first_order_ts.normalize()
        e = s + pd.Timedelta(days=365)
        actual12.append((c.customer_id, c.acquisition_tier, s, e))
    a12 = pd.DataFrame(actual12, columns=["customer_id", "tier", "start", "end"])
    o = orders.merge(a12, on="customer_id")
    o = o[(o.order_date >= o.start) & (o.order_date <= o.end)].groupby("customer_id").order_revenue.sum()
    r = returns.merge(a12, on="customer_id")
    r = r[(r.return_date >= r.start) & (r.return_date <= r.end)].groupby("customer_id").return_value.sum()
    a12["actual_12m_net"] = a12.customer_id.map(o.sub(r, fill_value=0)).fillna(0)
    dd = daily.merge(a12, on="customer_id")
    dd = dd[(dd.order_date > dd.start) & (dd.order_date <= dd.end)]
    a12["repeat_days"] = a12.customer_id.map(dd.groupby("customer_id").size()).fillna(0)
    emp = a12.groupby("tier").agg(customers_2010=("customer_id", "size"),
                                  actual_repeat_purchases_12m_2010=("repeat_days", "mean"),
                                  actual_12m_net_2010_cohorts=("actual_12m_net", "mean"))
    emp["actual_repeat_spend_net_2010"] = dd.groupby("tier").net_revenue.mean()
    new = new.merge(emp, left_on="tier", right_index=True, how="left")
    # DECIDED by Larry 2026-12-07: feed the CAC grid with the model scaled to 2010 actuals. One pooled factor
    # (actual / model repeat purchase days, weighted by each tier's 2010 cohort size) scales repeat purchases,
    # so the model's tier shape is kept while its overcount of repeat purchases is removed.
    w = new.customers_2010
    scale = float((w * new.actual_repeat_purchases_12m_2010).sum() / (w * new.expected_repeat_purchases_12m).sum())
    new["repeat_scale_factor"] = scale
    new["ltv_12m_net_scaled"] = new.first_order_net + scale * new.repeat_value_12m_net
    params["repeat_scale_factor"] = scale
    curve = pd.DataFrame(curve_rows)
    curve["cumulative_net_scaled"] = curve.first_order_net + scale * curve.expected_repeat_purchases * curve.expected_repeat_spend_net
    curve.to_csv(m.OUT / "ltv_new_customer_curve_by_tier.csv", index=False)
    new.drop(columns=["bgnbd"]).to_csv(m.OUT / "ltv_12m_new_customer_by_tier.csv", index=False)
    print(new.drop(columns=["bgnbd"]).round(2).to_string())
    params["full_data"] = {"bgnbd": m.params(bg_f), "gamma_gamma": m.params(gg_f)}
    params["per_tier_bgnbd_new_customers"] = {r["tier"]: r["bgnbd"] for r in new_rows}
    params["gamma_gamma_new_customers"] = m.params(gg_fresh)
    if METHOD == "mcmc":
        params["diagnostics"] = {}
        import arviz as az
        for name, mod in [("bgnbd_cal", bg), ("gg_cal", gg), ("bgnbd_full", bg_f), ("gg_full", gg_f)]:
            s = az.summary(mod.idata, kind="diagnostics")
            params["diagnostics"][name] = {"max_rhat": float(s.r_hat.max()), "min_ess_bulk": float(s.ess_bulk.min())}
    (m.OUT / "ltv_model_params.json").write_text(json.dumps(params, indent=2))


if __name__ == "__main__":
    main()
