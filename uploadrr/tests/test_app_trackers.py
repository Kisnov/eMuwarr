"""The trackers the app uploads to (one per `data/trackers/<X>.json`): each gets its class from its file, with no code of
its own, and a file that can't be used gives no tracker rather than an upload with invented ids."""
import asyncio
import json
from pathlib import Path

import pytest

from src.progress import ProgressManager
from src.screenshots.rehoster import RehostManager
from src.trackers import unit3d_tabla
from src.trackers.unit3d_tabla import Unit3dConTabla, class_for
from src.utils import limitador, tracker_definition
from src.utils.checks import pre_upload_checks
from src.utils.loads import load_trackers
from src.utils.upload import upload_to_tracker

TABLAS = sorted(p.stem for p in (Path(__file__).resolve().parents[1] / "data" / "trackers").glob("*.json"))
CONFIG = {"TRACKERS": {}, "DEFAULT": {}}


@pytest.mark.parametrize("tracker", TABLAS)
def test_each_tracker_is_a_class_made_from_its_file(tracker):
    cls = class_for(tracker)
    assert issubclass(cls, Unit3dConTabla) and cls.tracker == cls.__name__ == tracker
    assert cls is class_for(tracker)  # made once: what a test patches is what load_trackers hands out
    definition = tracker_definition.load(unit3d_tabla.definition_path(tracker))
    loaded = {tracker: {"class": cls, "type": "unit3d"}} if definition["site"]["status"] == "open" else {}
    assert load_trackers([tracker], CONFIG, for_upload=False) == loaded
    assert load_trackers([tracker.lower()], CONFIG) == (loaded if definition["site"]["ids_checked"] else {})
    assert cls.domain == definition["site"]["url"] and cls.allowed_imghosts == list(definition["image_hosts"])


def test_no_tracker_has_a_module_of_its_own():
    modules = {p.stem for p in Path(unit3d_tabla.__file__).parent.glob("*.py")}
    assert not modules & set(TABLAS), "a tracker is its file in data/trackers, not a class in src/trackers"


@pytest.fixture
def carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(unit3d_tabla, "DIRECTORY", tmp_path)
    monkeypatch.setattr(unit3d_tabla, "_CLASSES", {})
    monkeypatch.setattr(limitador, "CAPACIDAD", {})
    return tmp_path


def test_a_tracker_without_a_file_is_not_loaded(carpeta):
    """upload.py then ends with «No valid trackers» instead of uploading with invented ids."""
    assert load_trackers(["EMU"], {"TRACKERS": {"EMU": {"api_key": "x"}}, "DEFAULT": {}}) == {}


def test_a_tracker_whose_ids_are_unchecked_is_not_loaded_to_upload_to_it(carpeta):
    """`site.ids_checked` false means nothing is uploaded there yet. The app doesn't offer that tracker; Uploadrr run by
    hand doesn't upload to it either. A .torrent that is already there can still be taken (`--solo-cliente`, a
    `--base-desde` source): that sends none of the unchecked ids."""
    raw = json.loads((Path(__file__).resolve().parents[1] / "data" / "trackers" / "EMU.json").read_text(encoding="utf-8"))
    assert raw["site"]["ids_checked"] is True
    (carpeta / "EMU.json").write_text(json.dumps(raw), encoding="utf-8")
    assert list(load_trackers(["EMU"], CONFIG)) == ["EMU"]
    raw["site"]["ids_checked"] = False
    (carpeta / "EMU.json").write_text(json.dumps(raw), encoding="utf-8")
    unit3d_tabla._CLASSES.clear()
    assert load_trackers(["EMU"], CONFIG) == {}
    assert load_trackers(["EMU"], CONFIG, for_upload=False) == {"EMU": {"class": class_for("EMU"), "type": "unit3d"}}
    # Left out, it is false too: a file has to say its ids were checked.
    del raw["site"]["ids_checked"]
    (carpeta / "EMU.json").write_text(json.dumps(raw), encoding="utf-8")
    unit3d_tabla._CLASSES.clear()
    assert load_trackers(["EMU"], CONFIG) == {}


def test_a_closed_tracker_is_loaded_for_nothing(carpeta):
    """`site.status` closed: not to upload, nor to take a .torrent that was there (`--solo-cliente`, `--base-desde`)."""
    raw = json.loads((Path(__file__).resolve().parents[1] / "data" / "trackers" / "EMU.json").read_text(encoding="utf-8"))
    raw["site"]["status"] = "closed"
    (carpeta / "EMU.json").write_text(json.dumps(raw), encoding="utf-8")
    assert load_trackers(["EMU"], CONFIG) == {} == load_trackers(["EMU"], CONFIG, for_upload=False)


@pytest.mark.parametrize("break_it", [
    lambda raw: "{not json",
    lambda raw: json.dumps({**raw, "version": 1}),
    lambda raw: json.dumps({k: v for k, v in raw.items() if k != "types"}),
    lambda raw: json.dumps({**raw, "types": [{"id": "4", "tokens": ["webdl"]}]}),
    lambda raw: json.dumps({**raw, "defaults": {"categories": 0, "types": 0}}),
    lambda raw: json.dumps({**raw, "baned_groups": []}),
], ids=["broken-json", "old-version", "no-types", "text-id", "no-default", "unknown-key"])
def test_a_tracker_with_a_bad_file_is_not_loaded(carpeta, break_it):
    raw = json.loads((Path(__file__).resolve().parents[1] / "data" / "trackers" / "EMU.json").read_text(encoding="utf-8"))
    (carpeta / "EMU.json").write_text(break_it(raw), encoding="utf-8")
    with pytest.raises(tracker_definition.DefinitionError, match=r"EMU\.json"):
        class_for("EMU")
    assert load_trackers(["EMU"], CONFIG) == {}
    assert "EMU" not in unit3d_tabla._CLASSES  # a mended file is read again


@pytest.mark.parametrize("category, cat_id", [("MOVIE", "4"), ("TV", "3")])
def test_infinityhd_anime_goes_to_its_anime_categories(category, cat_id):
    ihd = class_for("IHD")(config=CONFIG)
    assert asyncio.run(ihd.get_cat_id({"category": category, "variante": "anime"})) == cat_id
    assert asyncio.run(ihd.get_cat_id({"category": category})) == {"MOVIE": "1", "TV": "2"}[category]


@pytest.mark.parametrize("meta, banned", [({"xxx": True}, (True, True)), ({"adult": True}, (True, False)),
                                          ({"keywords": "drama, war"}, (False, False))])
def test_reelflix_bans_adult_content(meta, banned):
    assert asyncio.run(class_for("RF")(config=CONFIG).banned_content(meta)) == banned
    assert asyncio.run(class_for("DARK")(config=CONFIG).banned_content(meta)) == (False, False)


@pytest.mark.parametrize("tracker,tag,kind,ok", [
    ("DARK", "-grupo", "ENCODE", False), ("DARK", "-GRUPO", "WEB-DL", True),
    ("IHD", "-Grupo", "REMUX", False), ("IHD", "-GRUPO", "DISC", True),
    ("IHD", "-OTHER", "REMUX", True),
])
def test_direct_upload_checks_group_type(tracker, tag, kind, ok, monkeypatch):
    monkeypatch.setattr(ProgressManager, "_instance", None)
    ProgressManager(unit3d_tabla.console, quiet=True, unattended=True)
    meta = {"tag": tag, "type": kind, "skip_dupe_check": True}
    registry = {tracker: {"class": class_for(tracker)}}
    allowed = "webdl" if tracker == "DARK" else "disc"
    monkeypatch.setitem(class_for(tracker).definition["rules"], "group_only_types", {"GRUPO": (allowed,)})
    assert asyncio.run(pre_upload_checks(meta, [tracker], registry, [], "test", CONFIG)) == {tracker: ok}
    if ok:
        meta.update(tag="-GRUPO", type="REMUX")
        _assert_rejected(class_for(tracker)(config=CONFIG), meta, "Banned content")


def _assert_rejected(site, meta, reason):
    skipped = []
    result = asyncio.run(upload_to_tracker(site, site.tracker, meta, CONFIG, None, 0, skipped, "test", False))
    assert result == (False, 1)
    assert skipped == [("test", f"{site.tracker} {reason}")]


def test_an_image_host_id_matches_its_domain():
    assert RehostManager._extract_host("https://i.lensdump.com/a.png", {"lensdump"}) == "lensdump"
    assert RehostManager._extract_host("https://img1.pixhost.to/a.png", {"lensdump", "imgbox"}) == ""
    assert RehostManager._extract_host("https://i.ibb.co/a.png", {"imgbb"}) == "imgbb"
    assert RehostManager._extract_host("https://lensdump.example.net/a.png", {"lensdump"}) == ""
    assert RehostManager._extract_host("https://lensdump/a.png", {"lensdump"}) == ""


def _with_file(carpeta, tracker, change):
    """The class of `tracker` from its shipped file after `change(raw)`."""
    raw = json.loads((Path(__file__).resolve().parents[1] / "data" / "trackers" / f"{tracker}.json").read_text("utf-8"))
    change(raw)
    (carpeta / f"{tracker}.json").write_text(json.dumps(raw), encoding="utf-8")
    return class_for(tracker)(config=CONFIG)


def test_any_other_codec_can_be_no_type_at_all(carpeta):
    """`*` at 0: `checks.pre_upload_checks` refuses the type 0, so a codec nobody listed is not uploaded there."""
    oe = _with_file(carpeta, "OE", lambda raw: raw.update(type_by_codec={"Encode": {"avc": 15, "*": 0}}))
    assert asyncio.run(oe.get_type_id({"type": "ENCODE", "video_codec": "AVC"})) == "15"
    assert asyncio.run(oe.get_type_id({"type": "ENCODE", "video_codec": "VP9"})) == "0"
    _assert_rejected(oe, {"type": "ENCODE", "video_codec": "VP9"}, "Unknown type: ENCODE")
    assert asyncio.run(oe.get_type_id({"type": "ENCODE"})) == "0"
    assert asyncio.run(oe.get_type_id({"type": "REMUX", "video_codec": "VP9"})) == oe.type_ids["REMUX"]


def test_words_are_replaced_whole_and_only_once(carpeta):
    """One pass: what replaces a word is never replaced again by the next one, and a word inside another stays."""
    replace = {"DUAL": "MULTI", "MULTI": "Multi", "WEB-DL": "WEB", "DD": "Dolby"}
    ihd = _with_file(carpeta, "IHD", lambda raw: raw["naming"].update(replace=replace))
    name = ihd.edit_name({"name": "DUALITY 2024 1080p WEB-DL DUAL MULTI DD+ 5.1 DD 2.0 x264-GRUPO"})
    assert name == "DUALITY 2024 1080p WEB MULTI Multi Dolby+ 5.1 Dolby 2.0 x264-GRUPO"


def test_a_site_name_with_brackets_does_not_break_the_refusal(carpeta, capsys):
    """The name goes into a console line with markup: brackets in it are text, not a tag that fails to close."""
    rf = _with_file(carpeta, "RF", lambda raw: raw["site"].update(name="Reel[/red]FliX [HD]"))
    assert asyncio.run(rf.banned_content({"xxx": True})) == (True, True)
    assert asyncio.run(rf.banned_content({"adult": True})) == (True, False)
    assert "Reel[/red]FliX [HD] strictly prohibits" in capsys.readouterr().out


def test_the_runs_folder_takes_the_place_of_the_checkouts(carpeta, tmp_path):
    """`--tracker-files`: eMuwarr hands each run a copy of the files it read when it started. Every class is then made
    from that folder, the ones made before are forgotten, and a tracker with a file only in the checkout is not one."""
    checkout = Path(__file__).resolve().parents[1] / "data" / "trackers"
    for name in ("EMU.json", "NOBS.json"):
        (carpeta / name).write_bytes((checkout / name).read_bytes())
    assert class_for("EMU").site_name == "eMuwarez" and list(load_trackers(["NOBS"], CONFIG)) == ["NOBS"]
    run = tmp_path / "run"
    run.mkdir()
    raw = json.loads((checkout / "EMU.json").read_text(encoding="utf-8"))
    raw["rules"]["requests_per_minute"] = 3
    raw["site"]["name"] = "The run's"
    (run / "EMU.json").write_text(json.dumps(raw), encoding="utf-8")

    unit3d_tabla.read_from(run)

    assert unit3d_tabla.definition_path("EMU") == run.resolve() / "EMU.json"
    assert class_for("EMU").site_name == "The run's"
    assert limitador.capacity("EMU") == 3
    assert load_trackers(["NOBS"], CONFIG) == {}
