# FlowDesk data profiling: what staging found and removed

Data: 1 June – 12 December 2026 (Berlin days), as of 12 December 2026.
The numbers grow every day. Run `profiling.sql` to get the current numbers
(it is read-only and runs after `dbt build`). Rules come from [metrics.md](metrics.md).

## Summary

| Table | Raw | Removed | Staging |
|---|---:|---:|---:|
| Users | 10,223 | 416 (144 test accounts + 272 bots) | 9,807 |
| Events | 25,840 | 1,242 (825 of removed users + 0 more than 24 h before sign-up + 417 duplicates) | 24,598 (161 time-corrected) |
| Subscriptions | 1,153 | 40 (all of test accounts) | 1,113 |

Staging does the steps in this order: remove users, then their events and subscriptions,
then events more than 24 h before sign-up, then duplicates. Events up to 24 h early are kept,
with their time set to the sign-up time. Each count above is for its own step, so they add up.

## Problems found

### 1. Test accounts: 144 users removed
- **Found:** emails at `@flowdesk-test.com`. 43 of them are written in mixed case
  (`QA.…@FlowDesk-Test.com`), so the check ignores case.
- **Why removed:** metrics.md says real users exclude test accounts. These are internal QA accounts.
  QA also tests the payment flow, so their 40 subscriptions and all their events are removed with them.

### 2. Bots: 272 users removed
- **Found:** 27 bursts of 5 or more sign-ups, each within 10 seconds of the previous one. 375 users signed up in these bursts.
  - 10 bursts are pure bots. Nobody in them did anything after signing up.
  - 17 bursts are real teams signing up together. 103 of their users went on to use the product, so they are **kept**.
  - Removed: 272 users, who were both in a burst **and** had no activity after sign-up.
- **Why:** metrics.md requires both conditions. Inactive real users who did *not* sign up in a burst are kept,
  because they are part of the drop-off.
- **Edge case:** 2 of the 272 were team members who signed up with their colleagues but never did anything.
  The rule correctly counts them as bots. Staging is made of views, so the check runs again on every build.
  A burst user who becomes active later is counted as real from that day on.
- **Settings:** the 10 seconds and the burst size of 5 are dbt vars (`bot_burst_gap_seconds`, `bot_burst_min_size`)
  in `dbt_project.yml`.

### 3. Events timed before sign-up: 161 corrected, 0 dropped
- **Found:** events whose time is earlier than the user's sign-up. In this data they are all
  2 minutes to 4 hours early, so none are more than 24 hours early.
- **Rule (metrics.md):** these are clock errors.
  - Events up to 24 hours early are **kept**, with their time set to the sign-up time and `is_time_corrected = true`.
    The time as received stays in `original_event_at_utc`.
  - Events more than 24 hours early are **dropped**.

  | Event type | Corrected | Users | Dropped (> 24 h) |
  |---|---:|---:|---:|
  | created_project | 133 | 130 | 0 |
  | invited_teammate | 26 | 26 | 0 |
  | started_subscription | 1 | 1 | 0 |
  | cancelled_subscription | 1 | 1 | 0 |

  **159 of the 161 are `created_project` or `invited_teammate`**, the two actions that define activation.
- **Effect on activation** (real users who signed up at least 14 days ago: 8,946 users):

  | Rule | Activated | Activation rate |
  |---|---:|---:|
  | Before: all events before sign-up dropped | 2,112 | 23.61% |
  | After: up to 24 h early kept, time corrected | 2,156 | 24.10% |

  **44 more users are now activated, and nobody lost activation.**
  Altogether, 57 activated users have at least one corrected event.
  For 44 of them, the corrected event is what makes them activated.
- **Why 161 and not 162:** under the old rule 162 events were dropped. One `invited_teammate` event had been sent twice,
  and both copies were timed before sign-up. Before, both were dropped as clock errors. Now one copy is kept
  (corrected) and the other is dropped as a duplicate.
- **Duplicates and corrected times:** duplicates are matched on the original time, before correcting it. So two
  different events that are both moved to the sign-up time are never mistaken for duplicates.
- **Bot rule:** a corrected event counts as activity at sign-up, so the bot check counts it too.
  Bot counts did not change (272).
- The subscriptions table is not affected, so subscription and MRR figures are unchanged.

### 4. Duplicate events: 417 dropped
- **Found:** the same event (same user, type, moment as received, and plan) sent twice under a new `event_id`.
  Often the second copy is written in a different time zone, so it only matches after
  the timestamps are converted to one instant.
  Breakdown: signed_up 248, created_project 123, invited_teammate 29, started_subscription 12,
  cancelled_subscription 4, changed_plan 1.
- **Why dropped:** a double-sent event would count the same action twice in funnel steps and conversions.
  Staging keeps one copy: the one with the lowest `event_id`.

### 5. Missing channel: 404 real users labelled `unknown`
- **Found:** sign-ups with an empty channel. The count is after test accounts and bots are removed.
- **Why kept:** metrics.md says to label them "unknown" and keep the user. They are about 4% of real users.

### 6. Mixed time zones: all timestamps converted (nothing removed)
- **Found:** timestamps arrive as text in three different formats:

  | Column | UTC (`Z`) | Berlin (`+01:00`/`+02:00`) | New York (`-05:00`/`-04:00`) |
  |---|---:|---:|---:|
  | users.signed_up_at | 5,066 | 3,627 | 1,530 |
  | events.event_at | 12,989 | 8,993 | 3,858 |

- **Fix:** staging converts each timestamp to a single instant (`*_utc`, timestamptz), then adds Berlin time (`*_berlin`)
  and a Berlin date (`signup_date_berlin`, `event_date_berlin`). Metrics.md says reporting uses Berlin time.
  Subscriptions arrive in UTC only.

## Privacy
Staging outputs IDs only. A check of the `analytics` schema finds no name or email columns (GDPR, metrics.md).
Emails are read inside `stg_users` only to spot test accounts, and they are not passed on.

## Other things worth knowing
- 30 subscriptions are cancelled but still running: `cancelled_at` is set and `ended_at` is empty. A cancellation
  only takes effect at the end of the paid month, and `ended_at` is filled in on that day.
- A plan change ends one subscription row and starts a new one. So 1,113 subscription rows are not 1,113 customers.
- Every test passes (31: unique, not_null, accepted_values, relationships, plus two custom ones for
  "no events before sign-up" and "no duplicate events"). `is_time_corrected` is tested never to be null.
