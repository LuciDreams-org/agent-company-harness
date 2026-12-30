"""The one fast check command. Runs every scripted check and exits non-zero on any failure.

Usage: bin/ach-check            default groups, no model call (company mode in an installed copy)
       bin/ach-check --company <folder>  company mode: table, generated files, role files, manifest
       bin/ach-check --company <folder> --skip-runs-dir  the same, without the runs folder check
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

from harness.install.install import InstallError
from harness.install.update import local_changes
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
    ("docs lint", _findings_group(lambda root: lints.em_dash_lint(root) + lints.reference_lint(root))),
    ("sql lint", _findings_group(lints.sql_lint)),
    ("unit and flow tests", lambda: _unittest("tests")),
    ("example company", _example_company),
    ("bug catalog", _findings_group(catalogs.bug_catalog_check)),
    ("sources", _findings_group(catalogs.sources_check)),
]


def installed() -> bool:
    """True in a company's installed copy (`<company>/harness/`), which has a manifest and no tests."""
    return (ROOT / "MANIFEST.json").is_file() and not (ROOT / "tests").is_dir()


SKIPPED_RUNS_DIR = ("runs folder check skipped (--skip-runs-dir): real runs in this folder load the rules "
                    "files above it")


def company_groups(company: Path, *, skip_runs_dir: bool = False) -> list[tuple[str, Callable[[], tuple[bool, str]]]]:
    """Company mode (plan section 4): the company's own data is real, so there is no privacy lint, bug
    catalog or sources group; the installed harness is checked against its manifest. `skip_runs_dir` is
    passed on to `ach company check`, for a folder that sits under a rules file while it is built and tried;
    the group's line then says so. The default is strict."""

    def ach(*args: str, said: str = "ok") -> Callable[[], tuple[bool, str]]:
        def run() -> tuple[bool, str]:
            proc = subprocess.run([sys.executable, str(ROOT / "bin" / "ach"), *args, "--company", str(company)],
                                  cwd=company, env=_tmp_env_for(company), capture_output=True, text=True)
            if proc.returncode != 0:
                return False, f"ach {' '.join(args)} failed:\n{proc.stdout}{proc.stderr}"
            return True, said
        return run

    table = (ach("company", "check", "--skip-runs-dir", said=f"ok; {SKIPPED_RUNS_DIR}") if skip_runs_dir
             else ach("company", "check"))

    def manifest() -> tuple[bool, str]:
        harness_copy = company / "harness"
        if not (harness_copy / "MANIFEST.json").is_file():
            return True, "no installed copy in this company folder (the harness runs from a checkout)"
        try:
            changes = local_changes(harness_copy)
        except (InstallError, OSError) as exc:
            return False, str(exc)
        return (False, "\n".join(changes)) if changes else (True, "every harness file matches its manifest")

    return [("company table", table), ("generated files", ach("gen", "--check")),
            ("role files", ach("roles", "check")), ("harness manifest", manifest)]


def _tmp_env_for(company: Path) -> dict[str, str]:
    """Company mode keeps temporary files in the company's own `state/tmp/`, never in the harness copy."""
    env = dict(os.environ)
    tmp = company / "state" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env["TMPDIR"] = str(tmp)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ach-check")
    parser.add_argument("--real", action="store_true", help="run the tagged real-run suite")
    parser.add_argument("--browser", action="store_true", help="run the tagged browser suite")
    parser.add_argument("--company", type=Path,
                        help="company mode for this company folder (the default in an installed copy)")
    parser.add_argument("--skip-runs-dir", action="store_true",
                        help="company mode only: skip the runs folder check (for a folder under a rules file "
                             "while it is built and tried; real runs there load those rules files)")
    args = parser.parse_args(argv)
    company_mode = bool(args.company or installed())
    if args.skip_runs_dir and not company_mode:
        print("ach-check: --skip-runs-dir is for company mode only", file=sys.stderr)
        return 1

    if (args.real or args.browser) and (args.company or installed()):
        print("ach-check: the real-run and browser suites run from a checkout of the harness repository, "
              "not in company mode", file=sys.stderr)
        return 1
    if args.company or installed():
        company = (args.company or ROOT.parent).resolve()
        if not (company / "company.toml").is_file():
            print(f"ach-check: {company} has no company.toml", file=sys.stderr)
            return 1
        groups = company_groups(company, skip_runs_dir=args.skip_runs_dir)
    elif args.real:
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
