"""`bin/ach-update`: manifest check, swap, recovery after a stop, and company mode of the check command."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness.install import update
from harness.install.install import InstallError
from tests.support import EXAMPLE, ROOT


def run(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, env=env, cwd=cwd)


class TestUpdate(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))
        self.env.pop("ACH_COMPANY_DIR", None)
        self.company = self.base / "acme"
        proc = run(ROOT / "bin" / "ach-install", self.company, env=self.env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.installed = self.company / "harness"

    def listing(self, folder):
        return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))

    def update(self):
        return run(ROOT / "bin" / "ach-update", self.company, env=self.env)

    def test_update_swaps_the_copy_and_touches_nothing_else(self):
        (self.company / "company.toml").write_text((self.company / "company.toml").read_text() + "# mine\n")
        company_before = {p: (self.company / p).read_bytes() for p in self.listing(self.company)
                          if not p.startswith("harness") and (self.company / p).is_file()}
        outside_before = [p for p in self.listing(self.base) if not p.startswith("acme")]
        old = self.installed / "harness" / "cli.py"
        manifest = json.loads((self.installed / "MANIFEST.json").read_text())
        manifest["files"]["harness/gone.py"] = update.sha256(old)  # a file the new version no longer has
        (self.installed / "harness" / "gone.py").write_bytes(old.read_bytes())
        (self.installed / "MANIFEST.json").write_text(json.dumps(manifest))
        proc = self.update()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("next: run harness/bin/ach gen, then harness/bin/ach-check", proc.stdout)
        self.assertFalse((self.installed / "harness" / "gone.py").exists())
        self.assertFalse((self.company / "harness.old").exists())
        self.assertFalse((self.company / "harness.new").exists())
        self.assertEqual(update.local_changes(self.installed), [])
        company_after = {p: (self.company / p).read_bytes() for p in company_before}
        self.assertEqual(company_after, company_before)
        self.assertEqual([p for p in self.listing(self.base) if not p.startswith("acme")], outside_before)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertFalse(list(self.company.rglob("__pycache__")))

    def test_an_update_prints_what_the_company_must_do_and_the_files_it_lacks(self):
        """Decision 23: from 0.1.0 the update prints the 0.2.0 "Must do" lines (not the 0.1.0 ones) and the
        install files this company lacks, and writes none of them."""
        manifest = json.loads((self.installed / "MANIFEST.json").read_text())
        manifest["version"] = "0.1.0"
        (self.installed / "MANIFEST.json").write_text(json.dumps(manifest))
        (self.company / "runs" / ".gitignore").unlink()
        (self.company / "jobs.toml").unlink()
        proc = self.update()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        new = (ROOT / "harness" / "VERSION").read_text().strip()
        self.assertIn(f"updated the harness from 0.1.0 to {new}", proc.stdout)
        self.assertIn("what this company must do", proc.stdout)
        self.assertIn('set `runs_dir = "runs"`', proc.stdout)
        self.assertNotIn("install with `bin/ach-install`", proc.stdout)  # 0.1.0's own line
        lacking = proc.stdout.split("which this company lacks")[1]
        self.assertIn("runs/.gitignore", lacking)
        self.assertIn("jobs.toml", lacking)
        self.assertNotIn("company.toml", lacking)
        self.assertFalse((self.company / "runs" / ".gitignore").exists())
        self.assertFalse((self.company / "jobs.toml").exists())

    def test_the_changelog_has_must_do_lines_for_the_current_version(self):
        version = (ROOT / "harness" / "VERSION").read_text().strip()
        entries = update.changelog()
        self.assertIn(version, entries, "CHANGELOG.md has no section for harness/VERSION")
        self.assertTrue(entries[version], f"CHANGELOG.md {version} has no Must do lines")
        self.assertEqual(update.must_do(version, version), [])
        self.assertEqual(update.must_do("0.1.0", "0.2.0"), entries["0.2.0"])
        self.assertEqual(update.must_do("0.2", "0.2.0"), [])  # "0.2" is 0.2.0
        self.assertIn("not x.y.z", update.company_notes("?", version)[0])  # never silent
        self.assertTrue(all(line.startswith("- ") for line in entries["0.2.0"]))

    def test_a_local_edit_stops_the_update_with_a_list(self):
        (self.installed / "harness" / "cli.py").write_text("# changed here\n")
        (self.installed / "harness" / "extra.py").write_text("# added here\n")
        (self.installed / "bin" / "ach-check").unlink()
        (self.installed / "notes.txt").write_text("kept by hand\n")  # would be lost in the swap
        (self.installed / ".venv").mkdir()
        proc = self.update()
        self.assertEqual(proc.returncode, 1)
        for words in ("edited: harness/cli.py", "added: harness/extra.py", "removed or replaced: bin/ach-check",
                      "added: notes.txt", "added: .venv/"):
            self.assertIn(words, proc.stderr)
        self.assertEqual((self.installed / "harness" / "cli.py").read_text(), "# changed here\n")
        self.assertFalse((self.company / "harness.new").exists())

    def test_a_stop_between_the_renames_is_undone_by_the_next_run(self):
        self.installed.rename(self.company / "harness.old")  # stopped after the first rename
        (self.company / "harness.new").mkdir()
        (self.company / "harness.new" / "half.py").write_text("")
        proc = self.update()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("put harness.old/ back", proc.stdout)
        self.assertIn("removed the unfinished harness.new/", proc.stdout)
        self.assertEqual(update.local_changes(self.installed), [])

    def test_an_owners_own_harness_old_folder_is_never_deleted(self):
        (self.company / "harness.old").mkdir()
        (self.company / "harness.old" / "my-backup.txt").write_text("mine\n")
        proc = self.update()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("look by hand", proc.stderr)
        self.assertTrue((self.company / "harness.old" / "my-backup.txt").is_file())
        shutil.rmtree(self.company / "harness.old")
        (self.installed / "harness" / ".pytest_cache").mkdir()  # tool caches never stop an update
        self.assertEqual(self.update().returncode, 0)

    def test_a_stop_before_the_cleanup_is_finished_by_the_next_run(self):
        shutil.copytree(self.installed, self.company / "harness.old")  # stopped before harness.old/ was removed
        proc = self.update()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("removed harness.old/ left by a finished update", proc.stdout)
        self.assertFalse((self.company / "harness.old").exists())

    def test_links_and_missing_installs_are_refused(self):
        outside = self.base / "outside"
        outside.mkdir()
        (self.company / "harness.new").symlink_to(outside)
        proc = self.update()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("is a link", proc.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        (self.company / "harness.new").unlink()
        (self.company / "harness.old").write_text("a file in the way\n")
        proc = self.update()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("is a file, not a folder", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.company / "harness.new").exists())
        (self.company / "harness.old").unlink()
        manifest = json.loads((self.installed / "MANIFEST.json").read_text())
        manifest["files"]["../company.toml"] = "0" * 64  # a manifest that points outside
        (self.installed / "MANIFEST.json").write_text(json.dumps(manifest))
        self.assertIn("not a harness file", self.update().stderr)
        with self.assertRaises(InstallError):
            update.update(self.base / "empty-folder")

    def test_company_mode_is_the_default_in_the_installed_copy(self):
        check = self.installed / "bin" / "ach-check"
        self.assertEqual(run(check, "--help", env=self.env).returncode, 0)
        gen = run(self.installed / "bin" / "ach", "gen", env=self.env, cwd=self.company)
        self.assertEqual(gen.returncode, 0, gen.stderr)
        proc = run(check, env=self.env)
        out = proc.stdout + proc.stderr
        self.assertIn("harness manifest", out)
        self.assertNotIn("privacy lint", out)
        # The blank company sits under this test's temp folder, which may sit under a rules file of the
        # builder's machine; the runs folder check is the only group allowed to fail for that reason.
        failed = [line for line in proc.stdout.splitlines() if line.startswith("[FAIL]")]
        self.assertTrue(all(line.startswith("[FAIL] company table") for line in failed), out)
        (self.installed / "harness" / "cli.py").write_text("# changed\n")
        self.assertIn("edited: harness/cli.py", run(check, env=self.env).stdout)


class TestCompanyModeOnRealData(unittest.TestCase):
    def test_a_real_looking_email_passes_company_mode_but_not_the_privacy_lint(self):
        from harness.selfcheck import lints

        company = Path(tempfile.mkdtemp()) / "harbor-bikes"
        shutil.copytree(EXAMPLE, company, ignore=shutil.ignore_patterns("state"))
        address = "maya.lane" + "@" + "harborbikes-real" + ".com"  # split, so this file passes the lint itself
        line = f"Ask the owner at {address} before a refund."
        notes = company / "memory" / "shared" / "notes.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text(line + "\n")
        self.assertTrue(lints.scan_text_for_private_data("memory/shared/notes.md", [line]))  # repository mode
        env = dict(os.environ)
        env.pop("ACH_COMPANY_DIR", None)
        proc = run(ROOT / "bin" / "ach-check", "--company", company, env=env)
        out = proc.stdout + proc.stderr
        self.assertNotIn("privacy", out)
        for group in ("generated files", "role files", "harness manifest"):
            self.assertIn(f"[PASS] {group}", out)

    def test_company_mode_can_skip_the_runs_folder_check_and_says_so(self):
        """A company folder under a rules file fails the strict check; with --skip-runs-dir it passes, and
        one plain line says what was skipped and why it matters."""
        base = ROOT / ".tmp" / "company-mode"  # inside this project: its rules files sit above the folder
        base.mkdir(parents=True, exist_ok=True)
        company = Path(tempfile.mkdtemp(dir=base)) / "harbor-bikes"
        shutil.copytree(EXAMPLE, company, ignore=shutil.ignore_patterns("state", "runs"))
        env = dict(os.environ)
        env.pop("ACH_COMPANY_DIR", None)
        strict = run(ROOT / "bin" / "ach-check", "--company", company, env=env)
        self.assertEqual(strict.returncode, 1)
        self.assertIn("[FAIL] company table", strict.stdout)
        self.assertIn("runs_dir", strict.stdout)
        relaxed = run(ROOT / "bin" / "ach-check", "--company", company, "--skip-runs-dir", env=env)
        self.assertEqual(relaxed.returncode, 0, relaxed.stdout + relaxed.stderr)
        line = next(ln for ln in relaxed.stdout.splitlines() if ln.startswith("[PASS] company table"))
        self.assertIn("runs folder check skipped (--skip-runs-dir): real runs in this folder load the rules "
                      "files above it", line)
        refused = run(ROOT / "bin" / "ach-check", "--skip-runs-dir", env=env)  # not company mode
        self.assertEqual(refused.returncode, 1)
        self.assertIn("company mode only", refused.stderr)


if __name__ == "__main__":
    unittest.main()
