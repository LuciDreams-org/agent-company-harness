"""Lead agents (design section 18): a lead splits an owner's task into parts for the agents it leads, reviews
each part, answers questions, and reports one result. End to end with the stand-in agent on the example
company's `marketing-lead`, which leads `content-writer` and `social`.
"""

import json

from harness import records
from harness.board import db
from harness.company.table import CompanyError, load
from tests.support import CompanyTest

POST = "Old Mill shop: spring tune-up day on Saturday. Bring your bike, we check it while you wait.\n"
PARTS = [{"agent": "content-writer", "kind": "research", "title": "spring research",
          "body": "Goal: list three tune-up checks. Done: a short list."},
         {"agent": "social", "kind": "post", "title": "spring post",
          "body": "Goal: one post for the Old Mill account about the tune-up day."}]


def done(files: dict, requests: list | None = None) -> dict:
    result = {"status": "done", "summary": "made it", "outputs": list(files)}
    if requests:
        result["approval_requests"] = requests
    return {"files": files, "result": result}


POST_REQUEST = [{"kind": "post", "draft": "post.md", "summary": "Old Mill tune-up post"}]


class LeadTest(CompanyTest):
    def tasks(self) -> dict[str, dict]:
        conn = db.connect(self.company)
        try:
            return {r["title"]: dict(r) for r in conn.execute("SELECT * FROM tasks")}
        finally:
            conn.close()

    def approvals(self) -> list[dict]:
        conn = db.connect(self.company)
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM approvals ORDER BY requested_at, id")]
        finally:
            conn.close()

    def chat_posts(self) -> list[str]:
        path = self.company / "state" / "outbox" / "chat.jsonl"
        return [json.loads(line)["text"] for line in path.read_text().splitlines()] if path.is_file() else []

    def ticks(self, count: int) -> None:
        for _ in range(count):
            self.ach("runner", "tick", "--wait")

    def lead_task(self, title: str = "spring campaign") -> str:
        return self.ach("task", "add", "--agent", "marketing-lead", "--kind", "campaign", "--title", title,
                        "--body", "A tune-up day campaign for the Old Mill shop.").stdout.strip()

    def lead_records(self) -> list[dict]:
        return list(records.read(self.company, kind="lead"))


class TestTheWholePath(LeadTest):
    def setUp(self):
        super().setUp()
        self.plan({
            "spring campaign": [
                {"result": {"status": "done", "summary": "split", "parts": PARTS}},
                {"result": {"status": "done", "reviews": "@first"}},
                {"result": {"status": "done", "reviews": "@second", "summary": "guide notes and one post ready"}},
            ],
            "spring research": [done({"checks.md": "1. brakes\n2. chain\n3. tyres\n"})],
            "spring post": [done({"post.md": POST.replace("Old Mill shop: ", "")}, POST_REQUEST),
                            done({"post.md": POST}, POST_REQUEST)],
            "checker:spring post": [{"result": {"status": "done", "summary": "s", "verdict": "pass"}}],
        })

    def fill_reviews(self, step: int, reviews: list[dict], summary: str = "") -> None:
        plan = json.loads(self.plan_file.read_text())
        result = {"status": "done", "reviews": reviews}
        if summary:
            result["summary"] = summary
        plan["spring campaign"][step] = {"result": result}
        self.plan(plan)

    def test_delegate_review_send_back_accept_and_report(self):
        lead_id = self.lead_task()
        self.ticks(1)  # the lead delegates
        tasks = self.tasks()
        self.assertEqual((tasks["spring campaign"]["state"], tasks["spring campaign"]["lead_step"]), ("open", "waiting"))
        research, post = tasks["spring research"], tasks["spring post"]
        self.assertEqual((research["parent_id"], research["created_by"]), (lead_id, "marketing-lead"))
        self.fill_reviews(1, [{"task": research["id"], "decision": "accept"},
                              {"task": post["id"], "decision": "send_back", "notes": ["name the shop"]}])
        self.fill_reviews(2, [{"task": post["id"], "decision": "accept"}], "guide notes and one post ready")
        self.ticks(3)  # parts run, the checker passes the post, then the lead reviews
        tasks = self.tasks()
        self.assertEqual(tasks["spring research"]["lead_step"], "accepted")
        self.assertEqual((tasks["spring post"]["state"], tasks["spring post"]["lead_round"]), ("open", 1))
        [first] = self.approvals()
        self.assertEqual(first["review"], "withdrawn")  # the sent-back round's request is withdrawn
        self.ticks(3)  # the post runs again, the checker passes it, the lead accepts and reports
        tasks = self.tasks()
        self.assertEqual(tasks["spring campaign"]["state"], "done")
        self.assertEqual(tasks["spring post"]["lead_step"], "accepted")
        self.assertIn(f"Lead marketing-lead finished task {lead_id}", "\n".join(self.chat_posts()))
        maker_prompts = [p.read_text() for p in (self.company / "runs").rglob("prompt.md")
                         if "Task " + tasks["spring post"]["id"] in p.read_text()]
        self.assertTrue(any("sent back by lead marketing-lead: name the shop" in p for p in maker_prompts))
        steps = [r["detail"]["step"] for r in self.lead_records()]
        self.assertEqual(steps.count("delegated"), 2)
        self.assertEqual(steps.count("accepted"), 2)
        self.assertEqual(steps.count("sent_back"), 1)
        self.assertEqual(steps.count("reported"), 1)
        second = self.approvals()[-1]
        self.ach("approve", second["id"], "--as", "owner:maya")
        self.assertEqual(self.approvals()[-1]["state"], "performed")
        self.ach("report", "daily", "--no-post")
        report = next((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        part = report.split("## 12. What lead agents delegated, accepted and sent back", 1)[1]
        self.assertIn("lead marketing-lead: delegated 2, accepted 2, sent back 1", part)

    def test_a_parts_request_waits_for_the_lead_to_accept(self):
        self.lead_task()
        self.fill_reviews(1, [{"task": "t-none", "decision": "accept"}])
        self.ticks(3)
        post = self.tasks()["spring post"]
        [approval] = [a for a in self.approvals() if a["task_id"] == post["id"]]
        self.assertIn("lead agent marketing-lead", approval["summary"])
        proc = self.ach("approve", approval["id"], "--as", "owner:maya", check=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("waits for lead marketing-lead", proc.stderr)


class TestQuestionsAndLimits(LeadTest):
    def test_a_parts_question_goes_to_the_lead_first(self):
        one = [PARTS[0]]
        self.plan({
            "spring campaign": [{"result": {"status": "done", "summary": "split", "parts": one}},
                                {"result": {"status": "done", "answers": "@a"}}],
            "spring research": [{"result": {"status": "question", "summary": "q", "message": "which shop?"}},
                                done({"checks.md": "1. brakes\n"})],
        })
        self.lead_task()
        self.ticks(2)
        research = self.tasks()["spring research"]
        self.assertEqual((research["state"], research["lead_step"]), ("open", "question"))
        plan = json.loads(self.plan_file.read_text())
        plan["spring campaign"][1] = {"result": {"status": "done", "answers": [
            {"task": research["id"], "answer": "the Old Mill shop"}]}}
        self.plan(plan)
        self.ticks(1)  # the lead answers; the part runs again in the next tick
        lead_prompt = [p.read_text() for p in (self.company / "runs").rglob("prompt.md")
                       if "# Your task as a lead" in p.read_text() and "Question from" in p.read_text()]
        self.assertEqual(len(lead_prompt), 1)
        self.assertIn(json.dumps("which shop?"), lead_prompt[0])
        self.assertEqual(self.tasks()["spring research"]["lead_step"], "")
        self.ticks(1)
        self.assertEqual(self.tasks()["spring research"]["state"], "done")

    def test_a_question_the_lead_cannot_answer_goes_on_to_a_person(self):
        self.plan({
            "spring campaign": [{"result": {"status": "done", "summary": "split", "parts": [PARTS[0]]}}],
            "spring research": [{"result": {"status": "question", "summary": "q", "message": "may we name a price?"}}],
        })
        self.lead_task()
        self.ticks(2)
        research = self.tasks()["spring research"]
        plan = json.loads(self.plan_file.read_text())
        plan["spring campaign"].append({"result": {"status": "done", "answers": [
            {"task": research["id"], "send_on": "prices are for an owner"}]}})
        self.plan(plan)
        self.ticks(1)
        research = self.tasks()["spring research"]
        self.assertEqual(research["state"], "needs_person")
        self.assertIn("sent on by lead marketing-lead", research["state_reason"])
        self.assertEqual(self.tasks()["spring campaign"]["lead_step"], "waiting")

    def test_a_lead_does_none_of_the_parts(self):
        for agent in ("marketing-lead", "finance"):
            with self.subTest(agent):
                title = f"campaign by {agent}"
                self.plan({title: [{"result": {"status": "done", "summary": "x", "parts": [
                    {"agent": agent, "kind": "research", "title": "a part", "body": "b"}]}}]})
                self.lead_task(title)
                self.ticks(1)
                task = self.tasks()[title]
                self.assertEqual(task["state"], "open")
                self.assertEqual(task["lead_step"], "")
                self.assertIn("a part may go only to an agent marketing-lead leads", task["state_reason"])
                self.assertNotIn("a part", self.tasks())

    def test_the_third_send_back_goes_to_a_person(self):
        self.plan({"spring campaign": [{"result": {"status": "done", "summary": "split", "parts": [PARTS[0]]}}],
                   "spring research": [done({"checks.md": "1. brakes\n"}), done({"checks.md": "1. chain\n"}),
                                       done({"checks.md": "1. tyres\n"})]})
        self.lead_task()
        self.ticks(2)
        research = self.tasks()["spring research"]
        plan = json.loads(self.plan_file.read_text())
        plan["spring campaign"].append({"result": {"status": "done", "reviews": [
            {"task": research["id"], "decision": "send_back", "notes": ["more checks"]}]}})
        self.plan(plan)
        self.ticks(6)
        research = self.tasks()["spring research"]
        self.assertEqual((research["state"], research["lead_round"]), ("needs_person", 3))


class TestGrillFixes(LeadTest):
    def test_a_part_stopped_after_the_others_were_accepted_does_not_leave_the_lead_waiting(self):
        self.plan({"spring campaign": [{"result": {"status": "done", "summary": "split", "parts": PARTS}},
                                       {"result": {"status": "done", "reviews": "@r"}},
                                       {"result": {"status": "done", "summary": "the research is done"}}],
                   "spring research": [done({"checks.md": "1. brakes\n"})],
                   "spring post": [{"result": {"status": "blocked", "summary": "b", "message": "no account"}}]})
        self.lead_task()
        self.ticks(2)  # delegate, then both parts run: research done, post with a person
        tasks = self.tasks()
        self.assertEqual(tasks["spring post"]["state"], "needs_person")
        self.assertEqual(tasks["spring campaign"]["lead_step"], "waiting")  # a part with a person: it waits
        self.ach("task", "stop", tasks["spring post"]["id"], "--as", "owner:maya")
        plan = json.loads(self.plan_file.read_text())
        plan["spring campaign"][1] = {"result": {"status": "done", "summary": "the research is done", "reviews": [
            {"task": tasks["spring research"]["id"], "decision": "accept"}]}}
        self.plan(plan)
        self.ticks(1)
        self.assertEqual(self.tasks()["spring campaign"]["state"], "done")

    def test_a_refused_delegation_is_delegated_again(self):
        bad = [PARTS[0], {"agent": "finance", "kind": "report", "title": "x", "body": "y"}]
        self.plan({"spring campaign": [{"result": {"status": "done", "summary": "split", "parts": bad}},
                                       {"result": {"status": "done", "summary": "split", "parts": [PARTS[1]]}}]})
        self.lead_task()
        self.ticks(2)
        tasks = self.tasks()
        self.assertEqual(tasks["spring campaign"]["lead_step"], "waiting")
        self.assertIn("spring post", tasks)
        prompts = [p.read_text() for p in (self.company / "runs").rglob("prompt.md")
                   if "# Your task as a lead" in p.read_text()]
        self.assertEqual(sum("parts: a list of 1 to 5" in p for p in prompts), 2)  # both were delegate prompts

    def test_a_part_that_keeps_asking_goes_to_a_person(self):
        asks = [{"result": {"status": "question", "summary": "q", "message": f"which shop, try {n}"}} for n in range(4)]
        self.plan({"spring campaign": [{"result": {"status": "done", "summary": "split", "parts": [PARTS[0]]}}],
                   "spring research": asks})
        self.lead_task()
        answered = set()
        for _ in range(12):
            self.ticks(1)
            research = self.tasks()["spring research"]
            if research["state"] == "needs_person":
                break
            if research["lead_step"] == "question" and research["state_reason"] not in answered:
                answered.add(research["state_reason"])
                plan = json.loads(self.plan_file.read_text())
                plan["spring campaign"].append({"result": {"status": "done", "answers": [
                    {"task": research["id"], "answer": "the Old Mill shop"}]}})
                self.plan(plan)
        self.assertEqual(len(answered), 3, [(r["task_id"], r["what"]) for r in self.lead_records()])
        self.assertEqual(research["state"], "needs_person")
        self.assertIn("agent question: which shop, try 3", research["state_reason"])

    def test_a_lead_that_files_tasks_or_requests_itself_fails_the_round(self):
        self.plan({"spring campaign": [{"result": {"status": "done", "summary": "x", "parts": [PARTS[0]],
                                                   "new_tasks": [{"agent": "ops", "title": "t", "body": "b"}]}}]})
        self.lead_task()
        self.ticks(1)
        task = self.tasks()["spring campaign"]
        self.assertIn("a lead agent files no new_tasks", task["state_reason"])
        self.assertNotIn("spring research", self.tasks())

    def test_an_output_linked_out_of_the_run_folder_is_not_shown_to_the_lead(self):
        from harness.leads import flow

        outside = self.company / "facts" / "returns.md"
        run_dir = self.company / "runs" / "r-x"
        run_dir.mkdir(parents=True)
        (run_dir / "out.md").symlink_to(outside)
        (run_dir / "ok.md").write_text("fine\n")
        work = self.company / "state" / "work" / "t-part.json"
        work.parent.mkdir(parents=True, exist_ok=True)
        work.write_text(json.dumps({"outputs": [str((run_dir / "out.md").resolve()), str(run_dir / "ok.md")],
                                    "run_dir": str(run_dir.resolve())}))
        lines = flow._work_text(load(self.company), {"id": "t-part"})
        self.assertIn("(outside the run folder: not shown)", lines)
        self.assertIn("fine", lines)
        self.assertNotIn(outside.read_text().splitlines()[0], lines)

    def test_a_stale_wake_does_not_clear_a_later_wait(self):
        from harness.leads import flow

        task_id = self.lead_task()
        conn = db.connect(self.company)
        try:
            conn.execute("UPDATE tasks SET lead_step = 'waiting' WHERE id = ?", (task_id,))
            self.assertTrue(flow._claim_wake(conn, task_id))
            self.assertFalse(flow._claim_wake(conn, task_id))  # the second tick finds nothing to clear
        finally:
            conn.close()


class TestLeadModel(LeadTest):
    """Items 13 to 15: a lead has its own model, the router may leave it out, and cost shows runs per model."""

    def test_the_lead_keeps_its_own_model_while_the_agents_it_leads_are_routed(self):
        generated = self.company / "generated" / "agents"
        self.assertIn("\nmodel: opus\n", (generated / "marketing-lead.md").read_text())
        self.assertIn("\nmodel: sonnet\n", (generated / "social.md").read_text())
        self.plan({"spring campaign": [{"env": True, "result": {"status": "done", "summary": "split",
                                                                 "parts": [PARTS[1]]}}],
                   "spring post": [{"env": True, **done({"post.md": POST}, POST_REQUEST)}]})
        self.lead_task()
        self.ticks(2)
        seen = {}
        for path in (self.company / "runs").rglob("env-seen.json"):
            env = json.loads(path.read_text())
            seen[env["ACH_AGENT"]] = env.get("ANTHROPIC_BASE_URL", "")
        self.assertEqual(seen["marketing-lead"], "")  # not routed: its agent file's model holds
        self.assertEqual(seen["social"], "http://127.0.0.1:9400")

    def test_cost_shows_runs_per_model(self):
        for who, model in (("marketing-lead", "opus"), ("social", "sonnet"), ("content-writer", "sonnet")):
            records.write(self.company, "run_end", who=who, what="run", task_id="t-x", run_id=f"r-{who}",
                          detail={"usage": {"model": model, "tokens_in": 1000, "tokens_out": 100, "turns": 2,
                                            "cost_usd": 0.5}})
        out = self.ach("cost", "--days", "1").stdout
        part = out.split("## Per model", 1)[1].split("## Per day", 1)[0]
        self.assertIn("model opus: 0.50 USD", part)
        self.assertIn("1 agent runs with usage (marketing-lead)", part)
        self.assertIn("2 agent runs with usage (content-writer, social)", part)
        self.ach("report", "daily", "--no-post")
        report = next((self.company / "state" / "reports").glob("daily-*.md")).read_text()
        self.assertIn("1 agent runs with usage (marketing-lead)", report.split("## 9.", 1)[1].split("## 10.", 1)[0])


class TestLeadTable(LeadTest):
    def edit(self, old: str, new: str) -> None:
        path = self.company / "company.toml"
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def test_bad_leads_are_refused(self):
        cases = {
            'leads = ["content-writer", "social", "marketing-lead"]': "only other roster agents",
            'leads = ["content-writer", "checker"]': "only other roster agents",
            'leads = ["content-writer", "nobody"]': "only other roster agents",
        }
        for new, expected in cases.items():
            with self.subTest(new):
                self.edit('leads = ["content-writer", "social"]', new)
                with self.assertRaises(CompanyError) as caught:
                    load(self.company)
                self.assertIn(expected, str(caught.exception))
                self.edit(new, 'leads = ["content-writer", "social"]')

    def test_an_agent_has_one_lead_agent_and_a_lead_is_not_led(self):
        self.edit('name = "finance"\nlead = "finance"', 'name = "finance"\nlead = "finance"\nleads = ["social"]')
        with self.assertRaises(CompanyError) as caught:
            load(self.company)
        self.assertIn("led by both", str(caught.exception))
        self.edit('leads = ["social"]', 'leads = ["marketing-lead"]')
        with self.assertRaises(CompanyError) as caught:
            load(self.company)
        self.assertIn("one level of leads only", str(caught.exception))


class TestTheLeadApproves(LeadTest):
    """Line 9: `agent = "lead"` in an approver row: each lead approves for its own agents only."""

    def test_the_lead_approves_its_agents_post_after_accepting_it(self):
        path = self.company / "company.toml"
        path.write_text(path.read_text().replace(
            'enabled = ["email", "post", "file-share"]',
            'enabled = ["email", "post", "file-share"]\nagent_approval = true\n\n[[approvals.approver]]\nkind = "post"\n'
            'agent = "lead"\ndaily_limit = 5\nwait_minutes = 0\n'))
        company = load(self.company)
        self.assertEqual(company.approver_for("post", "social").agent, "marketing-lead")
        self.assertIsNone(company.approver_for("post", "support-inbox"))  # no lead agent: the owners
        self.assertTrue(company.is_approver("marketing-lead"))
        self.plan({
            "spring campaign": [{"result": {"status": "done", "summary": "split", "parts": [PARTS[1]]}},
                                {"result": {"status": "done", "reviews": "@r"}}],
            "spring post": [done({"post.md": POST}, POST_REQUEST)],
            "checker:spring post": [{"result": {"status": "done", "summary": "s", "verdict": "pass"}}],
            "approver:spring post": [{"result": {"status": "done", "decision": "approve", "reason": "on brief"}}],
        })
        self.lead_task()
        self.ticks(3)
        self.ach("approve", "agents")
        self.assertEqual(self.approvals()[0]["agent_step"], "")  # waits for the lead's accept
        post = self.tasks()["spring post"]
        plan = json.loads(self.plan_file.read_text())
        plan["spring campaign"][1] = {"result": {"status": "done", "summary": "post ready",
                                                 "reviews": [{"task": post["id"], "decision": "accept"}]}}
        self.plan(plan)
        self.ticks(1)
        self.ach("approve", "agents")
        approval = self.approvals()[0]
        self.assertEqual((approval["state"], approval["decided_by"]), ("performed", "agent:marketing-lead"),
                         f"{approval['agent_step']}: {approval['agent_reason']}; {self.tasks()['spring post']}")
