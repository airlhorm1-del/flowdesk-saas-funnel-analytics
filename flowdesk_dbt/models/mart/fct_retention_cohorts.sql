{{ config(materialized='table') }}

-- Cohort retention: customers grouped by the month they first paid.
-- For each finished month after that: how many still had a plan running at month end.

with subs as (

    select user_id, started_at_berlin, ended_at_berlin
    from {{ ref('stg_subscriptions') }}

),

as_of as (

    select max(signup_date_berlin) as as_of_date
    from {{ ref('stg_users') }}

),

customers as (

    -- One row per customer: the cohort is the month of their FIRST payment.
    select
        user_id,
        date_trunc('month', min(started_at_berlin))::date as cohort_month
    from subs
    group by user_id

),

months as (

    -- A calendar: every finished month, from the first cohort up to last month.
    select gs::date as month_start
    from generate_series(
        (select min(cohort_month) from customers),
        (select date_trunc('month', as_of_date) - interval '1 month' from as_of),
        interval '1 month'
    ) as gs

),

active_at_month_end as (

    -- One row per customer per month in which they had ANY plan running at month end.
    select distinct
        s.user_id,
        m.month_start
    from subs s
    join months m
        on  s.started_at_berlin < m.month_start + interval '1 month'
        and (s.ended_at_berlin is null
             or s.ended_at_berlin >= m.month_start + interval '1 month')

),

cohort_sizes as (

    select cohort_month, count(*) as cohort_customers
    from customers
    where cohort_month in (select month_start from months)
    group by cohort_month

),

grid as (

    -- Every cohort paired with every finished month from its start onwards.
    select
        cs.cohort_month,
        cs.cohort_customers,
        m.month_start as activity_month
    from cohort_sizes cs
    join months m
        on m.month_start >= cs.cohort_month

),

active_counts as (

    select
        c.cohort_month,
        a.month_start as activity_month,
        count(*) as customers_active
    from active_at_month_end a
    join customers c
        on a.user_id = c.user_id
    group by 1, 2

)

select
    g.cohort_month,
    ( (extract(year  from g.activity_month) - extract(year  from g.cohort_month)) * 12
    + (extract(month from g.activity_month) - extract(month from g.cohort_month)) )::int
                                                         as months_since_start,
    g.activity_month,
    g.cohort_customers,
    coalesce(ac.customers_active, 0)                     as customers_active,
    round(100.0 * coalesce(ac.customers_active, 0) / g.cohort_customers, 1)
                                                         as retention_pct
from grid g
left join active_counts ac
    on  g.cohort_month   = ac.cohort_month
    and g.activity_month = ac.activity_month