"""«Pausar» in Configuración: a paused tracker keeps its key and its data, but nothing talks to it or offers it."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import (
    cli_config, emu_profile, integration_tests, my_torrents, requests, scheduler, trackers, upload_preflight,
)
from emuwarez_uploadrr.services.request_readiness import READY_STATUSES
from emuwarez_uploadrr.services.runtime_diagnostics import check_required_secrets
from emuwarez_uploadrr.services.settings import (
    ajuste_de_tracker, is_paused, saved_tracker_key, set_paused, set_setting,
)
from emuwarez_uploadrr.web.runtime import _db_path

NOBS = trackers.TRACKERS["nobs"]


@pytest.fixture
def conn(isolated_db):
    connection = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(connection)
    for tracker in (trackers.EMU, NOBS):
        set_setting(connection, tracker.clave("api_key"), f"clave-{tracker.id}")
    connection.commit()
    yield connection
    connection.close()


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a paused tracker was called")

    monkeypatch.setattr("emuwarez_uploadrr.integrations.http_cliente.pedir", refuse)


@pytest.mark.parametrize("paused, other", [(trackers.EMU, NOBS), (NOBS, trackers.EMU)])
def test_a_paused_tracker_is_neither_read_nor_offered(conn, paused, other):
    set_paused(conn, paused, True)
    assert [t.id for t in trackers.with_key(conn)] == [other.id]
    assert [t.id for t in trackers.para_subir(conn)] == [other.id]
    assert [t.id for t, _key in requests.trackers_to_read(conn)] == [other.id]
    assert ajuste_de_tracker(conn, "api_key", paused.id) is None
    assert trackers.motivo_para_no_subir(conn, paused.id) == f"{paused.nombre} está en pausa: reanúdalo en Configuración."
    assert trackers.motivo_para_no_subir(conn, other.id) is None
    # The key is still there, and resuming brings everything back.
    assert saved_tracker_key(conn, paused) == f"clave-{paused.id}"
    set_paused(conn, paused, False)
    assert len(trackers.with_key(conn)) == 2


def test_an_upload_already_queued_to_it_says_why_it_stops(conn):
    set_paused(conn, trackers.EMU, True)
    errors = upload_preflight.errores_de_claves(conn, "emu")
    assert errors[0] == "eMuwarez está en pausa: reanúdalo en Configuración."


def test_with_every_tracker_paused_nothing_is_called(conn, no_network, monkeypatch):
    monkeypatch.setattr(cli_config, "emu_api_key", lambda: "la-del-cli")
    for tracker in (trackers.EMU, NOBS):
        set_paused(conn, tracker, True)
    conn.commit()
    paused = "Los trackers con clave están en pausa en Configuración"
    assert my_torrents.sync(conn) == ("skipped", paused)
    assert scheduler._sin_claves(conn) == paused
    assert requests.reason_nothing_to_read(conn) == paused
    profile = emu_profile.profiles(conn, refresh=True)
    assert profile["username"] is None and profile["otros"] == []
    test = integration_tests.test_emuwarez_connection(conn=conn, tracker="nobs")
    assert test["ok"] is False and "está en pausa" in test["message"]


def test_the_old_cli_key_does_not_read_a_paused_eMuwarez(isolated_db, monkeypatch):
    monkeypatch.setattr(cli_config, "emu_api_key", lambda: "la-del-cli")
    connection = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(connection)
    assert requests._resolve_emu_api_key(connection) == "la-del-cli"
    set_paused(connection, trackers.EMU, True)
    assert requests._resolve_emu_api_key(connection) is None
    connection.close()


def test_the_diagnosis_does_not_ask_for_the_key_of_a_paused_tracker(conn):
    set_setting(conn, "tmdb.api_key", "clave-tmdb")
    for tracker in (trackers.EMU, NOBS):
        set_paused(conn, tracker, True)
    conn.commit()
    assert check_required_secrets()["status"] == "ok"


def _put(client, headers, **body):
    return client.put("/api/settings", headers=headers, json=body)


def test_the_settings_api_pauses_resumes_and_forgets_the_pause_with_the_key(client, auth_headers):
    with connect(_db_path()) as connection:
        set_setting(connection, "nobs.api_key", "clave-nobs")
        connection.commit()
    assert client.get("/api/settings", headers=auth_headers).json()["paused_trackers"] == []
    saved = _put(client, auth_headers, tracker_paused={"nobs": True, "mnv": True})
    assert saved.status_code == 200
    assert saved.json()["paused_trackers"] == ["nobs"]  # Milnueve has no key: nothing to pause
    assert next(t for t in saved.json()["other_trackers"] if t["id"] == "nobs")["configured"] is True
    # Saving something else leaves it as it is.
    assert _put(client, auth_headers, tmdb_watch_region="ES").json()["paused_trackers"] == ["nobs"]
    assert client.get("/api/upload/trackers", headers=auth_headers).json() == []

    _put(client, auth_headers, clear=["nobs_api_key"])
    with connect(_db_path()) as connection:
        assert not is_paused(connection, NOBS)
        set_setting(connection, "nobs.api_key", "otra")
        connection.commit()
    assert [t["id"] for t in client.get("/api/upload/trackers", headers=auth_headers).json()] == ["nobs"]

    assert _put(client, auth_headers, tracker_paused={"nobs": True}).json()["paused_trackers"] == ["nobs"]
    assert _put(client, auth_headers, tracker_paused={"nobs": False}).json()["paused_trackers"] == []
    # A tab opened before that pause sends only its own switch: it doesn't resume the other one.
    _put(client, auth_headers, tracker_paused={"nobs": True})
    with connect(_db_path()) as connection:
        set_setting(connection, "mnv.api_key", "clave-mnv")
        connection.commit()
    assert _put(client, auth_headers, tracker_paused={"mnv": True}).json()["paused_trackers"] == ["nobs", "mnv"]
    refused = _put(client, auth_headers, tracker_paused={"nope": True})
    assert refused.status_code == 422 and "nope" in refused.json()["detail"]


# What pausing must not lose, and the ways an upload could still reach a paused tracker.

def test_syncing_requests_keeps_those_of_a_paused_tracker(conn, monkeypatch):
    from emuwarez_uploadrr.services import emu_catalog
    from emuwarez_uploadrr.database import get_state, set_state
    monkeypatch.setattr(requests, "_leer_peticiones_de", lambda *_a: (0, 0))
    monkeypatch.setattr(requests, "rellenar_posters", lambda *_a: None)
    complete = emu_catalog._clave(requests.SYNC_COMPLETA_KEY, NOBS)
    conn.execute("INSERT INTO request_items (tracker, emu_id, title) VALUES ('nobs', '7', 'Peli')")
    set_state(conn, complete, "1")
    set_paused(conn, NOBS, True)
    conn.commit()
    requests._importar_peticiones(conn)
    assert conn.execute("SELECT COUNT(*) FROM request_items WHERE tracker = 'nobs'").fetchone()[0] == 1
    assert get_state(conn, complete) == "1"
    # Without its key they go, paused or not: that is what removing it means.
    set_paused(conn, NOBS, False)
    set_setting(conn, NOBS.clave("api_key"), "")
    conn.commit()
    requests._importar_peticiones(conn)
    assert conn.execute("SELECT COUNT(*) FROM request_items WHERE tracker = 'nobs'").fetchone()[0] == 0
    assert get_state(conn, complete) == ""


def test_the_requests_to_make_keep_the_paused_tracker_chosen(conn):
    from emuwarez_uploadrr.services import auto_requests
    chosen = auto_requests.save_config(conn, {"tracker": "nobs", "resolution": "1080p"})
    set_paused(conn, NOBS, True)
    conn.commit()
    assert auto_requests.save_config(conn, {"days": 30}) == {**chosen, "days": 30}
    assert auto_requests.find_candidates(conn)["blocked"] == "paused"
    assert {o["id"] for o in auto_requests.options(conn)} == {"emu", "nobs"}
    # Another one can be chosen meanwhile; then the paused one is no longer an option.
    assert auto_requests.save_config(conn, {"tracker": "emu"})["tracker"] == "emu"
    assert [o["id"] for o in auto_requests.options(conn)] == ["emu"]
    with pytest.raises(auto_requests.ConfigError):
        auto_requests.save_config(conn, {"tracker": "nobs"})


def test_a_paused_tracker_gives_no_request_notices_until_resumed(conn):
    conn.execute("INSERT INTO request_items (id, tracker, emu_id, title, readiness_status, aviso_pendiente) "
                 "VALUES (1, 'nobs', '7', 'Peli', 'ready_to_upload', 1)")
    conn.execute("INSERT INTO library_items (id, item_type, title, local_status) VALUES (5, 'movie', 'Peli', 'Disponible')")
    conn.execute("INSERT INTO request_matches (request_item_id, library_item_id, status) VALUES (1, 5, 'Compatible')")
    set_paused(conn, NOBS, True)
    conn.commit()

    def notices():
        requests._avisar_peticiones_nuevas_listas(conn)
        return conn.execute("SELECT COUNT(*) FROM notifications WHERE event_type = 'request_new_ready'").fetchone()[0]

    assert requests._compatible_request_ids(conn) == set() and notices() == 0
    set_paused(conn, NOBS, False)
    conn.commit()
    assert requests._compatible_request_ids(conn) == {1} and notices() == 1


def _fillable_request(conn, readiness="ready_to_upload"):
    conn.execute("INSERT INTO request_items (id, tracker, emu_id, title, readiness_status) "
                 "VALUES (1, 'nobs', '7', 'Peli', ?)", (readiness,))
    conn.execute("INSERT INTO library_items (id, item_type, title, local_status) VALUES (5, 'movie', 'Peli', 'Disponible')")
    conn.execute("INSERT INTO request_matches (request_item_id, library_item_id, status) VALUES (1, 5, 'Compatible')")


def _notices(conn):
    return [r[0] for r in conn.execute("SELECT event_type FROM notifications ORDER BY id")]


@pytest.mark.parametrize("readiness", sorted(READY_STATUSES))
def test_a_match_found_during_the_pause_is_announced_once_resumed(conn, monkeypatch, readiness):
    """The library brings, during the pause, what a request of the paused tracker asks for."""
    conn.execute("INSERT INTO request_items (id, tracker, emu_id, title) VALUES (9, 'emu', '1', 'Otra')")
    set_paused(conn, NOBS, True)
    conn.commit()
    monkeypatch.setattr(requests, "_preparar_peticiones", lambda _c: 0)

    def match(c):
        before = requests._compatible_request_ids(c, with_paused=True)
        if not before:
            _fillable_request(c, readiness)
            c.commit()
        return 1, before

    monkeypatch.setattr(requests, "_cruzar_todas", match)
    requests.volver_a_cruzar_tras_la_biblioteca(conn)
    requests._avisar_peticiones_nuevas_listas(conn)
    assert _notices(conn) == []
    set_paused(conn, NOBS, False)
    conn.commit()
    for _ in range(2):   # once, and not as a new match too
        requests.volver_a_cruzar_tras_la_biblioteca(conn)
        requests._avisar_peticiones_nuevas_listas(conn)
    assert _notices(conn) == ["request_match_found"]


def test_two_syncs_at_once_announce_a_kept_match_only_once(conn, isolated_db, monkeypatch):
    """The requests sync and a library sync both reach the kept matches after a resume."""
    import threading
    _fillable_request(conn)
    requests.set_json_state(conn, requests.MATCHES_ON_HOLD_KEY, [1])
    conn.commit()
    read = requests.get_json_state
    both = threading.Barrier(2)

    def read_together(c, key):
        value = read(c, key)
        try:
            both.wait(timeout=0.5)   # without the lock both have read the same list here
        except threading.BrokenBarrierError:
            pass
        return value

    monkeypatch.setattr(requests, "get_json_state", read_together)

    def notify():
        own = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            requests._notify_new_compatible_matches(own, set())
        finally:
            own.close()

    threads = [threading.Thread(target=notify) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert _notices(conn) == ["request_match_found"]


def test_the_match_notice_goes_out_with_the_database_busy(conn, monkeypatch):
    """Nothing is paused and nothing was kept: no write comes before the notice."""
    _fillable_request(conn)
    conn.commit()
    monkeypatch.setattr(requests, "set_json_state", lambda *_a: pytest.fail("wrote with nothing on hold"))
    requests._notify_new_compatible_matches(conn, {1})
    requests._notify_new_compatible_matches(conn, set())
    assert _notices(conn) == ["request_match_found"]


def test_the_panel_does_not_recommend_a_paused_trackers_request(conn):
    from emuwarez_uploadrr.services.library import panel
    _fillable_request(conn)
    conn.commit()

    def recommended():
        return [r.get("rec_request_id") for r in panel.get_dashboard_recommendations(conn) if r.get("rec_group") == 1]

    assert recommended() == [1]
    set_paused(conn, NOBS, True)
    conn.commit()
    assert recommended() == []


def test_a_pause_left_without_a_key_asks_for_the_key(conn):
    """A backup restored without keys keeps the switch, which Configuración shows only with a key."""
    set_paused(conn, NOBS, True)
    set_setting(conn, NOBS.clave("api_key"), "")
    conn.commit()
    assert "Falta la clave" in trackers.motivo_para_no_subir(conn, "nobs")


def test_a_pause_left_without_a_key_does_not_hold_the_requests_to_make(conn):
    from emuwarez_uploadrr.services import auto_requests
    auto_requests.save_config(conn, {"tracker": "nobs"})
    set_paused(conn, NOBS, True)
    set_setting(conn, NOBS.clave("api_key"), "")
    conn.commit()
    assert auto_requests.read_config(conn)["tracker"] == "emu"
    assert [o["id"] for o in auto_requests.options(conn)] == ["emu"]


def test_the_digest_keeps_a_paused_trackers_requests_for_later(conn, monkeypatch):
    from emuwarez_uploadrr.services import notification_center, request_digest
    sent = []
    monkeypatch.setattr(request_digest, "resumen_activo", lambda _c: True)
    monkeypatch.setattr(notification_center, "send_outside", lambda _c, _e, text: sent.append(text) or (1, 1))
    _fillable_request(conn)
    request_digest.apuntar(conn, [1])
    set_paused(conn, NOBS, True)
    conn.commit()
    with monkeypatch.context() as busy:   # they never leave the list: a second write could fail and lose them
        busy.setattr(request_digest, "apuntar", lambda *_a: None)
        request_digest.enviar_resumen(conn)
    assert not sent and request_digest._pendientes(conn) == [1]
    set_paused(conn, NOBS, False)
    conn.commit()
    request_digest.enviar_resumen(conn)
    assert len(sent) == 1 and "Peli" in sent[0] and request_digest._pendientes(conn) == []


def test_a_tracker_paused_while_others_are_read_is_not_called(conn, monkeypatch):
    read = []

    def leer(c, tracker, _key):
        read.append(tracker.id)
        set_paused(c, NOBS, True)
        return 0, 0

    monkeypatch.setattr(requests, "_leer_peticiones_de", leer)
    monkeypatch.setattr(requests, "rellenar_posters", lambda *_a: None)
    requests._importar_peticiones(conn)
    assert read == ["emu"]


def test_a_new_key_does_not_start_paused_by_a_restored_backup(client, auth_headers, monkeypatch):
    """A backup without keys keeps the switch: the key typed after restoring it works at once."""
    with connect(_db_path()) as connection:
        set_paused(connection, NOBS, True)
        connection.commit()
    saved = _put(client, auth_headers, tracker_api_keys={"nobs": "nueva"}, tracker_paused={"nobs": True})
    assert saved.status_code == 200 and saved.json()["paused_trackers"] == []

    from emuwarez_uploadrr.web.services import setup_service
    monkeypatch.setattr(integration_tests, "test_emuwarez_connection", lambda **_k: {"ok": True})
    with connect(_db_path()) as connection:
        set_paused(connection, trackers.EMU, True)
        setup_service.setup_emu(connection, "clave")
        assert not is_paused(connection, trackers.EMU)
        set_paused(connection, trackers.EMU, True)   # one that had its key: only Configuración resumes it
        setup_service.setup_emu(connection, "otra")
        assert is_paused(connection, trackers.EMU) and saved_tracker_key(connection, trackers.EMU) == "otra"
