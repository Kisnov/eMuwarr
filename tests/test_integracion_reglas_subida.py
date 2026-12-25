"""Fase B del plan multitracker: la subida por tracker usa las normas de ese tracker (services/tracker_rules.py).

Las comprobaciones previas, el plan de un pack (capítulo a capítulo) y el encolado miran las normas de idioma del tracker
del trabajo; el argv lleva `--variante` con la categoría que le toca allí. eMuwarez sigue como siempre, sin variante.
"""
from __future__ import annotations

import json

import pytest

from emuwarr.services import trackers
from emuwarr.services import upload_queue as uq
from emuwarr.services.season_pack import build_season_pack_plan
from emuwarr.services.settings import set_setting
from emuwarr.services.upload_execution import build_uploadrr_execution_command


pytestmark = pytest.mark.usefixtures("no_english_title")


@pytest.fixture(autouse=True)
def _biblioteca_en_tmp(tmp_path, monkeypatch):
    from emuwarr.services import upload_folder, uploadrr_contract
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    # La carpeta de subidas de serie (/config/Uploadrr/uploads) no se puede escribir en CI: sin esto la comprobación
    # «carpeta_subida» falla antes que la de idiomas.
    (tmp_path / "uploads").mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))


@pytest.fixture
def db_conn(isolated_db, tmp_path):
    from emuwarr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    (tmp_path / "U").mkdir()
    (tmp_path / "U" / "upload.py").write_text("")
    for clave, valor in (("emu.api_key", "a"), ("nobs.api_key", "b"), ("mnv.api_key", "c"),
                         ("tmdb.api_key", "d"), ("uploadrr.path", str(tmp_path / "U"))):
        set_setting(conn, clave, valor)
    conn.commit()
    return conn


def _peli(conn, tmp_path, audio, subs=None, *, mal_id=None, nombre="Peli.2024.1080p.WEB-DL.mkv"):
    ruta = tmp_path / nombre
    ruta.write_bytes(b"x")
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, tmdb_id, local_status, request_status,
                                      nomenclature_status, path, resolution, audio_languages, subtitle_languages,
                                      mal_id, size_bytes, updated_at)
           VALUES ('movie', 'Peli', 2024, 603, 'Disponible', 'Sin petición', 'N/A', ?, '1080p', ?, ?, ?, 100,
                   CURRENT_TIMESTAMP)""", (str(ruta), audio, subs, mal_id))
    conn.commit()
    return cur.lastrowid


def _trabajo(conn, item_id, tracker):
    cur = conn.execute(
        "INSERT INTO upload_jobs (library_item_id, status, stage, title, path, tracker, created_at, updated_at)"
        " VALUES (?, 'preparing', 'verificacion_presubida', 'X', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (item_id, tracker))
    conn.commit()
    return cur.lastrowid


def _argv_del_trabajo(conn, job_id):
    fila = dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job_id,)).fetchone())
    return fila, build_uploadrr_execution_command(fila, conn=conn)["args"]


def _listo(conn, item_id, tracker, monkeypatch, season_overrides=None):
    from emuwarr.services import upload_preflight
    # Las precondiciones del fichero (rutas, nomenclatura) no son de este test.
    monkeypatch.setattr(upload_preflight, "validate_upload_preconditions", lambda *a, **k: {"ok": True, "errors": []})
    job_id = _trabajo(conn, item_id, tracker)
    ok = uq._populate_ready(job_id, item_id, conn, season_overrides=season_overrides)
    return ok, job_id


# ---------------------------------------------------------------------------
# argv: --variante del tracker del trabajo, nunca en eMuwarez
# ---------------------------------------------------------------------------

def test_un_anime_a_nobs_lleva_variante_anime(db_conn, tmp_path, monkeypatch):
    iid = _peli(db_conn, tmp_path, "spa / jpn", mal_id="5114")
    ok, job_id = _listo(db_conn, iid, "nobs", monkeypatch)
    assert ok
    fila, argv = _argv_del_trabajo(db_conn, job_id)
    assert json.loads(fila["uploadrr_command_json"])["variante"] == "anime"
    assert argv[argv.index("-tk") + 1] == "NOBS"
    assert argv[argv.index("--variante") + 1] == "anime"


def test_el_mismo_anime_a_emuwarez_no_lleva_variante(db_conn, tmp_path, monkeypatch):
    iid = _peli(db_conn, tmp_path, "spa / jpn", mal_id="5114")
    ok, job_id = _listo(db_conn, iid, "emu", monkeypatch)
    assert ok
    fila, argv = _argv_del_trabajo(db_conn, job_id)
    assert "variante" not in json.loads(fila["uploadrr_command_json"])
    assert "--variante" not in argv and argv[argv.index("-tk") + 1] == "EMU"


def test_emuwarez_no_lleva_variante_aunque_el_comando_guardado_la_tenga(db_conn, tmp_path):
    comando = {"runtime_type": "uploadrr_emu", "title": "Peli", "variante": "anime"}
    job = {"id": 1, "tracker": "emu", "prepared_path": str(tmp_path / "Peli.mkv"),
           "uploadrr_command_json": json.dumps(comando)}
    assert "--variante" not in build_uploadrr_execution_command(job, conn=db_conn)["args"]


def test_una_peli_de_anime_solo_en_catalan_no_se_encola_a_milnueve(db_conn, tmp_path):
    """«Anime en Catalan» es de series: el tracker rechazaba la película por no llevar temporada ni capítulo."""
    iid = _peli(db_conn, tmp_path, "cat / jpn", mal_id="5114")
    r = uq.queue_upload_for_item(iid, tracker="mnv", conn=db_conn)
    assert r["status"] == "blocked" and "series de anime" in r["errors"][0]


def test_una_peli_solo_en_latino_a_milnueve_va_a_latino(db_conn, tmp_path, monkeypatch):
    iid = _peli(db_conn, tmp_path, "es-419 / eng")
    ok, job_id = _listo(db_conn, iid, "mnv", monkeypatch)
    assert ok
    _, argv = _argv_del_trabajo(db_conn, job_id)
    assert argv[argv.index("--variante") + 1] == "latino"


# ---------------------------------------------------------------------------
# Se rechaza antes de lanzar, con el mensaje de su norma
# ---------------------------------------------------------------------------

def test_algo_solo_en_catalan_no_se_encola_para_nobs(db_conn, tmp_path):
    iid = _peli(db_conn, tmp_path, "cat / jpn", mal_id="5114")
    r = uq.queue_upload_for_item(iid, tracker="nobs", conn=db_conn)
    assert r["status"] == "blocked" and r["errors"][0].startswith("N.O.B.S no lo admite")
    assert db_conn.execute("SELECT COUNT(*) FROM upload_jobs").fetchone()[0] == 0


def test_y_si_los_idiomas_cambian_despues_de_encolar_falla_antes_de_lanzar(db_conn, tmp_path, monkeypatch):
    iid = _peli(db_conn, tmp_path, "cat")
    ok, job_id = _listo(db_conn, iid, "nobs", monkeypatch)
    fila = dict(db_conn.execute("SELECT status, error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone())
    assert not ok and fila["status"] == "failed" and fila["error_message"].startswith("N.O.B.S no lo admite")


def test_an_iso_without_stored_languages_passes_the_checks_and_queues_for_nobs(db_conn, tmp_path, monkeypatch):
    """Radarr leaves an ISO without languages: the checks and the enqueue rules both read them from the disc."""
    from emuwarr.services import media_info_service
    from emuwarr.services.upload_checks import run_upload_checks
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "ESP / ENG", "subtitle_languages": None})
    monkeypatch.setattr(uq, "_lanzar_trabajo", lambda job_id: None)
    iid = _peli(db_conn, tmp_path, None, nombre="Peli.2024.1080p.BluRay.iso")
    checks = {c["id"]: c["status"] for c in run_upload_checks(db_conn, iid, tracker="nobs")["checks"]}
    assert checks["spanish"] == "ok"
    assert uq.queue_upload_for_item(iid, tracker="nobs", conn=db_conn)["status"] == "queued"


def test_emuwarez_tampoco_encola_lo_que_no_admite(db_conn, tmp_path):
    """The browser's checks may be another tracker's (the first one ticked), so its rules are judged here too."""
    r = uq.queue_upload_for_item(_peli(db_conn, tmp_path, "cat"), tracker="emu", conn=db_conn)
    assert r["status"] == "blocked" and "castellano" in r["errors"][0]
    iid = _peli(db_conn, tmp_path, "spa", nombre="Otra.2024.1080p.WEB-DL.mkv")
    assert uq.queue_upload_for_item(iid, tracker="emu", conn=db_conn)["status"] == "queued"


# ---------------------------------------------------------------------------
# Las comprobaciones con el tracker
# ---------------------------------------------------------------------------

def test_las_comprobaciones_de_un_anime_para_nobs_usan_su_norma(db_conn, tmp_path):
    from emuwarr.services.upload_checks import run_upload_checks
    iid = _peli(db_conn, tmp_path, "es-419 / jpn", mal_id="5114")
    nobs = {c["id"]: c for c in run_upload_checks(db_conn, iid, scope="content", tracker="nobs")["checks"]}
    emu = {c["id"]: c for c in run_upload_checks(db_conn, iid, scope="content")["checks"]}
    assert nobs["spanish"]["status"] == "ok" and nobs["spanish"]["label"] == "Idiomas admitidos en N.O.B.S"
    assert emu["spanish"]["status"] == "fail" and emu["spanish"]["label"] == "No tiene castellano"


def test_la_api_de_reglas_dice_la_norma_de_cada_tracker(db_conn, tmp_path, client, auth_headers):
    iid = _peli(db_conn, tmp_path, "cat / jpn", mal_id="5114")
    mnv = client.get(f"/api/library/{iid}/upload/reglas", params={"tracker": "mnv"}, headers=auth_headers).json()
    nobs = client.get(f"/api/library/{iid}/upload/reglas", params={"tracker": "nobs"}, headers=auth_headers).json()
    assert mnv == {"tracker": "mnv", "permitido": False, "motivo": "Milnueve solo admite el catalán sin castellano en series de anime (su categoría «Anime en Catalan»).", "variante": None}
    assert nobs["permitido"] is False and nobs["variante"] is None
    assert client.get(f"/api/library/{iid}/upload/reglas", params={"tracker": "xyz"}, headers=auth_headers).status_code == 422
    assert client.post(f"/api/library/{iid}/upload/checks", params={"tracker": "xyz"}, headers=auth_headers).status_code == 422


# ---------------------------------------------------------------------------
# Packs: la norma del tracker en cada capítulo
# ---------------------------------------------------------------------------

def _temporada(conn, tmp_path, audios):
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      updated_at)
           VALUES ('series', 'Serie', 2020, 'Parcial', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)""")
    serie = cur.lastrowid
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      parent_id, season_number, updated_at)
           VALUES ('season', 'Serie - Temporada 1', 2020, 'Disponible', 'Sin petición', 'N/A', ?, 1,
                   CURRENT_TIMESTAMP)""", (serie,))
    temporada = cur.lastrowid
    carpeta = tmp_path / "Serie" / "Season 1"
    carpeta.mkdir(parents=True)
    for n, audio in enumerate(audios, start=1):
        f = carpeta / f"S01E0{n}.mkv"
        f.write_bytes(b"video")
        conn.execute(
            """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                          parent_id, season_number, episode_number, path, quality, video_codec,
                                          audio_codec, audio_languages, subtitle_languages, source, updated_at)
               VALUES ('episode', ?, 2020, 'Disponible', 'Sin petición', 'No adaptada', ?, 1, ?, ?, 'WEBDL-1080p',
                       'x264', 'AC3', ?, NULL, 'WEB-DL', CURRENT_TIMESTAMP)""",
            (f"Serie S01E0{n}", temporada, n, str(f), audio))
    conn.commit()
    return temporada


def test_un_pack_a_milnueve_usa_su_norma_en_cada_capitulo(db_conn, tmp_path):
    temporada = _temporada(db_conn, tmp_path, ["es-419", "es-419"])
    emu = build_season_pack_plan(temporada, conn=db_conn)
    mnv = build_season_pack_plan(temporada, conn=db_conn, tracker="mnv")
    assert emu["status"] == "blocked" and any("castellano ni en el audio" in e for e in emu["errors"])
    assert emu["variante"] is None
    assert mnv["status"] == "valid", mnv["errors"]
    assert mnv["variante"] == "latino"


def test_un_capitulo_que_milnueve_no_admite_bloquea_el_pack_con_su_mensaje(db_conn, tmp_path):
    temporada = _temporada(db_conn, tmp_path, ["es-419", "eng"])
    mnv = build_season_pack_plan(temporada, conn=db_conn, tracker="mnv")
    assert mnv["status"] == "blocked"
    assert any(e.startswith("Capítulo 2: Milnueve no lo admite") for e in mnv["errors"])
    r = uq.queue_upload_for_item(temporada, tracker="mnv", conn=db_conn)
    assert r["status"] == "blocked" and r["errors"][0].startswith("Capítulo 2: Milnueve no lo admite")


def test_el_pack_a_milnueve_llega_al_argv_con_su_variante(db_conn, tmp_path, monkeypatch):
    from emuwarr.services import source_assistant
    monkeypatch.setattr(source_assistant, "get_tmdb_available_providers", lambda *a, **kw: [])
    temporada = _temporada(db_conn, tmp_path, ["es-419", "es-419"])
    ok, job_id = _listo(db_conn, temporada, "mnv", monkeypatch)
    assert ok
    _, argv = _argv_del_trabajo(db_conn, job_id)
    assert argv[argv.index("-tk") + 1] == "MNV" and argv[argv.index("--variante") + 1] == "latino"
    assert trackers.obtener("mnv").uploadrr == "MNV"


# ---------------------------------------------------------------------------
# Elegibilidad: el paso «Contenido» del asistente mira cada tracker con clave
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cambio, tag, motivo", [
    ({"banned_groups": ("RARBG",)}, "rarbg", "Capítulos 1, 2: Estricto no admite releases del grupo rarbg."),
    ({"movies_only": True}, None, "Capítulos 1, 2: Estricto solo admite películas."),
    ({"min_resolution": 1080}, None, "Capítulo 2: Estricto solo admite 1080p o más, y esta copia es 720p."),
    # A refused group on a films-only tracker: another Tag wouldn't let the pack in, so it isn't offered.
    ({"movies_only": True, "banned_groups": ("RARBG",)}, "rarbg", "Capítulos 1, 2: Estricto solo admite películas."),
])
def test_un_pack_que_el_tracker_no_admite_se_bloquea_en_el_plan(db_conn, tmp_path, monkeypatch, cambio, tag, motivo):
    import dataclasses
    estricto = dataclasses.replace(trackers.NOBS, id="estricto", nombre="Estricto", prefijo_ajustes="estricto", **cambio)
    monkeypatch.setitem(trackers.TRACKERS, estricto.id, estricto)
    temporada = _temporada(db_conn, tmp_path, ["spa", "spa"])
    db_conn.execute("UPDATE library_items SET resolution = CASE episode_number WHEN 2 THEN '720p' ELSE '1080p' END, "
                    "quality = CASE episode_number WHEN 2 THEN 'WEBDL-720p' ELSE 'WEBDL-1080p' END "
                    "WHERE item_type = 'episode'")
    db_conn.commit()
    plan = build_season_pack_plan(temporada, conn=db_conn, tracker="estricto", tag_override=tag)
    assert plan["status"] == "blocked" and motivo in plan["errors"], plan["errors"]
    # Only a refused group is something the wizard's Tag can fix.
    assert plan["fix"] == ("tag" if cambio.keys() == {"banned_groups"} else None)
    assert build_season_pack_plan(temporada, conn=db_conn, tracker="nobs", tag_override=tag)["status"] == "valid"


def test_la_cola_de_un_pack_cuenta_el_tag_elegido(db_conn, tmp_path, monkeypatch):
    import dataclasses
    estricto = dataclasses.replace(trackers.NOBS, id="estricto", nombre="Estricto", prefijo_ajustes="estricto",
                                   banned_groups=("RARBG",))
    monkeypatch.setitem(trackers.TRACKERS, estricto.id, estricto)
    monkeypatch.setattr(trackers, "motivo_para_no_subir", lambda *_a: None)  # its key
    temporada = _temporada(db_conn, tmp_path, ["spa", "spa"])
    # The pack goes out with its episodes' main group: one RARBG episode out of two ties, and the first (no group) wins.
    db_conn.execute("UPDATE library_items SET release_group = 'RARBG' WHERE episode_number = 2")
    db_conn.commit()
    r = uq.queue_upload_for_item(temporada, tracker="estricto", conn=db_conn)
    assert not any("grupo" in e for e in r.get("errors") or []), r
    db_conn.execute("DELETE FROM upload_jobs")
    db_conn.execute("UPDATE library_items SET release_group = 'RARBG' WHERE episode_number IS NOT NULL")
    db_conn.commit()
    r = uq.queue_upload_for_item(temporada, tracker="estricto", conn=db_conn)
    assert r["status"] == "blocked" and "grupo RARBG" in r["errors"][0], r
    r = uq.queue_upload_for_item(temporada, tracker="estricto", tag_override="MIOS", conn=db_conn)
    assert not any("grupo" in e for e in r.get("errors") or []), r


def test_el_asistente_cuenta_el_tag_elegido_del_pack(db_conn, tmp_path, monkeypatch, client, auth_headers):
    """The wizard's pack plan and the rules of each tracker in its Resumen go by the Tag chosen for the pack, like the
    queue: a pack doesn't save it before uploading."""
    import dataclasses
    estricto = dataclasses.replace(trackers.NOBS, id="estricto", nombre="Estricto", prefijo_ajustes="estricto",
                                   banned_groups=("RARBG",))
    monkeypatch.setitem(trackers.TRACKERS, estricto.id, estricto)
    temporada = _temporada(db_conn, tmp_path, ["spa", "spa"])
    db_conn.execute("UPDATE library_items SET release_group = 'RARBG' WHERE item_type = 'episode'")
    db_conn.commit()
    plan_url = f"/api/library/season/{temporada}/pack-preview"
    plan = client.get(plan_url, params={"tracker": "estricto"}, headers=auth_headers).json()
    assert plan["status"] == "blocked" and plan["fix"] == "tag", plan["errors"]
    plan = client.get(plan_url, params={"tracker": "estricto", "tag": "MIOS"}, headers=auth_headers).json()
    assert plan["status"] == "valid" and plan["release_tag"] == "MIOS", plan["errors"]
    reglas_url = f"/api/library/{temporada}/upload/reglas"
    assert client.get(reglas_url, params={"tracker": "estricto", "tag": "RARBG"}, headers=auth_headers).json()["permitido"] is False
    # "" is «Sin Tag»: no group to refuse.
    assert client.get(reglas_url, params={"tracker": "estricto", "tag": ""}, headers=auth_headers).json()["permitido"] is True


def test_summary_and_queue_use_the_same_source_for_a_season_pack(db_conn, tmp_path, client, auth_headers, monkeypatch):
    from dataclasses import replace

    site = replace(trackers.obtener("dark"), group_only_types=(("GRUPO", ("webdl",)),))
    monkeypatch.setitem(trackers.TRACKERS, site.id, site)
    set_setting(db_conn, "dark.api_key", "test")
    season = _temporada(db_conn, tmp_path, ["spa / eng", "spa / eng"])
    db_conn.execute("UPDATE library_items SET original_language = 'eng', release_group = 'GRUPO'")
    db_conn.execute(
        "INSERT INTO nomenclature_proposals (library_item_id, status, source) "
        "SELECT id, 'draft', 'WEB-DL' FROM library_items WHERE item_type = 'episode'"
    )
    db_conn.commit()
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda *_args: [])

    base = f"/api/library/{season}/upload"
    params = {"tracker": "dark", "tag": "GRUPO"}

    def rules(**changes):
        return client.get(base + "/reglas", params={**params, **changes}, headers=auth_headers).json()

    assert rules()["permitido"] is True
    assert rules(source="")["permitido"] is True
    assert rules(source="WEB-DL")["permitido"] is True
    edited = rules(source="BluRay")
    assert edited["permitido"] is False
    queued = client.post(base + "/queue", json={**params, "source": "BluRay"}, headers=auth_headers).json()
    assert queued["status"] == "blocked" and queued["errors"] == [edited["motivo"]]


def _anime_solo_en_catalan(conn, tmp_path):
    """Una temporada de anime (id de MyAnimeList, como la deja la sincronización en serie, temporada y capítulos) con
    el audio solo en catalán y japonés, sin subtítulos: Detective Conan T1 en el NAS de Gabriel."""
    temporada = _temporada(conn, tmp_path, ["cat / jpn", "cat / jpn"])
    conn.execute("UPDATE library_items SET mal_id = '235'")
    conn.commit()
    return temporada


def _por_tracker(filas):
    return {f["tracker"]: f for f in filas}


def test_la_elegibilidad_de_un_anime_solo_en_catalan_lo_deja_solo_a_milnueve(db_conn, tmp_path):
    from emuwarr.services.library import get_library_item
    from emuwarr.services.tracker_rules import eligibility
    temporada = _anime_solo_en_catalan(db_conn, tmp_path)
    r = eligibility(db_conn, get_library_item(db_conn, temporada))
    pack = _por_tracker(r["trackers"])
    assert list(pack) == ["emu", "nobs", "mnv"]
    assert pack["mnv"]["permitido"] is True and pack["mnv"]["variante"] == "anime_catalan"
    assert pack["mnv"]["nombre"] == "Milnueve"
    assert pack["emu"]["permitido"] is False and "castellano ni en el audio" in pack["emu"]["motivo"]
    assert pack["nobs"]["permitido"] is False and pack["nobs"]["motivo"].startswith("Capítulos 1, 2: N.O.B.S no lo admite")
    assert len(r["capitulos"]) == 2
    for capitulo in r["capitulos"]:
        cada = _por_tracker(capitulo["trackers"])
        assert cada["mnv"]["permitido"] is True and cada["mnv"]["variante"] == "anime_catalan"
        assert cada["emu"]["permitido"] is False and cada["nobs"]["permitido"] is False
    # Con lo que dice la elegibilidad, el plan del pack para Milnueve no se bloquea y el de eMuwarez sí, como siempre.
    assert build_season_pack_plan(temporada, conn=db_conn, tracker="mnv")["status"] == "valid"
    assert build_season_pack_plan(temporada, conn=db_conn)["status"] == "blocked"


def test_la_api_de_elegibilidad_y_el_plan_del_pack_por_tracker(db_conn, tmp_path, client, auth_headers):
    temporada = _anime_solo_en_catalan(db_conn, tmp_path)
    r = client.get(f"/api/library/{temporada}/upload/elegibilidad", headers=auth_headers)
    assert r.status_code == 200
    pack = _por_tracker(r.json()["trackers"])
    assert pack["mnv"] == {"tracker": "mnv", "nombre": "Milnueve", "permitido": True,
                           "motivo": "Todos los capítulos tienen idiomas admitidos.", "variante": "anime_catalan"}
    assert client.get("/api/library/999999/upload/elegibilidad", headers=auth_headers).status_code == 404

    url = f"/api/library/season/{temporada}/pack-preview"
    mnv = client.get(url, params={"tracker": "mnv"}, headers=auth_headers).json()
    assert mnv["status"] == "valid", mnv["errors"]
    emu = client.get(url, headers=auth_headers).json()
    assert emu["status"] == "blocked" and any("castellano ni en el audio" in e for e in emu["errors"])
    assert client.get(url, params={"tracker": "xyz"}, headers=auth_headers).status_code == 422


def test_solo_con_emuwarez_la_elegibilidad_es_la_de_siempre(db_conn, tmp_path):
    from emuwarr.services.library import get_library_item
    from emuwarr.services.tracker_rules import eligibility
    for clave in ("nobs.api_key", "mnv.api_key"):
        set_setting(db_conn, clave, "")
    db_conn.commit()
    temporada = _anime_solo_en_catalan(db_conn, tmp_path)
    r = eligibility(db_conn, get_library_item(db_conn, temporada))
    assert [t["tracker"] for t in r["trackers"]] == ["emu"]
    assert r["trackers"][0]["permitido"] is False and r["trackers"][0]["variante"] is None
    assert all([t["tracker"] for t in c["trackers"]] == ["emu"] for c in r["capitulos"])
    espanol = _temporada(db_conn, tmp_path / "otra", ["spa", "spa"])
    assert eligibility(db_conn, get_library_item(db_conn, espanol))["trackers"][0]["permitido"] is True


# ---------------------------------------------------------------------------
# El idioma elegido en «Ver pistas» para una pista sin idioma cuenta para las normas
# ---------------------------------------------------------------------------

@pytest.fixture
def pistas_und(monkeypatch):
    """Todo fichero, a ojos de `mkvmerge -J`, con una sola pista de audio sin idioma (id 1)."""
    from emuwarr.services import mkv_remux
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": True, "path": "mkvmerge"})
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "video", "properties": {}},
        {"id": 1, "type": "audio", "properties": {"language": "und"}}]}})


def test_se_encola_para_nobs_con_el_idioma_elegido(db_conn, tmp_path, pistas_und):
    iid = _peli(db_conn, tmp_path, "und")
    assert uq.queue_upload_for_item(iid, tracker="nobs", conn=db_conn)["status"] == "blocked"
    r = uq.queue_upload_for_item(iid, tracker="nobs", remux_overrides={1: {"language": "spa"}}, conn=db_conn)
    assert r["status"] == "queued", r["errors"]


def test_la_api_de_reglas_cuenta_el_idioma_elegido(db_conn, tmp_path, client, auth_headers, pistas_und):
    iid = _peli(db_conn, tmp_path, "und")
    url = f"/api/library/{iid}/upload/reglas"
    assert client.get(url, params={"tracker": "nobs"}, headers=auth_headers).json()["permitido"] is False
    r = client.get(url, params={"tracker": "nobs", "idiomas": '{"1": "es-419"}'}, headers=auth_headers).json()
    assert r["permitido"] is True and r["variante"] is None


def test_un_pack_cuenta_el_idioma_elegido_en_cada_capitulo(db_conn, tmp_path, pistas_und):
    temporada = _temporada(db_conn, tmp_path, ["und", "und"])
    assert build_season_pack_plan(temporada, conn=db_conn, tracker="nobs")["status"] == "blocked"
    plan = build_season_pack_plan(temporada, conn=db_conn, tracker="nobs", idiomas_audio={"1": "spa"})
    assert plan["status"] == "valid", plan["errors"]


def test_antes_de_lanzar_manda_el_fichero_preparado(db_conn, tmp_path, monkeypatch, pistas_und):
    """Con la pista aún sin idioma en el fichero preparado (no se pudo escribir el elegido), no se lanza."""
    iid = _peli(db_conn, tmp_path, "spa")
    preparado = tmp_path / "uploads" / "Peli.mkv"
    preparado.write_bytes(b"x")
    from emuwarr.services import upload_preflight
    monkeypatch.setattr(upload_preflight, "validate_upload_preconditions", lambda *a, **k: {"ok": True, "errors": []})
    job_id = _trabajo(db_conn, iid, "emu")
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(preparado), job_id))
    db_conn.commit()
    assert not uq._populate_ready(job_id, iid, db_conn)
    error = db_conn.execute("SELECT error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]
    assert error.startswith("«Peli.mkv»: La pista de audio 1 no tiene idioma")


def test_antes_de_lanzar_un_mkv_que_no_se_lee_falla(db_conn, tmp_path, monkeypatch):
    from emuwarr.services import mkv_remux, upload_preflight
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": True, "path": "mkvmerge"})
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": False, "error": "x"})
    monkeypatch.setattr(upload_preflight, "validate_upload_preconditions", lambda *a, **k: {"ok": True, "errors": []})
    iid = _peli(db_conn, tmp_path, "spa")
    preparado = tmp_path / "uploads" / "Peli.mkv"
    preparado.write_bytes(b"x")
    job_id = _trabajo(db_conn, iid, "emu")
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(preparado), job_id))
    db_conn.commit()
    assert not uq._populate_ready(job_id, iid, db_conn)
    error = db_conn.execute("SELECT error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]
    assert error == "«Peli.mkv»: no se pudo comprobar el idioma de las pistas (x)."


def test_la_api_de_comprobaciones_pasa_los_destinos(client, auth_headers, monkeypatch):
    """`trackers` (the ones ticked in the Resumen) reaches the checks as `destinos`; an unknown one is a 422."""
    from emuwarr.services import upload_checks
    visto = {}

    def falso(conn, item_id, **k):
        visto.update(k)
        return {"checks": [], "ready": True}
    monkeypatch.setattr(upload_checks, "run_upload_checks", falso)
    client.post("/api/library/1/upload/checks", params={"tracker": "nobs", "trackers": "emu,nobs"}, headers=auth_headers)
    assert visto["destinos"] == ["emu", "nobs"] and visto["tracker"] == "nobs"
    visto.clear()
    client.post("/api/library/1/upload/checks", headers=auth_headers)
    assert "destinos" not in visto
    assert client.post("/api/library/1/upload/checks", params={"trackers": "emu,xyz"},
                       headers=auth_headers).status_code == 422


def test_antes_de_lanzar_a_otro_tracker_mira_los_idiomas_del_fichero_preparado(db_conn, tmp_path, monkeypatch):
    """The prepared file carries the language chosen in «Ver pistas»: the library file, read again, must not win."""
    from emuwarr.services import media_info_service, mkv_remux, upload_preflight
    # The track read (mkvmerge, when installed) would refuse these bytes: only MediaInfo's answer is under test.
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": False, "path": None})
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": False, "error": "x"})
    iid = _peli(db_conn, tmp_path, "spa")
    preparado = tmp_path / "uploads" / "Peli.mkv"
    preparado.parent.mkdir(exist_ok=True)
    preparado.write_bytes(b"x")
    leidos = {str(preparado): {"audio_languages": "ESP", "subtitle_languages": None}}
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: leidos.get(p, {"audio_languages": "FRA", "subtitle_languages": None}))
    monkeypatch.setattr(upload_preflight, "validate_upload_preconditions", lambda *a, **k: {"ok": True, "errors": []})
    job_id = _trabajo(db_conn, iid, "nobs")
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(preparado), job_id))
    db_conn.commit()
    assert uq._populate_ready(job_id, iid, db_conn), db_conn.execute(
        "SELECT error_message FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0]
    leidos.clear()  # the prepared file's read (FRA now) decides, not the library's
    media_info_service.forget_summaries()
    job2 = _trabajo(db_conn, iid, "nobs")
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(preparado), job2))
    db_conn.commit()
    assert not uq._populate_ready(job2, iid, db_conn)


def _proposal(conn, iid, name, *, edited=False):
    """A saved proposal, the only one in force (the earlier ones expire)."""
    conn.execute("UPDATE nomenclature_proposals SET status = 'expired' WHERE library_item_id = ?", (iid,))
    at = f"2026-01-01 00:0{conn.execute('SELECT COUNT(*) FROM nomenclature_proposals').fetchone()[0]}:00"
    cur = conn.execute(
        "INSERT INTO nomenclature_proposals (library_item_id, status, proposed_torrent_name, proposed_filename,"
        " release_tag, fields_json, created_at, updated_at) VALUES (?, 'valid', ?, ?, ?, ?, ?, ?)",
        (iid, f"{name} 2024 1080p WEB-DL", f"{name}.2024.1080p.WEB-DL", name,
         '{"provider": null}' if edited else None, at, at))
    conn.commit()
    return cur.lastrowid


@pytest.mark.parametrize("pinned_is_edited", [True, False])
@pytest.mark.parametrize("saved, tracker", [("waiting", "emu"), ("preparing", "emu"), ("preparing", "nobs")])
def test_the_torrent_and_its_file_go_by_the_same_proposal(db_conn, tmp_path, monkeypatch, saved, tracker,
                                                          pinned_is_edited):
    """Another proposal saved while the job waits in the queue, or while its file is prepared, must not name only one."""
    from emuwarr.services import nomenclature, tracker_rules, upload_execution, upload_preflight
    # Rebuilding an automatic proposal of older rules isn't what's under test: the latest saved is in force.
    monkeypatch.setattr(uq, "_propuesta_vigente",
                        lambda item_id, conn: nomenclature.get_latest_nomenclature_proposal(item_id, conn=conn))
    monkeypatch.setattr(upload_preflight, "validate_upload_preconditions", lambda *a, **k: {"ok": True, "errors": []})
    monkeypatch.setattr(uq, "_season_upload_preconditions", lambda *a, **k: [])
    monkeypatch.setattr(upload_execution, "start_upload_job", lambda *a, **k: {"ok": True})
    seen = {}
    rules, ready = tracker_rules.rules_for_upload, uq._marcar_lista
    monkeypatch.setattr(tracker_rules, "rules_for_upload",
                        lambda *a, **k: seen.update(judged=k["proposal"]["release_tag"]) or rules(*a, **k))
    monkeypatch.setattr(uq, "_marcar_lista", lambda *a, **k: seen.update(group=k["grupo"]) or ready(*a, **k))
    iid = _peli(db_conn, tmp_path, "spa")
    pinned = _proposal(db_conn, iid, "Pinned", edited=pinned_is_edited)
    job_id = _trabajo(db_conn, iid, tracker)
    db_conn.execute("UPDATE upload_jobs SET nomenclature_proposal_id = ?, status = 'queued' WHERE id = ?", (pinned, job_id))
    db_conn.commit()
    work = uq._cargar_trabajo(job_id, db_conn)
    db_conn.execute("UPDATE upload_jobs SET status = 'preparing' WHERE id = ?", (job_id,))
    if saved == "waiting":
        _proposal(db_conn, iid, "Later", edited=True)
    assert uq._check_generic_upload_preconditions(job_id, iid, False, db_conn)
    assert uq._paso_nombre(work)
    if saved == "preparing":
        _proposal(db_conn, iid, "Later", edited=True)
    assert uq._paso_iniciar(work)
    # What the user wrote wins over a later one; an automatic name gives way until the file has it.
    name = "Later" if saved == "waiting" and not pinned_is_edited else "Pinned"
    assert work.ficheros[0][2] == f"Peli.2024.1080p-{name}.mkv"
    assert seen == {"group": name} | ({"judged": name} if tracker != "emu" else {})
    if tracker == "emu":  # the others name the torrent themselves
        _fila, argv = _argv_del_trabajo(db_conn, job_id)
        assert argv[argv.index("-mt") + 1] == f"{name} 2024 1080p WEB-DL"


def test_a_castilian_commentary_does_not_count_once_a_language_is_chosen(db_conn, tmp_path, monkeypatch):
    """The checks counted every track and said «ready»; the queue leaves commentary out and refused the same file."""
    from emuwarr.services import mkv_remux, tracker_rules
    from emuwarr.services.upload_checks import run_upload_checks
    item_id = _peli(db_conn, tmp_path, "UND / ESP")
    monkeypatch.setattr(mkv_remux, "_secundarias_por_mediainfo", lambda ruta: [])
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "video", "properties": {}},
        {"id": 1, "type": "audio", "properties": {"language": "und"}},
        {"id": 2, "type": "audio", "properties": {"language": "spa", "track_name": "Comentarios del director"}}]}})
    item = dict(db_conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone())
    for chosen, allowed in (("eng", False), ("spa", True)):
        checks = run_upload_checks(db_conn, item_id, scope="content", ajustes={"idiomas": {"1": chosen}})
        assert {c["id"]: c["status"] for c in checks["checks"]}["spanish"] == ("ok" if allowed else "fail")
        assert tracker_rules.rules_for_upload(db_conn, item, "emu", languages={"1": chosen}).permitido is allowed
