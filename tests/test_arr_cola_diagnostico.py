"""La cola de diagnóstico se limpia con lo que Radarr/Sonarr dicen ahora, y una instancia caída no cuenta como vacía."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.integrations.arr_base import ArrConnectionError

from tests import arr_falso
from tests.arr_falso import RADARR, SONARR

# Las fixtures de arr_falso (la autouse, solo para que actúe) se ven desde este módulo.
conn, _progreso_aparte = arr_falso.conn, arr_falso._progreso_aparte


# --- BIB-11: la cola y el historial de diagnóstico ------------------------------------------------------------

def _pelicula_en_cola(conn):
    conn.execute("INSERT INTO library_items (item_type, title, instance_id, external_id, local_status, instance_type,"
                 " arr_queue_status, arr_queue_title) VALUES ('movie', 'M', ?, '42', 'Faltante', 'radarr',"
                 " 'downloading', 'M.1080p')", (RADARR,))
    conn.commit()


def test_lo_que_sale_de_la_cola_deja_de_figurar_en_ella(conn, monkeypatch):
    from emuwarez_uploadrr.services import arr_health
    _pelicula_en_cola(conn)
    monkeypatch.setattr(arr_health, "radarr_get_queue", lambda _i: [])

    resultado = arr_health.refresh_arr_queue_diagnostics(conn, instance_id=RADARR)

    assert resultado["ok"] is True
    assert tuple(conn.execute("SELECT arr_queue_status, arr_queue_title FROM library_items").fetchone()) == (None, None)


def test_una_instancia_que_no_responde_no_es_una_cola_vacia(conn, monkeypatch):
    from emuwarez_uploadrr.services import arr_health
    _pelicula_en_cola(conn)

    def apagada(_i):
        raise ArrConnectionError("No se pudo conectar")

    monkeypatch.setattr(arr_health, "radarr_get_queue", apagada)
    monkeypatch.setattr(arr_health, "radarr_get_history", apagada)

    cola = arr_health.refresh_arr_queue_diagnostics(conn, instance_id=RADARR)
    historial = arr_health.refresh_arr_history_diagnostics(conn, instance_id=RADARR)

    assert cola["ok"] is False and cola["errors"][0]["instance"] == "Radarr"
    assert historial["ok"] is False
    assert conn.execute("SELECT arr_queue_status FROM library_items").fetchone()[0] == "downloading"


# El registro de Radarr/Sonarr trae el enlace del indexador con su clave (Prowlarr: ...?apikey=...).
_ENLACE = "http://prowlarr:9696/1/download?apikey=clavedeprowlarr123&link=abc"


def test_la_cola_y_el_historial_no_guardan_la_clave_del_indexador(conn, monkeypatch):
    from emuwarez_uploadrr.services import arr_health
    conn.execute("INSERT INTO library_items (item_type, title, instance_id, external_id, local_status, instance_type)"
                 " VALUES ('movie', 'M', ?, '42', 'Faltante', 'radarr'), ('series', 'S', ?, '7', 'Faltante', 'sonarr')",
                 (RADARR, SONARR))
    conn.commit()
    datos = {"downloadUrl": _ENLACE, "message": "Import failed"}
    monkeypatch.setattr(arr_health, "radarr_get_queue", lambda _i: [{"movieId": 42, "status": "downloading",
                                                                    "title": "M", "downloadUrl": _ENLACE}])
    monkeypatch.setattr(arr_health, "sonarr_get_queue", lambda _i: [{"seriesId": 7, "status": "downloading",
                                                                    "title": "S", "downloadUrl": _ENLACE}])
    monkeypatch.setattr(arr_health, "radarr_get_history", lambda _i, **_: [{"movieId": 42, "eventType": "downloadFailed",
                                                                          "sourceTitle": "M", "data": datos}])
    monkeypatch.setattr(arr_health, "sonarr_get_history", lambda _i, **_: [{"seriesId": 7, "eventType": "downloadFailed",
                                                                          "sourceTitle": "S", "data": datos}])

    assert arr_health.refresh_arr_queue_diagnostics(conn)["library_items_updated"] == 2
    assert arr_health.refresh_arr_history_diagnostics(conn)["library_items_updated"] == 2

    filas = conn.execute("SELECT * FROM library_items").fetchall()
    assert [f["arr_history_error"] for f in filas] == ["Import failed", "Import failed"]
    assert not any("clavedeprowlarr123" in str(v) for f in filas for v in tuple(f))


def test_al_migrar_se_borra_el_registro_que_ya_se_guardo(conn):
    from emuwarez_uploadrr.database import SCHEMA_VERSION, init_db, set_state
    for columna in ("arr_queue_raw_json", "arr_history_raw_json"):  # las tenía una base anterior al esquema 59
        conn.execute(f"ALTER TABLE library_items ADD COLUMN {columna} TEXT")
    conn.execute("INSERT INTO library_items (item_type, title, instance_id, external_id, local_status, instance_type,"
                 " arr_queue_raw_json, arr_history_raw_json) VALUES ('movie', 'M', ?, '42', 'Faltante', 'radarr', ?, ?)",
                 (RADARR, f'{{"downloadUrl": "{_ENLACE}"}}', f'{{"data": {{"downloadUrl": "{_ENLACE}"}}}}'))
    set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    conn.commit()

    init_db(conn)

    fila = dict(conn.execute("SELECT * FROM library_items").fetchone())
    assert fila["title"] == "M" and not {"arr_queue_raw_json", "arr_history_raw_json"} & set(fila)


# --- How old the diagnosis is ---------------------------------------------------------------------------------

_FALLO = {"eventType": "downloadFailed", "sourceTitle": "M", "data": {"message": "viejo"}}


def _pelicula(conn, external_id: str) -> int:
    fila = conn.execute("INSERT INTO library_items (item_type, title, instance_id, external_id, local_status, instance_type)"
                        " VALUES ('movie', ?, ?, ?, 'Faltante', 'radarr')", (f"M{external_id}", RADARR, external_id))
    conn.commit()
    return fila.lastrowid


def test_a_read_queue_or_history_is_dated_and_a_failed_one_is_not(conn, monkeypatch):
    """Request readiness only trusts a diagnosis younger than DIAGNOSTICO_VIGENCIA: each successful read records when."""
    from emuwarez_uploadrr.services import arr_health
    pelicula = _pelicula(conn, "42")
    monkeypatch.setattr(arr_health, "radarr_get_queue", lambda _i: [])
    monkeypatch.setattr(arr_health, "radarr_get_history", lambda _i, page_size=100: [_FALLO | {"movieId": 42}])
    assert arr_health.diagnosticos_vigentes(conn) == {"cola": frozenset(), "historial": frozenset()}

    arr_health.refresh_arr_queue_diagnostics(conn, instance_id=RADARR)
    assert arr_health.diagnosticos_vigentes(conn) == {"cola": frozenset({RADARR}), "historial": frozenset()}
    arr_health.refresh_arr_history_diagnostics(conn, instance_id=RADARR)
    assert arr_health.diagnosticos_vigentes(conn)["historial"] == frozenset({pelicula})

    from datetime import datetime, timezone
    despues = datetime.now(timezone.utc) + arr_health.DIAGNOSTICO_VIGENCIA
    assert arr_health.diagnosticos_vigentes(conn, despues) == {"cola": frozenset(), "historial": frozenset()}

    def apagada(_i):
        raise ArrConnectionError("No se pudo conectar")

    monkeypatch.setattr(arr_health, "sonarr_get_queue", apagada)
    arr_health.refresh_arr_queue_diagnostics(conn, instance_id=SONARR)
    assert SONARR not in arr_health.diagnosticos_vigentes(conn)["cola"]


def test_an_item_outside_the_history_page_keeps_its_history_diagnosis(conn, monkeypatch):
    """The history read is only its newest page: an item not in it may still have a failure as its latest event, so
    its diagnosis stays (the date-based staleness decides how long it is trusted)."""
    from emuwarez_uploadrr.services import arr_health
    conn.execute("INSERT INTO library_items (item_type, title, instance_id, external_id, local_status, instance_type,"
                 " arr_history_status, arr_history_event_type, arr_history_error) VALUES ('movie', 'M', ?, '42',"
                 " 'Faltante', 'radarr', 'error', 'downloadFailed', 'viejo')", (RADARR,))
    conn.commit()
    monkeypatch.setattr(arr_health, "radarr_get_history", lambda _i, page_size=100: [])

    assert arr_health.refresh_arr_history_diagnostics(conn, instance_id=RADARR)["ok"] is True
    fila = conn.execute("SELECT arr_history_status, arr_history_event_type, arr_history_error FROM library_items")
    assert tuple(fila.fetchone()) == ("error", "downloadFailed", "viejo")


def test_a_history_read_only_renews_the_items_it_brings(conn, monkeypatch):
    """An old failure of an item outside the page isn't trusted again because other items had events."""
    from datetime import datetime, timedelta, timezone

    from emuwarez_uploadrr.services import arr_health
    antigua, nueva = _pelicula(conn, "42"), _pelicula(conn, "43")
    inicio = datetime.now(timezone.utc)
    # (hours since the start, the movie in the page, what is trusted right after)
    for horas, movie_id, vigentes in ((0, 42, {antigua}), (5, 43, {antigua, nueva}), (7, 43, {nueva}),
                                      (8, 42, {antigua, nueva})):
        momento = inicio + timedelta(hours=horas)
        monkeypatch.setattr(arr_health, "_now_utc", lambda m=momento: m.isoformat())
        monkeypatch.setattr(arr_health, "radarr_get_history", lambda _i, page_size=100, m=movie_id: [_FALLO | {"movieId": m}])
        assert arr_health.refresh_arr_history_diagnostics(conn, instance_id=RADARR)["library_items_updated"] == 1
        assert arr_health.diagnosticos_vigentes(conn, momento)["historial"] == vigentes, horas


@pytest.mark.parametrize("que", ["queue", "history"])
def test_an_instance_is_saved_before_the_next_one_is_read(conn, isolated_db, monkeypatch, que):
    """The next instance's answer can take a minute: with the write still open, every other write would fail."""
    from emuwarez_uploadrr.database import connect
    from emuwarez_uploadrr.services import arr_health
    _pelicula(conn, "42")
    escrito = []

    def lee_sonarr(_i, page_size=100):
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            otra.execute("PRAGMA busy_timeout = 0")
            otra.execute("UPDATE library_items SET title = 'otra'")
            otra.commit()
            escrito.append(True)
        finally:
            otra.close()
        return []

    monkeypatch.setattr(arr_health, "radarr_get_queue", lambda _i: [])
    monkeypatch.setattr(arr_health, "radarr_get_history", lambda _i, page_size=100: [_FALLO | {"movieId": 42}])
    monkeypatch.setattr(arr_health, f"sonarr_get_{que}", lee_sonarr)
    resultado = getattr(arr_health, f"refresh_arr_{que}_diagnostics")(conn)
    assert resultado["ok"] is True and escrito == [True]


def test_a_recommendation_stored_from_a_stale_diagnosis_is_dropped_with_it():
    from emuwarez_uploadrr.services.arr_health import sin_diagnostico_viejo
    derivado = {"diagnostic_summary": "x", "recommended_action": "x", "recommendation_reasons_json": "[]"}
    nada = {"cola": frozenset(), "historial": frozenset()}
    for estado, vigentes, sigue in (("downloading", nada, False), ("history_error", nada, False),
                                    ("downloading", {**nada, "cola": frozenset({RADARR})}, True),
                                    ("history_error", {**nada, "historial": frozenset({1})}, True),
                                    ("missing", nada, True)):  # not from the queue nor the history: still true
        fila = sin_diagnostico_viejo({"id": 1, "instance_id": RADARR, "diagnostic_status": estado, **derivado}, vigentes)
        assert (fila["diagnostic_status"], fila["recommended_action"]) == ((estado, "x") if sigue else (None, None))


def test_the_dashboard_and_the_diagnosis_lists_drop_a_stale_diagnosis_too(conn):
    """Every view reads the same rule as request readiness: an old queue/history snapshot is not shown or counted."""
    from datetime import datetime, timedelta, timezone

    from emuwarez_uploadrr.database import set_json_state
    from emuwarez_uploadrr.services import arr_health
    from emuwarez_uploadrr.services.library.listado import list_library_diagnostics, list_missing_diagnostics
    from emuwarez_uploadrr.services.library.panel import get_dashboard_diagnostics
    conn.execute("INSERT INTO library_items (item_type, title, instance_id, external_id, local_status, instance_type,"
                 " arr_queue_status, arr_queue_progress, arr_history_status, arr_history_error) VALUES"
                 " ('movie', 'R', ?, '42', 'Faltante', 'radarr', 'downloading', 50, 'error', 'viejo'),"
                 " ('series', 'S', ?, '7', 'Faltante', 'sonarr', 'queued', NULL, 'error', 'nuevo')", (RADARR, SONARR))
    viejo = (datetime.now(timezone.utc) - arr_health.DIAGNOSTICO_VIGENCIA - timedelta(minutes=1)).isoformat()
    ahora = datetime.now(timezone.utc).isoformat()
    ids = {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM library_items")}
    set_json_state(conn, arr_health.DIAGNOSTICO_STATE_KEY, {
        str(RADARR): {"cola": viejo, "historial": [[viejo, [ids["R"]]]]},
        str(SONARR): {"cola": ahora, "historial": [[ahora, [ids["S"]]]]}})
    conn.commit()

    assert get_dashboard_diagnostics(conn)["items_waiting_download"] == 1  # only Sonarr's fresh "queued"
    for filas, _total in (list_library_diagnostics(conn=conn), list_missing_diagnostics(conn=conn)):
        por_titulo = {f["title"]: f for f in filas}
        assert (por_titulo["R"]["arr_queue_status"], por_titulo["R"]["arr_history_error"]) == (None, None)
        assert (por_titulo["S"]["arr_queue_status"], por_titulo["S"]["arr_history_error"]) == ("queued", "nuevo")
        assert "instance_id" not in por_titulo["R"]
    assert {f["title"]: f["arr_queue_progress"] for f in list_missing_diagnostics(conn=conn)[0]}["R"] is None

    set_json_state(conn, arr_health.DIAGNOSTICO_STATE_KEY, {})
    conn.commit()
    assert get_dashboard_diagnostics(conn)["items_waiting_download"] == 0  # no instance diagnosed: nothing waits
