"""The tracker files (`uploadrr/data/trackers/<X>.json`, version 2) and what reads them: tracker_definition checks a
file whole, and services/trackers.py builds the app's tracker list from them.

- every shipped file is valid, and Uploadrr's own reader (`src/utils/ids_tracker.py`) takes it too;
- a file with a mistake stops with a message that names the file and the key, and never gives a half-read tracker;
- what a file leaves out is the family's default.
"""
from __future__ import annotations

import copy
import dataclasses
import importlib.util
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


def test_every_shipped_file_is_valid_for_the_app_and_for_uploadrr():
    spec = importlib.util.spec_from_file_location("_ids_tracker_real", ROOT / "uploadrr/src/utils/ids_tracker.py")
    uploadrr_reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(uploadrr_reader)
    for path in sorted(FILES.glob("*.json")):
        definition = td.load(path)
        assert uploadrr_reader.cargar_ids(definition["tracker"])["tracker"] == path.stem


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


def test_no_tracker_id_can_be_one_of_the_apps_settings_namespaces():
    """A tracker's settings are `<id>.api_key`, `<id>.username`…: an id like `tmdb` would share TMDb's key."""
    from emuwarez_uploadrr.services.ajustes_registro import POR_CLAVE
    namespaces = {key.split(".")[0] for key in POR_CLAVE if "." in key} - set(trackers.TRACKERS)
    assert {n for n in namespaces if td._SITE_ID.fullmatch(n)} <= td.RESERVED_IDS
    assert not td.RESERVED_IDS & set(trackers.TRACKERS)


# --- where the files are read from ---

def _uploadrr_with(root: Path, raw: dict | None) -> Path:
    (root / "data" / "trackers").mkdir(parents=True)
    if raw is not None:
        _write(root / "data" / "trackers", raw)
    return root


def test_an_uploadrr_with_files_this_version_cannot_read_is_passed_over(tmp_path, caplog):
    """UPLOADRR_PATH pointing at an older Uploadrr (version 1 files) must not stop the app: the next folder is used,
    and the log says which folder was left out and why (nothing else would)."""
    old = _uploadrr_with(tmp_path / "old", {**_raw("EMU"), "version": 1})
    empty = _uploadrr_with(tmp_path / "empty", None)
    good = _uploadrr_with(tmp_path / "good", _raw("EMU"))
    kept: list[str] = []
    with caplog.at_level("WARNING", logger="emuwarez.trackers"):
        assert trackers._first_readable((old, empty, good), kept) == good / "data" / "trackers"
    said = [r.getMessage() for r in caplog.records]
    assert len(said) == 1 and str(old) in said[0] and "version 1" in said[0] and kept == said
    caplog.clear()
    with caplog.at_level("WARNING", logger="emuwarez.trackers"):
        assert trackers._first_readable((good, old)) == good / "data" / "trackers"
    assert not caplog.records  # a good folder first: the others aren't looked at, so there is nothing to say
    assert trackers._first_readable((good, good)) == good / "data" / "trackers"
    # A folder whose EMU.json is of a site with another id has no eMuwarez: said too.
    emu = _raw("EMU")
    other = _uploadrr_with(tmp_path / "other", {**emu, "site": {**emu["site"], "id": "otro"}})
    caplog.clear()
    with caplog.at_level("WARNING", logger="emuwarez.trackers"):
        assert trackers._first_readable((other, good)) == good / "data" / "trackers"
    assert [r.getMessage() for r in caplog.records] == [
        f"Los ficheros de tracker de {other / 'data' / 'trackers'} no se usan: falta el de eMuwarez"]


def _installed_alone(tmp_path, monkeypatch, *uploadrrs: Path) -> list[str]:
    """The app as a package with no `uploadrr/` next to it, and Uploadrr in `uploadrrs`. What it says at import."""
    package = tmp_path / "site-packages" / "emuwarez_uploadrr" / "services"
    package.mkdir(parents=True)
    said: list[str] = []
    monkeypatch.setattr(trackers, "__file__", str(package / "trackers.py"))
    monkeypatch.setattr(trackers, "_UPLOADRR_ROOTS", uploadrrs)
    monkeypatch.setattr(trackers, "_SAID_AT_IMPORT", said)
    return said


def test_the_apps_own_copy_is_the_only_one_read_when_it_is_there(tmp_path, monkeypatch):
    """The address a tracker's key goes to comes from these files: with its own copy there, good or bad, the app
    never reads them from a folder someone else may write."""
    good = _uploadrr_with(tmp_path / "good", _raw("EMU"))
    said = _installed_alone(tmp_path, monkeypatch, good)
    own = _uploadrr_with(tmp_path / "site-packages" / "uploadrr", None) / "data" / "trackers"
    assert trackers.definitions_dir.__wrapped__() == own and not said
    with pytest.raises(td.DefinitionError, match="No eMuwarez tracker file"):  # and the app stops, with the reason
        trackers.load_trackers(own)
    _write(own, {**_raw("EMU"), "version": 1})
    assert trackers.definitions_dir.__wrapped__() == own and not said
    with pytest.raises(td.DefinitionError, match="version 1"):
        trackers.load_trackers(own)


def test_an_own_copy_the_app_may_not_look_into_stops_it(tmp_path, monkeypatch):
    """Not a reason to read another folder's files: `Path.is_dir` says False for it since Python 3.14, and the app
    would go on with Uploadrr's."""
    good = _uploadrr_with(tmp_path / "good", _raw("EMU"))
    _installed_alone(tmp_path, monkeypatch, good)
    own = _uploadrr_with(tmp_path / "site-packages" / "uploadrr", _raw("EMU")) / "data" / "trackers"
    stat = Path.stat

    def no_permission(self, **kwargs):
        if self == own:
            raise PermissionError(13, "Permission denied", str(self))
        return stat(self, **kwargs)

    monkeypatch.setattr(Path, "stat", no_permission)
    with pytest.raises(PermissionError):
        trackers.definitions_dir.__wrapped__()


def test_the_package_installed_alone_reads_uploadrrs_files_and_says_which(tmp_path, monkeypatch, caplog):
    """Without a copy of its own, the first Uploadrr it reads whole. What it left out and where it reads from are
    kept for the app's log (log_import_warnings)."""
    old = _uploadrr_with(tmp_path / "old", {**_raw("EMU"), "version": 1})
    good = _uploadrr_with(tmp_path / "good", _raw("EMU"))
    said = _installed_alone(tmp_path, monkeypatch, old, good)
    with caplog.at_level("WARNING", logger="emuwarez.trackers"):
        assert trackers.definitions_dir.__wrapped__() == good / "data" / "trackers"
    assert said == [r.getMessage() for r in caplog.records] and len(said) == 2
    assert str(old) in said[0] and "version 1" in said[0]
    assert said[1] == f"Los ficheros de tracker se leen de {good / 'data' / 'trackers'}: esta instalación no trae su copia"


def test_what_was_passed_over_at_import_is_said_again_in_the_apps_log(client, monkeypatch, caplog):
    """At import the app's log doesn't exist yet: the warning only reached stderr, not app.log or /api/logs."""
    from emuwarez_uploadrr.web.app import create_app
    monkeypatch.setattr(trackers, "_SAID_AT_IMPORT", ["Los ficheros de tracker de /otra no se usan: version 1"])
    with caplog.at_level("WARNING", logger="emuwarez.trackers"):
        create_app()
        create_app()
    assert [r.getMessage() for r in caplog.records] == ["Los ficheros de tracker de /otra no se usan: version 1"]
    assert trackers._SAID_AT_IMPORT == []  # once


def test_a_folder_with_one_file_it_cannot_read_is_passed_over_whole(tmp_path):
    """A half-updated Uploadrr (eMuwarez's file new, another one old) would stop the app: the next folder is used."""
    half = _uploadrr_with(tmp_path / "half", _raw("EMU"))
    _write(half / "data" / "trackers", {**_raw("NOBS"), "version": 1})
    good = _uploadrr_with(tmp_path / "good", _raw("EMU"))
    assert trackers._first_readable((half, good)) == good / "data" / "trackers"
    # With nothing better it is still the one named, so the error says which file and why.
    with pytest.raises(td.DefinitionError, match=r"NOBS\.json.*version 1"):
        trackers.load_trackers(trackers._first_readable((half,)))


def test_a_folder_that_cannot_be_opened_is_passed_over_and_never_looked_at_after_a_good_one(tmp_path, monkeypatch,
                                                                                            caplog):
    """The system's refusal is what `Path.stat` raises: `Path.is_file` hides it since Python 3.14 (the image's), and
    the folder would be left out with nothing in the log."""
    good = _uploadrr_with(tmp_path / "good", _raw("EMU"))
    locked = _uploadrr_with(tmp_path / "locked", _raw("EMU"))
    looked = []
    stat = Path.stat

    def no_permission(self, **kwargs):
        if locked in self.parents:
            looked.append(self)
            raise PermissionError(13, "Permission denied", str(self))
        return stat(self, **kwargs)

    monkeypatch.setattr(Path, "stat", no_permission)
    assert trackers._first_readable((good, locked)) == good / "data" / "trackers" and not looked
    with caplog.at_level("WARNING", logger="emuwarez.trackers"):
        assert trackers._first_readable((locked, good)) == good / "data" / "trackers" and looked
    said = [r.getMessage() for r in caplog.records]
    assert len(said) == 1 and str(locked) in said[0] and "Permission denied" in said[0]


def test_with_no_readable_folder_the_error_says_what_is_wrong(tmp_path):
    old = _uploadrr_with(tmp_path / "old", {**_raw("EMU"), "version": 1})
    empty = _uploadrr_with(tmp_path / "empty", None)
    assert trackers._first_readable((empty, old)) == old / "data" / "trackers"
    with pytest.raises(td.DefinitionError, match="version 1"):
        trackers.load_trackers(trackers._first_readable((empty, old)))
    assert trackers._first_readable((empty, tmp_path / "missing")) == empty / "data" / "trackers"


def test_the_id_labels_come_from_the_same_folder_as_the_rows():
    from emuwarez_uploadrr.integrations import emu
    assert emu._ruta_ids("NOBS") == trackers.definitions_dir() / "NOBS.json"


def test_each_file_is_kept_as_it_was_read():
    """What an Uploadrr about to be launched is compared with (upload_execution.config.check_tracker_file)."""
    assert set(trackers._FILES) == {p.name for p in FILES.glob("*.json")}
    assert trackers.file_as_read(trackers.EMU) == (FILES / "EMU.json").read_bytes()
    assert trackers.file_as_read(dataclasses.replace(trackers.EMU, uploadrr="NEW")) is None


def test_a_folder_that_cannot_be_listed_is_an_error_not_a_folder_with_no_files(tmp_path, monkeypatch):
    assert td.load_all(tmp_path / "missing") == []  # no folder, no files

    def no_permission(self):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "iterdir", no_permission)
    with pytest.raises(td.DefinitionError, match="Permission denied"):
        td.load_all(tmp_path)


# --- defaults ---

def test_a_file_with_only_its_site_and_ids_is_a_plain_spanish_speaking_tracker(tmp_path):
    _write(tmp_path, _minimal())
    _write(tmp_path, _raw("EMU"))
    loaded = trackers.load_trackers(tmp_path)
    assert list(loaded) == ["emu", "new"]  # no `order`: after the ones that have it
    assert loaded["new"] == trackers.Tracker(id="new", nombre="New", url="https://new.example", plataforma="unit3d",
                                             prefijo_ajustes="new", uploadrr="NEW")


def test_trackers_without_an_order_go_last_by_id(tmp_path):
    for name, site_id in (("ZZZ", "zzz"), ("AAA", "aaa")):
        _write(tmp_path, {**_minimal(), "tracker": name, "site": {**_minimal()["site"], "id": site_id}})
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
    ("rules.group_required_types", ["webrip"], "webrip"),
    # The app compares them with its own `-t` type as written: a token of the table in another spelling never matches.
    ("rules.group_required_types", ["ENCODE"], "lowercase, no hyphens): ENCODE"),
    ("rules.group_required_types", ["web-dl"], "lowercase, no hyphens): web-dl"),
    ("naming", "uploadrr", "naming"),
    ("naming.style", "english", "naming.style"),
    ("image_hosts", ["imgbox", 3], "image_hosts[1]"),
    ("types", [{"id": "4", "tokens": ["webdl"]}], "types[0]"),
    ("types", [{"id": 4}], "types[0].tokens"),
    ("types", [{"id": 4, "tokens": ["encode"]}, {"id": 5, "tokens": ["encode"]}], "token on two entries"),
    ("types", [{"id": 4, "tokens": ["encode", "encode"]}], "types[0].tokens has a token twice: encode"),
    # Uploadrr looks a token up without case or hyphens: these two are one, and the later id would win.
    ("types", [{"id": 4, "tokens": ["encode", "web-dl"]}, {"id": 5, "tokens": ["WEBDL"]}], "two entries: WEBDL"),
    ("categories", [{"id": 1, "label": "Movie", "tokens": ["movie"]}, {"id": 1, "label": "TV", "tokens": ["tv"]}],
     "categories[1] repeats the id 1"),
    ("defaults", {"categories": 0, "types": 99, "resolutions": 10}, "defaults.types is 99"),
    ("defaults", {"categories": 0, "types": 0}, "defaults"),
    ("search", {"resolution_groups": [["3", "4"]], "category_groups": {}}, "search.resolution_groups"),
    ("search", {"resolution_groups": [[3, 4]]}, "search"),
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
    assert "site.url must be an https origin" in str(error.value)
    assert "s3cret" not in str(error.value) and "someone" not in str(error.value)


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
