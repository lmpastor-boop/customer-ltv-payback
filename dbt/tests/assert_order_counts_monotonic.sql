-- cumulative revenue per cohort never decreases
select * from (
  select cohort_month, months_since_first, cumulative_revenue,
         lag(cumulative_revenue) over (partition by cohort_month order by months_since_first) as prev
  from {{ ref('cohort_retention') }}
) where prev is not null and cumulative_revenue < prev - 1e-9
