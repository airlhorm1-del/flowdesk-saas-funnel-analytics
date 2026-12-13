{{ config(
    materialized='incremental',
    unique_key='event_key',
    incremental_strategy='merge',
    on_schema_change='fail',
    post_hook="delete from {{ this }} where user_id not in (select user_id from {{ ref('stg_users') }})"
) }}

-- One row per real event (metrics.md).
-- Kept only for real users (stg_users).
-- Clock errors: events up to N hours (var clock_error_max_hours, 24) before sign-up are kept, with
-- their time set to the sign-up time and is_time_corrected = true. Events earlier than that are dropped.
-- Duplicates (same user, type, moment and plan sent twice under a new event_id) are dropped.
-- Duplicates are matched on the original time, so two different events corrected to the same
-- sign-up time are not mistaken for duplicates. The time is compared to the whole second, because
-- copies can arrive with different precision (e.g. '...:23Z' and '...:23.910130+01:00').
--
-- Incremental (Step 5):
-- - unique_key = event_key, the event's identity (user, type, original time to the second, plan, previous plan).
--   A copy that arrives later lands on the same row; the copy with the lowest event_id wins,
--   exactly as in a full refresh.
-- - Each run reprocesses every event key that arrived in the last N batch days
--   (var events_lookback_days, counted back from the newest batch_date already in the table),
--   using ALL raw copies of those keys, whatever batch they came in.
-- - Users who just became real (e.g. a burst user who was a bot until they acted) have no rows yet:
--   all their raw events are pulled in, however old.
-- - post_hook: rows of users who are no longer real (e.g. a burst that grew past midnight) are deleted.
-- - Reloading a raw day older than the lookback needs: dbt build --full-refresh

with source as (
    select * from {{ source('flowdesk', 'events') }}
),

typed as (
    select
        md5(concat_ws('|',
            user_id,
            event_type,
            (date_trunc('second', event_at::timestamptz) at time zone 'UTC')::text,  -- whole second
            coalesce(plan, ''),
            coalesce(previous_plan, '')
        ))                     as event_key,
        event_id,
        user_id,
        event_type,
        event_at::timestamptz  as original_event_at_utc,  -- mixed offsets -> one instant
        plan,
        previous_plan,
        batch_date
    from source
),

{% if is_incremental() %}

recent_keys as (
    select distinct event_key
    from typed
    where batch_date >= (select max(batch_date) from {{ this }}) - {{ var('events_lookback_days') }}
),

newly_real_users as (
    select user_id
    from {{ ref('stg_users') }}
    where user_id not in (select distinct user_id from {{ this }})
),

{% endif %}

candidates as (
    select *
    from typed
    {% if is_incremental() %}
    where event_key in (select event_key from recent_keys)
       or user_id in (select user_id from newly_real_users)
    {% endif %}
),

real_user_events as (
    select c.*, u.signed_up_at_utc
    from candidates as c
    inner join {{ ref('stg_users') }} as u on u.user_id = c.user_id
    where c.original_event_at_utc
          >= u.signed_up_at_utc - interval '{{ var("clock_error_max_hours") }} hours'
),

deduped as (
    select
        *,
        row_number() over (partition by event_key order by event_id) as copy_number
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
    event_key,
    event_id,
    user_id,
    event_type,
    event_at_utc,
    event_at_utc at time zone 'Europe/Berlin'          as event_at_berlin,
    (event_at_utc at time zone 'Europe/Berlin')::date  as event_date_berlin,
    is_time_corrected,
    original_event_at_utc,
    plan,
    previous_plan,
    batch_date
from corrected
