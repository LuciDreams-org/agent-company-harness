"""`ach gate push --repo <path>`: let a push through only when the checker passed this exact tree.

The checker's verdict record holds the repository path and the tree hash of HEAD, computed by the runner
(harness/runner/review.py). The gate takes the tree hash of HEAD now and looks for the newest checker verdict
on the same repository and tree. It passes only when that verdict is `pass`. No verdict, a newer `reject`,
or any change to the tree after the verdict refuses the push. Wiring it as a git pre-push hook in a site
repository is a go-live step (docs/GO-LIVE.md, wave 7).
"""

from __future__ import annotations

from pathlib import Path

from harness import records
from harness.runner.review import tree_hash


class GateError(ValueError):
    """The push is refused."""


def _same(a: str, b: Path) -> bool:
    try:
        return Path(a).resolve() == b
    except (OSError, ValueError):
        return False


def check_push(company_root: Path, repo: Path) -> str:
    """Returns the verdict's task id when the push may go; raises GateError otherwise."""
    repo = Path(repo).resolve()
    tree = tree_hash(str(repo))
    if not tree:
        raise GateError(f"{repo} is not a git repository with a commit")
    newest = None
    for record in records.read(Path(company_root), kind="verdict"):
        detail = record.get("detail") or {}
        if record.get("who") == "checker" and detail.get("tree") == tree and _same(str(detail.get("repo", "")), repo):
            newest = record
    if newest is None:
        raise GateError(f"no checker verdict for tree {tree[:12]}: the checker must pass this exact tree")
    if newest.get("ended") != "pass":
        raise GateError(f"the newest checker verdict for tree {tree[:12]} is {newest.get('ended')}")
    return str(newest.get("task_id", ""))
