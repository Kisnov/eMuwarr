"""Tus subidas en eMuwarez: la lectura por usuario, la foto de cada día, lo de la semana y la tarea."""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import SCHEMA_VERSION, connect, db_path, get_state, init_db, set_state
from emuwarez_uploadrr.integrations import emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import my_torrents, scheduler
from emuwarez_uploadrr.services.my_torrents import summary, sync
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.trackers import TRACKERS

AHORA = datetime(2026, 11, 18, 12, 0)


def _torrent(tid: int, completados: int, seeders: int = 5, subido: str = "2026-01-01T10:00:00.000000Z", **extra):
    # Lo que devuelve UNIT3D (app/Http/Resources/TorrentResource.php).
    return {"type": "torrent", "id": str(tid), "attributes": {
        "name": f"Torrent {tid}", "size": 1024 ** 3, "seeders": seeders, "leechers": 1, "times_completed": completados,
        "freeleech": "0%", "double_upload": False, "created_at": subido, **extra}}


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    set_setting(c, "emu.api_key", "clave")
    set_setting(c, "emu.username", "Kisnov")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def tracker(monkeypatch):
    """Lo que devuelve eMuwarez en la próxima lectura, y con qué se pidió."""
    estado = {"torrents": [], "pedido": None}

    def leer(api_key, base_url=None, **kwargs):
        estado["pedido"] = kwargs
        if isinstance(estado["torrents"], Exception):
            raise estado["torrents"]
        return estado["torrents"]

    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", leer)
    return estado


def test_schema_57_has_the_tables(conn):
    assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
    for tabla in ("emu_mis_torrents", "emu_mis_torrents_dia"):
        assert conn.execute("SELECT name FROM sqlite_master WHERE name = ?", (tabla,)).fetchone()
    conn.execute("DROP TABLE emu_mis_torrents")
    set_state(conn, "schema_version", "56")
    conn.commit()
    init_db(conn)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'emu_mis_torrents'").fetchone()


def test_user_filter_goes_in_the_url(monkeypatch):
    urls = []
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: urls.append(url) or {"data": []})
    emu.emu_fetch_all_torrents("clave", uploader="Kisnov")
    emu.emu_fetch_all_torrents("clave")
    assert "uploader=Kisnov" in urls[0] and "uploader" not in urls[1]


def test_torrent_repeated_across_pages_does_not_break_reading(conn, tracker):
    """Una subida nueva mientras se pagina desplaza la lista y repite un id: la clave primaria abortaba todo."""
    tracker["torrents"] = [_torrent(1, 40), _torrent(2, 3), _torrent(1, 41)]
    assert sync(conn, AHORA)[0] == "completed"
    assert [tuple(f) for f in conn.execute("SELECT torrent_id, completados FROM emu_mis_torrents ORDER BY 1")] == [
        (1, 41), (2, 3)]


def test_reads_by_your_user_and_stores_the_list(conn, tracker):
    tracker["torrents"] = [_torrent(1, 40), _torrent(2, 3, seeders=0, freeleech="50%", double_upload=True)]
    assert sync(conn, AHORA) == ("completed", "2 subidas, 1 sin seeders")
    assert tracker["pedido"]["uploader"] == "Kisnov"
    r = summary(conn)
    assert [t["torrent_id"] for t in r["torrents"]] == [1, 2]          # las más completadas primero
    assert r["torrents"][1]["freeleech"] == "50%" and r["torrents"][1]["doble_subida"] is True
    assert r["torrents"][0]["freeleech"] is None
    assert r["totales"] == {"subidas": 2, "seeders": 5, "leechers": 2, "completados": 43,
                            "completados_semana": None, "sin_seeders": 1}
    assert r["leido_at"] == AHORA.astimezone().isoformat(timespec="seconds")


def test_what_no_longer_appears_was_deleted_from_tracker(conn, tracker):
    tracker["torrents"] = [_torrent(1, 40), _torrent(2, 3)]
    sync(conn, AHORA - timedelta(days=1))
    tracker["torrents"] = [_torrent(1, 41)]
    sync(conn, AHORA)
    assert [t["torrent_id"] for t in summary(conn)["torrents"]] == [1]
    assert conn.execute("SELECT COUNT(*) FROM emu_mis_torrents_dia WHERE torrent_id = 2").fetchone()[0] == 0


def test_completed_in_the_week(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10), _torrent(2, 5)]
    sync(conn, AHORA - timedelta(days=7))
    tracker["torrents"] = [_torrent(1, 15), _torrent(2, 5)]
    sync(conn, AHORA - timedelta(days=3))
    tracker["torrents"] = [_torrent(1, 25), _torrent(2, 7), _torrent(3, 4, subido="2026-11-16T09:00:00Z"),
                           _torrent(4, 9)]
    sync(conn, AHORA)
    por_id = {t["torrent_id"]: t["completados_semana"] for t in summary(conn)["torrents"]}
    # 1 y 2 contra la foto de hace 7 días; 3 se subió esta semana (cuenta entero); 4 no tiene foto de entonces.
    assert por_id == {1: 15, 2: 2, 3: 4, 4: None}
    assert summary(conn)["totales"]["completados_semana"] == 21


def test_daily_snapshot_is_overwritten_and_old_one_pruned(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10)]
    sync(conn, AHORA - timedelta(days=my_torrents.RETENTION_DAYS + 1))
    sync(conn, AHORA.replace(hour=6))
    tracker["torrents"] = [_torrent(1, 12)]
    sync(conn, AHORA)
    filas = conn.execute("SELECT dia, completados FROM emu_mis_torrents_dia").fetchall()
    assert [tuple(f) for f in filas] == [(AHORA.strftime("%Y-%m-%d"), 12)]


@pytest.mark.parametrize("ajuste, motivo", [("emu.api_key", "Sin ninguna API key"), ("emu.username", "usuario")])
def test_without_key_or_user_it_is_skipped(conn, tracker, ajuste, motivo):
    set_setting(conn, ajuste, "")
    conn.commit()
    estado, resumen_ = sync(conn, AHORA)
    assert estado == "skipped" and motivo in resumen_
    assert tracker["pedido"] is None


def test_waits_while_an_upload_is_running(conn, tracker, monkeypatch):
    from emuwarez_uploadrr.services import emu_catalog
    monkeypatch.setattr(emu_catalog, "motivo_subida_en_marcha", lambda c: "Hay una subida en marcha")
    assert sync(conn, AHORA)[0] == "busy"
    assert tracker["pedido"] is None


def test_emuwarez_failure_leaves_stored_data_alone(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10)]
    sync(conn, AHORA - timedelta(days=1))
    tracker["torrents"] = IntegrationError("sin red")
    assert sync(conn, AHORA) == ("failed", "sin red")
    assert len(summary(conn)["torrents"]) == 1


def test_task_runs_every_six_hours(conn, tracker):
    tarea = scheduler.get_scheduled_task(conn, scheduler.TASK_EMU_MIS_SUBIDAS)
    assert (tarea["interval_minutes"], tarea["min_interval_minutes"]) == (360, 180)
    tracker["torrents"] = [_torrent(1, 10)]
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_EMU_MIS_SUBIDAS)["status"] == "completed"


def test_endpoint(client, auth_headers, conn, tracker):
    assert client.get("/api/estadisticas/mis-subidas").status_code == 401
    vacio = client.get("/api/estadisticas/mis-subidas", headers=auth_headers).json()
    assert vacio["leido_at"] is None and vacio["torrents"] == [] and vacio["totales"]["subidas"] == 0
    tracker["torrents"] = [_torrent(1, 10)]
    sync(conn)
    cuerpo = client.get("/api/estadisticas/mis-subidas", headers=auth_headers).json()
    assert cuerpo["torrents"][0]["nombre"] == "Torrent 1" and cuerpo["torrents"][0]["completados"] == 10


def test_week_counts_up_to_last_reading_and_without_older_snapshots(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10)]
    sync(conn, AHORA - timedelta(days=9))       # before the cutoff: not valid as a baseline
    tracker["torrents"] = [_torrent(1, 30)]
    sync(conn, AHORA)
    assert summary(conn)["torrents"][0]["completados_semana"] is None
    # Abrir Estadísticas otro día sin leer de nuevo no mueve el corte: va con la fecha de la lectura.
    conn.execute("INSERT INTO emu_mis_torrents_dia (dia, torrent_id, seeders, leechers, completados) "
                 "VALUES (?, 1, 5, 0, 12)",
                 ((AHORA - timedelta(days=7)).strftime("%Y-%m-%d"),))
    conn.commit()
    assert summary(conn)["torrents"][0]["completados_semana"] == 18


@pytest.fixture
def madrid(monkeypatch):
    """El servidor en Madrid (UTC+1 en noviembre): el día local de una hora UTC puede ser el siguiente."""
    monkeypatch.setenv("TZ", "Europe/Madrid")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_upload_just_after_cutoff_counts_on_its_local_day(conn, tracker, madrid):
    corte = AHORA - timedelta(days=7)
    # Medianoche local del día siguiente al corte, escrita en UTC: su prefijo puede ser aún el día del corte.
    subido = (corte + timedelta(days=1)).replace(hour=0, minute=30).astimezone().astimezone(timezone.utc)
    tracker["torrents"] = [_torrent(1, 6, subido=subido.strftime("%Y-%m-%dT%H:%M:%S.000000Z"))]
    sync(conn, AHORA)
    assert summary(conn)["torrents"][0]["completados_semana"] == 6


def test_hitting_the_cap_stores_nothing_and_keeps_previous_reading(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10)]
    sync(conn, AHORA - timedelta(days=1))
    tracker["torrents"] = [_torrent(i, 1) for i in range(1, my_torrents.MAX_PAGES * my_torrents.PER_PAGE + 1)]
    estado, texto = sync(conn, AHORA)
    assert estado == "failed" and "no se guarda" in texto
    assert [t["torrent_id"] for t in summary(conn)["torrents"]] == [1]


def test_if_writing_fails_it_rolls_back_entirely(conn, tracker, monkeypatch):
    tracker["torrents"] = [_torrent(1, 10), _torrent(2, 5)]
    sync(conn, AHORA - timedelta(days=1))
    tracker["torrents"] = [_torrent(3, 1)]

    def falla(*a, **k):
        raise sqlite3.OperationalError("disco lleno")

    monkeypatch.setattr(my_torrents, "set_json_state", falla)
    estado, texto = sync(conn, AHORA)
    assert estado == "failed" and "disco lleno" in texto  # el fallo de este tracker no corta a los demás
    conn.commit()   # lo que haría después el planificador: no debe confirmar nada a medias
    assert [t["torrent_id"] for t in summary(conn)["torrents"]] == [1, 2]


def test_waits_while_another_reading_is_running(conn, tracker):
    assert my_torrents._READING.acquire(blocking=False)
    try:
        assert sync(conn, AHORA)[0] == "busy"
    finally:
        my_torrents._READING.release()
    assert tracker["pedido"] is None


def test_another_users_reading_is_not_shown(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10)]
    sync(conn, AHORA)
    set_setting(conn, "emu.username", "Otro")
    conn.commit()
    r = summary(conn)
    assert r["leido_at"] is None and r["torrents"] == [] and r["totales"]["subidas"] == 0


def test_missing_seeders_figure_does_not_count_as_no_seeders(conn, tracker):
    tracker["torrents"] = [_torrent(1, 10, seeders=None), _torrent(2, 3, seeders=0)]
    assert sync(conn, AHORA) == ("completed", "2 subidas, 1 sin seeders")
    assert summary(conn)["totales"]["sin_seeders"] == 1


def test_page_without_list_is_not_the_end(monkeypatch):
    paginas = iter([{"data": [_torrent(i, 1) for i in range(100)]}, {"message": "Server Error"}])
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: next(paginas))
    with pytest.raises(IntegrationError, match="página 2"):
        emu.emu_fetch_all_torrents("clave", uploader="Kisnov")


def test_upload_on_cutoff_day_without_snapshot_counts_whole(conn, tracker):
    corte = AHORA - timedelta(days=7)
    tracker["torrents"] = [_torrent(1, 4, subido=corte.replace(hour=12).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.000000Z"))]
    sync(conn, AHORA)
    assert summary(conn)["torrents"][0]["completados_semana"] == 4


# --- Pendientes de moderación: lo que no sale en la lectura ----------------------------------------------------------

LEIDA = datetime(2026, 11, 19, 11, 0, tzinfo=timezone.utc)


def _subida(torrent_id=18532, *, terminada="2026-11-19T10:22:17+00:00", estado="completed", comando="upload.py X -tk EMU"):
    return {"status": estado, "result_torrent_id": str(torrent_id), "finished_at": terminada,
            "safe_command_json": json.dumps({"args_preview": comando})}


@pytest.mark.parametrize("subida, pendiente", [
    (_subida(), True),                                                  # terminó antes de leer y no sale
    (_subida(18434), False),                                            # sale: ya está aprobada
    (_subida(terminada="2026-11-19T11:30:00+00:00"), False),            # terminó después de la lectura: no se sabe
    (_subida(comando='upload.py "X -a Y" -tk EMU -a'), False),          # anónima: eMuwarez no la da por usuario
    (_subida(estado="failed"), False),
    ({**_subida(), "result_torrent_id": None}, False),
    ({**_subida(), "finished_at": None}, False),
], ids=["pendiente", "aprobada", "despues-de-leer", "anonima", "fallida", "sin-id", "sin-fecha"])
def test_pending_moderation(subida, pendiente):
    assert my_torrents.pending_moderation(subida, {"emu": (LEIDA, frozenset({18434}))}) is pendiente


def test_without_reading_nothing_is_pending():
    assert my_torrents.pending_moderation(_subida(), {}) is False


def test_title_with_minus_a_does_not_make_it_anonymous():
    comando = 'upload.py "/x/Peli -a 2020.mkv" -tk EMU -mt "Peli -a 2020"'
    assert my_torrents.pending_moderation(_subida(comando=comando), {"emu": (LEIDA, frozenset())}) is True


def test_moderation_reading_is_for_your_user(conn, tracker):
    assert my_torrents.reading_for_moderation(conn) == {}
    tracker["torrents"] = [_torrent(18434, 3)]
    sync(conn, AHORA)
    leido_at, ids = my_torrents.reading_for_moderation(conn)["emu"]
    assert ids == {18434} and leido_at.tzinfo is not None
    set_setting(conn, "emu.username", "Otro")
    conn.commit()
    assert my_torrents.reading_for_moderation(conn) == {}


def test_upload_list_flags_the_pending_one(client, auth_headers, conn, tracker):
    tracker["torrents"] = [_torrent(18434, 3)]
    filas = []
    for torrent_id in (18434, 18532):
        cur = conn.execute(
            "INSERT INTO upload_jobs (title, path, status, result_tracker, result_torrent_id, finished_at, safe_command_json) "
            "VALUES ('Peli', '/x', 'completed', ?, ?, ?, '{}')",
            (f"https://emu-warez.com/torrents/{torrent_id}", str(torrent_id),
             (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()))
        filas.append(cur.lastrowid)
    conn.commit()
    sync(conn)
    lista = {j["id"]: j["pendiente_moderacion"] for j in client.get("/api/uploads", headers=auth_headers).json()}
    assert lista == {filas[0]: False, filas[1]: True}
    assert client.get(f"/api/uploads/{filas[1]}", headers=auth_headers).json()["pendiente_moderacion"] is True


def test_reading_short_of_tracker_total_is_not_stored(conn, tracker, monkeypatch):
    tracker["torrents"] = [_torrent(i, 1) for i in range(1, 101)]
    sync(conn, AHORA - timedelta(days=1))

    def cortada(api_key, base_url=None, **kwargs):
        kwargs["progress"](1, 4, 25, 100)  # el tracker dice 100 y solo han llegado 25
        return [_torrent(i, 1) for i in range(1, 26)]

    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", cortada)
    assert sync(conn, AHORA) == ("failed", "La lectura está incompleta (25 de 100 subidas): se conserva la anterior")
    assert summary(conn)["totales"]["subidas"] == 100


def test_empty_page_with_uploads_in_total_does_not_delete_the_list(conn, tracker, monkeypatch):
    tracker["torrents"] = [_torrent(i, 1) for i in range(1, 11)]
    sync(conn, AHORA - timedelta(days=1))
    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", emu.emu_fetch_all_torrents)
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"data": [], "meta": {"total": 10}})
    assert sync(conn, AHORA)[0] == "failed"
    assert summary(conn)["totales"]["subidas"] == 10


def test_empty_answer_with_total_zero_keeps_the_saved_list_and_its_history(conn, tracker, monkeypatch):
    """A tracker that is closing can answer 200 with no uploads at all, and its total agrees."""
    tracker["torrents"] = [_torrent(i, 1) for i in range(1, 4)]
    sync(conn, AHORA - timedelta(days=1))
    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", emu.emu_fetch_all_torrents)
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"data": [], "meta": {"last_page": 1, "total": 0}})
    before = get_state(conn, "emu.mis_torrents"), get_state(conn, "emu.seguimiento")
    assert sync(conn, AHORA) == (
        "failed", "El tracker no ha devuelto ninguna de tus 3 subidas: se conserva la lista anterior")
    assert summary(conn)["totales"]["subidas"] == 3
    assert conn.execute("SELECT COUNT(*) FROM emu_mis_torrents_dia").fetchone()[0] == 3
    assert (get_state(conn, "emu.mis_torrents"), get_state(conn, "emu.seguimiento")) == before


def test_empty_answer_of_a_short_list_or_another_user_is_stored(conn, tracker):
    tracker["torrents"] = [_torrent(1, 1), _torrent(2, 1)]
    sync(conn, AHORA - timedelta(days=2))
    tracker["torrents"] = []
    assert sync(conn, AHORA - timedelta(days=1))[0] == "completed"  # one or two may really have been removed
    assert summary(conn)["totales"]["subidas"] == 0

    tracker["torrents"] = [_torrent(i, 1) for i in range(1, 11)]
    sync(conn, AHORA - timedelta(hours=12))
    set_setting(conn, "emu.username", "GRUPO")  # the saved list is another account's: not this one's to keep
    tracker["torrents"] = []
    assert sync(conn, AHORA)[0] == "completed"
    assert conn.execute("SELECT COUNT(*) FROM emu_mis_torrents").fetchone()[0] == 0


def test_rows_that_cannot_be_stored_do_not_count_toward_total(conn, tracker, monkeypatch):
    tracker["torrents"] = [_torrent(i, 1) for i in range(1, 101)]
    sync(conn, AHORA - timedelta(days=1))

    def con_filas_rotas(api_key, base_url=None, **kwargs):
        kwargs["progress"](1, 1, 100, 100)
        return [_torrent(i, 1) for i in range(1, 81)] + [{"id": str(i), "attributes": {}} for i in range(81, 101)]

    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", con_filas_rotas)
    assert sync(conn, AHORA) == ("failed", "La lectura está incompleta (80 de 100 subidas): se conserva la anterior")
    assert summary(conn)["totales"]["subidas"] == 100


def test_new_upload_while_paging_does_not_break_reading(conn, tracker, monkeypatch):
    def con_una_de_mas(api_key, base_url=None, **kwargs):
        kwargs["progress"](2, 2, 40, 41)
        return [_torrent(i, 1) for i in range(1, 41)]

    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", con_una_de_mas)
    assert sync(conn, AHORA)[0] == "completed"


# --- Varios trackers: cada uno con su clave, su URL y su cupo ----------------------------------------------------------

@pytest.fixture
def varios(conn, monkeypatch):
    """N.O.B.S y Milnueve con clave y usuario; lo que devuelve cada uno, y con qué se pidió."""
    for t in ("nobs", "mnv"):
        set_setting(conn, f"{t}.api_key", f"clave-{t}")
        set_setting(conn, f"{t}.username", "Kisnov")
    conn.commit()
    estado = {"EMU": [_torrent(1, 10)], "NOBS": [_torrent(1, 2), _torrent(2, 0, seeders=0)], "MNV": [_torrent(9, 1)],
              "pedidos": []}

    def leer(api_key, base_url=None, **kwargs):
        estado["pedidos"].append((api_key, base_url, kwargs["tracker"], kwargs["uploader"]))
        if isinstance(estado[kwargs["tracker"]], Exception):
            raise estado[kwargs["tracker"]]
        return estado[kwargs["tracker"]]

    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", leer)
    return estado


def test_reads_each_tracker_with_a_key_with_its_own_data(conn, varios):
    assert sync(conn, AHORA) == ("completed", "eMuwarez: 1 subidas, 0 sin seeders · N.O.B.S: 2 subidas, "
                                                     "1 sin seeders · Milnueve: 1 subidas, 0 sin seeders")
    assert varios["pedidos"] == [("clave", "https://emu-warez.com", "EMU", "Kisnov"),
                                 ("clave-nobs", "https://nobs.rawsmoke.net", "NOBS", "Kisnov"),
                                 ("clave-mnv", "https://tracker.milnueve.cc", "MNV", "Kisnov")]
    nobs = summary(conn, TRACKERS["nobs"])
    assert nobs["url"] == "https://nobs.rawsmoke.net" and nobs["totales"]["subidas"] == 2
    assert [f["torrent_id"] for f in summary(conn)["torrents"]] == [1] and summary(conn)["totales"]["completados"] == 10


def test_one_trackers_failure_does_not_stop_others_or_delete_its_data(conn, varios):
    sync(conn, AHORA)
    varios["NOBS"] = IntegrationError("N.O.B.S no responde")
    varios["MNV"] = [_torrent(9, 5)]
    estado, texto = sync(conn, AHORA + timedelta(hours=6))
    assert estado == "failed" and "N.O.B.S: N.O.B.S no responde" in texto and "Milnueve: 1 subidas" in texto
    assert summary(conn, TRACKERS["nobs"])["totales"]["subidas"] == 2
    assert summary(conn, TRACKERS["mnv"])["torrents"][0]["completados"] == 5


def test_odd_response_from_a_tracker_does_not_leave_later_ones_unread(conn, varios):
    varios["NOBS"] = ["no es un torrent"]
    estado, texto = sync(conn, AHORA)
    assert estado == "failed" and "N.O.B.S: No se pudieron leer tus subidas: error inesperado" in texto
    assert "Milnueve: 1 subidas" in texto
    assert summary(conn, TRACKERS["mnv"])["totales"]["subidas"] == 1


def test_tracker_without_user_is_skipped(conn, varios):
    set_setting(conn, "mnv.username", "")
    conn.commit()
    estado, texto = sync(conn, AHORA)
    assert estado == "completed" and "Milnueve: Aún no se sabe tu usuario de Milnueve" in texto
    assert [p[2] for p in varios["pedidos"]] == ["EMU", "NOBS"]


def test_moderation_reading_is_per_tracker(conn, varios):
    sync(conn, AHORA)
    lecturas = my_torrents.reading_for_moderation(conn)
    assert {t: ids for t, (_, ids) in lecturas.items()} == {"emu": {1}, "nobs": {1, 2}, "mnv": {9}}


def test_endpoint_returns_each_trackers_own(client, auth_headers, conn, varios):
    sync(conn)
    cuerpo = client.get("/api/estadisticas/mis-subidas?tracker=nobs", headers=auth_headers).json()
    assert cuerpo["url"] == "https://nobs.rawsmoke.net" and cuerpo["totales"]["subidas"] == 2
    assert client.get("/api/estadisticas/mis-subidas", headers=auth_headers).json()["url"] == "https://emu-warez.com"
    assert client.get("/api/estadisticas/mis-subidas?tracker=otro", headers=auth_headers).status_code == 422
