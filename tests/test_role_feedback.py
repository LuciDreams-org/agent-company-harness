"""Design section 4, feedback after go-live: the weekly count, one diagnosis call with no tools for the agents
with the most problems, checked line changes, and an owner who accepts (new version and date) or drops."""

import os
import re

from harness import records
from harness.company.table import load
from harness.roles import feedback
from tests.support import CompanyTest
from tests.test_memory import prompts, queue

OLD = "3. You never change data in any system."
NEW = "3. You never change data in any system, and you never move money."


class FeedbackTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.co = load(self.company)
        self.role = self.company / "roles" / "finance.md"

    def reject(self, agent, reason, task="t-1", run="r-1"):
        records.write(self.company, "note", who="checker", what=reason, task_id=task, run_id=run,
                      detail={"agent": agent, "layer": "rejection"})

    def fail(self, agent, code=1, task="t-9"):
        records.write(self.company, "run_end", who=agent, what="run", task_id=task, ended=code, duration_s=1.0)

    def problems(self):
        self.reject("finance", "no source for the margin number", "t-1", "r-1")
        self.reject("finance", "no source for the stock number", "t-1", "r-1")  # same review: counts once
        self.reject("finance", "numbers differ from last month's file", "t-2", "r-2")
        self.fail("finance", 3)
        self.reject("social", "post has no shop name", "t-3", "r-3")


class TestCount(FeedbackTest):
    def test_counts_rejected_reviews_and_failed_runs_per_agent(self):
        self.problems()
        self.fail("ops", 0)  # a clean run is not a failure
        tallies = feedback.count(self.co, 7)
        self.assertEqual((tallies["finance"].rejects, tallies["finance"].fails), (2, 1))
        self.assertEqual((tallies["social"].rejects, tallies["social"].fails), (1, 0))
        self.assertNotIn("ops", tallies)

    def test_a_run_an_owner_stopped_is_not_the_agents_failure(self):
        records.write(self.company, "run_end", who="owner:maya", what="run stopped by owner:maya", task_id="t-5",
                      run_id="r-5", ended="stopped by owner")
        records.write(self.company, "run_end", who="finance", what="run", task_id="t-5", run_id="r-5", ended=-15)
        self.assertNotIn("finance", feedback.count(self.co, 7))


class TestPropose(FeedbackTest):
    def test_only_agents_with_enough_problems_are_diagnosed_and_changes_are_checked(self):
        self.problems()
        queue(self.company, {"changes": [
            {"old": OLD, "new": NEW, "why": "sources missing twice"},
            {"old": "# finance", "new": "# money", "why": "x"},
            {"old": "not a line of the file", "new": "x", "why": "x"},
            {"old": "## Constraints", "new": "## Rules", "why": "x"},
            {"old": "Monthly report:", "new": "line one\nline two", "why": "x"},
            {"old": "Monthly report:", "new": "Version 9, 2030-01-01", "why": "x"},
        ]})
        out = self.ach("roles", "proposals", "--days", "7").stdout
        self.assertIn("counts saved: state/reports/rejects-", out)
        self.assertEqual(out.count("finance: refused a change"), 5)
        self.assertEqual(len(prompts(self.company)), 1)  # social has 1 problem: not diagnosed
        prompt = prompts(self.company)[0]
        self.assertIn("You have no tools", prompt)
        self.assertIn("no source for the margin number", prompt)
        self.assertIn(OLD, prompt)
        waiting = feedback.proposals(self.co)
        self.assertEqual([(p["agent"], p["old"], p["new"]) for p in waiting], [("finance", OLD, NEW)])
        self.assertIn(OLD, self.role.read_text())  # nothing applied automatically
        listed = self.ach("roles", "proposals", "--list").stdout
        self.assertIn(waiting[0]["id"], listed)

    def test_nothing_to_diagnose_calls_no_model(self):
        self.reject("social", "post has no shop name")
        out = self.ach("roles", "proposals").stdout
        self.assertIn("nothing to diagnose", out)
        self.assertEqual(prompts(self.company), [])


class TestDecide(FeedbackTest):
    def proposed(self):
        self.problems()
        queue(self.company, {"changes": [{"old": OLD, "new": NEW, "why": "sources"}]})
        feedback.propose(self.co)
        return feedback.proposals(self.co)[0]["id"]

    def test_owner_accepts_with_next_version_and_date_and_files_are_generated_again(self):
        pid = self.proposed()
        for who in ("lead:finance", "finance"):
            self.assertEqual(self.ach("roles", "accept", pid, "--as", who, check=False).returncode, 1, who)
        before = int(re.search(r"\nVersion (\d+), ", self.role.read_text()).group(1))
        out = self.ach("roles", "accept", pid, "--as", "owner:maya").stdout
        self.assertIn(f"Version {before + 1}, ", out)
        text = self.role.read_text()
        self.assertIn(NEW, text)
        self.assertNotIn(OLD + "\n", text)
        self.assertRegex(text, rf"\nVersion {before + 1}, \d{{4}}-\d{{2}}-\d{{2}}\n")
        self.ach("gen", "--check")
        self.assertIn(NEW, (self.company / "generated" / "agents" / "finance.md").read_text())
        self.ach("roles", "check")
        again = self.ach("roles", "accept", pid, "--as", "owner:maya", check=False)
        self.assertEqual(again.returncode, 1)
        ends = [r["ended"] for r in records.read(self.company, kind="role_change")]
        self.assertEqual(ends, ["proposed", "accepted"])

    def test_a_role_file_changed_since_the_proposal_is_refused(self):
        pid = self.proposed()
        self.role.write_text(self.role.read_text().replace(OLD, "1. Something else."))
        proc = self.ach("roles", "accept", pid, "--as", "owner:maya", check=False)
        self.assertIn("changed since the proposal", proc.stderr)
        self.assertNotIn(NEW, self.role.read_text())

    def test_a_second_run_never_proposes_the_same_line_twice(self):
        self.proposed()
        queue(self.company, {"changes": [{"old": OLD, "new": NEW + " Again.", "why": "sources"}]})
        out = feedback.propose(self.co)
        self.assertTrue(any("already waiting" in line for line in out))
        self.assertEqual(len(feedback.proposals(self.co)), 1)

    def test_accept_is_all_or_nothing(self):
        pid = self.proposed()
        before = self.role.read_text()
        original = feedback.build.write
        calls = []

        def broken(company):
            calls.append(1)
            if len(calls) == 1:
                raise OSError("disk full")
            return original(company)

        feedback.build.write = broken
        try:
            with self.assertRaises(feedback.RoleChangeError):
                feedback.accept(self.co, pid, who="owner:maya")
        finally:
            feedback.build.write = original
        self.assertEqual(self.role.read_text(), before)
        self.assertEqual([p["id"] for p in feedback.proposals(self.co)], [pid])
        self.ach("gen", "--check")
        feedback.accept(self.co, pid, who="owner:maya")  # still open: it can be accepted later

    def test_a_proposals_file_that_is_not_a_list_is_never_wiped(self):
        store = self.company / "state" / "roles" / "proposals.json"
        store.parent.mkdir(parents=True)
        store.write_text('{"not": "a list"}')
        with self.assertRaises(feedback.RoleChangeError):
            feedback.proposals(self.co)
        self.assertEqual(store.read_text(), '{"not": "a list"}')
        store.write_text("[]")
        self.assertEqual(feedback.proposals(self.co), [])  # the lock was let go

    def test_accept_leaves_every_other_line_byte_for_byte(self):
        odd = "Give the owners numbers they can trust and act on, each with its source."
        self.role.write_text(self.role.read_text().replace(odd, odd + chr(0x2028) + " still one line\r"))
        before = self.role.read_text().split("\n")
        pid = self.proposed()
        feedback.accept(self.co, pid, who="owner:maya")
        after = self.role.read_text().split("\n")
        self.assertEqual(len(after), len(before))
        changed = [i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]
        self.assertEqual([before[i] for i in changed][1:], [OLD])  # the version line and the one line

    def test_a_dropped_change_is_not_proposed_again(self):
        pid = self.proposed()
        feedback.drop(self.co, pid, who="owner:maya")
        queue(self.company, {"changes": [{"old": OLD, "new": NEW, "why": "sources"}]})
        out = feedback.propose(self.co)
        self.assertTrue(any("dropped this same change" in line for line in out))
        self.assertEqual(feedback.proposals(self.co), [])

    def test_bad_files_give_a_plain_refusal(self):
        pid = self.proposed()
        self.role.unlink()
        proc = self.ach("roles", "accept", pid, "--as", "owner:maya", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no role file", proc.stderr)
        store = self.company / "state" / "roles" / "proposals.json"
        store.write_text('[{"id": "p-1", "old": "a", "new": "b", "status": "proposed"}]')
        for args in (("accept", "p-1", "--as", "owner:maya"), ("proposals", "--list")):
            proc = self.ach("roles", *args, check=False)
            self.assertEqual(proc.returncode, 1, args)
            self.assertNotIn("Traceback", proc.stderr)

    def test_drop_and_the_run_marker(self):
        pid = self.proposed()
        os.environ["ACH_RUN_ID"] = "r-inside"
        try:
            self.assertEqual(self.ach("roles", "drop", pid, "--as", "owner:maya", check=False).returncode, 1)
        finally:
            del os.environ["ACH_RUN_ID"]
        self.ach("roles", "drop", pid, "--as", "owner:tom")
        self.assertEqual(feedback.proposals(self.co), [])
        self.assertEqual(self.ach("roles", "accept", pid, "--as", "owner:tom", check=False).returncode, 1)
        self.assertIn(OLD, self.role.read_text())
