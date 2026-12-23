"""Lotes de subidas (PR 1 del plan de la subida por lotes): la etiqueta `upload_jobs.lote_id`.

Un lote no es una tabla: es la etiqueta que llevan las subidas lanzadas de una vez (hoy, una tanda del asistente). Lo que
se sabe de él se deduce de sus filas, y un elemento del lote es la punta de su cadena de reintentos.
"""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services import batches
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import count_upload_jobs, list_upload_jobs

pytestmark = pytest.mark.usefixtures("emu_key")

LOTE = "0123456789ab"
OTRO = "ba9876543210"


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


def _peli(conn, tmp_path, titulo: str = "Peli", audio: str | None = "spa") -> int:
    f = tmp_path / f"{titulo}.mkv"
    f.write_bytes(b"x" * 10)
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path,
                                      size_bytes, audio_languages, updated_at)
           VALUES ('movie', ?, 'Disponible', 'Sin petición', 'N/A', ?, 10, ?, CURRENT_TIMESTAMP)""",
        (titulo, str(f), audio),
    )
    conn.commit()
    return cur.lastrowid


def _fallar(conn, job_id: int) -> None:
    conn.execute("UPDATE upload_jobs SET status = 'failed', stage = 'failed' WHERE id = ?", (job_id,))
    conn.commit()


def _encolar(conn, item: int, lote_id: str | None = LOTE) -> int:
    resultado = uq.queue_upload_for_item(item, lote_id=lote_id, conn=conn)
    assert resultado["status"] == "queued", resultado
    return resultado["job"]["id"]


# ---------------------------------------------------------------------------
# La migración (esquema 52)
# ---------------------------------------------------------------------------

def test_migration_adds_column_and_index_and_is_repeatable(db_conn):
    from emuwarez_uploadrr.database import _migrate_upload_jobs_lote
    columnas = lambda: {f[1] for f in db_conn.execute("PRAGMA table_info(upload_jobs)")}  # noqa: E731
    indices = lambda: {f[1] for f in db_conn.execute("PRAGMA index_list(upload_jobs)")}  # noqa: E731
    assert "lote_id" in columnas() and "idx_upload_jobs_lote" in indices()

    # SQLite no deja quitar una columna indexada: primero el índice.
    db_conn.execute("DROP INDEX idx_upload_jobs_lote")
    db_conn.execute("ALTER TABLE upload_jobs DROP COLUMN lote_id")
    assert "lote_id" not in columnas()

    _migrate_upload_jobs_lote(db_conn)
    _migrate_upload_jobs_lote(db_conn)

    assert "lote_id" in columnas() and "idx_upload_jobs_lote" in indices()
    db_conn.execute("INSERT INTO upload_jobs (title, path, status, created_at, updated_at) "
                    "VALUES ('x', '/x', 'failed', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    assert db_conn.execute("SELECT lote_id FROM upload_jobs").fetchone()[0] is None


def test_column_survives_schema_version_shortcut(db_conn):
    """init_db se salta la cascada si la versión guardada ya es la actual: la columna tiene que llegar igual a una
    base que la perdió (mismo patrón que la de season_overrides)."""
    from emuwarez_uploadrr.database import SCHEMA_VERSION, init_db

    assert SCHEMA_VERSION >= 52
    db_conn.execute("DROP INDEX idx_upload_jobs_lote")
    db_conn.execute("ALTER TABLE upload_jobs DROP COLUMN lote_id")
    db_conn.execute("DELETE FROM app_state WHERE key = 'schema_version'")
    db_conn.commit()

    init_db(db_conn)

    assert "lote_id" in {f[1] for f in db_conn.execute("PRAGMA table_info(upload_jobs)")}


# ---------------------------------------------------------------------------
# Encolar y reintentar
# ---------------------------------------------------------------------------

def test_enqueue_with_batch_stores_it_and_without_leaves_empty(db_conn, tmp_path):
    con = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    sin = _encolar(db_conn, _peli(db_conn, tmp_path, "B"), lote_id=None)

    fila = lambda job: db_conn.execute("SELECT lote_id FROM upload_jobs WHERE id = ?", (job,)).fetchone()[0]  # noqa: E731
    assert fila(con) == LOTE
    assert fila(sin) is None


def test_retry_stays_in_the_same_batch(db_conn, tmp_path):
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    _fallar(db_conn, job)

    reintento = uq.queue_retry_for_job(job, conn=db_conn)

    assert reintento["status"] == "queued"
    assert reintento["job"]["lote_id"] == LOTE
    assert reintento["job"]["retry_of_job_id"] == job


def test_uploading_item_again_does_not_inherit_batch(db_conn, tmp_path):
    """Un «Subir» nuevo del mismo elemento encadena sobre su último trabajo pero no entra en su lote."""
    item = _peli(db_conn, tmp_path)
    job = _encolar(db_conn, item)
    _fallar(db_conn, job)

    nuevo = uq.queue_upload_for_item(item, conn=db_conn)["job"]

    assert nuevo["retry_of_job_id"] == job
    assert nuevo["lote_id"] is None


# ---------------------------------------------------------------------------
# Contar y filtrar: solo las puntas de cadena
# ---------------------------------------------------------------------------

def test_count_by_batch_counts_items_not_attempts(db_conn, tmp_path):
    a = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _encolar(db_conn, _peli(db_conn, tmp_path, "C"), lote_id=OTRO)
    _fallar(db_conn, a)
    uq.queue_retry_for_job(a, conn=db_conn)

    assert batches.count_by_batch(db_conn, [LOTE, OTRO, None]) == {LOTE: 2, OTRO: 1}
    assert batches.count_by_batch(db_conn, []) == {}


def test_item_uploaded_later_outside_batch_leaves_it(db_conn, tmp_path):
    item = _peli(db_conn, tmp_path, "A")
    job = _encolar(db_conn, item)
    _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _fallar(db_conn, job)
    uq.queue_upload_for_item(item, conn=db_conn)

    assert batches.count_by_batch(db_conn, [LOTE]) == {LOTE: 1}


def test_batch_filter_returns_and_counts_only_heads(db_conn, tmp_path):
    a = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    b = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _encolar(db_conn, _peli(db_conn, tmp_path, "C"), lote_id=None)
    _fallar(db_conn, a)
    reintento = uq.queue_retry_for_job(a, conn=db_conn)["job"]["id"]

    ids = {j["id"] for j in list_upload_jobs({"lote_id": LOTE}, conn=db_conn)}

    assert ids == {b, reintento}
    assert count_upload_jobs({"lote_id": LOTE}, conn=db_conn) == 2
    # Sin filtro siguen saliendo todos los intentos.
    assert count_upload_jobs({}, conn=db_conn) == 4


def test_new_batch_id_matches_pattern_format():
    valor = batches.new_batch_id()
    assert batches.is_valid_batch_id(valor)
    assert valor != batches.new_batch_id()
    assert not batches.is_valid_batch_id("0123456789AB")
    assert not batches.is_valid_batch_id("123")
    assert not batches.is_valid_batch_id(None)


# ---------------------------------------------------------------------------
# La API
# ---------------------------------------------------------------------------

def test_api_enqueues_with_batch_and_returns_it_with_total(client, auth_headers, db_conn, tmp_path):
    a, b = _peli(db_conn, tmp_path, "A"), _peli(db_conn, tmp_path, "B")
    for item in (a, b):
        resp = client.post(f"/api/library/{item}/upload/queue", json={"lote_id": LOTE}, headers=auth_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["job"]["lote_id"] == LOTE
    suelta = client.post(f"/api/library/{_peli(db_conn, tmp_path, 'C')}/upload/queue", json={},
                         headers=auth_headers).json()["job"]

    lista = client.get("/api/uploads", headers=auth_headers).json()
    por_id = {j["id"]: j for j in lista}
    assert {(j["lote_id"], j["lote_total"]) for j in lista if j["id"] != suelta["id"]} == {(LOTE, 2)}
    assert (por_id[suelta["id"]]["lote_id"], por_id[suelta["id"]]["lote_total"]) == (None, None)

    filtrada = client.get(f"/api/uploads?lote_id={LOTE}", headers=auth_headers).json()
    assert len(filtrada) == 2
    assert client.get(f"/api/uploads/count?lote_id={LOTE}", headers=auth_headers).json() == {"total": 2}

    detalle = client.get(f"/api/uploads/{filtrada[0]['id']}", headers=auth_headers).json()
    assert (detalle["lote_id"], detalle["lote_total"]) == (LOTE, 2)


@pytest.mark.parametrize("malo", ["0123456789AB", "123", "0123456789abc", "zzzzzzzzzzzz"])
def test_api_rejects_malformed_batch(client, auth_headers, db_conn, tmp_path, malo):
    item = _peli(db_conn, tmp_path)

    assert client.post(f"/api/library/{item}/upload/queue", json={"lote_id": malo},
                       headers=auth_headers).status_code == 422
    assert client.get(f"/api/uploads?lote_id={malo}", headers=auth_headers).status_code == 422
    assert client.get(f"/api/uploads/count?lote_id={malo}", headers=auth_headers).status_code == 422
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# PR 2: resumen, cancelar pendientes y reintentar fallidas
# ---------------------------------------------------------------------------

def _estado(conn, job_id: int) -> str:
    return conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]


def _poner(conn, job_id: int, estado: str) -> None:
    conn.execute("UPDATE upload_jobs SET status = ?, stage = ? WHERE id = ?", (estado, estado, job_id))
    conn.commit()


def test_batch_summary_counts_each_state_over_heads(db_conn, tmp_path):
    ids = [_encolar(db_conn, _peli(db_conn, tmp_path, t)) for t in "ABCDE"]
    _poner(db_conn, ids[1], "preparing")
    _poner(db_conn, ids[2], "completed")
    _poner(db_conn, ids[3], "cancelled")
    _fallar(db_conn, ids[4])
    uq.queue_retry_for_job(ids[4], conn=db_conn)  # vuelve a la cola: el fallido deja de ser punta

    resumen = batches.batch_summary(db_conn, LOTE)

    assert {k: resumen[k] for k in ("total", "en_cola", "en_marcha", "completadas", "fallidas", "canceladas")} == {
        "total": 5, "en_cola": 2, "en_marcha": 1, "completadas": 1, "fallidas": 0, "canceladas": 1}
    assert (resumen["terminado"], resumen["puede_cancelar"], resumen["puede_reintentar"]) == (False, True, True)
    assert batches.batch_summary(db_conn, OTRO) is None


def test_cancel_pending_leaves_running_alone(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_queue
    en_marcha = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    pendientes = [_encolar(db_conn, _peli(db_conn, tmp_path, t)) for t in "BC"]
    _poner(db_conn, en_marcha, "running")
    retiradas = []

    def retirar(job_id):
        # Al sacar la primera de la puerta, todas las pendientes ya están canceladas en la base.
        retiradas.append((job_id, [_estado(db_conn, j) for j in pendientes]))
    monkeypatch.setattr(upload_queue, "retirar_de_la_cola", retirar)

    hecho = batches.cancel_batch(db_conn, LOTE)

    assert hecho == {"canceladas": 2, "intactas": 0}
    assert [_estado(db_conn, j) for j in pendientes] == ["cancelled", "cancelled"]
    assert _estado(db_conn, en_marcha) == "running"
    assert retiradas == [(j, ["cancelled", "cancelled"]) for j in pendientes]


def test_cancel_pending_skips_one_that_started_in_between(db_conn, tmp_path, monkeypatch):
    """La lista se leyó con la subida en cola, pero cuando se escribe ya se está preparando: no es pendiente."""
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    foto = batches._heads(db_conn, LOTE)
    _poner(db_conn, job, "preparing")
    monkeypatch.setattr(batches, "_heads", lambda conn, lote_id: foto)

    assert batches.cancel_batch(db_conn, LOTE) == {"canceladas": 0, "intactas": 1}
    assert _estado(db_conn, job) == "preparing"


def test_cancel_all_also_stops_what_is_preparing(db_conn, tmp_path):
    preparando = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    pendiente = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    hecha = _encolar(db_conn, _peli(db_conn, tmp_path, "C"))
    _poner(db_conn, preparando, "preparing")
    _poner(db_conn, hecha, "completed")

    hecho = batches.cancel_batch(db_conn, LOTE, pending_only=False)

    assert hecho == {"canceladas": 2, "intactas": 0}
    assert (_estado(db_conn, preparando), _estado(db_conn, pendiente), _estado(db_conn, hecha)) == (
        "cancelled", "cancelled", "completed")


def test_retry_failed_requeues_in_order_and_stays_in_batch(db_conn, tmp_path):
    fallida = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    hecha = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    cancelada = _encolar(db_conn, _peli(db_conn, tmp_path, "C"))
    _fallar(db_conn, fallida)
    _poner(db_conn, hecha, "completed")
    _poner(db_conn, cancelada, "cancelled")

    hecho = batches.retry_failed(db_conn, LOTE)

    assert (hecho["reintentadas"], hecho["saltadas"]) == (2, [])
    nuevas = db_conn.execute(
        "SELECT retry_of_job_id, lote_id FROM upload_jobs WHERE retry_of_job_id IS NOT NULL ORDER BY id").fetchall()
    assert [tuple(f) for f in nuevas] == [(fallida, LOTE), (cancelada, LOTE)]
    assert batches.batch_summary(db_conn, LOTE)["en_cola"] == 2


def test_retry_failed_skips_one_that_can_no_longer_be_retried(db_conn, tmp_path):
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    _fallar(db_conn, job)
    db_conn.execute("DELETE FROM library_items")
    db_conn.commit()

    hecho = batches.retry_failed(db_conn, LOTE)

    assert hecho["reintentadas"] == 0
    assert [s["job_id"] for s in hecho["saltadas"]] == [job]
    assert hecho["saltadas"][0]["errors"]


def test_retry_failed_skips_one_that_no_longer_has_castilian(db_conn, tmp_path):
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    _fallar(db_conn, job)
    db_conn.execute("UPDATE library_items SET audio_languages = 'eng'")  # Radarr cambió el fichero
    db_conn.commit()

    hecho = batches.retry_failed(db_conn, LOTE)

    assert hecho["reintentadas"] == 0
    assert hecho["saltadas"][0]["errors"] == ["Ni el audio (eng) ni los subtítulos (sin detectar) están en castellano."]


def test_only_chain_head_is_retried(db_conn, tmp_path):
    """Reintentar un intento anterior abría otra punta para el mismo elemento (y el lote contaba uno de más)."""
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    _fallar(db_conn, job)
    reintento = uq.queue_retry_for_job(job, conn=db_conn)["job"]["id"]
    _fallar(db_conn, reintento)

    otra_vez = uq.queue_retry_for_job(job, conn=db_conn)

    assert otra_vez["status"] == "blocked"
    assert f"#{reintento}" in otra_vez["errors"][0]
    assert uq.queue_retry_for_job(reintento, conn=db_conn)["status"] == "queued"
    assert batches.count_by_batch(db_conn, [LOTE]) == {LOTE: 1}


def _existe(conn, job_id: int) -> bool:
    return conn.execute("SELECT 1 FROM upload_jobs WHERE id = ?", (job_id,)).fetchone() is not None


def test_delete_batch_removes_finished_with_chain_and_keeps_running(db_conn, tmp_path):
    """Como «Borrar» en cada fila: la cadena entera del elemento, también su intento suelto anterior (D5)."""
    item = _peli(db_conn, tmp_path, "A")
    suelta = _encolar(db_conn, item, lote_id=None)
    _fallar(db_conn, suelta)
    completada = uq.queue_upload_for_item(item, lote_id=LOTE, conn=db_conn)["job"]["id"]  # encadena sobre la suelta
    _poner(db_conn, completada, "completed")
    fallida = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _fallar(db_conn, fallida)
    reintento = uq.queue_retry_for_job(fallida, conn=db_conn)["job"]["id"]
    _fallar(db_conn, reintento)
    cancelada = _encolar(db_conn, _peli(db_conn, tmp_path, "C"))
    _poner(db_conn, cancelada, "cancelled")
    en_cola = _encolar(db_conn, _peli(db_conn, tmp_path, "D"))
    subiendo = _encolar(db_conn, _peli(db_conn, tmp_path, "E"))
    _poner(db_conn, subiendo, "running")
    de_otro_lote = _encolar(db_conn, _peli(db_conn, tmp_path, "F"), lote_id=OTRO)
    _poner(db_conn, de_otro_lote, "completed")
    db_conn.execute("INSERT INTO upload_job_logs (upload_job_id, level, message, created_at) "
                    "VALUES (?, 'info', 'x', CURRENT_TIMESTAMP)", (fallida,))
    db_conn.commit()

    hecho = batches.delete_batch(db_conn, LOTE)

    assert hecho == {"borradas": 3, "intentos": 5, "en_curso": 2}
    for job in (suelta, completada, fallida, reintento, cancelada):
        assert not _existe(db_conn, job)
    assert (_estado(db_conn, en_cola), _estado(db_conn, subiendo), _estado(db_conn, de_otro_lote)) == (
        "queued", "running", "completed")
    assert db_conn.execute("SELECT COUNT(*) FROM upload_job_logs WHERE upload_job_id = ?", (fallida,)).fetchone()[0] == 0
    resumen = batches.batch_summary(db_conn, LOTE)
    assert (resumen["total"], resumen["en_cola"], resumen["en_marcha"]) == (2, 1, 1)


def test_delete_batch_uses_same_deletion_as_single_row(db_conn, tmp_path, monkeypatch):
    """Ni SQL propio ni otra regla: cada elemento pasa por delete_upload_job con el token de siempre."""
    from emuwarez_uploadrr.services import upload_execution
    llamadas = []
    original = upload_execution.delete_upload_job

    def espia(job_id, confirmation=None, conn=None):
        llamadas.append((job_id, confirmation))
        return original(job_id, confirmation=confirmation, conn=conn)
    monkeypatch.setattr(upload_execution, "delete_upload_job", espia)
    a = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    b = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _poner(db_conn, a, "completed")
    _fallar(db_conn, b)

    assert batches.delete_batch(db_conn, LOTE) == {"borradas": 2, "intentos": 2, "en_curso": 0}
    assert llamadas == [(a, upload_execution.DELETE_CONFIRMATION_TOKEN), (b, upload_execution.DELETE_CONFIRMATION_TOKEN)]
    assert batches.batch_summary(db_conn, LOTE) is None


def test_delete_batch_skips_one_requeued_in_between(db_conn, tmp_path, monkeypatch):
    """Se leyó fallida, pero antes de borrarla alguien la reintentó: su cadena tiene un intento vivo y se queda."""
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    _fallar(db_conn, job)
    foto = batches._heads(db_conn, LOTE)
    reintento = uq.queue_retry_for_job(job, conn=db_conn)["job"]["id"]
    monkeypatch.setattr(batches, "_heads", lambda conn, lote_id: foto)

    assert batches.delete_batch(db_conn, LOTE) == {"borradas": 0, "intentos": 0, "en_curso": 1}
    assert _existe(db_conn, job) and _estado(db_conn, reintento) == "queued"


def test_delete_batch_counts_cancelled_still_finishing_step_as_running(db_conn, tmp_path, monkeypatch):
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    _poner(db_conn, job, "cancelled")
    monkeypatch.setattr(uq, "_EN_CURSO", {job})

    assert batches.delete_batch(db_conn, LOTE) == {"borradas": 0, "intentos": 0, "en_curso": 1}
    assert _existe(db_conn, job)


def test_api_deletes_the_batch(client, auth_headers, db_conn, tmp_path):
    hecha = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    en_cola = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _poner(db_conn, hecha, "completed")
    ruta = f"/api/uploads/lotes/{LOTE}/borrar"
    token = {"confirmation": "BORRAR_SUBIDA"}

    sin_token = client.post(ruta, json={}, headers=auth_headers)
    assert sin_token.status_code == 400 and _existe(db_conn, hecha)

    resp = client.post(ruta, json=token, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert (cuerpo["borradas"], cuerpo["intentos"], cuerpo["en_curso"]) == (1, 1, 1)
    assert (cuerpo["resumen"]["total"], cuerpo["resumen"]["en_cola"]) == (1, 1)
    assert not _existe(db_conn, hecha) and _estado(db_conn, en_cola) == "queued"

    # Con todo terminado, no queda lote.
    _poner(db_conn, en_cola, "cancelled")
    cuerpo = client.post(ruta, json=token, headers=auth_headers).json()
    assert (cuerpo["borradas"], cuerpo["resumen"]) == (1, None)
    assert client.post(ruta, json=token, headers=auth_headers).status_code == 404
    assert client.post("/api/uploads/lotes/NOVALE/borrar", json=token, headers=auth_headers).status_code == 422
    assert client.post(ruta, json=token).status_code == 401


def test_gate_reads_limit_once_per_second_and_forgets_it_when_emptied(monkeypatch):
    from emuwarez_uploadrr.services.upload_execution import concurrencia
    lecturas = []
    monkeypatch.setattr(concurrencia, "get_upload_max_concurrent", lambda conn=None: lecturas.append(1) or 1)
    puerta = concurrencia._UploadConcurrencyGate()

    assert [puerta._limite() for _ in range(5)] == [1] * 5
    assert len(lecturas) == 1

    puerta.acquire(1)  # entra y la cola queda vacía: se olvida lo leído
    puerta.release()
    assert puerta._limite_leido is None
    puerta._limite()
    assert len(lecturas) == 2


def test_batch_api(client, auth_headers, db_conn, tmp_path):
    a = _encolar(db_conn, _peli(db_conn, tmp_path, "A"))
    b = _encolar(db_conn, _peli(db_conn, tmp_path, "B"))
    _fallar(db_conn, a)

    resumen = client.get(f"/api/uploads/lotes/{LOTE}", headers=auth_headers)
    assert resumen.status_code == 200, resumen.text
    assert (resumen.json()["total"], resumen.json()["fallidas"], resumen.json()["en_cola"]) == (2, 1, 1)

    cancelar = client.post(f"/api/uploads/lotes/{LOTE}/cancelar", json={}, headers=auth_headers).json()
    assert (cancelar["canceladas"], cancelar["resumen"]["canceladas"]) == (1, 1)
    assert _estado(db_conn, b) == "cancelled"

    reintentar = client.post(f"/api/uploads/lotes/{LOTE}/reintentar", json={}, headers=auth_headers).json()
    assert (reintentar["reintentadas"], reintentar["resumen"]["en_cola"]) == (2, 2)

    assert client.get(f"/api/uploads/lotes/{OTRO}", headers=auth_headers).status_code == 404
    assert client.post(f"/api/uploads/lotes/{OTRO}/cancelar", json={}, headers=auth_headers).status_code == 404
    assert client.get("/api/uploads/lotes/NOVALE", headers=auth_headers).status_code == 422
    assert client.get(f"/api/uploads/lotes/{LOTE}").status_code == 401


def test_cancel_all_also_stops_one_that_started_in_between(db_conn, tmp_path, monkeypatch):
    """Con «parar también las que están en marcha», una que estaba en cola al leer y ya se prepara al escribir
    también se para (por cancel_upload_job), no se queda contada como intacta."""
    job = _encolar(db_conn, _peli(db_conn, tmp_path))
    foto = batches._heads(db_conn, LOTE)
    _poner(db_conn, job, "preparing")
    monkeypatch.setattr(batches, "_heads", lambda conn, lote_id: foto)

    assert batches.cancel_batch(db_conn, LOTE, pending_only=False) == {"canceladas": 1, "intactas": 0}
    assert _estado(db_conn, job) == "cancelled"


def test_two_simultaneous_retries_do_not_leave_two_heads(db_conn, tmp_path):
    """La guardia de queue_retry_for_job va fuera de la transacción: la de dentro cierra la carrera."""
    item = _peli(db_conn, tmp_path)
    job = _encolar(db_conn, item)
    _fallar(db_conn, job)
    primero = uq.queue_retry_for_job(job, conn=db_conn)["job"]["id"]
    _fallar(db_conn, primero)
    fila = dict(db_conn.execute("SELECT * FROM library_items WHERE id = ?", (item,)).fetchone())

    # Lo que haría el segundo reintento si hubiera pasado la guardia de fuera antes de que existiera el primero.
    segundo = uq._insert_and_start_queued_job(db_conn, fila, retry_of_job_id=job, lote_id=LOTE)

    assert segundo["status"] == "blocked"
    assert f"#{primero}" in segundo["errors"][0]
    assert batches.count_by_batch(db_conn, [LOTE]) == {LOTE: 1}

# ---------------------------------------------------------------------------
# PR 3: POST /uploads/lote (enqueue_batch)
# ---------------------------------------------------------------------------

LISTO = {"checks": [{"id": "accesible", "label": "El archivo es accesible", "status": "ok", "message": ""}],
         "ready": True}


@pytest.fixture
def sin_comprobaciones(monkeypatch):
    """Claves configuradas y contenido apto: cada test decide qué falla."""
    from emuwarez_uploadrr.services import upload_checks, upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda conn, *_tracker: [])
    contenido = {}
    monkeypatch.setattr(upload_checks, "run_upload_checks",
                        lambda conn, item_id, scope="all", **kw: contenido.get(item_id, LISTO))
    return contenido


def _item(conn, tipo: str, titulo: str, parent_id: int | None = None) -> int:
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, parent_id, local_status, request_status, nomenclature_status,
                                      updated_at)
           VALUES (?, ?, ?, 'Disponible', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)""",
        (tipo, titulo, parent_id),
    )
    conn.commit()
    return cur.lastrowid


def _el(item_id: int, **extra) -> dict:
    return {"item_id": item_id, "checks": LISTO, **extra}


def test_enqueue_batch_in_given_order_with_a_single_label(db_conn, tmp_path, sin_comprobaciones):
    a, b, c = (_peli(db_conn, tmp_path, t) for t in "ABC")

    r = batches.enqueue_batch(db_conn, [_el(c), _el(a), _el(b)])

    assert (r["encolados"], r["saltados"]) == (3, 0)
    assert batches.is_valid_batch_id(r["lote_id"])
    filas = db_conn.execute("SELECT library_item_id, lote_id FROM upload_jobs ORDER BY id").fetchall()
    assert [tuple(f) for f in filas] == [(c, r["lote_id"]), (a, r["lote_id"]), (b, r["lote_id"])]
    assert [x["job_id"] for x in r["resultados"]] == [f[0] for f in db_conn.execute(
        "SELECT id FROM upload_jobs ORDER BY id")]


def test_enqueue_batch_skips_each_invalid_item_without_failing_the_rest(db_conn, tmp_path, sin_comprobaciones,
                                                                        monkeypatch):
    bueno = _peli(db_conn, tmp_path, "Buena")
    serie = _item(db_conn, "series", "Serie")
    temporada = _item(db_conn, "season", "T1", parent_id=serie)
    capitulo = _item(db_conn, "episode", "E1", parent_id=temporada)
    sin_castellano = _peli(db_conn, tmp_path, "Sin castellano")
    sin_comprobar = _peli(db_conn, tmp_path, "Sin comprobar")
    activo = _peli(db_conn, tmp_path, "Activa")
    _encolar(db_conn, activo, lote_id=None)
    revienta = _peli(db_conn, tmp_path, "Revienta")
    sin_comprobaciones[sin_castellano] = {
        "checks": [{"id": "spanish", "label": "No tiene castellano", "status": "fail", "message": "Sin pista"}],
        "ready": False}
    from emuwarez_uploadrr.services import upload_queue
    original = upload_queue.queue_upload_for_item

    def queue(item_id, **kw):
        if item_id == revienta:
            raise RuntimeError("boom")
        return original(item_id, **kw)
    monkeypatch.setattr(upload_queue, "queue_upload_for_item", queue)

    r = batches.enqueue_batch(db_conn, [
        _el(bueno), _el(bueno), _el(999999), _el(serie), _el(temporada), _el(capitulo), _el(sin_castellano),
        {"item_id": sin_comprobar, "checks": {"checks": [], "ready": False}}, _el(activo), _el(revienta),
    ])

    estados = [(x["item_id"], x["status"], (x["errors"] or [""])[0]) for x in r["resultados"]]
    assert estados == [
        (bueno, "queued", ""),
        (bueno, "blocked", "Repetido en el lote."),
        (999999, "blocked", "El elemento ya no está en la biblioteca."),
        (serie, "blocked", "Elige sus temporadas."),
        (temporada, "queued", ""),
        (capitulo, "blocked", "Su temporada ya va en el lote."),
        (sin_castellano, "blocked", "No tiene castellano: Sin pista"),
        (sin_comprobar, "blocked", "No pasó las comprobaciones previas."),
        (activo, "blocked", "Ya hay una subida en curso para este contenido."),
        (revienta, "blocked", "Error inesperado al encolarlo; mira el registro."),
    ]
    assert (r["encolados"], r["saltados"]) == (2, 8)


def test_none_enqueued_leaves_no_batch(db_conn, tmp_path, sin_comprobaciones):
    serie = _item(db_conn, "series", "Serie")
    r = batches.enqueue_batch(db_conn, [_el(serie)])
    assert (r["lote_id"], r["encolados"]) == (None, 0)


def test_double_click_skips_all_the_second_time(db_conn, tmp_path, sin_comprobaciones):
    elementos = [_el(_peli(db_conn, tmp_path, t)) for t in "AB"]
    assert batches.enqueue_batch(db_conn, elementos)["encolados"] == 2
    segundo = batches.enqueue_batch(db_conn, elementos)
    assert (segundo["lote_id"], segundo["encolados"]) == (None, 0)


def test_missing_key_rejects_whole_batch(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions",
                        lambda conn, *_tracker: ["API key de TMDb no configurada."])
    with pytest.raises(batches.BatchRejected) as e:
        batches.enqueue_batch(db_conn, [_el(_peli(db_conn, tmp_path))])
    assert e.value.reasons == ["API key de TMDb no configurada."]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_batch_size_cap(db_conn):
    with pytest.raises(ValueError):
        batches.enqueue_batch(db_conn, [])
    with pytest.raises(ValueError):
        batches.enqueue_batch(db_conn, [_el(1)] * (batches.MAX_BATCH_ITEMS + 1))


def test_each_item_carries_request_checks_and_provider_only_in_packs(
        db_conn, tmp_path, sin_comprobaciones, monkeypatch):
    from emuwarez_uploadrr.services import upload_queue
    llamadas = []
    monkeypatch.setattr(upload_queue, "queue_upload_for_item",
                        lambda item_id, **kw: llamadas.append((item_id, kw)) or {"status": "queued", "job": {"id": 1}})
    peli = _peli(db_conn, tmp_path)
    temporada = _item(db_conn, "season", "T1", parent_id=_item(db_conn, "series", "S"))

    batches.enqueue_batch(db_conn, [_el(peli, request_item_id=7, provider="AMZN"), _el(temporada, provider="")])

    (p, kw_p), (t, kw_t) = llamadas
    assert (p, kw_p["request_item_id"], kw_p["checks"], kw_p["provider_override"]) == (peli, 7, LISTO, None)
    assert (t, kw_t["provider_override"]) == (temporada, "")
    assert kw_p["lote_id"] == kw_t["lote_id"]


def _peticion_compatible(conn, emu_id: str, cruce: int, tracker: str = "emu") -> int:
    from emuwarez_uploadrr.models import RequestItem
    from emuwarez_uploadrr.services.requests import upsert_request
    from emuwarez_uploadrr.services.trackers import TRACKERS
    rid = upsert_request(conn, RequestItem(id=None, emu_id=emu_id, title=f"Petición {emu_id}", emu_status="Sin llenar",
                                           url=f"https://emu-warez.com/requests/{emu_id}"), tracker=TRACKERS[tracker])
    conn.execute("INSERT INTO request_matches (library_item_id, request_item_id, status, confidence) "
                 "VALUES (?, ?, 'Compatible', 0.9)", (cruce, rid))
    conn.commit()
    return rid


def _peticion_del_trabajo(conn, job_id: int) -> tuple:
    return tuple(conn.execute("SELECT request_item_id, request_title FROM upload_jobs WHERE id = ?",
                              (job_id,)).fetchone())


def test_from_library_links_each_items_open_request(db_conn, tmp_path, sin_comprobaciones):
    """Sin petición elegida, la abierta del elemento si hay una sola; con dos posibles (ambiguo), ninguna."""
    con_peticion = _peli(db_conn, tmp_path, "A")
    rid = _peticion_compatible(db_conn, "1", con_peticion)
    sin_peticion = _peli(db_conn, tmp_path, "B")
    ambigua = _peli(db_conn, tmp_path, "C")
    _peticion_compatible(db_conn, "2", ambigua)
    _peticion_compatible(db_conn, "3", ambigua)

    r = batches.enqueue_batch(db_conn, [_el(con_peticion), _el(sin_peticion), _el(ambigua)])

    a, b, c = (x["job_id"] for x in r["resultados"])
    assert _peticion_del_trabajo(db_conn, a) == (rid, "Petición 1")
    assert _peticion_del_trabajo(db_conn, b) == (None, None)
    assert _peticion_del_trabajo(db_conn, c) == (None, None)


def test_request_chosen_in_panel_wins(db_conn, tmp_path, sin_comprobaciones):
    peli = _peli(db_conn, tmp_path)
    _peticion_compatible(db_conn, "1", peli)
    elegida = _peticion_compatible(db_conn, "2", _peli(db_conn, tmp_path, "Otra"))

    job = batches.enqueue_batch(db_conn, [_el(peli, request_item_id=elegida)])["resultados"][0]["job_id"]

    assert _peticion_del_trabajo(db_conn, job) == (elegida, "Petición 2")


def test_each_upload_links_its_trackers_request(db_conn, tmp_path, sin_comprobaciones):
    """A varios trackers: la de eMuwarez va con la subida a eMuwarez y la de N.O.B.S con la suya; una elegida en el
    Panel, solo con la de su tracker."""
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path, "A"))
    de_emu = _peticion_compatible(db_conn, "1", peli)
    de_nobs = _peticion_compatible(db_conn, "1", peli, "nobs")
    solo_nobs = _con_castellano(db_conn, _peli(db_conn, tmp_path, "B"))
    la_suya = _peticion_compatible(db_conn, "2", solo_nobs, "nobs")
    en_los_dos = _con_castellano(db_conn, _peli(db_conn, tmp_path, "C"))
    c_emu_pet = _peticion_compatible(db_conn, "3", en_los_dos)
    c_nobs_pet = _peticion_compatible(db_conn, "3", en_los_dos, "nobs")

    r = batches.enqueue_batch(db_conn, [_el(peli), _el(solo_nobs, request_item_id=la_suya),
                                     _el(en_los_dos, request_item_id=c_nobs_pet)], ["emu", "nobs"])

    a_emu, a_nobs, b_emu, b_nobs, c_emu, c_nobs = (x["job_id"] for x in r["resultados"])
    assert [_peticion_del_trabajo(db_conn, j)[0] for j in (a_emu, a_nobs, b_emu, b_nobs)] == [
        de_emu, de_nobs, None, la_suya]
    assert _peticion_del_trabajo(db_conn, b_emu) == (None, None)
    # Con la de N.O.B.S elegida, la subida a eMuwarez enlaza la abierta de eMuwarez.
    assert [_peticion_del_trabajo(db_conn, j)[0] for j in (c_emu, c_nobs)] == [c_emu_pet, c_nobs_pet]


def test_if_request_lookup_fails_it_uploads_anyway_without_it(db_conn, tmp_path, sin_comprobaciones, monkeypatch):
    from emuwarez_uploadrr.services import requests as reqs

    def rota(conn, item_id, tracker):
        raise RuntimeError("boom")
    monkeypatch.setattr(reqs, "peticion_que_enlazar", rota)
    peli = _peli(db_conn, tmp_path)

    r = batches.enqueue_batch(db_conn, [_el(peli)])

    assert r["encolados"] == 1
    assert _peticion_del_trabajo(db_conn, r["resultados"][0]["job_id"]) == (None, None)


def test_fields_saved_as_save_fields_and_not_if_item_is_skipped(db_conn, tmp_path, sin_comprobaciones,
                                                                monkeypatch):
    from emuwarez_uploadrr.services import nomenclature, source_assistant
    guardados = []
    monkeypatch.setattr(source_assistant, "update_nomenclature_fields_preview",
                        lambda item_id, campos, conn=None: {"torrent_name": "X"})
    monkeypatch.setattr(nomenclature, "save_manual_nomenclature_fields",
                        lambda item_id, campos, preview, conn: guardados.append((item_id, campos, preview)))
    campos = {"title": "Peli", "provider": "AMZN"}
    peli = _peli(db_conn, tmp_path, "A")
    activa = _peli(db_conn, tmp_path, "B")
    _encolar(db_conn, activa, lote_id=None)

    batches.enqueue_batch(db_conn, [_el(peli, campos=campos), _el(activa, campos=campos)])

    assert guardados == [(peli, campos, {"torrent_name": "X"})]


def test_api_enqueues_a_batch(client, auth_headers, db_conn, tmp_path, sin_comprobaciones):
    a, b = _peli(db_conn, tmp_path, "A"), _peli(db_conn, tmp_path, "B")

    resp = client.post("/api/uploads/lote", json={"elementos": [_el(a), _el(b)]}, headers=auth_headers)

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert (cuerpo["encolados"], [x["status"] for x in cuerpo["resultados"]]) == (2, ["queued", "queued"])
    assert client.get(f"/api/uploads/lotes/{cuerpo['lote_id']}", headers=auth_headers).json()["total"] == 2


def test_api_enqueues_a_batch_with_summary_tags(client, auth_headers, db_conn, tmp_path, sin_comprobaciones):
    elementos = [_el(_peli(db_conn, tmp_path, "A")), _el(_peli(db_conn, tmp_path, "B"))]

    resp = client.post("/api/uploads/lote", headers=auth_headers,
                       json={"elementos": elementos, "anonimo": True, "personal_release": False})

    assert resp.status_code == 200, resp.text
    filas = db_conn.execute("SELECT anonimo, personal_release FROM upload_jobs").fetchall()
    assert [tuple(f) for f in filas] == [(1, 0), (1, 0)]


def test_api_validates_the_batch(client, auth_headers, db_conn, tmp_path, monkeypatch):
    assert client.post("/api/uploads/lote", json={"elementos": []}, headers=auth_headers).status_code == 422
    demasiados = [_el(1)] * (batches.MAX_BATCH_ITEMS + 1)
    assert client.post("/api/uploads/lote", json={"elementos": demasiados}, headers=auth_headers).status_code == 422
    assert client.post("/api/uploads/lote", json={"elementos": [{"item_id": 1}]},
                       headers=auth_headers).status_code == 422  # sin comprobaciones
    assert client.post("/api/uploads/lote", json={"elementos": [_el(1)]}).status_code == 401

    from emuwarez_uploadrr.services import upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda conn, *_tracker: ["Ruta de Uploadrr no existe: /x"])
    resp = client.post("/api/uploads/lote", json={"elementos": [_el(_peli(db_conn, tmp_path))]}, headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (409, ["Ruta de Uploadrr no existe: /x"])


# ---------------------------------------------------------------------------
# Un lote a varios trackers: una subida por elemento y tracker
# ---------------------------------------------------------------------------

def _clave(conn, tracker_id: str) -> None:
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(conn, f"{tracker_id}.api_key", "clave")
    conn.commit()


def _con_castellano(conn, item_id: int) -> int:
    conn.execute("UPDATE library_items SET audio_languages = 'spa' WHERE id = ?", (item_id,))
    conn.commit()
    return item_id


def test_batch_to_several_trackers_creates_one_upload_per_item_and_tracker(db_conn, tmp_path, sin_comprobaciones):
    _clave(db_conn, "nobs")
    a, b = (_con_castellano(db_conn, _peli(db_conn, tmp_path, t)) for t in "AB")

    r = batches.enqueue_batch(db_conn, [_el(a), _el(b)], ["emu", "nobs"])

    assert (r["encolados"], r["saltados"]) == (4, 0)
    filas = db_conn.execute("SELECT library_item_id, tracker, lote_id FROM upload_jobs ORDER BY id").fetchall()
    assert [tuple(f) for f in filas] == [(a, "emu", r["lote_id"]), (a, "nobs", r["lote_id"]),
                                         (b, "emu", r["lote_id"]), (b, "nobs", r["lote_id"])]
    assert [(x["item_id"], x["tracker"]) for x in r["resultados"]] == [(a, "emu"), (a, "nobs"), (b, "emu"), (b, "nobs")]
    assert batches.count_by_batch(db_conn, [r["lote_id"]]) == {r["lote_id"]: 4}


def test_what_a_tracker_does_not_accept_is_skipped_only_for_it(db_conn, tmp_path, sin_comprobaciones):
    _clave(db_conn, "nobs")
    admitida = _con_castellano(db_conn, _peli(db_conn, tmp_path, "A"))
    sin_idiomas = _peli(db_conn, tmp_path, "B", audio=None)

    r = batches.enqueue_batch(db_conn, [_el(admitida), _el(sin_idiomas)], ["emu", "nobs"])

    estados = [(x["item_id"], x["tracker"], x["status"]) for x in r["resultados"]]
    assert estados == [(admitida, "emu", "queued"), (admitida, "nobs", "queued"),
                       (sin_idiomas, "emu", "queued"), (sin_idiomas, "nobs", "blocked")]
    assert r["resultados"][3]["errors"][0].startswith("N.O.B.S no lo admite")
    assert (r["encolados"], r["saltados"]) == (3, 1)


@pytest.mark.parametrize("kind", ["movie", "episode"])
def test_tracker_selection_uses_the_pending_source(db_conn, tmp_path, sin_comprobaciones, kind, monkeypatch):
    from dataclasses import replace
    from emuwarez_uploadrr.services import trackers

    site = replace(trackers.obtener("dark"), group_only_types=(("GRUPO", ("webdl",)),))
    monkeypatch.setitem(trackers.TRACKERS, "dark", site)
    _clave(db_conn, "dark")
    item_id = _peli(db_conn, tmp_path, audio="spa / eng")
    parent_id = None
    if kind == "episode":
        series_id = _item(db_conn, "series", "Serie")
        parent_id = _item(db_conn, "season", "T1", parent_id=series_id)
    db_conn.execute(
        "UPDATE library_items SET item_type = ?, parent_id = ?, original_language = 'eng' WHERE id = ?",
        (kind, parent_id, item_id),
    )
    db_conn.execute(
        "INSERT INTO nomenclature_proposals (library_item_id, status, source, release_tag) "
        "VALUES (?, 'draft', 'BluRay', 'GRUPO')",
        (item_id,),
    )
    db_conn.commit()

    r = batches.enqueue_batch(
        db_conn, [_el(item_id, campos={"title": "Copia", "source": "WEB-DL", "tag": "GRUPO"})], ["emu", "dark"],
    )

    assert [(row["tracker"], row["status"]) for row in r["resultados"]] == [
        ("emu", "queued"), ("dark", "queued"),
    ]


def test_what_a_tracker_already_has_is_skipped_only_for_it(db_conn, tmp_path, sin_comprobaciones):
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    r = batches.enqueue_batch(db_conn, [_el(peli, omitir=["emu"])], ["emu", "nobs"])

    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "blocked"), ("nobs", "queued")]
    assert r["resultados"][0]["errors"] == ["Ya hay uno igual o mejor en eMuwarez (catálogo local)."]
    assert [f[0] for f in db_conn.execute("SELECT tracker FROM upload_jobs")] == ["nobs"]


def test_a_tracker_that_already_has_it_does_not_judge_the_content(db_conn, tmp_path, sin_comprobaciones, monkeypatch):
    """Its rules don't matter when it won't get the upload: they blocked it for the tracker that would."""
    from emuwarez_uploadrr.services import upload_checks
    judges = []
    monkeypatch.setattr(upload_checks, "run_upload_checks",
                        lambda *a, tracker, **k: judges.append(tracker) or {"ready": tracker == "nobs", "checks": []})
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    r = batches.enqueue_batch(db_conn, [_el(peli, omitir=["emu"])], ["emu", "nobs"])

    assert judges == ["nobs"]
    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "blocked"), ("nobs", "queued")]


def test_a_tracker_with_an_uncertain_upload_does_not_judge_the_content(db_conn, tmp_path, sin_comprobaciones, monkeypatch):
    from emuwarez_uploadrr.services import upload_checks
    judges = []
    monkeypatch.setattr(upload_checks, "run_upload_checks",
                        lambda *a, tracker, **k: judges.append(tracker) or {"ready": tracker == "nobs", "checks": []})
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))
    # Its torrent reached eMuwarez, though the upload failed afterwards.
    db_conn.execute("INSERT INTO upload_jobs (library_item_id, tracker, title, path, source_path, status, stage, "
                    "torrent_subido, created_at, updated_at) VALUES (?, 'emu', 'X', '', '', 'failed', 'failed', 1, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (peli,))
    db_conn.commit()

    r = batches.enqueue_batch(db_conn, [_el(peli)], ["emu", "nobs"])

    assert judges == ["nobs"]
    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "blocked"), ("nobs", "queued")]


@pytest.mark.parametrize("already", [True, False])
def test_a_tracker_stopped_by_the_brake_does_not_judge_the_content(
        db_conn, tmp_path, sin_comprobaciones, monkeypatch, already):
    from emuwarez_uploadrr.services import upload_checks
    judges = []
    monkeypatch.setattr(upload_checks, "run_upload_checks",
                        lambda *a, tracker, **k: judges.append(tracker) or {"ready": tracker == "nobs", "checks": []})
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    # Already stopped, or by a streak that started since the last item.
    if already:
        stopped = {"emu": "Parado"}
    else:
        stopped = {}
        monkeypatch.setattr(batches, "_failure_streak", lambda heads: "fallos" if heads == "emu" else None)
        monkeypatch.setattr(batches, "_for_tracker", lambda _heads, tracker: tracker)

    r = batches._enqueue_one(db_conn, _el(peli), "lote", set(), set(), ["emu", "nobs"], stopped, {})

    assert judges == ["nobs"]
    assert [(x["tracker"], x["status"]) for x in r] == [("emu", "blocked"), ("nobs", "queued")]


def test_what_all_already_have_writes_nothing(db_conn, tmp_path, sin_comprobaciones, monkeypatch):
    from emuwarez_uploadrr.services import nomenclature
    monkeypatch.setattr(nomenclature, "save_manual_nomenclature_fields", lambda *a, **k: pytest.fail("guardó campos"))
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    r = batches.enqueue_batch(db_conn, [_el(peli, campos={"title": "X"}, omitir=["emu", "nobs"])], ["emu", "nobs"])

    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "blocked"), ("nobs", "blocked")]
    assert r["lote_id"] is None


def test_if_only_accepting_tracker_already_has_it_writes_nothing(db_conn, tmp_path, sin_comprobaciones, monkeypatch):
    from emuwarez_uploadrr.services import nomenclature
    monkeypatch.setattr(nomenclature, "save_manual_nomenclature_fields", lambda *a, **k: pytest.fail("guardó campos"))
    _clave(db_conn, "nobs")
    sin_idiomas = _peli(db_conn, tmp_path, audio=None)  # eMuwarez la admite y N.O.B.S no

    r = batches.enqueue_batch(db_conn, [_el(sin_idiomas, campos={"title": "X"}, omitir=["emu"])], ["emu", "nobs"])

    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "blocked"), ("nobs", "blocked")]
    assert r["resultados"][1]["errors"][0].startswith("N.O.B.S no lo admite")
    assert r["lote_id"] is None


def test_what_is_skipped_for_the_item_is_skipped_for_every_tracker(db_conn, tmp_path, sin_comprobaciones):
    _clave(db_conn, "nobs")
    serie = _item(db_conn, "series", "Serie")

    r = batches.enqueue_batch(db_conn, [_el(serie)], ["emu", "nobs"])

    assert [(x["tracker"], x["errors"]) for x in r["resultados"]] == [
        ("emu", ["Elige sus temporadas."]), ("nobs", ["Elige sus temporadas."])]


def test_content_is_checked_with_first_trackers_rules(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_checks, upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda conn, *_tracker: [])
    trackers_mirados = []

    def comprobar(conn, item_id, scope="all", tracker="emu", **kw):
        trackers_mirados.append(tracker)
        return LISTO
    monkeypatch.setattr(upload_checks, "run_upload_checks", comprobar)
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    r = batches.enqueue_batch(db_conn, [_el(peli)], ["nobs"])

    assert trackers_mirados == ["nobs"]
    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("nobs", "queued")]


@pytest.mark.parametrize("audio, mirado, estados", [
    # Sin castellano pero con latino: las comprobaciones con las de Milnueve, y a eMuwarez no va.
    ("es-419", "mnv", [("emu", "blocked"), ("mnv", "queued")]),
    # No lo admite ninguno: con las del primero, que dicen por qué.
    ("jpn", "emu", [("emu", "queued"), ("mnv", "blocked")]),
])
def test_checks_go_with_the_first_that_accepts_it(db_conn, tmp_path, monkeypatch, audio, mirado, estados):
    from emuwarez_uploadrr.services import upload_checks, upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda conn, *_tracker: [])
    trackers_mirados = []

    def comprobar(conn, item_id, scope="all", tracker="emu", **kw):
        trackers_mirados.append(tracker)
        return LISTO
    monkeypatch.setattr(upload_checks, "run_upload_checks", comprobar)
    _clave(db_conn, "mnv")
    peli = _peli(db_conn, tmp_path)
    db_conn.execute("UPDATE library_items SET audio_languages = ? WHERE id = ?", (audio, peli))
    db_conn.commit()

    r = batches.enqueue_batch(db_conn, [_el(peli)], ["emu", "mnv"])

    assert trackers_mirados == [mirado]
    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == estados
    saltado = next(x for x in r["resultados"] if x["status"] == "blocked")
    assert saltado["errors"][0].startswith("Ni el audio" if saltado["tracker"] == "emu" else "Milnueve no lo admite")


def test_tracker_without_key_rejects_whole_batch(db_conn, tmp_path, sin_comprobaciones):
    with pytest.raises(batches.BatchRejected) as e:
        batches.enqueue_batch(db_conn, [_el(_peli(db_conn, tmp_path))], ["emu", "nobs"])
    assert e.value.reasons == ["Falta la clave de API de N.O.B.S: ponla en Configuración → Otros trackers."]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_api_enqueues_a_batch_to_several_trackers(client, auth_headers, db_conn, tmp_path, sin_comprobaciones):
    _clave(db_conn, "mnv")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    resp = client.post("/api/uploads/lote", json={"elementos": [_el(peli)], "trackers": ["emu", "mnv"]},
                       headers=auth_headers)

    assert resp.status_code == 200, resp.text
    assert [(x["tracker"], x["status"]) for x in resp.json()["resultados"]] == [("emu", "queued"), ("mnv", "queued")]
    resp = client.post("/api/uploads/lote", json={"elementos": [_el(peli)], "trackers": ["otro"]}, headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (409, ["Tracker desconocido: 'otro'."])


def test_eMuwarez_goes_first_even_if_it_arrives_later(db_conn, tmp_path, sin_comprobaciones):
    """Como en el Resumen: eMuwarez y luego los demás."""
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))

    r = batches.enqueue_batch(db_conn, [_el(peli)], ["nobs", "emu"])

    assert [x["tracker"] for x in r["resultados"]] == ["emu", "nobs"]


def test_if_enqueue_to_a_tracker_fails_earlier_ones_stay_enqueued(db_conn, tmp_path, sin_comprobaciones,
                                                                          monkeypatch):
    from emuwarez_uploadrr.services import upload_queue
    _clave(db_conn, "nobs")
    peli = _con_castellano(db_conn, _peli(db_conn, tmp_path))
    original = upload_queue.queue_upload_for_item

    def queue(item_id, **kw):
        if kw.get("tracker") == "nobs":
            raise RuntimeError("boom")
        return original(item_id, **kw)
    monkeypatch.setattr(upload_queue, "queue_upload_for_item", queue)

    r = batches.enqueue_batch(db_conn, [_el(peli)], ["emu", "nobs"])

    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "queued"), ("nobs", "blocked")]
    assert r["resultados"][1]["errors"] == ["Error inesperado al encolarlo; mira el registro."]
    assert batches.is_valid_batch_id(r["lote_id"])


# ---------------------------------------------------------------------------
# «Subir todas» del asistente: la tanda entera en una petición
# ---------------------------------------------------------------------------

def test_run_carries_each_packs_edits_and_summary_tags(db_conn, tmp_path, sin_comprobaciones,
                                                                         monkeypatch):
    from emuwarez_uploadrr.services import tracker_rules, upload_queue
    llamadas, idiomas_mirados = [], []
    monkeypatch.setattr(upload_queue, "queue_upload_for_item",
                        lambda item_id, **kw: llamadas.append((item_id, kw)) or {"status": "queued", "job": {"id": 1}})
    reglas = tracker_rules.rules_for_upload
    monkeypatch.setattr(tracker_rules, "rules_for_upload",
                        lambda conn, item, t, **kw: idiomas_mirados.append(kw.get("languages")) or reglas(conn, item, t))
    peli = _peli(db_conn, tmp_path)
    temporada = _item(db_conn, "season", "T1", parent_id=_item(db_conn, "series", "S"))

    batches.enqueue_batch(
        db_conn,
        [_el(temporada, source="WEB-DL", tag="GRP", title="Serie", idiomas={"2": "spa"}), _el(peli, source="BDRip")],
        anonymous=True, personal_release=False, description="[b]Hola[/b]")

    (t, kw_t), (p, kw_p) = llamadas
    assert (t, kw_t["source_override"], kw_t["tag_override"], kw_t["title_override"], kw_t["idiomas_audio"]) == (
        temporada, "WEB-DL", "GRP", "Serie", {"2": "spa"})
    # Una película lleva lo suyo en `campos`: lo de un pack no le llega.
    assert p == peli and "source_override" not in kw_p
    assert all((kw["anonimo"], kw["personal_release"], kw["descripcion"]) == (True, False, "[b]Hola[/b]")
               for kw in (kw_t, kw_p))
    assert idiomas_mirados == [{"2": "spa"}, None]


def test_content_is_checked_against_the_source_to_be_saved(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_checks, upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda conn, *_tracker: [])
    mirados = []
    monkeypatch.setattr(upload_checks, "run_upload_checks",
                        lambda conn, item_id, scope="all", **kw: mirados.append(kw.get("ajustes")) or LISTO)
    monkeypatch.setattr(upload_queue, "queue_upload_for_item",
                        lambda item_id, **kw: {"status": "queued", "job": {"id": 1}})
    monkeypatch.setattr("emuwarez_uploadrr.services.source_assistant.update_nomenclature_fields_preview",
                        lambda item_id, campos, conn=None: {})
    monkeypatch.setattr("emuwarez_uploadrr.services.nomenclature.save_manual_nomenclature_fields",
                        lambda item_id, campos, preview, conn=None: None)
    a, b = _peli(db_conn, tmp_path, "A"), _peli(db_conn, tmp_path, "B")

    batches.enqueue_batch(db_conn, [_el(a, campos={"title": "A", "source": "BDRip"}), _el(b)])

    assert mirados == [{"source": "BDRip"}, None]


def test_batch_does_not_change_tags_or_description(db_conn, tmp_path, sin_comprobaciones):
    r = batches.enqueue_batch(db_conn, [_el(_peli(db_conn, tmp_path))])

    fila = db_conn.execute("SELECT anonimo, personal_release, descripcion FROM upload_jobs WHERE id = ?",
                           (r["resultados"][0]["job_id"],)).fetchone()
    assert tuple(fila) == (None, None, None)


def test_api_enqueues_run_larger_than_a_batch_with_its_tags(client, auth_headers, db_conn, tmp_path,
                                                                 sin_comprobaciones):
    elementos = [_el(_peli(db_conn, tmp_path, f"P{i}")) for i in range(batches.MAX_BATCH_ITEMS + 1)]

    resp = client.post("/api/uploads/tanda", headers=auth_headers,
                       json={"elementos": elementos, "anonimo": True, "descripcion": "Texto", "personal_signature": True})

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert cuerpo["encolados"] == len(elementos)
    filas = db_conn.execute("SELECT lote_id, anonimo, descripcion, personal_signature FROM upload_jobs").fetchall()
    assert {tuple(f) for f in filas} == {(cuerpo["lote_id"], 1, "Texto", 1)}


def test_api_validates_the_run(client, auth_headers, db_conn, tmp_path, monkeypatch):
    assert client.post("/api/uploads/tanda", json={"elementos": [_el(1)]}).status_code == 401
    assert client.post("/api/uploads/tanda", json={"elementos": []}, headers=auth_headers).status_code == 422
    demasiados = [_el(1)] * (batches.MAX_RUN_ITEMS + 1)
    assert client.post("/api/uploads/tanda", json={"elementos": demasiados}, headers=auth_headers).status_code == 422

    from emuwarez_uploadrr.services import upload_queue
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda conn, *_tracker: ["Ruta de Uploadrr no existe: /x"])
    resp = client.post("/api/uploads/tanda", json={"elementos": [_el(_peli(db_conn, tmp_path))]}, headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (409, ["Ruta de Uploadrr no existe: /x"])
