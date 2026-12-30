"""The self checks must catch planted findings and pass on clean text."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness.selfcheck import catalogs, lints

ROOT = Path(__file__).resolve().parents[1]


class TestPrivacyScan(unittest.TestCase):
    def scan(self, text):
        return lints.scan_text_for_private_data("x.md", [text])

    def test_example_email_is_clean(self):
        self.assertEqual(self.scan("write to owner@example.com"), [])

    def test_real_looking_email_is_found(self):
        self.assertEqual(len(self.scan("write to someone@" + "realshop.io")), 1)

    def test_documentation_address_is_clean(self):
        self.assertEqual(self.scan("host 192.0.2.10 and 127.0.0.1"), [])

    def test_other_address_is_found(self):
        self.assertEqual(len(self.scan("host " + "10." + "1.2.3")), 1)

    def test_version_number_is_not_an_address(self):
        self.assertEqual(self.scan("python 3.13.5 and 1.2.3.456"), [])

    def test_home_path_is_found(self):
        self.assertEqual(len(self.scan("see /" + "home/someone/file")), 1)

    def test_key_pattern_is_found(self):
        self.assertEqual(len(self.scan("token " + "gh" + "p_" + "a" * 30)), 1)


class TestOtherLints(unittest.TestCase):
    def test_sql_lint_refuses_non_portable_words(self):
        found = lints.scan_sql("m.sql", "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT);")
        self.assertEqual(len(found), 1)

    def test_sql_lint_ignores_comments(self):
        self.assertEqual(lints.scan_sql("m.sql", "-- no AUTOINCREMENT here\nSELECT 1;"), [])

    def test_sql_lint_refuses_limit_in_update(self):
        self.assertEqual(len(lints.scan_sql("q.py", "UPDATE tasks SET a=1 WHERE b=2 LIMIT 1")), 1)

    def test_migration_needs_probe_line(self):
        found = lints.scan_migration("m.sql", "CREATE TABLE t (id TEXT);")
        self.assertEqual(len(found), 1)

    def test_migration_allow_list(self):
        text = "-- probe: SELECT id FROM t LIMIT 0\nCREATE TABLE t (id TEXT);\nDROP TABLE t;\n"
        self.assertEqual(len(lints.scan_migration("m.sql", text)), 1)
        text = "-- probe: SELECT x FROM t LIMIT 0\nALTER TABLE t ADD COLUMN x TEXT;\n"
        self.assertEqual(lints.scan_migration("m.sql", text), [])

    def test_overlap_with_reference_is_found(self):
        tmp = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(tmp)], check=True)
        ref = Path(tempfile.mkdtemp())
        shared = "\n".join(f"line number {i} of a shared passage" for i in range(10))
        (ref / "a.txt").write_text(shared)
        (tmp / "b.txt").write_text("intro text here\n" + shared)
        self.assertEqual(len(lints.overlap_lint(tmp, ref)), 1)
        (tmp / "b.txt").write_text("intro text here\nsomething else entirely\n")
        self.assertEqual(lints.overlap_lint(tmp, ref), [])

    def test_probe_must_read_a_table(self):
        found = lints.scan_migration("m.sql", "-- probe: SELECT 1\nCREATE TABLE t (id TEXT);\n")
        self.assertEqual(len(found), 1)

    def test_bad_byte_does_not_hide_a_file(self):
        tmp = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(tmp)], check=True)
        (tmp / "notes.txt").write_bytes(b"\xff\xfe stray bytes\nwrite to someone@" + b"realcompany.co\n")
        self.assertEqual(len(lints.privacy_lint(tmp)), 1)

    def test_a_pointer_to_a_file_or_question_a_clone_lacks_is_found(self):
        tmp = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(tmp)], check=True)
        lines = ["see docs/QUESTIONS" + ".md", "as in question" + " 10", "per requirements" + " 4.3",
                 "Round 3" + ", item 1", "listed in the questions" + " file", "see docs/DECISIONS.md, decision 4",
                 "status `question` goes to a person", "review rounds 2 and 3"]
        (tmp / "guide.md").write_text("\n".join(lines) + "\n")
        found = lints.reference_lint(tmp)
        self.assertEqual([f.line for f in found], [1, 2, 3, 4, 5])

    def test_deleted_private_data_in_history_is_found(self):
        tmp = Path(tempfile.mkdtemp())
        git = ["git", "-C", str(tmp), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", str(tmp)], check=True)
        (tmp / "a.txt").write_text("contact: someone@" + "realcompany.co\n")
        subprocess.run([*git, "add", "a.txt"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "add"], check=True)
        (tmp / "a.txt").write_text("clean now\n")
        subprocess.run([*git, "commit", "-q", "-am", "clean"], check=True)
        self.assertEqual(lints.privacy_lint(tmp), [])
        self.assertEqual(len(lints.git_history_lint(tmp)), 1)

    def test_repository_is_clean(self):
        self.assertEqual(lints.privacy_lint(ROOT), [])
        self.assertEqual(lints.git_history_lint(ROOT), [])
        self.assertEqual(lints.tracked_local_lint(ROOT), [])
        self.assertEqual(lints.em_dash_lint(ROOT), [])
        self.assertEqual(lints.sql_lint(ROOT), [])


class TestCatalogs(unittest.TestCase):
    def make_repo(self, catalog_row):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "docs").mkdir()
        (tmp / "tests").mkdir()
        (tmp / "tests" / "test_a.py").write_text("class TestA:\n    def test_one(self):\n        pass\n")
        (tmp / "docs" / "BUG-CATALOG.md").write_text(
            "# Bugs\n\n| # | Bug | Test |\n|---|---|---|\n" + catalog_row + "\n"
        )
        return tmp

    def test_row_with_existing_test_passes(self):
        repo = self.make_repo("| 1 | a bug | `tests/test_a.py::TestA.test_one` |")
        self.assertEqual(catalogs.bug_catalog_check(repo), [])

    def test_row_with_missing_test_fails(self):
        repo = self.make_repo("| 1 | a bug | `tests/test_a.py::TestA.test_two` |")
        self.assertEqual(len(catalogs.bug_catalog_check(repo)), 1)

    def test_row_without_test_fails(self):
        repo = self.make_repo("| 1 | a bug | none |")
        self.assertEqual(len(catalogs.bug_catalog_check(repo)), 1)

    def test_vendored_bytecode_is_not_a_vendored_file(self):
        repo = Path(tempfile.mkdtemp())
        (repo / "harness").mkdir()
        (repo / "docs").mkdir()
        (repo / "NOTICE").write_text("notice\n")
        cache = repo / "vendor" / "sdd-harness" / "__pycache__"
        cache.mkdir(parents=True)
        (cache.parent / "a.py").write_text("# Adapted from sdd-harness: a.sh\n")
        (cache / "a.cpython-313.pyc").write_bytes(b"\x00bytecode")
        (repo / "docs" / "SOURCES.md").write_text("| 1 | `vendor/sdd-harness/a.py` | a.sh | x |\n")
        self.assertEqual(catalogs.sources_check(repo), [])
        (cache.parent / "b.py").write_text("print(1)\n")
        self.assertEqual(len(catalogs.sources_check(repo)), 2)  # not listed, and no source line


class TestCommandLine(unittest.TestCase):
    def test_unknown_command_exits_2(self):
        proc = subprocess.run([sys.executable, str(ROOT / "bin" / "ach"), "nope"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown command", proc.stderr)

    def test_temp_folder_is_inside_project(self):
        self.assertTrue(Path(tempfile.gettempdir()).resolve().is_relative_to(ROOT))


if __name__ == "__main__":
    unittest.main()
