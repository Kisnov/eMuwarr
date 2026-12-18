"""`emuwarr mcp`: the MCP server over stdio, for clients that start a command (`docker exec -i emuwarr emuwarr mcp`).

One JSON-RPC message per line in, one per line out. No token: whoever can run a command in the container already
owns it, so it gets every scope. It still needs the feature switched on in Configuración. Nothing else may write to
stdout, so logging goes to stderr and any stray `print` is sent there too.
"""
from __future__ import annotations

import contextlib
import json
import logging
import sys
from typing import IO

from ...services.mcp_tokens import SCOPE_GRANTS
from .protocol import PARSE_ERROR, Client, handle_body

# The widest scope there is: stdio is the box's owner.
STDIO_CLIENT = Client(name="stdio", scope=max(SCOPE_GRANTS, key=lambda s: len(SCOPE_GRANTS[s])))


def serve(stdin: IO[str], stdout: IO[str]) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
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
    from ...database import db
    from ...services.mcp_tokens import is_enabled
    with db() as conn:
        enabled = is_enabled(conn)
    if not enabled:
        print("✗ El servidor MCP está desactivado: actívalo en Configuración → Integración MCP.", file=sys.stderr)
        return 1
    try:
        serve(sys.stdin, sys.stdout)
    except KeyboardInterrupt:
        pass
    return 0
