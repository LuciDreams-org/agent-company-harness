"""Design section 16: cost per run and agent, trust score, run quality and brief quality. All worked out by script from
the records, with no model call. Every figure and name here is made up."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness import cost, records
from harness.board import db
from harness.board import tasks as board
from harness.company.table import load
from harness.scores import brief, quality, trust
from harness.scores.events import count
from tests.support import ROOT, CompanyTest, done_step

YESTERDAY = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d")


def at(day: str, hour: int = 9) -> str:
    return f"{day}T{hour:02d}:00:00Z"


class TestCost(CompanyTest):
    def run_task(self, title: str, **step) -> str:
        self.plan({title: [{**done_step(), **step}]})
        task_id = self.ach("task", "add", "--agent", "finance", "--kind", "report", "--title", title).stdout.strip()
        self.ach("runner", "tick", "--wait")
        return task_id

    def run_end(self, task_id: str) -> dict:
        [end] = [r for r in records.read(self.company, task_id=task_id, kind="run_end") if r["who"] == "finance"]
        return end

    def test_a_run_keeps_what_the_model_program_reports_and_cost_marks_it_reported(self):
        task_id = self.run_task("stock count")
        usage = self.run_end(task_id)["detail"]["usage"]
        self.assertEqual(usage, {"model": "stub-model", "tokens_in": 1200, "tokens_out": 300, "cached_tokens": 5000,
                                 "cache_write_tokens": 0, "turns": 3, "cost_usd": 0.0125})
        out = self.ach("cost").stdout
        self.assertIn("finance: 0.01 USD (reported), 1 calls, 6500 tokens", out)
        self.assertRegex(out, r"Total: \d+\.\d\d USD")

    def test_no_reported_cost_is_worked_out_from_the_price_of_the_day(self):
        (self.company / "prices.toml").write_text(
            '[[price]]\nmodel = "stub-model"\nfrom = "2026-01-01"\nin = 3.0\nout = 15.0\ncache_read = 0.3\n'
            'cache_write = 3.75\n\n[[price]]\nmodel = "stub-model"\nfrom = "2026-06-01"\nin = 6.0\nout = 30.0\n'
            'cache_read = 0.6\ncache_write = 7.5\n')
        usage = {"model": "stub-model", "tokens_in": 1_000_000, "tokens_out": 0, "cached_tokens": 0}
        table = cost.prices(self.company)
        self.assertEqual(cost.priced(usage, "2026-03-01", table), (3.0, cost.WORKED_OUT))  # an old run keeps its price
        self.assertEqual(cost.priced(usage, "2026-07-01", table), (6.0, cost.WORKED_OUT))
        self.assertEqual(cost.priced(usage, "2025-12-31", table), (None, cost.UNKNOWN))  # before any price: unknown
        task_id = self.run_task("no cost reported", usage={"total_cost_usd": None})
        self.assertNotIn("cost_usd", self.run_end(task_id)["detail"]["usage"])
        self.assertIn("(worked out)", self.ach("cost").stdout)

    def test_an_unknown_model_shows_tokens_only_and_never_a_guess(self):
        self.run_task("unknown model", usage={"model": "some-new-model", "total_cost_usd": None})
        out = self.ach("cost").stdout
        self.assertIn("finance: 0.00 USD (unknown), 1 calls, 6500 tokens; 1 with cost unknown (tokens only)", out)

    def test_broken_or_forged_figures_are_dropped(self):
        self.assertEqual(cost.clean({"model": "m<x>", "tokens_in": -1, "tokens_out": True, "cached_tokens": 10**11,
                                     "turns": 2.5, "cost_usd": float("nan")}), {})
        self.assertEqual(cost.clean({"cost_usd": 10**6}), {})
        self.assertEqual(cost.usage_of_text('{"type": "result", "total_cost_usd": "1.0", "usage": "x"}\nnot json'), {})

    def test_a_bad_price_table_is_refused_by_name(self):
        (self.company / "prices.toml").write_text('[[price]]\nmodel = "m"\nfrom = "June"\nin = 1\nout = 1\n'
                                                  'cache_read = 1\ncache_write = 1\n')
        with self.assertRaisesRegex(cost.PriceError, "`from` must be a date"):
            cost.prices(self.company)
        for day in ("2026-99-99", "２０２６-01-01"):  # not a calendar day; not plain digits
            (self.company / "prices.toml").write_text(f'[[price]]\nmodel = "m"\nfrom = "{day}"\nin = 1\nout = 1\n'
                                                      'cache_read = 1\ncache_write = 1\n', encoding="utf-8")
            with self.assertRaisesRegex(cost.PriceError, "`from` must be a date"):
                cost.prices(self.company)

    def test_a_worked_out_cost_past_the_bound_is_unknown(self):
        table = {"m": [{"from": "2026-01-01", "in": 1000.0, "out": 1000.0, "cache_read": 0.0, "cache_write": 0.0}]}
        self.assertEqual(cost.priced({"model": "m", "tokens_in": 10**9}, "2026-02-01", table), (None, cost.UNKNOWN))

    def test_the_harness_own_model_calls_are_kept_as_model_call_records(self):
        from harness import model

        model.ask(self.company, {"model": "harness.testing.fakes:FakeModel"}, "hello", who="job:skills-nightly")
        [call] = list(records.read(self.company, kind="model_call"))
        self.assertEqual(call["who"], "job:skills-nightly")
        self.assertEqual(call["detail"]["usage"]["cost_usd"], 0.004)
        spent: dict = {}
        model.ask(self.company, {"model": "harness.testing.fakes:FakeModel"}, "hi", call_root=self.company.parent,
                  usage=spent)
        self.assertEqual(spent["model"], "stub-model")  # inside a run: carried, no record written
        self.assertEqual(len(list(records.read(self.company, kind="model_call"))), 1)

    def test_the_daily_report_has_a_cost_part_and_ends_with_the_page_line(self):
        for title in ("one", "two", "three", "four"):
            self.run_task(title)
        self.ach("report", "daily", "--no-post")
        text = max((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        part = text.split("## 9. Cost")[1].split("## 10.")[0]
        self.assertIn("finance:", part)
        self.assertIn("Total:", part)
        self.assertEqual(part.count("most costly task"), 3)
        self.assertTrue(text.rstrip().splitlines()[-1].startswith("Owner page: state/page/index.html"))
        self.assertTrue((self.company / "state" / "page" / "index.html").is_file())


class TestTrust(CompanyTest):
    def setUp(self) -> None:
        super().setUp()
        conn = db.connect(self.company)
        with conn:
            self.task = board.add(conn, self.company, title="t", agent="social", source="command",
                                  created_by="owner:maya")["id"]
        conn.close()

    def verdict(self, ended: str, round_number: int, day: str = YESTERDAY) -> None:
        records.write(self.company, "verdict", who="checker", what=ended, task_id=self.task, ended=ended,
                      ts=at(day), detail={"round": round_number})

    def lines(self) -> list[dict]:
        return trust.history(load(self.company))

    def test_charges_and_drains_come_from_the_records_with_reasons(self):
        self.verdict("pass", 1)
        self.verdict("reject", 1)
        records.write(self.company, "run_end", who="social", what="run", ended=124, ts=at(YESTERDAY))
        records.write(self.company, "approval", who="owner:tom", what="denied post", task_id=self.task,
                      ended="denied", ts=at(YESTERDAY))
        self.ach("scores", "trust")
        [line] = self.lines()
        self.assertEqual(line["agent"], "social")
        self.assertEqual(line["score"], 48.5)  # 50 + 1 - 0.5 - 1 - 1
        self.assertIn("1 x work passed in the first round (+1)", line["reasons"])
        self.assertIn("1 x approval request denied (-1)", line["reasons"])
        out = self.ach("scores", "show").stdout
        self.assertIn("social: 48.5, 7 days -1.50", out)
        self.assertIn("information only", out.lower())

    def test_saying_the_same_thing_again_is_the_strongest_drain(self):
        self.ach("notes", "add", "--to", "short:social", "--text", "Prices include tax.", "--as", "owner:maya")
        note_id = re.search(r"n-[0-9a-f]{8}", (self.company / "memory" / "agents" / "social" / "short.md").read_text())[0]
        self.ach("notes", "correct", "--text", "Prices include tax, again.", "--agent", "social", "--again", note_id,
                 "--as", "owner:maya")
        [entry] = [r for r in records.read(self.company, kind="note") if (r["detail"] or {}).get("layer") == "correction"]
        days = count(load(self.company))
        today = entry["ts"][:10]
        self.assertEqual(days[today]["social"]["corrected_again"], 1)
        w = trust.weights(load(self.company))
        self.assertEqual(min(v for k, v in w.items() if k not in ("start", "day_cap")), w["corrected_again"])
        # The correction above is today's, not a whole day yet: the same one made yesterday.
        records.write(self.company, "note", who="owner:maya", what="owner correction: again", ts=at(YESTERDAY),
                      detail={"layer": "correction", "agent": "social", "again": note_id})
        self.verdict("reject", 3, day=str(datetime.now(UTC).date() - timedelta(days=2)))
        self.ach("scores", "trust")
        lines = [h for h in self.lines() if h["day"] == YESTERDAY]
        self.assertEqual(lines[0]["change"], -3.0)
        self.assertIn("1 x owner had to correct or explain the same thing again (-3)", lines[0]["reasons"])

    def test_the_day_cap_cuts_a_large_change(self):
        for _ in range(6):
            self.verdict("pass", 1)
        self.ach("scores", "trust")
        [line] = self.lines()
        self.assertEqual((line["raw"], line["change"], line["score"]), (6.0, 4.5, 54.5))
        self.assertIn("day change +6 cut to +4.5 (the day cap)", line["reasons"])

    def test_a_day_with_no_work_changes_nothing_and_a_second_run_scores_nothing_twice(self):
        records.write(self.company, "run_end", who="social", what="run", ended=0, ts=at(YESTERDAY))
        self.assertIn("agents changed", self.ach("scores", "trust").stdout)
        self.assertEqual(self.lines(), [])
        self.verdict("pass", 1)  # a late record for a day already scored is not scored again
        self.assertIn("nothing to score", self.ach("scores", "trust").stdout)
        self.assertEqual(self.lines(), [])

    def test_a_company_may_change_the_weights_in_its_own_folder(self):
        (self.company / "scores.toml").write_text("[trust]\nfirst_pass = 2.0\nstart = 70\n")
        self.verdict("pass", 1)
        self.ach("scores", "trust")
        self.assertEqual(self.lines()[0]["score"], 72.0)
        (self.company / "scores.toml").write_text("[trust]\nfirst_pas = 2.0\n")
        self.assertIn("unknown trust weight", self.ach("scores", "trust", check=False).stdout)
        (self.company / "scores.toml").write_text("[trust]\nday_cap = 1e300\n")  # would remove the cap
        self.assertIn("must be between -20 and 20", self.ach("scores", "trust", check=False).stdout)

    def test_a_run_stopped_before_its_day_marker_never_scores_the_day_twice(self):
        self.verdict("pass", 1)
        records.write(self.company, "score", who=trust.WHO, what="trust social: 51.0", ended=51.0,
                      detail={"type": "trust", "day": YESTERDAY, "agent": "social", "score": 51.0, "change": 1.0,
                              "raw": 1.0, "reasons": ["1 x work passed in the first round (+1)"]})
        self.assertIn("nothing to score", self.ach("scores", "trust").stdout)
        records.write(self.company, "score", who=trust.WHO, what="trust social: 52.0", ended=52.0,
                      detail={"type": "trust", "day": YESTERDAY, "agent": "social", "score": 52.0, "change": 1.0,
                              "raw": 1.0, "reasons": []})
        self.assertEqual([h["score"] for h in self.lines()], [51.0])  # a twin line for the same day is not kept

    def test_repeated_failed_calls_and_owned_failed_jobs_drain(self):
        for _ in range(2):
            records.write(self.company, "tool_failure", who="ops", what="Bash failed", ts=at(YESTERDAY),
                          detail={"tool": "Bash", "input": {"command": "stock-sync --all"}, "error": "exit 1"})
        records.write(self.company, "job_failure", who="job:stock-sync", what="stock-sync failed", ts=at(YESTERDAY),
                      detail={"job": "stock-sync", "exit": 2})
        days = count(load(self.company))
        self.assertEqual(days[YESTERDAY]["ops"]["repeated_failed_call"], 1)
        self.assertEqual(days[YESTERDAY]["ops"]["failed_job"], 1)

    def test_a_fall_reaches_the_daily_report_with_its_reasons(self):
        self.verdict("reject", 3)
        self.ach("scores", "trust")
        self.ach("report", "daily", "--no-post")
        text = max((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        part = text.split("## 10. Trust scores that fell")[1]
        self.assertIn("social", part)
        self.assertIn("task used all its rounds and went to a person", part)

    def test_scores_change_nothing_an_agent_may_do(self):
        """Information only: only the score command, the page and the report read the trust and quality scores."""
        readers = set()
        for path in (ROOT / "harness").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if re.search(r"from harness\.scores import [^\n]*\b(trust|quality)\b|harness\.scores\.(trust|quality)", text):
                readers.add(path.relative_to(ROOT).as_posix())
        self.assertEqual(readers, {"harness/scores/cli.py", "harness/page/build.py"})


class TestCorrections(CompanyTest):
    def test_again_is_checked_and_the_same_words_twice_count_as_again(self):
        bad = self.ach("notes", "correct", "--text", "x", "--again", "role", "--as", "owner:maya", check=False)
        self.assertIn("--again needs --agent", bad.stderr)
        bad = self.ach("notes", "correct", "--text", "x", "--agent", "social", "--again", "n-00000000",
                       "--as", "owner:maya", check=False)
        self.assertIn("no note with id", bad.stderr)
        self.ach("notes", "correct", "--text", "Name the store.", "--agent", "social", "--as", "owner:maya")
        out = self.ach("notes", "correct", "--text", "name the store.", "--agent", "social", "--as", "owner:maya").stdout
        self.assertIn("said again (already held: same text)", out)
        out = self.ach("notes", "correct", "--text", "Use the brand words.", "--agent", "social", "--again", "role",
                       "--as", "owner:maya").stdout
        self.assertIn("already held: role", out)


class TestQuality(CompanyTest):
    def test_the_formula_of_the_design_table(self):
        from collections import Counter

        self.assertIsNone(quality.of_counts(Counter()))
        perfect = quality.of_counts(Counter(run=2, first_pass=2))
        self.assertEqual(perfect["score"], 5.0)
        mixed = quality.of_counts(Counter(run=4, failed_run=1, first_pass=1, sent_back=1, to_person=1))
        # first time 0.5 x 0.4 + rounds 0.5 x 0.2 + ended well 0.75 x 0.2 + no person 0.75 x 0.2 = 0.6
        self.assertEqual(mixed["score"], 3.4)
        unjudged = quality.of_counts(Counter(run=2, failed_run=2))  # no verdict: only the run parts count
        self.assertEqual(unjudged["score"], 3.0)


class TestBriefs(CompanyTest):
    def test_a_vague_brief_scores_lower_than_a_clear_one(self):
        vague = brief.score("look at something maybe")
        clear = brief.score("Write the spring sale post for the shop page in the file post.md. The current page "
                            "already lists the old prices. Only the three stores in the north; do not change the "
                            "price list. Done when the text has the dates and prices, at most 120 words, as markdown.")
        self.assertLess(vague["score"], 2.5)
        self.assertGreaterEqual(clear["score"], 4.0)
        self.assertEqual(set(clear["dims"]), set(brief.DIMENSIONS))

    def test_a_filed_task_and_a_helper_brief_are_scored_and_kept(self):
        self.plan({"plan the sale": [done_step(new_tasks=[{"agent": "social", "kind": "post", "title": "post",
                                                                 "body": "do it"}])]})
        self.ach("task", "add", "--agent", "content-writer", "--kind", "research", "--title", "plan the sale")
        self.ach("runner", "tick", "--wait")
        conn = db.connect(self.company)
        [child] = [t for t in board.list_tasks(conn) if t["title"] == "post"]
        conn.close()
        self.assertIsInstance(child["brief_score"], float)
        self.assertIn(f"brief score {child['brief_score']}/5 (worked out by rule, not judged",
                      self.ach("task", "show", child["id"]).stdout)
        self.plan({"fix the cart": [{**done_step(), "helpers": [{"helper": "tester", "prompt": "check it"}]}]})
        self.ach("task", "add", "--agent", "developer", "--kind", "script", "--title", "fix the cart")
        self.ach("runner", "tick", "--wait")
        kinds = [(r["detail"]["brief_of"], r["detail"]["to"]) for r in records.read(self.company, kind="score")
                 if r["detail"].get("type") == "brief"]
        self.assertIn(("task", "social"), kinds)
        self.assertIn(("helper", "tester"), kinds)
        out = self.ach("scores", "briefs").stdout
        self.assertIn("worked out by rule, not judged", out)
        self.assertIn("helper", out)


class TestPriceTableShipped(CompanyTest):
    def test_the_shipped_table_has_no_guessed_prices(self):
        self.assertEqual(cost.prices(None), {})
        self.assertTrue(Path(cost.PRICES).is_file())
        self.assertIn("never a guess", json.dumps(Path(cost.PRICES).read_text()))
