"""Copy the model router's ledger into `routing` records after each run (plan section 6, rule 16).

The ledger is the router's own file: JSON lines, each with `ts` (ISO time) and the chosen model, as the
SDD harness router writes them (`selected_model` and `baseline_model`; that ledger holds no dollar
amounts). A plain `model` key is read too, and a `saved_usd` number when a router writes one.

| # | Rule |
|---|---|
| 1 | The runner keeps how far it has read in `state/integrations/router-ledger.json` (byte place and a hash of the ledger's first line), under a lock. The place moves after each record, so a failure part way never copies a line twice. |
| 2 | After a run it copies every new complete line up to the run's end. A line inside the run's time window carries that run's id. An earlier line (an owner's session through the same router) is copied with no run id. When two runs overlap, the run that ends first takes the lines of the shared time. |
| 3 | A line a little after the run's end, or a half-written last line, waits for the next run. A line more than a day ahead of now (a router clock error) is copied with no run id, so it never holds back the lines after it. |
| 4 | A `ts` with no time zone is read as UTC (the SDD router writes UTC with a `Z`); a router that writes local time ahead of UTC would have its lines wait behind rule 3, so its clock must say UTC. A line that is not a JSON object with `ts` and a model, or is longer than 64 KiB, is skipped and counted in a note. |
| 5 | A ledger that is shorter than the place, or whose first line changed, was replaced and is read from its top. The ledger must be a plain file inside the company folder; a link is refused. |
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness import records
from harness.company.table import Company
from harness.integrations import config

MAX_LINES = 10_000  # per run; the rest waits for the next run
MAX_LINE_BYTES = 65_536
FUTURE = timedelta(days=1)


class LedgerError(ValueError):
    """The ledger cannot be read safely."""


def _place_file(company: Company) -> Path:
    return company.state / "integrations" / "router-ledger.json"


def _time(value: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _text(entry: dict, *keys: str) -> str:
    """The first of `keys` that holds text, as one short plain word (a model name)."""
    for key in keys:
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:60]
    return ""


def _ledger_path(company: Company, rel: str) -> Path:
    path = company.root / rel
    if path.is_symlink() or not path.resolve().is_relative_to(company.root.resolve()):
        raise LedgerError(f"the router ledger {rel} is a link or outside the company folder")
    return path


def _head(handle) -> str:
    handle.seek(0)
    return hashlib.sha256(handle.readline(MAX_LINE_BYTES)).hexdigest()


def _saved(place_file: Path) -> dict:
    try:
        saved = json.loads(place_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def copy(company: Company, *, run_id: str, task_id: str, started: datetime, ended: datetime) -> int:
    """Copy new ledger lines. Returns how many `routing` records were written. Does nothing when the router
    block is off or names no ledger."""
    router = next((b for b in config.load(company) if b.name == "router"), None)
    if router is None or not router.ledger:
        return 0
    ledger = _ledger_path(company, router.ledger)
    if not ledger.is_file():
        return 0
    place_file = _place_file(company)
    place_file.parent.mkdir(parents=True, exist_ok=True)
    for path in (place_file.parent, place_file, place_file.parent / ".lock"):
        if path.is_symlink():
            raise LedgerError(f"{path.relative_to(company.root)} is a link: refused")
    written = skipped = 0
    with (place_file.parent / ".lock").open("a") as lock, ledger.open("rb") as handle:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved, head, size = _saved(place_file), _head(handle), ledger.stat().st_size
        place = saved.get("place", 0)
        if (saved.get("ledger") != router.ledger or saved.get("head") != head or not isinstance(place, int)
                or isinstance(place, bool) or not 0 <= place <= size):
            place = 0  # first read, or the ledger was replaced or cut: start again from its top

        def save() -> None:  # a new file renamed into place: a crash never leaves half a place file
            tmp = place_file.with_name(f".{place_file.name}.{os.getpid()}")
            tmp.write_text(json.dumps({"ledger": router.ledger, "head": head, "place": place}) + "\n",
                           encoding="utf-8")
            os.replace(tmp, place_file)

        try:
            handle.seek(place)
            for _ in range(MAX_LINES):
                raw = handle.readline(MAX_LINE_BYTES)
                if not raw.endswith(b"\n"):
                    if len(raw) < MAX_LINE_BYTES:
                        break  # end of file, or a line the router is still writing
                    rest = raw  # an over-long line: skip it whole once it is complete, a chunk at a time
                    while rest and not rest.endswith(b"\n"):
                        rest = handle.readline(MAX_LINE_BYTES)
                    if not rest:
                        break  # still being written: wait
                    skipped += 1
                    place = handle.tell()
                    continue
                try:
                    entry = json.loads(raw)
                except ValueError:
                    entry = None
                moment = _time(entry.get("ts")) if isinstance(entry, dict) else None
                model = _text(entry, "selected_model", "model") if moment else ""
                if moment is None or not model:
                    skipped += 1
                    place = handle.tell()
                    continue
                far_ahead = moment > datetime.now(UTC) + FUTURE
                if moment > ended and not far_ahead:
                    break  # after this run: the next run copies it
                mine = started <= moment <= ended
                detail = {"model": model, "baseline": _text(entry, "baseline_model"),
                          "ledger_ts": str(entry["ts"])[:40]}
                usd = entry.get("saved_usd")
                if isinstance(usd, int | float) and not isinstance(usd, bool) and math.isfinite(usd):
                    detail["saved_usd"] = entry["saved_usd"]
                records.write(company.root, "routing", who="router", what=f"routed to {model}",
                              task_id=task_id if mine else "", run_id=run_id if mine else "", detail=detail)
                written += 1
                place = handle.tell()
        finally:
            save()  # how far the records written so far reach, even when one write failed
    if skipped:
        records.write(company.root, "note", who="runner", task_id=task_id, run_id=run_id,
                      what=f"{skipped} router ledger lines skipped: not a JSON object with ts and a model",
                      detail={"layer": "runner"})
    return written
