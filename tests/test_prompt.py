"""Design check 15: the run's prompt holds the rules first and the notes after them."""

import json
import unittest

from harness.runner import prompt
from tests.support import CompanyTest, done_step


class TestPromptOrder(CompanyTest):
    def setUp(self):
        super().setUp()
        rules = self.company / "homes" / "rules.json"
        entries = json.loads(rules.read_text())
        entries.append({"id": "rule-marker", "home": "content-writer", "kind": "rule", "hard": True,
                        "one_line": "RULE-MARKER: never promise delivery dates.", "confidence": 1.0})
        rules.write_text(json.dumps(entries))
        self.ach("gen")  # generated files must match the table, or no run starts
        short, shared = prompt.notes_paths(self.company, "content-writer")
        short.parent.mkdir(parents=True, exist_ok=True)
        short.write_text("NOTE-MARKER: readers like short intros.\n")
        shared.write_text("SHARED-MARKER: write in plain words.\n")

    def test_rules_before_notes_in_the_real_run(self):
        self.plan({"order test": [done_step()]})
        self.ach("task", "add", "--agent", "content-writer", "--title", "order test", "--kind", "research")
        self.ach("runner", "tick", "--wait")
        seen = next((self.company / "state" / "runs").glob("*/prompt-seen.md")).read_text()
        positions = [seen.index(m) for m in ("RULE-MARKER", prompt.RULES_WIN, "NOTE-MARKER", "SHARED-MARKER",
                                             "Task t-")]
        self.assertEqual(positions, sorted(positions))

    def test_checker_prompt_has_goal_and_work_not_maker_summary(self):
        task = {"id": "t-0000000001", "title": "guide", "body": "write the guide", "state_reason": "",
                "agent": "content-writer", "kind": "product-guide"}
        text = prompt.build(self.company, task, "checker", closed=[], checker=True, outputs=["/x/out.md"])
        self.assertIn("write the guide", text)
        self.assertIn("/x/out.md", text)
        self.assertIn("Made by: content-writer, kind: product-guide", text)
        self.assertIn("RULE-MARKER", text.split("Rules the maker had to follow:")[1])  # the maker's rules
        self.assertNotIn("Messages on this task", text)


if __name__ == "__main__":
    unittest.main()
