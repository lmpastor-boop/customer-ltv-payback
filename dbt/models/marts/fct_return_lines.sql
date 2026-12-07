-- One row per cancellation line (invoice starting with "C"), with what happened to it.
-- A return is netted against the customer's spend when the same customer bought the same
-- stock code (clean purchase line) at or before the cancellation time. Returns of items
-- bought before the data starts (Dec 2009) or never bought in the data are "unmatched" and
-- are not netted, because the purchase they reverse is not in our revenue.
with c as (
    select * from {{ ref('stg_transactions_flagged') }}
    where is_cancellation
),

purchases as (
    select customer_id, stock_code, min(invoice_ts) as first_purchase_ts
    from {{ ref('stg_transactions') }}
    group by 1, 2
)

select
    c.source_row_id,
    c.invoice_id,
    c.stock_code,
    c.description,
    c.customer_id,
    c.invoice_ts                                         as return_ts,
    cast(date_trunc('month', c.invoice_ts) as date)      as return_month,
    -c.quantity                                          as returned_units,
    c.unit_price,
    -c.line_revenue                                      as return_value,
    case
        when c.is_sheet_overlap                          then 'sheet_overlap'
        when c.customer_id is null                       then 'missing_customer_id'
        when c.is_non_product                            then 'postage_and_fees'
        when c.quantity >= 0 or c.unit_price <= 0        then 'invalid'
        when c.is_exact_duplicate                        then 'exact_duplicate'
        when p.first_purchase_ts <= c.invoice_ts         then 'netted'
        else 'unmatched'
    end                                                  as return_status,
    cast(c.invoice_ts as date) <= cast('{{ var("calibration_end_date") }}' as date) as is_calibration_period
from c
left join purchases p
    on c.customer_id = p.customer_id and c.stock_code = p.stock_code
