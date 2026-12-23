"""Application-wide logging capture.

Wires the ROOT logger so *everything* any module logs is captured into an
in-memory ring buffer (served by GET /api/logs), a rotating file under
CONFIG_DIR/logs/app.log and stdout (what `docker logs` shows). uvicorn's own
loggers are made to propagate here too, so HTTP access/errors are logged as well.
"""
from __future__ import annotations

import itertools
import logging
import sys
import threading
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from ..constants import APP_LOG_NAME
from ..integrations.base import tapar_claves
from .runtime import get_config_dir

_RING_MAX = 5000
_ring: deque[dict] = deque(maxlen=_RING_MAX)
# A traceback keeps its last lines (where it failed) up to this many characters: the ring holds thousands of records.
_MAX_TRACEBACK = 4000

# Número de orden de cada registro, siempre creciente: es lo que el cliente manda como `since` para pedir solo lo
# nuevo (el `ts` no sirve: dos registros pueden compartir marca de tiempo). Arranca en la hora en microsegundos, así
# que tras reiniciar el servidor los números siguen por encima de los que un cliente ya tenía. `next()` sobre un
# `itertools.count` es atómico en CPython, también con registros desde varios hilos.
_seq = itertools.count(int(time.time() * 1_000_000))

_LEVEL_ORDER = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def _mask_record(record: logging.LogRecord) -> None:
    """Cambia por *** las credenciales del mensaje y del traceback de un registro (ver `tapar_claves`)."""
    try:
        message = record.getMessage()
        clean = tapar_claves(message)
        if clean != message:
            record.msg, record.args = clean, None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = tapar_claves(record.exc_text)
        if record.stack_info:
            record.stack_info = tapar_claves(record.stack_info)
    except Exception:
        pass  # un registro raro no debe romper el log


def install_secret_masking() -> None:
    """Todo registro nace ya sin credenciales, lo emita quien lo emita y lo recoja el handler que lo recoja.

    Es la red de seguridad de los logs: el texto de una excepción de integración puede repetir la URL pedida, y
    eMuwarez y TMDb llevan la clave en ella. Los sitios que registran una excepción ya usan `texto_de_error`; esto
    cubre el resto (el traceback de un 500, las librerías). Idempotente."""
    previous = logging.getLogRecordFactory()
    if getattr(previous, "tapa_claves", False):
        return

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        _mask_record(record)
        return record

    factory.tapa_claves = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)


def _message_with_traceback(record: logging.LogRecord) -> str:
    """The message plus its traceback, if it has one: an «Exception in ASGI application» line is useless without it."""
    message = record.getMessage()
    if record.exc_info and not record.exc_text:
        record.exc_text = logging.Formatter().formatException(record.exc_info)
    if not record.exc_text:
        return message
    # Masked here too: another handler may have formatted it first, unmasked, where the record factory isn't installed.
    tb = tapar_claves(record.exc_text)
    if len(tb) > _MAX_TRACEBACK:
        tb = "…" + tb[-_MAX_TRACEBACK:]
    return f"{message.rstrip()}\n{tb}"


class RingBufferHandler(logging.Handler):
    """Keeps the most recent log records in memory as plain dicts."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            _ring.append({
                "seq": next(_seq),
                "ts": record.created,
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created)),
                "level": record.levelname,
                "logger": record.name,
                "message": _message_with_traceback(record),
            })
        except Exception:
            pass


class _StdoutHandler(logging.StreamHandler):
    """stdout, for `docker logs`."""


def _levels_at_or_above(level: str) -> set[str]:
    level = (level or "").upper()
    if level not in _LEVEL_ORDER:
        return set(_LEVEL_ORDER)
    return set(_LEVEL_ORDER[_LEVEL_ORDER.index(level):])


def get_recent_logs(limit: int = 500, level: Optional[str] = None, search: Optional[str] = None,
                    since: Optional[int] = None) -> list[dict]:
    """Return recent log records (newest first), filtered by min level and text.

    Con `since`, solo los de número de orden (`seq`) mayor: lo que ha entrado desde la última lectura."""
    items = list(_ring)
    if since is not None:
        items = [r for r in items if r["seq"] > since]
    if level:
        wanted = _levels_at_or_above(level)
        items = [r for r in items if r["level"] in wanted]
    if search:
        s = search.lower()
        items = [r for r in items if s in r["message"].lower() or s in r["logger"].lower()]
    return items[-limit:][::-1]


_configured = False


def setup_app_logging() -> None:
    """Idempotently attach the ring buffer + rotating file handler to root."""
    global _configured
    if _configured:
        return

    install_secret_masking()

    root = logging.getLogger()
    root.setLevel(logging.INFO)

    if not any(isinstance(h, RingBufferHandler) for h in root.handlers):
        root.addHandler(RingBufferHandler())

    log_dir = Path(get_config_dir()) / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
            fh = RotatingFileHandler(
                log_dir / APP_LOG_NAME, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
            )
            fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            root.addHandler(fh)
    except Exception:
        pass  # file logging is best-effort; the ring buffer always works

    if not any(isinstance(h, _StdoutHandler) for h in root.handlers):
        sh = _StdoutHandler(sys.stdout)
        sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(sh)

    # Make uvicorn/fastapi loggers flow into our root handlers too.
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "fastapi"):
        logging.getLogger(name).propagate = True
    # Drop uvicorn's own console handlers, or every line would print twice.
    for name in ("uvicorn", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()

    # Noise control:
    #  • uvicorn.access duplicates our own request middleware line-for-line, so
    #    mute it (only its warnings/errors get through, still via root).
    #  • httpx/httpcore log every outgoing call to Radarr/Sonarr/TMDB/eMuwarez/
    #    qBittorrent at INFO — per-request noise; keep only warnings+. httpx2 too: Starlette's TestClient prefers it
    #    when installed, and its request lines then landed in the ring the log tests read.
    for name in ("uvicorn.access", "httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)

    _configured = True


# DEBUG desde la web, como mucho una hora: encendido sin querer, llenaría el registro para siempre.
DEBUG_SECONDS = 3600
_debug: dict = {"hasta": None, "temporizador": None}
_debug_lock = threading.Lock()


def _back_to_info(timer: Optional[threading.Timer] = None) -> None:
    """`temporizador`: el que vence; si ya no es el vigente (se volvió a encender), no apaga nada. Sin él, apaga ya."""
    with _debug_lock:
        if timer is not None and timer is not _debug["temporizador"]:
            return
        if _debug["temporizador"]:
            _debug["temporizador"].cancel()
        _debug["hasta"] = None
        _debug["temporizador"] = None
        logging.getLogger().setLevel(logging.INFO)


def set_debug(enabled: bool) -> Optional[float]:
    """Turns DEBUG on for DEBUG_SECONDS (from now, even if it was already on) or off. Returns when it ends (epoch)."""
    if not enabled:
        _back_to_info()
        return None
    with _debug_lock:
        if _debug["temporizador"]:
            _debug["temporizador"].cancel()
        timer = threading.Timer(DEBUG_SECONDS, lambda: _back_to_info(timer))
        timer.daemon = True
        timer.start()
        _debug["temporizador"] = timer
        _debug["hasta"] = time.time() + DEBUG_SECONDS
        logging.getLogger().setLevel(logging.DEBUG)
        return _debug["hasta"]


def debug_until() -> Optional[float]:
    return _debug["hasta"]
