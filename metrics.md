# FlowDesk metric definitions

These rules are agreed. Every model, test and chart must follow them.

## Users
- **Real user:** anyone who signed up, except test accounts (emails ending @flowdesk-test) and bots.
- **Bot:** part of a burst of sign-ups seconds apart AND no activity after signing up. Both conditions are needed. Inactive real users are kept, because they are part of the drop-off.
- **Sign-up date:** when the account was created. Stored in UTC, reported in Berlin time.
- **Channel:** where the user came from at sign-up (Google ads, LinkedIn, referral, organic search). If missing, it is labelled "unknown" and the user is kept.
- Events timed up to 24 hours before sign-up are clock errors: kept, with their time set to the sign-up time and is_time_corrected = true. Events more than 24 hours early are dropped. Both are counted in PROFILING.md.

## Funnel
- **Activated:** created a project AND invited a teammate, both within 7 days of signing up.
- **Days to activate:** days from sign-up until the later of those two actions.
- **Trial:** the 14 days after sign-up.
- **Converted (paying):** started a paid plan (Starter EUR 12 or Pro EUR 29 per month).
- **Immature users:** users who signed up less than 14 days ago are left out of funnel rates, because they have not had time to activate or finish the trial.

## Subscriptions and revenue
- **Active subscriber:** has a paid plan running on the last day of the month.
- **Churned:** active at the end of last month, not active at the end of this month.
- **Churn rate:** churned customers / active subscribers at the start of the month.
- **MRR:** total monthly price of all active subscriptions at month end.
- **MRR movements:** new (first payment), upgrade (Starter to Pro, +17), downgrade (Pro to Starter, -17), churn (full amount lost).
- **Retention cohort:** customers grouped by the month they first paid. Month 1, 2, 3 retention = % of that group still active.

## Events the data must contain
signed_up, created_project, invited_teammate, started_subscription, changed_plan, cancelled_subscription

## Privacy
Analysis tables use IDs only, no names or emails (GDPR).