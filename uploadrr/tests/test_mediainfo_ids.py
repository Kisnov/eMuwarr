"""TMDb and IMDb ids read from the MKV tags that MediaInfo reports (src/mediainfo.py)."""

import pytest

from src.mediainfo import MediaInfoHandler


@pytest.fixture
def handler(tmp_path, monkeypatch):
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)
    return MediaInfoHandler({}, str(tmp_path))


def _with_tags(handler, extra):
    handler._cache["u"] = {"media": {"track": [{"@type": "General", "extra": extra}]}}


@pytest.mark.parametrize(
    ("tag", "category", "expected"),
    [
        ("movie/603", "TV", ("MOVIE", "603")),
        ("tv/1399", "MOVIE", ("TV", "1399")),
        ("603", "MOVIE", ("MOVIE", "603")),
    ],
)
def test_the_tmdb_tag_gives_category_and_id(handler, tag, category, expected):
    _with_tags(handler, {"TMDB": tag})
    assert handler.get_tmdb_imdb_from_mediainfo("u", category, False, "", "")[:2] == expected


def test_the_imdb_tag_is_kept_with_tt(handler):
    _with_tags(handler, {"TMDB": "movie/603", "IMDB": "tt0133093"})
    assert handler.get_tmdb_imdb_from_mediainfo("u", "MOVIE", False, "", "") == ("MOVIE", "603", "tt0133093")


def test_a_disc_ignores_the_tags(handler):
    _with_tags(handler, {"TMDB": "movie/603"})
    assert handler.get_tmdb_imdb_from_mediainfo("u", "MOVIE", "BDMV", "", "") == ("MOVIE", "", "")
