"""Platform texts in English: session errors, the generic 500, form validation, Maintenance, image hosts, versions."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from emuwarez_uploadrr.i18n import set_language


@pytest.fixture
def english():
    set_language("en")


def test_spanish_stays_the_default():
    from emuwarez_uploadrr.web.dependencies import require_auth

    with pytest.raises(HTTPException) as caught:
        require_auth(None)
    assert caught.value.detail.startswith("Autenticación requerida")


def test_session_errors_in_english(english):
    from emuwarez_uploadrr.web.dependencies import base_no_disponible, require_auth

    with pytest.raises(HTTPException) as caught:
        require_auth(None)
    assert caught.value.status_code == 401
    assert caught.value.detail == "Authentication required. Include the token in Authorization: Bearer <token>"
    assert base_no_disponible("test").detail == "The database is not responding. Try again in a few seconds."


def test_the_generic_500_in_english(english):
    from emuwarez_uploadrr.web.errors import generic_error_handler

    resp = asyncio.run(generic_error_handler(None, RuntimeError("boom")))
    assert json.loads(resp.body)["detail"] == "Internal error: the details are in the logs"


def test_a_form_validation_message_in_english(english):
    from emuwarez_uploadrr.web.schemas import AddInstanceRequest, ObjetivosCuenta

    with pytest.raises(ValidationError, match="The name cannot be empty"):
        AddInstanceRequest(type="radarr", name=" ", url="http://r", api_key="k")
    with pytest.raises(ValidationError, match="The URL must start with http:// or https://"):
        AddInstanceRequest(type="radarr", name="r", url="r", api_key="k")
    with pytest.raises(ValidationError, match="The join date must be YYYY-MM-DD"):
        ObjetivosCuenta(fecha_alta="2021-W01-1")


def test_maintenance_messages_in_english(english, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.maintenance_service import run_database_vacuum

    r = run_database_vacuum(dry_run=False, apply=True, confirmation="WRONG")
    assert r["error"] == "Confirmation required: pass confirmation='MANTENIMIENTO_DB'"
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    assert run_database_vacuum()["error"].startswith("Database not found: ")


def test_image_host_checks_in_english(english):
    from emuwarez_uploadrr.services import image_hosts as ih

    assert ih.test_image_host("nope") == {"ok": False, "error": "Unknown host: nope"}
    assert ih.test_image_host("imgbb") == {"ok": False, "error": "ImgBB needs an API key"}


def test_the_version_check_in_english(english, monkeypatch):
    from emuwarez_uploadrr.services import version_info

    monkeypatch.delenv("APP_COMMIT", raising=False)
    monkeypatch.setattr(version_info, "manifiesto", lambda forzar=False: ({"commit": "abc"}, None))
    assert version_info.estado_de_version()["motivo"].startswith("This build does not have its commit stamped")


def test_an_unreadable_trackers_block_in_english(english):
    from emuwarez_uploadrr.services.uploadrr_yaml import set_tracker_config

    with pytest.raises(ValueError, match=r"The shape of TRACKERS\.EMU in config\.yaml is not understood"):
        set_tracker_config(["TRACKERS: {}"], "EMU", api_key="k")
