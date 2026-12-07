# What we can afford to pay for a new customer

*Memo for the marketing lead. All money in US dollars (pounds converted at a fixed $1.575 per £). Based on
5,852 customers of one UK online gift retailer, Dec 2009 to Dec 2011. Limits: [where_it_breaks.md](where_it_breaks.md).*

## The answer

Customers are grouped by the size of their **first order**, the one thing we know the day we acquire them.
At a 3:1 ratio of 12-month value (in gross margin) to acquisition cost, the most we should pay is:

| First order | 12-month net revenue | Max CAC, 30% margin | 40% margin | 50% margin | Payback at that CAC |
|---|---:|---:|---:|---:|---:|
| Small (under $473), 52% of new customers | $1,139 | $114 | **$152** | $190 | 2 months |
| Mid ($473 to $1,575), 43% | $2,595 | $259 | **$346** | $432 | 1 month |
| Large ($1,575 to $3,150), 4% | $6,362 | $636 | **$848** | $1,060 | first order |
| Wholesale ($3,150 and up), 1%* | $23,403 | $2,340 | **$3,120** | $3,901 | 1 month |

\*Wholesale rests on 61 customers: treat it as indicative.

**Blended across the 2010 mix of new customers, the ceiling is about $300 per customer at 40% margin**
($228 at 30%, $380 at 50%; $264 at 40% if wholesale is left out). A channel that brings in mostly small first
orders should bid near $150, not $300.

## Cash payback is not the constraint

At these ceilings every tier pays back within 2 months, because the first order alone covers 26% to 34% of a
customer's 12-month revenue. The 3:1 rule binds long before payback does. Paying up to the full 12-month
contribution (3 times the ceilings above) would still break even within a year, but with no room for error.
The full grid of CAC by margin by tier is in `outputs/cac_payback_grid.csv` and the chart in the README.

## Why trust it

- **Tested on data it had not seen.** Fitted on data through June 2011, it predicted each customer's spend for
  July to December 2011. Total: 19% under the actual, versus 28% over for the simple "past monthly average"
  rule; per-customer error $779 vs $1,026. Excluding wholesale, 13% under.
- **It ranks customers well.** The 20% of customers it rated highest delivered 76% of the next half-year's revenue.
- **Purchase counts were close (5% under).** Most of the miss is a November spending surge the model does not
  know about, so it errs on the cautious side for the holiday period.
- **The 12-month figures match history.** After one correction to repeat purchase counts, the values above are
  within 3% (small), 1% (mid), 9% (large) and 9% (wholesale) of what 2010's new customers actually spent.
- **Every figure was rebuilt independently** from the raw file in plain pandas and matched.

## How sure are we

Treat each ceiling as roughly plus or minus 20%. The model's error for a full year is not directly tested (the
holdout was 5.3 months), margins are assumed rather than measured, and nothing here shows that marketing
*caused* any purchase. If true value is 20% lower, every ceiling falls 20% (small tier at 40%: $152 to $122),
and payback at the new ceiling stays the same 0 to 2 months.

## Recommendations

1. **Bid by expected first-order mix, not one flat number.** Start at about $150 for channels that bring
   small first orders and $350 for mid; use the blended $300 only where the mix looks like 2010's.
2. **Hold the 3:1 line until margin is measured.** Replace the assumed 30/40/50% with real contribution
   margin (after postage, fulfilment and retention costs). That single input moves every ceiling in proportion.
3. **Run an incrementality test before scaling spend.** A geographic or audience holdout on one channel would show
   how many of these customers we would have won anyway, which this data cannot.
4. **Plan Q4 separately.** The model under-calls holiday spend; set Q4 budgets with a seasonal adjustment and
   refit each quarter.
5. **Approve large wholesale bids case by case.** The tier is too small to set a standing $3,000+ CAC from.
