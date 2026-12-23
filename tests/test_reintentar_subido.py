"""An upload whose torrent already reached its tracker (`torrent_subido`) but then failed or was cancelled is not retried
(that would upload the same torrent again: «Reenviar a qBittorrent» seeds it). Plus the guards around retrying and
cancelling that keep a finished upload's outcome and the retry chain intact."""
from __future__ import annotations

import os
import stat

import pytest

from emuwarez_uploadrr.database import connect, db_path
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import (
    CONFIRMATION_TOKEN,
    cancel_upload_job,
    get_upload_job,
    retry_upload_job,
)
from emuwarez_uploadrr.services.upload_execution import ciclo_de_vida, ejecucion
from emuwarez_uploadrr.services.uploadrr_events import events_path, prepare_file
from tests.test_uploadrr_events import (  # noqa: F401
    CLIENTE_OK, HASTA_EL_POST, RESULTADO_OK, SUBIDO_G, _esperar, _fase, _lanzar, _mensajes, db_conn,
)
from tests.test_subida_por_tracker import _fila, _peli, _trabajo
from tests.test_also_upload import sin_hilos  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("emu_key")

_FIXTURES_COMPARTIDAS = (db_conn, sin_hilos)

YA_ESTA = "ya está en"
URL = "https://fake-emu.invalid.test/torrents/7"


def _subida_con_torrent(db_conn, tmp_path, status="failed", **datos):
    """A finished upload whose torrent is on the tracker (Uploadrr died, timed out or was cancelled after `subido`),
    with what «Reenviar a qBittorrent» needs: the torrent's id and the prepared file."""
    preparado = tmp_path / "subidas" / "A.mkv"
    preparado.parent.mkdir(exist_ok=True)
    preparado.write_bytes(b"x")
    datos = {"result_torrent_id": "7", "prepared_path": str(preparado), "torrent_subido": 1, **datos}
    return _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status=status, stage=status,
                    result_url=URL, huellas_preparacion_json="{}", **datos)


def _reintentos(db_conn, jid):
    return db_conn.execute("SELECT COUNT(*) FROM upload_jobs WHERE retry_of_job_id = ?", (jid,)).fetchone()[0]


# ---------------------------------------------------------------------------
# Retrying one whose torrent is already on the tracker
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_queue_retry_refuses_an_upload_whose_torrent_is_on_the_tracker(db_conn, tmp_path, sin_hilos, status):
    jid = _subida_con_torrent(db_conn, tmp_path, status)
    for kwargs in ({}, {"confirmar_incierta": True}, {"desde_el_principio": True}):
        r = uq.queue_retry_for_job(jid, conn=db_conn, **kwargs)
        assert r["status"] == "blocked" and YA_ESTA in r["errors"][0] and "Reenviar a qBittorrent" in r["errors"][0]
    assert _reintentos(db_conn, jid) == 0


def test_the_retry_api_refuses_it_and_says_it_has_the_torrent(client, auth_headers, db_conn, tmp_path, sin_hilos):
    jid = _subida_con_torrent(db_conn, tmp_path)
    r = client.post(f"/api/uploads/{jid}/retry-queued?confirmar_incierta=true", headers=auth_headers)
    assert r.status_code == 400 and YA_ESTA in r.json()["detail"]["message"]
    assert client.get(f"/api/uploads/{jid}", headers=auth_headers).json()["torrent_subido"] is True
    assert _reintentos(db_conn, jid) == 0


def test_a_failed_upload_without_its_torrent_is_still_retried(db_conn, tmp_path, sin_hilos):
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="failed", stage="failed")
    assert uq.queue_retry_for_job(jid, conn=db_conn)["status"] == "queued"


def test_the_legacy_retry_refuses_it(db_conn, tmp_path):
    jid = _subida_con_torrent(db_conn, tmp_path)
    r = retry_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN, confirmar_incierta=True)
    assert r["ok"] is False and r["error"] == "blocked" and YA_ESTA in r["message"]
    assert _reintentos(db_conn, jid) == 0


def test_retrying_a_batch_skips_it_with_its_reason(db_conn, tmp_path, sin_hilos):
    from emuwarez_uploadrr.services import batches
    jid = _subida_con_torrent(db_conn, tmp_path, lote_id="0123456789ab")
    r = batches.retry_failed(db_conn, "0123456789ab")
    assert r["reintentadas"] == 0 and r["saltadas"][0]["job_id"] == jid and YA_ESTA in r["saltadas"][0]["errors"][0]
    assert _reintentos(db_conn, jid) == 0


def test_uploading_it_again_asks_first(db_conn, tmp_path, sin_hilos):
    jid = _subida_con_torrent(db_conn, tmp_path)
    iid = _fila(db_conn, jid)["library_item_id"]
    r = uq.queue_upload_for_item(iid, conn=db_conn)
    assert r["status"] == "incierta" and r["job"] is None and "ya subió su torrent" in r["errors"][0]
    assert r["incierta_job_id"] == jid
    assert uq.queue_upload_for_item(iid, conn=db_conn, confirmar_incierta=True, confirmado_job_id=jid,
                                    confirmado_ya_subido=True)["status"] == "queued"


def test_a_confirmation_only_counts_for_the_attempt_it_was_shown(client, auth_headers, db_conn, tmp_path, sin_hilos):
    """Confirmed for an earlier attempt, or without saying which: a newer latest attempt is warned about again."""
    previa = _subida_con_torrent(db_conn, tmp_path)
    iid = _fila(db_conn, previa)["library_item_id"]
    ultima = _trabajo(db_conn, iid, status="failed", stage="failed", torrent_subido=1, retry_of_job_id=previa,
                      huellas_preparacion_json="{}")
    for confirmado in (previa, None):
        r = uq.queue_upload_for_item(iid, conn=db_conn, confirmar_incierta=True, confirmado_job_id=confirmado,
                                     confirmado_ya_subido=True)
        assert r["status"] == "incierta" and r["incierta_job_id"] == ultima
    r = client.post(f"/api/library/{iid}/upload/queue", headers=auth_headers,
                    json={"confirmar_incierta": True, "confirmado_job_id": previa, "confirmado_ya_subido": True}).json()
    assert r["status"] == "incierta" and r["incierta_job_id"] == ultima
    r = client.post(f"/api/library/{iid}/upload/queue", headers=auth_headers,
                    json={"confirmar_incierta": True, "confirmado_job_id": ultima, "confirmado_ya_subido": True}).json()
    assert r["status"] == "queued", r
    assert _reintentos(db_conn, ultima) == 1


def test_a_send_confirmed_as_uncertain_that_turned_out_uploaded_is_warned_about_again(
        client, auth_headers, db_conn, tmp_path, sin_hilos):
    """Warned as «may have arrived», then its worker recorded the tracker's acceptance: that is warned about instead."""
    jid = _subida_con_torrent(db_conn, tmp_path, torrent_subido=0, post_iniciado_at="2026-01-01T00:00:00+00:00")
    iid = _fila(db_conn, jid)["library_item_id"]
    r = client.post(f"/api/library/{iid}/upload/queue", headers=auth_headers, json={}).json()
    assert r["status"] == "incierta" and r["ya_subido"] is False
    db_conn.execute("UPDATE upload_jobs SET torrent_subido = 1 WHERE id = ?", (jid,))
    db_conn.commit()

    confirmacion = {"confirmar_incierta": True, "confirmado_job_id": jid}
    r = client.post(f"/api/library/{iid}/upload/queue", headers=auth_headers, json=confirmacion).json()
    assert r["status"] == "incierta" and r["ya_subido"] is True
    r = client.post(f"/api/library/{iid}/upload/queue", headers=auth_headers,
                    json={**confirmacion, "confirmado_ya_subido": True}).json()
    assert r["status"] == "queued", r


def test_the_queue_retry_rechecks_the_tracker_where_it_inserts(db_conn, tmp_path, sin_hilos, monkeypatch):
    """A cancelled job's worker can record the tracker's acceptance after the retry read it: refused all the same."""
    jid = _subida_con_torrent(db_conn, tmp_path, status="cancelled", torrent_subido=0)
    insertar = uq._insert_and_start_queued_job

    def y_llega(conn, item, **kwargs):
        conn.execute("UPDATE upload_jobs SET torrent_subido = 1 WHERE id = ?", (jid,))
        conn.commit()
        return insertar(conn, item, **kwargs)
    monkeypatch.setattr(uq, "_insert_and_start_queued_job", y_llega)

    r = uq.queue_retry_for_job(jid, conn=db_conn, confirmar_incierta=True)
    assert r["status"] == "blocked" and YA_ESTA in r["errors"][0]
    assert _reintentos(db_conn, jid) == 0


def test_the_legacy_retry_rechecks_the_tracker_where_it_inserts(db_conn, tmp_path, monkeypatch):
    jid = _subida_con_torrent(db_conn, tmp_path, status="cancelled", torrent_subido=0)

    def y_llega(job, conn=None):
        db_conn.execute("UPDATE upload_jobs SET torrent_subido = 1 WHERE id = ?", (jid,))
        db_conn.commit()
        return {}
    monkeypatch.setattr(ciclo_de_vida, "build_uploadrr_execution_command", y_llega)

    r = retry_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN, confirmar_incierta=True)
    assert r["ok"] is False and YA_ESTA in r["message"]
    assert _reintentos(db_conn, jid) == 0


def test_after_the_tracker_deleted_it_the_steps_given_free_its_file(db_conn, tmp_path, sin_hilos):
    """The message says to take the torrent and its data out of qBittorrent and delete the upload: then nothing owns
    the prepared file any more, so «Subir» can prepare it again."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution import delete_upload_job
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    jid = _subida_con_torrent(db_conn, tmp_path, result_torrent_id=None)
    preparado = _fila(db_conn, jid)["prepared_path"]
    assert "borra esta subida de la lista" in uq.queue_retry_for_job(jid, conn=db_conn)["errors"][0]
    assert uq._subida_que_lo_usa(db_conn, preparado, 0) == jid

    os.remove(preparado)  # qBittorrent removed it with its data
    assert delete_upload_job(jid, confirmation="BORRAR_SUBIDA", conn=db_conn)["ok"] is True
    assert uq._subida_que_lo_usa(db_conn, preparado, 0) is None
    assert preparado not in (get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) or [])


def test_uploading_it_again_says_it_is_on_the_tracker_not_that_it_may_be(
        client, auth_headers, db_conn, tmp_path, sin_hilos):
    """The wizard's dialog needs to tell «its torrent is there» from «a send was cut off and may have arrived»."""
    iid = _fila(db_conn, _subida_con_torrent(db_conn, tmp_path))["library_item_id"]
    r = client.post(f"/api/library/{iid}/upload/queue", headers=auth_headers, json={}).json()
    assert r["status"] == "incierta" and r["ya_subido"] is True and r["puede_reenviar_qbit"] is True

    cortada = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "b.mkv")), status="failed", stage="failed",
                       post_iniciado_at="2026-01-01T00:00:00+00:00", huellas_preparacion_json="{}")
    r = client.post(f"/api/library/{_fila(db_conn, cortada)['library_item_id']}/upload/queue",
                    headers=auth_headers, json={}).json()
    assert r["status"] == "incierta" and r["ya_subido"] is False and r["puede_reenviar_qbit"] is False


@pytest.mark.parametrize("sin", ["result_torrent_id", "prepared_path"])
def test_without_what_the_resend_needs_it_asks_to_check_the_tracker(db_conn, tmp_path, sin_hilos, sin):
    """The flag can be set by the qBittorrent line or an old migration without the torrent's id, or the files can be
    gone: «Reenviar a qBittorrent» would be refused, so the messages do not send the user there."""
    jid = _subida_con_torrent(db_conn, tmp_path, **{sin: None})
    errores = uq.queue_retry_for_job(jid, conn=db_conn)["errors"]
    aviso = uq._aviso_incierta(uq._find_latest_job_for_item(db_conn, _fila(db_conn, jid)["library_item_id"], "emu"),
                               "emu")
    legado = retry_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN)["message"]
    for texto in (errores[0], aviso, legado):
        assert "Reenviar a qBittorrent" not in texto and "Comprueba en eMuwarez que el torrent está" in texto
    r = uq.queue_upload_for_item(_fila(db_conn, jid)["library_item_id"], conn=db_conn)
    assert r["status"] == "incierta" and r["ya_subido"] is True and r["puede_reenviar_qbit"] is False
    assert _reintentos(db_conn, jid) == 0


def test_a_restart_with_the_torrent_uploaded_logs_the_resend_not_a_retry(db_conn, tmp_path):
    jid = _subida_con_torrent(db_conn, tmp_path, status="running")
    otra = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "b.mkv")), status="running", stage="running")
    uq.reconcile_interrupted_jobs(db_conn)
    linea = next(m for m in _mensajes(db_conn, jid) if m.startswith("La aplicación se detuvo"))
    assert "Reenviar a qBittorrent" in linea and "para poder reintentarla" not in linea
    assert any("para poder reintentarla" in m for m in _mensajes(db_conn, otra))


def test_a_batch_skips_an_item_whose_last_upload_has_its_torrent(db_conn, tmp_path):
    iid = _fila(db_conn, _subida_con_torrent(db_conn, tmp_path))["library_item_id"]
    assert "ya subió su torrent" in uq._aviso_incierta(uq._find_latest_job_for_item(db_conn, iid, "emu"), "emu")


def test_the_intake_folder_counts_it_as_sent(db_conn, tmp_path):
    from emuwarez_uploadrr.services.intake_folder import _sent_to
    iid = _fila(db_conn, _subida_con_torrent(db_conn, tmp_path, post_iniciado_at=None))["library_item_id"]
    assert _sent_to(db_conn, iid, "emu") is True
    otra = _peli(db_conn, str(tmp_path / "b.mkv"))
    _trabajo(db_conn, otra, status="failed", stage="failed")
    assert _sent_to(db_conn, otra, "emu") is False


# ---------------------------------------------------------------------------
# Legacy retry: tip of the chain and a start that is refused
# ---------------------------------------------------------------------------

def _fallida_suelta(db_conn):
    cur = db_conn.execute(
        "INSERT INTO upload_jobs (library_item_id, title, path, status, stage, source_path, created_at, updated_at) "
        "VALUES (NULL, 'X', '', 'failed', 'failed', '/fake/movie.mkv', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    db_conn.commit()
    return cur.lastrowid


def test_the_legacy_retry_only_retries_the_tip_of_the_chain(db_conn):
    jid = _fallida_suelta(db_conn)
    hijo = _trabajo(db_conn, None, status="failed", stage="failed", retry_of_job_id=jid)
    r = retry_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN)
    assert r["ok"] is False and r["error"] == "blocked" and f"#{hijo}" in r["message"]
    assert _reintentos(db_conn, jid) == 1


def test_the_legacy_retry_refuses_a_job_deleted_meanwhile(db_conn):
    jid = _fallida_suelta(db_conn)
    original = ciclo_de_vida.get_upload_job(jid, conn=db_conn)
    db_conn.execute("DELETE FROM upload_jobs WHERE id = ?", (jid,))
    db_conn.commit()
    assert str(jid) in ciclo_de_vida._retry_blocked_reason(db_conn, jid, original, False)


def test_a_refused_legacy_start_keeps_a_job_another_start_claimed(db_conn):
    """Another /start may own the new row (ready, waiting for its turn): the refused legacy start leaves it alone."""
    from emuwarez_uploadrr.services.upload_execution.comun import ETAPA_ESPERANDO_TURNO
    reclamado = _trabajo(db_conn, None, status="ready", stage=ETAPA_ESPERANDO_TURNO)
    ciclo_de_vida._fail_unstarted_retry(reclamado, "no")
    assert (_fila(db_conn, reclamado)["status"], _fila(db_conn, reclamado)["stage"]) == ("ready", ETAPA_ESPERANDO_TURNO)
    sin_reclamar = _trabajo(db_conn, None, status="ready", stage="preflight")
    ciclo_de_vida._fail_unstarted_retry(sin_reclamar, "no")
    assert _fila(db_conn, sin_reclamar)["status"] == "failed"


def test_a_legacy_retry_whose_start_is_refused_does_not_stay_ready(db_conn):
    """Without Uploadrr configured start_upload_job refuses: the new row ends failed, so it can be retried or
    deleted, instead of a 'ready' row nothing can cancel."""
    jid = _fallida_suelta(db_conn)
    r = retry_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN)
    assert r["error"] == "validation_failed"
    nuevo = _fila(db_conn, r["new_job_id"])
    assert nuevo["status"] == "failed" and nuevo["error_message"] and nuevo["finished_at"]
    # The new tip can be retried in turn (and is refused the same way, not as «already retried»).
    assert retry_upload_job(nuevo["id"], dry_run=False, start=True,
                            confirmation=CONFIRMATION_TOKEN)["error"] == "validation_failed"


# ---------------------------------------------------------------------------
# Cancel racing the job's own transitions
# ---------------------------------------------------------------------------

def _visto_como(monkeypatch, status):
    """Cancel reads the job as `status` once (its row has already moved on), then as it really is."""
    leer = ciclo_de_vida.get_upload_job
    visto = []

    def una_vez(job_id, conn=None):
        job = leer(job_id, conn=conn)
        if not visto and job:
            visto.append(job_id)
            return {**job, "status": status}
        return job
    monkeypatch.setattr(ciclo_de_vida, "get_upload_job", una_vez)


@pytest.mark.parametrize("visto", ["staging", "preparing", "running"])
def test_cancel_does_not_overwrite_a_job_that_just_completed(db_conn, tmp_path, monkeypatch, visto):
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="completed", stage="finished")
    _visto_como(monkeypatch, visto)
    r = cancel_upload_job(jid, conn=db_conn)
    assert r["ok"] is False
    assert _fila(db_conn, jid)["status"] == "completed"


def test_cancel_while_preparing_of_a_job_now_running_cancels_it_as_running(db_conn, tmp_path, monkeypatch):
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="running", stage="running")
    _visto_como(monkeypatch, "preparing")
    r = cancel_upload_job(jid, conn=db_conn)
    assert r["ok"] is True and "Se detendrá al terminar el paso en curso" not in r["message"]
    assert _fila(db_conn, jid)["status"] == "cancelled"
    assert "Job marcado como cancelado." in _mensajes(db_conn, jid)


def test_cancel_during_the_handoff_to_ready_cancels_it(db_conn, tmp_path, monkeypatch):
    """Seen preparing, then handed to ready/preflight before its start claims a slot: no process yet, the row is
    marked (a 'ready' row nothing is starting stays not cancellable: test_subida_sin_espera)."""
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="ready", stage="preflight")
    _visto_como(monkeypatch, "preparing")
    r = cancel_upload_job(jid, conn=db_conn)
    assert r["ok"] is True
    assert _fila(db_conn, jid)["status"] == "cancelled"


@pytest.mark.parametrize("cliente", [CLIENTE_OK, []], ids=["client_reported", "client_silent"])
def test_a_cancelled_finish_neither_logs_success_nor_notifies(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr, monkeypatch, cliente):
    """Cancel lands between Uploadrr's success and the final write: the job stays cancelled, quietly."""
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, *cliente, RESULTADO_OK])
    finalizar = ejecucion._finalize_job_status

    def cancelada_justo_antes(job_id, desired_status, **kwargs):
        if desired_status == "completed":
            conn = connect(db_path())
            try:
                conn.execute("UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled' WHERE id = ?", (job_id,))
                conn.commit()
            finally:
                conn.close()
        return finalizar(job_id, desired_status, **kwargs)
    monkeypatch.setattr(ejecucion, "_finalize_job_status", cancelada_justo_antes)

    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["status"] == "cancelled"
                    and not events_path(jid).exists()
                    and not ejecucion._PROCESOS.get(jid))
    job = get_upload_job(jid, conn=db_conn)
    assert job["status"] == "cancelled" and job["torrent_subido"] == 1
    assert _fase(job, "uploading_emu") == "done"  # the torrent did reach the tracker
    assert _fase(job, "qbittorrent_add") == "done"  # and the client step is recorded, not left pending
    assert not any(m.startswith("Proceso finalizado correctamente") for m in _mensajes(db_conn, jid))
    assert not db_conn.execute("SELECT 1 FROM notifications WHERE entity_type = 'upload_job' AND entity_id = ?",
                               (jid,)).fetchone()


# ---------------------------------------------------------------------------
# The events file is private
# ---------------------------------------------------------------------------

@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_the_events_file_is_private_and_never_follows_a_link(tmp_path):
    carpeta = tmp_path / "eventos_uploadrr"
    carpeta.mkdir(mode=0o755)
    os.chmod(carpeta, 0o755)
    ajeno = tmp_path / "ajeno.txt"
    ajeno.write_text("no tocar")
    ruta = carpeta / "1.jsonl"
    ruta.symlink_to(ajeno)

    assert prepare_file(ruta) is True
    assert not ruta.is_symlink() and ruta.read_bytes() == b""
    assert stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert stat.S_IMODE(carpeta.stat().st_mode) == 0o700
    assert ajeno.read_text() == "no tocar"


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_an_events_folder_that_is_a_link_is_not_used(tmp_path):
    """chmod would restrict the folder the link points at (and the events would land there)."""
    destino = tmp_path / "otra"
    destino.mkdir(mode=0o755)
    os.chmod(destino, 0o755)
    carpeta = tmp_path / "eventos_uploadrr"
    carpeta.symlink_to(destino, target_is_directory=True)

    assert prepare_file(carpeta / "1.jsonl") is False
    assert stat.S_IMODE(destino.stat().st_mode) == 0o755 and not list(destino.iterdir())


def test_a_refused_events_path_is_not_passed_to_uploadrr():
    """Both spellings of the flag go, and nothing else."""
    from emuwarez_uploadrr.services.uploadrr_events import without_events
    assert without_events(["-tk", "EMU", "--eventos", "/x/1.jsonl", "--config", "/c.yaml"]) == [
        "-tk", "EMU", "--config", "/c.yaml"]
    assert without_events(["--eventos=/x/1.jsonl", "--youtube=abc"]) == ["--youtube=abc"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_a_folder_of_another_user_does_not_stop_the_upload(tmp_path, monkeypatch, caplog):
    """After a PUID change on a NAS the folder can belong to someone else: chmod fails, the private file is made anyway."""
    carpeta = tmp_path / "eventos_uploadrr"
    carpeta.mkdir()
    ruta = carpeta / "1.jsonl"
    chmod = os.chmod

    def ajena(path, mode, *args, **kwargs):
        if os.fspath(path) == os.fspath(carpeta):
            raise PermissionError(1, "Operation not permitted")
        return chmod(path, mode, *args, **kwargs)
    monkeypatch.setattr(os, "chmod", ajena)

    assert prepare_file(ruta) is True
    assert ruta.read_bytes() == b"" and stat.S_IMODE(ruta.stat().st_mode) == 0o600
    assert "No se pudo restringir la carpeta de eventos" in caplog.text


def test_a_restart_without_what_the_resend_needs_asks_to_check_the_tracker(db_conn, tmp_path):
    """Without the torrent's id the resend is refused, so the restart's line and error don't point there."""
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="running", stage="running",
                   torrent_subido=1)
    uq.reconcile_interrupted_jobs(db_conn)
    linea = next(m for m in _mensajes(db_conn, jid) if m.startswith("La aplicación se detuvo"))
    assert "Reenviar a qBittorrent" not in linea and "comprueba en eMuwarez" in linea
    error = _fila(db_conn, jid)["error_message"]
    assert "Reenviar a qBittorrent" not in error and "comprueba que sigue ahí" in error
