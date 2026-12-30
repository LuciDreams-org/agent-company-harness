"""The README quick start runs as written from the checkout, so it cannot go stale (docs/DECISIONS.md, decision 18).

The commands of the `sh` block under "## Quick start" run in bash with `set -e`, from the repository root.
One change: `company check` gets `--skip-runs-dir`, because this test's scratch folder must stay inside the
checkout, and a checkout may sit under a Claude Code rules file (the check would rightly name it). Every
other line runs unchanged.
"""

import os
import re
import subprocess
import tempfile
import unittest

from tests.support import ROOT

README = ROOT / "README.md"


def quick_start_commands() -> list[str]:
    text = README.read_text(encoding="utf-8")
    part = text.split("\n## Quick start", 1)[1].split("\n## ", 1)[0]
    block = re.search(r"```sh\n(.*?)```", part, re.S)
    if block is None:
        raise AssertionError("README quick start has no sh block")
    return [line for line in block.group(1).splitlines() if line.strip()]


class TestQuickStart(unittest.TestCase):
    def test_the_quick_start_commands_work_as_written(self):
        lines = quick_start_commands()
        self.assertTrue(any(line.startswith("export ACH_AGENT_COMMAND=") for line in lines))
        script = "\n".join(line + " --skip-runs-dir" if line == "harness/bin/ach company check" else line
                           for line in lines)
        env = {k: v for k, v in os.environ.items() if not k.startswith("ACH_")}
        env["TMPDIR"] = tempfile.mkdtemp()  # under the project's own temp folder in the default check
        proc = subprocess.run(["bash", "-e", "-c", script], cwd=ROOT, env=env, capture_output=True, text=True,
                              timeout=300)
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("waiting for the checker", out)
        self.assertRegex(out, r"a-[0-9a-f]+\s+pending\s+email")
        self.assertRegex(out, r"a-[0-9a-f]+\s+performed\s+email")
        self.assertIn("To: ada@example.com", out)
        self.assertIn("posted through the chat adapter", out)
        self.assertIn("Owner page: state/page/index.html", out)  # the report's last line, in the chat file

    def test_the_runner_warning_comes_before_the_first_runner_command(self):
        text = README.read_text(encoding="utf-8")
        self.assertLess(text.index("permission prompts off"), text.index("harness/bin/ach runner tick"))
        for name in ("ACH_COMPANY_DIR", "--wait", "ACH_AGENT_COMMAND", "ACH_STUB_PLAN", "stub_agent.py"):
            self.assertIn(name, text.split("\n## Use", 1)[0])


if __name__ == "__main__":
    unittest.main()
