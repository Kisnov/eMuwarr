"""Error and validation texts in English: the integrations, "Test connection", Settings, setup and login."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.i18n import set_language
from tests.http_falso import respuesta, tiempo_agotado


@pytest.fixture
def english():
    set_language("en")


def test_spanish_stays_the_default():
    from emuwarez_uploadrr.integrations.base import normalize_base_url, IntegrationError

    with pytest.raises(IntegrationError, match="URL vacía"):
        normalize_base_url("")


def test_an_integration_error_in_english(english, http_falso):
    from emuwarez_uploadrr.integrations.base import IntegrationError, normalize_base_url, request_json

    with pytest.raises(IntegrationError, match="Empty URL"):
        normalize_base_url("")
    http_falso.responde(respuesta(500, cuerpo="boom"))
    with pytest.raises(IntegrationError, match=r"^x had an internal error \(HTTP 500\)\. Try again later\.$"):
        request_json("GET", "http://x/api")
    http_falso.responde(tiempo_agotado())
    with pytest.raises(IntegrationError, match=r"^x is not responding: timed out\.$"):
        request_json("GET", "http://x/api")


def test_a_rejection_message_from_the_tracker_in_english(english):
    from emuwarez_uploadrr.integrations import cliente_unit3d
    from emuwarez_uploadrr.integrations.base import IntegrationError
    from emuwarez_uploadrr.integrations.emu import mensaje_de_rechazo

    exc = IntegrationError("x", status=401, tipo_respuesta=cliente_unit3d.JSON)
    assert mensaje_de_rechazo(exc, "eMuwarez") == "eMuwarez does not accept the API key: it is invalid or has expired"
    assert mensaje_de_rechazo(IntegrationError("x", status=429), "eMuwarez") == (
        "eMuwarez has rate-limited the requests; try again in a few minutes")


def test_qbittorrent_wrong_credentials_in_english(english, http_falso):
    from emuwarez_uploadrr.integrations import qbittorrent as qb

    http_falso.responde(respuesta(200, cuerpo="Fails."))
    r = qb.qbit_test_connection("http://qbit", "8080", "admin", "bad")
    assert r == {"ok": False, "credenciales": True,
                 "error": "Wrong qBittorrent username or password, or the port in the URL is not the "
                          "port its WebUI listens on"}

    # The wrong-credentials check compares the text it just built, so it holds in English too.
    http_falso.responde(respuesta(200, cuerpo="Fails."))
    with pytest.raises(qb.ErrorQbit, match="Wrong qBittorrent username or password") as caught:
        qb.qbit_listar_torrents("http://qbit", "8080", "admin", "bad")
    assert caught.value.credenciales is True

    http_falso.responde(respuesta(500))
    with pytest.raises(qb.ErrorQbit, match="Could not connect to qBittorrent") as caught:
        qb.qbit_listar_torrents("http://qbit", "8080", "admin", "x")
    assert caught.value.credenciales is False


def test_test_connection_results_in_english(english, http_falso):
    from emuwarez_uploadrr.services.integration_tests import test_arr_connection, test_tmdb_connection

    assert test_tmdb_connection(api_key="")["message"] == "TMDb API key not configured"

    http_falso.responde(tiempo_agotado())
    tmdb = test_tmdb_connection(api_key="abcd1234")
    assert tmdb["status"] == "timeout"
    assert tmdb["message"].startswith("TMDb is not responding: timed out.")

    http_falso.responde(respuesta(401))
    arr = test_arr_connection(kind="radarr", base_url="http://radarr:7878", api_key="k")
    assert arr["message"] == "Radarr API key is invalid or has insufficient permissions"

    # The timeout is told apart by type, not by the words of the message.
    http_falso.responde(tiempo_agotado())
    arr = test_arr_connection(kind="sonarr", base_url="http://sonarr:8989", api_key="k")
    assert (arr["status"], arr["message"]) == ("timeout", "Timeout connecting to Sonarr")


def test_arr_connection_error_is_a_timeout_only_when_flagged(english):
    from unittest.mock import patch

    from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError
    from emuwarez_uploadrr.services.integration_tests import test_arr_connection

    with patch("emuwarez_uploadrr.integrations.arr_base.arr_request",
               side_effect=ArrConnectionError("Tiempo agotado", tiempo_agotado=True)):
        assert test_arr_connection(kind="radarr", base_url="http://r", api_key="k")["status"] == "timeout"
    with patch("emuwarez_uploadrr.integrations.arr_base.arr_request", side_effect=ArrConnectionError("Timeout")):
        assert test_arr_connection(kind="radarr", base_url="http://r", api_key="k")["status"] == "connection_error"


def test_settings_validation_in_english(client, auth_headers):
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)

    resp = client.put("/api/settings", json={"uploadrr_timeout": 0, "tmdb_api_key": " "}, headers=auth_headers)
    assert resp.status_code == 422
    assert resp.json()["detail"] == ("uploadrr_timeout must be a positive integer; "
                                     "The TMDb API key is required: it cannot be saved empty")

    resp = client.put("/api/settings", json={"uploadrr_runtime_type": "x", "default_release_tag": "a/b"},
                      headers=auth_headers)
    assert resp.json()["detail"] == (
        "default_release_tag cannot contain / or \\; "
        "Invalid uploadrr_runtime_type: 'x'. It must be one of: uploadrr_emu, uploadrr_generic")

    resp = client.put("/api/settings", json={"qbit_public_url": "ftp://x"}, headers=auth_headers)
    assert resp.json()["detail"].startswith("The public qBittorrent URL must start with http://")


def test_login_and_setup_errors_in_english(client, auth_headers):
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)

    resp = client.post("/api/auth/login", json={"username": "testadmin", "password": "nope"})
    assert (resp.status_code, resp.json()["detail"]) == (401, "Wrong username or password")

    resp = client.post("/api/setup/admin", json={"username": "other", "password": "TestPass1!secret"})
    assert (resp.status_code, resp.json()["detail"]) == (
        409, "An administrator already exists. Log in to continue the setup.")

    # The form validators run before the handlers and speak English too.
    resp = client.post("/api/auth/change-credentials", json={"current_password": "x", "new_password": "weak"},
                       headers=auth_headers)
    assert resp.status_code == 422
    assert "The password must be at least 12 characters long" in resp.text
    resp = client.post("/api/setup/instances", json={"type": "x", "name": "n", "url": "http://r", "api_key": "k"},
                       headers=auth_headers)
    assert "The type must be 'radarr' or 'sonarr'" in resp.text

    resp = client.post("/api/setup/complete", headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (400, "Pending steps: tracker, tmdb")

    resp = client.post("/api/auth/change-credentials", json={"current_password": "wrong", "new_password": "NewPass1!secret"},
                       headers=auth_headers)
    assert resp.json()["detail"] == "The current password is not correct."
