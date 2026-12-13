-- One row per customer per finished month: MRR at month end, last month's MRR, and the movement.

with subs as (

    select user_id, monthly_price_eur, started_at_berlin, ended_at_berlin
    from {{ ref('stg_subscriptions') }}

),

as_of as (

    select max(signup_date_berlin) as as_of_date
    from {{ ref('stg_users') }}

),

customers as (

    select
        user_id,
        date_trunc('month', min(started_at_berlin))::date as first_paid_month
    from subs
    group by user_id

),

months as (

    select gs::date as month_start
    from generate_series(
        (select min(first_paid_month) from customers),
        (select date_trunc('month', as_of_date) - interval '1 month' from as_of),
        interval '1 month'
    ) as gs

),

customer_months as (

    -- Every customer paired with every finished month from their first payment onwards.
    select c.user_id, c.first_paid_month, m.month_start
    from customers c
    join months m
        on m.month_start >= c.first_paid_month

),

mrr_at_month_end as (

    -- Price of the plan running at month end. 0 if nothing was running.
    select
        cm.user_id,
        cm.first_paid_month,
        cm.month_start,
        coalesce(sum(s.monthly_price_eur), 0) as mrr
    from customer_months cm
    left join subs s
        on  s.user_id = cm.user_id
        and s.started_at_berlin < cm.month_start + interval '1 month'
        and (s.ended_at_berlin is null
             or s.ended_at_berlin >= cm.month_start + interval '1 month')
    group by 1, 2, 3

),

with_previous as (

    select
        *,
        coalesce(
            lag(mrr) over (partition by user_id order by month_start),
            0
        ) as previous_mrr
    from mrr_at_month_end

)

select
    user_id,
    month_start,
    mrr,
    previous_mrr,
    mrr - previous_mrr as mrr_change,
    case
        when mrr > 0 and previous_mrr = 0 and month_start = first_paid_month then 'new'
        when mrr > 0 and previous_mrr = 0                                     then 'reactivation'
        when mrr > previous_mrr                                               then 'upgrade'
        when mrr < previous_mrr and mrr > 0                                   then 'downgrade'
        when mrr = 0 and previous_mrr > 0                                     then 'churn'
        else 'no_change'
    end as movement
from with_previous