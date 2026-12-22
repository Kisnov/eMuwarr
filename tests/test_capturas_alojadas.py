"""«Subir también a…» cuando el mantenimiento ya borró el `tmp/<nombre>` de Uploadrr: las capturas que dejó
alojadas la subida de origen se le pasan en un meta.json, si el fichero es el mismo y el tracker admite sus hosts."""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.upload_execution import capturas_alojadas as ca
from emuwarez_uploadrr.services.upload_execution import ejecucion, get_upload_job
from tests.test_subida_por_tracker import _biblioteca_en_tmp, _logs, _peli, _trabajo, db_conn  # noqa: F401

_FIXTURES_COMPARTIDAS = (db_conn,)


def _img(nombre, host="i.ibb.co"):
    return {"img_url": f"https://{host}/t/{nombre}", "raw_url": f"https://{host}/{nombre}",
            "web_url": f"https://ibb.co/{nombre}", "local_file": nombre, "ss_time": 1}


def _peli_subida(conn, tmp_path, *, host="i.ibb.co", pasos=("screenshots", "torrent")):
    """Una subida completada a eMuwarez de Peli.mkv cuyo Uploadrr dejó 4 capturas alojadas en `host`."""
    uploadrr = tmp_path / "Uploadrr"
    ruta = tmp_path / "subidas" / "Peli.mkv"
    ruta.parent.mkdir()
    ruta.write_bytes(b"x")
    iid = _peli(conn, str(tmp_path / "orig.mkv"))
    emu = _trabajo(conn, iid, status="completed", prepared_path=str(ruta), result_torrent_id="42")
    _meta(uploadrr, ruta, {"main": [_img(f"Peli-{n}.png", host) for n in range(4)], "episodes": {}}, pasos)
    # The app launches no Uploadrr without this version's contract.
    shutil.copy(Path(__file__).parent / "fixtures" / "contrato_eventos.json", uploadrr / "contrato_eventos.json")
    return uploadrr, ruta, iid, emu


def _meta(uploadrr, ruta, image_list, pasos=("screenshots", "torrent")):
    meta = uploadrr / "tmp" / ruta.name / "meta.json"
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({"image_list": image_list, "pasos_hechos": list(pasos), "name": "Peli"}), "utf-8")
    return meta


def _sembrado(uploadrr, ruta):
    return json.loads((uploadrr / "tmp" / ruta.name / "meta.json").read_text("utf-8"))


def _nobs(conn, iid, ruta, **extra):
    datos = {"tracker": "nobs", "prepared_path": str(ruta), "reanuda_uploadrr": 1, **extra}
    return get_upload_job(_trabajo(conn, iid, **datos), conn=conn)


def test_sin_tmp_la_copia_a_otro_tracker_recibe_las_capturas_alojadas(db_conn, tmp_path):
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    assert ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta))) == 4
    shutil.rmtree(uploadrr / "tmp" / ruta.name)  # el mantenimiento a los 7 días

    aviso = ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))

    assert f"las 4 que la subida #{emu}" in aviso
    # Solo las capturas: sin `pasos_hechos`, el BASE.torrent sale de --base-desde como hasta ahora.
    assert _sembrado(uploadrr, ruta) == {"image_list": {"main": [
        {k: v for k, v in _img(f"Peli-{n}.png").items() if k != "ss_time"} for n in range(4)], "episodes": {}},
        "path": os.path.realpath(ruta)}  # another file of the same name that runs first starts from scratch


def test_lo_guardado_lleva_host_indice_y_capitulo(db_conn, tmp_path):
    uploadrr, ruta, _iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))  # dos veces, sin repetir

    filas = db_conn.execute("SELECT * FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = 'captura' "
                            "ORDER BY id", (emu,)).fetchall()
    assert [(f["value"], json.loads(f["raw_json"])["indice"], f["name"]) for f in filas] == [
        ("i.ibb.co", n, None) for n in range(4)]
    (huella,) = db_conn.execute("SELECT value FROM upload_artifacts WHERE upload_job_id = ? "
                                "AND artifact_type = 'huella_capturas'", (emu,)).fetchall()
    assert set(json.loads(huella["value"])) == {"Peli.mkv"}


def test_sin_el_paso_screenshots_no_se_guarda_nada(db_conn, tmp_path):
    uploadrr, ruta, _iid, emu = _peli_subida(db_conn, tmp_path, pasos=("torrent",))
    assert ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta))) == 0


@pytest.mark.parametrize("episodios", [
    {"S01E02": [{"local_file": "b.png", "img_url": ""}]},  # un capítulo que no llegó a subirse
    {"S01E02": ["b.png"]},
])
def test_con_una_captura_sin_url_no_se_guarda_nada(db_conn, tmp_path, episodios):
    uploadrr, ruta, _iid, emu = _peli_subida(db_conn, tmp_path)
    _meta(uploadrr, ruta, {"main": [_img("a.png")], "episodes": episodios})
    assert ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta))) == 0


def test_si_el_fichero_cambia_durante_la_subida_no_se_guardan(db_conn, tmp_path):
    """Las capturas son del fichero de antes: con la huella del nuevo, otra subida las tomaría por suyas."""
    uploadrr, ruta, _iid, emu = _peli_subida(db_conn, tmp_path)
    al_lanzar = ca.huellas(str(ruta))
    ruta.unlink()
    ruta.write_bytes(b"otro")
    assert ca.guardar(emu, str(uploadrr), str(ruta), al_lanzar) == 0


def test_se_usan_las_de_la_ultima_subida_del_fichero_que_las_guardo(db_conn, tmp_path):
    """La de eMuwarez es de antes de que se guardaran; la de N.O.B.S sí las tiene: una copia a Milnueve las usa."""
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    nobs = _trabajo(db_conn, iid, tracker="nobs", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    ca.guardar(nobs, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    shutil.rmtree(uploadrr / "tmp" / ruta.name)

    aviso = ca.sembrar(_nobs(db_conn, iid, ruta, tracker="mnv", copia_de_job_id=emu), str(uploadrr))

    assert f"la subida #{nobs}" in aviso


def test_con_el_tmp_ahi_no_se_toca(db_conn, tmp_path):
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    antes = (uploadrr / "tmp" / ruta.name / "meta.json").read_text("utf-8")

    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None
    assert (uploadrr / "tmp" / ruta.name / "meta.json").read_text("utf-8") == antes


def test_otro_fichero_con_el_mismo_nombre_rehace_las_capturas(db_conn, tmp_path):
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    ruta.unlink()
    ruta.write_bytes(b"otro")  # otro inodo y otro tamaño: no es el fichero que se capturó

    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None
    assert not (uploadrr / "tmp" / ruta.name).exists()


def test_un_host_que_el_tracker_no_admite_rehace_las_capturas(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    monkeypatch.setitem(trackers.TRACKERS, "nobs", dataclasses.replace(trackers.NOBS, hosts_imagen=("ptpimg.me",)))

    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None
    assert not (uploadrr / "tmp" / ruta.name).exists()


def test_an_older_upload_serves_when_the_newest_one_used_hosts_the_tracker_refuses(db_conn, tmp_path, monkeypatch):
    """The upload to Milnueve (newest) hosted them on ptpimg, which N.O.B.S refuses here; eMuwarez's, on ibb, serve."""
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    mnv = _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    _meta(uploadrr, ruta, {"main": [_img(f"Peli-{n}.png", "ptpimg.me") for n in range(4)], "episodes": {}})
    ca.guardar(mnv, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    monkeypatch.setitem(trackers.TRACKERS, "nobs", dataclasses.replace(trackers.NOBS, hosts_imagen=("ibb.co",)))

    aviso = ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))

    assert f"la subida #{emu}" in aviso
    assert {img["raw_url"] for img in _sembrado(uploadrr, ruta)["image_list"]["main"]} == {
        f"https://i.ibb.co/Peli-{n}.png" for n in range(4)}


def test_a_damaged_newer_upload_does_not_hide_an_older_one(db_conn, tmp_path):
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    mnv = _trabajo(db_conn, iid, tracker="mnv", status="completed", prepared_path=str(ruta), result_torrent_id="7")
    ca.guardar(mnv, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    db_conn.execute("UPDATE upload_artifacts SET raw_json = NULL WHERE upload_job_id = ? AND artifact_type = 'captura'",
                    (mnv,))
    db_conn.commit()
    shutil.rmtree(uploadrr / "tmp" / ruta.name)

    assert f"la subida #{emu}" in ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))


@pytest.mark.parametrize("url, admite", [
    ("https://i.ibb.co/a.png", True), ("https://ibb.co/a", True), ("https://ibb/a", False),
    ("https://ptpimg.me/a.png", False), ("https://notibb.co/a", False),
])
def test_hosts_admitidos(url, admite):
    assert ca.admite_host(dataclasses.replace(trackers.NOBS, hosts_imagen=("ibb.co",)), url) is admite
    assert ca.admite_host(trackers.NOBS, url)  # sin lista, cualquiera


def test_los_hosts_admitidos_son_los_de_uploadrr_emu():
    """Los que la clase de Uploadrr de cada tracker tiene de verdad: su prueba dorada los guarda (`allowed_imghosts`)."""
    dorado = json.loads((Path(__file__).resolve().parents[1] / "uploadrr" / "tests" / "golden" / "trackers.json")
                        .read_text("utf-8"))
    for tracker in trackers.TRACKERS.values():
        assert tuple(dorado[tracker.uploadrr]["fixed"]["allowed_imghosts"]) == tracker.hosts_imagen, tracker.id
    assert trackers.OE.hosts_imagen  # y alguno tiene lista: la comparación no es de vacío con vacío


def test_sin_capturas_guardadas_se_rehacen(db_conn, tmp_path):
    uploadrr, ruta, iid, _emu = _peli_subida(db_conn, tmp_path)
    shutil.rmtree(uploadrr / "tmp" / ruta.name)  # una subida de antes de que se apuntaran
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None


def test_sin_reanudar_no_se_siembra(db_conn, tmp_path):
    """Sin --resume, Uploadrr borra su tmp/<nombre> al empezar: el meta.json no llegaría a leerse."""
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    assert ca.sembrar(_nobs(db_conn, iid, ruta, reanuda_uploadrr=0), str(uploadrr)) is None


def test_un_pack_las_recibe_por_capitulo(db_conn, tmp_path):
    uploadrr = tmp_path / "Uploadrr"
    pack = tmp_path / "subidas" / "Serie.S01"
    pack.mkdir(parents=True)
    for ep in ("S01E01", "S01E02"):
        (pack / f"Serie.{ep}.mkv").write_bytes(ep.encode())
    iid = _peli(db_conn, str(tmp_path / "orig"))
    emu = _trabajo(db_conn, iid, status="completed", prepared_path=str(pack), result_torrent_id="42")
    principales = [_img(f"Serie-S01E01-{n}.png") for n in range(2)]
    episodios = {"S01E01": principales, "S01E02": [_img(f"Serie-S01E02-{n}.png") for n in range(2)]}
    _meta(uploadrr, pack, {"main": principales, "episodes": episodios})
    ca.guardar(emu, str(uploadrr), str(pack), ca.huellas(str(pack)))
    shutil.rmtree(uploadrr / "tmp" / pack.name)

    aviso = ca.sembrar(_nobs(db_conn, iid, pack), str(uploadrr))

    assert "las 4 que" in aviso  # las principales son las del primer capítulo
    lista = _sembrado(uploadrr, pack)["image_list"]
    assert [i["local_file"] for i in lista["main"]] == ["Serie-S01E01-0.png", "Serie-S01E01-1.png"]
    assert {ep: [i["local_file"] for i in imgs] for ep, imgs in lista["episodes"].items()} == {
        ep: [i["local_file"] for i in imgs] for ep, imgs in episodios.items()}


def test_un_capitulo_cambiado_del_pack_rehace_las_capturas(db_conn, tmp_path):
    uploadrr = tmp_path / "Uploadrr"
    pack = tmp_path / "subidas" / "Serie.S01"
    pack.mkdir(parents=True)
    (pack / "Serie.S01E01.mkv").write_bytes(b"1")
    iid = _peli(db_conn, str(tmp_path / "orig"))
    emu = _trabajo(db_conn, iid, status="completed", prepared_path=str(pack), result_torrent_id="42")
    _meta(uploadrr, pack, {"main": [_img("a.png")], "episodes": {"S01E01": [_img("a.png")]}})
    ca.guardar(emu, str(uploadrr), str(pack), ca.huellas(str(pack)))
    shutil.rmtree(uploadrr / "tmp" / pack.name)
    (pack / "Serie.S01E02.mkv").write_bytes(b"2")  # un capítulo más que cuando se capturó

    assert ca.sembrar(_nobs(db_conn, iid, pack), str(uploadrr)) is None


def test_la_subida_siembra_antes_de_lanzar_y_guarda_las_suyas_al_acabar(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, emu = _peli_subida(db_conn, tmp_path)
    ca.guardar(emu, str(uploadrr), str(ruta), ca.huellas(str(ruta)))
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    nobs = _nobs(db_conn, iid, ruta)["id"]
    monkeypatch.setattr(ejecucion, "preparar_config_de_la_subida", lambda *a: None)
    vistas = []

    def lanzar(*_a, **_k):
        # Lo que hace Uploadrr con --resume: lee el meta.json, da las capturas por hechas y lo marca.
        meta = uploadrr / "tmp" / ruta.name / "meta.json"
        datos = json.loads(meta.read_text("utf-8"))
        vistas.append(len(datos["image_list"]["main"]))
        meta.write_text(json.dumps({**datos, "pasos_hechos": ["screenshots"]}), "utf-8")
        proc = MagicMock(pid=4242, returncode=0)
        proc.wait.return_value = 0
        proc.stdout = iter(["Torrent URL: https://nobs.rawsmoke.net/torrents/7\n"])
        proc.stderr = iter([])
        return proc

    with patch("subprocess.Popen", side_effect=lanzar):
        ejecucion._run_uploadrr_subprocess(nobs, {
            "executable": "/usr/bin/python3", "args": ["/fake/upload.py", "x"], "cwd": str(uploadrr),
            "command_preview": "python3 upload.py x", "runtime_type": "uploadrr_emu", "source_path": str(ruta),
            "config": str(tmp_path / "c.yaml"), "tracker_files": str(tmp_path / "trackers")}, [])

    assert vistas == [4]
    assert any("se pasan a Uploadrr las 4" in m for m in _logs(db_conn, nobs))
    assert db_conn.execute("SELECT COUNT(*) FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = 'captura'",
                           (nobs,)).fetchone()[0] == 4
    assert os.path.exists(uploadrr / "tmp" / ruta.name / "meta.json")


def test_si_reutilizarlas_falla_la_subida_se_lanza_igual(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, _emu = _peli_subida(db_conn, tmp_path)
    nobs = _nobs(db_conn, iid, ruta)["id"]
    monkeypatch.setattr(ejecucion, "preparar_config_de_la_subida", lambda *a: None)

    def roto(*_a):
        raise OSError("disco")

    monkeypatch.setattr(ca, "sembrar", roto)
    proc = MagicMock(pid=4242, returncode=0)
    proc.wait.return_value = 0
    proc.stdout = iter(["Torrent URL: https://nobs.rawsmoke.net/torrents/7\n"])
    proc.stderr = iter([])
    with patch("subprocess.Popen", return_value=proc) as popen:
        ejecucion._run_uploadrr_subprocess(nobs, {
            "executable": "/usr/bin/python3", "args": ["/fake/upload.py", "x"], "cwd": str(uploadrr),
            "command_preview": "python3 upload.py x", "runtime_type": "uploadrr_emu", "source_path": str(ruta),
            "config": str(tmp_path / "c.yaml"), "tracker_files": str(tmp_path / "trackers")}, [])

    assert popen.called and get_upload_job(nobs, conn=db_conn)["status"] == "completed"


def test_si_no_se_pueden_quitar_las_caidas_no_se_lanza(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, _emu = _peli_subida(db_conn, tmp_path)
    nobs = _nobs(db_conn, iid, ruta)["id"]
    monkeypatch.setattr(ejecucion, "preparar_config_de_la_subida", lambda *a: None)

    def sin_quitar(*_a):
        raise ca.CapturasSinQuitar("no se pudieron quitar")

    monkeypatch.setattr(ca, "sembrar", sin_quitar)
    with patch("subprocess.Popen") as popen:
        ejecucion._run_uploadrr_subprocess(nobs, {
            "executable": "/usr/bin/python3", "args": ["/fake/upload.py", "x"], "cwd": str(uploadrr),
            "command_preview": "python3 upload.py x", "runtime_type": "uploadrr_emu", "source_path": str(ruta),
            "config": str(tmp_path / "c.yaml"), "tracker_files": str(tmp_path / "trackers")}, [])

    trabajo = get_upload_job(nobs, conn=db_conn)
    assert not popen.called and trabajo["status"] == "failed"
    assert "no se pudieron quitar" in trabajo["error_message"]


def test_tras_un_timeout_tambien_se_guardan(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, _emu = _peli_subida(db_conn, tmp_path)
    jid = _trabajo(db_conn, iid, status="ready", prepared_path=str(ruta))
    monkeypatch.setattr(ejecucion, "preparar_config_de_la_subida", lambda *a: None)
    monkeypatch.setattr(ejecucion, "_leer_y_esperar", lambda *a, **k: (-9, True, [], []))
    with patch("subprocess.Popen", return_value=MagicMock(pid=4242)):
        ejecucion._run_uploadrr_subprocess(jid, {
            "executable": "/usr/bin/python3", "args": ["/fake/upload.py", "x"], "cwd": str(uploadrr),
            "command_preview": "python3 upload.py x", "runtime_type": "uploadrr_emu", "source_path": str(ruta),
            "config": str(tmp_path / "c.yaml"), "tracker_files": str(tmp_path / "trackers"), "timeout": 1}, [])

    assert get_upload_job(jid, conn=db_conn)["stage"] == "timeout"
    assert db_conn.execute("SELECT COUNT(*) FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = 'captura'",
                           (jid,)).fetchone()[0] == 4


def test_si_no_se_pueden_leer_las_marcas_no_se_reanuda(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, _emu = _peli_subida(db_conn, tmp_path)
    meta = uploadrr / "tmp" / ruta.name / "meta.json"
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({"image_list": [{"img_url": "https://i.ibb.co/x/a.png"}]}), encoding="utf-8")

    def rota(*_a):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ca, "_caidas_entre", rota)
    with pytest.raises(ca.CapturasSinQuitar):
        ca._quitar_caidas(meta)


def test_una_subida_cancelada_no_se_anuncia_como_fallida(db_conn, tmp_path, monkeypatch):
    uploadrr, ruta, iid, _emu = _peli_subida(db_conn, tmp_path)
    nobs = _nobs(db_conn, iid, ruta)["id"]
    monkeypatch.setattr(ejecucion, "preparar_config_de_la_subida", lambda *a: None)
    avisos = []
    monkeypatch.setattr(ejecucion, "_notify_upload_failed", lambda *a: avisos.append(a))

    def cancelada_y_sin_quitar(*_a):
        db_conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (nobs,))
        db_conn.commit()
        raise ca.CapturasSinQuitar("no se pudieron quitar")

    monkeypatch.setattr(ca, "sembrar", cancelada_y_sin_quitar)
    with patch("subprocess.Popen") as popen:
        ejecucion._run_uploadrr_subprocess(nobs, {
            "executable": "/usr/bin/python3", "args": ["/fake/upload.py", "x"], "cwd": str(uploadrr),
            "command_preview": "python3 upload.py x", "runtime_type": "uploadrr_emu", "source_path": str(ruta),
            "config": str(tmp_path / "c.yaml"), "tracker_files": str(tmp_path / "trackers")}, [])

    assert not popen.called and avisos == []
    assert get_upload_job(nobs, conn=db_conn)["status"] == "cancelled"


def test_dead_links_are_found_among_thousands_of_urls(db_conn, tmp_path):
    # A 1,000-episode pack hands thousands of URLs: none of them may become an SQL variable (old SQLite allows 999).
    conn = db_conn
    job_id = _trabajo(conn, _peli(conn, str(tmp_path / "orig.mkv")), status="completed")
    marks = [("https://i.ibb.co/a/1500.png", None),
             ("https://i.ibb.co/a/x.png", '{"links": ["https://i.ibb.co/r/2500.png"]}'),
             ("https://i.ibb.co/a/y.png", "not json"),
             ("https://i.ibb.co/a/z.png", '{"links": "https://i.ibb.co/r/7.png"}')]
    conn.executemany("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, created_at, raw_json) "
                     "VALUES (?, 'captura_caida', ?, '2026-12-19', ?)", [(job_id, u, r) for u, r in marks])
    urls = {f"https://i.ibb.co/a/{n}.png" for n in range(3000)} | {f"https://i.ibb.co/r/{n}.png" for n in range(3000)}
    assert ca._caidas_entre(conn, urls) == {"https://i.ibb.co/a/1500.png", "https://i.ibb.co/r/2500.png"}
