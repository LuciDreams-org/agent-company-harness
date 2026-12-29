"""Behaviour 17 (wave 5 part): the same-night check stores a pass or fail for each update; an update with no
verdict, one that does not fix its mistake, or one that contradicts the skill fails. The daily report reads
the stored result in wave 6."""

from datetime import UTC, datetime

from harness import records
from harness.company.table import load
from harness.memory import corrections
from harness.skills import nightly, verify
from tests.support import CompanyTest
from tests.test_memory import prompts, queue

TODAY = datetime.now(UTC).strftime("%Y-%m-%d")


class TestSameNightCheck(CompanyTest):
    def setUp(self):
        super().setUp()
        self.co = load(self.company)
        for skill in ("weekly-newsletter", "product-guide", "post-writer"):
            corrections.add(self.co, f"Lesson for {skill}.", who="owner:maya", skill=skill)
        nightly.run(self.co)
        self.updates = {u["skill"]: u["id"] for u in nightly.load_day(self.co, TODAY)}

    def test_each_update_gets_a_stored_result(self):
        queue(self.company, {"verdicts": [
            {"update": self.updates["weekly-newsletter"], "fixes": True, "contradicts": False, "why": "fits"},
            {"update": self.updates["product-guide"], "fixes": True, "contradicts": True, "why": "clashes"},
        ]})
        verify.run(self.co)
        stored = {u["skill"]: (u["check"], u["why"]) for u in nightly.load_day(self.co, TODAY)}
        self.assertEqual(stored["weekly-newsletter"], ("pass", "fits"))
        self.assertEqual(stored["product-guide"], ("fail", "clashes"))
        self.assertEqual(stored["post-writer"], ("fail", "the check gave no verdict for this update"))
        checks = [r["detail"]["check"] for r in records.read(self.company, kind="skill_update")
                  if r["who"] == "skill-check"]
        self.assertEqual(sorted(checks), ["fail", "fail", "pass"])

    def test_the_check_sees_the_skill_before_and_the_added_line(self):
        verify.run(self.co)
        prompt = prompts(self.company)[-1]
        self.assertIn("You have no tools", prompt)
        self.assertIn("# Weekly newsletter", prompt)  # the skill text before the edit, from the backup
        self.assertIn("Lesson for weekly-newsletter. (source: owner correction", prompt)

    def test_checked_updates_are_not_checked_again(self):
        verify.run(self.co)
        self.assertEqual(verify.run(self.co), ["no updates to check"])

    def test_nightly_command_adds_then_checks(self):
        corrections.add(self.co, "One more lesson.", who="owner:maya", skill="weekly-newsletter")
        out = self.ach("skills", "nightly").stdout
        self.assertIn("added to weekly-newsletter", out)
        self.assertEqual({u["check"] for u in nightly.load_day(self.co, TODAY)}, {"fail"})  # the fake gave no verdicts
