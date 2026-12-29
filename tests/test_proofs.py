"""Design check 4 and the built-in proof checks."""

import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from harness import proofs
from tests.support import CompanyTest, done_step


def ctx(result, run_dir=None):
    run_dir = run_dir or Path(tempfile.mkdtemp())
    return proofs.CheckContext(company=run_dir, task={}, run_dir=run_dir, result=result)


class TestBuiltInChecks(unittest.TestCase):
    def test_file_nonempty(self):
        run_dir = Path(tempfile.mkdtemp())
        (run_dir / "a.md").write_text("x")
        (run_dir / "b.md").write_text("")
        self.assertEqual(proofs.run_check("file-nonempty", ctx({"outputs": ["a.md"]}, run_dir)), "pass")
        self.assertEqual(proofs.run_check("file-nonempty", ctx({"outputs": ["b.md"]}, run_dir)), "fail")
        self.assertEqual(proofs.run_check("file-nonempty", ctx({"outputs": ["missing.md"]}, run_dir)), "fail")
        self.assertEqual(proofs.run_check("file-nonempty", ctx({"outputs": []}, run_dir)), "empty")

    def test_json_valid(self):
        run_dir = Path(tempfile.mkdtemp())
        (run_dir / "ok.json").write_text('{"a": 1}')
        (run_dir / "bad.json").write_text("{a")
        self.assertEqual(proofs.run_check("json-valid", ctx({"outputs": ["ok.json"]}, run_dir)), "pass")
        self.assertEqual(proofs.run_check("json-valid", ctx({"outputs": ["bad.json"]}, run_dir)), "fail")
        self.assertEqual(proofs.run_check("json-valid", ctx({}, run_dir)), "empty")

    def test_page_live_local_file(self):
        run_dir = Path(tempfile.mkdtemp())
        (run_dir / "p.html").write_text("<html><body>hi</body></html>")
        (run_dir / "n.html").write_text("plain text")
        self.assertEqual(proofs.run_check("page-live", ctx({"page": "p.html"}, run_dir)), "pass")
        self.assertEqual(proofs.run_check("page-live", ctx({"page": "n.html"}, run_dir)), "fail")
        self.assertEqual(proofs.run_check("page-live", ctx({}, run_dir)), "empty")

    def test_page_live_url(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "index.html").write_text("<html></html>")

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(folder), **kwargs)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            self.assertEqual(proofs.run_check("page-live", ctx({"page": base + "/index.html"})), "pass")
            self.assertEqual(proofs.run_check("page-live", ctx({"page": base + "/nope.html"})), "fail")
        finally:
            server.shutdown()

    def test_unknown_check_is_an_error(self):
        with self.assertRaises(proofs.ProofError):
            proofs.run_check("no-such-check", ctx({}))


class TestNotClosedWithoutProof(CompanyTest):
    def state(self, task_id):
        return self.ach("task", "show", task_id).stdout.split('"state": "')[1].split('"')[0]

    def test_no_outputs_means_a_person_confirms(self):
        self.plan({"nothing found": [done_step(files={})]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "nothing found",
                           "--kind", "research").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "needs_person")
        self.assertIn("nothing to look at", self.ach("task", "show", task_id).stdout)

    def test_agent_without_a_check_cannot_close(self):
        toml = self.company / "company.toml"
        text = toml.read_text()
        finance = 'Reads and reports only; makes no payments."\nmodel = "sonnet"\ntools = []\n'
        old = finance + 'checks = ["file-nonempty", "json-valid"]\ndefault_check = "file-nonempty"'
        self.assertIn(old, text)
        text = text.replace(old, finance + 'checks = []\ndefault_check = ""')
        toml.write_text(text)
        self.plan({"monthly numbers": [done_step()]})
        task_id = self.ach("task", "add", "--agent", "finance", "--title", "monthly numbers",
                           "--kind", "report").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "needs_person")
        self.assertIn("no fitting check", self.ach("task", "show", task_id).stdout)

    def test_company_command_check(self):
        self.plan({"draft guide": [done_step(files={"guide.md": "TODO write this\n"})]})
        task_id = self.ach("task", "add", "--agent", "content-writer", "--title", "draft guide", "--kind", "research",
                           "--check", "command:checks/content-gate.sh").stdout.strip()
        self.ach("runner", "tick", "--wait")
        self.assertEqual(self.state(task_id), "open")  # gate failed once


if __name__ == "__main__":
    unittest.main()
