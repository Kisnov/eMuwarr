"""Notifications, diagnostics, backup messages and the TMDb warning in English; codes and events don't depend on it."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db, set_state
from emuwarez_uploadrr.i18n import language, set_language
from emuwarez_uploadrr.services import backup_service, notifications, runtime_diagnostics, tmdb_health
from emuwarez_uploadrr.services.account_alerts import notify_changes
from emuwarez_uploadrr.services.notification_center import avisar_subida_preparada, channel_events, list_notifications
from emuwarez_uploadrr.services.settings import set_setting

PROFILE = {
    "username": "Kisnov", "group": "PowerUser", "buffer": "900 GiB", "seeding": 800, "hit_and_runs": 1,
}


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    yield c
    c.close()


def _feed(conn):
    return [(n["event_type"], n["title"], n["body"], n["content_title"]) for n in reversed(list_notifications(conn))]


def test_event_labels_reach_the_settings_matrix_in_english(client, auth_headers):
    set_language("en")
    types = {t["code"]: t["label"] for t in client.get("/api/settings", headers=auth_headers).json()["notify_event_types"]}
    # The same words the frontend uses in its own text about these events.
    assert types["upload_batch_done"] == "Upload batch finished"
    assert types["upload_completed"] == "Upload completed"
    assert types["cuenta_hr_nuevo"] == "New H&R on eMuwarez"


def test_the_language_changes_text_but_not_the_event_type_or_which_channels_get_it(conn):
    set_setting(conn, "notify.discord.events", "cuenta_hr_nuevo")
    conn.commit()
    set_language("en")
    notify_changes(conn, PROFILE, {**PROFILE, "hit_and_runs": 2})
    [(event, title, _, _)] = _feed(conn)
    assert event == "cuenta_hr_nuevo" and title == "You have a new H&R on eMuwarez"
    assert channel_events(conn, "discord") == {"cuenta_hr_nuevo"}
    set_language("es")
    notify_changes(conn, {**PROFILE, "hit_and_runs": 2}, {**PROFILE, "hit_and_runs": 3})
    assert [e for e, *_ in _feed(conn)] == ["cuenta_hr_nuevo", "cuenta_hr_nuevo"]
    assert _feed(conn)[1][1] == "Tienes un H&R nuevo en eMuwarez"


def test_account_alerts_in_english(conn):
    set_language("en")
    notify_changes(conn, PROFILE, {**PROFILE, "hit_and_runs": 4, "group": "Elite", "buffer": "-1 GiB", "seeding": 100})
    alerts = {e: (title, body) for e, title, body, _ in _feed(conn)}
    assert alerts["cuenta_hr_nuevo"] == (
        "You have 3 new H&Rs on eMuwarez",
        "You now have 4. Check on eMuwarez which torrent it is and seed it until the minimum time is met.",
    )
    assert alerts["cuenta_grupo_cambia"] == ("Your group on eMuwarez has changed", "From PowerUser to Elite.")
    assert alerts["cuenta_buffer_negativo"] == (
        "Your buffer on eMuwarez is negative",
        "You are below the tracker's minimum ratio (-1 GiB). Upload or seed before downloading anything else.",
    )
    assert alerts["cuenta_seeding_baja"] == (
        "You are seeding fewer torrents on eMuwarez",
        "100 now, 800 on the previous reading. Has qBittorrent stopped or lost torrents?",
    )


def test_wizard_notices_in_english(conn):
    set_language("en")
    avisar_subida_preparada(conn, 7, "Detective Conan", 31, 2)
    avisar_subida_preparada(conn, 7, "Detective Conan", 31, 1)
    avisar_subida_preparada(conn, 7, "Detective Conan", 31, 31)
    avisar_subida_preparada(conn, 7, "Dune", 1, 1)
    avisar_subida_preparada(conn, 7, "Dune", 1, 0, incompleta=True)
    assert [(t, b) for _, t, b, _ in _feed(conn)] == [
        ("Upload prepared", "29 of 31 ready to upload. 2 cannot be uploaded."),
        ("Upload prepared", "30 of 31 ready to upload. 1 cannot be uploaded."),
        ("Upload blocked", "None of the 31 can be uploaded: review their checks."),
        ("Upload blocked", "It cannot be uploaded: review its checks."),
        ("Upload not checked", "The checks could not be completed: go back to the wizard to run them again."),
    ]


def test_library_and_catalogue_notices_in_english(conn):
    from emuwarez_uploadrr.models import LibraryItem
    from emuwarez_uploadrr.services.emu_catalog import _notify_if_unique_content_changed
    from emuwarez_uploadrr.services.library.sync import (
        _notify_new_missing, _notify_new_missing_season, _notify_new_missing_series,
    )

    set_language("en")
    # Only a count that grows is announced: one uploadable film that eMuwarez lacks.
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "emu_in_catalog, has_spanish_ok, updated_at) VALUES ('movie', 'Unique', 'Disponible', 'Sin petición', "
                 "'N/A', 0, 1, CURRENT_TIMESTAMP)")
    conn.commit()
    _notify_if_unique_content_changed(conn)
    _notify_new_missing_series(conn, LibraryItem(id=1, item_type="series", title="Frieren", year=2023), 1, 2, 28)
    _notify_new_missing_season(conn, "Frieren", 2023, 2, 2, None, 10)
    _notify_new_missing(conn, LibraryItem(id=3, item_type="movie", title=""), 3)
    assert _feed(conn) == [
        ("content_unique_changed", "New unique content",
         "Your library has 1 movies, 0 seasons and 0 episodes that are not on eMuwarez yet.", None),
        ("content_missing_new", "New missing series",
         "You have none of its 2 seasons (28 episodes in total). You may want to create a request on eMuwarez.",
         "Frieren (2023)"),
        ("content_missing_new", "New missing season",
         "You have none of its 10 episodes. You may want to create a request on eMuwarez.",
         "Frieren (2023) - Season 2"),
        ("content_missing_new", "New missing content",
         "It is not available. You may want to create a request on eMuwarez.", "Content"),
    ]


def test_discord_results_and_test_message_in_english(monkeypatch):
    sent = {}

    def fake_request(method, url, *, cabeceras, contenido, timeout, **_):
        sent["text"] = contenido.decode()

        class Response:
            status_code = 204

        return Response()

    monkeypatch.setattr(notifications.http_cliente, "pedir", fake_request)
    set_language("en")
    assert notifications.send_discord(None, "x")["message"] == "Discord webhook not configured"
    assert notifications.send_telegram("token", None, "x")["message"] == "Telegram chat ID not configured"
    result = notifications.send_discord_test("https://discord.example/hook")
    assert result["message"] == "Notification sent successfully"
    assert json.loads(sent["text"])["content"] == (
        "eMuwarr — test notification. If you see this, the configuration is correct.")


def test_diagnostics_in_english(isolated_db, monkeypatch):
    missing_dir = isolated_db / "missing"
    monkeypatch.setenv("CONFIG_DIR", str(missing_dir))
    set_language("en")
    assert runtime_diagnostics.check_config_dir()["message"] == (
        f"{missing_dir} does not exist (it will be created on startup)")
    assert runtime_diagnostics.check_required_secrets()["message"] == "Database does not exist yet, secrets not checked"
    assert runtime_diagnostics.check_environment()["message"] == "Environment variables read"
    monkeypatch.setattr(runtime_diagnostics.proc, "which", lambda _tool: None)
    not_installed = runtime_diagnostics.check_herramienta(
        "ffmpeg", ("-version",), "error", "no se pueden sacar las capturas")
    assert not_installed["message"] == "ffmpeg is not installed: screenshots cannot be taken"
    set_language("es")
    assert runtime_diagnostics.check_herramienta(
        "ffmpeg", ("-version",), "error", "no se pueden sacar las capturas",
    )["message"] == "ffmpeg no está instalado: no se pueden sacar las capturas"


def test_diagnostics_secrets_and_allowed_roots_in_english(conn):
    set_language("en")
    assert runtime_diagnostics.check_required_secrets()["message"] == "Secrets not configured: TMDb and a tracker"
    assert runtime_diagnostics.check_allowed_roots_setting()["message"].startswith("uploadrr.allowed_roots (default)")


def test_backup_messages_in_english(conn, isolated_db):
    set_language("en")
    archive = str(isolated_db / "x.tar.gz")
    assert backup_service.restore_config_backup(archive)["error"] == f"File not found: {archive}"
    assert backup_service.create_config_backup(include_secrets=True)["error"] == (
        "To include secrets, pass confirmation='RESTAURAR_CONFIG'")
    set_state(conn, "migracion_sin_copia", "1")
    assert backup_service.avisar_migracion_sin_copia(conn)
    [(event, title, body, _)] = _feed(conn)
    assert (event, title) == ("migration_without_backup", "The database was updated without a prior backup")
    assert body == (
        f"The backup from before the update could not be saved (schema 1 → {backup_service.SCHEMA_VERSION}); check "
        "the free disk space. To go back to the previous version only a backup from before it will do.")


def test_tmdb_warning_is_probed_again_when_the_language_changes(conn, monkeypatch):
    messages = {"es": "Clave inválida", "en": "Invalid key"}
    probes = []

    def fake_probe(*, conn):
        probes.append(1)
        return {"ok": False, "message": messages[language()]}

    monkeypatch.setattr(tmdb_health, "test_tmdb_connection", fake_probe)
    assert tmdb_health.tmdb_error(conn) == "Clave inválida"
    assert tmdb_health.tmdb_error(conn) == "Clave inválida"
    set_language("en")
    assert tmdb_health.tmdb_error(conn) == "Invalid key"
    assert len(probes) == 2
