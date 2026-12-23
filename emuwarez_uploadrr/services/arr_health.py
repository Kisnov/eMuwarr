"""ARR health monitoring — reads queue and history from Radarr/Sonarr.

SAFETY CONTRACT: Read-only. Never modifies Radarr/Sonarr data, never
initiates searches, never triggers imports or metadata refreshes.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from ..database import get_json_state, set_json_state
from ..i18n import N_, t
from ..integrations.arr_base import ArrClientError
from ..integrations.base import error_inesperado, texto_de_error
from ..integrations.radarr import (
    radarr_get_queue,
    radarr_get_history,
    radarr_get_system_status,
    radarr_test_connection,
)
from ..integrations.sonarr import (
    sonarr_get_queue,
    sonarr_get_history,
    sonarr_get_system_status,
    sonarr_test_connection,
)
from .instances import list_instances


_QUEUE_STATUS_MAP = {
    "queued": "queued",
    "delay": "queued",
    "paused": "queued",
    "downloading": "downloading",
    "importpending": "pending_import",
    "completed": "pending_import",
    "failed": "import_error",
    "downloadclientunavailable": "import_error",
    "warning": "import_error",
    "fallback": "queued",
}


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _queue_status(status_raw: str, status_messages: list | None = None) -> str:
    base = _QUEUE_STATUS_MAP.get((status_raw or "").lower(), "queued")
    if status_messages:
        for msg in status_messages:
            texts = [msg] if isinstance(msg, str) else (msg.get("messages") or [])
            for t in texts:
                if "error" in str(t).lower() or "import" in str(t).lower():
                    base = "import_error"
                    break
    return base


def _instance_dict(inst) -> dict:
    return {"url": inst.url, "api_key": inst.api_key, "name": inst.name}


# When each instance's queue and history were last read here, by hand («Diagnóstico» or the CLI): {"<id>": {"cola": iso,
# "historial": [[iso, [library item ids]], ...]}}. The queue is read whole; of the history only the newest page, so it
# keeps when each item was last seen in one: reading other items' events says nothing about its own.
# The arr_queue_*/arr_history_* columns are a snapshot of that moment and nothing refreshes them on its own, so past
# DIAGNOSTICO_VIGENCIA nothing reads them any more (`sin_diagnostico_viejo` for rows read in Python, `cola_vigente_sql`
# inside SQL): request readiness, recommendations, the dashboard's counts and the diagnosis lists. A download that
# finished, or an import error fixed in Radarr, would otherwise block a request forever. The library sync keeps its own
# live queue in local_status.
DIAGNOSTICO_STATE_KEY = "arr.diagnostico"
DIAGNOSTICO_VIGENCIA = timedelta(hours=6)
_CAMPOS_DIAGNOSTICO = {
    "cola": ("arr_queue_status", "arr_queue_title", "arr_queue_progress", "arr_queue_timeleft", "arr_queue_error"),
    "historial": ("arr_history_status", "arr_history_event_type", "arr_history_error", "arr_history_source_title"),
}
_DE_QUIEN = {"cola": "instance_id", "historial": "id"}  # the row's column that says whose diagnosis it is


def _estado_diagnostico(conn: sqlite3.Connection) -> dict[str, dict]:
    estado = get_json_state(conn, DIAGNOSTICO_STATE_KEY)
    return {k: v for k, v in estado.items() if isinstance(v, dict)} if isinstance(estado, dict) else {}


def _es_reciente(momento: Any, ahora: datetime) -> bool:
    try:
        return ahora - datetime.fromisoformat(momento) < DIAGNOSTICO_VIGENCIA
    except (TypeError, ValueError):
        return False


def _lecturas_recientes(momentos: dict, ahora: datetime) -> list[tuple[str, list[int]]]:
    """The history reads of an instance that are still valid: when, and the library items each one updated."""
    lecturas = momentos.get("historial")
    return [(lectura[0], lectura[1]) for lectura in (lecturas if isinstance(lecturas, list) else [])
            if isinstance(lectura, list) and len(lectura) == 2 and isinstance(lectura[1], list)
            and _es_reciente(lectura[0], ahora)]


def _anotar_cola(conn: sqlite3.Connection, instance_id: int) -> None:
    estado = _estado_diagnostico(conn)
    estado.setdefault(str(instance_id), {})["cola"] = _now_utc()
    set_json_state(conn, DIAGNOSTICO_STATE_KEY, estado)


def _anotar_historial(conn: sqlite3.Connection, instance_id: int, leidos: list[int]) -> None:
    """Date the items this history read updated. The others keep the date of theirs; the expired ones are dropped."""
    estado = _estado_diagnostico(conn)
    momentos = estado.setdefault(str(instance_id), {})
    nuevos = set(leidos)
    lecturas = [(cuando, [i for i in ids if i not in nuevos])
                for cuando, ids in _lecturas_recientes(momentos, datetime.now(timezone.utc))]
    momentos["historial"] = [lectura for lectura in (*lecturas, (_now_utc(), sorted(nuevos))) if lectura[1]]
    set_json_state(conn, DIAGNOSTICO_STATE_KEY, estado)


def diagnosticos_vigentes(conn: sqlite3.Connection, ahora: Optional[datetime] = None) -> dict[str, frozenset[int]]:
    """What has a diagnosis younger than DIAGNOSTICO_VIGENCIA: the instances for the queue («cola») and the library
    items for the history («historial»)."""
    ahora = ahora or datetime.now(timezone.utc)
    colas: set[int] = set()
    historiales: set[int] = set()
    for instancia, momentos in _estado_diagnostico(conn).items():
        if instancia.isdigit() and _es_reciente(momentos.get("cola"), ahora):
            colas.add(int(instancia))
        for _cuando, ids in _lecturas_recientes(momentos, ahora):
            historiales.update(i for i in ids if isinstance(i, int))
    return {"cola": frozenset(colas), "historial": frozenset(historiales)}


# The recommendations that come out of an *Arr diagnosis alone (recommendations._compute_recommendation): with it expired,
# what was stored from it is no longer true either.
_DIAGNOSTICO_DERIVADO = {
    "cola": frozenset({"downloading", "queued", "pending_import", "import_error"}),
    "historial": frozenset({"history_error"}),
}
_CAMPOS_DERIVADOS = ("diagnostic_status", "diagnostic_summary", "recommended_action", "recommendation_reasons_json")


def sin_diagnostico_viejo(fila: dict, vigentes: dict[str, frozenset[int]]) -> dict:
    """`fila` (a library_items row as a dict, with its id and instance_id) without the queue or history diagnosis that
    is too old (or from before its time was kept): those fields become None, and so does the recommendation stored from
    it. Changes and returns `fila`."""
    for que, campos in _CAMPOS_DIAGNOSTICO.items():
        if fila[_DE_QUIEN[que]] not in vigentes[que]:
            if fila.get("diagnostic_status") in _DIAGNOSTICO_DERIVADO[que]:
                campos = (*campos, *_CAMPOS_DERIVADOS)
            for campo in campos:
                if campo in fila:
                    fila[campo] = None
    return fila


def cola_vigente_sql(vigentes: dict[str, frozenset[int]], columna: str = "instance_id") -> tuple[str, list[int]]:
    """The SQL condition (and its parameters) for "this row's queue diagnosis is still valid", the rule of
    `sin_diagnostico_viejo` for a query that counts or filters inside SQL. One placeholder per *Arr instance."""
    ids = sorted(vigentes["cola"])
    if not ids:
        return "0", []
    return f"{columna} IN ({', '.join('?' * len(ids))})", ids


def _limpiar_cola(conn: sqlite3.Connection, instance_id: int) -> None:
    """La cola de la instancia es lo que Radarr/Sonarr dicen ahora: lo que ya no está en ella deja de figurar."""
    conn.execute(
        "UPDATE library_items SET arr_queue_status = NULL, arr_queue_title = NULL, arr_queue_progress = NULL, "
        "arr_queue_timeleft = NULL, arr_queue_error = NULL "
        "WHERE instance_id = ? AND arr_queue_status IS NOT NULL",
        (instance_id,),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def collect_arr_health(conn: sqlite3.Connection) -> dict[str, Any]:
    """Collect health summary from all enabled instances."""
    instances = list_instances(conn, enabled_only=True, solo_arr=True)
    instance_results = []
    summary = {"radarr": 0, "sonarr": 0, "ok": 0, "warning": 0, "error": 0}

    for inst in instances:
        result = collect_instance_health(inst.id, conn)
        instance_results.append(result)
        summary[inst.type] = summary.get(inst.type, 0) + 1
        summary[result.get("health_status", "error")] = summary.get(result.get("health_status", "error"), 0) + 1

    return {"instances": instance_results, "summary": summary, "checked_at": _now_utc()}


def collect_instance_health(instance_id: int, conn: sqlite3.Connection) -> dict[str, Any]:
    """Collect health for a single instance (connection test + system status)."""
    row = conn.execute(
        "SELECT id, type, name, url, api_key, enabled FROM instances WHERE id = ?",
        (instance_id,),
    ).fetchone()
    if not row:
        return {"instance_id": instance_id, "ok": False, "error": t("Instancia no encontrada"), "health_status": "error"}

    inst_dict = {"url": row["url"], "api_key": row["api_key"], "name": row["name"]}
    inst_type = row["type"]

    result: dict[str, Any] = {
        "instance_id": instance_id,
        "instance_type": inst_type,
        "instance_name": row["name"],
        "url": row["url"],
        "enabled": bool(row["enabled"]),
        "checked_at": _now_utc(),
    }

    try:
        if inst_type == "radarr":
            test = radarr_test_connection(inst_dict)
            if test.get("ok"):
                status_data = radarr_get_system_status(inst_dict)
                result["version"] = status_data.get("version")
                result["app_name"] = status_data.get("appName", "Radarr")
                result["health_status"] = "ok"
                result["ok"] = True
            else:
                result["ok"] = False
                result["error"] = test.get("error") or t("conexión fallida")
                result["health_status"] = "error"
        elif inst_type == "sonarr":
            test = sonarr_test_connection(inst_dict)
            if test.get("ok"):
                status_data = sonarr_get_system_status(inst_dict)
                result["version"] = status_data.get("version")
                result["app_name"] = status_data.get("appName", "Sonarr")
                result["health_status"] = "ok"
                result["ok"] = True
            else:
                result["ok"] = False
                result["error"] = test.get("error") or t("conexión fallida")
                result["health_status"] = "error"
        else:
            result["ok"] = False
            result["error"] = t("tipo desconocido: {tipo}", tipo=inst_type)
            result["health_status"] = "error"
    except ArrClientError as exc:
        result["ok"] = False
        result["error"] = texto_de_error(exc, row["api_key"])
        result["health_status"] = "error"
    except Exception as exc:
        result["ok"] = False
        result["error"] = error_inesperado(exc, N_("No se pudo consultar la instancia"))
        result["health_status"] = "error"

    return result


def refresh_arr_queue_diagnostics(
    conn: sqlite3.Connection,
    instance_id: Optional[int] = None,
) -> dict[str, Any]:
    """Read queue from ARR instances and update library_items with queue status."""
    instances = list_instances(conn, enabled_only=True, solo_arr=True)
    if instance_id is not None:
        instances = [i for i in instances if i.id == instance_id]

    updated = 0
    errors = []
    queue_items_total = 0

    for inst in instances:
        inst_dict = _instance_dict(inst)
        try:
            if inst.type == "radarr":
                queue = radarr_get_queue(inst_dict)
                _limpiar_cola(conn, inst.id)
                mapped = _map_radarr_queue(queue, inst.id, conn)
                updated += mapped
                queue_items_total += len(queue)
                _anotar_cola(conn, inst.id)
            elif inst.type == "sonarr":
                queue = sonarr_get_queue(inst_dict)
                _limpiar_cola(conn, inst.id)
                mapped = _map_sonarr_queue(queue, inst.id, conn)
                updated += mapped
                queue_items_total += len(queue)
                _anotar_cola(conn, inst.id)
            conn.commit()  # before reading the next instance: its answer can take a minute
        except ArrClientError as exc:
            conn.rollback()
            errors.append({"instance": inst.name, "error": texto_de_error(exc, inst.api_key)})
        except Exception as exc:
            conn.rollback()
            errors.append({"instance": inst.name, "error": error_inesperado(exc, N_("No se pudo leer la cola"))})

    return {
        "ok": not errors,
        "instances_checked": len(instances),
        "queue_items_found": queue_items_total,
        "library_items_updated": updated,
        "errors": errors,
    }


def refresh_arr_history_diagnostics(
    conn: sqlite3.Connection,
    instance_id: Optional[int] = None,
    page_size: int = 100,
) -> dict[str, Any]:
    """Read history from ARR instances and update library_items with history status.

    Unlike the queue, the history read is only its newest `page_size` events: an item not among them keeps its
    diagnosis (a failure may still be its latest event) and its age, so DIAGNOSTICO_VIGENCIA still ends it."""
    instances = list_instances(conn, enabled_only=True, solo_arr=True)
    if instance_id is not None:
        instances = [i for i in instances if i.id == instance_id]

    updated = 0
    errors = []
    history_total = 0

    for inst in instances:
        inst_dict = _instance_dict(inst)
        try:
            if inst.type == "radarr":
                history = radarr_get_history(inst_dict, page_size=page_size)
                mapped = _map_radarr_history(history, inst.id, conn)
                updated += len(mapped)
                history_total += len(history)
                _anotar_historial(conn, inst.id, mapped)
            elif inst.type == "sonarr":
                history = sonarr_get_history(inst_dict, page_size=page_size)
                mapped = _map_sonarr_history(history, inst.id, conn)
                updated += len(mapped)
                history_total += len(history)
                _anotar_historial(conn, inst.id, mapped)
            conn.commit()  # before reading the next instance: its answer can take a minute
        except ArrClientError as exc:
            conn.rollback()
            errors.append({"instance": inst.name, "error": texto_de_error(exc, inst.api_key)})
        except Exception as exc:
            conn.rollback()
            errors.append({"instance": inst.name, "error": error_inesperado(exc, N_("No se pudo leer el historial"))})

    return {
        "ok": not errors,
        "instances_checked": len(instances),
        "history_items_found": history_total,
        "library_items_updated": updated,
        "errors": errors,
    }


def map_queue_to_library_items(queue_items: list[dict], instance_id: int, conn: sqlite3.Connection) -> dict:
    """Map queue items to library item IDs. Returns mapping result."""
    radarr_mapped = _map_radarr_queue(queue_items, instance_id, conn)
    return {"mapped": radarr_mapped}


def map_history_to_library_items(history_items: list[dict], instance_id: int, conn: sqlite3.Connection) -> dict:
    """Map history items to library item IDs. Returns mapping result."""
    radarr_mapped = _map_radarr_history(history_items, instance_id, conn)
    return {"mapped": len(radarr_mapped)}


# ---------------------------------------------------------------------------
# Internal mapping helpers
# ---------------------------------------------------------------------------

def _map_radarr_queue(queue: list[dict], instance_id: int, conn: sqlite3.Connection) -> int:
    updated = 0
    for rec in queue:
        movie_id = rec.get("movieId")
        if not movie_id:
            continue
        # Find library item by external_id (movie id from Radarr)
        row = conn.execute(
            "SELECT id FROM library_items WHERE instance_id = ? AND item_type = 'movie' AND external_id = ?",
            (instance_id, str(movie_id)),
        ).fetchone()
        if not row:
            continue

        q_status_raw = rec.get("status") or ""
        status_msgs = rec.get("statusMessages") or []
        q_status = _queue_status(q_status_raw, status_msgs)
        progress = rec.get("sizeleft") and rec.get("size") and (
            round((1 - rec["sizeleft"] / rec["size"]) * 100, 1) if rec["size"] > 0 else 0.0
        )
        timeleft = rec.get("timeleft")
        error_msg = "; ".join(
            m for msg in status_msgs
            for m in ([msg] if isinstance(msg, str) else msg.get("messages", []))
        ) or None

        conn.execute(
            """
            UPDATE library_items SET
                arr_queue_status = ?,
                arr_queue_title = ?,
                arr_queue_progress = ?,
                arr_queue_timeleft = ?,
                arr_queue_error = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                q_status,
                rec.get("title"),
                progress,
                timeleft,
                error_msg,
                row["id"],
            ),
        )
        updated += 1
    return updated


def _map_sonarr_queue(queue: list[dict], instance_id: int, conn: sqlite3.Connection) -> int:
    updated = 0
    for rec in queue:
        series_id = rec.get("seriesId")
        if not series_id:
            continue
        rows = conn.execute(
            "SELECT id FROM library_items WHERE instance_id = ? AND instance_type = 'sonarr' AND external_id = ?",
            (instance_id, str(series_id)),
        ).fetchall()
        if not rows:
            continue

        q_status = _queue_status(rec.get("status") or "")
        for row in rows:
            conn.execute(
                """
                UPDATE library_items SET
                    arr_queue_status = ?,
                    arr_queue_title = ?,
                    arr_queue_progress = ?,
                    arr_queue_timeleft = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    q_status,
                    rec.get("title"),
                    None,
                    rec.get("timeleft"),
                    row["id"],
                ),
            )
            updated += 1
    return updated


def _newest_per_item(history: list[dict], key: str) -> list[dict]:
    """The newest event of each movie or series (`key`): the row shows its latest one, and an older failure must not
    cover the import that came after it. Without dates, the first one wins (Radarr/Sonarr send the newest first)."""
    newest: dict[Any, dict] = {}
    for rec in sorted(history, key=lambda rec: str(rec.get("date") or ""), reverse=True):
        if rec.get(key):
            newest.setdefault(rec[key], rec)
    return list(newest.values())


def _map_radarr_history(history: list[dict], instance_id: int, conn: sqlite3.Connection) -> list[int]:
    """The ids of the library items updated."""
    updated = []
    for rec in _newest_per_item(history, "movieId"):
        movie_id = rec["movieId"]
        row = conn.execute(
            "SELECT id FROM library_items WHERE instance_id = ? AND item_type = 'movie' AND external_id = ?",
            (instance_id, str(movie_id)),
        ).fetchone()
        if not row:
            continue

        event_type = rec.get("eventType") or ""
        error_msg = None
        if "Fail" in event_type or "Error" in event_type or rec.get("data", {}).get("importFailed"):
            error_msg = rec.get("data", {}).get("message") or event_type

        conn.execute(
            """
            UPDATE library_items SET
                arr_history_status = ?,
                arr_history_event_type = ?,
                arr_history_error = ?,
                arr_history_source_title = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                "error" if error_msg else "ok",
                event_type,
                error_msg,
                rec.get("sourceTitle"),
                row["id"],
            ),
        )
        updated.append(row["id"])
    return updated


def _map_sonarr_history(history: list[dict], instance_id: int, conn: sqlite3.Connection) -> list[int]:
    """The ids of the library items updated."""
    updated = []
    for rec in _newest_per_item(history, "seriesId"):
        series_id = rec["seriesId"]
        rows = conn.execute(
            "SELECT id FROM library_items WHERE instance_id = ? AND instance_type = 'sonarr' AND external_id = ?",
            (instance_id, str(series_id)),
        ).fetchall()

        event_type = rec.get("eventType") or ""
        error_msg = None
        if "Fail" in event_type or "Error" in event_type:
            error_msg = rec.get("data", {}).get("message") or event_type

        for row in rows:
            conn.execute(
                """
                UPDATE library_items SET
                    arr_history_status = ?,
                    arr_history_event_type = ?,
                    arr_history_error = ?,
                    arr_history_source_title = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (
                    "error" if error_msg else "ok",
                    event_type,
                    error_msg,
                    rec.get("sourceTitle"),
                    row["id"],
                ),
            )
            updated.append(row["id"])
    return updated
