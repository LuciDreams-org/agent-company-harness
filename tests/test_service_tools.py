"""An approved request can run one service tool (design section 19).

A kind named in `[approvals.service_tools]` is carried out by the runner's side with one MCP call, with the
approved draft (a JSON object) as its input. The hash approved is the hash run. A refused, changed or failed
call is a record and a clear answer on the request, and never a second try by itself.
"""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from harness.approvals import requests
from harness.approvals.kinds import service_tool
from harness.board import db
from harness.company.table import CompanyError, load
from harness.records import read
from tests.support import ROOT
from tests.test_approvals import ApprovalTest

FAKE = ROOT / "harness" / "testing" / "fake_mcp.py"
DRIVE = 'mcp = { command = "drive-mcp", args = ["--folder", "drafts"] }'
SHARE = '{"file": "spring-sale.pdf", "with": "rider@example.com", "role": "reader"}\n'


class ServiceToolTest(ApprovalTest):
    def use_server(self, mode: str = "ok", tools: str = "share_file") -> None:
        self.log = self.company.parent / "calls.jsonl"
        args = json.dumps(["-I", str(FAKE), "--log", str(self.log), "--tools", tools, "--mode", mode])
        self.use_mcp(f'mcp = {{ command = {json.dumps(sys.executable)}, args = {args} }}')

    def use_mcp(self, line: str) -> None:
        path = self.company / "company.toml"
        path.write_text(path.read_text().replace(DRIVE, line))
        self.ach("gen")

    def calls(self) -> list[dict]:
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.is_file() else []

    def share(self, draft: str = SHARE) -> str:
        self.file_one(kind="file-share", draft=draft, name="share.json")
        return self.approvals()[0]["id"]


class TestTheCall(ServiceToolTest):
    def test_an_approved_request_runs_the_tool_once_with_the_approved_input(self):
        self.use_server()
        approval_id = self.share()
        post = self.chat_posts()[0]
        self.assertIn("| Service tool: mcp__drive__share_file", post)
        self.assertIn('|   "file": "spring-sale.pdf",', post)
        self.assertEqual(self.calls(), [])  # nothing runs before an owner approves
        self.ach("approve", approval_id, "--as", "owner:maya")
        done = self.approvals()[0]
        self.assertEqual(done["state"], "performed")
        self.assertEqual(done["outcome"], "ran mcp__drive__share_file: shared with 1 person")
        self.assertEqual(self.calls(), [{"name": "share_file", "arguments": json.loads(SHARE)}])
        performed = [r for r in read(self.company, kind="approval") if r.get("ended") == "performed"][-1]
        self.assertEqual(performed["detail"]["service_tool"], "mcp__drive__share_file")
        self.assertEqual(performed["detail"]["draft_hash"], done["draft_hash"])
        again = self.ach("approve", "perform", approval_id, "--as", "owner:maya", check=False)
        self.assertIn("only an approved request is performed, once", again.stderr)
        self.assertEqual(len(self.calls()), 1)

    def test_a_draft_that_is_not_one_json_object_is_refused_when_filed(self):
        self.use_server()
        for draft in ("share the spring file\n", '["spring-sale.pdf"]\n'):
            with self.subTest(draft):
                task_id = self.file_one(kind="file-share", draft=draft, name="share.json")
                self.assertEqual(self.approvals(), [])
                shown = self.ach("task", "show", task_id).stdout
                self.assertTrue("not JSON" in shown or "one JSON object" in shown, shown)

    def test_a_draft_changed_after_the_request_is_refused_and_not_run(self):
        self.use_server()
        approval_id = self.share()
        copy = self.company / self.approvals()[0]["draft_path"]
        copy.write_text(SHARE.replace("reader", "owner"))
        self.ach("approve", approval_id, "--as", "owner:maya", check=False)
        done = self.approvals()[0]
        self.assertEqual((done["state"], done["refusal"]), ("refused", "the draft changed after it was requested"))
        self.assertEqual(self.calls(), [])


class TestFailedCalls(ServiceToolTest):
    def approve(self, mode: str, tools: str = "share_file") -> dict:
        self.use_server(mode, tools)
        approval_id = self.share()
        self.ach("approve", approval_id, "--as", "owner:maya", check=False)
        self.ach("approve", "perform", approval_id, "--as", "owner:maya", check=False)  # never a second call
        return self.approvals()[0]

    def test_a_call_the_service_says_failed_is_refused_with_its_words(self):
        done = self.approve("error")
        self.assertEqual(done["state"], "refused")
        self.assertEqual(done["refusal"], "service tool mcp__drive__share_file said the call failed: file not found")
        self.assertEqual(len(self.calls()), 1)

    def test_a_protocol_error_on_the_call_is_refused_with_its_words(self):
        done = self.approve("rpc-error")
        self.assertEqual(done["state"], "refused")
        self.assertIn("the service refused the call: bad input: no file", done["refusal"])
        self.assertEqual(len(self.calls()), 1)

    def test_a_server_that_ends_after_the_call_leaves_the_outcome_unknown(self):
        done = self.approve("crash")
        self.assertEqual(done["state"], "performing")
        self.assertIn("outcome unknown", self.ach("approve", "list").stdout)
        self.assertEqual(len(self.calls()), 1)

    def sent_nothing(self, mode: str, tools: str, words: str) -> None:
        self.use_server(mode, tools)
        approval_id = self.share()
        self.ach("approve", approval_id, "--as", "owner:maya", check=False)
        done = self.approvals()[0]
        self.assertEqual(done["state"], "approved")  # still approved: an owner may perform again
        self.assertIn(words, done["refusal"])
        self.assertTrue(done["refusal"].startswith("not sent: "))
        self.assertEqual(self.calls(), [])
        notes = [r["what"] for r in read(self.company, kind="approval") if r.get("ended") == "approved"]
        self.assertTrue(any("perform again to retry" in n for n in notes))

    def test_a_server_that_never_answers_initialize_sent_nothing(self):
        self.sent_nothing("no-init", "share_file", "did not start or answer")

    def test_a_server_that_lacks_the_tool_sent_nothing(self):
        self.sent_nothing("ok", "list_files", "does not list the tool share_file")

    def test_a_call_with_no_answer_in_time_leaves_the_outcome_unknown(self):
        self.use_server("silent")
        approval_id = self.share()
        company, conn = load(self.company), db.connect(self.company)
        try:
            with mock.patch.object(service_tool, "TIMEOUT_S", 1):
                done = requests.decide(conn, company, approval_id, who="owner:maya", approve=True)
        finally:
            conn.close()
        self.assertEqual(done["state"], "performing")
        self.assertEqual(len(self.calls()), 1)


class _Handler(BaseHTTPRequestHandler):
    calls: list  # set by the test before the server starts

    def log_message(self, *args):
        return None

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in message:
            self.send_response(202)
            self.end_headers()
            return
        if message["method"] == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "web", "version": "1"}}
        elif message["method"] == "tools/list":
            result = {"tools": [{"name": "share_file", "inputSchema": {"type": "object"}}]}
        else:
            type(self).calls.append((self.headers.get("Mcp-Session-Id"), message["params"]))
            result = {"content": [{"type": "text", "text": "shared"}], "isError": False}
        body = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'result': result})}\n\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Mcp-Session-Id", "session-1")
        self.end_headers()
        self.wfile.write(body.encode())


class TestGrillFixes(ServiceToolTest):
    def test_drafts_that_could_show_or_send_something_else_are_refused_when_filed(self):
        self.use_server()
        for draft, words in (('{"file": "a\\u202e.pdf"}\n', "characters an owner cannot see"),
                             ('{"file": "a.pdf", "file": "b.pdf"}\n', "has a key twice"),
                             ('{"count": NaN}\n', "not a JSON number"),
                             ('{"count": 1e999}\n', "too large to send")):
            with self.subTest(draft):
                self.assertIn(words, service_tool.check_draft(draft))
        self.assertIn('"file": "caf\\u00e9.pdf"', "\n".join(service_tool.post_lines("t", '{"file": "café.pdf"}')))

    def test_a_server_request_or_note_before_the_answer_is_not_taken_for_it(self):
        self.use_server("chatty")
        self.ach("approve", self.share(), "--as", "owner:maya")
        self.assertEqual(self.approvals()[0]["state"], "performed")

    def test_an_internal_error_on_the_call_leaves_the_outcome_unknown(self):
        self.use_server("internal-error")
        self.ach("approve", self.share(), "--as", "owner:maya", check=False)
        self.assertEqual(self.approvals()[0]["state"], "performing")
        self.assertEqual(len(self.calls()), 1)

    def test_a_server_that_leaves_a_child_running_has_it_ended(self):
        marker = self.company.parent / "child-alive"
        wrapper = self.company.parent / "wrapper.sh"
        wrapper.write_text(f'#!/bin/sh\n(sleep 3; touch "{marker}") &\nexec "$@"\n')
        wrapper.chmod(0o755)
        self.log = self.company.parent / "calls.jsonl"
        args = json.dumps([sys.executable, "-I", str(FAKE), "--log", str(self.log)])
        self.use_mcp(f"mcp = {{ command = {json.dumps(str(wrapper))}, args = {args} }}")
        self.ach("approve", self.share(), "--as", "owner:maya")
        time.sleep(4)
        self.assertFalse(marker.exists())  # the whole process group was ended with the call


class _Redirect(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return None

    def do_POST(self):
        self.send_response(302)
        self.send_header("Location", "http://127.0.0.1:9/elsewhere")
        self.end_headers()


class TestHttpService(ServiceToolTest):
    def test_a_redirect_is_not_followed_and_nothing_is_sent(self):
        server = HTTPServer(("127.0.0.1", 0), _Redirect)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            self.use_mcp(f'mcp = {{ type = "http", url = "http://127.0.0.1:{server.server_port}/mcp", '
                         'headers = { Authorization = "Bearer made-up" } }')
            self.ach("approve", self.share(), "--as", "owner:maya", check=False)
        finally:
            server.shutdown()
            server.server_close()
        done = self.approvals()[0]
        self.assertEqual(done["state"], "approved")
        self.assertIn("not followed", done["refusal"])

    def test_a_service_at_an_http_address_is_called_once_in_its_session(self):
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        _Handler.calls = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            self.use_mcp(f'mcp = {{ type = "http", url = "http://127.0.0.1:{server.server_port}/mcp" }}')
            approval_id = self.share()
            self.ach("approve", approval_id, "--as", "owner:maya")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(self.approvals()[0]["outcome"], "ran mcp__drive__share_file: shared")
        self.assertEqual(_Handler.calls, [("session-1", {"name": "share_file", "arguments": json.loads(SHARE)})])


class TestTable(ServiceToolTest):
    def test_a_tool_must_belong_to_a_listed_service_and_a_kind_names_one_way(self):
        path = self.company / "company.toml"
        text = path.read_text()
        for line, words in (('file-share = "mcp__drive__delete_file"', "is not one of service drive's send_tools"),
                            # a draft tool is on the agent's own list: the agent could call it unapproved
                            ('file-share = "mcp__drive__create_draft"', "is not one of service drive's send_tools"),
                            ('file-share = "mcp__vault__open"', "for a listed [[service]]"),
                            ('file-share = "share_file"', "is not mcp__<service>__<tool>"),
                            ('File-Share = "mcp__drive__share_file"', "not a plain lower-case kind name")):
            with self.subTest(line):
                path.write_text(text.replace('file-share = "mcp__drive__share_file"', line))
                with self.assertRaises(CompanyError) as caught:
                    load(self.company)
                self.assertIn(words, str(caught.exception))
        path.write_text(text.replace('post = "harness.approvals.kinds.post:perform"',
                                     'post = "harness.approvals.kinds.post:perform"\n'
                                     'file-share = "harness.approvals.kinds.post:perform"'))
        with self.assertRaises(CompanyError) as caught:
            load(self.company)
        self.assertIn("also has a program in [adapters]", str(caught.exception))
