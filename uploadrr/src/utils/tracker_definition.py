"""A tracker's definition file, `uploadrr/data/trackers/<TRACKER>.json`: everything that makes one tracker different
from the next, as data. The app builds its `Tracker` rows from it (services/trackers.py) and Uploadrr its tracker
class (src/trackers/unit3d_tabla.py): one generic class for all of them, with no code of its own per tracker.

What a file holds (version 2):

- `tracker`: its name in Uploadrr (`-tk`, `TRACKERS.<name>`), the same as the file's name.
- `site`: who it is. `id` (stored in every `tracker` column and the prefix of its settings, so short and for ever),
  `name`, `url` (its fixed origin, the only place its key is sent to), `platform` and, optionally, `order` (where it
  goes in every list), `ids_checked` (true once its ids were read from its upload form; left out or false, nothing is
  uploaded there), `requests_api`, `status` (`open`, or `closed`: the site is gone, so nothing calls its address again,
  key or not; the file stays, since old rows need its name) and `old_domains` (hosts it had before, still written in
  old torrents).
- `rules`: what it accepts. `language` picks the family of language rules (services/tracker_rules.py) and the rest
  adjusts it or refuses a copy outright (banned groups, films only, a minimum resolution, types that need a group).
  `prefers_1080` (or `prefers_1080_series`, for series only): it takes a copy below 1080 only while it has no 1080p,
  so the duplicate check still compares the two.
  `bans_adult` makes Uploadrr refuse adult content there.
  The `english` family reads three more: `accepts_nordic` (Nordic audio or subtitles count as English),
  `english_subtitles` (`or_audio`: English audio or English subtitles; `required`: English subtitles on anything not
  in English; `advisory`: neither blocks, it only warns) and `original_audio` (`required` without English audio,
  `advisory` or `none`).
- `naming`: whose name the upload carries on the tracker (`style`: eMuwarez's or the one Uploadrr makes) and how
  Uploadrr writes its own: `format` (`standard`, or `latino`: no AKA and [SUBS] / [CAST] before the group, or
  `english`: the order and the language tag of the English-speaking trackers' guides, uploadrr's
  src/utils/english_names.py) and `replace` (whole words it spells differently: `{"DUAL": "Dual-Audio"}`). Both are for `style` `uploadrr` only.
  With `english`, `dub` says which language tags it uses (`english`: Dual-Audio and Dubbed; `multi`: and Multi; `matrix`:
  and MULTi with the other language's name) and `language` true writes the language in capitals when none is English.
- `image_hosts`: the screenshot hosts it accepts; empty, any.
- `upload`: fixed values of its torrents: `torrent_comment` (left out, eMuwarr's), and what its description can't have
  or must: `logo` false (no title logo), `episode_screens` false (a pack's screenshots only from its first episode,
  whatever the user's setting) and `thumbnail_width` (pixels; left out, the one in Uploadrr's config).
- `categories`, `types`, `resolutions`, `defaults`, `search`: its UNIT3D ids, read from its upload form.
- `type_by_codec`: for a tracker with one type per video codec, `{"encode": {"avc": 15, "hevc": 10, "*": 16}}`: the
  id of that type by codec (lowercase, no dots or hyphens), `*` (always there) being any other codec; `*` can be 0:
  nothing is uploaded with another codec.

Anything a file leaves out is the family's default, so a plain Spanish-speaking UNIT3D is `tracker`, `site` and its
ids. A key this module doesn't know is an error, not something to skip: a typo in `baned_groups` must not upload a
banned release.

Stdlib only and nothing from the app: `uploadrr/src/utils/tracker_definition.py` is a byte-identical copy
(tests/test_tracker_definition.py), written for Python 3.9. Change both together.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

VERSION = 2
PLATFORMS = ("unit3d",)
LANGUAGE_RULES = ("emu", "spanish", "english", "latin")
ENGLISH_SUBTITLES = ("or_audio", "required", "advisory")
ORIGINAL_AUDIO = ("required", "advisory", "none")
STATUSES = ("open", "closed")
NAMING_STYLES = ("emu", "uploadrr")
NAMING_FORMATS = ("standard", "latino", "english")
NAMING_DUBS = ("english", "multi", "matrix")
ANY_CODEC = "*"
ID_SECTIONS = ("categories", "types", "resolutions")
LAST = 1000  # `site.order` of a file that doesn't say
# The app's own settings and state namespaces (`tmdb.api_key`, `qbit.host`, `seeding.vigilancia`…). A tracker's id
# prefixes its settings and state (`<id>.api_key`, `<id>.perfil`), so one of these as an id would read and overwrite
# another service's key (tests/test_tracker_definition.py keeps it complete).
RESERVED_IDS = frozenset({"ai", "biblioteca", "carpetas", "copias", "dashboard", "estadisticas", "imghost", "library",
                          "mantenimiento", "mcp", "notify", "qbit", "remux", "requests", "scheduler", "seeding",
                          "series", "subida", "tmdb", "trackers", "ui", "upload", "uploadrr", "uploads",
                          "widget"})

_SITE_ID = re.compile(r"[a-z][a-z0-9]{1,15}")
_UPLOADRR_NAME = re.compile(r"[A-Z][A-Z0-9]{1,15}")
# An origin and nothing else: no path, port, credentials or query to send the key along with.
_ORIGIN = re.compile(r"https://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")
# A host as `site.old_domains` has it: what an origin has after `https://`.
_HOST = re.compile(_ORIGIN.pattern[len("https://"):])
# A word `naming.replace` can find whole: it starts and ends with a letter or a digit.
_WORD = re.compile(r"[A-Za-z0-9]+(?:[-.][A-Za-z0-9]+)*")
_ENTRY_KEYS = frozenset({"id", "label", "note", "tokens"})
_REQUIRED = object()


class DefinitionError(ValueError):
    """The file can't be used; the message says which file, which key and why."""


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DefinitionError(f"{where} must be a non-empty text")
    return value


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise DefinitionError(f"{where} must be true or false")
    return value


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_id(value: Any) -> bool:
    return _is_int(value) and value > 0


def _count(value: Any, where: str) -> int:
    if not _is_int(value) or value < 0:
        raise DefinitionError(f"{where} must be a whole number, 0 or more")
    return value


def _texts(value: Any, where: str) -> Tuple[str, ...]:
    """A list of texts with none repeated, whatever the case: `YIFY` and `yify` are one release group."""
    if not isinstance(value, list):
        raise DefinitionError(f"{where} must be a list")
    seen = set()
    for i, entry in enumerate(value):
        key = _text(entry, f"{where}[{i}]").casefold()
        if key in seen:
            raise DefinitionError(f"{where} repeats {entry!r}")
        seen.add(key)
    return tuple(value)


def _site_id(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _SITE_ID.fullmatch(value):
        raise DefinitionError(f"{where} must be 2 to 16 lowercase letters or digits, starting with a letter, "
                              f"not {value!r}")
    if value in RESERVED_IDS:
        raise DefinitionError(f"{where} can't be {value!r}: the app's own settings start with it")
    return value


def _matching(pattern: "re.Pattern[str]", what: str, show: bool = True) -> Callable[[Any, str], str]:
    """`show` False keeps the refused value out of the message: an address can carry a user and a password, and the
    message is logged."""
    def check(value: Any, where: str) -> str:
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise DefinitionError(f"{where} must be {what}" + (f", not {value!r}" if show else ""))
        return value
    return check


def _one_of(options: Tuple[str, ...]) -> Callable[[Any, str], str]:
    def check(value: Any, where: str) -> str:
        if value not in options:
            raise DefinitionError(f"{where} must be one of {', '.join(options)}, not {value!r}")
        return value
    return check


def _object(value: Any, where: str, fields: Dict[str, Tuple[Callable[[Any, str], Any], Any]]) -> Dict[str, Any]:
    """`value` with every key of `fields` checked and the missing ones at their default."""
    if not isinstance(value, dict):
        raise DefinitionError(f"{where} must be an object")
    unknown = sorted(set(value) - set(fields))
    if unknown:
        raise DefinitionError(f"{where} has a key this version doesn't know: {', '.join(unknown)}")
    out = {}
    for key, (check, default) in fields.items():
        if key in value:
            out[key] = check(value[key], f"{where}.{key}")
        elif default is _REQUIRED:
            raise DefinitionError(f"{where}.{key} is missing")
        else:
            out[key] = copy.deepcopy(default)  # never one object shared by every file that leaves the key out
    return out


def _capacity(value: Any, where: str) -> int:
    if not _is_int(value) or not 1 <= value <= 1000:
        raise DefinitionError(f"{where} must be an integer from 1 to 1000")
    return value


def _group_types(value: Any, where: str) -> Dict[str, Tuple[str, ...]]:
    if not isinstance(value, dict):
        raise DefinitionError(f"{where} must be an object")
    result = {}
    for group in _texts(list(value), where):
        if group != group.strip():
            raise DefinitionError(f"{where} group names cannot have surrounding whitespace")
        result[group] = _texts(value[group], f"{where}.{group}")
        if not result[group]:
            raise DefinitionError(f"{where}.{group} needs at least one type")
    return result


def _same_site(one: str, other: str) -> bool:
    """Whether a torrent of one host would pass for one of the other: the same, or a part of it."""
    return one == other or one.endswith("." + other) or other.endswith("." + one)


def _hosts(site: Dict[str, Any]) -> List[str]:
    """Without `www.`, as the app compares them with a torrent's."""
    host = site["url"][len("https://"):]
    return [host[len("www."):] if host.startswith("www.") else host, *site["old_domains"]]


def _old_domains(value: Any, where: str) -> Tuple[str, ...]:
    hosts = _texts(value, where)
    for host in hosts:
        if not _HOST.fullmatch(host) or host.startswith("www."):
            raise DefinitionError(f"{where} must be hosts in lowercase, with no https://, www. or path")
    return hosts


_SITE = {
    "id": (_site_id, _REQUIRED),
    "name": (_text, _REQUIRED),
    "url": (_matching(_ORIGIN, "an https origin with no path or trailing slash", show=False), _REQUIRED),
    "platform": (_one_of(PLATFORMS), _REQUIRED),
    "order": (_count, LAST),
    "ids_checked": (_flag, False),  # fail closed: a file must say its ids were checked before anything goes there
    "requests_api": (_flag, True),
    "status": (_one_of(STATUSES), "open"),
    "old_domains": (_old_domains, ()),
}
_RULES = {
    "requests_per_minute": (_capacity, None),
    "group_only_types": (_group_types, {}),
    "language": (_one_of(LANGUAGE_RULES), "spanish"),
    "accepts_catalan": (_flag, False),
    "latino_category": (_flag, False),
    "accepts_vose": (_flag, True),
    "accepts_nordic": (_flag, False),
    "english_subtitles": (_one_of(ENGLISH_SUBTITLES), "or_audio"),
    "original_audio": (_one_of(ORIGINAL_AUDIO), "advisory"),
    "prefers_1080": (_flag, False),
    "prefers_1080_series": (_flag, False),
    "movies_only": (_flag, False),
    "min_resolution": (_count, 0),
    "banned_groups": (_texts, ()),
    "group_required_types": (_texts, ()),
    "bans_adult": (_flag, False),
    "notes": (_text, ""),
}


def _words(value: Any, where: str) -> Dict[str, str]:
    """Whole words and what replaces each. A key with a space, or one that starts or ends with a sign (`DD+`), could
    never be found as a whole word, or would be found inside another."""
    if not isinstance(value, dict):
        raise DefinitionError(f"{where} must be an object")
    for word in value:
        if not isinstance(word, str) or not _WORD.fullmatch(word):
            raise DefinitionError(f"{where} has the key {word!r}: one word of letters and digits (a hyphen or a dot "
                                  "only inside it)")
    return {word: _text(replacement, f"{where}.{word}") for word, replacement in value.items()}


_NAMING = {
    "style": (_one_of(NAMING_STYLES), "emu"),
    "format": (_one_of(NAMING_FORMATS), "standard"),
    "dub": (_one_of(NAMING_DUBS), "english"),
    "language": (_flag, False),
    "replace": (_words, {}),
}
_UPLOAD = {
    "torrent_comment": (_text, ""),
    "logo": (_flag, True),
    "episode_screens": (_flag, True),
    "thumbnail_width": (_count, 0),
}


def token_key(token: str) -> str:
    """A token as it is looked up: Uploadrr ignores case and hyphens, so `web-dl`, `WEBDL` and `webdl` are one."""
    return token.casefold().replace("-", "")


def _ids(value: Any, where: str) -> List[Dict[str, Any]]:
    """One id section: every entry an id of its own (the app labels a request by it) and its tokens, and no token
    on two entries, however it is written (Uploadrr sends the id of the token it gets), nor written twice the same
    way on one (Uploadrr refuses the table)."""
    if not isinstance(value, list):
        raise DefinitionError(f"{where} must be a list")
    ids: List[int] = []
    owner: Dict[str, int] = {}
    written: Set[str] = set()
    for i, entry in enumerate(value):
        here = f"{where}[{i}]"
        if not isinstance(entry, dict) or not _is_id(entry.get("id")):
            raise DefinitionError(f"{here} needs a whole-number id, 1 or more")
        unknown = sorted(set(entry) - _ENTRY_KEYS)
        if unknown:
            raise DefinitionError(f"{here} has a key this version doesn't know: {', '.join(unknown)}")
        if entry["id"] in ids:
            raise DefinitionError(f"{here} repeats the id {entry['id']}")
        ids.append(entry["id"])
        for key in ("label", "note"):
            if key in entry:
                _text(entry[key], f"{here}.{key}")
        if not isinstance(entry.get("tokens"), list):
            raise DefinitionError(f"{here}.tokens must be a list")
        for token in entry["tokens"]:
            if owner.setdefault(token_key(_text(token, f"{here}.tokens")), i) != i:
                raise DefinitionError(f"{where} has a token on two entries: {token}")
            if token in written:
                raise DefinitionError(f"{here}.tokens has a token twice: {token}")
            written.add(token)
    return value


def _id_groups(groups: Any, where: str) -> None:
    if not isinstance(groups, list) or not all(isinstance(g, list) and all(_is_id(i) for i in g) for g in groups):
        raise DefinitionError(f"{where} must be lists of ids")


def _defaults(value: Any, where: str) -> Dict[str, int]:
    if not isinstance(value, dict) or set(value) != set(ID_SECTIONS):
        raise DefinitionError(f"{where} needs an id for each of {', '.join(ID_SECTIONS)}, and nothing else")
    for section in ID_SECTIONS:
        _count(value[section], f"{where}.{section}")
    return value


def _type_by_codec(value: Any, where: str) -> Dict[str, Dict[str, int]]:
    if not isinstance(value, dict) or not all(isinstance(codecs, dict) and codecs for codecs in value.values()):
        raise DefinitionError(f"{where} must be an object of type: {{codec: id}}")
    owner: Dict[str, str] = {}
    for type_token, codecs in value.items():
        # Uploadrr looks the type up ignoring case and hyphens: `web-dl` and `WEBDL` would be one, and one would win.
        if owner.setdefault(token_key(_text(type_token, where)), type_token) != type_token:
            raise DefinitionError(f"{where} has one type twice: {owner[token_key(type_token)]} and {type_token}")
        if ANY_CODEC not in codecs:  # without it a codec the file doesn't list would go to another codec's type
            raise DefinitionError(f"{where}.{type_token} needs a {ANY_CODEC!r} entry: the id of any other codec")
        for codec, type_id in codecs.items():
            if not (_is_id(type_id) or (codec == ANY_CODEC and type_id == 0 and _is_int(type_id))):
                raise DefinitionError(f"{where}.{type_token}.{codec} must be a type id"
                                      + (" (or 0: none)" if codec == ANY_CODEC else ""))
            if codec != ANY_CODEC and not re.fullmatch(r"[a-z0-9]+", codec):
                raise DefinitionError(f"{where}.{type_token} has the codec {codec!r}: lowercase letters and digits, "
                                      f"with no dots or hyphens (h264), or {ANY_CODEC}")
    return value


def _search(value: Any, where: str) -> Dict[str, Any]:
    if (not isinstance(value, dict) or set(value) != {"resolution_groups", "category_groups"}
            or not isinstance(value["category_groups"], dict)):
        raise DefinitionError(f"{where} needs resolution_groups and category_groups, and nothing else")
    _id_groups(value.get("resolution_groups"), f"{where}.resolution_groups")
    _id_groups(list(value["category_groups"].values()), f"{where}.category_groups")
    return value


def _name_fields(value: Any, where: str) -> Tuple[str, ...]:
    fields = _texts(value, where)
    check = _one_of(("year", "resolution", "season"))
    for field in fields:
        check(field, where)
    return fields


_VALIDATION = {
    "name_fields": (_name_fields, ()),
    "min_screens": (_count, 0),
    "max_screens": (_count, 0),
    "movie_trailer": (_flag, False),
    "english_description": (_flag, False),
    "synopsis": (_flag, False),
}


def _validation(value: Any, where: str) -> Dict[str, Any]:
    rules = _object(value, where, _VALIDATION)
    if rules["max_screens"] and rules["max_screens"] < rules["min_screens"]:
        raise DefinitionError(f"{where}.max_screens must be at least min_screens or 0")
    return rules


_FILE = {
    "version": (lambda value, where: value, _REQUIRED),
    "tracker": (_matching(_UPLOADRR_NAME, "2 to 16 capital letters or digits, starting with a letter"), _REQUIRED),
    "description": (_text, ""),
    "site": (lambda value, where: _object(value, where, _SITE), _REQUIRED),
    "rules": (lambda value, where: _object(value, where, _RULES), _object({}, "rules", _RULES)),
    "naming": (lambda value, where: _object(value, where, _NAMING), _object({}, "naming", _NAMING)),
    "validation": (_validation, _validation({}, "validation")),
    "image_hosts": (_texts, ()),
    "upload": (lambda value, where: _object(value, where, _UPLOAD), _object({}, "upload", _UPLOAD)),
    "type_by_codec": (_type_by_codec, {}),
    "categories": (_ids, _REQUIRED),
    "types": (_ids, _REQUIRED),
    "resolutions": (_ids, _REQUIRED),
    "defaults": (_defaults, _REQUIRED),
    "search": (_search, _REQUIRED),
}


def validate(raw: Any) -> Dict[str, Any]:
    """`raw` (a file's parsed JSON) checked whole, with its defaults filled in. DefinitionError says what is wrong."""
    if isinstance(raw, dict) and raw.get("version") != VERSION:
        raise DefinitionError(f"version {raw.get('version')!r}: this eMuwarr reads version {VERSION}")
    definition = _object(raw, "the file", _FILE)
    for section in ID_SECTIONS:
        # What goes out for a token the table doesn't have: one of its ids, or 0 (none: nothing is uploaded with it).
        default = definition["defaults"][section]
        if default and default not in {entry["id"] for entry in definition[section]}:
            raise DefinitionError(f"defaults.{section} is {default}, an id its {section} don't have (0: none)")
    # The app compares these with the type it sends as `-t`, as written: lowercase and with no hyphens.
    type_tokens = {token for entry in definition["types"] for token in entry["tokens"]}
    rules = definition["rules"]
    banned = {group.casefold() for group in rules["banned_groups"]}
    checks = {"group_required_types": rules["group_required_types"]}
    for group, types in rules["group_only_types"].items():
        if group.casefold() in banned:
            raise DefinitionError(f"rules.group_only_types repeats {group} from banned_groups")
        checks[f"group_only_types.{group}"] = types
    for key, types in checks.items():
        unknown = [t for t in types if t not in type_tokens or t != token_key(t)]
        if unknown:
            raise DefinitionError(f"rules.{key} names a type its table doesn't have, or not the way the app "
                                  f"writes it (lowercase, no hyphens): {', '.join(unknown)}")
    type_keys = {token_key(token) for token in type_tokens}
    type_ids = {entry["id"] for entry in definition["types"]}
    for type_token, codecs in definition["type_by_codec"].items():
        if token_key(type_token) not in type_keys:
            raise DefinitionError(f"type_by_codec names a type its table doesn't have: {type_token}")
        strangers = sorted(str(i) for i in set(codecs.values()) - type_ids - {0})
        if strangers:
            raise DefinitionError(f"type_by_codec.{type_token} uses an id its types don't have: {', '.join(strangers)}")
    # A duplicate search with an id the tracker doesn't have would look in the wrong place, or nowhere.
    search = definition["search"]
    for key, section, groups in (("resolution_groups", "resolutions", search["resolution_groups"]),
                                 ("category_groups", "categories", list(search["category_groups"].values()))):
        known = {entry["id"] for entry in definition[section]}
        strangers = sorted({i for group in groups for i in group} - known)
        if strangers:
            raise DefinitionError(f"search.{key} uses an id its {section} don't have: "
                                  f"{', '.join(str(i) for i in strangers)}")
    naming = definition["naming"]
    if naming["style"] != "uploadrr" and (naming["format"] != NAMING_FORMATS[0] or naming["replace"]):
        raise DefinitionError("naming.format and naming.replace are for the name Uploadrr makes: with the style "
                              f"{naming['style']!r} they would never be used")
    if naming["format"] != "english" and (naming["dub"] != NAMING_DUBS[0] or naming["language"]):
        raise DefinitionError("naming.dub and naming.language are for the format 'english'")
    return definition


def load(path: Path, raw: Optional[Dict[str, bytes]] = None) -> Dict[str, Any]:
    """The definition in `path`, validated. Its `tracker` must be the file's name: Uploadrr finds it by that. With
    `raw`, the file's bytes, the ones that were validated, are left in it under the file's name."""
    path = Path(path)
    try:
        data = path.read_bytes()
        definition = validate(json.loads(data.decode("utf-8")))
    except (OSError, ValueError) as exc:  # DefinitionError, a broken JSON and bytes that aren't UTF-8 are ValueErrors
        raise DefinitionError(f"Tracker file {path}: {exc}") from exc
    if definition["tracker"] != path.stem:
        raise DefinitionError(f"Tracker file {path}: its tracker is {definition['tracker']!r}, not the file's name")
    if raw is not None:
        raw[path.name] = data
    return definition


def load_all(directory: Path, raw: Optional[Dict[str, bytes]] = None) -> List[Dict[str, Any]]:
    """Every tracker of `directory`, in the order they are listed everywhere (`site.order`, then the id). Two files
    can't share an id: it is what tells their rows and their settings apart. `raw` as in `load`."""
    try:  # iterdir, not glob: a folder that can't be listed is an error, not a folder with no files
        paths = sorted(path for path in Path(directory).iterdir() if path.name.endswith(".json"))
    except FileNotFoundError:
        paths = []  # no folder, no files
    except OSError as exc:
        raise DefinitionError(f"Tracker files in {directory}: {exc}") from exc
    definitions = sorted((load(path, raw) for path in paths), key=lambda d: (d["site"]["order"], d["site"]["id"]))
    ids = [d["site"]["id"] for d in definitions]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise DefinitionError(f"Tracker files in {directory}: two of them have the id {', '.join(repeated)}")
    # A host of two trackers would give one the torrents of the other.
    hosts = [(host, d["site"]["id"]) for d in definitions for host in _hosts(d["site"])]
    for i, (host, owner) in enumerate(hosts):
        for other, its_owner in hosts[i + 1:]:
            if owner != its_owner and _same_site(host, other):
                raise DefinitionError(f"Tracker files in {directory}: {owner} and {its_owner} share a host in "
                                      "site.url or site.old_domains")
    return definitions


__all__ = ["VERSION", "PLATFORMS", "LANGUAGE_RULES", "ENGLISH_SUBTITLES", "ORIGINAL_AUDIO", "STATUSES", "NAMING_STYLES",
           "NAMING_FORMATS", "NAMING_DUBS", "ANY_CODEC", "ID_SECTIONS", "RESERVED_IDS", "DefinitionError", "token_key", "validate",
           "load", "load_all"]
