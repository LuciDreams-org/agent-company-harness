"""`ach report daily`: one report to the owners, from the board and the records (design section 11). No model.

| # | Part | Source |
|---|---|---|
| 1 | Needs you: approval requests not finished, tasks a person must close, set-aside tasks, runs stuck in `taken` or `reviewing`, hand-offs open too long | board |
| 2 | Failed jobs and the tasks made for them; monitor-only failures as one line each | `job_failure` records |
| 3 | How each run ended (exit code and duration) | `run_end` records |
| 4 | Every agent file and skill file that changed since the last delivered report | file change snapshot |
| 5 | Every new note, and every skill update with the result of its same-night check | `note` and `skill_update` records |
| 6 | Routing decisions and savings | `routing` records (written when the router is on) |
| 7 | Every update that failed its check | `skill_update` records with check `fail` |
| 8 | Every approval request refused at filing or withdrawn, with its task and reason | `approval` records ended `refused` or `withdrawn` |
| 9 | Cost per agent, runs and cost per model, the total, and the three most costly tasks; each figure marked reported, worked out or unknown | `run_end`, `model_call` and `facts` records with usage (`harness/cost`) |
| 10 | Agents whose trust score fell, with the reason lines (worked out by rule, information only) | `score` records of type `trust` |
| 11 | What approver agents approved, denied or sent to an owner, with the reason, and owner answers that overruled them | `approval` records with `agent_decision` or `overrules` |
| 12 | What each lead agent delegated, accepted, sent back, answered and reported, with one count line per lead | `lead` records |

The report ends with one line saying where the owner page is (`ach page`); the report writes the page first.
A page that cannot be written is said on that line and does not stop the report.

**Window.** Parts 2, 3, 5, 6, 7, 8, 9, 10, 11 and 12 hold every record after the last delivered report, counted by place in
the record files (file and line), so records made in the same second as a report are neither lost nor
shown twice. The first report holds the last 24 hours. Parts 1 and 4 are the state now.

**Delivered.** A report is delivered when every part was built and the chat post went out (or the company
has no chat adapter, and the saved file is the delivery). Only a delivered report moves the window and the
snapshot on. A failed post, a broken part or `--no-post` leaves both where they were, so the next report
holds everything again. An unanswered approval stays on part 1 every day until someone answers it; nothing
approves itself and nothing is resent. "Too long" is `stuck_after_hours` from the company table.

**Text.** Every line is one plain line of at most 300 characters (hidden characters and line breaks out),
so a task title or reason cannot add a heading or a numbered line of its own; `<` and `>` become `‹` and `›`
so no line is read as a chat mention or link. The report is saved, every line of it, as
`state/reports/daily-<UTC time>.md` (agents cannot read `state/reports/`). The chat post holds every part:
when the full text is over 4000 characters, each part shows fewer lines, with a count of the rest and the
file name.
"""

from __future__ import annotations

import fcntl
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from harness import cost, records
from harness.approvals import requests
from harness.board import db
from harness.board import tasks as board
from harness.company.table import Company
from harness.memory.notes import clean_line
from harness.proofs import load_adapter
from harness.report import snapshot

MAX_POST_CHARS = 4000
MAX_LINES = 60  # per part in the chat post at most; the rest is counted, never dropped silently
FILE_LINES = 100_000  # per part in the saved file: in practice all of them
LINE_CHARS = 300
NOTE_LAYERS = ("log", "short", "shared", "skill", "conduct")
WHO = "job:daily-report"
TITLES = ("Needs you", "Failed jobs", "Runs", "Changed agent and skill files", "New notes and skill updates",
          "Routing", "Updates that failed their check", "Approval requests refused or withdrawn", "Cost",
          "Trust scores that fell", "What approver agents approved and denied",
          "What lead agents delegated, accepted and sent back")
TOP_TASKS = 3


def plain(line: str) -> str:
    """One report line: one plain line of at most 300 characters, with angle brackets made harmless, since
    chat tools read `<!channel>` or `<url|label>` as mentions and links."""
    return clean_line(line, LINE_CHARS).replace("<", "‹").replace(">", "›")


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _positioned(company: Company, from_day: str):
    """Every record from the day `from_day` on, with its place (file stem, line number)."""
    folder = records.records_dir(company.root)
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.jsonl")):
        if path.stem < from_day:
            continue
        for number, line in enumerate(records.lines_of(path)):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield (path.stem, number), record


@dataclass
class Window:
    start: str
    found: list[dict]
    through: list  # the place of the last record read: [file stem, line number], or []


def window(company: Company, now: datetime) -> Window:
    start, place = _iso(now - timedelta(hours=24)), None
    for record in records.read(company.root, kind="report"):
        detail = record.get("detail") or {}
        if not detail.get("delivered"):
            continue
        through = detail.get("through")
        if isinstance(through, list) and len(through) == 2:
            start, place = record["ts"], (str(through[0]), int(through[1]))
        else:  # a delivered report that read no record: everything from its time on
            start, place = record["ts"], None
    found, end = [], []
    for at, record in _positioned(company, place[0] if place else start[:10]):
        end = list(at)
        if place is not None and at <= place:
            continue
        if place is None and record.get("ts", "") < start:
            continue
        if record.get("kind") != "report":
            found.append(record)
    return Window(start, found, end or (list(place) if place else []))


def _older_than(ts: str, hours: int, now: datetime) -> bool:
    try:
        moment = datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return False
    return now - moment > timedelta(hours=hours)


def needs_you(company: Company, now: datetime) -> list[str]:
    lines = []
    conn = db.connect(company.root)
    try:
        for a in requests.list_pending(conn, company):
            state = {"pending": "waiting for an owner's answer", "approved": "approved, not performed yet",
                     "performing": "outcome unknown: check the outside system, then `ach approve resolve`"}
            shown = requests.shown_state(a)
            note = f" ({a['refusal']})" if a.get("refusal") else ""
            lines.append(f"approval {a['id']} ({a['kind']}, task {a['task_id']}, from {a['agent']}): "
                         f"{state.get(shown, shown)}{note}")
        for task in board.list_tasks(conn, states=("needs_person", "set_aside")):
            lines.append(f"task {task['id']} {task['state']} ({task['agent']}): {task['title']}: "
                         f"{task['state_reason'] or 'no reason given'}")
        hours = company.stuck_after_hours
        for task in board.list_tasks(conn, states=("taken", "reviewing")):
            if _older_than(task["updated_at"], hours, now):
                lines.append(f"task {task['id']} stuck in {task['state']} for over {hours} h ({task['agent']}): "
                             f"{task['title']}: a person checks the run and moves it")
        open_states = tuple(s for s in board.STATES if s not in board.CLOSED_STATES)
        for task in board.list_tasks(conn, states=open_states):
            if task["agent"].startswith("project:") and _older_than(task["created_at"], hours, now):
                lines.append(f"hand-off {task['id']} to {task['agent']} open for over {hours} h: {task['title']}")
    finally:
        conn.close()
    return lines


def _of(found: list[dict], kind: str) -> list[dict]:
    return [r for r in found if r.get("kind") == kind]


def failed_jobs(found: list[dict]) -> list[str]:
    lines = []
    for r in _of(found, "job_failure"):
        detail = r.get("detail") or {}
        if detail.get("monitor_only"):
            lines.append(f"{r['ts']} {r['what']}: exit {detail.get('exit', '?')}, no task")
        else:
            task = f", task {r['task_id']}" if r.get("task_id") else ""
            lines.append(f"{r['ts']} {r['what']}{task}")
    return lines


def runs(found: list[dict]) -> list[str]:
    lines = []
    for r in _of(found, "run_end"):
        duration = r.get("duration_s")
        took = f", {duration:.0f} s" if isinstance(duration, (int, float)) else ""
        lines.append(f"{r['ts']} {r['who']} task {r.get('task_id', '')}: ended {r.get('ended')}{took}")
    return lines


def notes_and_updates(found: list[dict]) -> list[str]:
    lines = []
    for r in _of(found, "note"):
        detail = r.get("detail") or {}
        if detail.get("layer") in NOTE_LAYERS:
            lines.append(f"note {detail.get('id', '')} in {detail.get('target', detail['layer'])} "
                         f"(from {detail.get('source', r['who'])}): {r['what']}")
        elif detail.get("layer") == "deleted":
            lines.append(f"note deleted by {r['who']}: {r['what']}")
    checks = {}
    for r in _of(found, "skill_update"):
        detail = r.get("detail") or {}
        if "check" in detail:
            checks[str(detail.get("update", ""))] = (detail["check"], r["what"])
        elif "backup" in detail:
            lines.append(f"skill update {detail.get('skill', '')}/{detail.get('file', '')} by {r['who']}: "
                         f"{r['what']} (undo: `ach skills restore {detail['backup']}`)")
    for update, (check, what) in checks.items():
        lines.append(f"same-night check {check} for update {update}: {what}")
    return lines


def _usd(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def routing(found: list[dict]) -> list[str]:
    routed = _of(found, "routing")
    if not routed:
        return ["no routing records in this window (the router is off, or routed nothing)"]
    details = [r.get("detail") or {} for r in routed]
    models = Counter(str(d.get("model", "?")) for d in details)
    by_model = ", ".join(f"{m}: {n}" for m, n in sorted(models.items()))
    known = [d for d in details if d.get("baseline")]
    moved = sum(1 for d in known if d["baseline"] != d.get("model"))
    lines = [f"{len(routed)} routing decisions ({by_model}); {moved} went to a model other than the baseline"
             + (f" ({len(routed) - len(known)} with no baseline in the ledger)" if len(known) < len(routed) else "")]
    priced = [d for d in details if "saved_usd" in d]
    if priced:  # the SDD harness router's ledger holds no dollar amounts; another router may
        lines.append(f"saved about {sum(_usd(d['saved_usd']) for d in priced):.2f} USD against the default model "
                     f"({len(priced)} of {len(routed)} decisions priced by the router)")
    return lines


def failed_checks(found: list[dict]) -> list[str]:
    return [f"{r['ts']} {r['what']}" for r in _of(found, "skill_update")
            if (r.get("detail") or {}).get("check") == "fail"]


def refused_requests(found: list[dict]) -> list[str]:
    """Approval requests refused at filing or withdrawn (by the checker, an unfinished review or a refused
    twin), each with its task and reason: the owner learns that an action was not filed."""
    lines = []
    for r in _of(found, "approval"):
        stage = (r.get("detail") or {}).get("stage")
        if r.get("ended") == "refused" and stage == "filing":  # a refused perform is a different event
            lines.append(f"{r['ts']} task {r.get('task_id') or '?'}: refused: {r['what']}")
        elif r.get("ended") == "withdrawn":
            lines.append(f"{r['ts']} task {r.get('task_id') or '?'}: {r['what']}")
    return lines


def costs(company: Company, found: list[dict]) -> list[str]:
    """Cost per agent in the window, the total, and the most costly tasks. Each figure is marked reported
    (by the model program), worked out (from the price table) or unknown (tokens only)."""
    items = cost.entries(found, cost.prices(company.root))
    if not items:
        return ["no cost recorded in this window"]
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(item["who"], []).append(item)
    lines = [cost.line(who, group) for who, group in sorted(groups.items())]
    lines += cost.per_model(items)  # runs per model: what the leads on a strong model cost
    lines.append(cost.line("Total", items))
    per_task: dict[str, list[dict]] = {}
    for item in items:
        if item["task_id"]:
            per_task.setdefault(item["task_id"], []).append(item)
    ranked = sorted(per_task.items(), key=lambda kv: -cost.summed(kv[1])[0])[:TOP_TASKS]
    for number, (task_id, group) in enumerate(ranked, start=1):
        lines.append(f"most costly task {number}: {cost.line(f'{task_id} ({group[0]['who']})', group)}")
    return lines


def trust_fell(found: list[dict]) -> list[str]:
    """Agents whose trust score fell, with the reason lines (worked out by rule, information only)."""
    lines = []
    for r in _of(found, "score"):
        detail = r.get("detail") or {}
        change = detail.get("change")
        if detail.get("type") == "trust" and isinstance(change, (int, float)) and change < 0:
            lines.append(f"{detail.get('agent', '?')} {detail.get('day', '')}: {detail.get('score')} ({change:+.2f}): "
                         + "; ".join(str(x) for x in detail.get("reasons") or []))
    if lines:
        lines.append("trust scores are worked out by rule, not judged; information only, they change nothing an "
                     "agent may do")
    return lines


def agent_answers(found: list[dict]) -> list[str]:
    """Every answer of an approver agent in the window (approve, deny, sent to an owner) with its reason, and
    every owner answer that overruled one (design section 17)."""
    lines = []
    for r in _of(found, "approval"):
        detail = r.get("detail") or {}
        if not isinstance(detail, dict):
            continue
        decision = detail.get("agent_decision")
        if decision and not detail.get("late"):
            shown = {"approve": "approved", "deny": "denied", "owner": "sent to an owner"}.get(decision, decision)
            said = "harness" if detail.get("harness_reason") else "its reason"
            lines.append(f"{r['ts']} {r['who']} {shown} {detail.get('approval_id', '?')} (task "
                         f"{r.get('task_id') or '?'}, from {detail.get('requester', '?')}); {said}: "
                         f"{detail.get('reason', '')}")
        elif detail.get("overrules"):
            lines.append(f"{r['ts']} {r['who']} overruled {detail['overrules']} on {detail.get('approval_id', '?')}: "
                         f"{r.get('ended')}")
    return lines


LEAD_STEPS = ("delegated", "accepted", "sent_back", "answered", "sent_on", "reported")


def lead_work(found: list[dict]) -> list[str]:
    """What each lead agent delegated, accepted, sent back, answered and reported in the window, with one
    count line per lead first (design section 18)."""
    counts: dict[str, Counter] = {}
    lines = []
    for r in _of(found, "lead"):
        step = (r.get("detail") or {}).get("step") if isinstance(r.get("detail"), dict) else None
        if step not in LEAD_STEPS:
            continue
        counts.setdefault(str(r.get("who", "?")), Counter())[step] += 1
        lines.append(f"{r['ts']} {r.get('who', '?')} (task {r.get('task_id') or '?'}): {r['what']}")
    head = [f"lead {who}: delegated {c['delegated']}, accepted {c['accepted']}, sent back {c['sent_back']}, "
            f"answered {c['answered']}, sent on {c['sent_on']}, reported {c['reported']}"
            for who, c in sorted(counts.items())]
    return head + lines


@dataclass
class Report:
    head: str
    parts: list[tuple[str, list[str]]]
    broken: list[str]
    window: Window
    files: dict[str, str]  # the snapshot to save when the report is delivered
    footer: str = ""  # the last line: where the owner page is

    def text(self, max_lines: int = MAX_LINES, tail: str = "") -> str:
        out = [self.head, ""]
        for number, (title, lines) in enumerate(self.parts, start=1):
            out += [f"## {number}. {title}", ""]
            out += [f"{i}. {line}" for i, line in enumerate(lines[:max_lines] or ["nothing"], start=1)]
            if len(lines) > max_lines:
                out.append(f"{len(lines) - max_lines} more lines not shown{tail}")
            out.append("")
        if self.footer:
            out.append(self.footer)
        return "\n".join(out)


def build(company: Company, now: datetime | None = None) -> Report:
    now = now or datetime.now(UTC)
    win = window(company, now)
    files: dict[str, str] = {}

    def changes() -> list[str]:
        files.update(snapshot.take(company))
        before = snapshot.latest(company)
        if before is None:
            return [f"first snapshot ({len(files)} files); changes show from the next report on"]
        return snapshot.changes(before[1], files)

    makers: list[Callable[[], list[str]]] = [
        lambda: needs_you(company, now), lambda: failed_jobs(win.found), lambda: runs(win.found), changes,
        lambda: notes_and_updates(win.found), lambda: routing(win.found), lambda: failed_checks(win.found),
        lambda: refused_requests(win.found), lambda: costs(company, win.found), lambda: trust_fell(win.found),
        lambda: agent_answers(win.found), lambda: lead_work(win.found)]
    parts, broken = [], []
    for title, make in zip(TITLES, makers, strict=True):
        try:
            lines = [plain(line) for line in make()]
        except Exception as exc:  # noqa: BLE001 (one broken part must not stop the owners' report)
            broken.append(title)
            lines = [clean_line(f"this part could not be built: {type(exc).__name__}: {exc}", LINE_CHARS)]
        parts.append((title, lines))
    head = (f"# Daily report: {clean_line(company.name, 80)}, {now.strftime('%Y-%m-%d')}\n\n"
            f"Window: {win.start} to {_iso(now)}.")
    return Report(head, parts, broken, win, files)


def post_text(report: Report, rel: str) -> str:
    """The text for the chat post: every part, with fewer lines each until it fits."""
    text = report.text()
    lines = MAX_LINES
    while len(text) > MAX_POST_CHARS and lines > 0:
        lines -= 1 if lines <= 10 else 10
        text = report.text(max(lines, 0), tail=f" (full report: {rel})")
    return text[:MAX_POST_CHARS]


def run(company: Company, *, now: datetime | None = None, post: bool = True) -> tuple[list[str], int]:
    """Build, save and post the report, one run at a time. Returns (lines to print, exit code). A failure
    after the post (saving the snapshot or the record) is raised: the owners got the post, and the next
    report holds the same window again."""
    folder = company.state / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # two overlapping runs would post the same window twice
        return _run(company, now or datetime.now(UTC), post)


def _run(company: Company, now: datetime, post: bool) -> tuple[list[str], int]:
    # Imported here: the page reads this module's part 1.
    from harness.page import build as owner_page

    report = build(company, now)
    try:  # the page is a view for the owners: a failure is said, and the report still goes out
        page = owner_page.write(company, now)
        report.footer = (f"Owner page: {page.relative_to(company.root).as_posix()} (written now; owners only, it "
                         "loads nothing from outside)")
    except Exception as exc:  # noqa: BLE001
        report.footer = clean_line(f"Owner page: not written: {type(exc).__name__}: {exc}", LINE_CHARS)
    path = company.state / "reports" / f"daily-{now.strftime('%Y-%m-%dT%H%M%SZ')}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.text(FILE_LINES), encoding="utf-8")  # the saved file holds every line
    rel = path.relative_to(company.root).as_posix()
    said = [f"report saved: {rel}"]
    posted_ok = False
    if not post:
        said.append("not posted (--no-post): the next report holds the same window again")
    elif not company.adapters.get("chat", ""):
        said.append("not posted: no chat adapter in [adapters]; the saved file is the report")
        posted_ok = True
    else:
        try:
            load_adapter(company.adapters["chat"], company.root).post(company.root, post_text(report, rel))
            said.append("posted through the chat adapter")
            posted_ok = True
        except Exception as exc:  # noqa: BLE001 (the saved file is still there; the next report retries)
            said.append(clean_line(f"not posted: {type(exc).__name__}: {exc}", LINE_CHARS))
            report.broken.append("chat post")
    delivered = posted_ok and not report.broken
    if delivered:
        snapshot.save(company, report.files, now)
    records.write(company.root, "report", who=WHO, what=f"daily report {now.strftime('%Y-%m-%d')}: "
                  f"{'delivered' if delivered else 'not delivered'}", output_ref=rel,
                  ended="ok" if delivered else "not delivered",
                  detail={"parts": {t: len(lines) for t, lines in report.parts}, "broken": report.broken,
                          "delivered": delivered, "through": report.window.through})
    if report.broken:
        said.append(f"parts that failed: {', '.join(report.broken)}; the next report holds this window again")
    return said, 1 if report.broken else 0
