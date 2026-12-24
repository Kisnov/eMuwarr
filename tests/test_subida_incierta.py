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
from emuwarez_uploadrr.services.uploadrr_events import EventState, events_path
from tests.test_uploadrr_events import HASTA_EL_POST, _esperar, _lanzar, _mensajes, _terminal, db_conn, ev, fase  # noqa: F401
from tests.test_subida_por_tracker import _fila, _peli, _trabajo
from tests.test_also_upload import sin_hilos  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("emu_key")

_FIXTURES_COMPARTIDAS = (db_conn, sin_hilos)

ENVIO = fase("envio", "empieza")
CONTESTADO = fase("envio", "hecha")
RECHAZADO = ev("resultado", ok=False, codigo="rechazado", detalle="EMU Rejected Upload")
INCIERTO = "puede haberse subido"


def test_los_eventos_abren_y_cierran_el_envio():
    estado = EventState()
    assert estado.apply({"ev": "fase", "clave": "envio", "estado": "empieza"}) == [("envio", True)]
    assert estado.sending
    assert estado.apply({"ev": "fase", "clave": "envio", "estado": "hecha"}) == [("envio", False)]
    assert not estado.sending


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
    """Uploadrr da su resultado, pero el envío no se cerró: el tracker no llegó a contestar."""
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
    from emuwarez_uploadrr.services import batches
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="failed", stage="failed",
                   post_iniciado_at="2026-11-30T10:00:00+00:00", lote_id="0123456789ab")
    r = batches.retry_failed(db_conn, "0123456789ab")
    assert r["reintentadas"] == 0 and r["saltadas"][0]["job_id"] == jid


# ---------------------------------------------------------------------------
# Volver a subir el mismo contenido como subida nueva
# ---------------------------------------------------------------------------

def _nuevas(db_conn, iid):
    return db_conn.execute("SELECT COUNT(*) FROM upload_jobs WHERE library_item_id = ?", (iid,)).fetchone()[0] - 1


def test_subir_de_nuevo_tras_una_incierta_pide_confirmacion(db_conn, tmp_path, sin_hilos):
    iid = _fila(db_conn, _incierta(db_conn, tmp_path))["library_item_id"]
    r = uq.queue_upload_for_item(iid, conn=db_conn)
    assert r["status"] == "incierta" and r["job"] is None and INCIERTO in r["errors"][0] and "eMuwarez" in r["errors"][0]
    assert _nuevas(db_conn, iid) == 0

    jid = r["incierta_job_id"]
    assert uq.queue_upload_for_item(iid, conn=db_conn, confirmar_incierta=True,
                                    confirmado_job_id=jid)["status"] == "queued"
    assert _nuevas(db_conn, iid) == 1


def test_an_old_cli_preflight_does_not_hide_the_uncertain_upload(db_conn, tmp_path, sin_hilos):
    """An old version's `upload preflight` left a 'ready' row after the uncertain one: failed at startup, it would be
    the item's latest upload and «Subir» would send it again without asking."""
    iid = _fila(db_conn, incierta := _incierta(db_conn, tmp_path))["library_item_id"]
    _trabajo(db_conn, iid, status="ready", stage="preflight", preflight_json="{}")

    reconcile_interrupted_jobs(conn=db_conn)

    r = uq.queue_upload_for_item(iid, conn=db_conn)
    assert r["status"] == "incierta" and r["incierta_job_id"] == incierta


def test_una_incierta_en_emuwarez_no_frena_otro_tracker(db_conn, tmp_path, sin_hilos):
    from tests.test_subida_por_tracker import _clave
    _clave(db_conn, "nobs")
    iid = _fila(db_conn, _incierta(db_conn, tmp_path))["library_item_id"]
    assert uq.queue_upload_for_item(iid, tracker="nobs", conn=db_conn)["status"] == "queued"


@pytest.mark.parametrize("posterior", [{"status": "completed", "stage": "completed"},
                                       {"status": "failed", "stage": "failed"}])
def test_con_una_subida_posterior_no_incierta_no_se_pregunta(db_conn, tmp_path, sin_hilos, posterior):
    jid = _incierta(db_conn, tmp_path)
    iid = _fila(db_conn, jid)["library_item_id"]
    _trabajo(db_conn, iid, retry_of_job_id=jid, **posterior)
    assert uq.queue_upload_for_item(iid, conn=db_conn)["status"] == "queued"


def test_si_acaba_incierta_mientras_se_encola_tambien_se_pregunta(db_conn, tmp_path, sin_hilos, monkeypatch):
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="running", stage="running",
                   post_iniciado_at="2026-11-30T10:00:00+00:00")
    leer = uq._find_latest_job_for_item

    def y_se_corta(conn, item_id, tracker):
        visto = leer(conn, item_id, tracker)  # aún en marcha al leerlo
        conn.execute("UPDATE upload_jobs SET status = 'failed', stage = 'failed' WHERE id = ?", (jid,))
        conn.commit()
        return visto
    monkeypatch.setattr(uq, "_find_latest_job_for_item", y_se_corta)

    assert uq.queue_upload_for_item(_fila(db_conn, jid)["library_item_id"], conn=db_conn)["status"] == "incierta"


def test_la_api_de_subir_distingue_la_incierta(client, auth_headers, db_conn, tmp_path, sin_hilos):
    iid = _fila(db_conn, _incierta(db_conn, tmp_path))["library_item_id"]
    r = client.post(f"/api/library/{iid}/upload/queue", json={}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["status"] == "incierta" and INCIERTO in r.json()["errors"][0]
    assert _nuevas(db_conn, iid) == 0

    jid = r.json()["incierta_job_id"]
    r = client.post(f"/api/library/{iid}/upload/queue", json={"confirmar_incierta": True, "confirmado_job_id": jid},
                    headers=auth_headers)
    assert r.json()["status"] == "queued", r.text


def test_un_lote_salta_la_incierta_solo_para_su_tracker(db_conn, tmp_path, sin_hilos, monkeypatch):
    from emuwarez_uploadrr.services import batches, upload_checks, uploadrr_contract
    from tests.test_batch_brake import LISTO
    from tests.test_subida_por_tracker import _clave
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, scope="all", **kw: LISTO)
    _clave(db_conn, "nobs")
    (tmp_path / "a.mkv").write_bytes(b"x")
    (tmp_path / "b.mkv").write_bytes(b"x")
    incierta = _fila(db_conn, _incierta(db_conn, tmp_path))["library_item_id"]
    otra = _peli(db_conn, str(tmp_path / "b.mkv"))

    r = batches.enqueue_batch(db_conn, [{"item_id": i, "checks": LISTO} for i in (incierta, otra)], ["emu", "nobs"])

    estados = {(x["item_id"], x["tracker"]): (x["status"], x["errors"]) for x in r["resultados"]}
    assert estados[(incierta, "emu")][0] == "blocked" and INCIERTO in estados[(incierta, "emu")][1][0]
    assert {k: v[0] for k, v in estados.items() if k != (incierta, "emu")} == {
        (incierta, "nobs"): "queued", (otra, "emu"): "queued", (otra, "nobs"): "queued"}


def test_un_lote_que_salta_la_incierta_no_le_cambia_el_nombre(db_conn, tmp_path, sin_hilos, monkeypatch):
    from emuwarez_uploadrr.services import batches, upload_checks, uploadrr_contract
    from tests.test_batch_brake import LISTO
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, scope="all", **kw: LISTO)
    (tmp_path / "a.mkv").write_bytes(b"x")
    iid = _fila(db_conn, _incierta(db_conn, tmp_path))["library_item_id"]

    r = batches.enqueue_batch(db_conn, [{"item_id": iid, "checks": LISTO, "campos": {"title": "Otro", "tag": "GRUPO"}}])

    assert INCIERTO in r["resultados"][0]["errors"][0] and "antes de volver a subirlo" in r["resultados"][0]["errors"][0]
    assert db_conn.execute("SELECT COUNT(*) FROM nomenclature_proposals").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# Cancelar mientras se envía
# ---------------------------------------------------------------------------

def _cancelada(db_conn, jid):
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["status"] == "cancelled"
                    and not events_path(jid).exists())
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
