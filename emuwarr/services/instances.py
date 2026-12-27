"""Instance management for Radarr/Sonarr."""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from ..database import borrar_biblioteca
from ..i18n import N_, t
from ..integrations import radarr, sonarr
from ..integrations.base import (
    ERROR_URL_CON_CREDENCIALES, ERROR_URL_CON_PARAMETROS, IntegrationError, has_query_or_fragment, lleva_credenciales,
    normalize_base_url, texto_de_error, url_ilegible,
)
from ..models import InstanceConfig, InstanceType

logger = logging.getLogger(__name__)

_VALID_INSTANCE_TYPES = (InstanceType.RADARR.value, InstanceType.SONARR.value, InstanceType.CARPETA.value)


ERROR_URL_NO_VALIDA = N_("La URL debe empezar por http:// o https:// e incluir un host válido")


def _destino(instance_type: str, url: str, conn=None) -> str:
    """La URL de Radarr/Sonarr, o la ruta de una carpeta manual (sin http:// delante)."""
    if instance_type == InstanceType.CARPETA.value:
        from .library.carpeta import ruta_de_carpeta
        return ruta_de_carpeta(url, conn)
    if (url or "").strip().startswith("/"):
        raise ValueError(t(ERROR_URL_NO_VALIDA))
    return normalize_base_url(url)


def _url_nueva_valida(escrita: str, normalizada: str) -> None:
    """ValueError if a new Radarr/Sonarr URL carries `user:password@`, a query or a fragment, or has an unreadable host
    part, either as typed or as stored (normalize_base_url only adds `http://` when it doesn't start with http(s)://)."""
    if lleva_credenciales(escrita) or lleva_credenciales(normalizada):
        raise ValueError(t(ERROR_URL_CON_CREDENCIALES))
    if has_query_or_fragment(escrita):
        raise ValueError(t(ERROR_URL_CON_PARAMETROS))
    if url_ilegible(escrita) or url_ilegible(normalizada):
        raise ValueError(t(ERROR_URL_NO_VALIDA))


def add_instance(
    conn: sqlite3.Connection,
    instance_type: str,
    name: str,
    url: str,
    api_key: str,
    enabled: bool = True,
    *,
    test_connection: bool = False,
) -> int:
    """Instance names are globally unique (not just per type, see the
    _migrate_instances_unique_name migration) — a name already in use by
    *any* instance, regardless of type, is now a real rejection (400),
    not a silent upsert. The old ON CONFLICT(type, name) DO UPDATE
    behavior predates that constraint and would silently overwrite an
    unrelated instance's URL/key if two different types shared a name.

    When ``test_connection`` is set (the web create flow does), the *arr
    connection is verified *after* the cheap type/name/URL validation but
    *before* the insert — so a duplicate name still reports the name error
    (not a connection error), and a well-formed but unreachable/unauthorized
    instance is never persisted."""
    instance_type = instance_type.lower().strip()
    if instance_type not in _VALID_INSTANCE_TYPES:
        raise ValueError(t("Tipo de instancia inválido. Usa radarr, sonarr o carpeta."))
    name = name.strip()
    existing = conn.execute("SELECT id FROM instances WHERE name = ?", (name,)).fetchone()
    if existing:
        raise ValueError(t("Ya existe una instancia con el nombre '{name}'.", name=name))
    escrita, url = url, _destino(instance_type, url, conn)
    # Stored and shown verbatim (the instance list, Settings): no `user:password@` in a new one. Checked as typed too:
    # `ftp://u:p@host` comes out of _destino as `http://ftp://u:p@host`, whose host part is `ftp:`.
    if instance_type != InstanceType.CARPETA.value:
        _url_nueva_valida(escrita, url)
    if test_connection:
        result = test_connection_params(instance_type, url, api_key, name)
        if not result.get("ok"):
            raise ValueError(t("No se pudo conectar con la instancia {tipo}: {error}",
                               tipo=instance_type, error=result.get("error") or t("error desconocido")))
    cur = conn.execute(
        """
        INSERT INTO instances(type, name, url, api_key, enabled)
        VALUES (?, ?, ?, ?, ?)
        """,
        (instance_type, name, url, api_key.strip(), 1 if enabled else 0),
    )
    conn.commit()
    return int(cur.lastrowid)


class _MovedMeanwhile(Exception):
    """update_instance: the folder moved between the list of its new path and the locked write."""


def update_instance(
    conn: sqlite3.Connection,
    instance_id: int,
    *,
    url: Optional[str] = None,
    api_key: Optional[str] = None,
    name: Optional[str] = None,
    enabled: Optional[bool] = None,
    is_4k: Optional[bool] = None,
    is_anime: Optional[bool] = None,
    seen_url: Optional[str] = None,
    _retries: int = 2,
) -> bool:
    """`seen_url`: a Radarr/Sonarr's URL as it was when the edit was checked (clave_para_el_destino), if that was before
    this call. ValueError if another edit has changed it since."""
    sets = []
    params = []
    present = moved_to = None
    actual = None
    if url is not None:
        actual = get_instance(conn, instance_id)
        sets.append("url = ?")
        # The edit form sends the saved path even for a rename or a pause. Neither needs disk access.
        unchanged_folder = actual is not None and actual.type == InstanceType.CARPETA.value and url == actual.url
        params.append(actual.url if unchanged_folder else _destino(actual.type if actual else "", url, conn))
        # One saved by an earlier version with `user:password@` still saves unchanged (the edit form sends it back).
        if actual is not None and actual.type != InstanceType.CARPETA.value and params[-1] != actual.url:
            _url_nueva_valida(url, params[-1])
        if actual is not None and actual.type == InstanceType.CARPETA.value and params[-1] != actual.url:
            from .intake_folder import root_identity, snapshot
            # Read before the transaction (it walks the disk), and only when the path changes: a pause or a rename
            # never waits on the disk. Whether intake is on is read only under its lock (it can be turned on meanwhile),
            # so any folder that moves is listed. An unreadable new path leaves no list (snapshot gives None).
            moved_to = root_identity(params[-1])   # before the list: a mount after it is told apart
            present = snapshot(params[-1])
    if api_key is not None:
        sets.append("api_key = ?")
        params.append(api_key.strip())
    if name is not None:
        name = name.strip()
        conflict = conn.execute(
            "SELECT id FROM instances WHERE name = ? AND id != ?", (name, instance_id)
        ).fetchone()
        if conflict:
            raise ValueError(t("Ya existe una instancia con el nombre '{name}'.", name=name))
        sets.append("name = ?")
        params.append(name)
    if enabled is not None:
        sets.append("enabled = ?")
        params.append(1 if enabled else 0)
    if is_4k is not None:
        sets.append("is_4k = ?")
        params.append(1 if is_4k else 0)
    if is_anime is not None:
        sets.append("is_anime = ?")
        params.append(1 if is_anime else 0)
    if not sets:
        return False
    sets.append("updated_at = CURRENT_TIMESTAMP")
    params.append(instance_id)
    from .intake_folder import rules_guard
    dropped: list[int] = []
    # A new path rewrites the intake rules, and switching the folder off must stop a check about to queue one of its
    # files: their lock is taken before the database's (the order every intake writer follows) and held until the
    # commit, so a rules save can't read them in between and undo the move, and a check sees the switch or holds it.
    try:
        with rules_guard(url is not None or enabled is not None):
            began = not conn.in_transaction
            if began:
                # The write lock first, then the read: another edit can't commit between what we read as «before» and
                # our UPDATE, so a change of server is always seen and the note of the old one dropped.
                conn.execute("BEGIN IMMEDIATE")
            before_row = conn.execute("SELECT type, url, api_key, enabled FROM instances WHERE id = ?", (instance_id,)).fetchone()
            before = (before_row["url"], before_row["api_key"]) if before_row is not None else None
            if (began and _retries > 0 and actual is not None and actual.type == InstanceType.CARPETA.value
                    and before is not None and before[0] != actual.url):
                # Another edit moved it after the list above was taken (or decided not to take one): read it again.
                conn.rollback()
                raise _MovedMeanwhile()
            seen = seen_url if seen_url is not None else actual.url if actual is not None else None
            if ((url is not None or api_key is not None) and seen is not None and before is not None
                    and before_row["type"] != InstanceType.CARPETA.value and before[0] != seen):
                # Everything was decided for the old URL (kept as it is, or whose key stays): writing it now would bring
                # it back, or join it to the key of the new one.
                if began:
                    conn.rollback()
                raise ValueError(t("Otro cambio ha guardado otra URL mientras tanto: no se ha cambiado nada. Vuelve a "
                                   "abrir la instancia."))
            if (enabled and before_row is not None and not before_row["enabled"]
                    and before_row["type"] == InstanceType.CARPETA.value):
                try:
                    _destino(before_row["type"], url if url is not None else before_row["url"], conn)
                except ValueError:
                    if began:
                        conn.rollback()
                    raise
            cur = conn.execute(
                f"UPDATE instances SET {', '.join(sets)} WHERE id = ?",
                params,
            )
            if cur.rowcount and (url is not None or api_key is not None):
                actual_row = conn.execute("SELECT url, api_key FROM instances WHERE id = ?", (instance_id,)).fetchone()
                if before is not None and actual_row is not None and (actual_row["url"], actual_row["api_key"]) != before:
                    forget_instance_sync(conn, instance_id)
                    if actual_row["url"] != before[0]:
                        from .intake_folder import cancel_on_move, folder_moved
                        dropped = cancel_on_move(conn, instance_id)   # its queued «Subir sola» jobs don't follow it
                        folder_moved(conn, instance_id, present, moved_to)   # what the new folder already holds isn't new
            if name is not None:
                # La biblioteca guarda el nombre de la instancia en cada ficha; si no, hasta la próxima sincronización
                # (días, con la instancia apagada) la interfaz sigue enseñando el viejo.
                conn.execute("UPDATE library_items SET instance_name = ? WHERE instance_id = ?", (name, instance_id))
            conn.commit()
    except _MovedMeanwhile:
        return update_instance(conn, instance_id, url=url, api_key=api_key, name=name, enabled=enabled,
                               is_4k=is_4k, is_anime=is_anime, seen_url=seen_url, _retries=_retries - 1)
    if dropped:
        from .intake_folder import after_move_cancelled
        moved = get_instance(conn, instance_id)
        after_move_cancelled(conn, moved.name if moved else str(instance_id), dropped)
    return cur.rowcount > 0


AVISO_SIN_RESPUESTA = N_(
    "Guardado, pero la instancia no responde: no se ha podido comprobar que sea el mismo servidor. "
    "Si apunta a otro, sincronizar mezclará elementos."
)


CLAVE_DE_OTRA_URL = N_("Escribe la API key: la guardada es de otra URL")


def clave_para_el_destino(instance: InstanceConfig, *, url: Optional[str], api_key: Optional[str]) -> None:
    """Raises ValueError when a Radarr/Sonarr edit points the instance at another URL without a new API key: the
    stored key only goes to the server it was typed for (the edit form always sends the URL, so they are compared
    normalised). A folder has no key."""
    if url is None or (api_key or "").strip() or instance.type == InstanceType.CARPETA.value:
        return
    if _destino(instance.type, url) != instance.url:
        raise ValueError(t(CLAVE_DE_OTRA_URL))


def aviso_si_cambia_el_destino(instance: InstanceConfig, *, url: Optional[str], api_key: Optional[str]) -> Optional[str]:
    """Con otra URL o clave, prueba la nueva: si no responde devuelve el aviso (se guarda igual, hay instancias apagadas
    días). Las fichas se casan por su id de Radarr/Sonarr, así que si apunta a otro servidor la sincronización las mezcla."""
    if instance.type == InstanceType.CARPETA.value and (url is None or url == instance.url):
        return None
    nueva_url = _destino(instance.type, url) if url is not None else instance.url
    # The stored key never goes to another URL (`clave_para_el_destino` refuses that edit first).
    nueva_clave = api_key.strip() if api_key is not None else (instance.api_key if nueva_url == instance.url else "")
    if (nueva_url, nueva_clave) == (instance.url, instance.api_key):
        return None
    if instance.type == InstanceType.CARPETA.value:
        # Otra carpeta: el siguiente escaneo quita lo que no esté en ella.
        prueba = test_connection_params(instance.type, nueva_url, "")
        return None if prueba.get("ok") else t("Guardada, pero {error}", error=prueba.get("error"))
    if test_connection_params(instance.type, nueva_url, nueva_clave, instance.name).get("ok"):
        return None
    return t(AVISO_SIN_RESPUESTA)


def remove_instance(conn: sqlite3.Connection, instance_id: int) -> bool:
    """Borra la instancia con lo que se sincronizó de ella: ninguna sincronización lo iba a quitar después. Nunca a la
    vez que una sincronización de biblioteca (lanza SyncAlreadyRunning): la que fuera por ella volvería a escribirlo."""
    from .library import _sin_sincronizar, volver_a_cruzar_peticiones
    from .intake_folder import rules_guard
    from .intake_folder import after_move_cancelled, cancel_on_move
    instance = get_instance(conn, instance_id)
    with _sin_sincronizar(), rules_guard():
        # Its intake folder's waiting «Subir sola» jobs go with it (in this commit); the user's own jobs stay.
        dropped = cancel_on_move(conn, instance_id)
        _, peticiones = borrar_biblioteca(conn, "instance_id = ?", (instance_id,))
        cur = conn.execute("DELETE FROM instances WHERE id = ?", (instance_id,))
        conn.execute("DELETE FROM app_state WHERE key = ?", (_last_sync_key(instance_id),))
        from .library.carpeta import RETENIDOS
        conn.execute("DELETE FROM app_state WHERE key = ?", (RETENIDOS.format(instance_id),))
        from .intake_folder import forget_rules
        forget_rules(conn, instance_id)
        conn.commit()
    if dropped:
        after_move_cancelled(conn, instance.name if instance else str(instance_id), dropped)
    volver_a_cruzar_peticiones(conn, peticiones)
    return cur.rowcount > 0


def get_instance(conn: sqlite3.Connection, instance_id: int) -> Optional[InstanceConfig]:
    row = conn.execute("SELECT * FROM instances WHERE id = ?", (instance_id,)).fetchone()
    return row_to_instance(row) if row else None


def list_instances(conn: sqlite3.Connection, enabled_only: bool = False, *, solo_arr: bool = False) -> list[InstanceConfig]:
    """`solo_arr` deja fuera las carpetas manuales: lo que pregunta a la API de Radarr/Sonarr."""
    sql = "SELECT * FROM instances WHERE 1 = 1"
    if enabled_only:
        sql += " AND enabled = 1"
    if solo_arr:
        sql += " AND type IN ('radarr', 'sonarr')"
    sql += " ORDER BY type, name"
    rows = conn.execute(sql).fetchall()
    return [row_to_instance(row) for row in rows]


def row_to_instance(row) -> InstanceConfig:
    return InstanceConfig(
        id=int(row["id"]),
        type=row["type"],
        name=row["name"],
        url=row["url"],
        api_key=row["api_key"],
        enabled=bool(row["enabled"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def test_instance(instance: InstanceConfig) -> dict:
    if instance.type == InstanceType.RADARR.value:
        return radarr.test_connection(instance.url, instance.api_key)
    if instance.type == InstanceType.SONARR.value:
        return sonarr.test_connection(instance.url, instance.api_key)
    if instance.type == InstanceType.CARPETA.value:
        resultado = test_connection_params(instance.type, instance.url, "")
        if not resultado.get("ok"):
            raise IntegrationError(resultado.get("error") or t("No se puede leer la carpeta"))
        return resultado
    raise IntegrationError(t("Tipo de instancia no soportado: {tipo}", tipo=instance.type))


def test_connection_params(instance_type: str, url: str, api_key: str, name: str = "") -> dict:
    """Test connectivity for not-yet-persisted instance params (create flow).
    Returns a structured result {ok, version?, error?} — never raises, never
    leaks the raw api_key."""
    instance_type = (instance_type or "").lower().strip()
    if instance_type == InstanceType.CARPETA.value:
        from .library.carpeta import probar_carpeta
        from ..database import db
        with db() as conn:  # para las rutas permitidas
            return probar_carpeta(url, conn)
    inst_dict = {"url": normalize_base_url(url), "api_key": (api_key or "").strip(), "name": name}
    try:
        if instance_type == InstanceType.RADARR.value:
            return radarr.radarr_test_connection(inst_dict)
        if instance_type == InstanceType.SONARR.value:
            return sonarr.sonarr_test_connection(inst_dict)
        return {"ok": False, "error": t("Tipo desconocido: {tipo}", tipo=instance_type)}
    except Exception as exc:
        return {"ok": False, "error": texto_de_error(exc, api_key)}


def test_instance_safe(instance: InstanceConfig) -> dict:
    """Run connection test, return structured result (no raw api_key in output)."""
    inst_dict = {"url": instance.url, "api_key": instance.api_key, "name": instance.name}
    try:
        if instance.type == InstanceType.RADARR.value:
            result = radarr.radarr_test_connection(inst_dict)
        elif instance.type == InstanceType.SONARR.value:
            result = sonarr.sonarr_test_connection(inst_dict)
        elif instance.type == InstanceType.CARPETA.value:
            result = test_connection_params(instance.type, instance.url, "")
        else:
            result = {"ok": False, "error": t("Tipo desconocido: {tipo}", tipo=instance.type)}
    except Exception as exc:
        result = {"ok": False, "error": texto_de_error(exc, instance.api_key)}
    return {**result, "instance_id": instance.id, "instance_name": instance.name}


def mark_instance_test_result(conn: sqlite3.Connection, instance_id: int, ok: bool, error: Optional[str] = None) -> None:
    """Update last_test_status and last_test_at in instances table."""
    status = "ok" if ok else f"error: {error or 'unknown'}"[:100]
    conn.execute(
        """
        UPDATE instances
        SET last_test_status = ?, last_test_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (status, instance_id),
    )
    conn.commit()


def instance_list_snapshot(conn) -> tuple[list[dict], dict[int, int], dict[int, dict]]:
    """Rows, title counts and last-sync notes read in one transaction, so a note never comes from a later edit than
    the row it is shown with."""
    own = not conn.in_transaction
    if own:
        conn.execute("BEGIN")
    try:
        return list_instance_rows(conn), top_level_item_counts(conn), last_syncs(conn)
    finally:
        if own:
            conn.commit()


def list_instance_rows(conn) -> list[dict]:
    """Todas las instancias, ordenadas como las enseña la interfaz."""
    return [dict(r) for r in conn.execute("SELECT * FROM instances ORDER BY type, name")]


def get_instance_row(instance_id: int, conn) -> dict | None:
    row = conn.execute("SELECT * FROM instances WHERE id = ?", (instance_id,)).fetchone()
    return dict(row) if row else None


def set_instance_flags(instance_id: int, *, is_4k: bool, is_anime: bool, conn) -> None:
    """Las dos banderas que distinguen una instancia 4K o de anime."""
    conn.execute(
        "UPDATE instances SET is_4k=?, is_anime=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
        (int(is_4k), int(is_anime), instance_id),
    )
    conn.commit()


# The outcome of each instance's last library sync (the scheduled one, its own «Sincronizar», or the watch re-reading
# an instance that came back): one app_state entry per instance, `library_sync:<id>`, rather than columns (no
# migration) or one shared blob (a CLI sync runs outside the server's sync lock, possibly in another process: two
# writers of one blob could drop each other's entry; one key each is a single upsert). Ids are AUTOINCREMENT, never
# reused, and remove_instance drops its entry.
LAST_SYNC_STATE_PREFIX = "library_sync:"


def _last_sync_key(instance_id: int) -> str:
    return f"{LAST_SYNC_STATE_PREFIX}{int(instance_id)}"


def record_instance_sync(conn: sqlite3.Connection, instance_id: int, *, imported: int, missing: int,
                         error: Optional[str] = None, partial: bool = False, episodes: bool = True,
                         held: int = 0, held_set: Optional[str] = None,
                         destination: Optional[tuple[str, str]] = None) -> None:
    """Store how an instance's sync just ended. `error` is the user-facing reason, already masked; `partial` says the
    walk ended but some items failed (counts are what it reached either way). `episodes` is the scope: a run
    without episodes, whether it worked or not, doesn't replace a failure with them (a CLI run without --episodes
    didn't redo that work, so the wider failure stays until a run with episodes settles it). `held`: titles the server
    no longer lists, or videos a manual folder can't see, that weren't removed (library.RemovalsHeld), for the user to
    confirm; `held_set` identifies which videos (carpeta.held_set_id), so the confirmation is for those.
    `destination` is the (url, api_key) the sync read: if the instance was pointed elsewhere meanwhile, nothing is
    written, since the note would speak of the old server."""
    try:
        _write_note(conn, instance_id, {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "imported": int(imported), "missing": int(missing), "error": error,
            "partial": bool(partial and error), "episodes": bool(episodes), "held": int(held),
            "held_set": held_set,
        }, narrower=not episodes, destination=destination)
        conn.commit()
    except Exception:
        # A note for Instancias must never stop, or turn into a failure, the sync that wrote it.
        logger.warning("No se pudo guardar el resultado de la sincronización de la instancia %s", instance_id,
                       exc_info=True)


def _write_note(conn: sqlite3.Connection, instance_id: int, note: dict, *, narrower: bool = False,
                destination: Optional[tuple[str, str]] = None) -> None:
    """One statement, so no other process can slip in between a check and the write: the note is written only while
    the instance exists (and still points where the sync read), and a run without episodes leaves a stored
    failure with episodes in place."""
    same_place = "" if destination is None else " AND url = ? AND api_key = ?"
    params: list = [_last_sync_key(instance_id), json.dumps(note, ensure_ascii=False, sort_keys=True), int(instance_id)]
    if destination is not None:
        params += [destination[0], destination[1]]
    params.append(1 if narrower else 0)
    conn.execute(
        "INSERT INTO app_state(key, value, updated_at) SELECT ?, ?, CURRENT_TIMESTAMP "
        f"WHERE EXISTS (SELECT 1 FROM instances WHERE id = ?{same_place}) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP "
        "WHERE NOT (? AND json_valid(app_state.value) AND json_extract(app_state.value, '$.error') IS NOT NULL "
        "AND coalesce(json_extract(app_state.value, '$.episodes'), 1))",
        params,
    )


def forget_instance_sync(conn: sqlite3.Connection, instance_id: int) -> None:
    """Drop the note when the instance now points elsewhere: it spoke of the old server or folder."""
    conn.execute("DELETE FROM app_state WHERE key = ?", (_last_sync_key(instance_id),))


def last_syncs(conn: sqlite3.Connection) -> dict[int, dict]:
    """Every instance's last sync outcome, by id (see record_instance_sync)."""
    result: dict[int, dict] = {}
    rows = conn.execute("SELECT key, value FROM app_state WHERE substr(key, 1, ?) = ?",
                        (len(LAST_SYNC_STATE_PREFIX), LAST_SYNC_STATE_PREFIX))
    for row in rows:
        suffix = row["key"][len(LAST_SYNC_STATE_PREFIX):]
        try:
            value = json.loads(row["value"])
        except (TypeError, ValueError):
            continue
        if suffix.isdecimal() and suffix.isascii() and isinstance(value, dict):
            result[int(suffix)] = value
    return result


def top_level_item_counts(conn: sqlite3.Connection) -> dict[int, int]:
    """How many titles each instance brings to the library: movies and series, not their seasons or episodes."""
    rows = conn.execute(
        "SELECT instance_id, COUNT(*) AS n FROM library_items WHERE parent_id IS NULL AND instance_id IS NOT NULL "
        "GROUP BY instance_id"
    )
    return {int(r["instance_id"]): int(r["n"]) for r in rows}
