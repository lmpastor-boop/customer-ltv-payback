-- Money is in US dollars from here on: unit_price = GBP source price x var('usd_per_gbp').
-- Every raw line, typed, with one boolean per exclusion rule and the first rule that removes it
-- (waterfall order: sheet overlap, cancellation, negative quantity, missing customer,
--  postage/fees, non-positive price, exact duplicate).
with src as (
    select * from {{ source('raw', 'online_retail') }}
),

typed as (
    select
        source_row_id,
        source_sheet,
        trim(Invoice)                                   as invoice_id,
        upper(trim(StockCode))                          as stock_code,
        trim(Description)                               as description,
        cast(Quantity as integer)                       as quantity,
        cast(InvoiceDate as timestamp)                  as invoice_ts,
        -- the one place money is converted: GBP source price -> USD at var('usd_per_gbp')
        cast(Price as double) * {{ var('usd_per_gbp') }} as unit_price,
        cast(Price as double)                           as unit_price_gbp,
        cast(cast(CustomerID as integer) as varchar)    as customer_id,
        trim(Country)                                   as country,
        -- raw values kept for exact-duplicate detection
        Invoice, StockCode, Description, Quantity, InvoiceDate, Price, CustomerID, Country
    from src
),

flagged as (
    select
        t.*,
        (t.source_sheet = 1 and t.invoice_ts >= cast('{{ var("sheet_overlap_start") }}' as timestamp)) as is_sheet_overlap,
        upper(t.invoice_id) like 'C%'                     as is_cancellation,
        t.quantity <= 0                                   as is_negative_quantity,
        t.customer_id is null                             as is_missing_customer_id,
        np.stock_code is not null                         as is_non_product,
        np.category                                       as non_product_category,
        t.unit_price <= 0                                 as is_nonpositive_price
    from typed t
    left join {{ ref('non_product_stock_codes') }} np
        on t.stock_code = upper(np.stock_code)
),

dupes as (
    select
        *,
        -- exact duplicate = same values in all 8 source columns, after the sheet-overlap copy is set aside
        (not is_sheet_overlap) and row_number() over (
            partition by is_sheet_overlap, Invoice, StockCode, Description, Quantity, InvoiceDate, Price, CustomerID, Country
            order by source_row_id
        ) > 1 as is_exact_duplicate
    from flagged
)

select
    source_row_id, source_sheet, invoice_id, stock_code, description, quantity, invoice_ts,
    unit_price, unit_price_gbp, customer_id, country,
    quantity * unit_price as line_revenue,
    is_sheet_overlap, is_cancellation, is_negative_quantity, is_missing_customer_id,
    is_non_product, non_product_category, is_nonpositive_price, is_exact_duplicate,
    case
        when is_sheet_overlap       then 'sheet_overlap'
        when is_cancellation        then 'cancellation'
        when is_negative_quantity   then 'negative_quantity'
        when is_missing_customer_id then 'missing_customer_id'
        when is_non_product         then 'postage_and_fees'
        when is_nonpositive_price   then 'nonpositive_price'
        when is_exact_duplicate     then 'exact_duplicate'
    end as exclusion_reason
from dupes
