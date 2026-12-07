-- Raw rows = rows removed by all rules + clean rows.
with w as (select max(n_raw) as n_raw, sum(rows_removed) as removed, min(rows_remaining) as remaining from {{ ref('exclusion_waterfall') }}),
c as (select count(*) as clean from {{ ref('stg_transactions') }})
select * from w cross join c where w.n_raw != w.removed + c.clean or w.remaining != c.clean
