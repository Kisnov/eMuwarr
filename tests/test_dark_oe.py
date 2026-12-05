"""DarkPeers (DARK) and OnlyEncodes+ (OE): two English-speaking UNIT3D trackers with Uploadrr's own naming."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.reglas_tracker import reglas_de, reglas_para_subir
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command, motivo_sin_tipo


@pytest.fixture
def conn(isolated_db):
    with connect(str(isolated_db / "e.db")) as c:
        init_db(c)
        yield c


def _movie(**extra):
    return {"item_type": "movie", "audio_languages": "eng", "original_language": "English",
            "resolution": "1080p", "release_group": "FLUX", **extra}


@pytest.mark.parametrize("tracker_id, name, url, uploadrr", [
    ("dark", "DarkPeers", "https://darkpeers.org", "DARK"),
    ("oe", "OnlyEncodes+", "https://onlyencodes.cc", "OE"),
])
def test_the_rows(tracker_id, name, url, uploadrr):
    t = trackers.obtener(tracker_id)
    assert (t.nombre, t.url, t.uploadrr, t.plataforma) == (name, url, uploadrr, "unit3d")
    assert t.language_rules == trackers.ENGLISH_RULES and t.naming == trackers.NAMING_UPLOADRR


@pytest.mark.parametrize("tracker_id", ["dark", "oe"])
def test_the_english_rule_applies(tracker_id):
    assert reglas_de(tracker_id, _movie()).permitido
    assert reglas_de(tracker_id, _movie(audio_languages="spa / eng")).permitido  # Castilian may come along
    assert not reglas_de(tracker_id, _movie(audio_languages="spa", original_language="Spanish")).permitido


@pytest.mark.parametrize("tracker_id, uploadrr", [("dark", "DARK"), ("oe", "OE")])
def test_the_command_names_the_tracker_and_sends_no_name(tracker_id, uploadrr):
    argv = build_uploadrr_emu_command(
        python_path="/usr/bin/python3", uploadrr_script_path="/opt/Uploadrr/upload.py",
        prepared_path="/data/uploads/Movie.2024.1080p.WEB-DL.mkv", torrent_name=None, tmdb_id="603",
        category="movie", resolution="1080p", release_format="WEB-DL", tracker=uploadrr)
    assert argv[argv.index("-tk") + 1] == uploadrr
    assert "-mt" not in argv


def test_dark_refuses_a_banned_group(conn):
    assert reglas_para_subir(conn, _movie(), "dark").permitido
    assert reglas_para_subir(conn, _movie(release_group="yts"), "dark") == (
        False, "DarkPeers no admite releases del grupo yts.", None)


def test_dark_takes_every_video_format(conn):
    for fmt in ("Full BluRay", "BDRemux", "BluRay", "WEB-DL", "WEBRip", "HDTV"):
        assert motivo_sin_tipo("dark", fmt) is None, fmt


def test_oe_has_no_webrip_or_hdtv_type(conn):
    assert "pixhost" not in trackers.OE.hosts_imagen
    for fmt in ("WEBRip", "HDTV"):
        assert motivo_sin_tipo("oe", fmt) == f"OnlyEncodes+ no tiene el tipo «{fmt}»: esta copia no se puede subir ahí"
    for fmt in ("Full BluRay", "BDRemux", "BluRay", "WEB-DL"):
        assert motivo_sin_tipo("oe", fmt) is None, fmt
