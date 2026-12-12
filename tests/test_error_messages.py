"""HTTP and network failures reach the UI as one short sentence; the raw detail (URL, body) only goes to the log."""
from __future__ import annotations

import json
import logging

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.integrations.arr_base import ArrApiError, ArrConnectionError, arr_request
from emuwarez_uploadrr.integrations.base import IntegrationError, request_json
from emuwarez_uploadrr.integrations.error_messages import (
    connection_error_message, http_error_message, is_public, site_of,
)
from tests.http_falso import falla_conexion, respuesta, tiempo_agotado

_CLOUDFLARE_522 = json.dumps({
    "type": "https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-522/",
    "title": "Error 522: Connection timed out", "status": 522,
    "detail": "Cloudflare could not establish a TCP connection to the origin server. " * 3,
})


@pytest.fixture(autouse=True)
def _spanish():
    set_language("es")
    yield
    set_language("es")


def test_site_of_keeps_host_and_port_and_drops_credentials():
    assert site_of("https://emu-warez.com/api/user?api_token=abc") == "emu-warez.com"
    assert site_of("http://user:pw@192.168.1.138:7878/api/v3/movie") == "192.168.1.138:7878"
    assert site_of("http://[::1]:8080/x") == "[::1]:8080"
    assert site_of("radarr:7878") == "radarr:7878"


@pytest.mark.parametrize("site,public", [
    ("emu-warez.com", True), ("api.themoviedb.org", True), ("192.168.1.138:7878", False), ("radarr:7878", False),
    ("127.0.0.1", False), ("nas.local", False), ("[::1]:8080", False), ("8.8.8.8", True),
])
def test_is_public(site, public):
    assert is_public(site) is public


def test_http_messages_are_short_and_name_the_status():
    assert http_error_message(522, "emu-warez.com") == (
        "emu-warez.com no responde (error 522 de Cloudflare). Vuelve a probar más tarde.")
    for status in (401, 403, 404, 429, 418, 500, 502, 503, 504, 520):
        texto = http_error_message(status, "x.com")
        assert str(status) in texto and len(texto) < 100


def test_connection_messages_by_reason():
    assert "tiempo de espera" in connection_error_message("x.com", timed_out=True)
    assert "revisa la dirección" in connection_error_message("radarr:7878", "[Errno -2] Name or service not known")
    assert "rechaza la conexión" in connection_error_message("radarr:7878", "[Errno 111] Connection refused")
    assert "certificado" in connection_error_message("x.com", "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify")


def test_football_hint_only_for_internet_hosts():
    assert "LaLiga" in connection_error_message("emu-warez.com", "timed out")
    assert "LaLiga" not in connection_error_message("192.168.1.138:7878", "timed out")
    assert "LaLiga" in connection_error_message("eMuwarez", "boom", public=True)
    assert "LaLiga" not in connection_error_message("qBittorrent", "boom", public=False)


def test_english():
    set_language("en")
    assert http_error_message(522, "emu-warez.com") == (
        "emu-warez.com is not responding (Cloudflare error 522). Try again later.")


def test_request_json_522_shows_a_sentence_and_logs_the_body(http_falso, caplog):
    http_falso.responde(respuesta(522, cuerpo=_CLOUDFLARE_522))
    url = "https://emu-warez.com/api/requests/filter?page=1&api_token=SECRETO"
    with caplog.at_level(logging.INFO), pytest.raises(IntegrationError) as info:
        request_json("GET", url)
    mensaje = str(info.value)
    assert mensaje == "emu-warez.com no responde (error 522 de Cloudflare). Vuelve a probar más tarde."
    assert info.value.status == 522
    assert "Cloudflare could not establish" in caplog.text and "requests/filter" in caplog.text
    assert "SECRETO" not in caplog.text


def test_request_json_timeout_and_refused(http_falso):
    http_falso.responde(tiempo_agotado())
    with pytest.raises(IntegrationError) as info:
        request_json("GET", "https://api.themoviedb.org/3/x?api_key=K")
    assert str(info.value).startswith("api.themoviedb.org no responde: tiempo de espera agotado.")
    http_falso.responde(falla_conexion())
    with pytest.raises(IntegrationError) as info:
        request_json("GET", "http://192.168.1.10:7878/api")
    assert str(info.value) == "192.168.1.10:7878 rechaza la conexión: ¿está encendido y en ese puerto?"


def test_arr_errors_are_short(http_falso, caplog):
    http_falso.responde(respuesta(500, cuerpo="<html>" + "stack trace " * 100 + "</html>"))
    with caplog.at_level(logging.INFO), pytest.raises(ArrApiError) as info:
        arr_request("GET", "http://radarr:7878/api/v3/movie", "KEY")
    assert str(info.value) == "radarr:7878 ha tenido un error interno (HTTP 500). Vuelve a probar más tarde."
    assert info.value.status_code == 500 and "stack trace" in caplog.text
    http_falso.responde(falla_conexion())
    with pytest.raises(ArrConnectionError) as info:
        arr_request("GET", "http://radarr:7878/api/v3/movie", "KEY")
    assert "rechaza la conexión" in str(info.value)


def test_the_log_gets_one_line_and_no_header_key(http_falso, caplog):
    http_falso.responde(respuesta(500, cuerpo="boom\n2026-01-01 ERROR forged line\r\nkey CLAVEXAPI99"))
    with caplog.at_level(logging.INFO), pytest.raises(IntegrationError):
        request_json("GET", "http://radarr:7878/api", api_key="CLAVEXAPI99")
    registro = [r.getMessage() for r in caplog.records if "radarr:7878/api" in r.getMessage()]
    assert len(registro) == 1 and "\n" not in registro[0] and "\r" not in registro[0]
    assert "forged line" in registro[0] and "CLAVEXAPI99" not in caplog.text


def test_radarr_connection_test_shows_the_sentence_alone(http_falso):
    from emuwarez_uploadrr.integrations.radarr import radarr_test_connection
    http_falso.responde(falla_conexion())
    r = radarr_test_connection({"url": "http://radarr:7878", "api_key": "KEY"})
    assert r == {"ok": False, "error": "radarr:7878 rechaza la conexión: ¿está encendido y en ese puerto?"}


def test_a_key_across_the_cut_is_masked_before_cutting(http_falso, caplog):
    clave = "a1b2c3d4" * 4
    http_falso.responde(respuesta(500, cuerpo="x" * 480 + " " + clave))
    with caplog.at_level(logging.INFO), pytest.raises(IntegrationError):
        request_json("GET", "http://radarr:7878/api", api_key=clave)
    assert clave[:10] not in caplog.text  # 19 characters of the key fall before the cut


def test_qbittorrent_log_hides_the_bare_qui_proxy_key(http_falso, caplog):
    from emuwarez_uploadrr.integrations import qbittorrent as qb
    http_falso.responde(respuesta(502, cuerpo="upstream failed for /proxy/CLAVEQUI777/api/v2/auth/login"))
    with caplog.at_level(logging.INFO):
        r = qb.qbit_test_connection("http://qui.lan:7476/proxy/CLAVEQUI777", "7476", "admin", "x")
    assert r["ok"] is False and "upstream failed" in caplog.text and "CLAVEQUI777" not in caplog.text


def test_discord_log_hides_a_bare_webhook_token(http_falso, caplog):
    from emuwarez_uploadrr.services.notifications import send_discord
    http_falso.responde(respuesta(500, cuerpo="bad token TOKENDISCORD123"))
    with caplog.at_level(logging.INFO):
        send_discord("https://discord.com/api/webhooks/123/TOKENDISCORD123", "hola")
    assert "bad token" in caplog.text and "TOKENDISCORD123" not in caplog.text


@pytest.mark.parametrize("antes", [0, 280])  # the whole key, and a key across the 300-byte cut
def test_connection_test_logs_mask_the_key_before_cutting(http_falso, caplog, antes):
    from emuwarez_uploadrr.services.integration_tests import test_tmdb_connection
    clave = "f0e1d2c3" * 4
    http_falso.responde(respuesta(503, cuerpo="x" * antes + " " + clave))
    with caplog.at_level(logging.INFO):
        r = test_tmdb_connection(api_key=clave)
    assert r["ok"] is False and "Prueba de TMDb: HTTP 503" in caplog.text
    assert clave[:10] not in caplog.text


@pytest.mark.parametrize("antes", [0, 280])
def test_telegram_logs_mask_the_token_before_cutting(http_falso, caplog, antes):
    from emuwarez_uploadrr.services.notifications import send_telegram
    token = "123456:" + "AbCdEfGh" * 4
    http_falso.responde(respuesta(500, cuerpo="x" * antes + " " + token))
    with caplog.at_level(logging.INFO):
        send_telegram(token, "-100", "hola")
    assert "Telegram: HTTP 500" in caplog.text and "AbCdEfGhAb" not in caplog.text


def test_qbittorrent_log_hides_a_short_qui_proxy_key(http_falso, caplog):
    from emuwarez_uploadrr.integrations import qbittorrent as qb
    http_falso.responde(respuesta(502, cuerpo="upstream failed for /proxy/k9z/api/v2/auth/login"))
    with caplog.at_level(logging.INFO):
        qb.qbit_test_connection("http://qui.lan:7476/proxy/k9z", "7476", "admin", "x")
    assert "upstream failed for /proxy/***/api" in caplog.text and "k9z" not in caplog.text
