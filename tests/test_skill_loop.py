"""Skill loop (design section 9). Behaviour 16: an owner correction becomes one dated line, nothing else
changes, and restore works. Also the writer's rules, the nightly limits, usage records, curator and drafts."""

import json
import os
from datetime import UTC, datetime

from harness import records
from harness.board import db
from harness.board import tasks as board
from harness.company.table import CompanyError, load
from harness.memory import corrections
from harness.runner import tick
from harness.skills import curate, drafts, nightly, writer
from tests.support import CompanyTest, done_step
from tests.test_memory import prompts, queue

TODAY = datetime.now(UTC).strftime("%Y-%m-%d")


class SkillTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.co = load(self.company)

    def skill(self, name, file="SKILL.md"):
        return (self.company / "skills" / name / file).read_text(encoding="utf-8")

    def reject(self, agent, reason):
        records.write(self.company, "note", who="checker", what=reason, task_id="t-0000000000",
                      detail={"agent": agent, "layer": "rejection"})


class TestOwnerCorrection(SkillTest):
    def test_correction_becomes_one_dated_line_nothing_else_changes_and_restore_works(self):
        before = self.skill("weekly-newsletter")
        self.ach("notes", "correct", "--text", "The newsletter names the sale end date in the first line.",
                 "--skill", "weekly-newsletter", "--as", "owner:maya")
        out = self.ach("skills", "nightly", "--as", "job:skill-nightly").stdout
        self.assertIn("added to weekly-newsletter", out)
        after = self.skill("weekly-newsletter")
        self.assertTrue(after.startswith(before))  # header and every earlier line untouched
        added = after[len(before):]
        self.assertEqual(added, f"\n## Lessons\n\n- The newsletter names the sale end date in the first line. "
                                f"(source: owner correction, {TODAY})\n")
        # A correction naming a skill needs no model call to write it; the only call is the same-night check.
        self.assertEqual([p.startswith("You check edits") for p in prompts(self.company)], [True])
        backup = writer.backups(self.co, "weekly-newsletter")[0]["id"]
        self.ach("skills", "restore", backup, "--as", "owner:tom")
        self.assertEqual(self.skill("weekly-newsletter"), before)
        self.assertEqual(len(writer.backups(self.co, "weekly-newsletter")), 2)  # the restore can be undone too

    def test_running_the_night_twice_adds_nothing_new(self):
        self.ach("notes", "correct", "--text", "Name the end date.", "--skill", "weekly-newsletter")
        self.ach("skills", "nightly")
        once = self.skill("weekly-newsletter")
        self.ach("skills", "nightly")
        self.assertEqual(self.skill("weekly-newsletter"), once)

    def test_a_rerun_never_rewords_a_lesson_or_undoes_a_restore(self):
        self.ach("notes", "correct", "--text", "Name the end date.", "--skill", "weekly-newsletter")
        before = self.skill("post-writer")
        self.reject("social", "gave a phone number")
        for lesson in ("Never give a phone number.", "Do not include phone numbers."):  # two wordings, two runs
            queue(self.company, {"additions": [{"signal": "s2", "skill": "post-writer", "lesson": lesson}]})
        nightly.run(self.co)
        self.assertIn("Never give a phone number.", self.skill("post-writer"))
        backup = writer.backups(self.co, "weekly-newsletter")[0]["id"]
        self.ach("skills", "restore", backup, "--as", "owner:tom")
        restored = self.skill("weekly-newsletter")
        report = nightly.run(self.co)
        self.assertEqual(report, ["no signals today"])
        self.assertNotIn("Do not include phone numbers.", self.skill("post-writer"))
        self.assertEqual(self.skill("weekly-newsletter"), restored)
        self.assertTrue(self.skill("post-writer").startswith(before))

    def test_corrections_are_owner_only_short_and_never_from_a_run(self):
        lead = self.ach("notes", "correct", "--text", "x", "--skill", "weekly-newsletter", "--as", "lead:marketing",
                        check=False)
        self.assertEqual(lead.returncode, 1)
        long = self.ach("notes", "correct", "--text", "y" * 151, "--skill", "weekly-newsletter", check=False)
        self.assertIn("at most 150", long.stderr)
        os.environ["ACH_RUN_ID"] = "r-1"
        try:
            inside = self.ach("notes", "correct", "--text", "z", check=False)
            skills = self.ach("skills", "nightly", check=False)
        finally:
            os.environ.pop("ACH_RUN_ID")
        self.assertEqual((inside.returncode, skills.returncode), (1, 1))
        self.assertEqual(corrections.of_day(self.co, TODAY), [])

    def test_restore_is_owner_only(self):
        self.ach("notes", "correct", "--text", "Name the end date.", "--skill", "weekly-newsletter")
        self.ach("skills", "nightly")
        backup = writer.backups(self.co)[0]["id"]
        refused = self.ach("skills", "restore", backup, "--as", "job:skill-nightly", check=False)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("Name the end date.", self.skill("weekly-newsletter"))


class TestWriter(SkillTest):
    def test_skill_file_takes_additions_only(self):
        text = self.skill("post-writer")
        with self.assertRaises(writer.SkillWriteError):
            writer.write(self.co, "post-writer", "SKILL.md", text.replace("---", "--", 1), why="x")
        with self.assertRaises(writer.SkillWriteError):
            writer.write(self.co, "post-writer", "run.sh", "x", why="x")
        with self.assertRaises(writer.SkillWriteError):
            writer.write(self.co, "no-such", "SKILL.md", "x", why="x")
        self.assertEqual(self.skill("post-writer"), text)

    def test_a_link_in_the_skill_folder_is_refused(self):
        outside = self.company.parent / "outside.md"
        outside.write_text("outside\n")
        (self.company / "skills" / "post-writer" / "NOTES.md").symlink_to(outside)
        with self.assertRaises((writer.SkillWriteError, CompanyError)):  # the company check refuses links too
            writer.write(self.co, "post-writer", "NOTES.md", "outside\nmore\n", why="x")
        self.assertEqual(outside.read_text(), "outside\n")

    def test_restore_of_a_new_file_takes_it_away(self):
        backup = writer.write(self.co, "post-writer", "EXAMPLES.md", "# Worked examples\n", why="x")
        writer.restore(self.co, backup, who="owner:maya")
        self.assertFalse((self.company / "skills" / "post-writer" / "EXAMPLES.md").exists())

    def test_bad_backup_id_refused(self):
        with self.assertRaises(writer.SkillWriteError):
            writer.restore(self.co, "../../company.toml", who="owner:maya")


class TestNightlyLimits(SkillTest):
    def test_model_additions_are_checked(self):
        self.reject("content-writer", "the newsletter gives a phone number")
        self.reject("social", "the post has no shop name")
        long = "x" * 151
        queue(self.company, {"additions": [
            {"signal": "s1", "skill": "weekly-newsletter", "lesson": "Never print a phone number."},
            {"signal": "s1", "skill": "reply-drafter", "lesson": "Not a skill this signal may touch."},
            {"signal": "s9", "skill": "post-writer", "lesson": "No such signal."},
            {"signal": "s2", "skill": "post-writer", "lesson": long},
            {"signal": "s2", "skill": "post-writer", "lesson": "Every post names the shop.", "example": "e" * 401},
            {"signal": "s1", "skill": "weekly-newsletter", "lesson": "Twice for one signal and skill."},
        ]})
        report = nightly.run(self.co)
        self.assertEqual(sum(line.startswith("added") for line in report), 1)
        self.assertEqual(sum(line.startswith("refused") for line in report), 5)
        self.assertIn(f"- Never print a phone number. (source: checker rejection, {TODAY})",
                      self.skill("weekly-newsletter"))
        self.assertNotIn("Every post names", self.skill("post-writer"))
        self.assertIn("You have no tools", prompts(self.company)[0])

    def test_at_most_three_skills_a_night_corrections_first(self):
        for skill in ("weekly-newsletter", "product-guide", "post-writer"):
            corrections.add(self.co, f"Lesson for {skill}.", who="owner:maya", skill=skill)
        self.reject("social", "the post has no shop name")
        queue(self.company, {"additions": [{"signal": "s4", "skill": "brand-voice", "lesson": "A fourth skill."}]})
        report = nightly.run(self.co)
        self.assertEqual(sum(line.startswith("added") for line in report), 3)
        self.assertNotIn("A fourth skill.", self.skill("brand-voice"))
        self.assertEqual({u["skill"] for u in nightly.load_day(self.co, TODAY)},
                         {"weekly-newsletter", "product-guide", "post-writer"})

    def test_lesson_the_skill_already_holds_is_skipped(self):
        self.reject("content-writer", "no end date")
        queue(self.company, {"additions": [{"signal": "s1", "skill": "weekly-newsletter",
                                            "lesson": "Every sale names its end date."}]})
        before = self.skill("weekly-newsletter")
        self.assertIn("skipped", nightly.run(self.co)[0])
        self.assertEqual(self.skill("weekly-newsletter"), before)

    def test_a_skipped_lesson_uses_no_slot(self):
        corrections.add(self.co, "Every sale names its end date.", who="owner:maya", skill="weekly-newsletter")
        for skill in ("product-guide", "post-writer"):
            corrections.add(self.co, f"Lesson for {skill}.", who="owner:maya", skill=skill)
        self.reject("social", "the post sounds stiff")
        queue(self.company, {"additions": [{"signal": "s4", "skill": "brand-voice", "lesson": "Write like a friend."}]})
        report = nightly.run(self.co)
        self.assertTrue(report[0].startswith("skipped"))
        self.assertIn("Write like a friend.", self.skill("brand-voice"))  # the skip left room for a third skill

    def test_named_owner_corrections_always_go_in_even_past_three_skills(self):
        for skill in ("weekly-newsletter", "product-guide", "post-writer", "brand-voice"):
            corrections.add(self.co, f"Lesson for {skill}.", who="owner:maya", skill=skill)
        report = nightly.run(self.co)
        self.assertEqual(sum(line.startswith("added") for line in report), 4)
        self.assertIn("Lesson for brand-voice.", self.skill("brand-voice"))

    def test_a_draft_that_appears_meanwhile_is_never_overwritten(self):
        writer.write_draft(self.co, "month-close", "first\n", why="x")
        with self.assertRaises(writer.SkillWriteError):
            writer.write_draft(self.co, "month-close", "second\n", why="x")
        self.assertEqual((self.company / "skills" / "_drafts" / "month-close" / "SKILL.md").read_text(), "first\n")

    def test_worked_example_goes_next_to_the_skill(self):
        self.reject("social", "the post has no shop name")
        queue(self.company, {"additions": [{"signal": "s1", "skill": "post-writer", "lesson": "Name the shop.",
                                            "example": "Harbor Bikes Dockside: new gravel bikes this week."}]})
        nightly.run(self.co)
        self.assertIn("Harbor Bikes Dockside", self.skill("post-writer", "EXAMPLES.md"))

    def test_failed_commands_are_signals(self):
        records.write(self.company, "tool_failure", who="ops", what="Bash failed: no such job", detail={})
        queue(self.company, {"additions": [{"signal": "s1", "skill": "job-builder", "lesson": "List jobs first."}]})
        nightly.run(self.co)
        self.assertIn("(source: failed command", self.skill("job-builder"))

    def test_loop_off_does_nothing(self):
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace("skill_loop = true", "skill_loop = false"))
        co = load(self.company)
        corrections.add(co, "Name the end date.", who="owner:maya", skill="weekly-newsletter")
        self.assertEqual(nightly.run(co), ["the skill loop is off for this company"])
        self.assertEqual(writer.backups(co), [])

    def test_a_day_that_is_not_a_date_is_refused(self):
        bad = self.ach("skills", "nightly", "--date", "../../x", check=False)
        self.assertEqual(bad.returncode, 1)


class TestUsageCuratorDrafts(SkillTest):
    def test_runner_records_each_skill_read(self):
        step = {**done_step(), "reads": ["skills/monthly-report/SKILL.md", "company.toml"]}
        self.plan({"month": [step]})
        self.ach("task", "add", "--agent", "finance", "--title", "month", "--kind", "report")
        tick.tick(self.company, wait=True)
        used = [r["detail"]["skill"] for r in records.read(self.company, kind="skill_use")]
        self.assertEqual(used, ["monthly-report"])

    def test_curator_marks_unused_and_duplicates_and_changes_no_skill(self):
        records.write(self.company, "skill_use", who="finance", what="used", detail={"skill": "monthly-report"})
        queue(self.company, {"skills": [{"skill": "copy-editing", "score": 3, "duplicate_of": "plain-words"},
                                        {"skill": "monthly-report", "score": 9, "duplicate_of": "monthly-report"}]})
        before = {p: p.read_bytes() for p in (self.company / "skills").rglob("*") if p.is_file()}
        report = curate.run(self.co)
        rows = {r["skill"]: r for r in json.loads(
            (self.company / "state" / "reports" / f"curator-{TODAY}.json").read_text())}
        self.assertFalse(rows["monthly-report"]["unused"])
        self.assertIsNone(rows["monthly-report"]["score"])  # out of range is dropped
        self.assertEqual(rows["monthly-report"]["duplicate_of"], "")
        self.assertEqual(rows["copy-editing"]["duplicate_of"], "plain-words")
        self.assertTrue(rows["copy-editing"]["unused"])
        self.assertIn("copy-editing: unused duplicate of plain-words", report)
        self.assertEqual(before, {p: p.read_bytes() for p in (self.company / "skills").rglob("*") if p.is_file()})

    def done_tasks(self, count, kind="report", agent="finance"):
        conn = db.connect(self.company)
        try:
            for number in range(count):
                task = board.add(conn, self.company, title=f"monthly numbers {number}", agent=agent, kind=kind,
                                 source="command", created_by="owner:maya")
                conn.execute("UPDATE tasks SET state = 'done' WHERE id = ?", (task["id"],))
        finally:
            conn.close()

    def test_repeated_work_gets_a_draft_on_no_list(self):
        self.done_tasks(3)
        queue(self.company, {"drafts": [
            {"name": "month-close", "description": "Use to close the month.", "steps": ["Pull sales.", "Add up."]},
            {"name": "Bad Name", "description": "x", "steps": ["x"]},
            {"name": "monthly-report", "description": "taken", "steps": ["x"]}]})
        report = drafts.run(self.co)
        self.assertEqual(report[0], "drafted month-close")
        self.assertEqual(sum(line.startswith("refused") for line in report), 2)
        draft = self.company / "skills" / "_drafts" / "month-close" / "SKILL.md"
        self.assertIn("name: month-close", draft.read_text())
        self.assertNotIn("month-close", (self.company / "skills-index.json").read_text())
        self.ach("gen", "--check")  # a draft changes no agent's files

    def test_too_little_repetition_means_no_model_call(self):
        self.done_tasks(2)
        self.assertIn("no work repeated", drafts.run(self.co)[0])
        self.assertEqual(prompts(self.company), [])
