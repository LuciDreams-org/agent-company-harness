"""Design check 12 and behaviour 23: failed jobs become tasks. A job failing many nights keeps one open task;
a monitor-only job makes no task; a project's job becomes a hand-off task."""

import json
import unittest

from harness import records
from harness.board import db
from harness.board import tasks as board
from tests.support import CompanyTest


def failure(job, night, code=1):
    return {"job": job, "ts": f"2026-12-{night:02d}T02:00:00Z", "exit": code, "output": f"{job}: failed night {night}"}


class JobFailuresTest(CompanyTest):
    def log(self, *lines, raw=""):
        path = self.company / "state" / "crash.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as out:
            for line in lines:
                out.write(json.dumps(line) + "\n")
            out.write(raw)

    def failures(self):
        return self.ach("jobs", "failures").stdout

    def tasks(self, **kw):
        conn = db.connect(self.company)
        try:
            return board.list_tasks(conn, **kw)
        finally:
            conn.close()


class TestOneOpenTaskPerJob(JobFailuresTest):
    def test_job_failing_many_nights_keeps_one_open_task(self):
        for night in (1, 2, 3):
            self.log(failure("stock-sync", night))
            self.failures()
        tasks = self.tasks(agent="ops")
        self.assertEqual(len(tasks), 1)
        task = tasks[0]
        self.assertEqual((task["kind"], task["source"], task["job_name"], task["priority"]),
                         ("job-failure", "job-failure", "stock-sync", 1))
        self.assertIn("stock-sync: failed night 1", task["body"])
        self.assertIn("autofix: diagnose-only", task["body"])  # it writes to the live store
        messages = records.read(self.company, task_id=task["id"], kind="message")
        self.assertEqual([m["what"] for m in messages],
                         ["failed again at 2026-12-02T02:00:00Z (exit 1)", "failed again at 2026-12-03T02:00:00Z (exit 1)"])

    def test_a_new_failure_after_the_task_closed_makes_a_new_task(self):
        self.log(failure("stock-sync", 1))
        self.failures()
        first = self.tasks(agent="ops")[0]["id"]
        self.ach("task", "stop", first)
        self.log(failure("stock-sync", 2))
        self.failures()
        self.assertEqual(len(self.tasks(agent="ops", states=("open",))), 1)
        self.assertNotEqual(self.tasks(agent="ops", states=("open",))[0]["id"], first)

    def test_lines_are_read_once_and_a_half_written_line_waits(self):
        self.log(failure("margin-report", 1), raw='{"job": "inbox-sw')
        self.failures()
        self.assertEqual(len(self.tasks()), 1)
        self.failures()  # nothing new
        self.assertEqual(len(list(records.read(self.company, kind="job_failure"))), 1)
        self.log(raw='eep", "ts": "2026-12-01T03:00:00Z", "exit": 2, "output": "x"}\n')
        self.failures()
        self.assertEqual(sorted(t["agent"] for t in self.tasks()), ["finance", "support-inbox"])

    def test_rotated_log_is_read_from_the_start(self):
        self.log(failure("margin-report", 1), failure("stock-sync", 1))
        self.failures()
        (self.company / "state" / "crash.jsonl").write_text(json.dumps(failure("inbox-sweep", 2)) + "\n")
        self.failures()
        self.assertIn("support-inbox", [t["agent"] for t in self.tasks()])

    def test_rotated_log_that_already_grew_past_the_offset_is_read_from_the_start(self):
        self.log(failure("margin-report", 1))
        self.failures()
        path = self.company / "state" / "crash.jsonl"
        path.write_text("".join(json.dumps(failure(j, 2)) + "\n" for j in ("inbox-sweep", "stock-sync", "backup-push")))
        self.failures()
        self.assertEqual(sorted(t["job_name"] for t in self.tasks()),
                         ["backup-push", "inbox-sweep", "margin-report", "stock-sync"])
        self.assertFalse(any("not readable" in r["what"] for r in records.read(self.company, kind="job_failure")))


class TestOtherOwners(JobFailuresTest):
    def test_monitor_only_job_makes_no_task_only_a_record(self):
        self.log(failure("error-review", 1))
        self.failures()
        self.assertEqual(self.tasks(), [])
        found = list(records.read(self.company, kind="job_failure"))
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["detail"]["monitor_only"])

    def test_project_job_becomes_a_hand_off_task(self):
        self.log(failure("app-keepalive", 1))
        self.failures()
        task = self.tasks()[0]
        self.assertEqual((task["agent"], task["check_name"], task["kind"]), ("project:shop-app", "handoff-done", ""))

    def test_one_bad_line_never_stops_or_replays_the_others(self):
        jobs = self.company / "jobs.toml"
        text = jobs.read_text()
        start = text.index('name = "backup-push"')
        jobs.write_text(text[:start] + text[start:].replace('owner = "ops"', 'owner = "checker"', 1))
        self.log(failure("margin-report", 1), {"job": []}, failure("backup-push", 1), failure("stock-sync", 1))
        self.failures()  # backup-push: its owner has no job-failure kind, so adding its task raises
        self.assertEqual(sorted(t["agent"] for t in self.tasks()), ["finance", "ops"])
        self.assertTrue(any("not handled" in r["what"] for r in records.read(self.company, kind="job_failure")))
        self.failures()  # nothing replayed
        finance = self.tasks(agent="finance")[0]
        self.assertEqual(list(records.read(self.company, task_id=finance["id"], kind="message")), [])

    def test_unknown_job_and_unreadable_line_are_kept_as_records(self):
        self.log(failure("no-such-job", 1), raw="not json\n")
        self.failures()
        self.assertEqual(self.tasks(), [])
        whats = [r["what"] for r in records.read(self.company, kind="job_failure")]
        self.assertEqual(whats, ["no-such-job failed; not in the scheduler file", "crash log line not readable"])


if __name__ == "__main__":
    unittest.main()
