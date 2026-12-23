"""Work the interface starts and that outlives its HTTP request.

A reverse proxy cuts a request after about a minute, so work that can take longer answers at once with its run and goes
on in a thread. This keeps the last run of each key in memory (gone after a restart, like the syncs' progress): the
endpoint that lists the thing (Tareas, Instancias, the maintenance operations) hands it out, and the event the work
already publishes when it ends tells the pages to read it again. The CLI, the MCP tools and the scheduler call the
services themselves and never come through here.
"""
from __future__ import annotations

import logging
import secrets
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from ..i18n import t

logger = logging.getLogger("emuwarez.background")

# What the work is given: `finish(result=...)` or `finish(error=...)`, to call right before it publishes its event, so
# whoever reads the run on that event finds it finished.
Finish = Callable[..., None]


class AlreadyRunning(Exception):
    """This key (or, in a one-at-a-time registry, another one) has a run that hasn't finished."""


class BackgroundRuns:
    def __init__(self, name: str, *, one_at_a_time: bool = False):
        self._name = name
        self._one_at_a_time = one_at_a_time
        self._runs: dict[Any, dict] = {}
        self._lock = threading.Lock()

    def start(self, key: Any, work: Callable[[Finish], None]) -> dict:
        """Run `work(finish)` in a thread and return its run. AlreadyRunning when it can't start yet."""
        run = {"id": secrets.token_hex(8), "running": True, "result": None, "error": None, "finished_at": None}
        with self._lock:
            previous = self._runs.get(key)
            if any(r["running"] for r in (self._runs.values() if self._one_at_a_time else [previous] if previous else [])):
                raise AlreadyRunning()
            self._runs[key] = run

        def finish(*, result: Optional[dict] = None, error: Optional[str] = None) -> None:
            with self._lock:
                if run["running"]:  # the first one counts
                    run.update(running=False, result=result, error=error,
                               finished_at=datetime.now(timezone.utc).isoformat())

        def _run() -> None:
            try:
                work(finish)
            except Exception:  # noqa: BLE001 - a run is never left as running
                logger.exception("Fallo inesperado en segundo plano (%s: %s)", self._name, key)
                finish(error=t("{que}: error inesperado (el detalle está en los logs)", que=t("Trabajo en segundo plano")))
            finally:
                finish(error=t("Terminó sin decir cómo: mira el registro."))

        started = dict(run)
        try:
            threading.Thread(target=_run, name=f"{self._name}-{key}", daemon=True).start()
        except Exception:
            with self._lock:
                if previous is None:
                    self._runs.pop(key, None)
                else:
                    self._runs[key] = previous
            raise
        return started

    def last(self, key: Any) -> Optional[dict]:
        with self._lock:
            run = self._runs.get(key)
            return dict(run) if run else None

    def running(self) -> frozenset:
        with self._lock:
            return frozenset(key for key, run in self._runs.items() if run["running"])
