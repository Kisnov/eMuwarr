"""La ÚNICA puerta a la tabla `settings`.

Las claves usan espacios de nombres con punto: tmdb.api_key, emu.api_key,
uploadrr.path… Los secretos se guardan con is_secret=1 y salen enmascarados en
las respuestas del API: primeros 4 + "…" + últimos 4, si pasan de 8 caracteres.

Vivía en `web/services/` hasta el 2026-08-01, y eso obligaba a los servicios a
importar hacia arriba, de la capa de dominio a la web (auditoría, hallazgo
6.1). Leer un ajuste es cosa del dominio; enmascarar un secreto para una
respuesta HTTP, de la web.

**Nadie consulta la tabla por su cuenta.** Había 14 `SELECT ... FROM settings`
repartidos que se saltaban el mapa de alias de claves antiguas, y de ahí salió
un fallo real: Diagnóstico decía "Secretos sin configurar" a quien las tenía
puestas, por preguntar por la grafía con guion bajo. Lo vigila
tests/test_una_sola_puerta_a_settings.py.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from ..database import CANONICAL_SETTING_ALIASES
from ..database import get_setting_canonical as _get_setting_canonical
from .ajustes_registro import AJUSTES, CLAVES_SECRETAS, a_texto, desde_texto
from .trackers import POR_DEFECTO, Tracker
from .trackers import obtener as obtener_tracker

# Las claves secretas que expone Configuración están en el registro
# (services/ajustes_registro.py). Lo que también es una clave aunque no salga
# allí: emu.endpoint_url (ya no se lee, pero una instalación antigua la guarda con la clave en la query), los alias antiguos con
# guion bajo de los secretos del registro y las API keys de los hosts de
# imágenes (una por host, imghost.key.<id>). widget.api_key_hash es el hash de la
# clave del widget de Homepage (services/widget.py): no se edita desde un PUT. ai.api_key is the AI provider's key,
# saved from its own card (services/ai_assistant.py).
_OTROS_SECRETOS: frozenset[str] = frozenset(
    ["emu.endpoint_url", "widget.api_key_hash", "ai.api_key"]
    + [CANONICAL_SETTING_ALIASES[k] for k in CLAVES_SECRETAS if k in CANONICAL_SETTING_ALIASES]
)
_PREFIJOS_SECRETOS: tuple[str, ...] = ("imghost.key.",)


def es_secreto(key: str) -> bool:
    """Si el ajuste guarda una clave. Lo usa también la copia de configuración
    (services/backup_service.py), que las deja vacías si no se piden."""
    return key in CLAVES_SECRETAS or key in _OTROS_SECRETOS or key.startswith(_PREFIJOS_SECRETOS)


def _is_secret(key: str) -> int:
    return 1 if es_secreto(key) else 0


def mask_secret(value: str) -> str:
    if len(value) <= 8:
        return "****"
    return value[:4] + "…" + value[-4:]


def get_setting_raw(conn: sqlite3.Connection, key: str, default: Optional[str] = None) -> Optional[str]:
    """Lee la clave TAL CUAL, sin resolver el alias antiguo con guion bajo.

    Se llama `_raw` a propósito: para casi todo lo que quieres es
    `get_setting_canonical`. Esta solo sirve cuando de verdad te interesa esa
    clave exacta y ninguna otra (por ejemplo al exportar la configuración). Se
    llamaba `get_setting` y elegirla mal era un descuido silencioso."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def read_settings(conn: sqlite3.Connection, keys: list[str]) -> dict[str, Optional[str]]:
    """Those exact keys (no legacy alias) in one statement, so they come from one snapshot: settings that only make
    sense together (an endpoint and its key) can't be read half before and half after another save."""
    found = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM settings WHERE key IN (SELECT value FROM json_each(?))", (json.dumps(keys),))}
    return {k: found.get(k) for k in keys}


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Upsert a setting. Does NOT commit."""
    conn.execute(
        """
        INSERT INTO settings (key, value, is_secret, updated_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            is_secret = excluded.is_secret,
            updated_at = CURRENT_TIMESTAMP
        """,
        (key, value, _is_secret(key)),
    )


def delete_setting(conn: sqlite3.Connection, key: str) -> None:
    """Remove that exact key. Does NOT commit."""
    conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def get_setting_canonical(conn: sqlite3.Connection, key: str, default: Optional[str] = None) -> Optional[str]:
    """Read `key` (a canonical dotted key), falling back to its legacy
    underscore alias when unset. Dotted always wins. See
    database.CANONICAL_SETTING_ALIASES for the alias table."""
    return _get_setting_canonical(conn, key, default)


def ajuste_de_tracker(conn: sqlite3.Connection, nombre: str, tracker: str = POR_DEFECTO,
                      default: Optional[str] = None) -> Optional[str]:
    """El ajuste `nombre` (`api_key`, `username`…) de un tracker; el de eMuwarez es `emu.<nombre>`. Las credenciales
    de un tracker se leen siempre por aquí, no con la clave escrita a mano (test_ajustes_de_tracker.py): así el
    segundo adaptador solo tiene que dar su prefijo. The key of a paused or closed tracker reads as missing, so nothing can talk
    to it: the saved one stays (`saved_tracker_key`)."""
    chosen = obtener_tracker(tracker)
    if nombre == "api_key" and (chosen.closed or is_paused(conn, chosen)):
        return default
    return get_setting_canonical(conn, chosen.clave(nombre), default)


def is_paused(conn: sqlite3.Connection, tracker: Tracker) -> bool:
    """«Pausar» in Configuración: the tracker keeps its key and its data, but is neither read nor uploaded to.
    A closed one is not waiting to be resumed, whatever its switch says."""
    return not tracker.closed and get_setting_canonical(conn, tracker.clave("paused")) == "true"


def set_paused(conn: sqlite3.Connection, tracker: Tracker, paused: bool) -> None:
    set_setting(conn, tracker.clave("paused"), "true" if paused else "")


def saved_tracker_key(conn: sqlite3.Connection, tracker: Tracker) -> str:
    """The tracker's saved API key, paused, closed or not: to say whether there is one, never to call the tracker."""
    return (get_setting_canonical(conn, tracker.clave("api_key")) or "").strip()


def tracker_key_removed(conn: sqlite3.Connection, tracker: Tracker) -> bool:
    """Whether the key was taken out in Configuración («Quitar» leaves its row empty), unlike one never set there."""
    return get_setting_raw(conn, tracker.clave("api_key")) is not None and not saved_tracker_key(conn, tracker)


def key_withheld(conn: sqlite3.Connection, tracker: Tracker) -> bool:
    """Paused, closed, or its key removed: Uploadrr must not use one its own config.yaml may still have."""
    return tracker.closed or is_paused(conn, tracker) or tracker_key_removed(conn, tracker)


def begin_write_if_same(conn: sqlite3.Connection, name: str, seen: str) -> bool:
    """Takes the write lock and says whether the setting `name` (as in leer_ajuste) is still `seen`, read before some
    slow work: from here until the commit no other save can change it."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    return (leer_ajuste(conn, name) or "") == seen


def set_setting_canonical(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Write a setting using its canonical dotted key only. Never writes the
    legacy underscore alias — new writes should only ever produce one key."""
    set_setting(conn, key, value)


def clear_setting(conn: sqlite3.Connection, key: str) -> None:
    """Empties a setting for good («Quitar»). Reading an empty one falls back to its legacy underscore alias, so an
    installation that still has that row would get the removed value back: it is emptied too."""
    set_setting(conn, key, "")
    alias = CANONICAL_SETTING_ALIASES.get(key)
    if alias and get_setting_raw(conn, alias):
        set_setting(conn, alias, "")


def get_configured(conn: sqlite3.Connection, key: str) -> bool:
    """Return True if key (or its legacy underscore alias) has a non-empty value."""
    v = _get_setting_canonical(conn, key)
    return bool(v and v.strip())


def all_settings(conn: sqlite3.Connection, *, strict: bool = False) -> dict[str, Optional[str]]:
    """Toda la tabla, clave -> valor. Para exportar la configuración, que es
    el único caso donde interesa el contenido entero y literal: sin resolver
    alias, sin enmascarar. With `strict`, a failed read raises instead of
    giving {}: whoever scrubs secrets with it must fail closed."""
    try:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    except Exception:
        if strict:
            raise
        return {}


def setting_exists(conn: sqlite3.Connection, key: str) -> bool:
    """Si la clave EXACTA está en la tabla. No mira el alias antiguo: quien
    pregunta esto está decidiendo entre INSERT y UPDATE, no leyendo un valor."""
    return conn.execute("SELECT 1 FROM settings WHERE key = ?", (key,)).fetchone() is not None


def leer_ajuste(conn: sqlite3.Connection, campo: str) -> Any:
    """El valor de un ajuste del registro, ya convertido y con su valor por
    defecto. `campo` es su nombre en el API (ajustes_registro.AJUSTES)."""
    ajuste = AJUSTES[campo]
    return desde_texto(ajuste, _get_setting_canonical(conn, ajuste.clave))


def escribir_ajuste(conn: sqlite3.Connection, campo: str, valor: Any) -> None:
    """Guarda un valor ya validado (ajustes_registro.error_de). Does NOT commit."""
    ajuste = AJUSTES[campo]
    set_setting(conn, ajuste.clave, a_texto(ajuste, valor))


def estado_secreto(conn: sqlite3.Connection, campo: str) -> tuple[bool, Optional[str]]:
    """Si un secreto del registro está puesto, y enmascarado si lo está."""
    value = _get_setting_canonical(conn, AJUSTES[campo].clave)
    if value and value.strip():
        return True, mask_secret(value)
    return False, None
