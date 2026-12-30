"""Made-up board and records for a copy of the example company, so the owner page and the scores can be
checked and pictured with no real run. Every name, number and line here is made up.

Usage: `python3 -m harness.testing.sample_state <company folder copy> [--hostile]`. It refuses a folder that
already has a board, so it never mixes with real state. `--hostile` adds records whose text holds markup,
a script and an outside address, which the page must show as text.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness import records
from harness.board import db
from harness.board import tasks as board

HOSTILE = '<script>alert("x")</script><img src=https://bad.example/p.png> <b>bold</b> & "quotes"'
WORK = {  # agent: (tasks a day, first-pass share in tenths, failed runs in ten days)
    "content-writer": (2, 8, 1), "social": (2, 6, 2), "support-inbox": (3, 9, 0), "finance": (1, 7, 1),
    "ops": (1, 5, 3), "developer": (1, 6, 1),
}


NOW: list[datetime] = []  # the time of the fill: no made-up record is later than it


def _ts(day: datetime, hour: int, minute: int = 0) -> str:
    moment = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if NOW and moment > NOW[0]:
        moment = NOW[0] - timedelta(minutes=(hour * 7 + minute) % 300 + 1)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _usage(n: int, agent: str) -> dict:
    tokens = 4000 + 900 * (n % 7) + 300 * len(agent)
    usage = {"model": "stub-model", "tokens_in": tokens // 10, "tokens_out": tokens // 8, "cached_tokens": tokens,
             "turns": 3 + n % 4}
    if n % 5:  # one in five figures has no reported cost: worked out or unknown
        usage["cost_usd"] = round(0.004 + 0.0015 * (n % 9) + 0.0002 * len(agent), 4)
    return usage


def fill(company: Path, *, now: datetime | None = None, hostile: bool = False) -> None:
    now = now or datetime.now(UTC)
    NOW[:] = [now]
    if (company / "state" / "board.sqlite").exists():
        raise SystemExit(f"{company} already has a board: use a fresh copy of the example")
    conn = db.connect(company)
    n = 0
    try:
        for back in range(9, -1, -1):
            day = now - timedelta(days=back)
            for agent, (per_day, first_pass, failures) in WORK.items():
                for k in range(per_day):
                    n += 1
                    with conn:
                        task = board.add(conn, company, title=f"sample task {n} for {agent}", agent=agent,
                                         source="command", created_by="owner:maya")
                    ts = _ts(day, 7 + (n % 10), (7 * n) % 60)
                    failed = ((n + back * 7) % 10) < failures and k == 0
                    run_id = f"r-{n:010x}"
                    records.write(company, "run_end", who=agent, what=f"run of {task['id']}", task_id=task["id"],
                                  run_id=run_id, ended=1 if failed else 0, duration_s=30 + n % 90, ts=ts,
                                  detail={"usage": _usage(n, agent)})
                    records.write(company, "run_end", who="checker", what=f"run of {task['id']}", task_id=task["id"],
                                  run_id=f"r-c{n:09x}", ended=0, duration_s=20, ts=ts,
                                  detail={"usage": _usage(n + 3, "checker")})
                    passed = ((n * 7 + back * 3) % 10) < first_pass
                    records.write(company, "verdict", who="checker", what="pass: ok" if passed else
                                  "reject: the price line is missing", task_id=task["id"], ended="pass" if passed
                                  else "reject", ts=ts, detail={"round": 1})
                    state = "done" if passed else ("needs_person" if n % 3 == 0 else "open")
                    if back == 0 and k == per_day - 1:
                        state = "taken" if n % 2 else "review"
                    with conn:
                        conn.execute("UPDATE tasks SET state = ?, state_reason = ? WHERE id = ?",
                                     (state, "which store does this cover?" if state == "needs_person" else "",
                                      task["id"]))
                    if state == "needs_person":
                        records.write(company, "task", who="runner", what="state needs_person: a question",
                                      task_id=task["id"], ended="needs_person", ts=ts)
                    if agent in ("content-writer", "support-inbox") and k == 0:
                        records.write(company, "skill_use", who=agent, what="used skill plain-words",
                                      task_id=task["id"], ts=ts, detail={"skill": "plain-words"})
                    if agent == "support-inbox" and k == 1:
                        ended = "approved" if n % 4 else "denied"
                        records.write(company, "approval", who="owner:tom", what=f"{ended} email",
                                      task_id=task["id"], ended=ended, ts=ts, detail={"approval_id": f"a-{n:010x}"})
                    if agent == "content-writer" and k == 1:
                        low = back % 3 == 0
                        brief = "Write the spring sale post." if low else (
                            "Write the spring sale post for the shop page. Only the three stores in the north. "
                            "Done when the text has the dates and prices, at most 120 words, as markdown.")
                        records.write(company, "score", who="runner", task_id=task["id"], ts=ts,
                                      what="brief of a task", ended=1.8 if low else 4.5,
                                      detail={"type": "brief", "brief_of": "task", "by": "content-writer",
                                              "to": "social", "score": 1.8 if low else 4.5,
                                              "dims": {"context": 2, "ask": 2, "scope": 2, "done": 1} if low else
                                              {"context": 4, "ask": 4, "scope": 5, "done": 5}, "words": len(brief.split())})
            records.write(company, "report", who="job:daily-report", what="daily report: delivered",
                          ts=_ts(day, 6, 30), ended="ok", detail={"delivered": False, "parts": {}, "broken": []})
            records.write(company, "plan", who="job:daily-plan", what="daily plan", ts=_ts(day, 5), detail={})
            if back in (6, 2):
                records.write(company, "job_failure", who="job:stock-sync", what="stock-sync failed",
                              ts=_ts(day, 4), detail={"job": "stock-sync", "exit": 2})
            if back == 4:
                records.write(company, "tool_failure", who="ops", what="Bash failed: exit 1", ts=_ts(day, 9),
                              detail={"tool": "Bash", "input": {"command": "stock-sync --all"}, "error": "exit 1"})
                records.write(company, "tool_failure", who="ops", what="Bash failed: exit 1", ts=_ts(day, 10),
                              detail={"tool": "Bash", "input": {"command": "stock-sync --all"}, "error": "exit 1"})
            if back == 3:
                records.write(company, "note", who="owner:maya", what="owner correction: prices include tax",
                              ts=_ts(day, 11), detail={"layer": "correction", "skill": "", "agent": "social",
                                                       "again": "n-0a1b2c3d"})
                records.write(company, "note", who="checker", what="Always name the store in a post.",
                              ts=_ts(day, 12), detail={"layer": "short", "target": "short:social", "id": "n-1a2b3c4d",
                                                       "source": "owner:maya", "agent": "social"})
                records.write(company, "role_change", who="owner:maya", what="accepted p-1 for social: version 3",
                              ts=_ts(day, 13), ended="accepted", detail={"id": "p-1", "agent": "social"})
            if back == 1:
                records.write(company, "skill_update", who="job:skills-nightly", what="added a lesson to post-writer",
                              ts=_ts(day, 2), detail={"skill": "post-writer", "file": "SKILL.md", "backup": "b-1"})
                records.write(company, "model_call", who="job:skills-nightly", what="model call (stub-model)",
                              ts=_ts(day, 2, 5), detail={"usage": _usage(4, "nightly")})
        with conn:
            ask = board.add(conn, company, title="a refund over the limit for a shopper", agent="support-inbox",
                            source="command", created_by="owner:maya")
        conn.execute("INSERT INTO approvals (id, task_id, agent, kind, draft_path, draft_hash, summary, requested_at) "
                     "VALUES ('a-sample0001', ?, 'support-inbox', 'email', 'state/drafts/x', 'h', "
                     "'reply to a shopper about a late wheel', ?)", (ask["id"], _ts(now, max(now.hour - 1, 0))))
        conn.commit()
        if hostile:
            with conn:
                bad = board.add(conn, company, title=HOSTILE, agent="social", source="command", created_by="owner:maya")
                conn.execute("UPDATE tasks SET state = 'needs_person', state_reason = ? WHERE id = ?",
                             (HOSTILE, bad["id"]))
            records.write(company, "message", who="social", what=HOSTILE, task_id=bad["id"])
            records.write(company, "note", who="owner:maya", what=HOSTILE, detail={"layer": "shared"})
    finally:
        conn.close()


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: python3 -m harness.testing.sample_state <company folder copy> [--hostile]", file=sys.stderr)
        return 2
    fill(Path(argv[0]), hostile="--hostile" in argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
