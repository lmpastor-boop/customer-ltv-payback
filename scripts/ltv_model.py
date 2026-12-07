"""BG/NBD + Gamma-Gamma customer LTV (PyMC-Marketing): data prep, fitting, prediction.

Inputs are the dbt exports in outputs/ (fct_orders.csv, fct_return_lines.csv, dim_customers.csv),
so this runs without the DuckDB warehouse.

Conventions (see README "LTV model" section):
- One transaction = one customer-day (orders on the same calendar day are combined), matching the
  decision that a repeat purchase is an order on a later calendar day.
- Time unit = days.
- Monetary value for Gamma-Gamma = mean NET value of repeat customer-days. Each netted return is
  subtracted from the customer's latest purchase day on or before the return date (GUESS: fct_return_lines
  matches returns to a stock code, not an invoice; 33% of returns are on the purchase day itself).
  Only returns dated inside the fitting window are used, so nothing leaks from the holdout.
  A day whose purchases were fully returned still counts as a purchase (order counts unchanged, as decided);
  customers whose mean net repeat value is <= 0 are left out of the Gamma-Gamma fit (it needs positive
  values) and get spend 0 in predictions.
- Segment = acquisition_tier (first-order value), which is known at acquisition, so it does not leak.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from pymc_marketing.clv import BetaGeoModel, GammaGammaModel, rfm_summary

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
TIERS = ["small", "mid", "large", "wholesale"]


def load(out_dir: Path = OUT):
    orders = pd.read_csv(out_dir / "fct_orders.csv", parse_dates=["order_ts", "order_date"])
    returns = pd.read_csv(out_dir / "fct_return_lines.csv", parse_dates=["return_ts"])
    customers = pd.read_csv(out_dir / "dim_customers.csv", parse_dates=["first_order_ts"])
    returns = returns[returns.return_status == "netted"].copy()
    returns["return_date"] = returns.return_ts.dt.normalize()
    return orders, returns, customers


def daily_transactions(orders: pd.DataFrame, returns: pd.DataFrame, end) -> pd.DataFrame:
    """One row per customer per calendar day up to `end`, with gross revenue and net revenue
    (netted returns dated up to `end` subtracted from the latest purchase day on or before the return)."""
    end = pd.Timestamp(end)
    d = (orders[orders.order_date <= end].groupby(["customer_id", "order_date"], as_index=False)
         .agg(revenue=("order_revenue", "sum")).sort_values("order_date"))
    rr = returns[returns.return_date <= end][["customer_id", "return_date", "return_value"]]
    rr = rr.astype({"customer_id": "int64"}).sort_values("return_date")
    rr["return_date"] = rr.return_date.astype(d.order_date.dtype)
    x = pd.merge_asof(rr, d[["customer_id", "order_date"]].rename(columns={"order_date": "day"}),
                      left_on="return_date", right_on="day", by="customer_id", direction="backward")
    assert x.day.notna().all(), "a netted return has no earlier purchase day"
    ret = x.groupby(["customer_id", "day"]).return_value.sum().rename("returned")
    d = d.merge(ret, left_on=["customer_id", "order_date"], right_index=True, how="left")
    d["returned"] = d.returned.fillna(0.0)
    d["net_revenue"] = d.revenue - d.returned
    return d.reset_index(drop=True)


def window_net_revenue(orders, returns, start, end) -> pd.Series:
    """Net revenue per customer for order/return dates in [start, end] (inclusive)."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    g = orders[(orders.order_date >= start) & (orders.order_date <= end)].groupby("customer_id").order_revenue.sum()
    r = returns[(returns.return_date >= start) & (returns.return_date <= end)].groupby("customer_id").return_value.sum()
    return g.sub(r, fill_value=0.0)


def window_gross_revenue(orders, start, end) -> pd.Series:
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    return orders[(orders.order_date >= start) & (orders.order_date <= end)].groupby("customer_id").order_revenue.sum()


def rfm(daily: pd.DataFrame, end) -> pd.DataFrame:
    """frequency, recency, T (days) and mean repeat value per customer, using days up to `end`."""
    d = daily[daily.order_date <= pd.Timestamp(end)]
    s = rfm_summary(d, customer_id_col="customer_id", datetime_col="order_date",
                    monetary_value_col="net_revenue", observation_period_end=pd.Timestamp(end),
                    time_unit="D")
    return s


def net_ratio_by_tier(orders, returns, customers, start, end) -> pd.Series:
    """Net / gross revenue in the window, per acquisition tier."""
    tier = customers.set_index("customer_id").acquisition_tier
    g = window_gross_revenue(orders, start, end)
    n = window_net_revenue(orders, returns, start, end)
    df = pd.DataFrame({"gross": g, "net": n}).fillna(0.0).join(tier)
    t = df.groupby("acquisition_tier")[["gross", "net"]].sum()
    return t.net / t.gross


def fit_models(summary: pd.DataFrame, method: str = "mcmc", seed: int = 42, draws: int = 1000, spend: bool = True):
    sample_kwargs = dict(draws=draws, tune=1000, chains=4, target_accept=0.9, cores=4)
    bg = BetaGeoModel()
    bg_data = summary[["customer_id", "frequency", "recency", "T"]]
    if method == "mcmc":
        bg.fit(bg_data, method="mcmc", random_seed=seed, progressbar=False, **sample_kwargs)
    else:
        bg.fit(bg_data, method="map")
    if not spend:
        return bg, None
    repeat = summary[(summary.frequency > 0) & (summary.monetary_value > 0)][["customer_id", "frequency", "monetary_value"]]
    gg = GammaGammaModel()
    if method == "mcmc":
        gg.fit(repeat, method="mcmc", random_seed=seed, progressbar=False, **sample_kwargs)
    else:
        gg.fit(repeat, method="map")
    return bg, gg


def predict(bg, gg, summary: pd.DataFrame, horizon_days: float) -> pd.DataFrame:
    """Posterior-mean expected purchases, spend and gross value per customer over horizon_days."""
    data = summary[["customer_id", "frequency", "recency", "T", "monetary_value"]].copy()
    data["monetary_value"] = data.monetary_value.clip(lower=0.0)
    exp_purch = bg.expected_purchases(data=data, future_t=horizon_days).mean(("chain", "draw"))
    p_alive = bg.expected_probability_alive(data=data).mean(("chain", "draw"))
    spend = gg.expected_customer_spend(data=data).mean(("chain", "draw"))
    res = pd.DataFrame({
        "customer_id": data.customer_id.values,
        "expected_purchases": exp_purch.values,
        "p_alive": p_alive.values,
        "expected_spend_net": spend.values,
    })
    nonpos = (data.frequency.values > 0) & (data.monetary_value.values <= 0)
    res.loc[nonpos, "expected_spend_net"] = 0.0
    res["predicted_net"] = res.expected_purchases * res.expected_spend_net
    return res


def params(model) -> dict:
    post = model.fit_result
    return {k: float(post[k].mean()) for k in post.data_vars}
