"""Design check 2 (wave 1 part): the checker loop, pass, reject rounds, and checker failures."""

import unittest

from harness import records
from harness.board import db
from harness.board import tasks as board
from harness.runner import tick
from tests.support import CompanyTest, done_step

PASS = {"result": {"status": "done", "verdict": "pass"}}


def reject(reason="guide.md line 1 has a phone number"):
    return {"result": {"status": "done", "verdict": "reject", "reasons": [reason]}}


class TestCheckerLoop(CompanyTest):
    def add(self, title):
        return self.ach("task", "add", "--agent", "content-writer", "--title", title,
                        "--kind", "newsletter").stdout.strip()

    def task(self, task_id):
        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()

    def until_settled(self, task_id, ticks=10):
        for _ in range(ticks):
            tick.tick(self.company, wait=True)
            if self.task(task_id)["state"] not in ("open", "review"):
                break
        return self.task(task_id)

    def test_pass_closes_the_task_with_a_verdict_record(self):
        self.plan({"news": [done_step()], "checker:news": [PASS]})
        task_id = self.add("news")
        self.assertEqual(self.until_settled(task_id)["state"], "done")
        verdicts = list(records.read(self.company, task_id=task_id, kind="verdict"))
        self.assertEqual([v["ended"] for v in verdicts], ["pass"])

    def test_auto_publish_kind_skips_review_for_that_kind_only(self):
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('auto_publish_kind = ""', 'auto_publish_kind = "newsletter"'))
        self.plan({"news3": [done_step()], "guide3": [done_step()]})
        news = self.add("news3")
        guide = self.ach("task", "add", "--agent", "content-writer", "--title", "guide3",
                         "--kind", "product-guide").stdout.strip()
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(news)["state"], "done")
        self.assertEqual(self.task(guide)["state"], "review")

    def test_publishing_task_never_closes_without_a_verdict(self):
        self.plan({"news2": [done_step()]})
        task_id = self.add("news2")
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "review")
        self.assertEqual(list(records.read(self.company, task_id=task_id, kind="verdict")), [])

    def test_reject_goes_back_with_reasons_and_counters_reset(self):
        steps = [done_step(files={"out.md": f"draft {n}\n"}) for n in range(3)]
        self.plan({"news3": steps, "checker:news3": [reject(), PASS]})
        task_id = self.add("news3")
        tick.tick(self.company, wait=True)  # maker
        tick.tick(self.company, wait=True)  # checker rejects
        task = self.task(task_id)
        self.assertEqual((task["state"], task["review_round"], task["same_output_count"], task["last_output_hash"]),
                         ("open", 1, 0, ""))
        seen_by_maker = self.ach("task", "show", task_id).stdout
        self.assertIn("rejected: guide.md line 1 has a phone number", seen_by_maker)
        self.assertEqual(self.until_settled(task_id)["state"], "done")

    def test_the_checker_sees_the_round_and_its_earlier_reasons(self):
        """Decision 27: round N of 3, and the reasons of the earlier rounds as quoted records, word for word."""
        conduct = self.company / "memory" / "conduct" / "content-writer.md"
        conduct.parent.mkdir(parents=True, exist_ok=True)
        conduct.write_text("CONDUCT-MARKER: skipped the checklist once.\n")
        steps = [done_step(files={"out.md": f"draft {n}\n"}) for n in range(3)]
        first, second = 'the intro says "free"; it is not', "line 4 still has a phone number"
        self.plan({"news7": steps, "checker:news7": [reject(first), reject(second), PASS]})
        task_id = self.add("news7")
        self.assertEqual(self.until_settled(task_id)["state"], "done")
        runs = self.company / "runs"
        seen = sorted((p.stat().st_mtime_ns, p.read_text()) for p in runs.glob("checker-*/prompt-seen.md"))
        prompts = [text for _, text in seen]
        self.assertEqual(len(prompts), 3)
        self.assertIn("This is review round 1 of 3.", prompts[0])
        self.assertIn("Earlier rounds of this task: (none)", prompts[0])
        self.assertIn("This is review round 2 of 3.", prompts[1])
        self.assertIn('- round 1: "the intro says \\"free\\"; it is not"', prompts[1])
        self.assertNotIn(second, prompts[1])
        self.assertIn("This is review round 3 of 3.", prompts[2])
        self.assertIn(f'- round 2: "{second}"', prompts[2])
        self.assertLess(prompts[2].index("round 1:"), prompts[2].index("round 2:"))
        self.assertIn("CONDUCT-MARKER", prompts[0])
        for path in runs.glob("*/prompt-seen.md"):  # conduct notes reach the checker only, as before
            if not path.parent.name.startswith("checker-"):
                self.assertNotIn("CONDUCT-MARKER", path.read_text())

    def test_the_checkers_summary_message_and_notes_are_kept_for_owners_only(self):
        """Decision 30: kept on the verdict record and shown with it; only the reasons go to the maker."""
        steps = [done_step(files={"out.md": f"draft {n}\n"}) for n in range(2)]
        said = {"summary": "SUMMARY-MARKER: two of three sections are fine", "message": "MESSAGE-MARKER for maya",
                "notes": ["NOTE-MARKER: the maker skipped the checklist", 7]}
        first = {"result": {**reject("line 4 has a phone number")["result"], **said}}
        self.plan({"news8": steps, "checker:news8": [first, {"result": {**PASS["result"], "summary": "all fixed"}}]})
        task_id = self.add("news8")
        self.assertEqual(self.until_settled(task_id)["state"], "done")
        verdicts = list(records.read(self.company, task_id=task_id, kind="verdict"))
        self.assertEqual(verdicts[0]["detail"]["summary"], said["summary"])
        self.assertEqual(verdicts[0]["detail"]["message"], said["message"])
        self.assertEqual(verdicts[0]["detail"]["notes"], [said["notes"][0]])
        self.assertIn("(summary: SUMMARY-MARKER", verdicts[0]["what"])
        self.assertEqual(verdicts[1]["what"], "pass: ok (summary: all fixed)")
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn("verdict reject: line 4 has a phone number (summary: SUMMARY-MARKER", shown)
        self.assertIn("verdict pass: ok (summary: all fixed)", shown)
        for path in (self.company / "runs").glob("r-*/prompt-seen.md"):  # the maker's runs
            text = path.read_text()
            for marker in ("SUMMARY-MARKER", "MESSAGE-MARKER", "NOTE-MARKER"):
                self.assertNotIn(marker, text)
        notes = list((self.company / "memory").rglob("*.md"))
        self.assertFalse(any("NOTE-MARKER" in p.read_text() for p in notes))
        import os
        import subprocess
        import sys

        from tests.support import ROOT

        in_run = subprocess.run([sys.executable, str(ROOT / "bin" / "run" / "ach"), "task", "show"],
                                capture_output=True, text=True, cwd=self.company,
                                env={**os.environ, "ACH_RUN_ID": "r-0123456789", "ACH_TASK_ID": task_id,
                                     "ACH_COMPANY_DIR": str(self.company)})
        self.assertIn("line 4 has a phone number", in_run.stdout)  # the reasons, as messages
        self.assertNotIn("SUMMARY-MARKER", in_run.stdout + in_run.stderr)

    def test_a_blocked_checker_keeps_its_words_off_the_task_reason(self):
        """Decision 30: the task's reason reaches the maker; the checker's words stay on its verdict."""
        self.plan({"news9": [done_step()], "checker:news9": [
            {"result": {"status": "blocked", "summary": "s", "message": "MESSAGE-MARKER \x1b[2J see conduct"}}]})
        task_id = self.add("news9")
        task = self.until_settled(task_id)
        self.assertEqual(task["state"], "needs_person")
        self.assertNotIn("MESSAGE-MARKER", task["state_reason"])
        [verdict] = list(records.read(self.company, task_id=task_id, kind="verdict"))
        self.assertEqual(verdict["ended"], "blocked")
        self.assertIn("MESSAGE-MARKER", verdict["detail"]["message"])
        self.assertNotIn("\x1b", verdict["detail"]["message"] + verdict["what"])  # printed to a terminal

    def test_third_reject_goes_to_a_person(self):
        steps = [done_step(files={"out.md": f"draft {n}\n"}) for n in range(4)]
        self.plan({"news4": steps, "checker:news4": [reject()]})
        task_id = self.add("news4")
        task = self.until_settled(task_id, ticks=12)
        self.assertEqual((task["state"], task["review_round"]), ("needs_person", 3))

    def test_checker_crash_goes_to_a_person(self):
        self.plan({"news5": [done_step()], "checker:news5": [{"exit": 7}]})
        task_id = self.add("news5")
        task = self.until_settled(task_id)
        self.assertEqual(task["state"], "needs_person")
        self.assertIn("checker run failed", task["state_reason"])

    def test_reject_without_reasons_goes_to_a_person(self):
        self.plan({"news6": [done_step()],
                   "checker:news6": [{"result": {"status": "done", "verdict": "reject", "reasons": [" "]}}]})
        task_id = self.add("news6")
        self.assertEqual(self.until_settled(task_id)["state"], "needs_person")

    def test_stop_during_the_checker_run_stands(self):
        self.plan({"news7": [done_step()], "checker:news7": [dict(PASS, board_state="stopped")]})
        task_id = self.add("news7")
        self.until_settled(task_id)
        self.assertEqual(self.task(task_id)["state"], "stopped")


class TestTickRelease(CompanyTest):
    def test_a_failing_start_sends_only_that_task_to_a_person(self):
        first = self.ach("task", "add", "--agent", "content-writer", "--title", "a", "--kind", "research").stdout.strip()
        second = self.ach("task", "add", "--agent", "content-writer", "--title", "b", "--kind", "research").stdout.strip()
        original = tick.run.run_task
        calls = []

        def broken_once(root, task_id, checker=False):
            calls.append(task_id)
            if len(calls) == 1:
                raise OSError("cannot start")
            return original(root, task_id, checker=checker)

        tick.run.run_task = broken_once
        try:
            tick.tick(self.company, wait=True)
        finally:
            tick.run.run_task = original
        conn = db.connect(self.company)
        try:
            states = {t: board.get(conn, t)["state"] for t in (first, second)}
        finally:
            conn.close()
        self.assertEqual(sorted(states.values()), ["done", "needs_person"])


if __name__ == "__main__":
    unittest.main()
