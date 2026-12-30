"""The owner page (design section 16) with a real browser: pictures of the owner page at desktop and phone width, built from the
example company's made-up records with the harness's own page-picture command (`ach sitecheck`).

Runs only in the tagged browser suite (`bin/ach-check --browser`), with `ACH_BROWSER` naming a launcher.
"""

import os
import unittest

from harness.company.table import load
from harness.page import build
from harness.testing import sample_state
from tests.browser.test_site_check_real import png_size
from tests.support import CompanyTest


@unittest.skipUnless(os.environ.get("ACH_SUITE") == "browser", "browser suite only: bin/ach-check --browser")
class TestOwnerPageReal(CompanyTest):
    def test_the_page_renders_at_both_widths(self):
        if not os.environ.get("ACH_BROWSER"):
            self.fail("ACH_BROWSER is not set: the browser suite needs a launcher")
        sample_state.fill(self.company, hostile=True)
        self.ach("scores", "trust")
        self.ach("page")
        page = self.company / "state" / build.PAGE
        shots = self.company.parent / "page-shots"
        self.ach("sitecheck", str(page), "--out", str(shots))
        company = load(self.company)
        desktop, phone = png_size(shots / "desktop.png"), png_size(shots / "phone.png")
        self.assertEqual(desktop[0], company.desktop_width)
        self.assertLessEqual(phone[0], company.phone_width * 3)  # a phone screenshot may be at device scale
        self.assertGreater(desktop[1], 1000)  # the whole page, not an empty one
