"""Shared pytest fixtures.

Every test gets its own temp directory as CONFIG_DIR so the database is
isolated from the real ~/.config/emuwarez-renamer/ path.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

FAKE_UPLOADRR_EMU_SCRIPT = Path(__file__).parent / "fixtures" / "fake_uploadrr_emu.py"


_LOCALES = {"localhost", "127.0.0.1", "::1", "testserver"}


class RedBloqueada(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):
    """Ningún test sale a la red: una petición real a eMuwarez puede costar el
    ban de la cuenta. Solo se permite loopback (servidores falsos locales).
    El intento se corta y además suspende el test, aunque el código se trague
    el error y siga por otro camino."""
    import socket

    intentos: list[str] = []

    conectar = socket.socket.connect
    conectar_envio = socket.socket.sendto
    resolver = socket.getaddrinfo

    def _host(direccion):
        return direccion[0] if isinstance(direccion, tuple) else None

    def connect(sock, direccion):
        host = _host(direccion)
        if sock.family in (socket.AF_INET, socket.AF_INET6) and host not in _LOCALES:
            intentos.append(f"conexión a {host}")
            raise RedBloqueada(f"conexión real a {host} desde un test: haz mock")
        return conectar(sock, direccion)

    def getaddrinfo(host, *args, **kwargs):
        if host not in _LOCALES:
            intentos.append(f"DNS de {host}")
            raise RedBloqueada(f"resolución DNS de {host} desde un test: haz mock")
        return resolver(host, *args, **kwargs)

    # Behind a proxy on loopback every request would look local, and really go out.
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect)
    monkeypatch.setattr(socket.socket, "sendto", lambda sock, data, *args: connect(sock, args[-1]) or conectar_envio(sock, data, *args))
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
    if intentos:
        pytest.fail(f"el test intentó salir a la red: {sorted(set(intentos))}")


@pytest.fixture
def http_falso():
    """Las peticiones HTTP salientes (http_cliente.pedir) van a un servidor de mentira: ver tests/http_falso.py."""
    from tests.http_falso import servidor_falso

    with servidor_falso() as servidor:
        yield servidor


@pytest.fixture(autouse=True)
def _sin_listas_de_anime(monkeypatch):
    """Cada sincronización de biblioteca intenta bajar anime-list-full.json de
    GitHub; en los tests falla igual que sin red (ensure_anime_id_map lo tolera)."""
    from emuwarr.services import anime_lists

    def _sin_red(*_a, **_k):
        raise RuntimeError("sin red en los tests")

    monkeypatch.setattr(anime_lists, "request_json", _sin_red)


@pytest.fixture(autouse=True)
def _sin_manifiesto_de_version(monkeypatch):
    """El planificador y el arranque comprueban la versión contra GitHub: en
    los tests, a un puerto cerrado de loopback (falla al instante)."""
    from emuwarr.services import version_info

    monkeypatch.setattr(version_info, "URL_MANIFIESTO", "http://127.0.0.1:9/latest.json")


@pytest.fixture(autouse=True)
def _en_castellano():
    """The backend language is per process: a test that switches to English must not leak it into the next one."""
    from emuwarr.i18n import set_language

    set_language("es")
    yield
    set_language("es")


class RelojFalso:
    """Reloj para el limitador de eMuwarez: dormir no espera, adelanta el reloj y lo apunta en `dormidas`."""

    def __init__(self, ahora: float = 1000.0):
        import threading
        self.ahora = ahora
        self.dormidas: list[float] = []
        self._cerrojo = threading.Lock()

    def __call__(self) -> float:
        with self._cerrojo:
            return self.ahora

    def dormir(self, segundos: float) -> None:
        with self._cerrojo:
            self.dormidas.append(segundos)
            self.ahora += segundos

    def avanzar(self, segundos: float) -> None:
        with self._cerrojo:
            self.ahora += segundos


@pytest.fixture(autouse=True)
def tareas_siempre_con_trabajo(monkeypatch):
    """A scheduled task isn't run when it has nothing to do (no instance, no key, no intake folder: `_SIN_TRABAJO`).
    Tests that call an executor through `run_scheduled_task` on an empty database want it run: the checks are off,
    except in `test_tareas_sin_trabajo.py`, which puts them back."""
    from emuwarr.services import scheduler
    monkeypatch.setattr(scheduler, "_SIN_TRABAJO", {})


@pytest.fixture(autouse=True)
def no_task_left_busy(monkeypatch):
    """A task one test left busy logs its next start at DEBUG, which another test on the same worker would miss."""
    from emuwarr.services import scheduler
    monkeypatch.setattr(scheduler, "_BUSY_LAST_TIME", set())


@pytest.fixture(autouse=True)
def sin_claves_rechazadas(monkeypatch):
    """A key one test got rejected (emu.clave_rechazada) doesn't stop the next test's walks."""
    from emuwarr.integrations import emu
    monkeypatch.setattr(emu, "_RECHAZADAS", set())


@pytest.fixture(autouse=True)
def limitador_emuwarez(monkeypatch):
    """Cada test tiene su propio limitador de eMuwarez con un reloj falso: nada duerme de verdad, no se arrastra
    lo pedido por otro test y se puede comprobar lo que habría esperado (`limitador_emuwarez.reloj.dormidas`)."""
    from emuwarr.integrations import emu_limitador

    reloj = RelojFalso()
    limitador = emu_limitador.Limitador(reloj=reloj, dormir=reloj.dormir)
    limitador.reloj = reloj
    monkeypatch.setattr(emu_limitador, "LIMITADOR", limitador)
    return limitador


@pytest.fixture
def ficheros_de_mentira(monkeypatch):
    """Para las pruebas que crean un .mkv con bytes cualquiera. Con mkvmerge y
    mediainfo instalados (la imagen de Docker), un fichero así ya no pasa la
    comprobación de integridad; aquí se lee sin mkvmerge y con un MediaInfo
    que no encuentra nada (lo que contesta el real a esos bytes), esté o no
    instalado."""
    from emuwarr.services import media_info_service, media_probe, mkv_remux
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": False, "path": None})
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)

    def _mediainfo_sin_pistas(path):
        return {"media": {"@ref": str(path), "track": [{"@type": "General", "FileSize": str(path.stat().st_size)}]}}

    monkeypatch.setattr(media_probe, "run_mediainfo_json", _mediainfo_sin_pistas)
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda path: {
        "video_codec": None, "audio_codec": None, "audio_languages": None, "subtitle_languages": None})


@pytest.fixture(autouse=True)
def _sin_caches_de_otra_prueba():
    """Las cachés en memoria del servidor (plataformas de TMDb, planes de pack) no pasan de una prueba a la siguiente:
    cada una tiene su base de datos, y los ids se repiten."""
    from emuwarr.services import season_pack, source_assistant, upload_folder
    source_assistant.olvidar_proveedores_tmdb()
    season_pack.olvidar_planes()
    upload_folder._LIBRARY_CHECK.clear()
    from emuwarr.services import media_info_service
    media_info_service.forget_summaries()


@pytest.fixture(autouse=True)
def _limitador_sin_memoria():
    """What the API limiter counted in memory while its file failed doesn't pass from one test to the next."""
    from emuwarr.integrations import limitador_compartido
    limitador_compartido._locales.clear()
    yield
    limitador_compartido._locales.clear()


@pytest.fixture(autouse=True)
def _procesos_sin_apagado():
    """Apagar la aplicación (lifespan) deja de admitir procesos nuevos; en el
    mismo proceso de pytest hay que volver a admitirlos para el test siguiente."""
    yield
    from emuwarr.services import mkv_remux
    from emuwarr.services import upload_queue
    from emuwarr.services.upload_execution import procesos
    upload_queue.start_dispatching_uploads()
    mkv_remux._apagando = False
    procesos._apagando = False


@pytest.fixture
def emu_key(monkeypatch):
    """eMuwarez with its API key, for tests that queue uploads there and are not about keys: no tracker is a
    destination without its own (`trackers.motivo_para_no_subir`)."""
    from emuwarr.services import trackers
    has_key = trackers.tiene_clave
    monkeypatch.setattr(trackers, "tiene_clave", lambda conn, tracker: tracker is trackers.EMU or has_key(conn, tracker))


@pytest.fixture
def subidas_reales():
    """Pídelo para que encolar una subida arranque de verdad su hilo."""


@pytest.fixture(autouse=True)
def _subidas_sin_hilo(request, monkeypatch):
    """Encolar una subida arranca su hilo al momento. En los tests ese hilo
    correría solo contra la base del test, así que se queda sin lanzar salvo
    que el test pida `subidas_reales` (o llame a _run_queued_job él mismo)."""
    if "subidas_reales" in request.fixturenames:
        return
    from emuwarr.services import upload_queue
    monkeypatch.setattr(upload_queue, "_lanzar_trabajo", lambda job_id: None)


@pytest.fixture(autouse=True)
def _login_sin_memoria():
    """El bloqueo del login y el apunte de uso de las sesiones viven en memoria: que no pasen de un test a otro."""
    from emuwarr.web.services import auth_service
    auth_service._attempts_in_flight.clear()
    auth_service._failures.clear()
    auth_service._password_check_failures.clear()
    auth_service._recorded.clear()
    auth_service._last_prune = float("-inf")
    auth_service._last_password_check_prune = float("-inf")
    yield


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Point CONFIG_DIR to a per-test temp dir so each test starts with a fresh DB."""
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    for variable in ("UPLOADRR_PATH", "UPLOADRR_PYTHON"):  # a developer's own Uploadrr must not win over the fakes
        monkeypatch.delenv(variable, raising=False)
    yield tmp_path


@pytest.fixture
def db_conn(isolated_db):
    """The database the services open (connect() with no path), empty and with its schema."""
    from emuwarr.database import connect, init_db

    conn = connect()
    init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def conn(db_conn):
    """`db_conn` by its short name."""
    return db_conn


@pytest.fixture(autouse=True)
def _hilos_de_subida_terminados(isolated_db):
    """An upload's thread still restores its config and writes logs after the job is terminal. Join it before this
    test's CONFIG_DIR goes away (this fixture tears down before isolated_db), or it writes into the next test's
    database. Only threads this test started; one that never ends is left to its daemon flag, as before."""
    from tests.hilos_de_subida import hilos_de_subida
    antes = set(hilos_de_subida())
    yield
    for hilo in hilos_de_subida():
        if hilo not in antes:
            hilo.join(15)


@pytest.fixture(autouse=True)
def _carpeta_de_subidas_de_la_prueba(tmp_path, monkeypatch):
    """La carpeta de subidas de serie (/config/Uploadrr/uploads) no se puede crear en CI, y sin poder probar el enlace
    no se edita ningún original: cada prueba tiene la suya, en su temporal (las que la necesitan en otro sitio la
    cambian ellas)."""
    from emuwarr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))


@pytest.fixture(autouse=True)
def _default_instance_connection_ok(monkeypatch):
    """The create-instance endpoint (POST /api/instances) now verifies the
    Radarr/Sonarr connection before persisting. Test fixtures create instances
    with fake URLs/keys, so default that check to OK here — tests that exercise
    the rejection path patch ``test_connection_params`` themselves (inner patch
    wins). Only affects the create flow; per-instance /test endpoints mock the
    real *arr client separately."""
    try:
        import emuwarr.services.instances as _inst
    except Exception:
        return
    monkeypatch.setattr(
        _inst, "test_connection_params",
        lambda *a, **k: {"ok": True, "version": "test"}, raising=False,
    )


@pytest.fixture
def client(isolated_db):
    """TestClient with a freshly created app (DB is already isolated)."""
    from emuwarr.web.app import create_app
    return TestClient(create_app())


@pytest.fixture
def admin_token(client):
    """Create admin user and return a valid session token."""
    resp = client.post("/api/setup/admin", json={
        "username": "testadmin",
        "password": "TestPass1!secret",
    })
    assert resp.status_code == 201, resp.text
    resp = client.post("/api/auth/login", json={
        "username": "testadmin",
        "password": "TestPass1!secret",
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


@pytest.fixture
def auth_headers(admin_token):
    """Authorization headers for authenticated requests."""
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
def fake_uploadrr_emu_dir(tmp_path):
    """A fake Uploadrr install directory for real-subprocess tests.

    <dir>/upload.py is a copy of tests/fixtures/fake_uploadrr_emu.py — a
    test-only CLI that accepts the real Uploadrr flags, never touches
    the network, and never uploads anything real (see that file's docstring).
    <dir>/data/config.yaml is a minimal placeholder config, the base of each upload's own
    config (Phase 10F) and <dir>/contrato_eventos.json the contract copy that announces
    --config, --eventos and --tracker-files (the app does not launch a checkout without it). It has
    no data/trackers: each upload brings the tracker files the app read.

    Never points at a real Uploadrr installation.
    """
    uploadrr_dir = tmp_path / "FakeUploadrrEMU"
    uploadrr_dir.mkdir()
    shutil.copy(FAKE_UPLOADRR_EMU_SCRIPT, uploadrr_dir / "upload.py")
    shutil.copy(FAKE_UPLOADRR_EMU_SCRIPT.parent / "contrato_eventos.json", uploadrr_dir / "contrato_eventos.json")
    data_dir = uploadrr_dir / "data"
    data_dir.mkdir()
    (data_dir / "config.yaml").write_text(
        "DEFAULT:\n"
        "  tmdb: PLACEHOLDER_TMDB_KEY\n"
        "  default_torrent_client: qbit\n"
        "\n"
        "TRACKERS:\n"
        "  EMU:\n"
        "    api_key: PLACEHOLDER_EMU_KEY\n"
        "    anon: false\n",
        encoding="utf-8",
    )
    return uploadrr_dir


@pytest.fixture
def fake_uploadrr_python_path():
    """python_path to use with fake_uploadrr_emu_dir — the current interpreter."""
    return sys.executable


@pytest.fixture
def guion_uploadrr(tmp_path, monkeypatch):
    """Pone el guion del fake Uploadrr (ver tests/fixtures/fake_uploadrr_emu.py, FAKE_UPLOADRR_SCRIPT)."""
    def poner(pasos: list[dict]) -> None:
        ruta = tmp_path / "guion_uploadrr.json"
        ruta.write_text(json.dumps(pasos), encoding="utf-8")
        monkeypatch.setenv("FAKE_UPLOADRR_SCRIPT", str(ruta))
    return poner


@pytest.fixture
def no_english_title(monkeypatch):
    """TMDb gives no English title, so a generated file name takes the library's own (services/shared_file_name.py)."""
    from emuwarr.services import tmdb_titles
    monkeypatch.setattr(tmdb_titles, "resolve_english_title", lambda _conn, _kind, _id, fallback: fallback)


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    """A CONFIG_DIR with a placeholder database and settings.json, for the backup tests."""
    d = tmp_path / "config"
    d.mkdir()
    (d / "emuwarez_uploadrr.db").write_text("fake db")
    (d / "settings.json").write_text("{}")
    monkeypatch.setenv("CONFIG_DIR", str(d))
    return d


@pytest.fixture
def pipeline(db_conn, tmp_path, monkeypatch, ficheros_de_mentira):
    """Runs a queued movie job up to the launch of Uploadrr, which never starts.
    Returns the original, the destination and the files that were really prepared."""
    import os

    from emuwarr.services import nomenclature, shared_file_name, upload_execution, upload_folder
    from emuwarr.services import upload_queue as uq

    subidas = tmp_path / "subidas"
    subidas.mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(subidas))
    monkeypatch.setattr(uq, "_check_generic_upload_preconditions", lambda *a, **k: True)
    monkeypatch.setattr(uq, "_populate_ready", lambda *a, **k: True)
    monkeypatch.setattr(uq, "_renombrar_si_esta_en_subidas", lambda _j, _i, origen, *a, **k: origen)

    def arrancar(*_a, **_k):
        # In production Uploadrr's thread inherits the parallel uploads slot and frees it when it ends.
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
