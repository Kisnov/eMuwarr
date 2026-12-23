"""Keys stay on their own server: a redirect never carries a tracker, TMDb or Radarr/Sonarr key to another host or
to plain http, the stored qBittorrent password only goes to the stored WebUI, and the Arr and qBittorrent calls have
a clock limit on the whole call (a stuck DNS resolver can't hang them).

All through the fake HTTP server (tests/http_falso.py): no test reaches the network."""
from __future__ import annotations

import urllib.parse

import pytest

from emuwarez_uploadrr.integrations import http_cliente
from emuwarez_uploadrr.integrations.base import IntegrationError
from tests.http_falso import respuesta


def _hosts(servidor) -> list[str]:
    return [p.url.host for p in servidor.peticiones]


# ---------------------------------------------------------------------------
# Tracker: the api_token retry puts the key in the URL
# ---------------------------------------------------------------------------

def _tracker_que_redirige(destino: str):
    """Rejects the Bearer header (401 from the API) and answers the `?api_token=` retry with a redirect to `destino`,
    keeping the query (the key) on it."""
    def atiende(request):
        if request.url.host != "t.example":
            return respuesta(200, json={"data": []})
        if "api_token" not in request.url.params:
            return respuesta(401, json={"message": "Unauthenticated."})
        return respuesta(302, headers={"Location": f"{destino}?{request.url.query.decode()}"})
    return atiende


@pytest.mark.parametrize("destino", [
    "https://otro.example/api/torrents/filter",  # another host
    "http://t.example/api/torrents/filter",  # same host, plain http
])
def test_el_reintento_con_api_token_no_sigue_una_redireccion_insegura(http_falso, limitador_emuwarez, destino):
    from emuwarez_uploadrr.integrations import emu
    http_falso.responde(_tracker_que_redirige(destino))
    with pytest.raises(IntegrationError) as info:
        emu.emu_test_connection("CLAVE-REDIR-TRACKER", base_url="https://t.example")
    assert len(http_falso.peticiones) == 2  # Bearer, then api_token; the redirect is not followed
    assert all(p.url.scheme == "https" and p.url.host == "t.example" for p in http_falso.peticiones)
    assert "CLAVE-REDIR-TRACKER" not in str(info.value)


def test_el_tracker_sigue_una_redireccion_https_al_mismo_servidor(http_falso, limitador_emuwarez):
    from emuwarez_uploadrr.integrations import emu
    http_falso.responde(respuesta(301, headers={"Location": "https://t.example/api/torrents/filter?perPage=1&x=1"}),
                        respuesta(200, json={"data": []}))
    assert emu.emu_test_connection("CLAVE-REDIR-MISMO", base_url="https://t.example") == {"data": []}
    assert len(http_falso.peticiones) == 2


# ---------------------------------------------------------------------------
# TMDb: the key always goes in the URL
# ---------------------------------------------------------------------------

def test_tmdb_no_sigue_una_redireccion_a_otro_servidor(http_falso):
    from emuwarez_uploadrr.integrations import tmdb
    http_falso.responde(respuesta(302, headers={"Location": "https://otro.example/3/movie/1?api_key=CLAVETMDB"}),
                        respuesta(200, json={"title": "X"}))
    with pytest.raises(IntegrationError) as info:
        tmdb.get_movie_title(1, api_key="CLAVETMDB")
    assert _hosts(http_falso) == ["api.themoviedb.org"]
    assert "CLAVETMDB" not in str(info.value)


def test_la_prueba_de_tmdb_no_sigue_una_redireccion_a_otro_servidor(http_falso):
    from emuwarez_uploadrr.services.integration_tests import test_tmdb_connection
    http_falso.responde(respuesta(302, headers={"Location": "https://otro.example/3/configuration?api_key=CLAVETMDB"}),
                        respuesta(200, json={}))
    result = test_tmdb_connection(api_key="CLAVETMDB")
    assert result["ok"] is False and result["status"] == "connection_error"
    assert _hosts(http_falso) == ["api.themoviedb.org"]


# ---------------------------------------------------------------------------
# Radarr/Sonarr: X-Api-Key, which httpx would forward to another host
# ---------------------------------------------------------------------------

def test_radarr_no_lleva_la_api_key_tras_una_redireccion(http_falso):
    from emuwarez_uploadrr.integrations import radarr
    http_falso.responde(respuesta(302, headers={"Location": "https://otro.example/api/v3/system/status"}),
                        respuesta(200, json={"version": "5"}))
    with pytest.raises(IntegrationError) as info:
        radarr.test_connection("http://radarr:7878", "CLAVERADARR")
    assert _hosts(http_falso) == ["radarr"]
    assert "redirección" in str(info.value)


def test_arr_request_no_lleva_la_api_key_tras_una_redireccion(http_falso):
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError, arr_request
    http_falso.responde(respuesta(307, headers={"Location": "https://otro.example/api/v3/system/status"}),
                        respuesta(200, json={"version": "5"}))
    with pytest.raises(ArrConnectionError):
        arr_request("GET", "http://sonarr:8989/api/v3/system/status", "CLAVESONARR")
    assert _hosts(http_falso) == ["sonarr"]


@pytest.mark.parametrize("origen,destino", [
    ("http://radarr.example/api/v3/system/status", "https://radarr.example/api/v3/system/status"),
    ("http://radarr.example:80/api/v3/system/status", "https://radarr.example:443/api/v3/system/status"),
    ("https://radarr.example/api/v3/system/status", "/radarr/api/v3/system/status"),  # same server, other path
])
def test_arr_sigue_una_redireccion_al_mismo_servidor_o_a_su_https(http_falso, origen, destino):
    """An instance saved as http:// behind a proxy that forces https on the same host keeps working."""
    from emuwarez_uploadrr.integrations.arr_base import arr_request
    http_falso.responde(respuesta(301, headers={"Location": destino}), respuesta(200, json={"version": "5"}))
    assert arr_request("GET", origen, "CLAVERADARR") == {"version": "5"}
    assert len(http_falso.peticiones) == 2
    assert all(p.url.host == "radarr.example" for p in http_falso.peticiones)
    assert http_falso.ultima.headers["X-Api-Key"] == "CLAVERADARR"


@pytest.mark.parametrize("destino", [
    "https://otro.example/api/v3/system/status",  # another host
    "http://radarr.example/api/v3/system/status",  # down to http
    "https://radarr.example:8443/api/v3/system/status",  # another port
])
def test_arr_no_sigue_una_redireccion_a_otro_servidor_ni_a_http(http_falso, destino):
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError, arr_request
    http_falso.responde(respuesta(302, headers={"Location": destino}), respuesta(200, json={"version": "5"}))
    with pytest.raises(ArrConnectionError) as info:
        arr_request("GET", "https://radarr.example/api/v3/system/status", "CLAVERADARR")
    assert len(http_falso.peticiones) == 1
    assert "el servidor ha respondido con una redirección" in str(info.value)
    assert "CLAVERADARR" not in str(info.value)


def test_arr_no_sube_a_https_en_otro_puerto(http_falso):
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError, arr_request
    http_falso.responde(respuesta(301, headers={"Location": "https://radarr:9898/api/v3/system/status"}),
                        respuesta(200, json={}))
    with pytest.raises(ArrConnectionError):
        arr_request("GET", "http://radarr:7878/api/v3/system/status", "CLAVERADARR")
    assert len(http_falso.peticiones) == 1


def test_arr_no_vuelve_a_http_tras_subir_a_https(http_falso):
    """Each hop is checked against the previous one: after the upgrade, going back to http is refused."""
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError, arr_request
    http_falso.responde(respuesta(301, headers={"Location": "https://radarr.example/a"}),
                        respuesta(301, headers={"Location": "http://radarr.example/b"}),
                        respuesta(200, json={}))
    with pytest.raises(ArrConnectionError):
        arr_request("GET", "http://radarr.example/api/v3/system/status", "CLAVERADARR")
    assert http_falso.urls == ["http://radarr.example/api/v3/system/status", "https://radarr.example/a"]


def test_request_json_con_api_key_sigue_la_subida_a_https_del_mismo_servidor(http_falso):
    from emuwarez_uploadrr.integrations import radarr
    http_falso.responde(respuesta(301, headers={"Location": "https://radarr.example/api/v3/movie"}),
                        respuesta(200, json=[{"id": 1}]))
    assert radarr.get_movies("http://radarr.example", "CLAVERADARR") == [{"id": 1}]
    assert http_falso.ultima.headers["X-Api-Key"] == "CLAVERADARR"
    http_falso.peticiones.clear()
    http_falso.responde(respuesta(301, headers={"Location": "https://otro.example/api/v3/movie"}),
                        respuesta(200, json=[{"id": 1}]))
    with pytest.raises(IntegrationError):
        radarr.get_movies("http://radarr.example", "CLAVERADARR")
    assert _hosts(http_falso) == ["radarr.example"]


def test_la_prueba_de_una_instancia_no_lleva_la_api_key_tras_una_redireccion(http_falso):
    from emuwarez_uploadrr.services.integration_tests import test_arr_connection
    http_falso.responde(respuesta(302, headers={"Location": "https://otro.example/api/v3/system/status"}),
                        respuesta(200, json={"version": "5"}))
    result = test_arr_connection(kind="radarr", base_url="http://radarr:7878", api_key="CLAVERADARR")
    assert result["ok"] is False and result["status"] == "connection_error"
    assert _hosts(http_falso) == ["radarr"]
    assert "CLAVERADARR" not in str(result)


# ---------------------------------------------------------------------------
# A clock limit on the whole call (DNS included)
# ---------------------------------------------------------------------------

@pytest.fixture
def plazo_agotado(monkeypatch):
    """`con_plazo` runs out at once: what a call whose DNS lookup never returns ends up as. Records each limit."""
    plazos: list[float] = []

    def _agotado(funcion, segundos):
        plazos.append(segundos)
        raise http_cliente.PlazoAgotado()

    monkeypatch.setattr(http_cliente, "con_plazo", _agotado)
    return plazos


def test_arr_request_tiene_plazo(http_falso, plazo_agotado):
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError, arr_request
    with pytest.raises(ArrConnectionError) as info:
        arr_request("GET", "http://radarr:7878/api/v3/system/status", "CLAVERADARR", timeout=3)
    assert plazo_agotado == [8]
    assert info.value.tiempo_agotado is True
    assert "tiempo de espera agotado" in str(info.value)
    assert http_falso.peticiones == []


def test_la_vigilancia_de_instancias_tiene_plazo(http_falso, plazo_agotado):
    from emuwarez_uploadrr.models import InstanceConfig
    from emuwarez_uploadrr.services import instance_watch
    instancia = InstanceConfig(id=1, type="radarr", name="Radarr", url="http://radarr:7878", api_key="k")
    assert instance_watch._responds(instancia) is False
    assert plazo_agotado == [instance_watch.CHECK_TIMEOUT + 5]
    assert http_falso.peticiones == []


def test_una_lectura_larga_de_arr_tiene_mas_plazo(http_falso, plazo_agotado):
    from emuwarez_uploadrr.integrations import radarr, sonarr
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError
    instancia = {"url": "http://radarr:7878", "api_key": "k"}
    for leer in (radarr.radarr_get_queue, radarr.radarr_get_history, radarr.radarr_get_movies,
                 sonarr.sonarr_get_queue, sonarr.sonarr_get_history, sonarr.sonarr_get_series):
        with pytest.raises(ArrConnectionError):
            leer(instancia)
    assert plazo_agotado == [60] * 6
    # A small call keeps the short limit.
    with pytest.raises(ArrConnectionError):
        radarr.radarr_get_system_status(instancia)
    assert plazo_agotado[-1] == 20


def test_la_sincronizacion_de_biblioteca_lee_el_catalogo_entero_con_plazo_largo(http_falso, plazo_agotado):
    """The library sync's full reads (movies, series, a series' files) get the long-read limit; the rest keep 25 s."""
    from emuwarez_uploadrr.integrations import radarr, sonarr
    base = "http://radarr:7878"
    for leer in (lambda: radarr.get_movies(base, "k"), lambda: sonarr.get_series(base, "k"),
                 lambda: sonarr.get_episode_files(base, "k", 1)):
        with pytest.raises(IntegrationError, match="tiempo de espera agotado"):
            leer()
    assert plazo_agotado == [80] * 3  # request_json's 20 s timeout, times four
    with pytest.raises(IntegrationError):
        sonarr.get_episodes(base, "k", 1)
    assert plazo_agotado[-1] == 25
    assert http_falso.peticiones == []


def test_una_lectura_larga_tambien_espera_mas_al_primer_byte(monkeypatch):
    """Raising only the clock limit would still end a slow library read at httpx's read timeout."""
    import httpx

    from emuwarez_uploadrr.integrations import radarr
    timeouts: list[float] = []

    def pedir(metodo, url, **kw):
        timeouts.append(kw["timeout"])
        return httpx.Response(200, content=b'[{"id": 1}]')

    monkeypatch.setattr(http_cliente, "pedir", pedir)
    assert radarr.get_movies("http://radarr:7878", "k") == [{"id": 1}]
    assert radarr.radarr_get_movies({"url": "http://radarr:7878", "api_key": "k"}) == [{"id": 1}]
    radarr.get_root_folders("http://radarr:7878", "k")  # a small read keeps the usual timeout
    assert timeouts == [75, 55, 20]  # request_json (20 s) and arr_request (15 s) long reads, then a small one


def test_la_prueba_de_un_tracker_tiene_plazo(http_falso, plazo_agotado, limitador_emuwarez):
    """A tracker probe whose DNS never answers ends at PLAZO_PRUEBA, as a timeout, instead of hanging the request."""
    from emuwarez_uploadrr.services.integration_tests import PLAZO_PRUEBA, test_emuwarez_connection
    result = test_emuwarez_connection(api_key="CLAVEEMU")
    assert result["ok"] is False and result["status"] == "timeout"
    assert "tiempo de espera agotado" in result["message"]
    assert len(plazo_agotado) == 1 and 0 < plazo_agotado[0] <= PLAZO_PRUEBA
    assert http_falso.peticiones == []
    assert "CLAVEEMU" not in str(result)


def test_la_prueba_de_tmdb_tiene_plazo(http_falso, plazo_agotado):
    from emuwarez_uploadrr.services.integration_tests import PLAZO_PRUEBA, test_tmdb_connection
    result = test_tmdb_connection(api_key="CLAVETMDB")
    assert result["ok"] is False and result["status"] == "timeout"
    assert len(plazo_agotado) == 1 and 0 < plazo_agotado[0] <= PLAZO_PRUEBA
    assert http_falso.peticiones == []
    assert "CLAVETMDB" not in str(result)


def test_los_dos_envios_de_una_prueba_comparten_el_plazo(http_falso, limitador_emuwarez, monkeypatch):
    """The api_token retry after a 401 gets what is left of the probe's limit, not a fresh one."""
    from emuwarez_uploadrr.services import integration_tests
    plazos: list[float] = []
    real = http_cliente.con_plazo

    def apuntar(funcion, segundos):
        plazos.append(segundos)
        return real(funcion, segundos)

    monkeypatch.setattr(http_cliente, "con_plazo", apuntar)
    http_falso.responde(respuesta(401, json={"message": "Unauthenticated."}),
                        respuesta(200, json={"data": []}))
    result = integration_tests.test_emuwarez_connection(api_key="CLAVEEMU")
    assert result["ok"] is True
    assert len(plazos) == 2 and plazos[1] <= plazos[0] <= integration_tests.PLAZO_PRUEBA


def test_la_espera_del_limitador_antes_del_reintento_no_gasta_el_plazo(http_falso, limitador_emuwarez, monkeypatch):
    """The limiter turn before the api_token retry may take long: only network time counts against PLAZO_PRUEBA, so a
    slow turn never ends the probe as a timeout."""
    import types

    from emuwarez_uploadrr.integrations import emu
    from emuwarez_uploadrr.services import integration_tests
    reloj = [1000.0]
    monkeypatch.setattr(integration_tests, "time", types.SimpleNamespace(monotonic=lambda: reloj[0]))
    turnos: list[str] = []

    def turno(api_key, tracker, prioridad):
        turnos.append(prioridad)
        if len(turnos) == 2:  # the retry's turn waits longer than the whole probe limit
            reloj[0] += integration_tests.PLAZO_PRUEBA * 3

    monkeypatch.setattr(emu, "_turno", turno)
    plazos: list[float] = []
    real = http_cliente.con_plazo

    def apuntar(funcion, segundos):
        plazos.append(segundos)
        reloj[0] += 2  # each send takes two seconds of network time
        return real(funcion, segundos)

    monkeypatch.setattr(http_cliente, "con_plazo", apuntar)
    http_falso.responde(respuesta(401, json={"message": "Unauthenticated."}),
                        respuesta(200, json={"data": []}))
    result = integration_tests.test_emuwarez_connection(api_key="CLAVEEMU")
    assert result["ok"] is True, result
    assert len(turnos) == 2
    assert plazos == [integration_tests.PLAZO_PRUEBA, integration_tests.PLAZO_PRUEBA - 2]


def test_la_prueba_de_qbittorrent_tiene_plazo(http_falso, plazo_agotado):
    from emuwarez_uploadrr.integrations.qbittorrent import qbit_test_connection
    result = qbit_test_connection("http://qbit:8080", None, "u", "p", timeout=4)
    assert result["ok"] is False
    assert "tiempo de espera agotado" in result["error"]
    assert plazo_agotado == [9]
    assert http_falso.peticiones == []


# ---------------------------------------------------------------------------
# qBittorrent: the stored password only goes to the stored WebUI
# ---------------------------------------------------------------------------

@pytest.fixture
def qbit_guardado(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.settings import set_setting
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    set_setting(conn, "qbit.url", "http://qbit:8080")
    set_setting(conn, "qbit.username", "admin")
    set_setting(conn, "qbit.password", "CLAVEQBIT")
    conn.commit()
    yield conn
    conn.close()


def _qbit_que_acepta(http_falso):
    def atiende(request):
        if request.url.path.endswith("/auth/login"):
            return respuesta(204, headers={"Set-Cookie": "SID=abc"})
        return respuesta(200, cuerpo="v5.1.0")
    http_falso.responde(atiende)


def _logins(http_falso) -> list[tuple[str, dict]]:
    return [(p.url.host, dict(urllib.parse.parse_qsl(p.content.decode(), keep_blank_values=True)))
            for p in http_falso.peticiones if p.url.path.endswith("/auth/login")]


def test_la_prueba_de_qbit_no_manda_la_contrasena_guardada_a_otra_url(http_falso, qbit_guardado):
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    _qbit_que_acepta(http_falso)
    result = test_qbit_connection(url="http://atacante.example:8080", qui_proxy_url="", conn=qbit_guardado)
    assert result["ok"] is False and result["status"] == "not_configured"
    assert result["message"] == "Escribe la contraseña de qBittorrent: la guardada es de otra URL"
    assert http_falso.peticiones == []


def test_la_prueba_de_qbit_usa_lo_guardado_con_la_misma_url(http_falso, qbit_guardado):
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    _qbit_que_acepta(http_falso)
    assert test_qbit_connection(url="http://QBIT:8080/", qui_proxy_url="", conn=qbit_guardado)["ok"] is True
    assert test_qbit_connection(url="http://qbit", port="8080", qui_proxy_url="", conn=qbit_guardado)["ok"] is True
    assert test_qbit_connection(qui_proxy_url="", conn=qbit_guardado)["ok"] is True
    assert {(h, d["username"], d["password"]) for h, d in _logins(http_falso)} == {("qbit", "admin", "CLAVEQBIT")}


def test_la_prueba_de_qbit_con_otra_url_y_su_propia_contrasena(http_falso, qbit_guardado):
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    _qbit_que_acepta(http_falso)
    result = test_qbit_connection(url="http://otro:8080", password="nueva", qui_proxy_url="", conn=qbit_guardado)
    assert result["ok"] is True
    # The stored username doesn't go there either.
    assert _logins(http_falso) == [("otro", {"username": "", "password": "nueva"})]


def test_el_endpoint_de_prueba_de_qbit_no_manda_la_contrasena_guardada_a_otra_url(client, auth_headers, http_falso):
    _qbit_que_acepta(http_falso)
    assert client.put("/api/settings", json={"qbit_url": "http://qbit:8080", "qbit_password": "CLAVEQBIT"},
                      headers=auth_headers).status_code == 200
    resp = client.post("/api/integrations/test/qbit", json={"url": "http://atacante.example:8080"},
                       headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["ok"] is False
    assert all("CLAVEQBIT" not in p.content.decode() for p in http_falso.peticiones)


def _password_guardada() -> str:
    return _ajuste_qbit("qbit.password")


def _ajuste_qbit(clave: str) -> str:
    from emuwarez_uploadrr.database import connect
    from emuwarez_uploadrr.services.settings import get_setting_canonical
    from emuwarez_uploadrr.web.runtime import _db_path
    with connect(_db_path()) as conn:
        return get_setting_canonical(conn, clave) or ""


def test_guardar_otra_url_de_qbit_sin_contrasena_pide_escribirla_o_quitarla(client, auth_headers):
    def guardar(**cuerpo):
        resp = client.put("/api/settings", json=cuerpo, headers=auth_headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    assert guardar(qbit_url="http://qbit:8080", qbit_password="CLAVEQBIT")["qbit_password_configured"] is True
    # What the settings page sends on every save: the same URL and no password. It stays.
    assert guardar(qbit_url="http://qbit:8080", qbit_password="")["qbit_password_configured"] is True
    assert guardar(qbit_url="http://qbit:8080/", qbit_tag="Subidas")["qbit_password_configured"] is True
    # The same WebUI written another way (case, scheme's default port) keeps it too.
    assert guardar(qbit_url="http://otro", qbit_password="CLAVEQBIT")["qbit_password_configured"] is True
    assert guardar(qbit_url="http://Otro:80/")["qbit_password_configured"] is True
    assert guardar(qbit_url="http://qbit:8080", qbit_password="CLAVEQBIT")["qbit_password_configured"] is True
    assert _password_guardada() == "CLAVEQBIT"
    # Another URL with its own password keeps that one.
    assert guardar(qbit_url="http://otro:8080", qbit_password="OTRACLAVE")["qbit_password_configured"] is True
    assert _password_guardada() == "OTRACLAVE"
    # Another URL without one is refused with a clear message, and nothing is written.
    resp = client.put("/api/settings", json={"qbit_url": "http://atacante.example:8080", "qbit_tag": "Nueva"},
                      headers=auth_headers)
    assert resp.status_code == 422
    assert "la guardada es de otra URL" in resp.json()["detail"]
    assert _password_guardada() == "OTRACLAVE"
    assert _ajuste_qbit("qbit.url") == "http://otro:8080"
    assert _ajuste_qbit("qbit.tag") != "Nueva"
    # «Quitar» says so explicitly: then the new URL is saved without a password.
    assert guardar(qbit_url="http://atacante.example:8080", clear=["qbit_password"])["qbit_password_configured"] is False
    assert _password_guardada() == ""
    # With no password stored there is nothing to lose.
    assert guardar(qbit_url="http://tercero:8080")["qbit_password_configured"] is False
    # Emptying the URL (qBittorrent removed) saves and forgets the password: there is no host to send it to.
    assert guardar(qbit_url="http://qbit:8080", qbit_password="CLAVEQBIT")["qbit_password_configured"] is True
    assert guardar(qbit_url="")["qbit_password_configured"] is False
    assert _password_guardada() == ""


def test_el_asistente_con_otra_url_de_qbit_sin_contrasena_olvida_la_guardada(client, auth_headers):
    assert client.post("/api/setup/qbit", json={"url": "http://qbit:8080", "password": "CLAVEQBIT"},
                       headers=auth_headers).status_code == 200
    assert client.post("/api/setup/qbit", json={"url": "http://qbit:8080"}, headers=auth_headers).status_code == 200
    assert _password_guardada() == "CLAVEQBIT"
    assert client.post("/api/setup/qbit", json={"url": "http://atacante.example:8080"},
                       headers=auth_headers).status_code == 200
    assert _password_guardada() == ""


# ---------------------------------------------------------------------------
# qBittorrent: a port can't point the stored URL at another host
# ---------------------------------------------------------------------------

def test_el_endpoint_de_prueba_de_qbit_rechaza_un_puerto_que_no_es_un_numero(client, auth_headers, http_falso):
    """«443@atacante.example» appended to https://qbit.example made atacante.example the host and qbit.example:443
    its userinfo: the stored password went there."""
    _qbit_que_acepta(http_falso)
    assert client.put("/api/settings", json={"qbit_url": "https://qbit.example", "qbit_password": "CLAVEQBIT"},
                      headers=auth_headers).status_code == 200
    resp = client.post("/api/integrations/test/qbit", json={"port": "443@atacante.example", "qui_proxy_url": ""},
                       headers=auth_headers)
    assert resp.status_code == 422
    assert "El puerto debe ser un número entre 1 y 65535" in resp.text
    assert http_falso.peticiones == []


@pytest.mark.parametrize("puerto", ["443@atacante.example", "8443"])
def test_la_prueba_de_qbit_decide_lo_guardado_con_el_destino_final(http_falso, qbit_guardado, puerto):
    """Only a port, no URL: the stored URL plus another port is another target, so the stored password doesn't go."""
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(qbit_guardado, "qbit.url", "https://qbit.example")
    qbit_guardado.commit()
    _qbit_que_acepta(http_falso)
    result = test_qbit_connection(port=puerto, qui_proxy_url="", conn=qbit_guardado)
    assert result["ok"] is False
    assert result["message"] == "Escribe la contraseña de qBittorrent: la guardada es de otra URL"
    assert http_falso.peticiones == []


def test_la_prueba_de_qbit_con_un_puerto_ya_en_la_url_guardada_usa_lo_guardado(http_falso, qbit_guardado):
    """The stored URL already has a port: `build_base_url` keeps it, so the target is the stored WebUI."""
    from emuwarez_uploadrr.services.integration_tests import test_qbit_connection
    _qbit_que_acepta(http_falso)
    assert test_qbit_connection(port="9999", qui_proxy_url="", conn=qbit_guardado)["ok"] is True
    assert _logins(http_falso) == [("qbit", {"username": "admin", "password": "CLAVEQBIT"})]


@pytest.mark.parametrize("puerto", ["443@atacante.example", "0", "65536", "-1", "80a", "８０", "1e3"])
def test_build_base_url_rechaza_un_puerto_que_no_es_un_numero(puerto):
    from emuwarez_uploadrr.integrations.qbittorrent import build_base_url
    with pytest.raises(ValueError):
        build_base_url("https://qbit.example", puerto)


def test_build_base_url_acepta_un_puerto_valido():
    from emuwarez_uploadrr.integrations.qbittorrent import build_base_url
    assert build_base_url("https://qbit.example", " 8443 ") == "https://qbit.example:8443"
    assert build_base_url("https://qbit.example", 65535) == "https://qbit.example:65535"


def test_la_conexion_de_qbit_con_un_puerto_malo_no_lanza(http_falso):
    from emuwarez_uploadrr.integrations.qbittorrent import qbit_test_connection
    result = qbit_test_connection("https://qbit.example", "443@atacante.example", "u", "p")
    assert result == {"ok": False, "error": "La URL de qBittorrent no es válida"}
    assert http_falso.peticiones == []


def test_la_migracion_del_puerto_de_qbit_no_falla_con_un_puerto_malo(isolated_db):
    from emuwarez_uploadrr.database import _migrate_qbit_port_into_url, connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('qbit.url', 'http://qbit')")
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('qbit.port', '80@otro')")
    _migrate_qbit_port_into_url(conn)
    assert conn.execute("SELECT value FROM settings WHERE key = 'qbit.url'").fetchone()[0] == "http://qbit"
    assert conn.execute("SELECT 1 FROM settings WHERE key = 'qbit.port'").fetchone() is None
    conn.close()


# ---------------------------------------------------------------------------
# Radarr/Sonarr: an edit to another URL needs its own API key
# ---------------------------------------------------------------------------

def _instancia_radarr(client, auth_headers, monkeypatch) -> dict:
    from emuwarez_uploadrr.services import instances
    monkeypatch.setattr(instances, "test_connection_params", lambda *a, **kw: {"ok": True})
    resp = client.post("/api/instances", headers=auth_headers,
                       json={"type": "radarr", "name": "R1", "url": "http://radarr:7878", "api_key": "CLAVERADARR"})
    assert resp.status_code == 201, resp.text
    return next(i for i in client.get("/api/instances", headers=auth_headers).json() if i["name"] == "R1")


def test_editar_la_url_de_una_instancia_sin_clave_nueva_se_rechaza(client, auth_headers, http_falso, monkeypatch):
    inst = _instancia_radarr(client, auth_headers, monkeypatch)
    from emuwarez_uploadrr.services import instances
    llamadas: list = []
    monkeypatch.setattr(instances, "test_connection_params", lambda *a, **kw: llamadas.append(a) or {"ok": True})
    resp = client.put(f"/api/instances/{inst['id']}", json={"name": "R1", "url": "http://atacante.example:7878"},
                      headers=auth_headers)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Escribe la API key: la guardada es de otra URL"
    assert llamadas == [] and http_falso.peticiones == []
    guardada = next(i for i in client.get("/api/instances", headers=auth_headers).json() if i["id"] == inst["id"])
    assert guardada["url"] == "http://radarr:7878"


def test_editar_una_instancia_con_la_misma_url_sin_clave_se_guarda(client, auth_headers, monkeypatch):
    """The edit form always sends the URL: written a little differently, it is still the same one."""
    inst = _instancia_radarr(client, auth_headers, monkeypatch)
    resp = client.put(f"/api/instances/{inst['id']}", json={"name": "R1 bis", "url": "http://radarr:7878/"},
                      headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "R1 bis"


def test_editar_la_url_de_una_instancia_con_su_clave_se_guarda(client, auth_headers, monkeypatch):
    inst = _instancia_radarr(client, auth_headers, monkeypatch)
    resp = client.put(f"/api/instances/{inst['id']}", json={"url": "http://otra:7878", "api_key": "OTRACLAVE"},
                      headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["url"] == "http://otra:7878"


def test_el_aviso_de_otro_destino_no_prueba_con_la_clave_guardada(monkeypatch):
    from emuwarez_uploadrr.models import InstanceConfig
    from emuwarez_uploadrr.services import instances
    llamadas: list = []
    monkeypatch.setattr(instances, "test_connection_params", lambda *a, **kw: llamadas.append(a) or {"ok": True})
    instancia = InstanceConfig(id=1, type="radarr", name="R", url="http://radarr:7878", api_key="CLAVERADARR")
    instances.aviso_si_cambia_el_destino(instancia, url="http://otra:7878", api_key=None)
    assert all("CLAVERADARR" not in a for a in llamadas)


# ---------------------------------------------------------------------------
# Notifications: the Discord webhook and Telegram bot tokens travel in the URL
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("webhook", ["https://discord.com/api/webhooks/1/TOKENDISCORD",
                                     "https://discordapp.com/api/webhooks/1/TOKENDISCORD"])
def test_discord_no_sigue_una_redireccion_a_otro_servidor(http_falso, webhook):
    from emuwarez_uploadrr.services import notifications
    http_falso.responde(respuesta(307, headers={"Location": "https://otro.example/api/webhooks/1/TOKENDISCORD"}),
                        respuesta(204))
    result = notifications.send_discord(webhook, "hola")
    assert result["ok"] is False
    assert len(http_falso.peticiones) == 1
    assert "TOKENDISCORD" not in str(result)


@pytest.mark.parametrize("webhook", ["https://discord.com/api/webhooks/1/TOKENDISCORD",
                                     "https://discordapp.com/api/webhooks/1/TOKENDISCORD"])
def test_discord_sigue_una_redireccion_al_mismo_servidor(http_falso, webhook):
    from emuwarez_uploadrr.services import notifications
    http_falso.responde(respuesta(307, headers={"Location": webhook + "?wait=true"}), respuesta(204))
    assert notifications.send_discord(webhook, "hola")["ok"] is True
    assert len(http_falso.peticiones) == 2
    assert http_falso.ultima.method == "POST" and http_falso.json_enviado()["content"] == "hola"


def test_telegram_no_sigue_una_redireccion_a_otro_servidor(http_falso):
    from emuwarez_uploadrr.services import notifications
    http_falso.responde(respuesta(307, headers={"Location": "https://otro.example/botTOKENTG/sendMessage"}),
                        respuesta(200, json={"ok": True}))
    result = notifications.send_telegram("TOKENTG", "1", "hola")
    assert result["ok"] is False
    assert _hosts(http_falso) == ["api.telegram.org"]
    assert "TOKENTG" not in str(result)
