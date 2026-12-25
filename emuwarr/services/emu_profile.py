"""Tu cuenta de eMuwarez, para el Panel y la barra superior, y la de cada otro tracker con clave, para el Panel.

Sale de GET /api/user y se guarda una hora: la clave la comparten Sonarr,
Radarr, qui, autobrr y las subidas, con 30 llamadas por minuto entre todos.
Mensajes y notificaciones no están en la API (solo en la web, con sesión), así
que de ellos la interfaz solo pone el enlace.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from ..database import get_json_state, set_json_state
from ..integrations.base import IntegrationError, texto_de_error
from ..integrations.emu import clave_rechazada, emu_get_user
from .account_alerts import notify_changes
from .profile_history import _int, _number, save_snapshot
from .settings import set_setting
from .trackers import EMU, TRACKERS, Tracker, principal, tiene_clave
from .settings import ajuste_de_tracker

logger = logging.getLogger(__name__)

PROFILE_STATE_KEY = "emu.perfil"  # eMuwarez's; another tracker's is `<id>.perfil`
TTL = timedelta(hours=1)
# «Actualizar» a mano, como mucho una vez por minuto, igual que «Probar conexión».
REFRESH_WAIT = timedelta(minutes=1)
FIELDS = ("username", "group", "uploaded", "downloaded", "ratio", "buffer",
          "seeding", "leeching", "seedbonus", "hit_and_runs")

# Con el Panel abierto en varias pestañas, solo una va a cada tracker: las demás esperan como mucho ESPERA_A_OTRA y se
# llevan lo que guarde (o lo último guardado). The lock only guards the decision and `_EN_CURSO`, never the tracker
# call: a read stuck on DNS or on the limiter must not hold every Panel request behind it.
_FETCHING = threading.Lock()
_EN_CURSO: dict[tuple[str, str], threading.Event] = {}  # (tracker id, key fingerprint) -> the read in flight
ESPERA_A_OTRA = 5  # seconds; for a whole profiles() call, not for each tracker


def profiles(conn: sqlite3.Connection, *, refresh: bool = False, cached_only: bool = False) -> dict[str, Any]:
    """El perfil de eMuwarez con los de los demás trackers con clave en `otros`, de uno en uno. Waiting for other tabs'
    reads shares one ESPERA_A_OTRA for the whole call: with several stuck, the Panel still answers within it."""
    limite = time.monotonic() + ESPERA_A_OTRA
    emu = get_profile(conn, refresh=refresh, cached_only=cached_only, limite=limite)
    return {**emu, "principal": principal(conn).id, "otros": [get_profile(conn, refresh=refresh, tracker=t, cached_only=cached_only, limite=limite)
                             for t in TRACKERS.values() if t is not EMU and tiene_clave(conn, t)]}


def get_profile(conn: sqlite3.Connection, *, refresh: bool = False, tracker: Tracker = EMU,
                cached_only: bool = False, limite: Optional[float] = None) -> dict[str, Any]:
    """El perfil guardado de `tracker`; antes lo vuelve a pedir si el último intento tiene más de una hora
    (o de un minuto, con `actualizar`). Un fallo se guarda en `error` junto al último perfil bueno. A key the tracker
    rejected is only tried again with `refresh` («Actualizar»), not every hour. With `cached_only` it only reads
    what is saved: no tracker call, no write (the MCP tools, which must not change anything). While another request
    reads the same tracker it waits ESPERA_A_OTRA at most, or until `limite` (a `time.monotonic()` value) if sooner."""
    key = (ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip()
    saved: dict[str, Any] = {}
    if key and cached_only:
        saved = get_json_state(conn, f"{tracker.id}.perfil") or {}
        if saved.get("huella") != _fingerprint(key):
            saved = {}
    elif key:
        mia = otra = None
        lectura = (tracker.id, _fingerprint(key))  # a read with a key replaced since is no use to this one
        with _FETCHING:
            saved = get_json_state(conn, f"{tracker.id}.perfil") or {}
            if saved.get("huella") != _fingerprint(key):
                if saved.get("huella"):
                    # El usuario de Ajustes era el de la clave anterior: se vacía y lo rellena la nueva cuenta.
                    set_setting(conn, tracker.clave("username"), "")
                    conn.commit()  # antes de pedir el perfil: la escritura no espera a la red
                saved = {}  # it was for another key: fetch it now with the new one
            rejected = clave_rechazada(key, tracker.uploadrr)
            # Rejected in some other call (a sync, a search): read once now, so that the profile says it too. If that
            # read fails for another reason (the tracker is down), it is tried again at the usual hour, not every minute.
            unsaid = rejected and not saved.get("rechazada")
            soon = refresh or (unsaid and not saved.get("rechazo_consultado"))
            if _expired(saved, REFRESH_WAIT if soon else TTL) and (refresh or unsaid or not rejected):
                otra = _EN_CURSO.get(lectura)
                if otra is None:
                    mia = _EN_CURSO[lectura] = threading.Event()
        if otra is not None:
            espera = ESPERA_A_OTRA if limite is None else min(ESPERA_A_OTRA, limite - time.monotonic())
            if espera > 0:
                otra.wait(espera)
            saved = get_json_state(conn, f"{tracker.id}.perfil") or {}
            if saved.get("huella") != _fingerprint(key):
                saved = {}
        elif mia is not None:
            try:
                saved = _fetch(conn, key, saved, tracker, rejected=rejected)
            finally:
                with _FETCHING:
                    _EN_CURSO.pop(lectura, None)
                mia.set()
            if not saved:  # the key changed during the read: the new one's profile, or none if it was removed
                return get_profile(conn, refresh=refresh, tracker=tracker, limite=limite)
    shown = _shown(saved.get("perfil") or {})
    return {
        "configured": bool(key),
        "tracker": tracker.id,
        "nombre": tracker.nombre,
        "url": tracker.url,
        **shown,
        # Sin perfil todavía, el usuario de Ajustes basta para los enlaces. Without a key there is no account to show.
        "username": (shown["username"] or ajuste_de_tracker(conn, "username", tracker.id) or None) if key else None,
        "updated_at": saved.get("leido_at"),
        "error": saved.get("error"),
    }


_SIZE_FIELDS = ("uploaded", "downloaded", "buffer")
_INT_FIELDS = ("seeding", "leeching", "hit_and_runs")
_UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")


def _size_text(value: Any) -> Optional[str]:
    """A size as UNIT3D writes it («1.2 TiB»). A tracker on a newer UNIT3D sends bytes as a number: it is written the
    same way, so the Panel and the account alerts (`bytes_from_text`) read both alike."""
    if isinstance(value, str):
        return value
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value != value:
        return None
    n, unit = float(value), 0
    while abs(n) >= 1024 and unit < len(_UNITS) - 1:
        n /= 1024
        unit += 1
    return f"{n:.2f} {_UNITS[unit]}"


def _group_name(value: Any) -> Optional[str]:
    """The group's name: a string, or the `name` of the object a fork may send instead."""
    if isinstance(value, dict):
        value = value.get("name")
    return str(value) if value not in (None, "") and not isinstance(value, (dict, list)) else None


def _shown(profile: dict[str, Any]) -> dict[str, Any]:
    """The saved profile with each field in the type the Panel expects, whatever the tracker sent: every UNIT3D
    version and fork writes /api/user a bit differently (sizes and the ratio as numbers, the bonus with thousands
    separators), and one odd value must not turn the whole Panel card into a 500."""
    shown: dict[str, Any] = {}
    for field in FIELDS:
        value = profile.get(field)
        if field in _SIZE_FIELDS:
            shown[field] = _size_text(value)
        elif field in _INT_FIELDS:
            shown[field] = None if value is None else _int(value)
        elif field == "seedbonus":
            shown[field] = None if value is None else _number(value)
        elif field == "group":
            shown[field] = _group_name(value)
        elif field == "ratio" and isinstance(value, (int, float)) and not isinstance(value, bool):
            # Not rounded: 0.999 must stay below 1 for the ratio warning. A number parsed from JSON prints as written.
            shown[field] = str(value)
        else:  # username, ratio as text («∞» included)
            shown[field] = None if value is None or isinstance(value, (dict, list)) else str(value)
    return shown


def _expired(saved: dict[str, Any], ttl: timedelta) -> bool:
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(saved["intento_at"]) >= ttl
    except (KeyError, TypeError, ValueError):
        return True


def _fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _fetch(conn: sqlite3.Connection, key: str, saved: dict[str, Any], tracker: Tracker, *,
           rejected: bool) -> dict[str, Any]:
    """Read the profile and save it. Nothing is saved (and {} returned) if the key was changed during the read: it would
    bring back the account of the old key, its username in Ajustes included."""
    new = {**saved, "intento_at": datetime.now(timezone.utc).isoformat(), "huella": _fingerprint(key),
           "rechazada": False, "rechazo_consultado": False}
    changes = data = None
    try:
        data = emu_get_user(key, tracker.url, tracker=tracker.uploadrr, nombre=tracker.nombre)
        # The group is saved by name everywhere (history, account alerts), whatever shape the tracker sent.
        data = {**data, "group": _group_name(data.get("group"))}
    except IntegrationError as exc:
        logger.warning("No se pudo leer el perfil de %s: %s", tracker.nombre, texto_de_error(exc))
        new["error"] = texto_de_error(exc)
        new["rechazada"] = exc.status == 401
        new["rechazo_consultado"] = rejected
    if not conn.in_transaction:  # the key can't change between this check and the commit
        conn.execute("BEGIN IMMEDIATE")
    if (ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip() != key:
        conn.rollback()
        return {}
    if data is not None:
        new.update(perfil={field: data.get(field) for field in FIELDS}, leido_at=new["intento_at"], error=None)
        # «Mis peticiones» y «Tus subidas» cuentan por este nombre: si no está en Ajustes, se pone el de la cuenta. El de
        # los otros no se edita en Ajustes: sigue siempre a su clave.
        if tracker is not EMU or not ajuste_de_tracker(conn, "username", tracker.id):
            set_setting(conn, tracker.clave("username"), str(data["username"]))
        save_snapshot(conn, data, tracker=tracker)
        # Los avisos de la cuenta son los de eMuwarez.
        before = saved.get("perfil")
        if before:  # a profile cached before the group was saved by name must not look like a group change
            before = {**before, "group": _group_name(before.get("group"))}
        changes = (before, new["perfil"]) if tracker is EMU else None
    set_json_state(conn, f"{tracker.id}.perfil", new)
    conn.commit()
    # Después del commit: cada aviso confirma el suyo, y Discord/Telegram no se esperan con la transacción abierta.
    if changes:
        notify_changes(conn, *changes)
    return new
