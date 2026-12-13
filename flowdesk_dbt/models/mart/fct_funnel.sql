{{ config(materialized='table') }}

-- Funnel per sign-up week and channel, mature users only (signed up 14+ days before the as-of date).
-- Strict funnel: signed up -> activated -> activated AND paid.

with milestones as (

    select * from {{ ref('int_user_milestones') }}

),

as_of as (

    -- The latest sign-up day in the data. Fixed for a given load, unlike now().
    select max(signup_date_berlin) as as_of_date
    from milestones

),

mature_users as (

    select
        m.*,
        a.as_of_date
    from milestones m
    cross join as_of a
    where m.signup_date_berlin <= a.as_of_date - 14

)

select
    date_trunc('week', signup_date_berlin)::date                  as signup_week,
    channel,
    max(as_of_date)                                               as as_of_date,

    -- Counts (these can be added up safely)
    count(*)                                                      as users_signed_up,
    count(*) filter (where is_activated)                          as users_activated,
    count(*) filter (where is_activated and is_paying)            as users_activated_and_paid,
    count(*) filter (where is_paying and not is_activated)        as users_paid_without_activating,

    -- Rates (for reading one row; never add these up)
    round(100.0 * count(*) filter (where is_activated) / count(*), 2)
                                                                  as activation_rate_pct,
    round(100.0 * count(*) filter (where is_activated and is_paying)
          / nullif(count(*) filter (where is_activated), 0), 2)   as activated_to_paid_rate_pct,
    round(100.0 * count(*) filter (where is_activated and is_paying) / count(*), 2)
                                                                  as signup_to_paid_rate_pct

from mature_users
group by 1, 2