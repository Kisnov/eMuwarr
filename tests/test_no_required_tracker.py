"""No tracker is required: each one is read and offered only while its key is set, eMuwarez included, and an installation
with only another tracker's key works without eMuwarez's."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, get_setting_canonical, init_db
from emuwarez_uploadrr.services import (
    auto_requests, cli_config, emu_profile, intake_folder, my_torrents, requests, trackers,
)
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.web.runtime import _db_path


@pytest.fixture
def conn(isolated_db):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    yield c
    c.close()


def _key(conn, tracker_id, value="clave"):
    set_setting(conn, f"{tracker_id}.api_key", value)
    conn.commit()


@pytest.mark.parametrize("keys, targets", [
    ((), []),
    (("emu",), ["emu"]),  # as always
    (("nobs",), ["nobs"]),
    (("nobs", "emu"), ["emu", "nobs"]),
])
def test_only_trackers_with_a_key_are_read_and_offered(conn, keys, targets):
    for key in keys:
        _key(conn, key)
    assert [t.id for t in trackers.with_key(conn)] == targets
    assert [t.id for t in trackers.para_subir(conn)] == targets
    for tracker_id in ("emu", "nobs"):
        reason = trackers.motivo_para_no_subir(conn, tracker_id)
        assert (reason is None) == (tracker_id in targets)


def test_without_its_key_eMuwarez_says_which_one_is_missing(conn):
    assert trackers.motivo_para_no_subir(conn, "emu") == "Falta la clave de API de eMuwarez: ponla en Configuración."


def test_new_choices_start_with_a_tracker_that_can_be_used(conn):
    """eMuwarez while it has a key (or nobody does); otherwise the first tracker that has one."""
    def chosen():
        return auto_requests.read_config(conn)["tracker"], intake_folder.get_rules(conn, 1)["trackers"]
    assert chosen() == ("emu", ["emu"])
    _key(conn, "nobs")
    assert chosen() == ("nobs", ["nobs"])
    _key(conn, "emu")
    assert chosen() == ("emu", ["emu"])


def test_automatic_requests_leave_out_a_tracker_without_a_requests_api(conn):
    _key(conn, "oe")  # its requests can't be read: choosing it would ask to sync them forever
    _key(conn, "rf")
    assert auto_requests.read_config(conn)["tracker"] == "rf"
    assert [o["id"] for o in auto_requests.options(conn)] == ["rf"]
    with pytest.raises(auto_requests.ConfigError):
        auto_requests.save_config(conn, {"tracker": "oe"})


def test_automatic_requests_still_go_to_eMuwarez_with_only_the_old_cli_key(conn, monkeypatch):
    """Its requests are read with that key, so it can be chosen and the other settings saved."""
    monkeypatch.setattr(cli_config, "emu_api_key", lambda: "clave-del-cli")
    assert [o["id"] for o in auto_requests.options(conn)] == ["emu"]
    assert auto_requests.save_config(conn, {"days": 3})["days"] == 3
    set_setting(conn, "emu.api_key", "")  # removed in Configuración: no longer
    assert auto_requests.options(conn) == []


def test_automatic_requests_go_back_to_the_chosen_tracker_when_its_key_returns(conn):
    _key(conn, "emu")
    _key(conn, "nobs")
    auto_requests.save_config(conn, {"tracker": "emu"})
    _key(conn, "emu", "")
    assert auto_requests.save_config(conn, {"days": 3})["tracker"] == "nobs"  # meanwhile, the one that has a key
    _key(conn, "emu")
    config = auto_requests.read_config(conn)
    assert (config["tracker"], config["days"]) == ("emu", 3)


def test_automatic_requests_set_up_on_the_only_tracker_stay_there_when_eMuwarez_gets_a_key(conn):
    _key(conn, "nobs")
    auto_requests.save_config(conn, {"days": 3})  # the only one in the list: there is nothing to choose
    _key(conn, "emu")
    assert auto_requests.read_config(conn)["tracker"] == "nobs"


def test_an_intake_folder_keeps_the_trackers_it_was_saved_with(conn):
    set_setting(conn, intake_folder._key(1), '{"trackers": ["emu"]}')
    _key(conn, "nobs")
    assert intake_folder.get_rules(conn, 1)["trackers"] == ["emu"]


def test_with_only_another_tracker_its_account_and_uploads_are_read(conn, monkeypatch):
    asked = []

    def user(api_key, base_url=None, **kw):
        asked.append(("cuenta", kw["tracker"]))
        return {"username": "yo", "group": "User", "ratio": "2.0"}

    def uploads(api_key, base_url=None, **kw):
        asked.append(("subidas", kw["tracker"]))
        return []
    monkeypatch.setattr(emu_profile, "emu_get_user", user)
    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", uploads)
    _key(conn, "nobs")

    profile = emu_profile.profiles(conn)
    assert (profile["configured"], profile["error"], [p["username"] for p in profile["otros"]]) == (False, None, ["yo"])
    assert my_torrents.sync(conn)[0] == "completed"
    assert asked == [("cuenta", "NOBS"), ("subidas", "NOBS")]


def test_the_eMuwarez_key_can_be_removed(client, auth_headers, monkeypatch):
    """«Quitar la clave» leaves nothing behind: neither the old underscore setting nor the old CLI's config may bring
    the key back, and its account is no longer shown."""
    monkeypatch.setattr(cli_config, "emu_api_key", lambda: "clave-del-cli")
    with connect(_db_path()) as conn:
        assert requests._resolve_emu_api_key(conn) == "clave-del-cli"  # never set in the app: the CLI's still counts
        set_setting(conn, "emu_api_key", "clave-vieja")
        set_setting(conn, "emu.api_key", "clave")
        set_setting(conn, "emu.username", "yo")
        conn.commit()

    r = client.put("/api/settings", json={"clear": ["emu_api_key"]}, headers=auth_headers)

    assert r.status_code == 200, r.text
    assert (r.json()["emu_api_key_configured"], r.json()["emu_username"]) == (False, "yo")
    with connect(_db_path()) as conn:
        assert not get_setting_canonical(conn, "emu.api_key")
        assert requests._resolve_emu_api_key(conn) is None
        assert trackers.with_key(conn) == []
        assert emu_profile.profiles(conn, cached_only=True)["username"] is None


def test_an_upload_without_the_key_is_refused_before_it_is_queued(client, auth_headers):
    r = client.post("/api/library/1/upload/queue", json={}, headers=auth_headers)
    assert r.status_code == 422
    assert r.json()["detail"] == "Falta la clave de API de eMuwarez: ponla en Configuración."


def test_an_intake_folder_names_a_chosen_tracker_without_key(monkeypatch):
    from emuwarez_uploadrr.web.api import instances

    monkeypatch.setattr("emuwarez_uploadrr.services.trackers.para_subir", lambda conn: [trackers.TRACKERS["nobs"]])
    rules = {"trackers": ["emu"]}
    offered = instances._intake_response(None, rules).available_trackers
    assert [(t.id, t.name) for t in offered] == [("nobs", "N.O.B.S"), ("emu", "eMuwarez")]
