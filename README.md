# FlowDesk: where a growing SaaS loses its sign-ups

> **Key findings** (simulated data, as of 15 December 2026)
> - **Where people are lost:** 3 in 4 sign-ups (75.9%) never activate, meaning they never create a project and invite a teammate in week 1.
> - **What separates payers:** the teammate invite. 67% of payers invite a teammate in their first week, against 19% of non-payers.
> - **Best channel:** 27.9% of referral sign-ups pay, against 4.5% from Google Ads.
> - **Fix first:** prompt an invite right after the first project, and remind non-activated users on day 2. Test this on half of new users first.

An end-to-end analytics project. It covers simulated product data, a daily pipeline, tested data models and a dashboard, and it ends in a business answer.

![Funnel page of the dashboard](docs/screenshots/index.png)

## The business question

FlowDesk is a made-up project and invoicing tool for small teams. New users get a 14-day free trial, then pay for Starter (EUR 12 a month) or Pro (EUR 29 a month).

Sign-ups grew 34% from July to November 2026 (1,332 to 1,790 a month). But only about 1 in 9 sign-ups ever pays: 1,014 of 9,130 mature sign-ups (11.1%, as of 15 December 2026). Most of that growth never turns into revenue. The CEO asks: **where do we lose people, and what should we fix first?**

This project builds the data pipeline needed to answer that, then answers it.

**Short answer:** most new users never reach the moment where the product becomes useful to them, which is creating a project *and* inviting a teammate. Sign-ups are not the problem. Activation is, and the invite is the step that matters most.

## How it works

```mermaid
flowchart LR
    G["Data generator<br/>(Python)"] -->|"daily CSV files"| L["Loader<br/>(Python)"]
    L --> R[("PostgreSQL<br/>raw schema")]
    R --> S["dbt staging<br/>clean + deduplicate<br/>(stg_events is incremental)"]
    S --> I["dbt intermediate<br/>user milestones,<br/>customer MRR by month"]
    I --> M["dbt marts<br/>funnel, retention,<br/>MRR bridge"]
    M --> D["HTML dashboard<br/>(5 pages)"]
    A{{"Airflow<br/>daily 20:30 Berlin"}} -.runs.-> G & L & S & D
```

| Part | What it does |
|---|---|
| **Generator** (`generate.py`) | Simulates FlowDesk users from 1 June 2026, one day at a time. It deliberately adds messy data such as test accounts, bots, duplicates, clock errors, mixed time zones and missing channels, so the cleaning has real work to do. The output is the same on every run. |
| **PostgreSQL** (`load.py`) | Loads each day's files into a `raw` schema. Re-running a day replaces that day, so nothing is ever counted twice. |
| **dbt: staging** | Cleans the raw data: removes test accounts and bots, fixes time zones, corrects clock errors and removes duplicate events. `stg_events` is **incremental**: each day it only processes the latest days of events instead of rebuilding everything. A full rebuild was compared with a day-by-day incremental run, and the results were identical. |
| **dbt: intermediate** | `int_user_milestones` holds one row per user with their sign-up, first project, first invite, activation and first payment. `int_customer_mrr_monthly` holds one row per customer per month with their MRR and what changed. |
| **dbt: marts** | `fct_funnel`, `fct_retention_cohorts` and `fct_mrr_monthly`: the tables the dashboard reads. |
| **Airflow** | Runs generate → load → dbt build (models + tests) → dashboard every day at 20:30 Berlin time. If a test fails, the dashboard is not updated. |
| **Dashboard** (`build_dashboard.py`) | Five static HTML pages: Funnel, Retention, MRR, Channels and Data quality. Each page shows the date its data is from and a one-line definition. |

## Metric definitions

All definitions are agreed in [metrics.md](metrics.md), and every model, test and chart follows them.

- **Real user:** anyone who signed up, except internal test accounts and bots.
- **Bot:** signed up in a burst of sign-ups seconds apart, **and** did nothing afterwards. Both conditions are needed, so inactive real users are kept, because they are part of the drop-off.
- **Activated:** created a project **and** invited a teammate, both within 7 days of signing up.
- **Mature sign-ups:** funnel rates only count users who signed up at least 14 days ago, so that everyone counted has had a full trial.
- **Paying customer:** started a paid plan.
- **MRR (monthly recurring revenue):** the total monthly price of all subscriptions running at month end.
- **Churn rate:** customers who stopped paying this month, divided by paying customers at the start of the month.
- **Retention cohort:** customers grouped by the month they first paid. Month-1 retention is the % of a cohort still paying one month later.
- **Privacy:** analysis tables use IDs only, with no names or emails.

## Data quality decisions

The full write-up, with counts, is in [PROFILING.md](PROFILING.md). The main decisions:

| Problem | Decision |
|---|---|
| Internal test accounts (some with mixed-case emails) | Removed along with their events and payments. The check ignores upper and lower case. |
| Bot sign-ups | Removed only if they came in a burst **and** never did anything. Teams that sign up together look like bursts, so they are kept once they use the product. |
| Events timed before sign-up (device clock errors) | Up to 24 hours early: kept, with the time set to the sign-up time and flagged. More than 24 hours early: dropped. |
| Duplicate events | Matched to the whole second, because one of the source formats drops fractions of a second. Two genuinely identical events in the same second would be merged, which is a rare and acceptable loss. |
| Missing channel | Labelled `unknown` and kept. |
| Three different timestamp formats and time zones | All converted to UTC, and reported in Berlin time. |

## Tests

`dbt build` runs **50 tests** every day, and the pipeline stops if any of them fails:

- **43 standard tests**: IDs are unique and never empty, values are only from the allowed list, and every event belongs to a real user.
- **6 custom tests**, including:
  - **MRR bridge balances:** each month, starting MRR + new + upgrades − downgrades + reactivations − churn must equal ending MRR.
  - Funnel steps never grow (fewer people activate than sign up, and fewer pay than activate).
  - Activation always happens within 7 days.
  - Retention stays between 0% and 100%.
  - No duplicate events, and no events before sign-up.
- **1 unit test** for the **24-hour clock-error rule**. It feeds in made-up events 2 hours and 30 hours before sign-up, then checks that the first is kept and corrected and the second is dropped.

## Findings

Funnel figures use mature sign-ups as of **15 December 2026**. Revenue and retention figures use finished months, up to **November 2026**.

1. **Most people are lost at activation.** About 3 in 4 mature sign-ups (75.9%, or 6,930 of 9,130) never create a project and invite a teammate in their first week. Users who do activate pay about 6 times as often: **30.6% vs 4.9%**.
2. **About 1 in 4 activate, and they do it fast.** Of the users who activate, about 2 in 3 (65%) do it within 3 days and 9 in 10 within 5 days. Anyone who has not activated by day 5 is unlikely to.
3. **Payers mostly stay.** About 19 in 20 (94.3%) are still paying a month later. Newer cohorts stay slightly better: 95.5% for September and 95.4% for October, against 92.6–93.8% for June to August.
4. **The customers who leave are on smaller plans.** In November, revenue churn was **3.6%** (EUR 433 of EUR 12,014). Customer churn was **4.37%**, so the share of revenue lost is smaller than the share of customers lost.
5. **Referral is the best channel.** 27.9% of referred sign-ups pay, against 4.5% from Google Ads. 96.2% of referred customers are still paying after a month, against 91.8% from Google Ads.
6. **The invite is the step that separates payers from non-payers.** Within the first week, 85% of payers and 71% of non-payers create a project, so the gap there is small. The gap at the invite is large: **67% of payers vs 19% of non-payers** invite a teammate.

## Recommendations

1. **Push the invite.** Prompt users to invite a teammate right after they create their first project, and send a reminder on day 2 to users who have not activated. Test this on half of new users first, so its effect can be measured.
2. **Grow referrals.** Referral brings the users most likely to pay and to stay. Add a reward for referring someone.
3. **Judge marketing by paying customers, not sign-ups.** Report paying customers and cost per paying customer for each channel. More sign-ups from the weakest channel add very little revenue.

**Not the priority: retention.** About 19 in 20 payers already stay each month. The bigger gain is getting more sign-ups to activate.

## Limitations

- **The data is simulated.** The patterns were planted by the generator, so this project shows the method, not facts about a real company.
- **There is no ad spend data**, so cost per paying customer cannot be calculated yet. Recommendation 3 needs it.
- **One known definition gap:** a customer who pays and cancels within the same month counts in retention (they belong to a cohort) but never shows any MRR (no plan was running at a month end).
- Retention by channel (finding 5) is calculated from the staging tables, because the retention mart has no channel column.

## Dashboard

| | |
|---|---|
| **Funnel**: sign-ups → activated → paid | **Retention**: cohort heatmap |
| ![Funnel](docs/screenshots/index.png) | ![Retention](docs/screenshots/retention.png) |
| **MRR**: monthly bridge and churn | **Channels**: comparison by channel |
| ![MRR](docs/screenshots/mrr.png) | ![Channels](docs/screenshots/channels.png) |
| **Data quality**: what cleaning removed | |
| ![Data quality](docs/screenshots/data-quality.png) | |

## How to run it

You need Python 3.12 or newer, PostgreSQL and (optionally) Airflow 3.

```bash
# 1. Database: create an empty database you own
createdb flowdesk

# 2. Settings: create a .env file (it is in .gitignore and is never committed)
cat > .env <<'EOF'
DB_HOST=localhost
DB_PORT=5432
DB_NAME=flowdesk
DB_USER=your_user
DB_PASSWORD=your_password
EOF
chmod 600 .env

# 3. Two virtual environments: one for the pipeline, one for dbt
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python3 -m venv .venv-dbt && .venv-dbt/bin/pip install -r requirements-dbt.txt

# 4. Generate and load every day from 1 June 2026 to today
.venv/bin/python generate.py --backfill
.venv/bin/python load.py --all

# 5. Build and test the models
cd flowdesk_dbt && set -a && . ../.env && set +a && ../.venv-dbt/bin/dbt build --profiles-dir . && cd ..

# 6. Build the dashboard, then open dashboard/index.html in a browser
.venv/bin/python build_dashboard.py
```

**Daily runs:** put `dags/flowdesk_pipeline_dag.py` in your Airflow `dags` folder (a symlink works). It runs steps 4–6 for each new day at 20:30 Berlin time.

**Data profiling:** `profiling.sql` contains read-only queries that recount every data problem. Run it after `dbt build`.

## Repository layout

```
generate.py              data generator (simulated FlowDesk users)
load.py                  loads daily files into PostgreSQL (raw schema)
flowdesk_dbt/models/
  staging/               cleaning (stg_users, stg_events [incremental], stg_subscriptions)
  intermediate/          int_user_milestones, int_customer_mrr_monthly
  mart/                  fct_funnel, fct_retention_cohorts, fct_mrr_monthly
flowdesk_dbt/tests/      custom tests (MRR bridge, funnel, retention, events)
dags/                    Airflow DAG
build_dashboard.py       builds the 5 dashboard pages
metrics.md               agreed metric definitions
PROFILING.md             data quality findings and decisions
docs/screenshots/        dashboard screenshots
```
