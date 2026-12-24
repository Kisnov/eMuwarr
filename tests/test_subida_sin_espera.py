"""Una subida empieza al momento si no hay otra en marcha.

Antes cada subida se quedaba 60 s «En cola» aunque no hubiera nada delante.
Ahora «En cola» solo existe mientras espera plaza de verdad en "Subidas en
paralelo", con su puesto, y Cancelar funciona en cada paso: en la cola,
preparando los ficheros y con Uploadrr en marcha.
"""
from __future__ import annotations

import pathlib
import threading
import time

import pytest

from emuwarez_uploadrr.services import upload_execution as ue
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import (
    ciclo_de_vida, concurrencia, ejecucion, cancel_upload_job, get_upload_job,
)

pytestmark = pytest.mark.usefixtures("emu_key")


@pytest.fixture(autouse=True)
def _biblioteca_en_tmp(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import uploadrr_contract
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def puerta(monkeypatch):
    """Una puerta de "Subidas en paralelo" propia del test, con límite 1."""
    g = ue._UploadConcurrencyGate()
    # Quien usa la puerta la importó por nombre: hay que cambiarla en cada módulo
    # (upload_queue la pide al paquete en cada llamada).
    for modulo in (ue, ejecucion, ciclo_de_vida):
        monkeypatch.setattr(modulo, "_upload_concurrency_gate", g)
    monkeypatch.setattr(concurrencia, "get_upload_max_concurrent", lambda conn=None: 1)
    return g


def _esperar(condicion, timeout=5.0) -> bool:
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    return condicion()


def _peli(conn, tmp_path, nombre="peli.mkv") -> int:
    f = tmp_path / nombre
    f.write_bytes(b"x" * 100)
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
                                      path, size_bytes, updated_at)
           VALUES ('movie', 'Peli', 'Disponible', 'Sin petición', 'N/A', ?, 100, CURRENT_TIMESTAMP)""",
        (str(f),))
    conn.commit()
    return cur.lastrowid


def _fila_en_cola(conn, item_id=None) -> int:
    cur = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', '', '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (item_id,))
    conn.commit()
    return cur.lastrowid


def _estado(conn, job_id) -> dict:
    return get_upload_job(job_id, conn=conn)


def _hilo_terminado(job_id) -> bool:
    with uq._LOCK:
        return job_id not in uq._EN_CURSO


# ---------------------------------------------------------------------------
# Sin espera fija
# ---------------------------------------------------------------------------

def test_sin_nada_en_marcha_la_subida_sale_de_la_cola_al_momento(
        db_conn, tmp_path, puerta, subidas_reales, ficheros_de_mentira, monkeypatch):
    """Antes se quedaba 60 s en «En cola» aunque no hubiera nada delante."""
    llego = threading.Event()

    def comprobar(job_id, item_id, is_season, conn):
        llego.set()
        return False  # se para aquí: lo que importa es que llegó sin esperar

    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", comprobar)
    jid = uq.queue_upload_for_item(_peli(db_conn, tmp_path), conn=db_conn)["job"]["id"]

    assert llego.wait(timeout=3), "la subida no empezó al momento"
    assert _estado(db_conn, jid)["status"] == "preparing"
    assert _esperar(lambda: _hilo_terminado(jid))
    assert puerta._active == 0


def test_sin_nada_en_marcha_no_hay_puesto_ni_aviso_de_espera(db_conn, puerta, monkeypatch):
    avisos = []
    monkeypatch.setattr(concurrencia, "publish", lambda tipo, datos=None: avisos.append(datos) or 0)
    jid = _fila_en_cola(db_conn)

    inicio = time.monotonic()
    assert puerta.acquire(jid) is True
    assert time.monotonic() - inicio < 1
    assert puerta.posiciones() == {}
    assert avisos == []
    puerta.release()


# ---------------------------------------------------------------------------
# El puesto en la cola
# ---------------------------------------------------------------------------

def test_el_puesto_en_la_cola_sigue_el_orden_de_entrada(db_conn, puerta, monkeypatch):
    avisos = []
    monkeypatch.setattr(concurrencia, "publish", lambda tipo, datos=None: avisos.append((tipo, datos)) or 0)
    ocupa, a, b = _fila_en_cola(db_conn), _fila_en_cola(db_conn), _fila_en_cola(db_conn)
    assert puerta.acquire(ocupa)

    dentro = []

    def esperar_turno(jid):
        assert puerta.acquire(jid)
        dentro.append(jid)

    # Llegan al revés: el puesto lo decide el orden de creación, no quién llega antes.
    hilos = [threading.Thread(target=esperar_turno, args=(j,)) for j in (b, a)]
    for h in hilos:
        h.start()
    assert _esperar(lambda: len(puerta.posiciones()) == 2)
    assert puerta.posiciones() == {a: (1, 2), b: (2, 2)}
    assert uq.get_queue_positions() == {a: (1, 2), b: (2, 2)}
    # Cada una avisa al empezar a esperar: la interfaz enseña el puesto sin preguntar.
    assert {d["job_id"] for t, d in avisos if t == "subida-estado"} >= {a, b}

    avisos.clear()
    puerta.release()  # sale la que ocupaba: entra a, b pasa a ser la primera
    assert _esperar(lambda: dentro == [a])
    assert _esperar(lambda: puerta.posiciones() == {b: (1, 1)})
    assert any((d or {}).get("job_id") == a for _t, d in avisos), "nadie avisó de que la cola avanzó"

    puerta.release()
    assert _esperar(lambda: dentro == [a, b])
    puerta.release()
    for h in hilos:
        h.join(timeout=5)
    assert puerta.posiciones() == {}


def test_la_api_devuelve_el_puesto_y_ya_no_el_plazo(client, auth_headers, puerta, monkeypatch):
    from emuwarez_uploadrr.database import connect, db_path, init_db
    conn = connect(db_path())
    init_db(conn)
    try:
        jid = _fila_en_cola(conn)
    finally:
        conn.close()
    monkeypatch.setattr(puerta, "posiciones", lambda: {jid: (2, 3)})

    detalle = client.get(f"/api/uploads/{jid}", headers=auth_headers).json()
    assert (detalle["queue_position"], detalle["queue_total"]) == (2, 3)
    assert "queued_until" not in detalle

    lista = client.get("/api/uploads", headers=auth_headers).json()
    fila = next(j for j in lista if j["id"] == jid)
    assert (fila["queue_position"], fila["queue_total"]) == (2, 3)


# ---------------------------------------------------------------------------
# Cancelar en cada paso
# ---------------------------------------------------------------------------

def test_cancelar_en_la_cola_la_saca_al_momento(db_conn, tmp_path, puerta, subidas_reales):
    ocupa = _fila_en_cola(db_conn)
    assert puerta.acquire(ocupa)
    try:
        a = uq.queue_upload_for_item(_peli(db_conn, tmp_path, "a.mkv"), conn=db_conn)["job"]["id"]
        b = uq.queue_upload_for_item(_peli(db_conn, tmp_path, "b.mkv"), conn=db_conn)["job"]["id"]
        assert _esperar(lambda: puerta.posiciones() == {a: (1, 2), b: (2, 2)})

        assert cancel_upload_job(a, conn=db_conn)["ok"] is True
        # Sin esperar a que se libere plaza: deja la cola ya, y la de detrás sube.
        assert _esperar(lambda: _hilo_terminado(a), timeout=2)
        assert puerta.posiciones() == {b: (1, 1)}
        job = _estado(db_conn, a)
        assert (job["status"], job["stage"]) == ("cancelled", "cancelled")
        assert job["started_at"] is None and job["prepared_path"] is None
        assert puerta._active == 1  # solo la que ocupaba: la cancelada no tomó plaza
        assert uq.trabajo_activo(db_conn, job["library_item_id"]) is None

        assert cancel_upload_job(b, conn=db_conn)["ok"] is True
        assert _esperar(lambda: _hilo_terminado(b), timeout=2)
        assert puerta.posiciones() == {}
    finally:
        puerta.release()
    assert puerta._active == 0
    assert puerta._retirados == set()


def test_cancelada_antes_de_llegar_a_la_puerta_no_espera(puerta):
    puerta.retirar(7)
    assert puerta.acquire(7) is False
    assert puerta._active == 0
    # La retirada se consume: un trabajo nuevo con otro id no hereda nada.
    assert puerta.acquire(7) is True
    puerta.release()


def test_cancelar_una_fila_en_cola_sin_hilo_no_deja_rastro_en_la_puerta(db_conn, puerta):
    """Sin hilo nadie recogería la retirada, y un id reutilizado más tarde
    nacería ya cancelado en la puerta."""
    jid = _fila_en_cola(db_conn)
    assert cancel_upload_job(jid, conn=db_conn)["ok"] is True
    assert puerta._retirados == set()
    assert puerta.acquire(jid) is True
    puerta.release()


def test_cancelada_justo_al_tocarle_plaza_suelta_la_plaza(db_conn, puerta):
    jid = _fila_en_cola(db_conn)
    db_conn.execute("UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled' WHERE id = ?", (jid,))
    db_conn.commit()

    uq._run_queued_job(jid)

    assert _estado(db_conn, jid)["status"] == "cancelled"
    assert _estado(db_conn, jid)["started_at"] is None
    assert puerta._active == 0


def test_cancelar_mientras_prepara_para_en_el_siguiente_paso_y_suelta_la_plaza(
        db_conn, tmp_path, puerta, ficheros_de_mentira, monkeypatch):
    iid = _peli(db_conn, tmp_path)
    jid = _fila_en_cola(db_conn, iid)
    lanzado = []
    monkeypatch.setattr(ue, "start_upload_job", lambda *a, **k: lanzado.append(a) or {"error": None})

    def cancelar_aqui(job_id, item_id, is_season, conn):
        assert _estado(db_conn, job_id)["status"] == "preparing"
        assert cancel_upload_job(job_id, conn=db_conn)["ok"] is True
        return True

    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", cancelar_aqui)
    uq._run_queued_job(jid)

    job = _estado(db_conn, jid)
    assert job["status"] == "cancelled"
    assert job["prepared_path"] is None  # no llegó a enlazar nada en la carpeta de subidas
    assert lanzado == []
    assert puerta._active == 0


def test_el_frontend_ya_no_cuenta_60_segundos():
    """La cuenta atrás vivía en el frontend leyendo queued_until."""
    front = pathlib.Path(__file__).resolve().parents[1] / "frontend" / "src"
    con_plazo = [str(f.relative_to(front)) for f in front.rglob("*.ts*")
                 if "__tests__" not in f.parts and "queued_until" in f.read_text(encoding="utf-8")]
    assert con_plazo == []


# ---------------------------------------------------------------------------
# Arranque directo (CLI, reintento con confirmación): espera plaza en 'ready'
# ---------------------------------------------------------------------------

def _ajustes_uploadrr(conn, uploadrr_dir, python_path):
    for k, v in {
        "uploadrr.path": str(uploadrr_dir), "uploadrr.python_path": python_path,
        "tmdb.api_key": "tmdb_secret_abc123", "emu.api_key": "emu_secret_xyz789",
    }.items():
        conn.execute("INSERT OR REPLACE INTO settings (key, value, is_secret) VALUES (?, ?, 0)", (k, v))
    conn.commit()


def _fila_lista(conn, preparado, stage="preflight") -> int:
    import json
    cmd_json = json.dumps({"category": "movie", "tmdb_id": "1", "resolution": "1080p", "title": "Peli 2024"})
    cur = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, title, path, status, stage, source_path, prepared_path,
                                    uploadrr_command_json, created_at, updated_at)
           VALUES (NULL, 'Peli 2024', ?, 'ready', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (str(preparado), stage, str(preparado), str(preparado), cmd_json))
    conn.commit()
    return cur.lastrowid


def _cmd(tmp_path):
    return {"executable": "/usr/bin/python3", "args": [], "cwd": str(tmp_path),
            "command_preview": "python3 upload.py"}


def test_cancelar_un_arranque_directo_que_espera_turno_no_lo_lanza(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch, caplog):
    """El arranque directo espera plaza siguiendo en 'ready', y Cancelar lo
    rechazaba («no está en ejecución»): al liberarse la plaza, se subía igual."""
    from unittest.mock import MagicMock
    preparado = tmp_path / "prepared.mkv"
    preparado.write_bytes(b"\x00")
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _fila_lista(db_conn, preparado)
    popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", popen)

    caplog.set_level("INFO", logger="emuwarez.upload")
    ocupa = _fila_en_cola(db_conn)
    assert puerta.acquire(ocupa)
    try:
        r = ue.start_upload_job(jid, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN, conn=db_conn)
        assert r["action"] == "started"
        job = _estado(db_conn, jid)
        assert (job["status"], job["stage"]) == ("ready", ue.ETAPA_ESPERANDO_TURNO)
        assert _esperar(lambda: jid in puerta.posiciones())

        assert cancel_upload_job(jid, conn=db_conn)["ok"] is True
        # Sale de la cola al momento, sin esperar a que se libere la plaza.
        assert _esperar(lambda: jid not in puerta._waiting, timeout=2)
        assert puerta._active == 1
    finally:
        puerta.release()
    def registro():
        return [r["message"] for r in db_conn.execute(
            "SELECT message FROM upload_job_logs WHERE upload_job_id = ?", (jid,))]
    # El hilo termina sin lanzar nada: lo deja dicho en el registro.
    assert _esperar(lambda: sum("esperaba turno" in m for m in registro()) >= 2)
    popen.assert_not_called()
    assert _estado(db_conn, jid)["status"] == "cancelled"
    assert puerta._active == 0 and puerta._retirados == set()
    # Its structured `start` line gets one `end`, so the log doesn't show it as still running.
    def lines():
        return [r.getMessage() for r in list(caplog.records)
                if r.getMessage().startswith("[upload] [") and f"job={jid} " in r.getMessage()]
    # The thread writes it after the row in upload_job_logs awaited above, so it may still be on its way.
    assert _esperar(lambda: len(lines()) >= 2)
    lineas = lines()
    assert [linea.split(" ")[1] for linea in lineas] == ["[start]", "[end]"]
    assert "resultado=cancelled" in lineas[-1]


def test_una_fila_ready_sin_arrancar_sigue_sin_poderse_cancelar(db_conn, tmp_path):
    jid = _fila_lista(db_conn, tmp_path / "p.mkv")
    assert cancel_upload_job(jid, conn=db_conn)["ok"] is False
    assert _estado(db_conn, jid)["status"] == "ready"


def test_cancelado_antes_de_llegar_a_la_puerta_no_se_lanza(db_conn, tmp_path, puerta, monkeypatch):
    """La carrera entre comprobar el estado y acquire(): Cancelar llega cuando
    el hilo aún no espera, así que no hay nada que retirar en la puerta."""
    from unittest.mock import MagicMock
    jid = _fila_lista(db_conn, tmp_path / "p.mkv", stage=ue.ETAPA_ESPERANDO_TURNO)
    assert cancel_upload_job(jid, conn=db_conn)["ok"] is True
    assert puerta._retirados == set()
    popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", popen)

    ue._run_uploadrr_subprocess(jid, _cmd(tmp_path), [])

    popen.assert_not_called()
    assert _estado(db_conn, jid)["status"] == "cancelled"
    assert puerta._active == 0


def test_cancelado_justo_al_tocarle_plaza_no_se_lanza(db_conn, tmp_path, puerta, monkeypatch):
    from unittest.mock import MagicMock
    jid = _fila_lista(db_conn, tmp_path / "p.mkv", stage=ue.ETAPA_ESPERANDO_TURNO)
    entrar = puerta.acquire

    def entrar_y_cancelar(job_id, **kw):
        dentro = entrar(job_id, **kw)
        assert cancel_upload_job(job_id, conn=db_conn)["ok"] is True
        return dentro

    monkeypatch.setattr(puerta, "acquire", entrar_y_cancelar)
    popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", popen)

    ue._run_uploadrr_subprocess(jid, _cmd(tmp_path), [])

    popen.assert_not_called()
    assert _estado(db_conn, jid)["status"] == "cancelled"
    assert puerta._active == 0


def test_una_cancelacion_desde_otro_proceso_tambien_lo_saca_de_la_cola(db_conn, tmp_path, puerta, monkeypatch):
    """El CLI espera plaza en su propio proceso: la web solo puede escribir la
    fila. La espera la mira en cada vuelta."""
    from unittest.mock import MagicMock
    jid = _fila_lista(db_conn, tmp_path / "p.mkv", stage=ue.ETAPA_ESPERANDO_TURNO)
    popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", popen)
    ocupa = _fila_en_cola(db_conn)
    assert puerta.acquire(ocupa)
    try:
        hilo = threading.Thread(target=ue._run_uploadrr_subprocess, args=(jid, _cmd(tmp_path), []))
        hilo.start()
        assert _esperar(lambda: jid in puerta._waiting)
        db_conn.execute("UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled' WHERE id = ?", (jid,))
        db_conn.commit()
        hilo.join(timeout=6)
        assert not hilo.is_alive()
        assert puerta._active == 1
    finally:
        puerta.release()
    popen.assert_not_called()


def test_si_entra_mientras_se_cancela_se_cancela_como_en_marcha(db_conn, tmp_path, monkeypatch):
    """Leyó 'ready' esperando, pero antes de escribir ya estaba en marcha: la
    escritura condicionada falla y se cancela como lo que es ahora."""
    jid = _fila_lista(db_conn, tmp_path / "p.mkv", stage=ue.ETAPA_ESPERANDO_TURNO)
    vieja = dict(_estado(db_conn, jid))
    db_conn.execute("UPDATE upload_jobs SET status = 'running', stage = 'running' WHERE id = ?", (jid,))
    db_conn.commit()
    real = ue.get_upload_job
    lecturas = []

    def leer(job_id, conn=None):
        lecturas.append(job_id)
        return vieja if len(lecturas) == 1 else real(job_id, conn=conn)

    monkeypatch.setattr(ue, "get_upload_job", leer)  # upload_queue lo pide al paquete
    monkeypatch.setattr(ciclo_de_vida, "get_upload_job", leer)
    r = cancel_upload_job(jid, conn=db_conn)

    assert r["ok"] is True
    assert len(lecturas) >= 2
    assert real(jid, conn=db_conn)["status"] == "cancelled"


def test_si_sale_de_la_cola_mientras_se_cancela_no_se_pisa_el_running(db_conn, tmp_path, monkeypatch):
    """Leyó 'queued', pero antes de escribir ya estaba en marcha: la escritura
    condicionada falla y se cancela como un trabajo en marcha (matando el proceso)."""
    jid = _fila_lista(db_conn, tmp_path / "q.mkv")
    db_conn.execute("UPDATE upload_jobs SET status = 'queued', stage = 'queued' WHERE id = ?", (jid,))
    db_conn.commit()
    vieja = dict(_estado(db_conn, jid))
    db_conn.execute("UPDATE upload_jobs SET status = 'running', stage = 'running' WHERE id = ?", (jid,))
    db_conn.commit()
    real = ue.get_upload_job
    lecturas = []

    def leer(job_id, conn=None):
        lecturas.append(job_id)
        return vieja if len(lecturas) == 1 else real(job_id, conn=conn)

    retiradas = []
    import emuwarez_uploadrr.services.upload_queue as uq
    monkeypatch.setattr(uq, "retirar_de_la_cola", lambda j: retiradas.append(j))
    monkeypatch.setattr(ue, "get_upload_job", leer)  # upload_queue lo pide al paquete
    monkeypatch.setattr(ciclo_de_vida, "get_upload_job", leer)
    r = cancel_upload_job(jid, conn=db_conn)

    assert r["ok"] is True and len(lecturas) >= 2
    assert retiradas == []  # no se trató como uno en cola
    assert real(jid, conn=db_conn)["status"] == "cancelled"


def test_a_direct_start_does_not_run_over_a_resend_of_the_same_content(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    """A resend to qBittorrent shares the prepared file and Uploadrr tmp/<name>: the direct start waits for it."""
    from unittest.mock import MagicMock
    preparado = tmp_path / "prepared.mkv"
    preparado.write_bytes(b"\x00")
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _fila_lista(db_conn, preparado)
    resending = db_conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, prepared_path, reenvio_qbit_estado, created_at, updated_at)"
        " VALUES ('Peli 2024', '', 'completed', 'finished', ?, 'en_curso', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(preparado),)).lastrowid
    db_conn.commit()
    popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", popen)

    r = ue.start_upload_job(jid, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN, conn=db_conn)

    assert r["error"] == "reenvio_en_curso" and f"#{resending}" in r["errors"][0]
    assert (_estado(db_conn, jid)["status"], _estado(db_conn, jid)["stage"]) == ("ready", "preflight")
    popen.assert_not_called()


def test_a_second_start_of_a_job_already_waiting_is_refused_before_it_writes(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    """Start A took the wait; start B finds it taken. B must not write the stage: if A then hits a resend and gives
    its wait back, a late write from B would leave the row waiting with no thread behind it."""
    from unittest.mock import MagicMock
    preparado = tmp_path / "prepared.mkv"
    preparado.write_bytes(b"\x00")
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _fila_lista(db_conn, preparado, stage=ue.ETAPA_ESPERANDO_TURNO)
    db_conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, prepared_path, reenvio_qbit_estado, created_at, updated_at)"
        " VALUES ('Peli 2024', '', 'completed', 'finished', ?, 'en_curso', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(preparado),))
    db_conn.commit()
    popen = MagicMock()
    monkeypatch.setattr("subprocess.Popen", popen)
    escrituras = []
    import emuwarez_uploadrr.services.upload_states as estados
    original = estados.escribir_estado

    def _anota(job_id, **kw):
        escrituras.append(kw.get("stage"))
        return original(job_id, **kw)
    monkeypatch.setattr(estados, "escribir_estado", _anota)
    r = ue.start_upload_job(jid, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN, conn=db_conn)
    assert r["error"] == "ya_en_espera" and r["message"]
    assert escrituras == []
    assert not popen.called
    # A gives its wait back afterwards: nothing from B puts the row back to waiting.
    original(jid, desde={"ready"}, stage="preflight", conn=db_conn)
    assert _estado(db_conn, jid)["stage"] == "preflight"


def test_a_start_gives_back_the_stage_the_row_had_when_it_took_the_wait_not_a_stale_read(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    """B read the job while A held the wait ('queued'); A then gave it back ('preflight'). B's take succeeds, and when a
    resend blocks it, B must give back 'preflight' (what the row had), not its stale 'queued'."""
    from unittest.mock import MagicMock
    import emuwarez_uploadrr.services.upload_execution.ejecucion as ejecucion
    preparado = tmp_path / "prepared.mkv"
    preparado.write_bytes(b"\x00")
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _fila_lista(db_conn, preparado)
    db_conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, prepared_path, reenvio_qbit_estado, created_at, updated_at)"
        " VALUES ('Peli 2024', '', 'completed', 'finished', ?, 'en_curso', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(preparado),))
    db_conn.commit()
    original = ejecucion.validate_upload_job_start

    def _lectura_vieja(*a, **kw):
        r = original(*a, **kw)
        if r.get("job"):
            r["job"] = {**r["job"], "stage": ue.ETAPA_ESPERANDO_TURNO}
        return r
    monkeypatch.setattr(ejecucion, "validate_upload_job_start", _lectura_vieja)
    monkeypatch.setattr("subprocess.Popen", MagicMock())
    r = ue.start_upload_job(jid, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN, conn=db_conn)
    assert r["error"] == "reenvio_en_curso"
    assert _estado(db_conn, jid)["stage"] == "preflight"


def test_the_api_answers_409_to_a_second_start_of_a_waiting_job(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    from unittest.mock import MagicMock
    preparado = tmp_path / "prepared.mkv"
    preparado.write_bytes(b"\x00")
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _fila_lista(db_conn, preparado, stage=ue.ETAPA_ESPERANDO_TURNO)
    monkeypatch.setattr("subprocess.Popen", MagicMock())
    r = client.post(f"/api/uploads/{jid}/start", headers=auth_headers,
                    json={"dry_run": False, "start": True, "confirmation": ue.CONFIRMATION_TOKEN})
    assert r.status_code == 409 and "esperando plaza" in r.json()["detail"]


def test_the_api_answers_409_when_a_resend_blocks_a_direct_start(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    from unittest.mock import MagicMock
    preparado = tmp_path / "prepared.mkv"
    preparado.write_bytes(b"\x00")
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _fila_lista(db_conn, preparado)
    db_conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, prepared_path, reenvio_qbit_estado, created_at, updated_at)"
        " VALUES ('Peli 2024', '', 'completed', 'finished', ?, 'en_curso', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(preparado),))
    db_conn.commit()
    monkeypatch.setattr("subprocess.Popen", MagicMock())
    r = client.post(f"/api/uploads/{jid}/start", headers=auth_headers,
                    json={"dry_run": False, "start": True, "confirmation": ue.CONFIRMATION_TOKEN})
    assert r.status_code == 409 and "reenviando a qBittorrent" in r.json()["detail"]


def test_upload_api_keeps_waiting_jobs_in_sqlite_and_can_cancel_them(
        client, auth_headers, db_conn, tmp_path, subidas_reales, monkeypatch):
    from emuwarez_uploadrr.database import connect

    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 1)
    first_started = threading.Event()
    release = threading.Event()
    ran = []

    def prepare(job_id):
        ran.append(job_id)
        first_started.set()
        assert release.wait(5)
        with connect() as conn:
            conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    monkeypatch.setattr(uq, "_run_queued_job", prepare)

    def enqueue(name):
        item = _peli(db_conn, tmp_path, name)
        response = client.post(f"/api/library/{item}/upload/queue", headers=auth_headers, json={})
        assert response.status_code == 200 and response.json()["status"] == "queued", response.text
        return response.json()["job"]["id"]

    a = enqueue("A.mkv")
    try:
        assert first_started.wait(3)
        b = enqueue("B.mkv")
        c = enqueue("C.mkv")
        with uq._LOCK:
            assert uq._EN_CURSO == {a}
        assert uq.get_queue_positions() == {b: (1, 2), c: (2, 2)}
        assert client.get(f"/api/uploads/{b}", headers=auth_headers).json()["status"] == "queued"
        assert client.post(f"/api/uploads/{c}/cancel", headers=auth_headers).json()["ok"]
        assert uq.get_queue_positions() == {b: (1, 1)}
    finally:
        release.set()
    assert _esperar(lambda: _estado(db_conn, b)["status"] == "completed")
    assert ran == [a, b]
    assert _estado(db_conn, c)["status"] == "cancelled"
    assert _esperar(lambda: uq._DISPATCHER is None and all(_hilo_terminado(jid) for jid in (a, b)))


def test_same_source_wait_does_not_take_a_dispatch_worker(db_conn, tmp_path, subidas_reales, monkeypatch):
    from emuwarez_uploadrr.database import connect

    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 2)
    item = _peli(db_conn, tmp_path)
    first = _fila_en_cola(db_conn, item)
    same = _fila_en_cola(db_conn, item)
    other = _fila_en_cola(db_conn, _peli(db_conn, tmp_path, "Other.mkv"))
    ran = []
    release = threading.Event()

    def prepare(job_id):
        ran.append(job_id)
        if job_id == first:
            assert release.wait(5)
        with connect() as conn:
            conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    monkeypatch.setattr(uq, "_run_queued_job", prepare)
    try:
        for jid in (first, same, other):
            uq._lanzar_trabajo(jid)
        assert _esperar(lambda: _estado(db_conn, other)["status"] == "completed")
        assert same not in ran
        assert _estado(db_conn, same)["status"] == "queued"
    finally:
        release.set()
    assert _esperar(lambda: _estado(db_conn, same)["status"] == "completed")
    assert ran.index(first) < ran.index(same)
    assert _esperar(lambda: uq._DISPATCHER is None and all(_hilo_terminado(jid) for jid in (first, same, other)))


def test_pending_work_is_not_started_during_shutdown_or_replayed_on_restart(
        db_conn, tmp_path, subidas_reales, monkeypatch):
    from emuwarez_uploadrr.database import connect

    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 1)
    first, waiting = (_fila_en_cola(db_conn, _peli(db_conn, tmp_path, name)) for name in ("A.mkv", "B.mkv"))
    entered, release = threading.Event(), threading.Event()
    ran = []

    def prepare(job_id):
        ran.append(job_id)
        entered.set()
        assert release.wait(5)
        with connect() as conn:
            conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    monkeypatch.setattr(uq, "_run_queued_job", prepare)
    try:
        uq._lanzar_trabajo(first)
        assert entered.wait(3)
        uq._lanzar_trabajo(waiting)
        uq.stop_dispatching_uploads()
        late = _fila_en_cola(db_conn, _peli(db_conn, tmp_path, "Late.mkv"))
        with pytest.raises(uq._DispatchClosed):
            uq._lanzar_trabajo(late)
        assert uq.get_queue_positions() == {}
    finally:
        release.set()
    assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(first))
    assert ran == [first]
    assert _estado(db_conn, waiting)["status"] == "queued"
    assert _estado(db_conn, late)["status"] == "failed"
    assert uq.reconcile_interrupted_jobs(conn=db_conn) == 1
    uq.start_dispatching_uploads()
    fresh = _fila_en_cola(db_conn, _peli(db_conn, tmp_path, "Next lifecycle.mkv"))
    uq._lanzar_trabajo(fresh)
    assert _esperar(lambda: _estado(db_conn, fresh)["status"] == "completed")
    assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(fresh))
    assert ran == [first, fresh]
    assert _estado(db_conn, waiting)["status"] == _estado(db_conn, late)["status"] == "failed"


@pytest.mark.parametrize("final_status", ["running", "completed", "cancelled"])
def test_worker_cleanup_does_not_change_the_jobs_status(db_conn, monkeypatch, final_status):
    job_id = _fila_en_cola(db_conn)
    db_conn.execute("UPDATE upload_jobs SET status = ? WHERE id = ?", (final_status, job_id))
    db_conn.commit()

    def cleanup_error(_):
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(uq, "_run_queued_job", cleanup_error)
    uq._correr_trabajo(job_id)
    assert _estado(db_conn, job_id)["status"] == final_status
    assert _hilo_terminado(job_id)


@pytest.mark.parametrize("initial", ["queued", "running", "completed", "cancelled"])
def test_opening_the_preparation_log_releases_its_slot_without_overwriting_later_states(
        db_conn, puerta, monkeypatch, initial):
    job_id = _fila_en_cola(db_conn)
    db_conn.execute("UPDATE upload_jobs SET status = ? WHERE id = ?", (initial, job_id))
    db_conn.commit()
    monkeypatch.setattr(uq, "_copy_no_longer_valid", lambda *_: False)
    monkeypatch.setattr(uq, "_esperar_a_la_anterior", lambda *_: True)
    monkeypatch.setattr(ue, "_esta_cancelado", lambda *_: False)

    def start_log(*args, **kwargs):
        raise OSError("Temporary logging failure")

    monkeypatch.setattr(uq, "log_event", start_log)
    uq._run_queued_job(job_id)
    assert puerta._active == 0
    assert _estado(db_conn, job_id)["status"] == ("failed" if initial == "queued" else initial)
    logs = db_conn.execute("SELECT level, message FROM upload_job_logs WHERE upload_job_id = ?", (job_id,)).fetchall()
    assert [row["level"] for row in logs] == {"queued": ["error"], "cancelled": ["warning"]}.get(initial, [])
    if initial == "cancelled":
        assert "Error posterior a la cancelación:" in logs[0]["message"]
        assert "Temporary logging failure" in logs[0]["message"]


@pytest.mark.parametrize("where", ["construct", "start"])
@pytest.mark.parametrize("claimed", [False, True])
def test_dispatcher_failure_withdraws_only_the_new_pending_job(db_conn, subidas_reales, monkeypatch, where, claimed):
    waiting, new = _fila_en_cola(db_conn), _fila_en_cola(db_conn)
    pending = {waiting}
    monkeypatch.setattr(uq, "_PENDING", pending)
    assert uq._DISPATCHER is None

    def fail():
        if claimed:
            uq.escribir_estado(new, desde=("queued",), status="running", stage="running", conn=db_conn)
        raise MemoryError("Temporary dispatcher allocation failure")

    class Dispatcher:
        def __init__(self, *, target, args, name, daemon):
            assert name == "upload-dispatch"
            if where == "construct":
                fail()

        def start(self):
            fail()

    monkeypatch.setattr(threading, "Thread", Dispatcher)
    with pytest.raises(MemoryError, match="Temporary dispatcher allocation failure"):
        uq._lanzar_trabajo(new)

    assert pending == {waiting}
    assert uq._DISPATCHER is None and uq._DISPATCH_STOP is None
    assert _estado(db_conn, waiting)["status"] == "queued"
    assert _estado(db_conn, new)["status"] == ("running" if claimed else "failed")
    if claimed:
        assert _estado(db_conn, new)["error_message"] is None


def test_positions_report_gate_first_and_omit_blocked_sources_and_external_cancellations(
        db_conn, tmp_path, puerta, subidas_reales, monkeypatch):
    from emuwarez_uploadrr.database import connect

    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 1)
    item = _peli(db_conn, tmp_path)
    occupies = _fila_en_cola(db_conn, item)
    blocked = _fila_en_cola(db_conn, item)
    gate_waiter = _fila_en_cola(db_conn, _peli(db_conn, tmp_path, "Gate.mkv"))
    pending = _fila_en_cola(db_conn, _peli(db_conn, tmp_path, "Pending.mkv"))
    db_conn.execute("UPDATE upload_jobs SET status = 'running' WHERE id = ?", (occupies,))
    db_conn.commit()
    assert puerta.acquire(occupies)

    def prepare(job_id):
        # A real concurrency gate, but no file preparation or upload.
        if puerta.acquire(job_id):
            puerta.release()

    monkeypatch.setattr(uq, "_run_queued_job", prepare)
    try:
        for jid in (blocked, gate_waiter, pending):
            uq._lanzar_trabajo(jid)
        assert _esperar(lambda: gate_waiter in puerta.posiciones())
        assert uq.get_queue_positions() == {gate_waiter: (1, 2), pending: (2, 2)}
        # A CLI in another process only changes the durable row, not this process's pending IDs.
        with connect() as writer:
            writer.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (pending,))
        assert uq.get_queue_positions() == {gate_waiter: (1, 1)}
    finally:
        uq.stop_dispatching_uploads()
        puerta.release()
    assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(gate_waiter))


def test_a_gate_exception_fails_the_waiting_job_without_releasing_someone_elses_slot(
        db_conn, puerta, monkeypatch):
    occupies, waiting = _fila_en_cola(db_conn), _fila_en_cola(db_conn)
    assert puerta.acquire(occupies)

    def acquisition_error(*args, **kwargs):
        raise OSError("Temporary error before acquiring the slot")

    monkeypatch.setattr(puerta, "acquire", acquisition_error)
    try:
        uq._correr_trabajo(waiting)
        assert _estado(db_conn, waiting)["status"] == "failed"
        assert _hilo_terminado(waiting)
        assert puerta._active == 1
        assert _estado(db_conn, occupies)["status"] == "queued"
    finally:
        puerta.release()


def test_worker_construction_failure_keeps_the_pending_job_and_frees_the_worker_count(
        db_conn, subidas_reales, monkeypatch):
    from emuwarez_uploadrr.database import connect

    failed, allow_retry = threading.Event(), threading.Event()
    real_thread = threading.Thread

    def construct(*args, **kwargs):
        if kwargs.get("name", "").startswith("subida-") and not allow_retry.is_set():
            failed.set()
            raise MemoryError("Temporary worker allocation failure")
        return real_thread(*args, **kwargs)

    def prepare(job_id):
        with connect() as conn:
            conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 1)
    monkeypatch.setattr(threading, "Thread", construct)
    monkeypatch.setattr(uq, "_run_queued_job", prepare)
    job = _fila_en_cola(db_conn)
    uq._lanzar_trabajo(job)
    try:
        assert failed.wait(3)
        assert _esperar(lambda: _hilo_terminado(job))
        assert _estado(db_conn, job)["status"] == "queued"
        assert uq.get_queue_positions() == {job: (1, 1)}
    finally:
        allow_retry.set()
        uq._DISPATCH_WAKE.set()
    assert _esperar(lambda: _estado(db_conn, job)["status"] == "completed")
    assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(job))


@pytest.mark.parametrize("blocker", ["local-upload", "local-resend", "cli-cancelled-local-upload"])
def test_dispatcher_wakes_for_committed_blocker_changes_without_losing_a_signal(
        db_conn, tmp_path, subidas_reales, monkeypatch, blocker):
    from types import SimpleNamespace
    from emuwarez_uploadrr.database import connect
    from emuwarez_uploadrr.services.upload_execution import procesos, reenvio_qbit

    externally_cancelled = blocker == "cli-cancelled-local-upload"
    terminal = "cancelled" if externally_cancelled else "completed"
    proc = SimpleNamespace(poll=lambda: 0)
    item_id = _peli(db_conn, tmp_path)
    ahead, next_job = _fila_en_cola(db_conn, item_id), _fila_en_cola(db_conn, item_id)
    if blocker == "local-resend":
        db_conn.execute("UPDATE upload_jobs SET status = 'completed', reenvio_qbit_estado = 'en_curso' WHERE id = ?",
                        (ahead,))
    else:
        db_conn.execute("UPDATE upload_jobs SET status = 'running' WHERE id = ?", (ahead,))
    db_conn.commit()
    # The uploader child is already supervised by this process; never launch a real client.
    monkeypatch.setitem(procesos._PROCESOS, ahead, proc)

    wake, about_to_wait, after_transition = threading.Event(), threading.Event(), threading.Event()
    real_wait = wake.wait
    waits = []

    def observe_wait(timeout=None):
        waits.append(timeout)
        if len(waits) == 1:
            about_to_wait.set()
            assert after_transition.wait(3)
        return real_wait(timeout)

    def prepare(job_id):
        # The write must already be visible in the worker's own connection.
        with connect() as writer:
            row = writer.execute("SELECT status, reenvio_qbit_estado FROM upload_jobs WHERE id = ?", (ahead,)).fetchone()
            assert row["status"] == terminal and row["reenvio_qbit_estado"] != "en_curso"
            writer.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    monkeypatch.setattr(wake, "wait", observe_wait)
    monkeypatch.setattr(uq, "_DISPATCH_WAKE", wake)
    monkeypatch.setattr(uq, "_run_queued_job", prepare)
    uq._lanzar_trabajo(next_job)
    try:
        assert about_to_wait.wait(3)
        assert waits == [None]
        assert not wake.is_set()
        if blocker == "local-resend":
            assert reenvio_qbit._escribir_estado(ahead, reenvio_qbit.OK, conn=db_conn)
        elif externally_cancelled:
            # The CLI mutates SQLite but does not publish to this process's Event.
            with connect() as writer:
                writer.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (ahead,))
            assert not ejecucion._finalize_job_status(ahead, "completed")
            assert not wake.is_set()
        else:
            assert uq.escribir_estado(ahead, desde=("running",), status="completed", conn=db_conn)
        assert wake.is_set() != externally_cancelled
        # A durable terminal status is not permission to reuse a live child's prepared files.
        assert uq._dispatch_plan(db_conn, [next_job], 1, check_shared=True) == ([], set(), None)
        ejecucion._soltar_proceso(ahead, proc)
        assert ahead not in procesos._PROCESOS
        assert wake.is_set()
    finally:
        after_transition.set()

    assert _esperar(lambda: _estado(db_conn, next_job)["status"] == "completed")
    assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(next_job))


@pytest.mark.parametrize("stopping", [False, True])
def test_full_preparation_pool_waits_for_a_worker_and_does_not_scan(db_conn, subidas_reales, monkeypatch, stopping):
    from emuwarez_uploadrr.database import connect

    occupied, next_job = _fila_en_cola(db_conn), _fila_en_cola(db_conn)
    db_conn.execute("UPDATE upload_jobs SET status = 'preparing' WHERE id = ?", (occupied,))
    db_conn.commit()
    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 1)
    monkeypatch.setattr(uq, "_EN_CURSO", {occupied})
    wake, waiting, observed = threading.Event(), threading.Event(), []
    real_wait, plan = wake.wait, uq._dispatch_plan
    scans = []

    def observe_wait(timeout=None):
        observed.append(timeout)
        waiting.set()
        return real_wait(timeout)

    def scan(conn, pending, free, **kwargs):
        scans.append((tuple(pending), free))
        return plan(conn, pending, free, **kwargs)

    def prepare(job_id):
        with connect() as writer:
            writer.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    monkeypatch.setattr(wake, "wait", observe_wait)
    monkeypatch.setattr(uq, "_DISPATCH_WAKE", wake)
    monkeypatch.setattr(uq, "_dispatch_plan", scan)
    monkeypatch.setattr(uq, "_run_queued_job", prepare)
    uq._lanzar_trabajo(next_job)
    try:
        assert waiting.wait(3)
        assert observed == [None]
        assert scans == []
        if stopping:
            uq.stop_dispatching_uploads()
            assert _esperar(lambda: uq._DISPATCHER is None)
    finally:
        # Follow the same ordering as a preparation worker finishing: release, then wake.
        with uq._LOCK:
            uq._EN_CURSO.discard(occupied)
        uq.wake_upload_dispatcher()

    if stopping:
        assert _estado(db_conn, next_job)["status"] == "queued"
        assert scans == []
    else:
        assert _esperar(lambda: _estado(db_conn, next_job)["status"] == "completed")
        assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(next_job))
        assert scans == [((next_job,), 1)]


def test_releasing_a_concurrency_slot_signals_after_shared_lease_is_returned(db_conn, puerta, monkeypatch):
    job_id = _fila_en_cola(db_conn)
    assert puerta.acquire(job_id)
    lease = puerta._plazas[-1]
    lease_class = type(lease)
    real_release = lease_class.soltar
    trace = []

    def release(this):
        real_release(this)
        trace.append("lease returned")

    monkeypatch.setattr(lease_class, "soltar", release)
    monkeypatch.setattr(uq, "wake_upload_dispatcher", lambda: trace.append("wake"))
    puerta.release()

    assert trace == ["lease returned", "wake"]


def test_dispatcher_exits_when_external_state_has_withdrawn_its_last_job(db_conn, monkeypatch):
    job_id = _fila_en_cola(db_conn)
    db_conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (job_id,))
    db_conn.commit()
    pending, stop = {job_id}, threading.Event()
    wake = threading.Event()

    def unexpected_wait(*args, **kwargs):
        pytest.fail("No timed or event wait is needed when all pending IDs were withdrawn")

    monkeypatch.setattr(uq, "_PENDING", pending)
    monkeypatch.setattr(uq, "_DISPATCH_WAKE", wake)
    monkeypatch.setattr(wake, "wait", unexpected_wait)
    uq._dispatch(stop)

    assert not pending


def test_cli_unblocks_its_followers_without_the_scheduler_or_consuming_a_prep_worker(
        db_conn, isolated_db, tmp_path, subidas_reales, monkeypatch):
    import subprocess
    import sys

    from fastapi.testclient import TestClient

    from emuwarez_uploadrr.database import connect
    from emuwarez_uploadrr.web import app as web_app

    scheduler_started = threading.Event()

    async def no_scheduler():
        scheduler_started.set()

    monkeypatch.setenv("EMUWAREZ_DISABLE_SCHEDULER", "1")
    monkeypatch.setattr(web_app, "_scheduler_loop", no_scheduler)
    monkeypatch.setattr(uq, "_MAX_QUEUE_WORKERS", 1)
    monkeypatch.setattr(uq, "ESPERA_ENTRE_TRACKERS_S", 0.03)
    watcher_started = threading.Event()
    real_wait = uq._esperar_a_la_anterior
    active_watchers = []

    def watch(job_id, *, watcher_stop=None):
        assert watcher_stop is not None
        active_watchers.append(job_id)
        try:
            assert len(active_watchers) == 1
            watcher_started.set()
            return real_wait(job_id, watcher_stop=watcher_stop)
        finally:
            active_watchers.remove(job_id)

    def prepare(job_id):
        # Record admission only, without invoking Uploadrr.
        with connect() as writer:
            writer.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job_id,))

    def cancel_from_cli(job_id):
        result = subprocess.run(
            [sys.executable, "emuwarez_uploader.py", "--db", str(isolated_db / "emuwarez_uploadrr.db"),
             "upload", "cancel", str(job_id)],
            capture_output=True, text=True, timeout=5,
        )
        assert result.returncode == 0, (result.stdout, result.stderr)

    wake = threading.Event()
    real_dispatch_wait = wake.wait
    waits = []

    def observe_dispatch_wait(timeout=None):
        waits.append(timeout)
        return real_dispatch_wait(timeout)

    monkeypatch.setattr(wake, "wait", observe_dispatch_wait)
    monkeypatch.setattr(uq, "_DISPATCH_WAKE", wake)
    monkeypatch.setattr(uq, "_esperar_a_la_anterior", watch)
    monkeypatch.setattr(uq, "_run_queued_job", prepare)

    with TestClient(web_app.create_app()):
        # Add the predecessors after boot reconciliation; they belong to the separate CLI, not to this queue.
        source_a, source_b, independent = (_peli(db_conn, tmp_path, name) for name in ("A.mkv", "B.mkv", "C.mkv"))
        ahead_a, after_a = (_fila_en_cola(db_conn, source_a) for _ in range(2))
        ahead_b, after_b = (_fila_en_cola(db_conn, source_b) for _ in range(2))
        other = _fila_en_cola(db_conn, independent)
        uq._lanzar_trabajo(after_a)
        assert watcher_started.wait(3)
        uq._lanzar_trabajo(after_b)
        uq._lanzar_trabajo(other)
        assert _esperar(lambda: _estado(db_conn, other)["status"] == "completed")
        assert _estado(db_conn, after_a)["status"] == _estado(db_conn, after_b)["status"] == "queued"

        # B finishes first, while the sole legacy waiter could still be watching A.
        cancel_from_cli(ahead_b)
        assert _esperar(lambda: _estado(db_conn, after_b)["status"] == "completed")
        assert _estado(db_conn, after_a)["status"] == "queued"
        cancel_from_cli(ahead_a)
        assert _esperar(lambda: _estado(db_conn, after_a)["status"] == "completed")
        assert _esperar(lambda: uq._SHARED_WAITER_STOP is None and uq._DISPATCHER is None)

        # Shutdown must also stop the legacy waiter even with an unresolved CLI predecessor.
        watcher_started.clear()
        source_late = _peli(db_conn, tmp_path, "Late.mkv")
        _, late = (_fila_en_cola(db_conn, source_late) for _ in range(2))
        uq._lanzar_trabajo(late)
        assert watcher_started.wait(3)

    assert _esperar(lambda: uq._SHARED_WAITER_STOP is None and uq._DISPATCHER is None)
    assert _estado(db_conn, late)["status"] == "queued"
    assert not scheduler_started.is_set()
    assert not active_watchers
    assert waits and all(timeout is None for timeout in waits)


@pytest.mark.parametrize("outcome", ["killed", "permission-denied", "process-gone", "already-exited"])
def test_worker_cleanup_only_waits_for_a_live_child_after_sending_sigkill(monkeypatch, outcome):
    from types import SimpleNamespace
    from emuwarez_uploadrr.services.upload_execution import procesos

    entered_wait, allow_exit, confirmed_exit, woken = (threading.Event() for _ in range(4))
    job_id = 776
    signals = []

    def wait(*, timeout=None):
        assert timeout == (None if outcome == "permission-denied" else ejecucion._REAP_GRACE_S)
        entered_wait.set()
        assert allow_exit.wait(3)
        confirmed_exit.set()
        return -ejecucion.signal.SIGKILL

    def send(pid, sig):
        signals.append((pid, sig))
        if outcome == "permission-denied":
            raise PermissionError
        if outcome == "process-gone":
            confirmed_exit.set()
            raise ProcessLookupError

    def wake():
        assert job_id not in procesos._PROCESOS
        if outcome in ("killed", "permission-denied"):
            assert confirmed_exit.is_set()
        woken.set()

    proc = SimpleNamespace(pid=776, poll=lambda: 0 if outcome == "already-exited" or confirmed_exit.is_set() else None,
                           wait=wait)
    monkeypatch.setitem(procesos._PROCESOS, job_id, proc)
    monkeypatch.setattr(procesos, "os", SimpleNamespace(killpg=send))
    monkeypatch.setattr(uq, "wake_upload_dispatcher", wake)
    worker = threading.Thread(target=ejecucion._soltar_proceso, args=(job_id, proc))
    worker.start()
    try:
        if outcome in ("killed", "permission-denied"):
            assert entered_wait.wait(3)
            assert procesos._PROCESOS[job_id] is proc
            assert not woken.is_set()
            if outcome == "permission-denied":
                worker.join(timeout=3)
                assert not worker.is_alive()  # only the reaper may wait when the signal was rejected
        else:
            assert woken.wait(3)
            assert not entered_wait.is_set()
    finally:
        allow_exit.set()
        worker.join(timeout=3)

    assert not worker.is_alive() and woken.wait(3)
    assert signals == ([] if outcome == "already-exited" else [(776, ejecucion.signal.SIGKILL)])


@pytest.mark.parametrize("parallel", [0, 2])
def test_same_content_keeps_its_owner_between_prep_exit_and_running(
        db_conn, tmp_path, puerta, subidas_reales, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch, parallel):
    from emuwarez_uploadrr.services.upload_execution import procesos

    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    prepared = tmp_path / "shared.mkv"
    prepared.write_bytes(b"fixture")
    other_path = tmp_path / "independent.mkv"
    other_path.write_bytes(b"fixture")
    first = _fila_lista(db_conn, prepared)
    second = _fila_lista(db_conn, prepared)
    other = _fila_lista(db_conn, other_path)
    db_conn.execute("UPDATE upload_jobs SET status = 'queued', stage = 'queued'")
    db_conn.commit()
    monkeypatch.setattr(concurrencia, "get_upload_max_concurrent", lambda conn=None: parallel)
    monkeypatch.setattr(uq, "PASOS", (uq.Paso("iniciar", "verificacion_presubida", uq._paso_iniciar),))
    monkeypatch.setattr(uq, "_cargar_trabajo", lambda job_id, conn: uq._Trabajo(
        job_id=job_id, conn=conn, job=dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()),
        item={}, item_id=0, is_season=False, overrides=None, season_overrides={}))
    monkeypatch.setattr(uq, "_populate_ready", lambda job_id, *_args, conn, **_kwargs:
                        uq.escribir_estado(job_id, desde=("preparing",), status="ready", stage="preflight", conn=conn))

    entering, write_running, running, finish = (threading.Event() for _ in range(4))

    def execute(job_id, _cmd, _secrets):
        # The real handoff and slot wrapper run; pause before the execution body would persist 'running'.
        if job_id == first:
            entering.set()
            assert write_running.wait(3)
        assert uq.escribir_estado(job_id, desde=("ready",), status="running", stage="running")
        if job_id == first:
            running.set()
            assert finish.wait(3)
        assert uq.escribir_estado(job_id, desde=("running",), status="completed", stage="completed")

    monkeypatch.setattr(ejecucion, "_run_uploadrr_subprocess_body", execute)
    uq._lanzar_trabajo(first)
    try:
        assert entering.wait(3)
        assert _esperar(lambda: _hilo_terminado(first))
        assert _estado(db_conn, first)["status"] == "ready"
        assert first not in procesos._PROCESOS
        assert uq._dispatch_plan(db_conn, [second, other], 2)[0] == [other]
        assert uq._anterior_en_curso(db_conn, second)["id"] == first

        uq._lanzar_trabajo(second)
        uq._lanzar_trabajo(other)
        assert _esperar(lambda: _estado(db_conn, other)["status"] == "completed" and other not in uq._local_content_owners())
        assert _estado(db_conn, second)["status"] == "queued" and puerta._active == 1
        write_running.set()
        assert running.wait(3)
        assert _estado(db_conn, second)["status"] == "queued"
    finally:
        write_running.set()
        finish.set()

    assert _esperar(lambda: _estado(db_conn, second)["status"] == "completed")
    assert _esperar(lambda: puerta._active == 0 and not ({first, second, other} & uq._local_content_owners()))


@pytest.mark.parametrize("replacement", [False, True])
def test_a_stuck_child_keeps_its_content_but_not_its_slot(db_conn, tmp_path, puerta, monkeypatch, replacement):
    import subprocess
    from types import SimpleNamespace
    from emuwarez_uploadrr.services.upload_execution import procesos, reenvio_qbit

    prepared = tmp_path / "shared.mkv"
    prepared.write_bytes(b"fixture")
    job = _fila_lista(db_conn, prepared)
    following = _fila_lista(db_conn, prepared)
    other = _fila_en_cola(db_conn)
    reaping, exit_child, reaped = (threading.Event() for _ in range(3))
    observed = []

    def wait(*, timeout=None):
        observed.append(timeout)
        if timeout is not None:
            raise subprocess.TimeoutExpired("synthetic-exit", timeout)
        reaping.set()
        assert exit_child.wait(3)
        return -ejecucion.signal.SIGKILL

    proc = SimpleNamespace(pid=776, poll=lambda: 0 if exit_child.is_set() else None, wait=wait)
    newer = SimpleNamespace()
    real_forget = ejecucion._forget_process

    def forget(job_id, child):
        real_forget(job_id, child)
        reaped.set()

    def body(job_id, _cmd, _secrets):
        assert uq.escribir_estado(job_id, desde=("ready",), status="failed", stage="failed")
        ejecucion._soltar_proceso(job_id, proc)

    monkeypatch.setitem(procesos._PROCESOS, job, proc)
    monkeypatch.setattr(ejecucion, "_senalar_grupo", lambda *_: True)
    monkeypatch.setattr(ejecucion, "_forget_process", forget)
    monkeypatch.setattr(ejecucion, "_run_uploadrr_subprocess_body", body)
    try:
        ejecucion._run_uploadrr_subprocess(job, {}, [])
        assert reaping.wait(3)
        assert observed == [ejecucion._REAP_GRACE_S, None]
        assert procesos._PROCESOS[job] is proc
        assert puerta._active == 0
        assert puerta.acquire(other)
        puerta.release()
        assert uq.other_live_job_for_content(db_conn, following)["id"] == job
        assert not reenvio_qbit._escribir_estado(job, reenvio_qbit.EN_CURSO, solo_si_libre=True, conn=db_conn)
        refused = ue.delete_upload_job(job, confirmation=ue.DELETE_CONFIRMATION_TOKEN, conn=db_conn)
        assert refused["error"] == "invalid_status"
        if replacement:
            monkeypatch.setitem(procesos._PROCESOS, job, newer)
    finally:
        exit_child.set()

    assert reaped.wait(3)
    assert procesos._PROCESOS.get(job) is (newer if replacement else None)


def test_launch_failure_withdraws_handoff_without_releasing_preparation_slot(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    from emuwarez_uploadrr.services.upload_execution import procesos

    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    prepared = tmp_path / "prepared.mkv"
    prepared.write_bytes(b"fixture")
    job = _fila_lista(db_conn, prepared)
    assert puerta.acquire(job)

    def fail(_thread):
        assert job in procesos._UPLOAD_HANDOFFS
        raise RuntimeError("thread unavailable")

    monkeypatch.setattr(threading.Thread, "start", fail)
    try:
        with pytest.raises(RuntimeError, match="thread unavailable"):
            ue.start_upload_job(job, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN, conn=db_conn,
                                pre_gated=True)
        assert job not in procesos._UPLOAD_HANDOFFS
        assert puerta._active == 1  # preparation still owns this release
    finally:
        puerta.release()


@pytest.mark.parametrize("outcome", ["db", "rejected", "claimed", "cancelled"])
def test_failed_final_intake_validation_only_changes_the_preparations_ready_row(
        db_conn, tmp_path, puerta, monkeypatch, outcome):
    import sqlite3
    from types import SimpleNamespace

    from emuwarez_uploadrr.services import intake_folder

    prepared = tmp_path / "prepared.mkv"
    prepared.write_bytes(b"fixture")
    job = _fila_en_cola(db_conn, _peli(db_conn, tmp_path))
    row = _estado(db_conn, job)
    work = SimpleNamespace(job_id=job, item_id=row["library_item_id"], conn=db_conn, job=row,
                           season_overrides=None, plan_nombre=None, destino_uploadrr="", ficheros=[],
                           puerta_traspasada=False)

    def ready(*_args, **_kwargs):
        work.destino_uploadrr = str(prepared)
        return uq.escribir_estado(job, status="ready", stage="preflight", conn=db_conn)

    def approval(_conn, _job, *, source=None, prepared=None):
        if prepared is None:
            return True  # the step gate passed; only the final check fails
        if outcome == "rejected":
            return False
        if outcome == "claimed":
            assert uq.escribir_estado(job, desde=("ready",), stage=ue.ETAPA_ESPERANDO_TURNO, conn=db_conn)
        if outcome == "cancelled":
            assert uq.escribir_estado(job, desde=("ready",), status="cancelled", stage="cancelled", conn=db_conn)
        raise sqlite3.OperationalError("temporary storage failure")

    def unexpected_start(*args, **kwargs):
        pytest.fail("A failed intake check must not launch Uploadrr")

    monkeypatch.setattr(uq, "PASOS", [uq.PASOS[-1]])
    monkeypatch.setattr(uq, "_cargar_trabajo", lambda *_: work)
    monkeypatch.setattr(uq, "_populate_ready", ready)
    monkeypatch.setattr(intake_folder, "approval_valid", approval)
    monkeypatch.setattr(ue, "start_upload_job", unexpected_start)
    uq._run_queued_job(job)

    assert puerta._active == 0
    final = _estado(db_conn, job)
    assert final["status"] == {"claimed": "ready", "cancelled": "cancelled"}.get(outcome, "failed")
    if outcome == "claimed":
        assert final["stage"] == ue.ETAPA_ESPERANDO_TURNO and final["error_message"] is None
    if outcome == "rejected":
        assert final["error_message"] == intake_folder.approval_error()
    if outcome == "db":
        assert "temporary storage failure" in final["error_message"]
    errors = db_conn.execute("SELECT level FROM upload_job_logs WHERE upload_job_id = ? AND level IN ('error','warning')",
                             (job,)).fetchall()
    assert [r["level"] for r in errors] == {"claimed": [], "cancelled": ["warning"]}.get(outcome, ["error"])


@pytest.mark.parametrize("failure", ["start", "wait"])
@pytest.mark.parametrize("replace", [False, True])
def test_failed_reaper_keeps_live_child_then_rechecks_its_exact_identity(monkeypatch, failure, replace):
    from types import SimpleNamespace

    from emuwarez_uploadrr.services.upload_execution import procesos

    job = 776
    exited = threading.Event()
    real_thread = threading.Thread

    def broken_wait():
        raise OSError("Temporary subprocess wait failure")

    def thread(*args, **kwargs):
        if kwargs["name"] == f"upload-reap-{job}":
            raise RuntimeError("Temporary worker allocation failure")
        return real_thread(*args, **kwargs)

    proc = SimpleNamespace(poll=lambda: 0 if exited.is_set() else None, wait=broken_wait)
    monkeypatch.setattr(procesos, "_UNOBSERVED", {})
    monkeypatch.setitem(procesos._PROCESOS, job, proc)
    if failure == "start":
        monkeypatch.setattr(ejecucion, "_senalar_grupo", lambda *_: False)
        monkeypatch.setattr(threading, "Thread", thread)
        ejecucion._soltar_proceso(job, proc)
    else:
        ejecucion._reap_process(job, proc)
    assert job in uq._local_content_owners()
    assert procesos._UNOBSERVED[job] is proc

    if replace:
        newer = SimpleNamespace()
        monkeypatch.setitem(procesos._PROCESOS, job, newer)
    exited.set()
    assert (job in uq._local_content_owners()) == replace
    assert procesos._PROCESOS.get(job) is (newer if replace else None)
    assert job not in procesos._UNOBSERVED


def test_pending_same_source_advances_after_a_failed_reaper(db_conn, tmp_path, subidas_reales, monkeypatch):
    from types import SimpleNamespace

    from emuwarez_uploadrr.services.upload_execution import procesos

    path = tmp_path / "shared.mkv"
    path.write_bytes(b"fixture")
    previous, pending = _fila_lista(db_conn, path), _fila_lista(db_conn, path)
    db_conn.execute("UPDATE upload_jobs SET status='failed' WHERE id = ?", (previous,))
    db_conn.execute("UPDATE upload_jobs SET status='queued', stage='queued' WHERE id = ?", (pending,))
    db_conn.commit()
    observed, exited, ran = (threading.Event() for _ in range(3))
    proc = SimpleNamespace(poll=lambda: 0 if exited.is_set() else None)

    def observe(job_id, *, watcher_stop):
        observed.set()
        return observe_real(job_id, watcher_stop=watcher_stop)

    def prepare(job_id):
        assert job_id == pending
        assert exited.is_set()
        ran.set()

    observe_real = uq._esperar_a_la_anterior
    monkeypatch.setattr(procesos, "_UNOBSERVED", {})
    monkeypatch.setitem(procesos._PROCESOS, previous, proc)
    monkeypatch.setattr(uq, "ESPERA_ENTRE_TRACKERS_S", 0.02)
    monkeypatch.setattr(uq, "_esperar_a_la_anterior", observe)
    monkeypatch.setattr(uq, "_run_queued_job", prepare)

    try:
        procesos._mark_unobserved(previous, proc)
        uq._lanzar_trabajo(pending)
        assert observed.wait(3)
        assert _hilo_terminado(pending) and not ran.is_set()
        exited.set()
        assert ran.wait(3)
        assert _esperar(lambda: uq._DISPATCHER is None and _hilo_terminado(pending))
        assert previous not in procesos._PROCESOS
    finally:
        exited.set()
        uq.stop_dispatching_uploads()


def test_poll_failure_preserves_one_claim_without_blocking_a_different_source(db_conn, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from emuwarez_uploadrr.services.upload_execution import procesos

    path = tmp_path / "shared.mkv"
    path.write_bytes(b"fixture")
    previous, pending = _fila_lista(db_conn, path), _fila_lista(db_conn, path)
    other = _fila_en_cola(db_conn, _peli(db_conn, tmp_path))
    db_conn.execute("UPDATE upload_jobs SET status='failed' WHERE id = ?", (previous,))
    db_conn.execute("UPDATE upload_jobs SET status='queued', stage='queued' WHERE id = ?", (pending,))
    db_conn.commit()
    exits = iter([OSError("Temporary poll failure"), 0])

    def poll():
        next_result = next(exits)
        if isinstance(next_result, OSError):
            raise next_result
        return next_result

    child = SimpleNamespace(poll=poll)
    monkeypatch.setitem(procesos._PROCESOS, previous, child)
    monkeypatch.setattr(procesos, "_UNOBSERVED", {previous: child})
    assert uq._dispatch_plan(db_conn, [pending, other], 3, check_shared=True) == ([other], set(), pending)
    assert procesos._PROCESOS[previous] is child and procesos._UNOBSERVED[previous] is child
    assert uq._dispatch_plan(db_conn, [pending, other], 3, check_shared=True) == ([pending, other], set(), None)
    assert previous not in procesos._PROCESOS and previous not in procesos._UNOBSERVED


@pytest.mark.parametrize("prep_first", [False, True])
def test_direct_start_and_prepared_handoff_share_one_durable_claim(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch, prep_first):
    from contextlib import closing

    from emuwarez_uploadrr.database import connect

    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    prepared = tmp_path / "prepared.mkv"
    prepared.write_bytes(b"fixture")
    job = _fila_lista(db_conn, prepared)
    monkeypatch.setattr(concurrencia, "get_upload_max_concurrent", lambda conn=None: 0)
    entered, finish = threading.Event(), threading.Event()
    launches = []

    def execute(job_id, _cmd, _secrets):
        launches.append(job_id)
        entered.set()
        assert finish.wait(3)
        assert uq.escribir_estado(job_id, desde=("ready",), status="completed", stage="completed")

    def start(pre_gated, conn):
        return ue.start_upload_job(job, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN,
                                   conn=conn, pre_gated=pre_gated)

    monkeypatch.setattr(ejecucion, "_run_uploadrr_subprocess_body", execute)
    assert puerta.acquire(job)  # preparation already holds one slot before exposing the ready row
    prep_owns_slot = True
    try:
        # Keep the first worker before it writes 'running'. Give the other
        # start a separate connection, as it would have from another process.
        assert start(prep_first, db_conn)["error"] is None
        prep_owns_slot = not prep_first
        assert entered.wait(3)
        assert _estado(db_conn, job)["stage"] == ue.ETAPA_ESPERANDO_TURNO
        with closing(connect()) as competing:
            assert start(not prep_first, competing)["error"] == "ya_en_espera"
        if prep_owns_slot:
            assert puerta._active == 2  # the refused handoff did not release its caller's slot
            puerta.release()
            prep_owns_slot = False
        assert puerta._active == 1
        assert launches == [job]
    finally:
        if prep_owns_slot:
            puerta.release()
        finish.set()
        assert _esperar(lambda: puerta._active == 0 and job not in uq._local_content_owners())


@pytest.mark.parametrize("pre_gated", [False, True])
@pytest.mark.parametrize("cancelled", [False, True])
def test_failed_thread_launch_returns_only_its_durable_claim(
        db_conn, tmp_path, puerta, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch,
        pre_gated, cancelled):
    _ajustes_uploadrr(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    prepared = tmp_path / "prepared.mkv"
    prepared.write_bytes(b"fixture")
    job = _fila_lista(db_conn, prepared)

    real_start = threading.Thread.start

    def fail(thread):
        if thread._target not in (ejecucion._run_uploadrr_subprocess, ejecucion._run_handed_off_upload):
            return real_start(thread)
        assert _estado(db_conn, job)["stage"] == ue.ETAPA_ESPERANDO_TURNO
        if cancelled:
            assert ue.cancel_upload_job(job, conn=db_conn)["ok"]
        raise RuntimeError("thread unavailable")

    if pre_gated:
        assert puerta.acquire(job)
    monkeypatch.setattr(threading.Thread, "start", fail)
    try:
        with pytest.raises(RuntimeError, match="thread unavailable"):
            ue.start_upload_job(job, dry_run=False, start=True, confirmation=ue.CONFIRMATION_TOKEN,
                                conn=db_conn, pre_gated=pre_gated)
        row = _estado(db_conn, job)
        assert (row["status"], row["stage"]) == (("cancelled", "cancelled") if cancelled else ("ready", "preflight"))
        assert puerta._active == int(pre_gated)
        assert job not in uq._local_content_owners()
    finally:
        if pre_gated:
            puerta.release()
