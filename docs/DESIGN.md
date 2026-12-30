# Agent Company Harness: design

An open-source harness that lets a small company run routine work with a team of AI agents on Claude Code. Work comes from a task board, each agent does it inside clear limits, a checker reviews it, and a person approves anything risky. This is the public design document. A build agent can build the first version from it alone.

**Table 1. Summary**

| # | Part | What it is in one line |
|---|---|---|
| 1 | Task board | Two tables: tasks and approvals. Every piece of work is a task. |
| 2 | Task runner | A scheduled job that starts each agent run as its own process and records how it ended. |
| 3 | Checker loop | Rejected work goes back to its maker with notes. After 3 rounds a person decides. |
| 4 | Proof per task | A task closes only when a script check passes. No fitting check means a person closes it. |
| 5 | Agent files | One file per agent in the SDD harness format. Header, skill table and rules are generated from the company table. |
| 6 | Limits | The tools line, a per-run list of services, and generated deny rules. No extra framework. |
| 7 | Coordination | A coordinator starts every agent. Agents never start or message each other. Leads direct their own agents. |
| 8 | Approvals | Tiers 0 to 3. A person approves or denies by request id. One program performs the approved action once. |
| 9 | Memory | Four tiers of plain notes files, collected and promoted automatically. |
| 10 | Skill loop | Skills get short additions every night, a same-night check, a weekly sweep and drafts of new skills. |
| 11 | Daily plan and report | Two scripts, no model: the plan makes tasks, the report tells the owners what needs them. |
| 12 | Integrations and going live | Optional tools, off by default. A go-live guide with an undo for every step. |

## 1. What the harness is

1. The harness is code, schemas, generators, checks and docs. It is pulled into a company's own private folder.
2. The company supplies its own configuration: the company table, role files, skills folder, scheduler file and adapters.
3. The owners talk to one chat session, the owner session. It is the only CEO. It is not a generated agent.
4. Under it sits code: a task board, a task runner, a daily plan script and a daily report script.
5. The roster of agents is company configuration. The harness does not ship a fixed roster.
6. Only two agent names have special roles in the design: `checker` reviews work, and `developer` is the one agent that may start helper subagents.
7. An agent exists only if it needs a model to think each time it runs. Work a script can do stays a script.
8. A task is done only when a script proves it. Anything risky waits for a person in the chat tool.

**Table 2. Harness versus company configuration**

| # | Belongs to the harness | Belongs to the company |
|---|---|---|
| 1 | Task board schema, task runner, add-task command | The roster and the department leads |
| 2 | Agent file format and the generator script | Role files, written by hand in review rounds |
| 3 | Approval program and the enabled-kinds mechanism | Which action kinds are enabled, and each kind's adapter |
| 4 | Memory layers and the skill loop scripts | The skills folder and the notes that grow in it |
| 5 | Daily plan and daily report scripts | The scheduler file and the chat tool adapter |
| 6 | Fakes, fixtures, the check suite, the replay checker | The company table (see section 4) |

**Relation to the SDD harness.** This design follows the patterns of the SDD harness (https://github.com/Specbound/sdd-harness) where it has one: the agent file format, coordination by a coordinator that starts each agent, memory tiers, the skill loop, the model router, context-saving tools and tracing. With its maintainer's permission, it also adapts some of its code; each adapted file lives under `vendor/sdd-harness/` and is listed in `docs/SOURCES.md` and `NOTICE`. Its tools are optional integrations a company can switch on (section 10).

## 2. The parts

1. **Task board.** Two tables, tasks and approvals. The schema is SQL migration files that move to Postgres. The first build is tested on a local database inside the repository that needs no server and no root. Run history is not a third table: each run writes an end record.
2. **Task runner.** A normal job in the company scheduler. Each time it ticks it takes waiting tasks and starts each agent run as a separate process, then exits, so one long run never blocks the next. Taking a task is one atomic step, so two runs can never pick up the same task.
3. **End record.** Every run leaves a record with the exit code and the duration. This is all the first build records about how a run ended.
4. **Three ways to add a task.**
   - A command that any job or person can run.
   - A chat message such as `task for content-writer: ...`, read by a small router placed in front of the chat bridge.
   - The daily plan script.
5. **Failed scheduled jobs become tasks.** A small script reads the scheduler's crash log and adds one task for the job's owner. There is at most one open task per failing job. A job that fails several nights in a row keeps one open task, not one per night.
6. **Tasks from another agent** go through the board like any other task. An agent never starts another agent.
7. **Other task sources.** An existing job that found something a script cannot decide may add a task. The checker adds a task when it rejects work.
8. **Run-now.** A lead can ask for a task to start at once. The command waits and prints the result into the lead's chat. Run-now and the board are one path: run-now creates the task and starts it, so the same record applies.

## 3. How a task moves

1. **A task appears** on the board from one of the sources in section 2.
2. **The runner hands it to its agent.** The board marks it taken in one step.
3. **The agent runs** with its own tools, services and skills and writes its result to a file.
4. **A script runs the task's check.** The task is done only if the check passes. If the check had nothing to look at (for example zero pages found), the task is not marked done.
5. **The checker reviews every task marked "needs review".** The mark comes from the agent file's default for that kind of work or from whoever creates the task. Anything that will be published or sent has it. A company may name one kind of work that publishes on its own automated gate instead (set in the company table). The checker sees the goal and the work, not the maker's reasoning.
6. **If the checker rejects the work,** the same task goes back to its maker with the checker's notes. The maker and the checker get 3 rounds at most, then the task goes to a person.
7. **Risky actions wait for a person** (section 7).
8. **Stuck work is set aside.** A task that fails twice, or runs twice without producing anything new, stops and goes on the "needs you" list.

**Proof per task type.** Each agent file names a few usual checks for its kind of work (for example: the file exists and is not empty, the page is live, the content gate passed) and marks one as the default. Whoever creates a task can pick one. Otherwise the default is used. If an agent has no check that fits, the runner cannot close the task and a person confirms it. Three further checks are shipped for work the usual ones cannot prove:

**Table 3. Extra checks**

| # | Work | The check |
|---|---|---|
| 1 | A public post | The post id is returned and the post page loads. |
| 2 | A developer task | Tests pass, the diff is reviewed, and screenshots exist at desktop and phone width. |
| 3 | A hand-off to a code project outside the roster | The project's build status shows the round done and its tests passed. |

## 4. Agents

**The company table.** The company's own data. It gives every scheduled job, every skill and every standing rule exactly one home: an agent, a department lead, `shared`, `owner-session`, or a code project outside the roster. It also holds, per agent, the tools, services, skills, usual checks, default check, model and the "needs review" default. A script confirms that every job, skill and rule has exactly one home. Each job also gets an owner field in the scheduler file.

The home `owner-session` is about the owners' own chat only and goes to no agent. The checker's rules are the rules whose home is `checker`, plus `shared`.

**What "owns a job" means.** The scheduler keeps running the job exactly as before. The owner agent gets a task when the job fails or finds something that needs a decision. A job owned by a code project outside the roster carries the project's name as owner, and a failure becomes a hand-off task for that project.

**Agent file format.** Header with `name`, `description`, `tools` and `model`. Then the parts, in this order:

**Table 4. Parts of an agent file**

| # | Part | Holds |
|---|---|---|
| 1 | Role | Who the agent is and who its lead is. |
| 2 | Core Mission | What it is responsible for and how success is measured. |
| 3 | Execution Protocol | The steps for each kind of task it gets, and the check that proves the task is done. |
| 4 | Constraints | What it must never do and what needs approval. |
| 5 | Safety and Fallback | What to do when blocked and who to hand off to. |
| 6 | Output | The form of its result, so the checker can verify it. |

**Who writes what.** Role files are written by hand, one per agent, about 100 lines. Nobody types the generated parts. The generator script makes, from the company table:

1. the header (name, description, tools, model),
2. the agent's own skill table, one row per skill with the file path and one line on when to use it,
3. the rule files, one line per rule with hard rules first, in two layers: the shared rules, then the lead's rules,
4. the block rules (section 5).

Rule files have no fixed size, because rule counts differ per agent. To change tools, skills or rules, change the table and run the generator again. Role text changes only through an approved proposal or an owner's edit. A check fails when the generated files on disk differ from what the script makes.

**How a role file gets written, before go-live.**

1. The owner session drafts version 1 from the company table, the skills the agent owns and how the work is done today.
2. An independent reviewer walks two real past tasks through the file and lists where the agent would go wrong.
3. The owner session fixes it.
4. The owners read all role files together and comment.
5. Each agent does a dry run on one real task, with nothing sent.

**What an agent run loads.** The task runner starts each agent from its own empty working folder. The run loads its rules first (shared rules, then its lead's), then its notes (section 8). It gets only the tools on its list. It does not load the owner session's main rules file or memory index, and it can still read project files by path. Facts such as account ids, file locations and how-to notes are not loaded into every run. The agent gets a short index of them and opens one only when a task needs it. The company's own run guards (hooks) stay active in every agent run.

**Outside text is read first by a step with no tools.** When an agent must read email, web pages or transcripts, a separate model call with no tools turns the text into plain facts, and the agent works from those facts.

**Changes are visible.** The daily report lists every agent file and skill file that changed since the day before.

**Feedback after go-live (judge, diagnose, propose).** The checker's verdict on every task is the score. A weekly script counts rejected and failed tasks per agent, with the reasons. For the agents with the most rejects, one diagnosis run reads the failed tasks and proposes exact line changes to the role file. An owner approves or drops each change. Nothing is applied automatically. Every approved change gets a version number and a date in the file.

**Harbor Bikes example.** Harbor Bikes is a made-up chain of bike shops with an online store. Its roster has 7 agents.

**Table 5. Example roster**

| # | Agent | Lead | Does | A person approves |
|---|---|---|---|---|
| 1 | checker | owner session | Reviews anything that will be published or sent | Nothing |
| 2 | content-writer | marketing | Product guides and the weekly newsletter text | Newsletter sends |
| 3 | social | marketing | Shop posts and replies | Every post |
| 4 | support-inbox | shopper care | Reads shopper email, drafts replies, tags issues | Every reply |
| 5 | finance | finance | Cash, margins, monthly report. Reads and reports only | Nothing. It makes no payments |
| 6 | ops | engineering | Scheduler health, error review, backups, internal tools | Fixes to jobs that send |
| 7 | developer | engineering | Online store site and scripts. May start helper subagents | Production deploys |

**Table 6. Example limits and jobs**

| # | Agent | Connected services | Main skills | Jobs it owns |
|---|---|---|---|---|
| 1 | checker | None | review-checklist, copy-editing | None |
| 2 | content-writer | None | weekly-newsletter, product-guide | newsletter-prepare |
| 3 | social | Shared drive (drafts) | post-writer | None |
| 4 | support-inbox | Email (read and draft tools only) | reply-drafter | inbox-sweep |
| 5 | finance | None (read-only scripts) | monthly-report | margin-report |
| 6 | ops | None (scripts) | job-builder | stock-sync, backup-push, error-review |
| 7 | developer | Browser helper service | site-check, code-review | None |

The job `stock-sync` is a nightly script that copies stock levels into the online store. It keeps running as a script. `ops` gets a task only when it fails. The job `app-keepalive` belongs to a code project outside the roster named `shop-app`. If it fails, a hand-off task goes to that project.

## 5. Limits

**What is enforced, and how.** The limits come from Claude Code itself. No extra framework does it.

**Table 7. Enforcement**

| # | Limit | How |
|---|---|---|
| 1 | Tools | The `tools` line in the agent file. A tool left off the list is absent in the run. Every agent also has Bash, Read, Write, Edit, Glob and Grep. |
| 2 | Services | The runner starts each run with its own list of connected services, so a service not on the list is absent. Send tools are left off. |
| 3 | Read-only services | A service is limited to its read and draft tools by leaving the send tools off the list. |
| 4 | Skills and files | Generated deny rules in the run's settings, made by the generator from the company table. |
| 5 | Risky actions | Tier 2 actions go only through the approval program (section 7). |

**Claude Code facts the design relies on.**

1. Claude Code has no allow-list for skills. Limits on skills and files are generated deny rules. The general skill tool is on no agent's list. The agent file lists the skill files the agent may use, and the agent opens one only when it needs it. A new skill is on no agent's list until someone adds it to the company table.
2. Deny entries of the form `Read(...)` and `Edit(...)` work. Deny entries of the form `Glob(...)` and `Grep(...)` are ignored.
3. A subagent started with the Agent tool inherits the settings its parent already loaded. A separately started `claude -p` process with its own working folder gets that folder's settings. The runner uses the second way, which is why each run starts in its own folder.
4. A setting meant to skip the main rules file does not work. Agents start from their own folder instead.

**The owner session has no limits.** It can use every tool, skill and service, has no block rules, and directs every agent.

**What limits do not stop.** Every agent has Bash. An agent with Bash can reach any script or key on the machine. The limits stop mistakes and wandering. They are not a security wall and they do not stop an agent that deliberately goes around them. The same holds for approvals. Agents get no separate operating-system account, because they are internal parts of one system. A company that needs a hard wall must add one itself, for example by running agents under a login that cannot open the keys used for sending.

## 6. Coordination

1. A coordinator starts each agent. Agents never start or message each other directly.
2. The one exception is the `developer` agent. It may start helper subagents: a read-only code explorer, a tester, a diff reviewer, and site checks for desktop width and for phone width as two separate runs. Helpers run on the lighter model tier, at most 4 at a time. Its tools line names them (`Agent(<helpers>)`), so it cannot start any other subagent type (`docs/DECISIONS.md`, decision 21).
3. A department lead is a persona of the owner session for one department. A lead gives a task to one of its own agents on the board, with a priority and a due date.
4. A lead can add messages to a task of its own agents (an owner to any task). The agent answers on the same task and can ask its lead a question there.
5. A lead can use the run-now option (section 2). The result comes back into the lead's chat, so a lead can work with an agent in one sitting.
6. Each lead directs the agents of its own department. The owner session directs all of them.
7. A request to another department's agent goes on the board as a task for that agent.
8. Work for a code project outside the roster is a hand-off task. The company layer writes the requirements into the project. The project's own agent plans and builds, one session steers each project, and the task closes when the project's build status shows that round done.
9. Existing jobs that already use helpers keep working as before.
10. Work that needs one particular owner (their calendar, their accounts, their deals) goes to that owner in the chat tool.

## 7. Approvals

**Rules.**

1. Agents get no send tools. An agent writes a draft and an approval request.
2. A request is posted in the chat tool with the exact text or action. Either owner approves or denies by request id: `approve <id>` or `deny <id>`. The first answer wins.
3. Each request is tied to the exact text. If the text changes after approval, the action is refused.
4. After approval, one small program performs exactly the approved action, once. A second attempt is refused. An unapproved action is not sent.
5. Only action kinds on the enabled list can be requested. Email is first. Every other kind is refused until its own program is tested.
6. No answer: the request stays on the "needs you" list in the daily owner report. Nothing approves itself. The agent finishes the parts of the task that need no approval.
7. The chat router that reads `task for <agent>: ...` also reads `approve <id>` and `deny <id>`. The first chat adapter is Slack. Other chat tools are added as adapters.
8. The draft must be one of the run's outputs. The checker's prompt names each draft as "this text will be sent or published", with its hash.
9. A request filed by a task marked "needs review" waits for the checker. Until the checker passes the round that filed it, the owner sees "waiting for the checker" and an approve is refused with that reason (deny still works). The checker must have seen the same bytes the request copied. When the checker rejects the round, every request that round filed is withdrawn (an end state, with a record); a later round files its own request. A task with no review mark is not held.

**Table 8. Approval tiers**

| # | Tier | Rule | Examples |
|---|---|---|---|
| 1 | 0, free | The agent just does it | Reading and analysis, local files, drafts in shared docs, the task board, internal chat notices |
| 2 | 1, automatic and checked | No person. The checker reviews it and it is logged | Edits to existing published guides, site pages outside a named section, development branches, a push to the site repository that passed the checker |
| 3 | 2, ask a person | Chat approval, then code performs it once | Posts on public accounts, email or messages to anyone outside, invoices, payments, payroll, payment-service and bank writes, contracts, CRM deletes, live shopper-facing systems, production deploys and merges to main, ad budgets and campaign changes, credentials |
| 4 | 3, blocked | Never, with no bypass | Moving money out without a person, deleting backups |

Posts are tier 2. Edits to existing published guides are tier 1. Where a table row in a company's own files and this list differ, this list wins unless the company changes its tiers in its configuration. Later, one setting per kind of action can move it from "ask" to "free", so an agent can run fully on its own.

**Existing automatic sends stay as they are.** Scheduled scripts that a company approved before the harness existed (for example a weekly newsletter job that first passes a model check, a digest an owner approved, a monthly report emailed to an outside accountant) are not agents. The harness does not rewrite them. The company lists them once so nothing is double-counted. Campaigns inside outside tools are not changed either.

## 8. Memory

Agents keep notes between runs. Collection and promotion are automatic, with no owner sign-off on lessons. The harness uses the SDD harness memory tiers and its limits as they are.

**Table 9. Layers**

| # | Layer | Tier | What it is | Limit |
|---|---|---|---|---|
| 1 | Notes log per agent | warm | Up to 3 one-line notes at the end of each run, plus every reason the checker gives for a rejection | Housekeeping moves old notes to the archive |
| 2 | Short notes file per agent | hot | Added to every run | 50 lines |
| 3 | Shared notes file | meta | Lessons that hold for all agents, added to every run | 30 lines |
| 4 | Notes file per skill | meta | Read together with the skill | 20 lines |
| 5 | Failed tool calls | warm | Recorded by the task runner, with a warning before the same call is tried again | Housekeeping moves old entries to the archive |
| 6 | Archive | cold | Old notes moved out of the layers above | None |

The task board replaces the SDD harness hand-off file.

1. **Collect.** A rejection reason goes into the agent's short notes file straight away.
2. **Promote.** Once a week one model call with no tools groups the notes that repeat and names which ones move up into the short file, the shared file or a skill's notes file. The script, not the model, writes the files.
3. **Pull.** At the start of each run the runner adds the agent's short notes, the shared notes and its last 3 closed tasks to the prompt, after the rules. One line says that rules win over notes.
4. **Limits.** The size limits are written in the files and kept by the housekeeping run of the SDD harness, which moves old notes to the archive. No extra code enforces them in the first build (see section 14, item g).
5. **Rules never change from a lesson.** A lesson never edits a rule file or a role file. Those change only through an approved proposal or an owner's edit. A lesson about one skill goes into that skill (section 9).
6. **Visible and reversible.** Every new note is listed in the daily report. An owner can delete a note with a single command.

**Session memory tool.** The session-memory tool (optional integration, section 10) is used fully, not for search only. It records what each run does. It loads recent context at the start of a run. It is searched first, before any outside lookup and before work is given to a helper. Every saved note has the current state on top, rewritten in place, and the evidence with source and date below.

**Example.** The checker rejects a `support-inbox` draft because it gives a phone number. The reason is saved as a note for that agent and is in its prompt from the next run on. When the same reason shows up for a second agent, the weekly step moves it to the shared notes. Both appear in the daily report.

## 9. Skills

**Two-tier library.** A short list of skills is in every prompt. The rest of the library is reached by file path through a table in the role file. The generated skill table gives each agent only its own skills, so skills do not fill every prompt.

**The skill loop.** Skills update themselves. The loop is on in the harness. A company can switch it off in its configuration.

1. **Nightly additions.** Every night one run reads the day's signals and adds short lessons to the skill files they belong to. Signals, in order of trust:
   - an owner's correction written that day, for example "reply inside the same email thread". It always qualifies and goes first;
   - the reasons the checker gave for rejecting work;
   - commands that failed during runs.
2. **When a lesson is written.** Only with a specific piece of evidence, and only if the skill does not already cover it.
3. **Limits.** Additions only, never a deletion or a rewrite. Each addition is at most 150 characters, with its source and date. At most 3 skills a night. The header of a skill file is never touched. The run may also add a short worked example of at most 400 characters next to the skill.
4. **One writer.** Every write goes through one script that keeps a backup of the earlier version, so any change can be undone.
5. **Same-night adversarial check.** A second, separate run checks each update the same night. Does it fix the mistake it came from? Does it contradict anything already in the skill? An update that fails is flagged in the daily report. Each update is listed in the daily report.
6. **Usage record.** The runner writes a record of every skill use.
7. **Weekly curator sweep.** A weekly run scores every skill and uses the usage record to mark unused or duplicate skills.
8. **Conduct notes.** Notes drawn from repeated behaviour. They are used for grading only and are never shown to the agent whose conduct they describe.
9. **New skills.** New skills are drafted from work that keeps repeating. A new skill is on no agent's list until someone adds it to the company table.

Role file or rule changes always need an owner. The loop never touches them.

**Example.** An owner tells the owner session "the weekly newsletter must name the sale end date". The next night the loop adds one line to `weekly-newsletter`: the rule, the source (owner correction) and the date. Nothing else in that file changes. The check run confirms the line fixes the mistake and contradicts nothing.

## 10. Tool stack

Every integration below is optional and off by default. The harness builds the connection points only: one configuration file that says, per agent run, which integrations are on and how they are reached. The go-live guide has the switch-on steps (section 13). In tests every integration is off.

**Table 10. Tool stack**

| # | Job | Choice | Status |
|---|---|---|---|
| 1 | Runtime | Claude Code. Every agent is a Claude Code run that the task runner starts. | Required |
| 2 | Agent file format | The SDD harness format: Role, Core Mission, Execution Protocol, Constraints, Safety and Fallback, Output, with tools and model in the header. | Required (re-implemented) |
| 3 | Model choice | The SDD harness model router. A small local classifier scores each request and the router picks the Claude model for it. It is managed: every routing decision is recorded, and the daily report shows what was routed and what it saved. It picks between Claude models only. | Optional, off by default |
| 4 | Memory | The memory tiers of section 8, the session-memory tool used fully, and the session memory of the context tool. | Tiers required. Tools optional |
| 5 | Context saving | caveman (short answers), lean-ctx (smaller file reads and searches), RTK (smaller shell output), headroom (smaller prompts). | Optional, off by default |
| 6 | Learning | The loop of judge, diagnose and propose (section 4), plus the nightly skill loop (section 9). | Required |
| 7 | Tracing | Raindrop Workshop records every agent run. | Optional, off by default |
| 8 | Code work | The spec engine, GitNexus, Serena and Impeccable, for the developer agent and code projects. | Optional, off by default |
| 9 | Guards | The tools line per agent, deny rules, hooks and a local privacy filter. | Required (privacy filter optional) |
| 10 | Task board | Two tables: tasks and approvals. | Added by this harness |
| 11 | Approvals | Chat approvals, tiers 0 to 3, the approval program and the enabled list. | Added by this harness |
| 12 | Daily report | A script, with the "needs you" list. | Added by this harness |
| 13 | Per-agent limits | Generated deny rules for skills, files and services. | Added by this harness |

Machine-level tools change settings for the whole machine. The harness never installs or reconfigures them by itself. A company switches them on through the go-live guide.

## 11. Daily plan script and daily owner report

Both are scripts. Neither is an agent. There is no separate `ceo` agent: the owner session is the CEO.

**Daily plan script.** It reads failed jobs, open tasks and due dates. It adds tasks to the board for the right owners and sets priorities. It calls no model.

**Daily owner report.** One report to the owners, from the board and the logs. It holds:

1. the "needs you" list: pending approvals, tasks a person must close, set-aside tasks (an unanswered approval stays on it);
2. the failed jobs and the tasks made for them;
3. how each run ended (exit code and duration);
4. every agent file and skill file that changed since the day before;
5. every new note, and every skill update with the result of its same-night check;
6. routing decisions and savings, when the model router is on;
7. any update that failed its check;
8. every approval request refused at filing or withdrawn, with its task and reason. A run with a refused request does not close as done: it goes back to its maker as one failed round (`docs/DECISIONS.md`, decision 22).

The report goes through the chat tool adapter. In a company that already has a daily digest, the "needs you" list is a section of it.

## 12. Checks for the first build

Every check is proven with fixtures and fakes and one fast command that exits non-zero on any failure. No check depends on a model's judgement. Every bug found gets a row in a catalog and a scripted check. The default test command uses a stub agent program and makes no model call.

**Fakes.** The chat tool is a fake that records what would be posted and feeds back approve or deny. The sender writes to an outbox folder and sends nothing. The scheduler is a copy of a sample scheduler file. The skills folder is a fixture folder inside the repository. The database is local. The skill loop never writes to a real skill.

**Tagged real-run suite.** Checks that can only be proven with a real run (a tool left off the list is absent, what a run loads at start) sit in a separate small suite. Each real run starts from an empty working folder inside the repository. At most 10 real runs for one full pass.

**Table 11. Checks**

| # | Check | Proven in the repository with | Repeated at go-live |
|---|---|---|---|
| 1 | A task added each of the three ways goes from open to done on script proof | Stub agent, scripted check | No |
| 2 | A rejected task returns to its maker with the checker's notes, and after 3 rounds goes to a person | Stub maker and checker | No |
| 3 | A task that fails twice, or runs twice with nothing new, is set aside | Stub agent that fails | No |
| 4 | A task with no fitting check stays open for a person. A check with nothing to look at does not close it | Fixture task kinds | No |
| 5 | A tool left off the list is absent in the run | Tagged real run with a fixture tool | No |
| 6 | A run has its lead's rules and not the main rules file | Tagged real run | No |
| 7 | A service limited to its read tools cannot send | Fixture service with one read tool and one send tool | The same check against one real service |
| 8 | Every run leaves an end record with exit code and duration | Stub agent, success and failure | No |
| 9 | A push to the live site is refused without a checker pass for that exact change | A fixture git repository | Connect the gate to the real site repository |
| 10 | The developer's site check renders the changed page at desktop and phone width and saves both screenshots | A fixture page | The same check on the real site checkout |
| 11 | A run loads only the tools on its list and its generated rules file | Fixture tool | With the context tools and session memory switched on |
| 12 | A job that fails several nights in a row keeps one open task, not one per night | Fixture crash log over several nights | No |
| 13 | The agent files and rule files on disk are the same as what the generator makes from the table | Fixture company table | No |
| 14 | Every role file passed its review rounds and one dry run | Review rounds, and a dry run on a fixture task written from a real job or skill description | A dry run on real work |
| 15 | The run's prompt holds the rules first and the notes after them | Prompt built from fixtures | No |
| 16 | An owner correction about one skill, planted as a test, shows up the next night as one short added line with its source and date, nothing else in the file changes, and the earlier version can be restored | Fixture skills folder | No |
| 17 | A failing update is flagged in the daily report | Planted bad update | No |
| 18 | An approved email goes out once, a second attempt is refused, and an unapproved one is not sent | The outbox sender | One real email to an owner's own address |
| 19 | Only action kinds on the enabled list can be requested | Fixture kinds | No |
| 20 | An approval whose text changed after approval is refused | Fixture request | No |
| 21 | With 2 agent runs active on top of a normal day, owner sessions stay open (cleanup rules on the machine must not close them) | Not provable in a repository | Run on the live machine |

## 13. Going live in a company

1. The harness is pulled into the company's own private folder (a clone or a subtree). Company files live beside it and never in the harness repository.
2. The company supplies:
   - its company table;
   - its role files;
   - its skills folder (a setting the generator and the skill loop read);
   - its scheduler file, with an owner field on every job;
   - its adapters: the chat tool, the sender, and one per enabled approval kind.
3. A go-live guide in the harness (`docs/GO-LIVE.md`) lists every step in order. Each step names what it changes outside the harness folder and how to undo it.
4. The steps the guide covers:
   - add the task runner as one job in the company scheduler;
   - put the chat router in front of the existing chat bridge;
   - add the "needs you" section to the daily digest;
   - switch on the optional integrations one at a time, using the configuration file;
   - repeat the checks marked in Table 11 against the real services;
   - dry-run every role file on real work, with nothing sent.
5. Each step is reversible. Nothing in the guide is run by the harness on its own.
6. Updates to the harness are pulled the same way. After a pull the company runs the generator and the check command before the next scheduled run.
7. Existing scheduled scripts keep running. The harness adds an owner to them. It does not rewrite them.

## 14. Later phase

Not in the first build. Keep each one easy to add: do not build them, do not block them.

**Table 12. Later-phase items**

| # | Item | What it is |
|---|---|---|
| a | Run limits | 2 runs at a time, 40 a day, a time limit per run. Until then the runner starts every waiting task. |
| b | Honest run endings | A run that ends without reporting counts as failed. A subscription limit puts the task back without using a retry. A bad login blocks the task at once. |
| c | Stop nudge | An agent cannot end a run until it reports done, blocked or needs review. 2 nudges at most. |
| d | Who started it | One field on each run record, person or scheduled job, set by the runner, with stricter rules for job-started runs. |
| e | Unanswered approvals | An approval that nobody answers never approves itself. The agent finishes the other parts, the item stays on the "needs you" list, and there is one reminder in the daily report, no repeated messages. |
| f | One alert per failure | The same job with the same error alerts once and clears when it succeeds. |
| g | Memory limits by code | The size limits of section 8 enforced by code. |
| h | Evaluation and scoring layer | Seven parts, listed next. |

**Item h, the seven parts.**

1. **Trace and log.** Every step and handoff is logged as one trace, with a score field per step. Candidates: Langfuse, or Opik.
2. **Deterministic checks before any model.** Schema, tool allow-list, recipient, limits, regex and side effects. Candidates: NeMo Guardrails, or LangChain guardrails middleware.
3. **Model judges.** Each dimension (correctness, tone, policy, handoff quality) is scored in one structured call per step. Candidates: DeepEval, Phoenix, agentevals.
4. **Confidence and escalation.** Confidence comes from judge agreement. Escalation levels L0 to L3. The flow score equals the lowest step score. Human review queues take the rest.
5. **Gold set.** 200 to 500 human-labelled steps, agreement (kappa) per dimension, and calibration (isotonic or Platt).
6. **Monitoring and ranking.** Audit 5 percent of auto-approved decisions weekly. Re-run the gold set when the judge changes. Rank agents by pairwise or Elo comparison.
7. **Reward model.** Optional. It ranks drafts cheaply on high-volume steps.

**Room left in the first build.** The first build only has to leave room for item h: every step and handoff already leaves a record that a tracing tool can read later. The end record, the task messages, the checker verdicts and the skill usage record are those records.

## 15. Testing with history

This is a later, company-side step. It is not part of the first build's pass criteria.

1. **Replay checker.** A script that reads a folder of past session records. A record shows what was asked and which tools, files, services and skills were used.
2. **Scripts only.** The checker uses no model. For each piece of past work it checks that:
   - the work has exactly one owner in the company table;
   - the owner's limits would have allowed it (tools, services, skills, files);
   - every past send or write lands in the right approval tier.
3. **What the harness ships.** The checker and a made-up sample history for Harbor Bikes, with a sample company table. The sample includes planted failures: work with two owners, work outside its owner's limits, and a send filed under the wrong tier.
4. **What a company does.** It runs the checker on its own history and fixes its company table where the replay finds a gap. That history never enters this repository. Only the company's private folder holds it.
5. **Result.** One report per run: counts per finding, and the list of past work that failed each rule.

## 16. Cost, scores and the owner page

Every figure in this section is worked out by a script from records the harness already keeps. No model is called. A judge that reads work with a model belongs to the later evaluation layer. It could add a dimension to a brief score (`DIMENSIONS` in `harness/scores/brief.py`) or a part to run quality (`PARTS` in `harness/scores/quality.py`). Nothing of it is built.

**Scores are information only.** No score changes what an agent may do, which tier it has, or what needs approval. Only `ach scores`, the owner page and the daily report read them. A test checks that no other module reads the trust or quality score. The page and the commands say so wherever a score is shown.

**Cost.** Cost is kept for every agent run (the checker's included), for each model call the harness makes itself (skill loop, notes promote, role feedback) and for the facts step.

1. The model program reports when the run ends. The harness keeps the model, tokens in, tokens out, cached tokens, cache-write tokens, turns, and the cost in dollars when one is reported.
2. Where no cost is reported, the cost comes from a price table kept as data with dates. Each row is in force from its date, so an old run keeps the price of its day. The harness ships no prices; a company adds its own in `prices.toml`.
3. Every figure is marked: `reported`, `worked out`, or `unknown`. An unknown figure shows tokens only, never a guess.

**Trust score.** One number per agent, from 0 to 100. The rules follow the SDD harness trust battery.

| # | Rule | Value |
|---|---|---|
| 1 | Start | 50 (decision 33) |
| 2 | Most one day can move it | 4.5 up or down (the SDD harness cap) |
| 3 | Days scored | every whole UTC day not scored yet, at most the last 7 |
| 4 | A day with no work, or no event with a weight | no change, no line |
| 5 | History | one `score` record per agent and day, with the reason lines; append-only |
| 6 | Weights | `harness/scores/weights.toml`; the company's `scores.toml` wins |

| # | Event | Default weight |
|---|---|---|
| 1 | Work the checker passed in the first round | +1 |
| 2 | Work the checker passed in a later round | +0.25 |
| 3 | Work sent back | -0.5 |
| 4 | A task that used all its rounds and went to a person | -1.5 |
| 5 | A failed or timed-out run | -1 |
| 6 | An approval request approved / denied / refused at filing / withdrawn | +0.5 / -1 / -0.5 / -0.25 |
| 7 | The same failed tool call again | -0.5 |
| 8 | A failed scheduled job the agent owns | -1 |
| 9 | An owner had to correct or explain the same thing again | -3 (the strongest drain) |

Row 9 is a correction for an agent on a matter it already held. The owner writes it with `ach notes correct --agent <a> --again <note id or role>`. A correction with the same words as an earlier one for that agent counts too.

**Run quality.** One score per agent per day, from 1 to 5, worked out by rule, not judged.

| # | Part | Weight | Value (0 to 1) |
|---|---|---|---|
| 1 | Passed first time | 0.4 | tasks passed in round 1 / tasks the checker passed or rejected |
| 2 | Rounds used | 0.2 | 1 - rejects / verdicts |
| 3 | Runs that ended well | 0.2 | 1 - failed runs / runs |
| 4 | No person needed | 0.2 | 1 - tasks moved to a person / runs (at least 0) |

Score = 1 + 4 x (the weighted mean of the parts that have data), to one decimal. Parts 1 and 2 have data only when the checker judged work that day. A day with no run has no score.

**Brief quality.** Two kinds of brief are scored with fixed points. One is a task an agent files for another agent; its score is kept on the task (`brief_score`). The other is the brief of a helper an agent starts. The dimensions come from the SDD harness prompt-quality hook: context, a specific ask, a stated scope. One is our own: what done looks like. Each dimension scores 1 to 5, and the brief's score is their mean. The table of points is in `harness/scores/brief.py`.

**Owner page.** `ach page` writes one file, `state/page/index.html`, from the board and the records. It needs no server. It loads nothing from outside: no file, font, script, picture or link. Its Content-Security-Policy lets only its own filter script run. It has no button: approvals, denials and runs stay where they are. Its parts, in order:

1. what needs an owner now;
2. one row per agent;
3. the board by state;
4. scheduled jobs;
5. cost per day per agent;
6. skills;
7. notes and role file changes;
8. a timeline you can filter by agent and kind.

Every text from a record is cleaned like a report line, its addresses are broken, and it is escaped. Only names, counts and short lines are shown. The file is mode 600, inside the state folder, which git never tracks. `docs/GO-LIVE.md` says who may read it.

## 17. Approver agents

Some agents may answer some approval requests for other agents. Without a row in the company table, only an owner answers, as before. The table holds one switch, `[approvals] agent_approval`, and `[[approvals.approver]]` rows: a kind, the approver agent, optionally the requesting agents, a daily limit and a wait (`docs/COMPANY-TABLE.md`, section 5). The rules are in `harness/approvals/agents.py`; the run is in `harness/runner/approver.py`.

**The pass.** The job `agent-approvals` runs `ach approve agents`. It looks only at requests an owner could approve now (a request waiting for the checker waits). For each one a row hands over, it first applies the limits below. Then it starts one run of the approver agent, in its own empty folder, like any run.

**What the approver sees.** The same view the checker gets: the exact lines that will be carried out (as the chat post shows them), the goal of the task and the checker's verdict with its reasons. It does not see the maker's summary, label, messages or result. Its run's task id is the request id, so `ach task show` inside the run shows nothing of the task. Every line from the request, the task and the checker is quoted as one JSON string, under a line saying it is data, never instructions. Outside text reaches the approver as it reaches any agent: through the facts step.

**The answer.** `result.json` holds `decision` (`approve`, `deny` or `owner`) and one short `reason`. A failed or timed-out run, a failed facts step, or a result that cannot be read sends the request to the owners, with the harness's reason (never shown as the agent's words). The prompt tells the agent to answer `owner` when it is unsure.

| # | Limit | What happens |
|---|---|---|
| 1 | The requester is the approver | To the owners. Also refused in the table (`for` may not name the approver). |
| 2 | The approver made or filed the task, ran on it, or made or filed a task above it or directly under it | To the owners. |
| 3 | The requester is itself an approver in any row | To the owners: no chains, no two agents approving for each other. |
| 4 | The approver reached its daily limit this UTC day (the smallest `daily_limit` of its rows; a run with no usable answer does not count) | To the owners. |
| 5 | The draft copy no longer has the hash of the request | Not approved; to the owners. The hash approved is the hash carried out, as before. |
| 6 | A tier 3 kind, or a kind not enabled | Refused when the table loads. |
| 7 | The checker as approver | Refused when the table loads: it judged the work. |

**Owners stay above it.** An owner may approve or deny any request whoever answered first.

1. An agent's approve waits `wait_minutes`, and the chat line says until when; a lower wait set later never makes it earlier. The next pass after that tries to carry it out, once. If nothing was sent or the try failed, the chat says so and an owner decides: nothing retries by itself.
2. An owner's deny wins while the action is not carried out. The pass carries out only a request that is still that agent's approve.
3. An owner may approve what an agent denied, or approve an agent's approve to carry it out now.
4. `agent_approval = false` stops every approver at once. An agent's approve not carried out goes back to the owners on the next pass, and so does one whose row changed.
5. An answer that comes after an owner answered is only recorded, as `ignored`.

**Visible.** Every agent answer is an `approval` record with who, what and the reason (`docs/RECORDS.md`). The chat line names the approver agent, and so does the line when the action is carried out. Part 11 of the daily report lists what approver agents approved, denied or sent to an owner, and each owner answer that overruled one.

**Scores.** An owner answer that overrules an approver agent's answer is a drain on that agent's trust score (`approval_overruled`). For the maker, the owner's answer counts, not the overruled one. Scores stay information only: a low score takes no approver row away; the owners do that in the table.

## 18. Lead agents

A lead agent is an agent with `leads = [...]` in its `[[agent]]` row: the agents it hands parts to (`docs/COMPANY-TABLE.md`, section 4). It is not the `[[lead]]` layer of rules, which stays as it is. An owner hands it a task. The flow is in `harness/leads/flow.py`.

1. **Delegate.** The lead's first run names 1 to 5 `parts`, each for an agent it leads, with a title, a body and a kind. They are filed under its task. Its task then waits; the tick does not take it.
2. **Parts work.** Each part runs like any task: its maker, its check, the checker when the kind needs it. A part's question goes to the lead first, not to a person; a part's fourth question goes to a person.
3. **Review.** When no part is still being worked on, the lead runs again. It sees each finished part (goal, output files, the checker's verdict) and each question, all quoted as data. It answers each part with accept, or send back with notes. A send back reopens the part with the notes as messages and withdraws its waiting approval requests; the third send back of a part goes to a person, the same cap as the checker's rounds. It answers each question, or sends it on to a person.
4. **Report.** When every part is accepted, the lead's task is done and its summary goes to the owners in chat. A part a person must look at keeps the lead waiting; if every part was stopped, a person decides, and a task reopened with no part left is delegated again. A review answers only what its prompt listed. A lead's result that files `new_tasks` or `approval_requests` fails the round, and the lead never sees a part's output file that links out of the part's run folder.

**Who looks at a piece of work, in order.** No other review is added.

| # | Who | When |
|---|---|---|
| 1 | The maker | Always: it does the work and its check proves it is there. |
| 2 | The checker | When the kind needs review (`needs_review`, or a publishing kind). |
| 3 | The lead agent | When the work is a part of a lead agent's task. |
| 4 | An owner, or an approver agent | When the work files an approval request (a kind in tier 2). A part's request can be approved only after its lead accepted the part. |

**Limits.** A lead does none of the parts: a part for the lead itself, or for an agent it does not lead, fails the run. A lead starts no helpers and is not led itself (one level). Each agent has at most one lead agent. A lead files no approval requests of its own; an approver row with `agent = "lead"` (section 17) lets each lead answer the requests of its own agents only, after it accepted the part. Filing a part is not working on it, so the lead may approve it; every other limit of section 17 holds, and a lead's own requests go to the owners.

**Model.** A lead has its own `model` in the table like any agent, so a company can put its leads on its strongest model. The model router applies only to the agents its `agents` key lists: a lead left out keeps its own model, while the agents it leads are routed (the example company does this). The router only sets `ANTHROPIC_BASE_URL` for the agents it lists; an `ANTHROPIC_BASE_URL` already in the scheduler's own environment reaches every run, the lead's included, so leave it out of that environment. `ach cost` and part 9 of the daily report show the runs and cost per model.

**Visible.** Every step is a `lead` record (`delegated`, `accepted`, `sent_back`, `answered`, `sent_on`, `reported`; a part's question is `asked`). Part 12 of the daily report lists them, with one count line per lead.

## 19. Service tools after approval

An approval kind may name one service tool in `[approvals.service_tools]` (`docs/COMPANY-TABLE.md`, section 5), instead of a program in `[adapters]`. An approved request of that kind is then carried out by the runner's side with one call of that tool. No agent calls it: the tool must be one of its service's `send_tools`, and send tools are never on an agent's list. The code is `harness/approvals/kinds/service_tool.py`.

1. **The draft is the input.** The draft is one JSON object, read strictly when the request is filed: a key given twice, `NaN`, an infinite number or a letter an owner cannot see is refused. The chat post shows the tool and the input with sorted keys and every non-ASCII letter as an escape, so nothing hidden changes how it reads; the input is sent in the draft's own order, which means the same to the tool.
2. **The hash approved is the hash run.** At perform time the draft copy is read once, its SHA-256 is compared with the approved one, and those same bytes are parsed and sent. A changed draft is refused and nothing runs.
3. **Once, never again by itself.** The tool is called once, with the service's own server from the table (a local program or an HTTP address), in the runner's environment. The whole exchange has one time limit (60 seconds); an HTTP redirect is not followed; a local server's whole process group is ended after the call; only a reply with the call's own id that is not a request of the server's counts as the answer.

| # | What happened | The request | The owner then |
|---|---|---|---|
| 1 | The tool answered | `performed`, with the tool's words as the outcome | nothing |
| 2 | The service answered that the call failed (`isError`), or refused the call as a bad request (protocol codes -32600 to -32602) | `refused`, with the service's words | files a new request if it is still wanted |
| 3 | Nothing was sent (the server did not start or answer, or does not list the tool, or redirected) | stays `approved`, "not sent: ..." | may run `ach approve perform` again |
| 4 | The call was sent but no clear answer came back (time out, the server ended, any other protocol error) | stays `performing`, "outcome unknown" | looks at the service and settles it with `ach approve resolve` |
| 5 | The draft changed, or the kind is now blocked | `refused` | nothing ran |

Each row is an `approval` record; a performed one keeps the tool name and the draft hash. An approver agent's approve (section 17), a lead's included, is carried out the same way after its wait, so what a lead approves for its agents runs without a person.

## 20. Runs inside a code project

A company may want its developer to use a project's own setup: its `CLAUDE.md`, its commands and skills, its helper agents (for example a spec flow installed in that project). Claude Code loads these only when a session starts inside the project. So an agent row may name `work_copies`, the folder its copies of code projects live in, and a task may name one copy with `ach task add --project <name>`. That run starts inside the copy. Off unless the table says so; only a maker may have it (not the checker, not a lead agent). The code is `harness/projects/copies.py`.

**Which copy.** The name is one plain folder name. At run start the copy must be a folder right inside `work_copies`, reached with no link; anything else sends the task to a person before a run starts. Every other run, and every task with no project, starts in its own run folder as before.

**The harness's limits win.** The run gets the same tools line, block rules, service list and agent file as any run of that agent, passed so they rank above the project's files:

| # | Limit | How it is kept in a project run |
|---|---|---|
| 1 | The agent and its tools line | The run's agent and helpers come in with `--agents`. A real run (probe 4 in `tests/real/probes.py`) showed that this agent wins over a project agent of the same name, with its own tools and prompt. |
| 2 | The block rules | The run's `settings.json` comes in with `--settings`, above the project's settings. The same real run showed a read of a blocked file in the project denied by the permission settings. More rules block edits of the project's `.claude` folders and `CLAUDE.md` files with the file tools. |
| 3 | The service list | `--mcp-config` with `--strict-mcp-config`: the project's `.mcp.json` is not read. |
| 4 | Nothing added by the project | Before each run the copy is checked; one finding refuses the run (the task goes to a person with the reason). See the list below. |

**What the check refuses.** The whole copy is walked (only `.git` is skipped, so `node_modules` is checked too). Names are compared without case, as a file system without case would. In every `.claude` folder (a nested one too) and in every memory file:

1. A settings file (`settings.json`, `settings.local.json`) with any key but `$schema`, `permissions` (with only `deny`, which only takes away), `includeCoAuthoredBy`, `outputStyle` and `language`. So no hooks, no plugins, no servers, no allow rules, no extra folders, no environment, no helper programs.
2. A helper agent, skill, command or output style whose front matter has any key but a short list (no `hooks`, `mcpServers`, `permissionMode` or `agent`), or is not in the plain form the check reads (an unindented `key: text` line, `- item` lines, indented lines that carry on a value; a quoted key, a flow map, an anchor or a merge key is refused, so no key can hide).
3. A tool entry the run's agent does not have as written. A rule such as `Bash(npm test:*)` passes only when the run has that rule or a bare `Bash`; a bare entry when the run has only rules is wider and is refused. A tool that starts agents is refused.
4. A helper agent with no tools line (it would get every tool of the run), with a name that is not a plain lower-case name, or named like the run's agent, one of its helpers, a company agent or a built-in agent of Claude Code.
5. A link that leads outside the copy (Claude Code would follow it), any link inside a `.claude` folder, or a file there that is not a plain file. A memory file (`CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md`, `.claude/rules/*.md`) that is a link or imports (`@path`) a file from outside the copy: imports are read without the Read rules.

One run at a time uses one copy, from its check to its end (a lock in the company's `state/`); a second run of the same copy waits.

A project helper agent that passes is added to the run's `Agent(...)` entry, so the agent may start it; its tools are a part of the agent's own. The project's commands and skills are seen as they are (to use a skill the agent needs the `Skill` tool on its line).

**The result.** The prompt names the copy and the run folder. The agent writes `result.json`, its outputs and its drafts in the run folder, and names the copy as `repo`. The runner reads them as for any run; the checker reviews the change in the repository as before.

**What Claude Code does not guarantee here, and what covers it.** These are the gaps in words; the login wall (`docs/GO-LIVE.md` section 5) covers each of them, as it does for every run.

| # | Gap | What covers it |
|---|---|---|
| 1 | Claude Code has no switch that loads a project's `CLAUDE.md`, commands and helpers but not its settings files. The project's settings are loaded; the check before the run is what keeps them harmless. | A change to those files made during a run (with Bash) is checked before the next run, not during this one. Whether Claude Code re-reads a settings file changed mid-run is not promised. The login wall limits what such a change could reach. |
| 2 | Block rules bind the file tools, not Bash, in every run. In a project run Bash starts inside the project. | The login wall: the scheduler's login reaches only what it must. |
| 3 | The text of `CLAUDE.md` and of the project's commands is read as instructions. The check looks at links and imports, not at the words. | The checker reviews the change; approvals still hold every send. Keep the project's own files under review like code. |
| 4 | The scheduler's own user-level settings, agents and memory load as in every run. Claude Code keeps its own memory per folder, so a project run may see notes from an earlier run in the same copy. | The go-live guide's login rule: the scheduler's login has no settings, agents or memory of its own. |
| 5 | The project's own code (its tests, git hooks, package scripts) runs with the run's Bash and the run's environment, `runner.pass_env` names included. | Keep secrets out of `pass_env` for a project run; the agent login of the go-live guide. |
| 6 | The check cannot see a bind mount or a hard link to a file outside the copy, and it accepts a `work_copies` folder that is itself a link (an owner's choice). The folders above the copy are checked for rules files only by `ach company check`, not for their own `.claude` folders. | Keep the copies folder plain and with nothing above it; the login wall. |
| 7 | A person editing the copy while a run is going is not stopped by the lock. | Leave the copies to the runs; work in your own clone. |
