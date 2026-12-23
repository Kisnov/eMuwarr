"""The group of an anime, in a whole upload: the one eMuwarr gives (`-g`, or `-g0` for none) wins over the file's."""

import asyncio
import json
import sys

import pytest

from flujo_emu import EPISODIO, FakeTracker, Flujo
from src import videoprocessor
from src.databases.anilist import AniListHandler
from src.utils.meta import load_existing_meta

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the whole-upload tests run on Linux")


@pytest.fixture
def flujo(monkeypatch, capsys):
    async def get_anime(self, response, meta):
        return 77, "", True

    monkeypatch.setattr(AniListHandler, "get_anime", get_anime)
    tracker = FakeTracker()
    flujo = Flujo(monkeypatch, tracker, capsys)
    yield flujo
    flujo.limpiar()
    tracker.server.shutdown()


@pytest.mark.parametrize("tags", [{}, {"Fansub": {"in_name": "Fansub", "type": "WEBDL"}}], ids=["", "in-tags-json"])
@pytest.mark.parametrize("group, ending", [
    (["-g", "ELEGIDO"], "-ELEGIDO"),
    (["-g0"], "H.264"),
    ([], "-Fansub"),  # by hand, without a group: the file's
], ids=["given", "none", "from-the-file"])
def test_the_given_group_wins_over_the_fansub_in_the_file_name(flujo, monkeypatch, group, ending, tags):
    """Also when data/tags.json looks for that fansub in the path."""
    load_json = videoprocessor.load_json
    monkeypatch.setattr(videoprocessor, "load_json",
                        lambda path: json.loads(json.dumps(tags)) if str(path).endswith("tags.json") else load_json(path))
    path = flujo.crear_video(EPISODIO, "[Fansub] Serie de Prueba - 02 [1080p]")
    flujo.tracker_que_acepta()

    code, output = flujo.correr([str(path), "-tk", "EMU", "-tmdb", "1000", "-ua", "-c", "tv", "-res", "1080p",
                                 "-t", "webdl", "-season", "S01", "-episode", "E02", *group])

    assert code == 0, output
    (fields, _files), = flujo.tracker.bodies
    assert "S01E02" in fields["name"]
    assert fields["name"].endswith(ending), fields["name"]
    if not group:  # what a correction by hand finds when it processes the item again
        (meta_file,) = (flujo.base / "tmp").glob("*/meta.json")
        assert json.loads(meta_file.read_text(encoding="utf-8"))["tag_guessed"] == "-Fansub"


def test_the_fansub_still_sets_the_release_type_without_t(flujo, monkeypatch):
    load_json = videoprocessor.load_json
    monkeypatch.setattr(videoprocessor, "load_json", lambda path: (
        {"Fansub": {"type": "WEBDL"}} if str(path).endswith("tags.json") else load_json(path)))
    path = flujo.crear_video(EPISODIO, "[Fansub] Serie de Prueba - 02 [1080p]")
    flujo.tracker_que_acepta()

    code, output = flujo.correr([str(path), "-tk", "EMU", "-tmdb", "1000", "-ua", "-c", "tv", "-res", "1080p",
                                 "-season", "S01", "-episode", "E02", "-g", "ELEGIDO"])

    assert code == 0, output
    (fields, _files), = flujo.tracker.bodies
    assert (fields["type_id"], fields["name"].endswith("-ELEGIDO")) == ("4", True)  # 4: WEB-DL


def test_the_guessed_group_is_saved_as_it_ends_up(flujo):
    """The channels are taken off a group that starts with them: `tag_guessed` must match, or it would count as given."""
    path = flujo.crear_video(EPISODIO, "Serie de Prueba S01E02 1080p WEB-DL H.264-5.1GRP")
    flujo.tracker_que_acepta()

    code, output = flujo.correr([str(path), "-tk", "EMU", "-tmdb", "1000", "-ua", "-c", "tv", "-res", "1080p"])

    assert code == 0, output
    (meta_file,) = (flujo.base / "tmp").glob("*/meta.json")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    assert "5.1" not in meta["tag"] and "GRP" in meta["tag"]
    assert meta["tag_guessed"] == meta["tag"]


def test_a_resume_does_not_bring_back_the_guessed_group(tmp_path):
    """`-g GROUP` on a resume is given, also when it is the one that an earlier run had guessed."""
    saved = tmp_path / "tmp" / "x.mkv" / "meta.json"
    saved.parent.mkdir(parents=True)
    saved.write_text(json.dumps({"tag": "-GRP", "tag_guessed": "-GRP"}), encoding="utf-8")
    path = str(tmp_path / "x.mkv")

    resumed = asyncio.run(load_existing_meta(tmp_path, path, {"path": path, "tag": "-GRP"}))
    edited = asyncio.run(load_existing_meta(tmp_path, path, {"path": path, "tag": "-GRP", "tag_guessed": "-GRP"}))

    given_tag = videoprocessor.VideoProcessor._given_tag
    assert (given_tag(resumed), given_tag(edited)) == ("-GRP", "")


@pytest.mark.parametrize("meta, given", [
    ({}, ""),
    ({"tag": None}, ""),
    ({"tag": "-ELEGIDO"}, "-ELEGIDO"),
    ({"tag": "ELEGIDO"}, "-ELEGIDO"),
    ({"tag": "-Fansub", "tag_guessed": "-Fansub"}, ""),
    ({"tag": "-ELEGIDO", "tag_guessed": "-Fansub"}, "-ELEGIDO"),
])
def test_a_guessed_group_does_not_count_as_given(meta, given):
    assert videoprocessor.VideoProcessor._given_tag(meta) == given
