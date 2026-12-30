"""Trust score per agent: one number, worked out once a day from the records (design section 16). No model.

Taken from the SDD harness trust battery: a fixed starting value and a cap on how far one day can move the
score (its daily-maintenance step clamps a day's change to [-4.5, +4.5]). Its starting value is in a file
this project's copy does not hold; 50 on a 0 to 100 scale is used (docs/DECISIONS.md, decision 33).

| # | Step | Rule |
|---|---|---|
| 1 | Days | Every whole UTC day after the last scored day, up to yesterday; at most the last 7 days (the SDD harness caps its window at 7 days too). Each scored day leaves a `score` record of type `trust_day`. |
| 2 | Events | `harness/scores/events.py` counts what each agent did that day. |
| 3 | Change | The sum of weight times count over the events (`weights.toml`, the company's `scores.toml` wins), cut to the day cap. |
| 4 | Score | The agent's last score (the start value before its first) plus the change, kept between 0 and 100. |
| 5 | Keep | One `score` record of type `trust` per agent and day, with the score, the change, the change before the cap and one reason line per event. A day with no work, or no event with a weight, writes nothing: the score stays. |

Scores are information only: no score changes what an agent may do, which tier it has, or what needs approval.
"""

from __future__ import annotations

import fcntl
import math
import tomllib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from harness import records
from harness.company.table import Company, CompanyError
from harness.scores import events

DEFAULTS = Path(__file__).resolve().with_name("weights.toml")
COMPANY_FILE = "scores.toml"
WHO = "job:trust-score"
MAX_DAYS = 7
LOW, HIGH = 0.0, 100.0
LABELS = {
    "first_pass": "work passed in the first round", "passed_later": "work passed in a later round",
    "sent_back": "work sent back", "all_rounds": "task used all its rounds and went to a person",
    "failed_run": "run failed or timed out", "approval_approved": "approval request approved",
    "approval_denied": "approval request denied", "approval_refused": "approval request refused at filing",
    "approval_withdrawn": "approval request withdrawn", "repeated_failed_call": "same failed tool call again",
    "failed_job": "owned scheduled job failed",
    "corrected_again": "owner had to correct or explain the same thing again",
    "approval_overruled": "an owner overruled its answer as an approver agent",
}
MARK = "worked out by rule, not judged; information only"
MAX_WEIGHT = 20  # a weight or day cap above it would make the cap meaningless


def _numbers(data: object, where: str) -> dict[str, float]:
    if not isinstance(data, dict):
        raise CompanyError(f"{where}: [trust] must be a table")
    out = {}
    for key, value in data.items():
        if key not in LABELS and key not in ("start", "day_cap"):
            raise CompanyError(f"{where}: unknown trust weight {key!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise CompanyError(f"{where}: trust weight {key} must be a number")
        if key != "start" and abs(value) > MAX_WEIGHT:
            raise CompanyError(f"{where}: trust weight {key} must be between -{MAX_WEIGHT} and {MAX_WEIGHT}")
        out[key] = float(value)
    return out


def weights(company: Company) -> dict[str, float]:
    found = _numbers(tomllib.loads(DEFAULTS.read_text(encoding="utf-8")).get("trust"), DEFAULTS.name)
    own = company.root / COMPANY_FILE
    where = DEFAULTS.name
    if own.is_file():
        where = COMPANY_FILE
        try:
            data = tomllib.loads(own.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise CompanyError(f"{COMPANY_FILE}: {exc}") from exc
        found.update(_numbers(data.get("trust", {}), COMPANY_FILE))
    if not LOW <= found["start"] <= HIGH or found["day_cap"] <= 0:
        raise CompanyError(f"{where}: start must be 0 to 100 and day_cap above 0")
    return found


def history(company: Company) -> list[dict]:
    """Every trust line in order: {day, agent, score, change, raw, reasons}."""
    out = []
    for r in records.read(company.root, kind="score"):
        d = r.get("detail") or {}
        if isinstance(d, dict) and d.get("type") == "trust" and r.get("who") == WHO:
            out.append({"day": str(d.get("day", "")), "agent": str(d.get("agent", "")), "score": d.get("score"),
                        "change": d.get("change"), "raw": d.get("raw"), "reasons": d.get("reasons") or [],
                        "ts": r.get("ts", "")})
    kept, seen = [], set()
    for h in out:  # a day scored twice (a crash before its day marker) keeps its first line only
        if isinstance(h["score"], (int, float)) and isinstance(h["change"], (int, float)) \
                and (h["day"], h["agent"]) not in seen:
            seen.add((h["day"], h["agent"]))
            kept.append(h)
    return kept


def scored_days(company: Company) -> set[str]:
    """Days with a day marker, or with any trust line (a run that stopped before writing its marker)."""
    return {str((r.get("detail") or {}).get("day", "")) for r in records.read(company.root, kind="score")
            if r.get("who") == WHO and isinstance(r.get("detail"), dict)
            and r["detail"].get("type") in ("trust_day", "trust")}


def _fmt(value: float) -> str:
    return f"{value:+.2f}".rstrip("0").rstrip(".") if value % 1 else f"{value:+.0f}"


def score_day(company: Company, day: str, counted: dict, last: dict[str, float], w: dict[str, float]) -> list[dict]:
    lines = []
    for agent in sorted(counted):
        hits = [(event, n) for event, n in sorted(counted[agent].items()) if w.get(event)]
        if not hits:
            continue
        raw = round(sum(w[event] * n for event, n in hits), 4)
        change = max(-w["day_cap"], min(w["day_cap"], raw))
        before = last.get(agent, w["start"])
        score = round(max(LOW, min(HIGH, before + change)), 2)
        reasons = [f"{n} x {LABELS[event]} ({_fmt(w[event] * n)})" for event, n in hits]
        if change != raw:
            reasons.append(f"day change {_fmt(raw)} cut to {_fmt(change)} (the day cap)")
        lines.append({"day": day, "agent": agent, "score": score, "change": round(score - before, 2), "raw": raw,
                      "reasons": reasons})
        last[agent] = score
    return lines


def run(company: Company, now: datetime | None = None) -> list[str]:
    """Score every whole day not scored yet (at most the last 7). Returns what it did, one line each."""
    now = now or datetime.now(UTC)
    folder = company.state / "scores"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # two runs at once would score a day twice
        w = weights(company)
        done = scored_days(company)
        yesterday = now.date() - timedelta(days=1)
        days = [str(yesterday - timedelta(days=n)) for n in range(MAX_DAYS - 1, -1, -1)]
        days = [d for d in days if d not in done and (not done or d > max(done))]
        if not days:
            return ["nothing to score: every whole day is scored"]
        counted = events.count(company, since_day=days[0])
        last = {h["agent"]: float(h["score"]) for h in history(company)}
        said = []
        for day in days:
            lines = score_day(company, day, counted.get(day, {}), last, w)
            for line in lines:
                records.write(company.root, "score", who=WHO, what=f"trust {line['agent']} {day}: {line['score']} "
                              f"({_fmt(line['change'])}; {MARK})", ended=line["score"],
                              detail={"type": "trust", **line})
            records.write(company.root, "score", who=WHO, what=f"trust scores for {day}: {len(lines)} changed",
                          detail={"type": "trust_day", "day": day, "changed": len(lines)})
            said.append(f"{day}: {len(lines)} agents changed")
        return said


def standing(company: Company, today: date | None = None) -> list[dict]:
    """Each roster agent: score now, change over 7 days, the 7 daily scores, and the reasons of those days."""
    today = today or datetime.now(UTC).date()
    w = weights(company)
    lines = history(company)
    week = [str(today - timedelta(days=n)) for n in range(7, 0, -1)]  # the 7 whole days before today
    out = []
    for agent in sorted(company.agents):
        own = [h for h in lines if h["agent"] == agent]
        before = [h for h in own if h["day"] < week[0]]
        score, points = (before[-1]["score"] if before else w["start"]), []
        for day in week:
            for h in own:
                if h["day"] == day:
                    score = h["score"]
            points.append(score)
        now_score = own[-1]["score"] if own else w["start"]
        start = before[-1]["score"] if before else w["start"]
        reasons = [f"{h['day']} {_fmt(h['change'])}: {'; '.join(h['reasons'])}" for h in own if h["day"] in week]
        out.append({"agent": agent, "score": now_score, "change_7d": round(now_score - start, 2), "points": points,
                    "reasons": reasons, "scored": bool(own)})
    return out
