"""Behaviours 5 and 22: a lead directs only its own agents, an owner any; only an owner confirms done; a
question goes to needs_person and a lead or owner message reopens it."""

import json
import os
import time
import unittest

from harness import records
from harness.board import db, running
from harness.board import tasks as board
from harness.runner import tick
from tests.support import CompanyTest, done_step


class LeadsTest(CompanyTest):
    def add(self, agent="finance", kind="report", who="owner:maya", title="monthly numbers"):
        return self.ach("task", "add", "--agent", agent, "--title", title, "--kind", kind,
                        "--as", who).stdout.strip()

    def task(self, task_id):
        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()

    def set_state(self, task_id, state):
        conn = db.connect(self.company)
        try:
            conn.execute("UPDATE tasks SET state = ?, fail_count = 1, same_output_count = 1 WHERE id = ?",
                         (state, task_id))
        finally:
            conn.close()


class TestReach(LeadsTest):
    def test_lead_may_add_work_for_any_agent(self):
        task_id = self.add(agent="social", kind="post", who="lead:finance", title="share the month")
        self.assertEqual(self.task(task_id)["created_by"], "lead:finance")

    def test_lead_cannot_message_another_departments_task(self):
        task_id = self.add()
        proc = self.ach("task", "message", task_id, "--text", "drop the margins part", "--as", "lead:marketing",
                        check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("may not message", proc.stderr)
        self.assertNotIn("drop the margins part", self.ach("task", "show", task_id).stdout)
        self.ach("task", "message", task_id, "--text", "add the margins part", "--as", "lead:finance")
        self.ach("task", "message", task_id, "--text", "and the stock part", "--as", "owner:maya")
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn("add the margins part", shown)
        self.assertIn("and the stock part", shown)

    def test_lead_cannot_move_stop_or_run_another_departments_task(self):
        task_id = self.add()
        for args in (("move", task_id, "--priority", "1"), ("stop", task_id), ("run-now", "--task", task_id)):
            proc = self.ach("task", *args, "--as", "lead:marketing", check=False)
            self.assertEqual(proc.returncode, 1, args)
            self.assertIn("may not", proc.stderr, args)
        self.assertEqual(self.task(task_id)["state"], "open")
        self.assertEqual(self.task(task_id)["priority"], 2)

    def test_lead_cannot_start_run_now_for_another_department(self):
        proc = self.ach("task", "run-now", "--agent", "finance", "--kind", "report", "--title", "numbers now",
                        "--as", "lead:marketing", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.ach("task", "list").stdout, "")  # refused before the task was made

    def test_lead_directs_its_own_agents(self):
        task_id = self.add()
        self.ach("task", "move", task_id, "--priority", "1", "--as", "lead:finance")
        self.assertEqual(self.task(task_id)["priority"], 1)
        self.ach("task", "stop", task_id, "--as", "lead:finance")
        self.assertEqual(self.task(task_id)["state"], "stopped")

    def test_lead_cannot_hand_work_to_another_department(self):
        task_id = self.add(agent="content-writer", kind="research", who="lead:marketing", title="look into it")
        proc = self.ach("task", "move", task_id, "--agent", "finance", "--kind", "report", "--as", "lead:marketing",
                        check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.task(task_id)["agent"], "content-writer")

    def test_owner_may_do_all_on_any_task(self):
        task_id = self.add()
        self.ach("task", "move", task_id, "--agent", "ops", "--kind", "job-failure", "--as", "owner:tom")
        self.assertEqual(self.task(task_id)["agent"], "ops")
        self.ach("task", "stop", task_id, "--as", "owner:tom")
        self.assertEqual(self.task(task_id)["state"], "stopped")
        self.ach("task", "move", task_id, "--reopen", "--as", "owner:tom")
        self.assertEqual(self.task(task_id)["state"], "open")

    def test_unknown_identity_is_refused(self):
        for who in ("owner:nobody", "lead:sales", "someone"):
            proc = self.ach("task", "add", "--agent", "finance", "--kind", "report", "--title", "x", "--as", who,
                            check=False)
            self.assertEqual(proc.returncode, 1, who)
            self.assertIn("unknown identity", proc.stderr, who)

    def test_running_task_cannot_be_moved_and_only_an_owner_stops_it(self):
        task_id = self.add()
        self.set_state(task_id, "taken")
        self.assertEqual(self.ach("task", "move", task_id, "--priority", "1", "--as", "owner:tom",
                                  check=False).returncode, 1)
        for who in ("lead:finance", "agent:finance"):
            self.assertEqual(self.ach("task", "stop", task_id, "--as", who, check=False).returncode, 1, who)
        self.assertEqual(self.task(task_id)["state"], "taken")
        self.ach("task", "stop", task_id, "--as", "owner:tom")  # no process left: the task is still set aside
        self.assertEqual(self.task(task_id)["state"], "set_aside")


class TestOwnerStop(LeadsTest):
    """Decision 11: an owner stops a task a run holds; the run's processes end; a person decides next."""

    def wait_for(self, check, seconds=15.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if check():
                return True
            time.sleep(0.1)
        return False

    def test_owner_stops_a_sleeping_run(self):
        self.plan({"monthly numbers": [{**done_step(), "sleep": 60}]})
        task_id = self.add()
        tick.tick(self.company)  # starts the run as its own process and returns
        mark = running.path(self.company, task_id)
        self.assertTrue(self.wait_for(mark.is_file), "the run never marked its process")
        pid = running.read(self.company, task_id)["pid"]
        refused = self.ach("task", "stop", task_id, "--as", "lead:finance", check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("only an owner", refused.stderr)
        started = time.monotonic()
        self.ach("task", "stop", task_id, "--as", "owner:tom", "--reason", "wrong month")
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(self.wait_for(lambda: not _alive(pid)), "the agent process is still running")
        self.assertTrue(self.wait_for(lambda: not mark.exists()), "the runner never finished")
        task = self.task(task_id)
        self.assertEqual((task["state"], task["state_reason"]), ("set_aside", "wrong month"))
        ends = [r for r in records.read(self.company, task_id=task_id, kind="run_end")
                if r["ended"] == "stopped by owner"]
        self.assertEqual(len(ends), 1)
        self.assertEqual(ends[0]["detail"]["stopped_by"], "owner:tom")
        self.assertFalse((self.company / "out.md").exists())

    def test_stop_is_refused_inside_an_agent_run(self):
        task_id = self.add()
        self.set_state(task_id, "taken")
        os.environ["ACH_RUN_ID"] = "r-inside"
        try:
            self.assertEqual(self.ach("task", "stop", task_id, "--as", "owner:tom", check=False).returncode, 1)
        finally:
            del os.environ["ACH_RUN_ID"]
        self.assertEqual(self.task(task_id)["state"], "taken")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a finished child of a dead parent may linger as a zombie until it is reaped
        with open(f"/proc/{pid}/stat", encoding="utf-8") as stat:
            return stat.read().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


class TestDone(LeadsTest):
    def test_only_an_owner_confirms_done_and_only_on_needs_person(self):
        task_id = self.add()
        proc = self.ach("task", "move", task_id, "--done", "--as", "owner:tom", check=False)
        self.assertEqual(proc.returncode, 1)  # open, not needs_person
        self.set_state(task_id, "needs_person")
        proc = self.ach("task", "move", task_id, "--done", "--as", "lead:finance", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.task(task_id)["state"], "needs_person")
        self.ach("task", "move", task_id, "--done", "--as", "owner:tom")
        self.assertEqual(self.task(task_id)["state"], "done")


class TestQuestionAndMessages(LeadsTest):
    def test_question_goes_to_a_person_and_a_lead_message_reopens_it(self):
        self.plan({"monthly numbers": [{"result": {"status": "question", "summary": "?",
                                                    "message": "Which month?"}}]})
        task_id = self.add()
        self.ach("runner", "tick", "--wait")
        task = self.task(task_id)
        self.assertEqual(task["state"], "needs_person")
        self.assertEqual(task["fail_count"], 0)  # a question is not a failure
        self.assertIn("Which month?", task["state_reason"])

        proc = self.ach("task", "message", task_id, "--text", "Use November.", "--as", "lead:marketing", check=False)
        self.assertEqual(proc.returncode, 1)  # another department's lead
        self.assertEqual(self.task(task_id)["state"], "needs_person")
        self.ach("task", "message", task_id, "--text", "I think so", "--as", "finance")
        self.assertEqual(self.task(task_id)["state"], "needs_person")  # the agent itself

        self.ach("task", "message", task_id, "--text", "Use November.", "--as", "lead:finance")
        task = self.task(task_id)
        self.assertEqual(task["state"], "open")
        self.assertIn("Use November.", self.ach("task", "show", task_id).stdout)

    def test_owner_message_reopens_a_set_aside_task_with_fresh_counters(self):
        task_id = self.add()
        self.set_state(task_id, "set_aside")
        self.ach("task", "message", task_id, "--text", "Try again with the new export.", "--as", "owner:maya")
        task = self.task(task_id)
        self.assertEqual((task["state"], task["fail_count"], task["same_output_count"]), ("open", 0, 0))

    def test_message_reaches_the_next_prompt(self):
        task_id = self.add()
        self.ach("task", "message", task_id, "--text", "MESSAGE-MARKER: use the November export.")
        self.plan({"monthly numbers": [{"files": {"report.md": "x\n"},
                                        "result": {"status": "done", "summary": "s", "outputs": ["report.md"]}}]})
        self.ach("runner", "tick", "--wait")
        seen = next((self.company / "runs").glob("*/prompt-seen.md")).read_text()
        self.assertIn("MESSAGE-MARKER", seen)


class TestNewTasksFromResults(LeadsTest):
    def test_tasks_filed_by_runs_stop_three_deep(self):
        from harness.board import actions
        from harness.company.table import load

        company = load(self.company)
        conn = db.connect(self.company)
        try:
            parent = board.get(conn, self.add())
            for depth in range(1, 5):
                lines = actions.file_new_tasks(conn, company, parent, "finance",
                                               [{"agent": "ops", "title": f"level {depth}", "kind": "job-fix"}])
                if depth <= 3:
                    self.assertIn("new task t-", lines[0], depth)
                    parent = next(t for t in board.list_tasks(conn, agent="ops") if t["title"] == f"level {depth}")
                else:
                    self.assertIn("only 3 deep", lines[0])
        finally:
            conn.close()

    def test_more_than_five_new_tasks_are_cut_with_a_message(self):
        new = [{"agent": "ops", "title": f"job {n}", "kind": "job-fix"} for n in range(7)]
        self.plan({"monthly numbers": [{"files": {"report.md": "x\n"},
                                        "result": {"status": "done", "summary": "s", "outputs": ["report.md"],
                                                   "new_tasks": new}}]})
        task_id = self.add()
        self.ach("runner", "tick", "--wait")
        conn = db.connect(self.company)
        try:
            self.assertEqual(len(board.list_tasks(conn, agent="ops")), 5)
        finally:
            conn.close()
        self.assertIn("2 more new tasks refused", self.ach("task", "show", task_id).stdout)

    def test_run_now_interrupted_never_leaves_the_task_taken(self):
        from unittest import mock

        from harness.runner import run, run_now

        task_id = self.add()
        with mock.patch.object(run, "run_task", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                run_now.run_now(self.company, task_id, who="owner:tom")
        self.assertEqual(self.task(task_id)["state"], "needs_person")

    def test_valid_new_task_filed_bad_one_refused_with_a_message(self):
        new = [{"agent": "ops", "title": "fix the export", "kind": "job-fix"},
               {"agent": "nobody", "title": "x"}]
        self.plan({"monthly numbers": [{"files": {"report.md": "x\n"},
                                        "result": {"status": "done", "summary": "s", "outputs": ["report.md"],
                                                   "new_tasks": new}}]})
        task_id = self.add()
        self.ach("runner", "tick", "--wait")
        conn = db.connect(self.company)
        try:
            filed = board.list_tasks(conn, agent="ops")
        finally:
            conn.close()
        self.assertEqual(len(filed), 1)
        self.assertEqual((filed[0]["parent_id"], filed[0]["source"], filed[0]["created_by"]),
                         (task_id, "agent", "finance"))
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn("new task refused: a run may file tasks only for roster agents", shown)
        self.assertNotIn("nobody", json.dumps(filed))

    def test_failed_runs_file_nothing_and_project_checker_and_twin_tasks_are_refused(self):
        new = [{"agent": "ops", "title": "fix the export", "kind": "job-fix"},
               {"agent": "ops", "title": "fix the export", "kind": "job-fix"},
               {"agent": "project:shop-app", "title": "x"},
               {"agent": "checker", "title": "x", "kind": "review"},
               {"agent": "ops", "title": "y", "kind": "job-failure"}]
        bad = {"files": {"report.md": ""}, "result": {"status": "done", "summary": "s", "outputs": ["report.md"],
                                                       "new_tasks": new}}
        good = {"files": {"report.md": "x\n"}, "result": {**bad["result"]}}
        self.plan({"monthly numbers": [bad, good]})
        task_id = self.add()
        self.ach("runner", "tick", "--wait")  # empty file: check fails, back to open
        conn = db.connect(self.company)
        try:
            self.assertEqual(board.list_tasks(conn, agent="ops"), [])
        finally:
            conn.close()
        self.ach("runner", "tick", "--wait")
        conn = db.connect(self.company)
        try:
            everything = board.list_tasks(conn)
        finally:
            conn.close()
        self.assertEqual(sorted(t["agent"] for t in everything), ["finance", "ops"])
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn("already filed as", shown)
        self.assertIn("made only by the failed-jobs script", shown)


if __name__ == "__main__":
    unittest.main()
