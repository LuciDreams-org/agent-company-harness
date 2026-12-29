"""Design check 4 and the built-in proof checks."""

import http.server
import os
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


class TestProofsFiveToSeven(unittest.TestCase):
    """Behaviour 6: post-live (fake poster only), dev-task and handoff-done."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.run_dir = self.base / "run"
        self.run_dir.mkdir()

    def ctx(self, result, **kw):
        task = kw.pop("task", {"id": "t-0123456789", "agent": "developer"})
        return proofs.CheckContext(company=self.base, task=task, run_dir=self.run_dir, result=result, **kw)

    def test_post_live_against_the_fake_poster(self):
        posts = self.base / "posts.txt"
        posts.write_text("p-1\n")
        adapters = {"poster": "harness.testing.fakes:FakePoster"}
        old = os.environ.get("ACH_FAKE_POSTS")
        os.environ["ACH_FAKE_POSTS"] = str(posts)
        try:
            self.assertEqual(proofs.run_check("post-live", self.ctx({"post_id": "p-1"}, adapters=adapters)), "pass")
            self.assertEqual(proofs.run_check("post-live", self.ctx({"post_id": "p-2"}, adapters=adapters)), "fail")
            self.assertEqual(proofs.run_check("post-live", self.ctx({}, adapters=adapters)), "empty")
            with self.assertRaises(proofs.ProofError):
                proofs.run_check("post-live", self.ctx({"post_id": "p-1"}))  # no poster adapter
        finally:
            os.environ.pop("ACH_FAKE_POSTS", None)
            if old is not None:
                os.environ["ACH_FAKE_POSTS"] = old

    def dev_result(self, phone=True):
        repo = self.base / "repo"
        (repo / ".git").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "shots").mkdir(exist_ok=True)
        (self.run_dir / "shots" / "desktop.png").write_bytes(proofs.png_header(1280, 900))
        shots = {"desktop": "shots/desktop.png"}
        if phone:
            (self.run_dir / "shots" / "phone.png").write_bytes(proofs.png_header(390, 1800))
            shots["phone"] = "shots/phone.png"
        return {"repo": str(repo), "screenshots": shots}, repo

    def test_dev_task_needs_passing_tests_and_both_screenshots(self):
        result, repo = self.dev_result()
        (repo / "ok.sh").write_text("exit 0\n")
        (repo / "bad.sh").write_text("echo 2 failed; exit 1\n")
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=["sh", "ok.sh"])), "pass")
        ctx = self.ctx(result, test_command=["sh", "bad.sh"])
        self.assertEqual(proofs.run_check("dev-task", ctx), "fail")
        self.assertIn("2 failed", ctx.detail)
        result, _ = self.dev_result(phone=False)
        (self.run_dir / "shots" / "phone.png").unlink()
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=["sh", "ok.sh"])), "fail")
        self.assertEqual(proofs.run_check("dev-task", self.ctx({}, test_command=["sh", "ok.sh"])), "empty")

    def test_dev_task_screenshot_outside_the_run_folder_fails(self):
        result, repo = self.dev_result()
        (repo / "ok.sh").write_text("exit 0\n")
        outside = self.base / "outside.png"
        outside.write_bytes(proofs.png_header(390, 800))
        result["screenshots"]["phone"] = str(outside)
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=["sh", "ok.sh"])), "fail")

    def test_dev_task_refuses_a_repo_in_the_run_folder_fake_or_same_screenshots(self):
        result, repo = self.dev_result()
        (repo / "ok.sh").write_text("exit 0\n")
        ok = ["sh", "ok.sh"]
        inside = self.run_dir / "x"
        (inside / ".git").mkdir(parents=True)
        (inside / "ok.sh").write_text("exit 0\n")
        self.assertEqual(proofs.run_check("dev-task", self.ctx({**result, "repo": str(inside)}, test_command=ok)),
                         "fail")
        (repo / ".git").rmdir()
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=ok)), "fail")  # not git
        (repo / ".git").mkdir()
        same = {**result, "screenshots": {"desktop": "shots/desktop.png", "phone": "shots/desktop.png"}}
        self.assertEqual(proofs.run_check("dev-task", self.ctx(same, test_command=ok)), "fail")
        shots = self.run_dir / "shots"
        (shots / "phone.png").write_bytes((shots / "desktop.png").read_bytes())  # two files, same bytes
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=ok)), "fail")
        (shots / "phone.png").write_bytes(proofs.PNG_MAGIC + b"no header chunk here")
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=ok)), "fail")
        (shots / "phone.png").write_bytes(b"not a png")
        self.assertEqual(proofs.run_check("dev-task", self.ctx(result, test_command=ok)), "fail")

    def test_handoff_done_refuses_negated_lines(self):
        task = {"id": "t-0123456789", "agent": "project:shop-app"}
        status = self.base / "projects" / "shop-app" / "docs" / "BUILD-STATUS.md"
        status.parent.mkdir(parents=True)
        for line in ("- t-0123456789: no tests passed", "- t-0123456789: 0 tests passed",
                     "- t-0123456789: tests failed; earlier tests passed",
                     "- t-0123456789: build broken, tests passed", "- t-0123456789: unable to verify, tests passed"):
            status.write_text(f"STATUS: DONE\n{line}\n")
            self.assertEqual(proofs.run_check("handoff-done", self.ctx({}, task=task)), "fail", line)

    def test_handoff_done_reads_the_project_status_file(self):
        task = {"id": "t-0123456789", "agent": "project:shop-app"}
        status = self.base / "projects" / "shop-app" / "docs" / "BUILD-STATUS.md"
        self.assertEqual(proofs.run_check("handoff-done", self.ctx({}, task=task)), "empty")
        status.parent.mkdir(parents=True)
        status.write_text("STATUS: IN-PROGRESS\n- t-0123456789: tests passed\n")
        self.assertEqual(proofs.run_check("handoff-done", self.ctx({}, task=task)), "fail")
        status.write_text("STATUS: DONE\n- t-0123456789: tests passed\n")
        self.assertEqual(proofs.run_check("handoff-done", self.ctx({}, task=task)), "pass")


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
