-- The MRR bridge must balance every month, and each month must start where the last one ended.
with months as (

    select
        *,
        lag(ending_mrr) over (order by month) as previous_ending_mrr
    from {{ ref('fct_mrr_monthly') }}

)

select *
from months
where starting_mrr + new_mrr + upgrade_mrr + reactivation_mrr
      + downgrade_mrr + churn_mrr <> ending_mrr
   or (previous_ending_mrr is not null and starting_mrr <> previous_ending_mrr)