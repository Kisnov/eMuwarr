"""La ficha del torrent de cada subida, el motivo real de un fallo y lo que dicen los avisos."""
from __future__ import annotations

import io
import sys
from unittest.mock import MagicMock, patch

import pytest

from emuwarr.services.upload_execution import (
    _notify_upload_completed,
    _notify_upload_failed,
    _run_uploadrr_subprocess,
    get_upload_job,
)


def _job(conn, status="completed", *, title="Peli", request_title=None, request_url=None):
    cur = conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, request_title, request_url, created_at, updated_at)"
        " VALUES (?, '', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (title, status, status, request_title, request_url),
    )
    conn.commit()
    return cur.lastrowid


def _notificaciones(conn, job_id):
    return conn.execute(
        "SELECT * FROM notifications WHERE entity_type = 'upload_job' AND entity_id = ? ORDER BY id", (job_id,)
    ).fetchall()


def _ejecutar(db_conn, tmp_path, jid, *, returncode, stdout, stderr=""):
    """Corre _run_uploadrr_subprocess con un proceso de mentira que imprime esa salida."""
    proc = MagicMock()
    proc.pid = 4242
    proc.returncode = returncode
    proc.wait.return_value = returncode
    proc.stdout = io.StringIO(stdout)
    proc.stderr = io.StringIO(stderr)
    with patch("subprocess.Popen", return_value=proc):
        _run_uploadrr_subprocess(jid, {
            "executable": "/usr/bin/python3",
            "args": ["/fake/upload.py", "x"],
            "cwd": str(tmp_path),
            "command_preview": "python3 upload.py x",
        }, [])
    return get_upload_job(jid, conn=db_conn)


# ---------------------------------------------------------------------------
# F2 / EJEC-8: la ficha del torrent es la línea `Torrent URL:`
# ---------------------------------------------------------------------------

SALIDA_CON_OTRAS_URLS = (
    "[pixhost] https://t.pixhost.to/thumbs/1/captura.jpg\n"
    "TMDb: https://www.themoviedb.org/movie/550\n"
    "Torrent URL: https://emu-warez.com/torrents/123456\n"
    "Torrent uploaded successfully!\n"
)


def test_una_subida_completada_guarda_la_ficha_y_el_id_del_torrent(db_conn, tmp_path):
    jid = _job(db_conn, "ready")
    job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert job["status"] == "completed"
    assert job["result_url"] == "https://emu-warez.com/torrents/123456"
    assert job["result_torrent_id"] == "123456"
    artefactos = {a["artifact_type"]: a for a in db_conn.execute("SELECT * FROM upload_artifacts WHERE upload_job_id = ?", (jid,))}
    assert artefactos["uploaded_url"]["url"] == "https://emu-warez.com/torrents/123456"
    assert artefactos["torrent_id"]["value"] == "123456"


def test_a_finished_upload_can_ask_its_tracker_for_the_seeders(db_conn, tmp_path, monkeypatch):
    # Through the real run: the page address must be read from the column the run writes.
    from emuwarr.services import emu_torrent_stats
    from emuwarr.services.settings import set_setting

    asked = []
    monkeypatch.setattr(emu_torrent_stats, "emu_get_torrent",
                        lambda key, torrent_id, *a, **kw: asked.append(torrent_id) or {"seeders": 3})
    emu_torrent_stats.olvidar_cache()
    set_setting(db_conn, "emu.api_key", "clave")
    jid = _job(db_conn, "ready")
    _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    stats = emu_torrent_stats.estadisticas_de_la_subida(db_conn, jid)
    emu_torrent_stats.olvidar_cache()
    assert (stats["aplica"], stats["disponible"], stats["seeders"], asked) == (True, True, 3, [123456])


def test_sin_la_linea_fija_no_se_inventa_ninguna_ficha(db_conn, tmp_path):
    jid = _job(db_conn, "ready")
    job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout="TMDb: https://www.themoviedb.org/movie/550\nid: 54321\n")

    assert job["status"] == "completed"
    assert job["result_url"] is None
    assert job["result_torrent_id"] is None


def test_el_aviso_de_subida_completada_enlaza_a_la_ficha_y_nombra_la_peticion(db_conn):
    jid = _job(db_conn, request_title="Dune: Parte Dos", request_url="https://emu-warez.com/requests/9")

    _notify_upload_completed(jid, "https://emu-warez.com/torrents/123456")

    (aviso,) = _notificaciones(db_conn, jid)
    assert aviso["link"] == "https://emu-warez.com/torrents/123456"
    assert "Dune: Parte Dos" in aviso["body"]


# ---------------------------------------------------------------------------
# EJEC-2 / N15: el motivo real del fallo, no el cierre de Uploadrr
# ---------------------------------------------------------------------------

SALIDA_DE_DUPLICADO = (
    "Searching for existing torrents on EMU...\n"
    "Exact size match. Aborting..\n"
    "╭──────────────────── Potential duplicate on EMU ────────────────────╮\n"
    "│ Path: /data/uploads/                                               │\n"
    "│ • Peli.2020.1080p.mkv                                              │\n"
    "╰────────────────────────────────────────────────────────────────────╯\n"
    "╭───────────────────────── Upload Summary ───────────────────────────╮\n"
    "│ Failed Uploads: 1                                                  │\n"
    "╰────────────────────────────────────────────────────────────────────╯\n"
    "                         see you soon ^.<\n"
)


def test_un_fallo_guarda_y_avisa_del_motivo_real(db_conn, tmp_path):
    jid = _job(db_conn, "ready", request_title="Dune: Parte Dos")
    job = _ejecutar(db_conn, tmp_path, jid, returncode=1, stdout=SALIDA_DE_DUPLICADO)

    assert job["status"] == "failed"
    assert job["error_message"] == "Potential duplicate on EMU\nExit code: 1"
    (aviso,) = _notificaciones(db_conn, jid)
    assert "Potential duplicate on EMU" in aviso["body"]
    assert "see you soon" not in aviso["body"]
    assert "Dune: Parte Dos" in aviso["body"]
    assert aviso["link"] is None


def test_un_fallo_tras_subir_el_torrent_conserva_su_ficha_y_la_enlaza(db_conn, tmp_path):
    jid = _job(db_conn, "ready")
    salida = SALIDA_CON_OTRAS_URLS + "Torrent client add failed: boom\n"
    job = _ejecutar(db_conn, tmp_path, jid, returncode=1, stdout=salida)

    assert job["status"] == "failed"
    assert job["result_url"] == "https://emu-warez.com/torrents/123456"
    assert job["result_torrent_id"] == "123456"
    (aviso,) = _notificaciones(db_conn, jid)
    assert aviso["link"] == "https://emu-warez.com/torrents/123456"
    assert "llegó a subirse" in aviso["body"]


def test_un_corte_por_tiempo_tras_subir_el_torrent_conserva_su_ficha_y_la_enlaza(db_conn, tmp_path):
    """El tiempo agotado es una forma normal de fallar tras subir: el tracker ya tiene el torrent."""
    jid = _job(db_conn, "ready")
    codigo = "import time; print('Torrent URL: https://emu-warez.com/torrents/321', flush=True); time.sleep(60)"
    _run_uploadrr_subprocess(jid, {
        "executable": sys.executable,
        "args": ["-c", codigo],
        "cwd": str(tmp_path),
        "command_preview": "python -c ...",
        "timeout": 1,
    }, [])

    job = get_upload_job(jid, conn=db_conn)
    assert job["status"] == "failed" and job["stage"] == "timeout"
    assert job["result_url"] == "https://emu-warez.com/torrents/321"
    assert job["result_torrent_id"] == "321"
    assert job["torrent_subido"] == 1
    (aviso,) = _notificaciones(db_conn, jid)
    assert aviso["link"] == "https://emu-warez.com/torrents/321"
    assert "llegó a subirse" in aviso["body"]


def test_un_corte_por_tiempo_sin_haber_subido_no_inventa_ficha(db_conn, tmp_path):
    jid = _job(db_conn, "ready")
    _run_uploadrr_subprocess(jid, {
        "executable": sys.executable,
        "args": ["-c", "import time; print('Hashing 10%', flush=True); time.sleep(60)"],
        "cwd": str(tmp_path),
        "command_preview": "python -c ...",
        "timeout": 1,
    }, [])

    job = get_upload_job(jid, conn=db_conn)
    assert job["stage"] == "timeout"
    assert job["result_url"] is None and job["torrent_subido"] == 0
    (aviso,) = _notificaciones(db_conn, jid)
    assert aviso["link"] is None


def test_el_aviso_de_fallo_sin_ficha_no_lleva_enlace(db_conn):
    jid = _job(db_conn, "failed")

    _notify_upload_failed(jid, "TMDb ID not found\nExit code: 1")

    (aviso,) = _notificaciones(db_conn, jid)
    assert aviso["link"] is None
    assert "TMDb ID not found" in aviso["body"]


# ---------------------------------------------------------------------------
# A step that fails after the upload succeeded does not turn it into a failed one
# ---------------------------------------------------------------------------

def _bloqueada(*_a, **_k):
    import sqlite3
    raise sqlite3.OperationalError("database is locked")


@pytest.mark.parametrize("paso", [
    "emuwarr.services.upload_execution.ejecucion.mark_phase_done",       # _record_qbit_phase
    "emuwarr.services.upload_execution.ejecucion.qbit_configurado",      # the 'finalizing' marker
    "emuwarr.services.upload_execution.ejecucion.create_upload_artifact",
])
def test_un_fallo_de_la_base_tras_subir_no_la_da_por_fallida(db_conn, tmp_path, paso):
    jid = _job(db_conn, "ready")
    with patch(paso, side_effect=_bloqueada):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert (job["status"], job["stage"]) == ("completed", "finished")
    assert job["error_message"] is None
    assert job["result_url"] == "https://emu-warez.com/torrents/123456"
    avisos = [a["event_type"] for a in _notificaciones(db_conn, jid)]
    assert "upload_failed" not in avisos and "upload_completed" in avisos


def test_un_fallo_del_registro_tras_completarla_no_la_da_por_fallida(db_conn, tmp_path):
    from emuwarr.services.upload_execution import ejecucion

    real = ejecucion.append_upload_log

    def falla_el_final(job_id, level, message, **kw):
        if "Proceso finalizado correctamente" in message:
            _bloqueada()
        return real(job_id, level, message, **kw)

    jid = _job(db_conn, "ready")
    with patch.object(ejecucion, "append_upload_log", side_effect=falla_el_final):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert job["status"] == "completed" and job["error_message"] is None
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)] == ["upload_completed"]


def test_la_excepcion_inesperada_no_pisa_una_subida_ya_terminada(db_conn, tmp_path):
    """The unexpected-exception handler only writes from a status that is not final: here a step after the job
    completed raises."""
    from emuwarr.services.upload_execution import ejecucion

    jid = _job(db_conn, "ready")
    with patch.object(ejecucion, "_check_trailer_and_log", side_effect=RuntimeError("boom")):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert (job["status"], job["stage"]) == ("completed", "finished")
    assert job["error_message"] is None and job["last_error_at"] is None
    assert "upload_failed" not in [a["event_type"] for a in _notificaciones(db_conn, jid)]


def _fase_qbit(conn, jid):
    import json
    estado = json.loads(conn.execute("SELECT progress_json FROM upload_jobs WHERE id = ?", (jid,)).fetchone()[0])
    return {p["key"]: p for p in estado["phases"]}["qbittorrent_add"]["status"]


@pytest.mark.parametrize("gancho", [
    "emuwarr.services.seeding_qbit.olvidar_cache",
    "emuwarr.services.request_readiness.refresh_after_upload",
])
def test_un_paso_tras_guardarla_completada_que_falla_siempre_no_le_quita_el_aviso(db_conn, tmp_path, gancho):
    """A hook that fails every time after the `completed` commit is only logged: the upload still records its
    qBittorrent phase and sends its completion notice."""
    jid = _job(db_conn, "ready")
    with patch(gancho, side_effect=RuntimeError("boom")):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert (job["status"], job["stage"]) == ("completed", "finished")
    assert job["error_message"] is None
    assert _fase_qbit(db_conn, jid) == "done"
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)] == ["upload_completed"]


def test_un_final_que_falla_tras_guardar_completada_sigue_por_la_completada(db_conn, tmp_path):
    """Finalization raises every time after committing `completed`: the row says it is completed, so the completion
    side (qBittorrent phase, notice) runs instead of the failure path."""
    from emuwarr.services.upload_execution import ejecucion

    real = ejecucion._finalize_job_status

    def guarda_y_falla(job_id, estado, **kw):
        real(job_id, estado, **kw)
        raise RuntimeError("boom")

    jid = _job(db_conn, "ready")
    with patch.object(ejecucion, "_finalize_job_status", side_effect=guarda_y_falla):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert (job["status"], job["stage"]) == ("completed", "finished")
    assert job["error_message"] is None and job["last_error_at"] is None
    assert _fase_qbit(db_conn, jid) == "done"
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)] == ["upload_completed"]


@pytest.mark.parametrize("salida, url, torrent_id", [
    (SALIDA_CON_OTRAS_URLS, "https://emu-warez.com/torrents/123456", "123456"),
    ("Torrent uploaded successfully!\n", None, None),
])
def test_un_final_que_no_llega_a_guardarse_sigue_dandola_por_fallida(db_conn, tmp_path, salida, url, torrent_id):
    """The other side: both attempts fail before the commit, so the row is not completed and the failure path runs.
    The tracker did accept it: the row and its notice say so, and it can't be sent again as if it hadn't."""
    from emuwarr.services.upload_execution import ejecucion

    real = ejecucion._finalize_job_status

    def bloqueada_si_completa(job_id, estado, **kw):
        if estado == "completed":
            _bloqueada()
        return real(job_id, estado, **kw)

    jid = _job(db_conn, "ready")
    with patch.object(ejecucion, "_finalize_job_status", side_effect=bloqueada_si_completa):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=salida)

    assert job["status"] == "failed"
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)] == ["upload_failed"]
    assert (job["result_url"], job["result_torrent_id"], job["torrent_subido"]) == (url, torrent_id, 1)
    assert "sí llegó a subirse" in _notificaciones(db_conn, jid)[0]["body"]


@pytest.mark.parametrize("veces, fase", [(1, "failed"), (2, None)])
def test_la_fase_de_qbittorrent_se_apunta_al_segundo_intento(db_conn, tmp_path, veces, fase):
    """«Reenviar» is offered by the failed phase: a write that fails once is repeated; twice, the upload stays
    completed with its notice."""
    from emuwarr.services.upload_execution import ejecucion

    real, fallos = ejecucion.mark_phase_failed, []

    def falla(job_id, stage_key):
        if len(fallos) < veces:
            fallos.append(1)
            _bloqueada()
        return real(job_id, stage_key)

    jid = _job(db_conn, "ready")
    with patch.object(ejecucion, "qbit_configurado", return_value=True), \
            patch.object(ejecucion, "mark_phase_failed", side_effect=falla):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert len(fallos) == veces and job["status"] == "completed"
    assert (_fase_qbit(db_conn, jid) == "failed") is (fase == "failed")
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)][0] == "upload_completed"


def _sin_registro_de_errores(real):
    def registra(job_id, level, message, **kw):
        if level == "error":
            _bloqueada()
        return real(job_id, level, message, **kw)
    return registra


def test_un_timeout_sin_poder_registrarlo_no_pierde_su_aviso(db_conn, tmp_path):
    """Already failed when its log line can't be written: the handler of unexpected errors leaves a finished job
    alone, so the notice has to go out here."""
    from emuwarr.services.upload_execution import ejecucion

    jid = _job(db_conn, "ready")
    with patch.object(ejecucion, "_leer_y_esperar", return_value=(-9, True, [], [])), \
            patch.object(ejecucion, "append_upload_log",
                         side_effect=_sin_registro_de_errores(ejecucion.append_upload_log)):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=-9, stdout="")

    assert (job["status"], job["stage"]) == ("failed", "timeout")
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)] == ["upload_failed"]


def test_una_aprobacion_caducada_sin_poder_registrarla_no_pierde_su_aviso(db_conn, tmp_path):
    from emuwarr.services import intake_folder
    from emuwarr.services.upload_execution import ejecucion

    jid = _job(db_conn, "ready")
    db_conn.execute("UPDATE upload_jobs SET intake_approval = '{}' WHERE id = ?", (jid,))
    db_conn.commit()
    with patch.object(intake_folder, "approval_valid", return_value=False), \
            patch.object(ejecucion, "append_upload_log",
                         side_effect=_sin_registro_de_errores(ejecucion.append_upload_log)):
        job = _ejecutar(db_conn, tmp_path, jid, returncode=0, stdout=SALIDA_CON_OTRAS_URLS)

    assert job["status"] == "failed"
    assert [a["event_type"] for a in _notificaciones(db_conn, jid)] == ["upload_failed"]
