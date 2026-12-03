"""Historial de la cuenta de eMuwarez: una instantánea al día que sale del perfil horario, y su lectura."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from emuwarez_uploadrr.database import SCHEMA_VERSION, connect, db_path, get_state, init_db, set_state
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import emu_profile
from emuwarez_uploadrr.services.emu_profile import get_profile
from emuwarez_uploadrr.services import scheduler
from emuwarez_uploadrr.services.profile_history import (
    RETENTION_DAYS, bytes_from_text, save_snapshot, account_rates, account_series,
)
from emuwarez_uploadrr.services.settings import get_setting_canonical, set_setting

# Lo que devuelve UNIT3D (app/Http/Resources/UserResource.php).
USUARIO = {
    "username": "Kisnov", "group": "Uploader", "uploaded": "1.2 TiB", "downloaded": "300 GiB",
    "ratio": "4.1", "buffer": "900 GiB", "seeding": 120, "leeching": 0, "seedbonus": "12345.50",
    "hit_and_runs": 2,
}
AHORA = datetime(2026, 11, 2, 10, 30)


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    yield c
    c.close()


def _filas(conn):
    return [tuple(f) for f in conn.execute(
        "SELECT dia, ratio, subido_bytes, bajado_bytes, bonus FROM perfil_historial ORDER BY dia")]


def _dia(dias_atras: int) -> str:
    return (AHORA - timedelta(days=dias_atras)).strftime("%Y-%m-%d")


# ---- migración ----

def test_new_database_has_the_table(conn):
    assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
    columnas = [f[1] for f in conn.execute("PRAGMA table_info(perfil_historial)")]
    assert columnas == ["tracker", "dia", "ratio", "subido_bytes", "bajado_bytes", "bonus", "usuario", "actualizado_at",
                        "buffer_bytes", "seeding", "leeching", "hit_and_runs", "grupo"]


def test_schema_56_adds_columns_without_touching_stored_data(conn):
    conn.execute("DROP TABLE perfil_historial")
    conn.execute("""CREATE TABLE perfil_historial (dia TEXT PRIMARY KEY, ratio REAL, subido_bytes INTEGER,
                    bajado_bytes INTEGER, bonus REAL, usuario TEXT, actualizado_at TEXT NOT NULL)""")
    conn.execute("INSERT INTO perfil_historial VALUES ('2026-11-01', 4.0, 10, 5, 100.0, 'Kisnov', 'x')")
    set_state(conn, "schema_version", "55")
    conn.commit()

    init_db(conn)

    fila = dict(conn.execute("SELECT * FROM perfil_historial").fetchone())
    assert (fila["ratio"], fila["bonus"], fila["seeding"], fila["grupo"]) == (4.0, 100.0, None, None)


def test_older_database_upgrades_without_losing_anything(conn):
    set_setting(conn, "emu.username", "Kisnov")
    conn.execute("DROP TABLE perfil_historial")  # como una base del esquema anterior
    set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    conn.commit()

    init_db(conn)

    assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
    assert _filas(conn) == []
    assert get_setting_canonical(conn, "emu.username") == "Kisnov"
    # idempotente: una segunda pasada no falla ni borra lo ya escrito
    save_snapshot(conn, USUARIO, AHORA)
    set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    init_db(conn)
    assert len(_filas(conn)) == 1


# ---- lectura de las cifras ----

@pytest.mark.parametrize("texto, esperado", [
    ("1.2 TiB", round(1.2 * 1024 ** 4)),
    ("300 GiB", 300 * 1024 ** 3),
    ("512 MiB", 512 * 1024 ** 2),
    ("1,024.5 KiB", round(1024.5 * 1024)),
    ("0 B", 0),
    ("2.5 PiB", round(2.5 * 1024 ** 5)),
    ("∞", None),
    ("", None),
    (None, None),
    ("-1.5 GiB", round(-1.5 * 1024 ** 3)),   # el buffer, con más bajado que subido
    (12, 12),                                # la próxima versión de UNIT3D da los bytes como número
    (True, None),
])
def test_bytes_from_text(texto, esperado):
    assert bytes_from_text(texto) == esperado


def test_snapshot_with_profile_figures(conn):
    save_snapshot(conn, USUARIO, AHORA)
    assert _filas(conn) == [(_dia(0), 4.1, round(1.2 * 1024 ** 4), 300 * 1024 ** 3, 12345.5)]


def test_snapshot_also_stores_buffer_seeding_leeching_hr_and_group(conn):
    save_snapshot(conn, USUARIO, AHORA)
    fila = dict(conn.execute(
        "SELECT buffer_bytes, seeding, leeching, hit_and_runs, grupo FROM perfil_historial").fetchone())
    assert fila == {"buffer_bytes": 900 * 1024 ** 3, "seeding": 120, "leeching": 0, "hit_and_runs": 2,
                    "grupo": "Uploader"}


def test_infinite_ratio_or_missing_figures_become_none(conn):
    save_snapshot(conn, {"username": "K", "ratio": "∞", "uploaded": "1 GiB"}, AHORA)
    assert _filas(conn) == [(_dia(0), None, 1024 ** 3, None, None)]


def test_last_value_of_the_day_wins(conn):
    save_snapshot(conn, USUARIO, AHORA)
    save_snapshot(conn, {**USUARIO, "ratio": "4.3", "seedbonus": "10"}, AHORA.replace(hour=22))
    filas = _filas(conn)
    assert len(filas) == 1
    assert (filas[0][1], filas[0][4]) == (4.3, 10.0)
    assert conn.execute("SELECT actualizado_at FROM perfil_historial").fetchone()[0] == "2026-11-02T22:30:00"


def test_new_day_is_a_new_row(conn):
    save_snapshot(conn, USUARIO, AHORA - timedelta(days=1))
    save_snapshot(conn, {**USUARIO, "ratio": "4.5"}, AHORA)
    assert [(f[0], f[1]) for f in _filas(conn)] == [(_dia(1), 4.1), (_dia(0), 4.5)]


def test_other_account_starts_new_history_but_same_account_with_other_key_does_not(conn):
    save_snapshot(conn, USUARIO, AHORA - timedelta(days=2))
    save_snapshot(conn, USUARIO, AHORA - timedelta(days=1))   # same account (e.g. another key) stays
    assert [f[0] for f in _filas(conn)] == [_dia(2), _dia(1)]
    save_snapshot(conn, {**USUARIO, "username": "Otro"}, AHORA)
    assert [f[0] for f in _filas(conn)] == [_dia(0)]


def test_if_new_snapshot_fails_earlier_history_is_not_lost(conn):
    save_snapshot(conn, USUARIO, AHORA - timedelta(days=1))
    save_snapshot(conn, {**USUARIO, "username": object()}, AHORA)   # a username that can't be stored
    assert [f[0] for f in _filas(conn)] == [_dia(1)]


def test_prunes_what_exceeds_retention(conn):
    for atras in (RETENTION_DAYS + 5, RETENTION_DAYS + 1, RETENTION_DAYS, 10):
        conn.execute("INSERT INTO perfil_historial (dia, actualizado_at) VALUES (?, 'x')", (_dia(atras),))
    save_snapshot(conn, USUARIO, AHORA)
    assert [f[0] for f in _filas(conn)] == [_dia(RETENTION_DAYS), _dia(10), _dia(0)]


def test_saving_never_raises(conn, caplog):
    save_snapshot(conn, {"ratio": object()}, AHORA)  # a malformed profile
    assert _filas(conn) == [(_dia(0), None, None, None, None)]
    conn.execute("DROP TABLE perfil_historial")
    save_snapshot(conn, USUARIO, AHORA)
    assert "No se pudo guardar la instantánea" in caplog.text


def test_series_ordered_and_only_the_requested_window(conn):
    for atras in (40, 0, 29, 30, 5):
        save_snapshot(conn, {**USUARIO, "seedbonus": str(atras)}, AHORA - timedelta(days=atras))
    serie = account_series(conn, 30, AHORA)
    assert [p["dia"] for p in serie] == [_dia(29), _dia(5), _dia(0)]
    assert [p["bonus"] for p in serie] == [29, 5, 0]
    assert set(serie[0]) == {"dia", "ratio", "subido_bytes", "bajado_bytes", "bonus", "buffer_bytes", "seeding",
                             "leeching", "hit_and_runs", "grupo"}
    assert len(account_series(conn, 90, AHORA)) == 5
    assert account_series(conn, 1, AHORA)[0]["dia"] == _dia(0)


# ---- ritmos ----

def _instantanea(conn, atras_horas: float, subido_gib: float, bonus: float):
    save_snapshot(conn, {**USUARIO, "uploaded": f"{subido_gib} GiB", "seedbonus": str(bonus)},
                        AHORA - timedelta(hours=atras_horas))


def test_rates_with_no_snapshots_or_just_one(conn):
    vacio = {"dias": 7, "subido_dia": None, "bajado_dia": None, "bonus_hora": None}
    assert account_rates(conn, AHORA) == vacio
    _instantanea(conn, 0, 100, 1000)
    assert account_rates(conn, AHORA) == vacio


def test_weekly_rates_with_the_median(conn):
    # Un día por instantánea, 10 GiB y 240 de bonus al día (10 por hora); un día compras subida en la tienda:
    # el subido salta 500 GiB y el bonus baja. La mediana no se entera de la compra.
    subido, bonus = 100.0, 5000.0
    for atras in range(6, -1, -1):
        subido += 10
        bonus += 240
        if atras == 3:
            subido += 500
            bonus -= 3000
        _instantanea(conn, atras * 24, subido, bonus)
    r = account_rates(conn, AHORA)
    assert r["subido_dia"] == 10 * 1024 ** 3
    assert r["bonus_hora"] == 10.0
    assert r["bajado_dia"] == 0


def test_rates_with_days_missing_snapshots_spread_change_by_hours(conn):
    _instantanea(conn, 72, 100, 1000)
    _instantanea(conn, 0, 130, 1720)   # tres días después, sin nada en medio
    r = account_rates(conn, AHORA)
    assert r["subido_dia"] == 10 * 1024 ** 3
    assert r["bonus_hora"] == 10.0


def test_rates_ignore_older_than_a_week_and_spans_under_an_hour(conn):
    _instantanea(conn, 24 * 20, 0, 0)            # fuera de la ventana
    _instantanea(conn, 24, 100, 1000)
    conn.execute("UPDATE perfil_historial SET actualizado_at = ? WHERE dia = ?",
                 ((AHORA - timedelta(minutes=30)).isoformat(timespec="seconds"), _dia(1)))
    _instantanea(conn, 0, 110, 1240)
    assert account_rates(conn, AHORA)["bonus_hora"] is None


def test_rates_with_only_bonus_spending_give_no_bonus_per_hour(conn):
    _instantanea(conn, 24, 100, 5000)
    _instantanea(conn, 0, 110, 1000)
    r = account_rates(conn, AHORA)
    assert r["bonus_hora"] is None and r["subido_dia"] == 10 * 1024 ** 3


# ---- la tarea programada ----

def test_task_without_key_is_skipped(conn):
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_CUENTA)
    assert r["status"] == "skipped"


def test_task_reads_profile_and_stores_the_day(conn, monkeypatch):
    _con_clave(conn)
    llamadas = []
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: llamadas.append(1) or dict(USUARIO))
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_CUENTA)
    assert r["status"] == "completed" and "4.1" in r["summary"]
    assert len(_filas(conn)) == 1
    # Leído hace nada (por la tarea o por el Panel): la siguiente no vuelve a llamar a eMuwarez.
    scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_CUENTA)
    assert len(llamadas) == 1


def test_task_with_emuwarez_failure_ends_failed(conn, monkeypatch):
    _con_clave(conn)

    def falla(api_key, base_url=None, **kw):
        raise IntegrationError("sin red")

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_CUENTA)["status"] == "failed"


def test_task_runs_hourly_and_no_more_often(conn):
    tarea = scheduler.get_scheduled_task(conn, scheduler.TASK_EMU_CUENTA)
    assert (tarea["interval_minutes"], tarea["min_interval_minutes"]) == (60, 60)


# ---- el punto de escritura: la lectura del perfil ----

def _con_clave(conn):
    set_setting(conn, "emu.api_key", "clave")
    conn.commit()


def test_reading_the_profile_stores_the_snapshot(conn, monkeypatch):
    _con_clave(conn)
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: dict(USUARIO))
    get_profile(conn)
    filas = _filas(conn)
    assert len(filas) == 1 and filas[0][1] == 4.1


def test_emuwarez_failure_stores_nothing(conn, monkeypatch):
    _con_clave(conn)

    def falla(api_key, base_url=None, **kw):
        raise IntegrationError("sin red")

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    get_profile(conn)
    assert _filas(conn) == []


def test_if_history_fails_the_profile_is_still_stored(conn, monkeypatch):
    _con_clave(conn)
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: dict(USUARIO))
    conn.execute("DROP TABLE perfil_historial")
    assert get_profile(conn)["ratio"] == "4.1"


# ---- endpoint ----

def test_endpoint_requires_session(client):
    assert client.get("/api/estadisticas/cuenta").status_code == 401


def test_endpoint_returns_the_series(client, auth_headers, conn):
    hoy = datetime.now()
    for atras in (100, 3, 0):
        save_snapshot(conn, {**USUARIO, "seedbonus": str(atras)}, hoy - timedelta(days=atras))
    conn.commit()

    resp = client.get("/api/estadisticas/cuenta", headers=auth_headers)
    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["dias"] == 90
    assert [p["bonus"] for p in cuerpo["puntos"]] == [3, 0]  # la de hace 100 días queda fuera de los 90
    assert cuerpo["puntos"][0]["ratio"] == 4.1 and cuerpo["puntos"][0]["subido_bytes"] == round(1.2 * 1024 ** 4)
    assert cuerpo["puntos"][0]["seeding"] == 120 and cuerpo["puntos"][0]["grupo"] == "Uploader"
    assert cuerpo["ritmos"]["dias"] == 7

    todo = client.get("/api/estadisticas/cuenta?dias=365", headers=auth_headers).json()
    assert [p["bonus"] for p in todo["puntos"]] == [100, 3, 0]
    assert client.get("/api/estadisticas/cuenta?dias=1", headers=auth_headers).json()["puntos"][0]["bonus"] == 0


def test_endpoint_without_snapshots_returns_empty_list(client, auth_headers):
    assert client.get("/api/estadisticas/cuenta", headers=auth_headers).json() == {
        "dias": 90, "puntos": [],
        "ritmos": {"dias": 7, "subido_dia": None, "bajado_dia": None, "bonus_hora": None},
    }


@pytest.mark.parametrize("dias", ["0", "-1", "731", "x"])
def test_endpoint_rejects_absurd_ranges(client, auth_headers, dias):
    assert client.get(f"/api/estadisticas/cuenta?dias={dias}", headers=auth_headers).status_code == 422


def test_series_and_rates_are_per_tracker(client, auth_headers, conn):
    from emuwarez_uploadrr.services.trackers import NOBS
    hoy = datetime.now()
    save_snapshot(conn, USUARIO, hoy - timedelta(days=1))
    save_snapshot(conn, {**USUARIO, "ratio": "9"}, hoy - timedelta(days=1), tracker=NOBS)
    save_snapshot(conn, {**USUARIO, "ratio": "9", "seedbonus": "12369.50"}, hoy, tracker=NOBS)
    conn.commit()
    assert [p["ratio"] for p in account_series(conn, 7)] == [4.1]
    assert account_rates(conn, tracker=NOBS)["bonus_hora"] == pytest.approx(1, abs=0.01)
    cuerpo = client.get("/api/estadisticas/cuenta?tracker=nobs", headers=auth_headers).json()
    assert [p["ratio"] for p in cuerpo["puntos"]] == [9, 9]
    assert client.get("/api/estadisticas/cuenta?tracker=otro", headers=auth_headers).status_code == 422


def test_task_reads_each_tracker_with_a_key(conn, monkeypatch):
    _con_clave(conn)
    set_setting(conn, "nobs.api_key", "clave-nobs")
    conn.commit()

    def falso(api_key, base_url=None, **kw):
        if kw["tracker"] == "NOBS":
            raise IntegrationError("sin red")
        return dict(USUARIO)

    monkeypatch.setattr(emu_profile, "emu_get_user", falso)
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_CUENTA)
    assert r["status"] == "failed" and r["summary"] == "eMuwarez: Ratio 4.1 · bonus 12345.50 · N.O.B.S: sin red"
    assert len(_filas(conn)) == 1
