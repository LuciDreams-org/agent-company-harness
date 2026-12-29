"""Skill usage records (design section 9, item 6).

After each run the runner writes one `skill_use` record per skill the run used. A skill counts as used when
the transcript shows a Read of a file in that skill's folder, or a call of the Skill tool with its name.
"""

from __future__ import annotations

from pathlib import Path

from harness import records
from harness.company.table import Company
from harness.memory.notes import skill_folders


def used_skills(company: Company, read_paths: list[str], skills_called: list[str]) -> list[str]:
    folders = skill_folders(company)
    used = []
    for name, folder in sorted(folders.items()):
        base = folder.resolve()
        by_read = any(Path(p).is_absolute() and Path(p).resolve().is_relative_to(base) for p in read_paths)
        if by_read or name in skills_called:
            used.append(name)
    return used


def record(company: Company, agent: str, task_id: str, run_id: str, read_paths: list[str],
           skills_called: list[str]) -> list[str]:
    used = used_skills(company, read_paths, skills_called)
    for name in used:
        records.write(company.root, "skill_use", who=agent, what=f"used skill {name}", task_id=task_id,
                      run_id=run_id, detail={"skill": name})
    return used
