"""Tests for services/upload_queue.py — the queued-upload orchestration
("Subir a eMuwarez" -> queued job -> turno en "Subidas en paralelo" ->
server-side integrity/nomenclature/remux/start)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.services import upload_queue as uq

pytestmark = pytest.mark.usefixtures("emu_key", "no_english_title")


@pytest.fixture(autouse=True)
def _biblioteca_en_tmp(tmp_path, monkeypatch):
    """Las bibliotecas de estos tests viven en tmp_path, no en /data."""
    from emuwarez_uploadrr.services import uploadrr_contract
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    # Sus MKV son de mentira y mkvmerge no los lee: para el idioma, una pista en castellano.
    from emuwarez_uploadrr.services import mkv_remux
    monkeypatch.setattr(mkv_remux, "idiomas_de_las_pistas", lambda ruta, **k: ["ESP"])


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _movie_with_path(conn, path: str, title: str = "X") -> int:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path, size_bytes,
                                      audio_languages, updated_at)
           VALUES ('movie', ?, 'Disponible', 'Sin petición', 'N/A', ?, 100, 'spa', CURRENT_TIMESTAMP)""",
        (title, path),
    )
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def _queued_job_row(conn, item_id: int, path: str = "") -> int:
    """Insert a 'queued' job row directly, without its thread — lets tests
    drive _run_queued_job() deterministically."""
    cur = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path,
                                     created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (item_id, path, path),
    )
    conn.commit()
    return cur.lastrowid


def test_queue_creates_queued_job_without_a_fixed_wait(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))

    result = uq.queue_upload_for_item(iid, conn=db_conn)
    assert result["status"] == "queued"
    job = result["job"]
    assert job["status"] == "queued"
    # Ya no hay plazo de 60 s: nada que contar hacia atrás.
    assert job.get("queued_until") is None
    assert not hasattr(uq, "QUEUE_GRACE_SECONDS")


def test_queue_persists_checks_snapshot(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    checks = {
        "checks": [
            {"id": "renameable", "label": "Se puede renombrar", "status": "ok", "message": "/x"},
            {"id": "emuwarez", "label": "eMuwarez disponible", "status": "ok", "message": ""},
        ],
        "ready": True,
    }

    result = uq.queue_upload_for_item(iid, checks=checks, conn=db_conn)
    job_id = result["job"]["id"]
    row = db_conn.execute("SELECT checks_snapshot_json FROM upload_jobs WHERE id=?", (job_id,)).fetchone()
    stored = json.loads(row["checks_snapshot_json"])
    assert stored == checks


def _insert_proposal(conn, item_id, title="Movie.2024.1080p", status="valid", huella=True, fields_json=None):
    """Una propuesta guardada. Con `huella` lleva la del elemento actual (sigue
    vigente); sin ella es de reglas viejas y build_nomenclature_proposal la rehace."""
    from datetime import datetime, timezone
    from emuwarez_uploadrr.services import nomenclature as nom
    now = datetime.now(timezone.utc).isoformat()
    raw = None
    if huella:
        item = nom.get_library_item_for_nomenclature(item_id, conn=conn)
        raw = json.dumps({"huella": nom._huella(item)})
    cur = conn.execute(
        """INSERT INTO nomenclature_proposals
           (library_item_id, status, proposed_filename, proposed_title, raw_json, fields_json,
            created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (item_id, status, title, title, raw, fields_json, now, now),
    )
    conn.commit()
    return cur.lastrowid


def test_queue_rehace_la_propuesta_automatica_de_reglas_viejas(db_conn, tmp_path):
    """Una automática bloqueada con reglas viejas no se fija: se rehace."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    vieja = _insert_proposal(db_conn, iid, status="blocked", huella=False)

    result = uq.queue_upload_for_item(iid, conn=db_conn)
    job_id = result["job"]["id"]
    row = db_conn.execute("SELECT nomenclature_proposal_id FROM upload_jobs WHERE id=?",
                          (job_id,)).fetchone()
    assert row["nomenclature_proposal_id"] not in (None, vieja)
    estado = db_conn.execute("SELECT status FROM nomenclature_proposals WHERE id=?", (vieja,)).fetchone()
    assert estado["status"] == "expired"


def test_queue_conserva_la_propuesta_editada_a_mano(db_conn, tmp_path):
    """La editada a mano se respeta aunque no lleve huella."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    manual = _insert_proposal(db_conn, iid, huella=False, fields_json=json.dumps({"title": "X"}))

    result = uq.queue_upload_for_item(iid, conn=db_conn)
    job_id = result["job"]["id"]
    row = db_conn.execute("SELECT nomenclature_proposal_id FROM upload_jobs WHERE id=?",
                          (job_id,)).fetchone()
    assert row["nomenclature_proposal_id"] == manual


def test_comprobacion_previa_no_falla_por_una_propuesta_bloqueada_de_reglas_viejas(db_conn, tmp_path, monkeypatch):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    _insert_proposal(db_conn, iid, status="blocked", huella=False)
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    fallos = []
    monkeypatch.setattr(uq, "_fail", lambda job_id, msg: fallos.append(msg))
    nueva = {"id": 999, "status": "valid"}
    with patch("emuwarez_uploadrr.services.nomenclature.build_nomenclature_proposal",
               return_value=nueva) as build:
        assert uq._check_generic_upload_preconditions(1, iid, False, db_conn) is True
    build.assert_called_once()
    assert fallos == []


def test_comprobacion_previa_falla_si_la_vigente_esta_bloqueada(db_conn, tmp_path, monkeypatch):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    _insert_proposal(db_conn, iid, status="blocked")
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    fallos = []
    monkeypatch.setattr(uq, "_fail", lambda job_id, msg: fallos.append(msg))
    assert uq._check_generic_upload_preconditions(1, iid, False, db_conn) is False
    assert fallos == ["Hay errores en la propuesta de nomenclatura que bloquean la subida."]


def test_queue_pins_and_persists_latest_nomenclature_proposal(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    proposal_id = _insert_proposal(db_conn, iid)

    result = uq.queue_upload_for_item(iid, conn=db_conn)
    job_id = result["job"]["id"]
    row = db_conn.execute(
        "SELECT nomenclature_proposal_id, nomenclature_snapshot_json FROM upload_jobs WHERE id=?",
        (job_id,),
    ).fetchone()
    assert row["nomenclature_proposal_id"] == proposal_id
    assert json.loads(row["nomenclature_snapshot_json"])["id"] == proposal_id


def test_queue_pins_each_track_edit_to_the_track_the_user_saw(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    vista = {"id": 2, "uid": 13, "type": "audio", "codec": "AC-3", "language": "spa", "new_name": "A mano"}
    first = uq.queue_upload_for_item(iid, remux_overrides={2: {"new_name": "A mano"}},
                                     remux_snapshot={"ordered_tracks": [vista]}, conn=db_conn)["job"]["id"]
    saved = {"2": {"new_name": "A mano", "pista": {"uid": 13, "type": "audio", "codec": "AC-3", "language": "spa", "repeated_uid": False}}}
    read = "SELECT remux_overrides_json FROM upload_jobs WHERE id = ?"
    assert json.loads(db_conn.execute(read, (first,)).fetchone()[0]) == saved

    # The first attempt left its own table (another file order, other ids): a retry keeps the pin of what the user saw.
    db_conn.execute("UPDATE upload_jobs SET status = 'failed', remux_snapshot_json = ? WHERE id = ?",
                    (json.dumps({"ordered_tracks": [{**vista, "uid": 12, "language": "eng"}]}), first))
    db_conn.commit()
    retry = uq.queue_retry_for_job(first, conn=db_conn)["job"]["id"]
    assert json.loads(db_conn.execute(read, (retry,)).fetchone()[0]) == saved


def test_queue_persists_remux_overrides_and_snapshot(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    overrides = {5: {"new_name": "Custom.Track.Name", "default_after": True}}
    snapshot = {"ordered_tracks": [{"id": 5, "new_name": "Custom.Track.Name"}]}

    result = uq.queue_upload_for_item(iid, remux_overrides=overrides, remux_snapshot=snapshot, conn=db_conn)
    job_id = result["job"]["id"]
    row = db_conn.execute(
        "SELECT remux_overrides_json, remux_snapshot_json FROM upload_jobs WHERE id=?",
        (job_id,),
    ).fetchone()
    assert json.loads(row["remux_overrides_json"]) == {"5": {"new_name": "Custom.Track.Name", "default_after": True}}
    assert json.loads(row["remux_snapshot_json"]) == snapshot


def test_queue_blocked_when_item_missing(db_conn):
    result = uq.queue_upload_for_item(999999, conn=db_conn)
    assert result["status"] == "blocked"
    assert result["job"] is None


def test_cancel_upload_job_cancels_a_queued_job(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution import cancel_upload_job, get_upload_job

    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    result = uq.queue_upload_for_item(iid, conn=db_conn)
    job_id = result["job"]["id"]

    r = cancel_upload_job(job_id, conn=db_conn)
    assert r["ok"] is True
    job = get_upload_job(job_id, conn=db_conn)
    assert job["status"] == "cancelled"


def test_run_queued_job_fails_fast_when_file_inaccessible(db_conn):
    iid = _movie_with_path(db_conn, "/nope/does/not/exist.mkv")
    job_id = _queued_job_row(db_conn, iid, path="/nope/does/not/exist.mkv")

    uq._run_queued_job(job_id)

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    job = get_upload_job(job_id, conn=db_conn)
    assert job["status"] == "failed"
    assert job["stage"] == "failed"
    assert "no es accesible" in (job["error_message"] or "")


def test_run_queued_job_fails_when_file_outside_allowed_roots(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import uploadrr_contract
    (tmp_path / "medios").mkdir()
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path / "medios")])
    fuera = tmp_path / "fuera" / "Peli.2024.mkv"
    fuera.parent.mkdir()
    fuera.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(fuera))
    job_id = _queued_job_row(db_conn, iid, path=str(fuera))

    uq._run_queued_job(job_id)

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    job = get_upload_job(job_id, conn=db_conn)
    assert job["status"] == "failed"
    assert "fuera de los allowed_roots" in (job["error_message"] or "")
    # Ni renombrado ni enlazado: el fichero sigue como estaba.
    assert [p.name for p in fuera.parent.iterdir()] == ["Peli.2024.mkv"]


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_un_formato_que_uploadrr_no_sube_falla_antes_de_preparar(db_conn, tmp_path):
    """Un reintento o una llamada directa a la API no pasan por las comprobaciones del asistente."""
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    from emuwarez_uploadrr.services.uploadrr_contract import motivo_formato_no_subible
    f = tmp_path / "Peli.2024.avi"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    job_id = _queued_job_row(db_conn, iid, path=str(f))

    with patch.object(uq, "_paso_nombre", side_effect=AssertionError("pasó de las comprobaciones")):
        uq._run_queued_job(job_id)

    job = get_upload_job(job_id, conn=db_conn)
    assert job["status"] == "failed" and job["error_message"] == motivo_formato_no_subible(str(f))


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_un_capitulo_de_un_pack_en_otro_formato_falla_antes_de_preparar(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    from emuwarez_uploadrr.services.uploadrr_contract import motivo_formato_no_subible
    season_id, episode_ids = _seed_season_with_episodes(db_conn, n=2)
    for n, (ep, ext) in enumerate(zip(episode_ids, (".mkv", ".avi")), 1):
        f = tmp_path / f"S01E0{n}{ext}"
        f.write_bytes(b"x" * 100)
        db_conn.execute("UPDATE library_items SET path = ? WHERE id = ?", (str(f), ep))
    db_conn.commit()
    job_id = _queued_job_row(db_conn, season_id)

    with patch.object(uq, "_paso_nombre", side_effect=AssertionError("pasó de las comprobaciones")):
        uq._run_queued_job(job_id)

    job = get_upload_job(job_id, conn=db_conn)
    assert job["status"] == "failed"
    assert job["error_message"] == f"Capítulo 2: {motivo_formato_no_subible(str(tmp_path / 'S01E02.avi'))}"


def test_run_queued_job_releases_concurrency_slot_on_early_failure(db_conn):
    """"Subidas en paralelo" full serialization: _run_queued_job now takes its
    concurrency slot before any preprocessing (not just around the real
    Uploadrr subprocess like before) — a job that fails during that very
    first integrity check (well before ever reaching start_upload_job) must
    still release it, or every failed queued job would permanently eat one
    slot and eventually deadlock the whole queue."""
    from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate
    assert _upload_concurrency_gate._active == 0

    iid = _movie_with_path(db_conn, "/nope/does/not/exist.mkv")
    job_id = _queued_job_row(db_conn, iid, path="/nope/does/not/exist.mkv")

    uq._run_queued_job(job_id)

    assert _upload_concurrency_gate._active == 0


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_run_queued_job_stage_is_nomenclature_before_nomenclature_starts(db_conn, tmp_path):
    """Regression: `upload_jobs.stage` (a separate, older display pipeline
    from progress_json — see upload_execution.compute_progress_phase(), read
    by every "current activity" label as a fallback whenever progress_json
    has no phase in "running" state yet) used to be set to
    "verificacion_presubida" the instant a queued job left the queue, before
    nomenclature had even started — so the UI flashed "Iniciando Uploadrr"
    first instead of "Aplicando nomenclatura" (reported 2026-07-28, right
    after the progress_json phase-order fix shipped for the same underlying
    bug in the Fases table)."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    job_id = _queued_job_row(db_conn, iid, path=str(f))

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    real_check = uq._check_generic_upload_preconditions
    captured = {}

    def spy_check(*args, **kwargs):
        captured["stage"] = get_upload_job(job_id, conn=db_conn)["stage"]
        return real_check(*args, **kwargs)

    with patch.object(uq, "_check_generic_upload_preconditions", side_effect=spy_check):
        uq._run_queued_job(job_id)

    assert captured["stage"] == "nomenclature"


def test_run_queued_job_skipped_when_job_not_queued_anymore(db_conn, tmp_path, monkeypatch):
    """Simulates the cancel-race: if the job's status isn't 'queued' anymore
    by the time the timer fires (e.g. cancelled a moment earlier), the
    orchestrator must not touch the filesystem at all."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    job_id = _queued_job_row(db_conn, iid, path=str(f))
    db_conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (job_id,))
    db_conn.commit()

    called = []
    monkeypatch.setattr(uq, "_mark", lambda *a, **k: called.append((a, k)))

    uq._run_queued_job(job_id)

    assert called == []  # never even reached the integrity stage
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    job = get_upload_job(job_id, conn=db_conn)
    assert job["status"] == "cancelled"  # left untouched


def _failed_job_row(conn, item_id: int, *, status: str = "failed", retry_count: int = 0) -> int:
    cur = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path,
                                     retry_count, created_at, updated_at)
           VALUES (?, ?, ?, 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (item_id, status, status, retry_count),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# queue_retry_for_job — no-confirmation retry straight into 'queued'
# ---------------------------------------------------------------------------

def test_queue_retry_for_job_creates_new_queued_row(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    original_id = _failed_job_row(db_conn, iid, status="failed", retry_count=1)

    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    assert result["status"] == "queued"
    new_job = result["job"]
    assert new_job["id"] != original_id
    assert new_job["status"] == "queued"
    assert new_job.get("queued_until") is None
    assert new_job["retry_of_job_id"] == original_id
    assert new_job["retry_count"] == 2

    # Original job untouched.
    original = db_conn.execute("SELECT status FROM upload_jobs WHERE id=?", (original_id,)).fetchone()
    assert original["status"] == "failed"


def test_queue_retry_carries_forward_manual_nomenclature_and_remux_and_signature(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    proposal_id = _insert_proposal(db_conn, iid)
    original_id = _failed_job_row(db_conn, iid, status="failed")
    db_conn.execute(
        "UPDATE upload_jobs SET nomenclature_proposal_id = ?, remux_overrides_json = ?, descripcion = ?, personal_signature = 1 WHERE id = ?",
        (proposal_id, json.dumps({"5": {"new_name": "Custom", "default_after": True}}), "Demo footer", original_id),
    )
    db_conn.commit()

    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    row = db_conn.execute(
        "SELECT nomenclature_proposal_id, remux_overrides_json, descripcion, personal_signature FROM upload_jobs WHERE id=?",
        (result["job"]["id"],),
    ).fetchone()
    assert row["nomenclature_proposal_id"] == proposal_id
    assert row["personal_signature"] == 1
    assert row["descripcion"] == "Demo footer"
    assert json.loads(row["remux_overrides_json"]) == {"5": {"new_name": "Custom", "default_after": True}}


def test_queue_retry_fija_la_vigente_si_la_del_original_era_de_reglas_viejas(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    vieja = _insert_proposal(db_conn, iid, status="blocked", huella=False)
    original_id = _failed_job_row(db_conn, iid, status="failed")
    db_conn.execute("UPDATE upload_jobs SET nomenclature_proposal_id = ? WHERE id = ?", (vieja, original_id))
    db_conn.commit()

    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    row = db_conn.execute(
        "SELECT nomenclature_proposal_id, nomenclature_snapshot_json FROM upload_jobs WHERE id=?",
        (result["job"]["id"],),
    ).fetchone()
    assert row["nomenclature_proposal_id"] not in (None, vieja)
    assert json.loads(row["nomenclature_snapshot_json"])["id"] == row["nomenclature_proposal_id"]


def test_queue_retry_conserva_la_propuesta_editada_a_mano_aunque_haya_otra_posterior(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    manual = _insert_proposal(db_conn, iid, fields_json=json.dumps({"title": "Mio"}))
    original_id = _failed_job_row(db_conn, iid, status="failed")
    db_conn.execute("UPDATE upload_jobs SET nomenclature_proposal_id = ? WHERE id = ?", (manual, original_id))
    _insert_proposal(db_conn, iid, title="Otra")  # posterior y vigente
    db_conn.commit()

    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    row = db_conn.execute("SELECT nomenclature_proposal_id FROM upload_jobs WHERE id=?",
                          (result["job"]["id"],)).fetchone()
    assert row["nomenclature_proposal_id"] == manual


def test_comprobacion_previa_de_un_reintento_conserva_la_propuesta_manual(db_conn, tmp_path, monkeypatch):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    manual = _insert_proposal(db_conn, iid, fields_json=json.dumps({"title": "Mio"}))
    original_id = _failed_job_row(db_conn, iid, status="failed")
    db_conn.execute("UPDATE upload_jobs SET nomenclature_proposal_id = ? WHERE id = ?", (manual, original_id))
    _insert_proposal(db_conn, iid, title="Otra", status="blocked")  # posterior, bloqueada
    db_conn.commit()
    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    job_id = result["job"]["id"]
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    assert uq._check_generic_upload_preconditions(job_id, iid, False, db_conn) is True
    row = db_conn.execute("SELECT nomenclature_proposal_id FROM upload_jobs WHERE id=?", (job_id,)).fetchone()
    assert row["nomenclature_proposal_id"] == manual


def test_comprobacion_previa_sin_propuesta_guardada_no_crea_ninguna(db_conn, tmp_path, monkeypatch):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    with patch("emuwarez_uploadrr.services.nomenclature.build_nomenclature_proposal") as build:
        assert uq._check_generic_upload_preconditions(1, iid, False, db_conn) is True
    build.assert_not_called()


def test_comprobacion_previa_fija_la_propuesta_rehecha_en_el_trabajo(db_conn, tmp_path, monkeypatch):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    vieja = _insert_proposal(db_conn, iid, huella=False)
    job_id = _failed_job_row(db_conn, iid, status="queued")
    db_conn.execute("UPDATE upload_jobs SET nomenclature_proposal_id = ? WHERE id = ?", (vieja, job_id))
    db_conn.commit()
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    nueva = {"id": vieja + 100, "status": "valid", "proposed_filename": "Nuevo"}
    with patch("emuwarez_uploadrr.services.nomenclature.build_nomenclature_proposal", return_value=nueva):
        assert uq._check_generic_upload_preconditions(job_id, iid, False, db_conn) is True
    row = db_conn.execute("SELECT nomenclature_proposal_id, nomenclature_snapshot_json FROM upload_jobs WHERE id=?",
                          (job_id,)).fetchone()
    assert row["nomenclature_proposal_id"] == vieja + 100
    assert json.loads(row["nomenclature_snapshot_json"])["proposed_filename"] == "Nuevo"


def test_queue_retry_does_not_backfill_nomenclature_for_automatic_job(db_conn, tmp_path):
    """An automatic (staging-pipeline) job never sets nomenclature_proposal_id
    — its absence is the signal a retry uses to keep auto-detecting from
    scratch instead of pinning a specific proposal."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    _insert_proposal(db_conn, iid)  # a proposal exists, but was never pinned to the job
    original_id = _failed_job_row(db_conn, iid, status="failed")

    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    row = db_conn.execute(
        "SELECT nomenclature_proposal_id FROM upload_jobs WHERE id=?", (result["job"]["id"],),
    ).fetchone()
    assert row["nomenclature_proposal_id"] is None


def test_queue_retry_for_job_blocked_when_not_failed_or_cancelled(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    original_id = _failed_job_row(db_conn, iid, status="completed")

    result = uq.queue_retry_for_job(original_id, conn=db_conn)
    assert result["status"] == "blocked"
    assert result["job"] is None


def test_queue_retry_for_job_not_found(db_conn):
    result = uq.queue_retry_for_job(999999, conn=db_conn)
    assert result["status"] == "blocked"


# ---------------------------------------------------------------------------
# _write_snapshot — persisted nomenclature/remux data for
# the job detail page (previously discarded once nomenclature.py/mkv_remux.py
# returned).
# ---------------------------------------------------------------------------

def test_write_snapshot_persists_json(db_conn):
    iid = _movie_with_path(db_conn, "/x/movie.mkv")
    job_id = _queued_job_row(db_conn, iid, path="/x/movie.mkv")

    uq._write_snapshot(job_id, "nomenclature_snapshot_json", {"proposed_filename": "Movie.2024-TAG"}, conn=db_conn)

    row = db_conn.execute("SELECT nomenclature_snapshot_json FROM upload_jobs WHERE id=?", (job_id,)).fetchone()
    assert json.loads(row["nomenclature_snapshot_json"]) == {"proposed_filename": "Movie.2024-TAG"}


# ---------------------------------------------------------------------------
# Season Source/Proveedor/Tag overrides (manual wizard's now-editable season
# fields, no longer read-only) — these fit better next to the other
# season-only tests below.
# ---------------------------------------------------------------------------

def test_queue_upload_for_item_persists_season_overrides(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 10)
    iid = _movie_with_path(db_conn, str(f))
    result = uq.queue_upload_for_item(iid, source_override="BluRay", conn=db_conn)
    job_id = result["job"]["id"]
    row = db_conn.execute("SELECT season_overrides_json FROM upload_jobs WHERE id=?", (job_id,)).fetchone()
    # Not a season — the override is simply ignored (a movie/episode's
    # edits already flow through nomenclature_proposals instead).
    assert row["season_overrides_json"] is None


def test_queue_upload_for_item_persists_season_overrides_for_season(db_conn):
    season_id, _episode_ids = _seed_season_with_episodes(db_conn, n=1)
    result = uq.queue_upload_for_item(
        season_id, source_override="BluRay", tag_override="MYTAG", conn=db_conn,
    )
    job_id = result["job"]["id"]
    row = db_conn.execute("SELECT season_overrides_json FROM upload_jobs WHERE id=?", (job_id,)).fetchone()
    assert json.loads(row["season_overrides_json"]) == {
        "source": "BluRay", "provider": None, "tag": "MYTAG", "title": None,
    }


def test_season_overrides_column_survives_schema_version_short_circuit(db_conn):
    """Regression: init_db() skips its ENTIRE migration cascade once
    app_state.schema_version already matches the current SCHEMA_VERSION
    (a deliberate perf guard — see init_db's own docstring). Adding
    _migrate_upload_jobs_season_overrides without also bumping
    SCHEMA_VERSION meant any server already on the current version never
    ran it at all — confirmed in production: "table upload_jobs has no
    column named season_overrides_json" on every upload (movie, episode,
    AND season, since the column is in that INSERT unconditionally).
    Forcing the cascade to run again (by clearing schema_version, same
    simulation the analogous missing_since regression test uses) must
    still add the column."""
    from emuwarez_uploadrr.database import init_db

    db_conn.execute("DELETE FROM app_state WHERE key = 'schema_version'")
    db_conn.commit()

    init_db(db_conn)

    cols = {row["name"] for row in db_conn.execute("PRAGMA table_info(upload_jobs)").fetchall()}
    assert "season_overrides_json" in cols

    # And queuing a plain movie (not just a season) must not blow up on the
    # column being missing — the real production symptom.
    iid = _movie_with_path(db_conn, "/x/movie.mkv")
    result = uq.queue_upload_for_item(iid, conn=db_conn)
    assert result["status"] == "queued"


def test_run_queued_job_season_forwards_stored_overrides_to_the_plan(db_conn, tmp_path, monkeypatch):
    """Regression: the pack used to be recomputed with no override at all, so
    the files never reflected the user's choice."""
    season_id, episode_ids = _seed_season_with_episodes(db_conn, n=1)
    f = tmp_path / "S01E01.mkv"
    f.write_bytes(b"x" * 100)
    db_conn.execute("UPDATE library_items SET path = ? WHERE id = ?", (str(f), episode_ids[0]))
    db_conn.commit()

    job_id = _queued_job_row(db_conn, season_id, path="")
    db_conn.execute(
        "UPDATE upload_jobs SET season_overrides_json = ? WHERE id = ?",
        (json.dumps({"source": "BluRay", "provider": None, "tag": "MYTAG",
                     "title": "The Tudors", "idiomas": {"2": "spa"}}), job_id),
    )
    db_conn.commit()

    monkeypatch.setattr(uq, "_check_season_integrity", lambda *a, **k: True)
    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", lambda *a, **k: True)

    captured = {}
    import emuwarez_uploadrr.services.season_pack as season_pack_mod

    def fake_plan(season_id_arg, conn=None, *,
                  source_override=None, provider_override=None, tag_override=None,
                  title_override=None, idiomas_audio=None, cancelable=True):
        # Cerrar el asistente no cancela el plan de un trabajo de la cola.
        assert cancelable is False
        captured["source_override"] = source_override
        captured["idiomas_audio"] = idiomas_audio
        captured["provider_override"] = provider_override
        captured["tag_override"] = tag_override
        captured["title_override"] = title_override
        return {"status": "blocked", "errors": ["stop here on purpose"], "episodes": []}

    monkeypatch.setattr(season_pack_mod, "build_season_pack_plan", fake_plan)

    uq._run_queued_job(job_id)

    assert captured == {
        "source_override": "BluRay", "provider_override": None, "tag_override": "MYTAG",
        # The Título dropdown's pick has to survive the round trip through
        # season_overrides_json too — a season has no proposal row to hold it.
        "title_override": "The Tudors",
        # El idioma elegido para la pista sin idioma llega al plan del pack.
        "idiomas_audio": {"2": "spa"},
    }


def _seed_season_with_episodes(conn, n=2):
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status, updated_at)
           VALUES ('series', 'Serie X', 2020, 'Parcial', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)"""
    )
    series_id = cur.lastrowid
    cur = conn.execute(
        """INSERT INTO library_items
           (item_type, title, year, local_status, request_status, nomenclature_status, parent_id, season_number, updated_at)
           VALUES ('season', 'Serie X - Temporada 1', 2020, 'Parcial', 'Sin petición', 'N/A', ?, 1, CURRENT_TIMESTAMP)""",
        (series_id,),
    )
    season_id = cur.lastrowid
    episode_ids = []
    for i in range(1, n + 1):
        cur = conn.execute(
            """INSERT INTO library_items
               (item_type, title, year, local_status, request_status, nomenclature_status,
                parent_id, season_number, episode_number, path, updated_at)
               VALUES ('episode', ?, 2020, 'Disponible', 'Sin petición', 'No adaptada', ?, 1, ?, ?, CURRENT_TIMESTAMP)""",
            (f"Episodio {i}", season_id, i, f"/x/S01E0{i}.mkv"),
        )
        episode_ids.append(cur.lastrowid)
    conn.commit()
    return season_id, episode_ids


# ---------------------------------------------------------------------------
# _find_latest_job_for_item / duplicate-chaining — a fresh "Subir" (or
# Automático) on an item that already has a job (any status, including
# Completado) chains onto it via retry_of_job_id instead of creating an
# unrelated row.
# ---------------------------------------------------------------------------

def test_find_latest_job_for_item_no_jobs(db_conn):
    iid = _movie_with_path(db_conn, "/x/movie.mkv")
    assert uq._find_latest_job_for_item(db_conn, iid) is None


def test_find_latest_job_for_item_returns_tip_of_chain(db_conn):
    iid = _movie_with_path(db_conn, "/x/movie.mkv")
    j1 = _failed_job_row(db_conn, iid, status="completed")
    j2 = _failed_job_row(db_conn, iid, status="failed", retry_count=1)
    db_conn.execute("UPDATE upload_jobs SET retry_of_job_id = ? WHERE id = ?", (j1, j2))
    j3 = _failed_job_row(db_conn, iid, status="cancelled", retry_count=2)
    db_conn.execute("UPDATE upload_jobs SET retry_of_job_id = ? WHERE id = ?", (j2, j3))
    db_conn.commit()

    latest = uq._find_latest_job_for_item(db_conn, iid)
    assert latest["id"] == j3


def test_find_latest_job_for_item_skips_hidden_preparatory_rows(db_conn):
    """A CLI `upload preflight` leaves a 'ready'/'blocked' row the interface hides: a new «Subir» chained onto it hung
    from a row nobody sees (and the visible chain could not be deleted)."""
    iid = _movie_with_path(db_conn, "/x/movie.mkv")
    visible = _failed_job_row(db_conn, iid, status="failed")
    for estado in ("ready", "blocked"):
        _failed_job_row(db_conn, iid, status=estado)

    assert uq._find_latest_job_for_item(db_conn, iid)["id"] == visible


def _hidden_retry_of(conn, item_id: int, parent: int) -> int:
    child = _failed_job_row(conn, item_id, status="ready")
    conn.execute("UPDATE upload_jobs SET retry_of_job_id = ?, stage = 'preflight' WHERE id = ?", (parent, child))
    conn.commit()
    return child


def test_a_new_upload_chains_after_a_hidden_preparatory_retry(db_conn, tmp_path):
    """A hidden 'ready' retry of a failed attempt nothing started: the failed parent was taken as the tip again, and
    the insert refused «Ya se reintentó (subida #B)», pointing at a row the interface hides."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    parent = _failed_job_row(db_conn, iid, status="failed")
    hidden = _hidden_retry_of(db_conn, iid, parent)

    assert uq._find_latest_job_for_item(db_conn, iid)["id"] == hidden
    result = uq.queue_upload_for_item(iid, conn=db_conn)

    assert result["status"] == "queued", result.get("errors")
    assert result["job"]["retry_of_job_id"] == hidden  # one linear chain, never two retries of the parent


def test_a_live_hidden_preparatory_retry_still_blocks_a_new_upload(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    parent = _failed_job_row(db_conn, iid, status="failed")
    hidden = _hidden_retry_of(db_conn, iid, parent)

    with patch.object(uq, "_local_content_owners", return_value={hidden}):  # its pipeline thread still runs
        result = uq.queue_upload_for_item(iid, conn=db_conn)

    assert result["status"] == "blocked"
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs WHERE library_item_id = ?", (iid,)).fetchone()[0] == 2


def test_queue_upload_chains_onto_terminal_job_including_completed(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    original_id = _failed_job_row(db_conn, iid, status="completed", retry_count=0)

    result = uq.queue_upload_for_item(iid, conn=db_conn)
    assert result["status"] == "queued"
    job = result["job"]
    assert job["retry_of_job_id"] == original_id
    assert job["retry_count"] == 1

    original = db_conn.execute("SELECT status FROM upload_jobs WHERE id=?", (original_id,)).fetchone()
    assert original["status"] == "completed"  # untouched


def test_queue_upload_blocked_when_latest_job_is_active(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    _queued_job_row(db_conn, iid, path=str(f))

    result = uq.queue_upload_for_item(iid, conn=db_conn)
    assert result["status"] == "blocked"
    assert "en curso" in result["errors"][0]


def test_reintentar_dos_veces_no_crea_dos_subidas(db_conn, tmp_path):
    """Doble clic en "Reintentar": el original sigue fallido, así que el
    segundo reintento también lo aceptaba y el contenido se subía dos veces."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    original_id = _failed_job_row(db_conn, iid, status="failed")

    primero = uq.queue_retry_for_job(original_id, conn=db_conn)
    segundo = uq.queue_retry_for_job(original_id, conn=db_conn)
    assert primero["status"] == "queued"
    assert segundo["status"] == "blocked"
    assert segundo["job"]["id"] == primero["job"]["id"]
    activos = db_conn.execute(
        "SELECT COUNT(*) FROM upload_jobs WHERE library_item_id = ? AND status = 'queued'", (iid,)
    ).fetchone()[0]
    assert activos == 1


def test_dos_peticiones_a_la_vez_dejan_una_sola_subida(db_conn, tmp_path, monkeypatch):
    """Dos peticiones simultáneas (dos pestañas) leían las dos "no hay nada en
    curso" antes de que ninguna insertara."""
    import threading

    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))

    barrera = threading.Barrier(2)
    original = uq._find_latest_job_for_item

    def leer_y_esperar(conn, item_id, *tracker):
        fila = original(conn, item_id, *tracker)
        barrera.wait(timeout=5)
        return fila

    monkeypatch.setattr(uq, "_find_latest_job_for_item", leer_y_esperar)
    resultados = []
    hilos = [threading.Thread(target=lambda: resultados.append(uq.queue_upload_for_item(iid)["status"]))
             for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert sorted(resultados) == ["blocked", "queued"]
    activos = db_conn.execute(
        "SELECT COUNT(*) FROM upload_jobs WHERE library_item_id = ? AND status = 'queued'", (iid,)
    ).fetchone()[0]
    assert activos == 1


def test_un_reintento_de_una_subida_borrada_entretanto_no_se_encola(db_conn, tmp_path, monkeypatch):
    """The previous attempt is deleted after being read and before the insert: nothing is left hanging from it."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    previa = _failed_job_row(db_conn, iid, status="failed")
    db_conn.commit()
    original = uq._insert_and_start_queued_job

    def borrada_antes(conn, *a, **kw):
        conn.execute("DELETE FROM upload_jobs WHERE id = ?", (previa,))
        conn.commit()
        return original(conn, *a, **kw)

    monkeypatch.setattr(uq, "_insert_and_start_queued_job", borrada_antes)
    resultado = uq.queue_retry_for_job(previa, conn=db_conn)

    assert resultado["status"] == "blocked" and f"#{previa}" in resultado["errors"][0]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# staging ("Automático") — the job appears immediately as 'staging', gets
# its nomenclature/remux/checks previews computed in the background, then is
# promoted into the normal 'queued' flow.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Cancelar mientras se preparan ficheros
# ---------------------------------------------------------------------------

def test_cancelling_while_preparing_marks_the_job_and_stops_it(db_conn, tmp_path):
    """Antes 'preparing' no se podía cancelar: ni el botón ni la API lo
    aceptaban. Si la aplicación se paraba en esa fase, el job se quedaba ahí
    para siempre y no había forma de tocarlo desde la interfaz."""
    from emuwarez_uploadrr.services import upload_queue as uq
    from emuwarez_uploadrr.services.upload_execution import cancel_upload_job

    f = tmp_path / "peli.mkv"
    f.write_bytes(b"x")
    cur = db_conn.execute(
        "INSERT INTO library_items(item_type,title,local_status,path) VALUES ('movie','Peli','Disponible',?)",
        (str(f),))
    item_id = cur.lastrowid
    cur = db_conn.execute(
        """INSERT INTO upload_jobs(library_item_id, title, path, status, stage)
           VALUES (?, 'Peli', ?, 'preparing', 'remux')""", (item_id, str(f)))
    job_id = cur.lastrowid
    db_conn.commit()

    result = cancel_upload_job(job_id, conn=db_conn)
    assert result["ok"] is True
    assert db_conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()["status"] == "cancelled"

    # Y el trabajo que siguiera vivo NO puede resucitarlo al pasar de fase:
    # sin este guardia el job volvía a parecer en marcha después de cancelarlo.
    assert uq._mark(job_id, stage="verificacion_presubida") is False
    assert db_conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()["status"] == "cancelled"
    assert uq.job_was_cancelled(job_id, conn=db_conn) is True


def test_un_job_cancelado_cuenta_como_activo_hasta_que_su_hilo_termina(db_conn, tmp_path):
    """Cancelar en 'preparing' solo marca la fila: el hilo sigue renombrando o
    remuxeando hasta el siguiente punto limpio. Un Reintentar en ese momento
    lanzaba una segunda preparación sobre el mismo fichero."""
    import threading
    from unittest.mock import patch

    f = tmp_path / "peli.mkv"
    f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f))
    job_id = _failed_job_row(db_conn, iid, status="cancelled")

    en_el_paso = threading.Event()
    seguir = threading.Event()

    def preparando(_job_id):
        en_el_paso.set()
        seguir.wait(timeout=5)

    with patch.object(uq, "_run_queued_job", preparando):
        hilo = threading.Thread(target=uq._correr_trabajo, args=(job_id,))
        hilo.start()
        assert en_el_paso.wait(timeout=5)

        assert uq.trabajo_activo(db_conn, iid)["id"] == job_id
        reintento = uq.queue_retry_for_job(job_id, conn=db_conn)
        assert reintento["status"] == "blocked"
        assert "terminando" in reintento["errors"][0]

        seguir.set()
        hilo.join(timeout=5)

    assert uq.trabajo_activo(db_conn, iid) is None


# ---------------------------------------------------------------------------
# Jobs que se quedaron a medias al pararse la aplicación
# ---------------------------------------------------------------------------

def _seed_job(conn, status, stage="remux"):
    cur = conn.execute(
        "INSERT INTO library_items(item_type,title,local_status,path) "
        "VALUES ('movie','Peli','Disponible','/data/peli.mkv')")
    cur = conn.execute(
        """INSERT INTO upload_jobs(library_item_id, title, path, status, stage)
           VALUES (?, 'Peli', '/data/peli.mkv', ?, ?)""", (cur.lastrowid, status, stage))
    conn.commit()
    return cur.lastrowid


def test_interrupted_jobs_are_marked_failed_on_boot(db_conn):
    """Un job en estado activo depende de un hilo o un subproceso de ESTE
    proceso. Si la aplicación acaba de arrancar, ninguno existe: murieron con
    el proceso anterior, pero la fila sobrevivió. Sin esto, un
    `docker compose down` a media subida lo dejaba congelado para siempre."""
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs, ACTIVE_JOB_STATUSES
    ids = {estado: _seed_job(db_conn, estado) for estado in sorted(ACTIVE_JOB_STATUSES)}

    assert reconcile_interrupted_jobs(conn=db_conn) == len(ids)

    for estado, job_id in ids.items():
        row = db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        assert row["status"] == "failed", f"{estado} no se reconcilió"
        # 'failed' y no 'cancelled' porque nadie los canceló: se interrumpieron.
        # Y failed es lo que enciende el botón Reintentar.
        assert "Interrumpido" in (row["error_message"] or "")


def test_a_ready_job_the_pipeline_left_is_failed_on_boot(db_conn):
    """Between preparing and launching Uploadrr the pipeline leaves the row 'ready'. If the app stops right there,
    nothing starts it again, the interface hides it, and it can be neither cancelled nor deleted."""
    from emuwarez_uploadrr.services.upload_execution.comun import ETAPA_ESPERANDO_TURNO
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
    lista = _seed_job(db_conn, "ready", stage="preflight")
    esperando = _seed_job(db_conn, "ready", stage=ETAPA_ESPERANDO_TURNO)
    # A CLI `upload preflight` row (it has preflight_json): `upload start` can still start it.
    cli = _seed_job(db_conn, "ready", stage="preflight")
    bloqueada = _seed_job(db_conn, "blocked", stage="preflight")
    db_conn.execute("UPDATE upload_jobs SET preflight_json = '{}' WHERE id IN (?, ?)", (cli, bloqueada))
    db_conn.commit()

    assert reconcile_interrupted_jobs(conn=db_conn) == 2

    def fila(jid):
        return db_conn.execute("SELECT status, stage, error_message, etapa_parada FROM upload_jobs WHERE id = ?",
                               (jid,)).fetchone()
    for jid in (lista, esperando):
        assert (fila(jid)["status"], fila(jid)["stage"]) == ("failed", "failed")
        assert fila(jid)["error_message"] == "Interrumpido al pararse la aplicación. Puedes reintentar la subida."
        assert fila(jid)["etapa_parada"] == "preflight"  # its retry reuses the prepared files
    assert (fila(cli)["status"], fila(cli)["stage"]) == ("ready", "preflight")
    assert fila(bloqueada)["status"] == "blocked"
    log = db_conn.execute("SELECT message FROM upload_job_logs WHERE upload_job_id = ?", (lista,)).fetchone()
    assert log["message"] == ("La aplicación se detuvo con esta subida preparada y antes de lanzar Uploadrr. Marcada "
                              "como fallida para poder reintentarla.")


def test_a_queued_job_cut_by_a_restart_is_not_said_to_be_half_renamed(db_conn):
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
    queued, running = _seed_job(db_conn, "queued"), _seed_job(db_conn, "running")
    assert reconcile_interrupted_jobs(conn=db_conn) == 2

    def log(jid):
        return db_conn.execute("SELECT message FROM upload_job_logs WHERE upload_job_id = ?", (jid,)).fetchone()[0]
    assert log(queued) == ("La aplicación se detuvo con esta subida en cola, antes de empezarla. Marcada como fallida "
                           "para poder reintentarla.")
    assert "a medio renombrar" in log(running)


def test_reconciling_leaves_finished_jobs_alone(db_conn):
    """Lo que ya terminó no se toca: reconciliar no puede reescribir el
    historial de subidas que salieron bien."""
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
    ids = {estado: _seed_job(db_conn, estado) for estado in ("completed", "failed", "cancelled")}

    assert reconcile_interrupted_jobs(conn=db_conn) == 0

    for estado, job_id in ids.items():
        row = db_conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        assert row["status"] == estado


def test_reconciling_an_empty_queue_is_a_no_op(db_conn):
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
    assert reconcile_interrupted_jobs(conn=db_conn) == 0


def test_the_reconciliation_actually_runs_when_the_app_boots(db_conn, isolated_db):
    """Lo de arriba prueba la función; esto prueba que está enchufada. Un
    arreglo que no se ejecuta no arregla nada."""
    import os
    from fastapi.testclient import TestClient
    from emuwarez_uploadrr.web.app import app
    os.environ["CONFIG_DIR"] = str(isolated_db)
    job_id = _seed_job(db_conn, "preparing")

    # El lifespan (y con él la reconciliación) solo corre al entrar en el
    # contexto del cliente.
    with TestClient(app):
        pass

    row = db_conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    assert row["status"] == "failed"


# ---------------------------------------------------------------------------
# Lo que recibe Uploadrr: el enlace de la carpeta de subidas
# ---------------------------------------------------------------------------

def _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch, *, enlace_duro=True, origen=None, estado_al_fallar=None):
    """Pasa un trabajo por toda la cola (con los pasos pesados simulados) y
    devuelve lo que hay en la fila justo cuando se arranca Uploadrr."""
    import errno
    import os

    from emuwarez_uploadrr.services import upload_folder as cs
    from emuwarez_uploadrr.services.settings import set_setting

    lib = tmp_path / "lib"
    lib.mkdir()
    f = lib / "Movie.2024.mkv"
    f.write_bytes(b"x" * 100)
    monkeypatch.setattr(cs, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    if not enlace_duro:
        def sin_enlace_duro(*a, **k):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        monkeypatch.setattr(cs.os, "link", sin_enlace_duro)

    iid = _movie_with_path(db_conn, str(f))
    db_conn.execute("UPDATE library_items SET prepared_path = ?, tmdb_id = '1' WHERE id = ?", (str(f), iid))
    jid = _queued_job_row(db_conn, iid, str(f))
    (tmp_path / "U").mkdir()
    (tmp_path / "U" / "upload.py").write_text("")
    for k, v in (("emu.api_key", "a"), ("tmdb.api_key", "b"), ("uploadrr.path", str(tmp_path / "U"))):
        set_setting(db_conn, k, v)
    db_conn.commit()

    visto = {}
    plan = {"status": "ready", "source_path": str(origen or f), "nombre": "Película.2024.1080p.mkv",
            "proposal": {"year": 2024, "resolution": "1080p"}}

    def arrancar(job_id, **kw):
        from emuwarez_uploadrr.services.upload_execution import validate_upload_job_start
        fila = db_conn.execute("SELECT prepared_path, status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        visto.update(dict(fila))
        visto["errores"] = validate_upload_job_start(job_id, conn=db_conn)["errors"]
        if estado_al_fallar:
            status, stage = estado_al_fallar
            db_conn.execute("UPDATE upload_jobs SET status = ?, stage = ? WHERE id = ?", (status, stage, job_id))
            db_conn.commit()
            raise RuntimeError("mock launch failure")
        return {"error": None}

    with patch("emuwarez_uploadrr.services.upload_execution.start_upload_job", arrancar), \
         patch("emuwarez_uploadrr.services.nomenclature.build_nomenclature_apply_plan", lambda *a, **k: plan), \
         patch("emuwarez_uploadrr.services.mkv_remux.modo_pistas", lambda c: "ninguno"):
        from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate
        with patch.object(_upload_concurrency_gate, "release", wraps=_upload_concurrency_gate.release) as release:
            uq._run_queued_job(jid)
            if estado_al_fallar:
                release.assert_called_once_with()
    if estado_al_fallar:
        return visto, db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (jid,)).fetchone()
    # La cola cede su plaza al hilo de Uploadrr, que aquí no existe.
    from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate
    _upload_concurrency_gate.release()
    visto["uploads"] = str(tmp_path / "uploads")
    visto["biblioteca"] = str(f)
    assert os.path.exists(str(f))
    return visto


@pytest.mark.usefixtures("ficheros_de_mentira")
@pytest.mark.parametrize(("status", "stage", "expected"), [
    ("ready", "preflight", "failed"),
    ("ready", "queued", "ready"),
    ("running", "running", "running"),
    ("cancelled", "cancelled", "cancelled"),
    ("completed", "completed", "completed"),
])
def test_launch_exception_only_fails_owned_ready_job(db_conn, tmp_path, monkeypatch, status, stage, expected):
    visto, fila = _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch, estado_al_fallar=(status, stage))
    assert visto["status"] == "ready"
    assert fila["status"] == expected
    assert ("mock launch failure" in (fila["error_message"] or "")) == (expected == "failed")
    logs = db_conn.execute("SELECT level, message FROM upload_job_logs WHERE message LIKE '%mock launch failure%'").fetchall()
    assert [row["level"] for row in logs] == {"failed": ["error"], "cancelled": ["warning"]}.get(expected, [])
    if expected == "cancelled":
        assert "Error posterior a la cancelación:" in logs[0]["message"]


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_uploadrr_recibe_el_enlace_de_la_carpeta_de_subidas(db_conn, tmp_path, monkeypatch):
    """_populate_ready escribía en prepared_path la ruta de la biblioteca justo
    después de que el paso anterior dejara ahí el enlace. El enlace lleva un
    nombre en inglés y el original conserva el suyo."""
    visto = _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch)
    assert visto["status"] == "ready"
    assert visto["prepared_path"] == str(Path(visto["uploads"]) / "EMU" / "X.2024.1080p.mkv")
    assert visto["errores"] == []
    assert [p.name for p in Path(visto["biblioteca"]).parent.iterdir()] == ["Movie.2024.mkv"]


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_no_se_enlaza_un_fichero_fuera_de_allowed_roots(db_conn, tmp_path, monkeypatch):
    """La ruta que se enlaza se vuelve a comprobar: no tiene por qué ser la
    misma que pasó la comprobación de integridad."""
    from emuwarez_uploadrr.services import uploadrr_contract
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path / "lib")])
    fuera = tmp_path / "fuera.mkv"
    fuera.write_bytes(b"x" * 100)

    visto = _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch, origen=fuera)
    assert "status" not in visto  # Uploadrr no llega a arrancar
    job = db_conn.execute("SELECT status, error_message FROM upload_jobs").fetchone()
    assert job["status"] == "failed" and "allowed_roots" in job["error_message"]
    assert not (tmp_path / "uploads").exists() or not any((tmp_path / "uploads").iterdir())


def _anotar_los_pasos(monkeypatch, *, cancelar_en: int | None = None) -> list:
    """Apunta cada frontera de la preparación: el `stage` que escribe cada punto
    de cancelación, las filas de Fases que empiezan y terminan, y el arranque de
    Uploadrr. Con `cancelar_en`, ese punto de cancelación (desde 0) se encuentra
    la subida ya cancelada."""
    from emuwarez_uploadrr.services import upload_execution as ue
    pasos: list = []
    marcar, empezar, terminar = uq._mark, ue.mark_phase_started, ue.mark_phase_done

    def mark(job_id, *, stage, **kw):
        if cancelar_en is not None and sum(p[0] == "stage" for p in pasos) == cancelar_en:
            from emuwarez_uploadrr.services.upload_execution import cancel_upload_job
            cancel_upload_job(job_id)
        pasos.append(("stage", stage))
        return marcar(job_id, stage=stage, **kw)

    monkeypatch.setattr(uq, "_mark", mark)
    monkeypatch.setattr(ue, "mark_phase_started", lambda j, f: (pasos.append(("empieza", f)), empezar(j, f)))
    monkeypatch.setattr(ue, "mark_phase_done", lambda j, f: (pasos.append(("termina", f)), terminar(j, f)))
    return pasos


# Lo que hace la preparación de una película de principio a fin, en orden. La
# primera comprobación escribe ya `nomenclature` sin empezar ninguna fila de
# Fases (ver el comentario del paso de comprobación), y «Inicio de Uploadrr» no
# se cierra aquí: lo cierra la salida real de Uploadrr.
PASOS_DE_UNA_PELICULA = [
    ("stage", "nomenclature"),
    ("stage", "nomenclature"), ("empieza", "nomenclature"), ("termina", "nomenclature"),
    ("stage", "remux"), ("empieza", "remux"), ("termina", "remux"),
    ("stage", "verificacion_presubida"), ("empieza", "verificacion_presubida"),
    ("arranca", None),
]


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_la_preparacion_recorre_los_pasos_en_orden(db_conn, tmp_path, monkeypatch):
    pasos = _anotar_los_pasos(monkeypatch)
    visto = _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch)
    if "status" in visto:  # el start_upload_job simulado llegó a llamarse
        pasos.append(("arranca", None))
    assert pasos == PASOS_DE_UNA_PELICULA


@pytest.mark.usefixtures("ficheros_de_mentira")
@pytest.mark.parametrize("punto", range(4))
def test_cancelar_para_la_preparacion_en_el_siguiente_punto(db_conn, tmp_path, monkeypatch, punto):
    """Cancelar en mitad de la preparación solo deja la marca: el trabajo se
    rinde en el siguiente punto de cancelación, sin empezar la fase que venía,
    sin arrancar Uploadrr y soltando su plaza de "Subidas en paralelo"."""
    from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate
    pasos = _anotar_los_pasos(monkeypatch, cancelar_en=punto)
    sueltas = []
    soltar = _upload_concurrency_gate.release
    monkeypatch.setattr(_upload_concurrency_gate, "release", lambda: (sueltas.append(1), soltar()))
    visto = _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch)

    assert "status" not in visto
    hasta = [i for i, p in enumerate(PASOS_DE_UNA_PELICULA) if p[0] == "stage"][punto]
    assert pasos == PASOS_DE_UNA_PELICULA[:hasta + 1]
    job = db_conn.execute("SELECT id, status FROM upload_jobs").fetchone()
    assert job["status"] == "cancelled"
    ultimo = db_conn.execute("SELECT message FROM upload_job_logs WHERE upload_job_id = ? ORDER BY sequence DESC LIMIT 1",
                             (job["id"],)).fetchone()
    assert ultimo["message"] == "Subida cancelada; se detiene la preparación."
    # Una la suelta el trabajo; la otra, _correr_cola_hasta_el_inicio, por el hilo de Uploadrr que no llegó a existir.
    assert len(sueltas) == 2 and _upload_concurrency_gate._active == 0


@pytest.mark.usefixtures("ficheros_de_mentira")
def test_un_enlace_simbolico_en_la_carpeta_de_subidas_vale_para_subir(db_conn, tmp_path, monkeypatch):
    """Con /config y /data en montajes distintos no cabe un enlace duro."""
    import os

    visto = _correr_cola_hasta_el_inicio(db_conn, tmp_path, monkeypatch, enlace_duro=False)
    assert os.path.islink(visto["prepared_path"])
    assert Path(visto["prepared_path"]).is_relative_to(visto["uploads"])
    assert visto["errores"] == []


# ---------------------------------------------------------------------------
# La fase de nomenclatura falla con el motivo, sin tocar nada
# ---------------------------------------------------------------------------

@pytest.mark.usefixtures("ficheros_de_mentira")
@pytest.mark.parametrize("respuesta, esperado", [
    (RuntimeError("boom"), "Error aplicando la nomenclatura: boom"),
    ({"status": "blocked", "errors": ["propuesta bloqueada"]}, "No se pudo aplicar la nomenclatura: propuesta bloqueada"),
])
def test_un_fallo_al_calcular_el_nombre_para_la_subida(db_conn, tmp_path, monkeypatch, respuesta, esperado):
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie_with_path(db_conn, str(f))
    job_id = _queued_job_row(db_conn, iid, path=str(f))
    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", lambda *a, **k: True)

    def plan(*a, **k):
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta
    monkeypatch.setattr("emuwarez_uploadrr.services.nomenclature.build_nomenclature_apply_plan", plan)

    uq._run_queued_job(job_id)

    job = db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    assert job["status"] == "failed" and esperado in job["error_message"]
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".mkv"] == ["movie.mkv"]


def test_un_fallo_al_calcular_el_pack(db_conn, monkeypatch):
    season_id, _ids = _seed_season_with_episodes(db_conn, n=1)
    job_id = _queued_job_row(db_conn, season_id, path="")
    monkeypatch.setattr(uq, "_check_season_integrity", lambda *a, **k: True)
    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", lambda *a, **k: True)

    def plan(*a, **k):
        raise RuntimeError("boom")
    import emuwarez_uploadrr.services.season_pack as season_pack_mod
    monkeypatch.setattr(season_pack_mod, "build_season_pack_plan", plan)

    uq._run_queued_job(job_id)

    job = db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    assert job["status"] == "failed"
    assert "Error aplicando la nomenclatura del pack de temporada: boom" in job["error_message"]


def test_preparar_el_fichero_cuenta_el_idioma_elegido(tmp_path, monkeypatch):
    """Si lo único que cambia es el idioma de una pista sin idioma, el plan que
    decide si se editan las pistas tiene que verlo; si no, no se escribe."""
    from emuwarez_uploadrr.services import mkv_remux

    class _Visto(Exception):
        pass

    def _plan(*a, **kw):
        raise _Visto(kw)
    monkeypatch.setattr(mkv_remux, "build_remux_plan", _plan)
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": True, "data": {"tracks": [
        {"id": 5, "type": "audio", "codec": "AAC", "properties": {"uid": 7, "language": "und"}}]}})
    origen = tmp_path / "peli.mkv"
    origen.write_bytes(b"x")
    vista = {"uid": 7, "type": "audio", "codec": "AAC", "language": "und"}
    with pytest.raises(_Visto) as visto:
        uq._preparar_fichero(1, 1, str(origen), str(tmp_path / "subida.mkv"), "solo_renombrar", None,
                             overrides={"5": {"language": "spa", "pista": vista}})
    assert visto.value.args[0]["idiomas"] == {5: "spa"}
