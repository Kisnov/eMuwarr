"""Setup wizard service.

Orchestrates the multi-step first-run flow and delegates to auth_service /
services/settings.py for persistence. All functions receive an open connection
and do NOT commit — the caller commits.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from emuwarez_uploadrr.database import get_state, set_state
from emuwarez_uploadrr.i18n import t
from emuwarez_uploadrr.services.instances import list_instances

from .auth_service import admin_exists, create_user
from ...services import novedades
from ...integrations.qbittorrent import misma_webui
from ...services.settings import get_configured, get_setting_canonical, is_paused, saved_tracker_key, set_paused, set_setting
from ...services.trackers import EMU, TRACKERS, para_subir


class SetupError(Exception):
    """Raised when a setup step precondition fails."""


# Los pasos opcionales que la interfaz recorre tras TMDb, en orden.
OPTIONAL_STEPS = ("qbit", "providers", "imagehosts")
_STEP_ORDER = (*OPTIONAL_STEPS, "complete")


def _advance_step(conn: sqlite3.Connection, step: str) -> None:
    """Apunta hasta qué paso opcional llegó el asistente, para retomarlo ahí
    tras recargar. Solo avanza: repetir un paso no hace volver atrás."""
    current = get_state(conn, "wizard_step")
    if current in _STEP_ORDER and _STEP_ORDER.index(current) >= _STEP_ORDER.index(step):
        return
    set_state(conn, "wizard_step", step)


def get_setup_state(conn: sqlite3.Connection) -> dict:
    """Read all setup flags and return a unified state dict."""
    instances = list_instances(conn)
    radarr = sum(1 for i in instances if i.type == "radarr")
    sonarr = sum(1 for i in instances if i.type == "sonarr")
    return {
        "initialized": get_state(conn, "initialized") == "true",
        "admin_configured": admin_exists(conn),
        "tmdb_configured": get_configured(conn, "tmdb.api_key"),
        # Any tracker it can upload to will do: none is required on its own.
        "tracker_configured": bool(para_subir(conn)),
        "radarr_instances": radarr,
        "sonarr_instances": sonarr,
        "wizard_step": get_state(conn, "wizard_step"),
    }


def tracker_options() -> list[dict[str, str]]:
    """The trackers the wizard's step offers: those it can upload to once they have a key, eMuwarez first. Fixed data
    of the app's own files, so it can be public like the rest of the status."""
    return [{"id": t.id, "name": t.nombre, "url": t.url} for t in TRACKERS.values()
            if t.ids_checked and not t.closed]


def next_step(state: dict) -> Optional[str]:
    """Resume order: admin -> emu (the tracker step) -> instances -> tmdb -> (qbit -> providers ->
    imagehosts) -> complete.
    'welcome' is frontend-only (shown once before an admin exists).
    One tracker (any) and TMDb are mandatory — both setup_emu()/setup_tmdb()
    and setup_complete() require a live-tested, working key, so neither can be
    skipped or bypassed. Instances and Uploadrr (no dedicated wizard step;
    configurable later from Settings) remain optional/skippable. This
    resume order only decides which unconfigured step to land on if the
    wizard is reopened mid-flow. The optional steps after TMDb can't be told
    from the configuration (each one can be skipped), so setup_tmdb/
    setup_qbit/setup_imghosts record the one reached in `wizard_step`.

    `initialized` is checked right after `admin_configured` (not last) —
    once setup has actually been completed, it must never route back into
    the wizard just because some step's key was removed since; otherwise it would forever short-circuit this
    chain and make next_step() claim the wizard isn't done.
    """
    if not state["admin_configured"]:
        return "admin"
    if state["initialized"]:
        return None
    if not state["tracker_configured"]:
        return "emu"
    # Antes que las instancias: se pueden saltar, y el paso ya apuntado vale
    # más que volver a pedirlas. TMDb sigue siendo lo primero.
    step = state.get("wizard_step")
    if step in _STEP_ORDER:
        return step if state["tmdb_configured"] else "tmdb"
    if state["radarr_instances"] == 0 and state["sonarr_instances"] == 0:
        return "instances"
    if not state["tmdb_configured"]:
        return "tmdb"
    return "complete"


def setup_admin(conn: sqlite3.Connection, username: str, password: str) -> int:
    """Create the first admin user. Raises SetupError if one already exists."""
    # El bloqueo de escritura antes de comprobar: dos peticiones a la vez no pueden crear dos admins.
    conn.execute("BEGIN IMMEDIATE")
    if admin_exists(conn):
        conn.rollback()
        raise SetupError(t("Ya existe un usuario administrador"))
    user_id = create_user(conn, username, password, role="admin")
    return user_id


def setup_tmdb(
    conn: sqlite3.Connection,
    api_key: str,
    region: str = "ES",
    localize_series_titles: Optional[bool] = None,
) -> None:
    if not api_key.strip():
        raise SetupError(t("La API key de TMDb no puede estar vacía"))
    api_key = api_key.strip()
    from emuwarez_uploadrr.services.integration_tests import test_tmdb_connection
    result = test_tmdb_connection(api_key=api_key, conn=conn)
    if not result.get("ok"):
        raise SetupError(result.get("message") or t("API key de TMDb inválida"))
    set_setting(conn, "tmdb.api_key", api_key)
    if region and region.strip():
        set_setting(conn, "tmdb_watch_region", region.strip())
    if localize_series_titles is not None:
        set_setting(conn, "tmdb.localize_series_titles", "true" if localize_series_titles else "false")
    _advance_step(conn, "qbit")


def setup_qbit(
    conn: sqlite3.Connection,
    url: str,
    username: Optional[str] = "",
    password: Optional[str] = "",
    tag: Optional[str] = "",
) -> None:
    """Store the qBittorrent WebUI config. Skippable — an empty url means the
    user didn't configure a torrent client in the wizard.

    The port goes INSIDE the url (http://host:8080); it stopped being a field
    of its own because having it apart only meant typing it twice and made
    "the port in the url doesn't match the WebUI's" a real, invisible failure.
    `tag` is the label qBittorrent puts on the torrent so you can tell your
    uploads apart; empty means don't tag."""
    from ...integrations.base import (
        ERROR_URL_CON_PARAMETROS, has_query_or_fragment, lleva_credenciales, url_ilegible,
    )
    from ...services.ajustes_registro import ERROR_URL_QBIT_CON_CREDENCIALES
    if (url or "").strip() != (get_setting_canonical(conn, "qbit.url") or "").strip():
        if lleva_credenciales(url):
            raise SetupError(t(ERROR_URL_QBIT_CON_CREDENCIALES))
        if has_query_or_fragment(url):
            raise SetupError(t(ERROR_URL_CON_PARAMETROS))
        if url_ilegible(url):
            raise SetupError(t("La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido"))
    _advance_step(conn, "providers")
    if not url or not url.strip():
        return
    # A stored password only goes to the WebUI it was typed for: another URL without one forgets it.
    if not password and not misma_webui(url, get_setting_canonical(conn, "qbit.url")):
        set_setting(conn, "qbit.password", "")
    set_setting(conn, "qbit.url", url.strip())
    set_setting(conn, "qbit.username", (username or "").strip())
    set_setting(conn, "qbit.tag", (tag or "").strip())
    if password:
        set_setting(conn, "qbit.password", password)


def setup_providers(conn: sqlite3.Connection) -> None:
    """Apunta que el paso de proveedores de metadatos está hecho (el orden se guarda aparte, con PUT /settings), para
    que una recarga retome en el de imágenes y no vuelva a este."""
    _advance_step(conn, "imagehosts")


def setup_imghosts(
    conn: sqlite3.Connection,
    enabled: Optional[list] = None,
    keys: Optional[dict] = None,
) -> None:
    """Store the image-host selection. Skippable: saltarse el paso (enabled None) deja la lista de una instalación
    nueva (Pixhost); una lista vacía enviada a propósito se guarda tal cual."""
    from ...services.image_hosts import get_enabled_hosts, set_config
    set_config(conn, get_enabled_hosts(conn) if enabled is None else enabled, keys or {})
    _advance_step(conn, "complete")


def setup_emu(conn: sqlite3.Connection, api_key: str, tracker: str = EMU.id) -> None:
    """Stores the first tracker's key (`tracker`, eMuwarez unless told another), once it works."""
    chosen = TRACKERS.get(tracker)
    if chosen is None or not chosen.ids_checked or chosen.closed:
        raise SetupError(t("Tracker desconocido: {tracker}.", tracker=repr(tracker)))
    if not api_key.strip():
        raise SetupError(t("La API key no puede estar vacía"))
    api_key = api_key.strip()
    from emuwarez_uploadrr.services.integration_tests import test_emuwarez_connection
    result = test_emuwarez_connection(api_key=api_key, conn=conn, enforce_rate_limit=False, tracker=chosen.id)
    if not result.get("ok"):
        raise SetupError(result.get("message") or t("API key de {nombre} inválida", nombre=chosen.nombre))
    had_key = saved_tracker_key(conn, chosen)
    set_setting(conn, chosen.clave("api_key"), api_key)
    if not had_key and is_paused(conn, chosen):  # left by a restored backup, which keeps the switch but not the key
        set_paused(conn, chosen, False)


def setup_add_instance(
    conn: sqlite3.Connection,
    instance_type: str,
    name: str,
    url: str,
    api_key: str,
    is_4k: bool = False,
    is_anime: bool = False,
) -> int:
    """Add a Radarr/Sonarr instance during setup.

    Verifies the connection before persisting, same as the main app's
    POST /instances (services/instances.py::add_instance) — the wizard's
    frontend already re-tests before calling this, but this is the real
    guarantee: a well-formed but unreachable/unauthorized instance must
    never be saved, from either entry point."""
    from emuwarez_uploadrr.services.instances import add_instance, set_instance_flags
    instance_id = add_instance(conn, instance_type, name, url, api_key, test_connection=True)
    if is_4k or is_anime:
        set_instance_flags(instance_id, is_4k=is_4k, is_anime=is_anime, conn=conn)
    return instance_id




def setup_complete(conn: sqlite3.Connection) -> None:
    """Mark setup as complete. admin/a tracker/TMDb are hard requirements —
    setup_tmdb()/setup_emu() already live-test the key before it's ever
    marked configured, so this is a second, server-side guarantee that
    can't be bypassed by calling this endpoint directly without going
    through those steps. Instances/Uploadrr/nomenclature stay optional,
    each with its own skip control in the wizard UI."""
    state = get_setup_state(conn)
    missing = [
        name for name, ok in (
            ("admin", state["admin_configured"]),
            ("tracker", state["tracker_configured"]),
            ("tmdb", state["tmdb_configured"]),
        ) if not ok
    ]
    if missing:
        raise SetupError(t("Pasos pendientes: {pasos}", pasos=", ".join(missing)))
    ya_estaba = get_state(conn, "initialized") == "true"
    set_state(conn, "initialized", "true")
    # A new install has nothing «new» to be told about: the pop-up is for installs that update. A repeated call on an
    # installed one must not swallow the notice that is waiting.
    if not ya_estaba:
        novedades.marcar_vista(conn)
