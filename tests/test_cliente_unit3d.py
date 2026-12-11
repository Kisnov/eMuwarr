"""El cliente de la API de UNIT3D que comparten la app y Uploadrr (integrations/cliente_unit3d.py)."""
from __future__ import annotations

import asyncio
import logging
import urllib.parse
from pathlib import Path

import httpx
import pytest

from emuwarez_uploadrr.integrations import cliente_unit3d as cu

RAIZ = Path(__file__).resolve().parents[1]
COPIA_UPLOADRR = RAIZ / "uploadrr" / "src" / "utils" / "cliente_unit3d.py"
TRACKER = cu.Tracker(base_url="https://emu.test/", api_key=" CLAVE+/1 \n", user_agent=cu.user_agent("1.2.3"))


def _consulta(url: str) -> list[tuple[str, str]]:
    return urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query, keep_blank_values=True)


def test_la_copia_de_uploadrr_es_identica():
    """Uploadrr no importa la app: lleva el mismo módulo, byte a byte."""
    assert COPIA_UPLOADRR.read_bytes() == Path(cu.__file__).read_bytes()


def test_los_registros_de_httpx_no_apuntan_las_urls():
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpcore").isEnabledFor(logging.INFO)


# --- Núcleo -----------------------------------------------------------------

def test_una_ruta_lleva_la_clave_en_bearer_y_el_user_agent():
    url, cabeceras = cu.peticion(TRACKER, "/api/torrents/filter",
                                 {"perPage": 1, "categories[]": [1, 2], "name": "", "uploader": None})
    assert url == "https://emu.test/api/torrents/filter?perPage=1&categories%5B%5D=1&categories%5B%5D=2&name="
    assert cabeceras == {"User-Agent": "emuwarr/1.2.3", "Authorization": "Bearer CLAVE+/1"}


def test_en_la_url_la_clave_va_la_primera_y_sin_bearer():
    url, cabeceras = cu.peticion(TRACKER, "/api/torrents/filter", {"perPage": 1}, en_la_url=True)
    assert url == "https://emu.test/api/torrents/filter?api_token=CLAVE%2B%2F1&perPage=1"
    assert cabeceras == {"User-Agent": "emuwarr/1.2.3"}


def test_un_enlace_del_tracker_conserva_su_consulta_y_cambia_la_clave():
    enlace = "https://emu.test/api/torrents/filter?page=2&api_token=VIEJA&tmdbId=5"
    assert _consulta(cu.peticion(TRACKER, enlace)[0]) == [("page", "2"), ("tmdbId", "5")]
    assert _consulta(cu.peticion(TRACKER, enlace, en_la_url=True)[0]) == [
        ("api_token", "CLAVE+/1"), ("page", "2"), ("tmdbId", "5")]
    url, _ = cu.peticion(TRACKER, "https://EMU.test:443/torrent/download/7.abc", en_la_url=True)
    assert url == "https://EMU.test:443/torrent/download/7.abc?api_token=CLAVE%2B%2F1"


@pytest.mark.parametrize("enlace", [
    "https://otro.test/torrent/download/7", "http://emu.test/torrent/download/7",
    "https://emu.test:8443/torrent/download/7", "https://emu.test.otro.test/x",
])
def test_la_clave_no_va_a_otro_origen(enlace):
    with pytest.raises(cu.OtroOrigen):
        cu.peticion(TRACKER, enlace)


@pytest.mark.parametrize("enlace", ["https://[::1/x", "https://emu.test:99999/x"])
def test_un_enlace_que_no_es_una_url_no_se_pide(enlace):
    with pytest.raises(ValueError):
        cu.peticion(TRACKER, enlace)


@pytest.mark.parametrize("cuerpo", [
    {"data": {"attributes": {"seeders": 3}}}, {"attributes": {"seeders": 3}}, {"seeders": 3},
])
def test_los_atributos_del_torrent_con_o_sin_envoltorio(cuerpo):
    assert cu.atributos_torrent(cuerpo) == {"seeders": 3}


@pytest.mark.parametrize("cuerpo", [[], "x", None, {"data": []}])
def test_un_torrent_que_no_es_un_objeto(cuerpo):
    with pytest.raises(ValueError):
        cu.atributos_torrent(cuerpo)


RETO = '<!DOCTYPE html><html><head><title>Just a moment...</title></head><body><script src="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1"></script></body></html>'


@pytest.mark.parametrize("cabeceras, cuerpo, tipo", [
    ({"Content-Type": "application/json"}, b'{"message": "Unauthenticated."}', cu.JSON),
    ({}, b'  {"message": "Forbidden"}', cu.JSON),  # sin Content-Type, pero es JSON
    ({"content-type": "application/json"}, b'{"name": "Just a moment"}', cu.JSON),  # un título, no el reto
    ({"Content-Type": "text/html"}, RETO.encode(), cu.RETO),
    ({"Content-Type": "text/html"}, "<p>Checking your browser before accessing</p>", cu.RETO),
    ({"Content-Type": "text/html", "CF-Mitigated": "challenge"}, b"<html></html>", cu.RETO),
    ({"Content-Type": "text/html"}, b"<h1>403 Forbidden</h1>", cu.OTRA),
    ({}, b"", cu.OTRA),
    ({"Content-Type": "application/json"}, RETO.encode(), cu.RETO),  # la cabecera miente: decide el cuerpo
    ({"Content-Type": "application/json"}, b"<h1>Unauthorized</h1>", cu.OTRA),
    ({"Content-Type": "application/json"}, b"", cu.JSON),  # sin cuerpo, la cabecera
])
def test_tipo_de_respuesta(cabeceras, cuerpo, tipo):
    assert cu.tipo_de_respuesta(cabeceras, cuerpo) == tipo


# --- Fachadas ---------------------------------------------------------------

class ErrorHTTP(Exception):
    def __init__(self, status, retry_after=None, tipo_respuesta=None):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after
        self.tipo_respuesta = tipo_respuesta


def _cliente_sync(*resultados):
    """`resultados`: lo que devuelve (o lanza) cada envío, en orden; el último se repite."""
    pasos = []
    pendientes = list(resultados)

    def enviar(metodo, url, cabeceras, **opciones):
        pasos.append(("enviar", metodo, url, cabeceras, opciones))
        resultado = pendientes.pop(0) if len(pendientes) > 1 else pendientes[0]
        if isinstance(resultado, Exception):
            raise resultado
        return resultado

    cliente = cu.Cliente(TRACKER, enviar, turno=lambda p: pasos.append(("turno", p)),
                         apuntar_429=lambda ra: pasos.append(("429", ra)))
    return cliente, pasos


def test_el_cliente_pide_turno_antes_de_cada_peticion():
    cliente, pasos = _cliente_sync({"data": []})
    assert cliente.pedir("GET", "/api/user", prioridad="recorrido", cabeceras={"Accept": "application/json"},
                         timeout=20) == {"data": []}
    url, _ = cu.peticion(TRACKER, "/api/user")
    assert pasos == [("turno", "recorrido"),
                     ("enviar", "GET", url, {"User-Agent": "emuwarr/1.2.3", "Authorization": "Bearer CLAVE+/1",
                                             "Accept": "application/json"}, {"timeout": 20})]


def test_el_cliente_apunta_el_429_con_su_retry_after_y_lo_relanza():
    error = ErrorHTTP(429, "12")
    cliente, pasos = _cliente_sync(error)
    with pytest.raises(ErrorHTTP) as info:
        cliente.pedir("GET", "/api/user")
    assert info.value is error
    assert pasos[0] == ("turno", "interactiva") and pasos[-1] == ("429", "12")


@pytest.mark.parametrize("error", [ErrorHTTP(500), ErrorHTTP(404), OSError("sin red")])
def test_otros_errores_no_pausan_a_nadie_ni_se_repiten(error):
    cliente, pasos = _cliente_sync(error)
    with pytest.raises(type(error)):
        cliente.pedir("GET", "/api/user")
    assert [p[0] for p in pasos] == ["turno", "enviar"]


@pytest.mark.parametrize("status", [401, 403])
def test_una_clave_rechazada_como_bearer_se_prueba_una_vez_en_la_url(status):
    cliente, pasos = _cliente_sync(ErrorHTTP(status), {"username": "yo"})
    assert cliente.pedir("GET", "/api/user", prioridad="recorrido") == {"username": "yo"}
    (t1, e1, t2, e2) = pasos
    assert t1 == t2 == ("turno", "recorrido")  # el segundo intento también gasta su hueco
    assert e1[2] == "https://emu.test/api/user" and e1[3]["Authorization"] == "Bearer CLAVE+/1"
    assert e2[2] == "https://emu.test/api/user?api_token=CLAVE%2B%2F1" and "Authorization" not in e2[3]


@pytest.mark.parametrize("status", [401, 403, 503])
def test_la_comprobacion_anti_bot_no_se_repite_con_la_clave_en_la_url(status):
    error = ErrorHTTP(status, tipo_respuesta=cu.RETO)
    cliente, pasos = _cliente_sync(error, {"username": "yo"})
    with pytest.raises(ErrorHTTP) as info:
        cliente.pedir("GET", "/api/user")
    assert info.value is error and [p[0] for p in pasos] == ["turno", "enviar"]


def test_si_tampoco_vale_en_la_url_sale_el_segundo_error():
    segundo = ErrorHTTP(403)
    cliente, pasos = _cliente_sync(ErrorHTTP(401), segundo)
    with pytest.raises(ErrorHTTP) as info:
        cliente.pedir("GET", "/api/user")
    assert info.value is segundo and [p[0] for p in pasos] == ["turno", "enviar", "turno", "enviar"]


def test_el_cliente_no_pide_un_enlace_de_otro_origen_ni_gasta_turno():
    cliente, pasos = _cliente_sync({})
    with pytest.raises(cu.OtroOrigen):
        cliente.pedir("GET", "https://otro.test/x")
    assert pasos == []


def test_el_cliente_asincrono_pide_turno_y_apunta_el_429():
    pasos = []
    vistas = []

    def responder(request: httpx.Request) -> httpx.Response:
        vistas.append(request)
        return httpx.Response(429 if request.method == "GET" else 200, headers={"Retry-After": "3"})

    async def turno(prioridad):
        pasos.append(("turno", prioridad))

    async def probar():
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as http:
            cliente = cu.ClienteAsincrono(TRACKER, http, turno=turno, apuntar_429=lambda ra: pasos.append(("429", ra)))
            await cliente.pedir("GET", "/api/torrents/filter", {"tmdbId": 5})
            await cliente.pedir("POST", "/api/torrents/upload", prioridad="interactiva", data={"name": "X"},
                                files={"torrent": ("t.torrent", b"d4:infoe", "application/x-bittorrent")})

    asyncio.run(probar())
    assert pasos == [("turno", "subida"), ("429", "3"), ("turno", "interactiva")]
    get, post = vistas
    assert _consulta(str(get.url)) == [("tmdbId", "5")] and _consulta(str(post.url)) == []
    assert get.headers["User-Agent"] == post.headers["User-Agent"] == "emuwarr/1.2.3"
    assert get.headers["Authorization"] == post.headers["Authorization"] == "Bearer CLAVE+/1"
    assert b'name="name"' in post.content and b"d4:infoe" in post.content


def _asincrono(status, acepta_en_la_url=True, **respuesta):
    """Un tracker que solo acepta la clave en la URL y responde `status` (con `respuesta`: cuerpo, cabeceras) a la de
    Bearer; devuelve (pedir, vistas)."""
    vistas = []

    def responder(request: httpx.Request) -> httpx.Response:
        vistas.append(request)
        if acepta_en_la_url and "api_token" in request.url.params:
            return httpx.Response(200)
        return httpx.Response(status, **respuesta)

    async def turno(prioridad):
        pass

    async def pedir(ruta):
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as http:
            cliente = cu.ClienteAsincrono(TRACKER, http, turno=turno, apuntar_429=lambda ra: None)
            return await cliente.pedir("GET", ruta)

    return pedir, vistas


@pytest.mark.parametrize("status", [401, 403])
def test_el_cliente_asincrono_prueba_una_vez_en_la_url(status):
    pedir, vistas = _asincrono(status)
    assert asyncio.run(pedir("/api/user")).status_code == 200
    primera, segunda = vistas
    assert "Authorization" in primera.headers and "Authorization" not in segunda.headers
    assert _consulta(str(segunda.url)) == [("api_token", "CLAVE+/1")]


def test_el_cliente_asincrono_devuelve_el_segundo_rechazo_y_no_repite_otros():
    pedir, vistas = _asincrono(403, acepta_en_la_url=False)
    assert asyncio.run(pedir("/api/user")).status_code == 403 and len(vistas) == 2
    pedir, vistas = _asincrono(404)
    assert asyncio.run(pedir("/api/user")).status_code == 404 and len(vistas) == 1


def test_el_cliente_asincrono_no_repite_la_comprobacion_anti_bot():
    pedir, vistas = _asincrono(403, html=RETO)
    assert asyncio.run(pedir("/api/user")).status_code == 403 and len(vistas) == 1
    pedir, vistas = _asincrono(403, json={"message": "Forbidden"})  # la API: sí se prueba con la clave en la URL
    assert asyncio.run(pedir("/api/user")).status_code == 200 and len(vistas) == 2


# --- The rate-limit headers go to the limiter -----------------------------------

class _ConCabeceras(Exception):
    def __init__(self, status, headers):
        super().__init__(f"HTTP {status}")
        self.status, self.headers = status, headers


def test_el_cliente_pasa_las_cabeceras_de_la_respuesta_y_del_error():
    vistas = []
    respuesta = type("R", (), {"headers": {"X-RateLimit-Remaining": "7"}})()

    def enviar(metodo, url, cabeceras):
        return respuesta

    cliente = cu.Cliente(TRACKER, enviar, turno=lambda p: None, apuntar_429=lambda ra: None,
                         apuntar_cuota=vistas.append)
    assert cliente.pedir("GET", "/api/user") is respuesta

    def falla(metodo, url, cabeceras):
        raise _ConCabeceras(404, {"X-RateLimit-Remaining": "3"})

    cliente = cu.Cliente(TRACKER, falla, turno=lambda p: None, apuntar_429=lambda ra: None, apuntar_cuota=vistas.append)
    with pytest.raises(_ConCabeceras):
        cliente.pedir("GET", "/api/user")
    assert vistas == [{"X-RateLimit-Remaining": "7"}, {"X-RateLimit-Remaining": "3"}]


def test_un_resultado_sin_cabeceras_o_un_fallo_al_apuntarlas_no_cambia_nada():
    def roto(cabeceras):
        raise RuntimeError("x")

    cliente = cu.Cliente(TRACKER, lambda m, u, c: {"ok": True}, turno=lambda p: None, apuntar_429=lambda ra: None,
                         apuntar_cuota=roto)
    assert cliente.pedir("GET", "/api/user") == {"ok": True}  # a dict has no headers: not called
    respuesta = type("R", (), {"headers": {}})()
    cliente = cu.Cliente(TRACKER, lambda m, u, c: respuesta, turno=lambda p: None, apuntar_429=lambda ra: None,
                         apuntar_cuota=roto)
    assert cliente.pedir("GET", "/api/user") is respuesta


def test_el_cliente_asincrono_pasa_las_cabeceras_de_cada_respuesta():
    vistas = []

    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"X-RateLimit-Limit": "30", "X-RateLimit-Remaining": "9"})

    async def turno(prioridad):
        pass

    async def probar():
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as http:
            cliente = cu.ClienteAsincrono(TRACKER, http, turno=turno, apuntar_429=lambda ra: None,
                                          apuntar_cuota=lambda c: vistas.append(c["x-ratelimit-remaining"]))
            await cliente.pedir("GET", "/api/torrents/filter")

    asyncio.run(probar())
    assert vistas == ["9"]
