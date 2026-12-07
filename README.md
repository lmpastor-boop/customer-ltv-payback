# customer-ltv-payback

Backtested 12-month customer LTV model and CAC payback grid on UCI Online Retail II.

**Currency: US dollars throughout.** The source prices are in pounds sterling. They are converted once, at the
start of the dbt pipeline (`stg_transactions_flagged.unit_price` = source price x `usd_per_gbp`), at one fixed rate
of **$1.575 per £**: the mean of the 2010 and 2011 annual averages (1.5452 and 1.6043) of FRED series
[AEXUSUK](https://fred.stlouisfed.org/series/AEXUSUK), the years the data covers. Every table, model, chart and check
downstream is in USD. Segment cutoffs chosen in pounds are converted at the same rate (£300 / £1,000 / £2,000 =
$472.50 / $1,575 / $3,150), so every customer stays in the same segment (checked). The rate lives in
`scripts/currency.py` and `dbt/dbt_project.yml`; `independent_checks.py` checks they match. (Decided by Larry, 7 Dec 2026.)
Status: **steps 1 to 6 first version** (cleaning, cohorts, survival, BG/NBD + Gamma-Gamma LTV, backtest,
CAC payback grid), plus the memo and "where it breaks" (step 7).

**Read first:** [What we can afford to pay for a customer](memo/what_to_pay_for_a_customer.md) (one-page memo for a
marketing leader) and [Where it breaks](memo/where_it_breaks.md) (limits of the model and grid).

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

| # | Rule | Rows removed | Rows left | Standalone | Revenue removed ($) |
|---|---|---:|---:|---:|---:|
| 1 | Sheet overlap: the two Excel sheets both contain 1-9 Dec 2010; drop the sheet-1 copy | 22,523 | 1,044,848 | 22,523 | 594,544 |
| 2 | Cancelled invoices (start with "C") | 19,165 | 1,025,683 | 19,494 | -2,307,853 |
| 3 | Negative or zero quantity (non-cancelled) | 3,393 | 1,022,290 | 22,950 | 0 |
| 4 | Missing customer ID | 231,175 | 791,115 | 243,007 (22.8%) | 4,636,035 |
| 5 | Postage and fees (seed list: postage, carriage, fees, manual adjustments, tests, vouchers) | 2,848 | 788,267 | 5,913 | 482,911 |
| 6 | Unit price <= 0 | 61 | 788,206 | 6,207 | 0 |
| 7 | Exact duplicate lines within a sheet | 11,610 | **776,596** | 11,812 | 88,764 |

Result: **776,596** clean lines, **36,594** orders, **5,852** customers (4,234 bought more than once),
**$26.88M** gross revenue, **$25.81M** net of returns. 5,016 customers ordered in the calibration window (to 2011-06-30).

### Decisions to confirm (marked GUESS in code)

- **Sheet overlap.** Not in the plan. The UCI file's two sheets overlap for 1-9 Dec 2010; stacking them
  double-counts 22,523 rows. A test proves every overlap row has an identical copy in sheet 2.
- **Cancellations are netted as returns (confirmed by Larry, 2026-12-07).** Cancellation lines never count as
  orders, but product returns are subtracted from the customer's spend in the month of the cancellation.
  A return is netted only when the same customer bought the same stock code at or before the cancellation
  (`fct_return_lines.return_status`):

  | Status | Lines | Value ($) | What happens |
  |---|---:|---:|---|
  | netted | 16,057 | 1,071,581 | Subtracted (2,319 customers) |
  | unmatched | 1,530 | 46,653 | Not subtracted: the item was bought before Dec 2009 or not in the data |
  | postage_and_fees | 804 | 590,367 | Not subtracted: manual credits, fees, postage refunds (purchases side excludes these too) |
  | missing_customer_id | 719 | 594,439 | Not subtracted: no customer to net against |
  | sheet_overlap | 329 | 96,649 | Not subtracted: duplicate copy from the sheet overlap |
  | exact_duplicate | 55 | 4,814 | Not subtracted: duplicate line |

  Net revenue = $26.88M - $1.07M = $25.81M (4.0% lower). Wholesale customers account for $547k of the
  $1.07M returned. No customer ends below zero net revenue. Use `net_revenue`, `net_revenue_calibration`
  and `cumulative_net_revenue_per_customer` for LTV; order counts are unchanged.
- **Exact duplicates dropped (confirmed by Larry, 2026-12-07).** 11,610 lines are identical in every column
  (invoice, item, quantity, price, timestamp) to an earlier line on the same invoice. A real second unit
  would normally raise the quantity on one line, so these are treated as entry duplicates. This can't be
  proven from the data; the impact is $89k, 0.3% of revenue.
- **Postage and fees list** lives in `dbt/seeds/non_product_stock_codes.csv`. "DCGS..." codes (dotcom gift
  shop products) and "PADS" are kept as products.
- **Wholesale segment** = average order value >= $3,150 (= £2,000; about the 99th percentile, `wholesale_aov_threshold`
  var). That marks 54 customers who hold 18.9% of revenue. Customers are segmented, not dropped;
  `total_revenue_capped_p99` gives a capped alternative. `segment` uses all data and is for description
  only; `segment_calibration` uses only orders through 2011-06-30 and is the one to use in the backtest.
- **Acquisition tier (chosen segment, see memo/segment-rules.md)** = first-order value band: small < $473, mid $473-1,575,
  large $1,575-3,150, wholesale ≥ $3,150 (= £300 / £1k / £2k; `tier_*` and `wholesale_first_order_min` vars). Known at acquisition, so it is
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
- Cumulative net revenue per customer reaches about **$2,080 to $2,960 at month 12** for the 2010 quarterly cohorts,
  from about $680 to $820 in the first month. Returns are netted in the month they happen.
- The **Dec 2010 cohort** (76 customers) retains far worse than its neighbours; worth a look before the backtest.

Choices in the notebook, with a sensitivity table in `outputs/km_sensitivity.csv`:

- **Second purchase = an order on a later calendar day (DECIDED by Larry, 7 Dec 2026; matches the daily BG/NBD grain).** 290 customers placed a second invoice the same day as
  their first; counting those moves 90-day repeat from 42.1% to 44.5% and the median from 126 to 116 days.
- **Dec 2009 cohort left out of the survival curve** (left-censored; DECIDED by Larry, 7 Dec 2026). Including it gives 45.0% by 90 days.
- No second purchase by 9 Dec 2011 = censored. Dec 2011 heatmap cells are hatched because the month is partial.

## LTV model and backtest (steps 4-5)

`scripts/run_ltv_backtest.py` (helpers in `scripts/ltv_model.py`) reads the CSVs in `outputs/` and fits
PyMC-Marketing BG/NBD (purchases) and Gamma-Gamma (spend per purchase) by MCMC (4 chains x 1,000 draws;
max R-hat 1.005, min bulk ESS > 1,500, see `outputs/ltv_model_params.json`). `--map` gives a fast point-estimate run.

**Setup.** One transaction = one customer-day (repeat = later calendar day, as decided). Time unit = days.
Spend = NET value of each repeat day: each netted return is taken off the customer's latest purchase day on or
before it (GUESS), using only returns dated inside the fitting window. Segment = `acquisition_tier`
(first-order value), known at acquisition, so no leakage.

**Backtest.** Fit on 5,016 customers through 2011-06-30; predict net revenue for 1 Jul to 9 Dec 2011
(162 days, the last day in the data). Baseline "past average" = calibration net revenue per month since first
purchase (at least 1 month, GUESS) x 5.3 months.

| Customers | Actual ($k) | BG/NBD+GG ($k) | Error | Past avg ($k) | Error | MAE model | MAE past avg |
|---|---:|---:|---:|---:|---:|---:|---:|
| All 5,016 | 6,142 | 4,995 | -19% | 7,858 | +28% | $779 | $1,026 |
| Excl. wholesale | 4,893 | 4,251 | -13% | 6,635 | +36% | $668 | $900 |
| small (2,602) | 1,343 | 1,356 | +1% | 2,079 | +55% | $449 | $630 |
| mid (2,148) | 3,016 | 2,504 | -17% | 3,818 | +27% | $842 | $1,073 |
| large (195) | 534 | 391 | -27% | 738 | +38% | $1,659 | $2,594 |
| wholesale (71, indicative) | 1,248 | 744 | -40% | 1,223 | -2% | $8,517 | $9,849 |

- **Purchases are close: 6,779 predicted vs 7,133 actual (-5%).** The gap is a November surge (see
  `ltv_backtest_cumulative_purchases.png`: the model is ahead until day ~140, then actuals jump).
- **Spend is the bigger miss.** Net spend per purchase day in Jul-Dec 2011 was $861 vs $737 predicted; for the same
  customers it ran $740-820 in every earlier quarter. BG/NBD and Gamma-Gamma assume no seasonality or trend.
- **Ranking is good.** Top 20% by predicted value hold 76% of actual holdout revenue (past average: 74%). By decile
  (`ltv_backtest_deciles.csv/.png`) the model tracks actuals in deciles 2-10 and under-calls decile 1 ($5.8k vs $7.7k
  per customer); past average over-calls almost every decile.

**12-month LTV of a new customer by tier** (`ltv_12m_new_customer_by_tier.csv`). Refit on all data through
2011-12-09, leaving out the left-censored Dec 2009 cohort (GUESS: its long-standing customers look brand new to the
model and inflated new-customer purchases by 35-80%). Purchases: one BG/NBD per tier. Spend: one pooled Gamma-Gamma
(per-tier fits for large and wholesale had no finite mean), averaged over each tier's repeat customers.
LTV = first-day net value + expected repeat days in the next 365 days x expected net spend.

| Tier | First order | Repeat days (12m) | Spend/repeat | 12m LTV (net) | 2010 cohorts actual | Model vs actual |
|---|---:|---:|---:|---:|---:|---:|
| small < $473 | $297 | 2.53 | $401 | $1,313 | $1,170 (1,701) | +12% |
| mid $473-1,575 | $768 | 3.49 | $631 | $2,971 | $2,609 (1,414) | +14% |
| large $1,575-3,150 | $2,133 | 4.42 | $1,154 | $7,233 | $5,833 (127) | +24% |
| wholesale >= $3,150 | $7,775 | 6.79 | $2,776 | $26,622 | $25,622 (46) | +4% (indicative) |

The 2010 comparison is in-sample (those customers are in the fit), so it is a sanity check, not validation. Spend
matches the 2010 cohorts within 3% for small to large; the model's repeat-purchase count is 16-43% too high, and
BG/NBD, MBG/NBD and Pareto/NBD all gave the same counts.

**Scaled LTV (used for the CAC grid; DECIDED by Larry, 7 Dec 2026).** The model's repeat purchases are multiplied by
one pooled factor, **0.829** = actual / model repeat purchase days for the 2010 cohorts, weighted by tier size. This
keeps the model's tier shape and removes its overcount. Scaled 12-month net LTV: small **$1,139**, mid **$2,595**,
large **$6,362**, wholesale **$23,403** (indicative); vs 2010 actuals -3%, -1%, +9%, -9%.
(These are about 1% below a straight x1.575 of the earlier GBP run: the models are now fitted on USD values, and
PyMC-Marketing's default priors are not exactly scale-free.)
Month-by-month values: `ltv_new_customer_curve_by_tier.csv`.

**Caveat.** The holdout is 162 days but the target is 12 months, so the 12-month figure itself is not directly
validated by the backtest. Revenue, not margin: unit economics come later.

## CAC payback grid (step 6)

How much can you pay to acquire a customer, and how fast does it pay back? All figures in US dollars.

![CAC payback grid: months to pay back CAC by first-order tier, margin and CAC](outputs/charts/cac_payback_grid.png)

Each cell is the number of months after the first order until cumulative gross margin covers the CAC
(0 = the first order alone pays it back; gray ">12" = not within 12 months). Outlined cells meet the 3:1
12-month LTV:CAC target. Wholesale (*) is fitted on 61 customers: indicative only.

**Maximum CAC at 3:1 LTV:CAC** (12-month LTV in gross margin / 3), with months to pay back at that CAC:

| First-order tier | 30% margin | 40% margin | 50% margin | Payback at max CAC |
|---|---:|---:|---:|---:|
| Small (< $473) | $114 | $152 | $190 | 2 months |
| Mid ($473-1,575) | $259 | $346 | $432 | 1 month |
| Large ($1,575-3,150) | $636 | $848 | $1,060 | 0 (first order) |
| Wholesale (>= $3,150)* | $2,340 | $3,120 | $3,901 | 1 month |

**Payback months by CAC, 40% margin** (30% and 50% are in the chart and `outputs/cac_payback_grid.csv`):

| Tier | $50 | $100 | $150 | $200 | $300 | $400 | $500 | $750 | $1,000 | $1,500 | $2,000 | $3,000 | $5,000 | $7,500 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Small | 0 | 0 | 1 | 3 | 7 | 10 | >12 | >12 | >12 | >12 | >12 | >12 | >12 | >12 |
| Mid | 0 | 0 | 0 | 0 | 0 | 2 | 3 | 8 | 12 | >12 | >12 | >12 | >12 | >12 |
| Large | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 5 | 8 | >12 | >12 | >12 |
| Wholesale* | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 9 |

**Full summary by tier and margin** (`outputs/cac_max_by_tier.csv`):

| Tier | Margin | 12m LTV (contribution) | Max CAC at 3:1 | Max CAC, 6-month payback | Max CAC, 12-month payback |
|---|---:|---:|---:|---:|---:|
| small < $473 | 30 / 40 / 50% | $342 / $456 / $570 | $114 / $152 / $190 | $223 / $297 / $372 | $342 / $456 / $570 |
| mid $473-1,575 | 30 / 40 / 50% | $778 / $1,038 / $1,297 | $259 / $346 / $432 | $516 / $688 / $860 | $778 / $1,038 / $1,297 |
| large $1,575-3,150 | 30 / 40 / 50% | $1,908 / $2,545 / $3,181 | $636 / $848 / $1,060 | $1,315 / $1,753 / $2,192 | $1,908 / $2,545 / $3,181 |
| wholesale >= $3,150* | 30 / 40 / 50% | $7,021 / $9,361 / $11,702 | $2,340 / $3,120 / $3,901 | $4,827 / $6,436 / $8,045 | $7,021 / $9,361 / $11,702 |

How it is built: `scripts/cac_payback_grid.py` reads the scaled month-by-month value of a new customer per tier
(`outputs/ltv_new_customer_curve_by_tier.csv`, BG/NBD + Gamma-Gamma with repeat purchases scaled to the 2010
cohorts). Contribution = gross margin x net revenue. Month k = k x 365/12 days after the first order. Payback beyond
12 months is shown as ">12" because the model is only scaled and checked to 12 months.
`validation/check_cac_grid.py` recomputes every cell independently.

- **At the 3:1 limit, payback is fast:** 0-2 months for every tier and margin. The first order alone covers the
  3:1 CAC for large and almost all of it for wholesale, and most of it for small and mid, so the 3:1 rule binds
  well before payback does.
- **Tier is only known after the first order.** A channel's bid should use the blended LTV of the tier mix it
  brings in, not a single tier's row (GUESS: per-channel tier mix is not in this dataset).
- Revenue is net of returns but not of postage, fulfilment or retention marketing costs; margin is the plan's
  assumed 30/40/50%, not a measured figure.

## Where it breaks (step 7)

Full list, with the direction of each bias and what would fix it: [memo/where_it_breaks.md](memo/where_it_breaks.md).
The ones that matter most:

- **No seasonality.** The model assumes steady buying; it missed the November surge and came in 19% under the
  Jul-Dec 2011 holdout. Only 5.3 of the 12 months are tested out of sample.
- **One pooled repeat-scaling factor (0.829)** for all tiers; per-tier ratios run 0.70 to 0.86, so large is
  about 9% generous and wholesale about 9% cautious.
- **Wholesale is indicative** (61 customers in the fit, -40% in the backtest).
- **No real CAC, margin or channel data.** Margins are assumed, costs beyond returns are ignored, and nothing
  shows what marketing caused; an incrementality test is the missing piece.
- **Data choices:** returns netted only when matched to an earlier purchase; Dec 2009 cohort excluded; guest
  checkouts (21.7% of raw rows) dropped; one fixed exchange rate ($1.575 per £, about 2% either way).
- **One UK retailer, 2009 to 2011.** The method transfers; the dollar ceilings do not.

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
  (within 0.8%) and recomputes all 192 grid cells and 12 summary rows with plain loops (exact match).

Built AI-first with Claude Code; the key figures above were re-checked with the independent pandas script.
