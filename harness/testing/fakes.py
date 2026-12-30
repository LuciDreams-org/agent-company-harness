"""Fake adapters for tests and the example company. They touch no outside service; everything they "send"
lands under `<company>/state/outbox/`.

FakeChat: each post is one JSON line in `state/outbox/chat.jsonl`.
OutboxSender: each email is `state/outbox/<approval id>.eml`, made with exclusive create, so a second send of
the same approval fails.
FakePoster: each post is `state/outbox/post-<approval id>.txt` (exclusive create too). The post-live check
asks it whether a post's page loads: a post id loads when it is listed in the file named by the
ACH_FAKE_POSTS environment variable.
FakeModel: answers model calls from a queue file (see the class).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import ClassVar


def _outbox(company_root: Path) -> Path:
    folder = Path(company_root) / "state" / "outbox"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class FakeChat:
    def post(self, company_root: Path, text: str) -> None:
        with (_outbox(company_root) / "chat.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps({"text": text}) + "\n")


class OutboxSender:
    def send(self, company_root: Path, approval_id: str, to: list[str], subject: str, body: str,
             thread: dict | None = None) -> None:
        reply = (f"In-Reply-To: {thread['in_reply_to']}\nReferences: {' '.join(thread['references'])}\n"
                 if thread else "")
        message = f"To: {', '.join(to)}\nSubject: {subject}\n{reply}\n{body}"
        with (_outbox(company_root) / f"{approval_id}.eml").open("x", encoding="utf-8") as out:
            out.write(message)


class FakeModel:
    """Answers model calls from a queue, for tests. Touches no outside service.

    Each prompt is one JSON line in `state/fake-model/prompts.jsonl`. Answers come, in order, from the lines of
    `state/fake-model/answers.jsonl` (each line a JSON string or object); the count of answers used is kept in
    `state/fake-model/used`. With no answer left it returns `{}`, which every caller reads as nothing to do.
    """

    USAGE: ClassVar[dict] = {"model": "stub-model", "tokens_in": 800, "tokens_out": 120, "cached_tokens": 0, "turns": 1,
             "cost_usd": 0.004}  # fixed made-up figures, so the cost path is tested with no model call

    def ask(self, company_root: Path, prompt: str) -> str:
        self.last_usage = dict(self.USAGE)
        folder = Path(company_root) / "state" / "fake-model"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "prompts.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps({"prompt": prompt}) + "\n")
        answers_file, used_file = folder / "answers.jsonl", folder / "used"
        answers = answers_file.read_text(encoding="utf-8").splitlines() if answers_file.is_file() else []
        used = int(used_file.read_text(encoding="utf-8") or 0) if used_file.is_file() else 0
        if used >= len(answers):
            return "{}"
        used_file.write_text(str(used + 1), encoding="utf-8")
        answer = json.loads(answers[used])
        return answer if isinstance(answer, str) else json.dumps(answer)


class FakePoster:
    def post(self, company_root: Path, approval_id: str, text: str) -> str:
        with (_outbox(company_root) / f"post-{approval_id}.txt").open("x", encoding="utf-8") as out:
            out.write(text)
        return f"post-{approval_id}"

    def post_loads(self, post_id: str) -> bool:
        listing = os.environ.get("ACH_FAKE_POSTS", "")
        if not listing or not Path(listing).is_file():
            return False
        return post_id in Path(listing).read_text(encoding="utf-8").split()
