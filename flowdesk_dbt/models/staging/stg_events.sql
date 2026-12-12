-- One row per real event (metrics.md).
-- Kept only for real users (stg_users).
-- Clock errors: events up to N hours (var clock_error_max_hours, 24) before sign-up are kept, with
-- their time set to the sign-up time and is_time_corrected = true. Events earlier than that are dropped.
-- Duplicates (same user, type, moment and plan sent twice under a new event_id) are dropped.
-- Duplicates are matched on the original time, so two different events corrected to the same
-- sign-up time are not mistaken for duplicates.

with source as (
    select * from {{ source('flowdesk', 'events') }}
),

typed as (
    select
        event_id,
        user_id,
        event_type,
        event_at::timestamptz  as original_event_at_utc,  -- mixed offsets -> one instant
        plan,
        previous_plan
    from source
),

real_user_events as (
    select t.*, u.signed_up_at_utc
    from typed as t
    inner join {{ ref('stg_users') }} as u on u.user_id = t.user_id
    where t.original_event_at_utc
          >= u.signed_up_at_utc - interval '{{ var("clock_error_max_hours") }} hours'
),

deduped as (
    select
        *,
        row_number() over (
            partition by user_id, event_type, original_event_at_utc, plan, previous_plan
            order by event_id
        ) as copy_number
    from real_user_events
),

corrected as (
    select
        *,
        greatest(original_event_at_utc, signed_up_at_utc)  as event_at_utc,
        original_event_at_utc < signed_up_at_utc           as is_time_corrected
    from deduped
    where copy_number = 1
)

select
    event_id,
    user_id,
    event_type,
    event_at_utc,
    event_at_utc at time zone 'Europe/Berlin'          as event_at_berlin,
    (event_at_utc at time zone 'Europe/Berlin')::date  as event_date_berlin,
    is_time_corrected,
    original_event_at_utc,
    plan,
    previous_plan
from corrected
