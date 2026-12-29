"""Design check 10, scripted part: `ach sitecheck` runs the renderer through the launcher at both widths and
saves the file pair. The real render is the browser suite (wave 8)."""

import json
import os
import sys
import unittest

from tests.support import CompanyTest

FAKE_LAUNCHER = """#!{python}
import json, sys
from pathlib import Path
script, page, width, out = sys.argv[1:5]
log = Path(sys.argv[0]).with_name("calls.jsonl")
with log.open("a") as f:
    f.write(json.dumps({{"script": script, "page": page, "width": int(width), "out": out}}) + "\\n")
Path(out).write_bytes({content!r})
"""


class TestSiteCheck(CompanyTest):
    def launcher(self, content=b"\\x89PNG fake"):
        path = self.company.parent / "fake-browser"
        path.write_text(FAKE_LAUNCHER.format(python=sys.executable, content=content))
        path.chmod(0o755)
        return path

    def run_check(self, launcher, page="page.html"):
        env = {"ACH_BROWSER": str(launcher)} if launcher else {}
        old = {k: os.environ.get(k) for k in ("ACH_BROWSER",)}
        os.environ.pop("ACH_BROWSER", None)
        os.environ.update(env)
        try:
            return self.ach("sitecheck", page, "--out", str(self.company.parent / "shots"), check=False)
        finally:
            os.environ.pop("ACH_BROWSER", None)
            if old["ACH_BROWSER"] is not None:
                os.environ["ACH_BROWSER"] = old["ACH_BROWSER"]

    def test_both_widths_rendered_and_both_files_saved(self):
        launcher = self.launcher()
        proc = self.run_check(launcher)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        shots = self.company.parent / "shots"
        self.assertTrue((shots / "desktop.png").stat().st_size > 0)
        self.assertTrue((shots / "phone.png").stat().st_size > 0)
        calls = [json.loads(x) for x in launcher.with_name("calls.jsonl").read_text().splitlines()]
        self.assertEqual([c["width"] for c in calls], [1280, 390])
        self.assertTrue(all(c["script"].endswith("sitecheck/render.py") and c["page"] == "page.html" for c in calls))

    def test_without_a_launcher_it_is_unproven(self):
        proc = self.run_check(None)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("UNPROVEN", proc.stderr)

    def test_an_empty_screenshot_fails(self):
        proc = self.run_check(self.launcher(content=b""))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("desktop screenshot missing", proc.stderr)

    def test_an_old_screenshot_never_passes_for_a_new_one(self):
        shots = self.company.parent / "shots"
        shots.mkdir()
        (shots / "phone.png").write_bytes(b"old")
        launcher = self.company.parent / "half-browser"
        launcher.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
                            "if int(sys.argv[3]) > 600: Path(sys.argv[4]).write_bytes(b'new')\n")
        launcher.chmod(0o755)
        proc = self.run_check(launcher)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("phone screenshot missing", proc.stderr)


if __name__ == "__main__":
    unittest.main()
