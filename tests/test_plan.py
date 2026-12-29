"""Design check 16 and the plan way of check 1: the daily plan adds tasks for failed jobs, sets priorities from
due dates (plan section 6, rule 1) and calls no model."""

import json
from datetime import UTC, datetime, timedelta

from harness import records
from harness.board import db
from harness.board import tasks as board
from harness.company.table import load
from harness.plan import daily
from tests.support import CompanyTest, done_step


class PlanTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.now = datetime(2026, 6, 10, 12, 0, tzinfo=UTC)

    def add(self, title, due=None, priority=3):
        args = ["task", "add", "--agent", "finance", "--title", title, "--kind", "report",
                "--priority", str(priority)]
        if due is not None:
            args += ["--due", due]
        return self.ach(*args).stdout.strip()

    def task(self, task_id):
        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()

    def crash(self, job):
        path = self.company / "state" / "crash.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as out:
            out.write(json.dumps({"job": job, "ts": "2026-06-10T01:00:00Z", "exit": 2, "output": "no stock file"}) + "\n")


class TestPriorities(PlanTest):
    def test_overdue_gets_1_soon_gets_at_most_2_others_unchanged(self):
        overdue = self.add("overdue", "2026-06-09")
        soon = self.add("due tomorrow morning", "2026-06-11T09:00:00Z")
        today = self.add("due today", "2026-06-10")
        later = self.add("due next week", "2026-06-17")
        none = self.add("no due date")
        high = self.add("already high, due soon", "2026-06-11T08:00:00Z", priority=1)
        lines = daily.run(load(self.company), now=self.now)
        self.assertEqual([self.task(t)["priority"] for t in (overdue, soon, today, later, none, high)],
                         [1, 2, 2, 3, 3, 1])
        self.assertEqual(sum(line.startswith("priority:") for line in lines), 3)
        self.assertEqual(daily.run(load(self.company), now=self.now), ["nothing to plan today"])  # twice: no change

    def test_a_due_value_that_is_not_a_date_is_listed_never_guessed(self):
        odd = self.add("odd due", "next friday")
        far = self.add("far future", "9999-12-31")
        self.assertIsNone(daily.due_time("20260601"))  # only the two documented forms
        late = self.add("overdue after the odd ones", "2026-06-01")
        lines = daily.run(load(self.company), now=self.now)
        self.assertTrue(any("due not a date" in line and odd in line for line in lines))
        self.assertTrue(any("due not a date" in line and far in line for line in lines))
        self.assertEqual([self.task(t)["priority"] for t in (odd, far, late)], [3, 3, 1])  # the rest still planned
        self.assertEqual(len(list(records.read(self.company, kind="plan"))), 1)

    def test_a_priority_change_keeps_a_stuck_runs_clock(self):
        stuck = self.add("stuck and overdue", "2026-06-01")
        conn = db.connect(self.company)
        try:
            conn.execute("UPDATE tasks SET state = 'taken', updated_at = '2026-06-09T00:00:00Z' WHERE id = ?", (stuck,))
        finally:
            conn.close()
        daily.run(load(self.company), now=self.now)
        self.assertEqual((self.task(stuck)["priority"], self.task(stuck)["updated_at"]), (1, "2026-06-09T00:00:00Z"))

    def test_closed_tasks_are_left_alone(self):
        done = self.add("closed and overdue", "2026-01-01")
        conn = db.connect(self.company)
        try:
            conn.execute("UPDATE tasks SET state = 'done' WHERE id = ?", (done,))
        finally:
            conn.close()
        daily.run(load(self.company), now=self.now)
        self.assertEqual(self.task(done)["priority"], 3)


class TestPlanWay(PlanTest):
    def test_failed_job_becomes_a_task_that_reaches_done_with_no_model_call(self):
        self.crash("stock-sync")
        self.plan({"Job stock-sync failed": [done_step()]})
        out = self.ach("plan", "daily").stdout
        self.assertIn("failed job: stock-sync: task", out)
        task_id = out.split("task ")[1].split()[0]
        self.assertEqual((self.task(task_id)["agent"], self.task(task_id)["source"]), ("ops", "job-failure"))
        self.assertIn(f"{task_id}  done", self.ach("runner", "tick", "--wait").stdout)
        self.assertFalse((self.company / "state" / "model-calls").exists())
        self.assertFalse((self.company / "state" / "fake-model" / "prompts.jsonl").exists())
        plans = list(records.read(self.company, kind="plan"))
        self.assertEqual(len(plans), 1)

    def test_soon_is_one_day(self):
        self.assertEqual(daily.SOON, timedelta(days=1))
