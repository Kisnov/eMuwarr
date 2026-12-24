"""A file linked into the uploads folder with a symlink (uploads folder on another disk than the library).

Uploadrr resolves the path it gets (uploadrr/src/args.py), so it keys its `tmp/<nombre>` by the library file's name
and qBittorrent seeds the library file (docs/DEPLOYMENT_DOCKER.md). The app has to look for that `tmp/<nombre>`
(BASE.torrent, meta.json, the description) and that qBittorrent content, not the link's."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services import maintenance_service as mant
from emuwarez_uploadrr.services import seeding_qbit
from emuwarez_uploadrr.services.settings import set_setting
from emuwarez_uploadrr.services.upload_execution import capturas_alojadas as ca
from emuwarez_uploadrr.services.upload_execution.consultas import base_reutilizable, base_torrent_de, nombre_en_tmp
from tests.test_subida_por_tracker import _peli, _trabajo, db_conn  # noqa: F401

_FIXTURES_COMPARTIDAS = (db_conn,)

HASH = "a" * 40


@pytest.fixture
def enlace(tmp_path):
    """(library file, symlink to it in the uploads folder with the release name)."""
    biblioteca = tmp_path / "biblioteca"
    subidas = tmp_path / "subidas"
    biblioteca.mkdir()
    subidas.mkdir()
    original = biblioteca / "Original.mkv"
    original.write_bytes(b"x")
    ruta = subidas / "Peli 2020 1080p-GRUPO.mkv"
    ruta.symlink_to(original)
    return original, ruta


def test_el_nombre_en_tmp_de_un_enlace_simbolico_es_el_del_fichero_de_la_biblioteca(enlace, tmp_path):
    original, ruta = enlace
    assert nombre_en_tmp(str(ruta)) == "Original.mkv"

    duro = tmp_path / "subidas" / "Duro.mkv"
    duro.hardlink_to(original)
    assert nombre_en_tmp(str(duro)) == "Duro.mkv"  # a hard link is its own name, as for Uploadrr
    pack = tmp_path / "subidas" / "Serie.S01"
    pack.mkdir()
    assert nombre_en_tmp(str(pack)) == "Serie.S01"
    roto = tmp_path / "subidas" / "Roto.mkv"
    roto.symlink_to(tmp_path / "no-esta.mkv")
    assert nombre_en_tmp(str(roto)) == "Roto.mkv"
    assert nombre_en_tmp(str(tmp_path / "no-existe.mkv")) == "no-existe.mkv"


def test_el_base_torrent_de_un_enlace_simbolico_se_busca_con_el_nombre_de_la_biblioteca(enlace, tmp_path):
    _original, ruta = enlace
    uploadrr = tmp_path / "Uploadrr"
    carpeta = uploadrr / "tmp" / "Original.mkv"
    carpeta.mkdir(parents=True)
    (carpeta / "BASE.torrent").write_bytes(b"d4:infod4:name1:xee")
    (carpeta / "meta.json").write_text(json.dumps({"pasos_hechos": ["torrent"], "path": str(_original.resolve())}),
                                       encoding="utf-8")

    assert base_torrent_de(str(uploadrr), str(ruta)) == carpeta / "BASE.torrent"
    assert base_reutilizable(str(uploadrr), str(ruta))


@pytest.mark.parametrize("ruta_guardada", ["otra", None])
def test_el_base_torrent_de_otro_fichero_con_el_mismo_nombre_no_se_reutiliza(enlace, tmp_path, ruta_guardada):
    """Two library files of the same name share a symlink's `tmp/<nombre>`: the BASE.torrent there is this file's only
    when the meta.json Uploadrr left records this link's target. Otherwise `--base-desde` keeps its sources."""
    _original, ruta = enlace
    otra = tmp_path / "otra" / "Original.mkv"
    otra.parent.mkdir()
    otra.write_bytes(b"x")
    uploadrr = tmp_path / "Uploadrr"
    carpeta = uploadrr / "tmp" / "Original.mkv"
    carpeta.mkdir(parents=True)
    (carpeta / "BASE.torrent").write_bytes(b"d4:infod4:name1:xee")
    meta = {"pasos_hechos": ["torrent"]}
    if ruta_guardada:
        meta["path"] = str(otra.resolve())
    (carpeta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")

    assert not base_reutilizable(str(uploadrr), str(ruta))


def test_las_capturas_alojadas_de_un_enlace_simbolico_van_al_meta_json_de_la_biblioteca(enlace, tmp_path):
    _original, ruta = enlace
    uploadrr = tmp_path / "Uploadrr"
    assert ca._meta_json(str(uploadrr), str(ruta)) == uploadrr / "tmp" / "Original.mkv" / "meta.json"


@pytest.mark.parametrize("de_este", [True, False])
def test_solo_se_guardan_las_capturas_del_tmp_compartido_que_son_de_este_fichero(db_conn, enlace, tmp_path, de_este):
    """Another library file of the same name can leave its screenshots in a symlink's `tmp/<nombre>`: they are stored
    for this upload only when Uploadrr's meta.json there records this link's target."""
    original, ruta = enlace
    otra = tmp_path / "otra" / "Original.mkv"
    otra.parent.mkdir()
    otra.write_bytes(b"y")
    uploadrr = tmp_path / "Uploadrr"
    meta = uploadrr / "tmp" / "Original.mkv" / "meta.json"
    meta.parent.mkdir(parents=True)
    img = {"img_url": "https://i.ibb.co/t/1.png", "raw_url": "https://i.ibb.co/1.png", "web_url": "https://ibb.co/1",
           "local_file": "1.png"}
    meta.write_text(json.dumps({"image_list": {"main": [img], "episodes": {}}, "pasos_hechos": ["screenshots"],
                                "path": str((original if de_este else otra).resolve())}), encoding="utf-8")
    iid = _peli(db_conn, str(original))
    job_id = _trabajo(db_conn, iid, status="completed", prepared_path=str(ruta))

    assert ca.guardar(job_id, str(uploadrr), str(ruta), ca.huellas(str(ruta))) == (1 if de_este else 0)


def test_el_mantenimiento_no_borra_el_tmp_de_un_enlace_simbolico_en_marcha(enlace, isolated_db, tmp_path):
    _original, ruta = enlace
    conn = connect(db_path())
    init_db(conn)
    try:
        uploadrr = tmp_path / "Uploadrr"
        carpeta = uploadrr / "tmp" / "Original.mkv"
        carpeta.mkdir(parents=True)
        ahora = datetime(2026, 11, 1, 4, 0, tzinfo=timezone.utc)
        viejo = (ahora - timedelta(days=30)).timestamp()
        os.utime(carpeta, (viejo, viejo))
        set_setting(conn, "uploadrr.path", str(uploadrr))
        # The library path as Radarr reports it may have another name: the running upload's tmp is still protected.
        conn.execute("INSERT INTO upload_jobs(title, path, status, prepared_path) VALUES ('t', ?, 'running', ?)",
                     ("/media/Otro nombre.mkv", str(ruta)))
        conn.commit()

        assert mant.podar_tmp_de_uploadrr(conn, 7, ahora) == 0
        assert carpeta.exists()
    finally:
        conn.close()


def _qbit(monkeypatch, conn, torrents):
    set_setting(conn, "qbit.url", "http://qbit.local:8080")
    conn.commit()
    lista = [{"hash": HASH, "name": "", "save_path": "", "tags": "", "ratio": 0.0, "uploaded": 0,
              "num_complete": None, "num_incomplete": None, "state": "stalledUP", "progress": 1.0, **t}
             for t in torrents]
    monkeypatch.setattr(seeding_qbit, "_torrents", lambda *a, **k: (lista, "", time.time()))


def test_subir_tambien_ve_entero_en_qbittorrent_el_fichero_de_la_biblioteca_de_un_enlace_simbolico(
        db_conn, monkeypatch, enlace):
    """qBittorrent seeds the library file (content_path), not the link: «Subir también a…» and `--base-desde QBIT:`
    take it as that upload's torrent."""
    original, ruta = enlace
    _qbit(monkeypatch, db_conn, [{"content_path": str(original.resolve())}])

    assert seeding_qbit.completo_en_qbit(db_conn, {str(ruta): "eMuwarez"}) == {str(ruta): None}
    assert seeding_qbit.content_infohashes_by_path(db_conn, [str(ruta)])[str(ruta)] == [HASH]


def test_sin_enlace_simbolico_el_fichero_de_la_biblioteca_no_cuenta(db_conn, monkeypatch, enlace, tmp_path):
    """Only a symlink is followed: a regular file in the uploads folder still needs a torrent with it as content."""
    original, _ruta = enlace
    copia = tmp_path / "subidas" / "Copia.mkv"
    copia.write_bytes(b"x")
    _qbit(monkeypatch, db_conn, [{"content_path": str(original.resolve())}])

    assert "no tiene ningún torrent" in seeding_qbit.completo_en_qbit(db_conn, {str(copia): "eMuwarez"})[str(copia)]
    assert seeding_qbit.content_infohashes_by_path(db_conn, [str(copia)])[str(copia)] == []


def test_un_fichero_normal_no_reutiliza_el_base_torrent_de_otro_con_el_mismo_nombre(tmp_path):
    """Uploadrr wipes on --resume a tmp/<nombre> that records another path, for any file: the app doesn't count on
    that BASE.torrent either, so `--base-desde` keeps its sources."""
    duro = tmp_path / "subidas" / "Original.mkv"
    duro.parent.mkdir()
    duro.write_bytes(b"x")
    uploadrr = tmp_path / "Uploadrr"
    carpeta = uploadrr / "tmp" / "Original.mkv"
    carpeta.mkdir(parents=True)
    (carpeta / "BASE.torrent").write_bytes(b"d4:infod4:name1:xee")
    for ruta, esperado in ((tmp_path / "biblioteca" / "Original.mkv", False), (duro, True), (None, True)):
        meta = {"pasos_hechos": ["torrent"], **({"path": str(ruta)} if ruta else {})}
        (carpeta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        assert base_reutilizable(str(uploadrr), str(duro)) is esperado


def test_el_cerrojo_de_tmp_de_la_app_es_el_mismo_que_el_de_uploadrr(tmp_path):
    """The app's copy of Uploadrr's lock path (uploadrr/src/utils/cerrojo_tmp.py) stays the same."""
    from pathlib import Path
    from emuwarez_uploadrr.services.upload_execution.consultas import ruta_cerrojo_tmp
    fuente = (Path(__file__).resolve().parents[1] / "uploadrr" / "src" / "utils" / "cerrojo_tmp.py").read_text()
    assert 'CARPETA = ".cerrojos"' in fuente and "_CIFRAS = 3" in fuente
    assert 'hashlib.sha256(nombre.encode("utf-8", "surrogateescape")).hexdigest()[:_CIFRAS]' in fuente
    import hashlib
    assert ruta_cerrojo_tmp(str(tmp_path), "/x/Peli.mkv") == (
        tmp_path / "tmp" / ".cerrojos" / (hashlib.sha256(b"Peli.mkv").hexdigest()[:3] + ".lock"))


def test_no_se_siembran_capturas_mientras_otro_fichero_del_mismo_nombre_usa_tmp(tmp_path, monkeypatch):
    fcntl = pytest.importorskip("fcntl")
    from emuwarez_uploadrr.services.upload_execution.consultas import ruta_cerrojo_tmp
    uploadrr = tmp_path / "Uploadrr"
    preparado = tmp_path / "uploads" / "Peli.mkv"
    llamadas = []
    monkeypatch.setattr(ca, "_sembrar", lambda job, up, prep: llamadas.append(prep) or "sembrado")
    job = {"id": 2, "reanuda_uploadrr": True, "prepared_path": str(preparado)}

    cerrojo = ruta_cerrojo_tmp(str(uploadrr), str(preparado))
    cerrojo.parent.mkdir(parents=True)
    fd = os.open(cerrojo, os.O_RDWR | os.O_CREAT, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # an Uploadrr process of another Peli.mkv
        assert ca.sembrar(job, str(uploadrr)) is None and llamadas == []
    finally:
        os.close(fd)

    assert ca.sembrar(job, str(uploadrr)) == "sembrado" and llamadas == [str(preparado)]


def test_con_el_cerrojo_ocupado_no_se_escribe_y_las_capturas_caidas_de_este_fichero_paran_la_subida(tmp_path, monkeypatch):
    """While the lock is held nothing is written in tmp/; this file's own dead screenshots stop the job for a retry."""
    fcntl = pytest.importorskip("fcntl")
    from emuwarez_uploadrr.services.upload_execution.consultas import ruta_cerrojo_tmp
    uploadrr = tmp_path / "Uploadrr"
    preparado = tmp_path / "uploads" / "Peli.mkv"
    preparado.parent.mkdir()
    preparado.write_bytes(b"x")
    meta = uploadrr / "tmp" / "Peli.mkv" / "meta.json"
    meta.parent.mkdir(parents=True)
    quitadas = []
    monkeypatch.setattr(ca, "_caidas_entre", lambda conn, urls: quitadas.append(urls) or set(urls))
    job = {"id": 2, "reanuda_uploadrr": True, "prepared_path": str(preparado)}
    url = "https://i.ibb.co/x/a.png"

    cerrojo = ruta_cerrojo_tmp(str(uploadrr), str(preparado))
    cerrojo.parent.mkdir(parents=True)
    fd = os.open(cerrojo, os.O_RDWR | os.O_CREAT, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        meta.write_text(json.dumps({"path": str(tmp_path / "otra" / "Peli.mkv"), "image_list": [{"img_url": url}]}))
        assert ca.sembrar(job, str(uploadrr)) is None and quitadas == []  # another file's state is left alone

        meta.write_text(json.dumps({"path": str(preparado), "image_list": [{"img_url": url}]}))
        with pytest.raises(ca.CapturasSinQuitar):  # this file's dead screenshots: stop, nothing written
            ca.sembrar(job, str(uploadrr))
        assert json.loads(meta.read_text())["image_list"] == [{"img_url": url}]
    finally:
        os.close(fd)

    assert ca.sembrar(job, str(uploadrr)) is not None  # free again: dropped under the lock
    assert json.loads(meta.read_text())["image_list"] == [{}]
