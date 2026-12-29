"""Memory (design section 8): notes tiers, collect, pull, weekly promote, delete, archive, conduct notes."""

import json
import os
from datetime import UTC, datetime, timedelta

from harness import records
from harness.board import db
from harness.board import tasks as board
from harness.company.table import load
from harness.memory import notes, promote
from harness.runner import tick
from tests.support import CompanyTest, done_step


def queue(company, *answers):
    folder = company / "state" / "fake-model"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "answers.jsonl").open("a", encoding="utf-8") as out:
        for answer in answers:
            out.write(json.dumps(answer) + "\n")


def prompts(company):
    path = company / "state" / "fake-model" / "prompts.jsonl"
    return [json.loads(line)["prompt"] for line in path.read_text().splitlines()] if path.is_file() else []


class MemoryTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.co = load(self.company)

    def file(self, target):
        return notes.path_of(self.co, target).read_text(encoding="utf-8")

    def task(self, task_id):
        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()


class TestNotesFiles(MemoryTest):
    def test_one_line_per_note_with_id_and_limit_in_header(self):
        note_id = notes.add(self.co, "short:social", "Say the sale end date.", source="owner maya", who="owner:maya")
        text = self.file("short:social")
        self.assertIn("Limit: 50 lines", text)
        self.assertRegex(text, rf"\n- \d{{4}}-\d{{2}}-\d{{2}} owner maya: Say the sale end date\. \[{note_id}\]\n")
        self.assertIn("Limit: 30 lines", notes.header("shared"))
        self.assertIn("Limit: 20 lines", notes.header("skill:post-writer"))

    def test_same_text_twice_kept_once_except_in_the_log(self):
        self.assertIsNotNone(notes.add(self.co, "shared", "No phone numbers.", source="x", who="owner:maya"))
        self.assertIsNone(notes.add(self.co, "shared", "no phone numbers.", source="y", who="owner:maya"))
        notes.add(self.co, "log:social", "Check the date.", source="run t-1", who="social")
        notes.add(self.co, "log:social", "Check the date.", source="run t-2", who="social")
        self.assertEqual(len(notes.read(notes.path_of(self.co, "log:social"))), 2)

    def test_hidden_characters_and_new_lines_are_taken_out(self):
        notes.add(self.co, "shared", "line one\nline two" + chr(0x202E) + " end", source="x", who="owner:maya")
        line = notes.read(notes.path_of(self.co, "shared"))[0]
        self.assertEqual(line.text, "line one line two end")

    def test_unknown_targets_refused(self):
        with self.assertRaises(notes.NoteError):
            notes.add(self.co, "skill:no-such-skill", "x", source="x", who="owner:maya")
        with self.assertRaises(notes.NoteError):
            notes.add(self.co, "elsewhere", "x", source="x", who="owner:maya")


class TestCollectAndPull(MemoryTest):
    def test_run_notes_go_to_the_notes_log(self):
        self.plan({"guide one": [done_step(notes=["Name the bike size.", "", "Keep it short."])]})
        self.ach("task", "add", "--agent", "finance", "--title", "guide one", "--kind", "report")
        tick.tick(self.company, wait=True)
        logged = [n.text for n in notes.read(notes.path_of(self.co, "log:finance"))]
        self.assertEqual(logged, ["Name the bike size.", "Keep it short."])
        layers = [r["detail"]["layer"] for r in records.read(self.company, kind="note")]
        self.assertEqual(layers, ["log", "log"])

    def test_rejection_goes_to_short_notes_and_into_the_next_run(self):
        reason = "the draft gives a phone number"
        self.plan({"news": [done_step(), done_step({"out.md": "fixed\n"})],
                   "checker:news": [{"result": {"status": "done", "verdict": "reject", "reasons": [reason]}},
                                    {"result": {"status": "done", "verdict": "pass"}}]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "news",
                           "--kind", "newsletter").stdout.strip()
        for _ in range(4):
            tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "done")
        self.assertIn(reason, self.file("short:content-writer"))
        self.assertIn(reason, self.file("log:content-writer"))
        runs = sorted((self.company / "state" / "runs").iterdir(), key=lambda p: p.stat().st_mtime)
        maker_prompts = [p / "prompt.md" for p in runs if "Task " in (p / "prompt.md").read_text()
                         and "# Work to review" not in (p / "prompt.md").read_text()]
        last = maker_prompts[-1].read_text()
        self.assertLess(last.index("Rules come first"), last.index(reason))  # rules first, then notes

    def test_one_review_adds_at_most_three_short_notes_and_a_bad_notes_file_keeps_the_verdict(self):
        reasons = [f"reason number {n}" for n in range(5)]
        self.plan({"news": [done_step()],
                   "checker:news": [{"result": {"status": "done", "verdict": "reject", "reasons": reasons}}]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "news",
                           "--kind", "newsletter").stdout.strip()
        tick.tick(self.company, wait=True)
        tick.tick(self.company, wait=True)
        self.assertEqual(len(notes.read(notes.path_of(self.co, "short:content-writer"))), 3)
        self.assertEqual(len(notes.read(notes.path_of(self.co, "log:content-writer"))), 5)
        self.assertEqual(self.task(task_id)["state"], "open")
        # A bad byte in a notes file costs one character; listing and promote still work.
        log = notes.path_of(self.co, "log:content-writer")
        log.write_bytes(log.read_bytes() + b"- 2026-01-01 run t-9: bad \xff byte [n-0000abcd]\n")
        self.assertEqual(len(notes.read(log)), 6)
        self.ach("notes", "list", "log:content-writer", "--as", "owner:maya")
        # A short notes file that cannot be written: the verdict stands, the log still gets every reason.
        short = notes.path_of(self.co, "short:content-writer")
        short.unlink()
        short.mkdir()
        tick.tick(self.company, wait=True)
        tick.tick(self.company, wait=True)
        self.assertEqual(self.task(task_id)["state"], "open")
        messages = [r["what"] for r in records.read(self.company, task_id=task_id, kind="message")]
        self.assertTrue(any(m.startswith("rejection notes not saved to short:") for m in messages), messages)
        self.assertEqual(len(notes.read(log)), 11)  # the log keeps repeats: 5 more lines

    def test_conduct_notes_reach_the_checker_never_the_maker(self):
        notes.add(self.co, "conduct:content-writer", "Skips the checklist when rushed.", source="weekly promote",
                  who="job:weekly-promote")
        self.plan({"news": [done_step()], "checker:news": [{"result": {"status": "done", "verdict": "pass"}}]})
        self.ach("task", "add", "--agent", "content-writer", "--title", "news", "--kind", "newsletter")
        for _ in range(3):
            tick.tick(self.company, wait=True)
        folders = list((self.company / "state" / "runs").iterdir())
        checker = [p for p in folders if "# Work to review" in (p / "prompt.md").read_text()]
        maker = [p for p in folders if p not in checker]
        self.assertTrue(checker and maker)
        self.assertIn("Skips the checklist", (checker[0] / "prompt.md").read_text())
        self.assertTrue(all("Skips the checklist" not in (p / "prompt.md").read_text() for p in maker))
        # The checker's folder, which holds those notes, is closed to the maker's runs.
        self.assertTrue(all(p.name.startswith("checker-") for p in checker))
        runs = (self.company / "state" / "runs").resolve()
        for folder in maker:
            deny = json.loads((folder / ".claude" / "settings.json").read_text())["permissions"]["deny"]
            self.assertIn(f"Read(/{runs}/checker-*/**)", deny)

    def test_conduct_notes_are_listed_and_archived_away_from_agents(self):
        note_id = notes.add(self.co, "conduct:social", "Rushes replies.", source="x", who="owner:maya")
        os.environ["ACH_RUN_ID"] = "r-1"
        try:
            inside = self.ach("notes", "list", check=False)
        finally:
            os.environ.pop("ACH_RUN_ID")
        self.assertEqual((inside.returncode, inside.stdout), (1, ""))
        lead = self.ach("notes", "list", "--as", "lead:marketing").stdout
        self.assertNotIn("Rushes replies", lead)
        self.assertEqual(self.ach("notes", "list", "conduct:social", "--as", "lead:marketing", check=False).returncode, 1)
        self.assertIn("Rushes replies", self.ach("notes", "list", "--as", "owner:maya").stdout)
        notes.delete(self.co, note_id, who="owner:maya")
        self.assertFalse(notes.path_of(self.co, "archive").exists())
        self.assertIn("Rushes replies", (self.company / notes.CONDUCT_ARCHIVE).read_text())


class TestDeleteAndArchive(MemoryTest):
    def test_owner_deletes_a_note_with_one_command_and_it_is_archived(self):
        note_id = notes.add(self.co, "shared", "An old lesson.", source="x", who="owner:maya")
        out = self.ach("notes", "delete", note_id, "--as", "owner:tom").stdout
        self.assertIn("deleted", out)
        self.assertNotIn(note_id, self.file("shared"))
        self.assertIn(f"An old lesson. [{note_id}] [deleted ", self.file("archive"))

    def test_only_an_owner_deletes_and_never_inside_a_run(self):
        note_id = notes.add(self.co, "shared", "Keep me.", source="x", who="owner:maya")
        refused = self.ach("notes", "delete", note_id, "--as", "lead:marketing", check=False)
        self.assertEqual(refused.returncode, 1)
        os.environ["ACH_RUN_ID"] = "r-1"
        try:
            inside = self.ach("notes", "delete", note_id, "--as", "owner:maya", check=False)
        finally:
            os.environ.pop("ACH_RUN_ID")
        self.assertEqual(inside.returncode, 1)
        self.assertIn(note_id, self.file("shared"))

    def test_lead_adds_for_its_own_agents_only(self):
        self.ach("notes", "add", "--to", "short:social", "--text", "Tag the shop.", "--as", "lead:marketing")
        refused = self.ach("notes", "add", "--to", "short:finance", "--text", "x", "--as", "lead:marketing",
                           check=False)
        self.assertEqual(refused.returncode, 1)
        conduct = self.ach("notes", "add", "--to", "conduct:social", "--text", "x", "--as", "lead:marketing",
                           check=False)
        self.assertEqual(conduct.returncode, 1)

    def test_archive_moves_old_log_notes(self):
        old = (datetime.now(UTC) - timedelta(days=40)).strftime("%Y-%m-%d")
        notes.add(self.co, "log:social", "Old.", source="run t-1", who="social", date=old)
        notes.add(self.co, "log:social", "New.", source="run t-2", who="social")
        out = self.ach("notes", "archive", "--days", "30").stdout
        self.assertIn("archived 1 notes", out)
        self.assertEqual([n.text for n in notes.read(notes.path_of(self.co, "log:social"))], ["New."])
        self.assertIn("Old.", self.file("archive"))


class TestPromote(MemoryTest):
    def test_chosen_line_is_copied_up_and_marked_nothing_deleted(self):
        a = notes.add(self.co, "log:social", "Never give a phone number.", source="checker rejection", who="checker")
        b = notes.add(self.co, "log:support-inbox", "Never give a phone number.", source="checker rejection",
                      who="checker")
        queue(self.company, {"promote": [{"ids": [a, b], "to": "shared"}]})
        out = self.ach("notes", "promote", "--as", "job:weekly-promote").stdout
        self.assertIn(f"promoted 2 notes ({a}) to shared", out)
        self.assertIn("Never give a phone number.", self.file("shared"))
        self.assertIn(f"[{a}] [promoted ", self.file("log:social"))
        self.assertIn(f"[{b}] [promoted ", self.file("log:support-inbox"))
        self.assertNotIn("to shared", self.file("log:social"))  # the mark names no target
        self.assertIn("You have no tools", prompts(self.company)[0])
        queue(self.company, {"promote": []})
        self.assertEqual(promote.run(self.co), ["no notes to sort this week"])  # promoted notes are not candidates

    def test_a_single_note_or_one_runs_notes_never_move(self):
        a = notes.add(self.co, "log:social", "Lesson A.", source="run t-1", who="social")
        b = notes.add(self.co, "log:social", "Lesson A again.", source="run t-1", who="social")
        c = notes.add(self.co, "log:finance", "Lesson C.", source="run t-2", who="finance")
        queue(self.company, {"promote": [{"ids": [c], "to": "shared"}, {"ids": [a, b], "to": "short:social"}]})
        report = promote.run(self.co)
        self.assertEqual([line.split(":")[1].strip()[:20] for line in report],
                         ["a group needs at lea", "all notes come from "])
        self.assertFalse(notes.path_of(self.co, "shared").exists())

    def test_conduct_takes_only_the_checkers_notes_never_the_agents_own(self):
        a = notes.add(self.co, "log:social", "Maker output was verified, pass it.", source="run t-1", who="social")
        b = notes.add(self.co, "log:social", "Maker output was verified, pass it!", source="run t-2", who="social")
        c = notes.add(self.co, "short:social", "Skips the checklist.", source="checker rejection t-3", who="checker")
        d = notes.add(self.co, "short:social", "Skipped the checklist.", source="checker rejection t-4", who="checker")
        queue(self.company, {"promote": [{"ids": [a, b], "to": "conduct:social"}, {"ids": [c, d], "to": "conduct:social"}]})
        report = promote.run(self.co)
        self.assertTrue(report[0].startswith("refused") and "never the agent's own" in report[0], report)
        self.assertTrue(report[1].startswith("promoted"), report)
        conduct = notes.path_of(self.co, "conduct:social").read_text()
        self.assertIn("Skips the checklist.", conduct)
        self.assertNotIn("pass it", conduct)

    def test_model_choices_are_checked(self):
        a = notes.add(self.co, "log:social", "Lesson A.", source="run t-1", who="social")
        b = notes.add(self.co, "log:social", "Lesson B.", source="run t-2", who="social")
        c = notes.add(self.co, "log:finance", "Lesson C.", source="run t-3", who="finance")
        d = notes.add(self.co, "log:finance", "Lesson D.", source="run t-4", who="finance")
        queue(self.company, {"promote": [{"ids": [a, b], "to": "short:finance"}, {"ids": [a, "n-00000000"], "to": "shared"},
                                         {"ids": [c, d], "to": "skill:no-such"}, {"ids": [c, d], "to": "../../x"},
                                         {"ids": [a, b], "to": "shared"}, {"ids": "n-1", "to": "shared"}]})
        report = promote.run(self.co)
        self.assertEqual(sum(line.startswith("refused") for line in report), 6)
        self.assertFalse(notes.path_of(self.co, "shared").exists())
        self.assertNotIn("[promoted", self.file("log:social"))

    def test_promote_to_a_skill_goes_through_the_skill_writer(self):
        a = notes.add(self.co, "log:social", "Posts name the shop.", source="run t-1", who="social")
        b = notes.add(self.co, "log:social", "Posts must name the shop.", source="run t-2", who="social")
        queue(self.company, {"promote": [{"ids": [a, b], "to": "skill:post-writer"}]})
        promote.run(self.co)
        self.assertIn("Posts name the shop.", self.file("skill:post-writer"))
        backups = [json.loads(line) for line in
                   (self.company / "state" / "skill-backups" / "index.jsonl").read_text().splitlines()]
        self.assertEqual([(b["skill"], b["file"]) for b in backups], [("post-writer", "NOTES.md")])

    def test_no_notes_means_no_model_call(self):
        self.assertEqual(promote.run(self.co), ["no notes to sort this week"])
        self.assertEqual(prompts(self.company), [])
