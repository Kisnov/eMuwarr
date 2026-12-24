"""«Subir también a…» (services/also_upload.py): lo que ya está en un tracker, a otro con el mismo fichero (de eMuwarez
a N.O.B.S o Milnueve, o al revés).

La subida nueva reutiliza la preparación de la de origen (`copia_de_job_id`) y, si su `tmp/<nombre>` ya no tiene el
BASE.torrent, lanza Uploadrr con `--base-desde <TK>:<id>` para hacerlo con el torrent del otro tracker: mismas piezas.
Antes de encolar se mira que qBittorrent tiene entero el torrent de origen con ese fichero como contenido.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from emuwarez_uploadrr.services import seeding_qbit, also_upload as st
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command
from tests.test_subida_por_tracker import (  # noqa: F401 (fixtures)
    _biblioteca_en_tmp, _clave, _fila, _logs, _peli, _subida_a_emu_hecha, _trabajo, db_conn, pipeline,
)

# pytest busca las fixtures por nombre en este módulo; nombrarlas aquí las da por usadas (sin esto, cada test que las
# recibe es un F811 de ruff).
_FIXTURES_COMPARTIDAS = (db_conn, pipeline)


@pytest.fixture(autouse=True)
def _pistas_con_idioma(monkeypatch):
    """Los MKV de estos tests son de mentira: para mkvmerge, una pista de audio en castellano."""
    from emuwarez_uploadrr.services import mkv_remux
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": True, "path": "mkvmerge"})
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "spa"}}]}})


@pytest.fixture
def sin_hilos(monkeypatch):
    """Los trabajos se crean pero no arrancan: aquí solo importa qué se encola."""
    monkeypatch.setattr(uq, "_lanzar_trabajo", lambda job_id: None)


def _qbit(monkeypatch, conn, torrents):
    """qBittorrent configurado y con esta lista (ya resumida, como la deja seeding_qbit._resumir)."""
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(conn, "qbit.url", "http://qbit.local:8080")
    conn.commit()
    lista = [{"hash": "h", "name": "", "save_path": "", "tags": "", "ratio": 0.0, "uploaded": 0,
              "num_complete": None, "num_incomplete": None, **t} for t in torrents]
    monkeypatch.setattr(seeding_qbit, "_torrents", lambda *a, **k: (lista, "", time.time()))


def _entero(ruta):
    return {"content_path": str(ruta), "state": "stalledUP", "progress": 1.0}


def _emu_completada(conn, tmp_path, nombre="Peli.mkv", **extra):
    """Una subida a eMuwarez (u otro `tracker=`) completada (id 42 allí) con su fichero en la carpeta de subidas."""
    ruta = tmp_path / nombre
    ruta.write_bytes(b"x")
    iid = _peli(conn, str(tmp_path / f"orig-{nombre}"))
    datos = {"status": "completed", "stage": "completed", "torrent_subido": 1, "prepared_path": str(ruta),
             "result_torrent_id": "42", **extra}
    return iid, _trabajo(conn, iid, **datos), ruta


# ---------------------------------------------------------------------------
# El argv: --base-desde solo cuando no queda un BASE.torrent reutilizable
# ---------------------------------------------------------------------------

def test_argv_carries_base_from_and_resume():
    argv = build_uploadrr_emu_command(python_path="python3", uploadrr_script_path="/u/upload.py",
                                      prepared_path="/data/Peli.mkv", torrent_name="Peli", category="movie",
                                      tracker="NOBS", base_desde="EMU:42")
    assert argv[argv.index("--base-desde") + 1] == "EMU:42" and "--resume" in argv
    # «Reenviar a qBittorrent» no sube nada: ahí no pinta.
    solo = build_uploadrr_emu_command(python_path="python3", uploadrr_script_path="/u/upload.py",
                                      prepared_path="/data/Peli.mkv", torrent_name="Peli", category="movie",
                                      tracker="NOBS", base_desde="EMU:42", solo_cliente="7")
    assert "--base-desde" not in solo


def _comando(conn, job_id):
    from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command, get_upload_job
    job = get_upload_job(job_id, conn=conn)
    job["uploadrr_command_json"] = json.dumps({"runtime_type": "uploadrr_emu", "category": "movie", "title": "Peli"})
    return build_uploadrr_execution_command(job, conn=conn)["args"]


def test_base_from_only_when_base_torrent_is_gone(db_conn, tmp_path):
    from emuwarez_uploadrr.services.settings import set_setting
    uploadrr = tmp_path / "Uploadrr"
    uploadrr.mkdir()
    set_setting(db_conn, "uploadrr.path", str(uploadrr))
    db_conn.commit()
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(ruta), reanuda_uploadrr=1)

    args = _comando(db_conn, nobs)
    assert args[args.index("--base-desde") + 1] == "EMU:42" and "--resume" in args

    base = uploadrr / "tmp" / "Peli.mkv" / "BASE.torrent"
    base.parent.mkdir(parents=True)
    base.write_bytes(b"d4:infod4:name1:xee")
    meta = base.parent / "meta.json"
    meta.write_text(json.dumps({"pasos_hechos": ["screens", "torrent"]}), encoding="utf-8")
    assert "--base-desde" not in _comando(db_conn, nobs)  # el de eMuwarez sigue ahí: --resume lo reutiliza

    base.unlink()
    db_conn.execute("UPDATE upload_jobs SET reanuda_uploadrr = 0 WHERE id = ?", (nobs,))
    db_conn.commit()
    assert "--base-desde" not in _comando(db_conn, nobs)  # sin reutilizar la preparación no hay de dónde


@pytest.mark.parametrize("meta", [
    {"pasos_hechos": ["screens"]},  # escrito pero sin marcar: un --base-desde cortado antes de marcar `torrent`
    None,                           # sin meta.json
    "no es json",
])
def test_base_from_also_with_a_base_torrent_without_the_tag(db_conn, tmp_path, meta):
    """Uploadrr no reutiliza un BASE.torrent sin el paso `torrent` en su meta.json: lo borra y, sin --base-desde,
    lo volvería a hashear (otras piezas que las del torrent de eMuwarez)."""
    from emuwarez_uploadrr.services.settings import set_setting
    uploadrr = tmp_path / "Uploadrr"
    base = uploadrr / "tmp" / "Peli.mkv" / "BASE.torrent"
    base.parent.mkdir(parents=True)
    base.write_bytes(b"d4:infod4:name1:xee")
    if meta is not None:
        (base.parent / "meta.json").write_text(meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8")
    set_setting(db_conn, "uploadrr.path", str(uploadrr))
    db_conn.commit()
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(ruta), reanuda_uploadrr=1)

    args = _comando(db_conn, nobs)
    assert args[args.index("--base-desde") + 1] == "EMU:42"


def test_without_completed_upload_with_id_there_is_no_base_from(db_conn, tmp_path):
    iid, emu, ruta = _emu_completada(db_conn, tmp_path, result_torrent_id=None)
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(ruta), reanuda_uploadrr=1)
    assert "--base-desde" not in _comando(db_conn, nobs)


def test_base_from_with_nobs_torrent_to_upload_to_emuwarez(db_conn, tmp_path):
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(db_conn, "uploadrr.path", str(tmp_path / "Uploadrr"))
    db_conn.commit()
    iid, _nobs, ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    emu = _trabajo(db_conn, iid, tracker="emu", prepared_path=str(ruta), reanuda_uploadrr=1)
    args = _comando(db_conn, emu)
    assert args[args.index("-tk") + 1] == "EMU" and args[args.index("--base-desde") + 1] == "NOBS:42"


def test_base_from_with_chosen_uploads_torrent(db_conn, tmp_path):
    """Con el mismo fichero en eMuwarez y N.O.B.S, las piezas salen de la que se eligió en «Subir también a…»."""
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(db_conn, "uploadrr.path", str(tmp_path / "Uploadrr"))
    db_conn.commit()
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    nobs = _trabajo(db_conn, iid, tracker="nobs", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    mnv = _trabajo(db_conn, iid, tracker="mnv", prepared_path=str(ruta), reanuda_uploadrr=1, copia_de_job_id=nobs)
    args = _comando(db_conn, mnv)
    assert args[args.index("--base-desde") + 1] == "NOBS:7"


def _uploadrr_con_varias_fuentes(conn, tmp_path):
    """An Uploadrr checkout whose contract takes several `--base-desde`, QBIT:<hash> among them (the image's)."""
    from pathlib import Path

    from emuwarez_uploadrr.services.settings import set_setting
    uploadrr = tmp_path / "Uploadrr"
    uploadrr.mkdir(exist_ok=True)
    contrato = Path(__file__).resolve().parents[1] / "uploadrr" / "contrato_eventos.json"
    (uploadrr / "contrato_eventos.json").write_text(contrato.read_text(encoding="utf-8"), encoding="utf-8")
    set_setting(conn, "uploadrr.path", str(uploadrr))
    conn.commit()
    return uploadrr


def _fuentes(args):
    return [args[i + 1] for i, a in enumerate(args) if a == "--base-desde"]


HASH_EMU = "a" * 40
HASH_NOBS = "B" * 40


def test_base_from_takes_the_torrent_from_qbittorrent_first_then_every_tracker(db_conn, tmp_path, monkeypatch):
    """eMuwarez down must not stop an upload to another tracker: qBittorrent already seeds that file (its torrents
    have the pieces), and every other tracker that has it is a fallback, not only the copy's source."""
    _uploadrr_con_varias_fuentes(db_conn, tmp_path)
    iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    mnv = _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    _qbit(monkeypatch, db_conn, [
        {**_entero(ruta), "hash": HASH_EMU},
        {**_entero(ruta), "hash": HASH_NOBS, "state": "pausedUP"},
        {**_entero(ruta), "hash": "c" * 40, "progress": 0.5, "state": "downloading"},  # not whole: no
        {**_entero(tmp_path / "Otra.mkv"), "hash": "d" * 40},                         # another file: no
    ])
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(ruta), reanuda_uploadrr=1, copia_de_job_id=emu)

    args = _comando(db_conn, nobs)

    assert _fuentes(args) == [f"QBIT:{HASH_EMU}", f"QBIT:{HASH_NOBS.lower()}", "EMU:42", "MNV:7"]
    assert "--resume" in args
    # The copy's source goes first among the trackers, as before.
    db_conn.execute("UPDATE upload_jobs SET copia_de_job_id = ? WHERE id = ?", (mnv, nobs))
    db_conn.commit()
    assert _fuentes(_comando(db_conn, nobs))[2:] == ["MNV:7", "EMU:42"]


def test_base_from_without_qbittorrent_still_lists_every_tracker(db_conn, tmp_path, monkeypatch):
    _uploadrr_con_varias_fuentes(db_conn, tmp_path)
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(ruta), reanuda_uploadrr=1)
    assert _fuentes(_comando(db_conn, nobs)) == ["EMU:42", "MNV:7"]  # qBittorrent not configured

    def caido(*_a, **_k):
        raise RuntimeError("qBittorrent down")
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(db_conn, "qbit.url", "http://qbit.local:8080")
    db_conn.commit()
    monkeypatch.setattr(seeding_qbit, "_torrents", caido)
    assert _fuentes(_comando(db_conn, nobs)) == ["EMU:42", "MNV:7"]


@pytest.mark.parametrize("withheld", ["paused", "key removed"])
def test_a_withheld_tracker_is_not_a_source_and_alone_it_stops_the_upload(db_conn, tmp_path, monkeypatch, withheld):
    """Without any source Uploadrr would hash the file again, into other pieces: the upload stops and says why."""
    from emuwarez_uploadrr.services import trackers
    from emuwarez_uploadrr.services.settings import set_paused, set_setting
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    from emuwarez_uploadrr.services.upload_execution.consultas import base_only_in_withheld
    uploadrr = _uploadrr_con_varias_fuentes(db_conn, tmp_path)
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    mnv = _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    nobs = _trabajo(db_conn, iid, tracker="nobs", status="ready", prepared_path=str(ruta), reanuda_uploadrr=1)
    for tracker in ("emu", "nobs", "mnv"):
        set_setting(db_conn, f"{tracker}.api_key", f"clave-{tracker}")
    if withheld == "paused":
        set_paused(db_conn, trackers.EMU, True)
    else:
        set_setting(db_conn, "emu.api_key", "")
    db_conn.commit()

    def reason():
        return base_only_in_withheld(get_upload_job(nobs, conn=db_conn), db_conn, str(uploadrr))

    assert _fuentes(_comando(db_conn, nobs)) == ["MNV:7"] and reason() is None
    db_conn.execute("DELETE FROM upload_jobs WHERE id = ?", (mnv,))
    db_conn.commit()
    assert _fuentes(_comando(db_conn, nobs)) == [] and "eMuwarez, en pausa" in reason()
    from emuwarez_uploadrr.services.upload_execution import validate_upload_job_start
    assert reason() in validate_upload_job_start(nobs, conn=db_conn)["errors"]
    # qBittorrent has it whole: no tracker needed.
    _qbit(monkeypatch, db_conn, [{**_entero(ruta), "hash": HASH_EMU}])
    assert _fuentes(_comando(db_conn, nobs)) == [f"QBIT:{HASH_EMU}"] and reason() is None


@pytest.mark.parametrize("resumed", [True, False])
def test_the_sources_are_those_of_the_launch_not_of_the_wait(db_conn, tmp_path, monkeypatch, resumed):
    """eMuwarez is paused while the upload waits its turn: it takes Milnueve's torrent if that one was resumed
    meanwhile, and isn't launched if not (without a source Uploadrr would hash the file again)."""
    from emuwarez_uploadrr.services import trackers
    from emuwarez_uploadrr.services.settings import set_paused, set_setting
    from emuwarez_uploadrr.services.upload_execution import ejecucion, get_upload_job
    _uploadrr_con_varias_fuentes(db_conn, tmp_path)
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    nobs = _trabajo(db_conn, iid, tracker="nobs", status="ready", prepared_path=str(ruta), reanuda_uploadrr=1)
    for tracker in ("emu", "nobs", "mnv"):
        set_setting(db_conn, f"{tracker}.api_key", f"clave-{tracker}")
    mnv = trackers.TRACKERS["mnv"]
    set_paused(db_conn, mnv, True)
    db_conn.commit()
    command = ejecucion.build_uploadrr_execution_command(get_upload_job(nobs, conn=db_conn), db_conn)
    assert _fuentes(command["args"]) == ["EMU:42"]
    launched = []

    def launch(_job_id, argv, _cwd):
        launched.append(argv)
        raise RuntimeError("enough")

    monkeypatch.setattr(ejecucion, "_lanzar_uploadrr", launch)
    monkeypatch.setattr(ejecucion, "prepare_tracker_files", lambda *_a: None)
    monkeypatch.setattr(ejecucion, "preparar_config_de_la_subida", lambda *_a: None)
    set_paused(db_conn, trackers.EMU, True)
    set_paused(db_conn, mnv, not resumed)
    db_conn.commit()

    ejecucion._run_uploadrr_subprocess(nobs, {**command, "config": str(tmp_path / "c.yaml")}, [])

    if resumed:
        [argv] = launched
        assert _fuentes(argv) == ["MNV:7"] and argv.count("--resume") == 1
        assert [a for a in argv[1:] if a != "MNV:7"] == [a for a in command["args"] if a != "EMU:42"]
    else:
        job = get_upload_job(nobs, conn=db_conn)
        assert not launched and job["status"] == "failed" and "en pausa" in job["error_message"]


def test_a_closed_tracker_is_not_a_source_and_does_not_stop_the_upload(db_conn, tmp_path, monkeypatch):
    """Nobody can resume it: the file is hashed again, unless qBittorrent still has that torrent."""
    from emuwarez_uploadrr.services import trackers
    from emuwarez_uploadrr.services.settings import set_setting
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    from emuwarez_uploadrr.services.upload_execution.consultas import base_only_in_withheld
    uploadrr = _uploadrr_con_varias_fuentes(db_conn, tmp_path)
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    nobs = _trabajo(db_conn, iid, tracker="nobs", status="ready", prepared_path=str(ruta), reanuda_uploadrr=1)
    for tracker in ("emu", "nobs"):
        set_setting(db_conn, f"{tracker}.api_key", f"clave-{tracker}")
    db_conn.commit()
    assert _fuentes(_comando(db_conn, nobs)) == ["EMU:42"]
    object.__setattr__(trackers.EMU, "closed", True)
    try:
        assert _fuentes(_comando(db_conn, nobs)) == []
        assert base_only_in_withheld(get_upload_job(nobs, conn=db_conn), db_conn, str(uploadrr)) is None
        _qbit(monkeypatch, db_conn, [{**_entero(ruta), "hash": HASH_EMU}])
        assert _fuentes(_comando(db_conn, nobs)) == [f"QBIT:{HASH_EMU}"]
    finally:
        object.__setattr__(trackers.EMU, "closed", False)


def test_old_uploadrr_gets_a_single_tracker_source(db_conn, tmp_path, monkeypatch):
    """A checkout without `base_desde_varias` takes one TRACKER:ID (a second one, or QBIT:, would fail its argv)."""
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(db_conn, "uploadrr.path", str(tmp_path / "Uploadrr"))
    db_conn.commit()
    iid, _emu, ruta = _emu_completada(db_conn, tmp_path)
    _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    _qbit(monkeypatch, db_conn, [{**_entero(ruta), "hash": HASH_EMU}])
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(ruta), reanuda_uploadrr=1)
    assert _fuentes(_comando(db_conn, nobs)) == ["EMU:42"]


def test_argv_repeats_base_from_for_each_source():
    argv = build_uploadrr_emu_command(python_path="python3", uploadrr_script_path="/u/upload.py",
                                      prepared_path="/data/Peli.mkv", torrent_name="Peli", category="movie",
                                      tracker="NOBS", base_desde=[f"QBIT:{HASH_EMU}", "EMU:42", "MNV:7"])
    assert _fuentes(argv) == [f"QBIT:{HASH_EMU}", "EMU:42", "MNV:7"] and argv.count("--resume") == 1


# ---------------------------------------------------------------------------
# qBittorrent: el torrent de origen entero, con ese fichero como contenido
# ---------------------------------------------------------------------------

def test_qbit_complete_at_the_same_path(db_conn, monkeypatch, tmp_path):
    ruta = str(tmp_path / "Peli.mkv")
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    assert seeding_qbit.completo_en_qbit(db_conn, {ruta: "eMuwarez"}) == {ruta: None}


@pytest.mark.parametrize("torrent, texto", [
    (None, "no tiene ningún torrent"),
    ({"state": "downloading", "progress": 0.4}, "no está entero"),
    ({"state": "missingFiles", "progress": 1.0}, "no está entero"),
    ({"state": "checkingUP", "progress": 1.0}, "no está entero"),
], ids=["no-esta", "a-medias", "faltan-ficheros", "comprobando"])
def test_qbit_without_the_complete_torrent(db_conn, monkeypatch, tmp_path, torrent, texto):
    ruta = str(tmp_path / "Peli.mkv")
    otro = {"content_path": str(tmp_path / "Otra.mkv"), "state": "stalledUP", "progress": 1.0}
    _qbit(monkeypatch, db_conn, [otro] + ([{"content_path": ruta, **torrent}] if torrent else []))
    assert texto in seeding_qbit.completo_en_qbit(db_conn, {ruta: "eMuwarez"})[ruta]


def test_without_qbittorrent_configured_it_cannot_be_checked(db_conn, tmp_path):
    ruta = str(tmp_path / "Peli.mkv")
    motivo = seeding_qbit.completo_en_qbit(db_conn, {ruta: "N.O.B.S"})[ruta]
    assert "qBittorrent no está configurado" in motivo and "el torrent de N.O.B.S" in motivo


# ---------------------------------------------------------------------------
# Crear las subidas
# ---------------------------------------------------------------------------

def test_without_the_tracker_key_nothing_is_enqueued(db_conn, tmp_path, sin_hilos):
    _iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    with pytest.raises(st.AlsoUploadRejected) as e:
        st.also_upload(db_conn, [emu], ["nobs"])
    assert "Falta la clave de API de N.O.B.S" in e.value.args[0][0]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 1


def test_upload_to_nobs_with_the_emuwarez_upload_file(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    iid, emu, ruta = _emu_completada(db_conn, tmp_path, nomenclature_snapshot_json=json.dumps({"proposed_title": "P"}))
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    r = st.also_upload(db_conn, [emu], ["nobs"])

    assert r["encolados"] == 1 and r["lote_id"] is None  # una sola: sin lote
    (res,) = r["resultados"]
    fila = _fila(db_conn, res["nuevo_job_id"])
    assert (fila["tracker"], fila["copia_de_job_id"], fila["library_item_id"]) == ("nobs", emu, iid)
    assert json.loads(fila["nomenclature_snapshot_json"]) == {"proposed_title": "P"}  # el mismo nombre


def test_copy_carries_languages_chosen_in_the_source(db_conn, monkeypatch, tmp_path, sin_hilos):
    """El fichero preparado ya lleva el idioma elegido en «Ver pistas»: las normas de la copia lo cuentan."""
    _clave(db_conn, "nobs")
    elegidos = {"1": {"new_name": None, "default_after": None, "language": "spa"}}
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path, remux_overrides_json=json.dumps(elegidos))
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    (res,) = st.also_upload(db_conn, [emu], ["nobs"])["resultados"]
    assert json.loads(_fila(db_conn, res["nuevo_job_id"])["remux_overrides_json"]) == elegidos


def test_seeding_file_with_untagged_audio_language_is_not_copied(db_conn, monkeypatch, tmp_path, sin_hilos):
    """Una subida de antes de exigir idioma en cada pista: retocar su archivo rompería el torrent que siembra."""
    from emuwarez_uploadrr.services import mkv_remux
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "audio", "properties": {"language": "spa"}},
        {"id": 1, "type": "audio", "properties": {"language": "und"}}]}})
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    r = st.also_upload(db_conn, [emu], ["nobs"])
    assert r["encolados"] == 0
    assert "la pista de audio 2 no tiene idioma (und)" in str(r["resultados"])


def test_seeding_file_that_cannot_be_read_is_not_copied(db_conn, monkeypatch, tmp_path, sin_hilos):
    from emuwarez_uploadrr.services import mkv_remux
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": False, "error": "x"})
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    r = st.also_upload(db_conn, [emu], ["nobs"])
    assert r["encolados"] == 0 and "no se pudo comprobar el idioma de las pistas" in str(r["resultados"])


def test_already_uploaded_to_that_tracker_is_not_offered_again(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    fallida = _trabajo(db_conn, iid, tracker="nobs", status="failed", stage="failed")

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    assert [t.id for t in st.offered(db_conn, get_upload_job(emu, conn=db_conn))[0]] == ["mnv"]
    r = st.also_upload(db_conn, [emu], ["nobs"])
    assert r["encolados"] == 0 and f"(#{fallida})" in r["resultados"][0]["motivo"]
    # Con una en marcha tampoco: la misma regla.
    db_conn.execute("UPDATE upload_jobs SET status = 'running' WHERE id = ?", (fallida,))
    db_conn.commit()
    assert st.also_upload(db_conn, [emu], ["nobs"])["encolados"] == 0


def _en_el_catalogo(conn, iid, tracker_id, resolution):
    """La película `iid` (1080p WEB-DL) y un torrent suyo en el catálogo local leído de `tracker_id`."""
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services import emu_catalog
    from emuwarez_uploadrr.services.trackers import obtener
    conn.execute("UPDATE library_items SET tmdb_id = '7', resolution = '1080p', source = 'WEB-DL' WHERE id = ?", (iid,))
    conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                 "VALUES (?, 'Películas', '7', ?, 'WEB-DL', ?)", (tracker_id, resolution, f"X {resolution} WEB-DL"))
    set_state(conn, emu_catalog._clave(emu_catalog.SYNC_COMPLETED_STATE_KEY, obtener(tracker_id)), "2026-11-24T00:00:00")
    conn.commit()


def test_what_other_trackers_catalog_already_has_is_not_offered(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    _en_el_catalogo(db_conn, iid, "nobs", "1080p")  # subida a mano: la misma calidad

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    libres, avisos = st.offered(db_conn, get_upload_job(emu, conn=db_conn))
    ya = "Ya hay uno igual o mejor en N.O.B.S (catálogo local)."
    assert [t.id for t in libres] == ["mnv"]
    assert avisos == [ya, "Sin catálogo local de Milnueve: no se ha mirado si ya lo tiene."]
    assert [([t.id for t in f["trackers"]], f["notas"]) for f in st.candidates(db_conn)] == [
        (["mnv"], [{"tracker": "nobs", "tipo": "ya_lo_tiene", "texto": ya}])]
    r = st.also_upload(db_conn, [emu], ["nobs", "mnv"])
    assert [(x["tracker"], x["status"], x["motivo"]) for x in r["resultados"]] == [
        ("nobs", "blocked", ya), ("mnv", "queued", None)]


def test_compares_the_quality_it_was_uploaded_with(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(
        db_conn, tmp_path, nomenclature_snapshot_json=json.dumps({"resolution": "1080p", "source": "WEB-DL"}))
    _en_el_catalogo(db_conn, iid, "nobs", "1080p")
    db_conn.execute("UPDATE library_items SET resolution = '2160p' WHERE id = ?", (iid,))  # Radarr la mejoró después
    db_conn.commit()

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    assert st.offered(db_conn, get_upload_job(emu, conn=db_conn))[0] == []


def test_compares_the_audio_it_was_uploaded_with(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path, nomenclature_snapshot_json=json.dumps(
        {"resolution": "1080p", "source": "WEB-DL", "audio_summary": "DUAL AC3 5.1"}))
    _en_el_catalogo(db_conn, iid, "nobs", "1080p")
    db_conn.execute("UPDATE emu_catalog SET has_spanish = 0")  # el suyo, sin castellano
    db_conn.execute("UPDATE library_items SET audio_languages = 'English' WHERE id = ?", (iid,))  # Radarr la cambió
    db_conn.commit()

    # El catálogo no lo frena (aporta el castellano con que se subió); las normas sí, por el audio de ahora.
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    assert st._catalog_reason(db_conn, get_upload_job(emu, conn=db_conn), "nobs") is None


def test_what_a_tracker_does_not_accept_is_not_offered_and_says_why(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    db_conn.execute("UPDATE library_items SET audio_languages = 'cat' WHERE id = ?", (iid,))  # película solo en catalán
    db_conn.commit()

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    libres, avisos = st.offered(db_conn, get_upload_job(emu, conn=db_conn))
    assert libres == [] and [a.split(":")[0] for a in avisos] == ["No va a N.O.B.S", "No va a Milnueve"]
    assert st.candidates(db_conn) == []


def test_offer_judges_the_languages_of_the_file_the_copy_uploads(db_conn, monkeypatch, tmp_path):
    """The library says "spa" (Sonarr/Radarr can't tell es-419 apart); the prepared file the copy reuses has Latin
    American audio, so eMuwarez is not offered: the launch would judge that same file and refuse it."""
    _clave(db_conn, "emu")
    _iid, nobs, ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    leidos = []
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: leidos.append(p) or {"audio_languages": "LAT", "subtitle_languages": None})

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    libres, avisos = st.offered(db_conn, get_upload_job(nobs, conn=db_conn))
    assert "emu" not in [t.id for t in libres]
    assert avisos == ["No va a eMuwarez: Ni el audio (LAT) ni los subtítulos (sin detectar) están en castellano."], avisos
    assert leidos == [str(ruta)]


def test_list_does_not_reread_video_of_one_with_chosen_languages(db_conn, monkeypatch, tmp_path):
    _clave(db_conn, "nobs")
    elegidos = {"1": {"new_name": None, "default_after": None, "language": "spa"}}
    _emu_completada(db_conn, tmp_path, remux_overrides_json=json.dumps(elegidos))
    leidas = []
    monkeypatch.setattr("emuwarez_uploadrr.services.mkv_remux.read_tracks_json",
                        lambda ruta: leidas.append(ruta) or {"ok": False})

    [fila] = st.candidates(db_conn)
    assert [t.id for t in fila["trackers"]] == ["nobs"] and leidas == []


def test_if_unclear_it_improves_existing_it_is_offered_for_review(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    # In its resolution, a WEBRip it improves on and a Remux it doesn't (another resolution wouldn't count).
    _en_el_catalogo(db_conn, iid, "nobs", "1080p")
    db_conn.execute("UPDATE emu_catalog SET source = 'WEBRip', name = 'X 1080p WEBRip' WHERE tracker = 'nobs'")
    db_conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                    "VALUES ('nobs', 'Películas', '7', '1080p', 'Remux', 'X 1080p Remux')")
    db_conn.commit()

    [fila] = st.candidates(db_conn)
    assert [t.id for t in fila["trackers"]] == ["nobs"]
    assert fila["notas"] == [{"tracker": "nobs", "tipo": "revisar", "texto":
                              "En N.O.B.S: Tu copia mejora 1 y empeora 1 de lo que hay: no es un trump claro."}]


def test_a_trump_is_offered(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    _en_el_catalogo(db_conn, iid, "nobs", "720p")

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    libres, avisos = st.offered(db_conn, get_upload_job(emu, conn=db_conn))
    assert ([t.id for t in libres], avisos) == (["nobs"], [])


def test_without_complete_torrent_in_qbittorrent_it_is_not_enqueued(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [{"content_path": str(ruta), "state": "downloading", "progress": 0.5}])

    r = st.also_upload(db_conn, [emu], ["nobs"])

    assert r["encolados"] == 0 and "no está entero en qBittorrent" in r["resultados"][0]["motivo"]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs WHERE tracker = 'nobs'").fetchone()[0] == 0


def test_only_whats_completed(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _iid, fallida, ruta = _emu_completada(db_conn, tmp_path, status="failed")
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    assert "no está completada" in st.also_upload(db_conn, [fallida], ["nobs"])["resultados"][0]["motivo"]


def test_from_nobs_to_emuwarez_and_milnueve(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "emu")
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    iid, nobs, ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    assert [t.id for t in st.offered(db_conn, get_upload_job(nobs, conn=db_conn))[0]] == ["emu", "mnv"]
    # Con todos marcados, su propio tracker no cuenta: ni se encola ni sale como saltada.
    r = st.also_upload(db_conn, [nobs], ["emu", "nobs", "mnv"])

    assert (r["encolados"], r["saltados"]) == (2, 0) and r["lote_id"]
    filas = db_conn.execute("SELECT tracker, copia_de_job_id, library_item_id FROM upload_jobs "
                            "WHERE copia_de_job_id IS NOT NULL ORDER BY id").fetchall()
    assert [tuple(f) for f in filas] == [("emu", nobs, iid), ("mnv", nobs, iid)]


def test_only_to_its_own_tracker_nothing_is_enqueued(db_conn, tmp_path, sin_hilos):
    _clave(db_conn, "emu")
    _iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    with pytest.raises(st.AlsoUploadRejected) as e:
        st.also_upload(db_conn, [emu], ["emu"])
    assert "Elige un tracker distinto" in e.value.args[0][0]


def test_without_emuwarez_key_it_is_neither_offered_nor_enqueued(db_conn, tmp_path, sin_hilos):
    """eMuwarez se sube sin su clave desde el asistente (allí la pide); aquí no, porque fallaría después."""
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    _iid, nobs, _ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    assert [t.id for t in st.offered(db_conn, get_upload_job(nobs, conn=db_conn))[0]] == ["mnv"]
    with pytest.raises(st.AlsoUploadRejected) as e:
        st.also_upload(db_conn, [nobs], ["emu"])
    assert "Falta la clave de API de eMuwarez" in e.value.args[0][0]


def test_without_qbittorrent_the_reason_names_the_source_tracker(db_conn, tmp_path, sin_hilos):
    _clave(db_conn, "emu")
    _iid, nobs, _ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    assert "el torrent de N.O.B.S" in st.also_upload(db_conn, [nobs], ["emu"])["resultados"][0]["motivo"]


def test_emuwarez_language_rules_apply(db_conn, monkeypatch, tmp_path, sin_hilos):
    """Solo latino: N.O.B.S lo admite y eMuwarez no; la copia no pasa por las comprobaciones del asistente."""
    _clave(db_conn, "emu")
    _clave(db_conn, "nobs")
    iid, nobs, ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    db_conn.execute("UPDATE library_items SET audio_languages = 'es-419' WHERE id = ?", (iid,))
    db_conn.commit()
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    r = st.also_upload(db_conn, [nobs], ["emu"])

    assert r["encolados"] == 0 and "castellano" in r["resultados"][0]["motivo"]


def test_the_copy_enqueue_judges_the_source_s_prepared_file(db_conn, monkeypatch, tmp_path, sin_hilos):
    """The library says "spa"; the source's prepared file, the one the copy uploads, has Latin American audio: the
    enqueue refuses it as the offer and the launch would, instead of reading the library file."""
    _clave(db_conn, "emu")
    _clave(db_conn, "nobs")
    _iid, nobs, ruta = _emu_completada(db_conn, tmp_path, tracker="nobs")
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    from emuwarez_uploadrr.services import media_info_service
    leidos = []
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: leidos.append(p) or ({"audio_languages": "LAT", "subtitle_languages": None}
                                                       if p == str(ruta) else
                                                       {"audio_languages": "ESP", "subtitle_languages": None}))

    r = st.also_upload(db_conn, [nobs], ["emu"])

    assert r["encolados"] == 0 and "(LAT)" in r["resultados"][0]["motivo"], r
    assert set(leidos) == {str(ruta)}


def test_the_list_offers_what_it_could_not_check_without_reading(db_conn, monkeypatch, tmp_path):
    """No languages in the library and no video read for a list: unverified, so offered (the enqueue reads it)."""
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    db_conn.execute("UPDATE library_items SET audio_languages = NULL WHERE id = ?", (iid,))
    db_conn.commit()
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: pytest.fail("a list reads no video"))

    [fila] = st.candidates(db_conn)
    assert [t.id for t in fila["trackers"]] == ["nobs"]


def test_the_list_reads_no_episode_of_a_season(db_conn, monkeypatch, tmp_path):
    """candidates() judges a completed season upload with Sonarr's languages: MediaInfo never runs on its episodes."""
    _clave(db_conn, "nobs")
    cur = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, season_number,
                                      updated_at)
           VALUES ('season', 'Serie - Temporada 1', 'Disponible', 'Sin petición', 'N/A', 1, CURRENT_TIMESTAMP)""")
    season = cur.lastrowid
    for n in (1, 2):
        ep = tmp_path / f"S01E0{n}.mkv"
        ep.write_bytes(b"x")
        db_conn.execute(
            """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, parent_id,
                                          season_number, episode_number, path, audio_languages, updated_at)
               VALUES ('episode', ?, 'Disponible', 'Sin petición', 'N/A', ?, 1, ?, ?, 'spa', CURRENT_TIMESTAMP)""",
            (f"Serie S01E0{n}", season, n, str(ep)))
    pack = tmp_path / "Serie.S01"
    pack.mkdir()
    _trabajo(db_conn, season, status="completed", stage="completed", torrent_subido=1, prepared_path=str(pack),
             result_torrent_id="42")
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: pytest.fail("a list reads no video"))

    st.candidates(db_conn)


def test_run_creates_one_upload_per_item_and_tracker(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    a = _emu_completada(db_conn, tmp_path, "A.mkv")
    b = _emu_completada(db_conn, tmp_path, "B.mkv")
    c = _emu_completada(db_conn, tmp_path, "C.mkv")
    _qbit(monkeypatch, db_conn, [_entero(a[2]), _entero(b[2])])  # C no está en qBittorrent

    r = st.also_upload(db_conn, [a[1], b[1], c[1]], ["nobs", "mnv"])

    assert (r["encolados"], r["saltados"]) == (4, 2) and r["lote_id"]
    filas = db_conn.execute("SELECT library_item_id, tracker, copia_de_job_id, lote_id FROM upload_jobs "
                            "WHERE copia_de_job_id IS NOT NULL ORDER BY id").fetchall()
    assert [(f[0], f[1], f[2]) for f in filas] == [
        (a[0], "nobs", a[1]), (a[0], "mnv", a[1]), (b[0], "nobs", b[1]), (b[0], "mnv", b[1])]
    assert {f[3] for f in filas} == {r["lote_id"]}
    assert [x["status"] for x in r["resultados"] if x["job_id"] == c[1]] == ["blocked", "blocked"]


def test_with_batch_from_an_earlier_request_it_stays_in_it(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    a, b = _emu_completada(db_conn, tmp_path, "A.mkv"), _emu_completada(db_conn, tmp_path, "B.mkv")
    _qbit(monkeypatch, db_conn, [_entero(a[2]), _entero(b[2])])

    r = st.also_upload(db_conn, [a[1]], ["nobs"], batch_id="0123456789ab")
    assert r["lote_id"] == "0123456789ab"
    st.also_upload(db_conn, [b[1]], ["nobs"], batch_id=r["lote_id"])

    lotes = db_conn.execute("SELECT lote_id FROM upload_jobs WHERE copia_de_job_id IS NOT NULL").fetchall()
    assert [f[0] for f in lotes] == ["0123456789ab"] * 2


def test_candidates_are_completed_ones_missing_from_another(db_conn, tmp_path):
    _clave(db_conn, "emu")
    assert st.candidates(db_conn) == []  # without another tracker's key there's nothing to offer
    _clave(db_conn, "nobs")
    a = _emu_completada(db_conn, tmp_path, "A.mkv")
    b = _emu_completada(db_conn, tmp_path, "B.mkv")
    _trabajo(db_conn, b[0], tracker="nobs", status="completed", stage="completed")
    _emu_completada(db_conn, tmp_path, "C.mkv", status="failed")
    d = _emu_completada(db_conn, tmp_path, "D.mkv", tracker="nobs")
    # Una subida más nueva de A que ya no vale (sin id) no tapa la de eMuwarez.
    _trabajo(db_conn, a[0], tracker="mnv", status="completed", stage="completed")
    assert sorted((f["job"]["id"], f["origen"].id, [t.id for t in f["trackers"]]) for f in st.candidates(db_conn)) == [
        (a[1], "emu", ["nobs"]), (d[1], "nobs", ["emu"])]


def test_candidate_view_reuses_local_media_and_returns_the_poster(db_conn, tmp_path, monkeypatch, client, auth_headers):
    from emuwarez_uploadrr.services import emu_catalog

    for tracker in ("emu", "nobs", "mnv"):
        _clave(db_conn, tracker)
    item, job, _ = _emu_completada(db_conn, tmp_path, "Movie.mkv")
    poster = "https://image.tmdb.org/t/p/original/poster.jpg"
    db_conn.execute("UPDATE library_items SET poster_url = ? WHERE id = ?", (poster, item))
    db_conn.commit()
    calls = []
    comparisons = []
    media = emu_catalog._comparison_media

    def counted(conn, item):
        calls.append(item["id"])
        return media(conn, item)

    matching = emu_catalog.filas_del_catalogo

    def compared(conn, item, tracker):
        comparisons.append(tracker.id)
        return matching(conn, item, tracker)

    monkeypatch.setattr(emu_catalog, "_comparison_media", counted)
    monkeypatch.setattr(emu_catalog, "filas_del_catalogo", compared)
    monkeypatch.setattr(emu_catalog, "catalogo_leido", lambda *_: "2026-01-01")
    response = client.get("/api/uploads/subir-tambien", headers=auth_headers)
    assert response.status_code == 200
    [candidate] = response.json()["subidas"]
    assert candidate["job_id"] == job and candidate["poster_url"] == poster
    assert comparisons == ["nobs", "mnv"]
    assert calls == [item]


def test_a_season_is_read_once_for_all_its_destinations(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import season_pack, trackers
    for tracker in trackers.TRACKERS.values():
        _clave(db_conn, tracker.id)
    item, _job, _ = _emu_completada(db_conn, tmp_path, "Serie")
    db_conn.execute("UPDATE library_items SET item_type = 'season' WHERE id = ?", (item,))
    db_conn.execute(
        "INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path, parent_id, "
        "episode_number, resolution, source, audio_languages, updated_at) VALUES ('episode', 'E', 'Disponible', "
        "'Sin petición', 'N/A', '/e1.mkv', ?, 1, '1080p', 'WEB-DL', 'eng', CURRENT_TIMESTAMP)", (item,))
    db_conn.commit()
    reads = []
    episodes = season_pack._get_season_episodes
    monkeypatch.setattr(season_pack, "_get_season_episodes",
                        lambda season_id, conn: reads.append(season_id) or episodes(season_id, conn=conn))

    from emuwarez_uploadrr.services.upload_execution import get_upload_job
    free, notes = st._split(db_conn, get_upload_job(_job, conn=db_conn), st.targets(db_conn), {(item, "emu"): _job},
                            unread=True)

    assert reads == [item]
    # Judged by its episode's audio: refused where Spanish is asked for, and the films-only ones say so.
    refused = {n["tracker"]: n["texto"] for n in notes}
    assert "Capítulo 1" in refused["nobs"]
    assert "solo admite películas" in refused[next(t.id for t in trackers.TRACKERS.values() if t.movies_only and t.ids_checked)]
    assert "nobs" not in {t.id for t in free}


def test_every_tracker_can_be_chosen_at_once(client, auth_headers):
    from emuwarez_uploadrr.services import trackers
    everything = list(trackers.TRACKERS)
    r = client.post("/api/uploads/subir-tambien", headers=auth_headers, json={"job_ids": [1], "trackers": everything})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)  # refused for its keys, not for how many


# ---------------------------------------------------------------------------
# La preparación: el mismo fichero o nada
# ---------------------------------------------------------------------------

def test_upload_from_before_fingerprints_is_reused(db_conn, pipeline):
    """Las subidas a eMuwarez de antes de noviembre no apuntaban pistas ni huellas: «Subir también» vale igual."""
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline, huellas_preparacion_json=None, remux_snapshot_json=None)
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] != "failed", _logs(db_conn, nobs)
    assert pipeline.preparados == [] and fila["reanuda_uploadrr"] == 1
    copia = pipeline.destino.parent / "NOBS" / "Peli.2024.mkv"
    assert fila["prepared_path"] == str(copia) and os.path.samefile(copia, pipeline.destino)


def test_without_fingerprints_a_normal_nobs_upload_prepares_its_own_file(db_conn, pipeline):
    """Nothing says what eMuwarez's file was made from: it is left alone and this one starts from the library."""
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline, huellas_preparacion_json=None)
    nobs = _trabajo(db_conn, iid, tracker="nobs")
    uq._run_queued_job(nobs)
    fila = _fila(db_conn, nobs)
    assert fila["status"] != "failed", _logs(db_conn, nobs)
    assert fila["prepared_path"] == str(pipeline.destino.parent / "NOBS" / "Peli.2024.mkv")
    assert pipeline.preparados == [fila["prepared_path"]] and not fila["reanuda_uploadrr"]


def test_with_a_different_current_name_it_uploads_with_the_sources(db_conn, pipeline, tmp_path):
    """Si la nomenclatura cambió después, la copia sube el mismo fichero con el nombre que ya tiene en la otra."""
    # Las huellas van con el nombre de entonces.
    huellas = json.dumps({"Peli.2022.mkv": uq._huella_de(str(pipeline.origen))})
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline, huellas_preparacion_json=huellas,
                                   nomenclature_snapshot_json=json.dumps({"proposed_title": "Peli 2022"}))
    viejo = tmp_path / "subidas" / "Peli.2022.mkv"
    os.rename(pipeline.destino, viejo)
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(viejo), emu))
    db_conn.commit()
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] != "failed", _logs(db_conn, nobs)
    copia = viejo.parent / "NOBS" / viejo.name
    assert fila["prepared_path"] == str(copia) and os.path.samefile(copia, viejo) and pipeline.preparados == []
    assert json.loads(fila["nomenclature_snapshot_json"]) == {"proposed_title": "Peli 2022"}


def _banned_group(conn, monkeypatch, item_id: int, *, uploaded: str, now: str) -> str:
    """N.O.B.S refuses GRUPOMALO. Returns the snapshot of an upload named with the group `uploaded`; `now` is the one of
    the proposal saved since."""
    from dataclasses import replace
    from emuwarez_uploadrr.services import trackers
    monkeypatch.setitem(trackers.TRACKERS, "nobs", replace(trackers.obtener("nobs"), banned_groups=("GRUPOMALO",)))
    conn.execute("INSERT INTO nomenclature_proposals (library_item_id, status, release_tag, created_at) "
                 "VALUES (?, 'valid', ?, '9999')", (item_id, now))
    conn.commit()
    return json.dumps({"release_tag": uploaded, "proposed_torrent_name": "Peli 2022"})


@pytest.mark.parametrize("uploaded, now, accepted", [("GRUPO", "GRUPOMALO", True), ("GRUPOMALO", "GRUPO", False)])
def test_a_copy_is_judged_by_the_name_it_goes_out_with(db_conn, monkeypatch, tmp_path, sin_hilos, uploaded, now,
                                                       accepted):
    """It carries its source's name, so a group saved in the proposal later neither blocks it nor lets it through."""
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    db_conn.execute("UPDATE upload_jobs SET nomenclature_snapshot_json = ? WHERE id = ?",
                    (_banned_group(db_conn, monkeypatch, iid, uploaded=uploaded, now=now), emu))
    db_conn.commit()

    assert [t.id for t in st.offered(db_conn, _fila(db_conn, emu))[0]] == (["nobs"] if accepted else [])
    r = uq.queue_copia_a_otro_tracker(db_conn, _fila(db_conn, emu), "nobs")

    assert r["status"] == ("queued" if accepted else "blocked"), r
    if not accepted:
        assert r["errors"] == ["N.O.B.S no admite releases del grupo GRUPOMALO."]


def test_the_launch_judges_a_copy_by_its_sources_name(db_conn, pipeline, monkeypatch):
    seen = []
    monkeypatch.setattr(uq, "_populate_ready", lambda *a, applied=None, **k: seen.append(applied) or True)
    name = {"release_tag": "GRUPO", "proposed_torrent_name": "Peli 2022"}
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline, nomenclature_snapshot_json=json.dumps(name))
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)

    uq._run_queued_job(nobs)

    assert seen == [name], _logs(db_conn, nobs)


def test_the_name_a_copy_of_an_outside_upload_is_judged_by(db_conn, tmp_path):
    """A (outside, no data of its name) → B (another tracker) → C (eMuwarez, with its own name)."""
    iid, a, _ruta = _emu_completada(db_conn, tmp_path, tracker="nobs", adoptada_qbit_hash="h")
    b = _trabajo(db_conn, iid, tracker="oe", copia_de_job_id=a, nomenclature_snapshot_json='{"release_tag": "B"}')
    c = _trabajo(db_conn, iid, tracker="emu", copia_de_job_id=b, nomenclature_snapshot_json='{"release_tag": "C"}')

    def name(source, tracker, kind="movie"):
        return uq.copied_name(db_conn, _fila(db_conn, source), {"item_type": kind}, tracker)

    # B's group is the one sent to a tracker that names the upload itself.
    assert [name(source, "dark") for source in (a, b, c)] == [None, {"release_tag": "B"}, {"release_tag": "C"}]
    assert [name(source, "emu") for source in (a, b)] == [None, None]
    assert name(c, "dark", "season") is None


@pytest.mark.parametrize("outside", [False, True])
def test_a_copy_keeps_the_snapshot_of_the_name_it_goes_out_with(db_conn, pipeline, monkeypatch, outside):
    """A copy to eMuwarez of an outside upload keeps its own name's, which a later copy of it is judged by."""
    from emuwarez_uploadrr.services import nomenclature
    own, sources = {"proposed_torrent_name": "Peli 2024"}, {"proposed_torrent_name": "Peli 2022"}
    monkeypatch.setattr(nomenclature, "build_nomenclature_apply_plan", lambda *a, **k: {
        "status": "ready", "source_path": str(pipeline.origen), "nombre": "Peli.2024.mkv", "proposal": own,
        "raw_destination_path": None})
    iid, source = _subida_a_emu_hecha(db_conn, pipeline, tracker="nobs", nomenclature_snapshot_json=json.dumps(sources))
    if outside:  # the source is itself a copy of one
        adopted = _trabajo(db_conn, iid, tracker="dark", status="completed", stage="completed", adoptada_qbit_hash="h")
        db_conn.execute("UPDATE upload_jobs SET copia_de_job_id = ? WHERE id = ?", (adopted, source))
        db_conn.commit()
    copy = _trabajo(db_conn, iid, tracker="emu", copia_de_job_id=source)

    uq._run_queued_job(copy)

    row = _fila(db_conn, copy)
    assert row["status"] != "failed", _logs(db_conn, copy)
    assert json.loads(row["nomenclature_snapshot_json"]) == (own if outside else sources)


def test_copy_publishes_with_the_sources_title(db_conn, tmp_path):
    """El `-mt` (el nombre en el tracker) es el de la subida de origen, no el de la nomenclatura de ahora."""
    from emuwarez_uploadrr.services.uploadrr_contract import RUNTIME_EMU
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path, uploadrr_command_json=json.dumps({"title": "Peli 2022 JAP"}))
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)
    args = ["python", "upload.py", "/x", "-mt", "Peli 2026 JPN", "-tk", "NOBS"]

    uq._marcar_lista(nobs, {"runtime_type": RUNTIME_EMU, "title": "Peli 2026 JPN", "command_args": args}, db_conn,
                     tracker="nobs")

    comando = json.loads(_fila(db_conn, nobs)["uploadrr_command_json"])
    assert comando["title"] == "Peli 2022 JAP"
    assert comando["command_args"][comando["command_args"].index("-mt") + 1] == "Peli 2022 JAP"


def test_upload_made_outside_emuwarr_is_copied_from_where_qbittorrent_seeds_it(db_conn, pipeline, tmp_path):
    """An adopted upload (services/external_uploads.also_upload) has qBittorrent's content outside the uploads folder,
    with its own name and no fingerprints: the copy uploads that very file, prepares nothing and resumes Uploadrr."""
    seeded = tmp_path / "torrents" / "Peli.2020.1080p.WEB-DL-GRUPO.mkv"
    seeded.parent.mkdir()
    os.link(pipeline.origen, seeded)
    iid = _peli(db_conn, str(pipeline.origen))
    source = _trabajo(db_conn, iid, status="completed", stage="completed", torrent_subido=1,
                      prepared_path=str(seeded), result_torrent_id="101", adoptada_qbit_hash="a" * 40,
                      uploadrr_command_json=json.dumps({"title": "Peli 2020 1080p WEB-DL"}))
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=source)

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] != "failed", _logs(db_conn, nobs)
    assert fila["prepared_path"] == str(seeded) and fila["reanuda_uploadrr"] == 1
    assert pipeline.preparados == [] and not os.path.exists(pipeline.destino)
    assert os.path.samefile(seeded, pipeline.origen)  # untouched


def test_without_file_in_the_source_it_is_not_uploaded(db_conn, pipeline):
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    db_conn.execute("UPDATE upload_jobs SET prepared_path = NULL WHERE id = ?", (emu,))
    db_conn.commit()
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] == "failed" and f"#{emu}" in fila["error_message"]
    assert pipeline.preparados == []


def test_pack_takes_its_episode_names_by_sxxeyy(tmp_path):
    carpeta = tmp_path / "Serie 2022 S02"
    carpeta.mkdir()
    for n in ("Serie 2022 S02E01 JAP.mkv", "Serie 2022 S02E02 JAP.mkv"):
        (carpeta / n).write_bytes(b"x")
    ficheros = [(1, "/o/1.mkv", "Serie 2026 S02E01 JPN.mkv"), (2, "/o/2.mkv", "Serie 2026 S02E02 JPN.mkv"),
                (3, "/o/3.mkv", "Serie 2026 S02E03 JPN.mkv")]
    assert uq._con_nombres_de_la_fuente(str(carpeta), ficheros, True) == [
        (1, "/o/1.mkv", "Serie 2022 S02E01 JAP.mkv"), (2, "/o/2.mkv", "Serie 2022 S02E02 JAP.mkv"),
        (3, "/o/3.mkv", "Serie 2026 S02E03 JPN.mkv")]


def test_pack_takes_the_library_files_own_name_first_whatever_name_the_copy_asks_with(tmp_path):
    """The library's .mpg is in the pack beside another .mkv of that SxxEyy: the copy, which asks with its own
    nomenclature, takes the .mpg as the fingerprints (asked with the library name) did. Extras never count."""
    carpeta = tmp_path / "Serie S01"
    carpeta.mkdir()
    for n in ("Serie.S01E01.1080p.mpg", "Serie.S01E01.720p.mkv", "Serie.S01E01.1080p.nfo", "Serie.S01E02.720p.mkv",
              "Serie.S01E02.720p.srt"):
        (carpeta / n).write_bytes(b"x")
    (carpeta / "Serie.S01E03.mkv").mkdir()  # a folder is never an episode
    ficheros = [(1, "/lib/Serie.S01E01.1080p.mpg", "Serie (2020) S01E01 1080p.mkv"),
                (2, "/lib/Serie - S01E02.mkv", "Serie (2020) S01E02 1080p.mkv"),
                (3, "/lib/Serie.S01E03.mkv", "Serie (2020) S01E03 1080p.mkv")]
    assert uq._con_nombres_de_la_fuente(str(carpeta), ficheros, True) == [
        (1, "/lib/Serie.S01E01.1080p.mpg", "Serie.S01E01.1080p.mpg"),
        (2, "/lib/Serie - S01E02.mkv", "Serie.S01E02.720p.mkv"),
        (3, "/lib/Serie.S01E03.mkv", "Serie (2020) S01E03 1080p.mkv")]


def test_a_copy_is_not_written_when_its_source_changed_after_the_check(db_conn, monkeypatch, tmp_path, sin_hilos):
    """Another request can re-adopt the source from another torrent between also_upload's qBittorrent check and the
    insert: the copy is refused there, never pointed at a source other than the one checked."""
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    fuente = dict(_fila(db_conn, emu))
    otra = tmp_path / "Otra.mkv"
    otra.write_bytes(b"y")
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ?, adoptada_qbit_hash = 'bb' WHERE id = ?",
                    (str(otra), emu))
    db_conn.commit()

    r = uq.queue_copia_a_otro_tracker(db_conn, fuente, "nobs")

    assert r["status"] == "blocked" and r["job"] is None
    assert r["errors"] == [f"La subida #{emu} cambió mientras se encolaba: vuelve a intentarlo."]
    assert not db_conn.execute("SELECT 1 FROM upload_jobs WHERE copia_de_job_id = ?", (emu,)).fetchone()
    # Same file and torrent, but taken by another library item: refused too.
    otro_item = _peli(db_conn, str(tmp_path / "orig-Otra.mkv"))
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ?, adoptada_qbit_hash = NULL, library_item_id = ? "
                    "WHERE id = ?", (str(ruta), otro_item, emu))
    db_conn.commit()
    assert uq.queue_copia_a_otro_tracker(db_conn, fuente, "nobs")["status"] == "blocked"
    # Or with other fingerprints of the file: refused too.
    db_conn.execute("UPDATE upload_jobs SET library_item_id = ?, huellas_preparacion_json = '[1]' WHERE id = ?",
                    (fuente["library_item_id"], emu))
    db_conn.commit()
    assert uq.queue_copia_a_otro_tracker(db_conn, fuente, "nobs")["status"] == "blocked"
    # Unchanged, the same source queues its copy.
    db_conn.execute("UPDATE upload_jobs SET huellas_preparacion_json = ? WHERE id = ?",
                    (fuente["huellas_preparacion_json"], emu))
    db_conn.commit()
    assert uq.queue_copia_a_otro_tracker(db_conn, fuente, "nobs")["status"] != "blocked"


def test_retry_remains_a_copy(db_conn, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    fallida = _trabajo(db_conn, iid, tracker="nobs", status="failed", stage="failed", copia_de_job_id=emu)
    r = uq.queue_retry_for_job(fallida, conn=db_conn)
    assert _fila(db_conn, r["job"]["id"])["copia_de_job_id"] == emu


# ---------------------------------------------------------------------------
# La API
# ---------------------------------------------------------------------------

def test_api_rejects_without_the_key(client, auth_headers, db_conn, tmp_path):
    _iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    r = client.post("/api/uploads/subir-tambien", json={"job_ids": [emu], "trackers": ["nobs"]}, headers=auth_headers)
    assert r.status_code == 422 and "N.O.B.S" in r.json()["detail"]


def test_api_offers_trackers_in_detail_and_list(client, auth_headers, db_conn, tmp_path):
    _iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    assert client.get(f"/api/uploads/{emu}", headers=auth_headers).json()["subir_tambien_a"] == []
    _clave(db_conn, "mnv")
    assert client.get(f"/api/uploads/{emu}", headers=auth_headers).json()["subir_tambien_a"] == [
        {"id": "mnv", "nombre": "Milnueve", "nombre_propio": False}]
    datos = client.get("/api/uploads/subir-tambien", headers=auth_headers).json()
    assert datos["trackers"] == [{"id": "mnv", "nombre": "Milnueve", "nombre_propio": False}]  # eMuwarez, sin su clave, no
    assert [(s["job_id"], s["nombre"], s["origen"]["id"]) for s in datos["subidas"]] == [(emu, "Peli.mkv", "emu")]
    assert (datos["subidas"][0]["item_type"], datos["subidas"][0]["serie_id"], datos["subidas"][0]["notas"]) == (
        "movie", None, [])
    # Sin su catálogo leído se ofrece igual, con el aviso.
    sin_catalogo = ["Sin catálogo local de Milnueve: no se ha mirado si ya lo tiene."]
    assert datos["avisos"] == sin_catalogo
    assert client.get(f"/api/uploads/{emu}", headers=auth_headers).json()["subir_tambien_avisos"] == sin_catalogo


# ---------------------------------------------------------------------------
# The library replaced the original since it went up: said before enqueuing, not at naming
# ---------------------------------------------------------------------------

def _replaced_original(conn, tmp_path, now_group="GRUPOB", uploaded_group="GRUPOA"):
    """A completed eMuwarez upload whose library original was replaced afterwards by another group's release."""
    original = tmp_path / "orig-Peli.mkv"
    original.write_bytes(b"old")
    iid, emu, ruta = _emu_completada(
        conn, tmp_path, nomenclature_snapshot_json=json.dumps({"release_tag": uploaded_group}),
        huellas_preparacion_json=json.dumps({"Peli.mkv": uq._huella_de(str(original))}))
    replacement = tmp_path / "nuevo.mkv"
    replacement.write_bytes(b"another release")
    os.replace(replacement, original)  # what Radarr/Sonarr do on an upgrade: another file, same path
    conn.execute("UPDATE library_items SET release_group = ? WHERE id = ?", (now_group, iid))
    conn.commit()
    return iid, emu, ruta


def test_replaced_original_is_not_enqueued_and_names_both_groups(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _replaced_original(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    asked = []
    monkeypatch.setattr(seeding_qbit, "completo_en_qbit", lambda _c, rutas: asked.append(rutas) or {})

    r = st.also_upload(db_conn, [emu], ["nobs"])

    (res,) = r["resultados"]
    assert asked == []  # blocked without asking qBittorrent
    assert r["encolados"] == 0 and res["status"] == "blocked"
    assert "ahora es de GRUPOB y se subió el de GRUPOA" in res["motivo"]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 1


def test_replaced_original_is_explained_in_the_detail_and_left_out_of_the_list(db_conn, tmp_path):
    _clave(db_conn, "nobs")
    _iid, emu, _ruta = _replaced_original(db_conn, tmp_path)

    offered, notices = st.offered(db_conn, _fila(db_conn, emu))

    assert offered == [] and len(notices) == 1 and f"subida #{emu}" in notices[0]
    assert st.candidates(db_conn) == []


def test_replaced_original_without_known_groups_says_it_generically(db_conn, tmp_path):
    _iid, emu, _ruta = _replaced_original(db_conn, tmp_path, now_group=None)
    reason = uq.copy_source_changed_reason(db_conn, _fila(db_conn, emu))
    assert reason.startswith(f"La biblioteca tiene otro archivo desde la subida #{emu}.")


def test_same_group_reencoded_is_said_generically(db_conn, tmp_path):
    _iid, emu, _ruta = _replaced_original(db_conn, tmp_path, now_group="grupoa")
    assert "ahora es de" not in uq.copy_source_changed_reason(db_conn, _fila(db_conn, emu))


def test_unchanged_original_is_still_offered(db_conn, tmp_path):
    original = tmp_path / "orig-Peli.mkv"
    original.write_bytes(b"old")
    _iid, emu, _ruta = _emu_completada(db_conn, tmp_path,
                                       huellas_preparacion_json=json.dumps({"Peli.mkv": uq._huella_de(str(original))}))
    _clave(db_conn, "nobs")
    assert [t.id for t in st.offered(db_conn, _fila(db_conn, emu))[0]] == ["nobs"]


def test_queued_copy_whose_original_changed_fails_before_waiting_or_checking(db_conn, pipeline, monkeypatch):
    """Enqueued before the library changed (or a retry): it fails at once, not after the slot and the integrity check."""
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline, nomenclature_snapshot_json=json.dumps({"release_tag": "GRUPOA"}))
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)
    replacement = pipeline.origen.parent / "nuevo.mkv"
    replacement.write_bytes(b"y" * 100)
    os.replace(replacement, pipeline.origen)
    db_conn.execute("UPDATE library_items SET release_group = 'GRUPOB' WHERE id = ?", (iid,))
    db_conn.commit()

    monkeypatch.setattr(uq, "_esperar_a_la_anterior", lambda _j: pytest.fail("it waited"))

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] == "failed" and "ahora es de GRUPOB" in fila["error_message"]
    assert not any("Comprobando integridad" in m for m in _logs(db_conn, nobs))
    assert pipeline.preparados == [] and fila["prepared_path"] is None


def test_queued_copy_whose_original_changed_while_waiting_for_a_slot_fails(db_conn, pipeline, monkeypatch):
    """The slot can take as long as the uploads ahead: the source is checked again once it has it."""
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    nobs = _trabajo(db_conn, iid, tracker="nobs", copia_de_job_id=emu)
    from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate as gate
    acquire = gate.acquire

    def replaced_while_waiting(job_id, **kw):
        replacement = pipeline.origen.parent / "nuevo.mkv"
        replacement.write_bytes(b"y" * 100)
        os.replace(replacement, pipeline.origen)
        return acquire(job_id, **kw)
    monkeypatch.setattr(gate, "acquire", replaced_while_waiting)

    uq._run_queued_job(nobs)

    fila = _fila(db_conn, nobs)
    assert fila["status"] == "failed" and "otro archivo" in fila["error_message"]
    assert pipeline.preparados == [] and fila["prepared_path"] is None


def test_a_copy_of_a_source_deleted_meanwhile_is_not_written(db_conn, tmp_path):
    """Read by one request, deleted by another before the copy is written: the copy is refused, not left orphaned."""
    _iid, emu, _ruta = _emu_completada(db_conn, tmp_path)
    _clave(db_conn, "nobs")
    fuente = _fila(db_conn, emu)
    db_conn.execute("DELETE FROM upload_jobs WHERE id = ?", (emu,))
    db_conn.commit()
    r = uq.queue_copia_a_otro_tracker(db_conn, fuente, "nobs")
    assert r["status"] == "blocked" and r["errors"] == ["Subida no encontrada."], r
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_a_source_blocked_at_first_stays_blocked_for_the_whole_request(db_conn, monkeypatch, tmp_path, sin_hilos):
    """Its original reads as changed when the request starts and fine later: it was never asked about in qBittorrent."""
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    answers = iter(["changed"])
    monkeypatch.setattr(st, "_library_reason", lambda _c, _j: next(answers, None))

    (res,) = st.also_upload(db_conn, [emu], ["nobs"])["resultados"]

    assert res["status"] == "blocked" and res["motivo"] == "changed"
