"""Anónimo y Personal release de una subida.

En Configuración, cada grupo de subida (el tag tras el último «-» del nombre) se puede marcar como Personal release,
como anónimo o las dos cosas. Una subida con ese grupo lleva la marca sin que nadie la toque: también las de un lote o
las automáticas. En el Resumen del asistente las dos casillas salen con lo que diga el grupo y se pueden cambiar
para esa subida; lo elegido a mano se guarda en el trabajo (`upload_jobs.anonimo` / `personal_release`, NULL = lo
que diga el grupo) y gana a la regla.

Llega a Uploadrr como `-a` / `-pr` (uploadrr_contract.build_uploadrr_emu_command), que el tracker UNIT3D manda
como `anonymous` / `personal_release`.

Ajustes (JSON con la lista de grupos):
- upload.tags_personal_release
- upload.tags_anonimos

Son los de eMuwarez. Otro tracker tiene los suyos (`<prefijo>.tags_personal_release` / `<prefijo>.tags_anonimos`, por
`ajuste_de_tracker`); sin guardar, sigue los de eMuwarez.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Iterable, Optional

from .settings import ajuste_de_tracker, get_setting_canonical, set_setting
from .trackers import EMU, POR_DEFECTO, obtener

PERSONAL_RELEASE_KEY = "upload.tags_personal_release"
ANONYMOUS_KEY = "upload.tags_anonimos"


def _read_list(conn: sqlite3.Connection, key: str, tracker: str = POR_DEFECTO) -> list[str]:
    own = None if tracker == EMU.id else ajuste_de_tracker(conn, key.removeprefix("upload."), tracker)
    try:
        value = json.loads(own or get_setting_canonical(conn, key) or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return clean_groups(value)


def clean_groups(groups: Iterable) -> list[str]:
    """Sin vacíos ni repetidos (sin distinguir mayúsculas), en el orden dado."""
    seen: set[str] = set()
    output: list[str] = []
    for g in groups or []:
        text = str(g or "").strip()
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            output.append(text)
    return output


def personal_release_groups(conn: sqlite3.Connection, tracker: str = POR_DEFECTO) -> list[str]:
    return _read_list(conn, PERSONAL_RELEASE_KEY, tracker)


def anonymous_groups(conn: sqlite3.Connection, tracker: str = POR_DEFECTO) -> list[str]:
    return _read_list(conn, ANONYMOUS_KEY, tracker)


def own_tags(conn: sqlite3.Connection, tracker: str) -> Optional[dict[str, list[str]]]:
    """Las marcas guardadas de otro tracker, o None si sigue las de eMuwarez."""
    if ajuste_de_tracker(conn, "tags_anonimos", tracker) is None:
        return None
    return {"personal_release": personal_release_groups(conn, tracker), "anonimos": anonymous_groups(conn, tracker)}


def save_groups(
    conn: sqlite3.Connection, *, personal_release: Optional[Iterable] = None, anon_groups: Optional[Iterable] = None,
) -> None:
    """None deja la lista como está."""
    if personal_release is not None:
        set_setting(conn, PERSONAL_RELEASE_KEY, json.dumps(clean_groups(personal_release), ensure_ascii=False))
    if anon_groups is not None:
        set_setting(conn, ANONYMOUS_KEY, json.dumps(clean_groups(anon_groups), ensure_ascii=False))


def save_own_tags(conn: sqlite3.Connection, tracker: str, tags: Optional[dict]) -> None:
    """Las marcas de otro tracker; None vuelve a las de eMuwarez."""
    t = obtener(tracker)
    for name in ("personal_release", "anonimos"):
        value = "" if tags is None else json.dumps(clean_groups(tags.get(name)), ensure_ascii=False)
        set_setting(conn, t.clave(f"tags_{name}"), value)


def _in(group: Optional[str], group_list: list[str]) -> bool:
    text = (group or "").strip().casefold()
    return bool(text) and any(text == g.casefold() for g in group_list)


def upload_options(
    conn: sqlite3.Connection, group: Optional[str], *, tracker: str = POR_DEFECTO,
    anonimo: Optional[bool] = None, personal_release: Optional[bool] = None,
) -> dict[str, bool]:
    """{"anon", "personal_release"} de una subida a `tracker` con el grupo `grupo`. `anonimo` / `personal_release`
    son lo elegido a mano en el asistente (None: lo que diga el grupo en ese tracker)."""
    return {
        "anon": bool(anonimo) if anonimo is not None else _in(group, anonymous_groups(conn, tracker)),
        "personal_release": (bool(personal_release) if personal_release is not None
                             else _in(group, personal_release_groups(conn, tracker))),
    }


__all__ = [
    "PERSONAL_RELEASE_KEY", "ANONYMOUS_KEY", "clean_groups", "personal_release_groups", "anonymous_groups",
    "own_tags", "save_groups", "save_own_tags", "upload_options",
]
