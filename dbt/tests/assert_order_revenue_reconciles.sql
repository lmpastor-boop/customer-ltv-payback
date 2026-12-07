-- Revenue is conserved from clean lines -> orders -> customers -> cohorts.
with l as (select sum(line_revenue) as r from {{ ref('stg_transactions') }}),
o as (select sum(order_revenue) as r from {{ ref('fct_orders') }}),
c as (select sum(total_revenue) as r from {{ ref('dim_customers') }}),
k as (select sum(revenue) as r from {{ ref('cohort_retention') }})
select * from l, o, c, k where abs(l.r - o.r) > 0.01 or abs(o.r - c.r) > 0.01 or abs(c.r - k.r) > 0.01
