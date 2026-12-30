"""Brief quality: fixed points for the brief of a task one agent files for another, and of a helper an agent
starts (docs/DESIGN.md section 16). Worked out by rule, not judged: no model.

Four dimensions, 1 to 5 each; the score is their mean, to one decimal.

| # | Dimension | From | Points |
|---|---|---|---|
| 1 | context | the SDD harness prompt-quality hook (`context_provision`) | 2; +1 names a file or path; +1 says what exists or was tried; +1 at least 30 words |
| 2 | ask | the hook (`request_specificity`) | 2; -1 vague words ("look at", "something", "maybe"); +1 an action verb; +1 "the <word> <thing>"; -1 under 10 words |
| 3 | scope | the hook (`scope_management`) | 2; +2 a limit ("only", "do not", "leave"); +1 an output form ("report", "list", "as json"); -1 "everything", "any file" |
| 4 | done | own | 2; +2 says what done looks like ("done when", "expected", "should return", "acceptance"); +1 a number or limit ("at most", a digit); -1 under 10 words |

The hook's fifth and sixth dimensions (information timing, correction quality) fit a chat prompt, not a
brief, and are left out. A later judge that reads work with a model may add its own dimension to `DIMENSIONS`
here; nothing of it is built.
"""

from __future__ import annotations

import importlib.util
from functools import cache
from pathlib import Path
from types import ModuleType

from harness import records

VENDORED = Path(__file__).resolve().parents[2] / "vendor" / "sdd-harness" / "prompt_quality.py"
DIMENSIONS = ("context", "ask", "scope", "done")
MARK = "worked out by rule, not judged"
MAX_BRIEF_CHARS = 20_000
DONE_PHRASES = ("done when", "done means", "finished when", "is done", "acceptance", "expected", "should return",
                "must include", "must contain", "success", "deliver", "the result", "report back", "a file named")


@cache
def vendored() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ach_vendor_prompt_quality", VENDORED)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {VENDORED}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _done(pq: ModuleType, text, words: list[str]) -> int:
    s = 2
    if text.has(*DONE_PHRASES):
        s += 2
    if text.has("at most", "at least", "no more than", "within") or any(c.isdigit() for c in text.raw):
        s += 1
    if len(words) < 10:
        s -= 1
    return max(1, min(s, 5))


def score(brief: str) -> dict:
    """{"score": mean, "dims": {dimension: points}}."""
    pq = vendored()
    raw = (brief or "")[:MAX_BRIEF_CHARS]
    words = raw.split()
    text = pq.Text(raw.lower())
    dims = {"context": pq.score_context_provision(text, words), "ask": pq.score_request_specificity(text, words),
            "scope": pq.score_scope_management(text, words), "done": _done(pq, text, words)}
    return {"score": round(sum(dims.values()) / len(dims), 1), "dims": dims}


def record(company_root: Path, brief: str, *, who: str, task_id: str, kind: str, by: str, to: str,
           run_id: str = "") -> dict:
    """Score a brief and keep it as a `score` record. `kind` is `task` (filed for another agent) or `helper`."""
    found = score(brief)
    records.write(company_root, "score", who=who, task_id=task_id, run_id=run_id,
                  what=f"brief of a {kind} from {by} to {to or '?'}: {found['score']}/5 ({MARK})",
                  ended=found["score"], detail={"type": "brief", "brief_of": kind, "by": by, "to": to, **found})
    return found
