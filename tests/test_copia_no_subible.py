"""Copias que ningún tracker acepta (CAM, telesync, telecine, screener, workprint): bloquea la calidad de Radarr/Sonarr;
una marca en la parte técnica del nombre del archivo, como un reescalado o subtítulos incrustados, solo avisa."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.integrations import radarr, sonarr
from emuwarez_uploadrr.services import upload_checks as uc
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.reglas_tracker import copia_no_subible


@pytest.fixture(autouse=True)
def _carpeta_de_subidas_aislada(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _pelicula(conn, path: str, *, quality: str | None = None, source: str | None = "WEB-DL") -> int:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
            path, size_bytes, audio_languages, quality, source, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, 'spa', ?, ?, CURRENT_TIMESTAMP)""",
        (path, quality, source),
    )
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def _comprobacion(conn, item_id):
    r = uc.run_upload_checks(conn, item_id, scope="content")
    return r, {c["id"]: c for c in r["checks"]}.get("subible")


def _temporada(conn, capitulos: list[tuple[str | None, str]]) -> int:
    conn.execute("INSERT INTO library_items (id, item_type, title, local_status, request_status, "
                 "nomenclature_status, updated_at) VALUES (10, 'season', 'S', 'Disponible', 'Sin petición', "
                 "'N/A', CURRENT_TIMESTAMP)")
    for n, (calidad, nombre) in enumerate(capitulos, 1):
        conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, "
                     "nomenclature_status, parent_id, episode_number, quality, path, updated_at) VALUES ('episode', "
                     "'E', 'Disponible', 'Sin petición', 'N/A', 10, ?, ?, ?, CURRENT_TIMESTAMP)",
                     (n, calidad, f"/series/{nombre}"))
    conn.commit()
    return 10


# --- La calidad de Radarr/Sonarr ---

@pytest.mark.parametrize("modulo", [radarr, sonarr])
def test_un_screener_no_es_sd(modulo):
    assert modulo._source_from_quality("DVDSCR") is None


@pytest.mark.parametrize("modulo", [radarr, sonarr])
def test_un_dvd_sigue_siendo_sd(modulo):
    assert modulo._source_from_quality("DVD") == "SD"
    assert modulo._source_from_quality("DVD-R") == "SD"
    assert modulo._source_from_quality("SDTV") is None


def test_un_br_disk_de_radarr_es_un_full_bluray():
    assert radarr._source_from_quality("BR-DISK") == "Full BluRay"


@pytest.mark.parametrize("calidad, texto", [
    ("DVDSCR", "screener"), ("CAM", "grabación de cine (CAM)"), ("TELESYNC", "telesync"),
    ("TELECINE", "telecine"), ("WORKPRINT", "workprint"),
])
def test_la_calidad_bloquea(calidad, texto):
    motivo, aviso = copia_no_subible(calidad, "/peliculas/Pelicula (2024)/Pelicula.2024.mkv")
    assert motivo and motivo.startswith("Radarr/Sonarr lo tienen como") and texto in motivo
    assert f"«{calidad}»" in motivo and "ningún tracker" in motivo
    assert aviso is None


# --- El nombre del archivo: solo avisa ---

@pytest.mark.parametrize("nombre", [
    "Pelicula.2024.HDCAM.x264-GRP.mkv",
    "Pelicula.2024.1080p.TELESYNC.x264.mkv",
    "Pelicula.2024.TS.x264-GRP.mkv",
    "Pelicula 2024 HDTS x264.mp4",
    "Pelicula.2024.DVD.SCR.x264-GRP.avi",
    "Pelicula.2024.BDSCR.x264-GRP.mkv",
    "Pelicula.2024.TC.x264-GRP.mkv",
    "Pelicula.2024.WORKPRINT.XviD.avi",
    "Serie.S01E05.720p.TELESYNC.x264.mkv",
    "Serie.S01E01.1080p.HDCAM.x264-GRP.mkv",
])
def test_una_marca_en_el_nombre_avisa_sin_bloquear(nombre):
    motivo, aviso = copia_no_subible(None, f"/peliculas/{nombre}")
    assert motivo is None
    assert aviso and aviso.startswith("El nombre del archivo dice «") and "ningún tracker" in aviso


def test_una_edicion_legitima_con_fuente_real_no_bloquea():
    motivo, aviso = copia_no_subible("Bluray-1080p", "/peliculas/Blade.Runner.1982.Workprint.1080p.BluRay.x264-GRP.mkv")
    assert motivo is None and "«Workprint»" in aviso


@pytest.mark.parametrize("nombre", [
    "Cam.2020.1080p.BluRay.x264-GRP.mkv",
    "The.TS.Files.2019.1080p.WEB-DL.mkv",
    "Incomplete.2021.720p.WEBRip.x264.mkv",
    "Workprint.2018.1080p.BluRay.x264-GRP.mkv",
    "Serie.TC.S01E01.1080p.WEB-DL.x264-GRP.mkv",
    "Serie (2019) - S01E05 - Body Cam [HDTV-720p].mkv",
    "Serie.S01E05.Nanny.Cam.720p.HDTV.x264-GRP.mkv",
    # Una palabra de fuente en el título («Web Cam») no es donde empieza la parte técnica.
    "The.Web.Cam.2024.1080p.BluRay.x264-GRP.mkv",
    "Serie.S01E01.Web.Cam.1080p.WEB-DL.x264-GRP.mkv",
    "Pelicula.2024.1080p.BluRay.x264-GRP.ts",
    "Pelicula.2024.1080p.WEB-DL.x264-TS.mkv",
    "Pelicula (2024).mkv",
])
def test_un_titulo_o_la_extension_no_dan_nada(nombre):
    assert copia_no_subible("Bluray-1080p", f"/peliculas/{nombre}") == (None, None)


@pytest.mark.parametrize("nombre, texto", [
    ("Pelicula.2024.1080p.UPSCALED.WEB-DL.x264-GRP.mkv", "reescalado"),
    ("Pelicula.2024.2160p.AI.Upscale.x265-GRP.mkv", "reescalado"),
    ("Pelicula.2024.720p.HC.WEBRip.x264-GRP.mkv", "incrustados"),
    ("Pelicula.2024.1080p.HARDSUB.WEBRip.x264-GRP.mkv", "incrustados"),
])
def test_reescalado_y_subtitulos_incrustados_avisan(nombre, texto):
    motivo, aviso = copia_no_subible(None, f"/peliculas/{nombre}")
    assert motivo is None and aviso.startswith("El nombre del archivo dice «") and texto in aviso


# --- Las comprobaciones previas (asistente y lote) ---

def test_la_comprobacion_bloquea_un_screener_de_radarr(db_conn, tmp_path):
    f = tmp_path / "Pelicula.2024.mkv"; f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), quality="DVDSCR", source=radarr._source_from_quality("DVDSCR"))
    r, check = _comprobacion(db_conn, iid)
    assert check["status"] == "fail" and "screener" in check["message"]
    assert r["ready"] is False


@pytest.mark.parametrize("nombre", ["Pelicula.2024.HDCAM.x264-GRP.mkv",
                                    "Pelicula.2024.1080p.UPSCALED.WEB-DL.x264-GRP.mkv",
                                    "Pelicula.2024.1080p.HC.WEB-DL.x264-GRP.mkv"])
def test_el_aviso_del_nombre_no_bloquea(db_conn, tmp_path, nombre):
    f = tmp_path / nombre; f.write_bytes(b"x")
    r, check = _comprobacion(db_conn, _pelicula(db_conn, str(f)))
    assert check["status"] == "skip" and check["message"]
    assert r["ready"] is True


def test_un_dvd_normal_se_sube_como_sd(db_conn, tmp_path):
    f = tmp_path / "Pelicula.2004.DVDRip.x264-GRP.mkv"; f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), quality="DVD", source=radarr._source_from_quality("DVD"))
    r, check = _comprobacion(db_conn, iid)
    assert check["status"] == "ok"
    assert r["ready"] is True
    assert db_conn.execute("SELECT source FROM library_items WHERE id = ?", (iid,)).fetchone()[0] == "SD"


def test_un_elemento_que_no_existe_no_da_nada(db_conn):
    assert uc.copia_no_subible_de(db_conn, 999999) == (None, None)


def test_en_una_temporada_bloquea_la_calidad_de_un_capitulo(db_conn):
    sid = _temporada(db_conn, [("WEBDL-1080p", "Serie.S01E01.1080p.WEB-DL.x264-GRP.mkv"),
                               ("CAM", "Serie.S01E02.x264-GRP.mkv")])
    motivo, _aviso = uc.copia_no_subible_de(db_conn, sid)
    assert motivo.startswith("Capítulo 2: ") and "(CAM)" in motivo


def test_en_una_temporada_el_nombre_de_un_capitulo_solo_avisa(db_conn):
    sid = _temporada(db_conn, [("WEBDL-1080p", "Serie.S01E01.1080p.WEB-DL.x264-GRP.mkv"),
                               ("HDTV-1080p", "Serie.S01E02.1080p.HDTS.x264-GRP.mkv")])
    motivo, aviso = uc.copia_no_subible_de(db_conn, sid)
    assert motivo is None and aviso.startswith("Capítulo 2: ") and "«HDTS»" in aviso


# --- Al correr el trabajo («Subir también a…», reintentos, automáticas) ---

@pytest.fixture
def fallos(monkeypatch):
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda conn, *_tracker: [])
    lista = []
    monkeypatch.setattr(uq, "_fail", lambda job_id, msg: lista.append(msg))
    return lista


def test_el_trabajo_falla_por_la_calidad_aunque_no_pase_por_el_asistente(db_conn, tmp_path, fallos):
    f = tmp_path / "Pelicula.2024.mkv"; f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), quality="TELESYNC")
    assert uq._check_generic_upload_preconditions(1, iid, False, db_conn) is False
    assert len(fallos) == 1 and "telesync" in fallos[0]


def test_el_trabajo_no_falla_por_el_nombre(db_conn, tmp_path, fallos):
    f = tmp_path / "Pelicula.2024.TS.x264-GRP.mkv"; f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), quality="WEBDL-1080p")
    uq._check_generic_upload_preconditions(1, iid, False, db_conn)
    assert not any("telesync" in m for m in fallos)


def test_un_reintento_tampoco_arranca_con_una_calidad_prohibida(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution import validate_upload_job_start
    f = tmp_path / "Pelicula.2024.mkv"; f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), quality="DVDSCR")
    job = db_conn.execute("INSERT INTO upload_jobs (title, path, status, stage, library_item_id, created_at, "
                          "updated_at) VALUES ('X', ?, 'ready', 'ready', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                          (str(f), iid)).lastrowid
    errores = validate_upload_job_start(job, conn=db_conn)["errors"]
    assert any("screener" in e for e in errores)


def test_un_reintento_no_arranca_si_la_biblioteca_cambio_el_fichero(db_conn, tmp_path):
    """La calidad de la biblioteca es la de su fichero de ahora: si no es el preparado, la subida no arranca."""
    import json
    from emuwarez_uploadrr.services.upload_execution import validate_upload_job_start
    f = tmp_path / "Pelicula.2024.mkv"; f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), quality="WEBDL-1080p")
    huellas = json.dumps({"Pelicula.2024.mkv": uq._huella_de(str(f))})
    job = db_conn.execute("INSERT INTO upload_jobs (title, path, status, stage, library_item_id, "
                          "huellas_preparacion_json, created_at, updated_at) VALUES ('X', ?, 'ready', 'ready', ?, ?, "
                          "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (str(f), iid, huellas)).lastrowid
    aviso = "La biblioteca tiene otro archivo desde que se preparó esta subida: vuelve a crearla."
    assert aviso not in validate_upload_job_start(job, conn=db_conn)["errors"]
    f.unlink(); f.write_bytes(b"otro fichero")  # Radarr lo sustituyó por otro
    assert aviso in validate_upload_job_start(job, conn=db_conn)["errors"]


def test_un_capitulo_nuevo_en_la_temporada_tampoco_es_lo_preparado(db_conn, tmp_path):
    """El pack preparado no lleva el capítulo que llegó después: no se valida la temporada de ahora."""
    import json
    from emuwarez_uploadrr.services.upload_execution import validate_upload_job_start
    sid = _temporada(db_conn, [("WEBDL-1080p", "Serie.S01E01.1080p.WEB-DL.x264-GRP.mkv")])
    e1 = tmp_path / "e1.mkv"; e1.write_bytes(b"x")
    db_conn.execute("UPDATE library_items SET path = ? WHERE parent_id = ?", (str(e1), sid))
    huellas = json.dumps({"Serie.S01E01.mkv": uq._huella_de(str(e1))})
    job = db_conn.execute("INSERT INTO upload_jobs (title, path, status, stage, library_item_id, "
                          "huellas_preparacion_json, created_at, updated_at) VALUES ('X', '', 'ready', 'ready', ?, ?, "
                          "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (sid, huellas)).lastrowid
    aviso = "La biblioteca tiene otro archivo desde que se preparó esta subida: vuelve a crearla."
    assert aviso not in validate_upload_job_start(job, conn=db_conn)["errors"]
    e2 = tmp_path / "e2.mkv"; e2.write_bytes(b"y")
    db_conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                    "parent_id, episode_number, quality, path, updated_at) VALUES ('episode', 'E', 'Disponible', "
                    "'Sin petición', 'N/A', ?, 2, 'CAM', ?, CURRENT_TIMESTAMP)", (sid, str(e2)))
    errores = validate_upload_job_start(job, conn=db_conn)["errors"]
    assert aviso in errores and not any("(CAM)" in e for e in errores)


def _fallida(conn, iid, ruta, huellas):
    return conn.execute("INSERT INTO upload_jobs (title, path, status, stage, library_item_id, prepared_path, "
                        "huellas_preparacion_json, created_at, updated_at) VALUES ('X', ?, 'failed', 'failed', ?, ?, ?, "
                        "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (ruta, iid, ruta, huellas)).lastrowid


def test_el_reintento_antiguo_no_arranca_sin_huellas(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution import CONFIRMATION_TOKEN, retry_upload_job
    f = tmp_path / "Pelicula.2024.mkv"; f.write_bytes(b"x")
    job = _fallida(db_conn, _pelicula(db_conn, str(f), quality="WEBDL-1080p"), str(f), None)
    db_conn.commit()
    r = retry_upload_job(job, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN)
    assert r["error"] == "sin_huellas" and "vuelve a crearla" in r["message"]
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 1


def test_el_reintento_antiguo_lleva_las_huellas_y_no_arranca_si_cambio_el_fichero(db_conn, tmp_path):
    import json
    from emuwarez_uploadrr.services.upload_execution import CONFIRMATION_TOKEN, retry_upload_job
    f = tmp_path / "Pelicula.2024.mkv"; f.write_bytes(b"x")
    huellas = json.dumps({"Pelicula.2024.mkv": uq._huella_de(str(f))})
    job = _fallida(db_conn, _pelicula(db_conn, str(f), quality="WEBDL-1080p"), str(f), huellas)
    db_conn.commit()
    f.unlink(); f.write_bytes(b"otro fichero")
    r = retry_upload_job(job, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN)
    nuevo = db_conn.execute("SELECT huellas_preparacion_json FROM upload_jobs WHERE id = ?", (r["new_job_id"],)).fetchone()
    assert nuevo[0] == huellas
    assert "La biblioteca tiene otro archivo desde que se preparó esta subida: vuelve a crearla." in r["errors"]


def test_dos_capitulos_con_el_mismo_fichero_cuentan_cada_uno(db_conn, tmp_path):
    import json
    huella = uq._huella_de(str(tmp_path))
    otra = {**huella, "inodo": huella["inodo"] + 1}
    sid = _temporada(db_conn, [("WEBDL-1080p", "a.mkv"), ("WEBDL-1080p", "b.mkv")])
    job = {"library_item_id": sid, "huellas_preparacion_json": json.dumps({"a.mkv": huella, "b.mkv": huella})}
    actuales = iter([huella, otra])
    from unittest.mock import patch
    with patch.object(uq, "_huella_de", lambda ruta: next(actuales)):
        assert uq.original_cambiado(db_conn, job)
