"""`ach sitecheck <page> --out <folder>`: desktop and phone screenshots of a page.

Runs `render.py` twice through the browser launcher named in `ACH_BROWSER` (a command, split like a shell
line), at `[site_check]` desktop_width and phone_width. Writes `<out>/desktop.png` and `<out>/phone.png` and
fails unless both exist and are not empty. Without `ACH_BROWSER` it fails with "UNPROVEN".
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
from pathlib import Path

from harness.cli import add_company_arg, company_of
from harness.company.table import load

RENDER = Path(__file__).resolve().with_name("render.py")
TIMEOUT_S = 120


class SiteCheckError(ValueError):
    """The site check could not make both screenshots."""


def site_check(page: str, out: Path, *, desktop_width: int, phone_width: int) -> dict[str, Path]:
    launcher = shlex.split(os.environ.get("ACH_BROWSER", ""))
    if not launcher:
        raise SiteCheckError("UNPROVEN: set ACH_BROWSER to a launcher that runs Python with Playwright")
    out.mkdir(parents=True, exist_ok=True)
    shots = {}
    for name, width in (("desktop", desktop_width), ("phone", phone_width)):
        target = out / f"{name}.png"
        target.unlink(missing_ok=True)  # an old screenshot must not pass for a new one
        try:
            proc = subprocess.run([*launcher, str(RENDER), page, str(width), str(target)], capture_output=True,
                                  text=True, errors="replace", timeout=TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SiteCheckError(f"{name} render did not run: {exc}") from exc
        if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
            raise SiteCheckError(f"{name} screenshot missing (exit {proc.returncode}): {' | '.join(tail)}")
        shots[name] = target
    return shots


def cmd_sitecheck(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    shots = site_check(args.page, Path(args.out), desktop_width=company.desktop_width,
                       phone_width=company.phone_width)
    for name, path in shots.items():
        print(f"{name}: {path}")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    s = subparsers.add_parser("sitecheck", help="save desktop and phone screenshots of a page")
    s.add_argument("page", help="a URL or a local HTML file")
    s.add_argument("--out", required=True, help="folder for desktop.png and phone.png")
    add_company_arg(s)
    s.set_defaults(func=cmd_sitecheck)
