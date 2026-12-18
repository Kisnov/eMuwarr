"""Structured log lines for long operations (uploads, scheduled tasks), so a NAS log can be grepped and timed.

Shape: ``[event] [start|end|fail] key=value key=value durationMs=1234 - message``. The message stays Spanish like every
server log line. Every value goes through ``_value``: credentials are masked (``tapar_claves``, ``url_sin_claves``),
a field named like a credential is never written, whitespace becomes single spaces, long values are cut, and a value
with spaces or quotes is quoted, so a line always splits back into the same fields.

    log_event(logger, "upload", "start", "Subida iniciada", job=12, tracker="EMU")

    with operation(logger, "task", "Tarea programada", task="backup") as op:
        ...
        op["status"] = status   # extra fields for the end line

Logging never raises: a field that can't be turned into text is written as ``?``.
"""
from __future__ import annotations

import logging
import re
import time
from contextlib import contextmanager
from typing import Any, Iterator, Literal, Optional

from ..integrations.base import tapar_claves, texto_de_error, url_sin_claves

Phase = Literal["start", "end", "fail"]

MAX_VALUE = 200
_KEY = re.compile(r"[^A-Za-z0-9_]")
# A field named like a credential (`api_key`, `qbit_password`, `key`…) is never written, whatever its value. `task_key`
# or `job` are not credentials.
_SECRET_KEY = re.compile(r"(?:^|_)(?:api_?key|api_?token|token|password|passwd|pwd|secret|cookie|authorization)$|^key$",
                         re.IGNORECASE)
_URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://\S+")
_LEVELS = {"start": logging.INFO, "end": logging.INFO, "fail": logging.WARNING}


def _value(value: Any) -> str:
    try:
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, float):
            text = f"{value:.3f}".rstrip("0").rstrip(".")
        else:
            text = str(value)
        text = tapar_claves(_URL.sub(lambda m: url_sin_claves(m.group(0)), text))
    except Exception:
        return "?"
    text = " ".join(text.split())
    if len(text) > MAX_VALUE:
        text = text[: MAX_VALUE - 1] + "…"
    if not text or any(c in text for c in " \"'=\\"):
        text = '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def format_event(event: str, phase: Phase, message: str = "", **fields: Any) -> str:
    """The line without logging it. A ``None`` field is left out."""
    parts = [f"[{_KEY.sub('_', event)}] [{phase}]"]
    for key, value in fields.items():
        if value is None:
            continue
        key = _KEY.sub("_", key)
        parts.append(f"{key}=***" if _SECRET_KEY.search(key) else f"{key}={_value(value)}")
    line = " ".join(parts)
    if message:
        try:
            line += " - " + " ".join(tapar_claves(str(message)).split())
        except Exception:
            line += " - ?"
    return line


def log_event(logger: logging.Logger, event: str, phase: Phase, message: str = "", *,
              level: Optional[int] = None, **fields: Any) -> None:
    """One structured line. ``fail`` logs as a warning unless ``level`` says otherwise. Never raises."""
    try:
        logger.log(level if level is not None else _LEVELS[phase], "%s", format_event(event, phase, message, **fields))
    except Exception:
        pass


def exception_text(exc: BaseException) -> str:
    """`Type: text` of an exception, masked; never raises (an exception whose `str()` fails gives just its type)."""
    try:
        return f"{type(exc).__name__}: {texto_de_error(exc)}"
    except Exception:
        return type(exc).__name__


def duration_ms(started: float) -> int:
    """Milliseconds since ``started`` (a ``time.monotonic()`` reading)."""
    return int((time.monotonic() - started) * 1000)


@contextmanager
def operation(logger: logging.Logger, event: str, message: str = "", **fields: Any) -> Iterator[dict]:
    """Logs ``start``, then ``end`` or ``fail`` with ``durationMs``. The yielded dict adds fields to the last line;
    setting ``op["fail"] = "<reason>"`` ends it as ``fail`` without an exception. An exception is logged as
    ``fail`` with its masked text and raised again: the operation behaves exactly as without this."""
    started = time.monotonic()
    log_event(logger, event, "start", message, **fields)
    extra: dict = {}
    try:
        yield extra
    except BaseException as exc:
        # Merged into one dict: a field set again in `op` overrides the one given at the start instead of raising.
        log_event(logger, event, "fail", message, **{**fields, **extra, "durationMs": duration_ms(started),
                                                     "error": exception_text(exc)})
        raise
    reason = extra.pop("fail", None)
    final = {**fields, **extra, "durationMs": duration_ms(started)}
    if reason:
        final["error"] = reason
    log_event(logger, event, "fail" if reason else "end", message, **final)
