"""Fake adapters for tests and the example company. They touch no outside service; everything they "send"
lands under `<company>/state/outbox/`.

FakeChat: each post is one JSON line in `state/outbox/chat.jsonl`.
OutboxSender: each email is `state/outbox/<approval id>.eml`, made with exclusive create, so a second send of
the same approval fails.
FakePoster: each post is `state/outbox/post-<approval id>.txt` (exclusive create too). The post-live check
asks it whether a post's page loads: a post id loads when it is listed in the file named by the
ACH_FAKE_POSTS environment variable.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def _outbox(company_root: Path) -> Path:
    folder = Path(company_root) / "state" / "outbox"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class FakeChat:
    def post(self, company_root: Path, text: str) -> None:
        with (_outbox(company_root) / "chat.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps({"text": text}) + "\n")


class OutboxSender:
    def send(self, company_root: Path, approval_id: str, to: list[str], subject: str, body: str) -> None:
        message = f"To: {', '.join(to)}\nSubject: {subject}\n\n{body}"
        with (_outbox(company_root) / f"{approval_id}.eml").open("x", encoding="utf-8") as out:
            out.write(message)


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
