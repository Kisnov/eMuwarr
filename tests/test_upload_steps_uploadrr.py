"""Los pasos que Uploadrr da por terminados (`Step done:`) y el reintento que lo reanuda con `--resume`.

Cubre el contrato con Uploadrr (líneas fijas y flag), que se apunten en el trabajo, lo que el detalle de la subida
enseña y que solo un reintento con los ficheros de la anterior lance `--resume`.
"""
from __future__ import annotations

import json
import time

import pytest

from tests.hilos_de_subida import esperar_hilo_de_subida

from emuwarez_uploadrr.services import upload_steps as sp
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command


def _argv(**kw):
    return build_uploadrr_emu_command(python_path="py", uploadrr_script_path="upload.py", prepared_path="/data/x.mkv",
                                      torrent_name="X", tmdb_id=1, category="movie", **kw)


# ---------------------------------------------------------------------------
# El contrato: flag y líneas
# ---------------------------------------------------------------------------

def test_without_resuming_there_is_no_resume():
    assert "--resume" not in _argv()
    assert "--resume" not in _argv(reanudar=False)


def test_resuming_adds_resume():
    assert _argv(reanudar=True)[-1] == "--resume"


@pytest.mark.parametrize("linea, esperado", [
    ("Step done: screenshots", "screenshots"),
    ("Step done: torrent", "torrent"),
    ("  Step done: torrent  ", "torrent"),
    ("Torrent URL: https://emu-warez.com/torrents/123", "tracker"),
    ("Step done: tracker", None),            # el tracker lo dice la ficha, no esta línea
    ("Step done: screenshots y más", None),
    ("Generating screenshots (2/3)", None),
    ("INFO Step done: torrent", None),       # una línea del registro que lo cite no cuenta
    ("Torrent URL: ", None),
    ("", None),
])
def test_which_line_marks_a_step_done(linea, esperado):
    assert sp.substep_from_line(linea) == esperado


# ---------------------------------------------------------------------------
# Lo guardado y lo que enseña el detalle
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("crudo, esperado", [
    (None, []), ("", []), ("no es json", []), ('{"a": 1}', []), ('"torrent"', []),
    ('["torrent", "screenshots"]', ["screenshots", "torrent"]),     # siempre en el orden de la subida
    ('["torrent", "raro"]', ["torrent"]),
])
def test_reading_substeps_tolerates_anything(crudo, esperado):
    assert sp.read_substeps(crudo) == esperado


def test_substeps_only_hang_off_the_upload_step():
    pasos = {p["clave"]: p for p in sp.steps_for_upload("failed", "running", "running", '["screenshots"]')}
    assert [(s["clave"], s["hecho"]) for s in pasos["subida"]["subpasos"]] == [
        ("screenshots", True), ("torrent", False), ("tracker", False)]
    assert all("subpasos" not in pasos[c] for c in ("nomenclatura", "preparacion", "verificacion"))


def test_with_nothing_recorded_no_substep_is_shown():
    assert sp.upload_substeps("failed", None) == []
    assert sp.upload_substeps("running", "[]") == []


def test_completed_upload_has_all_substeps_done_even_if_not_recorded():
    assert [s["hecho"] for s in sp.upload_substeps("completed", None)] == [True, True, True]


@pytest.mark.parametrize("status, parada, crudo, esperado", [
    ("failed", "running", '["screenshots", "torrent"]', ["Capturas", "Torrent"]),
    ("failed", "running", '["screenshots"]', ["Capturas"]),
    ("cancelled", "finalizing", '["torrent"]', ["Torrent"]),
    ("failed", "running", "[]", []),
    ("failed", "running", None, []),
    # Ya en eMuwarez: reintentar no reanuda nada, chocaría con el duplicado.
    ("failed", "running", '["screenshots", "torrent", "tracker"]', []),
    # Paradas antes de preparar los ficheros no reanudan.
    ("failed", "remux", '["screenshots"]', []),
    ("running", "running", '["screenshots"]', []),
])
def test_what_a_retry_would_not_repeat(status, parada, crudo, esperado):
    assert sp.substeps_it_would_reuse(status, parada, crudo) == esperado


# ---------------------------------------------------------------------------
# La migración (esquema 51)
# ---------------------------------------------------------------------------

@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    yield conn
    conn.close()


def test_migration_adds_columns_and_is_repeatable(db_conn):
    from emuwarez_uploadrr.database import _migrate_upload_jobs_pasos_uploadrr
    columnas = lambda: {f[1] for f in db_conn.execute("PRAGMA table_info(upload_jobs)")}  # noqa: E731
    db_conn.execute("ALTER TABLE upload_jobs DROP COLUMN pasos_uploadrr_json")
    db_conn.execute("ALTER TABLE upload_jobs DROP COLUMN reanuda_uploadrr")
    assert not {"pasos_uploadrr_json", "reanuda_uploadrr"} & columnas()

    _migrate_upload_jobs_pasos_uploadrr(db_conn)
    _migrate_upload_jobs_pasos_uploadrr(db_conn)

    assert {"pasos_uploadrr_json", "reanuda_uploadrr"} <= columnas()
    db_conn.execute("INSERT INTO upload_jobs (title, path, status, created_at, updated_at) "
                    "VALUES ('x', '/x', 'failed', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    fila = db_conn.execute("SELECT pasos_uploadrr_json, reanuda_uploadrr FROM upload_jobs").fetchone()
    assert tuple(fila) == (None, 0)


# ---------------------------------------------------------------------------
# La ejecución real contra el Uploadrr falso
# ---------------------------------------------------------------------------

def _preparar_subida(db_conn, tmp_path, uploadrr_dir, python_path, *, reanuda, pasos=None):
    from emuwarez_uploadrr.services.upload_execution import get_upload_job  # noqa: F401
    for k, v in {"uploadrr.path": str(uploadrr_dir), "uploadrr.python_path": python_path,
                 "tmdb.api_key": "tmdb_secret_abc123", "emu.api_key": "emu_secret_xyz789",
                 "uploadrr.timeout": "30"}.items():
        db_conn.execute("INSERT OR REPLACE INTO settings (key, value, is_secret) VALUES (?, ?, 0)", (k, v))
    prepared = tmp_path / "prepared.mkv"
    prepared.write_bytes(b"\x00" * 16)
    cur = db_conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, source_path, prepared_path, uploadrr_command_json, "
        "reanuda_uploadrr, pasos_uploadrr_json, created_at, updated_at) "
        "VALUES ('T', ?, 'ready', 'preflight', ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(prepared), str(prepared), str(prepared),
         json.dumps({"category": "movie", "tmdb_id": "1", "resolution": "1080p", "title": "T"}), reanuda, pasos))
    db_conn.commit()
    return cur.lastrowid


def _correr(db_conn, jid):
    from emuwarez_uploadrr.services.upload_execution import CONFIRMATION_TOKEN, get_upload_job, start_upload_job
    start_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN, conn=db_conn)
    limite = time.monotonic() + 15
    while time.monotonic() < limite:
        job = get_upload_job(jid, conn=db_conn)
        if job["status"] in ("completed", "failed", "cancelled"):
            esperar_hilo_de_subida(jid)
            return get_upload_job(jid, conn=db_conn)
        time.sleep(0.1)
    raise AssertionError("la subida no terminó")


def _logs(db_conn, jid):
    return [f["message"] for f in db_conn.execute("SELECT message FROM upload_job_logs WHERE upload_job_id = ?", (jid,))]


def test_steps_uploadrr_finishes_are_recorded(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    jid = _preparar_subida(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, reanuda=0)

    job = _correr(db_conn, jid)

    assert job["status"] == "completed"
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent", "tracker"]


def test_failed_upload_keeps_the_steps_it_finished(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    monkeypatch.setenv("FAKE_UPLOADRR_FAIL", "1")
    jid = _preparar_subida(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, reanuda=0)

    job = _correr(db_conn, jid)

    assert job["status"] == "failed"
    # Fallo simulado tras capturas y torrent y antes de subir al tracker.
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent"]
    assert sp.substeps_it_would_reuse(job["status"], job["etapa_parada"], job["pasos_uploadrr_json"]) == ["Capturas", "Torrent"]


def test_only_a_resuming_job_launches_resume(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    jid = _preparar_subida(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, reanuda=1)

    job = _correr(db_conn, jid)

    assert job["status"] == "completed"
    assert any("--resume" in m for m in _logs(db_conn, jid))


@pytest.mark.parametrize("status, parada, crudo, esperado", [
    ("failed", "running", '["screenshots"]', True),
    ("failed", "running", None, True),                  # lo lanzó y no llegó a terminar nada: su tmp es suyo
    ("cancelled", "finalizing", '["screenshots", "torrent"]', True),
    # Falló antes de lanzar Uploadrr: su tmp es de una preparación más vieja.
    ("failed", "verificacion_presubida", '["screenshots"]', False),
    ("failed", "preflight", None, False),
    ("failed", "remux", None, False),
    # Con la ficha ya en eMuwarez no se reanuda.
    ("failed", "running", '["screenshots", "torrent", "tracker"]', False),
    ("running", "running", None, False),
])
def test_when_uploadrr_can_resume(status, parada, crudo, esperado):
    assert sp.uploadrr_can_resume(status, parada, crudo) is esperado


def test_resuming_job_keeps_inherited_steps_if_it_fails_before_finishing_any(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    monkeypatch.setenv("FAKE_UPLOADRR_FAIL_EARLY", "1")
    jid = _preparar_subida(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, reanuda=1,
                           pasos=json.dumps(["screenshots", "torrent"]))

    job = _correr(db_conn, jid)

    assert job["status"] == "failed"
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent"]


def test_non_resuming_job_inherits_nothing(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    monkeypatch.setenv("FAKE_UPLOADRR_FAIL_EARLY", "1")
    jid = _preparar_subida(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, reanuda=0)

    job = _correr(db_conn, jid)

    assert job["status"] == "failed" and sp.read_substeps(job["pasos_uploadrr_json"]) == []
