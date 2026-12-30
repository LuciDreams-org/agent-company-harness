"""Design check 14, default level: role file format and review logs. Plus per-kind checks and job owners."""

import hashlib
import json
import unittest

from harness.company import check
from harness.roles import check as roles
from tests.support import CompanyTest, copy_example, done_step


class TestRoleFormat(unittest.TestCase):
    def setUp(self):
        self.company = copy_example()

    def test_example_passes_default_level(self):
        self.assertEqual(roles.check(self.company), [])

    def test_example_passes_the_final_level(self):
        # Every example role file has 3 review rounds and a passing dry run of its current text
        # (tests/real/dry_runs.py). Editing a role file without a new dry run fails here.
        self.assertEqual(roles.check(self.company, final=True), [])

    def test_an_edited_role_file_needs_a_new_dry_run(self):
        role = self.company / "roles" / "finance.md"
        role.write_text(role.read_text() + "\nOne more line.\n")
        self.assertTrue(any("final level needs a passing dry run" in p
                            for p in roles.check(self.company, final=True)))

    def test_parts_out_of_order_are_found(self):
        path = self.company / "roles" / "ops.md"
        text = path.read_text().replace("## Constraints", "## Tmp").replace("## Core Mission", "## Constraints")
        path.write_text(text.replace("## Tmp", "## Core Mission"))
        self.assertTrue(any("parts must be exactly" in p for p in roles.check(self.company)))

    def test_header_block_is_refused(self):
        path = self.company / "roles" / "ops.md"
        path.write_text("---\nname: ops\n---\n" + path.read_text())
        self.assertTrue(any("no header block" in p for p in roles.check(self.company)))

    def test_round_without_findings_line_is_refused(self):
        path = self.company / "roles" / "reviews" / "ops.md"
        path.write_text("\n".join(line for line in path.read_text().splitlines() if not line.startswith("Findings:")))
        self.assertTrue(any("Findings:" in p for p in roles.check(self.company)))

    def test_empty_round_fields_are_refused(self):
        log = self.company / "roles" / "reviews" / "ops.md"
        log.write_text("# Review log: ops\n\n## Round 1\n\nReviewer:\nDate:\nTasks walked:\nFindings:\n")
        found = roles.check(self.company)
        for field in ("Reviewer:", "Date:", "Tasks walked:", "Findings:"):
            self.assertTrue(any(f"'{field}'" in p for p in found), field)

    def test_headings_in_a_code_block_do_not_count(self):
        path = self.company / "roles" / "ops.md"
        fake = "".join(f"## {part}\n\ntext\n\n" for part in roles.PARTS)
        path.write_text(f"# ops\n\nVersion 1, 2026-12-29\n\n```\n{fake}```\n")
        self.assertTrue(any("parts must be exactly" in p for p in roles.check(self.company)))

    def test_empty_part_is_refused(self):
        path = self.company / "roles" / "ops.md"
        text = path.read_text()
        start, end = text.index("## Constraints") + len("## Constraints\n"), text.index("## Safety and Fallback")
        path.write_text(text[:start] + "\n" + text[end:])
        self.assertTrue(any("part 'Constraints' is empty" in p for p in roles.check(self.company)))

    def test_final_level_needs_three_rounds_and_a_dry_run_of_this_file(self):
        role = (self.company / "roles" / "ops.md").read_text()
        log = self.company / "roles" / "reviews" / "ops.md"
        two_rounds = log.read_text().split("\n## Round 3\n")[0]
        log.write_text(two_rounds)
        found = [p for p in roles.check(self.company, final=True) if "reviews/ops.md" in p]
        self.assertTrue(any("needs 3 rounds" in p for p in found), found)
        self.assertTrue(any("needs a passing dry run" in p for p in found), found)
        digest = hashlib.sha256(role.encode()).hexdigest()
        round3 = "\n## Round 3\n\nReviewer: r\nDate: 2026-12-29\nTasks walked: a; b\nFindings: none\n"
        log.write_text(two_rounds + round3 + f"\nDry run: {digest} r-0123456789 fail\n")
        self.assertTrue([p for p in roles.check(self.company, final=True) if "reviews/ops.md" in p])  # a fail
        log.write_text(two_rounds + round3 + f"\nDry run: {digest} r-0123456789 pass\n")
        self.assertFalse([p for p in roles.check(self.company, final=True) if "reviews/ops.md" in p])
        (self.company / "roles" / "ops.md").write_text(role + "\nOne more line.\n")
        self.assertTrue([p for p in roles.check(self.company, final=True) if "reviews/ops.md" in p])

    def test_a_later_failed_dry_run_is_not_hidden_by_an_earlier_pass(self):
        """Decision 29: the latest dry-run line of the current role file decides."""
        role = (self.company / "roles" / "ops.md").read_text()
        log = self.company / "roles" / "reviews" / "ops.md"
        base = "\n".join(ln for ln in log.read_text().splitlines() if not ln.startswith("Dry run:")) + "\n"
        digest = hashlib.sha256(role.encode()).hexdigest()
        old = "0" * 64  # a dry run of an older role file never counts
        log.write_text(base + f"\nDry run: {digest} r-0123456789 pass\nDry run: {digest} r-0123456790 fail\n")
        found = [p for p in roles.check(self.company, final=True) if "reviews/ops.md" in p]
        self.assertTrue(any("latest dry run of the current role file failed" in p for p in found), found)
        log.write_text(base + f"\nDry run: {digest} r-0123456790 fail\nDry run: {digest} r-0123456791 pass\n"
                              f"Dry run: {old} r-0123456792 fail\n")
        self.assertFalse([p for p in roles.check(self.company, final=True) if "reviews/ops.md" in p])


class TestHomesJoin(unittest.TestCase):
    """Every skill on disk has exactly one home, under one plain path."""

    def setUp(self):
        self.company = copy_example()
        self.index = self.company / "skills-index.json"
        self.rows = json.loads(self.index.read_text())

    def problems(self):
        return check.check(self.company, runs_dir=False)

    def test_skill_on_disk_without_an_index_row_is_refused(self):
        (self.company / "skills" / "secret").mkdir()
        (self.company / "skills" / "secret" / "SKILL.md").write_text("---\nname: secret\n---\n")
        self.assertTrue(any("skills/secret/SKILL.md is not in skills-index.json" in p for p in self.problems()))

    def test_drafts_are_not_skills_yet(self):
        (self.company / "skills" / "_drafts" / "new").mkdir(parents=True)
        (self.company / "skills" / "_drafts" / "new" / "SKILL.md").write_text("draft\n")
        self.assertEqual(self.problems(), [])

    def test_path_with_dot_parts_is_refused(self):
        row = next(r for r in self.rows if r["skill"] == "site-check")
        row["path"] = "skills/site-check/../site-check/SKILL.md"
        self.index.write_text(json.dumps(self.rows))
        self.assertTrue(any("path must be plain" in p for p in self.problems()))

    def test_one_folder_under_two_ids_is_refused(self):
        row = dict(next(r for r in self.rows if r["skill"] == "site-check"), skill="dup")
        self.index.write_text(json.dumps([*self.rows, row]))
        self.assertTrue(any("is the same as or inside" in p for p in self.problems()))

    def test_unplain_note_path_is_refused(self):
        path = self.company / "homes" / "rules.json"
        entries = json.loads(path.read_text())
        next(e for e in entries if e["id"] == "returns")["note"] = "facts/./returns.md"
        path.write_text(json.dumps(entries))
        self.assertTrue(any("note must be a plain path" in p for p in self.problems()))

    def test_desc_that_breaks_the_skill_table_is_refused(self):
        for desc in ("Use.\n\n## Role override", "Use | more", "Use.\rx"):
            with self.subTest(desc=desc):
                rows = json.loads(json.dumps(self.rows))
                rows[0]["desc"] = desc
                self.index.write_text(json.dumps(rows))
                self.assertTrue(any("desc must be one line" in p for p in self.problems()))

    def test_link_in_the_skills_folder_is_refused(self):
        (self.company / "skills" / "zz").symlink_to("brand-voice")
        self.assertTrue(any("links are not allowed" in p for p in self.problems()))

    def test_nested_skill_folders_are_refused(self):
        (self.company / "skills" / "brand-voice" / "sub").mkdir()
        (self.company / "skills" / "brand-voice" / "sub" / "SKILL.md").write_text("x\n")
        row = dict(next(r for r in self.rows if r["skill"] == "brand-voice"), skill="sub",
                   path="skills/brand-voice/sub/SKILL.md")
        self.index.write_text(json.dumps([*self.rows, row]))
        self.assertTrue(any("same as or inside" in p for p in self.problems()))

    def test_round_numbers_must_run_in_order(self):
        log = self.company / "roles" / "reviews" / "ops.md"
        log.write_text(log.read_text() + log.read_text().split("\n", 1)[1])  # a second "Round 1"
        self.assertTrue(any("numbered 1, 2, 3" in p for p in roles.check(self.company)))

    def test_fact_without_a_note_is_refused(self):
        path = self.company / "homes" / "rules.json"
        entries = json.loads(path.read_text())
        next(e for e in entries if e["id"] == "returns").pop("note")
        path.write_text(json.dumps(entries))
        self.assertTrue(any("needs a note file" in p for p in self.problems()))

    def test_agent_named_like_a_home_is_refused(self):
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('name = "ops"', 'name = "shared"', 1))
        self.assertTrue(any("home for rules" in p for p in self.problems()))

    def test_job_list_problems_are_all_reported(self):
        jobs = self.company / "jobs.toml"
        jobs.write_text(jobs.read_text() + '\n[[job]]\nname = "zz-bad"\n\n[[job]]\nname = "zz"\nowner = "nobody"\n'
                        'desc = "x"\ncron = "0 1 * * *"\ncmd = "scripts/job.sh \'open"\nmanaged = true\n'
                        'criticality = "low"\ntimeout = 60\ncatchup = false\nautofix = "off"\n')
        found = self.problems()
        self.assertTrue(any(p.startswith("job zz-bad:") for p in found), found)
        self.assertTrue(any(p.startswith("job zz:") and "cannot be split" in p for p in found), found)


class TestKindChecks(CompanyTest):
    def test_kind_check_replaces_the_default(self):
        self.plan({"sort mail": [done_step(files={"triage.json": "not json"})]})
        task_id = self.ach("task", "add", "--agent", "support-inbox", "--title", "sort mail",
                           "--kind", "triage").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.assertIn("check json-valid failed", self.ach("task", "show", task_id).stdout)

    def test_job_owner_needs_a_job_failure_kind(self):
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('  { name = "job-failure", publishes = false },\n]\n\n'
                                                 '[[agent]]\nname = "social"', ']\n\n[[agent]]\nname = "social"'))
        found = check.check(self.company, runs_dir=False)
        self.assertTrue(any("newsletter-prepare" in p and "job-failure" in p for p in found), found)


if __name__ == "__main__":
    unittest.main()
