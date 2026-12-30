"""`ach page`: one self-contained page for the owners, from the board and the records (design section 16).

The page is a file, `state/page/index.html`, readable by the owners only (mode 600). It loads nothing from
outside: no file, font, script, picture or link; one inline script (filters of the timeline) is the only
script its Content-Security-Policy lets run, by hash. It changes nothing: no button on it approves, denies or
starts anything. No model call.

| # | Section | From |
|---|---|---|
| 1 | Needs you now | the daily report's part 1 (approvals waiting, questions, tasks that went to a person) |
| 2 | Agents | trust score and its 7-day line, run quality, cost today and 7 days, open tasks, last run; the lowest brief scores |
| 3 | Board | task counts by state, and the open tasks |
| 4 | Scheduled jobs | the jobs file, the job's last record and its last `job_failure` |
| 5 | Cost per day | `harness/cost`, the last 14 days per agent |
| 6 | Skills | `skill_use` (most used, unused, last 30 days) and `skill_update` (changed, last 14 days) |
| 7 | Notes and role files | `note` and `role_change` records of the last 14 days |
| 8 | Timeline | the last 300 records, filtered by agent and kind |

**Text.** Every text from a record or the board is cleaned like a daily report line (one plain line, hidden
characters out), its addresses are broken (`://` becomes `[:]//`, so the page names no outside address),
then HTML-escaped. Only names, counts and short lines are shown: no key, token or file content.
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import secrets
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness import cost, records
from harness.board import db
from harness.board import tasks as board
from harness.company.check import load_jobs
from harness.company.homes import load_homes
from harness.company.table import Company, CompanyError
from harness.memory.notes import clean_line
from harness.report import daily
from harness.scores import quality, trust

PAGE = "page/index.html"  # under the state folder


class PageError(ValueError):
    """The page cannot be written safely."""
LINE = 200
TIMELINE_ROWS = 300
COST_DAYS = 14
COLOURS = ("#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#b8860b", "#b07aa1", "#9c755f",
           "#2f8f9d", "#c05780")
SCORE_NOTICE = ("Scores are worked out by rule, not judged. They are information only: no score changes what an "
                "agent may do, which tier it has, or what needs approval.")
SCRIPT = """
(function () {
  var who = document.getElementById('f-who'), kind = document.getElementById('f-kind');
  var rows = document.querySelectorAll('#timeline tbody tr'), count = document.getElementById('f-count');
  function apply() {
    var w = who.value.trim().toLowerCase(), k = kind.value, shown = 0;
    rows.forEach(function (row) {
      var ok = (!w || row.dataset.who.toLowerCase().indexOf(w) !== -1) && (!k || row.dataset.kind === k);
      row.hidden = !ok; if (ok) { shown += 1; }
    });
    count.textContent = shown + ' of ' + rows.length + ' shown';
  }
  who.addEventListener('input', apply); kind.addEventListener('change', apply); apply();
})();
"""
STYLE = """
:root { color-scheme: light dark; --bg: #ffffff; --fg: #1d2330; --muted: #5b6475; --line: #d9dde5;
  --card: #f6f7f9; --bad: #b3261e; --good: #1e7b34; }
@media (prefers-color-scheme: dark) { :root { --bg: #14171d; --fg: #e8eaee; --muted: #a3abb9; --line: #343a46;
  --card: #1c2028; --bad: #ff8a80; --good: #7bd88f; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.45 system-ui, -apple-system, "Segoe UI",
  Roboto, sans-serif; }
main { max-width: 1120px; margin: 0 auto; padding: 16px; }
h1 { font-size: 1.35rem; margin: 0 0 4px; } h2 { font-size: 1.1rem; margin: 28px 0 8px; }
h3 { font-size: .95rem; margin: 16px 0 6px; color: var(--muted); }
p.meta, .muted { color: var(--muted); font-size: .85rem; margin: 2px 0; }
.notice { background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px;
  font-size: .85rem; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px; margin: 12px 0; }
.tile { background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px; }
.tile b { display: block; font-size: 1.4rem; } .tile span { color: var(--muted); font-size: .8rem; }
.wrap { overflow-x: auto; border: 1px solid var(--line); border-radius: 6px; }
.wrap.tall { max-height: 420px; overflow-y: auto; } .wrap.tall th { position: sticky; top: 0; }
table { border-collapse: collapse; width: 100%; font-size: .85rem; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { background: var(--card); font-weight: 600; white-space: nowrap; }
td.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td.t { white-space: nowrap; }
tr:last-child td { border-bottom: 0; }
.sw { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }
.down { color: var(--bad); } .up { color: var(--good); }
ol.lines { margin: 0; padding-left: 22px; } ol.lines li { margin: 2px 0; }
.filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 6px 0; }
.filters input, .filters select { font: inherit; padding: 4px 6px; background: var(--bg); color: var(--fg);
  border: 1px solid var(--line); border-radius: 4px; }
.multiples { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 8px; }
.multiples div { background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; }
svg text { fill: var(--muted); font-size: 10px; }
"""


def text(value: object, limit: int = LINE) -> str:
    """A record's text for the page: one plain line, addresses broken, HTML-escaped."""
    return html.escape(clean_line(str(value), limit).replace("://", "[:]//"), quote=True)


class Colours:
    """One colour per agent, the same in every part of the page; always shown with the name (a legend)."""

    def __init__(self, agents: list[str]):
        self.of = {a: COLOURS[i % len(COLOURS)] for i, a in enumerate(sorted(agents))}

    def swatch(self, who: str) -> str:
        colour = self.of.get(who)
        return f'<span class="sw" style="background:{colour}"></span>' if colour else ""


def _table(head: list[str], rows: list[list[str]], numeric: set[int] = frozenset(), attrs: str = "",
           tall: bool = False) -> str:
    """A numbered table. Cells are HTML already escaped by the caller. `tall`: a box that scrolls."""
    cells = "".join(f"<th>{h}</th>" for h in ["#", *head])
    body = []
    for number, row in enumerate(rows, start=1):
        tds = "".join(f'<td class="n">{c}</td>' if i in numeric else f"<td>{c}</td>" for i, c in enumerate(row))
        body.append(f'<tr><td class="n">{number}</td>{tds}</tr>')
    if not rows:
        body.append(f'<tr><td class="n">1</td><td colspan="{len(head)}" class="muted">nothing</td></tr>')
    box = "wrap tall" if tall else "wrap"
    return f'<div class="{box}"><table{attrs}><thead><tr>{cells}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def _lines(items: list[str]) -> str:
    return '<ol class="lines">' + "".join(f"<li>{text(i, 300)}</li>" for i in items) + "</ol>" if items else \
        '<p class="muted">nothing</p>'


def sparkline(points: list[float], colour: str, label: str) -> str:
    """The 7 daily trust scores as a line, on its own axis (the lowest to the highest point of the line)."""
    if not points:
        return ""
    low, high = min(points), max(points)
    span = (high - low) or 1.0
    xy = " ".join(f"{4 + i * 14:.0f},{20 - (p - low) / span * 16:.1f}" for i, p in enumerate(points))
    label = text(label, 80)
    return (f'<svg width="96" height="24" viewBox="0 0 96 24" role="img" aria-label="{label}">'
            f"<title>{label}</title>"
            f'<polyline points="{xy}" fill="none" stroke="{colour}" stroke-width="2"/></svg>')


def bars(values: list[float], days: list[str], colour: str, top: float, label: str) -> str:
    """Daily cost bars on one axis from 0 to `top` (the same for every agent's chart)."""
    width, height = 236, 64
    step = width / max(len(values), 1)
    label = text(label, 80)
    days = [text(d, 10) for d in days]
    out = [f'<svg width="100%" viewBox="0 0 {width} {height + 14}" role="img" aria-label="{label}"><title>{label}</title>']
    for i, value in enumerate(values):
        h = 0 if top <= 0 else value / top * height
        out.append(f'<rect x="{i * step + 1:.1f}" y="{height - h:.1f}" width="{step - 2:.1f}" height="{h:.1f}" '
                   f'fill="{colour}"><title>{days[i]}: {value:.2f} USD</title></rect>')
    out.append(f'<line x1="0" y1="{height}" x2="{width}" y2="{height}" stroke="currentColor" stroke-opacity=".3"/>')
    out.append(f'<text x="0" y="{height + 12}">{days[0][5:]}</text>'
               f'<text x="{width}" y="{height + 12}" text-anchor="end">{days[-1][5:]}</text></svg>')
    return "".join(out)


def _ago(ts: str, now: datetime) -> str:
    try:
        moment = datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return text(ts, 30)
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 0)} min ago"
    return f"{minutes // 60} h ago" if minutes < 48 * 60 else f"{minutes // 1440} days ago"


def gather(company: Company, now: datetime) -> dict:
    """Everything the page shows, read once."""
    today = now.date()
    since_30 = str(today - timedelta(days=30))
    found = list(records.read(company.root, since=since_30))
    conn = db.connect(company.root)
    try:
        tasks = board.list_tasks(conn)
    finally:
        conn.close()
    problems = []  # a broken company file empties its part and is said on the page; the rest still shows
    try:
        table = cost.prices(company.root)
    except cost.PriceError as exc:
        table, problems = {}, [f"prices not read: {exc}"]
    try:
        standing = trust.standing(company, today)
    except CompanyError as exc:
        standing = []
        problems.append(f"trust scores not read: {exc}")
    return {"found": found, "tasks": tasks, "costs": cost.entries(found, table), "problems": problems,
            "standing": standing,
            "quality": quality.by_day(company, since_day=str(today - timedelta(days=7))),
            "needs": daily.needs_you(company, now)}


def _agents(company: Company, g: dict, colours: Colours, now: datetime) -> str:
    today = str(now.date())
    week_start = str(now.date() - timedelta(days=6))
    rows = []
    open_count = Counter(t["agent"] for t in g["tasks"] if t["state"] not in board.CLOSED_STATES)
    last_run = {}
    for r in g["found"]:
        if r.get("kind") == "run_end":
            last_run[r.get("who")] = r
    latest_quality = {}
    for day, agents in sorted(g["quality"].items()):
        for agent, found in agents.items():
            latest_quality[agent] = (day, found["score"])
    for row in g["standing"]:
        agent = row["agent"]
        mine = [c for c in g["costs"] if c["who"] == agent]
        day_cost, _, _ = cost.summed([c for c in mine if c["day"] == today])
        week_cost, unknown, _ = cost.summed([c for c in mine if c["day"] >= week_start])
        change = round(row["change_7d"], 1) + 0.0  # no "-0.0", and +0.0 shows as no change
        arrow =f'<span class="{"down" if change < 0 else "up" if change > 0 else "muted"}">{change:+.1f}</span>'
        line = sparkline(row["points"], colours.of.get(agent, "#888"), f"{agent} trust, 7 days")
        q = latest_quality.get(agent)
        run = last_run.get(agent)
        rows.append([
            f"{colours.swatch(agent)}{text(agent, 80)}",
            f"{row['score']:.1f}" + ("" if row["scored"] else ' <span class="muted">(start)</span>'),
            f"{line} {arrow}", f"{q[1]}/5 <span class=\"muted\">{q[0][5:]}</span>" if q else '<span class="muted">-</span>',
            f"{day_cost:.2f}", f"{week_cost:.2f}" + (f' <span class="muted">(+{unknown} unknown)</span>' if unknown else ""),
            str(open_count.get(agent, 0)),
            f"{_ago(run['ts'], now)}, ended {text(run.get('ended'), 20)}" if run else '<span class="muted">no run</span>'])
    briefs = sorted((r for r in g["found"] if r.get("kind") == "score" and (r.get("detail") or {}).get("type") == "brief"
                     and isinstance(r.get("ended"), (int, float))), key=lambda r: (r["ended"], r.get("ts", "")))[:8]
    brief_rows = [[f"{r['ended']}/5", text((r['detail']).get('brief_of', ''), 20), text(r.get("task_id", ""), 20),
                   f"{colours.swatch(str(r['detail'].get('by', '')))}{text(r['detail'].get('by', ''), 80)}",
                   text(r["detail"].get("to", ""), 80),
                   text(", ".join(f"{k} {v}" for k, v in (r["detail"].get("dims") or {}).items()), 80)] for r in briefs]
    return (f'<p class="notice">{text(SCORE_NOTICE, 300)}</p>'
            + _table(["Agent", "Trust", "7 days", "Run quality", "Cost today (USD)", "Cost 7 days (USD)", "Open tasks",
                      "Last run"], rows, numeric={1, 4, 5, 6})
            + "<h3>Lowest brief scores (worked out by rule, not judged)</h3>"
            + _table(["Score", "Brief of", "Task", "From", "To", "Points"], brief_rows, numeric={0}))


def _board(g: dict, colours: Colours) -> str:
    counts = Counter(t["state"] for t in g["tasks"])
    top = max(counts.values(), default=0) or 1
    rows = []
    for state in board.STATES:
        n = counts.get(state, 0)
        bar = f'<svg width="120" height="10" role="img" aria-label="{n}"><rect width="{n / top * 120:.0f}" height="10" ' \
              f'fill="currentColor" fill-opacity=".45"/></svg>'
        rows.append([state, str(n), bar])
    open_tasks = [t for t in g["tasks"] if t["state"] not in board.CLOSED_STATES][:40]
    task_rows = [[text(t["id"], 20), f"{colours.swatch(t['agent'])}{text(t['agent'], 80)}", text(t["state"], 20),
                  text(t["title"], 120)] for t in open_tasks]
    return (_table(["State", "Tasks", "Share"], rows, numeric={1}) + "<h3>Open tasks</h3>"
            + _table(["Task", "Agent", "State", "Title"], task_rows, tall=True))


def _jobs(company: Company, g: dict, now: datetime) -> str:
    try:
        jobs = load_jobs(company)
    except CompanyError as exc:
        return f'<p class="muted">jobs file not readable: {text(exc)}</p>'
    last, failed = {}, {}
    for r in g["found"]:
        who = str(r.get("who", ""))
        if r.get("kind") == "job_failure":
            failed[str((r.get("detail") or {}).get("job", ""))] = r
        elif who.startswith("job:"):
            last[who[4:]] = r
    rows = []
    for job in jobs:
        name = str(job.get("name", ""))
        seen, fail = last.get(name), failed.get(name)
        if fail and (not seen or fail.get("ts", "") >= seen.get("ts", "")):
            result = f'<span class="down">failed {_ago(fail["ts"], now)}</span>'
        elif seen:
            ended = seen.get("ended")
            result = "ok" if ended in (None, "", "ok", 0) else f"ok ({text(ended, 30)})"
        else:
            result = '<span class="muted">no record in 30 days</span>'
        rows.append([text(name, 60), text(job.get("owner", ""), 60), text(job.get("cron", ""), 30),
                     _ago(seen["ts"], now) if seen else '<span class="muted">-</span>', result])
    return ('<p class="muted">Last run: the job\'s last record in the last 30 days (jobs that write no record show '
            'none). Result: failed when its last failure is newer.</p>'
            + _table(["Job", "Owner", "Schedule (UTC)", "Last run", "Result"], rows))


def _cost(g: dict, colours: Colours, now: datetime) -> str:
    days = [str(now.date() - timedelta(days=n)) for n in range(COST_DAYS - 1, -1, -1)]
    per: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for c in g["costs"]:
        if c["day"] in days and c["cost"] is not None:
            per[c["who"]][c["day"]] += c["cost"]
    top = max((v for d in per.values() for v in d.values()), default=0.0)
    charts = []
    for who in sorted(per):
        values = [per[who].get(d, 0.0) for d in days]
        charts.append(f"<div>{colours.swatch(who)}<b>{text(who, 60)}</b> "
                      f'<span class="muted">{sum(values):.2f} USD</span>'
                      + bars(values, days, colours.of.get(who, "#888"), top, f"{who} cost per day") + "</div>")
    groups = defaultdict(list)
    for c in g["costs"]:
        if c["day"] in days:
            groups[c["who"]].append(c)
    rows = []
    for who, items in sorted(groups.items()):
        total, unknown, marks = cost.summed(items)
        shown = "unknown" if unknown == len(items) else f"{total:.2f}"
        rows.append([f"{colours.swatch(who)}{text(who, 60)}", shown, text(marks, 40), str(len(items)),
                     str(unknown), str(sum(i["tokens"] for i in items))])
    scale = f"Each chart: one bar per day, the same axis from 0 to {top:.2f} USD." if top else "No cost in these days."
    return (f'<p class="muted">Last {COST_DAYS} days. {scale} Reported: from the model program; worked out: from the '
            "price table; unknown: tokens only.</p>"
            + (f'<div class="multiples">{"".join(charts)}</div>' if charts else "")
            + "<h3>Totals</h3>"
            + _table(["Who", "USD", "Figures", "Calls", "Cost unknown", "Tokens"], rows, numeric={1, 3, 4, 5}))


def _skills(company: Company, g: dict, now: datetime) -> str:
    used = Counter(str((r.get("detail") or {}).get("skill", "")) for r in g["found"] if r.get("kind") == "skill_use")
    try:
        known = [s.id for s in load_homes(company).skills]
    except CompanyError:
        known = []
    since_14 = (now.date() - timedelta(days=14)).isoformat()
    changed = [r for r in g["found"] if r.get("kind") == "skill_update" and "backup" in (r.get("detail") or {})
               and r.get("ts", "") >= since_14]
    most = [[text(name, 80), str(n)] for name, n in used.most_common(10) if name]
    unused = [[text(name, 80)] for name in sorted(known) if not used.get(name)]
    recent = [[text(r.get("ts", "")[:10], 10), text((r.get("detail") or {}).get("skill", ""), 80), text(r.get("what", ""))]
              for r in reversed(changed[-20:])]
    return ("<h3>Most used (30 days)</h3>" + _table(["Skill", "Uses"], most, numeric={1})
            + "<h3>Unused (30 days)</h3>" + _table(["Skill"], unused, tall=True)
            + "<h3>Changed (14 days)</h3>" + _table(["Day", "Skill", "Change"], recent, tall=True))


def _notes(g: dict, now: datetime) -> str:
    since_14 = str(now.date() - timedelta(days=14))
    rows = []
    for r in reversed(g["found"]):
        if r.get("ts", "") < since_14 or r.get("kind") not in ("note", "role_change"):
            continue
        detail = r.get("detail") or {}
        what = "role file" if r["kind"] == "role_change" else str(detail.get("layer", "note"))
        rows.append([text(r.get("ts", "")[:16].replace("T", " "), 16), text(what, 20), text(r.get("who", ""), 60),
                     text(r.get("what", ""))])
        if len(rows) >= 40:
            break
    return _table(["Time (UTC)", "What", "Who", "Line"], rows, tall=True)


def _timeline(g: dict, colours: Colours) -> str:
    shown = g["found"][-TIMELINE_ROWS:][::-1]
    who_list = sorted({str(r.get("who", "")) for r in shown})
    kinds = sorted({str(r.get("kind", "")) for r in shown})
    options = "".join(f'<option value="{text(k, 40)}">{text(k, 40)}</option>' for k in kinds)
    datalist = "".join(f'<option value="{text(w, 80)}"></option>' for w in who_list)
    body = []
    for number, r in enumerate(shown, start=1):
        who, kind = str(r.get("who", "")), str(r.get("kind", ""))
        body.append(f'<tr data-who="{text(who, 80)}" data-kind="{text(kind, 40)}"><td class="n">{number}</td>'
                    f'<td class="t">{text(r.get("ts", "")[:16].replace("T", " "), 16)}</td>'
                    f'<td class="t">{colours.swatch(who)}{text(who, 80)}</td><td>{text(kind, 40)}</td>'
                    f"<td>{text(r.get('task_id', ''), 20)}</td><td>{text(r.get('what', ''))}</td></tr>")
    if not body:
        body.append('<tr data-who="" data-kind=""><td class="n">1</td><td colspan="5" class="muted">nothing</td></tr>')
    return (f'<div class="filters"><label>Agent or who <input id="f-who" list="f-who-list" placeholder="type to search">'
            f'</label><datalist id="f-who-list">{datalist}</datalist><label>Kind <select id="f-kind">'
            f'<option value="">all</option>{options}</select></label><span id="f-count" class="muted"></span></div>'
            '<div class="wrap tall"><table id="timeline"><thead><tr><th>#</th><th>Time (UTC)</th><th>Who</th><th>Kind</th>'
            f'<th>Task</th><th>What</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def render(company: Company, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    g = gather(company, now)
    colours = Colours(list(company.agents))
    waiting = sum(1 for line in g["needs"] if line.startswith("approval "))
    week_start = str(now.date() - timedelta(days=6))
    week, unknown, _ = cost.summed([c for c in g["costs"] if c["day"] >= week_start])
    fell = sum(1 for row in g["standing"] if row["change_7d"] < 0)
    open_tasks = sum(1 for t in g["tasks"] if t["state"] not in board.CLOSED_STATES)
    tiles = [(len(g["needs"]), "need an owner now"), (waiting, "approval requests waiting"),
             (open_tasks, "open tasks"), (f"{week:.2f}", "USD in 7 days" + (f" (+{unknown} unknown)" if unknown else "")),
             (fell, "agents whose trust fell in 7 days")]
    sections = [
        ("Needs you now", _lines(g["needs"])),
        ("Agents", _agents(company, g, colours, now)),
        ("Board by state", _board(g, colours)),
        ("Scheduled jobs", _jobs(company, g, now)),
        ("Cost per day per agent", _cost(g, colours, now)),
        ("Skills", _skills(company, g, now)),
        ("Notes and role file changes", _notes(g, now)),
        ("Timeline", _timeline(g, colours)),
    ]
    digest = base64.b64encode(hashlib.sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii")
    policy = (f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; img-src 'none'; "
              "base-uri 'none'; form-action 'none'")
    body = "".join(f'<section id="s{i}"><h2>{i}. {title}</h2>{content}</section>'
                   for i, (title, content) in enumerate(sections, start=1))
    tile_html = "".join(f'<div class="tile"><b>{v}</b><span>{label}</span></div>' for v, label in tiles)
    problems = "".join(f'<p class="notice down">{text(p, 300)}</p>' for p in g["problems"])
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="referrer" content="no-referrer">'
            f"<title>Owner page: {text(company.name, 80)}</title><style>{STYLE}</style></head><body><main>"
            f"<h1>Owner page: {text(company.name, 80)}</h1>"
            f'<p class="meta">Written {now.strftime("%Y-%m-%d %H:%M")} UTC from the board and the records. This page '
            "changes nothing: approvals, denials and runs stay in <code>ach</code> and the chat.</p>"
            f'<div class="tiles">{tile_html}</div>{problems}{body}</main><script>{SCRIPT}</script></body></html>\n')


def write(company: Company, now: datetime | None = None) -> Path:
    """Write the page under the state folder, readable by its owner only, in one rename."""
    target = company.state / PAGE
    folder = target.parent
    content = render(company, now)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():  # a linked folder would put the page somewhere else
        raise PageError(f"{folder} is not a plain folder: the page is not written through a link")
    os.chmod(folder, 0o700, follow_symlinks=False)
    temp = folder / f".{target.name}.{secrets.token_hex(8)}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)  # whatever the umask
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(content)
        os.replace(temp, target)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    return target
