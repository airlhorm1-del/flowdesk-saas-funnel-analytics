-- A funnel can only shrink: fewer people at each later step.
select *
from {{ ref('fct_funnel') }}
where users_activated > users_signed_up
   or users_activated_and_paid > users_activated