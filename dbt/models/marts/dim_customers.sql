-- One row per customer with lifetime and calibration-period (through 2011-06-30) summaries.
-- total_revenue is gross purchases; net_revenue subtracts netted returns (see fct_return_lines).
-- Segment rule (GUESS, see README): wholesale = average order value >= var('wholesale_aov_threshold').
-- acquisition_tier (CHOSEN primary segment for the LTV/CAC grid, see memo/segment-rules.md) uses only the
-- first order, so it is known at acquisition and cannot leak the future; bands come from the tier_* vars.
-- segment uses all data (descriptive); segment_calibration uses only calibration-period orders (safe for the backtest).
with orders as (
    select * from {{ ref('fct_orders') }}
),

country_mode as (
    select customer_id, country
    from (
        select customer_id, country,
               row_number() over (partition by customer_id order by count(*) desc, max(order_ts) desc) as rn
        from orders
        group by customer_id, country
    )
    where rn = 1
),

agg as (
    select
        customer_id,
        min(order_ts)                                                   as first_order_ts,
        max(order_ts)                                                   as last_order_ts,
        count(*)                                                        as n_orders,
        sum(order_revenue)                                              as total_revenue,
        avg(order_revenue)                                              as avg_order_value,
        max(case when customer_order_number = 1 then order_revenue end) as first_order_revenue,
        count(*) filter (where is_calibration_period)                   as n_orders_calibration,
        sum(order_revenue) filter (where is_calibration_period)         as revenue_calibration,
        avg(order_revenue) filter (where is_calibration_period)         as aov_calibration
    from orders
    group by customer_id
),

returns as (
    select
        customer_id,
        count(*)                                                    as n_return_lines,
        sum(return_value)                                           as returns_value,
        coalesce(sum(return_value) filter (where is_calibration_period), 0) as returns_value_calibration
    from {{ ref('fct_return_lines') }}
    where return_status = 'netted'
    group by customer_id
),

p99 as (
    select quantile_cont(total_revenue, 0.99) as revenue_p99 from agg
)

select
    a.customer_id,
    c.country,
    a.first_order_ts,
    a.last_order_ts,
    cast(date_trunc('month', a.first_order_ts) as date)              as cohort_month,
    cast(date_trunc('month', a.first_order_ts) as date) = date '2009-12-01' as is_left_censored_cohort,
    a.n_orders,
    a.n_orders > 1                                                    as is_repeat_buyer,
    a.total_revenue,
    least(a.total_revenue, p.revenue_p99)                             as total_revenue_capped_p99,
    coalesce(r.n_return_lines, 0)                                     as n_return_lines,
    coalesce(r.returns_value, 0)                                      as returns_value,
    a.total_revenue - coalesce(r.returns_value, 0)                    as net_revenue,
    a.avg_order_value,
    a.first_order_revenue,
    case when a.avg_order_value >= {{ var('wholesale_aov_threshold') }} then 'wholesale' else 'retail' end as segment,
    case
        when a.first_order_revenue >= {{ var('wholesale_first_order_min') }} then 'wholesale'
        when a.first_order_revenue >= {{ var('tier_mid_max') }} then 'large'
        when a.first_order_revenue >= {{ var('tier_small_max') }} then 'mid'
        else 'small'
    end                                                               as acquisition_tier,
    a.first_order_revenue >= {{ var('wholesale_first_order_min') }}   as is_wholesale_at_acquisition,
    a.n_orders_calibration,
    coalesce(a.revenue_calibration, 0)                                as revenue_calibration,
    coalesce(a.revenue_calibration, 0) - coalesce(r.returns_value_calibration, 0) as net_revenue_calibration,
    case
        when a.n_orders_calibration = 0 then null
        when a.aov_calibration >= {{ var('wholesale_aov_threshold') }} then 'wholesale'
        else 'retail'
    end                                                               as segment_calibration
from agg a
join country_mode c using (customer_id)
left join returns r using (customer_id)
cross join p99 p
