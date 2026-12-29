"""Design check 1: a task added each way goes from open to done on script proof.

Wave 1 covers the command way, wave 3 the chat way, wave 6 the plan way.
"""

import json
import unittest

from harness import records
from tests.support import CompanyTest, done_step


class TestAddWays(CompanyTest):
    def test_command_way_to_done(self):
        self.plan({"write the spring guide": [done_step()]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "write the spring guide",
                           "--kind", "research", "--as", "owner:maya").stdout.strip()
        out = self.ach("runner", "tick", "--wait").stdout
        self.assertIn(f"{task_id}  done", out)
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn('"state": "done"', shown)
        self.assertIn("check file-nonempty passed", shown)
        checks = list(records.read(self.company, task_id=task_id, kind="check"))
        self.assertEqual([c["ended"] for c in checks], ["pass"])

    def test_plan_way_to_done(self):
        crash = self.company / "state" / "crash.jsonl"
        crash.parent.mkdir(parents=True, exist_ok=True)
        crash.write_text(json.dumps({"job": "margin-report", "ts": "2026-05-04T02:00:00Z", "exit": 1,
                                     "output": "margin file missing"}) + "\n")
        self.plan({"Job margin-report failed": [done_step()]})
        out = self.ach("plan", "daily").stdout
        task_id = out.split("task ")[1].split()[0]
        self.assertIn(f"{task_id}  done", self.ach("runner", "tick", "--wait").stdout)
        checks = list(records.read(self.company, task_id=task_id, kind="check"))
        self.assertEqual([c["ended"] for c in checks], ["pass"])

    def test_chat_way_to_done(self):
        self.plan({"Monthly numbers for November": [done_step()]})
        proc = self.ach("chat", "route", "--from", "tom", "--text",
                        "task for finance: Monthly numbers for November\nUse the store export.")
        self.assertIn("Added task", proc.stdout)
        task_id = proc.stdout.split()[2]
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn('"created_by": "owner:tom"', shown)
        self.assertIn('"kind": "report"', shown)  # not given: finance's only kind besides job-failure
        self.assertIn('"source": "chat"', shown)
        self.ach("runner", "tick", "--wait")
        self.assertIn('"state": "done"', self.ach("task", "show", task_id).stdout)
        routes = list(records.read(self.company, kind="chat_route"))
        self.assertEqual([(r["who"], r["ended"]) for r in routes], [("owner:tom", "task")])

    def test_chat_names_the_kind_and_maps_a_lead(self):
        proc = self.ach("chat", "route", "--from", "tom", "--text", "task for content-writer [research]: bike locks")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.ach("chat", "route", "--from", "tom", "--text", "task for content-writer: bike locks", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("needs --kind", proc.stdout)

    def test_chat_from_an_unknown_user_or_not_a_command_changes_nothing(self):
        proc = self.ach("chat", "route", "--from", "stranger", "--text", "task for finance: pay me", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not on this company's list", proc.stdout)
        proc = self.ach("chat", "route", "--from", "tom", "--text", "hello there", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("task for <agent>", proc.stdout)
        self.assertEqual(self.ach("task", "list").stdout, "")
        self.assertEqual([r["ended"] for r in records.read(self.company, kind="chat_route")], ["refused", "help"])

    def test_chat_with_no_goal_or_the_job_failure_kind_is_refused_with_a_record(self):
        for text in ("task for ops:   ", "task for ops:\n\n", "task for ops [job-failure]: fix it"):
            proc = self.ach("chat", "route", "--from", "tom", "--text", text, check=False)
            self.assertEqual(proc.returncode, 1, text)
            self.assertIn("Not added", proc.stdout, text)
        self.assertEqual(self.ach("task", "list").stdout, "")
        self.assertEqual([r["ended"] for r in records.read(self.company, kind="chat_route")], ["refused"] * 3)

    def test_run_now_goes_through_the_checker_to_done(self):
        self.plan({"Thursday newsletter": [done_step()],
                   "checker:Thursday newsletter": [{"result": {"status": "done", "verdict": "pass"}}]})
        out = self.ach("task", "run-now", "--agent", "content-writer", "--kind", "newsletter",
                       "--title", "Thursday newsletter").stdout
        self.assertIn('"state": "done"', out)
        self.assertIn('"source": "run-now"', out)

    def test_tick_without_wait_starts_detached_runs(self):
        self.plan({"background task": [done_step()]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "background task",
                           "--kind", "research").stdout.strip()
        out = self.ach("runner", "tick").stdout
        self.assertIn(f"{task_id}  started", out)
        import time

        for _ in range(100):
            if '"state": "done"' in self.ach("task", "show", task_id).stdout:
                break
            time.sleep(0.1)
        self.assertIn('"state": "done"', self.ach("task", "show", task_id).stdout)


if __name__ == "__main__":
    unittest.main()
