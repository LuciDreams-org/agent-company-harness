"""Building the prompt of one run, in a fixed order.

Order (design section 8, item 3, and section 4): rules first (shared, lead, agent; hard rules first in
each layer, as generated), then one line saying rules win over notes, then the agent's short notes, the
shared notes, the last 3 closed tasks, the facts index, and the task with its messages.
The checker's prompt holds the goal and the work, never the maker's summary or reasoning.
"""

from __future__ import annotations

import json
from pathlib import Path

from harness import records

RULES_WIN = "Rules come first. If a note below disagrees with a rule above, the rule wins."
RESULT_HELP = (
    "When you finish, write result.json in your working folder with: status (done, blocked or question), "
    "summary, outputs (file paths), notes (at most 3 one-line lessons), message (for your lead, optional), "
    "approval_requests (optional list of kind, draft, summary), new_tasks (optional list of agent, title, body)."
)
CHECKER_HELP = (
    "Review the work against the goal. Write result.json with status done, verdict (pass or reject) and "
    "reasons (a list of short, concrete reasons; required for reject)."
)


def _read(path: Path) -> str:
    # errors="replace": one bad byte in a notes file must not stop every later run of the agent
    return path.read_text(encoding="utf-8", errors="replace").strip() if path.is_file() else ""


def generated_dir(company: Path, agent: str) -> Path:
    return company / "generated" / "agents" / agent


def notes_paths(company: Path, agent: str) -> tuple[Path, Path]:
    memory = company / "memory"
    return memory / "agents" / agent / "short.md", memory / "shared.md"


def conduct_path(company: Path, agent: str) -> Path:
    return company / "memory" / "conduct" / f"{agent}.md"


def _messages(company: Path, task_id: str) -> list[str]:
    return [f"- {r['who']}: {r['what']}" for r in records.read(company, task_id=task_id, kind="message")]


def approvals_help(kinds: tuple[str, ...]) -> str:
    if not kinds:
        return "No approval kinds are enabled: do not file approval requests."
    return (f"You cannot send anything yourself. To ask an owner to send something, write a draft file in your "
            f"working folder, list it in outputs, and list it in approval_requests (a draft that is not in "
            f"outputs is refused). Kinds you may request: {', '.join(kinds)}. "
            "An email draft is a To: line, a Subject: line, a blank line, then the body. A post draft is the post "
            "text. The owner sees the draft itself; your summary is only a label. Finish the parts that need "
            "no approval.")


def build(company: Path, task: dict, agent: str, *, closed: list[dict], checker: bool = False,
          outputs: list[str] | None = None, approval_kinds: tuple[str, ...] = (),
          repo: tuple[str, str] = ("", ""), drafts: dict[str, str] | None = None) -> str:
    gen = generated_dir(company, agent)
    short_notes, shared_notes = notes_paths(company, agent)
    facts = _read(gen / "facts-index.md")
    parts = ["# Rules", _read(gen / "rules.md") or "(no rules)", RULES_WIN,
             "# Your short notes", _read(short_notes) or "(none)",
             "# Shared notes", _read(shared_notes) or "(none)",
             "# Your last closed tasks"]
    parts.append("\n".join(f"- {t['id']}: {t['title']} ({t['state_reason'] or 'done'})" for t in closed) or "(none)")
    parts += ["# Facts index (open a fact file only when the task needs it)", facts or "(none)"]
    if checker:
        maker_rules = _read(generated_dir(company, task["agent"]) / "rules.md") or "(no rules)"
        parts += ["# Work to review",
                  f"Task {task['id']}: {task['title']}",
                  f"Made by: {task['agent']}, kind: {task['kind'] or '(none)'}",
                  "Goal:", task["body"] or task["title"],
                  "Rules the maker had to follow:", maker_rules,
                  # Conduct notes grade the maker; they are never in the maker's own prompt (design 9, item 8).
                  ("Conduct notes on the maker (for grading only; never quote or mention them in your result, "
                   "because your reasons go back to the maker):"),
                  (_read(conduct_path(company, task["agent"])) if task["agent"] != agent else "") or "(none)",
                  "Output files:", json.dumps(outputs or [], indent=2)]
        for path, digest in sorted((drafts or {}).items()):
            parts.append(f"Draft {path} (sha256 {digest}): this text will be sent or published, exactly as it is, "
                         "if you pass and an owner approves. Read all of it.")
        if repo[0]:
            parts += [f"Repository changed: {repo[0]}, tree {repo[1] or '(none)'}. A pass lets exactly this tree "
                      "be pushed: review the change in the repository itself (git log and git diff), not only "
                      "the output files. Do not change the repository."]
        parts.append(CHECKER_HELP)
    else:
        parts += ["# Task", f"Task {task['id']}: {task['title']}", task["body"] or "",
                  "# Messages on this task", "\n".join(_messages(company, task["id"])) or "(none)", RESULT_HELP,
                  approvals_help(approval_kinds)]
    # Generated text holds a placeholder for the company folder; a run sees the real path.
    return ("\n\n".join(p for p in parts if p is not None) + "\n").replace("${COMPANY}", str(company))
