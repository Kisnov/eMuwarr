"""La subida no puede corromper un torrent que siembra el archivo de la biblioteca.

Cada prueba corre dos veces: con mkvmerge/mkvpropedit de verdad sobre MKV
pequeños hechos con ffmpeg (si están instalados), y con los de mentira de
tests/fixtures/mkvtoolnix_falso.py, que es lo que ve el CI. Lo que se comprueba
es lo que importa en el NAS: los bytes y el nombre del original (y de su
hardlink de la descarga) no cambian si lo comparte alguien, y lo que se sube
vive en la carpeta de subidas con el nombre de la release.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.services import upload_queue as uq

TITULO_FUENTE = "Fuente [www.web.com]"
PROPUESTO = "Peli.2024.1080p.WEB-DL.AVC.ESP-ENG-EMU"
FICHERO = "Movie.2024.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO"  # su release, como lo guarda Radarr
REALES = all(shutil.which(t) for t in ("ffmpeg", "mediainfo", "mkvmerge", "mkvpropedit"))


@pytest.fixture(scope="module", params=["reales", "falsos"])
def herramientas(request, tmp_path_factory):
    """mkvtoolnix de verdad, o el de mentira delante en el PATH y sin MediaInfo."""
    if request.param == "reales":
        if not REALES:
            pytest.skip("hacen falta ffmpeg, mediainfo y mkvtoolnix")
        yield request.param
        return
    if os.name == "nt":
        pytest.skip("los binarios de mentira son scripts POSIX")
    binarios = tmp_path_factory.mktemp("bin")
    falso = (Path(__file__).parent / "fixtures" / "mkvtoolnix_falso.py").read_text(encoding="utf-8")
    for nombre, codigo in (("mkvmerge", falso), ("mkvpropedit", falso), ("mediainfo", "import sys; sys.exit(1)\n")):
        (binarios / nombre).write_text(f"#!{sys.executable}\n{codigo}", encoding="utf-8")
        (binarios / nombre).chmod(0o755)
    from emuwarez_uploadrr.services import media_info_service
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PATH", f"{binarios}{os.pathsep}{os.environ.get('PATH', '')}")
        mp.setattr(media_info_service, "mediainfo_available", lambda: False)
        yield request.param


_MKV_FALSO = {
    "container": {"recognized": True, "properties": {"title": TITULO_FUENTE}},
    "tracks": [
        {"id": 0, "type": "video", "codec": "AVC/H.264/MPEG-4p10",
         "properties": {"uid": 11, "pixel_dimensions": "320x180", "default_track": True}},
        {"id": 1, "type": "audio", "codec": "AAC",
         "properties": {"uid": 12, "language": "eng", "audio_channels": 1, "default_track": True}},
        {"id": 2, "type": "audio", "codec": "AC-3",
         "properties": {"uid": 13, "language": "spa", "audio_channels": 1, "default_track": False}},
    ],
}


@pytest.fixture(scope="module")
def mkv_base(herramientas, tmp_path_factory):
    """Vídeo + audio inglés + audio castellano, sin nombres de pista."""
    out = tmp_path_factory.mktemp("mkv") / "base.mkv"
    if herramientas == "falsos":
        out.write_text(json.dumps(_MKV_FALSO), encoding="utf-8")
        return out
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=220:duration=2",
        "-map", "0:v", "-map", "1:a", "-map", "2:a",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-c:a:1", "ac3",
        "-metadata", f"title={TITULO_FUENTE}",
        "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=spa",
        str(out),
    ], check=True, timeout=60)
    return out


def _sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _mkv_info(p) -> dict:
    data = json.loads(subprocess.run(["mkvmerge", "-J", str(p)], capture_output=True, text=True).stdout)
    return {
        "titulo": (data.get("container") or {}).get("properties", {}).get("title"),
        "pistas": [(t["type"], t["properties"].get("language"), t["properties"].get("track_name"))
                   for t in data["tracks"]],
    }


@pytest.fixture
def entorno(isolated_db, tmp_path, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder, uploadrr_contract
    from emuwarez_uploadrr.services.settings import set_setting

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    (tmp_path / "U").mkdir()
    (tmp_path / "U" / "upload.py").write_text("")
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    for k, v in (("emu.api_key", "a"), ("nobs.api_key", "n"), ("tmdb.api_key", "b"), ("uploadrr.path", str(tmp_path / "U"))):
        set_setting(conn, k, v)
    conn.commit()
    return {"conn": conn, "tmp": tmp_path, "uploads": tmp_path / "uploads"}


def _modo(entorno, modo: str) -> None:
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], "remux.track_mode", modo)
    entorno["conn"].commit()


def _reflink(como: str):
    """Sustituto de upload_folder.clone: "copia" hace de reflink (inodo
    propio, mismos bytes) y "no" falla como en ext4/tmpfs."""
    def clone(origen, destino, **_kw):
        if como == "no":
            raise OSError(errno.EOPNOTSUPP, "Operation not supported")
        shutil.copyfile(origen, destino)
    return clone


def _pelicula(entorno, mkv_base, *, carpeta: Path, nombre="Peli (2024) WEBDL-1080p.mkv", semilla=True):
    """Una película de la biblioteca. Con `semilla`, además un hardlink en la
    carpeta de descargas: el torrent que la sigue sembrando."""
    carpeta.mkdir(parents=True, exist_ok=True)
    f = carpeta / nombre
    shutil.copyfile(mkv_base, f)
    seed = None
    if semilla:
        (entorno["tmp"] / "downloads").mkdir(exist_ok=True)
        seed = entorno["tmp"] / "downloads" / "Peli.2024.WEB.mkv"
        os.link(f, seed)
    conn = entorno["conn"]
    iid = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      path, size_bytes, tmdb_id, resolution, raw_json, updated_at)
           VALUES ('movie', 'Peli', 2024, 'Disponible', 'Sin petición', 'No adaptada', ?, ?, '1', '1080p', ?,
                   CURRENT_TIMESTAMP)""", (str(f), f.stat().st_size, json.dumps({"releaseName": FICHERO}))).lastrowid
    now = datetime.now(timezone.utc).isoformat()
    # Con la huella del elemento, como la que guarda el asistente: sin ella sería de reglas
    # viejas y la cola la rehará en vez de usar PROPUESTO.
    from emuwarez_uploadrr.services import nomenclature as nom
    huella = json.dumps({"huella": nom._huella(nom.get_library_item_for_nomenclature(iid, conn=conn))})
    pid = conn.execute(
        """INSERT INTO nomenclature_proposals (library_item_id, status, proposed_title, proposed_torrent_name,
                                               proposed_filename, raw_json, created_at, updated_at)
           VALUES (?, 'valid', 'Peli', ?, ?, ?, ?, ?)""",
        (iid, PROPUESTO.replace(".", " "), PROPUESTO, huella, now, now)).lastrowid
    conn.commit()
    return {"id": iid, "proposal_id": pid, "f": f, "seed": seed}


def _subir(entorno, item_id: int, proposal_id: int | None = None, **columnas) -> dict:
    """Pasa un trabajo por toda la cola, hasta justo antes de arrancar Uploadrr. `columnas`: más de la fila
    (tracker, retry_of_job_id, reutiliza_preparacion…)."""
    from emuwarez_uploadrr.services.upload_execution import _upload_concurrency_gate, get_upload_job_logs
    conn = entorno["conn"]
    jid = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path,
                                    nomenclature_proposal_id, created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', '', '', ?,
                   CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""", (item_id, proposal_id)).lastrowid
    for columna, valor in columnas.items():
        conn.execute(f"UPDATE upload_jobs SET {columna} = ? WHERE id = ?", (valor, jid))
    conn.commit()
    visto, refrescos = {}, []

    def arrancar(job_id, **kw):
        visto.update(dict(conn.execute("SELECT prepared_path, status FROM upload_jobs WHERE id = ?",
                                       (job_id,)).fetchone()))
        return {"error": None}

    with patch("emuwarez_uploadrr.services.upload_execution.start_upload_job", arrancar), \
         patch("emuwarez_uploadrr.services.library.refresh_arr_and_resync",
               lambda c, iid, **k: refrescos.append(iid)):
        uq._run_queued_job(jid)
    if visto:
        _upload_concurrency_gate.release()  # la cola la cede al hilo de Uploadrr, que aquí no existe
    job = dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (jid,)).fetchone())
    logs = [entry["message"] for entry in get_upload_job_logs(jid, conn=conn)["logs"]]
    return {"job": job, "visto": visto, "refrescos": refrescos, "logs": logs, "id": jid}


# ---------------------------------------------------------------------------
# Fichero compartido con un torrent (st_nlink > 1): nunca se escribe en él
# ---------------------------------------------------------------------------

def test_compartido_con_reflink_edita_solo_la_copia(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"] == {"prepared_path": str(destino), "status": "ready"}, r["logs"]
    # El original y su semilla: mismos bytes, mismo nombre.
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes
    assert [p.name for p in peli["f"].parent.iterdir()] == ["Peli (2024) WEBDL-1080p.mkv"]
    assert _mkv_info(peli["f"])["titulo"] == TITULO_FUENTE
    # La copia: inodo propio, con los nombres y el título de eMuwarez.
    assert destino.stat().st_ino != peli["f"].stat().st_ino
    info = _mkv_info(destino)
    assert info["titulo"] == PROPUESTO
    assert all(nombre for _t, _l, nombre in info["pistas"])
    assert any("copia por reflink" in m and "el original no se ha tocado" in m for m in r["logs"])
    assert r["refrescos"] == []          # nada que releer en Radarr/Sonarr
    snapshot = json.loads(r["job"]["remux_snapshot_json"])
    assert snapshot["ordered_tracks"] and "omitida" not in snapshot


def test_the_internal_title_is_the_name_the_file_was_given(entorno, mkv_base, monkeypatch):
    """Another name saved after the one the job pins gives neither its file name nor its internal title."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    conn = entorno["conn"]
    conn.execute("UPDATE nomenclature_proposals SET fields_json = '{}' WHERE id = ?", (movie["proposal_id"],))
    conn.execute(
        """INSERT INTO nomenclature_proposals (library_item_id, status, proposed_title, proposed_torrent_name,
                                               proposed_filename, raw_json, created_at, updated_at)
           SELECT library_item_id, status, 'Otra', 'Otra 2024', 'Otra.2024', raw_json, '9999', '9999'
           FROM nomenclature_proposals WHERE id = ?""", (movie["proposal_id"],))
    conn.commit()

    r = _subir(entorno, movie["id"], movie["proposal_id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    assert _mkv_info(r["visto"]["prepared_path"])["titulo"] == PROPUESTO


def test_compartido_sin_reflink_se_enlaza_tal_cual_y_lo_dice(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert destino.stat().st_ino == peli["f"].stat().st_ino     # enlace duro
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes
    aviso = next(m for m in r["logs"] if "sin reflink" in m)
    assert "los nombres de las pistas" in aviso and "el título interno" in aviso
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "sin reflink"}


def _sin_copias_reflink(entorno, activado: bool) -> None:
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(entorno["conn"], uq.AJUSTE_SIN_COPIAS_REFLINK, "true" if activado else "false")
    entorno["conn"].commit()


def test_con_el_ajuste_apagado_se_sigue_copiando_por_reflink(entorno, mkv_base, monkeypatch):
    """Escrito a "false" es lo mismo que sin escribir: la copia por reflink de siempre."""
    from emuwarez_uploadrr.services import upload_folder
    clones = []
    copia = _reflink("copia")
    monkeypatch.setattr(upload_folder, "clone", lambda o, d, **_kw: (clones.append(d), copia(o, d)))
    _modo(entorno, "solo_renombrar")
    _sin_copias_reflink(entorno, False)
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert clones == [str(destino)]
    assert destino.stat().st_ino != peli["f"].stat().st_ino
    assert _mkv_info(destino)["titulo"] == PROPUESTO
    assert any("copia por reflink" in m for m in r["logs"])
    assert not any("No hacer nunca copias reflink" in m for m in r["logs"])


def test_con_el_ajuste_encendido_nunca_se_copia_y_se_enlaza_tal_cual(entorno, mkv_base, monkeypatch):
    """Aunque el reflink funcione, el ajuste lo prohíbe: se omiten las ediciones,
    va un enlace duro y el aviso dice que es por el ajuste."""
    from emuwarez_uploadrr.services import upload_folder
    clones = []
    monkeypatch.setattr(upload_folder, "clone", lambda o, d, **_kw: clones.append(d))
    _modo(entorno, "solo_renombrar")
    _sin_copias_reflink(entorno, True)
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert clones == []
    assert destino.stat().st_ino == peli["f"].stat().st_ino     # enlace duro
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes
    assert _mkv_info(peli["f"])["titulo"] == TITULO_FUENTE
    aviso = next(m for m in r["logs"] if "No hacer nunca copias reflink" in m)
    assert "enlaces duros" in aviso
    assert "los nombres de las pistas" in aviso and "el título interno" in aviso
    assert any("enlace duro" in m and "el original no se ha tocado" in m for m in r["logs"])
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "sin reflink por el ajuste"}


def test_con_el_ajuste_encendido_lo_no_compartido_se_edita_en_su_sitio(entorno, mkv_base, monkeypatch):
    """El ajuste solo quita la copia: un archivo con un solo enlace se edita como siempre."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    _sin_copias_reflink(entorno, True)
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert _mkv_info(peli["f"])["titulo"] == PROPUESTO
    assert destino.stat().st_ino == peli["f"].stat().st_ino
    assert not any("No hacer nunca copias reflink" in m for m in r["logs"])


def test_compartido_con_reflink_de_verdad_o_sin_el(entorno, mkv_base):
    """Sin sustitutos: en btrfs/XFS sale una copia por reflink; en el overlay o
    tmpfs del contenedor, un enlace duro con el aviso. El original, igual siempre."""
    from emuwarez_uploadrr.services.upload_folder import clone
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])
    try:
        clone(str(peli["f"]), str(entorno["tmp"] / "prueba.mkv"))
        hay_reflink = True
    except OSError:
        hay_reflink = False

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes
    if hay_reflink:
        assert destino.stat().st_ino != peli["f"].stat().st_ino
        assert _mkv_info(destino)["titulo"] == PROPUESTO
        assert any("copia por reflink" in m for m in r["logs"])
    else:
        assert destino.stat().st_ino == peli["f"].stat().st_ino
        assert any("sin reflink" in m for m in r["logs"])


def test_compartido_no_se_reordena(entorno, mkv_base, monkeypatch):
    """Reordenar reescribe el fichero entero: ni en el original compartido ni
    con una copia completa."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes
    assert any("no se reordenan las pistas" in m for m in r["logs"])
    # La copia conserva el orden del original (inglés primero) y sí lleva nombres.
    assert [lang for t, lang, _n in _mkv_info(destino)["pistas"] if t == "audio"] == ["eng", "spa"]
    assert not list(peli["f"].parent.glob("*.part"))


def test_si_falla_la_edicion_de_la_copia_se_borra_y_se_enlaza(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder, mkv_title
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    monkeypatch.setattr(mkv_title, "apply_internal_title_update",
                        lambda *a, **k: {"status": "error", "errors": ["Error: disco lleno"]})
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert destino.stat().st_ino == peli["f"].stat().st_ino
    assert _sha(destino) == antes
    assert any("falló la edición de la copia (Error: disco lleno)" in m for m in r["logs"])


# ---------------------------------------------------------------------------
# Fichero que no comparte nadie (st_nlink == 1)
# ---------------------------------------------------------------------------

def test_sin_compartir_pistas_y_titulo_en_el_original_y_un_enlace_duro(entorno, mkv_base, monkeypatch):
    """Con un solo enlace todo se edita en el sitio (Jellyfin no lee el título) y
    a subidas va un enlace duro: no hace falta copia. El nombre no cambia."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    inodo = peli["f"].stat().st_ino

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    info = _mkv_info(peli["f"])
    assert [p.name for p in peli["f"].parent.iterdir()] == ["Peli (2024) WEBDL-1080p.mkv"]
    assert peli["f"].stat().st_ino == inodo
    assert all(nombre for _t, _l, nombre in info["pistas"])      # renombradas en el sitio
    assert info["titulo"] == PROPUESTO                              # y el título también
    assert destino.stat().st_ino == inodo                           # enlace duro
    assert any("pistas editadas en el original" in m and "título interno puesto en el archivo" in m
               and "enlace duro" in m for m in r["logs"])
    assert not any("sin reflink" in m for m in r["logs"])
    assert r["refrescos"] == [peli["id"]]                           # Radarr relee el archivo


def test_sin_compartir_se_reordena_y_se_barren_los_restos(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    carpeta = peli["f"].parent
    viejo, reciente = carpeta / "tmpabcdefgh.mkv.part", carpeta / "tmpzzzzzzzz.mkv.part"
    propio = carpeta / "Peli (2024) WEBDL-1080p.remux.mkv.part"
    for f in (viejo, reciente, propio):
        f.write_bytes(b"resto")
    hace_3h = time.time() - 3 * 3600
    os.utime(viejo, (hace_3h, hace_3h))

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    assert [lang for t, lang, _n in _mkv_info(peli["f"])["pistas"] if t == "audio"] == ["spa", "eng"]
    assert _mkv_info(peli["f"])["titulo"] == PROPUESTO
    # El de un intento matado y el propio, fuera; el de otro remux en marcha, no.
    assert sorted(p.name for p in carpeta.iterdir()) == ["Peli (2024) WEBDL-1080p.mkv", "tmpzzzzzzzz.mkv.part"]
    assert (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").stat().st_ino == peli["f"].stat().st_ino


def test_sin_espacio_para_reordenar_falla_antes_con_los_numeros(entorno, mkv_base, monkeypatch):
    from collections import namedtuple
    from emuwarez_uploadrr.services import mkv_remux
    uso = namedtuple("uso", "total used free")
    monkeypatch.setattr(mkv_remux.shutil, "disk_usage", lambda p: uso(10**9, 10**9, 0))
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["job"]["status"] == "failed"
    assert "No hay espacio para reordenar" in r["job"]["error_message"]
    assert "GB" in r["job"]["error_message"]
    assert _sha(peli["f"]) == antes
    assert not list(peli["f"].parent.glob("*.part"))


# ---------------------------------------------------------------------------
# Ninguno, reintentos y borrado
# ---------------------------------------------------------------------------

def test_ninguno_no_toca_ni_las_pistas_ni_el_titulo(entorno, mkv_base):
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert _sha(peli["f"]) == antes and destino.stat().st_ino == peli["f"].stat().st_ino
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "Ninguno"}
    assert r["refrescos"] == []


def test_reintentar_no_suma_enlaces_ni_copias(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    for _ in range(2):
        r = _subir(entorno, peli["id"], peli["proposal_id"])
        assert r["visto"]["status"] == "ready", r["logs"]
        entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (r["id"],))
        entorno["conn"].commit()

    assert os.listdir(entorno["uploads"] / "EMU") == [f"{FICHERO}.mkv"]
    assert peli["f"].stat().st_nlink == 3          # biblioteca, semilla y el enlace de subidas
    assert _sha(peli["f"]) == antes


def test_borrar_la_subida_solo_quita_lo_de_la_carpeta_de_subidas(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])
    r = _subir(entorno, peli["id"], peli["proposal_id"])
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (r["id"],))
    entorno["conn"].commit()

    assert delete_upload_job(r["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=entorno["conn"])["ok"]

    assert os.listdir(entorno["uploads"] / "EMU") == []
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes


# ---------------------------------------------------------------------------
# Un archivo que ya está en la carpeta de subidas (instancias "Up")
# ---------------------------------------------------------------------------

def test_en_la_carpeta_de_subidas_se_renombra_y_se_titula_en_su_sitio(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["uploads"] / "Peli (2024)", semilla=False)
    inodo = peli["f"].stat().st_ino

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    renombrado = entorno["uploads"] / "Peli (2024)" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert [p.name for p in renombrado.parent.iterdir()] == [renombrado.name]
    assert renombrado.stat().st_ino == inodo
    assert _mkv_info(renombrado)["titulo"] == PROPUESTO           # título en su sitio
    assert (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").stat().st_ino == inodo
    fila = entorno["conn"].execute("SELECT path, nomenclature_status FROM library_items WHERE id = ?",
                                   (peli["id"],)).fetchone()
    assert fila["path"] == str(renombrado) and fila["nomenclature_status"] == "Correcta"
    assert r["refrescos"] == [peli["id"]]


@pytest.mark.parametrize("apuntada", ["{pack}", "{pack}/", "{uploads}/./{nombre}"])
def test_no_se_renombra_un_capitulo_del_pack_que_sembraba_una_subida_borrada(entorno, mkv_base, monkeypatch,
                                                                            apuntada):
    """Sin fila, el rastro es enlaces_sembrados_sin_fila (la borrada lo compartía con otra subida)."""
    from emuwarez_uploadrr.database import set_json_state
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    pack = entorno["uploads"] / "Serie S01 2020 1080p WEB-DL"
    peli = _pelicula(entorno, mkv_base, carpeta=pack, nombre="Serie.S01E01.mkv", semilla=False)
    set_json_state(entorno["conn"], ENLACES_SEMBRADOS_SIN_FILA,
                   [apuntada.format(pack=pack, uploads=entorno["uploads"], nombre=pack.name)])
    entorno["conn"].commit()

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert sorted(os.listdir(pack)) == ["Serie.S01E01.mkv"], r["logs"]
    assert any("una subida borrada de la lista siembra desde ahí" in m for m in r["logs"])


def test_con_la_carpeta_de_subidas_abarcando_la_biblioteca_no_se_renombra_ni_se_prepara(entorno, mkv_base, monkeypatch):
    """UPLOADRR_UPLOADS_DIR=/data: todo el original de Radarr contaba como «en la carpeta de subidas» y se renombraba."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(entorno["tmp"]))     # the whole allowed root
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["job"]["status"] == "failed" and r["visto"] == {}
    assert "UPLOADRR_UPLOADS_DIR" in r["job"]["error_message"]
    assert [p.name for p in peli["f"].parent.iterdir()] == ["Peli (2024) WEBDL-1080p.mkv"]
    assert not (entorno["tmp"] / f"{FICHERO}.mkv").exists()


def test_no_se_renombra_un_capitulo_de_un_pack_que_siembra_otra_subida(entorno, mkv_base, monkeypatch):
    """La subida del pack apunta a su carpeta, no al fichero: renombrarlo se lo quitaba al torrent del pack."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    pack = entorno["uploads"] / "Serie S01 2020 1080p WEB-DL"
    peli = _pelicula(entorno, mkv_base, carpeta=pack, nombre="Serie.S01E01.mkv", semilla=False)
    conn = entorno["conn"]
    sembradora = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path,
                                    created_at, updated_at)
           VALUES (?, 'completed', 'completed', 'Pack', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (peli["id"], str(pack))).lastrowid
    conn.commit()

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert sorted(os.listdir(pack)) == ["Serie.S01E01.mkv"], r["logs"]
    assert any(f"la subida #{sembradora} siembra desde ahí" in m for m in r["logs"])


# ---------------------------------------------------------------------------
# Un pack desde la biblioteca (/data/media), de punta a punta
# ---------------------------------------------------------------------------

def _temporada(entorno, mkv_base) -> dict:
    """Una temporada de Sonarr en media/, cada capítulo con su hardlink en downloads/."""
    conn = entorno["conn"]
    carpeta = entorno["tmp"] / "media" / "Serie (2020)" / "Season 1"
    carpeta.mkdir(parents=True)
    (entorno["tmp"] / "downloads").mkdir(exist_ok=True)
    serie = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      updated_at)
           VALUES ('series', 'Serie', 2020, 'Disponible', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)""").lastrowid
    temporada = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      parent_id, season_number, updated_at)
           VALUES ('season', 'Serie - Temporada 1', 2020, 'Disponible', 'Sin petición', 'N/A', ?, 1,
                   CURRENT_TIMESTAMP)""", (serie,)).lastrowid
    capitulos = []
    for n in (1, 2):
        f = carpeta / f"Serie (2020) - S01E0{n} - Capítulo {n} WEBDL-1080p.mkv"
        shutil.copyfile(mkv_base, f)
        seed = entorno["tmp"] / "downloads" / f"Serie.S01E0{n}.WEB.mkv"
        os.link(f, seed)
        conn.execute(
            """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                          parent_id, season_number, episode_number, path, quality, resolution,
                                          audio_languages, subtitle_languages, raw_json, updated_at)
               VALUES ('episode', ?, 2020, 'Disponible', 'Sin petición', 'No adaptada', ?, 1, ?, ?,
                       'WEBDL-1080p', '1080p', 'eng/spa', 'spa', ?, CURRENT_TIMESTAMP)""",
            (f"Capítulo {n}", temporada, n, str(f),
             json.dumps({"releaseName": f"Show.S01E0{n}.Title.{n}.1080p.WEB-DL.H.264-GRUPO"})))
        capitulos.append({"f": f, "seed": seed, "sha": _sha(f)})
    conn.commit()
    return {"id": temporada, "carpeta": carpeta, "capitulos": capitulos}


@pytest.mark.parametrize("reflink", ["copia", "no"])
def test_un_pack_de_la_biblioteca_va_a_su_carpeta_con_los_nombres_de_la_release(entorno, mkv_base, monkeypatch,
                                                                              reflink):
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.season_pack import build_season_pack_plan
    monkeypatch.setattr(upload_folder, "clone", _reflink(reflink))
    _modo(entorno, "solo_renombrar")
    pack = _temporada(entorno, mkv_base)

    r = _subir(entorno, pack["id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    plan = build_season_pack_plan(pack["id"], conn=entorno["conn"])
    titulo = json.loads(r["job"]["uploadrr_command_json"])["title"]          # el -mt
    carpeta = Path(r["visto"]["prepared_path"])
    # La carpeta y los capítulos, como la release; el título del torrent, el de eMuwarez.
    assert titulo == plan["season_pack_title"] and titulo.startswith("Serie S01")
    assert carpeta == entorno["uploads"] / "EMU" / "Show.S01.1080p.WEB-DL.H.264-GRUPO"
    assert sorted(os.listdir(carpeta)) == [f"Show.S01E0{n}.Title.{n}.1080p.WEB-DL.H.264-GRUPO.mkv" for n in (1, 2)]
    # La biblioteca y las semillas, intactas: nombres y bytes.
    assert sorted(p.name for p in pack["carpeta"].iterdir()) == [
        "Serie (2020) - S01E01 - Capítulo 1 WEBDL-1080p.mkv", "Serie (2020) - S01E02 - Capítulo 2 WEBDL-1080p.mkv"]
    for cap in pack["capitulos"]:
        assert _sha(cap["f"]) == cap["sha"] and _sha(cap["seed"]) == cap["sha"]
        assert _mkv_info(cap["f"])["titulo"] == TITULO_FUENTE
    inodos = {cap["f"].stat().st_ino for cap in pack["capitulos"]}
    enlazados = {(carpeta / n).stat().st_ino for n in os.listdir(carpeta)}
    if reflink == "copia":
        assert not inodos & enlazados                 # copias con inodo propio
        # El título interno de cada capítulo es el de eMuwarez, no el nombre del fichero.
        assert sorted(_mkv_info(carpeta / n)["titulo"] for n in os.listdir(carpeta)) == sorted(
            os.path.splitext(ep["nombre"])[0] for ep in plan["episodes"])
    else:
        assert enlazados == inodos                    # enlaces duros
    episodios = json.loads(r["job"]["remux_snapshot_json"])["episodes"]
    assert len(episodios) == 2


def test_tras_borrar_el_pack_completado_no_se_rehace_su_carpeta(entorno, mkv_base, monkeypatch):
    """La carpeta del pack entera se borraba (rmtree) y se rehacía, con el torrent viejo aún sembrando de ella."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    pack = _temporada(entorno, mkv_base)
    primera = _subir(entorno, pack["id"])
    carpeta = Path(primera["visto"]["prepared_path"])
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (primera["id"],))
    entorno["conn"].commit()
    _borrar(entorno, primera["id"])
    (carpeta / "extra.nfo").write_text("de la subida borrada")
    antes = {n: (carpeta / n).stat().st_ino for n in os.listdir(carpeta)}

    r = _subir(entorno, pack["id"])

    # The new one goes to a folder of its own, with eMuwarez's name.
    otra = Path(r["visto"]["prepared_path"])
    assert r["visto"]["status"] == "ready" and otra.name.startswith("Serie S01"), r["logs"]
    assert {n: (carpeta / n).stat().st_ino for n in os.listdir(carpeta)} == antes
    for cap in pack["capitulos"]:
        assert cap["f"].stat().st_nlink == 4 and _sha(cap["f"]) == cap["sha"]

    # With that name taken too, nothing is redone.
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (r["id"],))
    entorno["conn"].commit()
    _borrar(entorno, r["id"])
    r = _subir(entorno, pack["id"])
    assert r["job"]["status"] == "failed" and r["visto"] == {}
    assert "ya existe en la carpeta de subidas" in r["job"]["error_message"]


def test_lo_que_sembraba_una_subida_borrada_no_lo_explica_la_fallida_que_lo_compartia(entorno):
    """La de eMuwarez completada se borró y la de N.O.B.S fallida apuntaba al mismo fichero (enlaces_sembrados_sin_fila):
    ese fichero es el del torrent de eMuwarez, no un resto de la fallida."""
    from emuwarez_uploadrr.database import set_json_state
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    conn = entorno["conn"]
    entorno["uploads"].mkdir()
    destino = entorno["uploads"] / "Peli.mkv"
    destino.write_bytes(b"sembrado")
    conn.execute("INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, "
                 "created_at, updated_at) VALUES (NULL, 'failed', 'failed', 'X', '', '', ?, 'x', 'x')", (str(destino),))
    conn.commit()
    assert uq._destino_sin_dueno(conn, str(destino), 999, ["/data/Peli.mkv"]) is False
    set_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA, [str(destino)])
    conn.commit()
    assert uq._destino_sin_dueno(conn, str(destino), 999, ["/data/Peli.mkv"]) is True


@pytest.mark.parametrize("reutilizable", [True, False])
def test_el_reintento_de_la_fallida_que_compartia_el_fichero_de_una_borrada(entorno, mkv_base, monkeypatch,
                                                                             reutilizable):
    """A eMuwarez completada (borrada de la lista) y a N.O.B.S fallida con el mismo fichero: queda en
    enlaces_sembrados_sin_fila. Reintentar la de N.O.B.S reutilizando lo preparado vale; rehacerlo, no: va con otro nombre."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.settings import set_setting
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    conn = entorno["conn"]
    set_setting(conn, "nobs.api_key", "c")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    emu = _subir(entorno, peli["id"], peli["proposal_id"])
    destino = emu["visto"]["prepared_path"]
    nobs = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, tracker,
                                    etapa_parada, remux_snapshot_json, huellas_preparacion_json, created_at, updated_at)
           SELECT library_item_id, 'failed', 'failed', title, path, source_path, prepared_path, 'nobs', ?,
                  remux_snapshot_json, ?, created_at, updated_at FROM upload_jobs WHERE id = ?""",
        ("preflight", emu["job"]["huellas_preparacion_json"] if reutilizable else "{}", emu["id"])).lastrowid
    conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (emu["id"],))
    conn.commit()
    _borrar(entorno, emu["id"])
    assert get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) == [destino]
    inodo = os.stat(destino).st_ino

    r = _subir(entorno, peli["id"], peli["proposal_id"], tracker="nobs", retry_of_job_id=nobs,
               reutiliza_preparacion=1)

    assert os.stat(destino).st_ino == inodo and os.path.samefile(destino, peli["f"])
    if reutilizable:
        assert r["visto"] == {"prepared_path": destino, "status": "ready"}, r["logs"]
        assert any(f"Se reutiliza la preparación de la subida #{nobs}" in m for m in r["logs"])
    else:
        assert r["visto"] == {"prepared_path": str(entorno["uploads"] / "NOBS" / f"{FICHERO}.mkv"), "status": "ready"}, r["logs"]


def test_un_reintento_tras_un_fallo_rehace_lo_que_dejo_su_intento(entorno, mkv_base, monkeypatch):
    """Lo que dejó una subida fallida con su fila sí se rehace: es suyo y nadie lo siembra."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    pack = _temporada(entorno, mkv_base)
    primera = _subir(entorno, pack["id"])
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (primera["id"],))
    entorno["conn"].commit()

    r = _subir(entorno, pack["id"])

    assert r["visto"]["status"] == "ready" and r["visto"]["prepared_path"] == primera["visto"]["prepared_path"]


@pytest.mark.parametrize("como", ["completada", "fallida con el torrent en qBittorrent"])
def test_no_se_rehace_el_enlace_que_siembra_otra_subida(entorno, mkv_base, monkeypatch, como):
    """Quitar ese enlace dejaba el original con un solo enlace: se editaba en el
    sitio y se volvía a enlazar con el mismo nombre, y el torrent sembrado leía
    otros bytes."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import QBIT_AÑADIDO, append_upload_log
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    primera = _subir(entorno, peli["id"], peli["proposal_id"])
    _modo(entorno, "solo_renombrar")       # la segunda sí editaría el original
    conn = entorno["conn"]
    if como == "completada":
        conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (primera["id"],))
    else:
        conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (primera["id"],))
        append_upload_log(primera["id"], "info", QBIT_AÑADIDO, stream="system", conn=conn)
    conn.commit()
    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    sembrado, inodo = _sha(destino), destino.stat().st_ino

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["job"]["status"] == "failed"
    assert f"es de la subida #{primera['id']}" in r["job"]["error_message"]
    assert destino.stat().st_ino == inodo and _sha(destino) == sembrado
    assert _sha(peli["f"]) == sembrado


def _simbolico(origen, destino, *_a):
    """upload_folder._link con la carpeta de subidas en otro disco: EXDEV y un enlace simbólico de verdad."""
    os.symlink(origen, destino)
    return "simbólico"


def test_con_enlace_simbolico_el_original_que_siembra_otra_subida_no_se_edita(entorno, mkv_base, monkeypatch):
    """Un enlace simbólico no suma a st_nlink: el original parecía no compartido y la segunda subida, con otro
    nombre, lo editaba en su sitio mientras la primera lo sembraba a través del enlace."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "_link", _simbolico)
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))     # no reflink across disks
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    conn = entorno["conn"]
    primera = _subir(entorno, peli["id"], peli["proposal_id"])
    conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (primera["id"],))
    conn.execute("UPDATE nomenclature_proposals SET proposed_filename = ?, proposed_torrent_name = ? WHERE id = ?",
                 (PROPUESTO + ".v2", PROPUESTO.replace(".", " ") + " v2", peli["proposal_id"]))
    conn.commit()
    sembrado = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert os.path.islink(sembrado) and peli["f"].stat().st_nlink == 1
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["prepared_path"] == str(entorno["uploads"] / "EMU" / f"{PROPUESTO}.v2.mkv"), r["logs"]
    assert _sha(peli["f"]) == antes and _sha(sembrado) == antes
    assert any("sin reflink" in m for m in r["logs"])
    assert any("enlace simbólico" in m and "el original no se ha tocado" in m for m in r["logs"])
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "sin reflink"}


def _borrar(entorno, job_id: int) -> None:
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    assert delete_upload_job(job_id, confirmation=DELETE_CONFIRMATION_TOKEN, conn=entorno["conn"])["ok"]


def test_tras_borrar_la_subida_completada_no_se_rehace_el_fichero_que_aun_siembra(entorno, mkv_base, monkeypatch):
    """Borrar la fila deja el enlace (qBittorrent lo siembra) sin nadie que lo explique: una subida nueva lo borraba,
    editaba el original, que ya volvía a tener un solo enlace, y lo enlazaba otra vez."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    primera = _subir(entorno, peli["id"], peli["proposal_id"])
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (primera["id"],))
    entorno["conn"].commit()
    _borrar(entorno, primera["id"])
    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    inodo, sembrado = destino.stat().st_ino, _sha(destino)
    assert os.path.samefile(destino, peli["f"]) and peli["f"].stat().st_nlink == 2
    _modo(entorno, "solo_renombrar")       # la nueva editaría el original

    otra = _subir(entorno, peli["id"], peli["proposal_id"])

    # Va con el nombre de eMuwarez; el fichero que siembra, intacto.
    assert otra["visto"] == {"prepared_path": str(entorno["uploads"] / "EMU" / f"{PROPUESTO}.mkv"), "status": "ready"}
    assert destino.stat().st_ino == inodo and _sha(destino) == sembrado and _sha(peli["f"]) == sembrado
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (otra["id"],))
    entorno["conn"].commit()
    _borrar(entorno, otra["id"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])   # y con los dos nombres ocupados, no se rehace nada

    assert r["job"]["status"] == "failed" and r["visto"] == {}
    assert "ya existe en la carpeta de subidas" in r["job"]["error_message"]
    assert r["job"]["prepared_path"] is None          # este intento fallido no lo explica para el siguiente
    assert destino.stat().st_ino == inodo and os.path.samefile(destino, peli["f"])
    assert _sha(destino) == sembrado and _sha(peli["f"]) == sembrado

    os.unlink(destino)                     # qBittorrent ya no lo siembra y el usuario lo borra
    assert _subir(entorno, peli["id"], peli["proposal_id"])["visto"]["status"] == "ready"


def test_un_pack_registrado_que_no_se_puede_mirar_veta_la_edicion_y_uno_que_no_existe_no(entorno, mkv_base,
                                                                                       monkeypatch):
    """Sin poder listar la carpeta del pack no se sabe si un enlace simbólico suyo sirve el original."""
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    conn = entorno["conn"]
    pack = entorno["uploads"] / "Pack S01"
    conn.execute("INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, "
                 "created_at, updated_at) VALUES (?, 'completed', 'completed', 'X', '', '', ?, 'x', 'x')",
                 (peli["id"], str(pack)))
    conn.commit()
    assert uq._motivo_para_no_tocar(str(peli["f"]), conn) is None          # no existe: no siembra nada

    pack.mkdir(parents=True)
    scandir = os.scandir

    def sin_permiso(ruta="."):
        if os.fspath(ruta) == str(pack):
            raise PermissionError(13, "Permission denied", str(pack))
        return scandir(ruta)
    monkeypatch.setattr(os, "scandir", sin_permiso)
    motivo = uq._motivo_para_no_tocar(str(peli["f"]), conn)
    assert motivo and "no se pudo mirar" in motivo and str(pack) in motivo


def test_una_ruta_registrada_que_no_se_puede_consultar_veta_la_edicion(entorno, mkv_base, monkeypatch):
    """Si ni siquiera se puede consultar la ruta (un directorio padre sin permiso) no se da por fichero sin enlace."""
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    conn = entorno["conn"]
    pack = entorno["uploads"] / "Pack S01"
    pack.mkdir(parents=True)
    conn.execute("INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, "
                 "created_at, updated_at) VALUES (?, 'completed', 'completed', 'X', '', '', ?, 'x', 'x')",
                 (peli["id"], str(pack)))
    conn.commit()
    lstat = os.lstat

    def sin_permiso(ruta, *a, **k):
        if os.fspath(ruta) == str(pack):
            raise PermissionError(13, "Permission denied", str(pack))
        return lstat(ruta, *a, **k)
    monkeypatch.setattr(os, "lstat", sin_permiso)
    motivo = uq._motivo_para_no_tocar(str(peli["f"]), conn)
    assert motivo and "no se pudo mirar" in motivo and str(pack) in motivo


def test_un_capitulo_del_pack_sembrado_sin_fila_se_reconoce_por_componentes(entorno):
    """«uploads/./Pack/E01» es del pack «uploads/Pack»; «uploads/Pack2/E01», no."""
    from emuwarez_uploadrr.services.upload_folder import is_within
    raiz = str(entorno["uploads"])
    assert is_within(f"{raiz}/./Pack/E01.mkv", f"{raiz}/Pack")
    assert is_within(f"{raiz}/Pack", f"{raiz}/Pack/")
    assert not is_within(f"{raiz}/Pack2/E01.mkv", f"{raiz}/Pack")
    conn = entorno["conn"]
    conn.execute("INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, "
                 "created_at, updated_at) VALUES (NULL, 'completed', 'completed', 'X', '', '', ?, 'x', 'x')",
                 (f"{raiz}/Pack",))
    conn.commit()
    assert uq._subida_que_lo_usa(conn, f"{raiz}/./Pack/E01.mkv", 999) is not None
    assert uq._subida_que_lo_usa(conn, f"{raiz}/Pack2/E01.mkv", 999) is None


def test_sin_poder_probar_el_enlace_el_original_no_se_edita(entorno, mkv_base, monkeypatch):
    """Con la carpeta de subidas sin poder crearse no se sabe si un enlace simbólico de antes lo siembra."""
    from emuwarez_uploadrr.services import upload_folder
    fichero = entorno["tmp"] / "no-es-carpeta"
    fichero.write_text("x")
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(fichero / "uploads"))   # can't be created
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    assert peli["f"].stat().st_nlink == 1
    antes = _sha(peli["f"])

    assert "no se puede comprobar el enlace" in uq._motivo_para_no_tocar(str(peli["f"]), entorno["conn"])
    _subir(entorno, peli["id"], peli["proposal_id"])

    assert _sha(peli["f"]) == antes


def test_un_enlace_simbolico_de_cuando_la_carpeta_estaba_en_otro_disco_veta_la_edicion(entorno, mkv_base):
    """Hoy la prueba da «duro», pero lo subido antes con enlaces simbólicos sigue sembrando el original."""
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    conn = entorno["conn"]
    for nombre, es_pack in (("suelto.mkv", False), ("Pack S01", True)):
        conn.execute("DELETE FROM upload_jobs")
        destino = entorno["uploads"] / nombre
        if es_pack:
            destino.mkdir(parents=True)
            os.symlink(peli["f"], destino / "Serie.S01E01.mkv")
        else:
            entorno["uploads"].mkdir(exist_ok=True)
            os.symlink(peli["f"], destino)
        conn.execute("INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, "
                     "prepared_path, created_at, updated_at) VALUES (?, 'completed', 'completed', 'X', '', '', ?, "
                     "'x', 'x')", (peli["id"], str(destino)))
        conn.commit()
        assert peli["f"].stat().st_nlink == 1
        assert "enlace simbólico" in uq._motivo_para_no_tocar(str(peli["f"]), conn)
    conn.execute("UPDATE upload_jobs SET status = 'failed'")     # una fallida sin torrent no siembra
    conn.commit()
    assert uq._motivo_para_no_tocar(str(peli["f"]), conn) is None


# ---------------------------------------------------------------------------
# Las demás ramas de _preparar_fichero
# ---------------------------------------------------------------------------

def test_un_archivo_que_no_es_mkv_se_enlaza_sin_tocar(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)",
                     nombre="Peli (2024).mp4", semilla=False)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mp4"
    assert r["visto"]["prepared_path"] == str(destino), r["logs"]
    assert destino.stat().st_ino == peli["f"].stat().st_ino
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "no es MKV"}


def test_sin_poder_leer_las_pistas_no_se_tocan(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder, mkv_remux
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": False, "path": None})
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    assert _sha(peli["f"]) == antes
    assert any("no se tocan las pistas" in m for m in r["logs"])
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "no se leyeron las pistas"}


def test_si_falla_la_edicion_del_original_la_subida_falla(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import mkv_remux
    monkeypatch.setattr(mkv_remux, "apply_remux", lambda *a, **k: {"status": "error", "errors": ["disco lleno"]})
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["job"]["status"] == "failed"
    assert "no se pudieron reordenar/renombrar las pistas: disco lleno" in r["job"]["error_message"]
    assert not list(entorno["uploads"].glob("*/*"))


def test_si_fallan_las_pistas_de_la_copia_se_borra_y_se_enlaza(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder, mkv_remux
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    monkeypatch.setattr(mkv_remux, "apply_remux", lambda *a, **k: {"status": "error", "errors": ["boom"]})
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    destino = entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["status"] == "ready", r["logs"]
    assert destino.stat().st_ino == peli["f"].stat().st_ino and _sha(destino) == antes
    assert any("falló la edición de la copia (boom)" in m for m in r["logs"])
    assert json.loads(r["job"]["remux_snapshot_json"]) == {"omitida": "falló la edición"}


def test_ya_en_su_sitio_y_compartido_no_se_copia_encima(entorno, mkv_base, monkeypatch):
    """En la raíz de subidas y con su nombre final: no hay dónde poner una copia."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["uploads"], nombre=f"{FICHERO}.mkv")
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["prepared_path"] == str(peli["f"]), r["logs"]
    assert _sha(peli["f"]) == antes and _sha(peli["seed"]) == antes
    assert any("no cabe una copia" in m for m in r["logs"])
    assert any("sin enlace: ya está en la carpeta de subidas" in m for m in r["logs"])


def test_si_no_se_puede_renombrar_en_subidas_falla(entorno, mkv_base):
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["uploads"] / "Peli (2024)", semilla=False)
    ocupado = peli["f"].parent / f"{FICHERO}.mkv"
    ocupado.write_bytes(b"otro")

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["job"]["status"] == "failed"
    assert "No se pudo aplicar la nomenclatura" in r["job"]["error_message"]
    assert peli["f"].exists() and ocupado.read_bytes() == b"otro"


def test_si_falla_el_titulo_en_su_sitio_se_avisa_y_se_sigue(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import mkv_title
    monkeypatch.setattr(mkv_title, "apply_internal_title_update",
                        lambda *a, **k: {"status": "error", "errors": ["Error: solo lectura"]})
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["uploads"] / "Peli (2024)", semilla=False)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    assert any("no se pudo poner el título interno: Error: solo lectura" in m for m in r["logs"])


def test_no_se_renombra_en_subidas_lo_que_siembra_otra_subida(entorno, mkv_base):
    """Renombrarlo dejaría a qBittorrent sin el fichero del que siembra."""
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["uploads"] / "Peli (2024)", semilla=False)
    conn = entorno["conn"]
    otra = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, prepared_path, created_at, updated_at)
           VALUES (?, 'completed', 'completed', 'X', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (peli["id"], str(peli["f"]))).lastrowid
    conn.commit()

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    assert peli["f"].exists()                                   # con su nombre de siempre
    assert (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").stat().st_ino == peli["f"].stat().st_ino
    assert any(f"la subida #{otra} siembra desde ahí" in m for m in r["logs"])


def test_borrar_la_subida_no_se_lleva_el_archivo_que_ya_estaba_en_su_sitio(entorno, mkv_base):
    """Sin enlace propio, prepared_path es el archivo del elemento: no es nuestro."""
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["uploads"], nombre=f"{FICHERO}.mkv", semilla=False)
    r = _subir(entorno, peli["id"], peli["proposal_id"])
    assert r["visto"]["prepared_path"] == str(peli["f"]), r["logs"]
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (r["id"],))
    entorno["conn"].commit()

    assert delete_upload_job(r["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=entorno["conn"])["ok"]

    assert peli["f"].exists()


# ---------------------------------------------------------------------------
# One uploads folder per disk (UPLOADRR_EXTRA_UPLOADS_DIRS)
# ---------------------------------------------------------------------------

def _second_disk(entorno, monkeypatch) -> Path:
    """media/ and uploads_b/ become disk B, with uploads_b/ as an extra uploads folder; everything else is disk A,
    with the main one. A link between the two fails with EXDEV, as the kernel does. Call it once the media exists:
    the seeds in downloads/ are linked before."""
    from emuwarez_uploadrr.services import upload_folder
    tmp = entorno["tmp"]
    uploads_b = tmp / "uploads_b"
    uploads_b.mkdir()
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(uploads_b)])
    real_link = os.link

    def disk(path) -> str:
        path = os.path.realpath(path)
        return "b" if any(path.startswith(str(tmp / d) + os.sep) for d in ("media", "uploads_b")) else "a"

    def link(source, target, *args, **kwargs):
        if disk(source) != disk(target):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_link(source, target, *args, **kwargs)
    monkeypatch.setattr(os, "link", link)
    return uploads_b


def test_a_movie_on_another_disk_goes_to_that_disks_uploads_folder(entorno, mkv_base, monkeypatch):
    """With the main uploads folder on disk A and an extra one on disk B, a movie on disk B gets a hard link there
    (renamed and titled like any other), not a symlink in the main one. Deleting the failed upload removes it."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    uploads_b = _second_disk(entorno, monkeypatch)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    destino = uploads_b / "EMU" / f"{FICHERO}.mkv"
    assert r["visto"]["prepared_path"] == str(destino)
    assert destino.stat().st_ino == peli["f"].stat().st_ino              # a hard link, not a symlink
    assert not destino.is_symlink()
    assert any("enlace duro" in m for m in r["logs"])
    assert not (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").exists()

    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (r["id"],))
    entorno["conn"].commit()
    assert delete_upload_job(r["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=entorno["conn"])["ok"]
    assert sorted(os.listdir(uploads_b)) == [".emuwarr-uploads", "EMU"] and peli["f"].exists()


def test_a_movie_on_the_main_disk_stays_in_the_main_folder(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "pelis" / "Peli (2024)", semilla=False)
    _second_disk(entorno, monkeypatch)

    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["visto"]["prepared_path"] == str(entorno["uploads"] / "EMU" / f"{FICHERO}.mkv"), r["logs"]
    assert (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").stat().st_ino == peli["f"].stat().st_ino


def test_a_pack_on_another_disk_goes_whole_to_that_disks_uploads_folder(entorno, mkv_base, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    pack = _temporada(entorno, mkv_base)
    uploads_b = _second_disk(entorno, monkeypatch)

    r = _subir(entorno, pack["id"])

    assert r["visto"]["status"] == "ready", r["logs"]
    carpeta = Path(r["visto"]["prepared_path"])
    assert carpeta.parent == uploads_b / "EMU" and carpeta.name.startswith("Show.S01.")
    assert {(carpeta / n).stat().st_ino for n in os.listdir(carpeta)} == {
        cap["f"].stat().st_ino for cap in pack["capitulos"]}


def test_a_retry_stays_in_the_folder_that_already_holds_the_release(entorno, mkv_base, monkeypatch):
    """If the probe fails on the retry (disk busy, a link limit), the release is not moved to the main folder: it is
    redone where the earlier attempt left it."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "ninguno")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    uploads_b = _second_disk(entorno, monkeypatch)
    primera = _subir(entorno, peli["id"], peli["proposal_id"])
    assert primera["visto"]["prepared_path"] == str(uploads_b / "EMU" / f"{FICHERO}.mkv"), primera["logs"]
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (primera["id"],))
    entorno["conn"].commit()

    def never(source, target, *a, **k):
        raise OSError(errno.EMLINK, "Too many links")
    monkeypatch.setattr(os, "link", never)
    r = _subir(entorno, peli["id"], peli["proposal_id"], retry_of_job_id=primera["id"])

    assert r["visto"]["prepared_path"] == str(uploads_b / "EMU" / f"{FICHERO}.mkv"), r["logs"]


# ---------------------------------------------------------------------------
# An untagged audio track: the checks before queueing know whether its language can be written
# ---------------------------------------------------------------------------

@pytest.fixture
def untagged_mkv(herramientas, mkv_base, tmp_path):
    """mkv_base with its second audio track `und` and named «Castellano»."""
    path = tmp_path / "untagged.mkv"
    if herramientas == "falsos":
        data = json.loads(mkv_base.read_text(encoding="utf-8"))
        data["tracks"][2]["properties"].update(language="und", track_name="Castellano")
        path.write_text(json.dumps(data), encoding="utf-8")
        return path
    shutil.copyfile(mkv_base, path)
    subprocess.run(["mkvpropedit", str(path), "--edit", "track:3", "--set", "language=und", "--set", "name=Castellano"],
                   check=True, capture_output=True)
    return path


SHARED = "lo comparten 2 enlaces duros (un torrent que siembra o una subida anterior)"


@pytest.mark.parametrize("seeded, reflink, no_copies, symlink, reason, fix", [
    (False, "no", False, False, None, None),
    (True, "copia", False, False, None, None),
    (True, "no", False, False, f"{SHARED}. Ponle el idioma con MKVToolNix a una copia y deja esa copia en la biblioteca, "
                               "o quita antes lo que lo comparte.", "file_not_editable"),
    (True, "copia", True, False, f"{SHARED}. Desactiva «No hacer nunca copias reflink» en Configuración y se escribirá en "
                                 "una copia.", "reflink_setting"),
    (False, "no", False, True, "se enlaza con un enlace simbólico (la carpeta de subidas está en otro disco), que no "
                               "cuenta como enlace: puede sembrarlo un torrent. Pon UPLOADRR_UPLOADS_DIR en el mismo disco "
                               "que la biblioteca, o añade una carpeta en ese disco a UPLOADRR_EXTRA_UPLOADS_DIRS.",
     "file_not_editable"),
], ids=["own file", "reflink copy", "no reflink", "reflink off", "another disk"])
def test_the_checks_block_an_untagged_track_only_when_the_job_could_not_tag_it(
        entorno, untagged_mkv, monkeypatch, seeded, reflink, no_copies, symlink, reason, fix):
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    monkeypatch.setattr(upload_folder, "clone", _reflink(reflink))
    _modo(entorno, "solo_renombrar")
    _sin_copias_reflink(entorno, no_copies)
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=seeded)
    before = _sha(movie["f"])
    if symlink:
        def other_disk(*_a, **_k):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        monkeypatch.setattr(upload_folder.os, "link", other_disk)

    check = next(c for c in run_upload_checks(entorno["conn"], movie["id"], scope="content")["checks"]
                 if c["id"] == "idioma_audio")
    assert check["status"] == ("fail" if reason else "ok")
    assert check["message"] == (
        f"La pista de audio 2 no tiene idioma (und) y no se puede escribir en el archivo: {reason}" if reason else "")
    assert check.get("fix") == fix
    # Asking changes nothing: neither the file nor a leftover probe.
    assert _sha(movie["f"]) == before
    assert list(entorno["uploads"].rglob(".prueba-enlace*")) == []

    # The job agrees: where the check blocks, the prepared file would have kept `und`.
    r = _subir(entorno, movie["id"], movie["proposal_id"])
    assert r["job"]["status"] == ("failed" if reason else "ready"), r["logs"]
    if not reason:
        assert _mkv_info(r["visto"]["prepared_path"])["pistas"][2][1] == "spa"


@pytest.mark.parametrize("left_by, status", [("failed", "ok"), ("completed", "fail"), ("nobody", "fail"),
                                             ("another name", "fail")])
def test_the_checks_ignore_the_link_the_job_would_replace(entorno, untagged_mkv, monkeypatch, left_by, status):
    """A failed job leaves its hard link in the uploads folder. Preparing the file again removes it first, so it doesn't
    make the file shared; one that another upload seeds, or that this job wouldn't touch, does."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    folder = entorno["uploads"] / "EMU"
    folder.mkdir(parents=True, exist_ok=True)
    old = folder / ("Otro.mkv" if left_by == "another name" else f"{FICHERO}.mkv")
    os.link(movie["f"], old)
    if left_by != "nobody":
        entorno["conn"].execute(
            """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path,
                                        created_at, updated_at)
               VALUES (?, ?, 'x', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
            (movie["id"], "completed" if left_by == "completed" else "failed", str(old)))
        entorno["conn"].commit()

    check = next(c for c in run_upload_checks(entorno["conn"], movie["id"], scope="content")["checks"]
                 if c["id"] == "idioma_audio")
    assert check["status"] == status
    assert (SHARED in check["message"]) == (status == "fail")

    # The job agrees.
    r = _subir(entorno, movie["id"], movie["proposal_id"])
    assert r["job"]["status"] == ("ready" if status == "ok" else "failed"), r["logs"]
    if status == "ok":
        assert _mkv_info(r["visto"]["prepared_path"])["pistas"][2][1] == "spa"


@pytest.mark.parametrize("change", [None, "same tracker", "original replaced", "another language", "untagged there"])
def test_the_checks_count_the_tagged_copy_another_tracker_prepared(entorno, untagged_mkv, monkeypatch, change):
    """The first upload tagged a reflink copy and the setting was turned off later: the second tracker shares that file
    and writes nothing, so the untagged original doesn't block it. If it would not be shared, it does."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    picked = {"remux_overrides_json": _picked(entorno, movie, "cat")} if change == "another language" else {}
    first = _subir(entorno, movie["id"], movie["proposal_id"], **picked)
    assert first["job"]["status"] == "ready", first["logs"]
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed', torrent_subido = 1 WHERE id = ?", (first["id"],))
    entorno["conn"].commit()
    # With copies still allowed, only what is already there can block: it goes as it is, it isn't written again.
    _sin_copias_reflink(entorno, change in (None, "same tracker"))
    prepared = Path(first["visto"]["prepared_path"])
    if change == "original replaced":
        os.utime(movie["f"], (1, 1))
    elif change == "untagged there":  # left by a version that let it through
        prepared.unlink()
        shutil.copyfile(untagged_mkv, prepared)
    tracker = "emu" if change == "same tracker" else "nobs"

    check = next(c for c in run_upload_checks(entorno["conn"], movie["id"], scope="content",
                                               tracker=tracker)["checks"] if c["id"] == "idioma_audio")
    blocked = change not in (None, "original replaced")  # another original is prepared apart, under a name of its own
    assert (check["status"], check.get("fix")) == (
        "fail" if blocked else "ok", "reflink_setting" if change == "same tracker" else None)
    if change == "another language":
        assert check["message"] == (
            f"«{prepared.name}» ya está preparado para la subida #{first['id']} con el audio en ENG / CAT, no en "
            "ENG / ESP, y retocarlo rompería ese torrent. Elige los mismos idiomas.")
        return  # the job shares the file whatever was chosen
    if change == "untagged there":
        assert "la pista de audio 2 no tiene idioma (und) en el archivo que siembra" in check["message"]

    # The job agrees.
    second = _subir(entorno, movie["id"], movie["proposal_id"], tracker=tracker)
    assert second["job"]["status"] == ("failed" if blocked else "ready"), second["logs"]
    if not blocked:
        assert upload_folder.same_content(second["visto"]["prepared_path"], first["visto"]["prepared_path"]) == (
            change is None)


@pytest.mark.parametrize("left_in, uncertain", [("EMU", False), ("", False), ("EMU", True)])
def test_what_a_failed_try_left_for_another_tracker_does_not_block_the_tags(
        entorno, untagged_mkv, monkeypatch, left_in, uncertain):
    """Its hard link, in that tracker's folder or in the uploads folder itself, is removed first, and the checks know.
    Not when that upload may be on its tracker: it could still be sent to qBittorrent."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import comun
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    monkeypatch.setattr(comun, "resultado_incierto", lambda _job: uncertain)
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    old = entorno["uploads"] / left_in / f"{FICHERO}.mkv"
    old.parent.mkdir(parents=True, exist_ok=True)
    os.link(movie["f"], old)
    entorno["conn"].execute(
        """INSERT INTO upload_jobs (library_item_id, tracker, status, stage, title, path, source_path, prepared_path,
                                     created_at, updated_at)
            VALUES (?, 'emu', 'failed', 'x', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (movie["id"], str(old)))
    entorno["conn"].commit()

    assert _language_check(entorno, movie["id"], tracker="nobs")["status"] == ("fail" if uncertain else "ok")
    assert old.exists()  # asking changes nothing
    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")
    assert r["job"]["status"] == ("failed" if uncertain else "ready"), r["logs"]
    assert old.exists() == uncertain
    if not uncertain:
        assert _mkv_info(r["visto"]["prepared_path"])["pistas"][2][1] == "spa"


def _with_stat(real, stat, monkeypatch):
    """`real` with os.stat replaced only while it runs: everything else sees the true one."""
    def run(*args):
        with monkeypatch.context() as m:
            m.setattr(os, "stat", stat)
            return real(*args)
    return run


def test_a_symlink_a_deleted_upload_left_in_another_trackers_folder_is_seen(entorno, mkv_base, monkeypatch):
    """That folder is a mount of its own, so it got a symlink; this one gets hard links and no row says who seeds."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    before = _sha(movie["f"])
    (entorno["uploads"] / "EMU").mkdir(parents=True)
    real_stat = os.stat

    def mounted(path, *a, **k):
        seen = real_stat(path, *a, **k)
        return os.stat_result((*seen[:2], seen.st_dev + 1, *seen[3:]), {}) if str(path).endswith("/uploads/EMU") else seen
    monkeypatch.setattr(upload_folder, "_several_disks", _with_stat(upload_folder._several_disks, mounted, monkeypatch))
    os.symlink(movie["f"], entorno["uploads"] / "EMU" / "Otro.mkv")

    r = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")
    assert r["job"]["status"] == "ready", r["logs"]
    assert _sha(movie["f"]) == before


def test_a_retry_with_its_own_corrections_does_not_take_another_trackers_file(entorno, untagged_mkv, monkeypatch):
    """Its first try could not write them and linked the original, the very file the other upload seeds."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    _sent(entorno, first)
    prepared = Path(first["visto"]["prepared_path"])
    corrections = _picked(entorno, movie, "spa")
    second = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs", remux_overrides_json=corrections)
    own = Path(second["visto"]["prepared_path"])
    own.unlink()
    os.link(prepared, own)
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed', huellas_preparacion_json = "
                            "(SELECT huellas_preparacion_json FROM upload_jobs WHERE id = ?) WHERE id = ?",
                            (first["id"], second["id"]))
    entorno["conn"].commit()

    again = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs", remux_overrides_json=corrections,
                   retry_of_job_id=second["id"])
    assert again["job"]["status"] == "ready", (again["job"]["error_message"], again["logs"])
    assert not upload_folder.same_content(again["visto"]["prepared_path"], str(prepared))
    assert "A mano" in _mkv_info(again["visto"]["prepared_path"])["pistas"][2]


def test_what_already_went_to_this_tracker_is_not_shared_with_it(entorno, mkv_base):
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    for tracker in ("emu", "nobs"):
        _sent(entorno, _subir(entorno, movie["id"], movie["proposal_id"], tracker=tracker))
    files = [(movie["id"], str(movie["f"]), f"{FICHERO}.mkv")]
    for tracker, shared in (("nobs", False), ("dark", True)):
        target, named = uq.planned_preparation(entorno["conn"], movie["id"], tracker, files)
        assert uq.shared_preparation(entorno["conn"], target, movie["id"], tracker, named) == (shared, None)


def test_a_batch_judges_the_file_by_the_tracker_that_will_get_it(entorno, untagged_mkv, monkeypatch):
    """With the real checks: eMuwarez already has the torrent of a failed upload, so it gets nothing, and by its rules
    the untagged original would be refused; the other tracker shares the tagged copy that upload prepared."""
    from emuwarez_uploadrr.services import batches, upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    conn = entorno["conn"]
    conn.execute("UPDATE library_items SET audio_languages = 'eng / spa' WHERE id = ?", (movie["id"],))
    conn.execute("UPDATE nomenclature_proposals SET source = 'WEB-DL' WHERE id = ?", (movie["proposal_id"],))
    conn.execute("UPDATE upload_jobs SET status = 'failed', stage = 'failed', torrent_subido = 1 WHERE id = ?",
                 (first["id"],))
    conn.commit()
    _sin_copias_reflink(entorno, True)
    ready = {t: run_upload_checks(conn, movie["id"], scope="content", tracker=t)["ready"] for t in ("emu", "nobs")}
    assert ready == {"emu": False, "nobs": True}

    r = batches.enqueue_batch(conn, [{"item_id": movie["id"], "checks": {"ready": True, "checks": []}}],
                              ["emu", "nobs"])

    assert [(x["tracker"], x["status"]) for x in r["resultados"]] == [("emu", "blocked"), ("nobs", "queued")], r


def _language_check(entorno, item_id: int, **kw) -> dict:
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    return next(c for c in run_upload_checks(entorno["conn"], item_id, scope="content", **kw)["checks"]
                if c["id"] == "idioma_audio")


@pytest.mark.parametrize("new_title", [False, True])
def test_the_checks_see_the_name_a_retry_keeps(entorno, untagged_mkv, monkeypatch, new_title):
    """The failed try left its hard link under the name it had then, and the release's name is known now. The retry
    keeps that name (another title doesn't), so the link is its own and the file isn't shared."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("no"))
    conn = entorno["conn"]
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    conn.execute("UPDATE library_items SET raw_json = '{}', english_title = 'Movie' WHERE id = ?", (movie["id"],))
    conn.commit()
    _modo(entorno, "ninguno")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    assert first["job"]["status"] == "failed" and first["job"]["prepared_path"], first["logs"]
    _modo(entorno, "solo_renombrar")
    conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps({"releaseName": FICHERO}), movie["id"]))
    if new_title:
        conn.execute("UPDATE nomenclature_proposals SET proposed_torrent_name = 'Otro título 2024' WHERE id = ?",
                     (movie["proposal_id"],))
    conn.commit()

    check = _language_check(entorno, movie["id"])
    assert check["status"] == ("fail" if new_title else "ok"), check
    r = _subir(entorno, movie["id"], movie["proposal_id"], retry_of_job_id=first["id"])
    assert r["job"]["status"] == ("failed" if new_title else "ready"), r["logs"]


def test_the_checks_try_the_copy_in_the_folder_the_job_would_use(entorno, untagged_mkv, monkeypatch):
    """A failed try left its symlink in the main folder, on another disk; the folder on the file's disk came later. The
    retry stays in the first one, where no copy can be made."""
    from emuwarez_uploadrr.services import upload_folder
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    extra = _second_disk(entorno, monkeypatch)

    def clone(source, target, **_kw):
        if not os.path.abspath(target).startswith(f"{extra}{os.sep}"):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        shutil.copyfile(source, target)
    monkeypatch.setattr(upload_folder, "clone", clone)
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [])
    _modo(entorno, "solo_renombrar")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    assert first["job"]["status"] == "failed", first["logs"]
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(extra)])

    check = _language_check(entorno, movie["id"])
    left = first["job"]["prepared_path"]
    assert check["status"] == "fail" and f"Borra «{left}», que dejó un intento anterior" in check["message"], check
    retry = _subir(entorno, movie["id"], movie["proposal_id"], retry_of_job_id=first["id"])
    assert retry["job"]["status"] == "failed", retry["logs"]
    os.unlink(left)  # what the check asks for
    assert _language_check(entorno, movie["id"])["status"] == "ok"
    done = _subir(entorno, movie["id"], movie["proposal_id"], retry_of_job_id=retry["id"])
    assert done["job"]["status"] == "ready", done["logs"]


def test_no_copy_fits_where_the_file_already_is(entorno, untagged_mkv, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    file = entorno["uploads"] / f"{FICHERO}.mkv"
    file.parent.mkdir(exist_ok=True)
    shutil.copyfile(untagged_mkv, file)
    os.link(file, entorno["tmp"] / "seed.mkv")
    assert uq.why_tags_stay_unwritten(str(file), entorno["conn"], str(file))["fix"] == "file_not_editable"
    assert uq.why_tags_stay_unwritten(str(file), entorno["conn"], str(file.with_name("otro.mkv"))) is None


def test_a_copy_is_tried_even_before_the_uploads_folder_exists(entorno, untagged_mkv, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    shutil.rmtree(entorno["uploads"], ignore_errors=True)
    assert upload_folder.can_clone(str(untagged_mkv)) is True
    assert list(entorno["uploads"].iterdir()) == []


@pytest.fixture
def unnamed_mkv(herramientas, untagged_mkv):
    """untagged_mkv without the name either: nothing in the file says the language."""
    if herramientas == "falsos":
        data = json.loads(untagged_mkv.read_text(encoding="utf-8"))
        data["tracks"][2]["properties"].pop("track_name")
        untagged_mkv.write_text(json.dumps(data), encoding="utf-8")
    else:
        subprocess.run(["mkvpropedit", str(untagged_mkv), "--edit", "track:3", "--delete", "name"], check=True,
                       capture_output=True)
    return untagged_mkv


def _picked(entorno, movie, language) -> str:
    """The language chosen for the untagged track and a name by hand, as the browser sends them back."""
    from emuwarez_uploadrr.services import mkv_remux
    seen = mkv_remux.build_remux_plan(movie["id"], conn=entorno["conn"])["ordered_tracks"]
    [track] = [p for p in seen if p["type"] == "audio" and p["language"] == "und"]
    track["uid"] = float(track["uid"])
    return json.dumps(mkv_remux.fijar_pistas({track["id"]: {"language": language, "new_name": "A mano"}}, seen))


def _sent(entorno, job) -> None:
    assert job["job"]["status"] == "ready", job["logs"]
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed', torrent_subido = 1 WHERE id = ?", (job["id"],))
    entorno["conn"].commit()


def _check_choosing(entorno, movie, language) -> dict:
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    return next(c for c in run_upload_checks(entorno["conn"], movie["id"], scope="content", tracker="nobs",
                                             ajustes={"idiomas": {"2": language}})["checks"] if c["id"] == "idioma_audio")


@pytest.mark.parametrize("first, again, fix", [("spa", "spa", None), ("ita", "spa", "reflink_setting")])
def test_the_checks_see_the_copy_prepared_with_the_same_chosen_language(
        entorno, unnamed_mkv, monkeypatch, first, again, fix):
    """The checks only get the languages, by position; the first job also carries the names from the browser. With the
    same languages the second tracker shares its file; with others it needs a copy of its own, now off."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, unnamed_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    job = _subir(entorno, movie["id"], movie["proposal_id"], remux_overrides_json=_picked(entorno, movie, first))
    _sent(entorno, job)
    _sin_copias_reflink(entorno, True)

    check = _check_choosing(entorno, movie, again)
    assert (check["status"], check.get("fix")) == ("fail" if fix else "ok", fix), check
    second = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs",
                    remux_overrides_json=_picked(entorno, movie, again))
    assert second["job"]["status"] == ("failed" if fix else "ready"), second["logs"]
    if not fix:
        assert upload_folder.same_content(second["visto"]["prepared_path"], job["visto"]["prepared_path"])


@pytest.mark.parametrize("first, no_copies", [("ita", False), (None, True)], ids=["own copy", "copies off"])
def test_the_checks_know_a_choice_wins_over_the_track_name(entorno, untagged_mkv, monkeypatch, first, no_copies):
    """«Castellano» and Castilian chosen by hand: the job takes it as a correction, so it doesn't share the file of the
    upload that chose something else or nothing, and the checks must not think it does."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    job = _subir(entorno, movie["id"], movie["proposal_id"],
                 **({"remux_overrides_json": _picked(entorno, movie, first)} if first else {}))
    _sent(entorno, job)
    _sin_copias_reflink(entorno, no_copies)

    check = _check_choosing(entorno, movie, "spa")
    second = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs",
                    remux_overrides_json=_picked(entorno, movie, "spa"))
    assert (check["status"], second["job"]["status"]) == (("fail", "failed") if no_copies else ("ok", "ready")), (
        check, second["logs"])
    if not no_copies:
        assert not upload_folder.same_content(second["visto"]["prepared_path"], job["visto"]["prepared_path"])
        assert _mkv_info(second["visto"]["prepared_path"])["pistas"][2][1] == "spa"


@pytest.mark.parametrize("modo", ["solo_renombrar", "reordenar_y_renombrar"])
def test_two_trackers_queued_with_the_same_corrections_share_the_file(entorno, unnamed_mkv, monkeypatch, modo):
    """The first one edits the original, and may reorder it: the second one's track ids are from before."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, modo)
    movie = _pelicula(entorno, unnamed_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    corrections = _picked(entorno, movie, "spa")
    first = _subir(entorno, movie["id"], movie["proposal_id"], remux_overrides_json=corrections)
    _sent(entorno, first)
    if modo == "reordenar_y_renombrar":
        assert list(json.loads(first["job"]["remux_overrides_json"])) != list(json.loads(corrections))

    second = _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs", remux_overrides_json=corrections)
    assert second["job"]["status"] == "ready", second["logs"]
    assert upload_folder.same_content(second["visto"]["prepared_path"], first["visto"]["prepared_path"])


@pytest.mark.parametrize("uids", [(7, 8), (7, 7), (0, 0), (None, None)])
def test_the_same_correction_on_another_track_is_not_the_same(uids):
    """Many MKVs repeat their UIDs or leave them at zero: then only the position tells which track it was."""
    from emuwarez_uploadrr.services.mkv_remux import fijar_pistas
    seen = [{"id": n, "uid": uid, "type": "audio", "codec": "AC-3", "language": "eng"} for n, uid in enumerate(uids, 1)]
    first, second = (fijar_pistas({n: {"new_name": "A mano"}}, seen) for n in (1, 2))
    stored = json.loads(json.dumps(first))
    assert uq._same_corrections(stored, first)
    assert not uq._same_corrections(stored, second)
    # A pin from before repeated UIDs were noted doesn't say whether its UID is: by id too.
    older, other = ({tid: {**ov, "pista": {k: v for k, v in ov["pista"].items() if k != "repeated_uid"}}
                     for tid, ov in json.loads(json.dumps(c)).items()} for c in (first, second))
    assert uq._same_corrections(older, first) and not uq._same_corrections(older, other)
    moved = {tid: {**ov, "pista": {**ov["pista"], "uid": 99}} for tid, ov in older.items()}
    assert not uq._same_corrections(older, moved)  # another track took its id
    both = {**{tid: {**ov, "new_name": "Otro"} for tid, ov in older.items()}, **other}
    assert not uq._same_corrections(both, other)
    # From before pinning: by id.
    old = {"1": {"new_name": "A mano"}}
    assert uq._same_corrections(old, first) and not uq._same_corrections(old, second)


def test_a_choice_does_not_give_way_to_the_language_another_upload_wrote():
    from emuwarez_uploadrr.services.mkv_remux import fijar_pistas, overrides_al_dia
    track = {"id": 1, "uid": 7, "type": "audio", "codec": "AAC"}
    chosen = fijar_pistas({1: {"language": "ita"}}, [{**track, "language": "und"}])

    def now(language):
        return overrides_al_dia(chosen, {"tracks": [{**track, "properties": {"uid": 7, "language": language}}]})
    assert now("und") and now("ita")
    assert now("spa") is None


@pytest.mark.parametrize("tracker, status", [("nobs", "ok"), ("emu", "fail")])
def test_the_checks_count_the_tagged_pack_another_tracker_prepared(
        entorno, untagged_mkv, monkeypatch, herramientas, tracker, status):
    if herramientas == "falsos":
        pytest.skip("the pack's untagged tracks come from MediaInfo, which can't read the fake files")
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    pack = _temporada(entorno, untagged_mkv)
    first = _subir(entorno, pack["id"])
    assert first["job"]["status"] == "ready", first["logs"]
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed', torrent_subido = 1 WHERE id = ?", (first["id"],))
    entorno["conn"].commit()
    _sin_copias_reflink(entorno, True)

    check = next(c for c in run_upload_checks(entorno["conn"], pack["id"], scope="content", tracker=tracker)["checks"]
                 if c["id"] == "idioma_audio")
    assert check["status"] == status, check
    second = _subir(entorno, pack["id"], tracker=tracker)
    assert second["job"]["status"] == ("ready" if status == "ok" else "failed"), second["logs"]


def test_a_shared_file_whose_track_name_says_more_than_its_tag_is_not_another_language(
        entorno, untagged_mkv, monkeypatch, herramientas):
    """`cat` named «Valencià»: preparing leaves the tag the original had, so both files say the same."""
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.mkv_remux import idiomas_de_las_pistas
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks
    if herramientas == "falsos":
        data = json.loads(untagged_mkv.read_text(encoding="utf-8"))
        data["tracks"][1]["properties"].update(language="cat", language_ietf="ca", track_name="Valencià")
        untagged_mkv.write_text(json.dumps(data), encoding="utf-8")
    else:
        subprocess.run(["mkvpropedit", str(untagged_mkv), "--edit", "track:2", "--set", "language=cat", "--set",
                        "name=Valencià"], check=True, capture_output=True)
    assert idiomas_de_las_pistas(str(untagged_mkv)) != idiomas_de_las_pistas(str(untagged_mkv), only_tags=True)
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    movie = _pelicula(entorno, untagged_mkv, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    first = _subir(entorno, movie["id"], movie["proposal_id"])
    assert first["job"]["status"] == "ready", first["logs"]
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'completed', torrent_subido = 1 WHERE id = ?", (first["id"],))
    entorno["conn"].commit()

    check = next(c for c in run_upload_checks(entorno["conn"], movie["id"], scope="content", tracker="nobs")["checks"]
                 if c["id"] == "idioma_audio")
    assert check["status"] == "ok", check
    assert _subir(entorno, movie["id"], movie["proposal_id"], tracker="nobs")["job"]["status"] == "ready"


@pytest.mark.parametrize("name", ["", ".", "..", "../otra", "/etc/x"])
def test_a_name_that_leaves_the_uploads_folder_has_no_target(entorno, name, monkeypatch):
    with pytest.raises(ValueError):
        uq.upload_target(str(entorno["uploads"]), name)
    assert uq.upload_target(str(entorno["uploads"]), "Peli..2024.mkv") == str(entorno["uploads"] / "Peli..2024.mkv")
    # UPLOADRR_UPLOADS_DIR can be relative.
    monkeypatch.chdir(entorno["tmp"])
    for root in (".", "uploads"):
        assert uq.upload_target(root, "Peli.mkv") == os.path.join(root, "Peli.mkv")
        with pytest.raises(ValueError):
            uq.upload_target(root, name)


# ---------------------------------------------------------------------------
# Dos subidas del mismo archivo a la vez (varios workers): un capítulo y su pack, p. ej.
# ---------------------------------------------------------------------------

def _a_la_vez(entorno, primera, segunda) -> list:
    """Corre las dos en hilos distintos, cada una con su conexión: la segunda entra cuando mkvmerge de la primera ya
    está en marcha, y la primera no sigue hasta que la segunda acaba (o 1 s, si la está esperando)."""
    from emuwarez_uploadrr.database import connect
    dentro, acabada = threading.Event(), threading.Event()
    salida: list = [None, None]

    def progreso(_pct: int) -> None:
        if not dentro.is_set():
            dentro.set()
            acabada.wait(1)

    def correr(n: int, tarea, on_progress) -> None:
        conn = connect(entorno["conn"].ruta)
        try:
            salida[n] = tarea(conn, on_progress)
        except Exception as e:
            salida[n] = e
        finally:
            conn.close()
            if n == 1:
                acabada.set()

    hilos = [threading.Thread(target=correr, args=(0, primera, progreso), daemon=True),
             threading.Thread(target=correr, args=(1, segunda, None), daemon=True)]
    hilos[0].start()
    assert dentro.wait(30), salida
    hilos[1].start()
    for h in hilos:
        h.join(30)
    assert not any(h.is_alive() for h in hilos), "bloqueadas"
    return salida


def test_dos_reordenados_a_la_vez_del_mismo_archivo_solo_reescriben_una_vez(entorno, mkv_base):
    from emuwarez_uploadrr.services import mkv_remux
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)

    def reordenar(conn, on_progress):
        return mkv_remux.apply_remux(peli["id"], apply=True, dry_run=False, conn=conn, on_progress=on_progress,
                                     confirmation=mkv_remux.REMUX_CONFIRMATION_TOKEN)

    primera, segunda = _a_la_vez(entorno, reordenar, reordenar)

    assert (primera["status"], primera["escrito"]) == ("applied", True), primera
    # La segunda leyó el archivo ya ordenado: no lo rehace.
    assert (segunda["status"], segunda["escrito"]) == ("applied", False), segunda
    assert [idioma for tipo, idioma, _n in _mkv_info(peli["f"])["pistas"] if tipo == "audio"] == ["spa", "eng"]
    assert [p.name for p in peli["f"].parent.iterdir()] == [peli["f"].name]     # sin restos
    assert not mkv_remux._FILE_LOCKS


def _trabajo(entorno, item_id: int) -> int:
    conn = entorno["conn"]
    jid = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', '', '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""", (item_id,)).lastrowid
    conn.commit()
    return jid


def test_la_subida_que_espera_no_edita_lo_que_la_otra_ya_enlazo(entorno, mkv_base, monkeypatch):
    """La segunda, un pack, le pone otro título interno. Cuando le toca, el original ya lo comparte la primera: va a
    una copia."""
    from emuwarez_uploadrr.services import mkv_remux, upload_folder
    from emuwarez_uploadrr.services.upload_execution import get_upload_job_logs
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    entorno["uploads"].mkdir(exist_ok=True)
    trabajos = [_trabajo(entorno, peli["id"]) for _ in range(2)]
    destinos = [entorno["uploads"] / f"{letra}.mkv" for letra in "ab"]
    al_acabar = {}

    def preparar(n, **kw):
        def tarea(conn, on_progress):
            r = uq._preparar_fichero(trabajos[n], peli["id"], str(peli["f"]), str(destinos[n]), "reordenar_y_renombrar",
                                     conn, on_progress=on_progress, **kw)
            al_acabar[n] = _sha(destinos[n])
            return r
        return tarea

    primera, segunda = _a_la_vez(entorno, preparar(0), preparar(1, de_pack=True, nombre_del_titulo="b"))

    assert primera["original_editado"] is True, primera
    assert (segunda["original_editado"], segunda["metodo"]) == (False, "reflink"), segunda
    # Lo que siembra la primera no cambió con la segunda.
    assert destinos[0].stat().st_ino == peli["f"].stat().st_ino != destinos[1].stat().st_ino
    assert _sha(destinos[0]) == al_acabar[0]
    assert [_mkv_info(d)["titulo"] for d in destinos] == [PROPUESTO, "b"]
    logs = [entry["message"] for entry in get_upload_job_logs(trabajos[1], conn=entorno["conn"])["logs"]]
    assert logs[0] == "«b.mkv»: otra subida está preparando el mismo archivo; se espera a que termine."
    assert not mkv_remux._FILE_LOCKS


def test_la_copia_se_edita_con_el_original_ya_libre(entorno, mkv_base, monkeypatch):
    """Nunca dos archivos cogidos a la vez: así no hay orden en que dos subidas se esperen la una a la otra."""
    from emuwarez_uploadrr.services import mkv_remux, upload_folder
    monkeypatch.setattr(upload_folder, "clone", _reflink("copia"))
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)")
    entorno["uploads"].mkdir(exist_ok=True)
    destino, cogidos, original = entorno["uploads"] / "a.mkv", [], mkv_remux.build_mkvpropedit_args

    def args(ruta, plan):
        cogidos.append(list(mkv_remux._FILE_LOCKS))
        return original(ruta, plan)

    monkeypatch.setattr(mkv_remux, "build_mkvpropedit_args", args)
    r = uq._preparar_fichero(_trabajo(entorno, peli["id"]), peli["id"], str(peli["f"]), str(destino), "solo_renombrar",
                             entorno["conn"])
    assert r["metodo"] == "reflink" and cogidos == [[os.path.realpath(destino)]]


def test_el_turno_es_por_archivo_real_y_reentrante(tmp_path):
    from emuwarez_uploadrr.services import mkv_remux
    (tmp_path / "media").mkdir()
    (tmp_path / "enlace").symlink_to(tmp_path / "media")
    orden = []

    def otro():
        with mkv_remux.editing_file(str(tmp_path / "enlace" / "a.mkv"), on_wait=lambda: orden.append("espera")):
            orden.append("otro")

    with mkv_remux.editing_file(str(tmp_path / "media" / "a.mkv")), \
         mkv_remux.editing_file(str(tmp_path / "enlace" / "a.mkv"), on_wait=lambda: orden.append("mal")):
        with mkv_remux.editing_file(str(tmp_path / "media" / "b.mkv")):     # otro archivo no espera
            pass
        hilo = threading.Thread(target=otro, daemon=True)
        hilo.start()
        while "espera" not in orden:
            time.sleep(0.01)
        orden.append("primero")
    hilo.join(10)
    assert orden == ["espera", "primero", "otro"]
    del hilo
    assert not mkv_remux._FILE_LOCKS


# ---------------------------------------------------------------------------
# Lo elegido en «Ver Pistas» va a la pista que se vio, aunque el archivo haya cambiado mientras la subida esperaba
# ---------------------------------------------------------------------------

def _a_mano(entorno, item_id: int, nombres: dict[str, str]) -> str:
    """remux_overrides_json como lo guarda la cola: {idioma de la pista: nombre}, con la tabla pasada por el navegador
    (sus números son doubles, y un UID tiene 64 bits)."""
    from emuwarez_uploadrr.services import mkv_remux
    tabla = [{**p, "uid": int(float(p["uid"]))}
             for p in mkv_remux.build_remux_plan(item_id, conn=entorno["conn"])["ordered_tracks"]]
    overrides = {p["id"]: {"new_name": nombres[p["language"]]} for p in tabla if p["type"] == "audio"}
    return json.dumps(mkv_remux.fijar_pistas(overrides, tabla))


def test_los_nombres_elegidos_siguen_a_su_pista_si_otra_subida_reordena_el_archivo(entorno, mkv_base):
    from emuwarez_uploadrr.services import mkv_remux
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    a_mano = _a_mano(entorno, peli["id"], {"eng": "Inglés a mano", "spa": "Castellano a mano"})
    otra = mkv_remux.apply_remux(peli["id"], apply=True, dry_run=False, conn=entorno["conn"],
                                 confirmation=mkv_remux.REMUX_CONFIRMATION_TOKEN)
    assert otra["escrito"] is True, otra
    esperado = [("spa", "Castellano a mano"), ("eng", "Inglés a mano")]

    def audio():
        return [(idioma, nombre) for tipo, idioma, nombre in _mkv_info(peli["f"])["pistas"] if tipo == "audio"]

    primera = _subir(entorno, peli["id"], peli["proposal_id"], remux_overrides_json=a_mano)
    assert primera["visto"]["status"] == "ready", primera["logs"]
    assert audio() == esperado

    # El reintento, con todo ya editado: no estropea nada ni se para.
    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (primera["id"],))
    entorno["conn"].commit()
    antes = _sha(peli["f"])
    r = _subir(entorno, peli["id"], peli["proposal_id"], remux_overrides_json=a_mano, retry_of_job_id=primera["id"])
    assert r["visto"]["status"] == "ready", r["logs"]
    assert (audio(), _sha(peli["f"])) == (esperado, antes)


@pytest.mark.parametrize("sin_fijar", [False, True], ids=["otro archivo", "no se sabe a cuál"])
def test_lo_elegido_para_unas_pistas_que_ya_no_estan_no_se_aplica_y_se_dice(entorno, mkv_base, sin_fijar):
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    a_mano = json.loads(_a_mano(entorno, peli["id"], {"eng": "Inglés a mano", "spa": "Castellano a mano"}))
    for ov in a_mano.values():
        if sin_fijar:
            del ov["pista"]
        else:
            ov["pista"]["uid"] += 1 << 20
    antes = _sha(peli["f"])

    r = _subir(entorno, peli["id"], peli["proposal_id"], remux_overrides_json=json.dumps(a_mano))

    assert r["job"]["status"] == "failed" and r["visto"] == {}
    motivo = ("la subida se encoló sin guardar a qué pista corresponde cada nombre o idioma elegido, así que no se "
              "aplican." if sin_fijar else
              "sus pistas ya no son las que se vieron al encolar la subida, así que no se aplican los nombres e idiomas "
              "elegidos.")
    assert r["job"]["error_message"] == (
        f"No se pudo preparar la subida en la carpeta de subidas: «Peli (2024) WEBDL-1080p.mkv»: {motivo} Abre «Subir» "
        "otra vez desde la Biblioteca y revisa «Ver Pistas».")
    assert _sha(peli["f"]) == antes


def test_si_no_se_leen_las_pistas_lo_elegido_no_se_aplica_a_otra(entorno, mkv_base, monkeypatch):
    """Otra subida reordenó el archivo y la lectura falla una vez: la siguiente iría con los ids de antes."""
    from emuwarez_uploadrr.services import mkv_remux
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    a_mano = _a_mano(entorno, peli["id"], {"eng": "Inglés a mano", "spa": "Castellano a mano"})
    assert mkv_remux.apply_remux(peli["id"], apply=True, dry_run=False, conn=entorno["conn"],
                                 confirmation=mkv_remux.REMUX_CONFIRMATION_TOKEN)["escrito"] is True
    antes, leer, preparar, fallos = _sha(peli["f"]), mkv_remux.read_tracks_json, uq._preparar_con_turno, []

    def con_un_fallo(*a, **kw):
        fallos.append({"ok": False, "error": "agotó el timeout"})
        return preparar(*a, **kw)

    monkeypatch.setattr(uq, "_preparar_con_turno", con_un_fallo)
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: fallos.pop() if fallos else leer(ruta))

    r = _subir(entorno, peli["id"], peli["proposal_id"], remux_overrides_json=a_mano)

    assert not fallos and r["job"]["status"] == "failed" and _sha(peli["f"]) == antes
    assert r["job"]["error_message"] == (
        f"No se pudo preparar la subida en la carpeta de subidas: «{FICHERO}.mkv»: no se pudieron "
        "reordenar/renombrar las pistas: agotó el timeout")


@pytest.mark.parametrize("modo", ["reordenar_y_renombrar", "solo_renombrar"])
def test_con_los_uid_repetidos_cada_nombre_va_a_su_pista_y_el_reintento_tambien(entorno, mkv_base, modo):
    """mkvmerge da otro UID a los repetidos al reordenar, y mkvpropedit los toma por la misma pista."""
    _modo(entorno, modo)
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    subprocess.run(["mkvpropedit", str(peli["f"]), *(a for n in (1, 2, 3) for a in (
        "--edit", f"track:{n}", "--set", "track-uid=5"))], check=True, capture_output=True)
    a_mano = _a_mano(entorno, peli["id"], {"eng": "Inglés a mano", "spa": "Castellano a mano"})
    esperado = [("audio", "eng", "Inglés a mano"), ("audio", "spa", "Castellano a mano")]
    if modo == "reordenar_y_renombrar":
        esperado.reverse()

    primera = _subir(entorno, peli["id"], peli["proposal_id"], remux_overrides_json=a_mano)
    assert primera["visto"].get("status") == "ready", primera["logs"]
    assert _mkv_info(peli["f"])["pistas"][1:] == esperado

    entorno["conn"].execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (primera["id"],))
    entorno["conn"].commit()
    antes = _sha(peli["f"])
    r = _subir(entorno, peli["id"], peli["proposal_id"], retry_of_job_id=primera["id"],
               remux_overrides_json=primera["job"]["remux_overrides_json"])
    assert r["visto"].get("status") == "ready", r["logs"]
    assert (_mkv_info(peli["f"])["pistas"][1:], _sha(peli["f"])) == (esperado, antes)


@pytest.mark.parametrize("uid", [None, 0, 5])
def test_dos_pistas_iguales_con_el_mismo_uid_se_quedan_en_su_sitio(uid):
    from emuwarez_uploadrr.services.mkv_remux import fijar_pistas, overrides_al_dia
    vistas = [{"id": n, "uid": uid, "type": "audio", "codec": "AAC", "language": "spa"} for n in (1, 2)]
    fijados = fijar_pistas({1: {"new_name": "Castellano"}, 2: {"new_name": "Comentarios"}}, vistas)
    pistas = [{"id": n, "type": "audio", "codec": "AAC", "properties": {"uid": uid, "language": "spa"}} for n in (1, 2)]

    assert {tid: ov["new_name"] for tid, ov in overrides_al_dia(fijados, {"tracks": pistas}).items()} == {
        1: "Castellano", 2: "Comentarios"}
    # Si ya solo queda una, no se le ponen las dos cosas.
    assert overrides_al_dia(fijados, {"tracks": pistas[:1]}) is None


def test_unos_uid_que_se_repiten_en_otro_archivo_no_bastan():
    """Muchos MKV numeran sus UID 1, 2, 3…: el que sustituye al original puede traer los mismos con otros idiomas."""
    from emuwarez_uploadrr.services.mkv_remux import fijar_pistas, overrides_al_dia
    vistas = [{"id": 1, "uid": 2, "type": "audio", "codec": "AAC", "language": "eng"},
              {"id": 2, "uid": 3, "type": "audio", "codec": "AAC", "language": "und"}]
    fijados = fijar_pistas({1: {"new_name": "Inglés a mano"}, 2: {"language": "spa"}}, vistas)

    def fichero(*pistas):
        return {"tracks": [{"id": n, "type": "audio", "codec": "AAC", "properties": {"uid": uid, "language": idioma}}
                           for n, (uid, idioma) in enumerate(pistas, 1)]}

    # Reordenado, y con el idioma que faltaba ya puesto por un intento anterior.
    assert {tid: ov.get("new_name") for tid, ov in overrides_al_dia(fijados, fichero((3, "spa"), (2, "eng"))).items()
            } == {2: "Inglés a mano", 1: None}
    assert overrides_al_dia(fijados, fichero((2, "spa"), (3, "eng"))) is None


def _cancelada_mientras_espera(entorno, fichero: Path, subir) -> dict:
    """`subir()` con `fichero` cogido por otra subida, que no lo suelta hasta que el usuario cancela la que espera."""
    from emuwarez_uploadrr.database import connect
    from emuwarez_uploadrr.services import mkv_remux
    cogido, canceladas = threading.Event(), []

    def otra_subida():
        conn = connect(entorno["conn"].ruta)
        with mkv_remux.editing_file(str(fichero)):
            cogido.set()
            fin = time.monotonic() + 30
            while not canceladas and time.monotonic() < fin:
                fila = conn.execute("SELECT upload_job_id FROM upload_job_logs WHERE message LIKE '%se espera a que termine%'"
                                    ).fetchone()
                if fila:
                    conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (fila[0],))
                    conn.commit()
                    canceladas.append(fila[0])
                time.sleep(0.01)
        conn.close()

    hilo = threading.Thread(target=otra_subida, daemon=True)
    hilo.start()
    assert cogido.wait(10)
    r = subir()
    hilo.join(10)
    assert canceladas == [r["id"]] and r["job"]["status"] == "cancelled" and r["visto"] == {}
    assert r["logs"][-1] == "Subida cancelada; se detiene la preparación."
    return r


def test_una_subida_cancelada_mientras_espera_su_turno_no_edita_el_archivo(entorno, mkv_base):
    _modo(entorno, "reordenar_y_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    antes = _sha(peli["f"])
    r = _cancelada_mientras_espera(entorno, peli["f"], lambda: _subir(entorno, peli["id"], peli["proposal_id"]))
    assert _sha(peli["f"]) == antes and not list(entorno["uploads"].rglob("*.mkv")) and r["refrescos"] == []


@pytest.mark.parametrize("fallo", [OSError(28, "No space left on device"), RuntimeError("boom")])
def test_un_pack_que_falla_a_medias_avisa_a_sonarr_de_lo_que_ya_edito(entorno, mkv_base, monkeypatch, fallo):
    """One chapter is already rewritten when the next one fails: Sonarr rereads it, once, whichever way it ends."""
    _modo(entorno, "solo_renombrar")
    temporada = _temporada(entorno, mkv_base)
    primero, segundo = temporada["capitulos"]
    for capitulo in (primero, segundo):
        capitulo["seed"].unlink()
    real = uq._preparar_fichero

    def falla_el_segundo(job_id, item_id, origen, *a, **kw):
        if origen == str(segundo["f"]):
            raise fallo
        return real(job_id, item_id, origen, *a, **kw)

    monkeypatch.setattr(uq, "_preparar_fichero", falla_el_segundo)
    r = _subir(entorno, temporada["id"])

    assert r["job"]["status"] == "failed" and _sha(primero["f"]) != primero["sha"]
    assert r["refrescos"] == [temporada["id"]]


def test_un_archivo_editado_que_luego_no_se_puede_enlazar_se_relee_en_radarr(entorno, mkv_base, monkeypatch):
    """The original is written before it is linked, so a link that fails leaves it edited."""
    from emuwarez_uploadrr.services import upload_folder
    _modo(entorno, "solo_renombrar")
    peli = _pelicula(entorno, mkv_base, carpeta=entorno["tmp"] / "media" / "Peli (2024)", semilla=False)
    antes = _sha(peli["f"])

    def sin_espacio(*_a, **_kw):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(upload_folder, "plain_link", sin_espacio)
    r = _subir(entorno, peli["id"], peli["proposal_id"])

    assert r["job"]["status"] == "failed" and _sha(peli["f"]) != antes  # same path, new bytes
    assert r["refrescos"] == [peli["id"]]


def test_un_pack_cancelado_mientras_espera_avisa_a_sonarr_de_lo_que_ya_edito(entorno, mkv_base):
    _modo(entorno, "solo_renombrar")
    temporada = _temporada(entorno, mkv_base)
    primero, segundo = temporada["capitulos"]
    for capitulo in (primero, segundo):
        capitulo["seed"].unlink()
    r = _cancelada_mientras_espera(entorno, segundo["f"], lambda: _subir(entorno, temporada["id"]))
    assert _sha(primero["f"]) != primero["sha"] and _sha(segundo["f"]) == segundo["sha"]
    assert r["refrescos"] == [temporada["id"]]


@pytest.mark.parametrize("mode, shared", [("ninguno", False), ("solo_renombrar", True), ("solo_renombrar", False)])
def test_a_folder_swapped_after_the_check_does_not_get_another_file_uploaded(entorno, mkv_base, monkeypatch, mode, shared):
    """The check and the link are far apart: what is linked is looked at again."""
    from emuwarez_uploadrr.services import uploadrr_contract
    _modo(entorno, mode)
    _sin_copias_reflink(entorno, False)
    library, outside = entorno["tmp"] / "media", entorno["tmp"] / "private"
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(library)])
    movie = _pelicula(entorno, mkv_base, carpeta=library / "Peli (2024)")
    outside.mkdir()
    shutil.copyfile(mkv_base, outside / movie["f"].name)
    if shared:  # it would be copied, not edited in place
        os.link(outside / movie["f"].name, outside / "other name.mkv")
    before = _sha(outside / movie["f"].name)
    prepare = uq._preparar_fichero

    def swap_then_prepare(*a, **kw):
        (library / "Peli (2024)").rename(library / "old")
        (library / "Peli (2024)").symlink_to(outside)
        return prepare(*a, **kw)

    monkeypatch.setattr(uq, "_preparar_fichero", swap_then_prepare)
    r = _subir(entorno, movie["id"], movie["proposal_id"])

    assert not r["visto"] and r["job"]["status"] == "failed", r["logs"]
    assert "allowed_roots" in r["job"]["error_message"]
    assert _sha(outside / movie["f"].name) == before
    assert not (entorno["uploads"] / "EMU" / f"{FICHERO}.mkv").exists()
