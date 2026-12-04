"""La cuenta de fallos pasajeros: TMDb que no contesta, la herramienta de Source que deja un análisis a medias.

Quien guarda un resultado para no volver a calcularlo (el plan de un pack, services/season_pack.py) mira la cuenta antes
y después: si ha subido, lo calculado salió sin algo que la próxima vez puede estar, y no se guarda. Es una sola cuenta
para todo el proceso, así que un fallo de otra petición también cuenta: como mucho se calcula una vez de más.
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_count = 0


def record() -> None:
    global _count
    with _lock:
        _count += 1


def count() -> int:
    with _lock:
        return _count
