"""Connection test helpers for external integrations (Phase 10C).

Safety rules:
- Read-only operations only.
- API keys are never returned or logged in full.
- No writes to TMDb, eMuwarez, Radarr or Sonarr.
- No eMuwarez request creation.
- No torrent uploads.
- test_uploadrr_connection() (Phase 10F) only checks filesystem paths — it
  never executes Uploadrr-EMU, never reads config.yaml secrets, and never
  spawns a subprocess.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.parse
from pathlib import Path
from typing import Any, Optional

from ..integrations import http_cliente
from ..integrations.base import tapar_claves, texto_de_error, url_sin_claves
from .settings import ajuste_de_tracker
from .trackers import EMU, obtener

_TIMEOUT = 10  # seconds — short timeout for connection probes
_CABECERAS_PRUEBA = {"Accept": "application/json", "User-Agent": "emuwarr/3"}

# Rate-limit the live eMuwarez connection probe so the "Probar conexión" button
# cannot hammer the real server. Mirrors the sync throttle pattern in
# services/requests.py (state timestamp in app_state + wait_seconds), but at a
# much finer 1/minute granularity since a connectivity check is cheap and a
# user may legitimately re-test after fixing a key.
EMU_TEST_STATE_KEY = "last_emu_test_utc"
MIN_EMU_TEST_SECONDS = 60


def _clave_de_prueba(tracker) -> str:
    """Donde se apunta la última prueba de un tracker: cada uno espera lo suyo, como en el limitador."""
    return EMU_TEST_STATE_KEY if tracker is EMU else f"last_{tracker.id}_test_utc"


def _emu_test_wait_seconds(conn, tracker=EMU) -> int:
    """Seconds remaining before another live probe of `tracker` is allowed (0 = now)."""
    from emuwarez_uploadrr.database import get_state
    last_str = get_state(conn, _clave_de_prueba(tracker))
    if not last_str:
        return 0
    try:
        last = dt.datetime.fromisoformat(last_str)
    except ValueError:
        return 0
    elapsed = (dt.datetime.now(dt.timezone.utc) - last).total_seconds()
    return max(0, int(MIN_EMU_TEST_SECONDS - elapsed))


def _ok(service: str, status: str = "connected", message: str = "Conexión correcta", details: Optional[dict] = None) -> dict:
    return {"ok": True, "service": service, "status": status, "message": message, "details": details or {}}


def _fail(service: str, status: str, message: str, details: Optional[dict] = None) -> dict:
    return {"ok": False, "service": service, "status": status, "message": message, "details": details or {}}


# ---------------------------------------------------------------------------
# qBittorrent
# ---------------------------------------------------------------------------

def _setting(conn, key: str) -> Optional[str]:
    if conn is None:
        return None
    from .settings import get_setting_canonical
    return get_setting_canonical(conn, key)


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
    stored config (settings.qbit.*) for any field left None. Read-only."""
    from ..integrations.qbittorrent import qbit_test_connection

    # Con el proxy de qui se prueba ese, como hará la subida; "" pide no usarlo.
    _qui = qui_proxy_url if qui_proxy_url is not None else _setting(conn, "qbit.qui_proxy_url")
    if _qui and str(_qui).strip():
        url, port, username, password = str(_qui).strip(), None, "", ""

    _url = url if url is not None else _setting(conn, "qbit.url")
    # El puerto ya no es un ajuste propio: va dentro de qbit.url, y
    # qbit_test_connection acepta una url que ya lo trae. El parámetro sigue
    # existiendo para quien quiera probar una combinación suelta sin guardarla.
    _port = port
    _user = username if username is not None else _setting(conn, "qbit.username")
    _pass = password if password is not None else _setting(conn, "qbit.password")

    if not _url or not str(_url).strip():
        return _fail("qbittorrent", "not_configured", "qBittorrent no configurado")

    result = qbit_test_connection(_url, _port, _user or "", _pass or "")
    if result.get("ok"):
        ver = (result.get("version") or "").strip()
        # qBittorrent already reports its version with a leading "v" ("v5.2.3"),
        # so only add one when it is missing (never render "vv5.2.3").
        label = ver if ver.lower().startswith("v") else f"v{ver}"
        return _ok("qbittorrent", message=f"Conexión correcta ({label})" if ver else "Conexión correcta",
                   details={"version": ver} if ver else None)
    return _fail("qbittorrent", "connection_error", result.get("error") or "No se pudo conectar")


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
                     f"{label} responde, pero no se ha podido comprobar la API key"
                     + (f": {result['key_error']}" if result.get("key_error") else ""),
                     details={"host": host_id})
    if result.get("ok"):
        return _ok("imghost", message=f"{label} responde", details={"host": host_id})
    return _fail("imghost", "connection_error", result.get("error") or f"{label} no responde",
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
        return _fail("tmdb", "not_configured", "TMDb API key no configurada")

    _key = _key.strip()
    url = f"https://api.themoviedb.org/3/configuration?api_key={urllib.parse.quote(_key)}&language={urllib.parse.quote(language)}"
    try:
        resp = http_cliente.pedir("GET", url, cabeceras=_CABECERAS_PRUEBA, timeout=_TIMEOUT)
        return _ok("tmdb", details={"http_status": resp.status_code})
    except http_cliente.ErrorHTTP as exc:
        if exc.status in (401, 403):
            return _fail("tmdb", "invalid_key", "API key de TMDb inválida o no autorizada")
        return _fail("tmdb", "connection_error", f"Error HTTP {exc.status} al conectar con TMDb")
    except http_cliente.ErrorConexion as exc:
        if exc.tiempo_agotado:
            return _fail("tmdb", "timeout", "Timeout al conectar con TMDb")
        return _fail("tmdb", "connection_error", f"No se pudo conectar con TMDb: {tapar_claves(exc.motivo, _key)}")
    except Exception as exc:
        return _fail("tmdb", "unexpected_error", f"Error inesperado: {type(exc).__name__}")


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

    enforce_rate_limit=False skips the 1/minute throttle below — used when
    this is called as an internal precondition (e.g. validating a key before
    saving it in Settings) rather than from the user-facing "Probar conexión"
    button, which is what the throttle is meant to protect against.
    """
    t = obtener(tracker)
    servicio, nombre = ("emuwarez" if t is EMU else t.id), t.nombre
    _key = api_key
    _base = t.url

    if conn is not None and not _key:
        _key = ajuste_de_tracker(conn, "api_key", t.id)

    if not _key or not _key.strip():
        return _fail(servicio, "not_configured", f"API key de {nombre} no configurada")

    _key = _key.strip()

    # Rate-limit: at most one live probe per minute, to avoid saturating the
    # real eMuwarez server from the "Probar conexión" button. Only enforced
    # when we have a DB connection to persist the timestamp; the early
    # not_configured return above never reaches the network and is
    # deliberately not throttled.
    if conn is not None and enforce_rate_limit:
        wait = _emu_test_wait_seconds(conn, t)
        if wait > 0:
            return _fail(
                servicio,
                "rate_limited",
                f"Espera {wait}s antes de volver a probar la conexión con {nombre}.",
                details={"wait_seconds": wait, "min_interval_seconds": MIN_EMU_TEST_SECONDS},
            )
        from emuwarez_uploadrr.database import set_state
        set_state(conn, _clave_de_prueba(t), dt.datetime.now(dt.timezone.utc).isoformat())
        conn.commit()  # sin esto el bloqueo de escritura dura toda la petición y las otras escrituras fallan con «database is locked»

    # Va por el cliente de eMuwarez, como consulta interactiva: espera su turno en el mismo limitador que el resto y
    # un 429 pausa a todos.
    from ..integrations import cliente_unit3d, emu
    from ..integrations.base import IntegrationError

    def enviar(metodo, url, cabeceras):
        return http_cliente.pedir(metodo, url, cabeceras={"Accept": "application/json", **cabeceras},
                                  timeout=_TIMEOUT, solo_seguras=True)

    try:
        resp = emu.cliente(_key, _base, enviar, tracker=t.uploadrr).pedir("GET", "/api/torrents/filter", {"perPage": 1})
    except IntegrationError as exc:  # el limitador: habría que esperar demasiado
        return _fail(servicio, "rate_limited", texto_de_error(exc, _key))
    except http_cliente.ErrorHTTP as exc:
        mensaje = emu.mensaje_de_rechazo(exc, nombre)
        if exc.status == 401 and exc.tipo_respuesta != cliente_unit3d.RETO:
            return _fail(servicio, "invalid_key", mensaje)
        if mensaje:
            return _fail(servicio, "rejected", mensaje)
        return _fail(servicio, "connection_error", f"Error HTTP {exc.status} al conectar con {nombre}")
    except http_cliente.ErrorConexion as exc:
        if exc.tiempo_agotado:
            return _fail(servicio, "timeout", f"Timeout al conectar con {nombre}")
        return _fail(servicio, "connection_error", f"No se pudo conectar con {nombre} ({url_sin_claves(_base)}): {tapar_claves(exc.motivo, _key)}")
    except Exception as exc:
        return _fail(servicio, "unexpected_error", f"Error inesperado: {type(exc).__name__}")
    try:
        cuerpo = json.loads(resp.content)
    except ValueError:
        cuerpo = None
    if not (isinstance(cuerpo, dict) and isinstance(cuerpo.get("data"), list)):
        return _fail(servicio, "unexpected_response",
                     f"{nombre} ha respondido, pero no la API (¿mantenimiento o una comprobación anti-bot?)")
    # La búsqueda solo lee: una clave sin permiso de subida también pasa.
    return _ok(servicio, message="Lectura correcta; el permiso de subida no se comprueba",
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
            return _fail("arr", "unexpected_error", "Se requiere conexión a BD para probar instancia guardada")
        row = conn.execute(
            "SELECT type, url, api_key FROM instances WHERE id = ? AND enabled = 1", (instance_id,)
        ).fetchone()
        if not row:
            return _fail("arr", "not_configured", f"Instancia {instance_id} no encontrada o deshabilitada")
        kind = row["type"]
        base_url = row["url"]
        api_key = row["api_key"]

    if not kind or kind not in _VALID_ARR_KINDS:
        return _fail("arr", "invalid_kind", f"Tipo de instancia inválido: '{kind}'. Debe ser 'radarr' o 'sonarr'")

    if not base_url or not base_url.strip():
        return _fail(kind, "not_configured", "URL de la instancia no configurada")

    if not api_key or not api_key.strip():
        return _fail(kind, "not_configured", "API key de la instancia no configurada")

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
        return _fail(kind, "invalid_key", f"API key de {kind.capitalize()} inválida o permisos insuficientes")
    except ArrConnectionError as exc:
        reason = texto_de_error(exc, api_key)
        if "timeout" in reason.lower() or "timed out" in reason.lower():
            return _fail(kind, "timeout", f"Timeout al conectar con {kind.capitalize()}")
        return _fail(kind, "connection_error", f"No se pudo conectar con {kind.capitalize()}: {reason}")
    except ArrClientError as exc:
        return _fail(kind, "connection_error", texto_de_error(exc, api_key))
    except Exception as exc:
        return _fail(kind, "unexpected_error", f"Error inesperado: {type(exc).__name__}")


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
        return _fail("uploadrr", "not_configured", "Ruta de Uploadrr (uploadrr.path) no configurada")

    uploadrr_dir = Path(_path.strip())
    if not uploadrr_dir.exists() or not uploadrr_dir.is_dir():
        return _fail("uploadrr", "not_found", f"Ruta de Uploadrr no existe o no es un directorio: {uploadrr_dir}")

    script = uploadrr_dir / "upload.py"
    if not script.exists():
        return _fail("uploadrr", "script_missing", f"Script upload.py no encontrado en {uploadrr_dir}")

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
                f"uploadrr.python_path no existe: {_python.strip()}",
                details=details,
            )
    else:
        details["python_path_found"] = None

    if not details["config_yaml_found"]:
        return _ok(
            "uploadrr", status="connected_no_config",
            message="Ruta y script de Uploadrr-EMU encontrados, pero config.yaml no existe todavía",
            details=details,
        )

    return _ok("uploadrr", message="Ruta, script y config.yaml de Uploadrr-EMU encontrados", details=details)
