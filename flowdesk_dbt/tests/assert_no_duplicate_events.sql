-- The same event (user, type, moment as received to the whole second, plan) must appear only once.
-- Uses the original time: two different events corrected to the same sign-up time are not duplicates.
select user_id, event_type, date_trunc('second', original_event_at_utc) as original_second,
       plan, previous_plan, count(*) as copies
from {{ ref('stg_events') }}
group by 1, 2, 3, 4, 5
having count(*) > 1
