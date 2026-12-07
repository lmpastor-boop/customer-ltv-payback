-- UCI Online Retail II has 525,461 + 541,910 = 1,067,371 rows.
select count(*) as n from {{ source('raw', 'online_retail') }} having count(*) != 1067371
