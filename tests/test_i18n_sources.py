"""Source detection in English: the Internal Source Tool's evidence and verdict, and the source assistant's warnings."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services.source_assistant import aviso_source_discrepante
from emuwarez_uploadrr.services.source_engine import evidence, scoring
from emuwarez_uploadrr.services.source_engine.transcode import analyze_transcode_signals

_MISMATCH = {"from_name": "WEB-DL", "from_radarr": "HDTV", "from_mediainfo": "BDRemux", "mediainfo_confirmed": False}


@pytest.fixture
def english():
    set_language("en")


def test_spanish_stays_the_default():
    assert evidence.chapters_signal({"topology": {"chapter_count": 12}})[0].explanation.startswith(
        "12 capítulos es típico de una fuente de disco")
    assert aviso_source_discrepante(_MISMATCH).startswith(
        "MediaInfo (por el bitrate y el audio) sugiere BDRemux, pero el nombre del archivo dice WEB-DL y ")


def test_the_evidence_in_english(english):
    assert evidence.chapters_signal({"topology": {"chapter_count": 12}})[0].explanation == (
        "12 chapters is typical of a disc source (Blu-ray/DVD keep their own chapter structure).")
    assert evidence.resolution_signal({"video": {"width": 3840, "height": 2160}})[0].explanation == (
        "UHD resolution (3840x2160) rules out standard-definition DVD/HDTV sources.")
    assert analyze_transcode_signals({}).notes == [
        "No hand-encoder fingerprint in the metadata (not conclusive on its own)"]
    notes = analyze_transcode_signals({"encoder": "x264", "encoder_settings": "crf=18.0"}).notes
    assert notes[0].startswith("Hand encoder detected (x264), CRF 18.0; on its own it does not tell")


def test_the_verdict_in_english(english):
    found = evidence.chapters_signal({"topology": {"chapter_count": 12}}) + evidence.structural_single_file({})
    result = scoring.score_candidates(found)
    explanation = scoring.build_explanation(found, result)
    assert explanation["winner"] == (
        "BDRemux gets the highest score because 12 chapters is typical of a disc source (Blu-ray/DVD keep their "
        "own chapter structure).")
    assert explanation["winner_vs_runner_up"].startswith("It beats BluRay mainly because 12 chapters")
    assert scoring.find_contradictions(found, result) == []


def test_the_source_assistant_warnings_in_english(english, isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.tmdb_titles import resolve_localized_title

    assert aviso_source_discrepante(_MISMATCH) == (
        "MediaInfo (from the bitrate and the audio) suggests BDRemux, but the file name says WEB-DL and "
        "Radarr/Sonarr says HDTV. If BDRemux is the right one, change it in Source; otherwise leave it as it is. "
        "It does not block the upload.")
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    assert resolve_localized_title(conn, "movie", 1, "Heat")[1].startswith("TMDb is not configured")


def test_a_cached_analysis_in_another_language_is_analysed_again(isolated_db, tmp_path):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.source_engine import cache

    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"x")
    cache.put(str(video), {"explanation": {"winner": "BluRay obtiene la puntuación más alta"}}, conn=conn)

    set_language("en")
    assert cache.get(str(video), conn=conn) is None
    set_language("es")
    assert cache.get(str(video), conn=conn) == {"explanation": {"winner": "BluRay obtiene la puntuación más alta"}}
