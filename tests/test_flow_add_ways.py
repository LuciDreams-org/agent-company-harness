"""Design check 1: a task added each way goes from open to done on script proof.

Wave 1 covers the command way. The chat way and the plan way are added with their parts.
"""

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
