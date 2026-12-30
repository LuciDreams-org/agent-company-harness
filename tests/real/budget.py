"""Hard counter for real agent runs: they cost shared quota.

Every real run calls `spend(label)` first. It refuses unless ACH_REAL_RUNS=1, and refuses past the total
limit. The count is the number of lines in the local log (.tmp/real-runs.log), which is never committed
and never cleaned by the checks.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / ".tmp" / "real-runs.log"
TOTAL_LIMIT = 30


class BudgetError(RuntimeError):
    """A real run that must not start."""


def used() -> int:
    return len(LOG.read_text(encoding="utf-8").splitlines()) if LOG.is_file() else 0


def enabled() -> bool:
    return os.environ.get("ACH_REAL_RUNS") == "1"


def spend(label: str) -> int:
    if not enabled():
        raise BudgetError("real runs need ACH_REAL_RUNS=1")
    count = used()
    if count >= TOTAL_LIMIT:
        raise BudgetError(f"real-run budget spent: {count} of {TOTAL_LIMIT}")
    LOG.parent.mkdir(exist_ok=True)
    # Pad the log up to the status count so both agree before appending.
    existing = len(LOG.read_text(encoding="utf-8").splitlines()) if LOG.is_file() else 0
    with LOG.open("a", encoding="utf-8") as log:
        for _ in range(count - existing):
            log.write("earlier run (counted in the status file)\n")
        log.write(f"{datetime.now(UTC).isoformat(timespec='seconds')} {label}\n")
    return count + 1
