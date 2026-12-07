-- Rows and revenue removed by each cleaning rule.
-- rows_removed: removed at this step, in waterfall order (each row counted once, by the first rule it hits).
-- rows_flagged_standalone: rows the rule matches on its own, before any other rule (rules overlap).
with f as (
    select * from {{ ref('stg_transactions_flagged') }}
),

steps as (
    select * from (values
        (1, 'sheet_overlap',       'Rows in both Excel sheets (2010-12-01..09); keep the sheet-2 copy'),
        (2, 'cancellation',        'Invoice starts with C; removed from purchases, netted as returns in fct_return_lines'),
        (3, 'negative_quantity',   'Quantity <= 0 on a non-cancelled invoice'),
        (4, 'missing_customer_id', 'No Customer ID; cannot be tied to a customer'),
        (5, 'postage_and_fees',    'Postage, carriage, fees, manual adjustments, tests, vouchers (seed list)'),
        (6, 'nonpositive_price',   'Unit price <= 0 (free items, bad-debt entries)'),
        (7, 'exact_duplicate',     'Same values in all 8 columns as an earlier line in the same sheet')
    ) as s(step, rule, description)
),

waterfall as (
    select exclusion_reason as rule, count(*) as rows_removed, sum(line_revenue) as revenue_removed,
           count(distinct customer_id) as customers_touched
    from f where exclusion_reason is not null group by 1
),

standalone as (
    select 'sheet_overlap' as rule, count(*) filter (where is_sheet_overlap) as n from f
    union all select 'cancellation', count(*) filter (where is_cancellation) from f
    union all select 'negative_quantity', count(*) filter (where is_negative_quantity) from f
    union all select 'missing_customer_id', count(*) filter (where is_missing_customer_id) from f
    union all select 'postage_and_fees', count(*) filter (where is_non_product) from f
    union all select 'nonpositive_price', count(*) filter (where is_nonpositive_price) from f
    union all select 'exact_duplicate', count(*) filter (where is_exact_duplicate) from f
),

total as (select count(*) as n_raw from f)

select
    s.step,
    s.rule,
    s.description,
    coalesce(w.rows_removed, 0)                                          as rows_removed,
    t.n_raw - sum(coalesce(w.rows_removed, 0)) over (order by s.step)    as rows_remaining,
    coalesce(w.rows_removed, 0) / t.n_raw::double                        as share_of_raw_rows,
    coalesce(w.revenue_removed, 0)                                       as revenue_removed,
    sa.n                                                                 as rows_flagged_standalone,
    t.n_raw
from steps s
left join waterfall w using (rule)
join standalone sa using (rule)
cross join total t
order by s.step
