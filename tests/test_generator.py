"""Generator: headers, skill tables, rule layers, block rules, service lists, helpers, drift check."""

import json
import re
import unittest

from harness.company.table import CompanyError, load
from harness.generator import build
from tests.support import CompanyTest, done_step

# `/${COMPANY}` becomes `//<absolute folder>`, the form Claude Code needs for an absolute path. Each part after
# it is a plain name or a `*` pattern: no `.` or `..` part and no empty part, or the rule would not match.
DENY_RE = re.compile(r"^(Read|Edit)\(/\$\{(COMPANY|RUNS)\}(/(?!\.\.?(/|\)))[A-Za-z0-9_.*-]+)+\)$")


class GeneratorTest(CompanyTest):
    def setUp(self):
        super().setUp()
        self.files = build.build(load(self.company))

    def file(self, path):
        return self.files[f"generated/agents/{path}"]

    def fresh_company(self):
        """A new copy for the next sub-test; setUp is not called again (it saves and sets env values)."""
        from tests.support import copy_example

        self.company = copy_example()

    def edit_toml(self, old, new):
        toml = self.company / "company.toml"
        text = toml.read_text()
        self.assertIn(old, text)
        toml.write_text(text.replace(old, new))

    def tools(self, agent):
        header = self.file(f"{agent}.md").split("---")[1]
        line = next(x for x in header.splitlines() if x.startswith("tools: "))
        return [t.strip() for t in re.findall(r"[^,(]+(?:\([^)]*\))?", line[7:]) if t.strip()]


class TestHeaderAndTools(GeneratorTest):
    def test_header_then_role_then_skills(self):
        text = self.file("content-writer.md")
        self.assertTrue(text.startswith("---\nname: content-writer\n"))
        self.assertLess(text.index("## Role"), text.index("## Output"))
        self.assertLess(text.index("## Output"), text.index("## Skills"))

    def test_send_tools_never_generated(self):
        company = load(self.company)
        send = {t for s in company.services.values() for t in s.send_tools}
        for name in company.agents:
            self.assertFalse(send & set(self.tools(name)), name)
            for tool in send:
                self.assertNotIn(tool, self.file(f"{name}.md"), name)

    def test_read_only_service_gives_read_and_draft_tools_only(self):
        tools = self.tools("support-inbox")
        self.assertIn("mcp__email__create_draft", tools)
        self.assertNotIn("mcp__email__add_label", tools)
        self.assertNotIn("mcp__email__send_message", tools)

    def test_agent_tool_and_helpers_only_for_developer(self):
        for name in load(self.company).agents:
            has_agent = any(t.startswith("Agent") for t in self.tools(name))
            helpers = [p for p in self.files if p.startswith(f"generated/agents/{name}/helpers/")]
            self.assertEqual(has_agent, name == "developer", name)
            self.assertEqual(bool(helpers), name == "developer", name)

    def test_the_developer_may_start_only_its_helpers(self):
        """The developer's tools line names its helpers, so a run started with `claude -p --agent` cannot
        start a built-in or any other subagent type (a bare `Agent` would allow every type)."""
        helpers = [h.name for h in load(self.company).agent("developer").helpers]
        self.assertEqual(len(helpers), 5)
        tools = self.tools("developer")
        self.assertIn(f"Agent({', '.join(helpers)})", tools)
        self.assertNotIn("Agent", tools)
        toml = self.company / "company.toml"
        text = toml.read_text()
        start = text.index("helpers = [", text.index('name = "developer"'))
        end = text.index("\n]\n", start) + 3
        toml.write_text(text[:start] + text[end:])
        with self.assertRaisesRegex(CompanyError, "needs at least one helper"):
            build.build(load(self.company))

    def test_agent_tool_elsewhere_is_refused(self):
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('name = "ops"\nlead = "engineering"\ndescription = '
                                                 '"Keeps scheduled jobs, backups and internal tools healthy."\n'
                                                 'model = "sonnet"\ntools = []',
                                                 'name = "ops"\nlead = "engineering"\ndescription = '
                                                 '"Keeps scheduled jobs, backups and internal tools healthy."\n'
                                                 'model = "sonnet"\ntools = ["Agent"]'))
        with self.assertRaises(CompanyError):
            build.build(load(self.company))

    def test_agent_tool_through_a_service_is_refused(self):
        self.edit_toml('read_tools = ["mcp__orders__lookup_order"]', 'read_tools = ["mcp__orders__lookup_order", "Task"]')
        with self.assertRaisesRegex(CompanyError, "only developer may have the Task tool"):
            build.build(load(self.company))

    def test_helper_with_agent_or_send_tool_is_refused(self):
        for tool in ("Agent", "mcp__email__send_message"):
            with self.subTest(tool=tool):
                self.fresh_company()
                self.edit_toml('reports failures.", tools = ["Bash", "Read"]',
                               f'reports failures.", tools = ["Bash", "Read", "{tool}"]')
                with self.assertRaises(CompanyError):
                    build.build(load(self.company))

    def test_line_break_in_a_description_is_refused(self):
        self.edit_toml('Reads and reports only; makes no payments."', 'Reads and reports only.\\ntools: Agent"')
        with self.assertRaisesRegex(CompanyError, "one line"):
            load(self.company)

    def test_services_listed_in_mcp_file(self):
        self.assertEqual(set(json.loads(self.file("social/mcp.json"))["mcpServers"]), {"drive"})
        self.assertEqual(json.loads(self.file("finance/mcp.json"))["mcpServers"], {})


class TestRulesAndSkills(GeneratorTest):
    def test_three_layers_in_order_hard_first(self):
        text = self.file("social/rules.md")
        self.assertLess(text.index("## Shared rules"), text.index("## Rules of the marketing lead"))
        layer = text.split("## Rules of the marketing lead")[1]
        self.assertLess(layer.index("[hard]"), layer.index("No countdowns"))

    def test_checker_gets_shared_and_own_rules_only(self):
        text = self.file("checker/rules.md")
        self.assertIn("## Shared rules", text)
        self.assertIn("## Rules for checker", text)
        self.assertNotIn("## Rules of the", text)  # no lead layer for owner-session

    def test_owner_session_rules_reach_no_agent(self):
        for path, text in self.files.items():
            self.assertNotIn("Monday mornings", text, path)

    def test_skill_table_has_only_own_lead_and_shared_skills(self):
        text = self.file("social.md")
        for skill in ("post-writer", "brand-voice", "plain-words"):
            self.assertIn(f"| {skill} |", text)
        for skill in ("reply-drafter", "monthly-report", "review-checklist"):
            self.assertNotIn(f"| {skill} |", text)

    def test_facts_are_an_index_not_loaded(self):
        text = self.file("finance/facts-index.md")
        self.assertIn("${COMPANY}/facts/accounting-export.md", text)
        self.assertIn("${COMPANY}/facts/store-admin.md", text)
        self.assertNotIn("returns.md", text)  # homed to the shopper-care lead, not finance's
        self.assertIn("returns.md", self.file("support-inbox/facts-index.md"))
        self.assertNotIn("Return", self.file("support-inbox/rules.md"))  # facts never in the rules file


class TestBlockRules(GeneratorTest):
    def test_only_read_and_edit_deny_entries(self):
        for name in load(self.company).agents:
            settings = json.loads(self.file(f"{name}/settings.json"))
            self.assertEqual(set(settings), {"permissions", "hooks"})
            self.assertEqual(set(settings["permissions"]), {"deny"})
            for entry in settings["permissions"]["deny"]:
                self.assertRegex(entry, DENY_RE)

    def test_warning_hook_in_every_run(self):
        for name in load(self.company).agents:
            hooks = json.loads(self.file(f"{name}/settings.json"))["hooks"]
            self.assertEqual(list(hooks), ["PreToolUse"])
            command = hooks["PreToolUse"][0]["hooks"][0]["command"]
            self.assertIn("${HARNESS}/vendor/sdd-harness/tool_failures.py", command)
            self.assertIn("${COMPANY}/memory/tool-failures.jsonl", command)

    def test_checker_run_folders_blocked_for_every_other_agent(self):
        entry = "Read(/${RUNS}/checker-*/**)"
        for name in load(self.company).agents:
            deny = json.loads(self.file(f"{name}/settings.json"))["permissions"]["deny"]
            self.assertEqual(entry in deny, name != "checker", name)

    def test_memory_and_model_calls_guarded(self):
        deny = json.loads(self.file("social/settings.json"))["permissions"]["deny"]
        self.assertIn("Edit(/${COMPANY}/memory/**)", deny)
        self.assertIn("Read(/${COMPANY}/state/**)", deny)  # model call prompts live under state/
        self.assertIn("Read(/${COMPANY}/memory/conduct/**)", deny)

    def test_other_skills_blocked_own_skills_open(self):
        deny = json.loads(self.file("social/settings.json"))["permissions"]["deny"]
        self.assertIn("Read(/${COMPANY}/skills/reply-drafter/**)", deny)
        self.assertNotIn("Read(/${COMPANY}/skills/post-writer/**)", deny)

    def test_conduct_notes_denied(self):
        for name in load(self.company).agents:
            self.assertIn("Read(/${COMPANY}/memory/conduct/**)", self.file(f"{name}/settings.json"))

    def test_scheduler_scripts_and_harness_cannot_be_edited(self):
        deny = json.loads(self.file("content-writer/settings.json"))["permissions"]["deny"]
        for path in ("jobs.toml", "scripts/**", "harness/**", "skills/**", "facts/**"):
            self.assertIn(f"Edit(/${{COMPANY}}/{path})", deny)

    def test_run_folders_are_never_blocked(self):
        runs = load(self.company).runs_dir.relative_to(self.company).as_posix()  # runs
        for name in load(self.company).agents:
            for entry in json.loads(self.file(f"{name}/settings.json"))["permissions"]["deny"]:
                if "/${RUNS}/" in entry:  # only checker-<run id> folders, never a plain run folder
                    self.assertTrue(entry.endswith("/${RUNS}/checker-*/**)"), entry)
                    continue
                pattern = entry.split("/${COMPANY}/", 1)[1].rstrip(")")
                covers = pattern == "**" or runs == pattern or (pattern.endswith("/**") and
                                                                 f"{runs}/".startswith(pattern[:-2]))
                self.assertFalse(covers, f"{name}: {entry} blocks the run's own folder")

    def test_all_of_state_is_closed_so_a_new_state_folder_is_closed_too(self):
        """Decision 15: one entry for all of state/ (the crash log included), not a list of folders."""
        for name in load(self.company).agents:
            deny = json.loads(self.file(f"{name}/settings.json"))["permissions"]["deny"]
            self.assertIn("Read(/${COMPANY}/state/**)", deny, name)
            self.assertIn("Edit(/${COMPANY}/state/**)", deny, name)
        toml = self.company / "company.toml"
        toml.write_text(toml.read_text().replace('runs_dir = "runs"', 'runs_dir = "state/runs"'))
        with self.assertRaises(CompanyError) as caught:
            load(self.company)
        self.assertIn("under state/", str(caught.exception))

    def test_other_agents_summaries_blocked(self):
        deny = json.loads(self.file("finance/settings.json"))["permissions"]["deny"]
        self.assertIn("Read(/${COMPANY}/homes/**)", deny)
        self.assertIn("Read(/${COMPANY}/generated/agents/ops/**)", deny)
        self.assertNotIn("Read(/${COMPANY}/generated/agents/finance/**)", deny)

    def test_tool_list_tricks_are_refused(self):
        for tools in ('["Read, Agent"]', '["Agent(helper)"]', '["Task "]'):
            with self.subTest(tools=tools):
                self.fresh_company()
                self.edit_toml('name = "checker"\nlead = "owner-session"\ndescription = "Reviews anything that '
                               'will be published or sent, against the goal and the rules."\nmodel = "sonnet"\n'
                               'tools = []',
                               'name = "checker"\nlead = "owner-session"\ndescription = "Reviews anything that '
                               'will be published or sent, against the goal and the rules."\nmodel = "sonnet"\n'
                               f'tools = {tools}')
                with self.assertRaises(CompanyError):
                    build.build(load(self.company))

    def test_helper_named_like_an_agent_is_refused(self):
        self.edit_toml('{ name = "tester",', '{ name = "checker",')
        with self.assertRaisesRegex(CompanyError, "differ from every agent name"):
            build.build(load(self.company))

    def test_board_side_files_blocked(self):
        self.assertIn("Read(/${COMPANY}/state/**)", self.file("ops/settings.json"))  # the board is state/board.sqlite

    def test_other_leads_facts_blocked(self):
        self.assertIn("Read(/${COMPANY}/facts/returns.md)", self.file("finance/settings.json"))
        self.assertNotIn("Read(/${COMPANY}/facts/returns.md)", self.file("support-inbox/settings.json"))
        self.assertNotIn("facts/shop-hours.md)", self.file("finance/settings.json").replace("Edit(", ""))

    def test_extra_blocked_paths_for_all_agents_and_for_one(self):
        """Decision 26: the table's blocked_paths become Read and Edit deny entries; outside paths too."""
        self.edit_toml('runs_dir = "runs"', 'runs_dir = "runs"\nblocked_paths = ["/srv/shop-keys/**", "private/**", '
                                            '"/srv/**/id_rsa"]')
        self.edit_toml('name = "finance"\nlead = "finance"\n', 'name = "finance"\nlead = "finance"\n'
                                                               'blocked_paths = ["/srv/bank-exports/**"]\n')
        files = build.build(load(self.company))
        finance = json.loads(files["generated/agents/finance/settings.json"])["permissions"]["deny"]
        social = json.loads(files["generated/agents/social/settings.json"])["permissions"]["deny"]
        for deny in (finance, social):
            for tool in ("Read", "Edit"):
                self.assertIn(f"{tool}(//srv/shop-keys/**)", deny)  # `//` is Claude Code's absolute form
                self.assertIn(f"{tool}(/${{COMPANY}}/private/**)", deny)
        self.assertIn("Read(//srv/bank-exports/**)", finance)
        self.assertIn("Edit(//srv/bank-exports/**)", finance)
        self.assertNotIn("Read(//srv/bank-exports/**)", social)
        self.assertEqual(self.ach("company", "check", "--skip-runs-dir", check=False).returncode, 0)

    def test_a_blocked_path_a_run_needs_is_refused_by_the_check_and_the_generator(self):
        for path, words in (("{outside}/**", "would block"), ("runs/**", "its run folder"),
                            ("runs/r-0*/**", "its run folder"), ("runs", "its run folder"),
                            ("**/.env", "its run folder"),  # a run may write a file of that name
                            ("generated/**", "its rules"), ("generated/agents/**/finance.md", "its rules"),
                            ("skills/monthly-report/**", "its skill"), ("skills/monthly-report/NOTES.md", "its skill"),
                            ("generated/agents/finance.md", "its rules"), ("generated/agents/fin?nce/*", "its rules")):
            with self.subTest(path=path):
                self.fresh_company()
                (self.company / "skills" / "monthly-report" / "NOTES.md").write_text("notes\n")
                path = path.format(outside=self.company.parent.as_posix())  # a folder above the company
                self.edit_toml('name = "finance"\nlead = "finance"\n', 'name = "finance"\nlead = "finance"\n'
                                                                       f'blocked_paths = ["{path}"]\n')
                check = self.ach("company", "check", "--skip-runs-dir", check=False)
                self.assertNotEqual(check.returncode, 0)
                self.assertIn(f"agent finance: blocked path {path}", check.stdout + check.stderr)
                self.assertIn(words, check.stdout + check.stderr)
                with self.assertRaisesRegex(CompanyError, words):
                    build.build(load(self.company))

    def test_a_blocked_path_that_is_not_a_plain_rule_is_refused(self):
        for path in ("../keys/**", "/srv/../keys", "/**", "/", "~/.ssh/**", "keys(1)/x", "$HOME/keys", "a//b",
                     "./keys", "/srv/[ab]/x", "keys/[a-z]*", "/srv/{a,b}/x", "!keys", "#keys", " keys", "keys ",
                     "keys/", "*", "/*"):
            with self.subTest(path=path):
                self.fresh_company()
                self.edit_toml('runs_dir = "runs"', f'runs_dir = "runs"\nblocked_paths = ["{path}"]')
                with self.assertRaisesRegex(CompanyError, "cannot be a block rule"):
                    load(self.company)

    def test_no_absolute_paths_in_generated_files(self):
        for path, text in self.files.items():
            self.assertNotIn(str(self.company), text, path)


class TestDrift(CompanyTest):
    def test_hand_edit_is_found_and_gen_fixes_it(self):
        self.ach("gen")
        self.assertEqual(self.ach("gen", "--check").returncode, 0)
        target = self.company / "generated" / "agents" / "ops" / "rules.md"
        target.write_text(target.read_text() + "- a hand-added rule\n")
        proc = self.ach("gen", "--check", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("differs: generated/agents/ops/rules.md", proc.stderr)
        (self.company / "generated" / "stray.md").write_text("x")
        self.assertIn("not generated: generated/stray.md", self.ach("gen", "--check", check=False).stderr)
        self.ach("gen")
        self.assertEqual(self.ach("gen", "--check").returncode, 0)

    def test_line_endings_and_links_count_as_drift(self):
        self.ach("gen")
        target = self.company / "generated" / "agents" / "ops" / "rules.md"
        text = target.read_text()
        target.write_bytes(text.replace("\n", "\r\n").encode())
        self.assertIn("differs: generated/agents/ops/rules.md", self.ach("gen", "--check", check=False).stderr)
        copy = self.company / "outside-copy.md"
        copy.write_text(text)
        target.unlink()
        target.symlink_to(copy)
        self.assertIn("link, not a file", self.ach("gen", "--check", check=False).stderr)
        self.ach("gen")
        self.assertFalse(target.is_symlink())
        self.assertEqual(copy.read_text(), text)  # the link was replaced, not written through

    def test_table_change_shows_as_drift(self):
        rules = self.company / "homes" / "rules.json"
        data = json.loads(rules.read_text())
        data.append({"id": "new-rule", "home": "ops", "kind": "rule", "hard": False, "one_line": "A new rule.",
                     "confidence": 0.5})
        rules.write_text(json.dumps(data))
        self.assertEqual(self.ach("gen", "--check", check=False).returncode, 1)

    def test_example_in_the_repository_matches(self):
        from tests.support import EXAMPLE

        self.assertEqual(build.drift(load(EXAMPLE)), [])


class TestRunFolderUsesGeneratedFiles(CompanyTest):
    def test_company_placeholder_is_filled_in(self):
        self.plan({"filled": [done_step()]})
        self.ach("task", "add", "--agent", "finance", "--title", "filled", "--kind", "report")
        self.ach("runner", "tick", "--wait")
        run_dir = next((self.company / "runs").iterdir())
        for path in (run_dir / ".claude" / "settings.json", run_dir / ".claude" / "agents" / "finance.md",
                     run_dir / "prompt-seen.md"):
            text = path.read_text()
            self.assertNotIn("${COMPANY}", text, path)
        self.assertIn(str(self.company), (run_dir / ".claude" / "settings.json").read_text())

    def test_run_refused_when_generated_files_are_missing_or_stale(self):
        for damage in ("missing", "stale"):
            with self.subTest(damage=damage):
                self.ach("gen")
                settings = self.company / "generated" / "agents" / "finance" / "settings.json"
                if damage == "missing":
                    settings.unlink()
                else:
                    settings.write_text('{"permissions": {"deny": []}}\n')
                self.plan({f"refused {damage}": [done_step()]})
                task_id = self.ach("task", "add", "--agent", "finance", "--title", f"refused {damage}",
                                   "--kind", "report").stdout.strip()
                self.ach("runner", "tick", "--wait")
                shown = self.ach("task", "show", task_id).stdout
                self.assertIn("needs_person", shown)
                self.assertIn("ach gen", shown)


if __name__ == "__main__":
    unittest.main()
