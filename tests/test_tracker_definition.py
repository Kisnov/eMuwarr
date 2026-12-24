"""The tracker files (`uploadrr/data/trackers/<X>.json`, version 2) and what reads them: tracker_definition checks a
file whole, and services/trackers.py builds the app's tracker list from them.

- every shipped file is valid, and Uploadrr reads it with a byte-identical copy of the same module;
- a file with a mistake stops with a message that names the file and the key, and never gives a half-read tracker;
- what a file leaves out is the family's default.
"""
from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path

import pytest

from emuwarez_uploadrr import constants
from emuwarez_uploadrr.services import tracker_definition as td
from emuwarez_uploadrr.services import trackers

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "uploadrr" / "data" / "trackers"


def _raw(name: str = "OE") -> dict:
    return json.loads((FILES / f"{name}.json").read_text(encoding="utf-8"))


def _minimal() -> dict:
    """The least a file can say: who it is and its ids."""
    raw = _raw("NOBS")
    return {"version": 2, "tracker": "NEW", "site": {"id": "new", "name": "New", "url": "https://new.example",
                                                     "platform": "unit3d"},
            **{key: raw[key] for key in (*td.ID_SECTIONS, "defaults", "search")}}


def _write(directory: Path, raw: dict, name: str | None = None) -> Path:
    path = directory / f"{name or raw['tracker']}.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


# --- the shipped files ---

def test_the_app_reads_the_files_of_this_checkout():
    assert trackers.definitions_dir().resolve() == FILES.resolve()
    assert {f"{t.uploadrr}.json" for t in trackers.TRACKERS.values()} == {p.name for p in FILES.glob("*.json")}


def test_every_shipped_file_is_valid():
    assert [td.load(path)["tracker"] for path in sorted(FILES.glob("*.json"))] == sorted(
        t.uploadrr for t in trackers.TRACKERS.values())


def test_uploadrr_reads_the_files_with_the_same_module():
    """Uploadrr can't import the app, so it carries a copy: one check of a file, never two that drift apart."""
    ours = Path(td.__file__).read_bytes()
    assert ours == (ROOT / "uploadrr" / "src" / "utils" / "tracker_definition.py").read_bytes()
    # Uploadrr still runs on Python 3.9 outside the image: nothing newer than it, nothing outside the stdlib.
    import ast
    ast.parse(ours, feature_version=(3, 9))
    imported = {(node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
                for node in ast.walk(ast.parse(ours)) if isinstance(node, (ast.Import, ast.ImportFrom))
                for alias in node.names}
    assert imported == {"__future__", "copy", "json", "re", "pathlib", "typing"}


def test_emuwarez_comes_first_and_is_the_default():
    assert next(iter(trackers.TRACKERS)) == trackers.EMU.id == trackers.POR_DEFECTO == "emu"
    assert trackers.EMU.url == constants.EMU_BASE_URL
    assert trackers.EMU.language_rules == trackers.EMU_RULES and trackers.EMU.naming == trackers.NAMING_EMU


def test_the_trackers_keep_their_order_ids_and_names():
    """The ids are stored in every `tracker` column and prefix the settings: they never change."""
    assert [(t.id, t.uploadrr, t.prefijo_ajustes) for t in trackers.TRACKERS.values()] == [
        ("emu", "EMU", "emu"), ("nobs", "NOBS", "nobs"), ("mnv", "MNV", "mnv"), ("ttr", "TTR", "ttr"),
        ("lt", "LT", "lt"), ("dark", "DARK", "dark"), ("oe", "OE", "oe"), ("rf", "RF", "rf"), ("ihd", "IHD", "ihd")]
    assert all(getattr(trackers, t.uploadrr) is t for t in trackers.TRACKERS.values())


def test_what_makes_each_tracker_different_is_read_from_its_file():
    t = trackers.TRACKERS
    assert (t["mnv"].accepts_catalan, t["mnv"].latino_category) == (True, True)
    assert t["ttr"].accepts_vose is False and t["nobs"].accepts_vose is True
    # Who takes a copy below 1080 only while there is no 1080p (emu_catalog.conclusion_duplicados).
    assert [i for i, x in t.items() if x.prefers_1080] == ["mnv"]
    assert [i for i, x in t.items() if x.prefers_1080_series] == ["nobs"]
    assert {x.id for x in t.values() if x.language_rules == trackers.ENGLISH_RULES} == {"dark", "oe", "rf", "ihd"}
    assert {x.id for x in t.values() if x.naming == trackers.NAMING_UPLOADRR} == {"dark", "oe", "rf", "ihd", "lt"}
    assert t["lt"].language_rules == trackers.LATIN_RULES and t["lt"].ids_checked is False
    assert [x.id for x in t.values() if not x.ids_checked] == ["lt"]
    assert [x.id for x in t.values() if not x.has_requests_api] == ["oe"]
    assert t["oe"].group_required_types == ("encode",) and "pixhost" not in t["oe"].hosts_imagen
    assert t["rf"].movies_only and t["ihd"].min_resolution == 1080
    assert "YIFY" in t["dark"].banned_groups and t["lt"].banned_groups == ("EVO", "BTM", "ZAX")
    assert not t["emu"].banned_groups and not t["nobs"].banned_groups and not t["rf"].banned_groups


def test_what_uploadrr_does_differently_per_tracker_is_in_the_file_too():
    """What used to be code in each tracker's Uploadrr class."""
    d = {path.stem: td.load(path) for path in FILES.glob("*.json")}
    assert [name for name, x in sorted(d.items()) if x["rules"]["bans_adult"]] == ["RF"]
    assert [name for name, x in sorted(d.items()) if x["naming"]["format"] == "latino"] == ["LT"]
    english = {name: (x["naming"]["dub"], x["naming"]["language"]) for name, x in d.items()
               if x["naming"]["format"] == "english"}
    assert english == {"DARK": ("matrix", False), "IHD": ("multi", False), "OE": ("english", True), "RF": ("english", False)}
    assert d["OE"]["type_by_codec"]["encode"] == {"hevc": 10, "h265": 10, "x265": 10, "avc": 15, "h264": 15,
                                                  "x264": 15, "av1": 14, "*": 16}
    assert [name for name, x in sorted(d.items()) if x["type_by_codec"]] == ["OE"]
    assert sorted(name for name, x in d.items() if x["upload"]["torrent_comment"]) == ["LT", "MNV", "NOBS", "TTR"]
    assert d["EMU"]["upload"]["torrent_comment"] == "" and "Lat-Team" in d["LT"]["upload"]["torrent_comment"]


def test_no_tracker_id_can_be_one_of_the_apps_settings_namespaces():
    """A tracker's settings are `<id>.api_key`, `<id>.username`… and its state `<id>.perfil`: an id like `tmdb` would
    share TMDb's key. The keys outside the settings registry are named by each service's own constant."""
    from emuwarez_uploadrr.services import (
        account_goals, ai_assistant, maintenance_service, mcp_tokens, path_mapping, scheduler,
        seeding_watch, settings, widget,
    )
    from emuwarez_uploadrr.services.ajustes_registro import POR_CLAVE
    from emuwarez_uploadrr.services.library import carpeta
    keys = {
        *POR_CLAVE, *settings._OTROS_SECRETOS, *settings._PREFIJOS_SECRETOS, *maintenance_service.OPCIONES,
        ai_assistant.ENABLED_SETTING, ai_assistant.API_TYPE_SETTING, ai_assistant.BASE_URL_SETTING,
        ai_assistant.MODEL_SETTING, ai_assistant.API_KEY_SETTING, widget.CLAVE_HASH_SETTING,
        mcp_tokens.ENABLED_SETTING, mcp_tokens.ALLOWED_HOSTS_SETTING, path_mapping._SETTING_KEY,
        account_goals.STATE_KEY, seeding_watch.STATE_KEY, scheduler.FULL_CATALOG_MONTHLY_STATE_KEY,
        carpeta._RECALCULO_PENDIENTE,
    }
    namespaces = {key.split(".")[0] for key in keys if "." in key} - set(trackers.TRACKERS)
    assert {"ai", "widget", "mcp", "seeding", "imghost"} <= namespaces
    assert {n for n in namespaces if td._SITE_ID.fullmatch(n)} <= td.RESERVED_IDS
    assert not td.RESERVED_IDS & set(trackers.TRACKERS)


def test_a_file_that_does_not_say_its_ids_were_checked_uploads_nothing(tmp_path):
    """Fail closed: `site.ids_checked` left out is false, so a new file never uploads with ids nobody read from the
    upload form. Every bundled file but Lat-Team's says true explicitly."""
    assert td.validate(_minimal())["site"]["ids_checked"] is False
    _write(tmp_path, _minimal())
    _write(tmp_path, _raw("EMU"))
    assert trackers.load_trackers(tmp_path)["new"].ids_checked is False
    for path in FILES.glob("*.json"):
        site = json.loads(path.read_text(encoding="utf-8"))["site"]
        assert site["ids_checked"] is (path.stem != "LT"), path.name


# --- where the files are read from ---

def _installed_at(tmp_path, monkeypatch) -> Path:
    """The app as a package under `tmp_path`: the folder of tracker files it then reads (not made here)."""
    package = tmp_path / "site-packages" / "emuwarez_uploadrr" / "services"
    package.mkdir(parents=True)
    monkeypatch.setattr(trackers, "__file__", str(package / "trackers.py"))
    return tmp_path / "site-packages" / "uploadrr" / "data" / "trackers"


def test_the_apps_own_copy_is_the_only_one_read(tmp_path, monkeypatch):
    """The address a tracker's key goes to comes from these files: good, bad or missing, the app never reads them
    from a folder someone else may write (an Uploadrr named by `UPLOADRR_PATH`, the image's /opt/Uploadrr)."""
    uploadrr = tmp_path / "uploadrr"
    (uploadrr / "data" / "trackers").mkdir(parents=True)
    _write(uploadrr / "data" / "trackers", _raw("EMU"))
    monkeypatch.setenv("UPLOADRR_PATH", str(uploadrr))
    monkeypatch.setattr(constants, "DEFAULT_UPLOADRR_PATH", str(uploadrr))
    own = _installed_at(tmp_path, monkeypatch)
    assert trackers.definitions_dir() == own
    with pytest.raises(td.DefinitionError) as error:  # installed without them: the app stops, with the reason
        trackers.load_trackers()
    assert str(error.value) == (f"No eMuwarez tracker file (EMU.json) in {own}: the app only reads the files that "
                                "come with it (its repository's uploadrr/data/trackers, or the image's copy)")
    own.mkdir(parents=True)
    _write(own, {**_raw("EMU"), "version": 1})
    with pytest.raises(td.DefinitionError, match="version 1"):
        trackers.load_trackers()
    _write(own, _raw("EMU"))
    assert list(trackers.load_trackers()) == ["emu"]


def test_the_id_labels_come_from_the_same_bytes_as_the_rows(tmp_path, monkeypatch):
    """Not from the file on disk: one edited while the app runs changes neither the rows nor their labels."""
    from emuwarez_uploadrr.integrations import emu
    assert emu._tracker_file("NOBS") == trackers.file_as_read(trackers.NOBS)
    table = json.loads(trackers.file_as_read(trackers.NOBS))
    monkeypatch.setattr(trackers, "definitions_dir", lambda: tmp_path)  # nothing there
    assert emu.tabla_de_peticiones("NOBS")["types"] == [e["label"] for e in table["types"]
                                                        if e.get("label") and e.get("tokens")] != []
    assert emu.tabla_de_peticiones("NONE") == {"movie": None, "tv": None, "types": [], "resolutions": []}


def test_each_file_is_kept_as_it_was_read():
    """What every launch hands to Uploadrr (upload_execution.config.prepare_tracker_files)."""
    assert set(trackers._FILES) == {p.name for p in FILES.glob("*.json")}
    assert trackers.file_as_read(trackers.EMU) == (FILES / "EMU.json").read_bytes()
    assert trackers.file_as_read(dataclasses.replace(trackers.EMU, uploadrr="NEW")) is None


@pytest.mark.parametrize("site, closed, old", [
    ({}, False, ()), ({"status": "open"}, False, ()),
    ({"status": "closed", "old_domains": ["old.example"]}, True, ("old.example",)),
])
def test_a_file_says_whether_its_tracker_closed_and_its_old_domains(tmp_path, site, closed, old):
    raw = _minimal()
    raw["site"].update(site)
    row = trackers.from_definition(td.load(_write(tmp_path, raw)))
    assert (row.closed, row.old_domains) == (closed, old)


@pytest.mark.parametrize("site", [
    {"status": "shut"}, {"status": True}, {"old_domains": "old.example"}, {"old_domains": ["https://old.example"]},
    {"old_domains": ["www.old.example"]}, {"old_domains": ["Old.example"]}, {"old_domains": ["old.example/x"]},
    {"old_domains": ["example"]}, {"old_domains": ["old.example", "old.example"]},
], ids=repr)
def test_a_wrong_status_or_old_domain_is_an_error(site):
    raw = _minimal()
    raw["site"].update(site)
    with pytest.raises(td.DefinitionError, match="status|old_domains"):
        td.validate(raw)


@pytest.mark.parametrize("old", ["emu-warez.com", "emuwarez.com", "tracker.emuwarez.com"])
def test_two_trackers_cannot_share_a_host(tmp_path, old):
    """The torrents of one would pass for the other's."""
    _write(tmp_path, _raw("EMU"))
    raw = _minimal()
    raw["site"]["old_domains"] = [old]
    _write(tmp_path, raw)
    with pytest.raises(td.DefinitionError, match="share a host"):
        td.load_all(tmp_path)


def test_www_does_not_hide_a_shared_host(tmp_path):
    """A torrent's host is compared without it (seeding_qbit._host)."""
    raw = _raw("EMU")
    raw["site"]["url"] = "https://www.parent.example"
    _write(tmp_path, raw)
    other = _minimal()
    other["site"]["old_domains"] = ["seed.parent.example"]
    _write(tmp_path, other)
    with pytest.raises(td.DefinitionError, match="share a host"):
        td.load_all(tmp_path)


def test_a_folder_that_cannot_be_listed_is_an_error_not_a_folder_with_no_files(tmp_path, monkeypatch):
    assert td.load_all(tmp_path / "missing") == []  # no folder, no files

    def no_permission(self):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "iterdir", no_permission)
    with pytest.raises(td.DefinitionError, match="Permission denied"):
        td.load_all(tmp_path)


def test_a_file_that_cannot_be_read_is_an_error_that_names_it(tmp_path, monkeypatch):
    file = _write(tmp_path, _raw("EMU"))
    read_bytes = Path.read_bytes

    def no_permission(self):
        if self == file:
            raise PermissionError(13, "Permission denied", str(self))
        return read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", no_permission)
    with pytest.raises(td.DefinitionError, match="EMU.json.*Permission denied"):
        trackers.load_trackers(tmp_path)


# --- defaults ---

def test_a_file_with_only_its_site_and_ids_is_a_plain_spanish_speaking_tracker(tmp_path):
    _write(tmp_path, _minimal())
    _write(tmp_path, _raw("EMU"))
    loaded = trackers.load_trackers(tmp_path)
    assert list(loaded) == ["emu", "new"]  # no `order`: after the ones that have it
    assert loaded["new"] == trackers.Tracker(id="new", nombre="New", url="https://new.example", plataforma="unit3d",
                                             prefijo_ajustes="new", uploadrr="NEW")


@pytest.mark.parametrize("validation", [
    None, {"unknown": True}, {"name_fields": "year"}, {"name_fields": ["year", "year"]},
    {"name_fields": ["title"]}, {"min_screens": -1}, {"max_screens": True},
    {"min_screens": 4, "max_screens": 3}, {"movie_trailer": 1}, {"english_description": "yes"}, {"synopsis": None},
])
def test_bad_summary_rules_are_refused(validation):
    with pytest.raises(td.DefinitionError, match="validation"):
        td.validate({**_minimal(), "validation": validation})


def test_summary_rules_come_from_the_tracker_file():
    t = trackers.TRACKERS
    assert t["oe"].validation.min_screens == t["lt"].validation.min_screens == 3
    assert t["rf"].validation.english_description
    assert t["nobs"].validation == trackers.TrackerValidation(
        name_fields=("year", "resolution", "season"), min_screens=4, movie_trailer=True)


def test_description_rules_come_from_the_tracker_file():
    t = trackers.TRACKERS
    assert [x.id for x in t.values() if not x.logo] == [x.id for x in t.values() if not x.episode_screens] == ["oe"]
    assert {x.id: x.thumbnail_width for x in t.values() if x.thumbnail_width} == {"dark": 350}
    assert t["ihd"].validation.min_screens == t["rf"].validation.min_screens == 3


def test_any_other_codec_can_be_none():
    """A tracker with a type per codec and no «other» type: `*` is 0 and nothing is uploaded with another codec."""
    raw = {**_raw(), "type_by_codec": {"encode": {"avc": 15, "hevc": 10, "*": 0}}}
    assert td.validate(raw)["type_by_codec"]["encode"]["*"] == 0


def test_a_file_that_says_nothing_about_the_upload_gets_the_plain_one():
    definition = td.validate(_minimal())
    assert definition["upload"] == {"torrent_comment": "", "logo": True, "episode_screens": True, "thumbnail_width": 0}
    other = td.validate(_minimal())
    for key in ("rules", "naming", "validation", "upload", "type_by_codec"):  # each file its own, never one object for all
        assert definition[key] == other[key] and definition[key] is not other[key]
    assert definition["naming"]["replace"] is not other["naming"]["replace"]
    assert definition["naming"] == {"style": "emu", "format": "standard", "dub": "english", "language": False,
                                    "replace": {}}
    assert definition["type_by_codec"] == {} and definition["rules"]["bans_adult"] is False


def test_trackers_without_an_order_go_last_by_id(tmp_path):
    for name, site_id in (("ZZZ", "zzz"), ("AAA", "aaa")):
        _write(tmp_path, {**_minimal(), "tracker": name, "site": {**_minimal()["site"], "id": site_id, "url": f"https://{site_id}.example"}})
    _write(tmp_path, _raw("EMU"))
    assert list(trackers.load_trackers(tmp_path)) == ["emu", "aaa", "zzz"]


# --- mistakes ---

def _changed(path: str, value) -> dict:
    """OE's file with the key at `path` (dotted) set to `value`."""
    raw = copy.deepcopy(_raw())
    *parents, key = path.split(".")
    node = raw
    for parent in parents:
        node = node[parent]
    node[key] = value
    return raw


@pytest.mark.parametrize("path, value, says", [
    ("version", 1, "version 1"),
    ("version", 3, "version 3"),
    ("tracker", "oe", "the file.tracker"),
    ("baned_groups", ["YIFY"], "baned_groups"),
    ("rules.baned_groups", ["YIFY"], "baned_groups"),
    ("site.id", "OE", "site.id"),
    ("site.id", "o", "site.id"),
    ("site.id", "tmdb", "the app's own settings"),
    ("site.id", "qbit", "the app's own settings"),
    ("site.name", "", "site.name"),
    ("site.url", "http://onlyencodes.cc", "site.url"),
    ("site.url", "https://onlyencodes.cc/", "site.url"),
    ("site.url", "https://user:key@onlyencodes.cc", "site.url"),
    ("site.url", "https://onlyencodes.cc:8443", "site.url"),
    ("site.url", "https://onlyencodes.cc/api", "site.url"),
    ("site.platform", "gazelle", "site.platform"),
    ("site.order", -1, "site.order"),
    ("site.ids_checked", "no", "site.ids_checked"),
    ("site.requests_api", 0, "site.requests_api"),
    ("rules.language", "french", "rules.language"),
    ("rules.accepts_catalan", "yes", "rules.accepts_catalan"),
    ("rules.movies_only", 1, "rules.movies_only"),
    ("rules.prefers_1080", "yes", "rules.prefers_1080"),
    ("rules.prefers_1080_series", 1, "rules.prefers_1080_series"),
    ("rules.min_resolution", "1080", "rules.min_resolution"),
    ("rules.min_resolution", True, "rules.min_resolution"),
    ("rules.banned_groups", "YIFY", "rules.banned_groups"),
    ("rules.banned_groups", ["YIFY", ""], "rules.banned_groups[1]"),
    ("rules.banned_groups", ["YIFY", "yify"], "repeats 'yify'"),
    ("rules.requests_per_minute", True, "requests_per_minute"),
    ("rules.requests_per_minute", 0, "requests_per_minute"),
    ("rules.requests_per_minute", 1001, "requests_per_minute"),
    ("rules.group_only_types", [], "group_only_types"),
    ("rules.group_only_types", {" GRUPO ": ["webdl"]}, "surrounding whitespace"),
    ("rules.group_only_types", {"GRUPO": []}, "group_only_types"),
    ("rules.group_only_types", {"GRUPO": ["WEB-DL"]}, "group_only_types"),
    ("rules.group_only_types", {"GRUPO": ["encode"], "grupo": ["encode"]}, "repeats"),
    ("rules.group_only_types", {"yify": ["encode"]}, "banned_groups"),
    ("rules.group_required_types", ["webrip"], "webrip"),
    # The app compares them with its own `-t` type as written: a token of the table in another spelling never matches.
    ("rules.group_required_types", ["ENCODE"], "lowercase, no hyphens): ENCODE"),
    ("rules.group_required_types", ["web-dl"], "lowercase, no hyphens): web-dl"),
    ("naming", "uploadrr", "naming"),
    ("naming.style", "english", "naming.style"),
    ("naming.format", "french", "naming.format"),
    ("naming.dub", "dual", "naming.dub"),
    ("naming", {"style": "uploadrr", "dub": "multi"}, "naming.dub and naming.language are for the format"),
    ("naming", {"style": "uploadrr", "language": True}, "naming.dub and naming.language are for the format"),
    ("naming.replace", ["DUAL"], "naming.replace"),
    ("naming.replace", {"DUAL": ""}, "naming.replace.DUAL"),
    # A key that could never be found as a whole word, or would be found inside another (WEB-DL DUAL -> WEB-DLX).
    ("naming.replace", {"DD+": "DDP"}, "naming.replace has the key 'DD+'"),
    ("naming.replace", {"[CAST]": "(CAST)"}, "naming.replace has the key '[CAST]'"),
    ("naming.replace", {" DUAL": "X"}, "naming.replace has the key ' DUAL'"),
    ("naming.replace", {"": "X"}, "naming.replace has the key ''"),
    # eMuwarez's name comes from the app: these would say something the upload never does.
    ("naming", {"style": "emu", "format": "latino"}, "naming.format and naming.replace are for the name Uploadrr makes"),
    ("naming", {"style": "emu", "replace": {"DUAL": "Dual-Audio"}}, "naming.format and naming.replace are for"),
    ("rules.bans_adult", "yes", "rules.bans_adult"),
    ("rules.english_subtitles", "always", "rules.english_subtitles"),
    ("rules.original_audio", True, "rules.original_audio"),
    ("rules.accepts_nordic", "yes", "rules.accepts_nordic"),
    ("upload", "OE", "upload"),
    ("upload", {"torrent_comment": ""}, "upload.torrent_comment"),
    ("upload", {"logo": 0}, "upload.logo"),
    ("upload", {"thumbnail_width": "350"}, "upload.thumbnail_width"),
    ("upload", {"source_flag": "OE"}, "source_flag"),  # nothing ever read it: not a key
    ("upload", {"coment": "x"}, "coment"),
    ("type_by_codec", {"encode": {}}, "type_by_codec"),
    ("type_by_codec", {"encode": 15}, "type_by_codec"),
    ("type_by_codec", {"webrip": {"*": 16}}, "names a type its table doesn't have: webrip"),
    ("type_by_codec", {"encode": {"H.264": 15, "*": 16}}, "'H.264'"),
    ("type_by_codec", {"encode": {"avc": 99, "*": 16}}, "an id its types don't have: 99"),
    # Without `*` an AV1 encode would go to the type of the `encode` token, x265's.
    ("type_by_codec", {"encode": {"avc": 15, "hevc": 10}}, "type_by_codec.encode needs a '*' entry"),
    ("type_by_codec", {"encode": {"avc": "15", "*": 16}}, "type_by_codec.encode.avc"),
    # Only `*` can be 0 (nothing is uploaded with another codec); a listed codec is one of its types.
    ("type_by_codec", {"encode": {"avc": 0, "*": 16}}, "type_by_codec.encode.avc must be a type id"),
    ("type_by_codec", {"encode": {"avc": 15, "*": -1}}, "type_by_codec.encode.* must be a type id (or 0: none)"),
    ("type_by_codec", {"encode": {"avc": 15, "*": False}}, "type_by_codec.encode.*"),
    # Uploadrr looks the type up without case or hyphens: one of these two would silently win.
    ("type_by_codec", {"web-dl": {"avc": 15, "*": 16}, "WEBDL": {"*": 16}}, "has one type twice: web-dl and WEBDL"),
    ("image_hosts", ["imgbox", 3], "image_hosts[1]"),
    ("types", [{"id": "4", "tokens": ["webdl"]}], "types[0]"),
    ("types", [{"id": 4}], "types[0].tokens"),
    ("types", [{"id": -4, "tokens": ["webdl"]}], "types[0] needs a whole-number id, 1 or more"),
    ("types", [{"id": 0, "tokens": ["webdl"]}], "types[0] needs a whole-number id, 1 or more"),
    ("types", [{"id": 4, "tokens": ["webdl"], "tokns": ["web-dl"]}], "types[0] has a key this version doesn't know: tokns"),
    ("types", [{"id": 4, "tokens": ["webdl"], "note": 3}], "types[0].note"),
    ("types", [{"id": 4, "tokens": ["encode"]}, {"id": 5, "tokens": ["encode"]}], "token on two entries"),
    ("types", [{"id": 4, "tokens": ["encode", "encode"]}], "types[0].tokens has a token twice: encode"),
    # Uploadrr looks a token up without case or hyphens: these two are one, and the later id would win.
    ("types", [{"id": 4, "tokens": ["encode", "web-dl"]}, {"id": 5, "tokens": ["WEBDL"]}], "two entries: WEBDL"),
    ("categories", [{"id": 1, "label": "Movie", "tokens": ["movie"]}, {"id": 1, "label": "TV", "tokens": ["tv"]}],
     "categories[1] repeats the id 1"),
    ("defaults", {"categories": 0, "types": 99, "resolutions": 10}, "defaults.types is 99"),
    ("defaults", {"categories": 0, "types": 0}, "defaults"),
    ("defaults", {"categories": 0, "types": 0, "resolutions": 10, "resolution": 3}, "and nothing else"),
    ("defaults", {"categories": -1, "types": 0, "resolutions": 10}, "defaults.categories"),
    ("search", {"resolution_groups": [["3", "4"]], "category_groups": {}}, "search.resolution_groups"),
    ("search", {"resolution_groups": [[3, 4]]}, "search"),
    ("search", {"resolution_groups": [[9999]], "category_groups": {}},
     "search.resolution_groups uses an id its resolutions don't have: 9999"),
    ("search", {"resolution_groups": [], "category_groups": {"movie": [9999]}},
     "search.category_groups uses an id its categories don't have: 9999"),
    ("search", {"resolution_groups": [[3, -4]], "category_groups": {}}, "search.resolution_groups"),
    ("search", {"resolution_groups": [[3, 4]], "category_groups": {}, "type_groups": []}, "and nothing else"),
])
def test_a_mistake_is_refused_and_named(tmp_path, path, value, says):
    file = _write(tmp_path, _changed(path, value), "OE")
    with pytest.raises(td.DefinitionError) as error:
        td.load(file)
    assert "OE.json" in str(error.value) and says in str(error.value)


def test_a_refused_address_is_not_repeated_in_the_message(tmp_path):
    """It can carry a user and a password, and the message goes to the log."""
    file = _write(tmp_path, _changed("site.url", "https://someone:s3cret@onlyencodes.cc"), "OE")
    with pytest.raises(td.DefinitionError) as error:
        td.load(file)
    assert str(error.value) == (f"Tracker file {file}: the file.site.url must be an https origin with no path or "
                                "trailing slash")


def test_one_entry_can_write_a_token_two_ways_but_not_twice_the_same():
    """`encode` and `ENCODE` on one entry are two spellings Uploadrr takes; the same spelling twice, it refuses."""
    raw = _minimal()
    token = raw["types"][0]["tokens"][0]
    other = token.upper() if token != token.upper() else token.lower()
    raw["types"][0]["tokens"] = [token, other]
    td.validate(raw)
    raw["types"][0]["tokens"] = [token, token]
    with pytest.raises(td.DefinitionError, match="token twice"):
        td.validate(raw)


@pytest.mark.parametrize("missing", ["site", "tracker", "categories", "types", "resolutions", "defaults", "search"])
def test_a_missing_part_is_refused(tmp_path, missing):
    raw = _raw()
    del raw[missing]
    with pytest.raises(td.DefinitionError, match=missing):
        td.load(_write(tmp_path, raw, "OE"))


@pytest.mark.parametrize("text", ["{not json", "[]", '"OE"'])
def test_a_file_that_is_not_a_definition_is_refused(tmp_path, text):
    (tmp_path / "OE.json").write_text(text, encoding="utf-8")
    with pytest.raises(td.DefinitionError, match=r"OE\.json"):
        td.load(tmp_path / "OE.json")


def test_the_file_is_named_after_its_tracker(tmp_path):
    with pytest.raises(td.DefinitionError, match="not the file's name"):
        td.load(_write(tmp_path, _raw(), "OTHER"))


def test_two_files_cannot_share_an_id(tmp_path):
    _write(tmp_path, _raw("EMU"))
    _write(tmp_path, {**_minimal(), "site": {**_minimal()["site"], "id": "emu"}})
    with pytest.raises(td.DefinitionError, match="the id emu"):
        trackers.load_trackers(tmp_path)


def test_without_emuwarez_there_is_no_tracker_list(tmp_path):
    _write(tmp_path, _minimal())
    with pytest.raises(td.DefinitionError, match="No eMuwarez tracker file"):
        trackers.load_trackers(tmp_path)
    with pytest.raises(td.DefinitionError, match="No eMuwarez tracker file"):
        trackers.load_trackers(tmp_path / "missing")


def test_one_bad_file_stops_the_whole_list(tmp_path):
    """Never a list with a tracker missing: its rows in the database would have no tracker to belong to."""
    _write(tmp_path, _raw("EMU"))
    (tmp_path / "NOBS.json").write_text("{", encoding="utf-8")
    with pytest.raises(td.DefinitionError, match=r"NOBS\.json"):
        trackers.load_trackers(tmp_path)


def test_validating_does_not_touch_what_it_is_given():
    raw = _raw()
    before = copy.deepcopy(raw)
    definition = td.validate(raw)
    assert raw == before
    assert definition["rules"]["accepts_vose"] is True and definition["site"]["ids_checked"] is True
    assert isinstance(definition["rules"]["banned_groups"], tuple)
