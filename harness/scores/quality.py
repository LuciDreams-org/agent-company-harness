"""Run quality per agent per day: a 1 to 5 score from the records (design section 16). Worked out by rule,
not judged: no model.

| # | Part | Weight | Value (0 to 1) | Has data when |
|---|---|---|---|---|
| 1 | passed first time | 0.4 | tasks passed in round 1 / tasks the checker passed or rejected | the checker judged its work |
| 2 | rounds used | 0.2 | 1 - rejects / verdicts | the checker judged its work |
| 3 | runs that ended well | 0.2 | 1 - failed runs / runs | it ran |
| 4 | no person needed | 0.2 | 1 - tasks moved to a person / runs (at least 0) | it ran |

Score = 1 + 4 x (the weighted mean of the parts that have data), to one decimal. A day with no run has no
score. A later judge that reads work with a model may add a part here; nothing of it is built.
"""

from __future__ import annotations

from collections import Counter

from harness.company.table import Company
from harness.scores import events

PARTS = (("first_time", 0.4), ("rounds", 0.2), ("ended_well", 0.2), ("no_person", 0.2))
MARK = "worked out by rule, not judged"


def of_counts(c: Counter) -> dict | None:
    runs = c["run"]
    if not runs:
        return None
    judged = c["first_pass"] + c["passed_later"] + c["sent_back"] + c["all_rounds"]
    values: dict[str, float] = {"ended_well": 1 - c["failed_run"] / runs,
                                "no_person": max(0.0, 1 - c["to_person"] / runs)}
    if judged:
        values["first_time"] = c["first_pass"] / judged
        values["rounds"] = 1 - (c["sent_back"] + c["all_rounds"]) / judged
    used = [(name, weight) for name, weight in PARTS if name in values]
    mean = sum(values[name] * weight for name, weight in used) / sum(weight for _, weight in used)
    return {"score": round(1 + 4 * mean, 1), "parts": {k: round(v, 3) for k, v in values.items()}, "runs": runs}


def by_day(company: Company, since_day: str = "") -> dict[str, dict[str, dict]]:
    """{day: {agent: {score, parts, runs}}} for every day an agent ran."""
    out: dict[str, dict[str, dict]] = {}
    for day, agents in sorted(events.count(company, since_day=since_day).items()):
        for agent, counted in agents.items():
            found = of_counts(counted)
            if found is not None:
                out.setdefault(day, {})[agent] = found
    return out
