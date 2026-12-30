"""One agent run, from an empty folder, and what happens to the task after it.

Flow: docs/BUILD-PLAN.md section 6. The runner, not the agent, writes the end record, runs the proof
check and moves the task. Every state change names the state it expects, so a run that ends after a
person moved or stopped the task changes nothing.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import signal
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from harness import cost, proofs, records
from harness.approvals import requests, tiers
from harness.board import actions, db, running
from harness.board import tasks as board
from harness.company.table import Company, CompanyError, load
from harness.facts import extract as facts_step
from harness.generator import build
from harness.generator.build import PLACEHOLDER
from harness.integrations import config as integrations
from harness.integrations import routing
from harness.leads import flow as leads
from harness.memory import failures, notes
from harness.projects import copies
from harness.runner import prompt as prompts
from harness.runner import review, transcript
from harness.scores import brief as scores_brief
from harness.skills import usage

CHECKER = "checker"
SET_ASIDE_AFTER = 2  # fails, or repeats of the same output (design section 3, item 8)
RESULT_STATUSES = ("done", "blocked", "question")
MAX_NOTES = 3
MAX_NEW_TASKS = 5  # per run: a run cannot flood the board
MAX_APPROVALS = 3  # per run: an owner is not flooded with requests
TIMEOUT_EXIT = 124
FACTS_EXIT = 125  # the run was stopped because its facts step failed
RUNNER_FILES = frozenset({"prompt.md", "result.json", "transcript.jsonl", "stderr.txt", "mcp.json",
                          "prompt-seen.md"})


class ResultError(ValueError):
    """result.json is missing or does not fit the contract."""


@dataclass
class RunOutcome:
    task_id: str
    run_id: str
    exit_code: int
    duration_s: float
    state: str
    reason: str
    result: dict = field(default_factory=dict)


def _relative_path(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    path = Path(value)
    return not path.is_absolute() and ".." not in path.parts


def read_result(run_dir: Path, *, checker: bool) -> dict:
    path = run_dir / "result.json"
    if not path.is_file():
        raise ResultError("no result.json")
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ResultError(f"result.json is not valid JSON: {exc}") from exc
    if not isinstance(result, dict):
        raise ResultError("result.json must be an object")
    if result.get("status") not in RESULT_STATUSES:
        raise ResultError(f"status must be one of {RESULT_STATUSES}")
    for key in ("outputs", "notes", "approval_requests", "new_tasks"):
        if key in result and not isinstance(result[key], list):
            raise ResultError(f"{key} must be a list")
    if not all(_relative_path(o) for o in result.get("outputs", [])):
        raise ResultError("outputs must be paths inside the run folder")
    if any(o.strip("./") in RUNNER_FILES or Path(o).parts[:1] in ((".claude",), (facts_step.RUN_STATE,))
           for o in result.get("outputs", [])):
        raise ResultError("outputs may not name the runner's own files")
    for key in ("repo", "summary", "message", "page", "post_id"):
        if key in result and not isinstance(result[key], str):
            raise ResultError(f"{key} must be text")
    if checker and result["status"] == "done":
        if result.get("verdict") not in ("pass", "reject"):
            raise ResultError("checker result needs verdict pass or reject")
        reasons = result.get("reasons", [])
        if not isinstance(reasons, list) or (result["verdict"] == "reject" and not reasons):
            raise ResultError("a reject needs reasons")
    return result


def outputs_hash(run_dir: Path, outputs: list[str]) -> str:
    digest = hashlib.sha256()
    root = run_dir.resolve()
    for name in sorted(outputs):
        path = (run_dir / name).resolve()
        digest.update(name.encode("utf-8") + b"\0")
        inside = path.is_relative_to(root) and path.is_file()
        digest.update(path.read_bytes() if inside else b"<missing>")
    return digest.hexdigest()


def prepare_run_dir(company: Company, agent: str, run_id: str, prompt_text: str,
                    extra: integrations.Applied | None = None) -> Path:
    """A fresh empty folder holding only what this run needs. Fails closed: no run starts without its
    generated agent file, block rules and service list, or when they are out of date with the table.
    `extra` is what the integrations that are on add (servers, tool names, prompt lines)."""
    extra = extra or integrations.Applied()
    gen = prompts.generated_dir(company.root, agent)
    agent_file = company.root / "generated" / "agents" / f"{agent}.md"
    needed = [agent_file, gen / "settings.json", gen / "mcp.json"]
    missing = [p.relative_to(company.root).as_posix() for p in needed if not p.is_file()]
    if missing:
        raise CompanyError(f"generated files missing for {agent}: {', '.join(missing)}; run `ach gen`")
    drift = build.drift(company)
    if drift:
        raise CompanyError(f"generated files are out of date ({drift[0]}); run `ach gen`")
    # Checker folders get a name prefix that every other agent's deny list blocks (conduct notes).
    run_dir = company.runs_dir / (f"{build.CHECKER_RUN_PREFIX}{run_id}" if agent == CHECKER else run_id)
    run_dir.mkdir(parents=True, exist_ok=False)
    claude_dir = run_dir / ".claude"
    (claude_dir / "agents").mkdir(parents=True)

    def fill(source: Path) -> str:
        text = source.read_text(encoding="utf-8").replace(PLACEHOLDER, str(company.root))
        text = text.replace(build.RUNS_PLACEHOLDER, str(company.runs_dir.resolve()))
        return text.replace(failures.HARNESS_PLACEHOLDER, str(failures.HARNESS_ROOT))

    for source in [agent_file, *sorted((gen / "helpers").glob("*.md"))]:
        text = fill(source)
        if source == agent_file:
            text = integrations.add_tools(text, extra.tools)
        (claude_dir / "agents" / source.name).write_text(text, encoding="utf-8")
    (claude_dir / "settings.json").write_text(fill(gen / "settings.json"), encoding="utf-8")
    (run_dir / "mcp.json").write_text(integrations.add_servers(fill(gen / "mcp.json"), extra.mcp), encoding="utf-8")
    (run_dir / "prompt.md").write_text(integrations.add_prompt(prompt_text, extra.prompt), encoding="utf-8")
    return run_dir


def _command(company: Company, agent: str, run_dir: Path, project: Path | None = None) -> list[str]:
    values = {"agent": agent, "mcp_config": str(run_dir / "mcp.json"), "run_dir": str(run_dir),
              "prompt_file": str(run_dir / "prompt.md"), "company": str(company.root),
              "python": sys.executable, "harness": str(Path(__file__).resolve().parents[1])}
    command = [part.format(**values) for part in company.agent_command]
    if project is not None:  # a run in a work copy (design section 20)
        values |= {"settings": str(run_dir / ".claude" / "settings.json"), "agents": str(run_dir / copies.AGENTS_FILE)}
        command += [part.format(**values) for part in copies.PROJECT_ARGS]
    return command


def prepare_project(company: Company, agent: str, task: dict, run_id: str, run_dir: Path, copy: Path) -> None:
    """Check the work copy and write the run's own agents and block rules for it (design section 20).
    Raises `ProjectError` before anything starts."""
    own = company.agents[agent]
    taken = {agent, *(h.name for h in own.helpers), *company.agents}
    helpers = copies.scan(copy, copies.tools_line(run_dir, agent), taken)
    settings_path = run_dir / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings.setdefault("permissions", {}).setdefault("deny", []).extend(copies.deny_rules(copy))
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    (run_dir / copies.AGENTS_FILE).write_text(json.dumps(copies.agents_file(run_dir, agent, helpers), indent=2) + "\n",
                                              encoding="utf-8")
    records.write(company.root, "note", who="runner", what=f"run starts in project {task['project']}",
                  task_id=task["id"], run_id=run_id,
                  detail={"layer": "runner", "project": task["project"], "path": str(copy),
                          "project_helpers": helpers})


# The environment a run sees: these names and prefixes from the runner's own environment, plus the table's
# `[runner] pass_env` names, plus the integrations' env. Everything else (sender, poster and API keys of the
# scheduler's login) stays out of the run.
RUN_ENV_NAMES = frozenset({"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TZ", "TMPDIR",
                           "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
                           "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
                           "ACH_BROWSER",  # the site check launcher (`ach sitecheck` inside a run)
                           "ACH_STUB_PLAN"})  # the stub agent's plan, in the default check only
RUN_ENV_PREFIXES = ("LC_", "XDG_", "ANTHROPIC_", "CLAUDE_")  # ACH_ names: only the ones above and the markers
RUN_BIN = Path(__file__).resolve().parents[2] / "bin" / "run"  # holds the one `ach` a run may type


def run_env(company: Company, extra_env: dict[str, str] | None, markers: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k in RUN_ENV_NAMES or k.startswith(RUN_ENV_PREFIXES) or k in company.pass_env}
    env.update(extra_env or {})  # from the integrations that are on; the run's own markers below win
    env.update(markers)
    env["PATH"] = os.pathsep.join([str(RUN_BIN), *(p for p in env.get("PATH", "").split(os.pathsep) if p)])
    return env


def _wait_unreaped(pid: int, timeout_s: float | None, stop=None) -> bool:
    """Wait until the process ends, without reaping it. False when the time limit passes first, or when
    `stop()` turns true (the facts step failed). No time limit (None, the default of the company table)
    waits as long as the run takes."""
    deadline = None if timeout_s is None else time.monotonic() + timeout_s
    while True:
        if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is not None:
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        if stop is not None and stop():
            return False
        time.sleep(0.05)


def execute(company: Company, agent: str, run_dir: Path, task_id: str, run_id: str,
            extra_env: dict[str, str] | None = None, project: Path | None = None) -> tuple[int, float]:
    """`project`: the work copy the run starts in (design section 20); None starts it in its run folder."""
    markers = {"ACH_RUN_ID": run_id, "ACH_TASK_ID": task_id, "ACH_AGENT": agent,
               "ACH_COMPANY": str(company.root), "ACH_COMPANY_DIR": str(company.root)}
    if project is not None:
        markers["ACH_RUN_DIR"] = str(run_dir)  # the result is written there, not in the working folder
    env = run_env(company, extra_env, markers)
    started = time.monotonic()
    with (run_dir / "prompt.md").open("rb") as stdin, (run_dir / "transcript.jsonl").open("wb") as out, \
            (run_dir / "stderr.txt").open("wb") as err:
        try:
            # Own process group, so a timeout also stops what the agent started (tools, servers).
            proc = subprocess.Popen(_command(company, agent, run_dir, project), cwd=project or run_dir,
                                    stdin=stdin, stdout=out,
                                    stderr=err, env=env, start_new_session=True)
        except OSError as exc:
            err.write(f"agent command cannot start: {exc}\n".encode())
            return 127, time.monotonic() - started
        running.mark(company.root, task_id, pid=proc.pid, run_id=run_id, agent=agent)  # an owner may stop it
        try:
            failed_facts = run_dir / facts_step.FACTS_FAILED
            timed_out = not _wait_unreaped(proc.pid, company.run_timeout_s, stop=failed_facts.exists)
            stopped = timed_out and failed_facts.exists()
            # Nothing the agent started may outlive its run (for example a loop waiting to answer its own
            # approval request): end the whole process group on every exit. The leader is not reaped yet,
            # so its process group id cannot have gone to another process.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            code = proc.wait()
            if stopped:
                err.write(b"run stopped: the facts step failed\n")
                code = FACTS_EXIT
            elif timed_out:
                err.write(f"run stopped after {company.run_timeout_s} s\n".encode())
                code = TIMEOUT_EXIT
        finally:
            if proc.returncode is None:  # an interrupt while waiting: the run must not go on alone
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                proc.wait()
            running.clear(company.root, task_id, run_id)
    return code, time.monotonic() - started


def _record_messages_and_notes(company: Company, task: dict, agent: str, run_id: str, result: dict) -> None:
    message = result.get("message")
    if isinstance(message, str) and message.strip():
        records.write(company.root, "message", who=agent, what=message.strip(), task_id=task["id"], run_id=run_id)
    lines = [n for n in result.get("notes", []) if isinstance(n, str) and notes.clean_line(n, 300)][:MAX_NOTES]
    try:
        for line in lines:  # the warm tier: the agent's notes log (design section 8, table 9, row 1)
            notes.add(company, f"log:{agent}", line, source=f"run {task['id']}", who=agent, task_id=task["id"],
                      run_id=run_id)
    except Exception as exc:  # noqa: BLE001 (a broken notes file must not throw away the finished work)
        records.write(company.root, "message", who="runner", task_id=task["id"], run_id=run_id,
                      what=f"run notes not saved: {type(exc).__name__}: {exc}"[:300])


def _move(conn, company: Company, task: dict, state: str, reason: str, run_id: str) -> tuple[str, str]:
    board.set_state(conn, company.root, task["id"], state, reason, who="runner", expected=("taken",),
                    run_id=run_id)
    return state, reason


def _fail(conn, company: Company, task: dict, run_id: str, reason: str) -> tuple[str, str]:
    # Counters change only after the guarded move, so a task a person moved meanwhile keeps its counts.
    count = task["fail_count"] + 1
    if count >= SET_ASIDE_AFTER:
        moved = _move(conn, company, task, "set_aside", f"failed {count} times: {reason}", run_id)
    else:
        moved = _move(conn, company, task, "open", f"failed once: {reason}", run_id)
    board.update(conn, task["id"], fail_count=count)
    return moved


def _refused_round(conn, company: Company, task: dict, run_id: str, refused: list[str]) -> tuple[str, str]:
    """A run with a refused approval request counts as one round of the usual three, as a checker reject
    does: back to the maker with the reason, and after the third a person decides (decision 22)."""
    round_number = task["review_round"] + 1
    why = f"{len(refused)} approval request(s) refused: {refused[0].removeprefix(requests.REFUSED)}"
    if round_number >= review.MAX_REVIEW_ROUNDS:
        moved = _move(conn, company, task, "needs_person", f"round {round_number}: {why}; a person decides"[:400],
                      run_id)
    else:
        moved = _move(conn, company, task, "open", f"round {round_number}: {why}; back to the maker"[:400], run_id)
    board.update(conn, task["id"], review_round=round_number, same_output_count=0, last_output_hash="")
    return moved


# Runs whose requests finish_maker already filed (once per run, even when a person moved the task meanwhile).
_FILED_IN_FINISH: set[str] = set()


def _check_name(company: Company, task: dict) -> str:
    if task["check_name"]:
        return task["check_name"]
    agent = company.agents.get(task["agent"])
    if agent is None:
        return ""
    kind = agent.kind(task["kind"]) if task["kind"] else None
    return (kind.check if kind and kind.check else "") or agent.default_check


def finish_maker(conn, company: Company, task: dict, run_id: str, run_dir: Path, exit_code: int) -> tuple[str, str]:
    if exit_code != 0:
        return _fail(conn, company, task, run_id, f"exit code {exit_code}")
    try:
        result = read_result(run_dir, checker=False)
    except ResultError as exc:
        return _fail(conn, company, task, run_id, str(exc))
    _record_messages_and_notes(company, task, task["agent"], run_id, result)
    if result["status"] in ("question", "blocked"):
        detail = result.get("message") or result.get("summary") or "no detail"
        if result["status"] == "question":  # a part's question goes to its lead first (design section 18)
            asked = leads.on_question(conn, company, task, run_id, detail)
            if asked:
                return asked
        return _move(conn, company, task, "needs_person", f"agent {result['status']}: {detail}", run_id)

    # Same output: the first run sets the hash; each later run in a row with that hash counts 1.
    new_hash = outputs_hash(run_dir, result.get("outputs", []))
    if task["last_output_hash"] and new_hash == task["last_output_hash"]:
        same = task["same_output_count"] + 1
        if same >= SET_ASIDE_AFTER:
            moved = _move(conn, company, task, "set_aside", f"ran {same} times with nothing new", run_id)
            board.update(conn, task["id"], same_output_count=same)
            return moved
        board.update(conn, task["id"], same_output_count=same)
    else:
        board.update(conn, task["id"], last_output_hash=new_hash, same_output_count=0)
    task = board.get(conn, task["id"])

    check = _check_name(company, task)
    if not check:
        return _move(conn, company, task, "needs_person", "no fitting check: a person must confirm", run_id)
    ctx = proofs.CheckContext(company=company.root, task=task, run_dir=run_dir, result=result,
                              test_command=company.test_command, adapters=dict(company.adapters))
    started = time.monotonic()
    verdict = proofs.run_check(check, ctx)
    records.write(company.root, "check", who="runner", what=f"check {check}", task_id=task["id"], run_id=run_id,
                  ended=verdict, duration_s=time.monotonic() - started, output_ref=_rel(company, run_dir),
                  detail={"lines": ctx.detail} if ctx.detail else None)
    if verdict == proofs.FAIL:
        why = f"check {check} failed" + (f": {ctx.detail[-1]}" if ctx.detail else "")
        return _fail(conn, company, task, run_id, why)
    if verdict == proofs.EMPTY:
        return _move(conn, company, task, "needs_person",
                     f"check {check} had nothing to look at: a person must confirm", run_id)
    if task["needs_review"] or leads.lead_of_part(conn, company, task):
        _remember_work(company, task["id"], run_dir, result)  # before the state change: the checker needs it
    # Filed before the state change too: a checker started by another tick then always finds them.
    refused = _file_result_approvals(conn, company, task, run_dir, result)
    _FILED_IN_FINISH.add(run_id)
    held_back = [ln for ln in refused if ln.startswith(requests.HELD_BACK)]
    if held_back:  # the maker cannot fix a full queue: an owner answers older requests, then reopens it
        return _move(conn, company, task, "needs_person",
                     f"{held_back[0].removeprefix(requests.HELD_BACK)}: answer them, then reopen this task"[:400],
                     run_id)
    if refused:  # the owner would never learn the action was not filed: back to the maker
        return _refused_round(conn, company, task, run_id, refused)
    if task["needs_review"]:
        return _move(conn, company, task, "review", f"check {check} passed; waiting for the checker", run_id)
    return _move(conn, company, task, "done", f"check {check} passed", run_id)


def finish_lead(conn, company: Company, task: dict, run_id: str, run_dir: Path, exit_code: int,
                shown: frozenset[str] = frozenset()) -> tuple[str, str]:
    """A lead agent's run (design section 18): delegate on the first run, review on the later ones. `shown`:
    the parts and questions its prompt listed; only those need an answer."""
    if exit_code != 0:
        return _fail(conn, company, task, run_id, f"exit code {exit_code}")
    try:
        result = read_result(run_dir, checker=False)
    except ResultError as exc:
        return _fail(conn, company, task, run_id, str(exc))
    _record_messages_and_notes(company, task, task["agent"], run_id, result)
    if result["status"] in ("question", "blocked"):
        detail = result.get("message") or result.get("summary") or "no detail"
        return _move(conn, company, task, "needs_person", f"lead {result['status']}: {detail}", run_id)
    filed = [key for key in ("new_tasks", "approval_requests") if result.get(key)]
    if filed:  # a lead files parts only, and its own requests would go to the owners: refused, not dropped
        return _fail(conn, company, task, run_id, f"a lead agent files no {' or '.join(filed)}: it names parts")
    try:
        state, reason = leads.apply_result(conn, company, task, run_id, result, shown)
        board.update(conn, task["id"], fail_count=0)  # a round that moved the work on ends the failure count
        return state, reason
    except leads.LeadError as exc:
        return _fail(conn, company, task, run_id, str(exc))


def _remember_work(company: Company, task_id: str, run_dir: Path, result: dict) -> None:
    """Keep the maker's outputs (not its summary) for the checker."""
    outputs = [str((run_dir / o).resolve()) for o in result.get("outputs", [])]
    work = review.work_file(company, task_id)
    work.parent.mkdir(parents=True, exist_ok=True)
    repo = result.get("repo", "")
    # The tree is taken when the maker ends: the checker reviews that tree, and the push gate passes only it.
    tree = review.tree_hash(repo) if isinstance(repo, str) and repo else ""
    # Drafts the owner may later approve: named to the checker as text that will be sent, with the hash it saw.
    drafts = {}
    for request in result.get("approval_requests") or []:
        name = request.get("draft") if isinstance(request, dict) else None
        if isinstance(name, str) and requests.is_output(run_dir, name, result.get("outputs", [])):
            path = (run_dir / name).resolve()
            if path.is_file():
                drafts[str(path)] = requests.draft_hash(path)
    work.write_text(json.dumps({"outputs": outputs, "repo": repo, "tree": tree, "drafts": drafts,
                                "run_dir": str(run_dir.resolve())}, indent=2),
                    encoding="utf-8")


def _rel(company: Company, path: Path) -> str:
    try:
        return path.resolve().relative_to(company.root).as_posix()
    except ValueError:
        return str(path)


def _read_any_result(run_dir: Path) -> dict:
    try:
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def _run(conn, company: Company, task: dict, checker: bool) -> RunOutcome:
    agent = CHECKER if checker else task["agent"]
    company.agent(agent)  # raises CompanyError for an agent not on the roster
    run_id = board.new_id("r")
    lead_shown: frozenset[str] = frozenset()
    copy: Path | None = None  # the work copy a maker's run starts in (design section 20)
    if checker:
        path = review.work_file(company, task["id"])
        if not path.is_file():
            reason = "no saved work for the checker: a person must look"
            requests.checker_rejected(conn, company, task, run_id, review.UNFINISHED)
            board.set_state(conn, company.root, task["id"], "needs_person", reason, who="runner",
                            expected=("reviewing",), run_id=run_id)
            return RunOutcome(task["id"], run_id, 0, 0.0, "needs_person", reason)
        work = json.loads(path.read_text(encoding="utf-8"))
        text = prompts.build(company.root, task, agent, closed=board.last_closed(conn, agent), checker=True,
                             outputs=work.get("outputs", []), repo=(work.get("repo", ""), work.get("tree", "")),
                             drafts=work.get("drafts", {}), max_rounds=review.MAX_REVIEW_ROUNDS)
    elif leads.is_lead(company, agent):
        shown, asked = leads.review_view(conn, company, task)
        lead_shown = frozenset(p["id"] for p in [*shown, *asked])
        led = company.agents[agent].leads
        text = prompts.build_lead(company.root, agent, closed=board.last_closed(conn, agent), task=task, led=led,
                                  kinds={a: [k.name for k in company.agents[a].kinds] for a in led},
                                  review=shown, questions=asked, first=not leads.live_parts(conn, task["id"]))
    else:
        kinds = tuple(k for k in company.approvals_enabled if not tiers.why_not_requestable(company, k))
        # A task that names a work copy starts inside it; a bad copy stops the run before it starts.
        copy = copies.resolve(company, agent, task["project"]) if task.get("project") else None
        where = (str(copy), str((company.runs_dir / run_id).resolve())) if copy else ("", "")
        text = prompts.build(company.root, task, agent, closed=board.last_closed(conn, agent), approval_kinds=kinds,
                             service_tools=company.service_tools, project=where)
    extra = integrations.for_run(company, agent)  # an invalid integrations.toml stops the run before it starts
    run_dir = prepare_run_dir(company, agent, run_id, text, extra)
    # One run at a time in one copy, from its check to its end: the copy checked is the copy the run starts in.
    with copies.held(company, copy) if copy is not None else contextlib.nullcontext():
        if copy is not None:
            prepare_project(company, agent, task, run_id, run_dir, copy)
        started = datetime.now(UTC).replace(microsecond=0)
        exit_code, duration = execute(company, agent, run_dir, task["id"], run_id, extra.env, project=copy)
    _copy_facts_log(company, agent, task["id"], run_id, run_dir)
    failed_facts = _facts_failure(run_dir)
    if failed_facts is not None:
        exit_code = FACTS_EXIT  # nothing of this run is used: no new tasks, no approval requests
    _copy_routing(company, task["id"], run_id, started)
    facts = transcript.parse(run_dir / "transcript.jsonl")
    records.write(company.root, "run_end", who=agent, what=f"run of {task['id']}", task_id=task["id"],
                  run_id=run_id, input_ref=_rel(company, run_dir / "prompt.md"), output_ref=_rel(company, run_dir),
                  tools_used=facts.tools_used, ended=exit_code, duration_s=duration,
                  detail={"usage": facts.usage} if facts.usage else None)
    for brief in facts.helper_briefs:  # a brief a helper got: scored by rule, information only
        scores_brief.record(company.root, brief["prompt"], who="runner", task_id=task["id"], run_id=run_id,
                            kind="helper", by=agent, to=brief["helper"])
    for failed in facts.failed_calls:
        records.write(company.root, "tool_failure", who=agent, what=f"{failed['tool']} failed: {failed['error']}",
                      task_id=task["id"], run_id=run_id, detail=failed)
    _remember_run(company, agent, task["id"], run_id, facts)
    task = board.get(conn, task["id"])
    if failed_facts is not None:
        state, reason = _stop_for_facts(conn, company, task, run_id, failed_facts, checker)
        return RunOutcome(task["id"], run_id, exit_code, duration, state, reason)
    try:
        if checker:
            state, reason = review.finish_checker(conn, company, task, run_id, run_dir, exit_code)
        elif leads.is_lead(company, agent):
            state, reason = finish_lead(conn, company, task, run_id, run_dir, exit_code, lead_shown)
        else:
            state, reason = finish_maker(conn, company, task, run_id, run_dir, exit_code)
    except board.StateConflict as exc:
        current = board.get(conn, task["id"])
        records.write(company.root, "note", who="runner", what=f"run ended but the task moved meanwhile: {exc}",
                      task_id=task["id"], run_id=run_id, detail={"layer": "runner"})
        state, reason = current["state"], current["state_reason"]
    result = _read_any_result(run_dir)
    new_tasks = result.get("new_tasks")
    # Filed only when the work counted: a failed or refused run goes back to open and would file them again.
    counted = ("done", "review", "needs_person") if not checker else ("done", "open", "needs_person")
    lead_run = not checker and leads.is_lead(company, agent)  # a lead's parts are filed by its own flow
    if exit_code == 0 and state in counted and isinstance(new_tasks, list) and new_tasks and not lead_run:
        actions.file_new_tasks(conn, company, task, agent, new_tasks[:MAX_NEW_TASKS])
        if len(new_tasks) > MAX_NEW_TASKS:
            records.write(company.root, "message", who="runner", task_id=task["id"],
                          what=f"{len(new_tasks) - MAX_NEW_TASKS} more new tasks refused: at most {MAX_NEW_TASKS} a run")
    # A maker's run reaches "review" or "done" only through finish_maker, which files the requests before
    # that move. A task that needs review and did not reach the checker files nothing: no checker would
    # judge it. "open" is a failed round (a refused request among them): its next run files again. A run
    # whose requests finish_maker already filed never files twice (a person may have moved the task since).
    # Here (a question, no check, nothing to check) the task already waits for a person, so a refusal adds
    # no failed round: it is on the task's messages and in the daily report.
    filed = run_id in _FILED_IN_FINISH
    _FILED_IN_FINISH.discard(run_id)
    if (not checker and exit_code == 0 and state in counted and state not in ("review", "done", "open")
            and not task["needs_review"] and not filed and not lead_run):
        _file_result_approvals(conn, company, task, run_dir, result)
    return RunOutcome(task["id"], run_id, exit_code, duration, state, reason, result)


MAX_FACTS_LOG_LINES = 20
MAX_AGENT_FILE_BYTES = 64_000  # what the runner reads of a file the agent could write


def _read_agent_file(path: Path) -> str | None:
    """At most MAX_AGENT_FILE_BYTES of a plain file, never through a link (of the file or of `.ach`)."""
    if path.parent.is_symlink():
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return None
        return handle.read(MAX_AGENT_FILE_BYTES).decode("utf-8", errors="replace")


def _facts_failure(run_dir: Path) -> str | None:
    """Why the facts step failed, as one line, or None. A failed marker, a "running" marker left by a step
    that never ended (killed), and a link or odd file at either name all count as a failure."""
    folder = run_dir / facts_step.RUN_STATE
    path = run_dir / facts_step.FACTS_FAILED
    if not path.exists() and not path.is_symlink():
        left = sorted(folder.glob(f"{facts_step.FACTS_RUNNING_PREFIX}*")) if folder.is_dir() else []
        if not left:
            return None
        data = _json_object(_read_agent_file(left[0]))
        where = notes.clean_line(str(data.get("file", "")), 120) or "a file"
        return f"{where}: the step did not end (it was stopped or killed before it finished)"
    data = _json_object(_read_agent_file(path))
    where = notes.clean_line(str(data.get("file", "")), 120) or "a file"
    return f"{where}: {notes.clean_line(str(data.get('error', '')), 300) or 'no detail'}"


def _json_object(text: str | None) -> dict:
    try:
        value = json.loads(text or "")
    except Exception:  # noqa: BLE001 (agent-written text: a bad or deeply nested value is just no detail)
        return {}
    return value if isinstance(value, dict) else {}


def _stop_for_facts(conn, company: Company, task: dict, run_id: str, failure: str, checker: bool) -> tuple[str, str]:
    """The facts step failed: the run was stopped and its result is not used. A person looks, as the defence
    against instructions hidden in outside text must not be lost without notice (docs/GO-LIVE.md section 5)."""
    reason = (f"the facts step failed ({failure}); the run was stopped and its result is not used. Check that "
              "`ach facts extract` works for this agent (docs/GO-LIVE.md section 5), then reopen the task")[:500]
    if checker:
        requests.checker_rejected(conn, company, task, run_id, review.UNFINISHED)
    try:
        board.set_state(conn, company.root, task["id"], "needs_person", reason, who="runner",
                        expected=("reviewing",) if checker else ("taken",), run_id=run_id)
    except board.StateConflict as exc:
        current = board.get(conn, task["id"])
        records.write(company.root, "note", who="runner", what=f"run ended but the task moved meanwhile: {exc}",
                      task_id=task["id"], run_id=run_id, detail={"layer": "runner"})
        return current["state"], current["state_reason"]
    return "needs_person", reason


def _copy_facts_log(company: Company, agent: str, task_id: str, run_id: str, run_dir: Path) -> None:
    """The facts step inside a run writes no record itself (its login may not write `state/`); the runner
    copies its log lines into `facts` records. The agent could write that file too, so only plain counts and
    one line of text are kept, under the agent's name."""
    path = run_dir / facts_step.FACTS_LOG
    if not path.exists() and not path.is_symlink():
        return
    text = _read_agent_file(path)
    if text is None:
        records.write(company.root, "message", who="runner", task_id=task_id, run_id=run_id,
                      what="the facts log of the run is a link or not a plain file: not copied")
        return
    for line in text.splitlines()[:MAX_FACTS_LOG_LINES]:
        entry = _json_object(line)
        if not entry:
            continue
        detail = entry.get("detail") if isinstance(entry.get("detail"), dict) else {}
        counts: dict = {k: v for k, v in detail.items() if k in ("facts", "dropped") and type(v) is int}
        spent = cost.clean(detail.get("usage"))  # from a file the agent can write: information only
        if spent:
            counts["usage"] = spent
        what = notes.clean_line(str(entry.get("what", "")), 300) or "facts"
        records.write(company.root, "facts", who=agent, what=what, task_id=task_id, run_id=run_id,
                      output_ref=notes.clean_line(str(entry.get("output_ref", "")), 300), detail=counts)


def _file_result_approvals(conn, company: Company, task: dict, run_dir: Path, result: dict) -> list[str]:
    """File the result's approval requests; returns the refused and held-back lines (empty when none).
    `read_result` has already refused a result whose `approval_requests` is not a list."""
    wanted = result.get("approval_requests")
    if not isinstance(wanted, list) or not wanted:
        return []
    outputs = result.get("outputs") if isinstance(result.get("outputs"), list) else []
    return _file_approvals(conn, company, task, task["agent"], run_dir, wanted,
                           [o for o in outputs if isinstance(o, str)])


def _copy_routing(company: Company, task_id: str, run_id: str, started: datetime) -> None:
    """Router ledger lines to `routing` records (rule 16). A failure is noted and never judges the run."""
    try:
        routing.copy(company, run_id=run_id, task_id=task_id, started=started, ended=datetime.now(UTC))
    except Exception as exc:  # noqa: BLE001 (report upkeep must not decide a run's outcome; a person reads the note)
        records.write(company.root, "message", who="runner", task_id=task_id, run_id=run_id,
                      what=f"router ledger not copied: {type(exc).__name__}: {exc}"[:300])


def _remember_run(company: Company, agent: str, task_id: str, run_id: str, facts: transcript.TranscriptFacts) -> None:
    """The failed-call ledger (for the warning hook) and the skill usage records. A failure here is noted on
    the task and does not change how the run is judged."""
    try:
        failures.record(company, facts.failed_calls)
        usage.record(company, agent, task_id, run_id, facts.read_paths, facts.skills_called)
    except Exception as exc:  # noqa: BLE001 (memory upkeep must not decide a run's outcome; a person reads the note)
        records.write(company.root, "message", who="runner", task_id=task_id, run_id=run_id,
                      what=f"run memory not saved: {type(exc).__name__}: {exc}"[:300])


def _file_approvals(conn, company: Company, task: dict, agent: str, run_dir: Path, wanted: list,
                    outputs: list[str]) -> list[str]:
    """File the run's approval requests. Returns the refusal lines; each is noted on the task and recorded."""
    try:
        lines = requests.file_requests(conn, company, task, agent, run_dir, wanted, outputs, MAX_APPROVALS)
    except Exception as exc:  # noqa: BLE001 (a person reads the note; the round fails)
        why = f"{type(exc).__name__}: {exc}"[:300]
        records.write(company.root, "message", who="runner", task_id=task["id"], what=f"{requests.REFUSED}{why}")
        records.write(company.root, "approval", who="runner", task_id=task["id"], what=why, ended="refused",
                      detail={"stage": "filing"})
        return [f"{requests.REFUSED}{why}"]
    return [ln for ln in lines if ln.startswith((requests.REFUSED, requests.HELD_BACK))]


def run_task(company_root: Path, task_id: str, *, checker: bool = False) -> RunOutcome:
    """Run one taken (or reviewing) task. Any runner error sends the task to a person, never leaves it taken."""
    root = Path(company_root).resolve()
    expected = "reviewing" if checker else "taken"
    conn = db.connect(root)
    try:
        task = board.get(conn, task_id)
        if task["state"] != expected:
            raise board.TaskError(f"task {task_id} is {task['state']}, expected {expected}")
        try:
            return _run(conn, load(root), task, checker)
        except Exception as exc:  # noqa: BLE001 (any failure must reach a person, with its reason)
            reason = f"runner error: {type(exc).__name__}: {exc}"[:500]
            try:
                board.set_state(conn, root, task_id, "needs_person", reason, who="runner", expected=(expected,))
            except board.StateConflict:
                pass  # someone else moved it already; their state stands
            records.write(root, "note", who="runner", what=reason, task_id=task_id, detail={"layer": "runner"})
            return RunOutcome(task_id, "", -1, 0.0, board.get(conn, task_id)["state"], reason)
    finally:
        conn.close()
