-- The same event (user, type, moment, plan) must appear only once.
select user_id, event_type, event_at_utc, plan, previous_plan, count(*) as copies
from {{ ref('stg_events') }}
group by 1, 2, 3, 4, 5
having count(*) > 1
