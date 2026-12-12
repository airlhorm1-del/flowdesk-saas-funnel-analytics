-- metrics.md: events timed before sign-up are clock errors and must not reach staging.
select e.event_id
from {{ ref('stg_events') }} as e
inner join {{ ref('stg_users') }} as u on u.user_id = e.user_id
where e.event_at_utc < u.signed_up_at_utc
