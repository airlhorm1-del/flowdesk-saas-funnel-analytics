-- profiling.sql: the counts behind PROFILING.md. Read-only; re-run any time after dbt build.
-- Order matches staging: remove users first, then their events, then events >24 h before sign-up,
-- then duplicates; events up to 24 h early are kept with their time set to sign-up.

-- 1. Users: raw vs staging, and why each removed user was removed
with u as (
    select user_id, email, channel, signed_up_at::timestamptz as ts,
           lower(email) like '%@flowdesk-test%' as is_test
    from raw.users
)
select 'users in raw'                                   as check, count(*) as n from u
union all select 'test accounts (@flowdesk-test)',            count(*) from u where is_test
union all select '  of which mixed case (@FlowDesk-Test)',    count(*) from u where is_test and email not like '%@flowdesk-test%'
union all select 'bots (burst AND no activity)',              count(*) from u where not is_test and user_id not in (select user_id from analytics.stg_users)
union all select 'users in staging',                          count(*) from analytics.stg_users
union all select 'missing channel -> unknown (real users)',   count(*) from analytics.stg_users where channel = 'unknown';

-- 2. Bursts: sign-up groups of 5+ within 10 s of each other (real users, test accounts excluded)
with u as (
    select user_id, signed_up_at::timestamptz as ts from raw.users
    where lower(email) not like '%@flowdesk-test%'
), gaps as (
    select *, case when ts - lag(ts) over (order by ts, user_id) <= interval '10 seconds' then 0 else 1 end as new_grp
    from u
), g as (
    select *, sum(new_grp) over (order by ts, user_id) as grp from gaps
), b as (
    select grp, count(*) as size,
           count(*) filter (where user_id in (select user_id from analytics.stg_users)) as kept
    from g group by grp having count(*) >= 5
)
select count(*) as bursts, sum(size) as users_in_bursts, sum(size) - sum(kept) as removed_as_bots,
       sum(kept) as kept_because_active,
       count(*) filter (where kept = 0) as pure_bot_bursts,
       count(*) filter (where kept > 0) as bursts_with_active_users
from b;

-- 3. Events: raw -> staging, step by step
with e as (
    select r.*, r.event_at::timestamptz as ts from raw.events r
), real_e as (
    select e.*, s.signed_up_at_utc from e join analytics.stg_users s using (user_id)
), kept as (
    select * from real_e where ts >= signed_up_at_utc - interval '24 hours'
)
select 'events in raw'                                    as check, count(*) as n from e
union all select 'of removed users (test accounts, bots)', (select count(*) from e) - (select count(*) from real_e)
union all select 'more than 24 h before sign-up (dropped)', count(*) from real_e where ts < signed_up_at_utc - interval '24 hours'
union all select 'duplicates (dropped)',                   (select count(*) from kept) - (select count(*) from analytics.stg_events)
union all select 'events in staging',                      count(*) from analytics.stg_events
union all select '  of which time corrected to sign-up',   count(*) from analytics.stg_events where is_time_corrected;

-- 4. Clock errors by type: corrected (up to 24 h early) and dropped (more than 24 h early)
select event_type,
       count(*) filter (where is_time_corrected) as corrected,
       count(distinct user_id) filter (where is_time_corrected) as users_corrected,
       0 as dropped
from analytics.stg_events where is_time_corrected group by 1
union all
select r.event_type, 0, 0, count(*)
from raw.events r join analytics.stg_users s using (user_id)
where r.event_at::timestamptz < s.signed_up_at_utc - interval '24 hours'
group by 1
order by 2 desc;

-- 4b. Activation (metrics.md) for real users who signed up at least 14 days ago (Berlin date)
with u as (
    select user_id, signed_up_at_utc from analytics.stg_users
    where signup_date_berlin <= (now() at time zone 'Europe/Berlin')::date - 14
), a as (
    select u.user_id,
           count(*) filter (where e.event_type = 'created_project'
                            and e.event_at_utc <= u.signed_up_at_utc + interval '7 days') > 0
       and count(*) filter (where e.event_type = 'invited_teammate'
                            and e.event_at_utc <= u.signed_up_at_utc + interval '7 days') > 0 as activated,
           bool_or(e.is_time_corrected) as has_corrected_event
    from u left join analytics.stg_events e on e.user_id = u.user_id
    group by u.user_id
)
select count(*) as mature_users, sum(activated::int) as activated,
       round(100.0 * avg(activated::int), 2) as activation_pct,
       count(*) filter (where activated and has_corrected_event) as activated_with_a_corrected_event
from a;

-- 5. Duplicate events by type (real users, matched on the original time to the whole second)
with e as (
    select r.*, r.event_at::timestamptz as ts
    from raw.events r join analytics.stg_users s using (user_id)
    where r.event_at::timestamptz >= s.signed_up_at_utc - interval '24 hours'
), d as (
    select event_type, count(*) - 1 as extra
    from e group by user_id, event_type, date_trunc('second', ts), plan, previous_plan having count(*) > 1
)
select event_type, sum(extra) as duplicates_dropped from d group by 1 order by 2 desc;

-- 6. Mixed time zones: how timestamps arrived in raw (all are converted to one instant, then Berlin)
select 'users.signed_up_at' as col,
       case when signed_up_at like '%Z' then 'UTC (Z)'
            when signed_up_at ~ '\+0[12]:00$' then 'Berlin (+01/+02)'
            when signed_up_at ~ '-0[45]:00$' then 'New York (-04/-05)' else 'other' end as written_as,
       count(*) as n
from raw.users group by 1, 2
union all
select 'events.event_at',
       case when event_at like '%Z' then 'UTC (Z)'
            when event_at ~ '\+0[12]:00$' then 'Berlin (+01/+02)'
            when event_at ~ '-0[45]:00$' then 'New York (-04/-05)' else 'other' end,
       count(*)
from raw.events group by 1, 2
order by 1, 2;

-- 7. Subscriptions: raw vs staging
select 'subscriptions in raw' as check, count(*) as n from raw.subscriptions
union all select 'of test accounts (removed)', count(*) from raw.subscriptions
          where user_id not in (select user_id from analytics.stg_users)
union all select 'subscriptions in staging', count(*) from analytics.stg_subscriptions
union all select 'cancelled, still running to end of paid month', count(*) from analytics.stg_subscriptions
          where cancelled_at_utc is not null and ended_at_utc is null;
