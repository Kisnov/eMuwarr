"""The maintenance operations of Configuración that can take minutes on a big database or a slow disk: a backup, the
integrity check and VACUUM, each run in the background (services/background_runs.py), one at a time.

A restore waits for them (`background_db_writer`): VACUUM rewrites the database it would replace, and a backup or a
check would read half of each one.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from typing import Callable, Optional

from ..i18n import N_
from ..integrations.base import error_inesperado, texto_de_error
from .background_runs import BackgroundRuns, Finish
from .events import EVENT_MAINTENANCE, publish
from .structured_log import duration_ms, log_event

logger = logging.getLogger("emuwarez.maintenance")

BACKUP = "backup"
INTEGRITY = "integrity_check"
VACUUM = "vacuum"
OPERATIONS = (BACKUP, INTEGRITY, VACUUM)

_RUNS = BackgroundRuns("mantenimiento", one_at_a_time=True)


def last_runs() -> dict[str, Optional[dict]]:
    return {operation: _RUNS.last(operation) for operation in OPERATIONS}


def running_operations() -> frozenset:
    """From the moment `start` accepts one, before its thread takes background_db_writer."""
    return _RUNS.running()


def start(operation: str, service: Callable[[], dict]) -> dict:
    """Run `service` (which answers {"ok", ...}) in the background. AlreadyRunning while another operation runs."""
    from .backup_service import background_db_writer

    def _work(finish: Finish) -> None:
        began = time.monotonic()
        log_event(logger, "maintenance", "start", "Mantenimiento", operation=operation)
        result: Optional[dict] = None
        error: Optional[str] = None
        try:
            with background_db_writer():
                result = service()
        except (OSError, sqlite3.OperationalError) as exc:  # a full disk, a locked database: its text says what to fix
            error = texto_de_error(exc)
        except Exception as exc:  # noqa: BLE001 - reported in the run; the traceback goes to the log
            error = error_inesperado(exc, N_("Operación de mantenimiento"))
        failure = error or (None if result and result.get("ok") else str((result or {}).get("error")
                                                                      or (result or {}).get("message")))
        log_event(logger, "maintenance", "fail" if failure else "end", "Mantenimiento", operation=operation,
                  durationMs=duration_ms(began), error=failure)
        finish(result=result, error=error)
        publish(EVENT_MAINTENANCE, {"operation": operation})

    return _RUNS.start(operation, _work)
