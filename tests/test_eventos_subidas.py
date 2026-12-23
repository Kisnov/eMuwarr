"""Los avisos de una subida (fase 2).

Aquí lo que importa no es que el aviso salga, sino DESDE DÓNDE sale. El estado
de una subida se escribe desde cinco sitios distintos del pipeline, y el
progreso desde el hilo que lee la salida del proceso: si el aviso se pone en
uno de esos sitios y no en la puerta común, hay caminos que no avisan y la
tabla se queda parada sin que nadie sepa por qué.
"""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services import events, upload_states

pytestmark = pytest.mark.usefixtures("emu_key")


@pytest.fixture(autouse=True)
def _limpio():
    events.forget_all()
    yield
    events.forget_all()


@pytest.fixture
def trabajo(isolated_db):
    """Una subida en la base de datos. Mismo molde que test_transiciones_de_estado."""
    conn = connect(db_path()); init_db(conn)
    cur = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, title, path, status, stage, created_at, updated_at)
           VALUES (NULL, 'Prueba', '/x.mkv', 'queued', 'queued', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
    conn.commit()
    job_id = cur.lastrowid
    conn.close()
    return job_id


def _espiar(monkeypatch, modulo=upload_states) -> list:
    avisos: list = []
    monkeypatch.setattr(modulo, "publish",
                        lambda tipo, datos=None: avisos.append((tipo, datos)) or 0)
    return avisos


def test_cambiar_de_estado_avisa(trabajo, monkeypatch):
    """`escribir_estado` es la ÚNICA puerta que escribe upload_jobs.status
    (services/upload_states.py). Por eso el aviso va ahí y no en cada uno de
    los cinco sitios que la llaman."""
    avisos = _espiar(monkeypatch)
    assert upload_states.escribir_estado(trabajo, salvo=("cancelled",), status="running") is True
    assert avisos == [("subida-estado", {"job_id": trabajo, "status": "running", "stage": None})]


def test_avanzar_de_fase_avisa(trabajo, monkeypatch):
    avisos = _espiar(monkeypatch)
    upload_states.escribir_estado(trabajo, salvo=(), status="staging", stage="preparando")
    assert avisos[0][1]["stage"] == "preparando"


def test_si_la_guardia_lo_rechaza_no_se_avisa(trabajo, monkeypatch):
    """El caso real: cancelas una subida y el proceso intenta marcarla como
    fallida justo después. La guardia lo rechaza — no ha pasado nada — así que
    avisar solo haría recargar a la interfaz para enseñar lo mismo."""
    upload_states.escribir_estado(trabajo, salvo=(), status="cancelled")
    avisos = _espiar(monkeypatch)
    assert upload_states.escribir_estado(trabajo, salvo=("cancelled",), status="failed") is False
    assert avisos == []


def test_un_trabajo_que_no_existe_no_avisa(trabajo, monkeypatch):
    avisos = _espiar(monkeypatch)
    assert upload_states.escribir_estado(999999, salvo=(), status="running") is False
    assert avisos == []


def test_avisar_no_puede_romper_una_escritura_de_estado(trabajo, monkeypatch):
    """La misma garantía que en la fase 1, y aquí importa más: si esto lanzara,
    una subida podría quedarse sin marcar como completada con el trabajo hecho.
    `publicar` traga con todo (ver services/events.py), y aun si lanzara, lo
    posterior al commit no sale de escribir_estado: quien llama daría por fallida
    una escritura hecha."""
    def _revienta(*a, **k):
        raise RuntimeError("el bus está roto")

    monkeypatch.setattr(upload_states, "publish", _revienta)
    assert upload_states.escribir_estado(trabajo, salvo=(), status="completed") is True

    # Y aun así el estado quedó escrito: el aviso va DESPUÉS del commit.
    conn = connect(db_path()); init_db(conn)
    fila = conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (trabajo,)).fetchone()
    conn.close()
    assert fila["status"] == "completed"


def test_el_registro_avisa_agrupado(trabajo, monkeypatch):
    """Cientos de líneas por segundo, un aviso por segundo. Y el aviso NO lleva
    las líneas: solo dice que las hay."""
    from emuwarez_uploadrr.services import upload_execution
    from emuwarez_uploadrr.services.upload_execution import registro

    avisos: list = []
    monkeypatch.setattr(registro, "publish_throttled",
                        lambda clave, tipo, datos=None, every=1.0: avisos.append((clave, tipo, datos)))

    for i in range(20):
        upload_execution.append_upload_log(trabajo, "info", f"línea {i}")

    assert len(avisos) == 20                       # el agrupador está mockeado aquí
    clave, tipo, datos = avisos[0]
    assert clave == f"log-{trabajo}"               # agrupa POR TRABAJO
    assert tipo == "subida-log"
    assert datos == {"job_id": trabajo}            # sin las líneas dentro


def test_el_registro_de_verdad_se_agrupa(trabajo):
    """Sin mockear el agrupador: 20 líneas seguidas, un solo aviso."""
    import asyncio

    async def escenario():
        from emuwarez_uploadrr.services import upload_execution
        sus = events.subscribe()
        try:
            for i in range(20):
                upload_execution.append_upload_log(trabajo, "info", f"línea {i}")
            await asyncio.sleep(0)
            assert sus.queue.qsize() == 1
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_crear_un_trabajo_avisa(client, monkeypatch):
    """Nace una subida: la tabla tiene que enterarse SIN recargar la página.

    Crear es un INSERT, así que no pasa por `escribir_estado` — el aviso hay
    que darlo aquí. Sin él, pulsar Subir te llevaba a la tabla de Subidas y no
    aparecía nada hasta que recargabas (reportado el 2026-08-03).
    """
    from emuwarez_uploadrr.database import connect, db_path, init_db
    from emuwarez_uploadrr.services import upload_queue

    avisos: list = []
    monkeypatch.setattr(upload_queue, "publish",
                        lambda tipo, datos=None: avisos.append((tipo, datos)) or 0)
    # El hilo arrancaría la subida de verdad.
    monkeypatch.setattr(upload_queue, "_lanzar_trabajo", lambda job_id: None)

    conn = connect(db_path()); init_db(conn)
    try:
        cur = conn.execute(
            """INSERT INTO library_items (item_type, title, path, local_status)
               VALUES ('movie', 'Peli', '/x.mkv', 'Disponible')""")
        conn.commit()
        item = dict(conn.execute("SELECT * FROM library_items WHERE id = ?",
                                 (cur.lastrowid,)).fetchone())
        upload_queue._insert_and_start_queued_job(conn, item)
    finally:
        conn.close()

    assert [a[0] for a in avisos] == ["subida-estado"]
    assert avisos[0][1]["status"] == "queued"
    assert avisos[0][1]["job_id"] > 0


def test_cerrar_una_fase_avisa_con_la_fase_ya_escrita(trabajo, monkeypatch):
    """El aviso de estado del job sale antes que las dos últimas fases: sin uno propio, la tabla podía quedarse con
    la de qBittorrent «En curso»."""
    from emuwarez_uploadrr.services import upload_execution as ue

    vistos = []

    def espia(tipo, datos=None):
        fases = {p["key"]: p["status"] for p in ue._read_progress_state(datos["job_id"])["phases"]}
        vistos.append((tipo, datos["phase"], fases[datos["phase"]]))
        return 0

    from emuwarez_uploadrr.services.upload_execution import progreso
    monkeypatch.setattr(progreso, "publish", espia)
    ue.mark_phase_done(trabajo, "uploading_emu")
    ue.mark_phase_failed(trabajo, "qbittorrent_add")

    assert vistos == [("subida-progreso", "uploading_emu", "done"), ("subida-progreso", "qbittorrent_add", "failed")]


def test_borrar_una_subida_avisa_despues_de_borrarla(trabajo, monkeypatch):
    """Otra pestaña con Subidas abierta quita la fila sin esperar a su sondeo."""
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, ciclo_de_vida, delete_upload_job

    upload_states.escribir_estado(trabajo, salvo=(), status="failed")
    vistos = []

    def espia(tipo, datos=None):
        conn = connect(db_path())
        try:
            existe = conn.execute("SELECT 1 FROM upload_jobs WHERE id = ?", (datos["job_id"],)).fetchone() is not None
        finally:
            conn.close()
        vistos.append((tipo, datos["job_id"], existe))
        return 0

    monkeypatch.setattr(ciclo_de_vida, "publish", espia)
    assert delete_upload_job(trabajo, confirmation=DELETE_CONFIRMATION_TOKEN)["ok"] is True
    assert vistos == [("subida-estado", trabajo, False)]


def test_una_subida_cuyo_hilo_no_arranca_queda_fallida(trabajo, subidas_reales, monkeypatch):
    """Sin hilo nadie la recogería: no puede quedarse «En cola» ni seguir contando como viva."""
    import threading

    from emuwarez_uploadrr.services import upload_queue

    def sin_hilos(self):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, "start", sin_hilos)

    with pytest.raises(RuntimeError):
        upload_queue._lanzar_trabajo(trabajo)

    assert trabajo not in upload_queue._EN_CURSO
    conn = connect(db_path())
    try:
        fila = conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (trabajo,)).fetchone()
    finally:
        conn.close()
    assert fila["status"] == "failed"
    assert "no admite más hilos" in fila["error_message"]
