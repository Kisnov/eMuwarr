"""integrations/http_cliente.py: la única puerta de las peticiones salientes, y lo que hereda de urllib."""
from __future__ import annotations

import gzip
import ssl
import threading
import time
import zlib

import httpx
import pytest

from emuwarez_uploadrr.integrations import http_cliente
from tests.http_falso import falla_conexion, respuesta, tiempo_agotado

_URL = "https://emuwarez.invalid/api/torrents/filter?api_token=CLAVESECRETA123&perPage=1"


@pytest.fixture
def clientes_reales():
    http_cliente.cerrar_clientes()
    yield
    http_cliente.cerrar_clientes()


def _contexto(cliente: httpx.Client) -> ssl.SSLContext:
    return cliente._transport._pool._ssl_context


def test_verify_true_usa_los_certificados_del_sistema(clientes_reales):
    contexto = _contexto(http_cliente.cliente(True))
    assert contexto.verify_mode == ssl.CERT_REQUIRED and contexto.check_hostname is True
    # Los del sistema, como urllib (ssl.create_default_context), no solo los de certifi.
    assert contexto.cert_store_stats() == ssl.create_default_context().cert_store_stats()


def test_verify_false_no_comprueba_nada(clientes_reales):
    contexto = _contexto(http_cliente.cliente(False))
    assert contexto.verify_mode == ssl.CERT_NONE and contexto.check_hostname is False


def test_un_cliente_compartido_por_cada_verify(clientes_reales):
    assert http_cliente.cliente(True) is http_cliente.cliente(True)
    assert http_cliente.cliente(False) is http_cliente.cliente(False)
    assert http_cliente.cliente(True) is not http_cliente.cliente(False)
    viejo = http_cliente.cliente(True)
    http_cliente.cerrar_clientes()
    assert viejo.is_closed and http_cliente.cliente(True) is not viejo


def test_el_cliente_compartido_sigue_redirecciones_como_urllib(clientes_reales):
    cliente = http_cliente.cliente(True)
    assert cliente.follow_redirects is True and cliente.max_redirects == 10


def test_pedir_devuelve_la_respuesta_leida(http_falso):
    http_falso.responde(respuesta(200, cuerpo=b"hola"))
    r = http_cliente.pedir("get", "http://radarr:7878/x", timeout=5)
    assert r.status_code == 200 and r.content == b"hola"
    assert http_falso.ultima.method == "GET"


def test_un_cuerpo_sin_content_type_va_como_formulario_como_en_urllib(http_falso):
    http_cliente.pedir("POST", "https://api.imgbb.com/1/upload", contenido=b"", timeout=5)
    assert http_falso.ultima.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert http_falso.ultima.headers["Content-Length"] == "0"
    http_cliente.pedir("POST", "https://x.invalid/", contenido=b"{}", cabeceras={"content-type": "application/json"},
                       timeout=5)
    assert http_falso.ultima.headers.get_list("Content-Type") == ["application/json"]
    http_cliente.pedir("GET", "https://x.invalid/", timeout=5)
    assert "Content-Type" not in http_falso.ultima.headers


class _CuerpoEnTrozos(httpx.SyncByteStream):
    """Un cuerpo que reparte en trozos y apunta cuántos se han pedido: prueba que la lectura se corta a tiempo."""

    def __init__(self, trozos: int, tamano: int, relleno: bytes = b"a") -> None:
        self.trozos, self.tamano, self.relleno, self.pedidos = trozos, tamano, relleno, 0

    def __iter__(self):
        for _ in range(self.trozos):
            self.pedidos += 1
            yield self.relleno * self.tamano


def test_con_limite_no_se_leen_mas_trozos_que_los_necesarios(http_falso):
    cuerpo = _CuerpoEnTrozos(trozos=1000, tamano=1024)
    http_falso.responde(lambda req: httpx.Response(200, headers={"X-Uno": "1"}, stream=cuerpo, request=req))
    r = http_cliente.pedir("POST", "https://x.invalid/", contenido=b"", timeout=5, limite=4096)
    assert r.status_code == 200 and r.headers["X-Uno"] == "1"
    assert r.content == b"a" * 4096
    assert cuerpo.pedidos == 4  # 4 trozos de 1 KiB llenan el límite; los otros 996 no se piden


def test_con_limite_se_pide_sin_comprimir_y_no_se_descomprime(http_falso):
    import gzip

    comprimido = gzip.compress(b"A" * (16 * 1024 * 1024))
    http_falso.responde(lambda req: httpx.Response(
        200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(comprimido), request=req))
    r = http_cliente.pedir("POST", "https://x.invalid/", contenido=b"", timeout=5, limite=4096)
    assert http_falso.ultima.headers["Accept-Encoding"] == "identity"
    assert len(r.content) == 4096 and r.content != b"A" * 4096  # tal cual llegó: sin descomprimir
    assert "content-encoding" not in r.headers


def test_con_limite_una_cabecera_no_ascii_no_rompe_la_respuesta(http_falso):
    http_falso.responde(lambda req: httpx.Response(
        200, headers=[(b"Server", "Caf\xe9".encode("latin-1")), (b"X-Otra", b"ok")],
        stream=httpx.ByteStream(b"hola"), request=req))
    r = http_cliente.pedir("POST", "https://x.invalid/", contenido=b"", timeout=5, limite=4096)
    assert r.content == b"hola" and r.headers["X-Otra"] == "ok"
    assert dict(r.headers.raw)[b"Server"] == "Caf\xe9".encode("latin-1")


def test_con_limite_un_error_http_lleva_el_cuerpo_cortado(http_falso):
    http_falso.responde(respuesta(400, cuerpo=b"b" * 1_000_000))
    with pytest.raises(http_cliente.ErrorHTTP) as e:
        http_cliente.pedir("POST", "https://x.invalid/", contenido=b"", timeout=5, limite=4096)
    assert e.value.status == 400 and len(e.value.contenido) == 4096


def test_con_limite_un_cuerpo_corto_llega_entero(http_falso):
    http_falso.responde(respuesta(200, cuerpo=b"corto"))
    assert http_cliente.pedir("GET", "https://x.invalid/", timeout=5, limite=4096).content == b"corto"


def test_un_4xx_o_5xx_es_error_http_con_codigo_cabeceras_y_cuerpo(http_falso):
    http_falso.responde(respuesta(429, cuerpo="más despacio".encode(), headers={"Retry-After": "30"}))
    with pytest.raises(http_cliente.ErrorHTTP) as info:
        http_cliente.pedir("GET", _URL, timeout=5)
    exc = info.value
    assert exc.status == 429
    assert exc.headers["Retry-After"] == "30"
    assert exc.contenido == "más despacio".encode()
    assert exc.texto() == "más despacio" and exc.texto(2) == "m\ufffd"
    assert "CLAVESECRETA123" not in str(exc) and "CLAVESECRETA123" not in repr(exc)


@pytest.mark.parametrize("fallo,agotado", [
    (falla_conexion("[Errno 111] Connection refused"), False),
    (httpx.ReadError("Connection reset by peer"), False),
    (httpx.RemoteProtocolError("Server disconnected without sending a response."), False),
    (tiempo_agotado(), True),
    (httpx.ReadTimeout("The read operation timed out"), True),
])
def test_sin_respuesta_es_error_de_conexion(http_falso, fallo, agotado):
    http_falso.responde(fallo)
    with pytest.raises(http_cliente.ErrorConexion) as info:
        http_cliente.pedir("GET", _URL, timeout=5)
    assert info.value.tiempo_agotado is agotado
    assert info.value.motivo == str(fallo)
    assert info.value.__cause__ is None and info.value.__suppress_context__ is True
    assert "CLAVESECRETA123" not in str(info.value) and "CLAVESECRETA123" not in repr(info.value)


def test_sigue_las_redirecciones_de_un_get(http_falso):
    http_falso.responde(
        respuesta(301, headers={"Location": "https://radarr.example/api/v3/movie"}),
        respuesta(200, json=[]),
    )
    r = http_cliente.pedir("GET", "http://radarr.example/api/v3/movie", cabeceras={"X-Api-Key": "K"}, timeout=5)
    assert r.status_code == 200
    assert http_falso.urls == ["http://radarr.example/api/v3/movie", "https://radarr.example/api/v3/movie"]
    assert http_falso.ultima.headers["X-Api-Key"] == "K"  # urllib también la reenviaba


def test_un_post_redirigido_con_303_sigue_como_get_sin_cuerpo(http_falso):
    http_falso.responde(respuesta(303, headers={"Location": "/hecho"}), respuesta(200))
    http_cliente.pedir("POST", "https://x.invalid/form", contenido=b"a=1", timeout=5)
    assert [p.method for p in http_falso.peticiones] == ["POST", "GET"]
    assert http_falso.ultima.content == b""


def test_un_bucle_de_redirecciones_es_error_de_conexion(http_falso):
    http_falso.responde(respuesta(302, headers={"Location": "https://x.invalid/otra"}))
    with pytest.raises(http_cliente.ErrorConexion):
        http_cliente.pedir("GET", "https://x.invalid/", timeout=5)
    assert len(http_falso.peticiones) == 11  # la primera y 10 redirecciones, como urllib


def test_el_cliente_compartido_no_guarda_cookies(http_falso):
    """urllib no guardaba ninguna: la cookie de un servicio no viaja en la petición siguiente."""
    http_falso.responde(respuesta(200, headers={"Set-Cookie": "laravel_session=abc; path=/"}), respuesta(200))
    http_cliente.pedir("GET", "https://emuwarez.invalid/api/a", timeout=5)
    http_cliente.pedir("GET", "https://emuwarez.invalid/api/b", timeout=5)
    assert "Cookie" not in http_falso.ultima.headers
    assert not http_cliente.cliente(True).cookies


def test_una_sesion_si_guarda_las_cookies(http_falso):
    http_falso.responde(respuesta(200, headers={"Set-Cookie": "SID=abc; path=/"}), respuesta(200))
    with http_cliente.sesion() as s:
        http_cliente.pedir("POST", "http://qbit:8080/api/v2/auth/login", contenido=b"x", timeout=5, en_sesion=s)
        http_cliente.pedir("GET", "http://qbit:8080/api/v2/app/version", timeout=5, en_sesion=s)
    assert http_falso.ultima.headers["Cookie"] == "SID=abc"
    # Y no se queda en el compartido.
    http_cliente.pedir("GET", "http://qbit:8080/api/v2/app/version", timeout=5)
    assert "Cookie" not in http_falso.ultima.headers


def test_una_url_mal_formada_sale_tal_cual(http_falso):
    with pytest.raises(httpx.InvalidURL):
        http_cliente.pedir("GET", "http://radarr:abc/api", timeout=5)


def test_texto_cambia_lo_que_no_es_utf8():
    assert http_cliente.texto(b"caf\xe9") == "caf\ufffd"
    assert http_cliente.texto(b"abcdef", 3) == "abc"


def test_ninguna_peticion_sale_por_otro_lado():
    """Una sola puerta: nadie más importa urllib.request, http.client ni httpx en el código de la aplicación."""
    from pathlib import Path
    import re

    raiz = Path(__file__).resolve().parent.parent / "emuwarez_uploadrr"
    prohibido = re.compile(r"^\s*(?:import|from)\s+(?:urllib\.request|urllib\.error|http\.client|httpx|requests)\b",
                           re.M)
    culpables = [
        str(f.relative_to(raiz)) for f in raiz.rglob("*.py")
        if f.name != "http_cliente.py" and prohibido.search(f.read_text(encoding="utf-8"))
    ]
    assert culpables == []


# arr_request: los mismos errores de siempre, ahora desde http_cliente.

def test_arr_request_devuelve_el_json_con_sus_cabeceras(http_falso):
    from emuwarez_uploadrr.integrations.arr_base import arr_request
    http_falso.responde(respuesta(200, json=[{"id": 1}]), respuesta(200))
    assert arr_request("GET", "http://radarr:7878/api/v3/movie", "K") == [{"id": 1}]
    p = http_falso.ultima
    assert p.headers["X-Api-Key"] == "K" and p.headers["User-Agent"] == "emuwarr/3"
    assert p.extensions["timeout"]["read"] == 15
    assert arr_request("PUT", "http://radarr:7878/api/v3/movie/1", "K", data={"a": 1}) == {}
    assert http_falso.ultima.content == b'{"a": 1}'


@pytest.mark.parametrize("fallo,tipo,texto", [
    (respuesta(401), "ArrAuthError", "radarr:7878 rechaza la API key (HTTP 401)"),
    (respuesta(403), "ArrAuthError", "(HTTP 403)"),
    (respuesta(500, cuerpo=b"boom"), "ArrApiError", "radarr:7878 ha tenido un error interno (HTTP 500)"),
    (respuesta(200, cuerpo=b"<html>"), "ArrApiError", "radarr:7878 ha devuelto una respuesta que no se entiende"),
    (falla_conexion("[Errno 111] Connection refused"), "ArrConnectionError", "radarr:7878 rechaza la conexión"),
    (tiempo_agotado(), "ArrConnectionError", "radarr:7878 no responde: tiempo de espera agotado"),
])
def test_arr_request_traduce_los_errores(http_falso, fallo, tipo, texto):
    from emuwarez_uploadrr.integrations import arr_base
    http_falso.responde(fallo)
    with pytest.raises(arr_base.ArrClientError) as info:
        arr_base.arr_request("GET", "http://radarr:7878/api/v3/movie", "K")
    assert type(info.value).__name__ == tipo
    assert texto in str(info.value)
    if tipo == "ArrApiError" and info.value.status_code:
        assert info.value.status_code == 500 and info.value.body == "boom"


def test_solo_seguras_corta_una_redireccion_a_http(http_falso):
    http_falso.responde(respuesta(302, headers={"Location": "http://otro.example/x"}))
    with pytest.raises(http_cliente.ErrorConexion):
        http_cliente.pedir("GET", "https://a.example/x?api_token=k", timeout=5, solo_seguras=True)
    assert len(http_falso.peticiones) == 1


def test_solo_seguras_sigue_una_redireccion_https_al_mismo_servidor(http_falso):
    http_falso.responde(
        respuesta(301, headers={"Location": "https://a.example/nueva?api_token=k"}),
        respuesta(200, cuerpo=b"ok"),
    )
    r = http_cliente.pedir("GET", "https://a.example/x?api_token=k", timeout=5, solo_seguras=True)
    assert r.content == b"ok"
    assert http_falso.urls == ["https://a.example/x?api_token=k", "https://a.example/nueva?api_token=k"]


@pytest.mark.parametrize("destino", [
    "HTTPS://A.EXAMPLE/nueva",  # el nombre no distingue mayúsculas
    "https://a.example:443/nueva",  # el puerto por defecto de https es el mismo que no ponerlo
    "/nueva",  # relativa
])
def test_solo_seguras_normaliza_mayusculas_y_puerto_por_defecto(http_falso, destino):
    http_falso.responde(respuesta(302, headers={"Location": destino}), respuesta(200))
    http_cliente.pedir("GET", "https://a.example/x?api_token=k", timeout=5, solo_seguras=True)
    assert len(http_falso.peticiones) == 2


@pytest.mark.parametrize("destino,servidor", [
    ("https://otro.example/x?api_token=k", "otro.example"),
    ("https://www.a.example/x?api_token=k", "www.a.example"),  # www. es otro servidor
    ("https://sub.a.example/x", "sub.a.example"),
    ("https://a.example:8443/x?api_token=k", "a.example"),  # mismo nombre, otro puerto
])
def test_solo_seguras_corta_una_redireccion_a_otro_servidor_sin_pedirla(http_falso, destino, servidor):
    http_falso.responde(respuesta(302, headers={"Location": destino}), respuesta(200))
    with pytest.raises(http_cliente.ErrorConexion) as info:
        http_cliente.pedir("GET", "https://a.example/x?api_token=CLAVESECRETA", timeout=5, solo_seguras=True)
    assert len(http_falso.peticiones) == 1  # la segunda petición no llegó a salir
    assert servidor in info.value.motivo and "otro servidor" in info.value.motivo
    # Sin la URL ni la clave en el mensaje (la clave viaja en la query).
    assert "api_token" not in info.value.motivo
    assert "CLAVESECRETA" not in repr(info.value) and "/x" not in info.value.motivo


def test_solo_seguras_no_enseña_la_clave_si_el_otro_servidor_la_pone_en_su_nombre(http_falso):
    http_falso.responde(respuesta(302, headers={"Location": "https://CLAVESECRETA.malo.example/x"}), respuesta(200))
    with pytest.raises(http_cliente.ErrorConexion) as info:
        http_cliente.pedir("GET", "https://a.example/x?api_token=CLAVESECRETA", timeout=5, solo_seguras=True)
    assert len(http_falso.peticiones) == 1
    assert "CLAVESECRETA" not in info.value.motivo and "CLAVESECRETA" not in repr(info.value)
    assert "***.malo.example" in info.value.motivo  # el resto del nombre sigue identificando el destino


def test_solo_seguras_corta_el_salto_a_otro_servidor_en_medio_de_la_cadena(http_falso):
    http_falso.responde(
        respuesta(302, headers={"Location": "https://a.example/uno"}),
        respuesta(302, headers={"Location": "https://malo.example/dos?api_token=k"}),
        respuesta(200),
    )
    with pytest.raises(http_cliente.ErrorConexion, match="otro servidor"):
        http_cliente.pedir("GET", "https://a.example/x?api_token=k", timeout=5, solo_seguras=True)
    assert http_falso.urls == ["https://a.example/x?api_token=k", "https://a.example/uno"]


def test_solo_seguras_corta_una_bajada_a_http_aunque_sea_el_mismo_nombre(http_falso):
    http_falso.responde(respuesta(302, headers={"Location": "http://a.example/x?api_token=k"}), respuesta(200))
    with pytest.raises(http_cliente.ErrorConexion, match="sin https"):
        http_cliente.pedir("GET", "https://a.example/x?api_token=k", timeout=5, solo_seguras=True)
    assert len(http_falso.peticiones) == 1


def test_sin_solo_seguras_una_redireccion_a_otro_servidor_se_sigue(http_falso):
    http_falso.responde(respuesta(302, headers={"Location": "https://otro.example/x"}), respuesta(200))
    http_cliente.pedir("GET", "https://a.example/x", timeout=5)
    assert len(http_falso.peticiones) == 2


def test_solo_seguras_con_limite_se_niega_en_vez_de_fingir(http_falso):
    with pytest.raises(ValueError):
        http_cliente.pedir("GET", "https://a.example/x", timeout=5, solo_seguras=True, limite=100)
    assert http_falso.peticiones == []


def test_una_respuesta_demasiado_grande_es_error_de_conexion(http_falso, monkeypatch):
    monkeypatch.setattr(http_cliente, "_MAX_BYTES_RESPUESTA", 100)
    comprimida = gzip.compress(bytes(101))
    http_falso.responde(respuesta(200, cuerpo=bytes(100)), respuesta(200, cuerpo=bytes(101)),
                        respuesta(200, cuerpo=comprimida, headers={"Content-Encoding": "gzip"}))
    assert len(http_cliente.pedir("GET", "http://nas:7878/", timeout=5).content) == 100
    for _ in range(2):
        with pytest.raises(http_cliente.ErrorConexion) as error:
            http_cliente.pedir("GET", "http://nas:7878/", timeout=5)
        assert error.value.legible and "demasiado grande" in error.value.motivo


def test_el_cuerpo_de_un_error_se_corta_y_conserva_el_codigo(http_falso, monkeypatch):
    monkeypatch.setattr(http_cliente, "_MAX_BYTES_ERROR", 10)
    http_falso.responde(respuesta(500, cuerpo=b"x" * 50))
    with pytest.raises(http_cliente.ErrorHTTP) as error:
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5)
    assert error.value.status == 500 and error.value.contenido == b"x" * 10


def test_una_respuesta_comprimida_llega_descomprimida(http_falso):
    http_falso.responde(respuesta(200, cuerpo=gzip.compress(b'{"a": 1}'), headers={"Content-Encoding": "gzip"}))
    assert http_cliente.pedir("GET", "http://nas:7878/", timeout=5).json() == {"a": 1}


def test_al_agotarse_el_plazo_se_deja_de_leer(http_falso, monkeypatch):
    monkeypatch.setattr(http_cliente, "_MARGEN_DEL_PLAZO", 0.0)
    cerrada = threading.Event()

    class Goteo(httpx.SyncByteStream):
        def __iter__(self):
            while not cerrada.is_set():
                time.sleep(0.01)
                yield b" "

        def close(self):
            cerrada.set()

    http_falso.responde(lambda peticion: httpx.Response(200, stream=Goteo(), request=peticion))
    with pytest.raises((http_cliente.PlazoAgotado, http_cliente.ErrorConexion)):
        http_cliente.con_plazo(lambda: http_cliente.pedir("GET", "http://nas:7878/", timeout=5), 0.1)
    assert cerrada.wait(5)


def test_sin_redirecciones_un_3xx_sin_destino_tambien_es_error(http_falso):
    http_falso.responde(respuesta(302))
    with pytest.raises(http_cliente.ErrorConexion):
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5, sin_redirecciones=True)


def test_con_limite_y_sin_redirecciones_se_pide_sin_comprimir(http_falso):
    http_falso.responde(respuesta(200, cuerpo=b"abcdef"))
    r = http_cliente.pedir("GET", "http://nas:7878/", timeout=5, sin_redirecciones=True, limite=3)
    assert r.content == b"abc" and http_falso.ultima.headers["Accept-Encoding"] == "identity"


@pytest.mark.parametrize("codificacion, ventana", [("gzip", 31), ("deflate", 15), ("deflate", -15)])
def test_una_respuesta_comprimida_se_descomprime_a_trozos(http_falso, codificacion, ventana):
    compresor = zlib.compressobj(wbits=ventana)
    datos = bytes(3 * http_cliente._TROZO) + b"fin"
    comprimida = compresor.compress(datos) + compresor.flush()
    recibida = httpx.Response(200, headers={"Content-Encoding": codificacion}, stream=httpx.ByteStream(comprimida))
    trozos = list(http_cliente._trozos(recibida, descomprimir=True))
    assert b"".join(trozos) == datos and max(map(len, trozos)) == http_cliente._TROZO

    http_falso.responde(respuesta(200, cuerpo=comprimida, headers={"Content-Encoding": codificacion}))
    assert http_cliente.pedir("GET", "http://nas:7878/", timeout=5).content == datos
    assert http_falso.ultima.headers["Accept-Encoding"] == "gzip, deflate"


def test_una_respuesta_mal_comprimida_es_error_de_conexion(http_falso):
    http_falso.responde(respuesta(200, cuerpo=b"no es gzip", headers={"Content-Encoding": "gzip"}))
    with pytest.raises(http_cliente.ErrorConexion):
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5)


def test_el_plazo_cuenta_aunque_lo_recibido_no_descomprima_a_nada(http_falso, monkeypatch):
    monkeypatch.setattr(http_cliente._reloj, "hasta", time.monotonic() - 1, raising=False)
    vacios = _CuerpoEnTrozos(50, 1, b"\x00\x00\x00\xff\xff")

    class Comprimido(httpx.SyncByteStream):
        def __iter__(self):
            yield gzip.compress(b"")[:10]
            yield from vacios

    http_falso.responde(lambda peticion: httpx.Response(200, headers={"Content-Encoding": "gzip"},
                                                        stream=Comprimido(), request=peticion))
    with pytest.raises(http_cliente.ErrorConexion) as error:
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5)
    assert error.value.tiempo_agotado and vacios.pedidos == 0


@pytest.mark.parametrize("limite, leidos", [(50, 10), (5, 5)])
def test_el_limite_de_un_error_vale_tambien_con_limite_propio(http_falso, monkeypatch, limite, leidos):
    monkeypatch.setattr(http_cliente, "_MAX_BYTES_ERROR", 10)
    http_falso.responde(respuesta(500, cuerpo=b"x" * 80))
    with pytest.raises(http_cliente.ErrorHTTP) as error:
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5, limite=limite)
    assert len(error.value.contenido) == leidos


def test_lo_que_llega_detras_de_un_cuerpo_comprimido_tambien_tiene_limite(http_falso, monkeypatch):
    monkeypatch.setattr(http_cliente, "_MAX_BYTES_RESPUESTA", 100)
    http_falso.responde(respuesta(200, cuerpo=gzip.compress(b"[]") + bytes(100), headers={"Content-Encoding": "gzip"}))
    with pytest.raises(http_cliente.ErrorConexion, match="demasiado grande"):
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5)


def test_identity_junto_a_gzip_no_cambia_nada(http_falso):
    http_falso.responde(respuesta(200, cuerpo=gzip.compress(b"[]"), headers={"Content-Encoding": "identity, gzip"}))
    assert http_cliente.pedir("GET", "http://nas:7878/", timeout=5).json() == []


@pytest.mark.parametrize("ventana", [15, -15])
def test_deflate_se_reconoce_aunque_el_primer_byte_llegue_solo(ventana):
    compresor = zlib.compressobj(wbits=ventana)
    cuerpo = compresor.compress(b"hola") + compresor.flush()
    assert b"".join(http_cliente._descomprimidos([cuerpo[:1], cuerpo[1:]], "deflate")) == b"hola"


def test_dos_codificaciones_seguidas_se_deshacen_en_orden(http_falso):
    cuerpo = zlib.compress(gzip.compress(b"[]"))
    http_falso.responde(respuesta(200, cuerpo=cuerpo, headers={"Content-Encoding": "gzip, deflate"}),
                        respuesta(200, cuerpo=cuerpo, headers={"Content-Encoding": ", ".join(["gzip"] * 50)}))
    assert http_cliente.pedir("GET", "http://nas:7878/", timeout=5).json() == []
    with pytest.raises(http_cliente.ErrorConexion):
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5)


def test_una_codificacion_intermedia_enorme_tambien_tiene_limite(http_falso, monkeypatch):
    monkeypatch.setattr(http_cliente, "_MAX_BYTES_RESPUESTA", 100_000)
    cuerpo = gzip.compress(gzip.compress(b"[]") + bytes(200_000))
    http_falso.responde(respuesta(200, cuerpo=cuerpo, headers={"Content-Encoding": "gzip, gzip"}))
    with pytest.raises(http_cliente.ErrorConexion, match="demasiado grande"):
        http_cliente.pedir("GET", "http://nas:7878/", timeout=5)


def test_con_limite_se_pide_sin_comprimir_aunque_se_pida_otra_cosa(http_falso):
    http_falso.responde(respuesta(200, cuerpo=b"abc"))
    http_cliente.pedir("GET", "http://nas:7878/", timeout=5, limite=3, cabeceras={"accept-encoding": "gzip"})
    assert http_falso.ultima.headers.get_list("Accept-Encoding") == ["identity"]
