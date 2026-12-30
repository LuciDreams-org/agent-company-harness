"""Model calls with no tools (plan section 7, rule 15): the default adapter, its refusal, answer parsing."""

import json
import os
import sys
import unittest

from harness import model
from harness.company.table import load
from harness.testing.fakes import FakeModel
from tests.support import CompanyTest


def fake_claude(tools, result="{\"ok\": true}", code=0):
    """A stand-in for `claude -p`: prints a stream-json transcript with the given init tools."""
    events = [{"type": "system", "subtype": "init", "tools": tools},
              {"type": "result", "result": result}]
    script = ("import json, os, sys; sys.stdin.read(); "
              "print('\\n'.join(json.dumps(e) for e in %r)); "
              "open('env.txt', 'w').write(' '.join(sorted(k for k in os.environ if k.startswith('ACH_')))); "
              "sys.exit(%d)" % (events, code))
    return [sys.executable, "-c", script]


class TestClaudeModel(CompanyTest):
    def adapter(self, command):
        instance = model.ClaudeModel()
        instance.command = command
        return instance

    def test_default_command_has_an_empty_tool_list_and_no_servers(self):
        command = model.COMMAND
        self.assertEqual(command[command.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", command)
        self.assertIn("--no-session-persistence", command)

    def test_answer_comes_from_the_result_event_in_an_empty_folder(self):
        os.environ["ACH_RUN_ID"] = "r-1"
        try:
            answer = self.adapter(fake_claude([])).ask(self.company, "sort these notes")
        finally:
            os.environ.pop("ACH_RUN_ID")
        self.assertEqual(json.loads(answer), {"ok": True})
        folder = next((self.company / "state" / "model-calls").iterdir())
        self.assertEqual((folder / "prompt.md").read_text(), "sort these notes")
        self.assertEqual((folder / "env.txt").read_text(), "")  # no harness markers reach the call

    def test_a_call_that_lists_tools_is_refused(self):
        with self.assertRaisesRegex(model.ModelError, "had tools"):
            self.adapter(fake_claude(["Bash", "Read"])).ask(self.company, "x")

    def test_a_call_with_no_init_event_is_refused(self):
        script = "import sys; sys.stdin.read(); print('{\"type\": \"result\", \"result\": \"{}\"}')"
        with self.assertRaisesRegex(model.ModelError, "no init event"):
            self.adapter([sys.executable, "-c", script]).ask(self.company, "x")

    def test_a_failed_call_raises(self):
        with self.assertRaisesRegex(model.ModelError, "exited 3"):
            self.adapter(fake_claude([], code=3)).ask(self.company, "x")

    def test_example_company_uses_the_fake(self):
        co = load(self.company)
        self.assertIsInstance(model.adapter(dict(co.adapters), co.root), FakeModel)
        self.assertIsInstance(model.adapter({}, co.root), model.ClaudeModel)


class TestAnswers(unittest.TestCase):
    def test_first_json_object_is_taken(self):
        self.assertEqual(model.json_answer('Here: {"a": [1, {"b": 2}]} and {"c": 3}'), {"a": [1, {"b": 2}]})
        self.assertEqual(model.json_answer('{broken {"a": 1}'), {"a": 1})
        with self.assertRaises(model.ModelError):
            model.json_answer("no object here [1, 2]")

    def test_transcript_helpers(self):
        text = "\n".join([json.dumps({"type": "system", "subtype": "init", "tools": []}), "not json",
                          json.dumps({"type": "result", "result": "done"})])
        self.assertEqual(model.init_tools(text), [])
        self.assertEqual(model.final_text(text), "done")
        self.assertIsNone(model.init_tools("{}"))


class TestFakeModel(CompanyTest):
    def test_queue_then_empty_object(self):
        folder = self.company / "state" / "fake-model"
        folder.mkdir(parents=True)
        (folder / "answers.jsonl").write_text(json.dumps({"a": 1}) + "\n" + json.dumps("plain text") + "\n")
        fake = FakeModel()
        self.assertEqual(json.loads(fake.ask(self.company, "p1")), {"a": 1})
        self.assertEqual(fake.ask(self.company, "p2"), "plain text")
        self.assertEqual(fake.ask(self.company, "p3"), "{}")
        self.assertEqual(len((folder / "prompts.jsonl").read_text().splitlines()), 3)
