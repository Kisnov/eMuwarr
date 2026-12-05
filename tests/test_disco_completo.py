"""Un Blu-ray completo en ISO: la cola no le pide a MediaInfo unas pistas que no ve."""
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
