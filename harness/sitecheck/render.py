"""Render one page at one width and save a full-page screenshot.

Usage, through the browser launcher: `<launcher> render.py <page> <width> <out.png>`. The launcher is a
command that runs a Python with Playwright installed (the `ACH_BROWSER` environment variable names it). If
`PW_CHROME` is set, that browser binary is used.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HEIGHT = {True: 844, False: 800}  # phone, desktop
PHONE_MAX_WIDTH = 600


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: render.py <page> <width> <out.png>", file=sys.stderr)
        return 2
    page, width, out = argv[0], int(argv[1]), Path(argv[2])
    url = page if page.startswith(("http://", "https://", "file://")) else Path(page).resolve().as_uri()
    from playwright.sync_api import sync_playwright  # only the launcher's Python has it

    phone = width <= PHONE_MAX_WIDTH
    with sync_playwright() as p:
        options = {"executable_path": os.environ["PW_CHROME"]} if os.environ.get("PW_CHROME") else {}
        browser = p.chromium.launch(**options)
        try:
            context = browser.new_context(viewport={"width": width, "height": HEIGHT[phone]}, is_mobile=phone,
                                          has_touch=phone)
            tab = context.new_page()
            response = tab.goto(url, wait_until="load", timeout=30000)
            if response is not None and response.status >= 400:
                print(f"page answered {response.status}", file=sys.stderr)
                return 1
            out.parent.mkdir(parents=True, exist_ok=True)
            tab.screenshot(path=str(out), full_page=True)
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
