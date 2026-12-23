"""Connection test helpers for external integrations (Phase 10C).

Safety rules:
- Read-only operations only.
- API keys are never returned or logged in full.
- No writes to TMDb, eMuwarez, Radarr or Sonarr.
- No eMuwarez request creation.
- No torrent uploads.
- test_uploadrr_connection() (Phase 10F) only checks filesystem paths — it
  never executes Uploadrr, never reads config.yaml secrets, and never
  spawns a subprocess.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from .. import i18n
from ..integrations import http_cliente
from ..integrations.base import tapar_claves, texto_de_error, url_sin_claves
from ..integrations.error_messages import (
    connection_failure_message, http_error_message, is_public, one_line, site_of,
)
from .settings import ajuste_de_tracker
from .trackers import EMU, TRACKERS, obtener

logger = logging.getLogger(__name__)

_TIMEOUT = 10  # seconds — short timeout for connection probes
# The wall-clock limit of a whole probe's network part, DNS included: httpx's timeout only bounds each phase once a
# socket exists, and a stuck resolver would otherwise hold the probe (and whoever waits for it) for minutes. A tracker
# probe may send twice (Bearer, then ?api_token=): both share this limit, counted only while a send is in flight, so
# the limiter's wait before either send (rate_limited when too long) never shows as a timeout.
PLAZO_PRUEBA = _TIMEOUT + 5
_CABECERAS_PRUEBA = {"Accept": "application/json", "User-Agent": "emuwarr/3"}

# «Probar conexión»: una prueba a la vez por tracker. Al tracker ya lo protege el limitador compartido.
_PRUEBA_EN_CURSO = {id_: threading.Lock() for id_ in TRACKERS}


def _ok(service: str, status: str = "connected", message: Optional[str] = None, details: Optional[dict] = None) -> dict:
    return {"ok": True, "service": service, "status": status, "message": message or i18n.t("Conexión correcta"),
            "details": details or {}}


def _fail(service: str, status: str, message: str, details: Optional[dict] = None) -> dict:
    return {"ok": False, "service": service, "status": status, "message": message, "details": details or {}}


def _con_plazo_de_prueba(limite: float, llamada):
    """`llamada` (one HTTP send) bounded by the probe's deadline `limite` (a `time.monotonic()` value), DNS included.
    Past it, an `http_cliente.ErrorConexion` marked as a timeout, which each probe already turns into its message."""
    restante = limite - time.monotonic()
    if restante <= 0:
        raise http_cliente.ErrorConexion("plazo de la prueba agotado", tiempo_agotado=True)
    try:
        return http_cliente.con_plazo(llamada, restante)
    except http_cliente.PlazoAgotado:
        raise http_cliente.ErrorConexion("plazo de la prueba agotado", tiempo_agotado=True) from None


# ---------------------------------------------------------------------------
# qBittorrent
# ---------------------------------------------------------------------------

def _setting(conn, key: str) -> Optional[str]:
    if conn is None:
        return None
    from .settings import get_setting_canonical
    return get_setting_canonical(conn, key)


# The status of a qBittorrent that connects but doesn't see an uploads folder (the frontend shows it as a warning).
UPLOADS_FOLDER_NOT_SEEN = "uploads_folder_not_seen"


def _remaps_path(conn, folder: str) -> bool:
    if conn is None:
        return False
    from .uploadrr_config import default_uploadrr_config_path, qbit_remaps_path
    from .uploadrr_contract import get_runtime_settings
    try:
        return qbit_remaps_path(default_uploadrr_config_path(get_runtime_settings(conn)["uploadrr_path"]), folder)
    except OSError:
        return False


def test_qbit_connection(
    url: Optional[str] = None,
    port: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    qui_proxy_url: Optional[str] = None,
    *,
    conn=None,
) -> dict:
    """Validate host + login against the qBittorrent WebUI. Falls back to the
    stored config (settings.qbit.*) for any field left None. Read-only there.

    Once connected it also asks whether qBittorrent finds the uploads folders at the same path as here, with an empty
    folder made in each for the moment (upload_folder.visibility_probes). If it doesn't, what it should seed from there
    never does: still ok (it did connect), with the status `UPLOADS_FOLDER_NOT_SEEN` and the folders in the message. Not
    asked about a folder the user's config.yaml gives qBittorrent with another path."""
    from ..integrations.qbittorrent import misma_webui, qbit_test_connection
    from .upload_folder import visibility_probes

    # Con el proxy de qui se prueba ese, como hará la subida; "" pide no usarlo.
    _qui = qui_proxy_url if qui_proxy_url is not None else _setting(conn, "qbit.qui_proxy_url")
    if _qui and str(_qui).strip():
        url, port, username, password = str(_qui).strip(), None, "", ""

    _url = url if url is not None else _setting(conn, "qbit.url")
    # El puerto ya no es un ajuste propio: va dentro de qbit.url, y
    # qbit_test_connection acepta una url que ya lo trae. El parámetro sigue
    # existiendo para quien quiera probar una combinación suelta sin guardarla.
    _port = port
    # The stored credentials only go to the stored WebUI: another URL brings its own, or the password would be posted
    # to whatever host the request names. Decided on the final target (URL and port joined), so a port alone can't
    # point the stored URL elsewhere.
    guardadas = misma_webui(_url, _setting(conn, "qbit.url"), _port)
    _user = username if username is not None else (_setting(conn, "qbit.username") if guardadas else None)
    _pass = password if password is not None else (_setting(conn, "qbit.password") if guardadas else None)

    if not _url or not str(_url).strip():
        return _fail("qbittorrent", "not_configured", i18n.t("qBittorrent no configurado"))
    if password is None and not guardadas and _setting(conn, "qbit.password"):
        return _fail("qbittorrent", "not_configured",
                     i18n.t("Escribe la contraseña de qBittorrent: la guardada es de otra URL"))

    with visibility_probes(skip=lambda folder: _remaps_path(conn, folder)) as probes:
        result = qbit_test_connection(_url, _port, _user or "", _pass or "", folders=list(probes))
    if result.get("ok"):
        ver = (result.get("version") or "").strip()
        # qBittorrent already reports its version with a leading "v" ("v5.2.3"),
        # so only add one when it is missing (never render "vv5.2.3").
        label = ver if ver.lower().startswith("v") else f"v{ver}"
        unseen = [probes[p] for p, seen in (result.get("folders") or {}).items() if seen is False]
        if unseen:
            return _ok("qbittorrent", UPLOADS_FOLDER_NOT_SEEN,
                       i18n.t("Conecta, pero qBittorrent no encuentra la carpeta de subidas {rutas}: lo que tenga que "
                              "sembrar desde ella no se sembrará. Los dos contenedores tienen que verla en la misma ruta "
                              "(UPLOADRR_UPLOADS_DIR) y con permisos para leerla.",
                              rutas=", ".join(unseen)),
                       details={**({"version": ver} if ver else {}), "folders_not_seen": unseen})
        return _ok("qbittorrent", message=i18n.t("Conexión correcta ({version})", version=label) if ver else None,
                   details={"version": ver} if ver else None)
    return _fail("qbittorrent", "connection_error", result.get("error") or i18n.t("No se pudo conectar"))


# ---------------------------------------------------------------------------
# Image hosts
# ---------------------------------------------------------------------------

def test_imghost_connection(host_id: str, api_key: Optional[str] = None, *, conn=None) -> dict:
    """Reachability test for an image host. Falls back to the stored key."""
    from .image_hosts import test_image_host, get_host_key, host_meta

    meta = host_meta(host_id)
    label = meta["label"] if meta else host_id
    key = api_key if api_key is not None else (get_host_key(conn, host_id) if conn is not None else None)
    result = test_image_host(host_id, key)
    # Responde, pero la clave no se ha podido comprobar: no se da por buena.
    if result.get("ok") and meta and meta["needs_key"] and not result.get("key_checked"):
        return _fail("imghost", "key_unchecked",
                     i18n.t("{label} responde, pero no se ha podido comprobar la API key", label=label)
                     + (f": {result['key_error']}" if result.get("key_error") else ""),
                     details={"host": host_id})
    if result.get("ok"):
        return _ok("imghost", message=i18n.t("{label} responde", label=label), details={"host": host_id})
    return _fail("imghost", "connection_error", result.get("error") or i18n.t("{label} no responde", label=label),
                 details={"host": host_id})


# ---------------------------------------------------------------------------
# TMDb
# ---------------------------------------------------------------------------

def test_tmdb_connection(
    api_key: Optional[str] = None,
    language: str = "es-ES",
    region: str = "ES",
    *,
    conn=None,
) -> dict:
    """Probe TMDb API using GET /3/configuration (read-only, no side effects).

    If api_key is None, reads the stored key from DB.
    Never returns or logs the full key.
    """
    _key = api_key
    if not _key and conn is not None:
        from .settings import get_setting_canonical
        _key = get_setting_canonical(conn, "tmdb.api_key")

    if not _key or not _key.strip():
        return _fail("tmdb", "not_configured", i18n.t("TMDb API key no configurada"))

    _key = _key.strip()
    url = f"https://api.themoviedb.org/3/configuration?api_key={urllib.parse.quote(_key)}&language={urllib.parse.quote(language)}"
    try:
        resp = _con_plazo_de_prueba(time.monotonic() + PLAZO_PRUEBA, lambda: http_cliente.pedir(
            "GET", url, cabeceras=_CABECERAS_PRUEBA, timeout=_TIMEOUT, solo_seguras=True))
        return _ok("tmdb", details={"http_status": resp.status_code})
    except http_cliente.ErrorHTTP as exc:
        if exc.status in (401, 403):
            return _fail("tmdb", "invalid_key", i18n.t("API key de TMDb inválida o no autorizada"))
        logger.warning("Prueba de TMDb: HTTP %s: %s", exc.status, one_line(tapar_claves(exc.texto(), _key))[:300])
        return _fail("tmdb", "connection_error", http_error_message(exc.status, "TMDb"))
    except http_cliente.ErrorConexion as exc:
        logger.warning("Prueba de TMDb: sin respuesta: %s", one_line(tapar_claves(exc.motivo, _key)))
        if exc.tiempo_agotado:
            return _fail("tmdb", "timeout", connection_failure_message("TMDb", exc, public=True))
        return _fail("tmdb", "connection_error", connection_failure_message("TMDb", exc, public=True))
    except Exception as exc:
        return _fail("tmdb", "unexpected_error", i18n.t("Error inesperado: {tipo}", tipo=type(exc).__name__))


# ---------------------------------------------------------------------------
# eMuwarez
# ---------------------------------------------------------------------------

def test_emuwarez_connection(
    api_key: Optional[str] = None,
    *,
    conn=None,
    enforce_rate_limit: bool = True,
    tracker: str = EMU.id,
) -> dict:
    """Probe a UNIT3D tracker (eMuwarez unless `tracker` says another) using GET /api/torrents/filter?perPage=1
    (read-only). Only a JSON page with a `data` list counts: a 200 from a maintenance or anti-bot page doesn't.

    If api_key is None, reads the stored key from DB. The URL is always the tracker's fixed one, like every sync and upload.
    Never creates requests. Never uploads torrents.

    enforce_rate_limit=False lets it run alongside another probe of the same tracker — used when this is called as an
    internal precondition (validating a key before saving it, the checks before each upload) rather than from the
    "Probar conexión" button, which runs one probe at a time per tracker.
    """
    t = obtener(tracker)
    servicio, nombre = ("emuwarez" if t is EMU else t.id), t.nombre
    _key = api_key
    _base = t.url

    if conn is not None and not _key:
        _key = ajuste_de_tracker(conn, "api_key", t.id)

    if not _key or not _key.strip():
        return _fail(servicio, "not_configured", i18n.t("API key de {nombre} no configurada", nombre=nombre))

    _key = _key.strip()

    # Va por el cliente de eMuwarez, como consulta interactiva: espera su turno en el mismo limitador que el resto y
    # un 429 pausa a todos.
    from ..integrations import cliente_unit3d, emu
    from ..integrations.base import IntegrationError

    # Network time already spent by earlier sends. The client takes a limiter turn before each send (the api_token
    # retry too), and that wait must not eat into the network's limit.
    gastado = [0.0]

    def enviar(metodo, url, cabeceras):
        inicio = time.monotonic()
        try:
            return _con_plazo_de_prueba(inicio + PLAZO_PRUEBA - gastado[0], lambda: http_cliente.pedir(
                metodo, url, cabeceras={"Accept": "application/json", **cabeceras}, timeout=_TIMEOUT,
                solo_seguras=True))
        finally:
            gastado[0] += time.monotonic() - inicio

    en_curso = _PRUEBA_EN_CURSO[t.id] if enforce_rate_limit else None
    if en_curso is not None and not en_curso.acquire(blocking=False):
        return _fail(servicio, "busy", i18n.t("Ya hay una prueba de {nombre} en curso.", nombre=nombre))
    try:
        resp = emu.cliente(_key, _base, enviar, tracker=t.uploadrr).pedir("GET", "/api/torrents/filter", {"perPage": 1})
    except IntegrationError as exc:  # el limitador: habría que esperar demasiado
        return _fail(servicio, "rate_limited", texto_de_error(exc, _key))
    except http_cliente.ErrorHTTP as exc:
        mensaje = emu.mensaje_de_rechazo(exc, nombre)
        if exc.status == 401 and exc.tipo_respuesta == cliente_unit3d.JSON:
            return _fail(servicio, "invalid_key", mensaje)
        if exc.status == 429:  # the tracker is busy, not refusing the key
            return _fail(servicio, "rate_limited", mensaje)
        if mensaje:
            return _fail(servicio, "rejected", mensaje)
        logger.warning("Prueba de %s: HTTP %s: %s", nombre, exc.status, one_line(tapar_claves(exc.texto(), _key))[:300])
        return _fail(servicio, "connection_error", http_error_message(exc.status, nombre))
    except http_cliente.ErrorConexion as exc:
        logger.warning("Prueba de %s (%s): sin respuesta: %s", nombre, url_sin_claves(_base),
                       one_line(tapar_claves(exc.motivo, _key)))
        return _fail(servicio, "timeout" if exc.tiempo_agotado else "connection_error",
                     connection_failure_message(nombre, exc, public=is_public(site_of(_base))))
    except Exception as exc:
        return _fail(servicio, "unexpected_error", i18n.t("Error inesperado: {tipo}", tipo=type(exc).__name__))
    finally:
        if en_curso is not None:
            en_curso.release()
    try:
        cuerpo = json.loads(resp.content)
    except ValueError:
        cuerpo = None
    if not (isinstance(cuerpo, dict) and isinstance(cuerpo.get("data"), list)):
        return _fail(servicio, "unexpected_response",
                     i18n.t("{nombre} ha respondido, pero no la API (¿mantenimiento o una comprobación anti-bot?)",
                            nombre=nombre))
    # La búsqueda solo lee: una clave sin permiso de subida también pasa.
    return _ok(servicio, message=i18n.t("Lectura correcta; el permiso de subida no se comprueba"),
               details={"base_url": url_sin_claves(_base), "http_status": resp.status_code, "solo_lectura": True})


# ---------------------------------------------------------------------------
# Radarr / Sonarr
# ---------------------------------------------------------------------------

_VALID_ARR_KINDS = frozenset({"radarr", "sonarr"})


def _arr_content_visibility(kind: str, base_url: str, api_key: str) -> dict:
    """Check whether the ARR's root folders are visible on THIS app's filesystem
    (i.e. the media volume is mounted into the container the same way). Returns
    {visible: bool|None, roots: [{path, exists}]}. visible=None means it
    couldn't be determined (root folders unreadable)."""
    try:
        if kind == "radarr":
            from ..integrations.radarr import get_root_folders
        else:
            from ..integrations.sonarr import get_root_folders
        folders = get_root_folders(base_url, api_key)
    except Exception:
        return {"visible": None, "roots": []}
    roots = []
    for f in folders or []:
        p = f.get("path") if isinstance(f, dict) else None
        if p:
            roots.append({"path": p, "exists": os.path.isdir(p)})
    visible = any(r["exists"] for r in roots) if roots else None
    return {"visible": visible, "roots": roots}


def test_arr_connection(
    *,
    kind: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    instance_id: Optional[int] = None,
    conn=None,
) -> dict:
    """Probe Radarr or Sonarr using GET /api/v3/system/status (read-only).

    Accepts either:
      - instance_id + conn  → look up saved instance
      - kind + base_url + api_key  → test without saving
    """
    from ..integrations.arr_base import (
        ArrAuthError, ArrConnectionError, ArrClientError,
        arr_request, join_api_path,
    )

    # Resolve from saved instance
    if instance_id is not None:
        if conn is None:
            return _fail("arr", "unexpected_error", i18n.t("Se requiere conexión a BD para probar instancia guardada"))
        row = conn.execute(
            "SELECT type, url, api_key FROM instances WHERE id = ? AND enabled = 1", (instance_id,)
        ).fetchone()
        if not row:
            return _fail("arr", "not_configured",
                         i18n.t("Instancia {id} no encontrada o deshabilitada", id=instance_id))
        kind = row["type"]
        base_url = row["url"]
        api_key = row["api_key"]

    if not kind or kind not in _VALID_ARR_KINDS:
        return _fail("arr", "invalid_kind",
                     i18n.t("Tipo de instancia inválido: '{tipo}'. Debe ser 'radarr' o 'sonarr'", tipo=kind))

    if not base_url or not base_url.strip():
        return _fail(kind, "not_configured", i18n.t("URL de la instancia no configurada"))

    if not api_key or not api_key.strip():
        return _fail(kind, "not_configured", i18n.t("API key de la instancia no configurada"))

    base_url = base_url.strip()
    api_key = api_key.strip()

    if not base_url.startswith(("http://", "https://")):
        base_url = "http://" + base_url

    try:
        url = join_api_path(base_url, "system/status")
        data: Any = arr_request("GET", url, api_key)
        version = data.get("version") if isinstance(data, dict) else None
        vis = _arr_content_visibility(kind, base_url, api_key)
        return _ok(kind, details={
            "version": version,
            "instance_id": instance_id,
            "content_visible": vis["visible"],
            "root_folders": vis["roots"],
        })
    except ArrAuthError:
        return _fail(kind, "invalid_key",
                     i18n.t("API key de {nombre} inválida o permisos insuficientes", nombre=kind.capitalize()))
    except ArrConnectionError as exc:
        if exc.tiempo_agotado:
            return _fail(kind, "timeout", i18n.t("Timeout al conectar con {nombre}", nombre=kind.capitalize()))
        return _fail(kind, "connection_error", texto_de_error(exc, api_key))
    except ArrClientError as exc:
        return _fail(kind, "connection_error", texto_de_error(exc, api_key))
    except Exception as exc:
        return _fail(kind, "unexpected_error", i18n.t("Error inesperado: {tipo}", tipo=type(exc).__name__))


# ---------------------------------------------------------------------------
# Uploadrr runtime (Phase 10F)
# ---------------------------------------------------------------------------

def test_uploadrr_connection(
    *,
    path: Optional[str] = None,
    python_path: Optional[str] = None,
    conn=None,
) -> dict:
    """Check that the configured Uploadrr runtime paths look usable.

    Read-only filesystem checks only: never executes upload.py, never
    reads Uploadrr's own config.yaml or its secrets, never spawns a
    subprocess. If path/python_path are None, reads the stored settings
    (uploadrr.path / uploadrr.python_path) from conn.
    """
    from .uploadrr_config import default_uploadrr_config_path

    _path = path
    _python = python_path

    if conn is not None:
        from ..database import get_setting_canonical
        if not _path:
            _path = get_setting_canonical(conn, "uploadrr.path")
        if not _python:
            _python = get_setting_canonical(conn, "uploadrr.python_path")

    if not _path or not _path.strip():
        return _fail("uploadrr", "not_configured", i18n.t("Ruta de Uploadrr (uploadrr.path) no configurada"))

    uploadrr_dir = Path(_path.strip())
    if not uploadrr_dir.exists() or not uploadrr_dir.is_dir():
        return _fail("uploadrr", "not_found",
                     i18n.t("Ruta de Uploadrr no existe o no es un directorio: {ruta}", ruta=uploadrr_dir))

    script = uploadrr_dir / "upload.py"
    if not script.exists():
        return _fail("uploadrr", "script_missing",
                     i18n.t("Script upload.py no encontrado en {ruta}", ruta=uploadrr_dir))

    details: dict[str, Any] = {"uploadrr_path": str(uploadrr_dir), "script_found": True}

    config_path = default_uploadrr_config_path(str(uploadrr_dir))
    details["config_yaml_found"] = config_path.exists()

    if _python and _python.strip():
        python_ok = Path(_python.strip()).exists()
        details["python_path"] = _python.strip()
        details["python_path_found"] = python_ok
        if not python_ok:
            return _fail(
                "uploadrr", "python_missing",
                i18n.t("uploadrr.python_path no existe: {ruta}", ruta=_python.strip()),
                details=details,
            )
    else:
        details["python_path_found"] = None

    if not details["config_yaml_found"]:
        return _ok(
            "uploadrr", status="connected_no_config",
            message=i18n.t("Ruta y script de Uploadrr encontrados, pero config.yaml no existe todavía"),
            details=details,
        )

    return _ok("uploadrr", message=i18n.t("Ruta, script y config.yaml de Uploadrr encontrados"), details=details)
