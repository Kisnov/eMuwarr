"""La única puerta de las peticiones HTTP salientes: Radarr, Sonarr, eMuwarez, TMDb, qBittorrent, los proveedores de
imágenes, Discord, Telegram y el manifiesto de versiones salen todos por `pedir`.

Hereda lo que hacía urllib, para que pasar a httpx no cambie nada visto desde fuera:

- Certificados: los del sistema (`ssl.create_default_context()`, que también lee SSL_CERT_FILE/SSL_CERT_DIR), no
  los de certifi que httpx usaría por su cuenta: una CA propia añadida al sistema sigue valiendo. `verify=False` usa
  el mismo contexto sin verificar que usaba urllib.
- Redirecciones: se siguen (urllib también), hasta 10 como urllib.
- Sin cookies: urllib no guardaba ninguna. El cliente compartido las rechaza todas, para que una cookie de un
  servicio no viaje en la petición siguiente; quien necesita sesión (el inicio de sesión de qBittorrent) abre la
  suya con `sesion()`.
- Proxies del entorno (HTTP_PROXY, HTTPS_PROXY, NO_PROXY), como urllib.
- `timeout` vale para cada fase (conectar, leer, escribir, esperar conexión libre), como el `timeout` de urlopen.
- Un cuerpo sin Content-Type va como `application/x-www-form-urlencoded`, que es lo que ponía urllib.
- Un 4xx/5xx es una excepción (`ErrorHTTP`, con el código, las cabeceras y el cuerpo), como el HTTPError de urllib;
  los fallos de red y los tiempos agotados son `ErrorConexion`.

Ni el texto de estas excepciones ni su `repr` llevan la URL: eMuwarez y TMDb llevan la clave en ella.

Hay dos clientes compartidos (con y sin verificar el certificado), que reaprovechan conexiones y son seguros entre
hilos. `con_plazo` pone un límite de reloj a una llamada entera: el `timeout` de httpx, como el de urllib, no cubre
la resolución DNS (getaddrinfo), y un resolutor atascado colgaría la llamada para siempre.
"""
from __future__ import annotations

import http.cookiejar
import ipaddress
import logging
import re
import socket
import ssl
import threading
import time
import urllib.parse
import zlib
from typing import Any, Callable, Iterable, Iterator, Optional, TypeVar

import httpx

from . import cliente_unit3d
from ..i18n import t

_MAX_REDIRECCIONES = 10  # el max_redirections de urllib
# A response nobody bounded is read up to here, decompressed: far above a whole Radarr library of tens of thousands of
# films, and still an end for one that never stops. An error's body only needs its message.
_MAX_BYTES_RESPUESTA = 512 * 1024 ** 2
_MAX_BYTES_ERROR = 1024 ** 2
_TROZO = 64 * 1024
_MAX_CODIFICACIONES = 3  # one is the norm
# What zlib needs to know to read each Content-Encoding.
_VENTANAS = {"gzip": 16 + zlib.MAX_WBITS, "x-gzip": 16 + zlib.MAX_WBITS, "deflate": zlib.MAX_WBITS}

# httpx apunta cada petición en INFO con la URL entera, y la de eMuwarez y TMDb lleva la clave: que no llegue a
# app.log ni a la consola, aunque nadie haya llamado a setup_app_logging (la CLI). Sus avisos sí pasan.
for _nombre in ("httpx", "httpcore"):
    logging.getLogger(_nombre).setLevel(logging.WARNING)

# Solo para los tests (tests/http_falso.py): un transporte falso en vez de la red.
_transporte_de_prueba: Optional[httpx.BaseTransport] = None

_clientes: dict[bool, httpx.Client] = {}
# The name lookup `pedir_publica` checks each destination with (tests swap it: their names don't resolve).
_resolver = socket.getaddrinfo
_candado = threading.Lock()

# When `con_plazo` gives up on a call, its thread stops reading the body too (`_fuera_de_plazo`).
_reloj = threading.local()
_MARGEN_DEL_PLAZO = 1.0  # so that the caller's own limit always speaks first

T = TypeVar("T")


class ErrorHTTP(Exception):
    """La respuesta llegó con un código 4xx/5xx."""

    def __init__(self, respuesta: httpx.Response):
        super().__init__(f"HTTP {respuesta.status_code}")
        self.respuesta = respuesta
        self.status = respuesta.status_code
        self.headers = respuesta.headers
        self.retry_after = respuesta.headers.get("retry-after")
        self.contenido = respuesta.content

    def texto(self, limite: Optional[int] = None) -> str:
        return texto(self.contenido, limite)

    @property
    def tipo_respuesta(self) -> str:
        """Si el cuerpo es JSON, la comprobación anti-bot de un proxy u otra cosa (cliente_unit3d.tipo_de_respuesta)."""
        return cliente_unit3d.tipo_de_respuesta(self.headers, self.contenido)


class ErrorConexion(Exception):
    """No hubo respuesta: DNS, conexión rechazada, TLS, corte a medias o tiempo agotado."""

    def __init__(self, motivo: str, *, tiempo_agotado: bool = False, legible: bool = False,
                 sin_conexion: bool = False, respondio: bool = False):
        super().__init__(motivo)
        self.motivo = motivo
        self.tiempo_agotado = tiempo_agotado
        # `pedir_publica` only: the first host answered (a redirect) before a later hop failed, so it is up.
        self.respondio = respondio
        # The host couldn't be reached at all (DNS, refused, unreachable), rather than answering badly (TLS, protocol,
        # too many redirects).
        self.sin_conexion = sin_conexion
        self.legible = legible  # a reason written by us, already in the UI's language, rather than the network's


class PlazoAgotado(Exception):
    """La llamada entera pasó del límite de `con_plazo` y se dejó atrás (sigue en un hilo daemon)."""


def texto(contenido: bytes, limite: Optional[int] = None) -> str:
    """El cuerpo como texto UTF-8, con lo que no lo sea cambiado por �."""
    return (contenido if limite is None else contenido[:limite]).decode("utf-8", errors="replace")


def _contexto_ssl(verify: bool) -> ssl.SSLContext:
    # Los mismos contextos que urllib: el de por defecto (certificados del sistema) o el que no verifica nada.
    return ssl.create_default_context() if verify else ssl._create_unverified_context()


def _sin_cookies() -> http.cookiejar.CookieJar:
    # allowed_domains vacío: la política rechaza toda cookie que llegue, así que nunca se reenvía ninguna.
    return http.cookiejar.CookieJar(policy=http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))


def _nuevo_cliente(verify: bool, *, con_cookies: bool) -> httpx.Client:
    # Límite conocido: el pool de conexiones (100 por defecto) es de todos los servidores a los que llama la
    # aplicación. Una llamada que `con_plazo` abandona porque el DNS no contesta sigue ocupando su plaza hasta que
    # el resolutor devuelva algo; con más de 100 a la vez, las siguientes llamadas (a cualquier servidor) fallarían
    # con ErrorConexion por el timeout del pool. Con urllib cada llamada abría su propia conexión y no pasaba.
    return httpx.Client(
        verify=_contexto_ssl(verify),
        follow_redirects=True,
        max_redirects=_MAX_REDIRECCIONES,
        cookies=None if con_cookies else _sin_cookies(),
        transport=_transporte_de_prueba,  # con uno puesto, httpx ignora los proxies del entorno
    )


def cliente(verify: bool = True) -> httpx.Client:
    """El cliente compartido (sin cookies) para verificar o no el certificado. Se crea la primera vez."""
    verify = bool(verify)
    with _candado:
        actual = _clientes.get(verify)
        if actual is None:
            actual = _clientes[verify] = _nuevo_cliente(verify, con_cookies=False)
        return actual


def sesion(verify: bool = True) -> httpx.Client:
    """Un cliente propio que sí guarda cookies, para una conversación con sesión (`with sesion() as s:`)."""
    return _nuevo_cliente(verify, con_cookies=True)


def cerrar_clientes() -> None:
    """Cierra los clientes compartidos; el siguiente `cliente()` crea uno nuevo (tests, o cambiar de transporte)."""
    with _candado:
        viejos = list(_clientes.values())
        _clientes.clear()
    for viejo in viejos:
        viejo.close()


def _motivo(exc: Exception) -> str:
    return str(exc) or type(exc).__name__


def _fuera_de_plazo() -> bool:
    hasta = getattr(_reloj, "hasta", None)
    return hasta is not None and time.monotonic() > hasta


def _vigilados(trozos: Iterable[bytes]) -> Iterator[bytes]:
    """The same pieces, stopping when the call is out of time or they add up to more than any response may have."""
    total = 0
    for trozo in trozos:
        # httpx's read timeout is per chunk: a server dripping bytes would never reach it.
        if _fuera_de_plazo():
            raise httpx.ReadTimeout("out of time")
        total += len(trozo)
        if total > _MAX_BYTES_RESPUESTA:
            raise ErrorConexion(t("la respuesta es demasiado grande"), legible=True)
        yield trozo


def _descomprimidos(trozos: Iterable[bytes], codificacion: str) -> Iterator[bytes]:
    """Undoes one Content-Encoding, in pieces of at most `_TROZO` bytes. What comes after its end is read, not used."""
    ventana = _VENTANAS[codificacion]
    zip_ = None
    inicio = b""
    for crudo in trozos:
        if zip_ is None:
            inicio += crudo
            if len(inicio) < 2:
                continue
            crudo = inicio
            if codificacion == "deflate" and (crudo[0] & 15 != 8 or int.from_bytes(crudo[:2]) % 31):
                ventana = -zlib.MAX_WBITS  # deflate may come raw, without zlib's header
            zip_ = zlib.decompressobj(ventana)
        while not zip_.eof:
            try:
                trozo = zip_.decompress(crudo, _TROZO)
            except zlib.error as exc:
                raise httpx.DecodingError(str(exc)) from exc
            crudo = zip_.unconsumed_tail
            if trozo:
                yield trozo
            if not crudo and len(trozo) < _TROZO:
                break


def _trozos(recibida: httpx.Response, descomprimir: bool) -> Iterator[bytes]:
    """The body in pieces, decompressed here rather than by httpx: it would inflate a whole chunk at once, and says
    nothing of one that inflates to nothing. An encoding that wasn't asked for is left as it came, as httpx does."""
    trozos = _vigilados(recibida.iter_raw())
    if descomprimir:
        partes = [p.strip().lower() for p in recibida.headers.get("content-encoding", "").split(",")]
        codificaciones = [p for p in partes if p in _VENTANAS]
        if len(codificaciones) > _MAX_CODIFICACIONES:
            raise httpx.DecodingError("too many content encodings")
        for codificacion in reversed(codificaciones):
            trozos = _vigilados(_descomprimidos(trozos, codificacion))
    return trozos


def _leer(recibida: httpx.Response, limite: Optional[int]) -> httpx.Response:
    """The response with its body read, and its connection released.

    With `limite` the body is cut there and read as it came, without decompressing: a server that compresses although
    asked not to can't inflate the memory with a small gzip. Without it the body is decompressed and has to fit in
    `_MAX_BYTES_RESPUESTA`; an error's body is cut at `_MAX_BYTES_ERROR`. The response returned has no
    Content-Encoding or Content-Length: its body is already what was read."""
    es_error = recibida.status_code >= 400
    cortar = limite is not None or es_error
    tope = _MAX_BYTES_RESPUESTA if limite is None else limite
    if es_error:
        tope = min(tope, _MAX_BYTES_ERROR)
    cuerpo = bytearray()
    for trozo in _trozos(recibida, descomprimir=limite is None):
        if not cortar and len(cuerpo) + len(trozo) > tope:
            raise ErrorConexion(t("la respuesta es demasiado grande"), legible=True)
        cuerpo.extend(trozo[: tope - len(cuerpo)])
        if cortar and len(cuerpo) >= tope:
            break
    # En bytes, tal como llegaron: pasar por texto rompería con una cabecera no ASCII (UnicodeEncodeError).
    propias = [(k, v) for k, v in recibida.headers.raw if k.lower() not in (b"content-encoding", b"content-length")]
    return httpx.Response(recibida.status_code, headers=propias, content=bytes(cuerpo), request=recibida.request)


def _es_segura(url: str) -> bool:
    return urllib.parse.urlsplit(url).scheme == "https"


def _mismo_servidor(a: httpx.URL, b: httpx.URL) -> bool:
    """¿Las dos URL apuntan al mismo servidor? Esquema, nombre y puerto iguales, y nada más.

    Es estricto a propósito: `www.x.com` no es `x.com`, otro puerto es otro servicio y un punto final
    (`x.com.`) tampoco se unifica. httpx ya baja el nombre a minúsculas y deja el puerto en `None` cuando es el
    del esquema (443 en https), así que `HTTPS://X.com:443/a` y `https://x.com/b` salen iguales. Quien necesite
    seguir una redirección así (la URL guardada es el dominio pelado y el sitio manda a `www.`) corrige la URL."""
    return a.scheme == b.scheme and a.host == b.host and a.port == b.port


def _host_sin_claves(host: str, url: str) -> str:
    """El nombre del servidor destino con la clave de la petición tapada: un servidor ajeno podría ponerla en el
    nombre (`https://CLAVE.ejemplo/`) y el mensaje la enseñaría. httpx pasa el nombre a minúsculas, así que la
    clave se busca sin distinguirlas."""
    from .base import _claves_de  # base importa este módulo: el import va dentro para no cerrar el ciclo

    for clave in _claves_de(url):
        host = re.sub(re.escape(clave), "***", host, flags=re.IGNORECASE)
    return host


def _pedir_y_leer(usar: httpx.Client, metodo: str, url: str, cabeceras: dict[str, str], contenido: Optional[bytes],
                  timeout: float, comprobar: Optional[Callable[[httpx.URL, httpx.URL, httpx.URL], None]] = None,
                  limite: Optional[int] = None) -> httpx.Response:
    """Follows redirects by hand, never reading a redirect's own body: `comprobar(origin, previous, next)`, if given,
    looks at each hop's destination before it is asked and raises `ErrorConexion` to refuse it. The last response is
    read by `_leer`."""
    peticion = usar.build_request(metodo, url, headers=cabeceras, content=contenido, timeout=httpx.Timeout(timeout))
    origen = peticion.url
    for _ in range(_MAX_REDIRECCIONES + 1):
        recibida = usar.send(peticion, stream=True, follow_redirects=False)
        try:
            siguiente = recibida.next_request
            if siguiente is None:
                return _leer(recibida, limite)
        finally:
            recibida.close()
        if comprobar is not None:
            comprobar(origen, peticion.url, siguiente.url)
        peticion = siguiente
    raise ErrorConexion(t("demasiadas redirecciones"), legible=True)


def _pedir_solo_seguras(usar: httpx.Client, metodo: str, url: str, cabeceras: dict[str, str],
                        contenido: Optional[bytes], timeout: float) -> httpx.Response:
    """Sigue las redirecciones a mano para mirar el destino de cada salto antes de pedirlo.

    Cada salto debe ser https y del mismo servidor que la petición original: la clave viaja en la URL y un
    destino ajeno la recibiría. Los mensajes llevan, como mucho, el nombre del servidor destino, nunca la URL."""
    def comprobar(origen: httpx.URL, _anterior: httpx.URL, siguiente: httpx.URL) -> None:
        if not _es_segura(str(siguiente)):
            raise ErrorConexion(t("redirección a una dirección sin https"), legible=True)
        if not _mismo_servidor(origen, siguiente):
            raise ErrorConexion(t("redirección a otro servidor ({host})", host=_host_sin_claves(siguiente.host, url)),
                                legible=True)

    return _pedir_y_leer(usar, metodo, url, cabeceras, contenido, timeout, comprobar)


def _salto_permitido(anterior: httpx.URL, siguiente: httpx.URL) -> bool:
    """A hop `solo_mismo_servidor` follows: the same server (`_mismo_servidor`), or the same name moving from http on
    its default port to https on its default one (a proxy that forces https). Never down to http, nor to another
    name or port."""
    if _mismo_servidor(anterior, siguiente):
        return True
    return (anterior.scheme == "http" and siguiente.scheme == "https" and anterior.host == siguiente.host
            and anterior.port in (None, 80) and siguiente.port in (None, 443))


def _pedir_mismo_servidor(usar: httpx.Client, metodo: str, url: str, cabeceras: dict[str, str],
                          contenido: Optional[bytes], timeout: float) -> httpx.Response:
    """Follows a redirect only to the same server, or the http to https upgrade of the same name, each hop checked
    against the previous one: the key travels in a header of its own (X-Api-Key), which httpx would send on to any
    host. Any other hop is refused before it is asked."""
    def comprobar(_origen: httpx.URL, anterior: httpx.URL, siguiente: httpx.URL) -> None:
        if not _salto_permitido(anterior, siguiente):
            raise ErrorConexion(t("el servidor ha respondido con una redirección"), legible=True)

    return _pedir_y_leer(usar, metodo, url, cabeceras, contenido, timeout, comprobar)


def _sin_seguir(_origen: httpx.URL, _anterior: httpx.URL, _siguiente: httpx.URL) -> None:
    raise ErrorConexion(t("el servidor ha respondido con una redirección"), legible=True)


def pedir(
    metodo: str,
    url: str,
    *,
    cabeceras: Optional[dict[str, str]] = None,
    contenido: Optional[bytes] = None,
    timeout: float,
    verify: bool = True,
    en_sesion: Optional[httpx.Client] = None,
    limite: Optional[int] = None,
    solo_seguras: bool = False,
    sin_redirecciones: bool = False,
    solo_mismo_servidor: bool = False,
) -> httpx.Response:
    """Hace la petición y devuelve la respuesta ya leída entera (2xx/3xx tras seguir las redirecciones).

    Con `limite` (bytes) solo se leen los primeros `limite` bytes del cuerpo y se corta ahí, para no traerse
    en memoria el cuerpo enorme de un servidor ajeno cuando solo interesa el principio. Sin él, una respuesta que
    pase de `_MAX_BYTES_RESPUESTA` es un `ErrorConexion`.

    Lanza `ErrorHTTP` con un 4xx/5xx y `ErrorConexion` si no hay respuesta. Cualquier otra excepción (una URL mal
    formada, por ejemplo) sale tal cual. `en_sesion` es un cliente de `sesion()`, para que viajen sus cookies.

    Con `solo_seguras` cada redirección se comprueba antes de seguirla y corta con `ErrorConexion` una que baje a
    `http://` o que vaya a otro servidor (otro nombre, otro puerto; ver `_mismo_servidor`): la URL de la petición
    puede llevar una clave y no debe viajar en claro (tampoco hacia un proxy del entorno, por eso no hay excepción
    para loopback) ni a un tercero.

    Con `sin_redirecciones` no se sigue ninguna: una respuesta 3xx es un `ErrorConexion`. Para una clave en una
    cabecera propia (X-Api-Key), que httpx sí reenviaría a otro servidor.

    With `solo_mismo_servidor` a redirect is followed only to the same server, or from http to https on the same
    name and default ports (`_salto_permitido`); any other is an `ErrorConexion`. For a key in a header of its own
    on a server that may sit behind a proxy forcing https (Radarr/Sonarr)."""
    if (solo_seguras or solo_mismo_servidor) and limite is not None:
        # La lectura limitada sigue las redirecciones sin mirarlas: mejor negarse que fingir que protege.
        raise ValueError("solo_seguras y solo_mismo_servidor no se pueden combinar con limite")
    cabeceras = dict(cabeceras or {})
    if contenido is not None and not any(k.lower() == "content-type" for k in cabeceras):
        cabeceras["Content-Type"] = "application/x-www-form-urlencoded"
    # `_leer` no descomprime con `limite`, y sin él solo sabe estos dos.
    cabeceras = {k: v for k, v in cabeceras.items() if k.lower() != "accept-encoding"}
    cabeceras["Accept-Encoding"] = "gzip, deflate" if limite is None else "identity"
    usar = en_sesion if en_sesion is not None else cliente(verify)
    try:
        if sin_redirecciones:
            respuesta = _pedir_y_leer(usar, metodo.upper(), url, cabeceras, contenido, timeout, _sin_seguir, limite)
            if respuesta.is_redirect:  # a 3xx with no Location to follow
                _sin_seguir(respuesta.url, respuesta.url, respuesta.url)
        elif solo_seguras:
            respuesta = _pedir_solo_seguras(usar, metodo.upper(), url, cabeceras, contenido, timeout)
        elif solo_mismo_servidor:
            respuesta = _pedir_mismo_servidor(usar, metodo.upper(), url, cabeceras, contenido, timeout)
        else:
            respuesta = _pedir_y_leer(usar, metodo.upper(), url, cabeceras, contenido, timeout, limite=limite)
    except httpx.TimeoutException as exc:
        raise ErrorConexion(_motivo(exc), tiempo_agotado=True) from None
    except httpx.RequestError as exc:  # red, TLS, protocolo, demasiadas redirecciones
        raise ErrorConexion(_motivo(exc), sin_conexion=_sin_conexion(exc)) from None
    if respuesta.status_code >= 400:
        raise ErrorHTTP(respuesta)
    return respuesta


def _sin_conexion(exc: httpx.RequestError) -> bool:
    """Whether the host couldn't be reached at all (DNS, refused, unreachable). httpx reports a failed TLS handshake
    (a bad certificate) as a ConnectError too, but there the host did answer."""
    if not isinstance(exc, httpx.ConnectError):
        return False
    causa: Optional[BaseException] = exc
    for _ in range(10):  # the chain is short; the bound only guards against a cycle
        if causa is None:
            break
        if isinstance(causa, ssl.SSLError):
            return False
        causa = causa.__cause__ or causa.__context__
    texto_error = str(exc).lower()
    return not any(palabra in texto_error for palabra in ("ssl", "certificate", "tls"))


def _direcciones_publicas(url: httpx.URL) -> list[str]:
    """The addresses to connect to for `url`, in the resolver's order: refuses a destination that is not on the public internet (loopback,
    private, link-local, reserved...), since `pedir_publica` asks URLs that strangers chose and they must not make the
    app call into the user's network. Every address the name resolves to must be public."""
    if url.scheme not in ("http", "https") or not url.host:
        raise ErrorConexion(f"not a web address: {url.scheme}")
    try:
        direcciones = _resolver(url.host, url.port or (443 if url.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError as exc:  # the name doesn't resolve: the host can't be reached
        raise ErrorConexion(_motivo(exc), sin_conexion=True) from None
    ips = [ipaddress.ip_address(str(d[4][0]).split("%", 1)[0]) for d in direcciones]
    if not ips:
        raise ErrorConexion(f"no address for {url.host}", sin_conexion=True)
    if any(not ip.is_global for ip in ips):
        raise ErrorConexion(f"not a public address: {url.host}")
    return list(dict.fromkeys(str(ip) for ip in ips))


def _proxy_para(url: httpx.URL) -> Optional[str]:
    """The proxy from the environment this URL goes through (HTTP(S)_PROXY, ALL_PROXY, minus NO_PROXY), decided on the
    URL as given, with its name; None for a direct connection or under a test transport."""
    if _transporte_de_prueba is not None:
        return None
    import urllib.request  # only for the environment's proxy settings
    proxies = urllib.request.getproxies()
    proxy = proxies.get(url.scheme) or proxies.get("all")
    if not proxy:
        return None
    # NO_PROXY may name a host with its port (`example.test:8443`): the check gets the port too, the scheme's default
    # one when the URL has none (httpx drops an explicit `:443`, and `example.test:443` must still match it).
    puerto = url.port or (443 if url.scheme == "https" else 80)
    if urllib.request.proxy_bypass(url.host) or urllib.request.proxy_bypass(f"{url.host}:{puerto}"):
        return None
    return proxy


def _cliente_de_un_salto(proxy: Optional[str]) -> httpx.Client:
    """A client of its own for one hop of `pedir_publica`, closed after it: the shared pool keys connections by
    address, and a connection made for one name pinned to an address must never serve another name on that address
    (its certificate was checked for the first). It reads no environment: the proxy was decided on the original URL."""
    return httpx.Client(verify=_contexto_ssl(True), follow_redirects=False, trust_env=False, proxy=proxy,
                        cookies=_sin_cookies(), transport=_transporte_de_prueba)


def _descomprimir(cuerpo: bytes, codificacion: str, limite: int) -> bytes:
    """The start of a gzip or deflate body, decoded to at most `limite` bytes (a host may compress even when asked
    not to); any other encoding, or one that doesn't decode, is left as it came."""
    codificacion = codificacion.strip().lower()
    bits = _VENTANAS.get(codificacion)
    if bits is None:
        return cuerpo
    for intento in (bits, -zlib.MAX_WBITS) if codificacion == "deflate" else (bits,):  # deflate may come raw
        try:
            return zlib.decompressobj(intento).decompress(cuerpo, limite)
        except zlib.error:
            continue
    return cuerpo


def pedir_publica(url: str, *, timeout: float, limite: int, plazo: Optional[float] = None) -> httpx.Response:
    """GET of a URL someone else chose (a hosted image), reading at most `limite` bytes of the answer.

    Redirects are followed by hand, up to `_MAX_REDIRECCIONES`. For each destination, the first one too, the name is
    resolved once here, every address must be public (`_direcciones_publicas`), and the connection goes to that checked
    address (the name still goes as Host and as the TLS server name, so the certificate is checked for it): a name
    that answers differently on a second lookup (DNS rebinding) can't send it elsewhere. When nothing answers at one
    address, the name's next public address is tried. Once some hop answered, a later failed connection is not
    `sin_conexion` and carries `respondio` (the original host is up); neither is one where some address failed the TLS
    handshake and the rest refused the connection (a TLS failure means the host answered). Each hop has its own client
    (`_cliente_de_un_salto`), so no connection is shared between names or with the rest of the app. Any public host
    is fine, so a host that sends its images to a CDN still works. Behind a proxy from the environment the proxy
    connects by name, so only the lookup here is checked (an accepted limit: the proxy is the user's egress policy).
    A redirect's own body is never read, nor a 404's or 410's (the status says it all). `plazo` (a `time.monotonic()`
    instant) bounds the whole call: each address and hop gets only what is left of it, and none starts once it has
    passed. The response's `url` is the final one, with its name. Raises like `pedir`; a destination that is not public
    is an `ErrorConexion` that is not `sin_conexion`."""
    actual = httpx.URL(url)
    respondio = False  # once a hop answered, a later failure doesn't mean the original host is unreachable
    try:
        for _ in range(_MAX_REDIRECCIONES + 1):
            try:
                direcciones = _direcciones_publicas(actual)
            except ErrorConexion as exc:
                if not respondio:
                    raise
                # A redirect to a name that doesn't resolve (or isn't public): the first host did answer.
                raise ErrorConexion(exc.motivo, respondio=True) from None
            proxy = _proxy_para(actual)
            # The proxy connects by name (and a tunnel checks the certificate against what it's given): no pin.
            destinos: list[Optional[str]] = [None] if proxy else list(direcciones)
            # Some address of this name failed the TLS handshake (it answered) or timed out (no proof it's gone).
            incierto = False
            for n, ip in enumerate(destinos):
                queda = timeout if plazo is None else min(timeout, plazo - time.monotonic())
                if queda <= 0:
                    raise httpx.ConnectTimeout("out of time")
                cabeceras = {"Accept-Encoding": "identity"}
                usar = _cliente_de_un_salto(proxy)
                try:
                    if ip is None:
                        peticion = usar.build_request("GET", actual, headers=cabeceras, timeout=httpx.Timeout(queda))
                    else:
                        cabeceras["Host"] = actual.netloc.decode("ascii")
                        peticion = usar.build_request("GET", actual.copy_with(host=ip), headers=cabeceras,
                                                      timeout=httpx.Timeout(queda),
                                                      extensions={"sni_hostname": actual.host})
                    recibida = usar.send(peticion, stream=True, follow_redirects=False)
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    usar.close()
                    incierto = incierto or not (isinstance(exc, httpx.ConnectError) and _sin_conexion(exc))
                    if n == len(destinos) - 1:
                        if incierto and isinstance(exc, httpx.ConnectError) and _sin_conexion(exc):
                            raise ErrorConexion(_motivo(exc), respondio=respondio) from None
                        raise
                    continue  # nothing answered at this address: the name's next public one may
                except BaseException:
                    usar.close()
                    raise
                break
            respondio = True
            try:
                ubicacion = recibida.headers.get("location")
                if recibida.is_redirect and ubicacion:
                    actual = actual.join(ubicacion)
                    continue
                cuerpo = bytearray()
                for trozo in (() if recibida.status_code in (404, 410) else recibida.iter_raw()):
                    # httpx's read timeout is per chunk: a host dripping bytes would outlive the deadline.
                    if plazo is not None and time.monotonic() > plazo:
                        raise httpx.ReadTimeout("out of time")
                    cuerpo.extend(trozo[: limite - len(cuerpo)])
                    if len(cuerpo) >= limite:
                        break
                propias = [(k, v) for k, v in recibida.headers.raw
                           if k.lower() not in (b"content-encoding", b"content-length")]
                contenido = _descomprimir(bytes(cuerpo), recibida.headers.get("content-encoding", ""), limite)
                respuesta = httpx.Response(recibida.status_code, headers=propias, content=contenido,
                                           request=httpx.Request("GET", actual))
                break
            finally:
                recibida.close()
                usar.close()
        else:
            raise ErrorConexion("too many redirects", respondio=respondio)
    except httpx.TimeoutException as exc:
        raise ErrorConexion(_motivo(exc), tiempo_agotado=True, respondio=respondio) from None
    except httpx.RequestError as exc:
        raise ErrorConexion(_motivo(exc), sin_conexion=_sin_conexion(exc) and not respondio,
                            respondio=respondio) from None
    if respuesta.status_code >= 400:
        raise ErrorHTTP(respuesta)
    return respuesta


def plazos(timeout: float, *, lectura_larga: bool = False) -> tuple[float, float]:
    """(httpx timeout, `con_plazo` limit) of a call. A long read (a whole Radarr/Sonarr library, a series' files, a
    queue or history page) can take a minute on a big library before its first byte arrives, so both grow: raising
    only the clock limit would still end it at httpx's read timeout."""
    if lectura_larga:
        total = max(timeout * 4, 60)
        return total - 5, total
    return timeout, timeout + 5


def con_plazo(funcion: Callable[[], T], segundos: float) -> T:
    """Llama a `funcion` con un límite de reloj para la llamada entera, DNS incluido.

    Corre en un hilo *daemon* y se espera como mucho `segundos`: si no ha vuelto, lanza `PlazoAgotado` y el hilo
    se queda atrás sin impedir que el proceso termine (un ejecutor no daemon se quedaría esperándolo al cerrar). Si
    estaba leyendo una respuesta, la deja a medias poco después.
    Lo que lance `funcion` se relanza aquí."""
    resultado: dict[str, Any] = {}

    def _trabajo() -> None:
        _reloj.hasta = time.monotonic() + segundos + _MARGEN_DEL_PLAZO
        try:
            resultado["valor"] = funcion()
        except BaseException as exc:  # noqa: BLE001 — se relanza en el hilo que llama
            resultado["error"] = exc

    hilo = threading.Thread(target=_trabajo, daemon=True, name="http-con-plazo")
    hilo.start()
    hilo.join(timeout=segundos)
    if hilo.is_alive():
        raise PlazoAgotado()
    if "error" in resultado:
        raise resultado["error"]
    return resultado["valor"]


__all__ = [
    "ErrorConexion", "ErrorHTTP", "PlazoAgotado",
    "cerrar_clientes", "cliente", "con_plazo", "pedir", "pedir_publica", "plazos", "sesion", "texto",
]
