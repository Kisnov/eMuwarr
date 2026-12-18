"""Track notices (services/track_notices.py): forced subtitles marked wrong and audio that doesn't last as long as the
video. Yellow checks in upload_checks, never a block."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import track_notices as tn
from emuwarez_uploadrr.services import upload_checks as uc


def _info(*tracks: dict) -> dict:
    return {"media": {"track": [{"@type": "General", "Duration": "6000.0"}, *tracks]}}


def _sub(language: str, count, forced: bool = False, title: str | None = None) -> dict:
    track = {"@type": "Text", "Language": language, "Forced": "Yes" if forced else "No"}
    if count is not None:
        track["ElementCount"] = str(count)
    if title:
        track["Title"] = title
    return track


def _audio(language: str, seconds: float, title: str | None = None) -> dict:
    return {"@type": "Audio", "Language": language, "Duration": str(seconds), **({"Title": title} if title else {})}


VIDEO = {"@type": "Video", "Duration": "6000.000"}


# ---- forced subtitles ----------------------------------------------------------------------------------------------

def test_well_marked_subtitles_say_nothing():
    assert tn.forced_subtitle_notices(_info(_sub("es", 1200), _sub("es", 40, forced=True))) == []


def test_a_full_track_marked_forced_is_named():
    notices = tn.forced_subtitle_notices(_info(_sub("es", 1200, forced=True), _sub("es", 40, forced=True)))
    assert notices == ["El subtítulo 1 (ESP) está marcado como forzado, pero parece completo: tiene 1200 líneas y el "
                       "forzado de ese idioma muchas menos. Un reproductor lo activaría solo en lugar del forzado."]


def test_a_short_track_not_marked_forced_is_named():
    notices = tn.forced_subtitle_notices(_info(_sub("en", 900), _sub("es", 1200), _sub("es", 40)))
    assert notices == ["El subtítulo 3 (ESP) parece forzado (40 líneas frente a 1200 del completo), pero no está "
                       "marcado como forzado ni lo dice su nombre."]


def test_both_wrong_gives_both_notices():
    notices = tn.forced_subtitle_notices(_info(_sub("es", 1200, forced=True), _sub("es", 40)))
    assert [n.split(" (")[0] for n in notices] == ["El subtítulo 1", "El subtítulo 2"]


def test_a_forced_name_counts_as_the_mark():
    """The app treats «Forzados» in the name as forced (mkv_remux._is_forced), so this notice does too."""
    assert tn.forced_subtitle_notices(_info(_sub("es", 1200), _sub("es", 40, title="Forzados"))) == []
    assert tn.forced_subtitle_notices(_info(_sub("es", 1200, title="Spanish Forced"), _sub("es", 40, forced=True)))


@pytest.mark.parametrize("tracks", [
    # No counts in the file: silent.
    (_sub("es", None, forced=True), _sub("es", None)),
    # Only one count.
    (_sub("es", 1200, forced=True), _sub("es", None)),
    # One track per language: nothing to compare with.
    (_sub("es", 1200, forced=True), _sub("en", 40)),
    # Two full tracks (plain and SDH), or two forced ones: no short/long split.
    (_sub("es", 1200), _sub("es", 1350)),
    (_sub("es", 40, forced=True), _sub("es", 60, forced=True)),
    # No language.
    (_sub("", 1200, forced=True), _sub("", 40)),
])
def test_silent_without_a_clear_forced_and_full_pair(tracks):
    assert tn.forced_subtitle_notices(_info(*tracks)) == []


# ---- audio duration ------------------------------------------------------------------------------------------------

def test_a_pal_dub_is_named_as_such():
    # A 100-minute film at 23.976 fps, its Spanish dub from a PAL DVD: 25/23.976 faster, 4.1 % shorter.
    notices = tn.audio_duration_notices(_info(VIDEO, _audio("en", 6000), _audio("es", 6000 * 23.976 / 25)))
    assert notices == ["La pista de audio 2 (ESP) dura 1:35:54 y el vídeo 1:40:00: un 4 % menos. Suele ser un doblaje "
                       "de una copia PAL (25 fps) sin ajustar, que se va desincronizando."]


def test_a_longer_track_or_another_gap_says_so():
    assert tn.audio_duration_notices(_info(VIDEO, _audio("es", 6600))) == [
        "La pista de audio 1 (ESP) dura 1:50:00 y el vídeo 1:40:00: un 10 % más. Puede estar desincronizada o "
        "faltarle un trozo."]


def test_longer_audio_in_the_pal_band_is_not_called_a_pal_dub():
    """A PAL dub on a film-speed video is shorter; 4 % longer audio is something else."""
    assert tn.audio_duration_notices(_info(VIDEO, _audio("es", 6000 * 25 / 23.976))) == [
        "La pista de audio 1 (ESP) dura 1:44:16 y el vídeo 1:40:00: un 4 % más. Puede estar desincronizada o "
        "faltarle un trozo."]


@pytest.mark.parametrize("title", ["Comentarios del director", "Audiodescripción"])
def test_commentary_or_description_alone_says_nothing(title):
    assert tn.audio_duration_notices(_info(VIDEO, _audio("es", 5000, title=title))) == []


def test_an_advert_track_is_no_forced_candidate():
    advert = {**_sub("es", 1), "Title": "Subido por Fulano"}
    assert tn.forced_subtitle_notices(_info(_sub("es", 1200), advert)) == []


@pytest.mark.parametrize("value", ["inf", "Infinity", "nan", "-5", "abc"])
def test_odd_numbers_are_ignored(value):
    assert tn.forced_subtitle_notices(_info(_sub("es", 1200, forced=True), _sub("es", value))) == []
    assert tn.audio_duration_notices(_info(VIDEO, _audio("es", value))) == []
    no_length = {"media": {"track": [{"@type": "General", "Duration": value}, {"@type": "Video", "Duration": value},
                                     _audio("es", 100)]}}
    assert tn.audio_duration_notices(no_length) == []


@pytest.mark.parametrize("info", [
    _info(VIDEO, _audio("es", 6000 * 0.98)),                      # 2 %: within the margin
    _info({"@type": "Video", "Duration": "600"}, _audio("es", 581)),  # 3 %, but under 20 s
    _info({"@type": "Video", "Duration": "30"}, _audio("es", 20)),    # a sample
    _info(VIDEO, _audio("en", 6000), _audio("es", 5000, title="Comentarios del director")),  # commentary
    _info(VIDEO, {"@type": "Audio", "Language": "es"}),           # no duration
])
def test_audio_notice_stays_silent(info):
    assert tn.audio_duration_notices(info) == []


def test_without_a_video_duration_it_uses_the_general_one():
    assert tn.audio_duration_notices(_info(_audio("es", 5000)))


def test_english_text():
    set_language("en")
    try:
        notices = tn.track_notices(_info(VIDEO, _audio("es", 5760), _sub("es", 1200, forced=True), _sub("es", 40)))
    finally:
        set_language("es")
    assert notices == {
        "audio_duration": ["Audio track 1 (ESP) lasts 1:36:00 and the video 1:40:00: 4 % shorter. It is usually a dub "
                           "from a PAL (25 fps) copy that was not adjusted, and it drifts out of sync."],
        "forced_subtitles": [
            "Subtitle 1 (ESP) is marked forced, but it looks full: it has 1200 lines and the forced one of that "
            "language far fewer. A player would turn it on by itself instead of the forced one.",
            "Subtitle 2 (ESP) looks forced (40 lines against 1200 in the full one), but it is not marked forced and "
            "its name does not say so."]}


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


def test_upload_checks_show_them_as_yellow_checks(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    asked = {}

    def report(path, radarr_source=None, idiomas_audio=None, conn=None):
        asked.update(source=radarr_source, idiomas=idiomas_audio)
        return {"available": True, "track_notices": {"forced_subtitles": ["A.", "B."], "audio_duration": ["C."]}}

    monkeypatch.setattr(media_info_service, "build_mediainfo_report", report)
    r = uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content", ajustes={"idiomas": {"2": "spa"}})
    checks = {c["id"]: c for c in r["checks"]}
    assert checks["forced_subtitles"] == {"id": "forced_subtitles", "label": "Revisa qué subtítulos van como forzados",
                                          "status": "skip", "message": "A. B."}
    assert checks["audio_duration"]["status"] == "skip" and checks["audio_duration"]["message"] == "C."
    assert r["ready"] is True
    # Asked as the wizard's fields ask (Radarr's source, {position: code}), so their cached report is the one read.
    assert asked == {"source": "WEB-DL", "idiomas": {2: "spa"}}


def test_upload_checks_say_nothing_without_notices(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import media_info_service
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    monkeypatch.setattr(media_info_service, "build_mediainfo_report", lambda *a, **k: {"available": False})
    ids = [c["id"] for c in uc.run_upload_checks(db_conn, _movie(db_conn, f), scope="content")["checks"]]
    assert "forced_subtitles" not in ids and "audio_duration" not in ids


@pytest.mark.skipif(not (shutil.which("mediainfo") and shutil.which("mkvmerge") and shutil.which("ffmpeg")),
                    reason="needs mediainfo, mkvmerge and ffmpeg")
def test_a_real_mkv(tmp_path):
    """mkvmerge writes the statistics tags MediaInfo reads ElementCount and each track's Duration from."""
    def srt(path, lines, step):
        stamp = lambda s: f"00:{s // 60:02d}:{s % 60:02d},000"  # noqa: E731
        path.write_text("\n".join(f"{i + 1}\n{stamp(i * step)} --> {stamp(i * step + 1)}\nLinea {i}\n"
                                  for i in range(lines)))
    run = lambda *args: subprocess.run(args, check=True, capture_output=True)  # noqa: E731
    run("ffmpeg", "-y", "-f", "lavfi", "-i", "color=size=64x64:rate=24000/1001", "-t", "100", "-c:v", "libx264",
        "-preset", "ultrafast", str(tmp_path / "v.mkv"))
    run("ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc", "-t", "75", "-c:a", "aac", str(tmp_path / "a.mka"))
    srt(tmp_path / "full.srt", 90, 1)
    srt(tmp_path / "forced.srt", 4, 20)
    out = tmp_path / "out.mkv"
    run("mkvmerge", "-q", "-o", str(out), str(tmp_path / "v.mkv"), "--language", "0:spa", str(tmp_path / "a.mka"),
        "--language", "0:spa", "--forced-display-flag", "0:1", str(tmp_path / "full.srt"),
        "--language", "0:spa", str(tmp_path / "forced.srt"))
    info = json.loads(subprocess.run(["mediainfo", "--Output=JSON", str(out)], check=True, capture_output=True,
                                     text=True).stdout)
    notices = tn.track_notices(info)
    assert notices["forced_subtitles"] == [
        "El subtítulo 1 (ESP) está marcado como forzado, pero parece completo: tiene 90 líneas y el forzado de ese "
        "idioma muchas menos. Un reproductor lo activaría solo en lugar del forzado.",
        "El subtítulo 2 (ESP) parece forzado (4 líneas frente a 90 del completo), pero no está marcado como forzado ni "
        "lo dice su nombre."]
    assert notices["audio_duration"] == [
        "La pista de audio 1 (ESP) dura 0:01:15 y el vídeo 0:01:40: un 25 % menos. Puede estar desincronizada o "
        "faltarle un trozo."]
