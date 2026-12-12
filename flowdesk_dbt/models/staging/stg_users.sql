-- One row per real user (metrics.md "Users").
-- Removed: test accounts (@flowdesk-test emails) and bots (burst of sign-ups seconds apart
-- AND no activity after signing up; both are needed, inactive real users are kept).
-- Missing channel is labelled 'unknown'. IDs only: no names or emails (GDPR).

with source as (
    select * from {{ source('flowdesk', 'users') }}
),

typed as (
    select
        user_id,
        signed_up_at::timestamptz                  as signed_up_at_utc,  -- mixed offsets -> one instant
        nullif(trim(channel), '')                   as channel,
        lower(email) like '%@flowdesk-test%'        as is_test_account   -- catches FlowDesk-Test too
    from source
),

not_test as (
    select * from typed where not is_test_account
),

-- activity = any event other than signed_up, at or after sign-up
-- (clock errors up to clock_error_max_hours early count too: stg_events moves them to sign-up time)
active_users as (
    select distinct e.user_id
    from {{ source('flowdesk', 'events') }} as e
    inner join not_test as u on u.user_id = e.user_id
    where e.event_type <> 'signed_up'
      and e.event_at::timestamptz
          >= u.signed_up_at_utc - interval '{{ var("clock_error_max_hours") }} hours'
),

-- sign-ups at most N seconds after the previous one belong to the same group
gaps as (
    select
        *,
        case
            when signed_up_at_utc - lag(signed_up_at_utc) over (order by signed_up_at_utc, user_id)
                 <= interval '{{ var("bot_burst_gap_seconds") }} seconds'
            then 0 else 1
        end as starts_new_group
    from not_test
),

grouped as (
    select *, sum(starts_new_group) over (order by signed_up_at_utc, user_id) as signup_group
    from gaps
),

flagged as (
    select
        g.*,
        count(*) over (partition by g.signup_group) >= {{ var('bot_burst_min_size') }} as in_burst,
        a.user_id is not null as has_activity
    from grouped as g
    left join active_users as a on a.user_id = g.user_id
)

select
    user_id,
    signed_up_at_utc,
    signed_up_at_utc at time zone 'Europe/Berlin'          as signed_up_at_berlin,
    (signed_up_at_utc at time zone 'Europe/Berlin')::date  as signup_date_berlin,
    coalesce(channel, 'unknown')                           as channel
from flagged
where not (in_burst and not has_activity)
