"""The one class of every tracker eMuwarr uploads to: a UNIT3D whose ids, name rules and fixed values come from its
tracker file, `data/trackers/<TRACKER>.json` (src/utils/tracker_definition.py says what it holds). No tracker has code
of its own: `class_for("OE")` builds its class from the file, and `load_trackers` asks for it by the `-tk` name.
"""
import re
from pathlib import Path
from typing import Any, Dict, Tuple, Union

from src.trackers.UNIT3D import COMENTARIO_TORRENT, Unit3d
from src.utils import eventos, limitador, tracker_definition
from rich.markup import escape

from src.utils.console import console
from src.utils.english_names import english_name, media_tracks

DIRECTORY = Path(__file__).resolve().parents[2] / "data" / "trackers"

_COMMENTARY = ("comment", "comentario", "director", "review")
_LATINO_WORDS = {"latino", "latin", "latam", "latinoamericano"}
# Spanish as MediaInfo writes it: the bare language, or a regional variant.
_LATINO_REGIONS = ("419", "mx", "ar", "co", "cl", "pe", "ve", "uy", "ec", "bo", "py", "cr", "pa", "do", "gt", "hn",
                   "ni", "sv", "pr", "cu", "us")
_ADULT_KEYWORDS = ("porn", "hentai", "erotic", "animation", "sex")


def definition_path(tracker: str) -> Path:
    return DIRECTORY / f"{tracker}.json"


def read_from(directory: Any) -> None:
    """Take every tracker's file from `directory` and nowhere else (`--tracker-files`: the copy eMuwarr makes, for each
    run, of the files it read when it started), instead of this checkout's `data/trackers`. A tracker without a file
    there is not loaded: nothing is looked up in the checkout's folder."""
    global DIRECTORY
    DIRECTORY = Path(directory).resolve()
    _CLASSES.clear()
    limitador.CAPACIDAD.clear()


def _is_spanish(track: Dict[str, Any]) -> bool:
    lang = str(track.get("Language", "")).lower()
    title = str(track.get("Title", "")).lower()
    return (lang.split("-")[0] in ("es", "spa") or lang in ("spanish", "castilian")
            or str(track.get("Language_String2", "")).lower() == "spanish" or "spanish" in title
            or "latino" in title or "castellano" in title)


def _is_latino(track: Dict[str, Any]) -> bool:
    lang = str(track.get("Language", "")).lower()
    title = str(track.get("Title", "")).lower()
    region = lang.split("-", 1)[1] if "-" in lang else ""
    # Spanish first: an English track tagged en-US is not a Latino dub.
    return _is_spanish(track) and (bool(_LATINO_WORDS.intersection(re.findall(r"[a-z]+", title)))
                                   or region in _LATINO_REGIONS)


def _is_castilian(track: Dict[str, Any]) -> bool:
    return _is_spanish(track) and not _is_latino(track)


def _spanish_original(meta: Dict[str, Any]) -> bool:
    # TMDb's ISO code first: `original_language` may be IMDb's language name ("Spanish").
    original = str(meta.get("tmdb_original_language") or meta.get("original_language") or "").lower()
    return original in ("es", "spa", "spanish")


def spanish_mark(meta: Dict[str, Any]) -> str:
    """" [SUBS]" when Spanish is only subtitles, " [CAST]" when the dub is Castilian, "" for a Latino dub, a
    Spanish original or no Spanish at all (Lat-Team's «Titulo Torrent» wiki)."""
    if _spanish_original(meta):
        return ""
    tracks = media_tracks(meta)
    audio = [t for t in tracks if str(t.get("StreamKind_String", t.get("@type", ""))).lower() == "audio"
             and not any(w in str(t.get("Title", "")).lower() for w in _COMMENTARY)]
    text = [t for t in tracks if str(t.get("StreamKind_String", t.get("@type", ""))).lower() in ("text", "subtitle")]
    if any(_is_latino(t) for t in audio):
        return ""
    if any(_is_castilian(t) for t in audio):
        return " [CAST]"
    if any(_is_spanish(t) for t in text):
        return " [SUBS]"
    return ""


def _codec(meta: Dict[str, Any]) -> str:
    """The video codec as `type_by_codec` writes it: lowercase, no dots or hyphens (H.264 -> h264)."""
    return str(meta.get("video_codec") or "").lower().replace(".", "").replace("-", "")


# What `warn_about_name` says is missing: the key in the event, and its words in the console.
_NAME_FIELDS = {"año": "año", "resolucion": "resolución", "temporada": "temporada (S01)", "capitulo": "capítulo (S01E01)"}


def _with_spaces(text: str) -> str:
    return re.sub(r"[\s._-]+", " ", text).strip()


def _has_release_year(name: str, meta: Dict[str, Any], year: str) -> bool:
    name = _with_spaces(name)
    titles = [_with_spaces(meta.get(key) or "") for key in ("title", "original_title")]
    for title in sorted(filter(None, titles), key=len, reverse=True):
        prefix = re.match(rf"{re.escape(title)}(?!\w)", name, re.IGNORECASE)
        if prefix:
            rest = name[prefix.end():]
            for other in titles:
                if other and other != title:
                    rest = re.sub(rf"^\s+AKA\s+{re.escape(other)}(?!\w)", "", rest, flags=re.IGNORECASE)
            return bool(re.search(rf"\b{year}\b", rest, re.ASCII))
    # Without a known title, a leading number may be the title itself.
    return bool(re.match(rf".+\b{year}\b", name, re.ASCII))


class Unit3dConTabla(Unit3d):
    """A tracker read from its file. The file is read when the class is made: without it, or with a mistake in it,
    there is no class and `load_trackers` doesn't load the tracker (never an upload with an invented "0"). An id
    the table doesn't have is the one in `defaults`: `checks.pre_upload_checks` neither uploads nor searches
    duplicates with a type 0.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "tracker" not in cls.__dict__:  # a subclass of a tracker's class is that same tracker, as it stands
            return
        definition = tracker_definition.load(definition_path(cls.tracker))
        cls.definition = definition
        limitador.CAPACIDAD[cls.tracker] = definition["rules"]["requests_per_minute"] or limitador.DEFAULT_CAPACITY
        cls.site_name = definition["site"]["name"]
        cls.domain = definition["site"]["url"]
        cls.comentario_torrent = definition["upload"]["torrent_comment"] or COMENTARIO_TORRENT
        cls.allowed_imghosts = list(definition["image_hosts"])
        cls.banned_groups = [""]  # the app refuses a tracker's banned groups before it launches: it knows the group
        cls.defaults = {section: str(value) for section, value in definition["defaults"].items()}
        cls.category_ids = cls._ids_by_token("categories", str.upper)
        cls.resolution_ids = cls._ids_by_token("resolutions", str.lower)
        cls.type_ids = cls._ids_by_token("types", cls._type_token)
        cls.type_by_codec = {cls._type_token(token): {codec: str(i) for codec, i in codecs.items()}
                             for token, codecs in definition["type_by_codec"].items()}
        search = definition["search"]
        cls.resolution_groups = [[str(i) for i in group] for group in search["resolution_groups"]]
        cls.category_groups = {c.upper(): [str(i) for i in g] for c, g in search["category_groups"].items()}
        # One pass over the name, so a replacement is never replaced again by the next word.
        words = definition["naming"]["replace"]
        cls._replace = (re.compile(r"\b(?:" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
                                   + r")\b") if words else None)

    @staticmethod
    def _type_token(token: str) -> str:
        return token.upper().replace("-", "")

    @classmethod
    def _ids_by_token(cls, section: str, key) -> Dict[str, str]:
        """Token as it comes in meta (normalised with `key`) -> id as text, the way the form sends it."""
        return {key(t): str(e["id"]) for e in cls.definition[section] for t in e["tokens"]}

    async def get_cat_id(self, meta: Dict[str, Any]) -> str:
        """The one of `--variante` (token `<CATEGORY>_<VARIANT>`, e.g. MOVIE_ANIME) when the table has it; otherwise the
        plain one: eMuwarez has no anime categories and its anime goes to films or series."""
        variant = meta.get("variante")
        if variant:
            cat_id = self.category_ids.get(f"{meta['category']}_{variant.upper()}")
            if cat_id:
                return cat_id
        return self.category_ids.get(meta["category"], self.defaults["categories"])

    async def get_res_id(self, meta: Dict[str, Any]) -> str:
        return self.resolution_ids.get(meta["resolution"], self.defaults["resolutions"])

    async def get_type_id(self, meta: Dict[str, Any]) -> str:
        """The id of the type's token; where the tracker has one type per video codec (`type_by_codec`, OnlyEncodes+'s
        encodes), the one of this codec, or its `*` for any other: never another codec's type. A `*` of 0 is "none":
        `checks.pre_upload_checks` doesn't upload with it."""
        kind = self._type_token(meta["type"])
        by_codec = self.type_by_codec.get(kind)
        if by_codec:
            return by_codec.get(_codec(meta)) or by_codec[tracker_definition.ANY_CODEC]
        return self.type_ids.get(kind, self.defaults["types"])

    async def upload(self, meta: Dict[str, Any]) -> Union[bool, str]:
        # Interactive edits can replace the metadata after pre_upload_checks.
        banned, _ = await self.banned_content(meta)
        if banned:
            return "Banned content"
        if await self.get_type_id(meta) == "0":
            return f"Unknown type: {meta.get('type') or '?'}"
        return await super().upload(meta)

    async def banned_content(self, meta: Dict[str, Any]) -> Tuple[bool, bool]:
        """With `rules.bans_adult` (ReelFliX): porn and erotica are refused outright, and anything flagged as adult
        gets a warning."""
        rules = self.definition["rules"]
        group = "" if meta.get("no_tag") else (meta.get("tag") or "").strip().removeprefix("-")
        for name, allowed in rules["group_only_types"].items():
            if group.casefold() == name.casefold() and self._type_token(meta.get("type") or "") not in {
                self._type_token(token) for token in allowed
            }:
                console.print(f"[bold red]{escape(self.site_name)} only accepts {escape(name)} for {escape(', '.join(allowed))}.")
                return True, False
        if not rules["bans_adult"]:
            return False, False
        adult = meta.get("adult", False)
        keywords = [k.strip() for k in str(meta.get("keywords", "")).lower().split(",")]
        porn = "XXX" in str(meta.get("uuid", "")) or any(k in keywords for k in _ADULT_KEYWORDS)
        if meta.get("xxx") or (porn and adult):
            console.print(f"[bold red]{escape(self.site_name)} strictly prohibits Porn/Hentai.")
            return True, True
        if adult:
            console.print(f"[bold red]Flagged as adult content. {escape(self.site_name)} bans all porn/erotica.")
            return True, False
        return False, False

    def edit_name(self, meta: Dict[str, Any]) -> str:
        """Uploadrr's name the way the tracker writes it (`naming` in its file); the app's `-mt` goes before this."""
        naming = self.definition["naming"]
        if naming["format"] == "latino":
            name = self._latino_name(meta)
        else:
            english = english_name(meta, naming) if naming["format"] == "english" else ""
            name = self._shorten(english, meta) if english else self._standard_name(meta)
        if self._replace:
            name = self._replace.sub(lambda found: naming["replace"][found.group()], name)
        return name[:255]

    def warn_about_name(self, meta: Dict[str, Any], name: str) -> None:
        fields = self.definition["validation"]["name_fields"]
        if not fields:
            return

        # Match the advisory checks in the app's trackerValidation.ts.
        name = _with_spaces(name)
        year = r"(?:18|19|20)\d{2}"
        season = r"S\d{2,}"
        episode = r"E\d{2,}"
        flags = re.IGNORECASE | re.ASCII
        missing = []
        if "year" in fields and not _has_release_year(name, meta, year):
            missing.append("año")
        if "resolution" in fields and not re.search(
            rf"\b\d{{3,4}}[pi]\b|\b(?:{year}\)?|{season}(?:{episode})*)\s+Other\b", name, flags
        ):
            missing.append("resolucion")
        if "season" in fields and meta.get("category") == "TV":
            if meta.get("tv_pack"):
                if not re.search(rf"\b{season}\b", name, flags):
                    missing.append("temporada")
            elif not re.search(rf"\b{season}(?:{episode})+\b", name, flags):
                missing.append("capitulo")
        if missing:
            fields_text = ", ".join(_NAME_FIELDS[field] for field in missing)
            console.print(
                f"[yellow]{escape(self.site_name)}: no se reconocen estos campos en el nombre final: {fields_text}."
            )
            eventos.emitir("aviso", codigo="nombre_incompleto", datos={"faltan": missing})

    @staticmethod
    def _standard_name(meta: Dict[str, Any]) -> str:
        built_name = meta["name"]
        title = meta.get("title", "")
        aka = meta.get("aka", "")
        og_title = meta.get("original_title", "")

        # A Spanish original goes by its original title: it takes the place of "Title AKA Aka", or of the title alone
        # when the name has no AKA (none known, or `--no-aka`).
        if _spanish_original(meta) and title and og_title:
            if aka and aka in built_name:
                emu_name = built_name.replace(title, "").replace(aka, og_title).strip()
            else:
                emu_name = built_name.replace(title, og_title, 1).strip()
        else:
            emu_name = built_name

        return Unit3dConTabla._shorten(emu_name, meta)

    @staticmethod
    def _shorten(emu_name: str, meta: Dict[str, Any]) -> str:
        aka = meta.get("aka", "")
        # Over 255: the AKA goes, then the resolution, then the type, until it fits; if it still doesn't, it is cut.
        # One pass: a loop would never end on a name that is still too long without the three.
        for extra in (aka, meta.get("resolution", ""), meta.get("type", "")):
            if len(emu_name) <= 255:
                break
            if extra:
                emu_name = emu_name.replace(extra, "")
        return emu_name[:255]

    @staticmethod
    def _latino_name(meta: Dict[str, Any]) -> str:
        """Without the AKA and with [SUBS] or [CAST] before the group tag."""
        name = meta["name"]
        aka = meta.get("aka", "")
        if aka:
            name = name.replace(aka, "").replace("  ", " ")
        tag = "" if meta.get("no_tag") else meta.get("tag", "")
        name = name.strip()
        suffix = tag if tag and name.endswith(tag) else ""
        base = name[:-len(suffix)] if suffix else name
        # Cut the title end, never the [SUBS]/[CAST] mark or the group tag.
        suffix = spanish_mark(meta) + suffix
        return base[:255 - len(suffix)].rstrip() + suffix


_CLASSES: Dict[str, type] = {}


def class_for(tracker: str) -> type:
    """The class of the tracker with that file (`-tk`'s name), made once. DefinitionError without a usable file."""
    if tracker not in _CLASSES:
        _CLASSES[tracker] = type(tracker, (Unit3dConTabla,), {"tracker": tracker, "__doc__": f"{tracker}, from its file."})
    return _CLASSES[tracker]
