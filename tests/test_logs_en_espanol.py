"""The server's own log lines are in Spanish (AGENTS.md): a guard over the literals given to a logger."""
from __future__ import annotations

import ast
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "emuwarez_uploadrr"
_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
# Words no Spanish line has, common in an English one. Names (source_engine, Bearer…) are free.
_ENGLISH = re.compile(
    r"\b(?:the|failed|failing|could|cannot|can't|couldn't|unable|unexpected|invalid|missing|after|while|retrying|"
    r"skipped|skipping|started|finished|loaded|saved|found|with|from|not)\b", re.I)


def english_lines(source: str) -> list[tuple[int, str]]:
    """(line, text) of each message a logger gets that reads as English."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _METHODS
                and re.search(r"log", ast.unparse(node.func.value), re.I)):
            continue
        for arg in node.args[:2]:
            found += [(node.lineno, part.value) for part in ast.walk(arg)
                      if isinstance(part, ast.Constant) and isinstance(part.value, str) and _ENGLISH.search(part.value)]
    return found


def test_the_server_logs_in_spanish():
    english = [f"{path.relative_to(APP)}:{line}: {text}" for path in sorted(APP.rglob("*.py"))
               for line, text in english_lines(path.read_text(encoding="utf-8"))]
    assert not english, "\n".join(english)


def test_the_guard_sees_an_english_line():
    assert english_lines('logger.exception("Re-matching requests after a settings change failed")')
    assert english_lines('logging.getLogger("x").warning("Could not read %s", p)')
    assert not english_lines('logger.warning("No se pudo leer %s", p)')
