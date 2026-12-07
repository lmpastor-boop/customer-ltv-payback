-- Clean product purchase lines: one row per kept invoice line.
select
    source_row_id,
    invoice_id,
    stock_code,
    description,
    quantity,
    invoice_ts,
    unit_price,
    line_revenue,
    customer_id,
    country
from {{ ref('stg_transactions_flagged') }}
where exclusion_reason is null
