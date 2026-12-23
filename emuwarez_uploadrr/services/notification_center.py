"""In-app notification feed + fan-out to Discord/Telegram.

One `emit()` call:
  1. stores a row in the `notifications` table (backs the topbar bell), and
  2. best-effort forwards it to Discord/Telegram, but only to the channels
     that have that event type enabled (Ajustes → Notificaciones).

Dispatch is deliberately non-fatal: a webhook being down must never break the
upload/sync/request flow that triggered the notification, so every outbound
call is wrapped and failures are swallowed (they're logged instead).
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Any, Optional

from ..i18n import N_, t
from .settings import get_setting_canonical, get_setting_raw, leer_ajuste
from .notifications import send_discord, send_telegram
from .events import EVENT_NOTIFICATION, publish

_log = logging.getLogger("emuwarez.notifications")

# --- Event catalog -----------------------------------------------------------
# code -> human label (shown in the Settings checkbox matrix and used as the default enabled set). Spanish here,
# marked with N_(): web/api/settings.py translates it when it sends the list.
#
# La matriz de Ajustes se pinta con lo que devuelve esta tabla
# (`notify_event_types` en la respuesta de ajustes), así que añadir un evento
# aquí ya lo hace aparecer sola. Lo que SÍ hay que tocar a mano es
# NotificationBell.tsx, que elige icono y disposición comparando el código con
# literales: un evento nuevo sale sin icono.
#
# (Aquí ponía "Keep in sync with the frontend EVENT_TYPES list". Esa lista
# dejó de existir cuando los tipos pasaron a venir del backend, y el
# comentario mandaba mantener algo que no se puede encontrar.)
EVENT_TYPES: dict[str, str] = {
    "request_published": N_("Petición publicada"),
    "upload_completed": N_("Subida completada"),
    "upload_failed": N_("Subida fallida"),
    # Solo con «Una por lote» (Ajustes → Notificaciones): sustituye a las dos de arriba en las subidas de un lote.
    "upload_batch_done": N_("Lote de subidas terminado"),
    "request_match_found": N_("Contenido compatible"),
    "request_new_ready": N_("Petición nueva lista para subir"),
    "content_missing_new": N_("Contenido nuevo faltante"),
    "content_unique_changed": N_("Nuevo contenido único"),
    "version_available": N_("Versión nueva disponible"),
    # El asistente terminó de comprobar una subida mientras se miraba otra sección (avisar_subida_preparada).
    "upload_prepared": N_("Subida preparada en el asistente"),
    # services/intake_folder.py: a new file in an intake folder is ready (or queued, or blocked).
    "intake_ready": N_("Nuevo en una carpeta de entrada"),
    # services/account_alerts.py: lo que cambia en tu cuenta de eMuwarez entre una lectura del perfil y la siguiente.
    "cuenta_hr_nuevo": N_("H&R nuevo en eMuwarez"),
    "cuenta_grupo_cambia": N_("Cambio de grupo en eMuwarez"),
    "cuenta_buffer_negativo": N_("Buffer negativo en eMuwarez"),
    "cuenta_seeding_baja": N_("Bajón de seeding en eMuwarez"),
    # services/screenshot_health.py: uploads whose hosted screenshots stopped loading since the last check.
    "capturas_caidas": N_("Capturas caídas en tus subidas"),
    # services/upload_followup.py: what becomes of an upload on its tracker between two readings of your uploads.
    "upload_approved": N_("Subida aprobada en el tracker"),
    "upload_missing": N_("Subida que no aparece en el tracker"),
    # services/seeding_watch.py: uploads whose files qBittorrent lost or can't read.
    "seeding_broken": N_("Subidas que han dejado de sembrarse"),
}

# Eventos que NO se mandan a Discord/Telegram salvo que se pidan a mano.
#
# Que haya una versión nueva es cosa de quien administra esto, no algo que
# valga la pena empujar a un chat: no hay nada que hacer al respecto desde el
# móvil y se repetiría en cada actualización. En la campana sí aparece por
# defecto, que es donde se mira el estado de la aplicación.
# Que el asistente haya terminado de comprobar solo le sirve a quien tiene la aplicación abierta.
# Dead screenshots of old uploads (weekly task) are looked at and fixed from the app, with no hurry.
# An approved upload needs nothing done; one that is missing does, so a chat with the default events gets that one.
# The intake folder names files and folders the user may not want in a chat: opt-in there.
SOLO_UI_POR_DEFECTO: frozenset[str] = frozenset({"version_available", "upload_prepared", "capturas_caidas",
                                                 "intake_ready", "upload_approved"})

# When a channel has never been configured, default to forwarding every event
# (so enabling Discord/Telegram "just works" without extra clicks).
_ALL_EVENTS = set(EVENT_TYPES)


# --- Channel preferences -----------------------------------------------------

def _channel_enabled(conn: sqlite3.Connection, channel: str) -> bool:
    return leer_ajuste(conn, f"notify_{channel}_enabled")


def ui_enabled(conn: sqlite3.Connection) -> bool:
    """The in-app bell channel is ON by default (unlike Discord/Telegram, which
    must be opted into with credentials). Only an explicit "false" disables it."""
    return leer_ajuste(conn, "notify_ui_enabled")


def _ui_stores(conn: sqlite3.Connection, event_type: str) -> bool:
    """Whether this event should be stored in the bell feed. Known events honour
    the UI channel's checkbox selection; unknown/system events are always kept."""
    if not ui_enabled(conn):
        return False
    if event_type not in EVENT_TYPES:
        return True
    return event_type in channel_events(conn, "ui")


def channel_events(conn: sqlite3.Connection, channel: str) -> set[str]:
    """Tipos de evento activos en un canal.

    Sin configurar, la campana recibe todo y los canales externos todo menos
    los de SOLO_UI_POR_DEFECTO. Configurado, se respeta exactamente lo que el
    usuario guardó: si desmarcó algo, desmarcado se queda, y una selección vacía
    guardada ("") es un canal sin eventos, no uno sin configurar."""
    raw = get_setting_raw(conn, f"notify.{channel}.events")
    if raw is None:
        return set(_ALL_EVENTS) if channel == "ui" else set(_ALL_EVENTS - SOLO_UI_POR_DEFECTO)
    return {c.strip() for c in raw.split(",") if c.strip() and c.strip() in EVENT_TYPES}


# --- Store -------------------------------------------------------------------

def _row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "event_type": row["event_type"],
        "title": row["title"],
        "body": row["body"],
        "link": row["link"],
        "level": row["level"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "poster_url": row["poster_url"],
        "content_title": row["content_title"],
        "created_at": row["created_at"],
        "read_at": row["read_at"],
        "read": row["read_at"] is not None,
    }


def list_notifications(conn: sqlite3.Connection, *, limit: int = 30, unread_only: bool = False) -> list[dict]:
    where = "WHERE read_at IS NULL" if unread_only else ""
    rows = conn.execute(
        f"SELECT * FROM notifications {where} ORDER BY created_at DESC, id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [_row_to_dict(r) for r in rows]


def unread_count(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM notifications WHERE read_at IS NULL").fetchone()
    return int(row["n"]) if row else 0


def mark_read(conn: sqlite3.Connection, notification_id: int) -> None:
    conn.execute(
        "UPDATE notifications SET read_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
        "WHERE id = ? AND read_at IS NULL",
        (notification_id,),
    )


def mark_all_read(conn: sqlite3.Connection) -> None:
    conn.execute(
        "UPDATE notifications SET read_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') "
        "WHERE read_at IS NULL"
    )


def delete_notification(conn: sqlite3.Connection, notification_id: int) -> None:
    conn.execute("DELETE FROM notifications WHERE id = ?", (notification_id,))


def delete_all_notifications(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM notifications")


# --- Emit --------------------------------------------------------------------

def app_url(conn: sqlite3.Connection) -> Optional[str]:
    """eMuwarr's own address as the user opens it (Ajustes → Notificaciones), without a trailing slash; None when it
    is not set or not valid. Only links sent outside the app need it: the bell's are relative."""
    from .ajustes_registro import error_de_url_app
    url = (leer_ajuste(conn, "notify_app_url") or "").strip()
    if not url or error_de_url_app(url) is not None:
        return None
    return url.rstrip("/")


def app_link(conn: sqlite3.Connection, path: str) -> Optional[str]:
    """The full address of an app page (`path` starts with «/») for a Discord/Telegram message, or None without
    eMuwarr's address."""
    base = app_url(conn)
    return f"{base}{path}" if base else None


def _format_message(title: str, body: Optional[str], link: Optional[str], content_title: Optional[str] = None,
                    extra_lines: Optional[list[str]] = None) -> str:
    parts = [f"📢 {title}"]
    if content_title:
        parts.append(f"«{content_title}»")
    if body:
        parts.append(body)
    if link:
        parts.append(link)
    parts.extend(extra_lines or ())
    return "\n".join(parts)


def send_outside(conn: sqlite3.Connection, event_types: set[str], message: str) -> tuple[int, int]:
    """Send `message` to Discord/Telegram, to each enabled channel that has any of `event_types` selected, without
    storing it in the bell (the daily request digest: the bell already shows each request). Never raises.
    Returns (channels it was meant for, channels that took it)."""
    return _dispatch(conn, event_types, message)


def _dispatch(conn: sqlite3.Connection, event_type: "str | set[str]", message: str,
              poster_url: Optional[str] = None) -> tuple[int, int]:
    """Best-effort fan-out to Discord/Telegram. Never raises. Returns (channels it was meant for, channels that
    took it)."""
    destinos = enviados = 0
    tipos = {event_type} if isinstance(event_type, str) else set(event_type)

    def quiere(channel: str) -> bool:
        return _channel_enabled(conn, channel) and bool(tipos & channel_events(conn, channel))

    try:
        if quiere("discord"):
            destinos += 1
            webhook = get_setting_canonical(conn, "notify.discord.webhook_url")
            res = send_discord(webhook, message, poster_url=poster_url)
            enviados += bool(res.get("ok"))
            if not res.get("ok"):
                _log.warning("Discord notify falló (%s): %s", event_type, res.get("message"))
    except Exception:
        _log.exception("Error enviando notificación a Discord")

    try:
        if quiere("telegram"):
            destinos += 1
            token = get_setting_canonical(conn, "notify.telegram.bot_token")
            chat = get_setting_canonical(conn, "notify.telegram.chat_id")
            res = send_telegram(token, chat, message, poster_url=poster_url)
            enviados += bool(res.get("ok"))
            if not res.get("ok"):
                _log.warning("Telegram notify falló (%s): %s", event_type, res.get("message"))
    except Exception:
        _log.exception("Error enviando notificación a Telegram")
    return destinos, enviados


def emit(
    conn: sqlite3.Connection,
    event_type: str,
    title: str,
    body: Optional[str] = None,
    *,
    link: Optional[str] = None,
    level: str = "info",
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    poster_url: Optional[str] = None,
    content_title: Optional[str] = None,
    dispatch: bool = True,
    commit: bool = True,
    announce: bool = True,
    extra_lines: Optional[list[str]] = None,
) -> int:
    """Store an in-app notification and (optionally) forward it to the enabled
    external channels. Returns the new notification id.

    `poster_url` is the content's poster (a fully-qualified, publicly loadable
    URL — Radarr/Sonarr's own `remoteUrl`), shown as a small thumbnail in the
    bell and at full size in Discord/Telegram. `content_title` is the plain
    item name (e.g. "Dune: Parte Dos (2024)") shown next to that poster — pair
    it with a `body` that's just the reason/action ("Se ha subido a eMuwarez
    correctamente."), not the item name again. Omit both for notifications
    with no single associated item (e.g. an aggregate summary) — the bell
    falls back to its plain title/body layout for those.

    `commit=True` commits the insert immediately so the bell reflects it even
    when the caller's own transaction is long-lived; pass False to fold it into
    the caller's transaction. `announce=False` leaves the bell's push event to `forward`, once that commit is done.

    `extra_lines` go only to Discord/Telegram, after the rest: a full link into the app (`app_link`), which the bell
    doesn't need.
    """
    # The bell is now a configurable channel ("UI" card in Ajustes →
    # Notificaciones): only store the event if that channel keeps it enabled.
    notif_id = 0
    if _ui_stores(conn, event_type):
        cur = conn.execute(
            """
            INSERT INTO notifications (event_type, title, body, link, level, entity_type, entity_id, poster_url, content_title)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (event_type, title, body, link, level, entity_type, entity_id, poster_url, content_title),
        )
        notif_id = int(cur.lastrowid)
    # Also when the bell doesn't keep it: Discord/Telegram take up to 10 s each, and the caller's own pending writes
    # (a set_state before the emit) would hold the database's write lock for that long.
    if commit:
        conn.commit()
    # La campana sondeaba cada 30 segundos, así que una notificación podía
    # tardar medio minuto en aparecer. Solo se avisa si de verdad se
    # guardó: si el canal UI está desactivado no hay nada que enseñar.
    if notif_id and announce:
        publish(EVENT_NOTIFICATION, {"event_type": event_type, "level": level})
    # Discord/Telegram fan-out is independent of the bell (each has its own
    # enabled flag + event selection).
    if dispatch:
        _dispatch(conn, event_type, _format_message(title, body, link, content_title, extra_lines),
                  poster_url=poster_url)
    return notif_id


def forward(
    conn: sqlite3.Connection, event_type: str, title: str, body: Optional[str] = None, *, stored: bool,
    level: str = "info", link: Optional[str] = None, poster_url: Optional[str] = None,
    content_title: Optional[str] = None,
) -> None:
    """The rest of `emit(..., commit=False, dispatch=False, announce=False)` once its transaction committed: the bell's
    push event (only if a row was `stored`) and Discord/Telegram."""
    if stored:
        publish(EVENT_NOTIFICATION, {"event_type": event_type, "level": level})
    _dispatch(conn, event_type, _format_message(title, body, link, content_title), poster_url=poster_url)


def bell_takes_once(conn: sqlite3.Connection, state_key: str, *events: str) -> None:
    """Add new `events` to a bell whose events were already chosen (a closed list without them), once: whoever takes them
    out later keeps them out. At startup (web/app.py), before Settings can save a selection."""
    from ..database import activar_evento_en_la_campana, get_state, set_state
    if get_state(conn, state_key):
        return
    for event in events:
        activar_evento_en_la_campana(conn, event)
    set_state(conn, state_key, "1")
    conn.commit()


def emit_about_uploads(conn: sqlite3.Connection, event: str, title: str, body: str, jobs: list[dict[str, Any]],
                       level: str) -> dict[str, Any]:
    """The bell's row about one or several `jobs` ({"id", "title"}), in the caller's transaction, and what
    `forward_about_uploads` needs after its commit. One upload opens its own page; several, Subidas, with their titles
    in the text."""
    names = list(dict.fromkeys(str(job.get("title") or f"#{job['id']}") for job in jobs))
    one = len(jobs) == 1
    if not one:
        body = f"{', '.join(names[:5])}{'…' if len(names) > 5 else ''}. {body}"
    content = names[0] if one else None
    stored = emit(conn, event, title, body, level=level, link=None if one else "/uploads",
                  entity_type="upload_job" if one else None, entity_id=jobs[0]["id"] if one else None,
                  content_title=content, commit=False, dispatch=False, announce=False)
    return {"event_type": event, "title": title, "body": body, "level": level, "content_title": content,
            "stored": bool(stored)}


def forward_about_uploads(conn: sqlite3.Connection, notice: dict[str, Any]) -> None:
    forward(conn, link=app_link(conn, "/uploads"), **notice)


def avisar_subida_preparada(
    conn: sqlite3.Connection, item_id: int, titulo: str, total: int, bloqueadas: int, *, incompleta: bool = False,
) -> int:
    """El asistente terminó de comprobar una subida (un elemento, o una tanda de `total`) y quien la preparaba está
    en otra sección: la campana le dice cómo ha quedado y le lleva de vuelta. Lo pide el navegador, que es quien hace
    la pasada; aquí solo se guarda el aviso. `incompleta`: la pasada se cortó (red, el tracker caído) y no hay
    resultado que contar."""
    if incompleta:
        return emit(
            conn, "upload_prepared", t("Subida sin comprobar"),
            t("No se pudieron completar las comprobaciones: vuelve al asistente para repetirlas."),
            link=f"/subir/{item_id}", level="warning", content_title=titulo,
        )
    listas = total - bloqueadas
    if total == 1:
        cuerpo = t("Ya se puede subir.") if listas else t("No se puede subir: revisa sus comprobaciones.")
    elif not listas:
        cuerpo = t("Ninguna de las {total} se puede subir: revisa sus comprobaciones.", total=total)
    else:
        cuerpo = t("{listas} de {total} listas para subir.", listas=listas, total=total)
        if bloqueadas == 1:
            cuerpo += " " + t("1 no se puede subir.")
        elif bloqueadas:
            cuerpo += " " + t("{bloqueadas} no se pueden subir.", bloqueadas=bloqueadas)
    return emit(
        conn, "upload_prepared", t("Subida preparada") if listas else t("Subida bloqueada"), cuerpo,
        link=f"/subir/{item_id}", level="info" if listas else "warning", content_title=titulo,
    )


__all__ = [
    "EVENT_TYPES", "SOLO_UI_POR_DEFECTO", "forward",
    "app_link", "app_url", "send_outside",
    "avisar_subida_preparada",
    "channel_events",
    "ui_enabled",
    "list_notifications",
    "unread_count",
    "mark_read",
    "mark_all_read",
    "emit",
    "forward",
]
