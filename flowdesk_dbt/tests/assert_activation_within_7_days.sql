-- Fails if any user is activated outside the 7-day window from metrics.md.
select
    user_id,
    days_to_activate
from {{ ref('int_user_milestones') }}
where days_to_activate < 0
   or days_to_activate > 7