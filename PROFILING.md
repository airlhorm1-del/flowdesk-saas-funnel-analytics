# FlowDesk data profiling: what staging found and removed

Data: 1 June – 13 December 2026 (Berlin days), as of 13 December 2026.
The numbers grow every day. Run `profiling.sql` to get the current numbers
(it is read-only and runs after `dbt build`). Rules come from [metrics.md](metrics.md).

## Summary

| Table | Raw | Removed | Staging |
|---|---:|---:|---:|
| Users | 10,266 | 415 (144 test accounts + 271 bots) | 9,851 |
| Events | 25,991 | 1,447 (824 of removed users + 0 more than 24 h before sign-up + 623 duplicates) | 24,544 (159 time-corrected) |
| Subscriptions | 1,169 | 40 (all of test accounts) | 1,129 |

Staging does the steps in this order: remove users, then their events and subscriptions,
then events more than 24 h before sign-up, then duplicates. Events up to 24 h early are kept,
with their time set to the sign-up time. Each count above is for its own step, so they add up.

## Problems found

### 1. Test accounts: 144 users removed
- **Found:** emails at `@flowdesk-test.com`. 43 of them are written in mixed case
  (`QA.…@FlowDesk-Test.com`), so the check ignores case.
- **Why removed:** metrics.md says real users exclude test accounts. These are internal QA accounts.
  QA also tests the payment flow, so their 40 subscriptions and all their events are removed with them.

### 2. Bots: 271 users removed
- **Found:** 27 bursts of 5 or more sign-ups, each within 10 seconds of the previous one. 375 users signed up in these bursts.
  - 10 bursts are pure bots. Nobody in them did anything after signing up.
  - 17 bursts are real teams signing up together. 104 of their users went on to use the product, so they are **kept**.
  - Removed: 271 users, who were both in a burst **and** had no activity after sign-up.
- **Why:** metrics.md requires both conditions. Inactive real users who did *not* sign up in a burst are kept,
  because they are part of the drop-off.
- **Edge case:** on 12 December, 2 team members who signed up with their colleagues had done nothing yet, so the
  rule counted them as bots. One of them became active on 13 December and is now a real user. The other one
  is still a bot. The check runs again on every build, so a burst user who becomes active later counts as real
  from that day on, with all their events (see "Incremental model check").
- **Settings:** the 10 seconds and the burst size of 5 are dbt vars (`bot_burst_gap_seconds`, `bot_burst_min_size`)
  in `dbt_project.yml`.

### 3. Events timed before sign-up: 159 corrected, 0 dropped
- **Found:** events whose time is earlier than the user's sign-up. In this data they are all
  2 minutes to 4 hours early, so none are more than 24 hours early.
- **Rule (metrics.md):** these are clock errors.
  - Events up to 24 hours early are **kept**, with their time set to the sign-up time and `is_time_corrected = true`.
    The time as received stays in `original_event_at_utc`.
  - Events more than 24 hours early are **dropped**.

  | Event type | Corrected | Users | Dropped (> 24 h) |
  |---|---:|---:|---:|
  | created_project | 131 | 131 | 0 |
  | invited_teammate | 26 | 26 | 0 |
  | started_subscription | 1 | 1 | 0 |
  | cancelled_subscription | 1 | 1 | 0 |

  **157 of the 159 are `created_project` or `invited_teammate`**, the two actions that define activation.
  (Before the whole-second duplicate fix in section 4, this was 162 on the same data. 3 corrected events
  had been sent twice, with the copies written at different precision. Both copies were corrected, and now
  only one of each pair is kept.)
- **Effect on activation**, measured on 12 December when the rule changed (real users who signed up at least
  14 days ago: 8,946 users):

  | Rule | Activated | Activation rate |
  |---|---:|---:|
  | Before: all events before sign-up dropped | 2,112 | 23.61% |
  | After: up to 24 h early kept, time corrected | 2,156 | 24.10% |

  **44 more users are now activated, and nobody lost activation.**
  Altogether, 57 activated users have at least one corrected event.
  For 44 of them, the corrected event is what makes them activated.
- **Why 161 and not 162** (12 December): under the old rule 162 events were dropped. One `invited_teammate` event had been sent twice,
  and both copies were timed before sign-up. Before, both were dropped as clock errors. Now one copy is kept
  (corrected) and the other is dropped as a duplicate.
- **Duplicates and corrected times:** duplicates are matched on the original time (to the whole second), before
  correcting it. So two different events that are both moved to the sign-up time are never mistaken for duplicates.
- **Bot rule:** a corrected event counts as activity at sign-up, so the bot check counts it too.
  Bot counts did not change (272 on 12 December).
- The subscriptions table is not affected, so subscription and MRR figures are unchanged.

### 4. Duplicate events: 623 dropped
- **Found:** the same event (same user, type, moment as received, and plan) sent twice under a new `event_id`.
  Often the second copy is written in a different time zone, so it only matches after
  the timestamps are converted to one instant.
  Breakdown: created_project 284, signed_up 248, invited_teammate 57, started_subscription 24,
  cancelled_subscription 7, changed_plan 3.
- **Different precision:** UTC timestamps arrive without fractions of a second (`…:23Z`), and Berlin and New York ones
  with microseconds (`…:23.910130+01:00`). The two copies of one event can be less than a second apart, so
  duplicates are matched **to the whole second**.
  - Before this fix (13 December data), 204 duplicates got through: 188 projects or invites, 16 subscription events.
  - The fix changed only `stg_events`. A full refresh showed `fct_funnel`, `fct_retention_cohorts` and
    `fct_mrr_monthly` identical to before (same md5 fingerprint of every row). The funnel uses each user's first
    project and invite, and MRR and retention come from subscriptions.
- **Trade-off:** two *real*, separate events of the same user, type and plan within the same second would be merged into one.
  - Why that is acceptable: a person cannot create two projects or send two invites in the same second through the app.
  - Plan events in the same second would contradict each other (two changes or two cancellations at once).
  - No metric in metrics.md counts how many times an action happened. Activation and conversion use only whether it
    happened and when it first happened, so merging such a pair could not change any of them.
- **Why dropped:** a double-sent event would count the same action twice in funnel steps and conversions.
  Staging keeps one copy: the one with the lowest `event_id`.

### 5. Missing channel: 405 real users labelled `unknown`
- **Found:** sign-ups with an empty channel. The count is after test accounts and bots are removed.
- **Why kept:** metrics.md says to label them "unknown" and keep the user. They are about 4% of real users.

### 6. Mixed time zones: all timestamps converted (nothing removed)
- **Found:** timestamps arrive as text in three different formats:

  | Column | UTC (`Z`) | Berlin (`+01:00`/`+02:00`) | New York (`-05:00`/`-04:00`) |
  |---|---:|---:|---:|
  | users.signed_up_at | 5,086 | 3,641 | 1,539 |
  | events.event_at | 13,060 | 9,049 | 3,882 |

- **Fix:** staging converts each timestamp to a single instant (`*_utc`, timestamptz), then adds Berlin time (`*_berlin`)
  and a Berlin date (`signup_date_berlin`, `event_date_berlin`). Metrics.md says reporting uses Berlin time.
  Subscriptions arrive in UTC only. UTC values have no fractions of a second; the others do (see section 4).

## Privacy
Staging outputs IDs only. A check of the `analytics` schema finds no name or email columns (GDPR, metrics.md).
Emails are read inside `stg_users` only to spot test accounts, and they are not passed on.

## Other things worth knowing
- 30 subscriptions are cancelled but still running: `cancelled_at` is set and `ended_at` is empty. A cancellation
  only takes effect at the end of the paid month, and `ended_at` is filled in on that day.
- A plan change ends one subscription row and starts a new one. So 1,129 subscription rows are not 1,129 customers.
- Every test passes (57, including the marts' tests). The staging ones: unique, not_null, accepted_values,
  relationships, plus "no events before sign-up" and "no duplicate events" (to the whole second).
  `is_time_corrected` is tested never to be null.

## Incremental model check

Step 5 made `stg_events` incremental (`unique_key = event_key`, merge, lookback `events_lookback_days = 3`
batch days). Check run on 13 December 2026, with data up to 13 December.
"Match" means the row count, the totals below **and** an md5 fingerprint of every row are identical.

**How it was tested**
1. **Baseline:** full refresh on all data.
2. **Day-by-day replay:** raw users and events for 7–13 December were removed and the rest built with a full refresh.
   Then each of the 7 days was loaded and built incrementally, one at a time.
   Along the way, 5 burst users who were bots on their sign-up day became real the next day,
   and their earlier events were picked up.
3. **Scenarios** that the generator does not produce by itself, added to raw as arriving on 13 December:

   | Scenario | Expected | Result |
   |---|---|---|
   | E1 late duplicate of an October event, higher `event_id` | no new row, stored id kept | 1 row, id unchanged |
   | E2 late duplicate of a November event, lower `event_id` | no new row, lower id wins (as in a full refresh) | 1 row, id replaced |
   | E3 late duplicate of a corrected clock-error event | no new row, still corrected | 1 row, `is_time_corrected` true |
   | E4 new event arriving now, timed in September | added (lookback is by arrival day) | added |
   | E5 bot from July becomes active (signed up outside the lookback) | all events appear, incl. July `signed_up` | 2 events, July one included |
   | U6 real inactive user, 4 more sign-ups seconds later | becomes a bot, rows removed | 0 rows left |

   Each scenario was built incrementally first, then compared with a full refresh of the same data.
   Afterwards the scenario rows were deleted, and raw was confirmed identical to the generator's data again.

**Results**

| Table | Baseline (full refresh) | Replay vs baseline | Scenarios: incremental vs full refresh |
|---|---|---|---|
| stg_events | 24,748 rows, 9,851 users, 162 corrected | match | match (24,750 rows) |
| fct_funnel | 130 rows; signed up 8,986, activated 2,168, activated and paid 666 | match | match |
| fct_retention_cohorts | 21 rows; cohort customers 2,930, active 2,680 (sums over rows) | match | match |
| fct_mrr_monthly | 6 rows; new 16,909, churn −1,758, ending 49,075 EUR (sums over months) | match | match |
| raw (users, events, subscriptions) | 10,266 / 25,991 / 1,169 rows | match after replay | match after cleanup |

All 57 tests passed after every build. These numbers are from before the whole-second duplicate fix (section 4).
The fix removed 204 rows from `stg_events` (now 24,544) and left the three marts identical.

**Bots who become real, and the opposite.** The bot filter stays in `stg_events`, so it still holds real users only,
and nothing downstream changed. Each incremental run also:
- pulls in **all** raw events of users who are in `stg_users` but have no rows yet. This is a burst user who was a bot
  until they acted, however old their sign-up (E5).
- deletes the rows of users who are no longer real, using a `post_hook` (U6).

**Limit:** reloading a raw day older than the lookback (e.g. `load.py 2026-10-01`) is not picked up incrementally.
Run `dbt build --full-refresh` after such a reload.
