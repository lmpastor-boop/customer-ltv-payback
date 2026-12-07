-- Each customer lands in exactly one cohort, and month-0 actives equal the cohort size.
with k as (select sum(cohort_size) as n from {{ ref('cohort_retention') }} where months_since_first = 0),
d as (select count(*) as n from {{ ref('dim_customers') }})
select * from k, d where k.n != d.n
