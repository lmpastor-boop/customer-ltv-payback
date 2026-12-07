-- One row per invoice (order) from clean lines.
-- 83 raw invoices carry two timestamps a minute apart; the order takes the earliest.
with lines as (
    select * from {{ ref('stg_transactions') }}
),

orders as (
    select
        invoice_id,
        any_value(customer_id)          as customer_id,
        min(invoice_ts)                 as order_ts,
        any_value(country)              as country,
        count(*)                        as n_lines,
        count(distinct stock_code)      as n_products,
        sum(quantity)                   as n_units,
        sum(line_revenue)               as order_revenue
    from lines
    group by invoice_id
)

select
    invoice_id,
    customer_id,
    order_ts,
    cast(order_ts as date)                               as order_date,
    cast(date_trunc('month', order_ts) as date)          as order_month,
    country,
    n_lines,
    n_products,
    n_units,
    order_revenue,
    row_number() over (partition by customer_id order by order_ts, invoice_id) as customer_order_number,
    date_diff('day',
        lag(order_ts) over (partition by customer_id order by order_ts, invoice_id),
        order_ts)                                        as days_since_prev_order,
    cast(order_ts as date) <= cast('{{ var("calibration_end_date") }}' as date) as is_calibration_period
from orders
