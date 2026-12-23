"""Base helpers and error hierarchy for Radarr/Sonarr (*Arr) API clients.

Error hierarchy:
    ArrClientError          base class for all *arr client errors
    ├── ArrConnectionError  network/timeout — server unreachable
    ├── ArrAuthError        HTTP 401/403 — wrong API key
    └── ArrApiError         HTTP 4xx/5xx with body — server error

The existing ``IntegrationError`` from ``integrations.base`` remains in use
by the CLI layer; new web-layer code should raise ``ArrClientError`` subclasses.
"""
from __future__ import annotations

import json
import logging
import urllib.parse
from typing import Any, Callable, Optional

from . import http_cliente
from .base import ERROR_URL_CON_PARAMETROS, IntegrationError, has_query_or_fragment, tapar_claves, url_sin_claves
from .error_messages import (
    bad_response_message, connection_error_message, connection_failure_message, http_error_message, one_line,
    site_of,
)
from ..i18n import t

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 15


class ArrClientError(IntegrationError):
    """Base for all *arr client errors. Also IS-A IntegrationError for CLI compat."""


class ArrConnectionError(ArrClientError):
    """Network error — server unreachable or timed out."""

    def __init__(self, message: str = "", *, tiempo_agotado: bool = False) -> None:
        super().__init__(message)
        self.tiempo_agotado = tiempo_agotado


class ArrAuthError(ArrClientError):
    """Authentication error — wrong or missing API key (HTTP 401/403)."""


class ArrApiError(ArrClientError):
    """API-level error — unexpected HTTP status with body."""

    def __init__(self, message: str, status_code: int = 0, body: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


def normalize_base_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url:
        raise ArrClientError(t("URL vacía"))
    if has_query_or_fragment(url):
        raise ArrClientError(t(ERROR_URL_CON_PARAMETROS))
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url


def join_api_path(base_url: str, path: str, params: Optional[dict[str, Any]] = None) -> str:
    url = normalize_base_url(base_url) + "/api/v3/" + path.lstrip("/")
    if params:
        encoded = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        if encoded:
            url += "?" + encoded
    return url


def arr_request(
    method: str,
    url: str,
    api_key: str,
    *,
    data: Any = None,
    timeout: int = _DEFAULT_TIMEOUT,
    lectura_larga: bool = False,
) -> Any:
    """Low-level HTTP request that raises ``ArrClientError`` subclasses. The whole call has a clock limit of `timeout`
    + 5 s; `lectura_larga` (a whole library, a queue or history page) raises it, and httpx's timeout with it, as
    `http_cliente.plazos` says."""
    body: bytes | None = None
    headers = {
        "Accept": "application/json",
        "X-Api-Key": api_key,
        "User-Agent": "emuwarr/3",
    }
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    # Estos mensajes llegan a la interfaz, al log y a la base: sin usuario:clave@ de la URL ni la API key repetida.
    url_segura = tapar_claves(url_sin_claves(url), api_key)
    red, plazo = http_cliente.plazos(timeout, lectura_larga=lectura_larga)
    try:
        # Redirects only to the same server (or its http to https upgrade): httpx would forward X-Api-Key to any host.
        # `con_plazo` bounds the whole call, DNS included (httpx's timeout doesn't cover a stuck resolver).
        resp = http_cliente.con_plazo(lambda: http_cliente.pedir(
            method, url, cabeceras=headers, contenido=body, timeout=red, solo_mismo_servidor=True), plazo)
        raw = http_cliente.texto(resp.content)
        return json.loads(raw) if raw else {}
    except http_cliente.PlazoAgotado:
        logger.warning("%s %s: plazo de %s s agotado", method, url_segura, plazo)
        raise ArrConnectionError(connection_error_message(site_of(url_segura), timed_out=True),
                                 tiempo_agotado=True) from None
    except http_cliente.ErrorHTTP as exc:
        raw = exc.texto()
        # The UI gets a short sentence; the detail (URL without keys and the body) goes to the log.
        logger.log(logging.WARNING if exc.status >= 500 else logging.INFO, "%s %s: HTTP %s: %s",
                   method, url_segura, exc.status, one_line(tapar_claves(raw, api_key))[:300])
        if exc.status in (401, 403):
            raise ArrAuthError(
                t("{sitio} rechaza la API key (HTTP {status}). Revísala en Configuración.",
                  sitio=site_of(url_segura), status=exc.status)
            ) from exc
        raise ArrApiError(http_error_message(exc.status, site_of(url_segura)), status_code=exc.status,
                          body=raw) from exc
    except http_cliente.ErrorConexion as exc:
        logger.warning("%s %s: sin respuesta: %s", method, url_segura, one_line(tapar_claves(exc.motivo, api_key)))
        mensaje = connection_failure_message(site_of(url_segura), exc)
        raise ArrConnectionError(mensaje, tiempo_agotado=exc.tiempo_agotado) from exc
    except json.JSONDecodeError as exc:
        logger.warning("%s %s: respuesta no JSON", method, url_segura)
        raise ArrApiError(bad_response_message(site_of(url_segura))) from exc


def registros_de(data: Any, que: str) -> list[dict]:
    """Los registros de una página de cola o historial (`{"records": [...]}`, o una lista a secas). Cualquier otra
    cosa lanza: devolver [] haría pasar un fallo por «no hay nada»."""
    if isinstance(data, dict):
        data = data.get("records")
    if not isinstance(data, list):
        raise ArrApiError(t("{que} no ha devuelto una lista de registros", que=que))
    return data


_TAMANO_PAGINA = 500
_MAX_PAGINAS = 100


def todas_las_paginas(pedir: Callable[[int, int], Any], que: str) -> list[dict]:
    """Todos los registros de la cola, página a página hasta `totalRecords`. Una cola cortada se leería como que lo
    que no está ya no se descarga; si no llega entera, lanza."""
    registros: list[dict] = []
    total = 0
    for pagina in range(1, _MAX_PAGINAS + 1):
        data = pedir(pagina, _TAMANO_PAGINA)
        registros += registros_de(data, que)
        total = data.get("totalRecords") if isinstance(data, dict) else None
        if not isinstance(total, int) or len(registros) >= total:
            return registros
        if not data["records"]:
            break
    raise ArrApiError(t("{que} ha devuelto {n} de {total} registros", que=que, n=len(registros), total=total))


def _source_from_quality(value: str | None) -> str | None:
    """El source de eMuwarez para un nombre de calidad de Radarr/Sonarr ("Bluray-1080p"); None si no lo dice."""
    if not value:
        return None
    text = value.lower()
    if "remux" in text:
        return "BDRemux"
    if "webdl" in text or "web-dl" in text:
        return "WEB-DL"
    if "webrip" in text or "web-rip" in text:
        return "WEBRip"
    if "br-disk" in text:  # Radarr's name for a full Blu-ray
        return "Full BluRay"
    if "bluray" in text or "blu-ray" in text:
        return "BluRay"
    if "hdtv" in text:
        return "HDTV"
    # Un DVDSCR es un screener, no un DVD: no se sube (tracker_rules.unuploadable_copy).
    if "dvd" in text and "scr" not in text:
        # "SD" y no "DVD": el vocabulario de sources de eMuwarez no tiene DVD
        # (ver source_assistant.EMU_SOURCES). Devolverlo dejaba en la
        # biblioteca un source que el tracker no acepta.
        return "SD"
    return None


def safe_api_key(api_key: str) -> str:
    """Return a masked API key — never log the full key."""
    if len(api_key) <= 8:
        return "****"
    return api_key[:4] + "…" + api_key[-4:]


__all__ = [
    "ArrClientError", "ArrConnectionError", "ArrAuthError", "ArrApiError",
    "normalize_base_url", "join_api_path", "arr_request", "safe_api_key", "registros_de", "todas_las_paginas",
]
