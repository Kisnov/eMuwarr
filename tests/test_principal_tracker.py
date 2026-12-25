"""The principal tracker (`trackers.principal`): the one a choice starts with and the first of every list. Without a
choice, or while the chosen one can't be used, the first one that can: an installation that never chose sees no change."""
from __future__ import annotations

import pytest

from emuwarr.database import connect
from emuwarr.services import auto_requests, emu_catalog, intake_folder, requests, trackers
from emuwarr.services.settings import get_setting_raw, set_paused, set_setting
from emuwarr.web.runtime import _db_path


@pytest.fixture
def three(conn):
    for tracker_id in ("emu", "nobs", "mnv"):
        set_setting(conn, f"{tracker_id}.api_key", "clave")
    conn.commit()
    return conn


def _choose(conn, tracker_id):
    set_setting(conn, "trackers.principal", tracker_id)
    conn.commit()


def _ids(rows):
    return [t.id for t in rows]


def test_without_a_choice_the_order_and_the_principal_are_the_ones_of_always(three):
    assert _ids(trackers.with_key(three)) == ["emu", "nobs", "mnv"]
    assert trackers.principal(three) is trackers.EMU


def test_the_chosen_one_goes_first_and_the_rest_keep_their_order(three):
    _choose(three, "mnv")
    assert trackers.principal(three).id == "mnv"
    assert _ids(trackers.with_key(three)) == _ids(trackers.para_subir(three)) == ["mnv", "emu", "nobs"]
    assert [t.id for t, _key in requests.trackers_to_read(three)] == ["mnv", "emu", "nobs"]
    assert intake_folder.get_rules(three, 1)["trackers"] == ["mnv"]


def test_a_key_removed_while_the_list_is_made_never_goes_out_empty(conn, monkeypatch):
    monkeypatch.setattr(trackers, "tiene_clave", lambda conn, tracker: True)
    assert requests.trackers_to_read(conn) == []


@pytest.mark.parametrize("lose", ["pause", "key", "close"])
def test_while_it_cannot_be_used_the_first_that_can_takes_its_place_and_the_choice_stays(three, monkeypatch, lose):
    _choose(three, "mnv")
    if lose == "pause":
        set_paused(three, trackers.TRACKERS["mnv"], True)
    elif lose == "key":
        set_setting(three, "mnv.api_key", "")
    else:
        from dataclasses import replace
        monkeypatch.setitem(trackers.TRACKERS, "mnv", replace(trackers.TRACKERS["mnv"], closed=True))
    assert trackers.principal(three) is trackers.EMU
    assert get_setting_raw(three, "trackers.principal") == "mnv"


def test_a_saved_id_that_no_longer_exists_is_no_choice(three):
    _choose(three, "desaparecido")
    assert trackers.principal(three) is trackers.EMU


def test_with_no_key_at_all_it_is_eMuwarez_which_says_what_is_missing(conn):
    _choose(conn, "mnv")
    assert trackers.principal(conn) is trackers.EMU


def test_automatic_requests_already_set_up_keep_their_tracker(three):
    auto_requests.save_config(three, {"tracker": "nobs"})
    _choose(three, "mnv")
    assert auto_requests.read_config(three)["tracker"] == "nobs"


def test_automatic_requests_never_set_up_start_with_the_principal(three):
    _choose(three, "mnv")
    assert auto_requests.read_config(three)["tracker"] == "mnv"


def test_automatic_requests_without_a_choice_still_say_that_eMuwarez_is_paused(three):
    set_paused(three, trackers.EMU, True)
    assert auto_requests.read_config(three)["tracker"] == "emu"


def test_a_film_eMuwarez_does_not_accept_never_goes_to_it_with_another_principals_checks(api, tmp_path):
    client, headers, conn = api
    assert _put(api, principal_tracker="mnv").status_code == 200
    film = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    film.write_bytes(b"x")
    item = conn.execute(
        "INSERT INTO library_items (item_type, title, tmdb_id, local_status, request_status, nomenclature_status, path,"
        " resolution, audio_languages, updated_at) VALUES ('movie', 'Peli', 603, 'Disponible', 'Sin petición', 'N/A', ?,"
        " '1080p', 'eng', CURRENT_TIMESTAMP)", (str(film),)).lastrowid
    conn.commit()
    r = client.post(f"/api/library/{item}/upload/queue", headers=headers,
                    json={"tracker": "emu", "checks": {"ready": True, "checks": []}}).json()
    assert r["status"] == "blocked" and "castellano" in r["errors"][0]
    assert conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_the_catalog_is_read_starting_with_the_principal(three, monkeypatch):
    import threading
    import time
    read = []
    monkeypatch.setattr(emu_catalog, "sync_emu_catalog",
                        lambda conn, *, tracker, **k: read.append(tracker.id) or {"torrents": 0})
    _choose(three, "mnv")
    emu_catalog.start_emu_sync_background(force=True)
    limit = time.monotonic() + 10
    while emu_catalog.get_sync_progress()["active"] and time.monotonic() < limit:
        threading.Event().wait(0.02)
    assert read == ["mnv", "emu", "nobs"]


def test_the_accounts_say_which_one_is_the_principals(three):
    from emuwarr.services.emu_profile import profiles
    assert profiles(three, cached_only=True)["principal"] == "emu"
    _choose(three, "mnv")
    answer = profiles(three, cached_only=True)
    assert answer["principal"] == "mnv" and "mnv" in [p["tracker"] for p in answer["otros"]]


# --- the API ---

@pytest.fixture
def api(client, auth_headers):
    conn = connect(_db_path())
    for tracker_id in ("emu", "mnv"):
        set_setting(conn, f"{tracker_id}.api_key", "clave")
    conn.commit()
    yield client, auth_headers, conn
    conn.close()


def _put(api, **body):
    client, headers, _conn = api
    return client.put("/api/settings", json=body, headers=headers)


def test_settings_say_the_chosen_one_and_the_one_in_use(api):
    client, headers, _conn = api
    before = client.get("/api/settings", headers=headers).json()
    assert (before["principal_tracker"], before["principal_in_use"]) == ("", "emu")
    after = _put(api, principal_tracker="mnv").json()
    assert (after["principal_tracker"], after["principal_in_use"]) == ("mnv", "mnv")
    paused = _put(api, principal_tracker="mnv", tracker_paused={"mnv": True}).json()
    assert (paused["principal_tracker"], paused["principal_in_use"]) == ("mnv", "emu")
    assert [t["id"] for t in client.get("/api/upload/trackers", headers=headers).json()] == ["emu"]


def test_one_that_cannot_be_uploaded_to_cannot_be_chosen(api):
    no_key = _put(api, principal_tracker="nobs")
    assert no_key.status_code == 422 and "N.O.B.S" in no_key.json()["detail"]
    assert _put(api, principal_tracker="lt", tracker_api_keys={"lt": "clave"}).status_code == 422  # ids not checked
    assert _put(api, principal_tracker="inventado").status_code == 422
    assert _put(api, principal_tracker="mnv", clear=["mnv_api_key"]).status_code == 422
    assert _put(api, principal_tracker="nobs", tracker_api_keys={"nobs": "clave"}).status_code == 200


def test_the_save_that_removes_the_principals_key_is_not_refused(api):
    """The form sends the saved choice back with every save."""
    assert _put(api, principal_tracker="mnv").status_code == 200
    after = _put(api, principal_tracker="mnv", clear=["mnv_api_key"])
    assert after.status_code == 200 and after.json()["principal_in_use"] == "emu"


@pytest.fixture
def queued(monkeypatch):
    from emuwarr.services import batches, upload_queue
    sent = []
    monkeypatch.setattr(upload_queue, "queue_upload_for_item",
                        lambda item_id, **k: sent.append(k["tracker"]) or {"status": "blocked", "errors": ["x"]})
    monkeypatch.setattr(batches, "enqueue_batch", lambda conn, entries, tracker_ids, **k: sent.append(tracker_ids) or {
        "lote_id": None, "encolados": 0, "saltados": 0, "resultados": []})
    return sent


def _uploads(api, trackers_=None):
    """The three ways to upload from the browser, as an old tab sends them: without the tracker."""
    client, headers, _conn = api
    item = {"item_id": 1, "checks": {"ready": True, "checks": []}}
    several = {"trackers": trackers_} if trackers_ else {}
    return [client.post("/api/library/1/upload/queue", headers=headers,
                        json={"tracker": trackers_[0]} if trackers_ else {}),
            client.post("/api/uploads/lote", headers=headers, json={"elementos": [item], **several}),
            client.post("/api/uploads/tanda", headers=headers, json={"elementos": [item], **several})]


def test_an_upload_that_names_no_tracker_goes_to_eMuwarez_while_it_is_the_principal(api, queued):
    assert [r.status_code for r in _uploads(api)] == [200, 200, 200]
    assert queued == ["emu", ["emu"], ["emu"]]


def test_an_upload_that_names_no_tracker_never_goes_to_another_principal(api, queued):
    """A tab from before the update left out eMuwarez: sending that upload to the new principal would publish it on a
    tracker its user didn't choose."""
    assert _put(api, principal_tracker="mnv").status_code == 200
    answers = _uploads(api)
    assert [r.status_code for r in answers] == [422, 422, 422]
    assert all("Recarga la página" in r.json()["detail"] for r in answers)
    # Paused, eMuwarez takes its place, but what that tab checked may still have been the other's.
    assert _put(api, tracker_paused={"mnv": True}).json()["principal_in_use"] == "emu"
    assert [r.status_code for r in _uploads(api)] == [422, 422, 422]
    assert queued == []


def test_an_upload_goes_where_it_says_whatever_the_principal_is(api, queued):
    assert _put(api, principal_tracker="mnv").status_code == 200
    assert [r.status_code for r in _uploads(api, ["emu"])] == [200, 200, 200]
    assert queued == ["emu", ["emu"], ["emu"]]


def test_the_checks_and_the_pack_plan_without_a_tracker_are_never_another_ones(api, monkeypatch):
    """That same tab would show the new principal's verdict as eMuwarez's."""
    from emuwarr.services import upload_checks
    from emuwarr.web.api import season_pack
    client, headers, _conn = api
    asked = []
    monkeypatch.setattr(upload_checks, "run_upload_checks",
                        lambda conn, item_id, **k: asked.append(k.get("tracker", "emu")) or {"ready": True, "checks": []})

    def plan(season_id, **k):
        asked.append(k.get("tracker", "emu"))
        return {"status": "blocked", "errors": [season_pack.t("Temporada no encontrada.")]}
    monkeypatch.setattr(season_pack, "build_season_pack_plan", plan)

    def both(query=""):
        return [client.post(f"/api/library/1/upload/checks{query}", headers=headers).status_code,
                client.get(f"/api/library/season/1/pack-preview{query}", headers=headers).status_code]
    both()
    assert asked == ["emu", "emu"]
    assert _put(api, principal_tracker="mnv").status_code == 200
    assert both() == [422, 422] and asked == ["emu", "emu"]
    both("?tracker=emu")
    both("?tracker=mnv")
    assert asked[2:] == ["emu", "emu", "mnv", "mnv"]
