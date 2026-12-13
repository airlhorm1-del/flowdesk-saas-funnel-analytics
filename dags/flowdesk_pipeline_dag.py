"""
flowdesk_pipeline: runs the FlowDesk pipeline every day at 20:30 Berlin time.
1. generate:  the fake product creates that Berlin day's users, events and subscriptions (CSV)
2. load:      loads that day into PostgreSQL (database flowdesk, schema raw); safe to re-run
3. dbt_build: builds all dbt models and runs all tests
4. build_dashboard: writes dashboard/*.html (Funnel, Retention, MRR, Channels, Data quality)

This file lives in ~/flowdesk_pipeline/dags/. Airflow sees it through a symlink in
~/shop_pipeline/airflow/dags/ (the dags folder the running Airflow already uses).
History is created once with `generate.py --backfill` and `load.py --all`, so catchup is off.
"""
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, CronTriggerTimetable

PROJECT = "/home/elom/flowdesk_pipeline"
# run_after is set for scheduled and manual runs alike; the scripts turn it into the Berlin day
RUN_DAY = "'{{ dag_run.run_after }}'"

default_args = {
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="flowdesk_pipeline",
    description="Daily FlowDesk data: generate, load into PostgreSQL, dbt build and test, dashboard",
    # 20:30 Europe/Berlin all year round (stays 20:30 when the clocks change)
    schedule=CronTriggerTimetable("30 20 * * *", timezone="Europe/Berlin"),
    start_date=datetime(2026, 12, 12),
    catchup=False,
    default_args=default_args,
    tags=["practice", "dbt", "flowdesk"],
) as dag:

    generate = BashOperator(
        task_id="generate",
        bash_command=f"cd {PROJECT} && .venv/bin/python generate.py {RUN_DAY}",
    )

    load = BashOperator(
        task_id="load",
        bash_command=f"cd {PROJECT} && .venv/bin/python load.py {RUN_DAY}",
    )

    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=(
            f"cd {PROJECT}/flowdesk_dbt && set -a && . ../.env && set +a "
            f"&& ../.venv-dbt/bin/dbt build --profiles-dir ."
        ),
    )

    build_dashboard = BashOperator(
        task_id="build_dashboard",
        bash_command=f"cd {PROJECT} && .venv/bin/python build_dashboard.py",
    )

    generate >> load >> dbt_build >> build_dashboard
