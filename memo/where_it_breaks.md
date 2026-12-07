# Where it breaks

What the LTV model and CAC grid cannot tell you, roughly in order of how much it matters. Each item says which
way it pushes the numbers and what would fix it. Companion to the memo
[what_to_pay_for_a_customer.md](what_to_pay_for_a_customer.md). All money in US dollars.

## 1. No seasonality: it misses the Q4 surge

BG/NBD and Gamma-Gamma assume a customer's buying rate and basket size are constant over time. This retailer
sells gifts and peaks before Christmas. In the July to December 2011 holdout the model came in **19% under**
actual revenue (13% under excluding wholesale). Purchases were only 5% under, and the model was *ahead* of
actuals until late November (about day 145), then actuals jumped. Spend per purchase day was $861 against $737
predicted, while the same customers had spent $740 to $820 per day in every earlier quarter.

- **Effect:** value is understated for customers active in Q4 and likely overstated in quiet months. The
  12-month figure averages across a full year, so it is less exposed than any single quarter.
- **Fix:** add time-varying covariates (month of year) or a seasonal multiplier fitted on 2010, and backtest
  across more than one season.

## 2. The 12-month number is only partly validated

The holdout is 162 days (1 July to 9 December 2011, when the data ends), so the backtest checks 5.3 months, not
12. The 12-month values were checked against 2010's new customers, but those customers are also in the fit,
so that comparison is a sanity check, not an out-of-sample test.

## 3. One pooled scaling factor for repeat purchases

The model over-counts repeat purchases for new customers by 16% to 43% compared with the 2010 cohorts (BG/NBD,
MBG/NBD and Pareto/NBD all gave the same counts). The grid multiplies every tier's repeat purchases by one
pooled factor, **0.829**. Tier by tier the ratio is 0.86 (small), 0.82 (mid), 0.70 (large) and 0.74 (wholesale),
which is why the scaled values still sit at +9% for large and -9% for wholesale against 2010 actuals.

- **Effect:** the large tier's ceiling is probably about 9% too generous; wholesale's slightly too cautious.
- **Fix:** per-tier factors once there is a second year of cohorts to calibrate them out of sample.

## 4. The wholesale tier is indicative only

Wholesale (first order $3,150 and up) has 61 customers in the 12-month fit, 46 in the 2010 comparison and 71 in
the backtest. Its backtest error was -40%, a per-tier Gamma-Gamma had no finite mean (so spend uses the pooled
fit, $2,776 per repeat day against $3,560 observed in 2010), and a few accounts drive the average (mean 12-month
revenue is about twice the median). Its $3,120 ceiling at 40% margin is a direction, not a bid.

## 5. No real CAC, margin or channel data

The dataset has orders only. CAC values are a scenario grid; margins are the plan's assumed 30/40/50%, applied
to net revenue. Contribution ignores postage, fulfilment, payment fees and retention marketing. There is no
channel, campaign or attribution data, so the model cannot say which customers marketing *caused*: some would
have bought anyway, and paying full LTV/3 for them overpays.

- **Fix:** measured contribution margin; channel tags on first orders; an incrementality test (geo or audience
  holdout) to get the share of acquired customers that are truly incremental, then multiply the ceilings by it.

## 6. Tier is only known after the first order

The grid is by first-order value, which a bidder does not know in advance. A channel's bid should use the
blended value of the tier mix it brings in (about $300 at 40% margin for the 2010 mix). Per-channel mix is not
in this data.

## 7. Point estimates, no uncertainty bands

The grid uses posterior mean parameters. MCMC converged (max R-hat 1.005), but the spread of the posterior is not
carried into the LTV values or the ceilings, so the grid shows no intervals. The memo's plus or minus 20% is a
judgment from the backtest and 2010 checks, not a computed interval.

## 8. Model assumptions that only partly hold

- **Customers leave silently** (BG/NBD). That fits non-contract retail; it would not fit subscriptions, where
  churn is observed.
- **Basket size is independent of how often someone buys** (Gamma-Gamma). Among the 3,399 repeat customers in the
  calibration window the correlation between repeat count and average repeat-day spend is 0.18 (rank
  correlation 0.25): weak, but not zero, so frequent buyers' value is slightly understated.
- **A repeat is a later calendar day.** Same-day second invoices (290 customers) are not repeats.

## 9. Returns handling

Returns are netted only when the same customer earlier bought the same stock code (16,057 lines, $1.07M,
4.0% of gross). Unmatched returns ($47k), fee and postage credits ($590k) and returns with no customer ID are not
netted. In the model each return is taken off the customer's latest purchase day on or before it (GUESS),
and only returns dated inside the fitting window count. Small
first-order customers return the most (7.8% of 12-month revenue, against about 2% for mid and large).

## 10. Cohort choices

- **Dec 2009 cohort excluded** from the new-customer fit and the survival curve. It is the first month of data and
  holds long-standing customers who look brand new; including it inflated new-customer purchases by 35% to 80%.
- **Dec 2010 cohort** (76 customers) retains far worse than its neighbours. Flagged, not investigated.
- **Guest checkouts are invisible.** 231,175 rows (21.7% of raw rows, $4.6M) have no customer ID and are dropped,
  so LTV describes identified customers only.

## 11. Fixed exchange rate and old dollars

All values use one rate, $1.575 per £ (mean of the 2010 and 2011 annual averages, FRED AEXUSUK). Actual annual
rates were 1.5452 and 1.6043, so dollar figures for a given month could be about 2% off either way. Ratios,
payback months and tier membership do not change. Values are 2009-2011 dollars, not adjusted for inflation.

## 12. One retailer, one place, one period

Online Retail II is one UK gift wholesaler-retailer, December 2009 to December 2011, many of whose customers are
small businesses buying in bulk. Order sizes, repeat rates and returns will differ for a consumer brand, another
country or today's market. The method transfers; the dollar ceilings do not.
