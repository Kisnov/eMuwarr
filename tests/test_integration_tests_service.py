"""Unit tests for emuwarez_uploadrr/services/integration_tests.py (Phase 10C).

All HTTP calls are mocked — no real internet traffic.
"""
from __future__ import annotations

from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

from tests.http_falso import falla_conexion, respuesta, tiempo_agotado

from emuwarez_uploadrr.services.integration_tests import (
    test_arr_connection as svc_test_arr,
    test_emuwarez_connection as svc_test_emu,
    test_tmdb_connection as svc_test_tmdb,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_response(status: int = 200):
    return respuesta(status)


def _pagina():
    """Lo que responde la búsqueda de UNIT3D: una página con `data`."""
    return respuesta(200, json={"data": [], "links": {}, "meta": {}}, headers={"Content-Type": "application/json"})


def _http_error(code: int):
    return respuesta(code)


def _url_error(reason: str):
    return falla_conexion(reason)


def _timeout_url_error():
    return tiempo_agotado()


# ---------------------------------------------------------------------------
# svc_test_tmdb
# ---------------------------------------------------------------------------

class TestTmdbConnection:
    def test_not_configured_no_key(self):
        result = svc_test_tmdb(api_key=None)
        assert result["ok"] is False
        assert result["status"] == "not_configured"
        assert result["service"] == "tmdb"

    def test_not_configured_empty_key(self):
        result = svc_test_tmdb(api_key="   ")
        assert result["ok"] is False
        assert result["status"] == "not_configured"

    def test_success(self, http_falso):
        http_falso.responde(_mock_response(200))
        result = svc_test_tmdb(api_key="validkey123")
        assert result["ok"] is True
        assert result["status"] == "connected"
        assert result["service"] == "tmdb"

    def test_invalid_key_401(self, http_falso):
        http_falso.responde(_http_error(401))
        result = svc_test_tmdb(api_key="badkey")
        assert result["ok"] is False
        assert result["status"] == "invalid_key"

    def test_invalid_key_403(self, http_falso):
        http_falso.responde(_http_error(403))
        result = svc_test_tmdb(api_key="badkey")
        assert result["ok"] is False
        assert result["status"] == "invalid_key"

    def test_connection_error_other_http(self, http_falso):
        http_falso.responde(_http_error(500))
        result = svc_test_tmdb(api_key="anykey")
        assert result["ok"] is False
        assert result["status"] == "connection_error"

    def test_timeout(self, http_falso):
        http_falso.responde(_timeout_url_error())
        result = svc_test_tmdb(api_key="anykey")
        assert result["ok"] is False
        assert result["status"] == "timeout"

    def test_url_error_network(self, http_falso):
        http_falso.responde(_url_error("Name or service not known"))
        result = svc_test_tmdb(api_key="anykey")
        assert result["ok"] is False
        assert result["status"] == "connection_error"

    def test_reads_key_from_db_when_none(self, tmp_path):
        """api_key=None → reads from DB (settings key 'tmdb.api_key')."""
        from emuwarez_uploadrr.database import connect, init_db
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('tmdb.api_key', '')")
        conn.commit()
        result = svc_test_tmdb(api_key=None, conn=conn)
        assert result["status"] == "not_configured"

    def test_full_key_never_in_response(self, http_falso):
        """Full API key must not appear in the result dict."""
        import json
        secret = "supersecret_tmdb_key_99999"
        http_falso.responde(_url_error("Name or service not known"))
        result = svc_test_tmdb(api_key=secret)
        serialised = json.dumps(result)
        assert secret not in serialised


# ---------------------------------------------------------------------------
# svc_test_emu
# ---------------------------------------------------------------------------

class TestEmuwarezConnection:
    def test_not_configured_no_key(self):
        result = svc_test_emu(api_key=None)
        assert result["ok"] is False
        assert result["status"] == "not_configured"
        assert result["service"] == "emuwarez"

    def test_una_redireccion_a_http_no_lleva_la_clave(self, http_falso):
        from tests.http_falso import respuesta
        http_falso.responde(respuesta(302, headers={"Location": "http://otro.example/api?api_token=key123"}))
        result = svc_test_emu(api_key="key123")
        assert result["ok"] is False
        assert result["status"] == "connection_error"
        assert len(http_falso.peticiones) == 1  # no se pidió el salto inseguro
        assert "key123" not in str(result)

    def test_una_redireccion_a_https_se_sigue(self, http_falso):
        from tests.http_falso import respuesta
        http_falso.responde(
            respuesta(301, headers={"Location": "https://emu-warez.com/api/torrents/filter?perPage=1"}),
            _pagina(),
        )
        result = svc_test_emu(api_key="key123")
        assert result["ok"] is True
        assert len(http_falso.peticiones) == 2

    def test_una_redireccion_a_otro_servidor_no_lleva_la_clave(self, http_falso):
        from tests.http_falso import respuesta
        http_falso.responde(
            respuesta(301, headers={"Location": "https://www.emu-warez.com/api/torrents/filter?api_token=key123"}),
            _pagina(),
        )
        result = svc_test_emu(api_key="key123")
        assert result["ok"] is False
        assert result["status"] == "connection_error"
        assert "redirección a otro servidor (www.emu-warez.com)" in result["message"]
        assert len(http_falso.peticiones) == 1  # no se pidió el otro servidor
        assert "key123" not in str(result)

    def test_pide_por_el_cliente_de_emuwarez(self, http_falso):
        """La misma petición que el resto de eMuwarez (integrations/emu.py), con lo que pide la prueba."""
        from emuwarez_uploadrr import __version__
        from tests.http_falso import respuesta
        http_falso.responde(respuesta(200, json={"data": []}))
        assert svc_test_emu(api_key=" key123 ")["ok"] is True
        p = http_falso.ultima
        assert str(p.url) == "https://emu-warez.com/api/torrents/filter?perPage=1"
        assert p.headers["Authorization"] == "Bearer key123"
        assert p.headers["User-Agent"] == f"emuwarr/{__version__}" and p.headers["Accept"] == "application/json"

    def test_una_clave_rechazada_como_bearer_se_prueba_una_vez_en_la_url(self, http_falso):
        from tests.http_falso import respuesta
        http_falso.responde(lambda req: (_pagina() if req.url.params.get("api_token") == "key123" else respuesta(401))(req))
        assert svc_test_emu(api_key="key123")["ok"] is True
        primera, segunda = http_falso.peticiones
        assert "Authorization" not in segunda.headers and "api_token" not in primera.url.params

    def test_una_clave_rechazada_de_las_dos_maneras_es_invalida(self, http_falso):
        http_falso.responde(_http_error(401))
        result = svc_test_emu(api_key="key123")
        assert result["status"] == "invalid_key" and len(http_falso.peticiones) == 2
        assert result["message"] == "eMuwarez no acepta la API key: no es válida o ha caducado"

    def test_un_403_de_la_api_es_un_permiso_no_la_clave(self, http_falso):
        http_falso.responde(respuesta(403, json={"message": "Forbidden"}, headers={"Content-Type": "application/json"}))
        result = svc_test_emu(api_key="key123")
        assert result["status"] == "rejected" and "ratio por debajo de 1" in result["message"]
        assert len(http_falso.peticiones) == 2

    def test_un_403_en_html_es_un_bloqueo_de_red(self, http_falso):
        http_falso.responde(respuesta(403, cuerpo="<h1>403 Forbidden</h1>", headers={"Content-Type": "text/html"}))
        result = svc_test_emu(api_key="key123")
        assert result["status"] == "rejected" and "bloqueo de red o de la IP" in result["message"]

    def test_la_comprobacion_anti_bot_no_se_toma_por_la_clave(self, http_falso):
        http_falso.responde(respuesta(403, cuerpo='<!DOCTYPE html><html><head><title>Just a moment...</title></head><body></body></html>', headers={"Content-Type": "text/html"}))
        result = svc_test_emu(api_key="key123")
        assert result["status"] == "rejected" and len(http_falso.peticiones) == 1  # sin repetir con la clave en la URL
        assert result["message"] == "eMuwarez pide una comprobación anti-bot desde esta IP; la API key no se ha llegado a probar"

    def test_un_429_del_tracker(self, http_falso):
        http_falso.responde(respuesta(429, headers={"Retry-After": "1"}))
        result = svc_test_emu(api_key="key123")
        assert result["status"] == "rejected" and "ha limitado las peticiones" in result["message"]

    def test_success(self, http_falso):
        http_falso.responde(_pagina())
        result = svc_test_emu(api_key="key123")
        assert result["ok"] is True
        assert result["status"] == "connected"
        assert result["message"] == "Lectura correcta; el permiso de subida no se comprueba"
        assert result["details"]["solo_lectura"] is True

    @pytest.mark.parametrize("cuerpo, cabeceras", [
        ("<html><title>Mantenimiento</title></html>", {"Content-Type": "text/html"}),
        ("<title>Just a moment...</title>", {"Content-Type": "text/html"}),
        ('{"message": "ok"}', {"Content-Type": "application/json"}),
        ('{"data": {"id": 1}}', {"Content-Type": "application/json"}),
        ("", {}),
    ])
    def test_un_200_que_no_es_una_pagina_de_la_api_no_vale(self, http_falso, cuerpo, cabeceras):
        http_falso.responde(respuesta(200, cuerpo=cuerpo, headers=cabeceras))
        result = svc_test_emu(api_key="key123")
        assert result["ok"] is False and result["status"] == "unexpected_response"
        assert result["message"] == "eMuwarez ha respondido, pero no la API (¿mantenimiento o una comprobación anti-bot?)"

    def test_invalid_key_401(self, http_falso):
        http_falso.responde(_http_error(401))
        result = svc_test_emu(api_key="badkey")
        assert result["ok"] is False
        assert result["status"] == "invalid_key"

    def test_timeout(self, http_falso):
        http_falso.responde(_timeout_url_error())
        result = svc_test_emu(api_key="key")
        assert result["ok"] is False
        assert result["status"] == "timeout"

    def test_connection_error(self, http_falso):
        http_falso.responde(_url_error("Connection refused"))
        result = svc_test_emu(api_key="key")
        assert result["ok"] is False
        assert result["status"] == "connection_error"

    def test_va_a_la_url_de_emuwarez(self, http_falso):
        http_falso.responde(_pagina())
        result = svc_test_emu(api_key="key123")
        assert result["ok"] is True
        assert urlsplit(str(http_falso.ultima.url)).hostname == "emu-warez.com"

    def test_full_key_never_in_response(self, http_falso):
        import json
        secret = "emuwarez_secret_key_00000"
        http_falso.responde(_url_error(f"fallo con api_token={secret}"))
        result = svc_test_emu(api_key=secret)
        serialised = json.dumps(result)
        assert secret not in serialised

    def test_rate_limited_second_call_within_a_minute(self, http_falso, tmp_path):
        """A second live probe within 60s is throttled without hitting the network."""
        from emuwarez_uploadrr.database import connect, init_db
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        http_falso.responde(_pagina())

        first = svc_test_emu(api_key="key123", conn=conn)
        assert first["ok"] is True
        assert len(http_falso.peticiones) == 1

        second = svc_test_emu(api_key="key123", conn=conn)
        assert second["ok"] is False
        assert second["status"] == "rate_limited"
        assert second["details"]["wait_seconds"] > 0
        # crucially, the throttled call never reached the network
        assert len(http_falso.peticiones) == 1

    def test_rate_limit_allows_again_after_interval(self, http_falso, tmp_path):
        """Once the interval has elapsed, a new probe is allowed again."""
        import datetime as dt
        from emuwarez_uploadrr.database import connect, init_db, set_state
        from emuwarez_uploadrr.services.integration_tests import (
            EMU_TEST_STATE_KEY,
            MIN_EMU_TEST_SECONDS,
        )
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        http_falso.responde(_pagina())

        stale = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=MIN_EMU_TEST_SECONDS + 1)
        set_state(conn, EMU_TEST_STATE_KEY, stale.isoformat())

        result = svc_test_emu(api_key="key123", conn=conn)
        assert result["ok"] is True
        assert len(http_falso.peticiones) == 1

    def test_no_mantiene_la_base_bloqueada_durante_la_peticion(self, http_falso, tmp_path):
        """La marca de «una prueba por minuto» se confirma antes de ir a la red: si no, el bloqueo de escritura
        dura lo que tarde eMuwarez (hasta el timeout) y el resto de la aplicación falla con «database is locked»."""
        from emuwarez_uploadrr.database import connect, init_db
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        otra = connect(tmp_path / "test.db")
        en_transaccion = []

        def al_pedir(request):
            en_transaccion.append(conn.in_transaction)
            otra.execute("PRAGMA busy_timeout = 0")
            otra.execute("INSERT INTO app_state(key, value) VALUES ('x', '1')")  # fallaría con la base bloqueada
            otra.commit()
            return _pagina()(request)

        http_falso.responde(al_pedir)
        result = svc_test_emu(api_key="key123", conn=conn)
        assert result["ok"] is True
        assert en_transaccion == [False]

    def test_una_url_guardada_de_antes_no_se_usa(self, http_falso, tmp_path):
        """La prueba va a la misma URL fija que la sincronización y las subidas, aunque quede una url guardada."""
        from emuwarez_uploadrr.database import connect, init_db
        from emuwarez_uploadrr.services.settings import set_setting
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        set_setting(conn, "emu.endpoint_url", "https://otra.example")
        conn.commit()
        http_falso.responde(_pagina())

        result = svc_test_emu(api_key="clave-nueva", conn=conn, enforce_rate_limit=False)
        assert result["ok"] is True
        assert str(http_falso.ultima.url) == "https://emu-warez.com/api/torrents/filter?perPage=1"

    def test_not_configured_is_not_throttled(self, http_falso, tmp_path):
        """Pre-network failures (no key) must never consume/trigger the rate limit."""
        from emuwarez_uploadrr.database import connect, init_db, get_state
        from emuwarez_uploadrr.services.integration_tests import EMU_TEST_STATE_KEY
        conn = connect(tmp_path / "test.db")
        init_db(conn)

        result = svc_test_emu(api_key=None, conn=conn)
        assert result["status"] == "not_configured"
        # no timestamp recorded, no network call
        assert get_state(conn, EMU_TEST_STATE_KEY) is None
        assert len(http_falso.peticiones) == 0


# ---------------------------------------------------------------------------
# svc_test_arr
# ---------------------------------------------------------------------------

class TestArrConnection:
    def test_invalid_kind(self):
        result = svc_test_arr(kind="jellyfin", base_url="http://x", api_key="k")
        assert result["ok"] is False
        assert result["status"] == "invalid_kind"

    def test_invalid_kind_none(self):
        result = svc_test_arr(kind=None, base_url="http://x", api_key="k")  # type: ignore[arg-type]
        assert result["ok"] is False
        assert result["status"] == "invalid_kind"

    def test_not_configured_missing_url(self):
        result = svc_test_arr(kind="radarr", base_url="", api_key="k")
        assert result["ok"] is False
        assert result["status"] == "not_configured"

    def test_not_configured_missing_key(self):
        result = svc_test_arr(kind="sonarr", base_url="http://localhost:8989", api_key="  ")
        assert result["ok"] is False
        assert result["status"] == "not_configured"

    @patch("emuwarez_uploadrr.integrations.arr_base.arr_request")
    def test_success_radarr(self, mock_req):
        mock_req.return_value = {"version": "5.3.6", "appName": "Radarr"}
        result = svc_test_arr(kind="radarr", base_url="http://localhost:7878", api_key="abc123")
        assert result["ok"] is True
        assert result["status"] == "connected"
        assert result["service"] == "radarr"
        assert result["details"]["version"] == "5.3.6"

    @patch("emuwarez_uploadrr.integrations.arr_base.arr_request")
    def test_success_sonarr(self, mock_req):
        mock_req.return_value = {"version": "4.0.1"}
        result = svc_test_arr(kind="sonarr", base_url="http://localhost:8989", api_key="xyz")
        assert result["ok"] is True
        assert result["service"] == "sonarr"

    @patch("emuwarez_uploadrr.integrations.arr_base.arr_request")
    def test_invalid_key(self, mock_req):
        from emuwarez_uploadrr.integrations.arr_base import ArrAuthError
        mock_req.side_effect = ArrAuthError("Autenticación fallida")
        result = svc_test_arr(kind="radarr", base_url="http://localhost:7878", api_key="wrong")
        assert result["ok"] is False
        assert result["status"] == "invalid_key"

    @patch("emuwarez_uploadrr.integrations.arr_base.arr_request")
    def test_connection_error(self, mock_req):
        from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError
        mock_req.side_effect = ArrConnectionError("No se pudo conectar")
        result = svc_test_arr(kind="radarr", base_url="http://localhost:7878", api_key="k")
        assert result["ok"] is False
        assert result["status"] == "connection_error"

    @patch("emuwarez_uploadrr.integrations.arr_base.arr_request")
    def test_timeout_detected(self, mock_req):
        from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError
        mock_req.side_effect = ArrConnectionError("Timeout conectando con http://x")
        result = svc_test_arr(kind="radarr", base_url="http://localhost:7878", api_key="k")
        assert result["ok"] is False
        assert result["status"] == "timeout"

    def test_prepends_http_if_missing_scheme(self):
        """URLs without scheme get http:// prepended before making the call."""
        with patch("emuwarez_uploadrr.integrations.arr_base.arr_request") as mock_req,                 patch("emuwarez_uploadrr.services.integration_tests._arr_content_visibility",
                      return_value={"visible": True, "roots": []}):
            mock_req.return_value = {"version": "5.0"}
            result = svc_test_arr(kind="radarr", base_url="192.168.1.10:7878", api_key="k")
            assert result["ok"] is True
            called_url = mock_req.call_args[0][1]
            assert called_url.startswith("http://")

    def test_full_key_never_in_response(self):
        import json
        secret = "radarr_secret_api_key_xyz"
        result = svc_test_arr(kind="radarr", base_url="http://localhost:7878", api_key=secret)
        # Will be a failure (no real server) but key must not appear in result
        serialised = json.dumps(result)
        assert secret not in serialised

    def test_instance_id_without_conn_fails(self):
        result = svc_test_arr(instance_id=1)
        assert result["ok"] is False
        assert result["status"] == "unexpected_error"

    def test_instance_id_not_found(self, isolated_db):
        from emuwarez_uploadrr.database import connect, init_db
        conn = connect(isolated_db / "emuwarez_uploadrr.db")
        init_db(conn)
        result = svc_test_arr(instance_id=999, conn=conn)
        assert result["ok"] is False
        assert result["status"] == "not_configured"

    @patch("emuwarez_uploadrr.integrations.arr_base.arr_request")
    def test_instance_id_uses_saved_instance(self, mock_req, isolated_db):
        from emuwarez_uploadrr.database import connect, init_db
        from emuwarez_uploadrr.services.instances import add_instance

        conn = connect(isolated_db / "emuwarez_uploadrr.db")
        init_db(conn)
        instance_id = add_instance(conn, "radarr", "Radarr saved", "http://localhost:7878", "saved-key")

        mock_req.return_value = {"version": "5.3.6"}
        result = svc_test_arr(instance_id=instance_id, conn=conn)
        assert result["ok"] is True
        assert result["service"] == "radarr"
        assert result["details"]["version"] == "5.3.6"
        assert result["details"]["instance_id"] == instance_id


# ---------------------------------------------------------------------------
# Los otros trackers: la misma prueba, con su URL, su clave, su limitador y su espera
# ---------------------------------------------------------------------------

class TestOtroTracker:
    def test_va_a_su_url_con_su_nombre(self, http_falso):
        http_falso.responde(_pagina())
        result = svc_test_emu(api_key="clave-nobs", tracker="nobs")
        assert result["ok"] is True and result["service"] == "nobs"
        assert str(http_falso.ultima.url) == "https://nobs.rawsmoke.net/api/torrents/filter?perPage=1"
        assert http_falso.ultima.headers["Authorization"] == "Bearer clave-nobs"

    def test_sin_clave_lo_dice_con_su_nombre(self):
        result = svc_test_emu(api_key=None, tracker="mnv")
        assert (result["status"], result["message"]) == ("not_configured", "API key de Milnueve no configurada")

    def test_un_401_dice_su_nombre(self, http_falso):
        http_falso.responde(_http_error(401))
        result = svc_test_emu(api_key="mala", tracker="mnv")
        assert result["status"] == "invalid_key"
        assert result["message"] == "Milnueve no acepta la API key: no es válida o ha caducado"

    def test_sin_clave_escrita_usa_la_guardada(self, http_falso, tmp_path):
        from emuwarez_uploadrr.database import connect, init_db
        from emuwarez_uploadrr.services.settings import set_setting
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        set_setting(conn, "nobs.api_key", "guardada")
        conn.commit()
        http_falso.responde(_pagina())
        assert svc_test_emu(conn=conn, tracker="nobs", enforce_rate_limit=False)["ok"] is True
        assert http_falso.ultima.headers["Authorization"] == "Bearer guardada"

    def test_cuenta_en_el_limitador_de_su_tracker(self, http_falso, monkeypatch):
        from emuwarez_uploadrr.integrations import emu_limitador
        pedidos = []
        monkeypatch.setattr(emu_limitador, "esperar_turno",
                            lambda clave, *, interactiva, tracker: pedidos.append((tracker, interactiva)))
        http_falso.responde(_pagina())
        svc_test_emu(api_key="k", tracker="mnv")
        assert pedidos == [("MNV", True)]

    def test_cada_tracker_espera_su_minuto(self, http_falso, tmp_path):
        """Probar N.O.B.S no hace esperar a eMuwarez ni a Milnueve, y al revés."""
        from emuwarez_uploadrr.database import connect, init_db
        conn = connect(tmp_path / "test.db")
        init_db(conn)
        http_falso.responde(_pagina())
        assert svc_test_emu(api_key="k", conn=conn, tracker="nobs")["ok"] is True
        segunda = svc_test_emu(api_key="k", conn=conn, tracker="nobs")
        assert segunda["status"] == "rate_limited" and "N.O.B.S" in segunda["message"]
        assert svc_test_emu(api_key="k", conn=conn)["ok"] is True
        assert svc_test_emu(api_key="k", conn=conn, tracker="mnv")["ok"] is True
        assert len(http_falso.peticiones) == 3
