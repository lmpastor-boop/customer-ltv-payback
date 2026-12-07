-- Every sheet-1 row dated in the overlap window has an identical row in sheet 2 (multiset match both ways).
with s1 as (
    select Invoice, StockCode, Description, Quantity, InvoiceDate, Price, CustomerID, Country
    from {{ source('raw', 'online_retail') }}
    where source_sheet = 1 and InvoiceDate >= cast('{{ var("sheet_overlap_start") }}' as timestamp)
),
s2 as (
    select Invoice, StockCode, Description, Quantity, InvoiceDate, Price, CustomerID, Country
    from {{ source('raw', 'online_retail') }}
    where source_sheet = 2 and InvoiceDate < (select max(InvoiceDate) + interval 1 second from s1)
)
select * from (select * from s1 except all select * from s2)
union all
select * from (select * from s2 except all select * from s1)
