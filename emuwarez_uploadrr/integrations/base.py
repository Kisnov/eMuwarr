"""HTTP helpers for the integrations (the requests themselves go out through `http_cliente`)."""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from typing import Any, Callable, Optional

from . import http_cliente
from .error_messages import (
    bad_response_message, connection_error_message, connection_failure_message, http_error_message, one_line,
    site_of,
)
from ..i18n import N_, t

logger = logging.getLogger(__name__)


class IntegrationError(RuntimeError):
    def __init__(self, mensaje: str = "", *, status: Optional[int] = None, retry_after: Optional[str] = None,
                 tipo_respuesta: Optional[str] = None, detalle: Optional[str] = None, agotado: bool = False):
        super().__init__(mensaje)
        self.status = status  # código HTTP, si la respuesta llegó
        self.retry_after = retry_after  # cabecera Retry-After de esa respuesta, tal cual
        self.tipo_respuesta = tipo_respuesta  # la de http_cliente.ErrorHTTP: JSON, reto anti-bot u otra
        # The start of an HTTP error's body, keys masked: for code that tells failures apart, never shown in the UI.
        self.detalle = detalle
        self.agotado = agotado  # no answer in time: the server may be hung, not just refusing


def es_lista_de_fichas(data: Any) -> bool:
    """Si un listado de Radarr/Sonarr se puede tomar por todo lo que tienen: una lista de fichas con su id, un entero
    positivo. La sincronización de biblioteca borra lo que no ve, así que una respuesta de error o con fichas sin un
    id de verdad (que se guardarían todas como una sola) le haría borrar lo de la instancia entera. [] sí pasa: es
    lo legítimo en una instancia sin nada, y si la instancia ya tiene filas la sincronización la rechaza."""
    return isinstance(data, list) and all(isinstance(f, dict) and type(f.get("id")) is int and f["id"] > 0 for f in data)


def _extract_cover_url(images: Any, cover_type: str) -> Optional[str]:
    """Pick a cover URL of the given type out of a Radarr/Sonarr `images`
    array. Each entry looks like {"coverType": "poster"|"fanart", "url":
    "/MediaCover/...", "remoteUrl": "https://..."}. `remoteUrl` is preferred
    — it's a fully qualified, publicly loadable URL, unlike the relative
    `url` field, which normally requires the instance's own API key/session
    to load through `/MediaCover/...`. Returns None if there's no matching
    entry or no remoteUrl on it (never raises — this is best-effort
    metadata, not something sync should ever fail over)."""
    if not isinstance(images, list):
        return None
    for image in images:
        if isinstance(image, dict) and image.get("coverType") == cover_type:
            remote_url = image.get("remoteUrl")
            if isinstance(remote_url, str) and remote_url.strip():
                # La CSP de la interfaz solo deja cargar imágenes por https, y TMDb y TheTVDB también las sirven así.
                return re.sub(r"^http://", "https://", remote_url.strip(), flags=re.I)
    return None


def extract_poster_url(images: Any) -> Optional[str]:
    """Pick a poster URL out of a Radarr/Sonarr `images` array (Phase 11E)."""
    return _extract_cover_url(images, "poster")


def extract_backdrop_url(images: Any) -> Optional[str]:
    """Pick a fanart/backdrop URL out of a Radarr/Sonarr `images` array —
    same shape and origin as the poster, just the wide background art
    instead of the cover (used as the dedicated page's hero background)."""
    return _extract_cover_url(images, "fanart")


class MediaInfoSummary(dict):
    """video_codec/audio_codec/audio_languages/subtitle_languages, all
    Optional[str] — a plain dict subclass just for a descriptive type name."""


def _resolution_from_arr_media_info(media_info: dict) -> Optional[str]:
    """El código canónico de resolución a partir del "640x480" de *Arr."""
    crudo = str(media_info.get("resolution") or "").strip()
    m = re.match(r"(\d+)\s*[xX*]\s*(\d+)", crudo)
    if not m:
        return None
    from ..services.media_probe import resolution_code
    return resolution_code(int(m.group(1)), int(m.group(2)))


# Lo que *Arr toma por grupo cuando el archivo no lleva ninguno y el nombre
# acaba en un dato técnico ("…-AC3", "….1080p"). Comparado sin puntos ni guiones.
_GRUPOS_FALSOS = {
    "sd", "sdtv", "hd", "uhd", "4k", "8k",
    "x264", "x265", "h264", "h265", "hevc", "avc", "av1", "xvid", "divx", "vp9",
    "10bit", "8bit", "hdr", "hdr10", "dv", "sdr",
    "aac", "ac3", "eac3", "dd", "ddp", "dd+", "dts", "dtshd", "truehd", "atmos",
    "flac", "opus", "mp3", "pcm", "lpcm", "20", "51", "71",
    "web", "webdl", "webrip", "bluray", "bdrip", "brrip", "bdremux", "remux",
    "hdtv", "dvd", "dvdrip", "hdrip",
}


def extract_release_group(file_entry: Any) -> Optional[str]:
    """El `releaseGroup` de movieFile/episodeFile, salvo que sea un dato técnico."""
    grupo = (file_entry.get("releaseGroup") if isinstance(file_entry, dict) else None) or ""
    plano = re.sub(r"[.\- ]", "", grupo.strip().lower())
    if not plano or plano in _GRUPOS_FALSOS or re.fullmatch(r"\d{3,4}[pi]|\d{1,2}ch", plano):
        return None
    return grupo.strip()


def extract_media_info(file_entry: Any) -> MediaInfoSummary:
    """Pull codec/audio/subtitle info out of Radarr's `movieFile` or Sonarr's
    `episodeFile` — both come from the same underlying *arr `mediaInfo`
    sub-object shape (`/api/v3/moviefile`, `/api/v3/episodefile`). This is
    already present in the API response Radarr/Sonarr send for every
    synced item (no extra HTTP call), it was just never parsed — the app
    used to guess video_codec from a substring match against the quality
    profile NAME (e.g. "Bluray-1080p"), which has nothing to do with the
    actual codec and silently failed for exactly the common case where the
    quality name doesn't happen to mention it.

    Never raises — always returns a dict with every key present (None if
    absent), so callers can rely on `.get(...)` without checking shape."""
    result = MediaInfoSummary(
        video_codec=None, audio_codec=None, audio_languages=None,
        subtitle_languages=None, audio_channels=None, dynamic_range=None,
        resolution=None,
    )
    if not isinstance(file_entry, dict):
        return result
    media_info = file_entry.get("mediaInfo")
    if not isinstance(media_info, dict):
        return result
    # La resolución venía en el mismo `mediaInfo` y no se leía: Sonarr la manda
    # como "640x480". Sin ella, una serie SD ("SDTV", "DVD", "Raw-HD": nombres
    # de calidad sin ningún número) se quedaba con la resolución vacía en la
    # biblioteca, y entonces su temporada no se podía subir como pack porque la
    # regla exige que todos los capítulos coincidan en resolución. En Sonarr y
    # en Ver MediaInfo se veía perfectamente; solo faltaba aquí.
    result["resolution"] = _resolution_from_arr_media_info(media_info)
    result["video_codec"] = media_info.get("videoCodec") or None
    result["audio_codec"] = media_info.get("audioCodec") or None
    # audioLanguages/subtitles come back as a single string, e.g. "eng / spa"
    # — kept as-is (already human-readable), not split into a list.
    result["audio_languages"] = media_info.get("audioLanguages") or None
    result["subtitle_languages"] = media_info.get("subtitles") or None
    # audioChannels (e.g. 5.1) and HDR/DV (videoDynamicRangeType preferred, it
    # distinguishes DV vs HDR10 where videoDynamicRange is just "HDR").
    ch = media_info.get("audioChannels")
    result["audio_channels"] = str(ch) if ch not in (None, "", 0) else None
    result["dynamic_range"] = (
        media_info.get("videoDynamicRangeType") or media_info.get("videoDynamicRange") or None
    )
    return result


def normalize_base_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url:
        raise IntegrationError(t("URL vacía"))
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url


def request_json(
    method: str,
    url: str,
    *,
    api_key: Optional[str] = None,
    headers: Optional[dict[str, str]] = None,
    data: Any = None,
    timeout: int = 20,
    verify_ssl: bool = True,
    al_responder: Optional[Callable[[Any], Any]] = None,
    sin_redirecciones: bool = False,
    solo_seguras: bool = False,
    lectura_larga: bool = False,
) -> Any:
    """The JSON of the response; IntegrationError (without the URL's keys) on any failure. `al_responder`, if given,
    gets the response headers of every answer, an HTTP error too (the tracker clients read their rate limit there).
    `sin_redirecciones` and `solo_seguras` go to `http_cliente.pedir`: the first refuses every redirect, the second is
    for a key in the URL (it only follows https redirects to the same server). With `api_key` (X-Api-Key) a redirect
    is only followed to the same server or its http to https upgrade (`solo_mismo_servidor`). `lectura_larga` (a whole
    Radarr/Sonarr library) gives the call the longer limits of `http_cliente.plazos`."""
    req_headers = {"Accept": "application/json", "User-Agent": "emuwarr-cli/2"}
    if headers:
        req_headers.update(headers)
    if api_key:
        req_headers["X-Api-Key"] = api_key
    # httpx forwards a custom header like X-Api-Key on a redirect to another host (it only drops Authorization).
    solo_mismo_servidor = bool(api_key) and not solo_seguras
    body: bytes | None = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    red, plazo = http_cliente.plazos(timeout, lectura_larga=lectura_larga)

    def _al_responder(cabeceras: Any) -> None:
        if al_responder is not None:
            try:
                al_responder(cabeceras)
            except Exception:  # noqa: BLE001 — the answer itself is what matters
                pass

    def _do_request() -> Any:
        try:
            respuesta = http_cliente.pedir(
                method, url, cabeceras=req_headers, contenido=body, timeout=red, verify=verify_ssl,
                sin_redirecciones=sin_redirecciones, solo_seguras=solo_seguras,
                solo_mismo_servidor=solo_mismo_servidor,
            )
        except http_cliente.ErrorHTTP as exc:
            _al_responder(exc.headers)
            raise
        _al_responder(respuesta.headers)
        raw = http_cliente.texto(respuesta.content)
        if not raw:
            return {}
        return json.loads(raw)

    # `timeout` only bounds each phase once a socket exists; DNS resolution
    # (getaddrinfo, called first) runs before that and is NOT covered by it —
    # a stuck/misconfigured resolver (common in Docker) can hang past
    # `timeout` indefinitely with no exception ever raised. con_plazo runs the
    # call on a *daemon* thread joined with a hard deadline, which bounds the
    # whole call — DNS included — no matter what's actually stuck, while still
    # letting the process exit cleanly if the call never returns.
    # Estos mensajes acaban en app.log, en task_runs y en la respuesta HTTP:
    # eMuwarez y TMDb llevan la clave en la URL, así que nunca va entera.
    safe_url = url_sin_claves(url)
    # La clave de eMuwarez también puede ir en la cabecera (Authorization: Bearer …).
    bearer = next((v.partition(" ")[2] for k, v in req_headers.items() if k.lower() == "authorization"), "")

    def _tapar(texto: str) -> str:
        texto = _tapar_claves(texto, url)
        return one_line(tapar_claves(texto, bearer, api_key))

    # The UI gets a short sentence (error_messages); the detail, keys masked, goes to the log.
    sitio = site_of(safe_url)
    try:
        return http_cliente.con_plazo(_do_request, plazo)
    except http_cliente.PlazoAgotado:
        logger.warning("%s %s: plazo de %s s agotado", method, safe_url, plazo)
        raise IntegrationError(connection_error_message(sitio, timed_out=True), agotado=True) from None
    except http_cliente.ErrorHTTP as exc:
        # El cuerpo de error puede repetir la URL pedida, clave incluida.
        # A 4xx is often expected (a 404 lookup, a 429 the limiter waits out): INFO, not WARNING.
        logger.log(logging.WARNING if exc.status >= 500 else logging.INFO, "%s %s: HTTP %s: %s",
                   method, safe_url, exc.status, _tapar(exc.texto())[:500])
        raise IntegrationError(http_error_message(exc.status, sitio),
                               status=exc.status,
                               retry_after=exc.headers.get("retry-after"), tipo_respuesta=exc.tipo_respuesta,
                               detalle=_tapar(exc.texto())[:500]) from None
    except http_cliente.ErrorConexion as exc:
        logger.warning("%s %s: sin respuesta: %s", method, safe_url, _tapar(exc.motivo))
        raise IntegrationError(connection_failure_message(sitio, exc), agotado=exc.tiempo_agotado) from None
    except json.JSONDecodeError:
        logger.warning("%s %s: respuesta no JSON", method, safe_url)
        raise IntegrationError(bad_response_message(sitio)) from None
    except Exception as exc:
        # Su mensaje puede llevar la URL con la clave: solo el tipo.
        raise IntegrationError(t("Error con {url}: {tipo}", url=safe_url, tipo=type(exc).__name__)) from None


_PARAMETROS_CLAVE = {"api_token", "api_key", "apikey"}


def _claves_de(url: str) -> list[str]:
    """Cada clave de la URL tal como puede reaparecer en un texto: la que viaja (con %2B, %2F...), la decodificada y
    sus formas citadas. Las más largas primero, para que una no se coma a otra."""
    query = urllib.parse.urlsplit(url).query
    variantes: set[str] = set()
    for par in query.split("&"):
        nombre, _, crudo = par.partition("=")
        if urllib.parse.unquote_plus(nombre).lower() not in _PARAMETROS_CLAVE or not crudo:
            continue
        valor = urllib.parse.unquote_plus(crudo)
        variantes.update({crudo, valor, urllib.parse.quote(valor, safe=""), urllib.parse.quote_plus(valor)})
    return sorted((v for v in variantes if v), key=len, reverse=True)


def _tapar_claves(texto: str, url: str) -> str:
    for clave in _claves_de(url):
        texto = texto.replace(clave, "***")
    return texto


# Una URL de servicio guardada se devuelve tal cual en Configuración y en las copias sin claves: no lleva credenciales.
ERROR_URL_CON_CREDENCIALES = N_("La URL no puede llevar usuario ni contraseña (usuario:clave@)")
ERROR_URL_CON_PARAMETROS = N_("La URL no puede llevar parámetros (?) ni fragmento (#)")


def _formas_de_url(url: Optional[str]) -> tuple[str, ...]:
    """`url` as typed and, without a `://`, with the `http://` the clients put in front (`build_base_url`,
    `normalize_base_url`): `admin:clave@nas:8080` has no host for urlsplit until then. Both are checked."""
    texto = (url or "").strip()
    return (texto,) if "://" in texto else (texto, "http://" + texto)


def lleva_credenciales(url: Optional[str]) -> bool:
    """Whether the URL carries a `user:password@` (or a bare `@`) before its host, as typed or with the `http://` a
    client adds when it has no scheme. One urlsplit cannot read is judged on its raw text between `//` and the path."""
    def _en(texto: str) -> bool:
        try:
            return "@" in urllib.parse.urlsplit(texto).netloc
        except ValueError:
            return "@" in re.split(r"[/?#]", texto.partition("//")[2], maxsplit=1)[0]
    return any(_en(forma) for forma in _formas_de_url(url))


def has_query_or_fragment(url: Optional[str]) -> bool:
    """Whether a service's base URL has a `?` or a `#`: the API path is appended to it, and after either one it would
    no longer be a path."""
    return any(c in (url or "") for c in "?#")


def url_ilegible(url: Optional[str]) -> bool:
    """Whether the URL's host part cannot be read (an unclosed `[`, a port that is not a number), as typed or with the
    `http://` a client adds when it has no scheme: a new one like that is refused when saved, as it could never be
    used."""
    for forma in _formas_de_url(url):
        try:
            urllib.parse.urlsplit(forma).port
        except ValueError:
            return True
    return False


def url_sin_claves(url: str) -> str:
    """La URL sin usuario:contraseña y con el valor de los parámetros de clave cambiado por ***."""
    parts = urllib.parse.urlsplit(url)
    parts = parts._replace(netloc=parts.netloc.rpartition("@")[2])
    query = [
        (k, "***" if k.lower() in _PARAMETROS_CLAVE else v)
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query, safe="*")))


# Nombres de parámetro, de campo o de cabecera cuyo valor es una credencial (api_key=…, token=…, password=…).
_NOMBRES_CLAVE = r"api[_-]?key|api[_-]?token|access[_-]?token|auth[_-]?token|token|password|passwd|pwd|secret|key"
_RE_PARAMETRO = re.compile(
    rf"(?<![A-Za-z0-9])((?:{_NOMBRES_CLAVE})\s*=\s*)(?!\*\*\*)[^&\s\"'<>)\]}},;]+", re.IGNORECASE,
)
_RE_CAMPO_JSON = re.compile(rf"""((?<![A-Za-z0-9])(?:{_NOMBRES_CLAVE})["']\s*:\s*["'])[^"']+""", re.IGNORECASE)  # "api_key": "…"
_RE_USUARIO_EN_URL = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]*://)[^/?#\s@]+@")
_RE_CABECERA = re.compile(
    r"\b(x-api-key|authorization|proxy-authorization)([\"']?\s*[:=]\s*[\"']?)((?:Bearer|Basic|Token)\s+)?[^\s\"',;]+",
    re.IGNORECASE,
)
_RE_BOT_DE_TELEGRAM = re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+")  # api.telegram.org/bot<id>:<token>/sendMessage
_RE_WEBHOOK_DE_DISCORD = re.compile(r"(/webhooks/\d+/)[A-Za-z0-9._-]+")


def tapar_claves(texto: str, *claves: Optional[str]) -> str:
    """El texto con las credenciales cambiadas por ***, en cualquier sitio donde aparezcan, no solo en una URL entera.

    Tapa cada valor de `claves` (la API key o la contraseña configuradas, tal cual y en sus formas citadas), y por
    forma: `api_key=…`/`api_token=…`/`token=…`/`password=…` (con cualquier separador alrededor), `usuario:clave@` en
    una URL, las cabeceras `X-Api-Key`/`Authorization`, el token de un bot de Telegram y el de un webhook de
    Discord. Para el texto de una excepción antes de devolverlo, registrarlo o guardarlo; no cambia el que no lleva
    nada de eso."""
    if not texto:
        return texto
    for clave in claves:
        if not clave or len(clave) < 4:
            continue
        variantes = {clave, urllib.parse.quote(clave, safe=""), urllib.parse.quote_plus(clave)}
        for variante in sorted(variantes, key=len, reverse=True):
            texto = texto.replace(variante, "***")
    texto = _RE_USUARIO_EN_URL.sub(r"\1***@", texto)
    texto = _RE_PARAMETRO.sub(r"\1***", texto)
    texto = _RE_CAMPO_JSON.sub(r"\1***", texto)
    texto = _RE_CABECERA.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3) or ''}***", texto)
    texto = _RE_BOT_DE_TELEGRAM.sub(r"\1***", texto)
    return _RE_WEBHOOK_DE_DISCORD.sub(r"\1***", texto)


def texto_de_error(exc: BaseException, *claves: Optional[str]) -> str:
    """`str(exc)` con las credenciales tapadas (ver `tapar_claves`): el único camino para que el texto de una
    excepción llegue a una respuesta HTTP, un log, una notificación o una columna de la base. Una excepción de
    integración puede llevar la URL pedida, y eMuwarez y TMDb llevan la clave en ella."""
    return tapar_claves(str(exc), *claves)


def error_inesperado(exc: BaseException, que: str) -> str:
    """Para un `except Exception`: el texto de un fallo que no es nuestro (SQL, rutas, un bug) va al log, que tapa
    las claves, y a la respuesta solo llega qué falló."""
    logger.error("%s", que, exc_info=exc)
    return t("{que}: error inesperado (el detalle está en los logs)", que=t(que))


def build_url(base_url: str, path: str, params: Optional[dict[str, Any]] = None) -> str:
    url = normalize_base_url(base_url) + "/" + path.lstrip("/")
    if params:
        # doseq: un valor lista repite la clave (category_id[]=1&category_id[]=2).
        url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
    return url
