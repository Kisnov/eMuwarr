"""Avisos de la cuenta de eMuwarez: lo que cambia entre dos lecturas del perfil, una vez por cambio."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_json_state, init_db, set_json_state
from emuwarez_uploadrr.services import account_alerts, emu_profile
from emuwarez_uploadrr.services.account_alerts import notify_changes
from emuwarez_uploadrr.services.emu_profile import get_profile
from emuwarez_uploadrr.services.notification_center import EVENT_TYPES
from emuwarez_uploadrr.services.settings import set_setting

PERFIL = {
    "username": "Kisnov", "group": "PowerUser", "uploaded": "1.2 TiB", "downloaded": "300 GiB", "ratio": "4.1",
    "buffer": "900 GiB", "seeding": 800, "leeching": 0, "seedbonus": "12345.50", "hit_and_runs": 1,
}


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    yield c
    c.close()


def _avisos(conn):
    return [(f["event_type"], f["title"], f["body"], f["level"])
            for f in conn.execute("SELECT * FROM notifications ORDER BY id")]


def test_events_are_in_the_catalog():
    for evento in (account_alerts.EVENT_HR, account_alerts.EVENT_GROUP, account_alerts.EVENT_BUFFER,
                   account_alerts.EVENT_SEEDING):
        assert evento in EVENT_TYPES


def test_no_changes_no_alert(conn):
    notify_changes(conn, PERFIL, dict(PERFIL))
    assert _avisos(conn) == []


@pytest.mark.parametrize("antes", [None, {}, {**PERFIL, "username": "Otro", "hit_and_runs": 0}])
def test_no_previous_reading_of_same_account_no_comparison(conn, antes):
    notify_changes(conn, antes, {**PERFIL, "hit_and_runs": 5})
    assert _avisos(conn) == []


def test_a_new_hr(conn):
    notify_changes(conn, PERFIL, {**PERFIL, "hit_and_runs": 2})
    [(evento, titulo, cuerpo, nivel)] = _avisos(conn)
    assert (evento, titulo, nivel) == ("cuenta_hr_nuevo", "Tienes un H&R nuevo en eMuwarez", "warning")
    assert "Ahora tienes 2" in cuerpo


def test_several_new_hr_and_none_if_they_drop(conn):
    notify_changes(conn, PERFIL, {**PERFIL, "hit_and_runs": 4})
    notify_changes(conn, {**PERFIL, "hit_and_runs": 4}, {**PERFIL, "hit_and_runs": 0})
    assert [a[1] for a in _avisos(conn)] == ["Tienes 3 H&R nuevos en eMuwarez"]


def test_group_change(conn):
    notify_changes(conn, PERFIL, {**PERFIL, "group": "InsaneUser"})
    assert _avisos(conn) == [("cuenta_grupo_cambia", "Tu grupo en eMuwarez ha cambiado",
                              "De PowerUser a InsaneUser.", "info")]


def test_buffer_turning_negative_alerts_once(conn):
    notify_changes(conn, PERFIL, {**PERFIL, "buffer": "-1.5 GiB"})
    notify_changes(conn, {**PERFIL, "buffer": "-1.5 GiB"}, {**PERFIL, "buffer": "-3 GiB"})   # still negative
    [(evento, _, cuerpo, nivel)] = _avisos(conn)
    assert (evento, nivel) == ("cuenta_buffer_negativo", "error")
    assert "-1.5 GiB" in cuerpo


@pytest.mark.parametrize("antes, ahora, avisa", [
    (800, 600, True),     # 200 menos: más del 20 %
    (800, 700, False),    # 100 menos: menos del 20 %
    (30, 20, True),       # 10 menos, un tercio
    (12, 3, False),       # menos de 10 torrents: normal con pocos
    (800, 900, False),
])
def test_seeding_drop(conn, antes, ahora, avisa):
    notify_changes(conn, {**PERFIL, "seeding": antes}, {**PERFIL, "seeding": ahora})
    assert [a[0] for a in _avisos(conn)] == (["cuenta_seeding_baja"] if avisa else [])


def test_odd_figures_do_not_break(conn):
    notify_changes(conn, {**PERFIL, "hit_and_runs": None, "buffer": "∞", "seeding": "x"},
                   {**PERFIL, "hit_and_runs": 3, "buffer": "-1 GiB", "seeding": 0})
    assert _avisos(conn) == []


def test_failure_while_alerting_does_not_raise(conn, monkeypatch, caplog):
    def falla(*a, **k):
        raise RuntimeError("campana rota")

    monkeypatch.setattr(account_alerts, "emit", falla)
    notify_changes(conn, PERFIL, {**PERFIL, "hit_and_runs": 2})
    assert "No se pudieron comprobar los avisos" in caplog.text


def test_profile_reading_alerts_by_comparing_with_the_previous(conn, monkeypatch):
    set_setting(conn, "emu.api_key", "clave")
    conn.commit()
    lecturas = iter([dict(PERFIL), {**PERFIL, "hit_and_runs": 2}])
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: next(lecturas))
    get_profile(conn)
    assert _avisos(conn) == []          # la primera lectura no tiene con qué comparar
    # Una hora después, la siguiente lectura trae un H&R más.
    guardado = get_json_state(conn, emu_profile.PROFILE_STATE_KEY)
    guardado["intento_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    set_json_state(conn, emu_profile.PROFILE_STATE_KEY, guardado)
    conn.commit()
    get_profile(conn)
    assert [a[0] for a in _avisos(conn)] == ["cuenta_hr_nuevo"]


def test_alerts_go_out_after_saving_the_reading_and_are_stored(conn, monkeypatch):
    """La lectura se confirma antes de avisar (Discord/Telegram no esperan con la transacción abierta), y cada aviso
    se confirma solo: otra conexión ya lo ve."""
    set_setting(conn, "emu.api_key", "clave")
    conn.commit()
    lecturas = iter([dict(PERFIL), {**PERFIL, "hit_and_runs": 2}])
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: next(lecturas))
    get_profile(conn)
    guardado = get_json_state(conn, emu_profile.PROFILE_STATE_KEY)
    guardado["intento_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    set_json_state(conn, emu_profile.PROFILE_STATE_KEY, guardado)
    conn.commit()

    vista_al_avisar = []
    emitir = account_alerts.emit

    def emit_que_mira(c, *a, **k):
        otra = connect(db_path())
        vista_al_avisar.append(get_json_state(otra, emu_profile.PROFILE_STATE_KEY)["perfil"]["hit_and_runs"])
        otra.close()
        return emitir(c, *a, **k)

    monkeypatch.setattr(account_alerts, "emit", emit_que_mira)
    get_profile(conn)
    assert vista_al_avisar == [2]
    otra = connect(db_path())
    assert otra.execute("SELECT COUNT(*) FROM notifications WHERE event_type = 'cuenta_hr_nuevo'").fetchone()[0] == 1
    otra.close()
