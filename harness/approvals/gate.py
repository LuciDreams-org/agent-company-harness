"""`ach gate push --repo <path>`: let a push through only when the checker passed this exact tree.

The checker's verdict record holds the repository path and the tree hash of HEAD, computed by the runner
(harness/runner/review.py). The gate takes the tree hash of HEAD now and looks for the newest checker verdict
on the same repository and tree. It passes only when that verdict is `pass`. No verdict, a newer `reject`,
or any change to the tree after the verdict refuses the push. As a git pre-push hook (`--hook`, the
go-live step in docs/GO-LIVE.md) it reads the pushed commits from the hook's input instead of HEAD.
"""

from __future__ import annotations

import re
import subprocess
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


ZERO = re.compile(r"0{40}|0{64}")
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _commit_tree(repo: Path, sha: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{sha}^{{tree}}"],
                          capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def check_hook(company_root: Path, repo: Path, hook_input: str) -> list[str]:
    """For a git pre-push hook: every ref being pushed must point at a commit whose tree the checker passed.
    The hook's input names the pushed commits (`<local ref> <local sha> <remote ref> <remote sha>` per
    line), so a push of a commit other than HEAD is judged by what is pushed. Only the tip of each ref is
    judged: the commits before it go out too (their history is public), so a company that wants each
    commit checked squashes first. A deletion is refused (it is not a checked tree). No lines means git has
    nothing to push (an up-to-date push), which passes. Returns the verdicts' task ids; raises GateError on
    the first refusal."""
    repo = Path(repo).resolve()
    lines = [line.split() for line in hook_input.splitlines() if line.strip()]
    found = []
    for parts in lines:
        if len(parts) != 4 or not SHA.fullmatch(parts[1]):
            raise GateError(f"the hook input line {' '.join(parts)[:80]!r} is not `ref sha ref sha`")
        if ZERO.fullmatch(parts[1]):
            raise GateError(f"{parts[2]}: a deletion is not a checked tree; a person pushes it with --no-verify")
        tree = _commit_tree(repo, parts[1])
        if not tree:
            raise GateError(f"{parts[1][:12]} is not a commit in {repo}")
        found.append(check_push(company_root, repo, tree=tree))
    return found


def check_push(company_root: Path, repo: Path, *, tree: str = "") -> str:
    """Returns the verdict's task id when the push may go; raises GateError otherwise. Without `tree`, the
    tree of HEAD is judged."""
    repo = Path(repo).resolve()
    tree = tree or tree_hash(str(repo))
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
