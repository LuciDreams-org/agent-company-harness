"""Design check 3: a task that fails twice, or runs twice with nothing new, is set aside."""

import unittest

from tests.support import CompanyTest, done_step


class TestStuck(CompanyTest):
    def add(self, title):
        return self.ach("task", "add", "--agent", "content-writer", "--title", title, "--kind", "research").stdout.strip()

    def state(self, task_id):
        shown = self.ach("task", "show", task_id).stdout
        return shown.split('"state": "')[1].split('"')[0]

    def test_fails_twice_is_set_aside(self):
        self.plan({"flaky": [{"exit": 1}]})
        task_id = self.add("flaky")
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "open")
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "set_aside")
        self.assertIn("failed 2 times", self.ach("task", "show", task_id).stdout)

    def test_broken_result_counts_as_a_failure(self):
        self.plan({"broken": [{"raw_result": "{not json"}, {"files": {}}]})
        task_id = self.add("broken")
        self.ach("runner", "tick", "--wait")
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "set_aside")

    def test_empty_output_fails_its_check_twice_and_is_set_aside(self):
        # The fail count sets it aside here. The same-output rule has its own tests in test_runner_guards.
        self.plan({"samey": [done_step(files={"out.md": ""})]})
        task_id = self.add("samey")
        self.ach("runner", "tick", "--wait")  # run 1: sets the hash, check fails (fail 1)
        self.assertEqual(self.state(task_id), "open")
        self.ach("runner", "tick", "--wait")  # run 2: nothing new (1), check fails (fail 2) -> set aside
        self.assertEqual(self.state(task_id), "set_aside")

    def test_second_repeat_of_the_same_output_sets_aside(self):
        # Rule 7 of the plan: the first run sets the hash; each later identical run counts 1; 2 sets aside.
        # Here the task already ran twice with the same output (hash set, count 1), e.g. reopened by a lead.
        from harness.board import db
        from harness.board import tasks as board
        from harness.runner.run import outputs_hash

        self.plan({"loop": [done_step(files={"out.md": "same text\n"})]})
        task_id = self.add("loop")
        probe = self.company.parent / "probe"
        probe.mkdir()
        (probe / "out.md").write_text("same text\n")
        conn = db.connect(self.company)
        try:
            board.update(conn, task_id, last_output_hash=outputs_hash(probe, ["out.md"]), same_output_count=1)
        finally:
            conn.close()
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "set_aside")
        self.assertIn("ran 2 times with nothing new", self.ach("task", "show", task_id).stdout)


if __name__ == "__main__":
    unittest.main()
