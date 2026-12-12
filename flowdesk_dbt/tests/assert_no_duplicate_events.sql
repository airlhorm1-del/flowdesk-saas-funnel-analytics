-- The same event (user, type, moment as received, plan) must appear only once.
-- Uses the original time: two different events corrected to the same sign-up time are not duplicates.
select user_id, event_type, original_event_at_utc, plan, previous_plan, count(*) as copies
from {{ ref('stg_events') }}
group by 1, 2, 3, 4, 5
having count(*) > 1
