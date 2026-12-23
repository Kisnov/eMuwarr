"""qBittorrent WebUI connector — connection test and read-only torrent listing.

Uses the WebUI API v2 login endpoint to validate host + credentials. qBittorrent
requires a Referer header matching the host (CSRF protection). The success reply
changed between major versions: 4.x answers 200 with the body "Ok." ("Fails." on
bad credentials), while 5.x answers 204 with an empty body and a 401 on bad
credentials. Both shapes are accepted below. We only probe connectivity/auth
here and list torrents — we never start/stop/recheck/delete anything.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from typing import Any, Sequence

from . import http_cliente
from .base import ERROR_URL_CON_PARAMETROS, has_query_or_fragment, tapar_claves, texto_de_error
from .error_messages import connection_error_message, connection_failure_message, http_error_message, one_line
from ..i18n import N_, t

logger = logging.getLogger(__name__)

BAD_LOGIN_ERROR = N_(
    "Usuario o contraseña de qBittorrent incorrectos, o el puerto de la URL no "
    "coincide con el puerto en el que escucha su WebUI"
)


def qbit_configurado(url: str | None, qui_proxy_url: str | None) -> bool:
    """qBittorrent está configurado si hay URL o proxy de qui: la misma condición para probarlo y para stagearlo."""
    return bool((url or "").strip() or (qui_proxy_url or "").strip())


def build_base_url(url: str, port: str | int | None) -> str:
    """Combine a host URL and port into a WebUI base like http://host:8080.
    Accepts a url that already includes a scheme and/or a port. A `port` that isn't a number from 1 to 65535 raises
    ValueError: appended as it comes, «443@otro.example» would turn the host into userinfo and name another one."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    # If the host part already has an explicit :port, keep it; else append.
    parsed = urllib.parse.urlparse(url)
    if parsed.port is None and port:
        url = f"{url}:{puerto_valido(port)}"
    return url


def puerto_valido(port: str | int) -> int:
    """`port` as a TCP port number (ASCII digits only, 1 to 65535); ValueError otherwise."""
    texto = str(port).strip()
    if not (texto.isascii() and texto.isdigit()) or not 1 <= int(texto) <= 65535:
        raise ValueError("invalid port")
    return int(texto)


def misma_webui(url: str | None, guardada: str | None, port: str | int | None = None) -> bool:
    """Whether `url` (with `port`, as `build_base_url` joins them) is the stored WebUI `guardada`. The stored username
    and password only go to that one: a test or a save that points elsewhere must bring its own. False when either
    is empty or not a valid URL."""
    try:
        nueva, vieja = _webui_comparable(build_base_url(url or "", port)), _webui_comparable(build_base_url(guardada or "", None))
    except ValueError:  # a port that isn't a number
        return False
    return bool(nueva) and nueva == vieja


def _webui_comparable(base: str) -> str:
    """`base` lowercased and with the scheme's default port spelled out, so http://NAS/ and http://nas:80 are one WebUI."""
    if not base:
        return ""
    parsed = urllib.parse.urlsplit(base)
    port = parsed.port or {"http": 80, "https": 443}.get(parsed.scheme.lower())
    host = (parsed.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    return f"{parsed.scheme.lower()}://{host}:{port}{parsed.path.rstrip('/').lower()}"


def split_base_url(url: str) -> tuple[str, str]:
    """Inverse of build_base_url: (host_url_without_port, port).

    Lives next to build_base_url on purpose. The app stores ONE URL with the
    port inside it, but Uploadrr's qBittorrent client wants host and port
    as two separate config keys, so the split has to happen somewhere — and
    the only sane somewhere is beside the function that joins them, or the two
    drift apart the day one of them learns about IPv6 or a trailing slash.

    A URL with no explicit port falls back to the scheme's default (443 for
    https, 80 otherwise), same as a browser would, rather than handing the
    client an empty port.
    """
    url = (url or "").strip().rstrip("/")
    if not url:
        return "", ""
    if "://" not in url:
        url = "http://" + url
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    if ":" in host:                      # IPv6 literal, needs its brackets back
        host = f"[{host}]"
    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return f"{parsed.scheme}://{host}", str(port)


_RUTA_PROXY_QUI = re.compile(r"(/proxy/)[^/?#\s\"']+")


def _sin_clave_qui(texto: str) -> str:
    """`/proxy/<key>` with the key masked, however short: `tapar_claves` leaves keys under 4 characters alone."""
    return _RUTA_PROXY_QUI.sub(r"\1***", texto)


def _pedir(metodo: str, url: str, *, timeout: int, **opciones: Any) -> Any:
    """`http_cliente.pedir` with a clock limit on the whole call, DNS included: httpx's `timeout` doesn't cover a
    stuck resolver (`http_cliente.con_plazo`). Raises `http_cliente.PlazoAgotado` past `timeout` + 5 s."""
    return http_cliente.con_plazo(lambda: http_cliente.pedir(metodo, url, timeout=timeout, **opciones), timeout + 5)


def _iniciar_sesion(base: str, sesion: Any, username: str, password: str, timeout: int) -> dict[str, Any]:
    """Inicia sesión en la WebUI con `sesion`, que se queda con la cookie. Devuelve {ok} o {ok: False, error}."""
    login_url = f"{base}/api/v2/auth/login"
    data = urllib.parse.urlencode({"username": username or "", "password": password or ""}).encode()
    cabeceras = {
        "Referer": base,  # required by qBittorrent's CSRF guard
        "Content-Type": "application/x-www-form-urlencoded",
    }
    # What the log never shows: the password, and qui's proxy URL, its host and the key in its `/proxy/<key>` path.
    proxy_key = re.search(r"/proxy/([^/?#]+)", base)
    secretos = (password, base, urllib.parse.urlsplit(base).hostname, proxy_key.group(1) if proxy_key else None)
    try:
        resp = _pedir("POST", login_url, cabeceras=cabeceras, contenido=data, timeout=timeout, en_sesion=sesion)
    except http_cliente.PlazoAgotado:
        logger.warning("qBittorrent: plazo de %s s agotado", timeout + 5)
        return {"ok": False, "error": connection_error_message("qBittorrent", timed_out=True, public=False)}
    except http_cliente.ErrorHTTP as exc:
        if exc.status == 401:
            # qBittorrent 5.x answers 401 both for wrong credentials and for a
            # rejected Host header (which happens when the port in the URL is
            # not the port the WebUI itself listens on, e.g. a Docker port map).
            return {"ok": False, "error": t(BAD_LOGIN_ERROR), "credenciales": True}
        if exc.status == 403:
            return {"ok": False, "error": t("qBittorrent rechazó la petición (403). ¿WebUI/host bien?")}
        logger.warning("qBittorrent: HTTP %s: %s", exc.status, _sin_clave_qui(one_line(tapar_claves(exc.texto(), *secretos)))[:300])
        return {"ok": False, "error": http_error_message(exc.status, "qBittorrent")}
    except http_cliente.ErrorConexion as exc:  # timeouts, DNS, connection refused…
        logger.warning("qBittorrent: sin respuesta: %s", _sin_clave_qui(one_line(texto_de_error(exc, *secretos))))
        return {"ok": False, "error": connection_failure_message("qBittorrent", exc, public=False)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": t("No se pudo conectar con qBittorrent: {motivo}",
                                        motivo=texto_de_error(exc, password))}

    body = http_cliente.texto(resp.content).strip()
    cookie = resp.headers.get("Set-Cookie", "")
    # Success shape differs by version: 4.x replies 200 with the body "Ok." and a
    # "SID" cookie; 5.x replies 204 with an empty body and a port-scoped cookie
    # named "QBT_SID_<puerto>". Accept a session cookie under any of those names.
    if body == "Ok." or _has_session_cookie(cookie) or resp.status_code == 204:
        return {"ok": True}
    if body == "Fails.":
        return {"ok": False, "error": t(BAD_LOGIN_ERROR), "credenciales": True}
    return {"ok": False, "error": t("Respuesta inesperada de qBittorrent: {cuerpo}",
                                    cuerpo=body[:60] or t("(vacía)"))}


def qbit_test_connection(url: str, port: str | int | None, username: str, password: str,
                         *, timeout: int = 10, folders: Sequence[str] = ()) -> dict[str, Any]:
    """Log into the qBittorrent WebUI to validate host + credentials.
    Returns {ok, version?, error?}, and with `folders` also {folders: {path: True | False | None}}, whether qBittorrent
    finds each one at that same path (`_sees_folder`). Never raises."""
    try:
        base = build_base_url(url, port)
    except ValueError:  # a port that isn't a number
        return {"ok": False, "error": t("La URL de qBittorrent no es válida")}
    if not base:
        return {"ok": False, "error": t("URL de qBittorrent vacía")}
    if has_query_or_fragment(base):
        return {"ok": False, "error": t(ERROR_URL_CON_PARAMETROS)}

    # Una sesión propia: la cookie del inicio de sesión viaja sola en la petición de la versión.
    with http_cliente.sesion() as sesion:
        login = _iniciar_sesion(base, sesion, username, password, timeout)
        if not login["ok"]:
            return login
        result = {"ok": True, "version": _get_version(base, sesion, timeout=timeout)}
        if folders:
            result["folders"] = {f: _sees_folder(base, sesion, f, timeout=timeout) for f in folders}
        return result


class ErrorQbit(Exception):
    """No se pudo leer de qBittorrent. El texto es fijo: nunca lleva la URL (la del proxy de qui lleva la clave)."""

    def __init__(self, texto: str, *, credenciales: bool = False):
        super().__init__(texto)
        self.credenciales = credenciales


# Un registro de torrents de miles de entradas cabe de sobra; más es un servidor que no es qBittorrent.
_MAX_BYTES_TORRENTS = 64 * 1024 * 1024


def qbit_listar_torrents(url: str, port: str | int | None, username: str, password: str,
                         *, timeout: int = 5) -> list[dict[str, Any]]:
    """Todos los torrents de qBittorrent (`GET /api/v2/torrents/info`), en una sola consulta. Solo lectura.

    Lanza `ErrorQbit` si no hay URL o no es válida, no se conecta, las credenciales fallan o la respuesta no es una lista."""
    try:
        base = build_base_url(url, port)
    except ValueError:  # un puerto que no es un número, como en «http://qbit:bad»
        raise ErrorQbit(t("La URL de qBittorrent no es válida")) from None
    if not base:
        raise ErrorQbit(t("qBittorrent no está configurado"))
    if has_query_or_fragment(base):
        raise ErrorQbit(t(ERROR_URL_CON_PARAMETROS))
    with http_cliente.sesion() as sesion:
        login = _iniciar_sesion(base, sesion, username, password, timeout)
        if not login["ok"]:
            credenciales = bool(login.get("credenciales"))
            raise ErrorQbit(t("Usuario o contraseña de qBittorrent incorrectos") if credenciales
                            else t("No se pudo conectar con qBittorrent"), credenciales=credenciales)
        try:
            resp = http_cliente.pedir("GET", f"{base}/api/v2/torrents/info", cabeceras={"Referer": base},
                                      timeout=timeout, en_sesion=sesion, limite=_MAX_BYTES_TORRENTS)
            datos = json.loads(http_cliente.texto(resp.content))
        except Exception:  # noqa: BLE001 — red, HTTP 4xx/5xx o un cuerpo que no es JSON
            raise ErrorQbit(t("qBittorrent no devolvió la lista de torrents")) from None
    if not isinstance(datos, list):
        raise ErrorQbit(t("qBittorrent no devolvió la lista de torrents"))
    return [t for t in datos if isinstance(t, dict)]


def _has_session_cookie(cookie: str) -> bool:
    """True if the Set-Cookie header carries a qBittorrent session id.
    Covers "SID=" (4.x) and "QBT_SID_<puerto>=" (5.x)."""
    return bool(re.search(r"(?:^|[\s;,])(?:QBT_)?SID(?:_\d+)?=", cookie))


def _get_version(base: str, sesion: Any, *, timeout: int) -> str | None:
    """La versión de la WebUI, con la cookie que dejó el inicio de sesión en `sesion`."""
    try:
        resp = _pedir("GET", f"{base}/api/v2/app/version", cabeceras={"Referer": base},
                      timeout=timeout, en_sesion=sesion)
        return http_cliente.texto(resp.content).strip() or None
    except Exception:  # noqa: BLE001
        return None


# A folder's listing is only checked to be a list; the probe folders are empty and these are the roots of a disk.
_MAX_BYTES_LISTING = 4 * 1024 * 1024
# A folder that always exists where qBittorrent runs: on Linux or macOS, and on Windows.
_ALWAYS_THERE = ("/", "C:/")


def _list_folder(base: str, sesion: Any, path: str, *, timeout: int) -> int | None:
    """The HTTP status of `GET /api/v2/app/getDirectoryContent` (qBittorrent 5.0 and later): 200 only when it really
    answered with a list. None when there is no usable answer (no connection, or a page of something else)."""
    query = urllib.parse.urlencode({"dirPath": path, "mode": "dirs"})
    try:
        resp = _pedir("GET", f"{base}/api/v2/app/getDirectoryContent?{query}", cabeceras={"Referer": base},
                      timeout=timeout, en_sesion=sesion, limite=_MAX_BYTES_LISTING)
        return 200 if isinstance(json.loads(http_cliente.texto(resp.content)), list) else None
    except http_cliente.ErrorHTTP as exc:
        return exc.status
    except Exception:  # noqa: BLE001 — no connection, or a body that is not JSON
        return None


def _sees_folder(base: str, sesion: Any, path: str, *, timeout: int) -> bool | None:
    """Whether qBittorrent finds the folder `path`. None when it can't tell: a version before 5.0, which has no such
    call, or a proxy that doesn't let it through."""
    status = _list_folder(base, sesion, path, timeout=timeout)
    if status == 200:
        return True
    # 404 is «no such folder», but also «no such call» in 4.x (its text is translated, so it doesn't help). 400 is a
    # path that isn't absolute there (a Linux one on Windows). A folder that is always there tells them apart.
    if status in (400, 404) and any(_list_folder(base, sesion, p, timeout=timeout) == 200 for p in _ALWAYS_THERE):
        return False
    return None
