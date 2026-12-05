"""Un Blu-ray completo en ISO: sus idiomas salen de libbluray, y la cola no le pide a MediaInfo unas pistas que no ve."""
import subprocess

import pytest

from emuwarez_uploadrr.services import media_info_service, upload_execution, upload_queue


def _comprobar(monkeypatch, tmp_path, nombre):
    fichero = tmp_path / nombre
    fichero.write_bytes(b"x")
    leidos = []
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda p: leidos.append(p) or None)
    monkeypatch.setattr(upload_execution, "append_upload_log", lambda *a, **k: None)
    monkeypatch.setattr(upload_queue, "_fuera_de_raices", lambda *a: False)
    monkeypatch.setattr(upload_queue, "_check_generic_upload_preconditions", lambda *a, **k: True)
    fallos = []
    monkeypatch.setattr(upload_queue, "_fail", lambda job_id, motivo: fallos.append(motivo))
    t = upload_queue._Trabajo(job_id=1, conn=None, job={}, item={"path": str(fichero)}, item_id=1, is_season=False,
                              overrides=None, season_overrides={})
    return upload_queue._paso_comprobar(t), leidos, fallos


def test_un_iso_no_pasa_por_mediainfo(monkeypatch, tmp_path):
    assert _comprobar(monkeypatch, tmp_path, "Peli.iso") == (True, [], [])


def test_un_mkv_que_mediainfo_no_lee_sigue_fallando(monkeypatch, tmp_path):
    ok, leidos, fallos = _comprobar(monkeypatch, tmp_path, "Peli.mkv")
    assert not ok and leidos == [str(tmp_path / "Peli.mkv")]
    assert fallos == ["MediaInfo no pudo leer el fichero (posible corrupción)."]


# La salida de `bd_list_titles -l` (libbluray, src/examples/list_titles.c): el título principal, contado desde 1.
TITULOS = (
    "Main title: 2\n"
    "index:   1 duration: 00:01:30 chapters:   1 angles:  1 clips:   1 (playlist: 00001.mpls) V:1 A:1  PG:0  IG:0  SV:0 SA:0\n"
    "\tAUD: eng \n"
    "index:   2 duration: 01:52:15 chapters:  16 angles:  1 clips:   1 (playlist: 00800.mpls) V:1 A:3  PG:2  IG:0  SV:0 SA:0\n"
    "\tAUD: spa eng spa \n"
    "\tPG : spa eng \n"
    "index:  12 duration: 01:52:15 chapters:  16 angles:  1 clips:   1 (playlist: 00801.mpls) V:1 A:1  PG:0  IG:0  SV:0 SA:0\n"
    "\tAUD: fre \n"
)


def test_los_idiomas_de_un_iso_salen_de_su_titulo_principal():
    assert media_info_service.idiomas_del_titulo_principal(TITULOS) == {
        "video_codec": None, "audio_codec": None, "audio_languages": "ESP / ENG", "subtitle_languages": "ESP / ENG"}
    sin_subtitulos = TITULOS.replace("Main title: 2", "Main title: 1")
    assert media_info_service.idiomas_del_titulo_principal(sin_subtitulos)["subtitle_languages"] is None
    assert media_info_service.idiomas_del_titulo_principal("bd_open(/x.iso) failed\n") is None


def test_un_iso_se_lee_con_bd_list_titles_y_no_con_mediainfo(monkeypatch, tmp_path):
    iso = tmp_path / "Peli.iso"
    iso.write_bytes(b"x")
    llamadas = []

    def lanzar(args, **_kwargs):
        llamadas.append(args)
        return subprocess.CompletedProcess(args, 0, TITULOS, "")

    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: True)
    monkeypatch.setattr(media_info_service.subprocess, "run", lanzar)
    monkeypatch.setattr(media_info_service.media_probe, "run_mediainfo_json", lambda p: pytest.fail("MediaInfo"))

    assert media_info_service.read_media_info_summary(str(iso))["audio_languages"] == "ESP / ENG"
    assert llamadas == [["bd_list_titles", "-l", str(iso)]]
