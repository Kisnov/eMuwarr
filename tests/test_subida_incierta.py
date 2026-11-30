"""Una subida que se corta mientras se envía al tracker (entre `envio empieza` y su `hecha`) queda con resultado incierto:
puede haber entrado. Reintentarla pide confirmación, y Cancelar espera un poco a que el tracker conteste."""
from __future__ import annotations

import threading

import pytest

from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import (
    CONFIRMATION_TOKEN,
    cancel_upload_job,
    get_upload_job,
    resultado_incierto,
    retry_upload_job,
)
from emuwarez_uploadrr.services.upload_execution import ciclo_de_vida
from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
from emuwarez_uploadrr.services.uploadrr_eventos import EstadoEventos, ruta_eventos
from tests.test_eventos_uploadrr import HASTA_EL_POST, _esperar, _lanzar, _mensajes, _terminal, db_conn, ev, fase  # noqa: F401
from tests.test_subida_por_tracker import _fila, _peli, _trabajo
from tests.test_subir_tambien import sin_hilos  # noqa: F401 (fixture)

_FIXTURES_COMPARTIDAS = (db_conn, sin_hilos)

ENVIO = fase("envio", "empieza")
CONTESTADO = fase("envio", "hecha")
RECHAZADO = ev("resultado", ok=False, codigo="rechazado", detalle="EMU Rejected Upload")
INCIERTO = "puede haberse subido"


def test_los_eventos_abren_y_cierran_el_envio():
    estado = EstadoEventos()
    assert estado.aplicar({"ev": "fase", "clave": "envio", "estado": "empieza"}) == [("envio", True)]
    assert estado.enviando
    assert estado.aplicar({"ev": "fase", "clave": "envio", "estado": "hecha"}) == [("envio", False)]
    assert not estado.enviando


# ---------------------------------------------------------------------------
# Cómo acaba el trabajo
# ---------------------------------------------------------------------------

def test_muere_mientras_se_envia_queda_incierta(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, ENVIO, {"kill": 9}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "failed" and job["post_iniciado_at"] and not job["torrent_subido"]
    assert INCIERTO in job["error_message"] and "murió a mitad de la subida" in job["error_message"]
    assert resultado_incierto(job)
    assert client.get(f"/api/uploads/{jid}", headers=auth_headers).json()["resultado_incierto"] is True


def test_un_rechazo_que_el_tracker_contesto_no_es_incierto(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, ENVIO, CONTESTADO, fase("subida", "fallida"), RECHAZADO, {"exit": 1}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "failed" and job["post_iniciado_at"] is None
    assert INCIERTO not in job["error_message"] and not resultado_incierto(job)
    assert client.get(f"/api/uploads/{jid}", headers=auth_headers).json()["resultado_incierto"] is False


def test_sin_respuesta_del_tracker_tras_los_reintentos_es_incierto(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    """Uploadrr-EMU da su resultado, pero el envío no se cerró: el tracker no llegó a contestar."""
    guion_uploadrr([*HASTA_EL_POST, ENVIO, fase("subida", "fallida"), RECHAZADO, {"exit": 1}])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert job["status"] == "failed" and INCIERTO in job["error_message"] and resultado_incierto(job)


def test_una_subida_buena_no_es_incierta(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path,
                                         guion_uploadrr):
    """Con el torrent ya en el tracker (`subido`) no hay duda aunque el envío no se cerrara."""
    guion_uploadrr([*HASTA_EL_POST, ENVIO, ev("subido", torrent_id=7, url="https://fake-emu.invalid.test/torrents/7"),
                    {"kill": 9}])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert job["torrent_subido"] == 1 and INCIERTO not in job["error_message"] and not resultado_incierto(job)


@pytest.mark.parametrize(("marca", "mensaje"), [
    ("2026-11-30T10:00:00+00:00", INCIERTO),
    (None, "Puedes reintentar la subida."),
])
def test_al_pararse_la_app_mientras_se_envia(db_conn, tmp_path, marca, mensaje):
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="running", stage="running",
                   post_iniciado_at=marca)
    reconcile_interrupted_jobs(db_conn)

    job = _fila(db_conn, jid)
    assert job["status"] == "failed" and mensaje in job["error_message"]
    assert resultado_incierto(job) is bool(marca)


# ---------------------------------------------------------------------------
# Reintentar
# ---------------------------------------------------------------------------

def _incierta(db_conn, tmp_path):
    return _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="failed", stage="failed",
                    post_iniciado_at="2026-11-30T10:00:00+00:00")


def test_reintentar_una_incierta_pide_confirmacion(db_conn, tmp_path, sin_hilos):
    jid = _incierta(db_conn, tmp_path)
    r = uq.queue_retry_for_job(jid, conn=db_conn)
    assert r["status"] == "blocked" and INCIERTO in r["errors"][0]
    assert not db_conn.execute("SELECT 1 FROM upload_jobs WHERE retry_of_job_id = ?", (jid,)).fetchone()

    nuevo = uq.queue_retry_for_job(jid, conn=db_conn, confirmar_incierta=True)["job"]["id"]
    assert _fila(db_conn, nuevo)["post_iniciado_at"] is None  # el reintento empieza sin la marca


def test_la_api_de_reintento_pide_confirmar_la_incierta(client, auth_headers, db_conn, tmp_path, sin_hilos):
    jid = _incierta(db_conn, tmp_path)
    r = client.post(f"/api/uploads/{jid}/retry-queued", headers=auth_headers)
    assert r.status_code == 400 and INCIERTO in r.json()["detail"]["message"]

    r = client.post(f"/api/uploads/{jid}/retry-queued?confirmar_incierta=true", headers=auth_headers)
    assert r.status_code == 200, r.text


def test_el_reintento_directo_tambien_pide_confirmacion(db_conn, tmp_path):
    jid = _incierta(db_conn, tmp_path)
    r = retry_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN)
    assert r["error"] == "incierta" and INCIERTO in r["message"]


def test_reintentar_las_fallidas_de_un_lote_salta_la_incierta(db_conn, tmp_path, sin_hilos):
    from emuwarez_uploadrr.services import lotes
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="failed", stage="failed",
                   post_iniciado_at="2026-11-30T10:00:00+00:00", lote_id="0123456789ab")
    r = lotes.reintentar_fallidas(db_conn, "0123456789ab")
    assert r["reintentadas"] == 0 and r["saltadas"][0]["job_id"] == jid


# ---------------------------------------------------------------------------
# Cancelar mientras se envía
# ---------------------------------------------------------------------------

def _cancelada(db_conn, jid):
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["status"] == "cancelled"
                    and not ruta_eventos(jid).exists())
    return get_upload_job(jid, conn=db_conn)


def test_cancelar_espera_a_que_conteste_el_tracker(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr, monkeypatch):
    monkeypatch.setattr(ciclo_de_vida, "ESPERA_ENVIO", 10)
    sigue = tmp_path / "sigue"
    guion_uploadrr([*HASTA_EL_POST, ENVIO, {"wait_for": str(sigue)}, CONTESTADO, {"hang": True}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["post_iniciado_at"])

    resultado = {}
    hilo = threading.Thread(target=lambda: resultado.update(cancel_upload_job(jid)))
    hilo.start()
    assert _esperar(lambda: any("se espera su respuesta" in m for m in _mensajes(db_conn, jid)))
    assert get_upload_job(jid, conn=db_conn)["status"] == "running"
    sigue.write_text("")  # el tracker contesta mientras Cancelar espera
    hilo.join(15)

    assert resultado["ok"]
    job = _cancelada(db_conn, jid)
    assert job["post_iniciado_at"] is None and not resultado_incierto(job)


def test_cancelar_sin_respuesta_del_tracker_deja_la_incierta(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr, monkeypatch):
    monkeypatch.setattr(ciclo_de_vida, "ESPERA_ENVIO", 0.5)
    guion_uploadrr([*HASTA_EL_POST, ENVIO, {"hang": True}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["post_iniciado_at"])

    assert cancel_upload_job(jid)["ok"]
    job = _cancelada(db_conn, jid)
    assert resultado_incierto(job) and INCIERTO in job["error_message"]
