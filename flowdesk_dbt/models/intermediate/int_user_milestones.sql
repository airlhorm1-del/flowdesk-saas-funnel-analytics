-- One row per real user, with the moments that matter for the funnel.

with users as (

    select
        user_id,
        channel,
        signed_up_at_utc,
        signup_date_berlin
    from {{ ref('stg_users') }}

),

first_events as (

    select
        user_id,
        min(event_at_utc) filter (where event_type = 'created_project')      as first_project_at,
        min(event_at_utc) filter (where event_type = 'invited_teammate')     as first_invite_at,
        min(event_at_utc) filter (where event_type = 'started_subscription') as first_paid_at
    from {{ ref('stg_events') }}
    group by user_id

),

joined as (

    select
        u.user_id,
        u.channel,
        u.signed_up_at_utc,
        u.signup_date_berlin,
        f.first_project_at,
        f.first_invite_at,
        f.first_paid_at,

        -- Activated = both actions within 7 days of sign-up (metrics.md).
        -- The activation moment is whichever of the two came last.
        case
            when f.first_project_at <= u.signed_up_at_utc + interval '7 days'
             and f.first_invite_at  <= u.signed_up_at_utc + interval '7 days'
            then greatest(f.first_project_at, f.first_invite_at)
        end as activated_at

    from users u
    left join first_events f
        on u.user_id = f.user_id

)

select
    *,
    activated_at is not null as is_activated,
    round(extract(epoch from (activated_at - signed_up_at_utc)) / 86400.0, 1) as days_to_activate,
    first_paid_at is not null as is_paying
from joined