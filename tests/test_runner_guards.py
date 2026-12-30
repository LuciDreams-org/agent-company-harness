"""Regression tests for runner bugs found in the wave 1 review (docs/BUG-CATALOG.md rows 1 to 8)."""

import json
import time
import unittest

from harness.board import db
from harness.board import tasks as board
from harness.runner import run, tick
from tests.support import ROOT, CompanyTest, done_step


class RunnerGuardTest(CompanyTest):
    def add(self, title, **kw):
        conn = db.connect(self.company)
        try:
            return board.add(conn, self.company, title=title, agent=kw.pop("agent", "content-writer"),
                             source="command", created_by="owner:maya", kind=kw.pop("kind", "research"), **kw)["id"]
        finally:
            conn.close()

    def task(self, task_id):
        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()

    def set_field(self, task_id, **fields):
        conn = db.connect(self.company)
        try:
            board.update(conn, task_id, **fields)
        finally:
            conn.close()


class TestRunnerErrors(RunnerGuardTest):
    def test_unknown_check_sends_task_to_a_person(self):
        task_id = self.add("bad check", check_name="no-such-check")
        tick.tick(self.company, wait=True)
        task = self.task(task_id)
        self.assertEqual(task["state"], "needs_person")
        self.assertIn("runner error", task["state_reason"])

    def test_agent_run_over_the_time_limit_fails(self):
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('test_command = ["sh", "tests/run.sh"]',
                                                 'test_command = ["sh", "tests/run.sh"]\nrun_timeout_s = 1'))
        self.plan({"slow": [dict(done_step(), sleep=5)]})
        task_id = self.add("slow")
        tick.tick(self.company, wait=True)
        task = self.task(task_id)
        self.assertEqual(task["state"], "open")
        self.assertIn(f"exit code {run.TIMEOUT_EXIT}", task["state_reason"])

    def test_no_time_limit_unless_the_table_sets_one(self):
        from harness.company.table import load

        self.assertIsNone(load(self.company).run_timeout_s)
        blank = (ROOT / "examples" / "blank" / "company.toml").read_text()
        self.assertNotIn("\nrun_timeout_s", blank)  # the blank table leaves it off too
        self.plan({"slow but fine": [dict(done_step(), sleep=1.5)]})
        task_id = self.add("slow but fine")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "done")

    def test_nothing_the_agent_started_outlives_its_run(self):
        self.plan({"leave a loop": [dict(done_step(), background={"seconds": 1.5, "file": "late.txt"})]})
        task_id = self.add("leave a loop")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "done")
        time.sleep(2.5)
        self.assertFalse((self.company / "late.txt").exists())


class TestOutputsStayInside(RunnerGuardTest):
    def test_absolute_output_path_is_a_failed_run(self):
        self.plan({"escape": [{"result": {"status": "done", "outputs": ["/etc/hostname"]}}]})
        task_id = self.add("escape")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "open")
        self.assertIn("inside the run folder", self.task(task_id)["state_reason"])

    def test_link_out_of_the_run_folder_fails_the_check(self):
        self.plan({"link": [{"links": {"out.md": "/etc/hostname"},
                             "result": {"status": "done", "outputs": ["out.md"]}}]})
        task_id = self.add("link")
        tick.tick(self.company, wait=True)
        task = self.task(task_id)
        self.assertEqual(task["state"], "open")
        self.assertIn("outside the run folder", task["state_reason"])


class TestCheckerNeedsSavedWork(RunnerGuardTest):
    def test_review_without_saved_work_goes_to_a_person(self):
        task_id = self.add("orphan review", kind="newsletter")
        conn = db.connect(self.company)
        try:
            board.take(conn, task_id, from_state="open", to_state="review")
        finally:
            conn.close()
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "needs_person")

    def test_work_is_saved_before_the_task_enters_review(self):
        self.plan({"guide": [done_step()], "checker:guide": [{"result": {"status": "done", "verdict": "pass"}}]})
        task_id = self.add("guide", kind="newsletter", needs_review=True)
        claimed = tick.claim(self.company)
        work_file = self.company / "state" / "work" / f"{task_id}.json"
        original, seen = board.set_state, []

        def watching(conn, company, tid, state, *args, **kwargs):
            if state == "review":
                seen.append(work_file.is_file())
            return original(conn, company, tid, state, *args, **kwargs)

        board.set_state = watching
        try:
            run.run_task(self.company, claimed[0][0])
        finally:
            board.set_state = original
        self.assertEqual(seen, [True])  # the work file existed when the task entered review
        self.assertEqual(self.task(task_id)["state"], "review")
        work = json.loads((self.company / "state" / "work" / f"{task_id}.json").read_text())
        self.assertTrue(work["outputs"][0].endswith("out.md"))


class TestSameOutputInARow(RunnerGuardTest):
    def test_progress_between_repeats_resets_the_count(self):
        # h1, h1, h2, h2: never two repeats in a row, so never set aside for nothing new.
        steps = [done_step(files={"out.md": t}) for t in ("a\n", "a\n", "b\n", "b\n")]
        self.plan({"progress": steps})
        task_id = self.add("progress", check_name="command:checks/content-gate.sh")
        (self.company / "checks" / "content-gate.sh").write_text("#!/bin/sh\nexit 0\n")
        for _ in range(4):
            self.set_field(task_id, fail_count=0)
            conn = db.connect(self.company)
            try:
                if self.task(task_id)["state"] == "done":
                    board.set_state(conn, self.company, task_id, "open", "again", who="owner:maya",
                                    expected=("done",))
            finally:
                conn.close()
            tick.tick(self.company, wait=True)
            self.assertEqual(self.task(task_id)["state"], "done")

    def test_three_identical_passing_runs_are_set_aside(self):
        self.plan({"same": [done_step(files={"out.md": "a\n"})]})
        task_id = self.add("same")
        states = []
        for _ in range(3):
            conn = db.connect(self.company)
            try:
                if self.task(task_id)["state"] == "done":
                    board.set_state(conn, self.company, task_id, "open", "again", who="owner:maya",
                                    expected=("done",))
            finally:
                conn.close()
            tick.tick(self.company, wait=True)
            states.append(self.task(task_id)["state"])
        self.assertEqual(states, ["done", "done", "set_aside"])


class TestStateGuards(RunnerGuardTest):
    def test_run_ending_after_a_stop_changes_nothing(self):
        self.plan({"stopped meanwhile": [dict(done_step(), board_state="stopped")]})
        task_id = self.add("stopped meanwhile")
        outcome = tick.tick(self.company, wait=True)[0]
        self.assertEqual(outcome.state, "stopped")
        self.assertEqual(self.task(task_id)["state"], "stopped")

    def test_only_the_runner_or_an_owner_on_needs_person_sets_done(self):
        task_id = self.add("closing")
        conn = db.connect(self.company)
        try:
            with self.assertRaises(board.TaskError):
                board.set_state(conn, self.company, task_id, "done", "agent says so", who="agent:social",
                                expected=("open",))
            with self.assertRaises(board.TaskError):
                board.set_state(conn, self.company, task_id, "done", "owner", who="owner:maya", expected=("open",))
            board.set_state(conn, self.company, task_id, "needs_person", "check", who="runner", expected=("open",))
            board.set_state(conn, self.company, task_id, "done", "confirmed", who="owner:maya",
                            expected=("needs_person",))
        finally:
            conn.close()
        self.assertEqual(self.task(task_id)["state"], "done")

    def test_conflicting_move_raises(self):
        task_id = self.add("conflict")
        conn = db.connect(self.company)
        try:
            with self.assertRaises(board.StateConflict):
                board.set_state(conn, self.company, task_id, "open", "x", who="runner", expected=("taken",))
        finally:
            conn.close()


class TestTaskFields(RunnerGuardTest):
    def test_mistyped_kind_is_refused(self):
        proc = self.ach("task", "add", "--agent", "content-writer", "--title", "t", "--kind", "newsltter",
                        check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("needs --kind", proc.stderr)

    def test_publishing_kind_cannot_skip_the_checker(self):
        proc = self.ach("task", "add", "--agent", "content-writer", "--title", "t", "--kind", "newsletter",
                        "--no-review", check=False)
        self.assertEqual(proc.returncode, 1)
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "t",
                           "--kind", "newsletter").stdout.strip()
        self.assertEqual(self.task(task_id)["needs_review"], 1)

    def test_check_outside_the_agents_list_is_refused(self):
        proc = self.ach("task", "add", "--agent", "finance", "--title", "t", "--kind", "report",
                        "--check", "page-live", check=False)
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
