"""El config de Uploadrr de cada subida (`--config`), la migración del config.yaml.bak y lo que pasa con un
Uploadrr que no lo admite.

Los `.yaml` de `fixtures/config_uploadrr_por_subida/` salieron del staging que había antes del fichero por subida
(dev 05e505f4) y prueban que el contenido no cambió. Con REGENERAR_CONFIG_DORADA=1 el test del dorado los reescribe
desde `preparar_config_de_la_subida`; revisa el diff antes de subirlos.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services.image_hosts import set_config
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command, get_upload_job
from emuwarez_uploadrr.services.upload_execution import config as ue
from emuwarez_uploadrr.services.uploadrr_events import supports_config, events_path
from emuwarez_uploadrr.web.app import _prepare_uploadrr_configs
from tests.test_uploadrr_events import CONTRATO, _crear_job, _esperar, _lanzar, _poner_ajustes, _terminal

DORADOS = Path(__file__).parent / "fixtures" / "config_uploadrr_por_subida"

# Un config de usuario con todo lo que toca el staging, comentarios incluidos.
BASE_COMPLETA = """\
# Config de prueba: los comentarios tienen que sobrevivir.
DEFAULT:
  tmdb: "CLAVE_TMDB_VIEJA"  # la de antes
  add_logo: true
  always_anon: true
  default_torrent_client: watch
  screens: 4

AUTO:
  keep_quiet: true
  delay: 0

SIGNATURES:
  use_global_sigs: default
  movie: "[img]https://i.ibb.co/5gt00Zv4/uploadrr-signature.webp[/img]"
  tv: "[img]https://i.ibb.co/5gt00Zv4/uploadrr-signature.webp[/img]"

SCREENS:
  img_hosts: [imgbox, ptpimg]
  API_KEYS: {'ptpimg': 'CLAVE_A_MANO'}
  per_episode: 2
  screen_count: 6

TRACKERS:
  default_trackers: EMU
  BLU:
    useAPI: true
    api_key: BLU_FALSA
  EMU:
    api_key: EMU_VIEJA
    anon: true
    qbit_tag: emu

TORRENT_CLIENTS:
  qbit: {'torrent_client': 'qbit', 'enable_search': True, 'qbit_url': 'http://127.0.0.1', 'qbit_port': '8080', 'qbit_tag': 'vieja', 'torrent_storage_dir': '/Users/example/torrents', 'content_layout': 'Original'} # un comentario
  watch: {'torrent_client': 'watch', 'watch_folder': '/tmp/watch'}
"""


def _ajustes(**valores) -> None:
    conn = connect()
    init_db(conn)
    hosts = valores.pop("hosts", None)
    if hosts is not None:
        set_config(conn, hosts[0], hosts[1])
    for clave, valor in valores.items():
        set_setting(conn, clave.replace("__", "."), valor)
    conn.commit()
    conn.close()


def _completo(uploadrr: Path) -> None:
    (uploadrr / "data" / "config.yaml").write_text(BASE_COMPLETA, encoding="utf-8")
    _ajustes(
        tmdb__api_key="TMDB_NUEVA", emu__api_key="EMU_NUEVA", emu__add_logo="false",
        qbit__url="http://qbit.local:8090", qbit__username="admin", qbit__password="pa:ss#1", qbit__tag="emuwarr",
        hosts=(["pixhost", "imgbb", "lensdump"], {"imgbb": "IMGBB_CLAVE", "lensdump": "LENS_CLAVE"}),
    )





def _qui_y_almacen(uploadrr: Path) -> None:
    # Solo el proxy de qui, una carpeta de torrents que sí existe (relativa a Uploadrr) y todas las capturas.
    (uploadrr / "torrents").mkdir()
    (uploadrr / "data" / "config.yaml").write_text(
        "DEFAULT:\n  tmdb: x\nTRACKERS:\n  BLU:\n    api_key: sin_useapi\nSCREENS:\n  per_episode: 3\n"
        "TORRENT_CLIENTS:\n  qbit: {'torrent_storage_dir': 'torrents', 'qui_proxy_url': 'http://vieja/proxy'}\n",
        encoding="utf-8")
    _ajustes(qbit__qui_proxy_url=" http://qui:7476/proxy/k ", emu__per_episode_screens="true",
             hosts=(["imgbox"], {}))


ESCENARIOS = {"completo": _completo, "qui_y_almacen": _qui_y_almacen}


def _uploadrr(tmp_path: Path, escenario: str) -> Path:
    uploadrr = tmp_path / "Uploadrr"
    (uploadrr / "data").mkdir(parents=True)
    ESCENARIOS[escenario](uploadrr)
    return uploadrr


@pytest.fixture
def sin_registro(monkeypatch):
    monkeypatch.setattr(ue, "append_upload_log", lambda *a, **k: None)


def _bytes_de(uploadrr: Path) -> dict[str, bytes]:
    return {f.name: f.read_bytes() for f in sorted((uploadrr / "data").iterdir()) if f.is_file()}





@pytest.mark.parametrize("escenario", ESCENARIOS)
def test_el_config_de_la_subida_es_el_dorado_y_el_del_usuario_no_se_toca(tmp_path, sin_registro, escenario):
    uploadrr = _uploadrr(tmp_path, escenario)
    antes = _bytes_de(uploadrr)
    ruta = ue.ruta_config(7)

    ue.preparar_config_de_la_subida(7, str(uploadrr), ruta)

    assert ruta == tmp_path / "config_uploadrr" / "7.yaml"
    if os.environ.get("REGENERAR_CONFIG_DORADA"):
        DORADOS.mkdir(exist_ok=True)
        (DORADOS / f"{escenario}.yaml").write_bytes(ruta.read_bytes())
    assert ruta.read_bytes() == (DORADOS / f"{escenario}.yaml").read_bytes()
    assert _bytes_de(uploadrr) == antes  # ni config.yaml ni .bak, que tampoco se crea


def test_las_claves_de_nobs_y_milnueve_van_en_su_bloque(tmp_path, sin_registro):
    """Fase B: la clave de cada tracker con clave, con `anon: false`; el bloque que ya tenía el usuario se reescribe.
    One whose key was removed in Configuración goes without it, whatever config.yaml says; one never set there is left."""
    import yaml

    uploadrr = _uploadrr(tmp_path, "completo")
    (uploadrr / "data" / "config.yaml").write_text(
        BASE_COMPLETA.replace("TORRENT_CLIENTS:", "  NOBS:\n    api_key: NOBS_VIEJA\n    anon: true\n\nTORRENT_CLIENTS:"),
        encoding="utf-8")
    _ajustes(nobs__api_key=" NOBS_NUEVA ", mnv__api_key="MNV_NUEVA", nobs__url="https://nobs.example")  # una URL guardada no se lee
    ruta = ue.ruta_config(8)

    ue.preparar_config_de_la_subida(8, str(uploadrr), ruta)

    trackers = yaml.safe_load(ruta.read_text(encoding="utf-8"))["TRACKERS"]
    assert trackers["NOBS"] == {"api_key": "NOBS_NUEVA", "anon": False}
    assert trackers["MNV"] == {"api_key": "MNV_NUEVA", "anon": False}
    assert trackers["EMU"]["api_key"] == "EMU_NUEVA"

    _ajustes(nobs__api_key="", mnv__api_key="   ")
    ue.preparar_config_de_la_subida(9, str(uploadrr), ue.ruta_config(9))
    trackers = yaml.safe_load(ue.ruta_config(9).read_text(encoding="utf-8"))["TRACKERS"]
    assert trackers["MNV"]["api_key"] == "" and trackers["NOBS"] == {"api_key": "", "anon": False}

    from emuwarez_uploadrr.database import connect, db_path
    with connect(db_path()) as conn:
        conn.execute("DELETE FROM settings WHERE key = 'nobs.api_key'")
    ue.preparar_config_de_la_subida(10, str(uploadrr), ue.ruta_config(10))
    trackers = yaml.safe_load(ue.ruta_config(10).read_text(encoding="utf-8"))["TRACKERS"]
    assert trackers["NOBS"] == {"api_key": "NOBS_VIEJA", "anon": True}


def test_a_withheld_trackers_odd_block_does_not_stop_the_others(tmp_path, sin_registro):
    uploadrr = _uploadrr(tmp_path, "completo")
    (uploadrr / "data" / "config.yaml").write_text(
        BASE_COMPLETA.replace("TORRENT_CLIENTS:", "  NOBS: {api_key: NOBS_VIEJA}\n\nTORRENT_CLIENTS:"), encoding="utf-8")
    _ajustes(nobs__api_key="")
    ue.preparar_config_de_la_subida(8, str(uploadrr), ue.ruta_config(8))
    assert ue.ruta_config(8).exists()


def test_a_paused_tracker_never_lends_its_key(tmp_path, sin_registro):
    """Paused while the upload waited its turn: it isn't launched. For an upload to another tracker the paused one's
    block goes without a key, not even the one config.yaml has of its own."""
    import yaml

    uploadrr = _uploadrr(tmp_path, "completo")
    (uploadrr / "data" / "config.yaml").write_text(
        BASE_COMPLETA.replace("TORRENT_CLIENTS:", "  NOBS:\n    api_key: NOBS_VIEJA\n    anon: true\n\nTORRENT_CLIENTS:"),
        encoding="utf-8")
    _ajustes(nobs__api_key="NOBS_NUEVA", nobs__paused="true")
    ue.preparar_config_de_la_subida(8, str(uploadrr), ue.ruta_config(8))
    texto = ue.ruta_config(8).read_text(encoding="utf-8")
    assert yaml.safe_load(texto)["TRACKERS"]["NOBS"] == {"api_key": "", "anon": False}
    assert "NOBS_NUEVA" not in texto and "NOBS_VIEJA" not in texto

    _ajustes(nobs__paused="", emu__paused="true")
    with pytest.raises(ue.ConfigNoPreparada, match="eMuwarez está en pausa"):
        ue.preparar_config_de_la_subida(9, str(uploadrr), ue.ruta_config(9))
    assert not ue.ruta_config(9).exists()


@pytest.mark.parametrize("solo_cliente", [False, True])   # a resend downloads the .torrent with the key
def test_an_upload_waiting_when_the_key_is_removed_is_not_launched(tmp_path, sin_registro, solo_cliente):
    """config.yaml still has a key of its own: without this, Uploadrr would use it."""
    uploadrr = _uploadrr(tmp_path, "completo")
    _ajustes(emu__api_key="")
    with pytest.raises(ue.ConfigNoPreparada, match="Falta la clave de API de eMuwarez"):
        ue.preparar_config_de_la_subida(9, str(uploadrr), ue.ruta_config(9), solo_cliente=solo_cliente)
    assert not ue.ruta_config(9).exists()


def test_cada_subida_tiene_el_suyo(tmp_path, sin_registro):
    uploadrr = _uploadrr(tmp_path, "completo")
    rutas = [ue.ruta_config(1), ue.ruta_config(2), ue.ruta_config("1-reenvio-abc")]
    for jid, ruta in zip((1, 2, 1), rutas):
        ue.preparar_config_de_la_subida(jid, str(uploadrr), ruta)
    assert len(set(rutas)) == 3 and rutas[2].name == "1-reenvio-abc.yaml"

    ue.borrar_config_de_la_subida(rutas[0])

    assert not rutas[0].exists()
    assert rutas[1].read_bytes() == rutas[2].read_bytes() == (DORADOS / "completo.yaml").read_bytes()


@pytest.mark.skipif(os.name == "nt", reason="permisos POSIX")
def test_nace_privado_y_no_sigue_un_enlace(tmp_path, sin_registro):
    uploadrr = _uploadrr(tmp_path, "completo")
    ruta = ue.ruta_config(7)
    ruta.parent.mkdir(mode=0o755)
    ruta.parent.chmod(0o755)
    ajeno = tmp_path / "ajeno.txt"
    ajeno.write_text("no me toques", encoding="utf-8")
    ruta.symlink_to(ajeno)  # el que dejó un intento anterior, o alguien

    ue.preparar_config_de_la_subida(7, str(uploadrr), ruta)

    assert ruta.parent.stat().st_mode & 0o777 == 0o700
    assert not ruta.is_symlink() and ruta.stat().st_mode & 0o777 == 0o600
    assert ajeno.read_text(encoding="utf-8") == "no me toques"


def test_sin_proveedores_de_imagenes_no_se_escribe(tmp_path, sin_registro):
    uploadrr = _uploadrr(tmp_path, "completo")
    _ajustes(hosts=([], {}))
    with pytest.raises(ue.ConfigNoPreparada, match="proveedor de imágenes"):
        ue.preparar_config_de_la_subida(7, str(uploadrr), ue.ruta_config(7))
    assert not ue.ruta_config(7).exists()


def test_sin_config_del_usuario_no_se_escribe_y_uploadrr_dira_sin_config(tmp_path, sin_registro):
    uploadrr = tmp_path / "Uploadrr"
    (uploadrr / "data").mkdir(parents=True)
    ue.preparar_config_de_la_subida(7, str(uploadrr), ue.ruta_config(7))
    assert not ue.ruta_config(7).exists()


def test_al_arrancar_se_barren_los_que_quedaron(tmp_path):
    assert ue.barrer_configs_de_subidas() == 0  # sin carpeta
    carpeta = tmp_path / "config_uploadrr"
    carpeta.mkdir()
    for nombre in ("3.yaml", "3-reenvio.yaml", "3-reenvio-abc.yaml"):
        (carpeta / nombre).write_text("TRACKERS:\n  EMU:\n    api_key: de-una-subida-muerta\n", encoding="utf-8")
    for nombre in ("3-trackers", "3-reenvio-trackers", "3-reenvio-abc-trackers"):  # the tracker files of each one, a folder
        (carpeta / nombre).mkdir()
        (carpeta / nombre / "EMU.json").write_bytes(b"{}")
    assert ue.barrer_configs_de_subidas() == 6
    (carpeta / "4.yaml").write_text("TRACKERS: {}\n", encoding="utf-8")
    (carpeta / "4-trackers").mkdir()
    eventos = tmp_path / "eventos_uploadrr"
    eventos.mkdir()
    (eventos / "3.jsonl").write_text("", encoding="utf-8")

    _prepare_uploadrr_configs()

    assert list(carpeta.iterdir()) == [] and (eventos / "3.jsonl").exists()


# ---------------------------------------------------------------------------
# El comando y el subproceso de verdad (tests/fixtures/fake_uploadrr_emu.py)
# ---------------------------------------------------------------------------

@pytest.fixture
def db_conn(isolated_db):
    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


def _contrato_sin_config(carpeta: Path) -> None:
    """El contrato de un Uploadrr anterior a `--config`."""
    texto = CONTRATO.read_text(encoding="utf-8").replace('  "config": true,\n', "")
    assert '"config"' not in texto
    (carpeta / "contrato_eventos.json").write_text(texto, encoding="utf-8")


@pytest.mark.parametrize(
    "contenido, admite",
    [(None, False), ('{"version": 1}', False), ('{"version": 1, "config": "si"}', False),
     ('{"version": 2, "config": true}', False), ("[1]", False), ('{"version": 1, "config": true}', True)],
)
def test_admite_config_solo_con_la_marca_del_contrato(tmp_path, contenido, admite):
    if contenido is not None:
        (tmp_path / "contrato_eventos.json").write_text(contenido, encoding="utf-8")
    assert supports_config(tmp_path) is admite


def test_el_comando_lleva_config_solo_si_uploadrr_lo_admite(db_conn, tmp_path, fake_uploadrr_emu_dir,
                                                             fake_uploadrr_python_path):
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = get_upload_job(_crear_job(db_conn, tmp_path), conn=db_conn)
    jid = job["id"]
    _contrato_sin_config(fake_uploadrr_emu_dir)
    viejo = build_uploadrr_execution_command(job, conn=db_conn)
    assert "--config" not in viejo["args"] and viejo["config"] is None

    (fake_uploadrr_emu_dir / "contrato_eventos.json").write_bytes(CONTRATO.read_bytes())
    nuevo = build_uploadrr_execution_command(job, conn=db_conn)
    tracker_files = ["--tracker-files", str(ue.tracker_files_path(jid))]  # las dos son globales: van al final
    assert viejo["args"][-2:] == tracker_files
    assert nuevo["args"] == viejo["args"][:-2] + ["--config", str(ue.ruta_config(jid))] + tracker_files
    assert nuevo["config"] == str(ue.ruta_config(jid))
    reenvio = build_uploadrr_execution_command(job, conn=db_conn, solo_cliente="4242")
    retry = build_uploadrr_execution_command(job, conn=db_conn, solo_cliente="4242")
    for key in ("config", "eventos", "tracker_files"):
        assert reenvio[key] != retry[key]
    assert reenvio["args"][-4:] == ["--config", reenvio["config"], "--tracker-files", reenvio["tracker_files"]]


def _copia_de_lo_leido(tmp_path, monkeypatch) -> Path:
    copia = tmp_path / "lo_que_leyo_uploadrr.json"
    monkeypatch.setenv("FAKE_UPLOADRR_CONFIG_COPIA", str(copia))
    return copia


def test_la_subida_lanza_con_su_config_y_lo_borra(db_conn, tmp_path, monkeypatch, fake_uploadrr_emu_dir,
                                                  fake_uploadrr_python_path):
    copia = _copia_de_lo_leido(tmp_path, monkeypatch)
    usuario = _bytes_de(fake_uploadrr_emu_dir)
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "completed"
    assert f"--config {ue.ruta_config(jid)}" in json.loads(job["safe_command_json"])["args_preview"]
    leido = json.loads(copia.read_text(encoding="utf-8"))
    if os.name != "nt":
        assert (leido["modo"], leido["modo_carpeta"]) == (0o600, 0o700)
    assert not ue.ruta_config(jid).exists() and not events_path(jid).exists()
    assert _bytes_de(fake_uploadrr_emu_dir) == usuario
    # Lo que leyó es lo que prepara preparar_config_de_la_subida con estos ajustes.
    esperado = tmp_path / "esperado.yaml"
    ue.preparar_config_de_la_subida(jid, str(fake_uploadrr_emu_dir), esperado)
    assert leido["contenido"] == esperado.read_text(encoding="utf-8")


@pytest.mark.parametrize("guion", [[{"exit": 1}], [{"kill": 9}]], ids=["falla", "muere"])
def test_se_borra_tambien_si_uploadrr_falla_o_lo_matan(db_conn, tmp_path, monkeypatch, fake_uploadrr_emu_dir,
                                                       fake_uploadrr_python_path, guion_uploadrr, guion):
    if os.name == "nt" and guion[0].get("kill"):
        pytest.skip("señales POSIX")
    copia = _copia_de_lo_leido(tmp_path, monkeypatch)
    guion_uploadrr(guion)
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "failed" and copia.exists()  # lo tuvo mientras corría
    assert not ue.ruta_config(jid).exists() and not ue.tracker_files_path(jid).exists()


def test_con_un_uploadrr_que_no_lo_admite_la_subida_falla_sin_lanzarlo(db_conn, tmp_path, monkeypatch,
                                                                       fake_uploadrr_emu_dir,
                                                                       fake_uploadrr_python_path):
    copia = _copia_de_lo_leido(tmp_path, monkeypatch)
    usuario = _bytes_de(fake_uploadrr_emu_dir)
    _contrato_sin_config(fake_uploadrr_emu_dir)
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, contrato=False)
    # No hay proceso, así que no hay línea «Proceso …» que esperar (lo que espera _terminal).
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["status"] == "failed"), "la subida no falló"
    job = get_upload_job(jid, conn=db_conn)

    assert job["error_message"] == str(ue.sin_config_por_subida(str(fake_uploadrr_emu_dir)))
    assert "es anterior a esta versión de eMuwarr" in job["error_message"]
    assert not copia.exists()  # Uploadrr no llegó a ejecutarse
    assert _bytes_de(fake_uploadrr_emu_dir) == usuario  # config.yaml intacto y sin .bak
    assert "config.yaml.bak" not in usuario and not (tmp_path / "config_uploadrr").exists()


# ---------------------------------------------------------------------------
# --tracker-files: each upload takes to Uploadrr the tracker files the app read when it started
# ---------------------------------------------------------------------------

def _what_uploadrr_got(tmp_path, monkeypatch) -> Path:
    copy = tmp_path / "tracker_files_uploadrr_got.json"
    monkeypatch.setenv("FAKE_UPLOADRR_TRACKER_FILES_COPY", str(copy))
    return copy


def test_the_upload_takes_the_tracker_files_the_app_read_and_deletes_them(
        db_conn, tmp_path, monkeypatch, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    """Whatever the checkout has in its own data/trackers (here another EMU.json, and no other file): Uploadrr is told
    to read this upload's folder, with every file as the app read it."""
    from emuwarez_uploadrr.services import trackers
    copy = _what_uploadrr_got(tmp_path, monkeypatch)
    its_own = fake_uploadrr_emu_dir / "data" / "trackers"
    its_own.mkdir()
    (its_own / "EMU.json").write_bytes(trackers.file_as_read(trackers.EMU).replace(b'"id": 1,', b'"id": 11,', 1))
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "completed"
    folder = ue.tracker_files_path(jid)
    assert folder == tmp_path / "config_uploadrr" / f"{jid}-trackers"
    assert f"--tracker-files {folder}" in json.loads(job["safe_command_json"])["args_preview"]
    got = json.loads(copy.read_text(encoding="utf-8"))
    assert got["folder"] == str(folder)
    assert {name: bytes.fromhex(f["content"]) for name, f in got["files"].items()} == trackers.files_as_read()
    assert "NOBS.json" in got["files"]  # every tracker's, not only the upload's: a --base-desde source is another one
    if os.name != "nt":
        assert got["mode"] == 0o700 and {f["mode"] for f in got["files"].values()} == {0o600}
    assert not folder.exists() and list((tmp_path / "config_uploadrr").iterdir()) == []


def test_the_files_are_the_ones_the_app_read_not_the_ones_on_disk_now(fake_uploadrr_emu_dir, monkeypatch):
    """The app keeps the rules of the file it read when it started; a file edited since is not what it checked with."""
    from emuwarez_uploadrr.services import trackers
    on_disk = (trackers.definitions_dir() / "EMU.json").read_bytes()
    monkeypatch.setitem(trackers._FILES, "EMU.json", on_disk + b"\n")
    folder = ue.tracker_files_path("7-reenvio-abc")
    assert folder.name == "7-reenvio-abc-trackers"

    ue.prepare_tracker_files(str(fake_uploadrr_emu_dir), folder)

    assert (folder / "EMU.json").read_bytes() == on_disk + b"\n"
    assert {f.name: f.read_bytes() for f in folder.iterdir()} == trackers.files_as_read()
    ue.delete_tracker_files(folder)
    assert not folder.exists()
    ue.delete_tracker_files(folder)  # nothing to delete is not an error
    ue.delete_tracker_files(None)


@pytest.mark.skipif(os.name == "nt", reason="POSIX links and modes")
@pytest.mark.parametrize("leftover", ["folder", "link", "file"])
def test_what_an_earlier_attempt_left_is_replaced_and_a_link_is_not_followed(tmp_path, fake_uploadrr_emu_dir, leftover):
    from emuwarez_uploadrr.services import trackers
    folder = ue.tracker_files_path(7)
    folder.parent.mkdir(mode=0o755)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "EMU.json").write_bytes(b"{}")
    if leftover == "folder":
        folder.mkdir(mode=0o777)
        (folder / "EMU.json").write_bytes(b"{}")
        (folder / "OLD.json").write_bytes(b"{}")
    elif leftover == "link":
        folder.symlink_to(elsewhere, target_is_directory=True)
    else:
        folder.write_bytes(b"")

    ue.prepare_tracker_files(str(fake_uploadrr_emu_dir), folder)

    assert folder.is_dir() and not folder.is_symlink()
    assert {f.name: f.read_bytes() for f in folder.iterdir()} == trackers.files_as_read()
    assert (folder.stat().st_mode & 0o777, folder.parent.stat().st_mode & 0o777) == (0o700, 0o700)
    assert {f.stat().st_mode & 0o777 for f in folder.iterdir()} == {0o600}
    assert (elsewhere / "EMU.json").read_bytes() == b"{}" and [f.name for f in elsewhere.iterdir()] == ["EMU.json"]


def test_files_that_cannot_be_written_stop_the_upload_and_leave_nothing(fake_uploadrr_emu_dir, monkeypatch):
    real_open = os.open

    def full_disk(path, flags, mode=0o777, **kw):
        if str(path).endswith("NOBS.json"):
            raise OSError(28, "No space left on device")
        return real_open(path, flags, mode, **kw)

    monkeypatch.setattr(os, "open", full_disk)
    folder = ue.tracker_files_path(7)
    with pytest.raises(ue.ConfigNoPreparada) as refused:
        ue.prepare_tracker_files(str(fake_uploadrr_emu_dir), folder)
    assert str(refused.value) == ("No se pudieron preparar los ficheros de tracker de la subida ([Errno 28] No space "
                                  "left on device). No se lanza: Uploadrr no tendría los que leyó eMuwarr.")
    assert not folder.exists()


_ANOTHER_VERSION = ("El Uploadrr de {path} no es de esta versión de eMuwarr: no trata los ficheros de tracker "
                    "(data/trackers) como ella. No se lanza: actualízalo o deja la ruta de Uploadrr que trae la imagen.")


@pytest.mark.parametrize("reader", [None, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, "10", True, 10.0], ids=repr)
def test_an_uploadrr_that_reads_tracker_files_another_way_gets_no_folder_and_is_not_launched(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, reader):
    """The files mean nothing to an Uploadrr that does something else with them: one from before each tracker's class
    came from its file (no `tracker_files` in its contract) kept the rules in its own code, the next one (1) read its
    own data/trackers whatever it was told, and a later one may read keys this app doesn't write. The contract says
    which reader it is; only this app's gets the flag, and without the flag nothing is launched."""
    from emuwarez_uploadrr.services import uploadrr_events
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = get_upload_job(_crear_job(db_conn, tmp_path), conn=db_conn)
    assert uploadrr_events.reads_tracker_files(fake_uploadrr_emu_dir)
    cmd = build_uploadrr_execution_command(job, conn=db_conn)
    assert cmd["tracker_files"] == str(ue.tracker_files_path(job["id"]))
    assert cmd["args"][-2:] == ["--tracker-files", cmd["tracker_files"]]

    contract = json.loads(CONTRATO.read_text(encoding="utf-8"))
    assert contract.pop("tracker_files") == uploadrr_events.TRACKER_FILES_READER == 10
    if reader is not None:
        contract["tracker_files"] = reader
    (fake_uploadrr_emu_dir / "contrato_eventos.json").write_text(json.dumps(contract), encoding="utf-8")

    assert not uploadrr_events.reads_tracker_files(fake_uploadrr_emu_dir)
    cmd = build_uploadrr_execution_command(job, conn=db_conn)
    assert cmd["tracker_files"] is None and "--tracker-files" not in cmd["args"] and "--config" in cmd["args"]
    # Nor with the folder of a command built before the checkout changed (a job that waited for its turn).
    for folder in (cmd["tracker_files"], ue.tracker_files_path(job["id"])):
        with pytest.raises(ue.ConfigNoPreparada) as refused:
            ue.prepare_tracker_files(str(fake_uploadrr_emu_dir), folder)
        assert str(refused.value) == _ANOTHER_VERSION.format(path=fake_uploadrr_emu_dir)
    assert not (tmp_path / "config_uploadrr").exists()


def test_an_uploadrr_of_another_version_fails_the_upload_without_launching_it(
        db_conn, tmp_path, monkeypatch, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    copy, got = _copia_de_lo_leido(tmp_path, monkeypatch), _what_uploadrr_got(tmp_path, monkeypatch)
    older = tmp_path / "contrato_eventos.json"  # --config and events, but it reads its own data/trackers
    older.write_text(CONTRATO.read_text(encoding="utf-8").replace('  "tracker_files": 10,\n', '  "tracker_files": 1,\n'),
                     encoding="utf-8")
    assert json.loads(older.read_text(encoding="utf-8"))["tracker_files"] == 1
    monkeypatch.setattr("tests.test_uploadrr_events.CONTRATO", older)
    before = _bytes_de(fake_uploadrr_emu_dir)
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["status"] == "failed"), "the upload did not fail"
    job = get_upload_job(jid, conn=db_conn)

    assert job["error_message"] == _ANOTHER_VERSION.format(path=fake_uploadrr_emu_dir)
    assert not copy.exists() and not got.exists()  # Uploadrr never ran
    assert _bytes_de(fake_uploadrr_emu_dir) == before and not (tmp_path / "config_uploadrr").exists()


# ---------------------------------------------------------------------------
# migrar_config_bak: el config.yaml.bak de las versiones anteriores pasa a ser config.yaml
# ---------------------------------------------------------------------------

solo_con_enlaces = pytest.mark.skipif(os.name == "nt", reason="enlaces simbólicos POSIX")


def _uploadrr_en_ajustes(carpeta: Path) -> None:
    conn = connect()
    init_db(conn)
    set_setting(conn, "uploadrr.path", str(carpeta))
    conn.commit()
    conn.close()


def test_migrar_sin_bak_no_cambia_nada(tmp_path):
    uploadrr = _uploadrr(tmp_path, "completo")
    _uploadrr_en_ajustes(uploadrr)
    antes = _bytes_de(uploadrr)

    assert ue.migrar_config_bak() is False
    assert _bytes_de(uploadrr) == antes


def test_migrar_con_un_bak_distinto_lo_pone_en_config_y_lo_aparta(tmp_path):
    uploadrr = _uploadrr(tmp_path, "completo")
    _uploadrr_en_ajustes(uploadrr)
    data = uploadrr / "data"
    (data / "config.yaml").write_text("DEFAULT:\n  tmdb: CLAVE_STAGEADA\n", encoding="utf-8")
    (data / "config.yaml.bak").write_bytes(b"DEFAULT:\n  tmdb: ''\n  add_logo: false\n")

    assert ue.migrar_config_bak() is True

    assert (data / "config.yaml").read_bytes() == b"DEFAULT:\n  tmdb: ''\n  add_logo: false\n"
    assert (data / "config.yaml.migrado").read_bytes() == (data / "config.yaml").read_bytes()
    assert not (data / "config.yaml.bak").exists()
    assert ue.migrar_config_bak() is False  # una sola vez


@pytest.mark.parametrize("donde", ["al escribir", "al sustituir"])
def test_migrar_si_falla_a_medias_no_deja_el_config_cortado(tmp_path, monkeypatch, donde):
    """Se escribe aparte y se renombra: un fallo (disco lleno) a media escritura o al sustituir deja config.yaml y
    el .bak como estaban."""
    from emuwarez_uploadrr.services.upload_execution import config as cfg

    uploadrr = _uploadrr(tmp_path, "completo")
    _uploadrr_en_ajustes(uploadrr)
    data = uploadrr / "data"
    antes, bak = b"DEFAULT:\n  tmdb: CLAVE_STAGEADA\n", b"DEFAULT:\n  tmdb: ''\n  add_logo: false\n"
    (data / "config.yaml").write_bytes(antes)
    (data / "config.yaml.bak").write_bytes(bak)
    fdopen = cfg.os.fdopen

    class EscribeLaMitad:
        def __init__(self, fd, modo):
            self.fichero = fdopen(fd, modo)

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.fichero.close()

        def write(self, datos):
            self.fichero.write(datos[: len(datos) // 2])
            raise OSError(28, "No space left on device")

    def disco_lleno(*_a):
        raise OSError(28, "No space left on device")

    if donde == "al escribir":
        monkeypatch.setattr(cfg.os, "fdopen", EscribeLaMitad)
    else:
        monkeypatch.setattr(cfg.os, "replace", disco_lleno)
    with pytest.raises(OSError):
        ue.migrar_config_bak()

    assert (data / "config.yaml").read_bytes() == antes and (data / "config.yaml.bak").read_bytes() == bak
    assert sorted(f.name for f in data.iterdir()) == ["config.yaml", "config.yaml.bak"]  # sin el temporal


def test_migrar_con_un_bak_igual_solo_lo_renombra(tmp_path):
    uploadrr = _uploadrr(tmp_path, "completo")
    _uploadrr_en_ajustes(uploadrr)
    data = uploadrr / "data"
    (data / "config.yaml.bak").write_bytes((data / "config.yaml").read_bytes())
    antes = (data / "config.yaml").read_bytes()

    assert ue.migrar_config_bak() is True

    assert (data / "config.yaml").read_bytes() == antes
    assert (data / "config.yaml.migrado").read_bytes() == antes
    assert not (data / "config.yaml.bak").exists()


def test_migrar_sin_config_yaml_crea_el_config_desde_el_bak(tmp_path):
    uploadrr = tmp_path / "Uploadrr"
    (uploadrr / "data").mkdir(parents=True)
    _uploadrr_en_ajustes(uploadrr)
    (uploadrr / "data" / "config.yaml.bak").write_bytes(b"DEFAULT:\n  tmdb: ''\n")

    assert ue.migrar_config_bak() is True
    assert (uploadrr / "data" / "config.yaml").read_bytes() == b"DEFAULT:\n  tmdb: ''\n"


@solo_con_enlaces
def test_migrar_en_la_imagen_busca_el_bak_junto_al_destino_del_enlace(tmp_path):
    """Como la imagen: data/config.yaml es un enlace a /config/Uploadrr, y el .bak vive junto a su destino."""
    estado = tmp_path / "estado"
    estado.mkdir()
    data = tmp_path / "Uploadrr" / "data"
    data.mkdir(parents=True)
    (estado / "config.yaml").write_bytes(b"DEFAULT:\n  tmdb: CLAVE_STAGEADA\n")
    (estado / "config.yaml.bak").write_bytes(b"DEFAULT:\n  tmdb: ''\n")
    (data / "config.yaml").symlink_to(estado / "config.yaml")
    _uploadrr_en_ajustes(tmp_path / "Uploadrr")

    assert ue.migrar_config_bak() is True

    assert (data / "config.yaml").is_symlink()
    assert (estado / "config.yaml").read_bytes() == b"DEFAULT:\n  tmdb: ''\n"
    assert (estado / "config.yaml.migrado").read_bytes() == b"DEFAULT:\n  tmdb: ''\n"
    assert sorted(f.name for f in estado.iterdir()) == ["config.yaml", "config.yaml.migrado"]
    assert [f.name for f in data.iterdir()] == ["config.yaml"]


def test_al_arrancar_se_migra_el_bak_y_se_barren_los_config(tmp_path):
    uploadrr = _uploadrr(tmp_path, "completo")
    _uploadrr_en_ajustes(uploadrr)
    data = uploadrr / "data"
    (data / "config.yaml.bak").write_bytes(b"DEFAULT:\n  tmdb: ''\n")
    carpeta = tmp_path / "config_uploadrr"
    carpeta.mkdir()
    (carpeta / "3.yaml").write_text("TRACKERS:\n  EMU:\n    api_key: de-una-subida-muerta\n", encoding="utf-8")

    _prepare_uploadrr_configs()

    assert (data / "config.yaml").read_bytes() == b"DEFAULT:\n  tmdb: ''\n"
    assert (data / "config.yaml.migrado").exists() and not (data / "config.yaml.bak").exists()
    assert list(carpeta.iterdir()) == []


