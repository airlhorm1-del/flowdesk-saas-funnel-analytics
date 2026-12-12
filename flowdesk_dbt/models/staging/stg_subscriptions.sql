-- One row per subscription period (a plan change ends one row and starts the next).
-- Kept only for real users (stg_users). A cancelled subscription stays active until ended_at,
-- the end of the paid month. Times are given in UTC and Berlin time.

with source as (
    select * from {{ source('flowdesk', 'subscriptions') }}
),

typed as (
    select
        subscription_id,
        user_id,
        plan,
        monthly_price_eur,
        started_at::timestamptz    as started_at_utc,
        cancelled_at::timestamptz  as cancelled_at_utc,
        ended_at::timestamptz      as ended_at_utc
    from source
)

select
    s.subscription_id,
    s.user_id,
    s.plan,
    s.monthly_price_eur,
    s.started_at_utc,
    s.started_at_utc at time zone 'Europe/Berlin'    as started_at_berlin,
    s.cancelled_at_utc,
    s.cancelled_at_utc at time zone 'Europe/Berlin'  as cancelled_at_berlin,
    s.ended_at_utc,
    s.ended_at_utc at time zone 'Europe/Berlin'      as ended_at_berlin
from typed as s
inner join {{ ref('stg_users') }} as u on u.user_id = s.user_id
