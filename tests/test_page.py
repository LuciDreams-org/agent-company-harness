"""The owner page (design section 16), built from the example company's made-up records. Every part is there in
order, a hostile record shows as text, and the page names no outside address and changes nothing."""

from __future__ import annotations

import re
import stat

from harness.company.table import load
from harness.page import build
from harness.testing import sample_state
from tests.support import CompanyTest

SECTIONS = ("Needs you now", "Agents", "Board by state", "Scheduled jobs", "Cost per day per agent", "Skills",
            "Notes and role file changes", "Timeline")


class TestOwnerPage(CompanyTest):
    def setUp(self) -> None:
        super().setUp()
        sample_state.fill(self.company, hostile=True)
        self.ach("scores", "trust")
        self.ach("page")
        self.path = self.company / "state" / build.PAGE
        self.html = self.path.read_text(encoding="utf-8")

    def test_every_part_is_there_in_order(self):
        found = re.findall(r'<section id="s(\d)"><h2>\d\. ([^<]+)</h2>', self.html)
        self.assertEqual([title for _, title in found], list(SECTIONS))
        for words in ("approval a-sample0001", "worked out by rule, not judged", "information only",
                      "Lowest brief scores", "stock-sync", "trust-score", "plain-words", "role file",
                      'id="f-who"', 'id="f-kind"', '<datalist id="f-who-list">'):
            self.assertIn(words, self.html)
        self.assertIn("<svg", self.html)  # the small charts
        self.assertRegex(self.html, r"<th>#</th>")  # numbered tables

    def test_a_hostile_record_is_shown_as_text(self):
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", self.html)
        self.assertNotIn('<script>alert', self.html)
        self.assertNotIn("<img", self.html)
        self.assertNotIn("<b>bold", self.html)
        self.assertEqual(self.html.count("<script"), 1)  # the page's own filter script only

    def test_the_page_names_no_outside_address_and_loads_nothing(self):
        self.assertIsNone(re.search(r"[a-z][a-z0-9+.-]*://", self.html, re.I), "an address with ://")
        tag_link = re.search(r"<[a-z][^>]*\s(src|href|action|srcset|formaction|poster|data)\s*=", self.html, re.I)
        self.assertIsNone(tag_link, "a tag that loads or links something")  # escaped record text has no "<"
        self.assertIsNone(re.search(r"@import|url\(", self.html), "a style that loads something")
        self.assertIn("default-src 'none'", self.html)
        self.assertRegex(self.html, r"script-src 'sha256-[A-Za-z0-9+/=]+'")

    def test_the_page_changes_nothing_and_is_for_the_owners_only(self):
        for tag in ("<form", "<button", "<a ", "<iframe", "<object", "<embed"):
            self.assertNotIn(tag, self.html)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertTrue(self.path.is_relative_to(self.company / "state"))

    def test_no_key_or_file_content_is_printed(self):
        (self.company / "prices.toml").write_text("# SECRET-MARKER\n")
        self.ach("page")
        html = self.path.read_text(encoding="utf-8")
        self.assertNotIn("SECRET-MARKER", html)
        self.assertNotIn("draft_path", html)
        self.assertNotIn("state/drafts/x", html)

    def test_odd_records_and_broken_company_files_do_not_stop_the_page(self):
        folder = self.company / "state" / "records"
        day_file = max(folder.glob("*.jsonl"))
        with day_file.open("a", encoding="utf-8") as out:  # records no harness writes: a number time, no time
            out.write('{"kind": "job_failure", "who": "job:x", "what": "x", "ts": 5}\n')
            out.write('{"kind": "job_failure", "who": "job:x", "what": "x"}\n')
            out.write('{"kind": "run_end", "who": "x\\"><script>alert(1)</script>", "what": "r", '
                      '"ts": "2026-12-29T09:00:00Z", "detail": {"usage": {"model": "m", "tokens_in": 5}}}\n')
        (self.company / "prices.toml").write_text("not toml [[")
        (self.company / "scores.toml").write_text("[trust]\nstart = 500\n")
        self.ach("page")
        html = self.path.read_text(encoding="utf-8")
        self.assertIn("prices not read", html)
        self.assertIn("trust scores not read", html)
        self.assertEqual(html.count("<script"), 1)
        self.assertIn("Timeline", html)

    def test_the_page_is_never_written_through_a_link(self):
        page_dir = self.company / "state" / "page"
        elsewhere = self.company.parent / "elsewhere"
        elsewhere.mkdir()
        self.path.unlink()
        page_dir.rmdir()
        page_dir.symlink_to(elsewhere)
        out = self.ach("page", check=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("not a plain folder", out.stdout + out.stderr)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_same_agent_has_the_same_colour_everywhere_with_its_name(self):
        colours = build.Colours(list(load(self.company).agents))
        social = colours.of["social"]
        swatch = f'<span class="sw" style="background:{social}"></span>social'
        self.assertGreater(self.html.count(swatch), 2)
        self.assertIn(f'stroke="{social}"', self.html)  # its trust line
        self.assertIn(f'fill="{social}"', self.html)  # its cost bars
