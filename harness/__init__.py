"""agent-company-harness: run routine company work with a team of Claude Code agents."""

from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
VERSION = (HARNESS_DIR / "VERSION").read_text(encoding="utf-8").strip()
