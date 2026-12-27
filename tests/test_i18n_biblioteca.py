"""Library and Instances texts in English: adding an instance, manual folders, syncing, renaming and their endpoints."""
from __future__ import annotations

import pytest

from emuwarr.i18n import set_language
from emuwarr.integrations.base import IntegrationError
from tests import arr_falso
from tests.arr_falso import RADARR, _externos, _peli, _sincroniza

# arr_falso's fixtures (the autouse one too, so it applies) are visible from this module.
arr, conn, _progreso_aparte = arr_falso.arr, arr_falso.conn, arr_falso._progreso_aparte


@pytest.fixture
def english():
    set_language("en")


def test_adding_an_instance_explains_in_english(english, conn, monkeypatch):
    from emuwarr.services import instances

    with pytest.raises(ValueError, match=r"^Invalid instance type\. Use radarr, sonarr or carpeta\.$"):
        instances.add_instance(conn, "lidarr", "Lidarr", "http://lidarr", "clave")
    with pytest.raises(ValueError, match=r"^An instance named 'Radarr' already exists\.$"):
        instances.add_instance(conn, "radarr", "Radarr", "http://otro", "clave")
    monkeypatch.setattr(instances, "test_connection_params", lambda *a, **kw: {"ok": False})
    with pytest.raises(ValueError, match=r"^Could not connect to the radarr instance: unknown error$"):
        instances.add_instance(conn, "radarr", "Nuevo", "http://nuevo", "clave", test_connection=True)


def test_checking_a_manual_folder_in_english(english, tmp_path, db_conn):
    import json
    from emuwarr.services.settings import set_setting_canonical
    from emuwarr.services.library.carpeta import probar_carpeta

    assert probar_carpeta(str(tmp_path))["error"] == "Allow this folder in Settings → Library access."
    set_setting_canonical(db_conn, "library.additional_roots", json.dumps([str(tmp_path)]))
    db_conn.commit()
    (tmp_path / "peli.mkv").write_bytes(b"x")
    assert probar_carpeta(str(tmp_path))["message"] == "1 video in the folder"
    assert probar_carpeta("relativa") == {"ok": False, "error": "The folder path must be absolute (start with /)"}
    assert probar_carpeta(str(tmp_path / "no"))["error"] == (
        f"The folder {tmp_path / 'no'} does not exist or cannot be read inside the container")


def test_an_empty_listing_deletes_nothing_and_says_so_in_english(english, conn, arr):
    arr["peliculas"] = [_peli(1, "Matrix")]
    _sincroniza(conn, RADARR)
    before = _externos(conn, RADARR)
    arr["peliculas"] = []
    with pytest.raises(IntegrationError, match="^Radarr “Radarr” returned 0 movies and its library already has items"):
        _sincroniza(conn, RADARR)
    assert _externos(conn, RADARR) == before == {"1"}


def test_the_upload_log_after_renaming_is_english_and_the_app_log_stays_spanish(english, conn, monkeypatch):
    from emuwarr.services.library import refresh_arr_and_resync, resync

    upload_log, app_log = [], []
    monkeypatch.setattr(resync.logger, "warning", app_log.append)
    result = refresh_arr_and_resync(conn, 999, on_log=lambda level, message: upload_log.append(message))

    assert result == {"ok": False, "message": "Item not found."}
    assert upload_log == ["Could not find the Radarr/Sonarr instance: Item not found."]
    assert app_log == ["No se pudo localizar la instancia de Radarr/Sonarr: Item not found."]


def test_renaming_outside_the_uploads_folder_is_refused_in_english(english, tmp_path):
    from emuwarr.services.filesystem_apply import apply_rename_plan, build_safe_rename_plan

    plan = build_safe_rename_plan(str(tmp_path / "falta.mkv"), str(tmp_path / "nuevo.mkv"))
    assert plan["errors"] == [
        f"The source file does not exist: {tmp_path / 'falta.mkv'}",
        "Library files are not renamed: they keep the Radarr/Sonarr name, and the link in the uploads folder carries "
        "the eMuwarez one.",
    ]
    assert apply_rename_plan(plan, dry_run=False)["message"] == "Plan blocked. See errors for details."

    # An existing library file is refused too and stays where it is.
    (tmp_path / "peli.mkv").write_bytes(b"x")
    plan = build_safe_rename_plan(str(tmp_path / "peli.mkv"), str(tmp_path / "nuevo.mkv"))
    assert apply_rename_plan(plan, dry_run=False)["status"] == "blocked"
    assert (tmp_path / "peli.mkv").exists() and not (tmp_path / "nuevo.mkv").exists()


def test_a_season_display_title_in_english(english, conn):
    from emuwarr.services.library import content_display_title

    row = {"item_type": "season", "title": "Shogun", "year": 2024, "season_number": 1}
    assert content_display_title(conn, row) == "Shogun (2024) - Season 1"


def test_the_instance_and_library_endpoints_answer_in_english(client, auth_headers):
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)
    alta = {"type": "radarr", "name": "Radarr", "url": "http://radarr:7878", "api_key": "clave"}
    resp = client.post("/api/instances", json=alta, headers=auth_headers)
    assert resp.json()["message"].startswith("Instance 'Radarr' (radarr) created with ID ")

    resp = client.post("/api/instances", json=alta, headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (400, "An instance named 'Radarr' already exists.")
    resp = client.post("/api/instances/999/sync", headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (404, "Instance not found")
    resp = client.get("/api/library/999", headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (404, "Item 999 not found")
