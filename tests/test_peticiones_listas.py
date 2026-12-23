"""One definition of a request you can fill («Lista para subir» in Requests, frontend `utils/peticiones.ts`): the Panel,
the notice, the counters and the batch selection agree with it; another tracker's rules decide its readiness; and your
own upload for a request closes it."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from emuwarez_uploadrr.models import RequestItem
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.request_readiness import (
    READY_STATUSES, evaluate_request_readiness, get_dashboard_readiness_counts, refresh_request_readiness,
    requests_of_upload,
)
from emuwarez_uploadrr.services.requests import (
    _compatible_request_ids, match_all_requests, match_single_request, upsert_request,
)


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    yield conn
    conn.close()


def _temporada(conn, *, spanish_ok=1, episodios=("Disponible", "Disponible")):
    serie = conn.execute("INSERT INTO library_items(item_type,title,local_status,tmdb_id) "
                         "VALUES ('series','Serie','Disponible','88')").lastrowid
    estado = "Parcial" if "Faltante" in episodios else "Disponible"
    temporada = conn.execute(
        "INSERT INTO library_items(item_type,title,local_status,parent_id,season_number,tmdb_id,has_spanish_ok,"
        "file_exists) VALUES ('season','T1',?,?,1,'88',?,1)", (estado, serie, spanish_ok)).lastrowid
    for n, st in enumerate(episodios, start=1):
        conn.execute("INSERT INTO library_items(item_type,title,local_status,parent_id,season_number,episode_number,"
                     "resolution,source,file_exists) VALUES ('episode','E',?,?,1,?,'1080p','WEB-DL',1)",
                     (st, temporada, n))
    conn.commit()
    return serie, temporada


def _peticion_de_temporada(conn, emu_id="p1", **kw):
    return upsert_request(conn, RequestItem(id=None, emu_id=emu_id, title="Serie", category="Series", tmdb_id="88",
                                            req_scope="season", req_season=1, **kw))


def _pelicula(conn, **campos):
    datos = {"item_type": "movie", "title": "Amelie", "year": 2001, "local_status": "Disponible", "tmdb_id": "194",
             "resolution": "1080p", "source": "WEB-DL", "file_exists": 1, "nomenclature_status": "Correcta",
             "has_spanish_ok": 1, **campos}
    cur = conn.execute(f"INSERT INTO library_items({','.join(datos)}) VALUES ({','.join('?' * len(datos))})",
                       tuple(datos.values()))
    conn.commit()
    return cur.lastrowid


def _peticion_de_pelicula(conn, tracker="emu", emu_id="m1", created_at=None, **kw):
    return upsert_request(conn, RequestItem(id=None, emu_id=emu_id, title="Amelie", category="Movies", tmdb_id="194",
                                            created_at=created_at, **kw), tracker=trackers.obtener(tracker))


def _preparacion(conn, req_id):
    return conn.execute("SELECT readiness_status FROM request_items WHERE id = ?", (req_id,)).fetchone()[0]


# ---------------------------------------------------------------------------
# One definition of «ready»
# ---------------------------------------------------------------------------

def test_ready_statuses_are_the_requests_page_ready_group():
    """READY_STATUSES is exactly what the frontend groups under «Lista para subir» (GRUPO_POR_PREPARACION)."""
    source = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "utils" / "peticiones.ts").read_text("utf-8")
    block = source.split("const GRUPO_POR_PREPARACION", 1)[1].split("}", 1)[0]
    assert set(re.findall(r"(\w+): 'lista'", block)) == READY_STATUSES


def test_a_season_with_episodes_missing_is_not_recommended_nor_announced(db_conn):
    """Its match says Compatible (what it has meets what was asked), but Requests lists it as «Parcial»: the Panel
    and the «Contenido compatible» notice leave it out too."""
    from emuwarez_uploadrr.services.library import get_dashboard_recommendations
    _temporada(db_conn, episodios=("Disponible", "Faltante"))
    req_id = _peticion_de_temporada(db_conn)
    match_all_requests(db_conn)
    refresh_request_readiness(db_conn)

    assert db_conn.execute("SELECT status FROM request_matches").fetchone()[0] == "Compatible"
    assert _preparacion(db_conn, req_id) == "partially_available"
    assert [r for r in get_dashboard_recommendations(db_conn) if r["rec_group"] == 1] == []
    assert req_id not in _compatible_request_ids(db_conn)


def test_a_complete_season_is_recommended_and_announced(db_conn):
    from emuwarez_uploadrr.services import notification_center as nc
    from emuwarez_uploadrr.services.library import get_dashboard_recommendations
    _temporada(db_conn)
    req_id = _peticion_de_temporada(db_conn)
    match_all_requests(db_conn)

    assert _preparacion(db_conn, req_id) in READY_STATUSES
    assert [r["rec_request_id"] for r in get_dashboard_recommendations(db_conn) if r["rec_group"] == 1] == [req_id]
    assert _compatible_request_ids(db_conn) == {req_id}
    avisos = [n for n in nc.list_notifications(db_conn, limit=50) if n["event_type"] == "request_match_found"]
    assert [n["entity_id"] for n in avisos] == [req_id]


def test_the_cli_match_announces_only_the_new_ones(db_conn, isolated_db):
    """`requests match` handed the notice the requests that were already compatible, not the new ones."""
    from argparse import Namespace
    from emuwarez_uploadrr import cli
    from emuwarez_uploadrr.services import notification_center as nc
    args = Namespace(db=str(isolated_db / "emuwarez_uploadrr.db"), requests_command="match")

    def announced():
        return [n["entity_id"] for n in nc.list_notifications(db_conn, limit=50)
                if n["event_type"] == "request_match_found"]

    _temporada(db_conn)
    db_conn.commit()
    assert cli.cmd_requests(args) == 0
    assert announced() == []
    req_id = _peticion_de_temporada(db_conn)
    db_conn.commit()
    assert cli.cmd_requests(args) == 0
    assert announced() == [req_id]
    db_conn.execute("DELETE FROM notifications")
    db_conn.commit()
    assert cli.cmd_requests(args) == 0
    assert announced() == []


def test_the_cli_marks_a_request_as_reviewed(db_conn, isolated_db):
    from argparse import Namespace
    from emuwarez_uploadrr import cli
    req_id = upsert_request(db_conn, RequestItem(id=None, emu_id="review-1", title="Review Me"))
    db_conn.commit()

    def mark(request_id):
        return cli.cmd_requests(Namespace(
            db=str(isolated_db / "emuwarez_uploadrr.db"), requests_command="mark-reviewed", id=request_id))

    assert mark(99999) == 1
    reviewed = "SELECT reviewed_at FROM request_items WHERE id = ?"
    assert db_conn.execute(reviewed, (req_id,)).fetchone()[0] is None
    assert mark(req_id) == 0
    assert db_conn.execute(reviewed, (req_id,)).fetchone()[0]


def test_the_notice_only_announces_requests_you_can_fill(db_conn):
    """The sync's «Contenido compatible» is computed after the readiness: an incomplete season is not announced."""
    from emuwarez_uploadrr.services import notification_center as nc
    from emuwarez_uploadrr.services.requests import volver_a_cruzar_tras_la_biblioteca
    _temporada(db_conn, episodios=("Disponible", "Faltante"))
    _peticion_de_temporada(db_conn)

    volver_a_cruzar_tras_la_biblioteca(db_conn)

    assert [n for n in nc.list_notifications(db_conn, limit=50) if n["event_type"] == "request_match_found"] == []


def test_the_widget_counts_every_ready_status(db_conn):
    """«Lista para subir» also takes the ones whose file or name the wizard still prepares."""
    for n, status in enumerate(("ready_to_upload", "preflight_needed", "needs_nomenclature", "partially_available")):
        req_id = _peticion_de_pelicula(db_conn, emu_id=f"w{n}")
        db_conn.execute("INSERT INTO request_readiness(request_item_id, status) VALUES (?, ?)", (req_id, status))
    db_conn.commit()
    assert get_dashboard_readiness_counts(db_conn)["requests_ready_to_upload"] == 3


def test_unknown_castilian_does_not_block_the_season_pack(db_conn):
    """Nothing read yet is not «no Castilian»: the match stays Compatible and the upload's checks decide."""
    _temporada(db_conn, spanish_ok=None)
    _peticion_de_temporada(db_conn)
    match_all_requests(db_conn)
    fila = db_conn.execute("SELECT status, reasons FROM request_matches").fetchone()
    assert fila["status"] == "Compatible", fila["reasons"]


# ---------------------------------------------------------------------------
# Another tracker's rules
# ---------------------------------------------------------------------------

def test_an_english_only_tracker_refuses_a_spanish_dub_even_with_castilian(db_conn):
    _pelicula(db_conn, audio_languages="Español", original_language="fr")
    req_id = _peticion_de_pelicula(db_conn, tracker="dark")
    resultado = evaluate_request_readiness(req_id, db_conn)
    assert resultado["status"] == "not_allowed"
    assert "DarkPeers" in resultado["blockers"][0]


def test_a_banned_group_is_refused_whatever_the_languages(db_conn):
    _pelicula(db_conn, audio_languages="Español", release_group="EVO")
    req_id = _peticion_de_pelicula(db_conn, tracker="lt")
    resultado = evaluate_request_readiness(req_id, db_conn)
    assert resultado["status"] == "not_allowed"
    assert "EVO" in resultado["blockers"][0]


def test_emuwarez_keeps_its_castilian_rule(db_conn):
    _pelicula(db_conn, audio_languages="Español", release_group="EVO")
    req_id = _peticion_de_pelicula(db_conn)
    assert evaluate_request_readiness(req_id, db_conn)["status"] in READY_STATUSES


# ---------------------------------------------------------------------------
# Your own upload closes the request
# ---------------------------------------------------------------------------

def _subida(conn, item_id, *, status="completed", tracker="emu", request_item_id=None, created_at="2026-12-01 10:00:00",
            torrent_subido=0, fingerprints="{}"):
    """`fingerprints`: the fingerprints of what it prepared (`{}`: rows without a file path, so nothing to compare)."""
    cur = conn.execute(
        "INSERT INTO upload_jobs(library_item_id, title, path, status, tracker, request_item_id, created_at, "
        "torrent_subido, huellas_preparacion_json) VALUES (?, 'Amelie', '/data/a.mkv', ?, ?, ?, ?, ?, ?)",
        (item_id, status, tracker, request_item_id, created_at, torrent_subido, fingerprints))
    conn.commit()
    return cur.lastrowid


@pytest.mark.parametrize("status, torrent_subido, esperado", [
    ("completed", 0, "uploaded"),
    ("failed", 1, "uploaded"),  # on the tracker; qBittorrent failed afterwards
    ("running", 0, "uploading"),
    ("queued", 0, "uploading"),
    ("failed", 0, "ready_to_upload"),
    ("cancelled", 0, "ready_to_upload"),
])
def test_an_upload_linked_to_the_request_closes_it(db_conn, status, torrent_subido, esperado):
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn)
    _subida(db_conn, item, status=status, request_item_id=req_id, torrent_subido=torrent_subido)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == esperado


def test_a_job_waiting_for_its_slot_counts_as_uploading(db_conn):
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn)
    job = _subida(db_conn, item, status="ready", request_item_id=req_id)
    db_conn.execute("UPDATE upload_jobs SET stage = 'queued' WHERE id = ?", (job,))
    db_conn.commit()
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploading"


def test_an_upload_of_another_matching_copy_closes_it_too(db_conn):
    """Radarr and Radarr 4K: an upload of the copy that is not the best candidate still fills the request."""
    _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    other = _pelicula(db_conn, resolution="720p")
    req_id = _peticion_de_pelicula(db_conn)
    _subida(db_conn, other)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploaded"


def test_an_upload_of_a_copy_below_what_was_asked_does_not_close_it(db_conn):
    """A 2160p request with a 2160p and a 720p copy: uploading the 720p one doesn't fill it, the 2160p one does."""
    uhd = _pelicula(db_conn, resolution="2160p", prepared_path="/data/prepared/a.mkv")
    hd = _pelicula(db_conn, resolution="720p")
    req_id = _peticion_de_pelicula(db_conn, requested_resolution="2160p")
    _subida(db_conn, hd)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "ready_to_upload"
    _subida(db_conn, uhd)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploaded"


def test_an_upload_of_a_file_since_replaced_does_not_close_it(db_conn, tmp_path):
    """A 720p upload, then Radarr upgrades that same row to the 2160p asked for: the old upload doesn't fill it."""
    import json
    import os
    from emuwarez_uploadrr.services.upload_queue import _huella_de
    media_file = tmp_path / "a.mkv"
    media_file.write_bytes(b"720p")
    item = _pelicula(db_conn, resolution="2160p", path=str(media_file), prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn, requested_resolution="2160p")
    job = _subida(db_conn, item)
    db_conn.execute("UPDATE upload_jobs SET huellas_preparacion_json = ? WHERE id = ?",
                    (json.dumps({"a.mkv": _huella_de(str(media_file))}), job))
    db_conn.commit()
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploaded"
    media_file.write_bytes(b"2160p, a different file")
    os.utime(media_file, ns=(1, 1))
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "ready_to_upload"


def test_an_unlinked_upload_without_fingerprints_does_not_close_it(db_conn):
    """From before they were recorded: what it uploaded can't be checked against what was asked, so only a linked
    upload (or the tracker) closes the request."""
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn)
    _subida(db_conn, item, fingerprints=None)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "ready_to_upload"
    _subida(db_conn, item, fingerprints=None, request_item_id=req_id)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploaded"


def test_a_queued_unlinked_upload_without_fingerprints_is_uploading(db_conn):
    """Queued from the library, it hasn't prepared yet, so it has no fingerprints; it will upload the row's current
    file. Once it finished, it closes the request only with them."""
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn)
    job = _subida(db_conn, item, status="queued", fingerprints=None)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploading"
    db_conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job,))
    db_conn.commit()
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "ready_to_upload"


def test_an_upload_of_an_incomplete_season_of_a_banned_group_does_not_close_it(db_conn):
    """Its status is «excluded_group», not «partially_available»: it still isn't the season asked for."""
    _, temporada = _temporada(db_conn, episodios=("Disponible", "Faltante"))
    db_conn.execute("UPDATE library_items SET release_group = 'HDZ' WHERE parent_id = ? OR id = ?",
                    (temporada, temporada))
    db_conn.commit()
    req_id = _peticion_de_temporada(db_conn)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "excluded_group"
    _subida(db_conn, temporada, status="queued")
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "excluded_group"


def test_an_upload_of_the_series_does_not_close_a_request_for_a_missing_season(db_conn):
    serie, _ = _temporada(db_conn)
    req_id = upsert_request(db_conn, RequestItem(id=None, emu_id="p2", title="Serie", category="Series", tmdb_id="88",
                                                 req_scope="season", req_season=2))
    _subida(db_conn, serie)
    assert evaluate_request_readiness(req_id, db_conn)["status"] not in ("uploaded", "uploading")


def test_an_upload_closes_its_requests_when_it_starts(db_conn, monkeypatch):
    """A readiness pass while the job sat in 'ready' before launching left the request open: waiting for its slot
    and launching refresh it again, not only the end."""
    from emuwarez_uploadrr.services import request_readiness, upload_states
    llamadas = []
    monkeypatch.setattr(request_readiness, "refresh_after_upload", llamadas.append)
    monkeypatch.setattr(upload_states, "connect", lambda: _SinCerrar(db_conn))
    job = _subida(db_conn, _pelicula(db_conn), status="ready")
    upload_states.escribir_estado(job, salvo=(), stage="preflight")
    assert llamadas == []
    upload_states.escribir_estado(job, salvo=(), stage="queued")
    upload_states.escribir_estado(job, salvo=(), status="running", stage="running", started_at="2026-12-09 10:00:00")
    upload_states.escribir_estado(job, salvo=(), status="running", stage="config_staging")
    assert llamadas == [job, job]


class _SinCerrar:
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass


def test_requests_of_upload_find_a_match_not_evaluated_yet(db_conn):
    item = _pelicula(db_conn)
    req_id = _peticion_de_pelicula(db_conn)
    match_all_requests(db_conn)
    db_conn.execute("DELETE FROM request_candidates")
    db_conn.commit()
    assert requests_of_upload(db_conn, _subida(db_conn, item)) == {req_id}


def test_an_unlinked_upload_of_the_same_row_counts_only_after_the_request(db_conn):
    """An upload of that row from Library counts too, but not one older than the request: that is what the tracker
    already had when someone asked for it (another variant)."""
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn, created_at="2026-11-01T00:00:00+00:00")
    _subida(db_conn, item, created_at="2026-10-01 10:00:00")
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "ready_to_upload"
    _subida(db_conn, item, created_at="2026-11-02 10:00:00")
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "uploaded"


def test_an_upload_to_another_tracker_does_not_close_it(db_conn):
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn)
    _subida(db_conn, item, tracker="nobs")
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "ready_to_upload"


def test_a_filled_request_stays_filled_after_your_upload(db_conn):
    item = _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    req_id = _peticion_de_pelicula(db_conn)
    db_conn.execute("UPDATE request_items SET emu_status = 'filled' WHERE id = ?", (req_id,))
    _subida(db_conn, item, request_item_id=req_id)
    assert evaluate_request_readiness(req_id, db_conn)["status"] == "filled"


def test_requests_of_upload_are_the_linked_one_and_those_of_its_tracker_on_its_row(db_conn):
    serie, temporada = _temporada(db_conn)
    emu_req = _peticion_de_temporada(db_conn)
    nobs_req = upsert_request(db_conn, RequestItem(id=None, emu_id="n1", title="Serie", category="Series",
                                                   tmdb_id="88", req_scope="season", req_season=1),
                              tracker=trackers.obtener("nobs"))
    match_all_requests(db_conn)
    refresh_request_readiness(db_conn)
    job = _subida(db_conn, temporada)
    assert requests_of_upload(db_conn, job) == {emu_req}
    linked = _subida(db_conn, temporada, tracker="nobs", request_item_id=nobs_req)
    assert requests_of_upload(db_conn, linked) == {nobs_req}


def test_rematching_one_request_refreshes_its_readiness(db_conn):
    """«Volver a cruzar» from the detail: the verdict follows the new match instead of keeping the old group."""
    req_id = _peticion_de_pelicula(db_conn)
    refresh_request_readiness(db_conn)
    assert _preparacion(db_conn, req_id) == "no_local_match"
    _pelicula(db_conn, prepared_path="/data/prepared/a.mkv")
    match_single_request(db_conn, req_id)
    assert _preparacion(db_conn, req_id) == "ready_to_upload"
