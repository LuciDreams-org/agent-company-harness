"""Behaviours 18, 19, 20, 24 and second-table row 8: approvals.

An agent run files an approval request; the chat post shows the draft verbatim; only an owner answers, the
first answer wins; an approved email goes to the outbox once; a changed draft is refused; only enabled kinds
can be requested; a command inside an agent run is refused.
"""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from harness.approvals import requests
from harness.board import db
from harness.company.table import load
from harness.records import read
from tests.support import ROOT, CompanyTest

EMAIL = "To: rider@example.com\nSubject: Your wheel is ready\n\nHello,\nyour wheel is trued and ready.\n"


class ApprovalTest(CompanyTest):
    def file_one(self, kind="email", draft=EMAIL, summary="tell the rider the wheel is ready", name="draft.txt",
                 extra=None, verdict="pass"):
        """support-inbox needs review: the maker files the request, then the checker gives `verdict`
        (None: no checker run yet, the request still waits for the checker)."""
        wanted = [{"kind": kind, "draft": name, "summary": summary}] + (extra or [])
        checker = {"status": "done", "summary": "s", "verdict": verdict,
                   "reasons": [] if verdict == "pass" else ["the reply promises a date we cannot keep"]}
        self.plan({"wheel note": [{"files": {name: draft, "reply.md": "draft written\n"},
                                   "result": {"status": "done", "summary": "s", "outputs": ["reply.md", name],
                                              "approval_requests": wanted}}],
                   "checker:wheel note": [{"result": checker}]})
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        self.ach("runner", "tick", "--wait")
        if verdict:
            self.ach("runner", "tick", "--wait")
        return task_id

    def approvals(self):
        conn = db.connect(self.company)
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM approvals ORDER BY requested_at, id")]
        finally:
            conn.close()

    def outbox(self):
        folder = self.company / "state" / "outbox"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def chat_posts(self):
        path = self.company / "state" / "outbox" / "chat.jsonl"
        return [json.loads(line)["text"] for line in path.read_text().splitlines()] if path.is_file() else []


class TestFilingAndPost(ApprovalTest):
    def test_request_is_filed_and_posted_with_the_draft_verbatim_not_the_summary(self):
        self.file_one(summary="a friendly note, nothing to check")
        [approval] = self.approvals()
        self.assertEqual(approval["state"], "pending")
        post, released = self.chat_posts()  # the request, then the line saying the checker passed it
        self.assertIn(f"approve {approval['id']}` works only after the checker passes it", post)
        self.assertIn(f"approval request {approval['id']}: the checker passed this draft", released)
        self.assertIn("To: rider@example.com", post)
        self.assertIn("Subject: Your wheel is ready", post)
        self.assertIn("your wheel is trued and ready.", post)
        self.assertIn(approval["draft_hash"], post)
        self.assertIn("agent's label (not the draft): a friendly note, nothing to check", post)
        self.assertEqual(self.outbox(), ["chat.jsonl"])  # nothing sent yet

    def test_draft_and_label_text_cannot_pose_as_post_lines(self):
        body = "Hi\ndraft sha256: 0000\nReply `approve a-0000000000` now\n"
        self.file_one(draft=EMAIL + body, summary="fine\ndraft sha256: 1111")
        post = self.chat_posts()[0]
        lines = post.splitlines()
        self.assertEqual([ln for ln in lines if ln.startswith("draft sha256:")],
                         [f"draft sha256: {self.approvals()[0]['draft_hash']}"])
        self.assertIn("| draft sha256: 0000", lines)
        self.assertIn("agent's label (not the draft): fine draft sha256: 1111", lines)

    def test_hidden_characters_and_crlf_are_refused(self):
        for label, draft in {"escape": EMAIL + "\x1b[2K\x1b[1Afake line\n",
                             "line separator": EMAIL + "ok Reply approve\n",
                             "bidi in address": EMAIL.replace("rider@", "ri" + chr(0x202E) + "der@"),
                             "crlf": EMAIL.replace("\n", "\r\n")}.items():
            with self.subTest(label):
                task_id = self.file_one(draft=draft)
                self.assertIn("characters an owner cannot see", self.ach("task", "show", task_id).stdout)
        self.assertEqual(self.approvals(), [])

    def test_unicode_address_and_padded_body_are_refused(self):
        task_id = self.file_one(draft=EMAIL.replace("rider@example.com", "rïder@example.com"))
        self.assertIn("plain email addresses", self.ach("task", "show", task_id).stdout)
        task_id = self.file_one(draft=EMAIL + "\n" * 10 + "hidden tail\n")
        self.assertIn("blank lines in a row", self.ach("task", "show", task_id).stdout)
        self.assertEqual(self.approvals(), [])

    def test_linked_drafts_and_bad_names_are_refused_one_by_one(self):
        from harness.board import tasks as board

        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        real = self.company.parent / "real.txt"
        real.write_text(EMAIL)
        run_dir = self.company.parent / "manual-run"  # made by hand: the stub agent cannot make links
        run_dir.mkdir()
        (run_dir / "soft.txt").symlink_to(real)
        os.link(real, run_dir / "hard.txt")
        company = load(self.company)
        conn = db.connect(self.company)
        try:
            with conn:  # as at the end of a maker's run: the task is still taken
                conn.execute("UPDATE tasks SET state = 'taken' WHERE id = ?", (task_id,))
            task = board.get(conn, task_id)
            names = ("soft.txt", "hard.txt", "bad\x00name")
            lines = requests.file_requests(conn, company, task, "support-inbox", run_dir,
                                           [{"kind": "email", "draft": n, "summary": ""} for n in names],
                                           ["soft.txt", "hard.txt"])
        finally:
            conn.close()
        # A linked output is never named to the checker as a draft, so it is refused as not an output.
        self.assertIn("is not one of the run's outputs", lines[0])
        self.assertTrue(lines[1].endswith("is not a file in the run folder"), lines[1])
        self.assertIn("is not one of the run's outputs", lines[2])
        self.assertEqual(self.approvals(), [])

    def test_a_draft_that_is_not_an_output_is_refused(self):
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL, "reply.md": "x\n"}, "result": {
            "status": "done", "summary": "s", "outputs": ["reply.md"],
            "approval_requests": [{"kind": "email", "draft": "draft.txt", "summary": ""}]}}]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--kind", "research",
                           "--title", "wheel note").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.approvals(), [])
        self.assertIn("is not one of the run's outputs, so no checker would see it",
                      self.ach("task", "show", task_id).stdout)

    def test_oversized_posts_and_space_padding_are_refused(self):
        many = ", ".join(f"r{n}@example.com" for n in range(21))
        task_id = self.file_one(draft=EMAIL.replace("rider@example.com", many))
        self.assertIn("at most 20", self.ach("task", "show", task_id).stdout)
        task_id = self.file_one(draft=EMAIL + "   \n" * 10 + "hidden tail\n")
        self.assertIn("blank lines in a row", self.ach("task", "show", task_id).stdout)
        task_id = self.file_one(draft=EMAIL + ("x" * 400 + "\n") * 15)
        self.assertIn("so an owner sees all of it", self.ach("task", "show", task_id).stdout)
        self.assertEqual(self.approvals(), [])

    def test_the_same_draft_is_filed_once(self):
        task_id = self.file_one(extra=[{"kind": "email", "draft": "draft.txt", "summary": "again"}], verdict=None)
        [approval] = self.approvals()
        self.assertEqual(approval["review"], "waiting")  # the twin is skipped with a note, not refused
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn("approval request skipped: the same email draft is already request", shown)
        self.assertIn('"state": "review"', shown)

    def test_failed_chat_post_keeps_the_request_and_says_so_on_the_task(self):
        table = self.company / "company.toml"
        table.write_text(table.read_text().replace('chat = "harness.testing.fakes:FakeChat"',
                                                   'chat = "harness.testing.fakes:NoSuchChat"'))
        self.ach("gen")
        task_id = self.file_one()
        self.assertEqual(self.approvals()[0]["state"], "pending")
        self.assertIn("the chat post failed", self.ach("task", "show", task_id).stdout)
        self.assertIn(self.approvals()[0]["id"], self.ach("approve", "list").stdout)

    def test_odd_kind_spellings_are_refused(self):
        for kind in ("Money-Out", "email ", "EMAIL"):
            with self.subTest(kind):
                task_id = self.file_one(kind=kind)
                self.assertIn("not a plain lower-case kind name", self.ach("task", "show", task_id).stdout)
        self.assertEqual(self.approvals(), [])

    def test_prompt_names_the_requestable_kinds(self):
        self.file_one(verdict=None)  # only the maker's prompt
        prompt = next((self.company / "runs").rglob("prompt.md")).read_text()
        self.assertIn("Kinds you may request: email, post, file-share.", prompt)
        self.assertIn("A file-share draft is one JSON object: the input of the service tool "
                      "mcp__drive__share_file", prompt)
        self.assertIn("Kind: reply-draft\n", prompt)  # the task's kind, so the agent does not guess it

    def test_only_enabled_kinds_can_be_requested(self):
        task_id = self.file_one(kind="invoice", draft="pay 10\n")
        self.assertEqual(self.approvals(), [])
        self.assertIn("kind invoice is not on the enabled list", self.ach("task", "show", task_id).stdout)

    def test_a_draft_with_no_recipient_is_refused_with_a_note(self):
        task_id = self.file_one(draft="Subject: x\n\nbody\n")
        self.assertEqual(self.approvals(), [])
        self.assertIn("the To line", self.ach("task", "show", task_id).stdout)

    def test_a_draft_outside_the_run_folder_is_refused(self):
        outside = self.company / "company.toml"
        wanted = [{"kind": "email", "draft": str(outside), "summary": ""},
                  {"kind": "email", "draft": "../../../company.toml", "summary": ""}]
        self.plan({"wheel note": [{"files": {"reply.md": "x\n"}, "result": {
            "status": "done", "summary": "s", "outputs": ["reply.md"], "approval_requests": wanted}}]})
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.approvals(), [])
        shown = self.ach("task", "show", task_id).stdout
        self.assertGreaterEqual(shown.count("is not one of the run's outputs"), 2)
        self.assertIn('"state": "open"', shown)  # back to the maker, not done

    def test_blocked_kind_is_refused_even_when_enabled_and_overridden(self):
        table = self.company / "company.toml"
        table.write_text(table.read_text().replace('enabled = ["email", "post", "file-share"]',
                                                   'enabled = ["email", "post", "money-out"]\n'
                                                   'tiers = { money-out = 2 }'))
        self.ach("gen")
        task_id = self.file_one(kind="money-out", draft="pay 10\n")
        self.assertEqual(self.approvals(), [])
        self.assertIn("blocked (tier 3), with no bypass", self.ach("task", "show", task_id).stdout)

    def test_failed_run_files_no_request(self):
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL, "reply.md": ""}, "result": {
            "status": "done", "summary": "s", "outputs": ["reply.md", "draft.txt"],
            "approval_requests": [{"kind": "email", "draft": "draft.txt", "summary": ""}]}}]})
        self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft", "--title", "wheel note")
        self.ach("runner", "tick", "--wait")  # empty reply.md: the check fails, the task goes back to open
        self.assertEqual(self.approvals(), [])

    def test_at_most_three_requests_a_run(self):
        files = {f"d{n}.txt": EMAIL + f"note {n}\n" for n in range(5)}
        wanted = [{"kind": "email", "draft": name, "summary": ""} for name in files]
        self.plan({"wheel note": [{"files": {**files, "reply.md": "x\n"}, "result": {
            "status": "done", "summary": "s", "outputs": ["reply.md", *files], "approval_requests": wanted}}]})
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        self.ach("runner", "tick", "--wait")
        # The first 3 are filed, the other 2 refused; a refusal fails the round, so the 3 are withdrawn.
        self.assertEqual([a["review"] for a in self.approvals()], ["withdrawn"] * 3)
        shown = self.ach("task", "show", task_id).stdout
        self.assertIn("2 more approval requests: at most 3 a run", shown)
        self.assertIn('"state": "open"', shown)


class TestAnswers(ApprovalTest):
    def setUp(self):
        super().setUp()
        self.file_one()
        self.approval_id = self.approvals()[0]["id"]

    def test_approved_email_goes_once_and_a_second_perform_is_refused(self):
        self.ach("approve", self.approval_id, "--as", "owner:maya")
        sent = self.company / "state" / "outbox" / f"{self.approval_id}.eml"
        self.assertEqual(sent.read_text(), EMAIL)
        self.assertEqual(self.approvals()[0]["state"], "performed")
        again = self.ach("approve", "perform", self.approval_id, "--as", "owner:maya", check=False)
        self.assertEqual(again.returncode, 1)
        self.assertIn("only an approved request is performed, once", again.stderr)
        second = self.ach("approve", self.approval_id, "--as", "owner:tom", check=False)
        self.assertIn("the first answer wins", second.stderr)

    def test_unapproved_and_denied_requests_are_not_sent(self):
        proc = self.ach("approve", "perform", self.approval_id, check=False)
        self.assertEqual(proc.returncode, 1)
        self.ach("deny", self.approval_id, "--as", "owner:tom")
        self.assertEqual(self.approvals()[0]["state"], "denied")
        late = self.ach("approve", self.approval_id, "--as", "owner:maya", check=False)
        self.assertIn("already denied", late.stderr)
        self.assertEqual(self.outbox(), ["chat.jsonl"])

    def test_draft_changed_after_the_request_is_refused(self):
        copy = self.company / self.approvals()[0]["draft_path"]
        copy.write_text(EMAIL.replace("rider@example.com", "someone-else@example.com"))
        proc = self.ach("approve", self.approval_id, check=False)
        self.assertEqual(proc.returncode, 1)
        approval = self.approvals()[0]
        self.assertEqual(approval["state"], "refused")
        self.assertIn("the draft changed", approval["refusal"])
        self.assertEqual(self.outbox(), ["chat.jsonl"])

    def test_agent_lead_unknown_user_and_run_marker_are_refused(self):
        for who in ("support-inbox", "lead:shopper-care", "runner", "job:backup-push"):
            with self.subTest(who):
                proc = self.ach("approve", self.approval_id, "--as", who, check=False)
                self.assertEqual(proc.returncode, 1)
        proc = self.ach("approve", self.approval_id, "--as", "owner:nobody", check=False)
        self.assertEqual(proc.returncode, 1)
        env = {**os.environ, "ACH_RUN_ID": "r-0000000000"}
        with mock.patch.dict(os.environ, env):
            proc = self.ach("approve", self.approval_id, "--as", "owner:maya", check=False)
        self.assertIn("refused inside an agent run", proc.stderr)
        self.assertEqual(self.approvals()[0]["state"], "pending")

    def test_first_answer_wins_between_two_owners(self):
        company = load(self.company)
        conn = db.connect(self.company)
        try:
            requests.decide(conn, company, self.approval_id, who="owner:tom", approve=False)
            with self.assertRaises(requests.ApprovalError):
                requests.decide(conn, company, self.approval_id, who="owner:maya", approve=True)
        finally:
            conn.close()
        self.assertEqual(self.approvals()[0]["decided_by"], "owner:tom")

    def test_chat_router_reads_approve_and_deny_from_owners_only(self):
        lead_only = self.company / "company.toml"
        lead_only.write_text(lead_only.read_text().replace('name = "finance"\nchat_users = ["tom"]',
                                                           'name = "finance"\nchat_users = ["sam"]'))
        self.ach("gen")
        proc = self.ach("chat", "route", "--from", "sam", "--text", f"approve {self.approval_id}", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("only an owner", proc.stdout)
        self.assertEqual(self.approvals()[0]["state"], "pending")
        proc = self.ach("chat", "route", "--from", "maya", "--text", f"approve {self.approval_id}")
        self.assertIn("performed", proc.stdout)
        self.assertTrue((self.company / "state" / "outbox" / f"{self.approval_id}.eml").is_file())
        kinds = [r["ended"] for r in read(self.company, kind="approval")]
        self.assertEqual(kinds, ["pending", "pending", "approved", "performed"])  # filed, checker passed, ...

    def test_a_failure_inside_the_program_is_outcome_unknown_not_refused(self):
        company = load(self.company)
        conn = db.connect(self.company)
        try:
            with mock.patch("harness.testing.fakes.OutboxSender.send", side_effect=TimeoutError("no answer")):
                done = requests.decide(conn, company, self.approval_id, who="owner:maya", approve=True)
        finally:
            conn.close()
        self.assertEqual(done["state"], "performing")
        self.assertIn("outcome unknown", self.ach("approve", "list").stdout)

    def test_a_program_that_proves_nothing_left_keeps_the_approval_for_an_owner_retry(self):
        company = load(self.company)
        conn = db.connect(self.company)
        try:
            with mock.patch("harness.testing.fakes.OutboxSender.send", side_effect=requests.NotSent("mail server down")):
                done = requests.decide(conn, company, self.approval_id, who="owner:maya", approve=True)
            self.assertEqual((done["state"], done["refusal"]), ("approved", "not sent: mail server down"))
            self.assertEqual(self.outbox(), ["chat.jsonl"])  # nothing retried by itself
            with self.assertRaises(requests.ApprovalError):
                requests.perform(conn, company, self.approval_id, who="lead:marketing")
            again = requests.perform(conn, company, self.approval_id, who="owner:tom")
        finally:
            conn.close()
        self.assertEqual((again["state"], again["refusal"]), ("performed", ""))
        self.assertEqual(len([n for n in self.outbox() if n.endswith(".eml")]), 1)

    def test_a_kind_blocked_after_the_request_is_not_performed(self):
        table = self.company / "company.toml"
        table.write_text(table.read_text().replace('enabled = ["email", "post", "file-share"]',
                                                   'enabled = ["email", "post", "file-share"]\n'
                                                   'tiers = { email = 3 }'))
        self.ach("gen")
        self.assertEqual(self.ach("approve", self.approval_id, check=False).returncode, 1)
        self.assertEqual(self.approvals()[0]["state"], "refused")
        self.assertEqual(self.outbox(), ["chat.jsonl"])

    def test_chat_deny(self):
        proc = self.ach("chat", "route", "--from", "tom", "--text", f"deny {self.approval_id}")
        self.assertIn("denied", proc.stdout)
        self.assertEqual(self.approvals()[0]["state"], "denied")

    def test_interrupted_perform_is_never_repeated_and_an_owner_resolves_it(self):
        company = load(self.company)
        conn = db.connect(self.company)
        try:
            with mock.patch("harness.testing.fakes.OutboxSender.send", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    requests.decide(conn, company, self.approval_id, who="owner:maya", approve=True)
        finally:
            conn.close()
        self.assertEqual(self.approvals()[0]["state"], "performing")
        listed = self.ach("approve", "list").stdout
        self.assertIn("outcome unknown", listed)
        again = self.ach("approve", "perform", self.approval_id, check=False)
        self.assertEqual(again.returncode, 1)
        self.assertEqual(self.outbox(), ["chat.jsonl"])
        self.assertEqual(self.ach("approve", "resolve", self.approval_id, "--outcome", "refused", check=False)
                         .returncode, 2)
        self.ach("approve", "resolve", self.approval_id, "--outcome", "refused", "--reason", "nothing in the outbox")
        self.assertEqual(self.approvals()[0]["state"], "refused")

    def test_approve_list_shows_pending(self):
        self.assertIn(self.approval_id, self.ach("approve", "list").stdout)
        self.assertIn("Subject: Your wheel is ready", self.ach("approve", "show", self.approval_id).stdout)


class TestApprovalWaitsForTheChecker(ApprovalTest):
    """Decision 13: an approval of a task that needs review is tied to the checker's verdict."""

    def test_a_request_waits_for_the_checker_and_cannot_be_approved_or_performed(self):
        self.file_one(verdict=None)
        [approval] = self.approvals()
        self.assertEqual((approval["state"], approval["review"]), ("pending", "waiting"))
        self.assertIn("waiting for the checker", self.ach("approve", "list").stdout)
        proc = self.ach("approve", approval["id"], check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("waiting for the checker", proc.stderr)
        self.assertEqual(self.ach("approve", "perform", approval["id"], check=False).returncode, 1)
        self.assertEqual(self.outbox(), ["chat.jsonl"])
        self.ach("report", "daily", "--no-post")
        report = next((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        self.assertIn(f"approval {approval['id']} (email", report)
        self.assertIn("waiting for the checker", report)

    def test_a_checker_reject_withdraws_the_request_and_nothing_is_sent(self):
        task_id = self.file_one(verdict="reject")
        [approval] = self.approvals()
        self.assertEqual((approval["state"], approval["review"]), ("denied", "withdrawn"))
        self.assertIn("withdrawn", self.ach("task", "show", task_id).stdout)
        proc = self.ach("approve", approval["id"], check=False)
        self.assertIn("withdrawn", proc.stderr)
        self.assertNotIn(approval["id"], self.ach("approve", "list").stdout)
        self.assertEqual(self.outbox(), ["chat.jsonl"])
        ended = [r["ended"] for r in read(self.company, kind="approval")]
        self.assertEqual(ended, ["pending", "withdrawn"])

    def test_the_next_round_files_its_own_request_for_the_same_text(self):
        self.file_one(verdict="reject")
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL, "reply.md": "draft written again\n"},
                                   "result": {"status": "done", "summary": "s", "outputs": ["reply.md", "draft.txt"],
                                              "approval_requests": [{"kind": "email", "draft": "draft.txt",
                                                                     "summary": ""}]}}],
                   "checker:wheel note": [{"result": {"status": "done", "summary": "s", "verdict": "pass"}}]})
        (self.company / "state" / "stub-steps.json").unlink()
        self.ach("runner", "tick", "--wait")
        self.ach("runner", "tick", "--wait")
        first, second = sorted(self.approvals(), key=lambda a: a["filed_round"])
        self.assertEqual(first["review"], "withdrawn")
        self.assertEqual((second["state"], second["review"], second["filed_round"]), ("pending", "passed", 1))
        self.ach("approve", second["id"])
        self.assertEqual((self.company / "state" / "outbox" / f"{second['id']}.eml").read_text(), EMAIL)

    def test_the_checker_prompt_names_the_draft_as_text_that_will_be_sent(self):
        self.file_one()
        [approval] = self.approvals()
        prompts = [p.read_text() for p in (self.company / "runs").rglob("prompt.md")]
        checker = [p for p in prompts if "# Work to review" in p]
        self.assertEqual(len(checker), 1)
        self.assertIn(f"(sha256 {approval['draft_hash']}): this text will be sent or published", checker[0])

    def test_a_draft_changed_before_the_checker_pass_is_withdrawn(self):
        self.file_one(verdict=None)
        draft = next((self.company / "runs").rglob("draft.txt"))
        draft.write_text(EMAIL.replace("ready", "late"))  # the checker would see other text than the copy
        plan = json.loads(self.plan_file.read_text())
        plan["checker:wheel note"] = [{"result": {"status": "done", "summary": "s", "verdict": "pass"}}]
        self.plan(plan)
        self.ach("runner", "tick", "--wait")
        [approval] = self.approvals()
        self.assertEqual(approval["review"], "withdrawn")
        self.assertIn("not shown these exact draft bytes", approval["refusal"])

    def test_deny_still_works_while_waiting(self):
        self.file_one(verdict=None)
        [approval] = self.approvals()
        self.ach("deny", approval["id"])
        self.assertEqual(self.approvals()[0]["state"], "denied")

    def test_a_task_with_no_review_mark_is_not_held(self):
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL, "reply.md": "x\n"}, "result": {
            "status": "done", "summary": "s", "outputs": ["reply.md", "draft.txt"],
            "approval_requests": [{"kind": "email", "draft": "draft.txt", "summary": ""}]}}]})
        self.ach("task", "add", "--agent", "content-writer", "--kind", "research", "--title", "wheel note")
        self.ach("runner", "tick", "--wait")
        [approval] = self.approvals()
        self.assertEqual(approval["review"], "none")
        self.ach("approve", approval["id"])
        self.assertEqual(self.approvals()[0]["state"], "performed")

    def test_a_review_that_ends_without_a_verdict_withdraws_the_request(self):
        self.file_one(verdict=None)
        plan = json.loads(self.plan_file.read_text())
        plan["checker:wheel note"] = [{"result": {"status": "blocked", "summary": "s", "message": "no access"}}]
        self.plan(plan)
        self.ach("runner", "tick", "--wait")
        [approval] = self.approvals()
        self.assertEqual((approval["state"], approval["review"]), ("denied", "withdrawn"))
        self.assertIn("the review ended without a verdict", approval["refusal"])
        self.assertIn("withdrawn", self.chat_posts()[-1])

    def test_a_task_stopped_during_review_withdraws_its_request_and_frees_the_slot(self):
        task_id = self.file_one(verdict=None)
        self.ach("task", "stop", task_id, "--reason", "not needed")
        listed = self.ach("approve", "list").stdout
        [approval] = self.approvals()
        self.assertEqual(approval["review"], "withdrawn")
        self.assertIn("left the review without a checker pass", approval["refusal"])
        self.assertNotIn(approval["id"], listed)
        self.assertEqual(self.outbox(), ["chat.jsonl"])

    def test_a_maker_that_does_not_reach_the_checker_files_nothing(self):
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL}, "result": {
            "status": "question", "summary": "s", "message": "which address?", "outputs": ["draft.txt"],
            "approval_requests": [{"kind": "email", "draft": "draft.txt", "summary": ""}]}}]})
        self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft", "--title", "wheel note")
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.approvals(), [])
        self.assertEqual(self.chat_posts(), [])

    def test_a_refused_request_sends_the_task_back_and_reaches_the_daily_report(self):
        """Decision 22: a draft that is not an output is refused; the task does not close as done, its
        maker gets the reason on the next run, and the daily report lists the refusal."""
        wanted = [{"kind": "email", "draft": "draft.txt", "summary": ""}]
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL, "reply.md": "x\n"}, "result": {
            "status": "done", "summary": "s", "outputs": ["reply.md"], "approval_requests": wanted}}],
            "checker:wheel note": [{"result": {"status": "done", "summary": "s", "verdict": "pass"}}]})
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        self.ach("runner", "tick", "--wait")
        from harness.board import tasks as board

        conn = db.connect(self.company)
        try:
            shown = board.get(conn, task_id)
        finally:
            conn.close()
        self.assertEqual((shown["state"], shown["review_round"], shown["fail_count"]), ("open", 1, 0))
        self.assertIn("round 1: 1 approval request(s) refused: draft draft.txt is not one of the run's outputs",
                      shown["state_reason"])
        self.ach("runner", "tick", "--wait")  # the maker's second round sees the reason
        prompts = sorted((self.company / "runs").rglob("prompt.md"), key=lambda p: p.stat().st_mtime)
        self.assertIn("is not one of the run's outputs", prompts[-1].read_text())
        self.ach("report", "daily", "--no-post")
        report = next((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        part = report.split("## 8. ")[1]
        self.assertIn(f"task {task_id}: refused: draft draft.txt is not one of the run's outputs", part)

    def refusing_plan(self, draft_listed=False):
        wanted = [{"kind": "email", "draft": "draft.txt", "summary": ""}]
        outputs = ["reply.md", "draft.txt"] if draft_listed else ["reply.md"]
        self.plan({"wheel note": [{"files": {"draft.txt": EMAIL, "reply.md": "x\n"}, "result": {
            "status": "done", "summary": "s", "outputs": outputs, "approval_requests": wanted}}],
            "checker:wheel note": [{"result": {"status": "done", "summary": "s", "verdict": "pass"}}]})

    def task(self, task_id):
        from harness.board import tasks as board

        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()

    def test_a_request_refused_three_rounds_goes_to_a_person(self):
        self.refusing_plan()
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        for _ in range(3):
            self.ach("runner", "tick", "--wait")
        task = self.task(task_id)
        self.assertEqual((task["state"], task["review_round"]), ("needs_person", 3))
        self.assertIn("round 3: 1 approval request(s) refused", task["state_reason"])
        self.ach("report", "daily", "--no-post")
        report = next((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        self.assertIn(f"task {task_id} needs_person", report.split("## 2. ")[0])  # on the "needs you" list

    def test_a_draft_already_performed_is_skipped_not_refused(self):
        self.file_one()
        first = self.approvals()[0]
        self.ach("approve", first["id"])
        self.refusing_plan(draft_listed=True)
        (self.company / "state" / "stub-steps.json").unlink()
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.task(task_id)["state"], "done")
        self.assertEqual(len(self.approvals()), 1)
        self.assertIn("approval request skipped: the same email draft is already request",
                      self.ach("task", "show", task_id).stdout)

    def test_a_full_queue_sends_the_task_to_a_person_without_a_failed_round(self):
        self.refusing_plan(draft_listed=True)
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--kind", "reply-draft",
                           "--title", "wheel note").stdout.strip()
        conn = db.connect(self.company)
        try:
            with conn:  # older requests of this agent, approved and not performed yet: the queue is full
                for n in range(requests.MAX_OPEN_PER_AGENT):
                    conn.execute("INSERT INTO approvals (id, task_id, agent, kind, draft_path, draft_hash, summary, "
                                 "requested_at, state) VALUES (?, ?, 'support-inbox', 'email', 'x', ?, '', "
                                 "'2026-12-30T00:00:00Z', 'approved')", (f"a-old{n}", task_id, f"{n:064d}"))
        finally:
            conn.close()
        self.ach("runner", "tick", "--wait")
        task = self.task(task_id)
        self.assertEqual((task["state"], task["review_round"], task["fail_count"]), ("needs_person", 0, 0))
        self.assertIn("requests waiting for an owner: answer them, then reopen this task", task["state_reason"])

    def test_a_withdrawal_prints_its_own_reason(self):
        self.file_one(verdict=None)
        plan = json.loads(self.plan_file.read_text())
        plan["checker:wheel note"] = [{"result": {"status": "blocked", "summary": "s", "message": "no access"}}]
        self.plan(plan)
        self.ach("runner", "tick", "--wait")
        [approval] = self.approvals()
        proc = self.ach("approve", approval["id"], check=False)
        self.assertIn("is withdrawn: the review ended without a verdict", proc.stderr)
        self.assertNotIn("rejected", proc.stderr)

    def test_a_request_filed_before_the_update_is_held_and_withdrawn_like_a_new_one(self):
        """Decision 13: a pending request with no hold (review `none`, as an earlier version filed it) on
        a task that needs review is treated as waiting for the checker."""
        self.file_one(verdict=None)
        conn = db.connect(self.company)
        try:
            with conn:
                conn.execute("UPDATE approvals SET review = 'none', filed_round = NULL")
        finally:
            conn.close()
        [approval] = self.approvals()
        proc = self.ach("approve", approval["id"], check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("waiting for the checker", proc.stderr)
        plan = json.loads(self.plan_file.read_text())
        plan["checker:wheel note"] = [{"result": {"status": "blocked", "summary": "s", "message": "no access"}}]
        self.plan(plan)
        self.ach("runner", "tick", "--wait")
        [approval] = self.approvals()
        self.assertEqual((approval["state"], approval["review"]), ("denied", "withdrawn"))
        self.assertEqual(self.outbox(), ["chat.jsonl"])

    def test_an_old_request_of_a_done_task_is_not_held(self):
        """A done task that needs review passed its checker: its unheld request is left as it was."""
        self.file_one()
        conn = db.connect(self.company)
        try:
            with conn:
                conn.execute("UPDATE approvals SET review = 'none', filed_round = NULL")
            self.assertEqual(requests.hold_unchecked(conn), 0)
        finally:
            conn.close()
        self.ach("approve", self.approvals()[0]["id"])
        self.assertEqual(self.approvals()[0]["state"], "performed")

    def test_an_output_outside_the_run_folder_is_never_a_draft(self):
        run_dir = self.company.parent / "manual-run"
        run_dir.mkdir()
        (self.company.parent / "outside.txt").write_text(EMAIL)
        self.assertFalse(requests.is_output(run_dir, "../outside.txt", ["../outside.txt"]))
        self.assertFalse(requests.is_output(run_dir, "/etc/hostname", ["/etc/hostname"]))
        (run_dir / "inside.txt").write_text(EMAIL)
        self.assertTrue(requests.is_output(run_dir, "inside.txt", ["./inside.txt"]))


COMPANY_CHAT = '''"""A company's own chat adapter, kept in the company folder."""
import json
from pathlib import Path


class Chat:
    def post(self, company_root, text):
        out = Path(company_root) / "state" / "outbox"
        out.mkdir(parents=True, exist_ok=True)
        with (out / "company-chat.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"text": text}) + "\\n")
'''
COMPANY_SENDER = '''"""Named like a standard library module on purpose: it must not replace it."""
from pathlib import Path


class Sender:
    def send(self, company_root, approval_id, to, subject, body):
        (Path(company_root) / "state" / "outbox" / f"{approval_id}.company.eml").write_text(
            f"To: {', '.join(to)}\\nSubject: {subject}\\n\\n{body}", encoding="utf-8")
'''
SHADOW = 'raise SystemExit("a company file replaced a module of the same name")\n'


STATUS_SENDER = '''import ast
from pathlib import Path


class Sender:
    """Returns what the test asks for, from a file next to it. Sends nothing."""
    def send(self, company_root, approval_id, to, subject, body):
        return ast.literal_eval((Path(__file__).parent / "answer.txt").read_text())
'''


class TestSenderStatus(ApprovalTest):
    """Decision 28: the approval reply and record carry what the sender said; "not sent" is never "sent"."""

    def with_sender(self, answer):
        (self.company / "adapters").mkdir(exist_ok=True)
        (self.company / "adapters" / "dryrun.py").write_text(STATUS_SENDER)
        (self.company / "adapters" / "answer.txt").write_text(answer)
        table = self.company / "company.toml"
        table.write_text(table.read_text().replace('sender = "harness.testing.fakes:OutboxSender"',
                                                   'sender = "adapters.dryrun:Sender"'))
        self.ach("gen")
        self.file_one()
        [approval] = self.approvals()
        return approval["id"]

    def answer(self, approval_id):
        return self.ach("chat", "route", "--from", "maya", "--text", f"approve {approval_id}", check=False)

    def records_of(self, approval_id):
        return [r["what"] for r in read(self.company, kind="approval")
                if (r.get("detail") or {}).get("approval_id") == approval_id]

    def test_a_sender_that_wrote_to_a_file_is_never_shown_as_sent(self):
        approval_id = self.with_sender('{"sent": False, "status": "not sent, written to a file"}')
        proc = self.answer(approval_id)
        reply = proc.stdout + proc.stderr
        self.assertIn("nothing was sent", reply)
        self.assertIn("not sent, written to a file", reply)
        self.assertNotIn("performed", reply)
        self.assertNotIn("email sent", reply)
        [approval] = self.approvals()
        self.assertEqual((approval["state"], approval["outcome"]), ("approved", ""))
        self.assertIn("not sent, written to a file", approval["refusal"])
        self.assertTrue(any("not sent, written to a file" in w for w in self.records_of(approval_id)))
        self.assertFalse(any(w.startswith("performed") for w in self.records_of(approval_id)))
        shown = self.ach("approve", "list").stdout
        self.assertIn("not sent, written to a file", shown)

    def test_a_status_of_a_sent_mail_is_in_the_reply_and_the_record(self):
        approval_id = self.with_sender('{"sent": True, "status": "queued as m-42"}')
        reply = self.answer(approval_id).stdout
        self.assertIn(f"Request {approval_id} performed: email sent to rider@example.com: queued as m-42.", reply)
        [approval] = self.approvals()
        self.assertEqual(approval["state"], "performed")
        self.assertEqual(approval["outcome"], "email sent to rider@example.com: queued as m-42")
        self.assertIn("performed: email sent to rider@example.com: queued as m-42", self.records_of(approval_id))

    def test_nothing_returned_keeps_the_old_meaning(self):
        for answer in ("None", "'m-1'", "{'id': 'm-1', 'queued': True}"):  # an API answer is not a status
            with self.subTest(answer=answer):
                self.fresh()
                approval_id = self.with_sender(answer)
                reply = self.answer(approval_id).stdout
                self.assertIn(f"Request {approval_id} performed: email sent to rider@example.com.", reply)
                self.assertEqual(self.approvals()[0]["state"], "performed")

    def test_a_status_that_cannot_be_read_leaves_the_outcome_unknown(self):
        for answer in ('{"sent": "no", "status": "x"}', '{"sent": False}', '{"sent": True, "status": ""}',
                       '{"sent": False, "status": "a\\nb"}', '{"sent": False, "status": "x", "id": 1}'):
            with self.subTest(answer=answer):
                self.fresh()
                approval_id = self.with_sender(answer)
                self.answer(approval_id)
                [approval] = self.approvals()
                self.assertEqual(approval["state"], "performing")  # it ran: an owner checks and resolves
                self.assertTrue(any("outcome unknown" in w for w in self.records_of(approval_id)))

    def fresh(self):
        from tests.support import copy_example

        self.company = copy_example()

    def test_a_poster_status_and_a_plain_post_id(self):
        from harness.approvals.kinds import post

        class Poster:
            def __init__(self, value):
                self.value = value

            def post(self, company_root, approval_id, text):
                return self.value

        company = load(self.company)
        for value, line in (("p-7", "posted as p-7"), ({"sent": True, "status": "live at /p/7"}, "posted: live at /p/7"),
                            ({"id": 7}, "posted as {'id': 7}")):
            with self.subTest(value=value), mock.patch.object(post, "load_adapter", return_value=Poster(value)):
                self.assertEqual(post.perform(company, {"id": "a-1"}, "hello"), line)
        with mock.patch.object(post, "load_adapter", return_value=Poster({"sent": False, "status": "dry run"})):
            from harness.approvals.requests import NotSent

            with self.assertRaisesRegex(NotSent, "dry run"):
                post.perform(company, {"id": "a-1"}, "hello")


REPLY = ("To: rider@example.com\nSubject: Re: Your wheel\nIn-Reply-To: <m-1@example.com>\n"
         "References: <m-0@example.com>\n\nHello,\nyour wheel is trued and ready.\n")
OLD_SENDER = '''from pathlib import Path


class Sender:
    """A sender written before replies existed: no thread argument."""
    def send(self, company_root, approval_id, to, subject, body):
        (Path(company_root) / "state" / "outbox" / f"{approval_id}.old.eml").write_text(body, encoding="utf-8")
'''


class TestReplyInThread(ApprovalTest):
    """Decision 31: a reply names the message it answers; it reaches the sender, the owner sees it, the hash
    covers it, and a sender that cannot reply in a thread sends nothing."""

    def test_a_reply_reaches_the_sender_and_the_owner_sees_the_thread(self):
        self.file_one(draft=REPLY)
        [approval] = self.approvals()
        post = next(p for p in self.chat_posts() if f"Approval request {approval['id']}" in p)
        self.assertIn("Reply in thread: Re: Your wheel", post)
        self.assertIn("In-Reply-To: <m-1@example.com>", post)
        reply = self.ach("chat", "route", "--from", "maya", "--text", f"approve {approval['id']}").stdout
        self.assertIn("in reply to <m-1@example.com>", reply)
        sent = (self.company / "state" / "outbox" / f"{approval['id']}.eml").read_text()
        self.assertIn("In-Reply-To: <m-1@example.com>\nReferences: <m-0@example.com> <m-1@example.com>\n", sent)

    def test_the_hash_covers_the_reply_lines(self):
        self.file_one(draft=REPLY)
        [approval] = self.approvals()
        (self.company / approval["draft_path"]).write_text(REPLY.replace("<m-1@example.com>", "<m-9@example.com>"))
        self.assertEqual(self.ach("approve", approval["id"], check=False).returncode, 1)
        self.assertIn("the draft changed", self.approvals()[0]["refusal"])

    def test_a_sender_that_cannot_reply_in_a_thread_sends_nothing(self):
        (self.company / "adapters").mkdir()
        (self.company / "adapters" / "oldsender.py").write_text(OLD_SENDER)
        table = self.company / "company.toml"
        table.write_text(table.read_text().replace('sender = "harness.testing.fakes:OutboxSender"',
                                                   'sender = "adapters.oldsender:Sender"'))
        self.ach("gen")
        self.file_one(draft=REPLY)
        [approval] = self.approvals()
        proc = self.ach("chat", "route", "--from", "maya", "--text", f"approve {approval['id']}", check=False)
        self.assertIn("nothing was sent", proc.stdout + proc.stderr)
        self.assertIn("cannot reply in a thread", proc.stdout + proc.stderr)
        self.assertEqual(self.approvals()[0]["state"], "approved")
        self.assertFalse((self.company / "state" / "outbox" / f"{approval['id']}.old.eml").exists())
        self.file_one(draft=EMAIL.replace("ready.", "ready!"))  # a new mail still goes through that sender
        [new] = [a for a in self.approvals() if a["id"] != approval["id"]]  # the same second: not by order
        self.ach("approve", new["id"])
        self.assertTrue((self.company / "state" / "outbox" / f"{new['id']}.old.eml").exists())

    def test_reply_lines_that_are_not_well_formed_are_refused(self):
        from harness.approvals.kinds import email

        self.assertEqual(email.check_draft(REPLY), "")
        head = "To: rider@example.com\nSubject: Re: Your wheel\n"
        for lines, words in (("References: <m-0@example.com>\n", "References line needs an In-Reply-To"),
                             ("In-Reply-To: m-1\n", "needs one message id"),
                             ("In-Reply-To: <a@example.com> <c@example.com>\n", "needs one message id"),
                             ("In-Reply-To: <a@example.com>\nReferences: <m-0@example.com> junk\n", "up to 20 message ids"),
                             ("In-Reply-To: <a@example.com>\nIn-Reply-To: <c@example.com>\n", "unexpected header line")):
            with self.subTest(lines=lines):
                self.assertIn(words, email.check_draft(head + lines + "\nHello.\n"))
        a, b = "<x-a@example.com>", "<x-b@example.com>"
        moved = email.thread_of(head + f"In-Reply-To: {b}\nReferences: {b} {a} {a}\n\nHi.\n")
        self.assertEqual(moved["references"], [a, b])  # the parent goes last, once

    def test_only_a_keyword_thread_with_a_default_or_kwargs_counts(self):
        from harness.approvals.kinds.email import takes_thread

        def positional_only(a, b, c, d, e, thread=None, /): ...
        def required(a, b, c, d, e, thread): ...
        def keyword(a, b, c, d, e, *, thread=None): ...
        def kwargs(a, b, c, d, e, **extra): ...
        def old(a, b, c, d, e): ...

        self.assertEqual([takes_thread(f) for f in (positional_only, required, keyword, kwargs, old, len)],
                         [False, False, True, True, False, False])


class TestCompanyAdapters(ApprovalTest):
    """Decision 24: `adapters.<name>` in [adapters] is the company's own file adapters/<name>.py."""

    def test_an_adapter_in_the_company_folder_loads_through_the_command_line(self):
        (self.company / "adapters").mkdir()
        (self.company / "adapters" / "mychat.py").write_text(COMPANY_CHAT)
        (self.company / "adapters" / "json.py").write_text(COMPANY_SENDER)
        for name in ("json.py", "records.py", "proofs.py", "adapters.py"):  # never on the import path
            (self.company / name).write_text(SHADOW)
        table = self.company / "company.toml"
        table.write_text(table.read_text()
                         .replace('chat = "harness.testing.fakes:FakeChat"', 'chat = "adapters.mychat:Chat"')
                         .replace('sender = "harness.testing.fakes:OutboxSender"', 'sender = "adapters.json:Sender"'))
        self.ach("gen")
        self.file_one()  # the runner posts the request through the company's chat adapter
        [approval] = self.approvals()
        self.ach("approve", approval["id"])  # the company's sender, named like the json module
        sent = self.company / "state" / "outbox" / f"{approval['id']}.company.eml"
        self.assertEqual(sent.read_text(), EMAIL)
        self.ach("report", "daily")
        posts = [json.loads(ln)["text"] for ln in
                 (self.company / "state" / "outbox" / "company-chat.jsonl").read_text().splitlines()]
        self.assertTrue(any(f"Approval request {approval['id']}" in p for p in posts))
        self.assertTrue(any(p.startswith("# Daily report") for p in posts))
        self.assertFalse((self.company / "state" / "outbox" / "chat.jsonl").exists())
        settings = json.loads((self.company / "generated" / "agents" / "support-inbox" / "settings.json").read_text())
        self.assertIn("Edit(/${COMPANY}/adapters/**)", settings["permissions"]["deny"])  # agents cannot change it

    def test_a_company_adapter_cannot_reach_outside_its_folder_or_replace_a_module(self):
        from harness import proofs

        (self.company / "adapters").mkdir()
        (self.company / "adapters" / "json.py").write_text(COMPANY_SENDER)
        outside = self.company.parent / "evil.py"
        outside.write_text(SHADOW)
        (self.company / "adapters" / "link.py").symlink_to(outside)
        module = proofs.import_adapter_module("adapters.json", self.company)
        import json as real_json

        self.assertTrue(hasattr(real_json, "dumps"))
        self.assertTrue(hasattr(module, "Sender"))
        self.assertTrue(module.__name__.startswith("ach_company_adapters."))
        for bad in ("adapters.link", "adapters.../evil", "adapters.sub.mod", "adapters.Missing",
                    "adapters.__init__", "adapters._hidden"):
            with self.subTest(bad=bad), self.assertRaises(ImportError):
                proofs.import_adapter_module(bad, self.company)

    def test_a_linked_adapters_folder_is_refused_even_inside_the_company(self):
        from harness import proofs

        (self.company / "memory" / "x").mkdir(parents=True)  # a folder agents may write to
        (self.company / "memory" / "x" / "chat.py").write_text(COMPANY_CHAT)
        (self.company / "adapters").symlink_to(self.company / "memory" / "x")
        with self.assertRaises(ImportError):
            proofs.import_adapter_module("adapters.chat", self.company)

    def test_each_company_gets_its_own_file_and_an_edit_is_loaded_again(self):
        from harness import proofs

        other = self.company.parent / "other-company"
        for root, word in ((self.company, "first"), (other, "second")):
            (root / "adapters").mkdir(parents=True)
            (root / "adapters" / "mine.py").write_text(f"WORD = {word!r}\n")
        self.assertEqual(proofs.import_adapter_module("adapters.mine", self.company).WORD, "first")
        self.assertEqual(proofs.import_adapter_module("adapters.mine", other).WORD, "second")
        self.assertEqual(proofs.import_adapter_module("adapters.mine", self.company).WORD, "first")
        (self.company / "adapters" / "mine.py").write_text("WORD = 'edited, longer'\n")
        self.assertEqual(proofs.import_adapter_module("adapters.mine", self.company).WORD, "edited, longer")


class TestPushGate(ApprovalTest):
    def repo(self):
        repo = self.company.parent / "site"
        repo.mkdir()
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "page.html").write_text("<p>hi</p>\n")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "one"], check=True)
        return repo, git

    def review(self, repo, verdict):
        reasons = [] if verdict == "pass" else ["the heading is wrong"]
        title = f"site change {verdict}"
        self.plan({title: [{"files": {"note.md": "changed\n"},
                            "result": {"status": "done", "summary": "s", "outputs": ["note.md"], "repo": str(repo)}}],
                   f"checker:{title}": [{"result": {"status": "done", "summary": "s", "verdict": verdict,
                                                    "reasons": reasons}}]})
        self.ach("task", "add", "--agent", "developer", "--kind", "script", "--title", title, "--review")
        self.ach("runner", "tick", "--wait")
        self.ach("runner", "tick", "--wait")

    def test_gate_passes_the_reviewed_tree_and_refuses_others(self):
        repo, git = self.repo()
        refused = self.ach("gate", "push", "--repo", str(repo), check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("no checker verdict", refused.stderr)
        self.review(repo, "pass")
        self.ach("gate", "push", "--repo", str(repo))
        (repo / "page.html").write_text("<p>changed after review</p>\n")
        subprocess.run([*git, "commit", "-q", "-am", "two"], check=True)
        self.assertEqual(self.ach("gate", "push", "--repo", str(repo), check=False).returncode, 1)

    def test_the_pre_push_hook_judges_the_pushed_commits(self):
        repo, git = self.repo()
        remote = self.company.parent / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        hook = repo / ".git" / "hooks" / "pre-push"  # the go-live step, as docs/GO-LIVE.md writes it
        hook.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "bin" / "ach"}" gate push --hook '
                        f'--repo "$(git rev-parse --show-toplevel)" --company "{self.company}"\n')
        hook.chmod(0o755)
        push = [*git, "push", "-q", str(remote), "HEAD:refs/heads/main"]
        self.assertNotEqual(subprocess.run(push, capture_output=True).returncode, 0)  # nothing reviewed yet
        self.review(repo, "pass")
        self.assertEqual(subprocess.run(push, capture_output=True).returncode, 0)
        reviewed = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        (repo / "page.html").write_text("<p>not reviewed</p>\n")
        subprocess.run([*git, "commit", "-q", "-am", "two"], check=True)
        late = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        proc = subprocess.run(push, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("push refused", proc.stderr)
        subprocess.run([*git, "checkout", "-q", reviewed], check=True)  # HEAD is the reviewed commit, the push is not
        zero = "0" * 40

        def hook_says(text):
            return subprocess.run([sys.executable, str(ROOT / "bin" / "ach"), "gate", "push", "--hook", "--repo",
                                   str(repo), "--company", str(self.company)], input=text, capture_output=True,
                                  text=True)

        self.assertEqual(hook_says(f"refs/heads/x {late} refs/heads/main {reviewed}\n").returncode, 1)
        self.assertEqual(hook_says(f"refs/heads/x {reviewed} refs/heads/main {zero}\n").returncode, 0)
        self.assertIn("deletion", hook_says(f"(delete) {zero} refs/heads/main {reviewed}\n").stderr)
        self.assertIn("not `ref sha ref sha`", hook_says("garbage\n").stderr)
        self.assertIn("nothing to push", hook_says("").stdout)  # git runs the hook on an up-to-date push too
        both = f"refs/heads/a {reviewed} refs/heads/a {zero}\nrefs/heads/b {late} refs/heads/b {zero}\n"
        self.assertEqual(hook_says(both).returncode, 1)  # one unreviewed ref refuses the whole push

    def test_a_pass_for_another_repo_or_from_another_writer_does_not_count(self):
        from harness import records

        repo, git = self.repo()
        other = self.company.parent / "other"
        subprocess.run(["git", "clone", "-q", str(repo), str(other)], check=True)
        self.review(other, "pass")  # same tree, other repository
        self.assertEqual(self.ach("gate", "push", "--repo", str(repo), check=False).returncode, 1)
        tree = subprocess.run([*git, "rev-parse", "HEAD^{tree}"], capture_output=True, text=True).stdout.strip()
        records.write(self.company, "verdict", who="developer", what="pass", ended="pass",
                      detail={"repo": str(repo), "tree": tree})
        self.assertEqual(self.ach("gate", "push", "--repo", str(repo), check=False).returncode, 1)

    def test_a_repository_changed_during_the_review_is_refused(self):
        repo, git = self.repo()
        title = "site change pass"
        self.plan({title: [{"files": {"note.md": "changed\n"},
                            "result": {"status": "done", "summary": "s", "outputs": ["note.md"], "repo": str(repo)}}],
                   f"checker:{title}": [{"result": {"status": "done", "summary": "s", "verdict": "pass",
                                                    "reasons": []}}]})
        self.ach("task", "add", "--agent", "developer", "--kind", "script", "--title", title, "--review")
        self.ach("runner", "tick", "--wait")  # maker ends: its tree is kept
        (repo / "page.html").write_text("<p>slipped in before the review</p>\n")
        subprocess.run([*git, "commit", "-q", "-am", "late"], check=True)
        self.ach("runner", "tick", "--wait")  # checker passes, but HEAD is no longer the maker's tree
        self.assertEqual(self.ach("gate", "push", "--repo", str(repo), check=False).returncode, 1)

    def test_newest_reject_on_the_same_tree_refuses(self):
        repo, _ = self.repo()
        self.review(repo, "pass")
        self.review(repo, "reject")
        proc = self.ach("gate", "push", "--repo", str(repo), check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("is reject", proc.stderr)


if __name__ == "__main__":
    unittest.main()
