"""Opening the board database and applying migrations.

The first build uses SQLite (standard library, a file under state/, no server, no root).
Each migration file starts with `-- probe: SELECT ...`, a query that succeeds only when the migration is
already applied. On open, every file whose probe fails is applied, in name order. No ledger table.
SQL uses `?` placeholders; a Postgres adapter would translate them. Connection settings that are not SQL
(busy timeout, foreign keys) are set here, never in the migration files.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
BUSY_TIMEOUT_MS = 30_000


class MigrationError(RuntimeError):
    """A migration file is malformed or failed to apply."""


def db_path(company: Path) -> Path:
    return company / "state" / "board.sqlite"


PROBE_PREFIX = "-- probe: SELECT "
MISSING = ("no such table", "no such column")


def _probe(conn: sqlite3.Connection, sql_file: Path) -> bool:
    """True when the migration is already applied. Only a missing table or column means "not applied";
    any other error (a locked file, say) is raised, never taken as a reason to apply again."""
    lines = sql_file.read_text(encoding="utf-8").splitlines()
    first = lines[0] if lines else ""
    if not first.startswith(PROBE_PREFIX) or " FROM " not in first.upper():
        raise MigrationError(f"{sql_file.name}: first line must be '{PROBE_PREFIX}<column> FROM <table> ...'")
    try:
        conn.execute(first[len("-- probe: "):])
    except sqlite3.OperationalError as exc:
        if str(exc).startswith(MISSING):
            return False
        raise MigrationError(f"{sql_file.name}: probe failed: {exc}") from exc
    return True


def apply_migrations(conn: sqlite3.Connection, folder: Path = MIGRATIONS) -> list[str]:
    applied = []
    for sql_file in sorted(folder.glob("*.sql")):
        if _probe(conn, sql_file):
            continue
        try:
            with conn:
                conn.executescript("BEGIN;\n" + sql_file.read_text(encoding="utf-8") + "\nCOMMIT;")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if _probe(conn, sql_file):  # another process applied it first
                continue
            raise MigrationError(f"{sql_file.name}: {exc}") from exc
        if not _probe(conn, sql_file):
            raise MigrationError(f"{sql_file.name}: probe still fails after applying")
        applied.append(sql_file.name)
    return applied


def connect(company: Path, migrations: Path = MIGRATIONS) -> sqlite3.Connection:
    path = db_path(company)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")  # sqlite-only connection setting
    conn.execute("PRAGMA foreign_keys = ON")  # sqlite-only connection setting
    apply_migrations(conn, migrations)
    return conn
