"""Copy-only install and a smoke test of the installed copy (wave 2 part of design check 18)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import ROOT


def run(*args, env=None):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, env=env)


class TestInstall(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.home = self.base / "home"  # the home folder points at an empty folder during the install
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))

    def listing(self, folder):
        return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))

    def test_install_into_a_new_folder_and_use_it(self):
        target = self.base / "acme"
        before = self.listing(self.base)
        proc = run(ROOT / "bin" / "ach-install", target, env=self.env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = [p for p in self.listing(self.base) if not p.startswith("acme")]
        self.assertEqual(after, before)  # nothing outside the folder, home folder still empty
        self.assertEqual(list(self.home.iterdir()), [])
        manifest = json.loads((target / "harness" / "MANIFEST.json").read_text())
        self.assertIn("harness/cli.py", manifest["files"])
        self.assertTrue((target / "company.toml").is_file())
        for folder in ("state", "runs"):
            self.assertEqual((target / folder / ".gitignore").read_text().splitlines()[-1], "*")
        self.assertFalse(list(target.rglob("__pycache__")))

        ach = target / "harness" / "bin" / "ach"
        env = dict(self.env)
        env.pop("ACH_COMPANY_DIR", None)
        self.assertEqual(run(ach, "company", "check", "--skip-runs-dir", env=env).returncode, 0)
        self.assertEqual(run(ach, "gen", env=env).returncode, 0)
        self.assertEqual(run(ach, "gen", "--check", env=env).returncode, 0)
        self.assertEqual(run(ach, "roles", "check", env=env).returncode, 0)
        self.assertFalse(list(target.rglob("__pycache__")))

    def test_non_empty_folder_needs_into(self):
        target = self.base / "project"
        target.mkdir()
        (target / "company.toml").write_text("# the company's own table\n")
        proc = run(ROOT / "bin" / "ach-install", target, env=self.env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("--into", proc.stderr)
        proc = run(ROOT / "bin" / "ach-install", target, "--into", env=self.env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((target / "company.toml").read_text(), "# the company's own table\n")

    def test_second_install_is_refused(self):
        target = self.base / "again"
        self.assertEqual(run(ROOT / "bin" / "ach-install", target, env=self.env).returncode, 0)
        proc = run(ROOT / "bin" / "ach-install", target, "--into", env=self.env)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ach-update", proc.stderr)

    def test_link_inside_the_folder_is_refused(self):
        target = self.base / "linked"
        target.mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        (target / "homes").symlink_to(outside)
        proc = run(ROOT / "bin" / "ach-install", target, "--into", env=self.env)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((target / "harness").exists())  # refused before anything was written


if __name__ == "__main__":
    unittest.main()
