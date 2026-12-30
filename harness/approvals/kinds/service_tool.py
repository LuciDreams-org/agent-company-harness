"""The service tool program (design section 19): an approved request whose kind names one service tool in
`[approvals.service_tools]` is carried out by the runner's side, never by an agent, with one MCP call.

1. The tool is one of its service's `send_tools`, so it is on no agent's tool list.
2. The draft is a JSON object: the tool's input, exactly. It is read strictly (no duplicate keys, no NaN or
   infinite numbers). The bytes whose hash was approved are the bytes read, checked and parsed here (the
   caller passes the text it checked). The owner sees it with every non-ASCII letter written as an escape,
   so no hidden letter can change how the post reads.
3. The call is made once. Nothing retries by itself:
   - anything that fails before the call is sent (the server does not start, does not answer, or does not
     list the tool) raises `NotSent`: the request stays approved and an owner may perform it again;
   - the service answers that the call failed (`isError`), or refuses it as a bad request (protocol codes
     -32600 to -32602): `ServiceRefused`, the request is refused with the service's words;
   - a call that was sent and got no clear answer (time out, the server ended, a reply that cannot be read,
     any other protocol error) leaves the outcome unknown: an owner looks at the service and settles it with
     `ach approve resolve`.
4. The server is the service's own `mcp` entry from the company table: a local program (`command`, `args`,
   `env`) or an HTTP address (`type = "http"`, `url`, `headers`). It runs with the runner's environment.
   An HTTP redirect is not followed. The whole call has one time limit.
"""

from __future__ import annotations

import http.client
import json
import os
import queue
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request

from harness.approvals.requests import NotSent, hidden_characters
from harness.company.table import Company, service_tool_parts

PROTOCOL = "2025-06-18"
CLIENT = {"name": "agent-company-harness", "version": "1"}
TIMEOUT_S = 60  # for the whole exchange with the server, not per line
ANSWER_CHARS = 300
MAX_LINES = 1000  # lines a stdio server may send before its answer
MAX_BYTES = 1_000_000  # one HTTP answer
MAX_PAGES = 20  # pages of tools/list
REFUSED_CODES = frozenset({-32600, -32601, -32602})  # the request itself was refused: nothing ran


class ServiceRefused(Exception):
    """The service answered that the call failed. The request is refused with its words."""


class CallError(Exception):
    """No clear answer came back: before the call, nothing was sent; after it, the outcome is unknown."""


class DraftError(ValueError):
    """A draft that is not one strict JSON object."""


def _pairs(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise DraftError("the draft has a key twice")
    return dict(pairs)


def _constant(name: str):
    raise DraftError(f"the draft holds {name}, which is not a JSON number")


def parse(draft: str) -> dict:
    try:
        value = json.loads(draft, object_pairs_hook=_pairs, parse_constant=_constant)
    except DraftError:
        raise
    except ValueError as exc:
        raise DraftError(f"the draft is not JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise DraftError("the draft must be one JSON object: the service tool's input")
    try:
        json.dumps(value, allow_nan=False)  # 1e999 reads as infinity
    except ValueError as exc:
        raise DraftError("the draft holds a number too large to send") from exc
    text = json.dumps(value, ensure_ascii=False)
    hidden = hidden_characters(text)
    if hidden:
        raise DraftError(f"the draft holds characters an owner cannot see: {hidden}")
    return value


def check_draft(draft: str) -> str:
    try:
        parse(draft)
    except DraftError as exc:
        return str(exc)
    return ""


def post_lines(tool: str, draft: str) -> list[str]:
    """What the owner reads: the tool, then the input as indented JSON (keys sorted; the input is sent in
    the draft's own order, which means the same to the tool). Non-ASCII letters are shown as escapes."""
    value = parse(draft)
    return [f"Service tool: {tool}", "Input:", *json.dumps(value, indent=2, sort_keys=True).splitlines()]


def _answer_text(result: object) -> str:
    content = result.get("content") if isinstance(result, dict) else None
    texts = [str(c.get("text", "")) for c in content if isinstance(c, dict) and c.get("type") == "text"] \
        if isinstance(content, list) else []
    return " ".join(" ".join(texts).split())[:ANSWER_CHARS]


def _tool_names(client) -> list[str]:
    names, cursor = [], None
    for _ in range(MAX_PAGES):
        listed = client.request("tools/list", {"cursor": cursor} if cursor else {})
        if not isinstance(listed, dict):
            break
        names += [t.get("name") for t in listed.get("tools", []) if isinstance(t, dict)]
        cursor = listed.get("nextCursor")
        if not isinstance(cursor, str) or not cursor:
            break
    return names


def perform(company: Company, approval: dict, draft: str, *, tool: str) -> str:
    service_name, name = service_tool_parts(tool)
    service = company.services.get(service_name)
    if service is None:
        raise NotSent(f"service {service_name or tool} is not in the company table")
    try:
        arguments = parse(draft)
    except DraftError as exc:
        raise NotSent(str(exc)) from exc
    deadline = time.monotonic() + TIMEOUT_S
    kind = service.mcp.get("type")
    client = _HttpClient(service.mcp, deadline) if kind in ("http", "streamable-http") else _StdioClient(service.mcp, deadline)
    with client:
        try:
            client.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": CLIENT})
            client.notify("notifications/initialized")
            names = _tool_names(client)
        except (CallError, ServiceRefused) as exc:
            raise NotSent(f"service {service_name} did not start or answer: {exc}") from exc
        if name not in names:
            raise NotSent(f"service {service_name} does not list the tool {name}")
        result = client.request("tools/call", {"name": name, "arguments": arguments})  # once: CallError is unknown
    words = _answer_text(result)
    if isinstance(result, dict) and result.get("isError") is True:
        raise ServiceRefused(f"service tool {tool} said the call failed: {words or '(no words)'}")
    if not isinstance(result, dict):
        raise CallError(f"service tool {tool} gave an answer that cannot be read")
    return f"ran {tool}" + (f": {words}" if words else "")


def _left(deadline: float, what: str) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise CallError(f"no answer to {what} in {TIMEOUT_S} s")
    return left


class _StdioClient:
    """One MCP server program on stdin and stdout, one JSON message per line."""

    def __init__(self, mcp: dict, deadline: float):
        self.mcp, self.deadline, self.proc, self.next_id = mcp, deadline, None, 1
        self.lines: queue.Queue = queue.Queue(maxsize=MAX_LINES)

    def __enter__(self):
        command = self.mcp.get("command")
        args = self.mcp.get("args", [])
        if not isinstance(command, str) or not isinstance(args, list):
            raise NotSent("the service's mcp entry names no command")
        env = {**os.environ, **{str(k): str(v) for k, v in (self.mcp.get("env") or {}).items()}}
        try:
            self.proc = subprocess.Popen([command, *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, env=env, text=True, start_new_session=True)
        except OSError as exc:
            raise NotSent(f"the service program cannot start: {exc}") from exc
        threading.Thread(target=self._read, daemon=True).start()
        return self

    def _read(self) -> None:
        try:
            for line in self.proc.stdout:
                self.lines.put(line)  # blocks when full: a flooding server stalls, the deadline still holds
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def __exit__(self, *exc) -> None:
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        try:  # the server's whole process group: nothing it started outlives the call
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        self.proc.wait()

    def _send(self, message: dict) -> None:
        try:
            self.proc.stdin.write(json.dumps(message, allow_nan=False) + "\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise CallError(f"the service program ended: {exc}") from exc

    def notify(self, method: str) -> None:
        self._send({"jsonrpc": "2.0", "method": method})

    def request(self, method: str, params: dict) -> object:
        number, self.next_id = self.next_id, self.next_id + 1
        self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        while True:
            try:
                line = self.lines.get(timeout=_left(self.deadline, method))
            except queue.Empty as exc:
                raise CallError(f"no answer to {method} in {TIMEOUT_S} s") from exc
            if line is None:
                raise CallError(f"the service program ended before it answered {method}")
            try:
                message = json.loads(line)
            except ValueError:
                continue  # not a protocol line (a server that prints a banner)
            if _is_answer(message, number):
                return _result(message, method)


def _is_answer(message: object, number: int) -> bool:
    """The answer to request `number`: not a request or notification of the server's own."""
    return (isinstance(message, dict) and "method" not in message and type(message.get("id")) is int
            and message["id"] == number)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect to {newurl} not followed", headers, fp)


class _HttpClient:
    """One MCP server at an HTTP address (streamable HTTP: a JSON answer or an event stream)."""

    def __init__(self, mcp: dict, deadline: float):
        self.mcp, self.deadline, self.session, self.next_id = mcp, deadline, "", 1
        self.opener = urllib.request.build_opener(_NoRedirect)

    def __enter__(self):
        if not isinstance(self.mcp.get("url"), str):
            raise NotSent("the service's mcp entry names no url")
        return self

    def __exit__(self, *exc) -> None:
        return None

    def _post(self, message: dict, what: str) -> str:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   **{str(k): str(v) for k, v in (self.mcp.get("headers") or {}).items()}}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        request = urllib.request.Request(self.mcp["url"], data=json.dumps(message, allow_nan=False).encode(),
                                         headers=headers, method="POST")
        try:
            with self.opener.open(request, timeout=_left(self.deadline, what)) as answer:  # the table's own address
                self.session = answer.headers.get("Mcp-Session-Id", self.session)
                body = answer.read(MAX_BYTES + 1)
                kind = answer.headers.get("Content-Type", "")
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
            raise CallError(f"the service address did not answer {what}: {exc}") from exc
        if len(body) > MAX_BYTES:
            raise CallError(f"the answer to {what} is larger than {MAX_BYTES} bytes")
        text = body.decode("utf-8", "replace")
        return text if "text/event-stream" in kind else f"data: {text}" if text.strip() else ""

    def notify(self, method: str) -> None:
        self._post({"jsonrpc": "2.0", "method": method}, method)

    def request(self, method: str, params: dict) -> object:
        number, self.next_id = self.next_id, self.next_id + 1
        body = self._post({"jsonrpc": "2.0", "id": number, "method": method, "params": params}, method)
        for line in body.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                message = json.loads(line[5:].strip())
            except ValueError:
                continue
            if _is_answer(message, number):
                return _result(message, method)
        raise CallError(f"no answer to {method}")


def _result(message: dict, method: str) -> object:
    if "error" in message:
        error = message["error"]
        text = error.get("message", "") if isinstance(error, dict) else str(error)
        code = error.get("code") if isinstance(error, dict) else None
        words = " ".join(str(text).split())[:ANSWER_CHARS]
        if method == "tools/call" and code in REFUSED_CODES:
            raise ServiceRefused(f"the service refused the call: {words}")
        raise CallError(f"{method} failed: {words}")
    return message.get("result")
