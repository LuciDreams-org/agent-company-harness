"""Cost of runs and model calls, from what the model program reports (docs/DESIGN.md section 16). No model.

| # | Step | How |
|---|---|---|
| 1 | Read | `usage_of(events)` takes the model, tokens in, tokens out, cached tokens, cache-write tokens, turns and the reported cost from a `claude -p --output-format stream-json` transcript: the `system`/`init` event names the model, the last `result` event holds `usage`, `num_turns` and `total_cost_usd`. |
| 2 | Keep | The runner puts it on the `run_end` record (`detail.usage`); the harness's own model calls write a `model_call` record with it; the facts step inside a run puts it on its `facts` record. |
| 3 | Price | `priced(usage, day, company)`: a reported cost is kept and marked `reported`. Else the price table (`harness/cost/prices.toml`, then the company's own `prices.toml`, which wins) gives the price of that model on that day, and the figure is marked `worked out`. A model with no price on that day: tokens only, cost `unknown`, never a guess. |

Every number is checked: a count is a whole number from 0 to 10**10, a cost a finite number from 0 to 10**5.
Anything else is dropped, so a broken or forged transcript line cannot make a figure up.
"""

from __future__ import annotations

import json
import math
import tomllib
from collections.abc import Iterable
from datetime import date
from pathlib import Path

PRICES = Path(__file__).resolve().with_name("prices.toml")
COMPANY_PRICES = "prices.toml"
MAX_COUNT = 10**10
MAX_COST = 10**5
TOKEN_KEYS = ("tokens_in", "tokens_out", "cached_tokens", "cache_write_tokens")
PRICE_KEYS = {"tokens_in": "in", "tokens_out": "out", "cached_tokens": "cache_read",
              "cache_write_tokens": "cache_write"}  # usage key: price key, in dollars per million tokens
REPORTED, WORKED_OUT, UNKNOWN = "reported", "worked out", "unknown"


class PriceError(ValueError):
    """A price table that cannot be read."""


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        return None
    return value


def _cost(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and 0 <= number <= MAX_COST else None


def _model_name(value: object) -> str:
    text = value.strip() if isinstance(value, str) else ""
    ok = text and len(text) <= 80 and all(c.isalnum() or c in "-._:[]/@" for c in text)
    return text if ok else ""


def usage_of(events: Iterable[dict]) -> dict:
    """Usage of one call from its transcript events. Empty when the transcript holds no `result` event."""
    model, result = "", None
    for event in events:
        if event.get("type") == "system" and event.get("subtype") == "init" and not model:
            model = _model_name(event.get("model"))
        elif event.get("type") == "result":
            result = event
    if result is None:
        return {}
    raw = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    usage = {"model": model or _main_model(result.get("modelUsage")),
             "tokens_in": _count(raw.get("input_tokens")), "tokens_out": _count(raw.get("output_tokens")),
             "cached_tokens": _count(raw.get("cache_read_input_tokens")),
             "cache_write_tokens": _count(raw.get("cache_creation_input_tokens")),
             "turns": _count(result.get("num_turns")), "cost_usd": _cost(result.get("total_cost_usd"))}
    return {k: v for k, v in usage.items() if v not in (None, "")}


def _main_model(model_usage: object) -> str:
    """The model with the most output tokens, when the init event named none."""
    if not isinstance(model_usage, dict):
        return ""
    best = sorted(((_count((v or {}).get("outputTokens")) or 0, k) for k, v in model_usage.items()
                   if isinstance(v, dict)), reverse=True)
    return _model_name(best[0][1]) if best else ""


def usage_of_text(text: str) -> dict:
    events = []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return usage_of(events)


def clean(value: object) -> dict:
    """A usage dict from a record or a file the agent could write: only known keys with valid values."""
    if not isinstance(value, dict):
        return {}
    out: dict = {}
    if _model_name(value.get("model")):
        out["model"] = _model_name(value["model"])
    for key in (*TOKEN_KEYS, "turns"):
        if _count(value.get(key)) is not None:
            out[key] = value[key]
    if _cost(value.get("cost_usd")) is not None:
        out["cost_usd"] = float(value["cost_usd"])
    return out


def _table(path: Path) -> dict[str, list[dict]]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise PriceError(f"{path.name}: {exc}") from exc
    table: dict[str, list[dict]] = {}
    for number, row in enumerate(data.get("price", []), start=1):
        where = f"{path.name} [[price]] {number}"
        if not isinstance(row, dict) or not _model_name(row.get("model")):
            raise PriceError(f"{where}: needs a model name")
        since = str(row.get("from", ""))
        try:  # a real calendar day in plain digits (fromisoformat alone takes other forms)
            if len(since) != 10 or not since.isascii() or str(date.fromisoformat(since)) != since:
                raise ValueError(since)
        except ValueError:
            raise PriceError(f"{where}: `from` must be a date YYYY-MM-DD") from None
        prices = {}
        for key in PRICE_KEYS.values():
            value = _cost(row.get(key))
            if value is None:
                raise PriceError(f"{where}: `{key}` must be a price in dollars per million tokens")
            prices[key] = value
        table.setdefault(row["model"], []).append({"from": since, **prices})
    for rows in table.values():
        rows.sort(key=lambda r: r["from"])
    return table


def prices(company_root: Path | None) -> dict[str, list[dict]]:
    """The harness price table, with the company's own rows added (the company's row wins on the same date)."""
    table = _table(PRICES)
    own = Path(company_root) / COMPANY_PRICES if company_root is not None else None
    if own is not None and own.is_file():
        for model, rows in _table(own).items():
            kept = [r for r in table.get(model, []) if r["from"] not in {o["from"] for o in rows}]
            table[model] = sorted(kept + rows, key=lambda r: r["from"])
    return table


def price_on(table: dict[str, list[dict]], model: str, day: str) -> dict | None:
    """The price row in force on `day`: the latest row from that day or before. An old run keeps its price."""
    rows = [r for r in table.get(model, []) if r["from"] <= day]
    return rows[-1] if rows else None


def priced(usage: dict, day: str, table: dict[str, list[dict]]) -> tuple[float | None, str]:
    """(cost in dollars or None, `reported` / `worked out` / `unknown`)."""
    if "cost_usd" in usage:
        return usage["cost_usd"], REPORTED
    row = price_on(table, usage.get("model", ""), day)
    if row is None or not any(k in usage for k in TOKEN_KEYS):
        return None, UNKNOWN
    total = sum(usage.get(key, 0) * row[price] for key, price in PRICE_KEYS.items()) / 1_000_000
    if total > MAX_COST:  # the same bound as a reported cost: a figure past it is a broken record, not a cost
        return None, UNKNOWN
    return round(total, 6), WORKED_OUT


def entries(found: Iterable[dict], table: dict[str, list[dict]]) -> list[dict]:
    """One cost entry per record that carries usage: run ends, model calls and facts steps."""
    out = []
    for record in found:
        if record.get("kind") not in ("run_end", "model_call", "facts"):
            continue
        usage = clean((record.get("detail") or {}).get("usage"))
        if not usage:
            continue
        day = str(record.get("ts", ""))[:10]
        cost, basis = priced(usage, day, table)
        out.append({"day": day, "who": str(record.get("who", "")), "task_id": str(record.get("task_id", "")),
                    "kind": record["kind"], "model": usage.get("model", "?"), "cost": cost, "basis": basis,
                    "tokens": sum(usage.get(k, 0) for k in TOKEN_KEYS)})
    return out


def money(cost: float | None) -> str:
    return "unknown" if cost is None else f"{cost:.2f} USD"


def summed(items: list[dict]) -> tuple[float, int, str]:
    """(dollars known, entries with no known cost, marks) for a group of entries."""
    known = [i["cost"] for i in items if i["cost"] is not None]
    unknown = len(items) - len(known)
    bases = sorted({i["basis"] for i in items if i["cost"] is not None})
    return sum(known), unknown, "+".join(bases) or UNKNOWN


def per_model(items: list[dict]) -> list[str]:
    """One line per model: its agent runs (run ends that reported usage; a run with none has no model to
    count under), with who ran them, then the line of all its calls. So
    the owners see what a lead on a strong model costs next to the routed agents."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(item["model"], []).append(item)
    out = []
    for model, group in sorted(groups.items()):
        runs = [i for i in group if i["kind"] == "run_end"]
        who = ", ".join(sorted({i["who"] for i in runs})) or "no agent runs"
        out.append(f"{line(f'model {model}', group)}; {len(runs)} agent runs with usage ({who})")
    return out


def line(label: str, items: list[dict]) -> str:
    total, unknown, marks = summed(items)
    tokens = sum(i["tokens"] for i in items)
    extra = f"; {unknown} with cost unknown (tokens only)" if unknown else ""
    return f"{label}: {total:.2f} USD ({marks}), {len(items)} calls, {tokens} tokens{extra}"
