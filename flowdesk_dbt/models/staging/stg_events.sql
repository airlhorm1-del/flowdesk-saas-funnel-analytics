-- One row per real event (metrics.md).
-- Kept only for real users (stg_users). Dropped: events timed before sign-up (clock errors)
-- and duplicates (same user, type, moment and plan sent twice under a new event_id).

with source as (
    select * from {{ source('flowdesk', 'events') }}
),

typed as (
    select
        event_id,
        user_id,
        event_type,
        event_at::timestamptz  as event_at_utc,  -- mixed offsets -> one instant
        plan,
        previous_plan
    from source
),

real_user_events as (
    select t.*
    from typed as t
    inner join {{ ref('stg_users') }} as u on u.user_id = t.user_id
    where t.event_at_utc >= u.signed_up_at_utc
),

deduped as (
    select
        *,
        row_number() over (
            partition by user_id, event_type, event_at_utc, plan, previous_plan
            order by event_id
        ) as copy_number
    from real_user_events
)

select
    event_id,
    user_id,
    event_type,
    event_at_utc,
    event_at_utc at time zone 'Europe/Berlin'          as event_at_berlin,
    (event_at_utc at time zone 'Europe/Berlin')::date  as event_date_berlin,
    plan,
    previous_plan
from deduped
where copy_number = 1
