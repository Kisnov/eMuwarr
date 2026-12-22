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
    from emuwarez_uploadrr.services import instance_watch
    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError
    from emuwarez_uploadrr.integrations.arr_base import arr_request, join_api_path
    with pytest.raises(ArrConnectionError):
        arr_request("GET", join_api_path("http://radarr:7878", "system/status"), "k",
                    timeout=instance_watch.CHECK_TIMEOUT)
    assert plazo_agotado == [instance_watch.CHECK_TIMEOUT + 5]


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
    from emuwarez_uploadrr.database import connect
    from emuwarez_uploadrr.services.settings import get_setting_canonical
    from emuwarez_uploadrr.web.runtime import _db_path
    with connect(_db_path()) as conn:
        return get_setting_canonical(conn, "qbit.password") or ""


def test_guardar_otra_url_de_qbit_sin_contrasena_olvida_la_guardada(client, auth_headers):
    def guardar(**cuerpo):
        resp = client.put("/api/settings", json=cuerpo, headers=auth_headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    assert guardar(qbit_url="http://qbit:8080", qbit_password="CLAVEQBIT")["qbit_password_configured"] is True
    # What the settings page sends on every save: the same URL and no password. It stays.
    assert guardar(qbit_url="http://qbit:8080", qbit_password="")["qbit_password_configured"] is True
    assert guardar(qbit_url="http://qbit:8080/", qbit_tag="Subidas")["qbit_password_configured"] is True
    assert _password_guardada() == "CLAVEQBIT"
    # Another URL with its own password keeps that one.
    assert guardar(qbit_url="http://otro:8080", qbit_password="OTRACLAVE")["qbit_password_configured"] is True
    assert _password_guardada() == "OTRACLAVE"
    # Another URL without one forgets it.
    assert guardar(qbit_url="http://atacante.example:8080")["qbit_password_configured"] is False
    assert _password_guardada() == ""


def test_el_asistente_con_otra_url_de_qbit_sin_contrasena_olvida_la_guardada(client, auth_headers):
    assert client.post("/api/setup/qbit", json={"url": "http://qbit:8080", "password": "CLAVEQBIT"},
                       headers=auth_headers).status_code == 200
    assert client.post("/api/setup/qbit", json={"url": "http://qbit:8080"}, headers=auth_headers).status_code == 200
    assert _password_guardada() == "CLAVEQBIT"
    assert client.post("/api/setup/qbit", json={"url": "http://atacante.example:8080"},
                       headers=auth_headers).status_code == 200
    assert _password_guardada() == ""
