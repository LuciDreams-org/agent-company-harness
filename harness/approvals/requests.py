"""Approval requests: file, post, answer, perform (design section 7; plan section 6, rule 14).

1. A run result names `approval_requests`: `{kind, draft, summary}`. The draft file is copied into
   `state/drafts/<id>/` (no agent can read or edit that folder) and its SHA-256 is kept.
2. The chat post is built by code from the draft: kind, the draft's own lines verbatim (for email: recipient,
   subject, body), the draft hash, and the agent's summary only as a separate label.
3. Only an owner answers, by id; the first answer wins. A command run inside an agent run (`ACH_RUN_ID` set)
   is refused.
4. An approved request is performed once by its kind's program. A draft that changed after approval is
   refused. A second perform is refused.
5. The draft must be one of the run's outputs. A request filed by a task marked "needs review" waits for the
   checker: it cannot be approved or performed until the checker passed the round that filed it, on the same
   draft bytes. A checker reject withdraws the round's requests (state `denied`, review `withdrawn`, shown
   as "withdrawn"). A task with no review mark is not held.
"""

from __future__ import annotations

import hashlib
import os
import stat
import unicodedata
from pathlib import Path

from harness import records
from harness.approvals import tiers
from harness.board import reach
from harness.board import tasks as board
from harness.company.table import Company
from harness.proofs import import_adapter_module, load_adapter

MAX_DRAFT_BYTES = 100_000
MAX_POST_CHARS = 4000  # a chat post an owner can read in full, untruncated
MAX_OPEN_PER_AGENT = 5
SUMMARY_CHARS = 200
RUN_MARKER = "ACH_RUN_ID"
# Letters that show as nothing: they could pad or hide text without being control characters.
INVISIBLE = frozenset("ᅟᅠㅤﾠ⠀")


class ApprovalError(ValueError):
    """An approval request or answer that cannot be done."""


class AlreadyFiled(ApprovalError):
    """The same draft is already a request that is waiting, approved or performed: skipped, not refused."""


class QueueFull(ApprovalError):
    """The agent already has the most open requests: the maker cannot fix this, an owner must answer."""


class NotSent(Exception):
    """Raised by a kind program or its adapter when it can prove nothing left. The request goes back to
    `approved` and an owner may perform it again. Any other failure inside the program leaves the outcome
    unknown."""


def _now() -> str:
    return records.now_iso()


def draft_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _program_module(company: Company, kind: str):
    if kind in company.service_tools:
        # Imported here, not at the top: the service tool program imports NotSent from this module.
        from harness.approvals.kinds import service_tool
        return service_tool
    spec = company.adapters.get(kind, "")
    module_name = spec.partition(":")[0]
    try:
        return import_adapter_module(module_name, company.root)
    except ImportError as exc:
        raise ApprovalError(f"program for {kind} cannot be loaded: {exc}") from exc


def draft_lines(company: Company, kind: str, draft: str) -> list[str]:
    """What will be done, line by line, as the kind's program shows it (the chat post and the approver
    agent see the same lines)."""
    module = _program_module(company, kind)
    if kind in company.service_tools:
        lines = module.post_lines(company.service_tools[kind], draft)
    else:
        lines = module.post_lines(draft) if hasattr(module, "post_lines") else [draft.rstrip("\n")]
    return [line for chunk in lines for line in (chunk.split("\n") if chunk else [""])]


def post_text(company: Company, approval_id: str, kind: str, agent: str, task_id: str, draft: str, digest: str,
              summary: str, held: bool = False, lead: str = "") -> str:
    answer = (f"This request is {WAITING}: `approve {approval_id}` works only after the checker passes it "
              f"(a chat line says so). `deny {approval_id}` works now." if held
              else f"Reply `approve {approval_id}` or `deny {approval_id}`.")
    # Every draft line carries a "| " prefix, so draft text can never pose as the lines around it.
    shown = [f"| {line}" for line in draft_lines(company, kind, draft)]
    visible = "".join(c for c in summary if c in "\n\t" or not hidden_characters(c))
    label = " ".join(visible.split())[:SUMMARY_CHARS] or "(none)"
    row = company.approver_for(kind, agent)
    first = ([f"Approver agent {row.agent} may answer this first. An owner may answer at any time, and an "
              "owner's answer wins while the action is not carried out."]
             if row and not company.is_approver(agent) else [])
    if lead:
        first.insert(0, f"This is a part of a task of lead agent {lead}: it can be approved only after {lead} "
                        "accepts the part (a chat line says so).")
    return "\n".join([
        f"Approval request {approval_id}: {kind}, from {agent} (task {task_id})",
        "Exactly what will be done (each line starts with |):",
        *shown,
        f"draft sha256: {digest}",
        f"agent's label (not the draft): {label}",
        answer,
        *first,
    ])


def _read_draft(run_dir: Path, draft_name: str) -> bytes:
    """Read the draft once, from a regular, singly linked file inside the run folder, never through a link.
    The bytes read are the bytes checked, shown, copied, hashed and later performed."""
    refused = ApprovalError(f"draft {draft_name} is not a file in the run folder")
    try:
        given = run_dir / draft_name
        source = given.resolve()
        if given.is_symlink() or not source.is_relative_to(run_dir.resolve()):
            raise refused
        expected = os.stat(source, follow_symlinks=False)
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    except (OSError, ValueError) as exc:
        raise refused from exc
    with os.fdopen(fd, "rb") as f:
        found = os.fstat(f.fileno())
        if (not stat.S_ISREG(found.st_mode) or found.st_nlink != 1
                or (found.st_dev, found.st_ino) != (expected.st_dev, expected.st_ino)):
            raise refused
        return f.read(MAX_DRAFT_BYTES + 1)


def is_output(run_dir: Path, draft_name: str, outputs: list[str]) -> bool:
    """True when the draft names one of the run's outputs (the files the checker is shown)."""
    try:
        given = run_dir / draft_name
        wanted = given.resolve()
        if given.is_symlink() or not wanted.is_relative_to(run_dir.resolve()):
            return False
        return any(isinstance(o, str) and (run_dir / o).resolve() == wanted for o in outputs)
    except (OSError, ValueError):
        return False


def file_request(conn, company: Company, task: dict, agent: str, run_dir: Path, request: object,
                 outputs: list[str], filed: list[str] | None = None) -> str:
    """File one request from a run result. Returns a line for the task's messages; the new id is added to
    `filed` when given."""
    if not isinstance(request, dict):
        raise ApprovalError("each approval request must be an object")
    kind, draft_name, summary = (request.get(k, "") for k in ("kind", "draft", "summary"))
    if not all(isinstance(v, str) for v in (kind, draft_name, summary)) or not kind or not draft_name:
        raise ApprovalError("an approval request needs kind and draft as text")
    if not is_output(run_dir, draft_name, outputs):
        raise ApprovalError(f"draft {draft_name} is not one of the run's outputs, so no checker would see it")
    # Read fresh: a request is filed while the maker's task is still taken, right before it moves to review.
    if task["needs_review"] and board.get(conn, task["id"])["state"] not in REVIEW_STATES:
        raise ApprovalError("the task needs review and its work did not reach the checker, so nothing is filed")
    withdraw_stale(conn, company)  # a request left waiting by an unfinished review frees its slot first
    reason = tiers.why_not_requestable(company, kind)
    if reason:
        raise ApprovalError(reason)
    open_ones = conn.execute("SELECT COUNT(*) FROM approvals WHERE agent = ? AND state IN ('pending', 'approved')",
                             (agent,)).fetchone()[0]
    if open_ones >= MAX_OPEN_PER_AGENT:
        raise QueueFull(f"{agent} already has {open_ones} requests waiting for an owner")
    data = _read_draft(run_dir, draft_name)
    if len(data) > MAX_DRAFT_BYTES:
        raise ApprovalError(f"draft {draft_name} is over {MAX_DRAFT_BYTES} bytes")
    try:
        draft = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ApprovalError(f"draft {draft_name} is not UTF-8 text") from exc
    hidden = hidden_characters(draft)
    if hidden:
        raise ApprovalError(f"draft {draft_name} holds characters an owner cannot see: {hidden}")
    module = _program_module(company, kind)
    problem = module.check_draft(draft) if hasattr(module, "check_draft") else ""
    if problem:
        raise ApprovalError(f"draft {draft_name}: {problem}")
    digest = hashlib.sha256(data).hexdigest()
    # One draft, one request, in any state: a denied or failed draft is not asked again (change it instead).
    # A withdrawn request does not count: the next round files its own request.
    twin = conn.execute("SELECT * FROM approvals WHERE kind = ? AND draft_hash = ? AND review <> 'withdrawn'",
                        (kind, digest)).fetchone()
    if twin and twin["state"] in ("pending", "approved", "performing", "performed"):
        # Already asked, or already done: nothing to file again and nothing for the maker to fix.
        raise AlreadyFiled(f"the same {kind} draft is already request {twin['id']} ({shown_state(dict(twin))}); "
                           "not filed again")
    if twin:  # denied or failed: the maker must change the draft
        raise ApprovalError(f"the same {kind} draft is already request {twin['id']} ({shown_state(dict(twin))})")
    held = bool(task["needs_review"])

    approval_id = board.new_id("a")
    text = post_text(company, approval_id, kind, agent, task["id"], draft, digest, summary, held,
                     waiting_for_lead(conn, company, task["id"]))
    if len(text) > MAX_POST_CHARS:
        raise ApprovalError(f"the chat post would be {len(text)} characters; at most {MAX_POST_CHARS}, so an owner "
                            "sees all of it")
    copy = company.state / "drafts" / approval_id / Path(draft_name).name
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(data)
    conn.execute(
        "INSERT INTO approvals (id, task_id, agent, kind, draft_path, draft_hash, summary, requested_at, review, "
        "filed_round) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (approval_id, task["id"], agent, kind, copy.relative_to(company.root).as_posix(), digest, text, _now(),
         "waiting" if held else "none", task["review_round"] if held else None),
    )
    if filed is not None:
        filed.append(approval_id)
    records.write(company.root, "approval", who=agent, what=f"requested {kind}", task_id=task["id"],
                  ended="pending", detail={"approval_id": approval_id, "draft_hash": digest,
                                           "review": "waiting" if held else "none"})
    try:
        spec = company.adapters.get("chat", "")
        if not spec:
            raise ApprovalError("no chat adapter in [adapters]")
        load_adapter(spec, company.root).post(company.root, text)
    except Exception as exc:  # noqa: BLE001 (the request stays pending and on the "needs you" list)
        records.write(company.root, "approval", who="runner", what=f"chat post failed: {exc}"[:300],
                      task_id=task["id"], ended="pending", detail={"approval_id": approval_id})
        return (f"approval request {approval_id} ({kind}) filed, but the chat post failed: an owner sees it with "
                "`ach approve list`")
    if held:
        return f"approval request {approval_id} ({kind}) posted; it waits for the checker before an owner can approve"
    return f"approval request {approval_id} ({kind}) posted for an owner"


def hidden_characters(text: str) -> str:
    """Characters that can hide or fake lines when shown: controls (except newline and tab), format
    characters such as bidi marks and zero-width spaces, and line or paragraph separators."""
    found = sorted({f"U+{ord(c):04X}" for c in text
                    if c not in "\n\t" and (c in INVISIBLE
                                            or unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs", "Co"))})
    return ", ".join(found[:5])


def file_requests(conn, company: Company, task: dict, agent: str, run_dir: Path, requests: list,
                  outputs: list[str], limit: int | None = None) -> list[str]:
    """File a run's requests (at most `limit`; the rest are refused). Returns one line per request, each
    starting with REFUSED, HELD_BACK, SKIPPED or naming the filed request. A refused or held-back one is
    recorded as an `approval` record ended `refused` (the daily report lists it). When any is refused or
    held back, the ones this run did file are withdrawn too, so its next run files them again. A twin of a
    request that is waiting, approved or performed is skipped with a note."""
    lines, filed, refused = [], [], []

    def refuse(why: object, prefix: str = "") -> None:
        prefix = prefix or REFUSED
        line = f"{prefix}{why}"
        lines.append(line)
        refused.append(line)
        records.write(company.root, "approval", who="runner", what=str(why)[:500], task_id=task["id"],
                      ended="refused", detail={"stage": "filing"})

    try:
        for request in requests[:limit]:
            try:
                lines.append(file_request(conn, company, task, agent, run_dir, request, outputs, filed))
            except AlreadyFiled as exc:  # a note, not a refusal: nothing for the maker to fix
                lines.append(f"{SKIPPED}{exc}")
            except QueueFull as exc:
                refuse(exc, HELD_BACK)
            except Exception as exc:  # noqa: BLE001 (one bad request never stops the others, and every failure is a refusal)
                refuse(exc if isinstance(exc, (ApprovalError, OSError)) else f"{type(exc).__name__}: {exc}")
        if limit is not None and len(requests) > limit:
            refuse(f"{len(requests) - limit} more approval requests: at most {limit} a run")
    finally:  # even if writing a record fails, a refused run keeps none of its requests open
        if refused and filed:
            lines += withdraw_filed(conn, company, task, filed, "another request of the same run was refused")
    for line in lines:
        records.write(company.root, "message", who="runner", what=line, task_id=task["id"])
    return lines


REFUSED = "approval request refused: "  # the maker can fix it: the round fails and goes back to the maker
HELD_BACK = "approval request held back: "  # an owner must answer older requests first: a person looks
SKIPPED = "approval request skipped: "  # already filed or done: a note only


def withdraw_filed(conn, company: Company, task: dict, ids: list[str], why: str) -> list[str]:
    """Withdraw requests a run filed, held or not, while they are still pending."""
    lines = []
    for approval_id in ids:
        with conn:
            cur = conn.execute("UPDATE approvals SET state = 'denied', review = 'withdrawn', decided_by = 'runner', "
                               "decided_at = ?, refusal = ? WHERE id = ? AND state = 'pending'",
                               (_now(), f"withdrawn: {why}"[:500], approval_id))
        if cur.rowcount:
            line = f"approval request {approval_id} withdrawn: {why}"
            records.write(company.root, "approval", who="runner", what=line, task_id=task["id"],
                          ended="withdrawn", detail={"approval_id": approval_id})
            _tell_owners(company, line)
            lines.append(line)
    return lines


def get(conn, approval_id: str) -> dict:
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None:
        raise ApprovalError(f"no such approval request: {approval_id}")
    return dict(row)


def list_pending(conn, company: Company | None = None) -> list[dict]:
    if company is not None:
        withdraw_stale(conn, company)
    rows = conn.execute("SELECT * FROM approvals WHERE state IN ('pending', 'approved', 'performing') "
                        "ORDER BY requested_at, id").fetchall()
    return [dict(r) for r in rows]


WAITING = "waiting for the checker"
# Task states in which a held request can still reach its checker: the maker's run is ending (taken), or
# the work waits for or is in review. In any other state the round will never be judged.
REVIEW_STATES = ("taken", "review", "reviewing")


def withdraw_stale(conn, company: Company) -> list[str]:
    """Withdraw every held request whose task left the review cycle without a checker pass (the checker run
    failed, a person stopped, set aside, reopened or closed the task). Called before requests are listed,
    answered or counted, so such a request never waits forever or holds an agent's slot."""
    hold_unchecked(conn)
    rows = conn.execute(
        "SELECT a.* FROM approvals a JOIN tasks t ON t.id = a.task_id WHERE a.state = 'pending' "
        "AND a.review = 'waiting' AND t.state NOT IN ('taken', 'review', 'reviewing')").fetchall()
    lines = []
    for approval in (dict(r) for r in rows):
        line = _withdraw(conn, approval, "its task left the review without a checker pass")
        records.write(company.root, "approval", who="runner", what=line, task_id=approval["task_id"],
                      ended="withdrawn", detail={"approval_id": approval["id"]})
        _tell_owners(company, line)
        lines.append(line)
    return lines


def _tell_owners(company: Company, text: str) -> None:
    """A short chat line when a held request is released or withdrawn. A failed post changes nothing: the
    request's state is in `ach approve list` and the daily report."""
    try:
        spec = company.adapters.get("chat", "")
        if spec:
            load_adapter(spec, company.root).post(company.root, text)
    except Exception as exc:  # noqa: BLE001 (a notice only; the state change already happened)
        records.write(company.root, "approval", who="runner", what=f"chat notice failed: {exc}"[:300])


AGENT_PREFIX = "agent:"  # `decided_by` of an approver agent's answer (design section 17)


def approver_of(approval: dict) -> str:
    """The approver agent whose answer the request holds now, or empty."""
    by = approval.get("decided_by") or ""
    return by.removeprefix(AGENT_PREFIX) if by.startswith(AGENT_PREFIX) else ""


def shown_state(approval: dict) -> str:
    """The state an owner sees: a withdrawn request is stored as denied, a held one as pending, and an
    approver agent's answer names the agent."""
    review = approval.get("review", "none")
    if review == "withdrawn":
        return "withdrawn"
    if review == "waiting" and approval["state"] == "pending":
        return WAITING
    if approval["state"] == "pending" and approval.get("agent_step") == "running":
        return "with the approver agent"
    agent = approver_of(approval)
    if agent and approval["state"] in ("approved", "denied"):
        return f"{approval['state']} by agent {agent}"
    return approval["state"]


def checker_passed(conn, company: Company, task: dict, drafts: dict[str, str], run_id: str) -> list[str]:
    """The checker passed the round: its held requests may now be approved, if their draft is a file the
    checker was shown and that file still has the bytes the request copied. Any other is withdrawn."""
    lines = []
    for approval in _held(conn, task):
        unchanged = any(digest == approval["draft_hash"] and Path(p).is_file() and not Path(p).is_symlink()
                        and draft_hash(Path(p)) == digest for p, digest in drafts.items())
        if approval["filed_round"] != task["review_round"]:
            line = _withdraw(conn, approval, "it was filed in another review round")
            ended = "withdrawn"
        elif unchanged:
            conn.execute("UPDATE approvals SET review = 'passed' WHERE id = ? AND review = 'waiting'",
                         (approval["id"],))
            line = f"approval request {approval['id']}: the checker passed this draft; an owner may approve it"
            ended = "pending"
        else:
            line = _withdraw(conn, approval, "the checker was not shown these exact draft bytes")
            ended = "withdrawn"
        records.write(company.root, "approval", who="runner", what=line, task_id=task["id"], run_id=run_id,
                      ended=ended, detail={"approval_id": approval["id"]})
        _tell_owners(company, line)
        lines.append(line)
    return lines


def checker_rejected(conn, company: Company, task: dict, run_id: str,
                     why: str = "the checker rejected the round that filed it") -> list[str]:
    """The checker rejected the round, or the review ended without a verdict: every request that round
    filed is withdrawn."""
    lines = []
    for approval in _held(conn, task):
        line = _withdraw(conn, approval, why)
        records.write(company.root, "approval", who="runner", what=line, task_id=task["id"], run_id=run_id,
                      ended="withdrawn", detail={"approval_id": approval["id"]})
        _tell_owners(company, line)
        lines.append(line)
    return lines


def hold_unchecked(conn) -> int:
    """Hold every pending request with no hold (review `none`) on a task that needs review and is not done:
    a request filed by a version before the hold existed, or one whose task got the review mark later. A
    done task of that kind passed its checker, so its requests stay as they are. A held request waits for
    the checker of the task's current round and is withdrawn by the same rules as a new one (decision 13).
    Reads first and writes only when there is something to hold. Returns how many were held."""
    where = ("state = 'pending' AND review = 'none' AND task_id IN "
             "(SELECT id FROM tasks WHERE needs_review = 1 AND state <> 'done')")
    if conn.execute(f"SELECT 1 FROM approvals WHERE {where} LIMIT 1").fetchone() is None:
        return 0
    with conn:
        cur = conn.execute("UPDATE approvals SET review = 'waiting', filed_round = (SELECT t.review_round FROM "
                           f"tasks t WHERE t.id = approvals.task_id) WHERE {where}")
    return cur.rowcount


def _held(conn, task: dict) -> list[dict]:
    hold_unchecked(conn)
    rows = conn.execute("SELECT * FROM approvals WHERE task_id = ? AND state = 'pending' AND review = 'waiting' "
                        "ORDER BY requested_at, id", (task["id"],)).fetchall()
    return [dict(r) for r in rows]


def _withdraw(conn, approval: dict, why: str) -> str:
    conn.execute("UPDATE approvals SET state = 'denied', review = 'withdrawn', decided_by = 'checker', "
                 "decided_at = ?, refusal = ? WHERE id = ? AND state = 'pending' AND review = 'waiting'",
                 (_now(), f"withdrawn: {why}"[:500], approval["id"]))
    return f"approval request {approval['id']} withdrawn: {why}"


def _owner_only(company: Company, who: str) -> None:
    if os.environ.get(RUN_MARKER):
        raise ApprovalError("approval commands are refused inside an agent run")
    if not reach.is_owner(company, who):
        raise ApprovalError(f"only an owner may answer approval requests, not {who}")


def decide(conn, company: Company, approval_id: str, *, who: str, approve: bool) -> dict:
    """The first owner answer wins. Approving also performs the action, once. An approver agent's answer
    does not bind an owner (design section 17): an owner may deny what an agent approved while it is not
    carried out, approve what an agent denied, or approve what an agent approved to carry it out now."""
    _owner_only(company, who)
    withdraw_stale(conn, company)
    state = "approved" if approve else "denied"
    current = get(conn, approval_id)
    if approve and current["review"] == "waiting":
        raise ApprovalError(f"request {approval_id} is {WAITING}: it can be approved only after the checker "
                            "passed the round that filed it")
    if current["review"] == "withdrawn":
        why = (current["refusal"] or "withdrawn").removeprefix("withdrawn: ")
        raise ApprovalError(f"request {approval_id} is withdrawn: {why}")
    lead = waiting_for_lead(conn, company, current["task_id"])
    if approve and lead:
        raise ApprovalError(f"request {approval_id} waits for lead {lead} to accept its part: it can be approved "
                            "after that (a chat line says so)")
    agent = approver_of(current)
    from_state, from_by = "pending", current["decided_by"] or ""
    if agent and current["state"] in ("approved", "denied") and not (current["state"] == "denied" and not approve):
        from_state = current["state"]  # an agent's answer an owner changes or carries out
    # The review, state and answerer conditions are in the update itself, so a checker reject, a perform or
    # another answer between the read and the write wins.
    review_ok = "review <> 'waiting'" if approve else "review <> 'withdrawn'"
    row = conn.execute(
        "UPDATE approvals SET state = ?, decided_by = ?, decided_at = ? WHERE id = ? AND state = ? "
        f"AND COALESCE(decided_by, '') = ? AND {review_ok} RETURNING id",
        (state, who, _now(), approval_id, from_state, from_by),
    ).fetchone()
    if row is None:
        current = get(conn, approval_id)
        raise ApprovalError(f"request {approval_id} is already {shown_state(current)}: the first answer wins")
    approval = get(conn, approval_id)
    detail: dict = {"approval_id": approval_id}
    if agent and from_state != "pending":
        detail["overrules" if from_state != state else "agrees_with"] = agent
    records.write(company.root, "approval", who=who, what=f"{state} {approval['kind']}", task_id=approval["task_id"],
                  ended=state, detail=detail)
    return perform(conn, company, approval_id, who=who) if approve else approval


def waiting_for_lead(conn, company: Company, task_id: str) -> str:
    """The lead agent's name while the request's task is a part its lead has not accepted (design 18)."""
    # Imported here: the leads flow files tasks through modules that load this one.
    from harness.leads import flow

    return flow.waiting_for_lead(conn, company, task_id)


def perform(conn, company: Company, approval_id: str, *, who: str) -> dict:
    _owner_only(company, who)
    return carry_out(conn, company, approval_id)


def carry_out(conn, company: Company, approval_id: str, *, by_agent: str = "") -> dict:
    """Perform an approved request once. `by_agent`: only when the approval is still that approver
    agent's answer (the approver pass, after its wait; an owner's deny meanwhile wins)."""
    guard = " AND decided_by = ?" if by_agent else ""
    row = conn.execute(
        "UPDATE approvals SET state = 'performing' WHERE id = ? AND state = 'approved' AND review IN ('none', 'passed') "
        f"{guard} RETURNING id", (approval_id, *([AGENT_PREFIX + by_agent] if by_agent else [])),
    ).fetchone()
    if row is None:
        current = get(conn, approval_id)
        raise ApprovalError(f"request {approval_id} is {shown_state(current)}: only an approved request is performed, "
                            "once (and only after the checker passed it, when its task needs review)")
    approval = get(conn, approval_id)
    copy = company.root / approval["draft_path"]
    try:  # checks before the program runs: a failure here proves nothing was sent
        blocked = tiers.why_not_requestable(company, approval["kind"])  # an owner's later block still holds
        if blocked:
            raise ApprovalError(blocked)
        data = copy.read_bytes() if copy.is_file() and not copy.is_symlink() else b""
        if hashlib.sha256(data).hexdigest() != approval["draft_hash"]:  # one read: the bytes checked are the bytes sent
            raise ApprovalError("the draft changed after it was requested")
        tool = company.service_tools.get(approval["kind"], "")
        if tool:  # the runner's side calls the one service tool the table names, with the checked bytes
            service_tool = _program_module(company, approval["kind"])
            problem = service_tool.check_draft(data.decode("utf-8"))
            if problem:
                raise ApprovalError(problem)

            def program(company, approval, draft):
                return service_tool.perform(company, approval, draft, tool=tool)
            refused_by_service = service_tool.ServiceRefused
        else:
            program = load_adapter(company.adapters[approval["kind"]], company.root)
            refused_by_service = ()
    except Exception as exc:  # noqa: BLE001 (nothing ran: a refusal)
        return _refuse(conn, company, approval, exc)
    try:
        done = program(company, approval, data.decode("utf-8"))
    except NotSent as exc:
        return _not_sent(conn, company, approval, exc)
    except refused_by_service as exc:
        return _refuse(conn, company, approval, exc, said=True)
    except BaseException as exc:
        # The program failed or was interrupted after it started: it may or may not have sent. The request stays
        # `performing`, is listed as "outcome unknown", and is never performed again; an owner settles it with
        # `ach approve resolve` after looking at the outside system.
        records.write(company.root, "approval", who="runner", what=f"outcome unknown: {type(exc).__name__}: {exc}"[:300],
                      task_id=approval["task_id"], ended="performing", detail={"approval_id": approval_id})
        if isinstance(exc, Exception):
            return get(conn, approval_id)
        raise
    done = " ".join(str(done).split())[:300] or "performed (the program said nothing)"
    conn.execute("UPDATE approvals SET state = 'performed', refusal = '', outcome = ?, performed_at = ? WHERE id = ? "
                 "AND state = 'performing'",
                 (done, _now(), approval_id))
    records.write(company.root, "approval", who="runner", what=f"performed: {done}", task_id=approval["task_id"],
                  ended="performed", detail={"approval_id": approval_id, "outcome": done,
                                             "approved_by": approval["decided_by"] or "",
                                             **({"service_tool": tool, "draft_hash": approval["draft_hash"]}
                                                if tool else {})})
    return get(conn, approval_id)


def _not_sent(conn, company: Company, approval: dict, exc: NotSent) -> dict:
    """The program proved nothing left (docs/DECISIONS.md, decision 12): the owner's approval stands. The request goes back to
    `approved`, not performed; an owner may run `ach approve perform <id>` again. Nothing retries by itself."""
    reason = f"not sent: {exc}"[:500]
    conn.execute("UPDATE approvals SET state = 'approved', refusal = ? WHERE id = ? AND state = 'performing'",
                 (reason, approval["id"]))
    records.write(company.root, "approval", who="runner", what=f"{reason}; still approved, perform again to retry"[:300],
                  task_id=approval["task_id"], ended="approved", detail={"approval_id": approval["id"]})
    return get(conn, approval["id"])


def _refuse(conn, company: Company, approval: dict, exc: BaseException, said: bool = False) -> dict:
    """`said`: the service itself answered that the call failed; its words are the reason."""
    reason = str(exc)[:500] if isinstance(exc, ApprovalError) or said else f"{type(exc).__name__}: {exc}"[:500]
    conn.execute("UPDATE approvals SET state = 'refused', refusal = ? WHERE id = ? AND state = 'performing'",
                 (reason, approval["id"]))
    records.write(company.root, "approval", who="runner", what=f"refused: {reason}"[:300], task_id=approval["task_id"],
                  ended="refused", detail={"approval_id": approval["id"]})
    return get(conn, approval["id"])


def resolve(conn, company: Company, approval_id: str, *, who: str, outcome: str, reason: str) -> dict:
    """An owner settles a request left `performing` by an interrupted perform, after looking at the outside
    system. Nothing is sent."""
    _owner_only(company, who)
    if outcome not in ("performed", "refused") or not reason.strip():
        raise ApprovalError("resolve needs an outcome (performed or refused) and a reason")
    row = conn.execute(
        "UPDATE approvals SET state = ?, refusal = ?, performed_at = ? WHERE id = ? AND state = 'performing' "
        "RETURNING id", (outcome, reason.strip()[:500], _now() if outcome == "performed" else None, approval_id),
    ).fetchone()
    if row is None:
        raise ApprovalError(f"request {approval_id} is {get(conn, approval_id)['state']}: only a performing one "
                            "is resolved")
    approval = get(conn, approval_id)
    records.write(company.root, "approval", who=who, what=f"resolved as {outcome}: {reason.strip()}"[:300],
                  task_id=approval["task_id"], ended=outcome, detail={"approval_id": approval_id})
    return approval
