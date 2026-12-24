"""Fase B del plan multitracker: una subida por tracker (eMuwarez, N.O.B.S, Milnueve), todas del mismo fichero preparado.

Cada trabajo lleva su tracker (`upload_jobs.tracker`) y lanza Uploadrr con su `-tk`. La segunda subida del mismo
contenido espera a que acabe la primera (comparten el fichero y el `tmp/<nombre>` de Uploadrr), reutiliza su
preparación y lanza con `--resume` para no borrar capturas ni BASE.torrent.
"""
from __future__ import annotations

import json
import os
import threading

import pytest

from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command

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
    return conn


def _clave(conn, tracker_id, valor="clave"):
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(conn, f"{trackers.obtener(tracker_id).prefijo_ajustes}.api_key", valor)
    conn.commit()


def _peli(conn, ruta):
    # Con audio en castellano: N.O.B.S y Milnueve no encolan lo que sus normas de idioma no admiten (tracker_rules).
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path,
                                      size_bytes, audio_languages, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, 'spa', CURRENT_TIMESTAMP)""", (ruta,))
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def _trabajo(conn, item_id, **datos):
    datos = {"status": "queued", "stage": "queued", "tracker": "emu", **datos}
    columnas = ", ".join(["library_item_id", "title", "path", "created_at", "updated_at", *datos])
    marcas = ", ".join(["?", "'X'", "''", "CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP", *("?" * len(datos))])
    cur = conn.execute(f"INSERT INTO upload_jobs ({columnas}) VALUES ({marcas})", (item_id, *datos.values()))
    conn.commit()
    return cur.lastrowid


def _fila(conn, job_id):
    return dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job_id,)).fetchone())


def _logs(conn, job_id):
    return [f["message"] for f in conn.execute("SELECT message FROM upload_job_logs WHERE upload_job_id = ?", (job_id,))]


# ---------------------------------------------------------------------------
# El argv: -tk del tracker, -avbc solo para eMuwarez
# ---------------------------------------------------------------------------

def _argv(**cambios):
    datos = dict(python_path="python3", uploadrr_script_path="/opt/Uploadrr/upload.py",
                 prepared_path="/data/subidas/Peli.mkv", torrent_name="Peli", tmdb_id="603", category="movie",
                 resolution="480p")
    return build_uploadrr_emu_command(**{**datos, **cambios})


def test_el_argv_de_emu_no_cambia():
    argv = _argv()
    assert argv[3:5] == ["-tk", "EMU"]
    assert "-avbc" in argv
    assert "-avbc" not in _argv(resolution="1080p")


@pytest.mark.parametrize("tracker", ["NOBS", "MNV"])
def test_el_argv_de_otro_tracker_lleva_su_tk_y_no_el_aviso_de_emuwarez(tracker):
    argv = _argv(tracker=tracker)
    assert argv[3:5] == ["-tk", tracker]
    assert "EMU" not in argv and "-avbc" not in argv


def test_el_comando_de_la_ejecucion_sale_del_tracker_del_trabajo(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command
    comando = {"runtime_type": "uploadrr_emu", "category": "movie", "title": "Peli", "resolution": "480p",
               # Lo que guardó una vista previa: no manda, manda la columna.
               "tracker": "EMU"}
    base = {"id": 1, "prepared_path": str(tmp_path / "Peli.mkv"), "uploadrr_command_json": json.dumps(comando)}

    nobs = build_uploadrr_execution_command({**base, "tracker": "nobs"}, conn=db_conn)["args"]
    emu = build_uploadrr_execution_command({**base, "tracker": "emu"}, conn=db_conn)["args"]
    antigua = build_uploadrr_execution_command(base, conn=db_conn)["args"]  # fila de antes de la columna

    assert nobs[nobs.index("-tk") + 1] == "NOBS" and "-avbc" not in nobs
    assert emu[emu.index("-tk") + 1] == "EMU" and "-avbc" in emu
    assert antigua == emu


def test_reenviar_a_qbittorrent_de_una_subida_a_nobs_pide_el_torrent_a_nobs(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command
    job = {"id": 1, "tracker": "nobs", "prepared_path": str(tmp_path / "Peli.mkv"),
           "uploadrr_command_json": json.dumps({"runtime_type": "uploadrr_emu", "title": "Peli"})}
    args = build_uploadrr_execution_command(job, conn=db_conn, solo_cliente="77")["args"]
    assert args[args.index("-tk") + 1] == "NOBS"
    assert args[args.index("--solo-cliente") + 1] == "77" and "--resume" in args


# ---------------------------------------------------------------------------
# Crear el trabajo
# ---------------------------------------------------------------------------

def test_sin_decir_tracker_la_subida_es_a_emuwarez(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = uq.queue_upload_for_item(iid, conn=db_conn)
    assert r["status"] == "queued" and _fila(db_conn, r["job"]["id"])["tracker"] == "emu"


def test_la_subida_a_nobs_guarda_su_tracker(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = uq.queue_upload_for_item(iid, tracker="nobs", conn=db_conn)
    assert r["status"] == "queued" and _fila(db_conn, r["job"]["id"])["tracker"] == "nobs"


@pytest.mark.parametrize("tracker", ["nobs", "mnv"])
def test_sin_su_clave_no_se_crea_la_subida(db_conn, tmp_path, tracker):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = uq.queue_upload_for_item(iid, tracker=tracker, conn=db_conn)
    assert r["status"] == "blocked" and "Falta la clave de API" in r["errors"][0]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_un_tracker_desconocido_no_se_crea(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    assert uq.queue_upload_for_item(iid, tracker="otro", conn=db_conn)["status"] == "blocked"


def test_la_misma_subida_a_otro_tracker_se_crea_aunque_la_primera_siga_en_marcha(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    primera = uq.queue_upload_for_item(iid, conn=db_conn)
    assert primera["status"] == "queued"

    # La misma al mismo tracker no: sería un duplicado.
    assert uq.queue_upload_for_item(iid, conn=db_conn)["status"] == "blocked"
    otra = uq.queue_upload_for_item(iid, tracker="nobs", conn=db_conn)

    assert otra["status"] == "queued"
    # Una cadena de reintentos por tracker: la de N.O.B.S no reintenta la de eMuwarez.
    assert _fila(db_conn, otra["job"]["id"])["retry_of_job_id"] is None


def test_el_reintento_de_una_subida_a_nobs_sigue_siendo_a_nobs(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    fallida = _trabajo(db_conn, iid, status="failed", stage="failed", tracker="nobs")
    r = uq.queue_retry_for_job(fallida, conn=db_conn)
    assert r["status"] == "queued" and _fila(db_conn, r["job"]["id"])["tracker"] == "nobs"


def test_el_reintento_a_emuwarez_vuelve_a_mirar_el_castellano(db_conn, tmp_path):
    _clave(db_conn, "emu")
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    fallida = _trabajo(db_conn, iid, status="failed", stage="failed")
    db_conn.execute("UPDATE library_items SET audio_languages = 'eng' WHERE id = ?", (iid,))  # Radarr la cambió
    db_conn.commit()

    r = uq.queue_retry_for_job(fallida, conn=db_conn)

    assert r["status"] == "blocked" and r["job"] is None
    assert r["errors"] == ["Ni el audio (eng) ni los subtítulos (sin detectar) están en castellano."]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 1


def test_el_reintento_a_emuwarez_con_el_mismo_fichero_sigue_pasando(db_conn, tmp_path):
    _clave(db_conn, "emu")
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    fallida = _trabajo(db_conn, iid, status="failed", stage="failed")
    assert uq.queue_retry_for_job(fallida, conn=db_conn)["status"] == "queued"


def test_la_api_rechaza_con_422_una_subida_sin_la_clave_de_su_tracker(client, auth_headers, db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = client.post(f"/api/library/{iid}/upload/queue", json={"tracker": "nobs"}, headers=auth_headers)
    assert r.status_code == 422 and "N.O.B.S" in r.json()["detail"]


def test_la_api_dice_a_que_trackers_se_puede_subir(client, auth_headers, db_conn):
    defaults = {"name_fields": [], "min_screens": 0, "max_screens": 0, "movie_trailer": False,
                "english_description": False, "synopsis": False}
    assert client.get("/api/upload/trackers", headers=auth_headers).json() == [
        {"id": "emu", "nombre": "eMuwarez", "nombre_propio": False, "validation": defaults, "capturas": None,
         "capturas_por_capitulo": False}]
    _clave(db_conn, "mnv")
    assert [t["id"] for t in client.get("/api/upload/trackers", headers=auth_headers).json()] == ["emu", "mnv"]
    # A tracker whose name Uploadrr writes with its own rules says so.
    _clave(db_conn, "dark")
    targets = client.get("/api/upload/trackers", headers=auth_headers).json()
    validation = {t["id"]: t["validation"] for t in targets}
    assert validation["dark"] == {**defaults, "min_screens": 3, "max_screens": 6}
    assert validation["mnv"] == {**defaults, "name_fields": ["year", "resolution", "season"],
                                 "min_screens": 1, "synopsis": True}
    propios = {t["id"]: t["nombre_propio"] for t in targets}
    assert propios["dark"] is True and propios["emu"] is False and propios["mnv"] is False


@pytest.mark.parametrize(("config", "capturas", "por_capitulo"), [
    ("SCREENS:\n  screen_count: 6  # each\n", 6, True),
    ("SCREENS:\n  per_episode: 2\n", 3, True),  # Uploadrr's own default
    ("SCREENS:\n  screen_count: 4\n  per_episode: 0\n", 4, False),  # with 0 only the first episode is captured
    ("SCREENS:\n  screen_count: 0\n", 0, True),
    ("SCREENS: {screen_count: 5}\n", None, True),
    ("SCREENS:\n  screen_count: many\n", None, True),
    ("", None, True),
])
def test_la_api_dice_cuantas_capturas_hace_uploadrr(client, auth_headers, db_conn, tmp_path, config, capturas, por_capitulo):
    from emuwarez_uploadrr.services.settings import set_setting
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "config.yaml").write_text(config, encoding="utf-8")
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    set_setting(db_conn, "emu.per_episode_screens", "true")
    db_conn.commit()
    (emu,) = client.get("/api/upload/trackers", headers=auth_headers).json()
    assert (emu["capturas"], emu["capturas_por_capitulo"]) == (capturas, por_capitulo)
    _clave(db_conn, "oe")  # only takes the first episode's, whatever the setting
    oe = client.get("/api/upload/trackers", headers=auth_headers).json()[1]
    assert (oe["id"], oe["capturas_por_capitulo"]) == ("oe", False)


# ---------------------------------------------------------------------------
# Nunca dos a la vez sobre el mismo contenido
# ---------------------------------------------------------------------------

def test_la_segunda_espera_a_que_termine_la_primera(db_conn, tmp_path, monkeypatch):
    monkeypatch.setattr(uq, "ESPERA_ENTRE_TRACKERS_S", 0.01)
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    primera = _trabajo(db_conn, iid, status="running", stage="running")
    segunda = _trabajo(db_conn, iid, tracker="nobs")
    hecho = []
    hilo = threading.Thread(target=lambda: hecho.append(uq._esperar_a_la_anterior(segunda)))
    hilo.start()
    hilo.join(0.3)
    assert hilo.is_alive() and not hecho  # sigue esperando: la primera está subiendo
    assert any("Espera a que termine la subida" in m and "eMuwarez" in m for m in _logs(db_conn, segunda))

    db_conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (primera,))
    db_conn.commit()
    hilo.join(5)
    assert hecho == [True]


def test_la_primera_no_espera_a_la_segunda(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    primera = _trabajo(db_conn, iid)
    _trabajo(db_conn, iid, tracker="nobs")
    assert uq._esperar_a_la_anterior(primera) is True


def test_con_el_hilo_vivo_cuenta_aunque_este_lista(db_conn, tmp_path, monkeypatch):
    """Entre 'ready' y 'running' (el arranque de Uploadrr) la primera no está en un estado activo, pero sí en marcha."""
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    primera = _trabajo(db_conn, iid, status="ready", stage="preflight")
    segunda = _trabajo(db_conn, iid, tracker="nobs")
    monkeypatch.setattr(uq, "_EN_CURSO", {primera, segunda})
    assert uq._anterior_en_curso(db_conn, segunda)["id"] == primera
    monkeypatch.setattr(uq, "_EN_CURSO", {segunda})
    assert uq._anterior_en_curso(db_conn, segunda) is None


def test_cancelada_mientras_espera_no_sigue(db_conn, tmp_path, monkeypatch):
    monkeypatch.setattr(uq, "ESPERA_ENTRE_TRACKERS_S", 0.01)
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    _trabajo(db_conn, iid, status="running", stage="running")
    segunda = _trabajo(db_conn, iid, status="cancelled", stage="cancelled", tracker="nobs")
    assert uq._esperar_a_la_anterior(segunda) is False


def test_a_running_resend_of_the_same_content_makes_a_queued_upload_wait(db_conn, tmp_path):
    """A resend launches Uploadrr with --resume on the same tmp/<name>, though its row stays 'completed'."""
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    resending = _trabajo(db_conn, iid, status="completed", stage="finished", reenvio_qbit_estado="en_curso")
    new = _trabajo(db_conn, iid, tracker="nobs")
    assert uq._anterior_en_curso(db_conn, new)["id"] == resending
    db_conn.execute("UPDATE upload_jobs SET reenvio_qbit_estado = 'ok' WHERE id = ?", (resending,))
    db_conn.commit()
    assert uq._anterior_en_curso(db_conn, new) is None


def test_a_resend_of_a_newer_upload_also_makes_it_wait(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    queued = _trabajo(db_conn, iid)
    resending = _trabajo(db_conn, iid, status="completed", stage="finished", tracker="nobs",
                         reenvio_qbit_estado="en_curso")
    assert uq._anterior_en_curso(db_conn, queued)["id"] == resending


def test_a_job_does_not_wait_for_its_own_resend_marker(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    own = _trabajo(db_conn, iid, reenvio_qbit_estado="en_curso")
    assert uq._anterior_en_curso(db_conn, own) is None


@pytest.mark.parametrize("datos", [
    dict(status="running", stage="running"),
    dict(status="queued", stage="queued"),
    dict(status="ready", stage="queued"),  # a direct start waiting for its slot
    dict(status="completed", stage="finished", reenvio_qbit_estado="en_curso"),
])
def test_other_live_job_for_content(db_conn, tmp_path, datos):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    done = _trabajo(db_conn, iid, status="completed", stage="finished")
    other = _trabajo(db_conn, iid, tracker="nobs", **datos)
    assert uq.other_live_job_for_content(db_conn, done)["id"] == other


def test_other_live_job_counts_a_live_thread_but_not_finished_jobs(db_conn, tmp_path, monkeypatch):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    done = _trabajo(db_conn, iid, status="completed", stage="finished")
    ready = _trabajo(db_conn, iid, status="ready", stage="preflight", tracker="nobs")
    _trabajo(db_conn, iid, status="failed", stage="failed", tracker="mnv")
    _trabajo(db_conn, _peli(db_conn, str(tmp_path / "b.mkv")), status="running", stage="running")
    assert uq.other_live_job_for_content(db_conn, done) is None
    monkeypatch.setattr(uq, "_EN_CURSO", {ready})
    assert uq.other_live_job_for_content(db_conn, done)["id"] == ready


def test_without_library_item_the_prepared_file_identifies_the_content(db_conn, tmp_path):
    """A deleted library item leaves its uploads with no library_item_id; they still share the prepared file."""
    done = _trabajo(db_conn, None, status="completed", stage="finished", prepared_path="/subidas/Peli.mkv")
    other = _trabajo(db_conn, None, status="running", stage="running", prepared_path="/subidas/Peli.mkv")
    _trabajo(db_conn, None, status="running", stage="running", prepared_path="/subidas/Otra.mkv")
    assert uq.other_live_job_for_content(db_conn, done)["id"] == other
    lone = _trabajo(db_conn, None, status="completed", stage="finished")
    assert uq.other_live_job_for_content(db_conn, lone) is None


def test_cancelled_only_in_the_database_while_waiting_for_a_slot_leaves_the_queue(db_conn, tmp_path, monkeypatch):
    """The gate reads the row on each turn: a cancel that couldn't withdraw the job from it still counts."""
    from unittest.mock import patch

    from emuwarez_uploadrr.services import upload_execution
    from emuwarez_uploadrr.services.upload_execution import concurrencia

    gate = concurrencia._UploadConcurrencyGate()
    monkeypatch.setattr(upload_execution, "_upload_concurrency_gate", gate)
    monkeypatch.setattr(concurrencia, "_VUELTA_DE_ESPERA", 0.02)
    monkeypatch.setattr(concurrencia, "append_upload_log", lambda *a, **k: None)
    monkeypatch.setattr(uq, "_cargar_trabajo", lambda *_a: pytest.fail("a cancelled job is not prepared"))
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")))
    with patch.object(concurrencia, "get_upload_max_concurrent", return_value=1):
        assert gate.acquire(jid - 1) is True  # another upload holds the only slot
        thread = threading.Thread(target=uq._run_queued_job, args=(jid,), daemon=True)
        thread.start()
        for _ in range(500):
            if jid in gate._waiting:
                break
            threading.Event().wait(0.01)
        assert jid in gate._waiting
        db_conn.execute("UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled' WHERE id = ?", (jid,))
        db_conn.commit()
        thread.join(timeout=10)
        assert not thread.is_alive()
    assert jid not in gate._waiting and gate._active == 1
    gate.release()


def test_otro_contenido_no_espera(db_conn, tmp_path):
    _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), status="running", stage="running")
    otra = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "b.mkv")), tracker="nobs")
    assert uq._esperar_a_la_anterior(otra) is True


def test_si_la_espera_falla_la_subida_queda_fallida_sin_tocar_la_plaza(db_conn, tmp_path, monkeypatch):
    """Un fallo de la base durante la espera no puede dejar la fila en 'queued' sin hilo que la lleve."""
    import sqlite3

    from emuwarez_uploadrr.services import upload_execution
    jid = _trabajo(db_conn, _peli(db_conn, str(tmp_path / "a.mkv")), tracker="nobs")

    def _revienta(_job_id):
        raise sqlite3.OperationalError("database is locked")

    class _PuertaQueNoSeToca:
        def acquire(self, _job_id):
            raise AssertionError("no debe pedir plaza")

        def release(self):
            raise AssertionError("no debe liberar una plaza que no tiene")

    monkeypatch.setattr(uq, "_esperar_a_la_anterior", _revienta)
    monkeypatch.setattr(upload_execution, "_upload_concurrency_gate", _PuertaQueNoSeToca())
    uq._run_queued_job(jid)
    fila = _fila(db_conn, jid)
    assert fila["status"] == "failed" and "database is locked" in fila["error_message"]


# ---------------------------------------------------------------------------
# La segunda reutiliza el fichero de la primera y reanuda Uploadrr
# ---------------------------------------------------------------------------

@pytest.fixture
def pipeline(db_conn, tmp_path, monkeypatch, ficheros_de_mentira):
    """_run_queued_job de una película hasta el arranque de Uploadrr, que no se lanza."""
    from emuwarez_uploadrr.services import upload_folder, nomenclature, shared_file_name, upload_execution

    subidas = tmp_path / "subidas"
    subidas.mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(subidas))
    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", lambda *a, **k: True)
    monkeypatch.setattr(uq, "_populate_ready", lambda *a, **k: True)
    monkeypatch.setattr(uq, "_renombrar_si_esta_en_subidas", lambda _j, _i, origen, *a, **k: origen)

    def arrancar(*_a, **_k):
        upload_execution._upload_concurrency_gate.release()
        return {}

    monkeypatch.setattr(upload_execution, "start_upload_job", arrancar)
    origen = tmp_path / "Peli.mkv"
    origen.write_bytes(b"x" * 100)
    monkeypatch.setattr(nomenclature, "build_nomenclature_apply_plan", lambda *a, **k: {
        "status": "ready", "source_path": str(origen), "nombre": "Peli.2024.mkv", "proposal": None,
        "raw_destination_path": None})
    monkeypatch.setattr(shared_file_name, "file_name", lambda *a: ("Peli.2024", shared_file_name.RELEASE))
    preparados = []

    def preparar(job_id, item_id, org, destino, modo, conn, **kw):
        preparados.append(destino)
        os.link(org, destino)
        return {"metodo": "enlace duro", "original_editado": False, "pistas": None, "omitida": "Ninguno"}

    monkeypatch.setattr(uq, "_preparar_fichero", preparar)
    return type("P", (), {"origen": origen, "destino": subidas / "Peli.2024.mkv", "preparados": preparados})


def _subida_a_emu_hecha(conn, pipeline, **extra):
    """La subida a eMuwarez ya completada, con su fichero en la carpeta de subidas."""
    os.link(pipeline.origen, pipeline.destino)
    iid = _peli(conn, str(pipeline.origen))
    huellas = json.dumps({"Peli.2024.mkv": uq._huella_de(str(pipeline.origen))})
    datos = {"status": "completed", "stage": "completed", "torrent_subido": 1, "prepared_path": str(pipeline.destino),
             "remux_snapshot_json": json.dumps({"omitida": "Ninguno"}), "huellas_preparacion_json": huellas,
             "pasos_uploadrr_json": json.dumps(["screenshots", "torrent", "tracker"]), **extra}
    return iid, _trabajo(conn, iid, **datos)


def test_la_subida_a_nobs_reutiliza_el_fichero_de_la_de_emuwarez_y_reanuda(db_conn, pipeline):
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    nobs = _trabajo(db_conn, iid, tracker="nobs")

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] != "failed", _logs(db_conn, nobs)
    assert pipeline.preparados == []  # no se rehace: un enlace duro al mismo fichero, en la carpeta de su tracker
    enlace = pipeline.destino.parent / "NOBS" / pipeline.destino.name
    assert fila["prepared_path"] == str(enlace) and os.path.samefile(enlace, pipeline.destino)
    assert fila["reanuda_uploadrr"] == 1  # --resume: no borra capturas ni BASE.torrent de tmp/<nombre>
    # Hereda capturas y torrent; la subida a eMuwarez no es la suya.
    assert json.loads(fila["pasos_uploadrr_json"]) == ["screenshots", "torrent"]
    assert any(f"Se reutiliza la preparación de la subida #{emu} (eMuwarez)" in m for m in _logs(db_conn, nobs))


def test_si_el_original_cambio_la_subida_a_nobs_lleva_el_nuevo_sin_tocar_el_de_emuwarez(db_conn, pipeline):
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline, huellas_preparacion_json=json.dumps({"Peli.2024.mkv": {}}))
    antes = os.stat(pipeline.destino)
    nobs = _trabajo(db_conn, iid, tracker="nobs")

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] != "failed", _logs(db_conn, nobs)
    assert pipeline.preparados == [str(pipeline.destino.parent / "NOBS" / pipeline.destino.name)]
    assert not fila["reanuda_uploadrr"]
    despues = os.stat(pipeline.destino)
    assert (despues.st_ino, despues.st_mtime_ns) == (antes.st_ino, antes.st_mtime_ns)


@pytest.mark.parametrize("tracker", ["emu", "nobs", "mnv"])
def test_una_copia_sd_se_prepara_tambien_para_un_tracker_sin_ese_tipo(db_conn, pipeline, tracker):
    """N.O.B.S y Milnueve no tienen «SD»: la copia va allí como «Encode» y la subida no falla por eso."""
    iid = _peli(db_conn, str(pipeline.origen))
    db_conn.execute("UPDATE library_items SET source = 'SD' WHERE id = ?", (iid,))
    job = _trabajo(db_conn, iid, tracker=tracker)

    uq._run_queued_job(job)

    assert _fila(db_conn, job)["status"] != "failed", _logs(db_conn, job)
    assert pipeline.preparados, "la copia no llegó a prepararse"


@pytest.mark.parametrize("tracker, falla", [("emu", False), ("nobs", True), ("mnv", True)])
def test_una_copia_no_se_prepara_para_un_tracker_sin_su_tipo_ni_otro_que_lo_sustituya(db_conn, pipeline, tracker, falla, monkeypatch):
    from emuwarez_uploadrr.integrations import emu
    monkeypatch.setattr(emu, "tiene_tipo", lambda nombre, tipo: nombre == "EMU" or tipo != "hdtv")
    iid = _peli(db_conn, str(pipeline.origen))
    db_conn.execute("UPDATE library_items SET source = 'HDTV' WHERE id = ?", (iid,))
    job = _trabajo(db_conn, iid, tracker=tracker)

    uq._run_queued_job(job)

    fila = _fila(db_conn, job)
    assert (fila["status"] == "failed") == falla, _logs(db_conn, job)
    if falla:
        assert fila["error_message"] == (f"{trackers.obtener(tracker).nombre} no tiene el tipo «HDTV»: "
                                         "esta copia no se puede subir ahí")
        assert pipeline.preparados == []


def test_la_misma_subida_al_mismo_tracker_sigue_bloqueada(db_conn, pipeline):
    """Lo de siempre: si eMuwarez ya lo tiene, una segunda subida a eMuwarez no rehace su fichero."""
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    otra = _trabajo(db_conn, iid)

    uq._run_queued_job(otra)

    fila = _fila(db_conn, otra)
    assert fila["status"] == "failed" and f"es de la subida #{emu}" in fila["error_message"]


# ---------------------------------------------------------------------------
# Lo que ve el usuario
# ---------------------------------------------------------------------------

def test_los_pasos_dicen_a_que_tracker_se_sube():
    from emuwarez_uploadrr.services.upload_steps import steps_for_upload
    (subida,) = [p for p in steps_for_upload("completed", "completed", None, None, "N.O.B.S") if p["clave"] == "subida"]
    assert subida["subpasos"][-1]["nombre"] == "Subida a N.O.B.S"
    (subida,) = [p for p in steps_for_upload("completed", "completed", None) if p["clave"] == "subida"]
    assert subida["subpasos"][-1]["nombre"] == "Subida a eMuwarez"


def test_la_moderacion_de_una_subida_sale_de_la_lectura_de_su_tracker():
    from datetime import datetime, timedelta, timezone

    from emuwarez_uploadrr.services.my_torrents import pending_moderation
    ayer = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    lectura = (datetime.now(timezone.utc), frozenset())
    job = {"status": "completed", "result_torrent_id": "7", "finished_at": ayer, "anonimo": 0}
    assert pending_moderation({**job, "tracker": "emu"}, {"emu": lectura}) is True
    assert pending_moderation({**job, "tracker": "nobs"}, {"emu": lectura}) is False
    assert pending_moderation({**job, "tracker": "nobs"}, {"nobs": lectura}) is True


def test_retirar_si_espera_only_withdraws_a_waiting_job():
    from unittest.mock import patch

    from emuwarez_uploadrr.services.upload_execution import concurrencia

    puerta = concurrencia._UploadConcurrencyGate()
    puerta.retirar_si_espera(5)  # not at the gate yet: nothing is left recorded
    assert 5 not in puerta._retirados
    with patch.object(concurrencia, "get_upload_max_concurrent", return_value=1):
        assert puerta.acquire(5) is True
    puerta.release()
