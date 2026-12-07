-- Cohort x months-since-first-purchase grid, zero-filled.
-- revenue = gross purchases; returns = netted cancellations dated in that month (fct_return_lines).
-- Cohort = calendar month of first clean order. Month 0 = the first-purchase month.
-- Dec 2009 cohort is left-censored: it includes customers who bought before the data starts.
with customers as (
    select customer_id, cohort_month from {{ ref('dim_customers') }}
),

orders as (
    select o.customer_id, o.order_month, o.order_revenue, c.cohort_month,
           date_diff('month', c.cohort_month, o.order_month) as months_since_first
    from {{ ref('fct_orders') }} o
    join customers c using (customer_id)
),

returns as (
    select r.customer_id, c.cohort_month,
           date_diff('month', c.cohort_month, r.return_month) as months_since_first,
           r.return_value
    from {{ ref('fct_return_lines') }} r
    join customers c using (customer_id)
    where r.return_status = 'netted'
),

returns_by_month as (
    select cohort_month, months_since_first, sum(return_value) as returns
    from returns group by 1, 2
),

max_month as (
    select max(order_month) as last_month from orders
),

cohorts as (
    select cohort_month, count(*) as cohort_size from customers group by 1
),

grid as (
    select c.cohort_month, c.cohort_size, m.months_since_first
    from cohorts c
    cross join max_month mm
    cross join range(0, 25) as m(months_since_first)
    where m.months_since_first <= date_diff('month', c.cohort_month, mm.last_month)
),

activity as (
    select cohort_month, months_since_first,
           count(distinct customer_id) as active_customers,
           count(*)                    as orders,
           sum(order_revenue)          as revenue
    from orders
    group by 1, 2
)

select
    g.cohort_month,
    g.months_since_first,
    cast(g.cohort_month + to_months(cast(g.months_since_first as integer)) as date) as activity_month,
    g.cohort_size,
    coalesce(a.active_customers, 0)                          as active_customers,
    coalesce(a.active_customers, 0) / g.cohort_size::double  as retention_rate,
    coalesce(a.orders, 0)                                    as orders,
    coalesce(a.revenue, 0)                                   as revenue,
    coalesce(rm.returns, 0)                                  as returns,
    coalesce(a.revenue, 0) - coalesce(rm.returns, 0)         as net_revenue,
    sum(coalesce(a.revenue, 0)) over (partition by g.cohort_month order by g.months_since_first) as cumulative_revenue,
    sum(coalesce(a.revenue, 0)) over (partition by g.cohort_month order by g.months_since_first)
        / g.cohort_size::double                              as cumulative_revenue_per_customer,
    sum(coalesce(a.revenue, 0) - coalesce(rm.returns, 0)) over (partition by g.cohort_month order by g.months_since_first)
                                                             as cumulative_net_revenue,
    sum(coalesce(a.revenue, 0) - coalesce(rm.returns, 0)) over (partition by g.cohort_month order by g.months_since_first)
        / g.cohort_size::double                              as cumulative_net_revenue_per_customer,
    g.cohort_month = date '2009-12-01'                       as is_left_censored_cohort,
    -- the last month (Dec 2011) only runs to the 9th
    cast(g.cohort_month + to_months(cast(g.months_since_first as integer)) as date) = date '2011-12-01' as is_partial_month
from grid g
left join activity a using (cohort_month, months_since_first)
left join returns_by_month rm using (cohort_month, months_since_first)
