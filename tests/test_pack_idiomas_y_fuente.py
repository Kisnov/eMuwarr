"""El idioma elegido para las pistas de audio sin idioma de un pack de
temporada, y el aviso de Source cuando MediaInfo dice otra cosa.

- Un pack solo avisaba de que una pista no tenía idioma y no dejaba elegirlo.
  Ahora se elige una vez por posición de audio y llega al nombre del pack, al
  de cada capítulo y al remux de cada capítulo al subir (mismas posiciones).
- Cuando la Internal Source Tool (MediaInfo) apunta a otro source que el nombre
  o Radarr/Sonarr, el asistente lo dice con una frase, sin bloquear.
"""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.mkv_remux import (build_remux_plan, idiomas_elegidos, idiomas_por_posicion,
                                                  overrides_de_idiomas)
from emuwarez_uploadrr.services.season_pack import (build_season_pack_plan, get_season_episode_names,
                                                    get_season_episode_remux_previews, recalcular_audio_del_pack)
from emuwarez_uploadrr.services.source_assistant import aviso_source_discrepante

from .mkv_sinteticos import hacer_mkv, requiere_herramientas

pytestmark = pytest.mark.usefixtures("emu_key")


def _open(isolated_db):
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _temporada(conn, carpeta, audios_por_capitulo):
    """Una serie con una temporada completa; un MKV de verdad por capítulo."""
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status, updated_at)
           VALUES ('series', 'Serie', 2020, 'Parcial', 'Sin petición', 'N/A', CURRENT_TIMESTAMP)""")
    serie = cur.lastrowid
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      parent_id, season_number, updated_at)
           VALUES ('season', 'Serie - Temporada 1', 2020, 'Parcial', 'Sin petición', 'N/A', ?, 1, CURRENT_TIMESTAMP)""",
        (serie,))
    temporada = cur.lastrowid
    capitulos = []
    for n, audios in enumerate(audios_por_capitulo, 1):
        ruta = hacer_mkv(carpeta / f"Serie.S01E0{n}.1080p.WEB-DL.mkv", audios=audios, subs=({"lang": "es"},))
        cur = conn.execute(
            """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                          parent_id, season_number, episode_number, path, quality,
                                          subtitle_languages, updated_at)
               VALUES ('episode', ?, 2020, 'Disponible', 'Sin petición', 'No adaptada', ?, 1, ?, ?, 'WEBDL-1080p',
                       'spa', CURRENT_TIMESTAMP)""",
            (f"Serie S01E0{n}", temporada, n, str(ruta)))
        capitulos.append((cur.lastrowid, str(ruta)))
    conn.commit()
    return temporada, capitulos


# --- Idiomas por posición (puro) ----------------------------------------------

def test_los_idiomas_por_posicion_se_limpian():
    # Del JSON del trabajo vuelven con la clave en texto; lo que no es una opción se descarta.
    assert idiomas_por_posicion({"2": "spa", "1": "klingon", "x": "eng", "0": "eng"}) == {2: "spa"}
    assert idiomas_por_posicion(None) == {}


def test_los_overrides_de_un_fichero_solo_tocan_pistas_sin_idioma():
    datos = {"tracks": [
        {"id": 0, "type": "video", "properties": {}},
        {"id": 1, "type": "audio", "properties": {"language": "und"}},
        {"id": 2, "type": "audio", "properties": {"language": "eng"}},
    ]}
    # La posición 2 ya trae inglés: un pack que la elige para otro capítulo no la pisa aquí.
    assert overrides_de_idiomas(datos, {"1": "spa", "2": "cat", "7": "eng"}) == {1: {"language": "spa"}}


# --- El pack, con MKV de verdad -----------------------------------------------

@requiere_herramientas
def test_el_idioma_elegido_llega_al_nombre_del_pack_y_a_cada_capitulo(isolated_db, tmp_path):
    conn = _open(isolated_db)
    audios = ({"lang": "und"}, {"lang": "en"})
    temporada, capitulos = _temporada(conn, tmp_path, [audios, audios])

    sin = build_season_pack_plan(temporada, conn=conn)
    assert sin["status"] == "valid"
    assert " ENG DD 5.1" in sin["season_pack_title"]
    assert "Capítulo(s) 1, 2" in sin["audio_warning"]
    assert [(p["posicion"], p["capitulos"], p["idioma"]) for p in sin["pistas_sin_idioma"]] == [(1, [1, 2], None)]
    assert sin["pistas_sin_idioma"][0]["pista"] == "DD 5.1"
    assert any(o["code"] == "spa" for o in sin["idiomas_elegibles"])

    con = build_season_pack_plan(temporada, conn=conn, idiomas_audio={"1": "spa"})
    assert con["status"] == "valid"
    assert " DUAL DD 5.1" in con["season_pack_title"]
    assert all("DUAL" in ep["nombre"] for ep in con["episodes"])
    assert con["audio_warning"] is None
    # La pista sigue en el selector, ya con lo elegido: se puede cambiar.
    assert con["pistas_sin_idioma"][0]["idioma"] == "spa"
    assert con["idiomas_audio"] == {1: "spa"}

    # El recálculo barato del asistente da lo mismo que el plan entero.
    audio = recalcular_audio_del_pack(temporada, {"1": "spa"}, conn=conn)
    assert (audio["audio_summary"], audio["custom"], audio["audio_warning"]) == (
        con["audio_summary"], con["custom"], None)

    # "Ver nombre de todos los capítulos" y "Ver Pistas" dicen lo mismo.
    nombres = get_season_episode_names(temporada, conn=conn, idiomas_audio={"1": "spa"})["episodes"]
    assert all("DUAL" in e["torrent_name"] for e in nombres)
    pistas = get_season_episode_remux_previews(temporada, conn=conn, idiomas_audio={"1": "spa"})["episodes"]
    for e in pistas:
        audio_tracks = [t for t in e["plan"]["tracks"] if t["type"] == "audio"]
        assert audio_tracks[0]["language_after"] == "spa"
    conn.close()


@requiere_herramientas
def test_el_idioma_elegido_no_se_guarda_como_propuesta_del_capitulo(isolated_db, tmp_path):
    from emuwarez_uploadrr.services.nomenclature import get_latest_nomenclature_proposal
    conn = _open(isolated_db)
    audios = ({"lang": "und"}, {"lang": "en"})
    temporada, capitulos = _temporada(conn, tmp_path, [audios])
    build_season_pack_plan(temporada, conn=conn, idiomas_audio={"1": "spa"})
    guardada = get_latest_nomenclature_proposal(capitulos[0][0], conn=conn)
    assert guardada is None or "DUAL" not in (guardada.get("proposed_torrent_name") or "")
    conn.close()


@requiere_herramientas
def test_el_remux_de_cada_capitulo_lleva_el_idioma_que_dice_el_nombre(isolated_db, tmp_path):
    conn = _open(isolated_db)
    temporada, capitulos = _temporada(conn, tmp_path, [({"lang": "und"}, {"lang": "en"})] * 2)
    ajustes = {"idiomas": {"1": "spa"}}
    for item_id, ruta in capitulos:
        overrides = uq._overrides_de_pack(ruta, ajustes)
        # Fijada a su pista: si otra subida reordena el capítulo antes de aplicarlo, sigue yendo a la misma.
        assert [(ov["language"], ov["pista"]["type"], bool(ov["pista"]["uid"])) for ov in overrides.values()] == [
            ("spa", "audio", True)]
        plan = build_remux_plan(item_id, conn=conn, ruta=ruta, idiomas=idiomas_elegidos(overrides))
        audio = [t for t in plan["tracks"] if t["type"] == "audio"]
        assert [t["language_after"] for t in audio][0] == "spa"
    # Sin nada elegido, el remux de un pack sigue sin overrides.
    assert uq._overrides_de_pack(capitulos[0][1], {}) is None
    conn.close()


def test_los_idiomas_viajan_con_los_ajustes_del_pack(isolated_db):
    conn = _open(isolated_db)
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      season_number, updated_at)
           VALUES ('season', 'Serie - Temporada 1', 2020, 'Parcial', 'Sin petición', 'N/A', 1, CURRENT_TIMESTAMP)""")
    conn.commit()
    r = uq.queue_upload_for_item(cur.lastrowid, idiomas_audio={"1": "spa", "2": "nada"}, conn=conn)
    fila = conn.execute("SELECT season_overrides_json FROM upload_jobs WHERE id = ?", (r["job"]["id"],)).fetchone()
    guardado = json.loads(fila["season_overrides_json"])
    assert guardado["idiomas"] == {"1": "spa"}
    assert uq._ajustes_de_pack(guardado)["idiomas_audio"] == {"1": "spa"}
    conn.close()


def test_el_endpoint_del_audio_del_pack(client, auth_headers, isolated_db, monkeypatch):
    from emuwarez_uploadrr.web.api import season_pack as api
    visto = {}

    def falso(season_id, idiomas, conn=None):
        visto["idiomas"] = idiomas
        return {"audio_summary": "DUAL DD 5.1", "custom": False, "audio_warning": None,
                "pistas_sin_idioma": [], "idiomas_audio": {1: "spa"}}

    monkeypatch.setattr(api, "recalcular_audio_del_pack", falso)
    r = client.get("/api/library/season/5/pack-audio", params={"idiomas": '{"1": "spa"}'}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["audio_summary"] == "DUAL DD 5.1"
    assert visto["idiomas"] == {"1": "spa"}
    # Un JSON roto es "nada elegido", no un 500.
    client.get("/api/library/season/5/pack-audio", params={"idiomas": "{roto"}, headers=auth_headers)
    assert visto["idiomas"] is None


# --- Aviso de Source -----------------------------------------------------------

@pytest.mark.parametrize("comparacion, esperado", [
    (None, None),
    ({"from_name": "WEB-DL", "from_radarr": "WEB-DL", "from_mediainfo": None}, None),
    ({"from_name": "WEB-DL", "from_radarr": None, "from_mediainfo": "WEB-DL"}, None),
    # Solo el nombre y Radarr/Sonarr discrepan: no es lo que dice MediaInfo.
    ({"from_name": "WEB-DL", "from_radarr": "BluRay", "from_mediainfo": None}, None),
])
def test_sin_discrepancia_de_mediainfo_no_hay_aviso(comparacion, esperado):
    assert aviso_source_discrepante(comparacion) is esperado


def test_el_aviso_dice_que_dice_cada_lado_y_donde_cambiarlo():
    aviso = aviso_source_discrepante({"from_name": "WEB-DL", "from_radarr": "WEB-DL",
                                      "from_mediainfo": "BDRemux", "mediainfo_confirmed": False})
    assert aviso.startswith("MediaInfo (por el bitrate y el audio) sugiere BDRemux")
    assert "el nombre del archivo dice WEB-DL" in aviso and "Radarr/Sonarr dice WEB-DL" in aviso
    assert "cámbialo en Source" in aviso and "No bloquea" in aviso
    # Con la detección confirmada se dice con más seguridad, y un lado que coincide no se nombra.
    aviso = aviso_source_discrepante({"from_name": "WEB-DL", "from_radarr": "BluRay",
                                      "from_mediainfo": "BluRay", "mediainfo_confirmed": True})
    assert aviso.startswith("MediaInfo indica BluRay, pero el nombre del archivo dice WEB-DL.")


@requiere_herramientas
def test_el_asistente_devuelve_el_aviso_de_source(isolated_db, tmp_path):
    from emuwarez_uploadrr.services.source_assistant import build_editable_nomenclature_fields
    conn = _open(isolated_db)
    ruta = hacer_mkv(tmp_path / "Peli.2024.1080p.WEB-DL.mkv", audios=({"lang": "es"},))
    cur = conn.execute(
        "INSERT INTO library_items (item_type, title, year, local_status, request_status, path, resolution) "
        "VALUES ('movie', 'Peli', 2024, 'Disponible', 'Sin petición', ?, '1080p')", (str(ruta),))
    conn.commit()
    campos = build_editable_nomenclature_fields(cur.lastrowid, conn=conn)
    assert campos["source_mismatch_warning"] == aviso_source_discrepante(campos["source_comparison"])
    conn.close()


def test_el_pack_lleva_el_aviso_de_source_del_capitulo_representativo(isolated_db, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import source_assistant
    conn = _open(isolated_db)
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      season_number, updated_at)
           VALUES ('season', 'Serie - Temporada 1', 2020, 'Parcial', 'Sin petición', 'N/A', 1, CURRENT_TIMESTAMP)""")
    temporada = cur.lastrowid
    f = tmp_path / "S01E03.mkv"
    f.write_bytes(b"video")
    conn.execute(
        """INSERT INTO library_items (item_type, title, year, local_status, request_status, nomenclature_status,
                                      parent_id, season_number, episode_number, path, quality, subtitle_languages)
           VALUES ('episode', 'Serie S01E03', 2020, 'Disponible', 'Sin petición', 'No adaptada', ?, 1, 3, ?,
                   'WEBDL-1080p', 'spa')""", (temporada, str(f)))
    conn.commit()
    comparacion = {"from_name": "WEB-DL", "from_radarr": None, "from_mediainfo": "BDRemux",
                   "mediainfo_confirmed": True, "agree": False}
    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields",
                        lambda *a, **k: {"source_comparison": comparacion,
                                         "source_mismatch_warning": aviso_source_discrepante(comparacion)})
    plan = build_season_pack_plan(temporada, conn=conn)
    assert plan["status"] == "valid"
    assert plan["source_mismatch_warning"] == (
        "Capítulo 3: MediaInfo indica BDRemux, pero el nombre del archivo dice WEB-DL. Si el bueno es BDRemux, "
        "cámbialo en Source; si no, déjalo como está. No bloquea la subida.")
    conn.close()


def test_el_idioma_elegido_no_pisa_una_pista_que_ya_lo_trae(tmp_path):
    """Como el remux (build_track_plan): el nombre solo cambia las pistas sin idioma."""
    from unittest.mock import patch
    from emuwarez_uploadrr.services import media_info_service as svc
    f = tmp_path / "cap.mkv"
    f.write_bytes(b"x" * 100)
    info = {"media": {"track": [
        {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080"},
        {"@type": "Audio", "Format": "AC-3", "Channels": "6", "Language": "en"},
    ]}}
    with (
        patch.object(svc, "mediainfo_available", return_value=True),
        patch.object(svc.media_probe, "run_mediainfo_json", return_value=info),
    ):
        informe = svc.build_mediainfo_report(str(f), idiomas_audio={1: "spa"})
    assert informe["audio_summary"] == "ENG DD 5.1"


# --- Aviso de Source concreto: un «sin tocar» con parámetros de encoder ---------

def test_un_bdremux_con_parametros_de_x264_dice_que_es_un_encode_y_gana_al_de_mediainfo():
    """Even with the Source tool off (no from_mediainfo) the encoder fingerprint says it; with the tool on, only this one
    shows, not two notices about the same field."""
    from emuwarez_uploadrr.services.source_assistant import tipo_aviso_source
    apagada = {"from_name": "BDRemux", "from_radarr": None, "from_mediainfo": None, "encoder": "x264"}
    assert aviso_source_discrepante(apagada, "BDRemux") == (
        "El nombre del archivo dice BDRemux, pero el vídeo lleva los parámetros de x264: es un encode, no una copia sin "
        "tocar. Cámbialo en Source (BluRay, o MHD si es un MicroHD). No bloquea la subida.")
    encendida = {**apagada, "from_mediainfo": "BluRay", "mediainfo_confirmed": False}
    assert tipo_aviso_source(encendida, "BDRemux") == "encode"
    assert "x264" in aviso_source_discrepante(encendida, "BDRemux")
    # Radarr's word, or an encoder settings dump without a known name.
    radarr = {"from_name": None, "from_radarr": "Full BluRay", "encoder": ""}
    assert aviso_source_discrepante(radarr, "Full BluRay") == (
        "Radarr/Sonarr dice Full BluRay, pero el vídeo lleva los parámetros de un encoder: es un encode, no una copia "
        "sin tocar. Cámbialo en Source (BluRay, o MHD si es un MicroHD). No bloquea la subida.")


@pytest.mark.parametrize("source, encoder", [
    ("BDRemux", None),      # untouched video: nothing to say
    ("WEB-DL", "x264"),     # some platforms ship an x264 fingerprint: no strong notice
    ("BluRay", "x265"),     # an encode that says so
])
def test_sin_contradiccion_no_hay_aviso_de_encode(source, encoder):
    from emuwarez_uploadrr.services.source_assistant import tipo_aviso_source
    comparacion = {"from_name": source, "from_radarr": None, "from_mediainfo": None, "encoder": encoder}
    assert tipo_aviso_source(comparacion, source) is None
    assert aviso_source_discrepante(comparacion, source) is None


@pytest.mark.parametrize("video, esperado", [
    (None, None),
    ({}, None),
    ({"Encoded_Library": "x264 - core 164 r3095"}, "x264"),
    ({"Writing_library": "x265 3.5"}, "x265"),
    ({"Encoded_Library_Settings": "crf=18"}, ""),
    ({"Writing_library": "ATEME Titan File"}, None),
])
def test_la_huella_del_encoder(video, esperado):
    from emuwarez_uploadrr.services import media_probe
    assert media_probe.encoder_fingerprint(video) == esperado
    assert media_probe.looks_reencoded(video) is (esperado is not None)


def test_read_encoder_lee_la_pista_de_video_y_nunca_lanza(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service as svc
    f = tmp_path / "m.mkv"
    f.write_bytes(b"x")
    monkeypatch.setattr(svc, "mediainfo_available", lambda: True)
    monkeypatch.setattr(svc, "_mediainfo_json", lambda p: {"media": {"track": [
        {"@type": "General"}, {"@type": "Video", "Encoded_Library": "x265 3.5"}]}})
    assert svc.read_encoder(str(f)) == "x265"

    def roto(p):
        raise RuntimeError("mediainfo no respondió")
    monkeypatch.setattr(svc, "_mediainfo_json", roto)
    assert svc.read_encoder(str(f)) is None
    monkeypatch.setattr(svc, "mediainfo_available", lambda: False)
    assert svc.read_encoder(str(f)) is None


@requiere_herramientas
def test_a_pack_choice_keeps_the_language_a_track_name_says(isolated_db, tmp_path):
    """Audio 2 is «English» in the first episode and unnamed in the second: choosing Castilian is for the second only."""
    conn = _open(isolated_db)
    catalan = {"lang": "ca"}
    season, episodes = _temporada(conn, tmp_path, [(catalan, {"lang": "und", "titulo": "English"}), (catalan, {"lang": "und"})])

    plan = build_season_pack_plan(season, conn=conn, idiomas_audio={"2": "spa"})
    assert [(p["posicion"], p["capitulos"], p["idioma"]) for p in plan["pistas_sin_idioma"]] == [(2, [2], "spa")]
    first, second = (ep["nombre"] for ep in plan["episodes"])
    assert "ENG" in first and "ESP" not in first
    assert "ESP" in second and "ENG" not in second
    names = get_season_episode_names(season, conn=conn, idiomas_audio={"2": "spa"})["episodes"]
    assert ["ESP" in e["torrent_name"] for e in names] == [False, True]
    previews = get_season_episode_remux_previews(season, conn=conn, idiomas_audio={"2": "spa"})["episodes"]
    assert [[t["language_after"] for t in e["plan"]["tracks"] if t["type"] == "audio"][1] for e in previews] == ["eng", "spa"]
    # The job writes the same, and the rules judge the same.
    settings = {"idiomas": {"2": "spa"}}
    assert uq._overrides_de_pack(episodes[0][1], settings) is None
    assert [ov["language"] for ov in uq._overrides_de_pack(episodes[1][1], settings).values()] == ["spa"]
    from emuwarez_uploadrr.services.season_pack import _con_idiomas, _get_season_episodes
    judged = _con_idiomas([{"episode": e} for e in _get_season_episodes(season, conn=conn)], {2: "spa"})
    assert ["ESP" in e["episode"]["audio_languages"] for e in judged] == [False, True]
    conn.close()


@requiere_herramientas
def test_a_pack_choice_is_judged_on_the_file_the_pack_is_prepared_from(isolated_db, tmp_path):
    """An episode's own upload left a tagged copy, and then its library file was replaced by an untagged one."""
    from emuwarez_uploadrr.services.season_pack import _con_idiomas, _get_season_episodes
    conn = _open(isolated_db)
    season, [(episode, _path)] = _temporada(conn, tmp_path, [({"lang": "en"}, {"lang": "und"})])
    copy = hacer_mkv(tmp_path / "copy.mkv", audios=({"lang": "en"}, {"lang": "es"}))
    conn.execute("UPDATE library_items SET prepared_path = ? WHERE id = ?", (str(copy), episode))
    conn.commit()

    [judged] = _con_idiomas([{"episode": e} for e in _get_season_episodes(season, conn=conn)], {2: "spa"})
    assert "ESP" in judged["episode"]["audio_languages"]
    conn.close()


@requiere_herramientas
def test_a_failed_pack_does_not_make_its_own_episodes_look_shared(isolated_db, tmp_path, monkeypatch):
    """Without reflink, the links a failed job left in the pack's folder go away when preparing it again."""
    import errno
    import os
    from pathlib import Path

    from emuwarez_uploadrr.services import upload_folder, upload_queue
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks

    def no_reflink(*_a, **_k):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(upload_folder, "clone", no_reflink)
    conn = _open(isolated_db)
    season, _episodes = _temporada(conn, tmp_path, [({"lang": "und", "titulo": "Castellano"},)] * 2)
    plan = build_season_pack_plan(season, conn=conn)
    target, files = upload_queue.planned_preparation(
        conn, season, "emu", [(ep["episode_id"], ep["source_path"], ep["nombre"]) for ep in plan["episodes"]], pack=plan)
    folder = Path(target)
    folder.mkdir(parents=True)
    for _id, source, name in files:
        os.link(source, folder / name)
    job = conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, prepared_path, created_at,
                                    updated_at)
           VALUES (?, 'failed', 'failed', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (season, str(folder))).lastrowid
    conn.commit()

    def check():
        return next(c for c in run_upload_checks(conn, season, scope="content")["checks"] if c["id"] == "idioma_audio")

    assert check()["status"] == "ok"
    conn.execute("UPDATE upload_jobs SET status = 'completed' WHERE id = ?", (job,))  # now it seeds them
    conn.commit()
    assert check()["fix"] == "file_not_editable"
    conn.close()


@requiere_herramientas
def test_a_failed_link_probe_is_said_without_a_remedy_for_the_file(isolated_db, tmp_path, monkeypatch):
    import errno

    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks

    def full(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(upload_folder, "clone", full)
    monkeypatch.setattr(upload_folder, "_link", full)
    conn = _open(isolated_db)
    season, _episodes = _temporada(conn, tmp_path, [({"lang": "und", "titulo": "Castellano"},)])
    check = next(c for c in run_upload_checks(conn, season, scope="content")["checks"] if c["id"] == "idioma_audio")
    error = upload_folder.check_link(_episodes[0][1], root=str(tmp_path / "uploads" / "EMU"))["error"]
    assert (check["status"], check["fix"]) == ("fail", "file_not_editable")
    assert check["message"] == (
        "Capítulo(s) 1: La pista de audio 1 no tiene idioma (und) y no se puede escribir en el archivo: no se puede "
        f"comprobar el enlace en la carpeta de subidas ({error}).")
    conn.close()


@requiere_herramientas
def test_a_pack_that_cannot_be_tagged_is_blocked_before_queueing(isolated_db, tmp_path, monkeypatch):
    """The language is chosen (or in the track's name) but the seeded episodes can't be edited: said per episode."""
    import errno
    import os

    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_checks import run_upload_checks

    def no_reflink(*_a, **_k):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(upload_folder, "clone", no_reflink)
    conn = _open(isolated_db)
    named, unnamed = ({"lang": "und", "titulo": "Castellano"},), ({"lang": "und"},)
    season, episodes = _temporada(conn, tmp_path, [named, unnamed, ({"lang": "es"},), named])

    def check():
        r = run_upload_checks(conn, season, scope="content", ajustes={"idiomas": {"1": "spa"}})
        return next(c for c in r["checks"] if c["id"] == "idioma_audio")

    assert check()["status"] == "ok"
    for _id, path in episodes[:3]:  # the fourth is nobody else's: it can be tagged
        os.link(path, f"{path}.seed")
    blocked = check()
    assert (blocked["status"], blocked["fix"]) == ("fail", "file_not_editable")
    assert blocked["message"] == (
        "Capítulo(s) 1, 2: La pista de audio 1 no tiene idioma (und) y no se puede escribir en el archivo: lo comparten 2 "
        "enlaces duros (un torrent que siembra o una subida anterior). Ponle el idioma con MKVToolNix a una copia y deja "
        "esa copia en la biblioteca, o quita antes lo que lo comparte.")
    conn.close()
