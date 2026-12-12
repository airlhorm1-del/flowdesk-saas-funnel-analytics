"""
load.py: loads generated CSVs into PostgreSQL (database flowdesk, schema raw).

Usage:
  python load.py --all          # every folder in data/
  python load.py 2026-12-13     # one day (a date, or a timestamp such as Airflow's run_after)

Re-running a day never creates duplicates:
- users and events: that day's batch is deleted and inserted again, in one transaction.
- subscriptions: one row per subscription_id, updated in place (upsert), and only if the
  incoming row is at least as recent as the stored one.
Values are stored as text exactly as received (mixed time zones included); dbt staging cleans them.
"""
import argparse
import os
from pathlib import Path

import psycopg

from generate import parse_day

DATA_DIR = Path(__file__).parent / "data"

DDL = """
create schema if not exists raw;

create table if not exists raw.users (
    user_id       bigint primary key,
    full_name     text,
    email         text,
    channel       text,
    signed_up_at  text,
    batch_date    date not null,
    loaded_at     timestamptz not null default now()
);

create table if not exists raw.events (
    event_id      text primary key,
    user_id       bigint,
    event_type    text,
    event_at      text,
    plan          text,
    previous_plan text,
    batch_date    date not null,
    loaded_at     timestamptz not null default now()
);

create table if not exists raw.subscriptions (
    subscription_id   bigint primary key,
    user_id           bigint,
    plan              text,
    monthly_price_eur numeric(10, 2),
    started_at        text,
    cancelled_at      text,
    ended_at          text,
    updated_at        text,
    batch_date        date not null,
    loaded_at         timestamptz not null default now()
);
"""

USER_COLS = "user_id, full_name, email, channel, signed_up_at"
EVENT_COLS = "event_id, user_id, event_type, event_at, plan, previous_plan"
SUB_COLS = "subscription_id, user_id, plan, monthly_price_eur, started_at, cancelled_at, ended_at, updated_at"


def connect():
    env = {}
    for line in (Path(__file__).parent / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith("DB_")})
    return psycopg.connect(host=env["DB_HOST"], port=env["DB_PORT"], dbname=env["DB_NAME"],
                           user=env["DB_USER"], password=env["DB_PASSWORD"])


def copy_csv(cur, table, cols, path):
    # CSV format: an empty unquoted field becomes NULL
    with cur.copy(f"copy {table} ({cols}) from stdin with (format csv, header true)") as cp:
        with open(path, "rb") as f:
            while chunk := f.read(1 << 16):
                cp.write(chunk)


def load_day(conn, day):
    folder = DATA_DIR / day
    if not folder.is_dir():
        raise SystemExit(f"No generated data for {day} (run generate.py first)")
    with conn.transaction(), conn.cursor() as cur:
        # users and events: replace the whole day's batch
        for table, cols, file in [("raw.users", USER_COLS, "users.csv"),
                                  ("raw.events", EVENT_COLS, "events.csv")]:
            cur.execute(f"delete from {table} where batch_date = %s", (day,))
            cur.execute(f"create temp table stage on commit drop as select {cols} from {table} with no data")
            copy_csv(cur, "stage", cols, folder / file)
            cur.execute(f"insert into {table} ({cols}, batch_date) select {cols}, %s from stage", (day,))
            n = cur.rowcount
            cur.execute("drop table stage")
            print(f"  {day} {table}: {n} rows")

        # subscriptions: upsert latest state per subscription_id
        cur.execute(f"create temp table stage on commit drop as select {SUB_COLS} from raw.subscriptions with no data")
        copy_csv(cur, "stage", SUB_COLS, folder / "subscriptions.csv")
        cur.execute(f"""
            insert into raw.subscriptions ({SUB_COLS}, batch_date)
            select {SUB_COLS}, %s from stage
            on conflict (subscription_id) do update set
                plan = excluded.plan, monthly_price_eur = excluded.monthly_price_eur,
                started_at = excluded.started_at, cancelled_at = excluded.cancelled_at,
                ended_at = excluded.ended_at, updated_at = excluded.updated_at,
                batch_date = excluded.batch_date, loaded_at = now()
            where excluded.updated_at::timestamptz >= raw.subscriptions.updated_at::timestamptz
        """, (day,))
        print(f"  {day} raw.subscriptions: {cur.rowcount} rows upserted")
        cur.execute("drop table stage")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("day", nargs="?", help="day to load (date or timestamp)")
    p.add_argument("--all", action="store_true", help="load every folder in data/")
    a = p.parse_args()
    if not a.all and not a.day:
        p.error("give a day or --all")
    days = sorted(f.name for f in DATA_DIR.iterdir()) if a.all else [parse_day(a.day).isoformat()]
    with connect() as conn:
        conn.execute(DDL)
        conn.commit()
        for day in days:
            load_day(conn, day)
    print(f"Loaded {len(days)} day(s)")


if __name__ == "__main__":
    main()
