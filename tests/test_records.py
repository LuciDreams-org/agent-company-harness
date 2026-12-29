"""Design check 8: every run leaves an end record with exit code and duration."""

import tempfile
import unittest
from pathlib import Path

from harness import records
from tests.support import CompanyTest, done_step


class TestEndRecords(CompanyTest):
    def test_success_and_failure_both_leave_end_records(self):
        self.plan({"good": [done_step()], "bad": [{"exit": 7}]})
        good = self.ach("task", "add", "--agent", "content-writer", "--title", "good", "--kind", "research").stdout.strip()
        bad = self.ach("task", "add", "--agent", "content-writer", "--title", "bad", "--kind", "research").stdout.strip()
        self.ach("runner", "tick", "--wait")
        ends = {r["task_id"]: r for r in records.read(self.company, kind="run_end")}
        self.assertEqual(ends[good]["ended"], 0)
        self.assertEqual(ends[bad]["ended"], 7)
        for record in ends.values():
            self.assertIsInstance(record["duration_s"], float)
            self.assertTrue(record["run_id"].startswith("r-"))
            self.assertTrue(record["input_ref"].endswith("prompt.md"))

    def test_tools_used_and_failed_calls_come_from_the_transcript(self):
        step = done_step()
        step["tools"] = ["Read", "Write"]
        step["fail_tool"] = "Bash"
        self.plan({"tooly": [step]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "tooly", "--kind", "research").stdout.strip()
        self.ach("runner", "tick", "--wait")
        end = next(records.read(self.company, task_id=task_id, kind="run_end"))
        self.assertEqual(end["tools_used"], ["Read", "Write", "Bash"])
        failures = list(records.read(self.company, task_id=task_id, kind="tool_failure"))
        self.assertEqual(len(failures), 1)


class TestRecordFormat(unittest.TestCase):
    def test_unknown_kind_is_refused(self):
        with self.assertRaises(records.RecordError):
            records.write(Path(tempfile.mkdtemp()), "gossip", who="x", what="y")

    def test_every_record_has_every_field(self):
        company = Path(tempfile.mkdtemp())
        records.write(company, "note", who="ops", what="a note")
        record = next(records.read(company))
        self.assertEqual(set(record), set(records.FIELDS))


if __name__ == "__main__":
    unittest.main()
