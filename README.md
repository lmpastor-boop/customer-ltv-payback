# customer-ltv-payback

Backtested 12-month customer LTV model and CAC payback grid on UCI Online Retail II.
Status: **steps 1 to 6 first version** (cleaning, cohorts, survival, BG/NBD + Gamma-Gamma LTV, backtest,
CAC payback grid). Still to come: "where it breaks".

## Run it

```bash
pip install -r requirements.txt
./run_pipeline.sh   # load raw -> dbt build (models + 55 tests) -> pandas re-check -> CSV exports
```

## Get the data

The raw data is not in this repo (it is ~45 MB and `.gitignore` excludes it). Download
**UCI Online Retail II** from https://archive.ics.uci.edu/dataset/502/online+retail+ii,
unzip `online+retail+ii.zip`, and put `online_retail_II.xlsx` in `data/raw/`:

```bash
mkdir -p data/raw
curl -L -o data/raw/online+retail+ii.zip https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip
unzip data/raw/online+retail+ii.zip -d data/raw/
```

The DuckDB warehouse (`data/warehouse.duckdb`) is built by the pipeline and is not committed either.
`scripts/load_raw.py` checks the row count (1,067,371) and prefers the Excel file when present.

The `onlineretail2` R package mirror (https://github.com/allanvc/onlineretail2, `onlineretail2.rda`)
also works as a fallback. On 2026-12-07 both sources were run through the full pipeline and gave
identical results: same waterfall counts, orders, customers and cohort cells. The only raw difference
is that the mirror strips trailing spaces from 213,035 descriptions and one stock code; staging trims
those fields, so nothing downstream changes.

## Models (dbt + DuckDB)

| Model | Grain | What it is |
|---|---|---|
| `stg_transactions_flagged` | raw line | Every raw row, typed, with one flag per exclusion rule and the first rule that removes it |
| `stg_transactions` | clean line | Product purchase lines from identified customers |
| `fct_orders` | invoice | Order revenue, units, order number per customer, days since previous order, calibration flag (through 2011-06-30) |
| `fct_return_lines` | cancellation line | Every cancellation line with its netting status and return value |
| `dim_customers` | customer | First/last order, cohort month, orders, gross revenue, returns, net revenue, capped revenue, segment, calibration-period summaries |
| `cohort_retention` | cohort month x months since first purchase | Cohort size, active customers, retention rate, gross revenue, returns, net revenue, cumulative gross and net revenue per customer (zero-filled) |
| `exclusion_waterfall` | rule | Rows and revenue removed by each rule |

## Cleaning rules and row counts

Raw: **1,067,371** rows. Rules run in this order; each row is counted once, under the first rule it hits.
"Standalone" is how many rows the rule matches on its own (rules overlap).

| # | Rule | Rows removed | Rows left | Standalone | Revenue removed (£) |
|---|---|---:|---:|---:|---:|
| 1 | Sheet overlap: the two Excel sheets both contain 1-9 Dec 2010; drop the sheet-1 copy | 22,523 | 1,044,848 | 22,523 | 377,488 |
| 2 | Cancelled invoices (start with "C") | 19,165 | 1,025,683 | 19,494 | -1,465,304 |
| 3 | Negative or zero quantity (non-cancelled) | 3,393 | 1,022,290 | 22,950 | 0 |
| 4 | Missing customer ID | 231,175 | 791,115 | 243,007 (22.8%) | 2,943,515 |
| 5 | Postage and fees (seed list: postage, carriage, fees, manual adjustments, tests, vouchers) | 2,848 | 788,267 | 5,913 | 306,610 |
| 6 | Unit price <= 0 | 61 | 788,206 | 6,207 | 0 |
| 7 | Exact duplicate lines within a sheet | 11,610 | **776,596** | 11,812 | 56,358 |

Result: **776,596** clean lines, **36,594** orders, **5,852** customers (4,234 bought more than once),
**£17.07M** gross revenue, **£16.39M** net of returns. 5,016 customers ordered in the calibration window (to 2011-06-30).

### Decisions to confirm (marked GUESS in code)

- **Sheet overlap.** Not in the plan. The UCI file's two sheets overlap for 1-9 Dec 2010; stacking them
  double-counts 22,523 rows. A test proves every overlap row has an identical copy in sheet 2.
- **Cancellations are netted as returns (confirmed by Larry, 2026-12-07).** Cancellation lines never count as
  orders, but product returns are subtracted from the customer's spend in the month of the cancellation.
  A return is netted only when the same customer bought the same stock code at or before the cancellation
  (`fct_return_lines.return_status`):

  | Status | Lines | Value (£) | What happens |
  |---|---:|---:|---|
  | netted | 16,057 | 680,369 | Subtracted (2,319 customers) |
  | unmatched | 1,530 | 29,621 | Not subtracted: the item was bought before Dec 2009 or not in the data |
  | postage_and_fees | 804 | 374,836 | Not subtracted: manual credits, fees, postage refunds (purchases side excludes these too) |
  | missing_customer_id | 719 | 377,422 | Not subtracted: no customer to net against |
  | sheet_overlap | 329 | 61,364 | Not subtracted: duplicate copy from the sheet overlap |
  | exact_duplicate | 55 | 3,056 | Not subtracted: duplicate line |

  Net revenue = £17.07M - £0.68M = £16.39M (4.0% lower). Wholesale customers account for £347k of the
  £680k returned. No customer ends below zero net revenue. Use `net_revenue`, `net_revenue_calibration`
  and `cumulative_net_revenue_per_customer` for LTV; order counts are unchanged.
- **Exact duplicates dropped (confirmed by Larry, 2026-12-07).** 11,610 lines are identical in every column
  (invoice, item, quantity, price, timestamp) to an earlier line on the same invoice. A real second unit
  would normally raise the quantity on one line, so these are treated as entry duplicates. This can't be
  proven from the data; the impact is £56k, 0.3% of revenue.
- **Postage and fees list** lives in `dbt/seeds/non_product_stock_codes.csv`. "DCGS..." codes (dotcom gift
  shop products) and "PADS" are kept as products.
- **Wholesale segment** = average order value >= £2,000 (about the 99th percentile, `wholesale_aov_threshold`
  var). That marks 54 customers who hold 18.9% of revenue. Customers are segmented, not dropped;
  `total_revenue_capped_p99` gives a capped alternative. `segment` uses all data and is for description
  only; `segment_calibration` uses only orders through 2011-06-30 and is the one to use in the backtest.
- **Acquisition tier (chosen segment, see memo/segment-rules.md)** = first-order value band: small < £300, mid £300-1k,
  large £1k-2k, wholesale ≥ £2k (`tier_*` and `wholesale_first_order_min` vars). Known at acquisition, so it is
  the segment for the CAC payback grid and LTV backtest.
- **Dec 2009 cohort is left-censored** (includes customers who bought before the data starts) and Dec 2011
  is a partial month (to the 9th). Both are flagged in `cohort_retention`.
- **Multi-timestamp invoices.** 83 invoices have two timestamps a minute apart; the order takes the earliest.
- **Customer country** = the country on most of the customer's orders (13 customers have more than one).

## Cohorts and survival (notebook 01)

`notebooks/01_cohorts_survival.ipynb` reads the CSVs in `outputs/`. Charts go to `outputs/charts/`, tables to `outputs/`.

| Chart | What it shows |
|---|---|
| `cohort_retention_heatmap.png` | Share of each monthly cohort with at least one order in month 1 to 24 after first purchase |
| `cumulative_net_revenue_per_customer.png` | Cumulative net revenue per customer by first-purchase quarter, 2010 Q1 to 2011 Q2 |
| `km_time_to_second_purchase.png` | Kaplan-Meier (lifelines) share of new customers who made a second purchase, by days since the first |
| `km_time_to_second_purchase_by_segment.png` | Same, retail vs wholesale (only 40 wholesale customers, so descriptive only) |

Findings (cohorts Jan 2010 onward, first version):

- About **21%** of a cohort orders again in month 1, and about **18%** are still ordering in any given month 6 to 12
  months later (customer-weighted, complete months only). The curve flattens fast instead of decaying.
- **42%** of new customers make a second purchase within 90 days and **70%** within a year (95% CI 69% to 72%);
  the median is **126 days**. 4,901 customers, 1,588 censored.
- Cumulative net revenue per customer reaches about **£1,320 to £1,880 at month 12** for the 2010 quarterly cohorts,
  from about £430 to £520 in the first month. Returns are netted in the month they happen.
- The **Dec 2010 cohort** (76 customers) retains far worse than its neighbours; worth a look before the backtest.

Choices in the notebook, with a sensitivity table in `outputs/km_sensitivity.csv`:

- **Second purchase = an order on a later calendar day (DECIDED by Larry, 7 Dec 2026; matches the daily BG/NBD grain).** 290 customers placed a second invoice the same day as
  their first; counting those moves 90-day repeat from 42.1% to 44.5% and the median from 126 to 116 days.
- **Dec 2009 cohort left out of the survival curve** (left-censored; DECIDED by Larry, 7 Dec 2026). Including it gives 45.0% by 90 days.
- No second purchase by 9 Dec 2011 = censored. Dec 2011 heatmap cells are hatched because the month is partial.

## LTV model and backtest (steps 4-5)

`scripts/run_ltv_backtest.py` (helpers in `scripts/ltv_model.py`) reads the CSVs in `outputs/` and fits
PyMC-Marketing BG/NBD (purchases) and Gamma-Gamma (spend per purchase) by MCMC (4 chains x 1,000 draws;
max R-hat 1.004, min bulk ESS > 1,100, see `outputs/ltv_model_params.json`). `--map` gives a fast point-estimate run.

**Setup.** One transaction = one customer-day (repeat = later calendar day, as decided). Time unit = days.
Spend = NET value of each repeat day: each netted return is taken off the customer's latest purchase day on or
before it (GUESS), using only returns dated inside the fitting window. Segment = `acquisition_tier`
(first-order value), known at acquisition, so no leakage.

**Backtest.** Fit on 5,016 customers through 2011-06-30; predict net revenue for 1 Jul to 9 Dec 2011
(162 days, the last day in the data). Baseline "past average" = calibration net revenue per month since first
purchase (at least 1 month, GUESS) x 5.3 months.

| Customers | Actual (£k) | BG/NBD+GG (£k) | Error | Past avg (£k) | Error | MAE model | MAE past avg |
|---|---:|---:|---:|---:|---:|---:|---:|
| All 5,016 | 3,899 | 3,165 | -19% | 4,989 | +28% | £494 | £652 |
| Excl. wholesale | 3,107 | 2,694 | -13% | 4,213 | +36% | £423 | £571 |
| small (2,602) | 853 | 862 | +1% | 1,320 | +55% | £285 | £400 |
| mid (2,148) | 1,915 | 1,586 | -17% | 2,424 | +27% | £534 | £681 |
| large (195) | 339 | 247 | -27% | 468 | +38% | £1,053 | £1,647 |
| wholesale (71, indicative) | 792 | 470 | -41% | 777 | -2% | £5,420 | £6,253 |

- **Purchases are close: 6,779 predicted vs 7,133 actual (-5%).** The gap is a November surge (see
  `ltv_backtest_cumulative_purchases.png`: the model is ahead until day ~140, then actuals jump).
- **Spend is the bigger miss.** Net spend per purchase day in Jul-Dec 2011 was £547 vs £467 predicted; for the same
  customers it ran £470-520 in every earlier quarter. BG/NBD and Gamma-Gamma assume no seasonality or trend.
- **Ranking is good.** Top 20% by predicted value hold 76% of actual holdout revenue (past average: 74%). By decile
  (`ltv_backtest_deciles.csv/.png`) the model tracks actuals in deciles 2-10 and under-calls decile 1 (£3.6k vs £4.9k
  per customer); past average over-calls almost every decile.

**12-month LTV of a new customer by tier** (`ltv_12m_new_customer_by_tier.csv`). Refit on all data through
2011-12-09, leaving out the left-censored Dec 2009 cohort (GUESS: its long-standing customers look brand new to the
model and inflated new-customer purchases by 35-80%). Purchases: one BG/NBD per tier. Spend: one pooled Gamma-Gamma
(per-tier fits for large and wholesale had no finite mean), averaged over each tier's repeat customers.
LTV = first-day net value + expected repeat days in the next 365 days x expected net spend.

| Tier | First order | Repeat days (12m) | Spend/repeat | 12m LTV (net) | 2010 cohorts actual | Model vs actual |
|---|---:|---:|---:|---:|---:|---:|
| small < £300 | £188 | 2.53 | £258 | £843 | £743 (1,701) | +14% |
| mid £300-1k | £488 | 3.49 | £400 | £1,885 | £1,657 (1,414) | +14% |
| large £1k-2k | £1,354 | 4.42 | £721 | £4,542 | £3,704 (127) | +23% |
| wholesale >= £2k | £4,937 | 6.77 | £1,733 | £16,668 | £16,268 (46) | +2% (indicative) |

The 2010 comparison is in-sample (those customers are in the fit), so it is a sanity check, not validation. Spend
matches the 2010 cohorts within 4% for small to large; the model's repeat-purchase count is 16-43% too high, and
BG/NBD, MBG/NBD and Pareto/NBD all gave the same counts.

**Scaled LTV (used for the CAC grid; DECIDED by Larry, 7 Dec 2026).** The model's repeat purchases are multiplied by
one pooled factor, **0.829** = actual / model repeat purchase days for the 2010 cohorts, weighted by tier size. This
keeps the model's tier shape and removes its overcount. Scaled 12-month net LTV: small **£731**, mid **£1,646**,
large **£3,997**, wholesale **£14,661** (indicative); vs 2010 actuals -2%, -1%, +8%, -10%.
Month-by-month values: `ltv_new_customer_curve_by_tier.csv`.

**Caveat.** The holdout is 162 days but the target is 12 months, so the 12-month figure itself is not directly
validated by the backtest. Revenue, not margin: unit economics come later.

## CAC payback grid (step 6)

`scripts/cac_payback_grid.py` -> `outputs/cac_payback_grid.csv` (every tier x margin x CAC cell),
`outputs/cac_max_by_tier.csv` (summary) and `outputs/charts/cac_payback_grid.png`.
Contribution = gross margin x net revenue. Payback month = first month after the first order (month k = k x 365/12
days; 0 = the first order itself) when cumulative contribution covers CAC; ">12" if not within 12 months, since the
model is only scaled and checked to 12 months.

| Tier | Margin | 12m LTV (contribution) | Max CAC at 3:1 | Max CAC, 6-month payback | Max CAC, 12-month payback |
|---|---:|---:|---:|---:|---:|
| small < £300 | 30 / 40 / 50% | £219 / £293 / £366 | £73 / £97 / £122 | £143 / £190 / £238 | £219 / £293 / £366 |
| mid £300-1k | 30 / 40 / 50% | £494 / £658 / £823 | £165 / £219 / £274 | £327 / £436 / £545 | £494 / £658 / £823 |
| large £1k-2k | 30 / 40 / 50% | £1,199 / £1,599 / £1,998 | £400 / £533 / £666 | £828 / £1,104 / £1,380 | £1,199 / £1,599 / £1,998 |
| wholesale >= £2k* | 30 / 40 / 50% | £4,398 / £5,864 / £7,330 | £1,466 / £1,955 / £2,443 | £3,034 / £4,045 / £5,056 | £4,398 / £5,864 / £7,330 |

*Wholesale: 61 customers in the fit, indicative only.

- **At the 3:1 limit, payback is fast:** 0-2 months for every tier and margin. The first order alone covers the
  3:1 CAC for large and wholesale, and most of it for small and mid, so the 3:1 rule binds well before payback does.
- **Tier is only known after the first order.** A channel's bid should use the blended LTV of the tier mix it
  brings in, not a single tier's row (GUESS: per-channel tier mix is not in this dataset).
- Revenue is net of returns but not of postage, fulfilment or retention marketing costs; margin is the plan's
  assumed 30/40/50%, not a measured figure.

## Tests and checks

- `dbt build`: 55 data tests (keys, not-null, accepted values, relationships, row-level rules, and
  singular tests that reconcile the waterfall, raw row count, revenue from lines to cohorts, cohort sizes,
  and the sheet overlap).
- `validation/independent_checks.py`: re-applies the rules in pandas straight from the source file and
  matches every waterfall count, clean lines, revenue, netted and unmatched returns, net revenue, orders, customers, repeat buyers and all 325 cohort
  retention cells against dbt (max difference 0).
- `validation/check_cohorts_survival.py`: rebuilds orders and matched returns from the source file in pandas, then
  re-checks all 325 retention cells (zero cells included), gross and net cumulative revenue per customer per cell,
  and the Kaplan-Meier curve with a hand-written product-limit estimator (no lifelines). All match.
- `validation/check_ltv_backtest.py`: rebuilds orders and returns from the source file in pandas, then re-checks every
  calibration summary (frequency, recency, T, net repeat value), holdout actuals, the baseline, total error, MAE,
  top-20% capture and decile sums (all exact), plus BG/NBD and Gamma-Gamma predictions from the closed-form formulas
  with scipy (within 1% of the model; 2.5% for the 61-customer wholesale fit), the 2010-cohort actuals and the 0.829 scale.
- `validation/check_cac_grid.py`: rebuilds each tier's month-by-month value curve from the closed-form BG/NBD formula
  (within 0.6%) and recomputes all 180 grid cells and 12 summary rows with plain loops (exact match).

Built AI-first with Claude Code; the key figures above were re-checked with the independent pandas script.
