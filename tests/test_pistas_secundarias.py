"""Comentarios y audiodescripción no son idiomas del release."""
from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.services import media_info_service as svc
from emuwarez_uploadrr.services import mkv_remux
from emuwarez_uploadrr.services.emu_format import has_castellano
from emuwarez_uploadrr.services.mkv_remux import build_mkvpropedit_args, build_track_plan, read_tracks_json
from emuwarez_uploadrr.services.tracker_rules import with_chosen_languages, rules_for

from .mkv_sinteticos import hacer_mkv, requiere_herramientas


def _info(audios: list[dict]) -> dict:
    return {"media": {"track": [
        {"@type": "General"},
        {"@type": "Video", "Format": "HEVC", "Width": "1920", "Height": "1080"},
        *[{"@type": "Audio", **a} for a in audios],
    ]}}


def _leer(tmp_path, audios):
    f = tmp_path / "peli.mkv"
    f.write_text("fake")
    with (
        patch.object(svc, "mediainfo_available", return_value=True),
        patch.object(svc.media_probe, "run_mediainfo_json", return_value=_info(audios)),
    ):
        return svc.build_mediainfo_report(str(f)), svc.read_media_info_summary(str(f))


@pytest.mark.parametrize("pista", [
    {"Title": "Commentary"}, {"Title": "Director's Commentary"}, {"Title": "Comentario del director"},
    {"Title": "Inglés - DD 2.0 - Comentarios"}, {"Title": "Audio Description"},
    {"Title": "Audiodescripción"}, {"Title": "Descriptive Video Service"}, {"ServiceKind": "C"},
    {"ServiceKind": "VI"},
])
def test_secundaria_por_titulo_o_service_kind(pista):
    assert svc.es_secundaria(pista)


@pytest.mark.parametrize("pista", [{"Title": "English"}, {"Title": "Español 5.1"}, {"ServiceKind": "CM"}, {},
                                   {"Title": "Sin comentarios"}, {"Title": "No Commentary"}])
def test_una_pista_normal_no_es_secundaria(pista):
    assert not svc.es_secundaria(pista)


def test_la_bandera_de_comentarios_manda_sobre_el_nombre():
    from emuwarez_uploadrr.services.emu_format import cualificadores
    assert cualificadores("Sin comentarios", {"flag_commentary": True}) == ["Comentarios"]
    assert cualificadores("Comentarios del director") == ["Comentarios"]


def test_los_comentarios_en_ingles_no_hacen_dual(tmp_path):
    """Con comentarios en inglés de mejor canal, el nombre decía DUAL DD+ 5.1."""
    informe, resumen = _leer(tmp_path, [
        {"Format": "E-AC-3", "Language": "es", "Channels": "6"},
        {"Format": "E-AC-3", "Language": "en", "Channels": "2"},
        {"Format": "E-AC-3", "Language": "en", "Channels": "6", "Title": "Commentary"},
    ])
    assert informe["audio_summary"] == "ESP DD+ 5.1 ENG DD+ 2.0"
    assert informe["audio_by_language"]["ENG"] == {"codec": "DD+", "channels": "2.0"}
    assert resumen["audio_languages"] == "ESP / ENG"


def test_solo_comentarios_en_ingles_no_es_idioma(tmp_path):
    informe, resumen = _leer(tmp_path, [
        {"Format": "AC-3", "Language": "es", "Channels": "6"},
        {"Format": "AC-3", "Language": "en", "Channels": "6", "Title": "Comentarios del director"},
    ])
    assert informe["audio_summary"] == "ESP DD 5.1"
    assert resumen["audio_languages"] == "ESP"


def test_una_audiodescripcion_en_castellano_no_hace_castellana_la_copia(tmp_path):
    informe, resumen = _leer(tmp_path, [
        {"Format": "AC-3", "Language": "en", "Channels": "6"},
        {"Format": "AC-3", "Language": "es", "Channels": "2", "Title": "Audiodescripción"},
    ])
    assert informe["audio_summary"] == "ENG DD 5.1"
    assert resumen["audio_languages"] == "ENG"
    assert has_castellano(resumen["audio_languages"]) == 0
    # La ficha técnica sigue enseñando las dos pistas.
    assert [r["emu"] for r in informe["rows"] if r["field"] in ("Audio 1", "Audio 2")] == ["ENG DD 5.1", "ESP DD 2.0"]


def test_si_todas_son_secundarias_se_cuentan(tmp_path):
    informe, resumen = _leer(tmp_path, [
        {"Format": "AC-3", "Language": "en", "Channels": "2", "Title": "Commentary"},
    ])
    assert informe["audio_summary"] == "ENG DD 2.0"
    assert resumen["audio_languages"] == "ENG"


def test_el_remux_llama_comentarios_a_una_pista_que_solo_lo_dice_en_ingles():
    plan = build_track_plan({"tracks": [
        {"id": 0, "type": "video", "codec": "HEVC", "properties": {"pixel_dimensions": "1920x1080"}},
        {"id": 1, "type": "audio", "codec": "AC-3", "properties": {"language": "eng", "audio_channels": 6}},
        {"id": 2, "type": "audio", "codec": "AC-3",
         "properties": {"language": "eng", "audio_channels": 2, "track_name": "Director's Commentary"}},
    ]})
    nombres = {t["id"]: t["new_name"] for t in plan["tracks"]}
    assert nombres[2] == "Inglés - DD 2.0 - Comentarios"


def _leido(*audio: dict) -> dict:
    return {"ok": True, "data": {"tracks": [
        {"id": 0, "type": "video", "properties": {}},
        *[{"id": i, "type": "audio", "properties": p} for i, p in enumerate(audio, 1)],
    ]}}


def test_lo_elegido_en_ver_pistas_no_vuelve_a_contar_la_audiodescripcion(monkeypatch):
    """ENG + audiodescripción ESP + una UND a la que se pone inglés: no es castellano."""
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: _leido(
        {"language": "eng"}, {"language": "spa", "flag_visual_impaired": True}, {"language": "und"}))
    item = {"path": "/m/a.mkv", "audio_languages": "ENG / ESP / UND", "subtitle_languages": None}
    elegido = with_chosen_languages(item, languages={"3": "eng"})
    assert elegido["audio_languages"] == "ENG"
    assert not rules_for("emu", elegido).permitido
    # Los demás llamadores siguen viendo todas las pistas, en su posición.
    assert mkv_remux.idiomas_de_las_pistas("a.mkv", idiomas={"3": "eng"}) == ["ENG", "ESP", "ENG"]
    assert mkv_remux.idiomas_de_las_pistas("a.mkv", solo_principales=True) == ["ENG", "UND"]


def test_lo_elegido_cuenta_si_todas_son_secundarias(monkeypatch):
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: _leido(
        {"language": "und", "track_name": "Commentary"}))
    item = {"path": "/m/a.mkv", "audio_languages": "UND"}
    assert with_chosen_languages(item, languages={"1": "spa"})["audio_languages"] == "ESP"



def test_una_audiodescripcion_que_solo_dice_su_service_kind_tampoco_cuenta(monkeypatch):
    """mkvmerge no ve el ServiceKind de AC-3; MediaInfo sí, en el mismo orden de pistas."""
    monkeypatch.setattr(mkv_remux, "read_tracks_json", lambda ruta: _leido(
        {"language": "eng"}, {"language": "spa"}, {"language": "und"}))
    monkeypatch.setattr(svc.media_probe, "run_mediainfo_json", lambda ruta: _info(
        [{"Language": "en"}, {"Language": "es", "ServiceKind": "VI"}, {}]))
    item = {"path": "/m/a.mkv", "audio_languages": "ENG / UND", "subtitle_languages": None}
    elegido = with_chosen_languages(item, languages={"3": "eng"})
    assert elegido["audio_languages"] == "ENG"
    assert not rules_for("emu", elegido).permitido

@requiere_herramientas
def test_tras_el_remux_el_nombre_del_release_deja_fuera_los_comentarios(tmp_path):
    """La bandera de mkvmerge no la lee MediaInfo; el nombre de pista del remux sí."""
    ruta = hacer_mkv(tmp_path / "Peli.mkv", audios=(
        {"lang": "es"}, {"lang": "en", "canales": 2}, {"lang": "en", "comentario": True},
    ))
    plan = build_track_plan(read_tracks_json(str(ruta))["data"], reorder=False)
    subprocess.run(build_mkvpropedit_args(str(ruta), plan), check=True, capture_output=True)
    nombres = [t["properties"].get("track_name") for t in read_tracks_json(str(ruta))["data"]["tracks"]
               if t["type"] == "audio"]
    assert nombres[2] == "Inglés - DD 5.1 - Comentarios"
    assert svc.build_mediainfo_report(str(ruta))["audio_summary"] == "ESP DD 5.1 ENG DD 2.0"
