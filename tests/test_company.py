"""The company table loader: the example loads; bad tables are refused with a reason."""

import json
import re
import tempfile
import time
import tomllib
import unittest
from pathlib import Path

from harness.company import check
from harness.company.table import CompanyError, load
from harness.generator import build
from tests.support import EXAMPLE, ROOT, copy_example


class TestCompanyTable(unittest.TestCase):
    def setUp(self):
        self.company = copy_example()
        self.toml = self.company / "company.toml"

    def edit(self, old, new):
        text = self.toml.read_text()
        self.assertIn(old, text)
        self.toml.write_text(text.replace(old, new, 1))

    def test_example_loads(self):
        company = load(EXAMPLE)
        self.assertEqual(len(company.agents), 8)
        self.assertEqual(company.agents["marketing-lead"].leads, ("content-writer", "social"))
        self.assertEqual(company.agents["checker"].lead, "owner-session")

    def test_agent_name_that_leaves_the_folder_is_refused(self):
        self.edit('name = "ops"', 'name = "../../ops"')
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_kind_without_publishes_is_refused(self):
        self.edit('{ name = "report", publishes = false }', '{ name = "report" }')
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_unknown_placeholder_in_agent_command_is_refused(self):
        self.edit('"{agent}", "--mcp-config"', '"{agnet}", "--mcp-config"')
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_true_is_not_a_number(self):
        self.edit("stuck_after_hours = 6", "stuck_after_hours = true")
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_owner_that_is_not_a_table_is_refused(self):
        self.edit('{ name = "tom", chat_users = ["tom"] },', '"tom",')
        with self.assertRaises(CompanyError):
            load(self.company)


class TestHomesAndJobs(unittest.TestCase):
    def setUp(self):
        self.company = copy_example()

    def problems(self):
        return check.check(self.company, runs_dir=False)

    def edit_json(self, name, change):
        path = self.company / name
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))

    def test_example_is_clean(self):
        self.assertEqual(self.problems(), [])

    def test_two_homes_for_one_rule_is_refused(self):
        self.edit_json("homes/rules.json", lambda d: d.append(dict(d[0], home="ops")))
        self.assertIn("more than one home", self.problems()[0])

    def test_unknown_home_is_refused(self):
        self.edit_json("homes/rules.json", lambda d: d[0].update(home="lead:nobody"))
        self.assertIn("unknown lead", self.problems()[0])

    def test_lead_owner_session_home_is_refused(self):
        self.edit_json("homes/rules.json", lambda d: d[0].update(home="lead:owner-session"))
        self.assertIn("lead:owner-session", self.problems()[0])

    def test_skill_missing_from_index_is_refused(self):
        self.edit_json("skills-index.json", lambda d: d.pop(0))
        self.assertIn("not in skills-index.json", self.problems()[0])

    def test_indexed_skill_without_home_is_refused(self):
        self.edit_json("homes/skills.json", lambda d: d.pop(0))
        self.assertIn("no home", self.problems()[0])

    def test_every_example_job_command_exists(self):
        jobs = check.load_jobs(load(self.company))
        self.assertEqual(len(jobs), 19)  # 17, the daily trust score and the approver pass
        (self.company / "scripts" / "stock-sync.sh").unlink()
        self.assertTrue(any("scripts/stock-sync.sh" in p for p in self.problems()))

    def test_the_blank_and_example_jobs_files_hold_every_harness_job(self):
        """Skill drafts and the notes archive are scheduled, and a new company gets
        every harness job from the blank file, so it only sets times."""
        from harness.cli import build_parser

        blank = ROOT / "examples" / "blank" / "jobs.toml"
        harness_jobs = {
            name: {(j["name"], j["cmd"]) for j in tomllib.loads(path.read_text())["job"]
                   if j["cmd"].startswith("harness/bin/ach ")}
            for name, path in (("blank", blank), ("example", self.company / "jobs.toml"))}
        self.assertEqual(harness_jobs["blank"], harness_jobs["example"])
        commands = {cmd for _, cmd in harness_jobs["blank"]}
        self.assertIn("harness/bin/ach skills drafts", commands)
        self.assertIn("harness/bin/ach notes archive --days 90", commands)
        self.assertIn("harness/bin/ach scores trust", commands)
        parser, _ = build_parser()
        for cmd in commands:
            parser.parse_args(cmd.split()[1:])  # every job command is a real command line

    def test_job_owner_must_be_an_agent_or_project(self):
        path = self.company / "jobs.toml"
        path.write_text(path.read_text().replace('owner = "finance"', 'owner = "accounts"'))
        self.assertTrue(any("owner must be" in p for p in self.problems()))

    def test_runs_folder_under_a_rules_file_is_refused(self):
        (self.company / "CLAUDE.md").write_text("# owners' own rules\n")
        found = check.check(self.company, runs_dir=True)
        self.assertTrue(any("would load into every run" in p for p in found))
        outside = Path(tempfile.mkdtemp()) / "agent-runs"
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('runs_dir = "runs"', f'runs_dir = "{outside}"'))
        found = check.check(self.company, runs_dir=True)
        # The example's work copies folder is still inside the company folder: only its own line names it.
        self.assertFalse(any(str(self.company) in p for p in found if p.startswith("runs_dir")))

    def test_a_runs_folder_problem_names_the_exact_line_that_fixes_it(self):
        (self.company / "CLAUDE.md").write_text("# owners' own rules\n")
        found = check.check(self.company, runs_dir=True)
        [fix] = [p for p in found if "fix it with this line under [company]" in p]
        suggested = Path(re.search(r'runs_dir = "([^"]+)"', fix).group(1))
        self.assertFalse(suggested.is_relative_to(self.company))
        self.assertEqual(check.rules_above(suggested), [])
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('runs_dir = "runs"', f'runs_dir = "{suggested}"'))
        self.assertEqual([p for p in check.check(self.company, runs_dir=True) if p.startswith("runs_dir")], [])


class TestSize(unittest.TestCase):
    def test_large_company_checks_and_generates_in_seconds(self):
        root = Path(tempfile.mkdtemp()) / "big"
        (root / "roles").mkdir(parents=True)
        agents = ["checker"] + [f"agent-{n}" for n in range(1, 12)]
        table = ['[company]\nname = "Big Example"\nowners = [{ name = "owner", chat_users = ["owner"] }]\n',
                 '[[lead]]\nname = "ops-lead"\nchat_users = ["owner"]\n']
        for name in agents:
            table.append(f'[[agent]]\nname = "{name}"\nlead = "ops-lead"\ndescription = "Does work."\n'
                         f'model = "sonnet"\ntools = []\nchecks = ["file-nonempty"]\n'
                         f'default_check = "file-nonempty"\nkinds = [{{ name = "work", publishes = false }}, '
                         f'{{ name = "job-failure", publishes = false }}]\n')
            (root / "roles" / f"{name}.md").write_text(f"# {name}\n")
        (root / "company.toml").write_text("\n".join(table))
        index, skill_homes, rules, jobs = [], [], [], []
        for n in range(320):
            folder = root / "skills" / f"skill-{n}"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("x\n")
            index.append({"skill": f"skill-{n}", "place": "company", "path": f"skills/skill-{n}/SKILL.md",
                          "desc": "use it", "plan_owner": agents[n % 12]})
            skill_homes.append({"id": f"skill-{n}", "home": agents[n % 12], "kind": "reference", "hard": False,
                                "one_line": "a skill", "confidence": 0.5})
        for n in range(800):
            home = ("shared", "lead:ops-lead", agents[n % 12])[n % 3]
            rules.append({"id": f"rule-{n}", "home": home, "kind": "rule", "hard": n % 2 == 0,
                          "one_line": f"rule number {n}", "confidence": 0.5})
        (root / "homes").mkdir()
        (root / "skills-index.json").write_text(json.dumps(index))
        (root / "homes" / "skills.json").write_text(json.dumps(skill_homes))
        (root / "homes" / "rules.json").write_text(json.dumps(rules))
        (root / "scripts").mkdir()
        (root / "scripts" / "job.sh").write_text("#!/bin/sh\n")
        for n in range(70):
            jobs.append(f'[[job]]\nname = "job-{n}"\nowner = "{agents[n % 12]}"\ndesc = "a job"\ncron = "0 1 * * *"\n'
                        f'cmd = "scripts/job.sh"\nmanaged = true\ncriticality = "low"\ntimeout = 60\n'
                        f'catchup = false\nautofix = "off"\n')
        (root / "jobs.toml").write_text("\n".join(jobs))
        started = time.monotonic()
        self.assertEqual(check.check(root, runs_dir=False), [])
        files = build.build(load(root))
        self.assertEqual(len(files), 12 * 5)
        self.assertLess(time.monotonic() - started, 10)


if __name__ == "__main__":
    unittest.main()
