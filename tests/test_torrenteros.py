"""Torrenteros (TTR): Castilian or Latino audio only, no VOSE, no anime categories."""
from __future__ import annotations

import json
from pathlib import Path

from emuwarez_uploadrr.services.reglas_tracker import reglas_de
from emuwarez_uploadrr.services.trackers import TRACKERS, obtener
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command

TABLA = Path(__file__).resolve().parents[1] / "uploadrr" / "data" / "trackers" / "TTR.json"


def _item(audio, subs=None):
    return {"audio_languages": audio, "subtitle_languages": subs}


def test_ttr_is_registered_without_vose():
    assert TRACKERS["ttr"] is obtener("ttr")
    assert obtener("ttr").accepts_vose is False and obtener("nobs").accepts_vose is True


def test_castilian_audio_is_admitted():
    reglas = reglas_de("ttr", _item("spa / eng"))
    assert reglas.permitido is True and reglas.variante is None


def test_latino_audio_is_admitted_without_variant():
    reglas = reglas_de("ttr", _item("es-419 / eng"))
    assert reglas.permitido is True and reglas.variante is None


def test_english_audio_with_spanish_subtitles_is_refused_but_nobs_takes_it():
    reglas = reglas_de("ttr", _item("eng", "spa"))
    assert reglas.permitido is False
    assert reglas.motivo == "Torrenteros no lo admite: el audio (eng) no está en castellano ni latino."
    assert "subtítulos" not in reglas.motivo
    assert reglas_de("nobs", _item("eng", "spa")).permitido is True


def test_anime_gets_the_variant_and_the_table_falls_back_to_movies_and_tv():
    variante = reglas_de("ttr", _item("spa / jpn"), anime=True).variante
    assert variante == "anime"
    tabla = json.loads(TABLA.read_text(encoding="utf-8"))
    ids = {t: e["id"] for e in tabla["categories"] for t in e["tokens"]}
    assert f"movie_{variante}" not in ids and f"tv_{variante}" not in ids
    assert (ids["movie"], ids["tv"]) == (1, 2)


def test_the_apps_argv_carries_the_tracker_and_the_name():
    cmd = build_uploadrr_emu_command(python_path="py", uploadrr_script_path="upload.py", prepared_path="/data/x.mkv",
                                     torrent_name="X.2024.1080p", category="movie", tracker="TTR")
    assert cmd[cmd.index("-tk") + 1] == "TTR"
    assert cmd[cmd.index("-mt") + 1] == "X.2024.1080p"
