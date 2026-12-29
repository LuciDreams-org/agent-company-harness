"""Schema upgrades: each migration file has a probe; missing ones are applied on open, rows survive."""

import shutil
import tempfile
import unittest
from pathlib import Path

from harness.board import db


class TestMigrations(unittest.TestCase):
    def test_upgrade_keeps_rows(self):
        company = Path(tempfile.mkdtemp())
        old = Path(tempfile.mkdtemp())
        shutil.copy(db.MIGRATIONS / "0001_board.sql", old / "0001_board.sql")
        conn = db.connect(company, migrations=old)
        conn.execute(
            "INSERT INTO tasks (id, title, agent, source, created_by, created_at, updated_at) "
            "VALUES ('t-1', 'old row', 'ops', 'command', 'owner:maya', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')")
        conn.close()

        new = Path(tempfile.mkdtemp())
        shutil.copy(db.MIGRATIONS / "0001_board.sql", new / "0001_board.sql")
        (new / "0002_extra.sql").write_text(
            "-- probe: SELECT extra FROM tasks LIMIT 0\nALTER TABLE tasks ADD COLUMN extra TEXT NOT NULL DEFAULT '';\n")
        conn = db.connect(company, migrations=new)
        row = conn.execute("SELECT title, extra FROM tasks WHERE id = 't-1'").fetchone()
        conn.close()
        self.assertEqual((row["title"], row["extra"]), ("old row", ""))

        conn = db.connect(company, migrations=new)  # second open applies nothing
        self.assertEqual(db.apply_migrations(conn, new), [])
        conn.close()

    def test_file_without_probe_is_refused(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "0001_bad.sql").write_text("CREATE TABLE t (id TEXT);\n")
        with self.assertRaises(db.MigrationError):
            db.connect(Path(tempfile.mkdtemp()), migrations=folder)


if __name__ == "__main__":
    unittest.main()
