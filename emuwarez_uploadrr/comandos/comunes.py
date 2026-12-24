"""Ayudas compartidas por los comandos."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..database import connect, init_db


def _print_table(headers: list[str], rows: list[list[Any]]) -> None:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell) if cell is not None else ""))
    fmt = "  ".join("{:<" + str(w) + "}" for w in widths)
    print(fmt.format(*headers))
    print(fmt.format(*["─" * w for w in widths]))
    for row in rows:
        print(fmt.format(*["" if c is None else str(c) for c in row]))


def _open_conn(args) -> Any:
    conn = connect(Path(args.db))
    init_db(conn)
    return conn
