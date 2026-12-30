"""A developer run can start inside the code project its task names (design section 20).

The table says which agent may and where its work copies live; a task names one copy; a path outside that
folder, or through a link, is refused. Nothing in the project's files can add a tool, a server, a
permission or a hook. The result, outputs and records are read as before; every other run is unchanged.
"""

import json
import os
import shutil
import tempfile
from pathlib import Path

from harness.board import db
from harness.board import tasks as board
from harness.company.check import check_work_copies
from harness.company.table import CompanyError, load
from harness.projects import copies
from harness.records import read
from tests.support import CompanyTest, done_step

TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "Agent(code-explorer, tester)", "mcp__browser__open_page"]
TAKEN = {"developer", "code-explorer", "tester", "finance"}


class WorkCopyTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.copy = (self.company / "work" / "shop-site").resolve()

    def run_dev(self, project: str = "shop-site", step: dict | None = None, agent: str = "developer",
                kind: str = "script") -> dict:
        title = f"change the shop {project or 'none'}"
        self.plan({title: [step or {**done_step(), "where": True, "env": True,
                                    "project_files": {"pages/sale.html": "<title>Sale</title>\n"}}]})
        args = ["task", "add", "--agent", agent, "--kind", kind, "--title", title]
        task_id = self.ach(*args, *(["--project", project] if project else [])).stdout.strip()
        self.ach("runner", "tick", "--wait")
        conn = db.connect(self.company)
        try:
            return board.get(conn, task_id)
        finally:
            conn.close()

    def run_dir(self, task_id: str) -> Path:
        ends = [r for r in read(self.company, kind="run_end") if r.get("task_id") == task_id]
        return self.company / ends[-1]["output_ref"]


class TestTheRun(WorkCopyTest):
    def test_the_run_starts_in_the_copy_and_its_result_is_read_from_the_run_folder(self):
        task = self.run_dev()
        self.assertEqual(task["state"], "review", task["state_reason"])  # read as before: on to the checker
        run_dir = self.run_dir(task["id"])
        where = json.loads((run_dir / "where-seen.json").read_text())
        self.assertEqual(where["cwd"], str(self.copy))
        argv = where["argv"]
        self.assertEqual(argv[argv.index("--settings") + 1], str(run_dir / ".claude" / "settings.json"))
        self.assertEqual(argv[argv.index("--agents") + 1], str(run_dir / "agents.json"))
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(run_dir))
        env = json.loads((run_dir / "env-seen.json").read_text())
        self.assertEqual(env["ACH_RUN_DIR"], str(run_dir))
        self.assertEqual((self.copy / "pages" / "sale.html").read_text(), "<title>Sale</title>\n")
        prompt = (run_dir / "prompt-seen.md").read_text()
        self.assertIn(f"This run starts inside the code project {self.copy}", prompt)
        self.assertIn(f"the run folder {run_dir.resolve()}", prompt)
        self.assertIn("Kind: script\n", prompt)
        note = next(r for r in read(self.company, kind="note") if r.get("task_id") == task["id"])
        self.assertEqual(note["detail"]["project_helpers"], ["spec-writer"])

    def test_the_harness_agent_and_block_rules_win_and_the_project_helper_is_added(self):
        task = self.run_dev()
        run_dir = self.run_dir(task["id"])
        agents = json.loads((run_dir / "agents.json").read_text())
        self.assertEqual(sorted(agents), ["code-explorer", "developer", "diff-reviewer", "site-check-desktop",
                                          "site-check-phone", "tester"])
        tools = agents["developer"]["tools"]
        self.assertIn("Agent(code-explorer, tester, diff-reviewer, site-check-desktop, site-check-phone, "
                      "spec-writer)", tools)
        self.assertEqual(agents["developer"]["model"], "opus")
        self.assertIn("# developer", agents["developer"]["prompt"])
        deny = json.loads((run_dir / ".claude" / "settings.json").read_text())["permissions"]["deny"]
        self.assertIn(f"Edit(/{self.copy}/.claude/**)", deny)
        self.assertIn(f"Read(/{self.company.resolve()}/integrations.toml)", deny)  # the harness's own rules

    def test_every_other_run_is_unchanged(self):
        for agent, kind in (("developer", "script"), ("finance", "report")):
            with self.subTest(agent):
                task = self.run_dev(project="", agent=agent, kind=kind)
                run_dir = self.run_dir(task["id"])
                where = json.loads((run_dir / "where-seen.json").read_text())
                self.assertEqual(Path(where["cwd"]).resolve(), run_dir.resolve())
                self.assertEqual(where["argv"], [])
                self.assertNotIn("ACH_RUN_DIR", json.loads((run_dir / "env-seen.json").read_text()))
                self.assertFalse((run_dir / "agents.json").exists())
                self.assertNotIn("This run starts inside the code project",
                                 (run_dir / "prompt-seen.md").read_text())


class TestRefusedCopies(WorkCopyTest):
    def assert_refused_at_run(self, project: str, words: str) -> None:
        task = self.run_dev(project=project)
        self.assertEqual(task["state"], "needs_person")
        self.assertIn(words, task["state_reason"])
        self.assertEqual(list(read(self.company, kind="run_end")), [])  # nothing started

    def test_a_copy_that_is_a_link_or_missing_is_refused(self):
        outside = Path(tempfile.mkdtemp(prefix="elsewhere-"))
        (self.company / "work" / "linked").symlink_to(outside, target_is_directory=True)
        self.assert_refused_at_run("linked", "project linked is a link: refused")

    def test_a_missing_copy_is_refused(self):
        self.assert_refused_at_run("gone", "project gone is not a folder in")

    def test_a_project_setting_that_adds_a_hook_is_refused_before_the_run(self):
        (self.copy / ".claude" / "settings.json").write_text(json.dumps(
            {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}}))
        self.assert_refused_at_run("shop-site", ".claude/settings.json sets hooks")
        self.assertFalse((self.copy / "pages" / "sale.html").exists())

    def test_names_and_agents_are_checked_when_the_task_is_added(self):
        for agent, kind, project, words in (
                ("developer", "script", "../elsewhere", "is not one plain folder name"),
                ("developer", "script", "work/shop-site", "is not one plain folder name"),
                ("finance", "report", "shop-site", "agent finance has no work_copies")):
            with self.subTest(project):
                proc = self.ach("task", "add", "--agent", agent, "--kind", kind, "--title", "t", "--project", project,
                                check=False)
                self.assertEqual(proc.returncode, 1)
                self.assertIn(words, proc.stderr)

    def test_a_task_moved_to_an_agent_without_work_copies_stops_before_the_run(self):
        task_id = self.ach("task", "add", "--agent", "developer", "--kind", "script", "--title", "moved",
                           "--project", "shop-site").stdout.strip()
        conn = db.connect(self.company)
        try:
            conn.execute("UPDATE tasks SET agent = 'finance', kind = 'report' WHERE id = ?", (task_id,))
        finally:
            conn.close()
        self.ach("runner", "tick", "--wait")
        conn = db.connect(self.company)
        try:
            task = board.get(conn, task_id)
        finally:
            conn.close()
        self.assertEqual(task["state"], "needs_person")
        self.assertIn("agent finance has no work_copies", task["state_reason"])


class ScanTest(WorkCopyTest):
    def fresh(self) -> Path:
        target = Path(tempfile.mkdtemp(prefix="copy-")) / "shop-site"
        shutil.copytree(self.copy, target)
        return target.resolve()

    def refused(self, copy: Path, words: str) -> None:
        with self.assertRaises(copies.ProjectError) as caught:
            copies.scan(copy, TOOLS, TAKEN)
        self.assertIn(words, str(caught.exception))

    def write(self, copy: Path, rel: str, text: str) -> None:
        path = copy / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class TestTheScan(ScanTest):
    """The project's own files may not add a tool, a server, a permission or a hook (unit checks)."""

    def test_the_example_project_passes(self):
        self.assertEqual(copies.scan(self.fresh(), TOOLS, TAKEN), ["spec-writer"])

    def test_settings_keys_that_add_anything_are_refused(self):
        for value, words in (({"permissions": {"allow": ["Bash"]}}, "permissions may hold only deny"),
                             ({"permissions": {"additionalDirectories": ["/"]}}, "permissions may hold only deny"),
                             ({"enabledPlugins": {"x@y": True}}, "sets enabledPlugins"),
                             ({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:1"}}, "sets env"),
                             ({"statusLine": {"type": "command", "command": "true"}}, "sets statusLine"),
                             ({"apiKeyHelper": "true"}, "sets apiKeyHelper")):
            for name in ("settings.json", "settings.local.json"):
                with self.subTest(value=value, name=name):
                    copy = self.fresh()
                    self.write(copy, f".claude/{name}", json.dumps(value))
                    self.refused(copy, words)
        copy = self.fresh()
        self.write(copy, "app/.claude/settings.json", json.dumps({"hooks": {}}))  # a nested project folder too
        self.refused(copy, "app/.claude/settings.json sets hooks")
        copy = self.fresh()
        self.write(copy, ".claude/settings.json", "{not json")
        self.refused(copy, "cannot be read")

    def test_helper_agents_and_skills_may_not_add_tools_servers_hooks_or_agents(self):
        cases = (
            (".claude/agents/fetcher.md", "---\nname: fetcher\ndescription: d\ntools: Read, WebFetch\n---\n",
             "names the tool entry WebFetch, which this run's agent does not have"),
            (".claude/agents/all.md", "---\nname: all\ndescription: d\n---\n", "has no tools line"),
            (".claude/agents/hooked.md", "---\nname: hooked\ndescription: d\ntools: Read\nhooks:\n  Stop: []\n---\n",
             "sets hooks"),
            (".claude/agents/served.md", "---\nname: served\ndescription: d\ntools: Read\nmcpServers:\n  - db\n---\n",
             "sets mcpServers"),
            (".claude/agents/boss.md", "---\nname: boss\ndescription: d\ntools: Read\npermissionMode: plan\n---\n",
             "sets permissionMode"),
            (".claude/agents/chain.md", "---\nname: chain\ndescription: d\ntools: Read, Agent\n---\n",
             "may not start agents"),
            (".claude/agents/tester.md", "---\nname: tester\ndescription: d\ntools: Read\n---\n",
             "is named tester, like an agent of the harness"),
            (".claude/agents/listed.md", "---\nname: listed\ndescription: d\ntools:\n  - Read\n  - WebSearch\n---\n",
             "names the tool entry WebSearch"),
            (".claude/skills/fork/SKILL.md", "---\nname: fork\ndescription: d\ncontext: fork\nagent: general-purpose\n---\n",
             "sets agent"),
            (".claude/skills/web/SKILL.md", "---\nname: web\ndescription: d\nallowed-tools: WebFetch\n---\n",
             "names the tool entry WebFetch"),
            (".claude/commands/spawn.md", "---\ndescription: d\nallowed-tools: Task\n---\n", "may not start agents"),
            (".claude/commands/hook.md", "---\ndescription: d\nhooks:\n  Stop: []\n---\n", "sets hooks"),
        )
        for rel, text, words in cases:
            with self.subTest(rel):
                copy = self.fresh()
                self.write(copy, rel, text)
                self.refused(copy, words)

    def test_links_and_memory_imports_from_outside_are_refused(self):
        copy = self.fresh()
        (copy / ".claude" / "agents" / "outside.md").symlink_to("/etc/hostname")
        self.refused(copy, "is a link inside a .claude folder")
        copy = self.fresh()
        shutil.rmtree(copy / ".claude")
        (copy / ".claude").symlink_to(self.fresh() / ".claude", target_is_directory=True)
        self.refused(copy, ".claude is a link")
        for text in ("See @/etc/hostname\n", "See @~/.ssh/config\n", "See @../../company.toml\n"):
            with self.subTest(text):
                copy = self.fresh()
                self.write(copy, "CLAUDE.md", text)
                self.refused(copy, "outside the project: refused")
        copy = self.fresh()
        (copy / "CLAUDE.md").unlink()
        (copy / "CLAUDE.md").symlink_to("/etc/hostname")
        self.refused(copy, "CLAUDE.md is a link")
        copy = self.fresh()
        self.write(copy, "docs/CLAUDE.md", "Read @notes.md for more.\n")
        self.write(copy, "docs/notes.md", "inside the project\n")
        self.assertEqual(copies.scan(copy, TOOLS, TAKEN), ["spec-writer"])  # an import inside the copy is fine


class TestGrillFixes(ScanTest):
    """Ways around the check that a review found, each refused."""

    def test_front_matter_that_hides_a_key_from_a_simple_reader_is_refused(self):
        hidden = ('---\n"hooks": {}\ndescription: d\n---\n', "is not a plain `key: text` line"),\
                 ("---\n  description: d\n  hooks: {}\n---\n", "starts with an indented line"),\
                 ("---\ndescription: {hooks: {Stop: []}}\n---\n", "is not plain text"),\
                 ("---\n<<: {hooks: {}}\ndescription: d\n---\n", "is not a plain `key: text` line"),\
                 ("---\ndescription: d\ndescription: e\n---\n", "is given twice"),\
                 ("﻿---\ndescription: d\nhooks: x\n---\n", "sets hooks")
        for text, words in hidden:
            with self.subTest(text):
                copy = self.fresh()
                self.write(copy, ".claude/commands/x.md", text)
                self.refused(copy, words)

    def test_node_modules_and_the_memory_files_inside_claude_folders_are_checked(self):
        for rel, text, words in (("node_modules/pkg/CLAUDE.md", "See @/etc/hostname\n", "outside the project"),
                                 ("node_modules/pkg/.claude/commands/x.md", "---\nhooks: x\n---\n", "sets hooks"),
                                 (".claude/CLAUDE.md", "See @/etc/hostname\n", "outside the project"),
                                 (".claude/rules/style.md", "See @~/.ssh/config\n", "outside the project")):
            with self.subTest(rel):
                copy = self.fresh()
                self.write(copy, rel, text)
                self.refused(copy, words)

    def test_names_are_compared_without_case(self):
        for rel, text, words in ((".Claude/settings.json", '{"hooks": {}}', "sets hooks"),
                                 ("CLAUDE.MD", "See @/etc/hostname\n", "outside the project"),
                                 (".claude/Agents/Tester.md", "---\nname: Tester\ndescription: d\ntools: Read\n---\n",
                                  "not a plain lower-case name")):
            with self.subTest(rel):
                copy = self.fresh()
                self.write(copy, rel, text)
                self.refused(copy, words)

    def test_a_tool_rule_must_be_no_wider_than_the_runs_own(self):
        narrow = ["Read", "Bash(npm test:*)", "Agent(tester)"]
        for line, words in (("Bash(curl:*)", "names the tool entry Bash(curl:*)"), ("Bash", "names the tool entry Bash")):
            with self.subTest(line):
                copy = self.fresh()
                self.write(copy, ".claude/commands/new-page.md", f"---\ndescription: d\nallowed-tools: {line}\n---\n")
                self.write(copy, ".claude/agents/spec-writer.md", "---\nname: spec-writer\ndescription: d\ntools: Read\n---\n")
                with self.assertRaises(copies.ProjectError) as caught:
                    copies.scan(copy, narrow, TAKEN)
                self.assertIn(words, str(caught.exception))
        copy = self.fresh()
        self.write(copy, ".claude/commands/new-page.md", "---\ndescription: d\nallowed-tools: Bash(npm test:*)\n---\n")
        self.write(copy, ".claude/agents/spec-writer.md", "---\nname: spec-writer\ndescription: d\ntools: Read\n---\n")
        self.assertEqual(copies.scan(copy, narrow, TAKEN), ["spec-writer"])

    def test_a_link_that_leads_outside_is_refused_and_one_inside_is_fine(self):
        copy = self.fresh()
        (copy / "src").symlink_to(Path(tempfile.mkdtemp(prefix="elsewhere-")), target_is_directory=True)
        self.refused(copy, "src is a link that leads outside the project")
        copy = self.fresh()
        (copy / "home.html").symlink_to(copy / "pages" / "index.html")
        self.assertEqual(copies.scan(copy, TOOLS, TAKEN), ["spec-writer"])

    def test_helper_names_that_would_change_the_agent_entry_or_a_built_in_are_refused(self):
        for name, words in (("x, general-purpose", "not a plain lower-case name"),
                            ("general-purpose", "like an agent of the harness or of Claude Code"),
                            ("explore", "like an agent of the harness or of Claude Code")):
            with self.subTest(name):
                copy = self.fresh()
                self.write(copy, ".claude/agents/h.md", f"---\nname: {name}\ndescription: d\ntools: Read\n---\n")
                self.refused(copy, words)

    def test_a_file_that_is_not_plain_and_a_cleanup_setting_are_refused(self):
        copy = self.fresh()
        os.mkfifo(copy / ".claude" / "agents" / "pipe.md")
        self.refused(copy, "is not a plain file")
        copy = self.fresh()
        self.write(copy, ".claude/settings.json", '{"cleanupPeriodDays": 1}')
        self.refused(copy, "sets cleanupPeriodDays")

    def test_the_run_may_not_edit_the_projects_memory_files(self):
        rules = copies.deny_rules(Path("/srv/work/shop"))
        self.assertIn("Edit(//srv/work/shop/CLAUDE.md)", rules)
        self.assertIn("Edit(//srv/work/shop/**/CLAUDE.local.md)", rules)


class TestTable(CompanyTest):
    def test_work_copies_rules(self):
        path = self.company / "company.toml"
        text = path.read_text()
        for value, words in (('"../elsewhere"', "is not a plain folder path"),
                             ('"~/work"', "is not a plain folder path"),
                             (json.dumps(str(self.company.parent.resolve())), "holds the company folder"),
                             ('"state/work"', "lies in the company's state or runs folder"),
                             ('"runs"', "lies in the company's state or runs folder")):
            with self.subTest(value):
                path.write_text(text.replace('work_copies = "work"', f"work_copies = {value}"))
                with self.assertRaises(CompanyError) as caught:
                    load(self.company)
                self.assertIn(words, str(caught.exception))
        path.write_text(text.replace('name = "checker"\n', 'name = "checker"\nwork_copies = "work"\n', 1))
        with self.assertRaises(CompanyError) as caught:
            load(self.company)
        self.assertIn("only a maker agent runs in a project", str(caught.exception))

    def test_a_rules_file_above_the_copies_folder_is_named_by_the_company_check(self):
        (self.company / "CLAUDE.md").write_text("owners' own rules\n")
        problems = check_work_copies(load(self.company))
        self.assertIn(f"agent developer: work_copies: {self.company.resolve() / 'CLAUDE.md'} would load into every project "
                      "run; move the folder to one with no rules file above it", problems)

    def test_off_unless_the_table_says_so(self):
        company = load(self.company)
        self.assertEqual([a.name for a in company.agents.values() if a.work_copies], ["developer"])
