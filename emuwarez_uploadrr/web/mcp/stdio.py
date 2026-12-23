"""`emuwarr mcp`: the MCP server over stdio, for clients that start a command (`docker exec -i emuwarr emuwarr mcp`).

One JSON-RPC message per line in, one per line out. No token: whoever can run a command in the container already
owns it. It still gets only the read scope (see `STDIO_CLIENT`) and needs the feature switched on in Configuración.
Nothing else may write to stdout, so logging goes to stderr and any stray `print` is sent there too.
"""
from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import sys
from typing import IO, Callable, Optional

from ...integrations.base import texto_de_error
from ...services.mcp_tokens import READ
from .protocol import PARSE_ERROR, Client, handle_body

# Read-only: stdio is another process, so it can't share the server's sync guards and cooldowns; syncs go over HTTP.
STDIO_CLIENT = Client(name="stdio", scope=READ)


def _still_enabled() -> bool:
    from ...database import db
    from ...services.mcp_tokens import is_enabled
    try:
        with db() as conn:
            return is_enabled(conn)
    except sqlite3.Error:
        return False


def serve(stdin: IO[str], stdout: IO[str], enabled: Optional[Callable[[], bool]] = _still_enabled) -> None:
    """Answers line by line until stdin closes, or until the switch in Configuración is turned off (checked before
    each message, so a client started earlier doesn't keep reading after that)."""
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        if enabled is not None and not enabled():
            print("✗ El servidor MCP se ha desactivado en Configuración: se cierra.", file=sys.stderr)
            return
        try:
            message = json.loads(line)
        except ValueError:
            answer = {"jsonrpc": "2.0", "id": None, "error": {"code": PARSE_ERROR, "message": "Parse error"}}
        else:
            with contextlib.redirect_stdout(sys.stderr):
                answer = handle_body(message, STDIO_CLIENT)
        if answer is not None:
            stdout.write(json.dumps(answer, ensure_ascii=False) + "\n")
            stdout.flush()


def main() -> int:
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from ...database import BaseMasNuevaError, db
    from ...services.mcp_tokens import is_enabled
    try:
        with db() as conn:
            enabled = is_enabled(conn)
    except BaseMasNuevaError as exc:
        # stdout belongs to the protocol: every diagnostic goes to stderr.
        print(f"✗ {texto_de_error(exc)}", file=sys.stderr)
        return 1
    except sqlite3.Error:
        logging.getLogger("emuwarez.mcp").exception("MCP: no se pudo abrir la base")
        return 1
    if not enabled:
        print("✗ El servidor MCP está desactivado: actívalo en Configuración → Integración MCP.", file=sys.stderr)
        return 1
    try:
        serve(sys.stdin, sys.stdout)
    except KeyboardInterrupt:
        pass
    return 0
