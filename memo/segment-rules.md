# Wholesale cutoff and segment rules (v1, chosen 2026-12-07)

Status: **chosen by Larry on 2026-12-07: first-order tiers, wholesale at £2k+.** Items marked GUESS are judgment calls, not findings.

## Recommendation in one paragraph

Segment customers by the value of their **first order**, in four tiers: Small (< £300), Mid (£300 to £1,000),
Large (£1,000 to £2,000) and Wholesale (£2,000 and up). The first order is the only thing a marketer knows when
deciding what to pay for a customer, so a CAC grid built on it is usable on day one and cannot leak the future
into the backtest. Wholesale is kept as its own row of the grid rather than dropped. The existing lifetime-AOV
flag (`segment`) stays for description only.

## Evidence

Window: customers first seen Jan 1 to Dec 9, 2010 (n = 3,333), so every one has a full 12 months of follow-up
before the data ends. Dec 2009 is excluded because it is the first month of data and mixes in older customers.
"12-month revenue" includes the first order.

| Tier (first order) | Customers | Share | Mean 12m rev | Median 12m rev | Repeat in 12m | Share of 12m rev |
|---|---|---|---|---|---|---|
| Small < £300 | 1,732 | 52.0% | £797 | £389 | 65% | 27.4% |
| Mid £300–1k | 1,427 | 42.8% | £1,677 | £1,130 | 77% | 47.5% |
| Large £1k–2k | 128 | 3.8% | £3,737 | £2,793 | 82% | 9.5% |
| Wholesale £2k+ | 46 | 1.4% | £17,127 | £8,412 | 80% | 15.6% |

**Net of returns** (returns netted per the cleaning thread, 12-month window): Small £735 mean / £383 median
(7.8% returned), Mid £1,647 / £1,118 (1.8%), Large £3,677 / £2,753 (1.6%), Wholesale £16,227 / £7,744 (5.3%).
Spearman 0.62; the £2k jump holds (£4,179 to £13,031 mean). Conclusions below are unchanged on a net basis.

1. **First-order value predicts 12-month value well.** Spearman rank correlation 0.63. Every tier step raises
   both mean and median, and customers end up spending about 2.1 to 2.5 times their first order in all tiers.
2. **There is a real jump at £2,000.** Mean 12-month revenue climbs smoothly to £4,246 for first orders of
   £1,500–2,000, then jumps to £13,687 for £2,000–3,000 (median £3,264 to £6,782). Above £2,000 the mean is
   twice the median, which is the "few huge accounts distort averages" problem the plan names.
3. **Wholesale is also visible in units.** 37 of the 46 Wholesale-tier customers bought 1,000+ units in their
   first order, against 1 of 1,732 Small customers. This backs the £ cutoff with a quantity signal.
4. **Lifetime AOV has no natural break.** Customer AOV is a smooth log-normal curve (median £278, p99 £1,907),
   so the current £2,000 AOV cutoff is a percentile pick, not a visible gap.
5. **Country does not separate value once order size is known.** Within each first-order band, UK and
   international customers have similar 12-month revenue. International is only 8.5% of customers (283),
   too thin to be its own grid row. GUESS: keep country as a filter in the dashboard, not a grid segment.

Full population (all 5,852 customers): Small 3,017, Mid 2,524, Large 231, Wholesale 80. In the backtest
calibration period (first order by 2011-06-30): Small 2,602, Mid 2,148, Large 195, Wholesale 71.

## Wholesale cutoff options

| Option | Rule | Customers | Known at acquisition? | Pros | Cons |
|---|---|---|---|---|---|
| **A (recommended)** | First order ≥ £2,000 | 80 | Yes | No leakage; matches the visible £2k jump; usable in a CAC grid | Misses accounts that start small then grow (only 22 of the 26 lifetime-AOV wholesale in the 2010 window are caught) |
| B (current pipeline) | Lifetime AOV ≥ £2,000 | 54 | No | Captures "always big" accounts | Uses future orders, so it leaks in a backtest; can't be applied to a new customer |
| C | Calibration-period AOV ≥ £2,000 | (pipeline `segment_calibration`) | Partly | Safe for the backtest | Still not known at first order; tier can change as orders arrive |
| D | First order ≥ 1,000 units | ~ similar set | Yes | Matches how a wholesaler thinks (case quantities) | Units mix cheap and dear items; £ is what the CAC grid needs |

Threshold sensitivity: lowering to £1,000 would put 311 customers (5.3%) in Wholesale and blur it with the
Large tier, which behaves like a scaled-up Mid tier (82% repeat, median £2,793). Raising to £5,000 leaves 8
customers in the 2010 window, too few to report.

## Trade-offs to know

- **Small samples at the top.** Wholesale has 46 customers in the 12-month window and 71 in calibration. A
  payback number for that row will be noisy; GUESS: show it with an interval or as "indicative".
- **Segment vs cap.** The plan says "segment or cap". This proposal segments. The p99 cap
  (`total_revenue_capped_p99`) remains as a sensitivity check for the blended number.
- **Season mix.** Q1 2010 acquisitions spent £1,951 in 12 months vs £1,022 for Q4. That is a cohort effect, not a
  segment, and is already handled by the cohort dimension.
- **Mid is wide.** £300–600 (mean £1,441) and £600–1k (mean £2,488) differ. Splitting gives five tiers; GUESS:
  four reads better in a grid for a marketing leader.

## What changed in the pipeline

- `dbt_project.yml`: new vars `tier_small_max` (300), `tier_mid_max` (1000), `wholesale_first_order_min` (2000).
- `dim_customers`: new columns `acquisition_tier` (small/mid/large/wholesale) and `is_wholesale_at_acquisition`.
  Old `segment` and `segment_calibration` untouched.
- Tests: not-null and accepted-values on `acquisition_tier`; `validation/independent_checks.py` recounts each
  tier in pandas. All 65 dbt tests (after the returns-netting update) and all independent checks pass; `outputs/` CSVs refreshed.
