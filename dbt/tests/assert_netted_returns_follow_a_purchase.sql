-- A netted return must follow a clean purchase of the same item by the same customer.
select r.*
from {{ ref('fct_return_lines') }} r
where r.return_status = 'netted'
  and not exists (
    select 1 from {{ ref('stg_transactions') }} t
    where t.customer_id = r.customer_id and t.stock_code = r.stock_code and t.invoice_ts <= r.return_ts
  )
