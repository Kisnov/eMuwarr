"""Short, readable sentences for HTTP and network failures.

What reaches the UI (task cards, the Panel's tracker cards, connection tests, upload jobs) is one of these sentences;
the raw detail (URL without keys, status, response body, the network library's reason) goes to the log instead, where
«Ver logs» shows it. Nothing here raises: a failure must always end up as some text.
"""
from __future__ import annotations

import ipaddress
import re
import urllib.parse
from typing import Optional

from ..i18n import t

# Cloudflare's own 52x codes (and 530): the request reached Cloudflare but not the site behind it.
_CLOUDFLARE = {520, 521, 522, 523, 524, 525, 526, 527, 530}

_DNS = ("name or service not known", "nodename nor servname", "getaddrinfo", "no address associated",
        "temporary failure in name resolution", "name resolution")
_REFUSED = ("connection refused", "errno 111", "actively refused", "connectionrefused")
_TLS = ("ssl", "certificate", "tls")


def site_of(url: str) -> str:
    """The host (and port, if any) of a URL, without user:password: what the user recognises from Settings."""
    try:
        parts = urllib.parse.urlsplit(url if "//" in url else "//" + url)
        host, port = parts.hostname or "", parts.port
    except ValueError:  # a port that isn't a number
        return url.split("://", 1)[-1].split("/", 1)[0].rpartition("@")[2].split("?", 1)[0] or "?"
    if not host:
        return "?"
    if ":" in host:  # IPv6
        host = f"[{host}]"
    return f"{host}:{port}" if port else host


def is_public(site: str) -> bool:
    """Whether a host (as `site_of` gives it) is on the Internet (a tracker, TMDb) rather than on the LAN (Radarr, qBittorrent)."""
    host = site.partition("]")[0].lstrip("[") if site.startswith("[") else site.partition(":")[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host and not host.endswith((".local", ".lan", ".home", ".internal", ".localdomain"))
    return ip.is_global


def http_error_message(status: Optional[int], site: str) -> str:
    """One sentence for an HTTP error answer, in the UI's language."""
    if status in _CLOUDFLARE:
        return t("{sitio} no responde (error {status} de Cloudflare). Vuelve a probar más tarde.", sitio=site,
                 status=status)
    if status in (502, 503, 504):
        return t("{sitio} no está disponible ahora mismo (HTTP {status}). Vuelve a probar más tarde.", sitio=site,
                 status=status)
    if status is not None and status >= 500:
        return t("{sitio} ha tenido un error interno (HTTP {status}). Vuelve a probar más tarde.", sitio=site,
                 status=status)
    if status == 401:
        return t("{sitio} no acepta la API key (HTTP 401). Revísala en Configuración.", sitio=site)
    if status == 403:
        return t("{sitio} deniega el acceso (HTTP 403).", sitio=site)
    if status == 404:
        return t("{sitio} no encuentra lo pedido (HTTP 404).", sitio=site)
    if status == 429:
        return t("{sitio} ha limitado las peticiones (HTTP 429). Prueba en unos minutos.", sitio=site)
    return t("{sitio} ha rechazado la petición (HTTP {status}).", sitio=site, status=status)


def connection_error_message(site: str, reason: str = "", *, timed_out: bool = False,
                             public: Optional[bool] = None, readable: bool = False) -> str:
    """One sentence for a request that got no answer (timeout, DNS, refused, TLS), in the UI's language. For a host
    on the Internet a timeout or a failed connection adds the hint about the ISPs' football blocks of Cloudflare.
    `site` may be a name («eMuwarez»): then say with `public` whether it is on the Internet (by default, from `site`).
    A `readable` reason (one of ours, like a refused redirect: `ErrorConexion.legible`) is shown as it is."""
    if readable and reason:
        return t("No se pudo conectar con {sitio}: {motivo}.", sitio=site, motivo=reason)
    motivo = (reason or "").lower()
    if timed_out or "timed out" in motivo or "timeout" in motivo:
        texto = t("{sitio} no responde: tiempo de espera agotado.", sitio=site)
    elif any(m in motivo for m in _DNS):
        return t("No se encuentra {sitio}: revisa la dirección.", sitio=site)
    elif any(m in motivo for m in _REFUSED):
        return t("{sitio} rechaza la conexión: ¿está encendido y en ese puerto?", sitio=site)
    elif any(m in motivo for m in _TLS):
        return t("Falla la conexión segura con {sitio} (certificado o TLS).", sitio=site)
    else:
        texto = t("No se pudo conectar con {sitio}.", sitio=site)
    if is_public(site) if public is None else public:
        texto += " " + t("Si coincide con un partido de fútbol, puede ser el bloqueo de LaLiga en tu operador.")
    return texto


def connection_failure_message(site: str, exc: object, *, public: Optional[bool] = None) -> str:
    """`connection_error_message` for an `http_cliente.ErrorConexion`."""
    return connection_error_message(site, getattr(exc, "motivo", ""), timed_out=getattr(exc, "tiempo_agotado", False),
                                    public=public, readable=getattr(exc, "legible", False))


def one_line(text: str) -> str:
    """Untrusted text (a response body, a network reason) for a log line: CR/LF become spaces, so a remote server
    can't forge extra log records."""
    return re.sub(r"[\r\n]+", " ", text or "")


def bad_response_message(site: str) -> str:
    return t("{sitio} ha devuelto una respuesta que no se entiende.", sitio=site)
