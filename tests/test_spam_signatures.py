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
    # A credit with nobody after it names nobody.
    "Encoded by", "Subido por", "Ripped by: ",
])
def test_ordinary_text_is_not(text):
    assert ss.signature_in(text) is None


@pytest.mark.parametrize("text, rule", [
    ("www.falsa.com", "site"), ("t.me/canalfalso", "channel"), ("Español @fulano", "handle"),
    ("Encoded by Fulano", "credit"), ("Pelicula.2019.1080p.RARBG", "site"), ("Pelicula 2020", None),
])
def test_each_signature_names_its_rule(text, rule):
    found = ss.classify(text)
    assert (found[0] if found else None) == rule


def test_a_short_subtitle_named_like_an_ad_is_an_advert():
    assert ss.is_advert({"@type": "Text", "Title": "Subido por Fulano", "ElementCount": "2"})
    assert not ss.is_advert({"@type": "Text", "Title": "Subido por Fulano", "ElementCount": "900"})
    assert not ss.is_advert({"@type": "Text", "Title": "Español", "ElementCount": "1"})
    assert not ss.is_advert({"@type": "Audio", "Title": "Subido por Fulano", "ElementCount": "1"})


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
    {"kind": "title", "rule": "site", "value": "Peli www.falsa.com", "match": "www.falsa.com"},
    {"kind": "track_name", "rule": "handle", "value": "Español @fulano", "match": "@fulano", "track": "audio",
     "position": 1},
    {"kind": "tag", "rule": "credit", "name": "COMMENT", "value": "Encoded by GRUPO", "match": "Encoded by GRUPO"},
    {"kind": "attachment", "rule": "site", "value": "logo-falsa.com.jpg", "match": "logo-falsa.com"},
    {"kind": "ad_subtitle", "rule": "credit", "value": "Subido por Fulano", "match": "Subido por Fulano", "lines": 1,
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
    assert text == ("El título interno «Peli www.falsa.com» lleva «www.falsa.com». El nombre de la pista de audio 1, "
                    "«Español @fulano», lleva «@fulano». La etiqueta COMMENT lleva «Encoded by GRUPO». El adjunto "
                    "«logo-falsa.com.jpg» lleva «logo-falsa.com». Parece un anuncio, no un subtítulo: el subtítulo 2 "
                    "(«Subido por Fulano», una línea). " + CLOSING)


def test_only_a_credit_to_the_own_group_is_left_out():
    findings = [
        {"kind": "tag", "rule": "credit", "name": "COMMENT", "value": "Encoded by GRUPOX", "match": "Encoded by GRUPOX"},
        {"kind": "tag", "rule": "site", "name": "URL", "value": "www.grupo.com", "match": "www.grupo.com"},
        {"kind": "ad_subtitle", "rule": "credit", "value": "Subido por GRUPO", "match": "Subido por GRUPO",
         "lines": 1, "track": "subtitles", "position": 1},
        {"kind": "tag", "rule": "credit", "name": "COMMENT", "value": "Encoded by GRUPO", "match": "Encoded by GRUPO"},
    ]
    text = uc.spam_notice(findings, renames_tracks=False, rewrites_title=False, own_group="GRUPO")
    assert text == ("La etiqueta COMMENT lleva «Encoded by GRUPOX». La etiqueta URL lleva «www.grupo.com». Parece un "
                    "anuncio, no un subtítulo: el subtítulo 1 («Subido por GRUPO», una línea). " + CLOSING)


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
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {"spam_signatures": FINDINGS})
    r = uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content", ajustes={"tag": "GRUPO"})
    check = next(c for c in r["checks"] if c["id"] == "spam_signatures")
    assert check["status"] == "skip" and check["label"] == "El archivo lleva firmas o publicidad de otros"
    # The default «Pistas» mode renames the tracks and rewrites the title of an MKV; the own group is not a signature.
    assert check["message"] == ("El adjunto «logo-falsa.com.jpg» lleva «logo-falsa.com». Parece un anuncio, no un "
                                "subtítulo: el subtítulo 2 («Subido por Fulano», una línea). " + CLOSING)
    assert r["ready"] is True


def test_outside_an_mkv_the_title_and_names_stay(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mp4"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {"spam_signatures": FINDINGS[:1]})
    r = uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content")
    check = next((c for c in r["checks"] if c["id"] == "spam_signatures"), None)
    assert check and check["message"] == ("El título interno «Peli www.falsa.com» lleva «www.falsa.com». " + CLOSING)


def test_an_explicit_empty_tag_is_no_group(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {"spam_signatures": FINDINGS[2:3]})
    item = _movie(db_conn, f)
    db_conn.execute("UPDATE library_items SET release_group = 'GRUPO' WHERE id = ?", (item,))
    db_conn.commit()
    r = uc.run_upload_checks(db_conn, item, scope="content", ajustes={"tag": ""})
    check = next(c for c in r["checks"] if c["id"] == "spam_signatures")
    assert check["message"] == "La etiqueta COMMENT lleva «Encoded by GRUPO». " + CLOSING


def test_through_a_symbolic_link_the_title_and_names_stay(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {"spam_signatures": FINDINGS[:1]})
    monkeypatch.setattr(uc, "_edits_apply", lambda conn, path, link: False)
    r = uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content")
    check = next(c for c in r["checks"] if c["id"] == "spam_signatures")
    assert check["message"] == "El título interno «Peli www.falsa.com» lleva «www.falsa.com». " + CLOSING


def test_edits_apply(db_conn, tmp_path):
    f = tmp_path / "a.mkv"
    f.write_bytes(b"x")
    assert uc._edits_apply(db_conn, str(f), {"tipo": "simbólico"}) is False
    assert uc._edits_apply(db_conn, str(f), {"tipo": "duro"}) is True
    # A shared file is only edited on a reflink copy, which most NAS disks can't make: the notice keeps the names.
    (tmp_path / "b.mkv").hardlink_to(f)
    assert uc._edits_apply(db_conn, str(f), {"tipo": "duro"}) is False
    assert uc._edits_apply(db_conn, str(tmp_path / "gone.mkv"), {}) is False


def test_a_title_tag_joined_to_the_title_stays_in_the_notice():
    joined = [{"kind": "title", "rule": "site", "value": "Peli / Peli - www.falsa.com", "match": "www.falsa.com"}]
    assert uc.spam_notice(joined, renames_tracks=True, rewrites_title=True) == (
        "El título interno «Peli / Peli - www.falsa.com» lleva «www.falsa.com». " + CLOSING)


@pytest.mark.parametrize("count", ["inf", "Infinity", "-inf", "nan", "abc", None])
def test_odd_line_counts_are_no_advert(count):
    assert not ss.is_advert({"@type": "Text", "Title": "Subido por Fulano", "ElementCount": count})


def test_upload_checks_say_nothing_for_a_clean_file(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {})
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
    # The report keeps them, and the upload checks read them back from the notice cache without reading the file.
    from emuwarez_uploadrr.services import media_info_service
    report = media_info_service.build_mediainfo_report(str(out))
    assert sorted(f["kind"] for f in report["spam_signatures"]) == kinds
    assert media_info_service.cached_track_notices(str(out))["spam_signatures"] == report["spam_signatures"]


def test_a_pack_names_the_episodes_and_skips_each_one_s_own_group(db_conn, tmp_path, monkeypatch):
    """A season pack gets the same yellow check, each sentence once with its episodes; an episode's own group in a
    credit is not someone else's signature, and neither is the Tag chosen for the pack."""
    from emuwarez_uploadrr.services import media_info_service, season_pack
    files = [tmp_path / f"S01E0{n}.mkv" for n in (1, 2, 3)]
    for f in files:
        f.write_bytes(b"x" * 2048)
    groups = ["GRUPO", "OTRO", "GRUPO"]
    monkeypatch.setattr(media_info_service, "cached_track_notices", lambda path: {"spam_signatures": FINDINGS[2:3]})
    monkeypatch.setattr(season_pack, "build_season_pack_plan", lambda item_id, **kw: {
        "status": "valid", "errors": [], "pack_folder": str(tmp_path), "source": "WEB-DL",
        "episodes": [{"source_path": str(f), "episode_number": n, "release_group": g}
                     for n, (f, g) in enumerate(zip(files, groups), 1)]})
    db_conn.execute("""INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
                       season_number, updated_at)
                       VALUES ('season', 'Serie - Temporada 1', 'Disponible', '', 'N/A', 1, CURRENT_TIMESTAMP)""")
    db_conn.commit()
    item = db_conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]

    check = next(c for c in uc.run_upload_checks(db_conn, item, scope="content")["checks"]
                 if c["id"] == "spam_signatures")
    assert check["status"] == "skip"
    assert check["message"] == "Capítulo 2: La etiqueta COMMENT lleva «Encoded by GRUPO». " + CLOSING

    check = next(c for c in uc.run_upload_checks(db_conn, item, scope="content", ajustes={"tag": "OTRO"})["checks"]
                 if c["id"] == "spam_signatures")
    # Episodes 1 and 3 keep GRUPO at the end of their file names under any Tag: only episode 2 is told.
    assert check["message"] == "Capítulo 2: La etiqueta COMMENT lleva «Encoded by GRUPO». " + CLOSING

    check = next((c for c in uc.run_upload_checks(db_conn, item, scope="content", ajustes={"tag": "GRUPO"})["checks"]
                  if c["id"] == "spam_signatures"), None)
    assert check is None
