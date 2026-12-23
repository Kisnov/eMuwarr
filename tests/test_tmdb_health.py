"""Si TMDb responde, para «Necesita atención» del Panel: una prueba por hora como mucho, y otra al cambiar la clave."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_json_state, init_db, set_json_state
from emuwarez_uploadrr.services import tmdb_health
from emuwarez_uploadrr.services.tmdb_health import STATE_KEY, tmdb_error
from emuwarez_uploadrr.services.settings import set_setting


@pytest.fixture
def conn():
    c = connect(db_path())
    init_db(c)
    set_setting(c, "tmdb.api_key", "clave")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def pruebas(monkeypatch):
    """Cada prueba de TMDb hecha; responde lo que diga `resultado`."""
    hechas: list[int] = []
    resultado = {"ok": False, "message": "API key de TMDb inválida o no autorizada"}

    def falsa(*, conn):
        hechas.append(1)
        return resultado

    monkeypatch.setattr(tmdb_health, "test_tmdb_connection", falsa)
    return hechas, resultado


def test_rejected_key_gives_reason_and_does_not_retry_for_an_hour(conn, pruebas):
    hechas, _ = pruebas
    assert tmdb_error(conn) == "API key de TMDb inválida o no autorizada"
    assert tmdb_error(conn) == "API key de TMDb inválida o no autorizada"
    assert len(hechas) == 1


def test_if_it_responds_there_is_no_error(conn, pruebas):
    _, resultado = pruebas
    resultado.update(ok=True, message="Conexión correcta")
    assert tmdb_error(conn) is None


def test_after_the_hour_it_tries_again(conn, pruebas):
    hechas, resultado = pruebas
    tmdb_error(conn)
    viejo = get_json_state(conn, STATE_KEY)
    viejo["probado_at"] = (datetime.now(timezone.utc) - timedelta(hours=1, minutes=1)).isoformat()
    set_json_state(conn, STATE_KEY, viejo)
    resultado.update(ok=True, message="Conexión correcta")
    assert tmdb_error(conn) is None
    assert len(hechas) == 2


def test_new_key_is_tried_right_away(conn, pruebas):
    hechas, resultado = pruebas
    tmdb_error(conn)
    set_setting(conn, "tmdb.api_key", "otra")
    resultado.update(ok=True, message="Conexión correcta")
    assert tmdb_error(conn) is None
    assert len(hechas) == 2


def test_panel_summary_carries_the_tmdb_error(client, auth_headers, pruebas):
    resumen = client.get("/api/dashboard/summary", headers=auth_headers).json()
    assert resumen["tmdb_error"] == "API key de TMDb inválida o no autorizada"


def test_a_stuck_probe_does_not_hold_another_panel_load(conn, monkeypatch):
    """The Panel lock is not held across the TMDb probe: while one hangs, another Panel load answers after
    ESPERA_A_OTRA with what is saved instead of waiting for it, and probes no second time."""
    import threading
    import time

    from emuwarez_uploadrr.database import connect

    dentro, seguir = threading.Event(), threading.Event()
    hechas: list[int] = []

    def colgada(*, conn):
        hechas.append(1)
        dentro.set()
        seguir.wait(10)
        return {"ok": True, "message": "Conexión correcta"}

    monkeypatch.setattr(tmdb_health, "test_tmdb_connection", colgada)
    monkeypatch.setattr(tmdb_health, "ESPERA_A_OTRA", 0.2)

    def panel():
        c = connect(db_path())
        try:
            tmdb_error(c)
        finally:
            c.close()

    primera = threading.Thread(target=panel, daemon=True)
    primera.start()
    try:
        assert dentro.wait(5)
        inicio = time.monotonic()
        assert tmdb_error(conn) is None  # nothing saved for this key yet: no error claimed
        assert time.monotonic() - inicio < 3
        assert len(hechas) == 1
    finally:
        seguir.set()
        primera.join(5)


def test_a_tab_that_waited_for_another_key_probes_its_own(isolated_db, monkeypatch):
    """The probe in flight was for the key before the change: its answer says nothing about the new one."""
    import threading

    dentro, seguir = threading.Event(), threading.Event()
    hechas: list[str] = []

    def prueba(*, conn):
        hechas.append(threading.current_thread().name)
        if hechas == ["vieja"]:
            dentro.set()
            assert seguir.wait(10)
            return {"ok": True, "message": "Conexión correcta"}
        return {"ok": False, "message": "API key de TMDb inválida o no autorizada"}

    monkeypatch.setattr(tmdb_health, "test_tmdb_connection", prueba)
    c = connect(db_path())
    init_db(c)
    set_setting(c, "tmdb.api_key", "clave")
    c.commit()
    salida: dict[str, str | None] = {}

    def panel():
        propia = connect(db_path())
        try:
            salida[threading.current_thread().name] = tmdb_error(propia)
        finally:
            propia.close()

    vieja = threading.Thread(target=panel, name="vieja", daemon=True)
    vieja.start()
    try:
        assert dentro.wait(5)
        set_setting(c, "tmdb.api_key", "nueva")
        c.commit()
        nueva = threading.Thread(target=panel, name="nueva", daemon=True)
        nueva.start()
        nueva.join(0.3)
        assert nueva.is_alive() and hechas == ["vieja"]
    finally:
        seguir.set()
    nueva.join(10)
    vieja.join(10)
    c.close()
    assert salida == {"vieja": None, "nueva": "API key de TMDb inválida o no autorizada"}
    assert hechas == ["vieja", "nueva"]
