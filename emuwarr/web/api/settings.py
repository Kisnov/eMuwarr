"""Settings API — read and update editable application settings.

GET  /api/settings  — return editable settings (no raw secrets)
PUT  /api/settings  — update one or more settings
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
import re

logger = logging.getLogger("emuwarez.settings")

from pydantic import BaseModel, Field, field_validator

from ..dependencies import open_db, require_auth
from ... import i18n
from ...i18n import set_language, t
from ...services.settings import (
    begin_write_if_same, clear_setting, escribir_ajuste, estado_secreto, get_setting_canonical, is_paused, leer_ajuste,
    saved_tracker_key, set_paused, set_setting,
)
from ...services.library.excluded_groups import excluded_groups
from ...services.ajustes_registro import (
    AJUSTES, ERROR_URL_QBIT_CON_CREDENCIALES, SECRET, error_de, error_de_url_app, error_de_url_publica,
)
from ...services.uploadrr_contract import DEFAULT_ALLOWED_ROOTS
from ...services.source_assistant import EMU_PROVIDERS
from ...services.notification_center import EVENT_TYPES, channel_events
from ...services.mkv_remux import modo_pistas, reordena
from ...services.tracker_options import (
    anonymous_groups, personal_release_groups, save_groups, save_own_tags, own_tags,
)
from ...services.trackers import EMU, TRACKERS, principal
from ...services.integration_tests import test_tmdb_connection, test_emuwarez_connection
from ...integrations.base import ERROR_URL_CON_PARAMETROS, has_query_or_fragment, lleva_credenciales, url_ilegible
from ...integrations.qbittorrent import misma_webui

router = APIRouter(tags=["settings"])

# Los ajustes sencillos (sí/no, número, uno de una lista, texto, secreto) están
# declarados en services/ajustes_registro.py: de allí salen su clave, su valor
# por defecto, su conversión, su validación y, si es un secreto, el enmascarado.
# Los campos de los modelos de abajo que NO salen de allí son estos: listas y
# estructuras guardadas como JSON con su propio código, lo que se calcula a
# partir de otros ajustes y las órdenes de un PUT. Lo comprueba
# tests/test_ajustes_registro.py.
OUTSIDE_REGISTRY: frozenset[str] = frozenset({
    "upload_tags", "upload_tags_personal_release", "upload_tags_anonimos", "marcas_por_tracker", "provider_priority_order", "uploadrr_allowed_roots", "library_additional_roots", "path_mappings",
    "image_hosts_available", "image_hosts_enabled", "image_host_keys_configured", "image_host_keys",
    # The other trackers' API keys (ajustes_registro, `tracker`): a list in the GET, a dict in the PUT.
    "other_trackers", "tracker_api_keys",
    # The trackers paused in Configuración, eMuwarez too: their ids in the GET, only the switches changed in the PUT.
    "paused_trackers", "tracker_paused", "closed_trackers", "principal_in_use",
    "notify_event_types", "notify_ui_events", "notify_discord_events", "notify_telegram_events",
    # Calculado: hay host de qBittorrent o proxy de qui.
    "qbit_configured",
    # Órdenes del PUT, no ajustes.
    "clear", "qbit_qui_proxy_clear",
})

# Provider codes that are valid in provider_priority_order. Derived from the
# single canonical list (services/source_assistant.EMU_PROVIDERS) so the setup
# wizard, the upload wizard and this validation never drift apart.
_VALID_PROVIDER_CODES: frozenset[str] = frozenset(p["code"] for p in EMU_PROVIDERS)

_DEFAULT_PRIORITY: list[str] = ["AMZN", "NF", "DSNP", "MAX", "ATVP"]


class TrackerTags(BaseModel):
    personal_release: list[str]
    anonimos: list[str]


class SettingsResponse(BaseModel):
    default_release_tag: str
    # Todos los grupos de subida, el de por defecto el primero.
    upload_tags: list[str] = []
    # Los grupos cuyas subidas van como Personal release / anónimas (services/tracker_options.py).
    upload_tags_personal_release: list[str] = []
    upload_tags_anonimos: list[str] = []
    provider_priority_order: list[str]
    tmdb_watch_region: str
    tmdb_localize_series_titles: bool = True
    tmdb_api_key_configured: bool
    tmdb_api_key_masked: Optional[str] = None
    # Phase 11A: Emuwarez API key, editable from Settings (not just setup wizard).
    emu_api_key_configured: bool = False
    emu_api_key_masked: Optional[str] = None
    # Otros trackers (fase B del plan multitracker): opcionales.
    # Every tracker but eMuwarez, in services/trackers.py order: [{id, nombre, url, configured, masked}].
    other_trackers: list[dict] = []
    # The trackers paused («Pausar»), eMuwarez too: with their key kept, but neither read nor uploaded to.
    paused_trackers: list[str] = []
    # The trackers whose site is gone (`site.status` in their file): their saved key can only be removed.
    closed_trackers: list[str] = []
    # The tracker chosen as the principal ("": none yet) and the one that is now: another while the chosen one can't be used.
    principal_tracker: str = ""
    principal_in_use: str = EMU.id
    # Las marcas de los grupos en cada otro tracker ({id: {personal_release, anonimos}}); None: las de eMuwarez.
    marcas_por_tracker: dict[str, Optional[TrackerTags]] = {}
    # qBittorrent (torrent client used by Uploadrr)
    qbit_url: Optional[str] = None
    qbit_tag: Optional[str] = None
    # Dónde abre el usuario la WebUI en su navegador (opcional): solo para el enlace «Abrir en qBittorrent».
    qbit_public_url: Optional[str] = None
    qbit_username: Optional[str] = None
    qbit_password_configured: bool = False
    # El proxy de qui no se devuelve: lleva su clave dentro.
    qbit_qui_configured: bool = False
    qbit_configured: bool = False
    # Image hosts (screenshots)
    image_hosts_available: list = []          # [{id, label, needs_key, url, favicon}]
    image_hosts_enabled: list[str] = []       # enabled ids, in fallback order
    image_host_keys_configured: list[str] = []  # ids that have a key set
    # Phase 5 (12-part batch): the user's own eMuwarez username, used by the
    # Dashboard's "Mis peticiones" card to filter request_items.author.
    emu_username: Optional[str] = None
    # Phase 10F: Uploadrr runtime settings (no secrets involved here).
    uploadrr_timeout: int = AJUSTES["uploadrr_timeout"].defecto
    uploadrr_allowed_roots: list[str] = []
    library_additional_roots: list[str] = []
    # Phase 11A: notification providers (Discord webhook / Telegram bot).
    notify_discord_enabled: bool = False
    notify_discord_webhook_configured: bool = False
    notify_discord_webhook_masked: Optional[str] = None
    notify_telegram_enabled: bool = False
    notify_telegram_bot_token_configured: bool = False
    notify_telegram_bot_token_masked: Optional[str] = None
    notify_telegram_chat_id: Optional[str] = None
    # Per-channel event-type selection + the catalog of available event types.
    notify_ui_enabled: bool = True
    notify_event_types: list[dict] = []
    notify_ui_events: list[str] = []
    notify_discord_events: list[str] = []
    notify_telegram_events: list[str] = []
    # Las subidas de un lote: una notificación por subida o una sola al terminar el lote.
    notify_lote_modo: str = AJUSTES["notify_lote_modo"].defecto
    # Request notices on Discord/Telegram: as they happen or one daily digest; and eMuwarr's address for their links.
    notify_peticiones_modo: str = AJUSTES["notify_peticiones_modo"].defecto
    notify_app_url: Optional[str] = None
    # "Otros"
    series_ignore_specials: bool = True
    # Sincronizar una instancia de Radarr/Sonarr en cuanto vuelve a responder tras estar caída.
    sincronizar_al_volver_instancia: bool = True
    # El logo del contenido en la descripción. Se sube por defecto.
    emu_add_logo: bool = True
    upload_sin_grupo: bool = False
    requests_exclude_groups: bool = True
    requests_excluded_groups: str = AJUSTES["requests_excluded_groups"].defecto
    # Capturas de todos los capítulos de un pack. Por defecto, solo del primero.
    emu_per_episode_screens: bool = False
    # La descripción propia con la que empieza el Resumen de cada subida.
    template_personal_signature: bool = False
    descripcion_plantilla: Optional[str] = None
    # Qué se le hace a las pistas: uno de mkv_remux.MODOS_PISTAS. De fábrica
    # solo se renombran, que es lo barato (ver mkv_remux.MODO_PISTAS_POR_DEFECTO).
    remux_track_mode: str = AJUSTES["remux_track_mode"].defecto
    # Nunca copiar por reflink un fichero compartido: sus ediciones se omiten. Apagado por defecto.
    remux_no_reflink_copies: bool = False
    recent_activity_limit: int = AJUSTES["recent_activity_limit"].defecto
    upload_max_concurrent: int = AJUSTES["upload_max_concurrent"].defecto
    ui_language: str = AJUSTES["ui_language"].defecto
    # Remote path mappings: [{"from": "/data/media", "to": "/mnt/emu-media"}]
    path_mappings: list[dict] = []


class SettingsUpdateRequest(BaseModel):
    # Secrets to remove: an empty value keeps the current one, so removing one
    # is asked for separately. Values: _CLEARABLE_KEYS, or "image_host_key:<id>".
    clear: Optional[list[str]] = None
    default_release_tag: Optional[str] = None
    upload_tags: Optional[list[str]] = None
    upload_tags_personal_release: Optional[list[str]] = None
    upload_tags_anonimos: Optional[list[str]] = None
    provider_priority_order: Optional[list[str]] = None
    tmdb_watch_region: Optional[str] = None
    tmdb_localize_series_titles: Optional[bool] = None
    tmdb_api_key: Optional[str] = None
    # Phase 11A
    emu_api_key: Optional[str] = None
    # {tracker id: API key} of the other trackers; empty leaves the saved one (removing it is `clear`).
    tracker_api_keys: Optional[dict[str, str]] = None
    # {tracker id: paused}, only the switches that changed: an old tab must not resume what another one paused.
    tracker_paused: Optional[dict[str, bool]] = None
    principal_tracker: Optional[str] = None
    # Los trackers que llegan cambian sus marcas; None: vuelven a las de eMuwarez.
    marcas_por_tracker: Optional[dict[str, Optional[TrackerTags]]] = None
    # qBittorrent
    qbit_url: Optional[str] = None
    qbit_tag: Optional[str] = None
    qbit_public_url: Optional[str] = None
    qbit_username: Optional[str] = None
    qbit_password: Optional[str] = None
    # Vacío deja el que haya, como la contraseña; quitarlo es qbit_qui_proxy_clear.
    qbit_qui_proxy_url: Optional[str] = None
    qbit_qui_proxy_clear: Optional[bool] = None
    # Image hosts
    image_hosts_enabled: Optional[list[str]] = None
    image_host_keys: Optional[dict] = None  # {host_id: api_key}
    emu_username: Optional[str] = None
    # Phase 10F
    uploadrr_timeout: Optional[int] = None
    # Accepts either a list of strings or a single CSV string (frontend may
    # submit either a textarea/CSV field or a parsed list).
    uploadrr_allowed_roots: Optional[list[str] | str] = None
    library_additional_roots: Optional[list[str]] = None
    # Phase 11A: notifications
    notify_discord_enabled: Optional[bool] = None
    notify_discord_webhook_url: Optional[str] = None
    notify_telegram_enabled: Optional[bool] = None
    notify_telegram_bot_token: Optional[str] = None
    notify_telegram_chat_id: Optional[str] = None
    notify_ui_enabled: Optional[bool] = None
    notify_ui_events: Optional[list[str]] = None
    notify_discord_events: Optional[list[str]] = None
    notify_telegram_events: Optional[list[str]] = None
    notify_lote_modo: Optional[str] = None
    notify_peticiones_modo: Optional[str] = None
    notify_app_url: Optional[str] = Field(None, max_length=500)
    series_ignore_specials: Optional[bool] = None
    sincronizar_al_volver_instancia: Optional[bool] = None
    emu_add_logo: Optional[bool] = None
    upload_sin_grupo: Optional[bool] = None
    requests_exclude_groups: Optional[bool] = None
    requests_excluded_groups: Optional[str] = Field(None, max_length=1000)
    emu_per_episode_screens: Optional[bool] = None
    template_personal_signature: Optional[bool] = None
    descripcion_plantilla: Optional[str] = Field(None, max_length=30000)
    remux_track_mode: Optional[str] = None
    remux_no_reflink_copies: Optional[bool] = None
    recent_activity_limit: Optional[int] = None
    upload_max_concurrent: Optional[int] = None
    ui_language: Optional[str] = None
    path_mappings: Optional[list[dict]] = None

    @field_validator("qbit_url", "qbit_qui_proxy_url")
    @classmethod
    def valid_qbit_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        # Empty clears the config; otherwise require a real http(s) URL (like
        # Radarr/Sonarr instances).
        if v and not re.match(r"^https?://[^\s/]+", v):
            raise ValueError(i18n.t("La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido"))
        return v


# Los secretos que un PUT /settings con `clear` puede quitar, y el ajuste de cada uno.
_CLEARABLE_KEYS = {a.campo: a.clave for a in AJUSTES.values() if a.borrable}
_IMAGE_KEY_PREFIX = "image_host_key:"


def _setting_to_clear(name: str) -> Optional[str]:
    """El ajuste que quita un nombre de `clear`, o None si no es borrable."""
    if name in _CLEARABLE_KEYS:
        return _CLEARABLE_KEYS[name]
    if name.startswith(_IMAGE_KEY_PREFIX):
        from emuwarr.services.image_hosts import IMAGE_HOSTS
        host_id = name[len(_IMAGE_KEY_PREFIX):]
        if any(h["id"] == host_id for h in IMAGE_HOSTS):
            return f"imghost.key.{host_id}"
    return None


def _normalize_allowed_roots(value: list[str] | str) -> list[str]:
    if isinstance(value, str):
        parts = value.split(",")
    else:
        parts = value
    return [p.strip() for p in parts if p and p.strip()]


def _read_path_mappings(conn) -> list[dict]:
    from emuwarr.services.path_mapping import get_path_mappings
    return get_path_mappings(conn)


def _clean_path_mappings(raw: list[dict]) -> list[dict]:
    """Keep only well-formed {from, to} entries with absolute paths, trimmed."""
    out: list[dict] = []
    for m in raw or []:
        if not isinstance(m, dict):
            continue
        frm = str(m.get("from") or "").strip()
        to = str(m.get("to") or "").strip()
        if frm and to:
            out.append({"from": frm, "to": to})
    return out


def _clean_event_csv(codes: list[str]) -> str:
    """Keep only known event codes, dedup, and store as a CSV. An empty
    selection is stored as "" (i.e. the channel receives no events) — which is
    distinct from the setting never having been saved (→ all events)."""
    seen = [c for c in dict.fromkeys(codes) if c in EVENT_TYPES]
    return ",".join(seen)


def _read_upload_tags(conn) -> list[str]:
    """Los grupos de subida guardados, con el de por defecto el primero."""
    default = leer_ajuste(conn, "default_release_tag")
    try:
        saved = json.loads(get_setting_canonical(conn, "upload_tags") or "[]")
    except ValueError:
        saved = []
    return list(dict.fromkeys([default, *saved]))


def _build_response(conn) -> SettingsResponse:
    raw_priority = get_setting_canonical(conn, "provider_priority_order")
    try:
        priority = json.loads(raw_priority) if raw_priority else _DEFAULT_PRIORITY
    except Exception:
        priority = _DEFAULT_PRIORITY

    # Los del registro: los sencillos ya convertidos y con su valor por
    # defecto; de cada secreto, si está puesto y (si se enseña) enmascarado.
    plain: dict = {}
    other_trackers: list[dict] = []
    for field, setting in AJUSTES.items():
        if setting.tracker:
            is_set, masked = estado_secreto(conn, field)
            tracker = TRACKERS[setting.tracker]
            other_trackers.append({"id": tracker.id, "nombre": tracker.nombre, "url": tracker.url,
                                   "configured": is_set, "masked": masked, "ids_checked": tracker.ids_checked})
        elif setting.tipo == SECRET:
            is_set, masked = estado_secreto(conn, field)
            plain[f"{setting.campo_estado}_configured"] = is_set
            if setting.enmascara:
                plain[f"{setting.campo_estado}_masked"] = masked
        else:
            plain[field] = leer_ajuste(conn, field)
    # El modo de pistas traduce el ajuste viejo de sí/no si el nuevo no está.
    plain["remux_track_mode"] = modo_pistas(conn)

    qbit_url = plain["qbit_url"]
    # qBittorrent is "configured" once a host is set (login is optional), o con el proxy de qui.
    qbit_configured = bool(qbit_url and qbit_url.strip()) or plain["qbit_qui_configured"]

    from emuwarr.services.image_hosts import IMAGE_HOSTS, get_enabled_hosts, get_host_key
    img_available = [{"id": h["id"], "label": h["label"], "needs_key": h["needs_key"], "url": h["url"], "favicon": h.get("favicon")} for h in IMAGE_HOSTS]
    img_enabled = get_enabled_hosts(conn)
    img_keys_configured = [h["id"] for h in IMAGE_HOSTS if (get_host_key(conn, h["id"]) or "").strip()]

    from ...services.library.carpeta import additional_library_roots
    raw_roots = get_setting_canonical(conn, "uploadrr.allowed_roots")
    if raw_roots is None:
        # Never configured — same default get_allowed_roots() enforces, so
        # what the user sees here always matches what real uploads use.
        allowed_roots = list(DEFAULT_ALLOWED_ROOTS)
    else:
        try:
            allowed_roots = json.loads(raw_roots) if raw_roots else []
            if not isinstance(allowed_roots, list):
                allowed_roots = []
        except Exception:
            allowed_roots = []

    return SettingsResponse(
        **plain,
        other_trackers=other_trackers,
        paused_trackers=[tr.id for tr in TRACKERS.values() if is_paused(conn, tr)],
        closed_trackers=[tr.id for tr in TRACKERS.values() if tr.closed],
        principal_in_use=principal(conn).id,
        upload_tags=_read_upload_tags(conn),
        upload_tags_personal_release=personal_release_groups(conn),
        upload_tags_anonimos=anonymous_groups(conn),
        marcas_por_tracker={tid: own_tags(conn, tid) for tid in TRACKERS if tid != EMU.id},
        provider_priority_order=priority,
        uploadrr_allowed_roots=allowed_roots,
        library_additional_roots=additional_library_roots(conn),
        qbit_configured=qbit_configured,
        image_hosts_available=img_available,
        image_hosts_enabled=img_enabled,
        image_host_keys_configured=img_keys_configured,
        notify_event_types=[{"code": c, "label": t(l)} for c, l in EVENT_TYPES.items()],
        notify_ui_events=sorted(channel_events(conn, "ui")),
        notify_discord_events=sorted(channel_events(conn, "discord")),
        notify_telegram_events=sorted(channel_events(conn, "telegram")),
        path_mappings=_read_path_mappings(conn),
    )


@router.get("/settings", response_model=SettingsResponse)
def get_settings(current_user: dict = Depends(require_auth)) -> SettingsResponse:
    with open_db() as conn:
        return _build_response(conn)


@router.put("/settings", response_model=SettingsResponse)
def update_settings(
    body: SettingsUpdateRequest,
    current_user: dict = Depends(require_auth),
) -> SettingsResponse:
    errors: list[str] = []

    if any("\r" in r or "\n" in r for r in body.library_additional_roots or []):
        errors.append(i18n.t("Escribe cada ruta de Biblioteca en una sola línea."))
    library_roots = list(dict.fromkeys(r.strip() for r in body.library_additional_roots or [] if r.strip()))
    if any(not r.startswith("/") or "\x00" in r for r in library_roots):
        errors.append(i18n.t("La ruta de la carpeta debe ser absoluta (empieza por /)"))

    if body.default_release_tag is not None:
        tag = body.default_release_tag.strip()
        if not tag:
            errors.append(i18n.t("default_release_tag no puede estar vacío"))
        elif any(c in tag for c in "/\\"):
            errors.append(i18n.t("default_release_tag no puede tener / ni \\"))

    if body.upload_tags is not None:
        if not all(t.strip() for t in body.upload_tags):
            errors.append(i18n.t("upload_tags no puede tener tags vacíos"))
        # El tag acaba en el nombre del fichero: con una barra sería otra carpeta.
        if any(c in t for t in body.upload_tags for c in "/\\"):
            errors.append(i18n.t("upload_tags no puede tener / ni \\"))

    if body.provider_priority_order is not None:
        codes = [c.strip() for c in body.provider_priority_order]
        invalid = [c for c in codes if c not in _VALID_PROVIDER_CODES]
        if invalid:
            errors.append(i18n.t("Códigos de provider inválidos: {codigos}", codigos=", ".join(invalid)))
        if len(codes) != len(set(codes)):
            errors.append(i18n.t("provider_priority_order contiene duplicados"))

    # Los valores que admite cada ajuste del registro (opciones, mínimo).
    for field, setting in AJUSTES.items():
        if setting.tipo == SECRET:
            continue
        setting_value = getattr(body, field)
        if setting_value is not None:
            error = error_de(setting, setting_value)
            if error:
                errors.append(error)

    # Aquí y no en un validador de pydantic: su 422 devuelve el valor recibido (`input`) y esta URL no debe volver
    # con una clave dentro.
    if body.qbit_public_url is not None:
        error = error_de_url_publica(body.qbit_public_url)
        if error:
            errors.append(error)
    if body.notify_app_url is not None:
        error = error_de_url_app(body.notify_app_url)
        if error:
            errors.append(error)

    without_tags = set(body.marcas_por_tracker or ()) - (set(TRACKERS) - {EMU.id})
    if without_tags:
        errors.append(i18n.t("marcas_por_tracker: trackers desconocidos: {trackers}",
                             trackers=", ".join(sorted(without_tags))))

    # TMDb es obligatoria: si se manda el campo, no puede quedar vacío (borrar la key sin poner una nueva no está
    # permitido). La de un tracker, eMuwarez también, se quita con `clear`; vacía, deja la que haya.
    if body.tmdb_api_key is not None and not body.tmdb_api_key.strip():
        errors.append(i18n.t("La API key de TMDb es obligatoria: no se puede guardar vacía"))

    without_key = set(body.tracker_api_keys or ()) - (set(TRACKERS) - {EMU.id})
    if without_key:
        errors.append(i18n.t("tracker_api_keys: trackers desconocidos: {trackers}",
                             trackers=", ".join(sorted(without_key))))

    # eMuwarez's own is refused below, when it is tested.
    for tr in TRACKERS.values():
        if tr.closed and ((body.tracker_api_keys or {}).get(tr.id) or "").strip():
            errors.append(i18n.t("{nombre} ha cerrado: no se guarda ninguna clave suya.", nombre=tr.nombre))

    not_trackers = set(body.tracker_paused or ()) - set(TRACKERS)
    if not_trackers:
        errors.append(i18n.t("tracker_paused: trackers desconocidos: {trackers}", trackers=", ".join(sorted(not_trackers))))

    unknown = [n for n in body.clear or [] if _setting_to_clear(n) is None]
    if unknown:
        errors.append(i18n.t("No se puede quitar: {nombres}", nombres=", ".join(unknown)))

    if errors:
        raise HTTPException(
            status_code=422,
            detail="; ".join(errors),
        )

    with open_db() as conn:
        groups_before = excluded_groups(conn)
        # Live-validate any new TMDb/eMuwarez key BEFORE writing anything else —
        # an invalid key must abort the whole save, not just that field.
        key_errors: list[str] = []

        # Only a new choice is checked: the form sends the saved one back, also in the save that removes its key.
        chosen = TRACKERS.get(body.principal_tracker or "")
        if chosen and chosen.id != leer_ajuste(conn, "principal_tracker"):
            new_key = body.emu_api_key if chosen is EMU else (body.tracker_api_keys or {}).get(chosen.id)
            kept = saved_tracker_key(conn, chosen) and f"{chosen.id}_api_key" not in (body.clear or [])
            if chosen.closed or not chosen.ids_checked or not ((new_key or "").strip() or kept):
                raise HTTPException(status_code=422, detail=i18n.t(
                    "{nombre} no puede ser el tracker principal: hace falta su clave y que se pueda subir allí.",
                    nombre=chosen.nombre))

        # The stored qBittorrent password only goes to the WebUI it was typed for: pointing qbit_url elsewhere needs a
        # new one, or an explicit «Quitar», so the uploads and «Probar conexión» never post it to the new host and the
        # user is told instead of losing it silently. Emptying the URL (qBittorrent removed) just forgets it. Checked
        # first, so a refused save doesn't spend the TMDb/eMuwarez key tests.
        qbit_antes = leer_ajuste(conn, "qbit_url") or ""
        # A new URL with `user:password@` would be stored and shown verbatim; one saved by an earlier version still
        # saves unchanged (the form always sends it back).
        if body.qbit_url is not None and body.qbit_url.strip() != qbit_antes.strip():
            if lleva_credenciales(body.qbit_url):
                raise HTTPException(status_code=422, detail=i18n.t(ERROR_URL_QBIT_CON_CREDENCIALES))
            if has_query_or_fragment(body.qbit_url):
                raise HTTPException(status_code=422, detail=i18n.t(ERROR_URL_CON_PARAMETROS))
            if url_ilegible(body.qbit_url):
                raise HTTPException(status_code=422, detail=i18n.t(
                    "La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido"))
        if has_query_or_fragment(body.qbit_qui_proxy_url):  # a secret: the form only sends it when it is typed anew
            raise HTTPException(status_code=422, detail=i18n.t(ERROR_URL_CON_PARAMETROS))
        qbit_movido = (body.qbit_url is not None and bool(body.qbit_url.strip() or qbit_antes.strip())
                       and not misma_webui(body.qbit_url, qbit_antes))
        if (qbit_movido and body.qbit_url.strip() and not (body.qbit_password or "").strip()
                and "qbit_password" not in (body.clear or []) and get_setting_canonical(conn, "qbit.password")):
            raise HTTPException(status_code=422,
                                detail=i18n.t("Escribe la contraseña de qBittorrent: la guardada es de otra URL"))

        tmdb_candidate = body.tmdb_api_key.strip() if body.tmdb_api_key else None
        if tmdb_candidate:
            result = test_tmdb_connection(api_key=tmdb_candidate, conn=conn)
            if not result.get("ok"):
                key_errors.append(i18n.t("API key de TMDb inválida: {motivo}", motivo=result.get("message")))

        emu_candidate = body.emu_api_key.strip() if body.emu_api_key else None
        if emu_candidate:
            # enforce_rate_limit=False: this is a save precondition, not the
            # "Probar conexión" button — it must not collide with its throttle.
            result = test_emuwarez_connection(api_key=emu_candidate, conn=conn, enforce_rate_limit=False)
            if not result.get("ok"):
                key_errors.append(i18n.t("No se ha guardado la API key de eMuwarez: {motivo}", motivo=result.get("message")))

        if key_errors:
            raise HTTPException(
                status_code=422,
                detail="; ".join(key_errors),
            )

        # The key tests above go over the network: with the write lock held, qBittorrent's URL must still be the one this
        # save was checked against. If another save moved it, writing now would bring the old one back, or join it to
        # a password typed for the other.
        qbit_same = begin_write_if_same(conn, "qbit_url", qbit_antes)
        if not qbit_same and (body.qbit_url is not None or body.qbit_username is not None or body.qbit_password):
            raise HTTPException(status_code=409, detail=i18n.t(
                "Otro cambio ha guardado otra URL de qBittorrent mientras tanto: no se ha guardado nada. Recarga la "
                "página y vuelve a intentarlo."))

        had_key = {tr.id for tr in TRACKERS.values() if saved_tracker_key(conn, tr)}
        # Antes que las escrituras: si llega a la vez un valor nuevo, gana ese.
        for name in body.clear or []:
            clear_setting(conn, _setting_to_clear(name))

        # Los del registro, ya validados. Un secreto vacío deja el que haya
        # (quitarlo es `clear`); el de TMDb ni llega aquí vacío.
        for field, setting in AJUSTES.items():
            setting_value = (body.tracker_api_keys or {}).get(setting.tracker) if setting.tracker else getattr(body, field)
            if setting_value is None or (setting.tipo == SECRET and not setting_value.strip()):
                continue
            escribir_ajuste(conn, field, setting_value)
        for tr in TRACKERS.values():
            paused = is_paused(conn, tr)
            wanted = (body.tracker_paused or {}).get(tr.id, paused)
            # Without a key there is nothing to pause: a new one must not start paused by a leftover (a restored backup
            # keeps the switch but not the key).
            asked = wanted and (tr.id in had_key or not paused)
            wanted = asked and bool(saved_tracker_key(conn, tr))
            if wanted != paused:
                set_paused(conn, tr, wanted)
        if qbit_movido and not (body.qbit_password or "").strip():
            set_setting(conn, "qbit.password", "")

        # Después de escribir el proxy de qui: si llegan los dos, gana quitarlo.
        if body.qbit_qui_proxy_clear:
            set_setting(conn, "qbit.qui_proxy_url", "")

        if body.remux_track_mode is not None:
            # El ajuste viejo de sí/no se deja escrito y a la par. modo_pistas()
            # ya no lo mira cuando existe el nuevo, pero sigue siendo lo que lee
            # cualquier instalación que se vuelva atrás a una versión anterior,
            # y encontrárselo congelado en el valor de antes sería peor que
            # traducirlo.
            set_setting(conn, "remux.reorder_tracks",
                        "true" if reordena(body.remux_track_mode) else "false")

        if body.upload_tags is not None:
            tags = list(dict.fromkeys(t.strip() for t in body.upload_tags))
            set_setting(conn, "upload_tags", json.dumps(tags, ensure_ascii=False))

        if body.upload_tags_personal_release is not None or body.upload_tags_anonimos is not None:
            save_groups(conn, personal_release=body.upload_tags_personal_release,
                        anon_groups=body.upload_tags_anonimos)

        for tracker, tracker_tags in (body.marcas_por_tracker or {}).items():
            save_own_tags(conn, tracker, tracker_tags and tracker_tags.model_dump())

        if body.provider_priority_order is not None:
            codes = [c.strip() for c in body.provider_priority_order]
            set_setting(conn, "provider_priority_order", json.dumps(codes, ensure_ascii=False))

        if body.image_hosts_enabled is not None or body.image_host_keys is not None:
            from emuwarr.services.image_hosts import set_config, get_enabled_hosts
            enabled = body.image_hosts_enabled if body.image_hosts_enabled is not None else get_enabled_hosts(conn)
            set_config(conn, enabled, body.image_host_keys or {})

        if body.library_additional_roots is not None:
            set_setting(conn, "library.additional_roots", json.dumps(library_roots, ensure_ascii=False))
        if body.uploadrr_allowed_roots is not None:
            normalized = _normalize_allowed_roots(body.uploadrr_allowed_roots)
            set_setting(conn, "uploadrr.allowed_roots", json.dumps(normalized, ensure_ascii=False))

        if body.notify_ui_events is not None:
            set_setting(conn, "notify.ui.events", _clean_event_csv(body.notify_ui_events))

        if body.notify_discord_events is not None:
            set_setting(conn, "notify.discord.events", _clean_event_csv(body.notify_discord_events))

        if body.notify_telegram_events is not None:
            set_setting(conn, "notify.telegram.events", _clean_event_csv(body.notify_telegram_events))

        if body.path_mappings is not None:
            set_setting(conn, "library.path_mappings",
                        json.dumps(_clean_path_mappings(body.path_mappings), ensure_ascii=False))

        conn.commit()
        if excluded_groups(conn) != groups_before:
            from ...services import requests
            requests.rematch_in_background()
        # After the commit: a failed save keeps the old language.
        if body.ui_language is not None:
            set_language(body.ui_language)
        # Log WHICH settings changed (names only — never values, some are secrets).
        changed = sorted(body.model_dump(exclude_none=True).keys())
        if changed:
            logger.info("Ajustes guardados: %s", ", ".join(changed))
        return _build_response(conn)
