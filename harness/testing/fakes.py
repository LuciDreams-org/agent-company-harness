"""Fake adapters for tests and the example company. They touch no outside service.

FakePoster: the post-live check asks it whether a post's page loads. The posts that "exist" are listed,
one id per line, in the file named by the ACH_FAKE_POSTS environment variable.
"""

from __future__ import annotations

import os
from pathlib import Path


class FakePoster:
    def post_loads(self, post_id: str) -> bool:
        listing = os.environ.get("ACH_FAKE_POSTS", "")
        if not listing or not Path(listing).is_file():
            return False
        return post_id in Path(listing).read_text(encoding="utf-8").split()
