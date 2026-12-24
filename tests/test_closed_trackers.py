"""A tracker whose file says `site.status` closed: nothing calls it, key or not, and what it left can still be seen."""
from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from emuwarez_uploadrr.database import connect, get_state, init_db, set_json_state, set_state
from emuwarez_uploadrr.integrations import emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import (
    auto_requests, emu_profile, integration_tests, my_torrents, requests, scheduler, seeding_qbit, trackers,
    upload_preflight,
)
from emuwarez_uploadrr.services.backup_service import (
    RESTORE_CONFIRMATION, create_config_backup, restore_config_backup,
)
from emuwarez_uploadrr.services.profile_history import account_series, trackers_with_figures
from emuwarez_uploadrr.services.runtime_diagnostics import check_required_secrets
from emuwarez_uploadrr.services.settings import ajuste_de_tracker, is_paused, key_withheld, set_paused, set_setting
from emuwarez_uploadrr.web import app
from emuwarez_uploadrr.web.runtime import _db_path
from emuwarez_uploadrr.web.services.setup_service import SetupError, setup_emu, tracker_options

EMU, NOBS = trackers.EMU, trackers.TRACKERS["nobs"]


@pytest.fixture
def close():
    """Closes a tracker as its file would. The rows are frozen and compared by identity, so the same object is changed."""
    closed = []

    def do(tracker):
        object.__setattr__(tracker, "closed", True)
        closed.append(tracker)
    yield do
    for tracker in closed:
        object.__setattr__(tracker, "closed", False)


@pytest.fixture
def conn(isolated_db):
    connection = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(connection)
    for tracker in (EMU, NOBS):
        set_setting(connection, tracker.clave("api_key"), f"clave-{tracker.id}")
    connection.commit()
    yield connection
    connection.close()


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a closed tracker was called")

    monkeypatch.setattr("emuwarez_uploadrr.integrations.http_cliente.pedir", refuse)


@pytest.mark.parametrize("closed, other", [(EMU, NOBS), (NOBS, EMU)])
def test_a_closed_tracker_is_neither_read_nor_offered(conn, close, closed, other):
    close(closed)
    assert [t.id for t in trackers.with_key(conn)] == [other.id]
    assert [t.id for t in trackers.para_subir(conn)] == [other.id]
    assert [t.id for t, _key in requests.trackers_to_read(conn)] == [other.id]
    assert ajuste_de_tracker(conn, "api_key", closed.id) is None
    assert key_withheld(conn, closed) and not key_withheld(conn, other)
    assert trackers.motivo_para_no_subir(conn, closed.id) == (
        f"{closed.nombre} ha cerrado: ya no se lee ni se le sube nada. Lo que tenías allí se conserva.")
    assert upload_preflight.errores_de_claves(conn, closed.id)[0].startswith(f"{closed.nombre} ha cerrado")
    assert trackers.motivo_para_no_subir(conn, other.id) is None
    # A pause left on it is not something to resume.
    set_paused(conn, closed, True)
    assert not is_paused(conn, closed) and trackers.pause_reason(conn, closed) is None


def test_with_only_a_closed_trackers_key_nothing_is_called(conn, close, no_network):
    for tracker in (EMU, NOBS):
        close(tracker)
    reason = "El tracker de la clave guardada ha cerrado: pon la de otro en Configuración"
    assert my_torrents.sync(conn) == ("skipped", reason)
    assert scheduler._sin_claves(conn) == reason
    assert requests.reason_nothing_to_read(conn) == reason
    profile = emu_profile.profiles(conn, refresh=True)
    assert profile["username"] is None and profile["otros"] == []
    # Nor with a key typed in the form, nor by whoever builds a client with one of its own.
    test = integration_tests.test_emuwarez_connection(api_key="tecleada", conn=conn, tracker="nobs")
    assert test["ok"] is False and "ha cerrado" in test["message"]
    with pytest.raises(IntegrationError, match="ha cerrado"):
        emu.cliente("tecleada", NOBS.url, tracker=NOBS.uploadrr)


def test_the_setup_wizard_does_not_offer_a_closed_tracker(conn, close, no_network):
    close(EMU)
    assert "emu" not in {option["id"] for option in tracker_options()}
    with pytest.raises(SetupError):
        setup_emu(conn, "tecleada", "emu")


def test_the_diagnosis_asks_for_another_key_when_its_tracker_closed(conn, close):
    set_setting(conn, "tmdb.api_key", "clave-tmdb")
    conn.commit()
    assert check_required_secrets()["status"] == "ok"
    close(EMU)
    close(NOBS)
    assert check_required_secrets()["status"] != "ok"


def test_the_requests_of_a_closed_tracker_go_at_startup(conn, close, no_network, monkeypatch):
    monkeypatch.setenv("EMUWAREZ_DISABLE_SCHEDULER", "1")
    rematched = []
    set_state(conn, requests.REMATCHED_KEY, "1")
    monkeypatch.setattr(requests, "rematch_in_background", lambda **kwargs: rematched.append(kwargs))
    for tracker in ("emu", "nobs"):
        conn.execute("INSERT INTO request_items (emu_id, title, tracker) VALUES ('7', 'X', ?)", (tracker,))
    conn.commit()
    app._forget_closed_trackers()
    assert conn.execute("SELECT COUNT(*) FROM request_items").fetchone()[0] == 2 and not rematched
    close(NOBS)
    with TestClient(app.create_app()):
        pass
    assert rematched == [{"done_key": requests.REMATCHED_KEY}]
    assert [r[0] for r in conn.execute("SELECT tracker FROM request_items")] == ["emu"]
    # Until the re-match ends (here it never does) the next startup tries again, with nothing left to delete.
    with TestClient(app.create_app()):
        pass
    assert len(rematched) == 2


def test_restoring_a_backup_deletes_the_requests_of_a_tracker_closed_since(conn, close, no_network, monkeypatch):
    rematched = []
    monkeypatch.setattr(requests, "rematch_in_background", lambda **kwargs: rematched.append(kwargs))
    for tracker in ("emu", "nobs"):
        conn.execute("INSERT INTO request_items (emu_id, title, tracker) VALUES ('7', 'X', ?)", (tracker,))
    set_setting(conn, "emu.api_key", "")   # no other tracker's key: no sync would delete them
    set_state(conn, requests.REMATCHED_KEY, "1")
    conn.commit()
    archive = create_config_backup()["archive_path"]

    def restore(path):
        restored = restore_config_backup(path, dry_run=False, apply=True, confirmation=RESTORE_CONFIRMATION)
        assert restored["ok"], restored

    restore(archive)
    assert rematched == []
    close(NOBS)
    restore(archive)
    with connect(_db_path()) as now:
        assert [r[0] for r in now.execute("SELECT tracker FROM request_items")] == ["emu"]
    assert rematched == [{"done_key": requests.REMATCHED_KEY}]
    # A copy made before that re-match ended has nothing left to delete, but still owes it.
    restore(create_config_backup()["archive_path"])
    assert len(rematched) == 2


def test_a_sync_deletes_the_requests_a_restored_backup_brought_back(conn, close, monkeypatch):
    monkeypatch.setattr(requests, "_leer_peticiones_de", lambda *_args: (0, 0))
    monkeypatch.setattr(requests, "rellenar_posters", lambda *_args: None)
    for tracker in ("emu", "nobs"):
        conn.execute("INSERT INTO request_items (emu_id, title, tracker) VALUES ('7', 'X', ?)", (tracker,))
    conn.commit()
    close(NOBS)   # its key is still saved
    set_state(conn, requests.REMATCHED_KEY, "1")
    conn.commit()

    def fail(*_args):
        raise IntegrationError("no answer")

    with monkeypatch.context() as down:
        down.setattr(requests, "_leer_peticiones_de", fail)
        with pytest.raises(IntegrationError):
            requests._importar_peticiones(conn)
    assert [r[0] for r in conn.execute("SELECT tracker FROM request_items")] == ["emu"]
    assert not get_state(conn, requests.REMATCHED_KEY)   # what is left is matched again at the next startup
    requests._importar_peticiones(conn)
    assert get_state(conn, requests.REMATCHED_KEY) == "1"


def test_with_the_key_of_a_tracker_without_requests_the_reason_does_not_change(conn, close):
    for tracker in (EMU, NOBS):
        set_setting(conn, tracker.clave("api_key"), "")
    set_setting(conn, "oe.api_key", "clave-oe")
    reason = "Ningún tracker con peticiones tiene su API key en Configuración"
    assert requests.reason_nothing_to_read(conn) == reason
    close(NOBS)
    assert requests.reason_nothing_to_read(conn) == reason


def test_nothing_is_proposed_to_a_closed_tracker(conn, close):
    close(EMU)
    close(NOBS)
    assert auto_requests.find_candidates(conn)["blocked"] == "closed"
    assert auto_requests.options(conn) == []


def test_its_figures_stay_in_the_statistics_after_the_ones_in_use(conn, close, client, auth_headers):
    close(EMU)
    assert [t["id"] for t in trackers_with_figures(conn)] == ["nobs"]  # it left nothing to show
    conn.execute("INSERT INTO perfil_historial (tracker, dia, actualizado_at) VALUES ('emu', '2026-01-02', '2026-01-02')")
    conn.commit()
    assert client.get("/api/estadisticas/trackers", headers=auth_headers).json() == [
        {"id": "nobs", "nombre": NOBS.nombre, "status": "active"},
        {"id": "emu", "nombre": EMU.nombre, "status": "closed"}]


def test_with_nothing_to_show_the_statistics_still_say_emuwarez_is_on_hold(conn, close):
    set_setting(conn, "nobs.api_key", "")
    set_paused(conn, EMU, True)
    assert trackers_with_figures(conn) == [{"id": "emu", "nombre": EMU.nombre, "status": "paused"}]
    close(EMU)
    assert trackers_with_figures(conn) == [{"id": "emu", "nombre": EMU.nombre, "status": "closed"}]


def test_its_history_is_still_there_years_later(conn, close):
    for day in ("2025-01-01", "2025-03-01"):
        conn.execute("INSERT INTO perfil_historial (tracker, dia, actualizado_at) VALUES ('emu', ?, ?)", (day, day))
    now = datetime(2028, 1, 1)
    assert account_series(conn, 30, now) == []
    close(EMU)
    assert [p["dia"] for p in account_series(conn, 30, now)] == ["2025-03-01"]
    assert len(account_series(conn, 90, now)) == 2


def test_a_paused_tracker_with_a_reading_stays_in_the_statistics(conn):
    set_paused(conn, NOBS, True)
    assert [t["id"] for t in trackers_with_figures(conn)] == ["emu"]
    set_setting(conn, "nobs.username", "yo")
    set_json_state(conn, f"nobs.{my_torrents.STATE_KEY}", {"leido_at": "2026-01-02T00:00:00+00:00", "usuario": "yo"})
    assert trackers_with_figures(conn)[1:] == [{"id": "nobs", "nombre": NOBS.nombre, "status": "paused"}]
    set_setting(conn, "nobs.api_key", "")   # a restored backup brings the switch back without the key
    assert [t["id"] for t in trackers_with_figures(conn)] == ["emu"]


def test_the_settings_api_takes_no_key_for_a_closed_tracker_but_removes_the_one_it_left(client, auth_headers, close):
    with connect(_db_path()) as connection:
        set_setting(connection, "nobs.api_key", "clave-nobs")
        connection.commit()
    assert client.get("/api/settings", headers=auth_headers).json()["closed_trackers"] == []
    close(NOBS)
    close(EMU)
    for body in ({"tracker_api_keys": {"nobs": "otra"}}, {"emu_api_key": "otra"}):
        refused = client.put("/api/settings", headers=auth_headers, json=body)
        assert refused.status_code == 422 and "ha cerrado" in refused.json()["detail"]
    saved = client.put("/api/settings", headers=auth_headers, json={"clear": ["nobs_api_key"]})
    assert saved.status_code == 200 and saved.json()["closed_trackers"] == ["emu", "nobs"]
    assert next(t for t in saved.json()["other_trackers"] if t["id"] == "nobs")["configured"] is False


def test_an_old_domain_of_the_file_still_says_whose_torrent_it_is(monkeypatch):
    assert EMU.old_domains == ("emuwarez.com",)
    assert seeding_qbit._dominios("emu") == {"emu-warez.com", "emuwarez.com"}
    object.__setattr__(NOBS, "old_domains", ("nobs-viejo.example",))
    try:
        assert "nobs-viejo.example" in seeding_qbit._dominios("nobs")
    finally:
        object.__setattr__(NOBS, "old_domains", ())
