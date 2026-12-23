"""A service's base URL has no query or fragment: the API path is appended to it, and after a «?» or a «#» it would no
longer be a path. Checked when it is saved and when it is tested, before any request goes out."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.integrations import http_cliente
from emuwarez_uploadrr.integrations.arr_base import ArrClientError, join_api_path
from emuwarez_uploadrr.integrations.base import ERROR_URL_CON_PARAMETROS, has_query_or_fragment
from emuwarez_uploadrr.services.settings import get_setting_canonical, set_setting_canonical

MALAS = ["http://servicio:7878/#", "http://servicio:7878/#/ruta", "http://servicio:7878?x=1", "http://servicio/base?"]


@pytest.fixture
def conn(isolated_db):
    conn = connect()
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def no_requests(monkeypatch):
    calls: list = []
    monkeypatch.setattr(http_cliente, "pedir", lambda *a, **k: calls.append(a))
    yield calls
    assert calls == []


@pytest.mark.parametrize("url, expected", [
    *((mala, True) for mala in MALAS), ("servicio:7878#", True),
    ("http://servicio:7878/base", False), ("servicio:7878", False), ("", False), (None, False),
])
def test_has_query_or_fragment(url, expected):
    assert has_query_or_fragment(url) is expected


@pytest.mark.parametrize("mala", MALAS)
def test_an_arr_path_is_never_appended_after_them(mala):
    with pytest.raises(ArrClientError, match="fragmento"):
        join_api_path(mala, "system/status")


@pytest.mark.parametrize("mala", MALAS)
def test_testing_a_connection_refuses_it(client, auth_headers, no_requests, mala):
    arr = client.post("/api/integrations/test/arr", headers=auth_headers,
                      json={"kind": "radarr", "base_url": mala, "api_key": "k"}).json()
    qbit = client.post("/api/integrations/test/qbit", headers=auth_headers,
                       json={"url": mala, "username": "u", "password": "p"}).json()
    qui = client.post("/api/integrations/test/qbit", headers=auth_headers, json={"qui_proxy_url": mala}).json()
    for result in (arr, qbit, qui):
        assert (result["ok"], result["message"]) == (False, ERROR_URL_CON_PARAMETROS)


@pytest.mark.parametrize("mala", MALAS)
def test_saving_it_is_refused(client, auth_headers, conn, no_requests, mala):
    from emuwarez_uploadrr.web.services.setup_service import SetupError, setup_qbit
    for field in ("qbit_url", "qbit_qui_proxy_url"):
        resp = client.put("/api/settings", json={field: mala}, headers=auth_headers)
        assert (resp.status_code, resp.json()["detail"]) == (422, ERROR_URL_CON_PARAMETROS)
    resp = client.post("/api/instances", headers=auth_headers,
                       json={"type": "radarr", "name": "Radarr", "url": mala, "api_key": "k"})
    assert (resp.status_code, resp.json()["detail"]) == (400, ERROR_URL_CON_PARAMETROS)
    with pytest.raises(SetupError) as info:
        setup_qbit(conn, mala)
    assert str(info.value) == ERROR_URL_CON_PARAMETROS
    assert not get_setting_canonical(conn, "qbit.url") and not get_setting_canonical(conn, "qbit.qui_proxy_url")
    assert conn.execute("SELECT COUNT(*) FROM instances").fetchone()[0] == 0


def test_editing_an_instance_refuses_it_but_a_stored_one_can_still_be_edited(conn):
    from emuwarez_uploadrr.services.instances import add_instance, get_instance, update_instance
    iid = add_instance(conn, "radarr", "Radarr", "http://radarr:7878", "k")
    with pytest.raises(ValueError) as info:
        update_instance(conn, iid, url=MALAS[0])
    assert str(info.value) == ERROR_URL_CON_PARAMETROS

    conn.execute("UPDATE instances SET url = 'http://radarr:7878/#' WHERE id = ?", (iid,))
    conn.commit()
    update_instance(conn, iid, url="http://radarr:7878/#", name="Otra")
    assert get_instance(conn, iid).name == "Otra"


def test_a_stored_qbit_url_still_saves_with_the_rest_of_the_form(client, auth_headers, conn):
    """One saved by an earlier version: uploads only use its scheme, host and port, so it keeps working there."""
    set_setting_canonical(conn, "qbit.url", "http://qbit:8080/#/")
    set_setting_canonical(conn, "qbit.password", "secreta")
    conn.commit()
    resp = client.put("/api/settings", json={"qbit_url": "http://qbit:8080/#/", "qbit_tag": "nueva"}, headers=auth_headers)
    assert resp.status_code == 200
    assert get_setting_canonical(conn, "qbit.password") == "secreta"
