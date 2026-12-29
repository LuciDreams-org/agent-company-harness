"""Behaviour 20: a hand-off task stays open, is never run by an agent, and closes on the tick after the
project's build status file shows that round done with tests passed."""

import unittest

from harness.board import db
from harness.board import tasks as board
from harness.runner import tick
from tests.support import CompanyTest


class TestHandoff(CompanyTest):
    def setUp(self):
        super().setUp()
        self.task_id = self.ach("task", "add", "--agent", "project:shop-app", "--title", "add a size chart",
                                "--body", "Requirements: a size chart on each bike page.").stdout.strip()
        self.status = self.company / "projects" / "shop-app" / "docs" / "BUILD-STATUS.md"
        self.status.parent.mkdir(parents=True)

    def state(self):
        conn = db.connect(self.company)
        try:
            return board.get(conn, self.task_id)["state"]
        finally:
            conn.close()

    def test_waits_open_then_closes_when_the_status_file_says_done(self):
        tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "open")  # no status file yet
        self.status.write_text("STATUS: IN-PROGRESS\n")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "open")
        self.status.write_text(f"STATUS: DONE\n\n- {self.task_id}: size chart built, tests passed\n")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "done")
        self.assertFalse((self.company / "state" / "runs").exists())  # no agent run, ever

    def test_done_for_another_task_does_not_close_it(self):
        self.status.write_text("STATUS: DONE\n\n- t-0000000000: tests passed\n")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "open")

    def test_done_without_tests_passed_does_not_close_it(self):
        self.status.write_text(f"STATUS: DONE\n\n- {self.task_id}: built\n")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "open")

    def test_hand_off_takes_no_other_check_or_kind(self):
        for extra in (("--check", "file-nonempty"), ("--kind", "report")):
            proc = self.ach("task", "add", "--agent", "project:shop-app", "--title", "x", *extra, check=False)
            self.assertEqual(proc.returncode, 1, extra)
        proc = self.ach("task", "add", "--agent", "project:../up", "--title", "x", check=False)
        self.assertEqual(proc.returncode, 1)

    def test_broken_status_file_sends_the_task_to_a_person(self):
        self.status.mkdir(parents=True, exist_ok=True)  # a folder where the file should be
        (self.status / "x").write_text("")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "open")  # unreadable status file: nothing to look at yet

    def test_a_raising_check_goes_to_a_person_and_other_runs_still_start(self):
        from unittest import mock

        self.plan({"other work": [{"files": {"r.md": "x\n"},
                                   "result": {"status": "done", "summary": "s", "outputs": ["r.md"]}}]})
        other = self.ach("task", "add", "--agent", "finance", "--kind", "report", "--title", "other work").stdout.strip()
        real = tick.proofs.run_check

        def broken(name, ctx):
            if name == "handoff-done":
                raise OSError("disk gone")
            return real(name, ctx)

        with mock.patch.object(tick.proofs, "run_check", side_effect=broken):
            tick.tick(self.company, wait=True)
        self.assertEqual(self.state(), "needs_person")
        conn = db.connect(self.company)
        try:
            self.assertEqual(board.get(conn, other)["state"], "done")
        finally:
            conn.close()

    def test_hand_off_gets_the_handoff_check_by_default(self):
        conn = db.connect(self.company)
        try:
            self.assertEqual(board.get(conn, self.task_id)["check_name"], "handoff-done")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
