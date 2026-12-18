"""Signatures and ads in a file's metadata (services/spam_signatures.py) and their yellow check in upload_checks."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import spam_signatures as ss
from emuwarez_uploadrr.services import upload_checks as uc


# ---- what is a signature -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, match", [
    ("Pelicula.2020.www.ejemplo-falso.com", "www.ejemplo-falso.com"),
    ("Visita https://ejemplo.net/foro", "https://ejemplo.net/foro"),
    ("Español [paginafalsa.xyz]", "paginafalsa.xyz"),
    ("Pelicula.2020.1080p.paginafalsa.com", "paginafalsa.com"),
    ("logo-paginafalsa.com.jpg", "logo-paginafalsa.com"),
    ("Únete a t.me/canalfalso", "t.me/canalfalso"),
    ("Síguenos en Telegram", "Telegram"),
    ("Español @fulano_rips", "@fulano_rips"),
    ("Ripeado y subido por Fulano", "subido por Fulano"),
    ("Rip.by.Fulano", "Rip.by.Fulano"),
    ("Encoded by Fulano", "Encoded by Fulano"),
    ("Subtítulos traducidos por Mengano", "traducidos por Mengano"),
    ("Cortesía de Zutano", "Cortesía de Zutano"),
    ("By: Fulano_122", "By: Fulano_122"),
    ("Serie 1x01.1080p.WEB-DL.byFULANO", "byFULANO"),
    ("Montado by_fulano", "by_fulano"),
    ("Pelicula.2019.1080p.RARBG", "RARBG"),
])
def test_signatures_are_found(text, match):
    assert ss.signature_in(text) == match


@pytest.mark.parametrize("text", [
    "Por un puñado de dólares", "Fall.in.Love.2019", "Born.to.Run", "Welcome.to.Marwen.2018", "Así.es.la.vida",
    "Stand.by.Me.1986", "DD+ 5.1 @ 640 kbps", "Español - E-AC3 5.1", "Spider-Man.Into.the.Spider-Verse",
    "Mr.Robot.S01", "byte", "Inglés - Forzado", "1080p x265 10bit HDR", "", None, 12,
])
def test_ordinary_text_is_not(text):
    assert ss.signature_in(text) is None


# ---- where it looks ------------------------------------------------------------------------------------------------

def _info(general: dict, *tracks: dict) -> dict:
    return {"media": {"track": [{"@type": "General", **general}, *tracks]}}


def test_findings_in_title_tags_attachments_and_tracks():
    info = _info(
        {"Title": "Peli www.falsa.com", "Movie": "Peli www.falsa.com", "Comment": "Visita falsa.net",
         "Encoded_Application": "mkvmerge v82.0", "extra": {"Attachments": "arial.ttf / logo-falsa.com.jpg",
                                                            "URL_GRUPO": "t.me/canal", "_STATISTICS_TAGS": "BPS"}},
        {"@type": "Video", "Title": "1080p x264"},
        {"@type": "Audio", "Title": "Español @fulano"},
        {"@type": "Text", "Title": "Subido por Fulano", "ElementCount": "1"},
        {"@type": "Text", "Title": "Traducido por Fulano", "ElementCount": "900"},
        {"@type": "Text", "Title": "Español", "ElementCount": "2"},
    )
    kinds = [(f["kind"], f.get("name") or f.get("track"), f.get("position")) for f in ss.findings(info)]
    assert kinds == [("title", None, None), ("tag", "Comment", None), ("tag", "URL_GRUPO", None),
                     ("attachment", None, None), ("track_name", "audio", 1), ("ad_subtitle", "subtitles", 1),
                     ("track_name", "subtitles", 2)]
    ad = next(f for f in ss.findings(info) if f["kind"] == "ad_subtitle")
    assert ad["lines"] == 1 and ad["value"] == "Subido por Fulano"


def test_a_clean_file_has_no_findings():
    info = _info({"Title": "Pelicula 2020", "Encoded_Library": "libebml v1.4.5", "extra": {"Attachments": "a.ttf"}},
                 {"@type": "Audio", "Title": "Español - AC3 5.1"}, {"@type": "Text", "ElementCount": "1"})
    assert ss.findings(info) == []


def test_track_tags_are_read_and_technical_ones_skipped():
    info = _info({}, {"@type": "Audio", "extra": {"COMMENT": "falsa.net", "BPS": "640000", "DURATION": "1:00"}})
    assert [(f["kind"], f["name"], f["track"]) for f in ss.findings(info)] == [("tag", "COMMENT", "audio")]


# ---- the notice ----------------------------------------------------------------------------------------------------

FINDINGS = [
    {"kind": "title", "value": "Peli www.falsa.com", "match": "www.falsa.com"},
    {"kind": "track_name", "value": "Español @fulano", "match": "@fulano", "track": "audio", "position": 1},
    {"kind": "tag", "name": "COMMENT", "value": "Encoded by GRUPO", "match": "Encoded by GRUPO"},
    {"kind": "attachment", "value": "logo-falsa.com.jpg", "match": "logo-falsa.com"},
    {"kind": "ad_subtitle", "value": "Subido por Fulano", "match": "Subido por Fulano", "lines": 1,
     "track": "subtitles", "position": 2},
]
CLOSING = ("Preparar la subida no lo quita: límpialo con MKVToolNix en el original o en una copia, nunca en un archivo "
           "que se esté sembrando.")


def test_what_preparing_rewrites_is_left_out():
    text = uc.spam_notice(FINDINGS, renames_tracks=True, rewrites_title=True, own_group="GRUPO")
    assert text == ("El adjunto «logo-falsa.com.jpg» lleva «logo-falsa.com». Parece un anuncio, no un subtítulo: el "
                    "subtítulo 2 («Subido por Fulano», una línea). " + CLOSING)


def test_with_tracks_untouched_everything_is_named():
    text = uc.spam_notice(FINDINGS, renames_tracks=False, rewrites_title=False)
    assert text.startswith("El título interno «Peli www.falsa.com» lleva «www.falsa.com». El nombre de la pista de "
                           "audio 1, «Español @fulano», lleva «@fulano». La etiqueta COMMENT lleva «Encoded by GRUPO».")


def test_nothing_left_says_nothing():
    assert uc.spam_notice(FINDINGS[:2], renames_tracks=True, rewrites_title=True) == ""
    assert uc.spam_notice([], renames_tracks=False, rewrites_title=False) == ""


def test_long_values_are_clipped():
    text = uc.spam_notice([{"kind": "attachment", "value": "x" * 200 + ".com", "match": "m"}],
                          renames_tracks=True, rewrites_title=True)
    assert "x" * 79 + "…" in text and "x" * 80 not in text


def test_english_text():
    set_language("en")
    try:
        text = uc.spam_notice(FINDINGS[3:], renames_tracks=True, rewrites_title=True)
    finally:
        set_language("es")
    assert text == ("The attachment «logo-falsa.com.jpg» carries «logo-falsa.com». It looks like an ad, not a "
                    "subtitle: subtitle 2 («Subido por Fulano», one line). Preparing the upload does not remove it: "
                    "clean it with MKVToolNix in the original or in a copy, never in a file that is being seeded.")


# ---- in the upload checks ------------------------------------------------------------------------------------------

@pytest.fixture
def db_conn(isolated_db, tmp_path, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _movie(conn, path) -> int:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
            path, size_bytes, audio_languages, source, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, 'spa', 'WEB-DL', CURRENT_TIMESTAMP)""",
        (str(path),))
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def test_upload_checks_show_a_yellow_check(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "build_mediainfo_report",
                        lambda *a, **k: {"available": True, "spam_signatures": FINDINGS})
    r = uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content", ajustes={"tag": "GRUPO"})
    check = next(c for c in r["checks"] if c["id"] == "spam_signatures")
    assert check["status"] == "skip" and check["label"] == "El archivo lleva firmas o publicidad de otros"
    # The default «Pistas» mode renames the tracks and rewrites the title of an MKV; the own group is not a signature.
    assert check["message"].startswith("El adjunto «logo-falsa.com.jpg»") and "GRUPO" not in check["message"]
    assert r["ready"] is True


def test_outside_an_mkv_the_title_and_names_stay(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mp4"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "build_mediainfo_report",
                        lambda *a, **k: {"available": True, "spam_signatures": FINDINGS[:1]})
    r = uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content")
    check = next((c for c in r["checks"] if c["id"] == "spam_signatures"), None)
    assert check and check["message"].startswith("El título interno «Peli www.falsa.com»")


def test_upload_checks_say_nothing_for_a_clean_file(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "build_mediainfo_report", lambda *a, **k: {"available": False})
    ids = [c["id"] for c in uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content")["checks"]]
    assert "spam_signatures" not in ids


@pytest.mark.skipif(not (shutil.which("mediainfo") and shutil.which("mkvmerge") and shutil.which("ffmpeg")),
                    reason="needs mediainfo, mkvmerge and ffmpeg")
def test_a_real_mkv(tmp_path):
    run = lambda *args: subprocess.run(args, check=True, capture_output=True)  # noqa: E731
    base, out = tmp_path / "base.mkv", tmp_path / "out.mkv"
    run("ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=3:s=160x120", "-f", "lavfi",
        "-i", "sine=d=3", "-c:v", "libx264", "-c:a", "aac", str(base))
    ad = tmp_path / "ad.srt"
    ad.write_text("1\n00:00:01,000 --> 00:00:02,000\nRipeado por Fulano\n", encoding="utf-8")
    tags = tmp_path / "tags.xml"
    tags.write_text('<?xml version="1.0"?><Tags><Tag><Targets/><Simple><Name>COMMENT</Name>'
                    "<String>Visita www.falsa.com</String></Simple></Tag></Tags>", encoding="utf-8")
    logo = tmp_path / "logo.jpg"
    logo.write_bytes(b"x")
    run("mkvmerge", "-q", "-o", str(out), "--title", "Peli.2020.falsa.net", "--global-tags", str(tags),
        "--track-name", "1:Español t.me/canal", str(base), "--language", "0:spa", "--track-name",
        "0:Subido por Fulano", str(ad), "--attachment-mime-type", "image/jpeg", "--attachment-name",
        "logo-falsa.com.jpg", "--attach-file", str(logo))
    info = json.loads(subprocess.run(["mediainfo", "--Output=JSON", str(out)], check=True, capture_output=True,
                                     text=True).stdout)
    kinds = sorted(f["kind"] for f in ss.findings(info))
    assert kinds == ["ad_subtitle", "attachment", "tag", "title", "track_name"]
