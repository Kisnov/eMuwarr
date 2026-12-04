"""Si TMDb responde, para «Necesita atención» del Panel.

Uploadrr necesita TMDb para subir: con la clave caducada el Panel decía «Todo en orden» y la subida fallaba
después. Se prueba como mucho una vez por hora, como el perfil de eMuwarez (services/emu_profile.py), y al cambiar la
clave en la siguiente carga del Panel.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from ..database import get_json_state, get_setting_canonical, set_json_state
from ..i18n import language
from .integration_tests import test_tmdb_connection

STATE_KEY = "tmdb.salud"
TTL = timedelta(hours=1)

# Con el Panel abierto en varias pestañas, solo una prueba TMDb: las demás esperan y se llevan lo que guarde.
_PROBING = threading.Lock()


def tmdb_error(conn: sqlite3.Connection) -> str | None:
    """El fallo de la última prueba de TMDb, o None si respondió."""
    # The saved message is in the language it was probed in, so a language change probes again.
    key = (get_setting_canonical(conn, "tmdb.api_key") or "").strip()
    fingerprint = hashlib.sha256(f"{language()}:{key}".encode()).hexdigest()
    with _PROBING:
        saved = get_json_state(conn, STATE_KEY) or {}
        if saved.get("huella") != fingerprint or _expired(saved):
            r = test_tmdb_connection(conn=conn)
            saved = {"huella": fingerprint, "probado_at": datetime.now(timezone.utc).isoformat(),
                     "error": None if r["ok"] else r["message"]}
            set_json_state(conn, STATE_KEY, saved)
            conn.commit()
    return saved["error"]


def _expired(saved: dict) -> bool:
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(saved["probado_at"]) >= TTL
    except (KeyError, TypeError, ValueError):
        return True
