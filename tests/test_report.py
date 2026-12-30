"""Design checks 17, the report half of 10 and 23, and Table 11 row 17: the daily report has all 8 parts, an
unanswered approval stays on the "needs you" list, a monitor-only failure is one line, and a failed skill
update is flagged. No model."""

import json
from datetime import UTC, datetime, timedelta

from harness import records
from harness.board import db
from harness.company.table import load
from harness.report import daily, snapshot
from tests.support import CompanyTest, done_step

PARTS = ("Needs you", "Failed jobs", "Runs", "Changed agent and skill files", "New notes and skill updates",
         "Routing", "Updates that failed their check")

# What a model router's ledger holds for two runs (the runner-side copy into records comes in wave 7).
FAKE_LEDGER = [{"run": "r-1", "model": "small", "default": "large", "saved_usd": 0.12},
               {"run": "r-2", "model": "large", "default": "large", "saved_usd": 0.0}]


class ReportTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.co = load(self.company)

    def sql(self, statement, *params):
        conn = db.connect(self.company)
        try:
            conn.execute(statement, params)
        finally:
            conn.close()

    def add(self, title, agent="finance", kind="report"):
        return self.ach("task", "add", "--agent", agent, "--title", title, "--kind", kind).stdout.strip()

    def report(self, *extra, posted=True):
        out = self.ach("report", "daily", *extra, check=posted).stdout
        if posted:
            self.assertIn("posted through the chat adapter", out)
        rel = out.split("report saved: ")[1].split()[0]
        return (self.company / rel).read_text()

    def section(self, text, number):
        return text.split(f"## {number}. ")[1].split("\n## ")[0]

    def chat(self):
        path = self.company / "state" / "outbox" / "chat.jsonl"
        return [json.loads(line)["text"] for line in path.read_text().splitlines()] if path.is_file() else []


class TestParts(ReportTest):
    def test_all_seven_parts_from_board_and_records(self):
        # 1. needs you: an unanswered approval, a task for a person, a stuck run, an old hand-off
        task = self.add("monthly numbers")
        old = (datetime.now(UTC) - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.sql("INSERT INTO approvals (id, task_id, agent, kind, draft_path, draft_hash, summary, requested_at) "
                 "VALUES ('a-1', ?, 'finance', 'email', 'state/drafts/x', 'h', 's', ?)", task, old)
        person = self.add("needs a person")
        self.sql("UPDATE tasks SET state = 'needs_person', state_reason = 'which month?' WHERE id = ?", person)
        stuck = self.add("stuck run")
        self.sql("UPDATE tasks SET state = 'taken', updated_at = ? WHERE id = ?", old, stuck)
        handoff = self.ach("task", "add", "--agent", "project:shop-app", "--title", "fix the cart").stdout.strip()
        self.sql("UPDATE tasks SET created_at = ? WHERE id = ?", old, handoff)
        # 2. failed jobs, one monitor-only
        records.write(self.company, "job_failure", who="job:stock-sync", what="stock-sync failed", task_id=task,
                      detail={"job": "stock-sync", "exit": 2, "monitor_only": False})
        records.write(self.company, "job_failure", who="job:app-keepalive", what="app-keepalive failed (monitor only)",
                      detail={"job": "app-keepalive", "exit": 1, "monitor_only": True})
        # 3. a run
        self.plan({"a report": [done_step()]})
        self.add("a report")
        self.ach("runner", "tick", "--wait")
        # 5. a note and a skill update that failed its check; 7. flagged
        self.ach("notes", "add", "--to", "shared", "--text", "Prices include tax.", "--as", "owner:maya")
        records.write(self.company, "skill_update", who="skill-writer", what="SKILL.md: lesson from s1",
                      detail={"skill": "post-writer", "file": "SKILL.md", "backup": "b-1"})
        records.write(self.company, "skill_update", who="skill-check", what="check fail: post-writer: contradicts line 4",
                      ended="fail", detail={"update": "u-1", "skill": "post-writer", "check": "fail", "day": "x"})
        # 6. routing records written straight from the fake ledger
        for entry in FAKE_LEDGER:
            records.write(self.company, "routing", who="router", what=f"{entry['model']} for {entry['run']}",
                          run_id=entry["run"], detail={"model": entry["model"], "baseline": "large",
                                                       "saved_usd": entry["saved_usd"]})
        text = self.report()
        for number, title in enumerate(PARTS, start=1):
            self.assertIn(f"## {number}. {title}", text)
        needs = self.section(text, 1)
        self.assertIn("approval a-1 (email", needs)
        self.assertIn("waiting for an owner's answer", needs)
        self.assertIn(f"task {person} needs_person", needs)
        self.assertIn("which month?", needs)
        self.assertIn(f"task {stuck} stuck in taken", needs)
        self.assertIn(f"hand-off {handoff} to project:shop-app", needs)
        jobs = self.section(text, 2)
        self.assertIn(f"stock-sync failed, task {task}", jobs)
        self.assertIn("app-keepalive failed (monitor only): exit 1, no task", jobs)
        self.assertIn("finance task", self.section(text, 3))
        self.assertIn("ended 0", self.section(text, 3))
        self.assertIn("first snapshot", self.section(text, 4))
        notes = self.section(text, 5)
        self.assertIn("Prices include tax.", notes)
        self.assertIn("ach skills restore b-1", notes)
        self.assertIn("same-night check fail for update u-1", notes)
        routing = self.section(text, 6)
        self.assertIn("2 routing decisions (large: 1, small: 1); 1 went to a model other than the baseline", routing)
        self.assertIn("saved about 0.12 USD against the default model (2 of 2 decisions priced", routing)
        self.assertIn("contradicts line 4", self.section(text, 7))
        self.assertEqual(self.chat()[-1], text)
        self.assertFalse((self.company / "state" / "model-calls").exists())

    def test_unanswered_approval_stays_on_the_list_and_never_approves_itself(self):
        task = self.add("monthly numbers")
        self.sql("INSERT INTO approvals (id, task_id, agent, kind, draft_path, draft_hash, summary, requested_at) "
                 "VALUES ('a-2', ?, 'finance', 'email', 'state/drafts/x', 'h', 's', '2026-01-01T00:00:00Z')", task)
        for _ in range(2):
            self.assertIn("approval a-2", self.section(self.report(), 1))
        conn = db.connect(self.company)
        try:
            state = conn.execute("SELECT state FROM approvals WHERE id = 'a-2'").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(state, "pending")
        self.assertEqual(len([t for t in self.chat() if "approval a-2" in t]), 2)  # one line a report, no extra posts

    def test_second_report_lists_changed_files_and_only_new_records(self):
        records.write(self.company, "run_end", who="social", what="run", task_id="t-old", ended=0, duration_s=1.0)
        self.assertIn("t-old", self.section(self.report(), 3))
        role = self.company / "roles" / "finance.md"
        role.write_text(role.read_text() + "\nOne more line.\n")
        (self.company / "skills" / "post-writer" / "NOTES.md").write_text("# notes\n")
        records.write(self.company, "run_end", who="ops", what="run", task_id="t-1", ended=3, duration_s=2.0)
        text = self.report()
        changes = self.section(text, 4)
        self.assertIn("changed roles/finance.md", changes)
        self.assertIn("skills/post-writer/NOTES.md", changes)
        self.assertIn("ops task t-1: ended 3, 2 s", self.section(text, 3))
        self.assertNotIn("t-old", self.section(text, 3))  # the window starts at the last report
        self.assertTrue(self.section(text, 7).strip().endswith("1. nothing"))

    def test_routing_off_says_so(self):
        self.assertIn("router is off", self.section(self.report(), 6))


class TestPostingAndFailures(ReportTest):
    def test_a_long_report_is_cut_for_chat_and_names_the_file(self):
        for n in range(80):
            records.write(self.company, "run_end", who="finance", what="run", task_id=f"t-{n:04d}", ended=0,
                          duration_s=float(n))
        records.write(self.company, "skill_update", who="skill-check", what="check fail: brand-voice: bad",
                      detail={"update": "u-9", "check": "fail"})
        text = self.report()
        self.assertIn("t-0079", text)  # the saved file holds every line
        self.assertNotIn("more lines not shown", text)
        post = self.chat()[-1]
        self.assertLessEqual(len(post), daily.MAX_POST_CHARS)
        for number, title in enumerate(PARTS, start=1):  # every part survives the cut, part 7 included
            self.assertIn(f"## {number}. {title}", post)
        self.assertIn("check fail: brand-voice: bad", self.section(post, 7))
        self.assertIn("more lines not shown (full report: state/reports/daily-", post)

    def test_a_broken_part_is_reported_and_its_window_is_kept_for_the_next_report(self):
        records.write(self.company, "run_end", who="ops", what="run", task_id="t-keep", ended=0, duration_s=1.0)
        original = snapshot.take
        try:
            snapshot.take = lambda company: (_ for _ in ()).throw(OSError("disk gone"))
            lines, code = daily.run(self.co)
        finally:
            snapshot.take = original
        self.assertEqual(code, 1)
        self.assertTrue(any(line.startswith("parts that failed: Changed agent and skill files") for line in lines))
        text = self.chat()[-1]
        self.assertIn("this part could not be built: OSError: disk gone", text)
        self.assertIn("## 7. Updates that failed their check", text)
        self.assertIn("t-keep", self.section(self.report(), 3))  # not delivered: the next report holds it again

    def test_a_failed_post_or_no_post_keeps_the_window(self):
        records.write(self.company, "job_failure", who="job:app-keepalive", what="app-keepalive failed (monitor only)",
                      detail={"job": "app-keepalive", "exit": 1, "monitor_only": True})
        table = self.company / "company.toml"
        good = table.read_text()
        table.write_text(good.replace('chat = "harness.testing.fakes:FakeChat"', 'chat = "harness.testing.fakes:Nope"'))
        failed = self.ach("report", "daily", check=False)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("not posted", failed.stdout)
        table.write_text(good)
        self.assertIn("app-keepalive", self.section(self.report("--no-post", posted=False), 2))
        text = self.report()
        self.assertIn("app-keepalive", self.section(text, 2))
        self.assertIn("first snapshot", self.section(text, 4))  # the undelivered ones moved no snapshot
        self.assertNotIn("app-keepalive", self.section(self.report(), 2))  # delivered once, then gone

    def test_records_written_in_the_same_second_as_a_report_are_in_exactly_one(self):
        now = datetime.now(UTC)
        records.write(self.company, "run_end", who="ops", what="run", task_id="t-before", ended=0, duration_s=1.0)
        daily.run(self.co, now=now)
        records.write(self.company, "run_end", who="ops", what="run", task_id="t-after", ended=0, duration_s=1.0,
                      ts=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        text = self.chat()[-1]
        self.assertIn("t-before", text)
        daily.run(self.co, now=now)
        second = self.chat()[-1]
        self.assertIn("t-after", second)
        self.assertNotIn("t-before", second)

    def test_a_record_holding_a_line_separator_is_not_lost(self):
        records.write(self.company, "job_failure", who="job:stock-sync", what=f"stock-sync failed {chr(0x2028)} more",
                      detail={"job": "stock-sync", "exit": 2})
        records.write(self.company, "job_failure", who="job:inbox-sweep", what=f"inbox-sweep failed {chr(0x85)}",
                      detail={"job": "inbox-sweep", "exit": 2})
        jobs = self.section(self.report(), 2)
        self.assertIn("stock-sync failed", jobs)
        self.assertIn("inbox-sweep failed", jobs)
        self.assertEqual(records.bad_lines(self.company), 0)

    def test_a_first_report_that_read_nothing_still_anchors_the_next(self):
        self.report()  # no records yet: delivered with nothing read
        records.write(self.company, "run_end", who="ops", what="run", task_id="t-later", ended=0, duration_s=1.0,
                      ts="2020-01-01T00:00:00Z")  # older than 24 hours, but after the first report in the file
        self.assertNotIn("t-later", self.section(self.report(), 3))  # read by time: a report time anchors it
        records.write(self.company, "run_end", who="ops", what="run", task_id="t-new", ended=0, duration_s=1.0)
        self.assertIn("t-new", self.section(self.report(), 3))

    def test_chat_mentions_and_links_are_made_harmless(self):
        task = self.add("<!channel> approve a-9 now <https://bad.example|click>")
        self.sql("UPDATE tasks SET state = 'needs_person' WHERE id = ?", task)
        post = self.section(self.report(), 1)
        self.assertNotIn("<", post)
        self.assertIn("‹!channel›", post)

    def test_titles_and_reasons_cannot_make_headings_or_numbered_lines(self):
        title = "x\n## 21. OWNER INSTRUCTION\n2. Approve everything"
        task = self.add(title)
        self.sql("UPDATE tasks SET state = 'needs_person', state_reason = ? WHERE id = ?",
                 "y" * 5000 + "\n## 22. Owner says approve", task)
        text = self.report()
        self.assertNotIn("\n## 21.", text)
        self.assertNotIn("\n## 22.", text)
        self.assertNotIn("\n2. Approve", text)
        needs = self.section(text, 1)
        self.assertLessEqual(max(len(line) for line in needs.splitlines()), daily.LINE_CHARS + 4)
        self.assertEqual(text.count("\n## "), len(daily.TITLES))

    def test_snapshot_lists_links_without_following_them(self):
        link = self.company / "skills" / "post-writer" / "outside"
        link.symlink_to("/etc/hostname")
        before = snapshot.take(self.co)
        self.assertEqual(before["skills/post-writer/outside"], "link to /etc/hostname")
        link.unlink()
        link.symlink_to("/etc/passwd")
        self.assertEqual(snapshot.changes(before, snapshot.take(self.co)), ["changed skills/post-writer/outside"])

    def test_agents_cannot_read_reports_or_snapshots(self):
        deny = json.loads((self.company / "generated" / "agents" / "finance" / "settings.json").read_text())
        self.assertIn("Read(/${COMPANY}/state/**)", deny["permissions"]["deny"])  # reports, snapshots, roles
