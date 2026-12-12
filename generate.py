"""
generate.py: fake FlowDesk product data (users, events, subscriptions).

Usage:
  python generate.py --backfill          # every day from 2026-06-01 to today (Berlin)
  python generate.py 2026-12-13          # one day (a date, or a timestamp such as Airflow's run_after)

Output: data/<YYYY-MM-DD>/users.csv, events.csv, subscriptions.csv (one folder per Berlin day).

How it stays repeatable and never leaks the future:
- Each user's whole life is decided at sign-up from a random generator seeded with SEED + user_id,
  so the same day always produces exactly the same rows.
- A day's files only contain what happened on that Berlin day. A subscription row is written on
  every day it changes (started, cancelled, ended), showing its state as of that day only.

Planted data problems (staging must clean these): duplicate events, test accounts, events timed
before sign-up, missing channel, bot sign-up bursts, timestamps written in mixed time zones.
"""
import argparse
import csv
import math
import random
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SEED = 42
START = date(2026, 6, 1)
BERLIN = ZoneInfo("Europe/Berlin")
NEW_YORK = ZoneInfo("America/New_York")
DATA_DIR = Path(__file__).parent / "data"

PRICES = {"starter": 12, "pro": 29}

# Channel behaviour. google_ads: many sign-ups, few payers. referral: fewer sign-ups, better payers.
CHANNELS = {
    #                share  project invite  pay_base  pro_share  churn_factor
    "google_ads":     (0.40, 0.65, 0.22, 0.030, 0.20, 1.3),
    "organic_search": (0.27, 0.75, 0.38, 0.060, 0.30, 1.0),
    "linkedin":       (0.20, 0.75, 0.40, 0.060, 0.40, 1.0),
    "referral":       (0.13, 0.85, 0.60, 0.090, 0.40, 0.6),
}
INVITE_PAY_MULTIPLIER = 5.0              # inviting a teammate makes paying ~5x more likely
BROKEN_INVITES = (date(2026, 8, 17), date(2026, 8, 23))  # invite emails "down": activation drops
BROKEN_INVITE_FACTOR = 0.15
MISSING_CHANNEL_RATE = 0.04
DUPLICATE_EVENT_RATE = 0.025
CLOCK_ERROR_RATE = 0.02                  # one event of the user is timed before sign-up
BOT_DAY_RATE = 0.05                      # chance a day has a bot burst
TEAM_DAY_RATE = 0.08                     # chance a day has a real team signing up together

FIRST = ["Anna", "Ben", "Clara", "David", "Elif", "Felix", "Greta", "Hannah", "Ivan", "Jonas",
         "Katrin", "Lukas", "Mia", "Noah", "Olga", "Paul", "Rosa", "Sven", "Tara", "Yusuf"]
LAST = ["Schmidt", "Mueller", "Weber", "Fischer", "Wagner", "Becker", "Hoffmann", "Kaya",
        "Novak", "Rossi", "Jansen", "Petrov", "Klein", "Wolf", "Braun", "Lange"]
DOMAINS = ["gmail.com", "outlook.com", "web.de", "gmx.de", "posteo.de", "proton.me"]


# ---------- helpers ----------

def berlin_date(ts_utc):
    return ts_utc.astimezone(BERLIN).date()


def berlin_day_start(d):
    return datetime.combine(d, time(0), BERLIN).astimezone(timezone.utc)


def fmt_ts(ts_utc, r):
    """Mixed time zones (planted). Only zones at or behind Berlin, so the text never shows a later day."""
    x = r.random()
    if x < 0.5:
        return ts_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    if x < 0.85:
        return ts_utc.astimezone(BERLIN).isoformat(sep=" ")
    return ts_utc.astimezone(NEW_YORK).isoformat()


def add_months(ts, n):
    m = ts.month - 1 + n
    y, m = ts.year + m // 12, m % 12 + 1
    days_in_month = [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return ts.replace(year=y, month=m, day=min(ts.day, days_in_month))


def new_id(r):
    return str(uuid.UUID(int=r.getrandbits(128)))


def poisson(r, mu):
    return max(0, round(r.gauss(mu, math.sqrt(mu))))


def local_time_on(d, r, business_hours=True):
    """A random moment on Berlin day d, mostly in working hours."""
    hour = min(23.99, max(0.0, r.gauss(13, 4))) if business_hours else r.uniform(0, 24)
    local = datetime.combine(d, time(0), BERLIN) + timedelta(hours=hour)
    return local.replace(microsecond=0).astimezone(timezone.utc)


# ---------- one day's sign-ups ----------

def signups_for_day(d):
    """All accounts created on Berlin day d: (user_id, kind, channel, signed_up_utc)."""
    r = random.Random(f"{SEED}-day-{d}")
    days_in = (d - START).days
    mu = 40 * (1 + 0.004 * days_in) * (0.6 if d.weekday() >= 5 else 1.0)
    rows = []
    seq = iter(range(1, 1000))

    def uid():
        return int(d.strftime("%Y%m%d")) * 1000 + next(seq)

    def pick_channel():
        return r.choices(list(CHANNELS), weights=[c[0] for c in CHANNELS.values()])[0]

    for _ in range(poisson(r, mu)):
        rows.append((uid(), "normal", pick_channel(), local_time_on(d, r)))
    for _ in range(r.choice([0, 0, 1, 1, 2])):                       # planted: test accounts
        rows.append((uid(), "test", pick_channel(), local_time_on(d, r)))
    if r.random() < BOT_DAY_RATE:                                     # planted: bot burst
        t = local_time_on(d, r, business_hours=False)
        for _ in range(r.randint(15, 40)):
            rows.append((uid(), "bot", r.choice(["google_ads", None]), t))
            t += timedelta(seconds=r.randint(1, 4))
    if r.random() < TEAM_DAY_RATE:                                    # real team, burst but active
        t = local_time_on(d, r)
        for _ in range(r.randint(5, 7)):
            rows.append((uid(), "team", "referral", t))
            t += timedelta(seconds=r.randint(2, 9))
    return rows


# ---------- one user's life ----------

def simulate_user(user_id, kind, channel, signed_up):
    """Return (user_row, events, subscriptions). Times are UTC datetimes, decided once at sign-up."""
    r = random.Random(f"{SEED}-user-{user_id}")
    first, last = r.choice(FIRST), r.choice(LAST)
    if kind == "test":
        email = f"qa.{first.lower()}{user_id % 1000}@flowdesk-test.com"
        if r.random() < 0.3:
            email = email.replace("qa.", "QA.").replace("flowdesk-test", "FlowDesk-Test")
    elif kind == "bot":
        email = f"{''.join(r.choices('abcdefghijkmnpqrstuvwxyz23456789', k=9))}@mailbox-{r.randint(1, 99)}.net"
    else:
        email = f"{first.lower()}.{last.lower()}{user_id % 1000}@{r.choice(DOMAINS)}"
    shown_channel = None if r.random() < MISSING_CHANNEL_RATE else channel   # planted: missing channel
    user = {"user_id": user_id, "full_name": f"{first} {last}", "email": email,
            "channel": shown_channel, "signed_up_at": signed_up}

    events = [[signed_up, "signed_up", None, None]]
    subs = []
    share, p_project, p_invite, pay_base, pro_share, churn_factor = CHANNELS[channel or "google_ads"]
    if kind in ("team", "test"):
        p_project, p_invite = 0.97, 0.9
    if kind == "bot":                                                 # bots never do anything else
        p_project, pay_base = 0.0, 0.0

    invited = False
    if r.random() < p_project:
        t_project = signed_up + timedelta(hours=r.expovariate(1 / 30))
        events.append([t_project, "created_project", None, None])
        for _ in range(r.choice([0, 0, 0, 1, 2])):                   # some more projects later
            events.append([t_project + timedelta(days=r.uniform(1, 40)), "created_project", None, None])
        if BROKEN_INVITES[0] <= berlin_date(signed_up) <= BROKEN_INVITES[1]:
            p_invite *= BROKEN_INVITE_FACTOR
        if r.random() < p_invite:
            invited = True
            events.append([t_project + timedelta(hours=r.expovariate(1 / 40)), "invited_teammate", None, None])

    p_pay = min(0.9, pay_base * (INVITE_PAY_MULTIPLIER if invited else 1))
    if kind == "test":
        p_pay = 0.3                                                   # QA tests the payment flow
    if r.random() < p_pay:
        start = signed_up + timedelta(days=r.uniform(2, 16))
        plan = "pro" if r.random() < pro_share else "starter"
        events.append([start, "started_subscription", plan, None])
        sub_n = 1
        cur = {"start": start, "plan": plan, "cancelled": None, "ended": None}
        horizon = signed_up + timedelta(days=730)
        k = 0
        while add_months(start, k) < horizon:
            p0, p1 = add_months(start, k), add_months(start, k + 1)
            churn = (0.08 if cur["plan"] == "starter" else 0.05) * churn_factor
            u = r.random()
            if u < churn:                                             # cancel: runs to end of paid month
                cur["cancelled"] = p0 + (p1 - p0) * r.uniform(0.05, 0.95)
                cur["ended"] = p1
                events.append([cur["cancelled"], "cancelled_subscription", cur["plan"], None])
                break
            switch = 0.04 if cur["plan"] == "starter" else 0.025      # upgrade / downgrade
            if u < churn + switch:
                t = p0 + (p1 - p0) * r.uniform(0.1, 0.9)
                new_plan = "pro" if cur["plan"] == "starter" else "starter"
                cur["ended"] = t
                subs.append((user_id * 100 + sub_n, cur))
                events.append([t, "changed_plan", new_plan, cur["plan"]])
                sub_n += 1
                cur = {"start": t, "plan": new_plan, "cancelled": None, "ended": None}
            k += 1
        subs.append((user_id * 100 + sub_n, cur))

    # planted: one event timed before sign-up (clock error), mostly project/invite
    if kind == "normal" and len(events) > 1 and r.random() < CLOCK_ERROR_RATE:
        candidates = [e for e in events if e[1] in ("created_project", "invited_teammate")] or events[1:]
        r.choice(candidates)[0] = signed_up - timedelta(minutes=r.uniform(2, 240))

    out = []
    for ts, etype, plan, prev in events:
        e = {"event_id": new_id(r), "user_id": user_id, "event_type": etype, "event_at": ts,
             "plan": plan, "previous_plan": prev, "fmt": fmt_ts(ts, r)}
        out.append(e)
        if r.random() < DUPLICATE_EVENT_RATE:                         # planted: duplicate event
            out.append({**e, "event_id": new_id(r), "fmt": fmt_ts(ts, r)})
    user["fmt"] = fmt_ts(signed_up, r)
    return user, out, subs


# ---------- write one Berlin day ----------

def build_days(first_day, last_day):
    """Simulate every user from START to last_day; return {day: (users, events, subs)} for first_day..last_day."""
    out = {first_day + timedelta(n): ([], [], []) for n in range((last_day - first_day).days + 1)}
    d = START
    while d <= last_day:
        for user_id, kind, channel, signed_up in signups_for_day(d):
            user, events, subs = simulate_user(user_id, kind, channel, signed_up)
            if d in out:
                out[d][0].append(user)
            for e in events:
                # a clock-error event arrives with the user's sign-up batch, never before it
                day = max(berlin_date(e["event_at"]), d)
                if day in out:
                    out[day][1].append(e)
            for sub_id, s in subs:
                change_days = {berlin_date(t) for t in (s["start"], s["cancelled"], s["ended"]) if t}
                for day in change_days:
                    if day in out:
                        out[day][2].append(sub_snapshot(user_id, sub_id, s, day))
        d += timedelta(1)
    return out


def sub_snapshot(user_id, sub_id, s, day):
    """The subscription as it looked at the end of Berlin day `day` (no later dates)."""
    cutoff = berlin_day_start(day + timedelta(1))
    known = {k: (s[k] if s[k] and s[k] < cutoff else None) for k in ("start", "cancelled", "ended")}
    updated = max(t for t in known.values() if t)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ") if t else None
    return {"subscription_id": sub_id, "user_id": user_id, "plan": s["plan"],
            "monthly_price_eur": PRICES[s["plan"]], "started_at": iso(known["start"]),
            "cancelled_at": iso(known["cancelled"]), "ended_at": iso(known["ended"]),
            "updated_at": iso(updated)}


def write_day(day, users, events, subs):
    folder = DATA_DIR / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True)

    def write(name, header, rows):
        with open(folder / name, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    users.sort(key=lambda u: u["user_id"])
    events.sort(key=lambda e: (e["event_at"], e["event_id"]))
    subs.sort(key=lambda s: s["subscription_id"])
    write("users.csv", ["user_id", "full_name", "email", "channel", "signed_up_at"],
          [[u["user_id"], u["full_name"], u["email"], u["channel"], u["fmt"]] for u in users])
    write("events.csv", ["event_id", "user_id", "event_type", "event_at", "plan", "previous_plan"],
          [[e["event_id"], e["user_id"], e["event_type"], e["fmt"], e["plan"], e["previous_plan"]] for e in events])
    write("subscriptions.csv", ["subscription_id", "user_id", "plan", "monthly_price_eur", "started_at",
                                "cancelled_at", "ended_at", "updated_at"],
          [list(s.values()) for s in subs])
    return len(users), len(events), len(subs)


def parse_day(value):
    """Accept '2026-12-13' or a timestamp like Airflow's run_after; return the Berlin date."""
    if len(value) == 10:
        return date.fromisoformat(value)
    ts = datetime.fromisoformat(value)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(BERLIN).date()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("day", nargs="?", help="day to generate (default: today in Berlin)")
    p.add_argument("--backfill", action="store_true", help=f"generate every day from {START} to today")
    a = p.parse_args()
    today = datetime.now(BERLIN).date()
    if a.backfill:
        first, last = START, today
    else:
        first = last = parse_day(a.day) if a.day else today
    if first < START:
        raise SystemExit(f"No data before {START}")
    days = build_days(first, last)
    total = [0, 0, 0]
    for day, (u, e, s) in days.items():
        for i, n in enumerate(write_day(day, u, e, s)):
            total[i] += n
    print(f"Generated {first} .. {last}: {total[0]} users, {total[1]} events, {total[2]} subscription rows")


if __name__ == "__main__":
    main()
