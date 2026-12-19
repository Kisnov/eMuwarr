"""Lat-Team's torrent name (`naming.format` «latino» in its file): Uploadrr's name without the AKA and with [SUBS] / [CAST]."""
from __future__ import annotations

import pytest

from src.trackers.unit3d_tabla import class_for
LT = class_for("LT")


def _mi(audio=(), text=()):
    tracks = [{"@type": "General"}]
    tracks += [{"@type": "Audio", **t} for t in audio]
    tracks += [{"@type": "Text", **t} for t in text]
    return {"media": {"track": tracks}}


def _meta(audio=(), text=(), original="en", **extra):
    meta = {"name": "Leave the World Behind 2023 1080p NF WEB-DL DD+ 5.1 H.264-NTb", "tag": "-NTb", "aka": "",
            "original_language": original, "mediainfo": _mi(audio, text)}
    meta.update(extra)
    return meta


def _name(meta):
    return LT.__new__(LT).edit_name(meta)


BASE = "Leave the World Behind 2023 1080p NF WEB-DL DD+ 5.1 H.264"


@pytest.mark.parametrize("audio", [
    [{"Language": "en"}, {"Language": "es-419"}],
    [{"Language": "en"}, {"Language": "es-MX"}],
    [{"Language": "en"}, {"Language": "es-AR"}],
    [{"Language": "en"}, {"Language": "es", "Title": "Español Latino"}],
    # A Latino dub next to a Castilian one is still a Latino upload.
    [{"Language": "en"}, {"Language": "es-419"}, {"Language": "es-ES"}],
])
def test_a_latino_dub_has_no_tag(audio):
    assert _name(_meta(audio)) == f"{BASE}-NTb"


@pytest.mark.parametrize("audio", [
    [{"Language": "en"}, {"Language": "es"}],
    [{"Language": "en"}, {"Language": "es-ES"}],
    [{"Language": "en"}, {"Language": "spa", "Title": "Castellano"}],
])
def test_a_castilian_dub_gets_cast_before_the_group(audio):
    assert _name(_meta(audio)) == f"{BASE} [CAST]-NTb"


def test_spanish_subtitles_only_get_subs():
    assert _name(_meta([{"Language": "en"}], [{"Language": "es"}])) == f"{BASE} [SUBS]-NTb"
    assert _name(_meta([{"Language": "en"}], [{"Language": "es-419"}])) == f"{BASE} [SUBS]-NTb"


def test_a_regional_english_track_is_not_a_latino_dub():
    assert _name(_meta([{"Language": "en-US"}], [{"Language": "es"}])) == f"{BASE} [SUBS]-NTb"
    assert _name(_meta([{"Language": "en-US"}, {"Language": "es"}])) == f"{BASE} [CAST]-NTb"


def test_commentary_audio_does_not_count():
    audio = [{"Language": "en"}, {"Language": "es", "Title": "Comentarios del director"}]
    assert _name(_meta(audio)) == f"{BASE}-NTb"
    assert _name(_meta(audio, [{"Language": "es"}])) == f"{BASE} [SUBS]-NTb"


def test_a_spanish_original_has_no_tag():
    assert _name(_meta([{"Language": "es"}], original="es")) == f"{BASE}-NTb"
    assert _name(_meta([{"Language": "es"}], original="spa")) == f"{BASE}-NTb"


def test_no_spanish_at_all_has_no_tag():
    assert _name(_meta([{"Language": "en"}], [{"Language": "fr"}])) == f"{BASE}-NTb"


def test_without_a_group_tag_the_mark_goes_at_the_end():
    meta = _meta([{"Language": "en"}], [{"Language": "es"}], name=BASE, tag="")
    assert _name(meta) == f"{BASE} [SUBS]"


def test_the_aka_is_dropped():
    meta = _meta(name="Perdido 2023 AKA Lost 1080p WEB-DL-NTb", aka="AKA Lost")
    assert _name(meta) == "Perdido 2023 1080p WEB-DL-NTb"


def test_the_name_fits_255_characters():
    assert len(_name(_meta(name="A" * 300 + "-NTb"))) == 255


def test_no_mediainfo_is_no_tag():
    assert _name(_meta(mediainfo=None)) == f"{BASE}-NTb"


def test_a_long_name_keeps_its_mark_and_group():
    name = _name(_meta([{"Language": "en"}], [{"Language": "es"}], name="A" * 300 + "-NTb"))
    assert len(name) == 255 and name.endswith(" [SUBS]-NTb")


def test_a_spanish_commentary_is_not_a_dub():
    audio = [{"Language": "en"}, {"Language": "es", "Title": "Comentario"}]
    assert _name(_meta(audio)) == f"{BASE}-NTb"


@pytest.mark.parametrize("extra", [{"tmdb_original_language": "es"}, {"original": "Spanish"}])
def test_a_spanish_original_from_tmdb_or_imdb_has_no_tag(extra):
    meta = _meta([{"Language": "es"}], **({"original": extra["original"]} if "original" in extra else {}))
    meta.update({k: v for k, v in extra.items() if k != "original"})
    assert _name(meta) == f"{BASE}-NTb"


def test_latin_must_be_a_word_of_the_title():
    audio = [{"Language": "en"}, {"Language": "es", "Title": "Castellano Platinum"}]
    assert _name(_meta(audio)) == f"{BASE} [CAST]-NTb"
