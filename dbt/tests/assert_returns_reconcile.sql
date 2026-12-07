-- Every cancellation line appears once in fct_return_lines, and netted returns reconcile
-- from return lines -> customers -> cohorts.
with f as (select count(*) as n from {{ ref('stg_transactions_flagged') }} where is_cancellation),
r as (select count(*) as n, sum(return_value) filter (where return_status = 'netted') as v from {{ ref('fct_return_lines') }}),
d as (select sum(returns_value) as v from {{ ref('dim_customers') }}),
k as (select sum(returns) as v from {{ ref('cohort_retention') }})
select * from f, r, d, k where f.n != r.n or abs(r.v - d.v) > 0.01 or abs(d.v - k.v) > 0.01
