"""Design check 10 with a real browser: `ach sitecheck` renders a fixture page at desktop and phone width.

Runs only in the tagged browser suite (`bin/ach-check --browser`), with `ACH_BROWSER` naming a launcher that
runs a Python with Playwright (and `PW_CHROME` naming the browser binary, if the launcher needs it).
"""

import os
import struct
import unittest
from pathlib import Path

from harness.company.table import load
from tests.support import CompanyTest

PAGE = """<!doctype html>
<html><head><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  body { margin: 0; font-family: sans-serif; }
  .cols { display: flex; gap: 16px; padding: 16px; }
  .cols div { flex: 1; height: 300px; background: #2a6f97; color: white; padding: 8px; }
  @media (max-width: 600px) { .cols { flex-direction: column; } }
</style></head>
<body><h1>Spring service week</h1>
<div class="cols"><div>Tune-up</div><div>Brakes</div><div>Wheels</div></div></body></html>
"""


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError(f"{path.name} is not a PNG")
    return struct.unpack(">II", data[16:24])


@unittest.skipUnless(os.environ.get("ACH_SUITE") == "browser", "browser suite only: bin/ach-check --browser")
class TestRealSiteCheck(CompanyTest):
    def test_both_widths_are_rendered_and_saved(self):
        if not os.environ.get("ACH_BROWSER"):
            self.fail("ACH_BROWSER is not set: the browser suite needs a launcher")
        page = self.company.parent / "page.html"
        page.write_text(PAGE)
        out = self.company.parent / "shots"
        proc = self.ach("sitecheck", str(page), "--out", str(out))
        self.assertIn("desktop.png", proc.stdout)
        company = load(self.company)
        desktop_w, desktop_h = png_size(out / "desktop.png")
        phone_w, phone_h = png_size(out / "phone.png")
        self.assertEqual(desktop_w, company.desktop_width)
        self.assertEqual(phone_w, company.phone_width)
        # The three columns stack on the phone, so its page is taller than the desktop one.
        self.assertGreater(phone_h, desktop_h)
        missing = self.ach("sitecheck", str(self.company.parent / "no-such-page.html"), "--out",
                           str(self.company.parent / "shots2"), check=False)
        self.assertNotEqual(missing.returncode, 0)


if __name__ == "__main__":
    unittest.main()
