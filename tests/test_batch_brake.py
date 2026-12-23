"""El freno del lote: tras FAILURES_IN_A_ROW_TO_STOP fallos seguidos
con el mismo motivo, las puntas del lote que esperan en la cola no se lanzan.

Los fallos se provocan por el camino real: upload_queue._fail (la preparación) o _finalize_job_status +
_notify_upload_failed (lo que hace la ejecución de Uploadrr), que es quien llama al freno.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from emuwarez_uploadrr.services import batches
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import _finalize_job_status, _notify_upload_failed

pytestmark = pytest.mark.usefixtures("emu_key")

LOTE = "0123456789ab"
SISTEMICO = "Forbidden (403): la cuenta no tiene permiso de subida\nExit code: 1"
MOTIVO = "Forbidden (403): la cuenta no tiene permiso de subida"
PARADO = f"Lote parado: 5 fallos seguidos por «{MOTIVO}»"


@pytest.fixture
def db_conn(isolated_db):
    """La misma base que abren los servicios (connect() sin ruta)."""
    from emuwarez_uploadrr.database import connect, db_path, init_db
    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def retiradas(monkeypatch):
    """Lo que se saca de la puerta de «Subidas en paralelo», con el estado de cada una en ese momento."""
    from emuwarez_uploadrr.database import connect
    hechas: list[tuple[int, str]] = []

    def retirar(job_id: int) -> None:
        conn = connect()
        try:
            hechas.append((job_id, conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]))
        finally:
            conn.close()
    monkeypatch.setattr(uq, "retirar_de_la_cola", retirar)
    return hechas


def _trabajo(conn, *, status: str = "running", lote_id: str | None = LOTE, titulo: str = "Peli",
             tracker: str = "emu") -> int:
    cur = conn.execute(
        """INSERT INTO upload_jobs (title, path, status, stage, lote_id, tracker, created_at, updated_at)
           VALUES (?, '/x', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (titulo, status, status, lote_id, tracker),
    )
    conn.commit()
    return cur.lastrowid


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _completar(conn, job_id: int) -> None:
    conn.execute("UPDATE upload_jobs SET status = 'completed', stage = 'finished', finished_at = ? WHERE id = ?",
                 (_ahora(), job_id))
    conn.commit()


def _fila(conn, job_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job_id,)).fetchone())


def _estados(conn, ids) -> list[str]:
    return [_fila(conn, j)["status"] for j in ids]


def _avisos(conn, titulo: str | None = None) -> list[dict]:
    filas = [dict(f) for f in conn.execute("SELECT * FROM notifications ORDER BY id").fetchall()]
    return [f for f in filas if titulo is None or f["title"] == titulo]


def _modo(conn, modo: str) -> None:
    from emuwarez_uploadrr.services.settings import escribir_ajuste
    escribir_ajuste(conn, "notify_lote_modo", modo)
    conn.commit()


def _lote(conn, *, en_marcha: int, en_cola: int, lote_id: str = LOTE) -> tuple[list[int], list[int]]:
    marcha = [_trabajo(conn, titulo=f"M{i}", lote_id=lote_id) for i in range(en_marcha)]
    cola = [_trabajo(conn, status="queued", titulo=f"C{i}", lote_id=lote_id) for i in range(en_cola)]
    return marcha, cola


# ---------------------------------------------------------------------------
# Qué es un fallo «por elemento»
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mensaje", [
    "Potential duplicate on EMU\nExit code: 1",
    "Exact size match. Aborting..",
    "Banned group on EMU\nExit code: 1",
    "TMDb ID not found\nExit code: 1",
    "Upload failed: The name has already been taken.\nError details: {...}\nEMU Rejected Upload",
    "El archivo no es accesible: /data/peli.mkv",
    "El archivo del capítulo 3 no es accesible: /data/s01e03.mkv",
    "MediaInfo no pudo leer el fichero (posible corrupción).",
    "mkvtoolnix no pudo leer el archivo del capítulo 2: roto",
    "Hay errores en la propuesta de nomenclatura que bloquean la subida.",
    "No se pudo aplicar la nomenclatura: el nombre es demasiado largo",
    "Error aplicando la nomenclatura del pack de temporada: boom",
    "«Peli.2020.1080p.mkv» es de la subida #12, que lo siembra o lo tiene en qBittorrent: no se rehace.",
    "El elemento ya no existe en la biblioteca.",
    "N.O.B.S no tiene el tipo «SD»: esta copia no se puede subir ahí",
    "Interrumpido al pararse la aplicación. Puedes reintentar la subida.",
    "",
    None,
])
def test_per_item_failures_have_no_batch_reason(mensaje):
    assert batches.failure_reason(mensaje) is None


@pytest.mark.parametrize("mensaje, motivo", [
    (SISTEMICO, MOTIVO),
    ("  Upload failed: EMU no ha respondido tras 3 intentos  \nExit code: 1",
     "Upload failed: EMU no ha respondido tras 3 intentos"),
    ("Proceso cancelado por timeout (3600s).", "Proceso cancelado por timeout (3600s)."),
    ("Dupe search failed on EMU\nExit code: 1", "Dupe search failed on EMU"),
    # Una clave que falta junto con la nomenclatura bloqueada sí habla del resto.
    ("API key de TMDb no configurada.; Hay errores en la propuesta de nomenclatura que bloquean la subida.",
     "API key de TMDb no configurada.; Hay errores en la propuesta de nomenclatura que bloquean la subida."),
])
def test_systemic_failures_are_compared_by_first_line(mensaje, motivo):
    assert batches.failure_reason(mensaje) == motivo


def test_app_markers_remain_in_the_messages_it_writes():
    """Si un mensaje de la preparación cambia y su marca no, ese fallo pasaría a contar para el freno."""
    servicios = Path(batches.__file__).parent
    codigo = "\n".join(p.read_text(encoding="utf-8") for p in servicios.rglob("*.py") if p.name != "batches.py")
    for marca, *_traducciones in batches._APP_MARKERS:
        assert marca in codigo, f"«{marca}» ya no aparece en ningún mensaje de services/"


# ---------------------------------------------------------------------------
# La racha
# ---------------------------------------------------------------------------

def test_five_consecutive_failures_stop_what_waits_in_the_queue(db_conn, retiradas):
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=3)
    preparando = _trabajo(db_conn, status="preparing", titulo="P")

    for job in marcha[:4]:
        uq._fail(job, SISTEMICO)
    assert _estados(db_conn, cola) == ["queued"] * 3, "cuatro fallos no paran el lote"
    assert retiradas == []

    uq._fail(marcha[4], SISTEMICO)

    for job in cola:
        fila = _fila(db_conn, job)
        assert (fila["status"], fila["stage"], fila["error_message"]) == ("cancelled", batches.STAGE_BATCH_STOPPED, PARADO)
        assert fila["finished_at"]
    assert _fila(db_conn, preparando)["status"] == "preparing", "lo que ya se prepara sigue"
    # Fuera de la puerta, y cada una ya cancelada en la base al sacarla.
    assert retiradas == [(j, "cancelled") for j in cola]

    # «Una por subida»: cada fallo avisa como siempre y el lote, una vez; las paradas no avisan una a una.
    avisos = _avisos(db_conn)
    assert [a["title"] for a in avisos] == ["Subida fallida"] * 5 + ["Lote parado"]
    parada = avisos[-1]
    assert (parada["event_type"], parada["level"]) == ("upload_failed", "error")
    assert (parada["entity_type"], parada["entity_id"]) == ("upload_lote", int(LOTE, 16))
    assert parada["body"] == (f"{PARADO}. 3 subidas no llegaron a empezar; «Reintentar fallidas» las relanza.\n"
                              f"Lote {LOTE}.")
    assert not any(a["entity_type"] == "upload_job" and a["entity_id"] in cola for a in avisos)

    resumen = batches.batch_summary(db_conn, LOTE)
    assert (resumen["parado"], resumen["paradas"], resumen["canceladas"], resumen["en_cola"]) == (PARADO, 3, 3, 0)
    assert resumen["puede_reintentar"]

    # Un fallo más (el que se preparaba) ya no tiene nada que parar ni avisa otra vez del lote.
    uq._fail(preparando, SISTEMICO)
    assert len(_avisos(db_conn, "Lote parado")) == 1


def test_uploadrr_failure_counts_too(db_conn, retiradas):
    """Lo que hace la ejecución al fallar Uploadrr: escribir el estado y después avisar."""
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=1)
    for job in marcha:
        _finalize_job_status(job, "failed", stage="failed", finished_at=_ahora(), error_message=SISTEMICO)
        _notify_upload_failed(job, SISTEMICO)
    assert _estados(db_conn, cola) == ["cancelled"]
    assert len(_avisos(db_conn, "Lote parado")) == 1


def test_per_item_failures_neither_count_nor_break_the_streak(db_conn, retiradas):
    marcha, cola = _lote(db_conn, en_marcha=8, en_cola=2)
    cancelada = _trabajo(db_conn, status="cancelled", titulo="X")
    db_conn.execute("UPDATE upload_jobs SET finished_at = ? WHERE id = ?", (_ahora(), cancelada))
    db_conn.commit()

    for job in marcha[:3]:
        uq._fail(job, SISTEMICO)
    uq._fail(marcha[3], "Potential duplicate on EMU\nExit code: 1")
    uq._fail(marcha[4], "El archivo no es accesible: /data/peli.mkv")
    uq._fail(marcha[5], SISTEMICO)
    assert _estados(db_conn, cola) == ["queued"] * 2, "cuatro sistémicos (con dos por elemento entre medias)"
    # Un fallo por elemento no dispara nada aunque la racha ya estuviera completa antes.
    uq._fail(marcha[6], "TMDb ID not found\nExit code: 1")
    assert _estados(db_conn, cola) == ["queued"] * 2

    uq._fail(marcha[7], SISTEMICO)
    assert _estados(db_conn, cola) == ["cancelled"] * 2
    assert _fila(db_conn, cancelada)["stage"] == "cancelled", "una cancelada a mano no se toca"


def test_a_completed_one_breaks_the_streak(db_conn, retiradas):
    marcha, cola = _lote(db_conn, en_marcha=9, en_cola=1)
    for job in marcha[:3]:
        uq._fail(job, SISTEMICO)
    _completar(db_conn, marcha[3])
    for job in marcha[4:8]:
        uq._fail(job, SISTEMICO)
    assert _estados(db_conn, cola) == ["queued"], "solo cuatro desde la completada"

    uq._fail(marcha[8], SISTEMICO)
    assert _estados(db_conn, cola) == ["cancelled"]


def test_streak_is_per_tracker(db_conn, retiradas):
    """Un lote a eMuwarez y N.O.B.S con N.O.B.S caído: las de eMuwarez, que acaban entre medias, no cortan su racha, y
    el freno solo para lo que espera para N.O.B.S."""
    nobs = [_trabajo(db_conn, titulo=f"N{i}", tracker="nobs") for i in range(5)]
    emu = [_trabajo(db_conn, titulo=f"E{i}") for i in range(5)]
    cola_emu = _trabajo(db_conn, status="queued", titulo="CE")
    cola_nobs = _trabajo(db_conn, status="queued", titulo="CN", tracker="nobs")

    for e, n in zip(emu, nobs):
        _completar(db_conn, e)
        uq._fail(n, SISTEMICO)

    assert _estados(db_conn, [cola_emu, cola_nobs]) == ["queued", "cancelled"]
    assert retiradas == [(cola_nobs, "cancelled")]


def test_different_reasons_do_not_stop(db_conn, retiradas):
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=1)
    for job in marcha[:4]:
        uq._fail(job, SISTEMICO)
    uq._fail(marcha[4], "Dupe search failed on EMU\nExit code: 1")
    assert _estados(db_conn, cola) == ["queued"]
    assert _avisos(db_conn, "Lote parado") == []


def test_with_nothing_queued_there_is_nothing_to_stop(db_conn, retiradas):
    marcha, _cola = _lote(db_conn, en_marcha=6, en_cola=0)
    for job in marcha[:5]:
        uq._fail(job, SISTEMICO)
    assert _fila(db_conn, marcha[5])["status"] == "running"
    assert _avisos(db_conn, "Lote parado") == []


def test_standalone_or_other_batch_does_not_count(db_conn, retiradas):
    _marcha, cola = _lote(db_conn, en_marcha=0, en_cola=2)
    otro = [_trabajo(db_conn, lote_id="ba9876543210") for _ in range(5)]
    sueltas = [_trabajo(db_conn, lote_id=None) for _ in range(5)]
    for job in otro + sueltas:
        uq._fail(job, SISTEMICO)
    assert _estados(db_conn, cola) == ["queued"] * 2


def test_one_that_started_between_decision_and_write_carries_on(db_conn, retiradas, monkeypatch):
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=3)
    decidir = batches._decide_stop

    def y_arranca_una(conn, lote_id, job_id):
        decision = decidir(conn, lote_id, job_id)
        if decision:
            db_conn.execute("UPDATE upload_jobs SET status = 'preparing', stage = 'nomenclature' WHERE id = ?",
                            (cola[0],))
            db_conn.commit()
        return decision
    monkeypatch.setattr(batches, "_decide_stop", y_arranca_una)

    for job in marcha:
        uq._fail(job, SISTEMICO)

    assert _estados(db_conn, cola) == ["preparing", "cancelled", "cancelled"]
    assert [j for j, _ in retiradas] == cola[1:]
    assert "2 subidas no llegaron a empezar" in _avisos(db_conn, "Lote parado")[0]["body"]


# ---------------------------------------------------------------------------
# Concurrencia: una sola decisión y un solo aviso
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ronda", range(4))
def test_simultaneous_failures_stop_only_once(db_conn, retiradas, ronda):
    marcha, cola = _lote(db_conn, en_marcha=7, en_cola=3)
    for job in marcha[:3]:
        uq._fail(job, SISTEMICO)
    a_la_vez = marcha[3:]
    salida = threading.Barrier(len(a_la_vez))
    errores: list[BaseException] = []

    def fallar(job_id: int) -> None:
        try:
            salida.wait(timeout=5)
            uq._fail(job_id, SISTEMICO)
        except BaseException as exc:  # noqa: BLE001 - se comprueba abajo
            errores.append(exc)

    hilos = [threading.Thread(target=fallar, args=(j,)) for j in a_la_vez]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(timeout=30)
    assert not errores, errores

    assert _estados(db_conn, cola) == ["cancelled"] * 3
    assert sorted(j for j, _ in retiradas) == cola, "cada parada se saca de la puerta una sola vez"
    assert len(_avisos(db_conn, "Lote parado")) == 1


def test_second_evaluation_finds_nothing_left_to_stop(db_conn, retiradas):
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=2)
    for job in marcha:
        db_conn.execute("UPDATE upload_jobs SET status = 'failed', error_message = ?, finished_at = ? WHERE id = ?",
                        (SISTEMICO, _ahora(), job))
    db_conn.commit()

    assert batches._decide_stop(db_conn, LOTE, marcha[-1]) == (MOTIVO, cola)
    assert batches.brake_if_systemic_failure(marcha[-1]) == 2
    # Lo que se evalúe después (o esperaba el candado) ve las de la cola ya canceladas: ni para ni avisa otra vez.
    assert batches._decide_stop(db_conn, LOTE, marcha[-2]) is None
    assert batches.brake_if_systemic_failure(marcha[-2]) == 0
    assert len(_avisos(db_conn, "Lote parado")) == 1
    assert db_conn.execute("SELECT COUNT(*) FROM app_state WHERE key LIKE 'lote_frenado:%'").fetchone()[0] == 0


def test_if_cancelling_one_fails_the_rest_stop_and_that_one_stops_later(db_conn, retiradas, monkeypatch):
    from emuwarez_uploadrr.services import upload_states
    marcha, cola = _lote(db_conn, en_marcha=6, en_cola=3)
    escribir = upload_states.escribir_estado
    rota = {cola[1]}

    def escribir_a_veces(job_id, **kw):
        if job_id in rota and kw.get("stage") == batches.STAGE_BATCH_STOPPED:
            raise RuntimeError("database is locked")
        return escribir(job_id, **kw)
    monkeypatch.setattr(upload_states, "escribir_estado", escribir_a_veces)

    for job in marcha[:5]:
        uq._fail(job, SISTEMICO)
    assert _estados(db_conn, cola) == ["cancelled", "queued", "cancelled"]
    assert [j for j, _ in retiradas] == [cola[0], cola[2]]
    assert "2 subidas no llegaron a empezar" in _avisos(db_conn, "Lote parado")[0]["body"]

    # La que no se pudo parar no queda apuntada como parada: el siguiente fallo la vuelve a mirar.
    rota.clear()
    uq._fail(marcha[5], SISTEMICO)
    assert _estados(db_conn, cola) == ["cancelled"] * 3
    avisos = _avisos(db_conn, "Lote parado")
    assert len(avisos) == 2 and "1 subida no llegó a empezar" in avisos[1]["body"]


# ---------------------------------------------------------------------------
# «Una por lote»: el resumen lo cuenta y no hay otro aviso
# ---------------------------------------------------------------------------

def test_per_batch_summary_says_it_was_stopped(db_conn, retiradas):
    _modo(db_conn, "por_lote")
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=2)
    for job in marcha:
        uq._fail(job, SISTEMICO)

    assert _estados(db_conn, cola) == ["cancelled"] * 2
    avisos = _avisos(db_conn)
    assert [a["event_type"] for a in avisos] == ["upload_batch_done"]
    cuerpo = avisos[0]["body"].split("\n")
    assert cuerpo[0] == "7 subidas, 0 completadas, 5 fallidas, 2 canceladas."
    assert cuerpo[1] == f"{PARADO}. 2 subidas no llegaron a empezar; «Reintentar fallidas» las relanza."
    assert avisos[0]["level"] == "error"


def test_per_batch_with_one_still_uploading_summary_waits_and_counts_it(db_conn, retiradas):
    _modo(db_conn, "por_lote")
    marcha, cola = _lote(db_conn, en_marcha=6, en_cola=1)
    for job in marcha[:5]:
        uq._fail(job, SISTEMICO)
    assert _estados(db_conn, cola) == ["cancelled"]
    assert _avisos(db_conn) == [], "con una subiendo, el lote aún no ha terminado"

    _completar(db_conn, marcha[5])
    from emuwarez_uploadrr.services.upload_execution import _notify_upload_completed
    _notify_upload_completed(marcha[5], None)

    avisos = _avisos(db_conn)
    assert [a["event_type"] for a in avisos] == ["upload_batch_done"]
    assert f"{PARADO}. 1 subida no llegó a empezar; «Reintentar fallidas» la relanza." in avisos[0]["body"]


# ---------------------------------------------------------------------------
# «Reintentar fallidas» relanza las paradas; reiniciar no frena
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _biblioteca_en_tmp(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import uploadrr_contract
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])


def _peli(conn, tmp_path, titulo: str) -> int:
    f = tmp_path / f"{titulo}.mkv"
    f.write_bytes(b"x" * 10)
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path,
                                      size_bytes, audio_languages, updated_at)
           VALUES ('movie', ?, 'Disponible', 'Sin petición', 'N/A', ?, 10, 'spa', CURRENT_TIMESTAMP)""",
        (titulo, str(f)),
    )
    conn.commit()
    return cur.lastrowid


def test_retry_failed_relaunches_stopped_and_brake_applies_again(db_conn, tmp_path, retiradas):
    ids = []
    for t in "ABCDEFG":
        r = uq.queue_upload_for_item(_peli(db_conn, tmp_path, t), lote_id=LOTE, conn=db_conn)
        assert r["status"] == "queued", r
        ids.append(r["job"]["id"])
    for job in ids[:5]:
        uq._fail(job, SISTEMICO)
    assert _estados(db_conn, ids[5:]) == ["cancelled"] * 2

    hecho = batches.retry_failed(db_conn, LOTE)

    assert (hecho["reintentadas"], hecho["saltadas"]) == (7, [])
    nuevas = [dict(f) for f in db_conn.execute(
        "SELECT id, retry_of_job_id, lote_id, status FROM upload_jobs WHERE retry_of_job_id IS NOT NULL ORDER BY id")]
    assert [(n["retry_of_job_id"], n["lote_id"], n["status"]) for n in nuevas] == [(j, LOTE, "queued") for j in ids]
    resumen = batches.batch_summary(db_conn, LOTE)
    assert (resumen["en_cola"], resumen["parado"], resumen["paradas"]) == (7, None, 0)

    # Los reintentos son puntas nuevas: si la racha vuelve, el lote se para otra vez.
    for n in nuevas[:5]:
        uq._fail(n["id"], SISTEMICO)
    assert _estados(db_conn, [n["id"] for n in nuevas[5:]]) == ["cancelled"] * 2
    assert len(_avisos(db_conn, "Lote parado")) == 2


def test_restarting_the_app_does_not_brake(db_conn, retiradas):
    marcha, cola = _lote(db_conn, en_marcha=5, en_cola=2)
    for job in marcha[:4]:
        uq._fail(job, SISTEMICO)
    corriendo = _trabajo(db_conn, titulo="R")

    assert uq.reconcile_interrupted_jobs(db_conn) == 4  # marcha[4], corriendo y las dos de la cola

    filas = [_fila(db_conn, j) for j in cola]
    assert [(f["status"], f["stage"]) for f in filas] == [("failed", "failed")] * 2
    assert all(re.match("Interrumpido", f["error_message"]) for f in filas)
    assert _avisos(db_conn, "Lote parado") == []
    assert retiradas == []
    assert batches.batch_summary(db_conn, LOTE)["parado"] is None
    assert _fila(db_conn, corriendo)["status"] == "failed"


def test_batch_api_says_whether_it_was_stopped(client, auth_headers, db_conn, retiradas):
    marcha, _cola = _lote(db_conn, en_marcha=5, en_cola=2)
    for job in marcha:
        uq._fail(job, SISTEMICO)
    datos = client.get(f"/api/uploads/lotes/{LOTE}", headers=auth_headers).json()
    assert (datos["parado"], datos["paradas"], datos["canceladas"]) == (PARADO, 2, 2)


def test_brake_never_raises(db_conn, monkeypatch):
    def roto(*a, **kw):
        raise RuntimeError("base rota")
    monkeypatch.setattr(batches, "_decide_stop", roto)
    _trabajo(db_conn, status="failed")
    assert batches.brake_if_systemic_failure(1) == 0
    assert batches.brake_if_systemic_failure(999) == 0


# ---------------------------------------------------------------------------
# enqueue_batch: si el lote se para mientras se encola, el resto no se crea
# ---------------------------------------------------------------------------

LISTO = {"checks": [{"id": "accesible", "label": "El archivo es accesible", "status": "ok", "message": ""}],
         "ready": True}


def test_if_first_ones_fail_while_enqueuing_the_rest_is_skipped(db_conn, tmp_path, monkeypatch, retiradas):
    """Los cinco primeros fallan nada más crearse (desde el mismo hilo que encola, así que el freno entra con el
    candado ya cogido): no hay nada en cola que parar, pero los dos últimos ya no se crean."""
    from emuwarez_uploadrr.services import upload_checks
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, scope="all", **kw: LISTO)
    encolar = uq.queue_upload_for_item

    def encolar_y_fallar(*a, **kw):
        resultado = encolar(*a, **kw)
        if resultado.get("status") == "queued":
            uq._fail(resultado["job"]["id"], SISTEMICO)
        return resultado
    monkeypatch.setattr(uq, "queue_upload_for_item", encolar_y_fallar)
    items = [_peli(db_conn, tmp_path, t) for t in "ABCDEFG"]

    r = batches.enqueue_batch(db_conn, [{"item_id": i, "checks": LISTO} for i in items])

    assert [x["status"] for x in r["resultados"]] == ["queued"] * 5 + ["blocked"] * 2
    assert all(x["errors"] == [PARADO] and x["job_id"] is None for x in r["resultados"][5:])
    assert (r["encolados"], r["saltados"]) == (5, 2)
    creados = [f[0] for f in db_conn.execute("SELECT library_item_id FROM upload_jobs ORDER BY id")]
    assert creados == items[:5]


def test_without_streak_enqueue_batch_skips_nothing(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_checks
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, scope="all", **kw: LISTO)
    items = [_peli(db_conn, tmp_path, t) for t in "ABC"]
    r = batches.enqueue_batch(db_conn, [{"item_id": i, "checks": LISTO} for i in items])
    assert (r["encolados"], r["saltados"]) == (3, 0)


def test_if_a_tracker_stops_while_enqueuing_the_others_continue(db_conn, tmp_path, monkeypatch, retiradas):
    from emuwarez_uploadrr.services import upload_checks
    from emuwarez_uploadrr.services.settings import set_setting
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, scope="all", **kw: LISTO)
    set_setting(db_conn, "nobs.api_key", "clave")
    db_conn.commit()
    encolar = uq.queue_upload_for_item

    def encolar_y_fallar_nobs(*a, **kw):
        resultado = encolar(*a, **kw)
        if resultado.get("status") == "queued" and kw.get("tracker") == "nobs":
            uq._fail(resultado["job"]["id"], SISTEMICO)
        return resultado
    monkeypatch.setattr(uq, "queue_upload_for_item", encolar_y_fallar_nobs)
    items = [_peli(db_conn, tmp_path, t) for t in "ABCDEF"]
    db_conn.execute("UPDATE library_items SET audio_languages = 'spa'")
    db_conn.commit()

    r = batches.enqueue_batch(db_conn, [{"item_id": i, "checks": LISTO} for i in items], ["emu", "nobs"])

    ultimo = [(x["tracker"], x["status"], x["errors"]) for x in r["resultados"] if x["item_id"] == items[-1]]
    assert ultimo == [("emu", "queued", []), ("nobs", "blocked", [PARADO])]
    assert (r["encolados"], r["saltados"]) == (11, 1)


def _lote_a_dos_trackers(db_conn, tmp_path, monkeypatch, despues_de_encolar):
    """Seis películas a eMuwarez y N.O.B.S; `despues_de_encolar(job_id, tracker, n)` corre tras crear cada trabajo."""
    from emuwarez_uploadrr.services import upload_checks
    from emuwarez_uploadrr.services.settings import set_setting
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, scope="all", **kw: LISTO)
    set_setting(db_conn, "nobs.api_key", "clave")
    db_conn.commit()
    encolar = uq.queue_upload_for_item
    creados: list[str] = []

    def encolar_y_seguir(*a, **kw):
        resultado = encolar(*a, **kw)
        if resultado.get("status") == "queued":
            creados.append(kw.get("tracker"))
            despues_de_encolar(resultado["job"]["id"], kw.get("tracker"), creados.count(kw.get("tracker")))
        return resultado
    monkeypatch.setattr(uq, "queue_upload_for_item", encolar_y_seguir)
    items = [_peli(db_conn, tmp_path, t) for t in "ABCDEFG"]
    db_conn.execute("UPDATE library_items SET audio_languages = 'spa'")
    db_conn.commit()
    r = batches.enqueue_batch(db_conn, [{"item_id": i, "checks": LISTO} for i in items], ["emu", "nobs"])
    return items, r


def test_stopped_tracker_does_not_return_even_if_one_of_its_completes_later(db_conn, tmp_path, monkeypatch, retiradas):
    nobs: list[int] = []

    def despues(job_id, tracker, n):
        if tracker == "nobs":
            nobs.append(job_id)
            uq._fail(job_id, SISTEMICO)
        elif n == 6:
            # Una de N.O.B.S que se reintentó por fuera y acabó bien, después de la racha.
            _completar(db_conn, nobs[0])
    items, r = _lote_a_dos_trackers(db_conn, tmp_path, monkeypatch, despues)

    nobs_de = {x["item_id"]: (x["status"], x["errors"]) for x in r["resultados"] if x["tracker"] == "nobs"}
    assert nobs_de[items[5]] == ("blocked", [PARADO])
    assert nobs_de[items[6]] == ("blocked", [PARADO])


def test_with_all_stopped_each_tracker_gives_its_reason(db_conn, tmp_path, monkeypatch, retiradas):
    otro = "Timeout esperando a N.O.B.S\nExit code: 1"

    def despues(job_id, tracker, n):
        uq._fail(job_id, SISTEMICO if tracker == "emu" else otro)
    items, r = _lote_a_dos_trackers(db_conn, tmp_path, monkeypatch, despues)

    for item in items[5:]:
        assert [(x["tracker"], x["errors"]) for x in r["resultados"] if x["item_id"] == item] == [
            ("emu", [PARADO]), ("nobs", ["Lote parado: 5 fallos seguidos por «Timeout esperando a N.O.B.S»"])]
    assert r["encolados"] == 10
