{{ config(materialized='table') }}

-- One row per finished month: MRR bridge (start + movements = end) and customer churn rate.

with customer_months as (

    select * from {{ ref('int_customer_mrr_monthly') }}

)

select
    month_start                                                              as month,

    -- Money (EUR). Losses are negative, so start + movements = end.
    sum(previous_mrr)                                                        as starting_mrr,
    coalesce(sum(mrr_change) filter (where movement = 'new'), 0)             as new_mrr,
    coalesce(sum(mrr_change) filter (where movement = 'upgrade'), 0)         as upgrade_mrr,
    coalesce(sum(mrr_change) filter (where movement = 'reactivation'), 0)    as reactivation_mrr,
    coalesce(sum(mrr_change) filter (where movement = 'downgrade'), 0)       as downgrade_mrr,
    coalesce(sum(mrr_change) filter (where movement = 'churn'), 0)           as churn_mrr,
    sum(mrr)                                                                 as ending_mrr,

    -- Customers
    count(*) filter (where previous_mrr > 0)                                 as customers_at_start,
    count(*) filter (where movement = 'churn')                               as customers_churned,
    count(*) filter (where mrr > 0)                                          as customers_at_end,

    -- Churn rate = churned customers / active subscribers at the start of the month (metrics.md)
    round(100.0 * count(*) filter (where movement = 'churn')
          / nullif(count(*) filter (where previous_mrr > 0), 0), 2)          as customer_churn_rate_pct

from customer_months
group by month_start