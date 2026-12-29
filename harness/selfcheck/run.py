"""The one fast check command. Runs every scripted check and exits non-zero on any failure.

Usage: bin/ach-check            default groups, no model call
       bin/ach-check --real     tagged real-run suite (needs ACH_REAL_RUNS=1)
       bin/ach-check --browser  tagged browser suite (needs Playwright)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from harness.selfcheck import catalogs, lints

ROOT = Path(__file__).resolve().parents[2]


def _tmp_env() -> dict[str, str]:
    """Every temporary file stays inside the project, never in the system temp folder."""
    tmp = ROOT / ".tmp"
    tmp.mkdir(exist_ok=True)
    env = dict(os.environ)
    env["TMPDIR"] = str(tmp)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(ROOT)
    return env


def _unittest(start: str, extra_env: dict[str, str] | None = None) -> tuple[bool, str]:
    env = _tmp_env()
    env.update(extra_env or {})
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", start, "-t", "."],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    tail = proc.stderr.strip().splitlines()[-1:] if proc.stderr.strip() else [""]
    if proc.returncode != 0:
        return False, proc.stderr
    return True, tail[0]


def _findings_group(fn: Callable[[Path], list[lints.Finding]]) -> Callable[[], tuple[bool, str]]:
    def run() -> tuple[bool, str]:
        findings = fn(ROOT)
        if findings:
            return False, "\n".join(str(f) for f in findings)
        return True, "clean"

    return run


def _example_company() -> tuple[bool, str]:
    example = ROOT / "examples" / "harbor-bikes"
    if not (example / "company.toml").is_file():
        return False, "examples/harbor-bikes/company.toml missing"
    # The example sits inside this repository, so a rules file above it may exist on a builder's machine:
    # the runs folder check is skipped here and covered by tests/test_company.py instead.
    commands = [["company", "check", "--skip-runs-dir"], ["gen", "--check"], ["roles", "check"]]
    out = []
    for args in commands:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "ach"), *args, "--company", str(example)],
            cwd=ROOT,
            env=_tmp_env(),
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            return False, f"ach {' '.join(args)} failed:\n{proc.stdout}{proc.stderr}"
        out.append(f"{' '.join(args)}: ok")
    return True, "; ".join(out)


DEFAULT_GROUPS: list[tuple[str, Callable[[], tuple[bool, str]]]] = [
    ("privacy lint", _findings_group(lambda root: (
        lints.privacy_lint(root) + lints.git_history_lint(root)
        + lints.tracked_local_lint(root) + lints.overlap_lint(root)))),
    ("docs lint", _findings_group(lints.em_dash_lint)),
    ("sql lint", _findings_group(lints.sql_lint)),
    ("unit and flow tests", lambda: _unittest("tests")),
    ("example company", _example_company),
    ("bug catalog", _findings_group(catalogs.bug_catalog_check)),
    ("sources", _findings_group(catalogs.sources_check)),
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ach-check")
    parser.add_argument("--real", action="store_true", help="run the tagged real-run suite")
    parser.add_argument("--browser", action="store_true", help="run the tagged browser suite")
    args = parser.parse_args(argv)

    if args.real:
        groups = [("real-run suite", lambda: _unittest("tests/real", {"ACH_SUITE": "real"}))]
    elif args.browser:
        groups = [("browser suite", lambda: _unittest("tests/browser", {"ACH_SUITE": "browser"}))]
    else:
        groups = DEFAULT_GROUPS

    failed = 0
    for name, run in groups:
        ok, detail = run()
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail.splitlines()[0] if ok and detail else ''}")
        if not ok:
            failed += 1
            print(detail)
    print(f"\n{len(groups) - failed} of {len(groups)} groups passed.")
    if failed:
        print("CHECK FAILED", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
