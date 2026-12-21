"""Fewer calls to the trackers' API: a catalog too big is not walked, a rejected key is not retried by long walks, and
«Forzar» or a 429 don't let a requests sync run again at once."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_state, init_db, set_state
from emuwarez_uploadrr.integrations import cliente_unit3d, emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import emu_profile
from emuwarez_uploadrr.services import requests as reqs
from emuwarez_uploadrr.services.settings import set_setting

CLAVE = "clave-de-prueba"


def _pagina(meta):
    return {"data": [{"id": 9999 - i} for i in range(100)], "meta": meta}


# --- A catalog bigger than max_pages ---------------------------------------------------------------------

@pytest.mark.parametrize("meta", [{"last_page": 501}, {"total": 50_001}])
def test_a_full_walk_that_cannot_end_stops_at_the_first_page(monkeypatch, meta):
    pedidas = []
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: pedidas.append(url) or _pagina(meta))
    with pytest.raises(IntegrationError, match="500"):
        emu.emu_fetch_all_torrents(CLAVE, max_pages=500)
    assert len(pedidas) == 1


def test_a_last_page_within_the_limit_does_not_hide_a_total_beyond_it(monkeypatch):
    pedidas = []
    meta = {"last_page": 3, "total": 50_001}  # they disagree: either one saying «too many» stops it
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: pedidas.append(url) or _pagina(meta))
    with pytest.raises(IntegrationError, match="500"):
        emu.emu_fetch_all_torrents(CLAVE, max_pages=500)
    assert len(pedidas) == 1


def test_a_walk_that_fits_or_an_incremental_one_goes_on(monkeypatch):
    paginas = iter([_pagina({"last_page": 2}), {"data": [{"id": 1}], "meta": {"last_page": 2}}])
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: next(paginas))
    assert len(emu.emu_fetch_all_torrents(CLAVE, max_pages=2)) == 101
    # Incremental: it stops at the first known id, however big the catalog is.
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: _pagina({"last_page": 900}))
    assert len(emu.emu_fetch_all_torrents(CLAVE, max_pages=500, stop_after_id=9990)) == 9


# --- A rejected key --------------------------------------------------------------------------------------

def _rechaza(pedidas):
    def falso(method, url, **kw):
        pedidas.append(url)
        raise IntegrationError("HTTP 401", status=401, tipo_respuesta=cliente_unit3d.JSON)
    return falso


def test_a_rejected_key_stops_long_walks_until_a_call_works(monkeypatch):
    pedidas = []
    monkeypatch.setattr(emu, "request_json", _rechaza(pedidas))
    with pytest.raises(IntegrationError):
        emu.emu_get_user(CLAVE)
    assert len(pedidas) == 2  # Bearer, then ?api_token=
    assert emu.clave_rechazada(CLAVE) and not emu.clave_rechazada(CLAVE, "NOBS") and not emu.clave_rechazada("otra")

    with pytest.raises(IntegrationError, match="no se vuelve a probar"):
        emu.emu_fetch_all_torrents(CLAVE)
    with pytest.raises(IntegrationError, match="no se vuelve a probar"):
        emu.emu_fetch_all_pages(CLAVE)
    assert len(pedidas) == 2  # neither walk asked the tracker

    # An interactive call (the connection test, «Actualizar») still asks, and a good answer lifts it.
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"username": "yo"})
    assert emu.emu_get_user(CLAVE)["username"] == "yo"
    assert not emu.clave_rechazada(CLAVE)


def test_a_200_that_is_not_the_api_does_not_lift_a_rejection(monkeypatch):
    class Pagina:  # what the connection test's sender returns: the raw response
        headers = {"content-type": "text/html"}
        content = b"<html>Mantenimiento</html>"

    emu._anotar_rechazo(CLAVE, "EMU", True)
    emu.cliente(CLAVE, enviar=lambda *a, **k: Pagina()).pedir("GET", "/api/torrents/filter", {"perPage": 1})
    assert emu.clave_rechazada(CLAVE)
    Pagina.content, Pagina.headers = b'{"data": []}', {"content-type": "application/json"}
    emu.cliente(CLAVE, enviar=lambda *a, **k: Pagina()).pedir("GET", "/api/torrents/filter", {"perPage": 1})
    assert not emu.clave_rechazada(CLAVE)


def test_an_empty_200_does_not_lift_a_rejection(monkeypatch):
    emu._anotar_rechazo(CLAVE, "EMU", True)
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {})  # what an empty body becomes
    with pytest.raises(Exception):
        emu.emu_get_user(CLAVE)
    assert emu.clave_rechazada(CLAVE)
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"username": "yo"})
    emu.emu_get_user(CLAVE)
    assert not emu.clave_rechazada(CLAVE)


def test_a_401_only_to_the_header_or_from_a_proxy_is_not_a_rejected_key(monkeypatch):
    def solo_cabecera(method, url, **kw):
        if "api_token" not in url:
            raise IntegrationError("HTTP 401", status=401, tipo_respuesta=cliente_unit3d.JSON)
        return {"username": "yo"}

    monkeypatch.setattr(emu, "request_json", solo_cabecera)
    emu.emu_get_user(CLAVE)
    assert not emu.clave_rechazada(CLAVE)

    def proxy(method, url, **kw):
        raise IntegrationError("HTTP 401", status=401, tipo_respuesta=cliente_unit3d.OTRA)

    monkeypatch.setattr(emu, "request_json", proxy)
    with pytest.raises(IntegrationError):
        emu.emu_get_user(CLAVE)
    assert not emu.clave_rechazada(CLAVE)


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    set_setting(c, "emu.api_key", CLAVE)
    c.commit()
    yield c
    c.close()


def test_the_hourly_profile_read_skips_a_rejected_key_and_actualizar_tries_it(conn, monkeypatch):
    leidas = []

    def rechaza(*a, **k):
        leidas.append((a, k))
        raise IntegrationError("HTTP 401", status=401)

    monkeypatch.setattr(emu_profile, "emu_get_user", rechaza)
    emu._anotar_rechazo(CLAVE, "EMU", True)
    emu_profile.get_profile(conn)  # rejected in some other call: read once, so that the profile says it too
    assert len(leidas) == 1
    guardado = {**json.loads(get_state(conn, "emu.perfil")), "intento_at": _hace(60 * 24)}
    set_state(conn, "emu.perfil", json.dumps(guardado))
    conn.commit()
    emu_profile.get_profile(conn)
    assert len(leidas) == 1
    emu_profile.get_profile(conn, refresh=True)
    assert len(leidas) == 2 and leidas[1][0][0] == CLAVE and leidas[1][1]["tracker"] == "EMU"  # the rejected key itself


# --- Requests sync: «Forzar» and a 429 -------------------------------------------------------------------

def _hace(minutos):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutos)).isoformat()


def test_forzar_still_waits_a_quarter_of_an_hour(conn):
    set_state(conn, reqs.SYNC_STATE_KEY, _hace(5))
    conn.commit()
    resultado = reqs.start_requests_sync_background(force=True)
    assert resultado["status"] == "throttled"
    assert 500 < resultado["wait_seconds"] <= reqs.MIN_FORCED_SYNC_SECONDS - 5 * 60


def test_after_a_429_the_hour_is_not_given_back(conn, monkeypatch):
    def lento(*a, **k):
        raise IntegrationError("HTTP 429", status=429)

    monkeypatch.setattr(reqs.emu, "emu_fetch_all_pages", lento)
    with pytest.raises(IntegrationError):
        reqs.sync_emu_requests(conn, force=True)
    assert get_state(conn, reqs.SYNC_STATE_KEY)  # still marked: the next sync waits its hour
    assert reqs.can_sync_requests(conn)[0] is False


def test_another_failure_still_gives_the_hour_back(conn, monkeypatch):
    def roto(*a, **k):
        raise IntegrationError("HTTP 500", status=500)

    monkeypatch.setattr(reqs.emu, "emu_fetch_all_pages", roto)
    with pytest.raises(IntegrationError):
        reqs.sync_emu_requests(conn, force=True)
    assert reqs.can_sync_requests(conn)[0] is True
