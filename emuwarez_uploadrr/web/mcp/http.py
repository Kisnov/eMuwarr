"""`/mcp`: the MCP server over Streamable HTTP, on the app's own port.

Stateless and JSON-only: each POST carries one JSON-RPC message (or a batch) and gets its answer as
`application/json`; notifications get a 202. GET (a server-sent event stream) and DELETE (ending a session) are
405, which the specification allows for a server with nothing to push and no sessions.

Before anything is read, in this order: the feature is on (404 otherwise, so a scan can't tell it exists), the Host
and any Origin are in the allowlist (421/403, against DNS rebinding), the request carries an MCP token in
`Authorization: Bearer` (401; session cookies, session tokens and the widget key never open it) and the token is
within its rate limit (429).
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import defaultdict, deque

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import Receive, Scope, Send

from ...services import mcp_tokens
from .protocol import Client, handle_body

log = logging.getLogger("emuwarez.mcp")

MAX_BODY = 1_000_000
RATE_LIMIT = 120  # requests a minute per token
_WINDOW = 60.0


class _RateLimiter:
    def __init__(self, limit: int, window: float) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[int, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: int) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


limiter = _RateLimiter(RATE_LIMIT, _WINDOW)


def _plain(status: int, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers={"Cache-Control": "no-store", **(headers or {})})


def _bearer(request: Request) -> str | None:
    scheme, _, value = (request.headers.get("authorization") or "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def _gate(request: Request) -> tuple[Response | None, dict | None]:
    """The checks that need the database; runs in a thread."""
    from ...database import db
    try:
        with db() as conn:
            if not mcp_tokens.is_enabled(conn):
                return _plain(404, "Not found"), None
            allowed = mcp_tokens.allowed_hosts(conn)
            if not mcp_tokens.host_allowed(request.headers.get("host"), allowed):
                return _plain(421, "Host not allowed. Add it in eMuwarr's Settings → MCP integration."), None
            origin = request.headers.get("origin")
            if origin and not mcp_tokens.host_allowed(origin, allowed):
                return _plain(403, "Origin not allowed."), None
            token = mcp_tokens.find(conn, _bearer(request))
            if token is None:
                return _plain(401, "Missing or invalid MCP token (Authorization: Bearer).",
                              {"WWW-Authenticate": 'Bearer realm="emuwarr-mcp"'}), None
            mcp_tokens.record_use(conn, token)
            return None, token
    except sqlite3.Error:
        log.warning("MCP: la base no responde", exc_info=True)
        return _plain(503, "Database unavailable."), None


class McpEndpoint:
    """The ASGI app mounted at /mcp."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        response = await self._respond(request)
        await response(scope, receive, send)

    async def _respond(self, request: Request) -> Response:
        denied, token = await run_in_threadpool(_gate, request)
        if denied is not None:
            return denied
        assert token is not None
        if request.method != "POST":
            return Response(status_code=405, headers={"Allow": "POST"})
        if not limiter.allow(token["id"]):
            return _plain(429, "Too many requests for this token; wait a minute.", {"Retry-After": "60"})
        if "application/json" not in (request.headers.get("content-type") or ""):
            return _plain(415, "Content-Type must be application/json.")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return _plain(413, "Request too large.")
        try:
            message = json.loads(body)
        except ValueError:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                                status_code=400)
        client = Client(name=token["name"], scope=token["scope"], token_id=token["id"])
        answer = await run_in_threadpool(handle_body, message, client)
        if answer is None:
            return Response(status_code=202)
        return JSONResponse(answer, headers={"Cache-Control": "no-store"})
