"""Wait for an upload's execution thread instead of sleeping a guessed time for its `finally`."""
from __future__ import annotations

import threading

from emuwarez_uploadrr.services.upload_execution.ejecucion import UPLOAD_THREAD_PREFIX


def hilos_de_subida(job_id: int | None = None) -> list[threading.Thread]:
    nombre = f"{UPLOAD_THREAD_PREFIX}{job_id}" if job_id is not None else None
    return [h for h in threading.enumerate()
            if h.name == nombre or (nombre is None and h.name.startswith(UPLOAD_THREAD_PREFIX))]


def esperar_hilo_de_subida(job_id: int, plazo: float = 15.0) -> None:
    """The job is already terminal: its thread still restores the config, writes logs and notices. Join it."""
    for hilo in hilos_de_subida(job_id):
        hilo.join(plazo)
        assert not hilo.is_alive(), f"el hilo de la subida {job_id} no terminó"
