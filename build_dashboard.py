"""
build_dashboard.py: builds the FlowDesk dashboard (static HTML, no JavaScript, no server).
Reads PostgreSQL (database flowdesk) and writes five pages that link to each other:
  dashboard/index.html         Funnel             (analytics.fct_funnel)
  dashboard/retention.html     Retention heatmap  (analytics.fct_retention_cohorts)
  dashboard/mrr.html           MRR                (analytics.fct_mrr_monthly)
  dashboard/channels.html      Channels           (analytics.fct_funnel)
  dashboard/data-quality.html  Data quality       (raw + staging, read-only; same logic as profiling.sql)
The four business pages read marts only. Definitions come from metrics.md.
Values shown carry data-check="..." attributes so they can be compared with the marts.

Usage:  .venv/bin/python build_dashboard.py
"""
import html
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from load import connect

OUT_DIR = Path(__file__).parent / "dashboard"
BERLIN = ZoneInfo("Europe/Berlin")

# Colours: validated with the dataviz palette checks (dark mode, surface #111A2E).
# Gain/loss pair: blue #338ced / orange #e76624 (CVD dE 27.5, normal dE 33.3, both >= 3:1 contrast).
# Retention ramp: one hue (255), lightness 0.42 -> 0.77, adjacent dL >= 0.09, darkest step 2.04:1 vs surface.
RAMP = ["#3a4e68", "#476892", "#5382be", "#609eec", "#6cbaff"]
RAMP_TEXT = ["#FFFFFF", "#FFFFFF", "#FFFFFF", "#0B1220", "#0B1220"]   # >= 4:1 on each step
RAMP_BINS = [80, 85, 90, 95]                                         # <80, 80-85, 85-90, 90-95, >=95

DEFINITIONS = {
    "funnel": "Activated = created a project AND invited a teammate, both within 7 days of signing up. "
              "Users who signed up less than 14 days ago are left out.",
    "retention": "Customers grouped by the month they first paid; month N retention = % of that group "
                 "still on a paid plan at the end of month N. Finished months only.",
    "mrr": "MRR = total monthly price of all active subscriptions at month end. "
           "Churn rate = churned customers / active subscribers at the start of the month.",
    "channels": "Channel = where the user came from at sign-up; missing is labelled \"unknown\". "
                "Mature users only (signed up 14+ days ago).",
    "quality": "Real user = anyone who signed up, except test accounts and bots (burst of sign-ups seconds apart "
               "AND no activity). Events up to 24 h before sign-up are moved to the sign-up time.",
}
PAGES = [("index.html", "Funnel"), ("retention.html", "Retention"), ("mrr.html", "MRR"),
         ("channels.html", "Channels"), ("data-quality.html", "Data quality")]


# ---------------------------------------------------------------- data

def rows(cur, sql, params=()):
    cur.execute(sql, params)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def query_all(cur):
    d = {}
    d["as_of"] = rows(cur, "select max(as_of_date) as d from analytics.fct_funnel")[0]["d"]
    d["funnel"] = rows(cur, """
        select sum(users_signed_up)               as signed_up,
               sum(users_activated)               as activated,
               sum(users_activated_and_paid)      as activated_paid,
               sum(users_paid_without_activating) as paid_not_activated
        from analytics.fct_funnel""")[0]
    d["channels"] = rows(cur, """
        select channel,
               sum(users_signed_up)                                           as signed_up,
               sum(users_activated)                                           as activated,
               sum(users_activated_and_paid) + sum(users_paid_without_activating) as paid
        from analytics.fct_funnel group by channel order by paid desc, channel""")
    d["retention"] = rows(cur, """
        select cohort_month, months_since_start, activity_month, cohort_customers, customers_active, retention_pct
        from analytics.fct_retention_cohorts order by cohort_month, months_since_start""")
    d["mrr"] = rows(cur, "select * from analytics.fct_mrr_monthly order by month")
    # Data quality: raw vs staging (read-only), the same steps as profiling.sql
    d["quality"] = rows(cur, """
        with u as (select user_id, lower(email) like '%%@flowdesk-test%%' as is_test from raw.users),
        e as (select r.*, r.event_at::timestamptz as ts from raw.events r),
        real_e as (select e.*, s.signed_up_at_utc from e join analytics.stg_users s using (user_id)),
        kept as (select * from real_e where ts >= signed_up_at_utc - interval '24 hours')
        select
          (select count(*) from u)                                          as users_raw,
          (select count(*) from u where is_test)                            as test_accounts,
          (select count(*) from u where not is_test
             and user_id not in (select user_id from analytics.stg_users))  as bots,
          (select count(*) from analytics.stg_users)                        as users_staging,
          (select count(*) from analytics.stg_users where channel = 'unknown') as unknown_channel,
          (select count(*) from e)                                          as events_raw,
          (select count(*) from e) - (select count(*) from real_e)          as events_of_removed_users,
          (select count(*) from real_e
             where ts < signed_up_at_utc - interval '24 hours')             as events_over_24h_dropped,
          (select count(*) from kept) - (select count(*) from analytics.stg_events) as duplicates,
          (select count(*) from analytics.stg_events where is_time_corrected) as time_corrected,
          (select count(*) from analytics.stg_events)                       as events_staging,
          (select count(*) from raw.subscriptions)                          as subs_raw,
          (select count(*) from raw.subscriptions
             where user_id not in (select user_id from analytics.stg_users)) as subs_removed,
          (select count(*) from analytics.stg_subscriptions)                as subs_staging
    """)[0]
    return d


# ---------------------------------------------------------------- formatting

def esc(v):
    return html.escape(str(v))


def fint(n):
    return f"{int(n):,}"


def feur(x):
    return f"€{float(x):,.0f}"


def fsigned_eur(x):
    x = float(x)
    return "€0" if x == 0 else f"{'+' if x > 0 else '−'}€{abs(x):,.0f}"


def fpct(x, digits=1):
    return "–" if x is None else f"{float(x):.{digits}f}%"


def pct(part, whole):
    return None if not whole else 100.0 * float(part) / float(whole)


def fmonth(d, short=False):
    return d.strftime("%b %Y" if short else "%B %Y")


def fday(d):
    return f"{d.day} {d.strftime('%B %Y')}"


def chk(name, value_text):
    """A value the check script reads back from the page."""
    return f'<span data-check="{esc(name)}">{esc(value_text)}</span>'


# ---------------------------------------------------------------- page shell

CSS = """
:root{--bg:#0B1220;--side:#0F172A;--card:#111A2E;--line:#1E293B;--text:#E5E7EB;--muted:#94A3B8;
--blue:#338ced;--orange:#e76624;--grey:#64748B}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;font-size:14px;line-height:1.45}
.mono{font-variant-numeric:tabular-nums}
.muted{color:var(--muted)}
.layout{display:flex;min-height:100vh}
nav{width:220px;flex:none;background:var(--side);border-right:1px solid var(--line);padding:24px 16px}
nav .brand{font-weight:700;font-size:16px;margin:0 8px 24px}
nav a{display:block;padding:8px 10px;border-radius:8px;color:var(--muted);text-decoration:none;margin-bottom:2px}
nav a.active{background:#1E293B;color:var(--text);font-weight:600}
nav a:not(.active):hover{color:var(--text);background:rgba(30,41,59,.5)}
nav a:focus-visible{outline:2px solid var(--blue)}
main{flex:1;padding:28px 32px;max-width:1180px}
header h1{margin:0;font-size:24px;font-weight:700}
.meta{display:flex;gap:16px;flex-wrap:wrap;margin:6px 0 4px;color:var(--muted)}
.definition{margin:0 0 20px;color:var(--muted);font-size:13px;border-left:2px solid var(--line);padding-left:10px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:16px}
.card h2{margin:0 0 12px;font-size:15px;font-weight:600}
.note{color:var(--muted);font-size:12px;margin:10px 0 0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px;margin-bottom:16px}
.kpi .kpi-label{color:var(--muted);font-size:12px}
.kpi .kpi-value{font-size:26px;font-weight:700;margin:2px 0}
.kpi .kpi-note{color:var(--muted);font-size:12px}
.legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:12px;margin-bottom:10px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
/* funnel */
.fstep{display:grid;grid-template-columns:190px 1fr 150px;align-items:center;gap:12px;padding:6px 0}
.fstep .label{color:var(--text)}
.ftrack{height:30px;background:#0E1626;border-radius:6px;overflow:hidden}
.fbar{height:100%;background:var(--blue);border-radius:0 4px 4px 0}
.fval{text-align:right}
.fdrop{display:grid;grid-template-columns:190px 1fr;gap:12px;color:var(--muted);font-size:12px;padding:2px 0}
.fdrop .tag{display:inline-block;padding:1px 8px;border-radius:999px;border:1px solid var(--line)}
.fdrop.biggest .tag{border-color:var(--orange);color:var(--text)}
.fdrop.biggest .tag b{color:var(--text)}
/* horizontal bars */
.hrow{display:grid;grid-template-columns:150px 1fr 90px;align-items:center;gap:10px;padding:4px 0}
.htrack{height:16px;background:#0E1626;border-radius:4px;overflow:hidden}
.hbar{height:100%;background:var(--blue);border-radius:0 4px 4px 0;min-width:2px}
.hval{text-align:right}
.compact .hrow{grid-template-columns:104px 1fr 58px}
/* tables */
table{border-collapse:collapse;width:100%;font-size:13px}
table.steps{table-layout:fixed}table.steps th:nth-child(1){width:34%}table.steps th:nth-child(2){width:12%}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{color:var(--muted);font-weight:500;font-size:12px;vertical-align:bottom}
th:first-child,td:first-child{text-align:left}
tfoot td{font-weight:600;border-top:1px solid #334155;border-bottom:0}
/* heatmap */
table.heat td.cell{text-align:center;font-weight:600;border:2px solid var(--card);border-radius:4px}
table.heat td.empty{background:transparent}
/* waterfall */
.wf{position:relative;height:300px;margin:8px 0 0 52px;border-left:1px solid var(--line)}
.wf .gl{position:absolute;left:0;right:0;border-top:1px dashed #1E293B}
.wf .gl span{position:absolute;left:-52px;top:-8px;width:46px;text-align:right;color:var(--muted);font-size:11px}
.wf .cols{position:absolute;inset:0 0 0 8px;display:grid;grid-template-columns:repeat(7,1fr);gap:10px}
.wf .col{position:relative}
.wf .bar{position:absolute;left:12%;right:12%;min-height:2px;border-radius:4px}
.wf .bar.total{background:var(--grey)} .wf .bar.up{background:var(--blue)} .wf .bar.down{background:var(--orange)}
.wf .lbl{position:absolute;left:0;right:0;text-align:center;font-size:12px}
.wf-x{display:grid;grid-template-columns:repeat(7,1fr);gap:10px;margin:6px 0 0 60px;color:var(--muted);font-size:12px;text-align:center}
/* svg line charts */
svg text{fill:var(--muted);font-size:11px;font-family:inherit}
svg .val{fill:var(--text);font-size:12px}
svg .grid{stroke:#1E293B;stroke-dasharray:3 3}
svg .line{fill:none;stroke:var(--blue);stroke-width:2}
svg .pt{fill:var(--blue);stroke:var(--card);stroke-width:2}
svg .hit{fill:transparent}
svg .hit:hover + .pt, svg .pt:hover{stroke:var(--text)}
@media (max-width:800px){nav{display:none}main{padding:18px}}
"""


def page(filename, title, definition, as_of, body, extra_meta=""):
    nav = "".join(
        f'<a href="{f}" class="{"active" if f == filename else ""}">{esc(t)}</a>' for f, t in PAGES)
    built = datetime.now(BERLIN).strftime("%d %b %Y %H:%M")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>FlowDesk · {esc(title)}</title><style>{CSS}</style></head>
<body><div class="layout">
<nav aria-label="Pages"><div class="brand">FlowDesk</div>{nav}</nav>
<main>
<header><h1>{esc(title)}</h1>
<div class="meta"><span>Data as of <b class="mono" data-check="as_of">{esc(fday(as_of))}</b> (Berlin)</span>{extra_meta}
<span>Built {esc(built)}</span></div></header>
<p class="definition">{esc(definition)}</p>
{body}
</main></div></body></html>
"""


def kpi(label, value_html, note=""):
    return (f'<div class="card kpi"><div class="kpi-label">{esc(label)}</div>'
            f'<div class="kpi-value mono">{value_html}</div><div class="kpi-note">{note}</div></div>')


def hbars(items, fmt, top=None, check_prefix=None):
    """items: [(label, value, tooltip)] -> horizontal bar rows (one series, one colour)."""
    top = top or max((v for _, v, _ in items), default=0) or 1
    out = []
    for label, v, tip in items:
        val = fmt(v)
        if check_prefix:
            val = chk(f"{check_prefix}:{label}", val)
        out.append(f'<div class="hrow" title="{esc(tip)}" tabindex="0"><div>{esc(label)}</div>'
                   f'<div class="htrack"><div class="hbar" style="width:{100 * float(v) / float(top):.1f}%"></div></div>'
                   f'<div class="hval mono">{val}</div></div>')
    return "".join(out)


# ---------------------------------------------------------------- 1. funnel

def funnel_page(d):
    f = d["funnel"]
    steps = [("Mature sign-ups", f["signed_up"], "funnel_signups"),
             ("Activated", f["activated"], "funnel_activated"),
             ("Activated and paid", f["activated_paid"], "funnel_activated_paid")]
    kept = [pct(steps[i + 1][1], steps[i][1]) for i in range(len(steps) - 1)]
    biggest = min(range(len(kept)), key=lambda i: kept[i])        # lowest % kept = biggest drop
    rows_html = []
    for i, (label, n, key) in enumerate(steps):
        share = pct(n, steps[0][1])
        rows_html.append(
            f'<div class="fstep" title="{esc(label)}: {fint(n)} ({fpct(share)} of sign-ups)" tabindex="0">'
            f'<div class="label">{esc(label)}</div>'
            f'<div class="ftrack"><div class="fbar" style="width:{share:.2f}%"></div></div>'
            f'<div class="fval mono">{chk(key, fint(n))} <span class="muted">{fpct(share)}</span></div></div>')
        if i < len(kept):
            lost = 100 - kept[i]
            cls = "fdrop biggest" if i == biggest else "fdrop"
            flag = " · <b>biggest drop</b>" if i == biggest else ""
            rows_html.append(
                f'<div class="{cls}"><div></div><div><span class="tag">↓ '
                f'{chk(f"funnel_kept_{i + 1}", fpct(kept[i]))} kept · '
                f'{chk(f"funnel_lost_{i + 1}", fint(steps[i][1] - steps[i + 1][1]))} lost ({fpct(lost)}){flag}</span></div></div>')
    act_rate = pct(f["activated"], f["signed_up"])
    not_act = f["signed_up"] - f["activated"]
    paid_rate_act = pct(f["activated_paid"], f["activated"])
    paid_rate_not = pct(f["paid_not_activated"], not_act)
    kpis = "".join([
        kpi("Activation rate", chk("funnel_activation_rate", fpct(act_rate)),
            f"{fint(f['activated'])} of {fint(f['signed_up'])} mature sign-ups"),
        kpi("Paid without activating", chk("funnel_paid_not_activated", fint(f["paid_not_activated"])),
            "paying, but no project + invite within 7 days; not in the funnel bars"),
        kpi("Paying customers (mature)", fint(f["activated_paid"] + f["paid_not_activated"]),
            "activated and paid + paid without activating"),
    ])
    rate_bars = hbars([
        ("Activated", paid_rate_act, f"{fint(f['activated_paid'])} of {fint(f['activated'])} activated users paid"),
        ("Not activated", paid_rate_not, f"{fint(f['paid_not_activated'])} of {fint(not_act)} not-activated users paid"),
    ], fpct, top=100, check_prefix="paid_rate")
    body = f"""
<div class="kpis">{kpis}</div>
<section class="card"><h2>Funnel: mature sign-ups → activated → activated and paid</h2>
{''.join(rows_html)}
<p class="note">Strict funnel: each step is a subset of the one before. Bar length = share of mature sign-ups.</p>
<p class="note">The {fint(f["paid_not_activated"])} users who paid without activating are not in the bars: the funnel only follows users through activation, and they skipped that step.</p></section>
<section class="card"><h2>Paid rate: activated vs not activated users</h2>{rate_bars}
<p class="note">Users who activated pay {paid_rate_act / paid_rate_not:.1f}× as often as users who did not.</p></section>
"""
    return page("index.html", "Funnel", DEFINITIONS["funnel"], d["as_of"], body)


# ---------------------------------------------------------------- 2. retention

def ramp_step(p):
    return sum(float(p) >= b for b in RAMP_BINS)


def retention_page(d):
    cohorts = {}
    for r in d["retention"]:
        cohorts.setdefault(r["cohort_month"], {})[r["months_since_start"]] = r
    n_cols = max((m for c in cohorts.values() for m in c), default=-1) + 1
    head = "".join(f"<th>Month {m}</th>" for m in range(n_cols))
    body_rows = []
    for cm, months in cohorts.items():
        size = next(iter(months.values()))["cohort_customers"]
        cells = []
        for m in range(n_cols):
            r = months.get(m)
            if not r:
                cells.append('<td class="empty"></td>')
                continue
            s = ramp_step(r["retention_pct"])
            tip = (f"{fmonth(cm)} cohort, month {m} (end of {fmonth(r['activity_month'])}): "
                   f"{r['customers_active']} of {r['cohort_customers']} still paying")
            cells.append(f'<td class="cell mono" tabindex="0" title="{esc(tip)}" '
                         f'style="background:{RAMP[s]};color:{RAMP_TEXT[s]}">'
                         f'{chk(f"ret:{cm}:{m}", fpct(r["retention_pct"]))}</td>')
        body_rows.append(f'<tr><td>{esc(fmonth(cm))}</td><td class="mono">{fint(size)}</td>{"".join(cells)}</tr>')
    labels = ["< 80%", "80–85%", "85–90%", "90–95%", "≥ 95%"]
    legend = "".join(f'<span><i class="sw" style="background:{c}"></i>{l}</span>' for c, l in zip(RAMP, labels))
    last = max(cohorts) if cohorts else None
    body = f"""
<section class="card"><h2>Share of each first-payment cohort still paying, by months since first payment</h2>
<div class="legend">{legend}</div>
<table class="heat"><thead><tr><th>First paid</th><th>Customers</th>{head}</tr></thead>
<tbody>{''.join(body_rows)}</tbody></table>
<p class="note">Month 0 = the month of first payment, measured at its last day. Empty cells are months that have not
finished yet. Hover a cell for counts.</p></section>
"""
    meta = f'<span>Finished months up to <b>{esc(fmonth(last))}</b></span>' if last else ""
    return page("retention.html", "Retention", DEFINITIONS["retention"], d["as_of"], body, meta)


# ---------------------------------------------------------------- 3. MRR

def nice_top(v):
    for step in (100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000):
        if v / step <= 6:
            return step * -(-v // step), step
    return v, v


def waterfall(m):
    parts = [("Starting MRR", float(m["starting_mrr"]), "total"),
             ("New", float(m["new_mrr"]), "delta"),
             ("Expansion", float(m["upgrade_mrr"]), "delta"),
             ("Contraction", float(m["downgrade_mrr"]), "delta"),
             ("Reactivation", float(m["reactivation_mrr"]), "delta"),
             ("Churn", float(m["churn_mrr"]), "delta"),
             ("Ending MRR", float(m["ending_mrr"]), "total")]
    run, bars, peak = 0.0, [], 0.0
    for name, v, kind in parts:
        if kind == "total":
            lo, hi, run = 0.0, v, v
        else:
            lo, hi = sorted((run, run + v))
            run += v
        peak = max(peak, hi)
        bars.append((name, v, kind, lo, hi))
    top, step = nice_top(peak)
    grid = "".join(f'<div class="gl" style="bottom:{100 * t / top:.2f}%"><span>{feur(t)}</span></div>'
                   for t in range(0, int(top) + 1, int(step)))
    cols = []
    for name, v, kind, lo, hi in bars:
        cls = "total" if kind == "total" else ("up" if v > 0 else "down" if v < 0 else "total")
        text = feur(v) if kind == "total" else fsigned_eur(v)
        key = {"Starting MRR": "starting", "Ending MRR": "ending"}.get(name, name.lower())
        bar = ("" if kind == "delta" and v == 0 else
               f'<div class="bar {cls}" style="bottom:{100 * lo / top:.2f}%;height:{100 * (hi - lo) / top:.2f}%"></div>')
        cols.append(
            f'<div class="col" title="{esc(name)}: {esc(text)}" tabindex="0">{bar}'
            f'<div class="lbl mono" style="bottom:calc({100 * hi / top:.2f}% + 4px)">'
            f'{chk(f"wf:{m["month"]}:{key}", text)}</div></div>')
    x = "".join(f"<div>{esc(n)}</div>" for n, *_ in bars)
    return (f'<div class="wf"><div>{grid}</div><div class="cols">{"".join(cols)}</div></div>'
            f'<div class="wf-x">{x}</div>')


def line_chart(points, fmt, check_prefix, y_max=None, y_step=None, height=230, tick_fmt=None):
    """points: [(label, value or None)] -> SVG line chart, one series, y from 0. Native tooltips per point."""
    pts = [(l, float(v)) for l, v in points if v is not None]
    if not pts:
        return '<p class="muted">No data.</p>'
    W, H, L, R, T, B = 560, height, 70, 70, 16, 40
    tick_fmt = tick_fmt or fmt
    top, step = (y_max, y_step) if y_max else nice_top(max(v for _, v in pts))
    xs = {l: L + (W - L - R) * i / max(1, len(points) - 1) for i, (l, _) in enumerate(points)}
    y = lambda v: T + (H - T - B) * (1 - v / top)
    g = "".join(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                f'<text x="{L - 10}" y="{y(t) + 4:.1f}" text-anchor="end">{esc(tick_fmt(t))}</text>'
                for t in [i * step for i in range(int(top // step) + 1)])
    xl = "".join(f'<text x="{xs[l]:.1f}" y="{H - 8}" text-anchor="middle">{esc(l)}</text>' for l, _ in points)
    path = " ".join(f"{'M' if i == 0 else 'L'}{xs[l]:.1f},{y(v):.1f}" for i, (l, v) in enumerate(pts))
    dots = "".join(
        f'<g tabindex="0"><title>{esc(l)}: {esc(fmt(v))}</title>'
        f'<circle class="hit" cx="{xs[l]:.1f}" cy="{y(v):.1f}" r="14"/>'
        f'<circle class="pt" cx="{xs[l]:.1f}" cy="{y(v):.1f}" r="5"/></g>' for l, v in pts)
    last_l, last_v = pts[-1]
    end = (f'<text class="val" x="{xs[last_l] + 10:.1f}" y="{y(last_v) + 4:.1f}">'
           f'<tspan data-check="{esc(check_prefix)}:last">{esc(fmt(last_v))}</tspan></text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="line chart">'
            f'{g}{xl}<path class="line" d="{path}"/>{dots}{end}</svg>')


def mrr_page(d):
    months = d["mrr"]
    last = months[-1]
    kpis = "".join([
        kpi(f"MRR, end of {fmonth(last['month'])}", chk(f"mrr:{last['month']}:ending", feur(last["ending_mrr"])),
            f"{fsigned_eur(float(last['ending_mrr']) - float(last['starting_mrr']))} in the month"),
        kpi("Paying customers", chk(f"mrr:{last['month']}:customers", fint(last["customers_at_end"])),
            f"at the end of {fmonth(last['month'])}"),
        kpi("Customer churn", chk(f"mrr:{last['month']}:churn", fpct(last["customer_churn_rate_pct"], 2)),
            f"{fint(last['customers_churned'])} of {fint(last['customers_at_start'])} customers at the start of the month"),
    ])
    table_rows = "".join(
        f'<tr><td>{esc(fmonth(m["month"]))}</td><td class="mono">{feur(m["starting_mrr"])}</td>'
        f'<td class="mono">{fsigned_eur(m["new_mrr"])}</td><td class="mono">{fsigned_eur(m["upgrade_mrr"])}</td>'
        f'<td class="mono">{fsigned_eur(m["downgrade_mrr"])}</td><td class="mono">{fsigned_eur(m["reactivation_mrr"])}</td>'
        f'<td class="mono">{fsigned_eur(m["churn_mrr"])}</td>'
        f'<td class="mono">{chk(f"mrr:{m["month"]}:ending", feur(m["ending_mrr"]))}</td>'
        f'<td class="mono">{chk(f"mrr:{m["month"]}:customers", fint(m["customers_at_end"]))}</td>'
        f'<td class="mono">{chk(f"mrr:{m["month"]}:churn", fpct(m["customer_churn_rate_pct"], 2))}</td></tr>'
        for m in months)
    legend = ('<div class="legend"><span><i class="sw" style="background:var(--grey)"></i>MRR at month start / end</span>'
              '<span><i class="sw" style="background:var(--blue)"></i>Increase</span>'
              '<span><i class="sw" style="background:var(--orange)"></i>Decrease</span></div>')
    mrr_line = line_chart([(fmonth(m["month"], True), m["ending_mrr"]) for m in months], feur, "mrr_line")
    churn_line = line_chart([(fmonth(m["month"], True), m["customer_churn_rate_pct"]) for m in months],
                            lambda v: f"{v:.2f}%", "churn_line", y_max=8, y_step=2, tick_fmt=lambda v: f"{v:.0f}%")
    body = f"""
<div class="kpis">{kpis}</div>
<section class="card"><h2>MRR bridge, {esc(fmonth(last['month']))}</h2>{legend}{waterfall(last)}
<p class="note">Expansion = upgrades (Starter → Pro), contraction = downgrades (Pro → Starter).
Start + movements = end. Bridges for every month are in the table below.</p></section>
<div class="grid2">
<section class="card"><h2>Total MRR at month end</h2>{mrr_line}</section>
<section class="card"><h2>Customer churn rate</h2>{churn_line}
<p class="note">{esc(fmonth(months[0]['month']))} has no rate: there were no customers at its start.</p></section>
</div>
<section class="card"><h2>Monthly MRR bridge</h2>
<table><thead><tr><th>Month</th><th>Starting MRR</th><th>New</th><th>Expansion</th><th>Contraction</th>
<th>Reactivation</th><th>Churn</th><th>Ending MRR</th><th>Customers</th><th>Churn rate</th></tr></thead>
<tbody>{table_rows}</tbody></table></section>
"""
    meta = f'<span>Finished months up to <b>{esc(fmonth(last["month"]))}</b></span>'
    return page("mrr.html", "MRR", DEFINITIONS["mrr"], d["as_of"], body, meta)


# ---------------------------------------------------------------- 4. channels

def channels_page(d):
    ch = d["channels"]                                   # already sorted by paid customers
    tr = "".join(
        f'<tr><td>{esc(c["channel"])}</td><td class="mono">{chk(f"ch:{c["channel"]}:signups", fint(c["signed_up"]))}</td>'
        f'<td class="mono">{chk(f"ch:{c["channel"]}:activation", fpct(pct(c["activated"], c["signed_up"])))}</td>'
        f'<td class="mono">{chk(f"ch:{c["channel"]}:paid", fint(c["paid"]))}</td>'
        f'<td class="mono">{fpct(pct(c["paid"], c["signed_up"]))}</td>'
        f'<td class="muted">not in marts yet</td></tr>' for c in ch)
    tot = {k: sum(c[k] for c in ch) for k in ("signed_up", "activated", "paid")}
    small = lambda title, items, fmt, top=None: (
        f'<section class="card compact"><h2>{esc(title)}</h2>{hbars(items, fmt, top)}</section>')
    body = f"""
<section class="card"><h2>Channels, sorted by paid customers</h2>
<table><thead><tr><th>Channel</th><th>Mature sign-ups</th><th>Activation rate</th><th>Paid customers</th>
<th>Sign-up → paid</th><th>Month-1 retention</th></tr></thead><tbody>{tr}</tbody>
<tfoot><tr><td>All channels</td><td class="mono">{fint(tot['signed_up'])}</td>
<td class="mono">{fpct(pct(tot['activated'], tot['signed_up']))}</td><td class="mono">{fint(tot['paid'])}</td>
<td class="mono">{fpct(pct(tot['paid'], tot['signed_up']))}</td><td></td></tr></tfoot></table>
<p class="note">Month-1 retention per channel is not shown: no mart has retention by channel yet
(fct_retention_cohorts has no channel column). Paid customers = activated and paid + paid without activating.</p>
</section>
<div class="grid2">
{small("Mature sign-ups", [(c["channel"], c["signed_up"], f"{c['channel']}: {fint(c['signed_up'])} sign-ups") for c in ch], fint)}
{small("Activation rate", [(c["channel"], pct(c["activated"], c["signed_up"]), f"{c['channel']}: {fint(c['activated'])} of {fint(c['signed_up'])}") for c in ch], fpct)}
{small("Paid customers", [(c["channel"], c["paid"], f"{c['channel']}: {fint(c['paid'])} paying") for c in ch], fint)}
</div>
"""
    return page("channels.html", "Channels", DEFINITIONS["channels"], d["as_of"], body)


# ---------------------------------------------------------------- 5. data quality

def quality_page(d):
    q = d["quality"]
    kpis = "".join([
        kpi("Test accounts removed", chk("dq_test_accounts", fint(q["test_accounts"])), "@flowdesk-test emails, any case"),
        kpi("Bots removed", chk("dq_bots", fint(q["bots"])), "burst of sign-ups seconds apart AND no activity"),
        kpi("Duplicate events removed", chk("dq_duplicates", fint(q["duplicates"])), "same event sent twice, matched to the second"),
        kpi("Time-corrected events", chk("dq_time_corrected", fint(q["time_corrected"])), "up to 24 h before sign-up, moved to sign-up time"),
    ])
    r = lambda label, n, why: f'<tr><td>{esc(label)}</td><td class="mono">{n}</td><td class="muted" style="text-align:left;white-space:normal">{esc(why)}</td></tr>'
    users = "".join([
        r("In raw", fint(q["users_raw"]), "every account created"),
        r("− test accounts", fint(q["test_accounts"]), "internal QA accounts (metrics.md: not real users)"),
        r("− bots", fint(q["bots"]), "both conditions needed; inactive real users are kept"),
        r("= real users in staging", fint(q["users_staging"]), ""),
        r("  of which channel \"unknown\"", fint(q["unknown_channel"]), "kept, labelled unknown"),
    ])
    events = "".join([
        r("In raw", fint(q["events_raw"]), ""),
        r("− events of removed users", fint(q["events_of_removed_users"]), "test accounts and bots"),
        r("− more than 24 h before sign-up", fint(q["events_over_24h_dropped"]), "clock errors too large to correct"),
        r("− duplicates", fint(q["duplicates"]), "a double-sent event would be counted twice"),
        r("= events in staging", fint(q["events_staging"]), ""),
        r("  of which time-corrected", fint(q["time_corrected"]), "were up to 24 h before sign-up; is_time_corrected = true"),
    ])
    subs = "".join([
        r("In raw", fint(q["subs_raw"]), ""),
        r("− of test accounts", fint(q["subs_removed"]), "QA tests the payment flow"),
        r("= subscriptions in staging", fint(q["subs_staging"]), ""),
    ])
    tbl = lambda title, rows_html: (f'<section class="card"><h2>{esc(title)}</h2><table class="steps"><thead><tr><th>Step</th>'
                                    f'<th>Rows</th><th style="text-align:left">Why</th></tr></thead>'
                                    f'<tbody>{rows_html}</tbody></table></section>')
    body = f"""
<div class="kpis">{kpis}</div>
{tbl("Users", users)}{tbl("Events", events)}{tbl("Subscriptions", subs)}
<p class="note">Read-only comparison of raw and staging tables, the same steps as profiling.sql. Mixed time zones are
converted for every timestamp (nothing removed); see PROFILING.md.</p>
"""
    return page("data-quality.html", "Data quality", DEFINITIONS["quality"], d["as_of"], body)


def main():
    with connect() as conn, conn.cursor() as cur:
        d = query_all(cur)
    OUT_DIR.mkdir(exist_ok=True)
    pages = {"index.html": funnel_page(d), "retention.html": retention_page(d), "mrr.html": mrr_page(d),
             "channels.html": channels_page(d), "data-quality.html": quality_page(d)}
    for name, content in pages.items():
        (OUT_DIR / name).write_text(content, encoding="utf-8")
    print(f"Dashboard written to {OUT_DIR}/index.html ({len(pages)} pages, data as of {d['as_of']})")


if __name__ == "__main__":
    main()
