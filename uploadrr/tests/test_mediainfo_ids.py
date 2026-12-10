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


@pytest.mark.parametrize("tag", [None, "", "  ", "movie/", "none", "movie/0"])
def test_an_empty_or_broken_tmdb_tag_is_ignored(handler, tag):
    _with_tags(handler, {"TMDB": tag})
    assert handler.get_tmdb_imdb_from_mediainfo("u", "MOVIE", False, "", "") == ("MOVIE", "", "")


def test_the_tmdb_tag_is_not_swapped_by_the_imdb_tag():
    """With both tags in the file, the IMDb one must not send Uploadrr to TMDb's /find for another TMDb id."""
    import asyncio

    from src.videoprocessor import VideoProcessor

    class _MI:
        def get_tmdb_imdb_from_mediainfo(self, uuid, category, is_disc, tmdb, imdb):
            return "MOVIE", "603", "tt0133093"

    class _TMDb:
        async def get_tmdb_from_imdb(self, meta, filename):
            raise AssertionError("the IMDb tag replaced the file's own TMDb id")

        async def tmdb_other_meta(self, meta):
            meta["tmdb_not_found"] = True  # stop here: the rest asks the network
            return meta

    vp = object.__new__(VideoProcessor)
    vp.mihandle, vp.TMDb = _MI(), _TMDb()
    meta = {"search_year": "1999", "category": "MOVIE", "uuid": "u", "is_disc": None, "filename": "f", "tmdb": None, "imdb": None}
    meta = asyncio.run(vp._finalize_metadata(meta))
    assert (meta["tmdb"], meta["tmdb_manual"]) == ("603", "603")
