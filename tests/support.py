"""Shared test setup: a copy of the example company in .tmp/, driven by the stub agent."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "harbor-bikes"
STUB = ROOT / "harness" / "testing" / "stub_agent.py"
STUB_COMMAND = json.dumps(["{python}", str(STUB)])


def copy_example() -> Path:
    """A fresh copy of the example company inside the project's temp folder."""
    target = Path(tempfile.mkdtemp(prefix="company-")) / "harbor-bikes"
    shutil.copytree(EXAMPLE, target, ignore=shutil.ignore_patterns("state"))
    return target


class CompanyTest(unittest.TestCase):
    """Each test gets its own company copy and a stub plan file."""

    def setUp(self) -> None:
        self.company = copy_example()
        self.plan_file = self.company.parent / "stub-plan.json"
        self.plan({})
        self._env = {k: os.environ.get(k) for k in ("ACH_AGENT_COMMAND", "ACH_STUB_PLAN")}
        os.environ["ACH_AGENT_COMMAND"] = STUB_COMMAND
        os.environ["ACH_STUB_PLAN"] = str(self.plan_file)

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def plan(self, steps: dict) -> None:
        self.plan_file.write_text(json.dumps(steps), encoding="utf-8")

    def ach(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        proc = subprocess.run([sys.executable, str(ROOT / "bin" / "ach"), *args, "--company", str(self.company)],
                              capture_output=True, text=True, env=dict(os.environ))
        if check and proc.returncode != 0:
            raise AssertionError(f"ach {' '.join(args)} failed ({proc.returncode}):\n{proc.stdout}{proc.stderr}")
        return proc


def done_step(files: dict | None = None, **result) -> dict:
    files = files if files is not None else {"out.md": "a finished piece of work\n"}
    body = {"status": "done", "summary": "finished", "outputs": list(files)}
    body.update(result)
    return {"files": files, "result": body}
