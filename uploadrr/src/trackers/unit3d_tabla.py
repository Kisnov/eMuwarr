"""The one class of every tracker eMuwarr uploads to: a UNIT3D whose ids, name rules and fixed values come from its
tracker file, `data/trackers/<TRACKER>.json` (src/utils/tracker_definition.py says what it holds). No tracker has code
of its own: `clase_de("OE")` builds its class from the file, and `load_trackers` asks for it by the `-tk` name.
"""
import re
from pathlib import Path
from typing import Any, Dict, Tuple

from src.trackers.UNIT3D import COMENTARIO_TORRENT, Unit3d
from src.utils import tracker_definition
from src.utils.console import console

CARPETA = Path(__file__).resolve().parents[2] / "data" / "trackers"

_COMMENTARY = ("comment", "comentario", "director", "review")
_LATINO_WORDS = {"latino", "latin", "latam", "latinoamericano"}
# Spanish as MediaInfo writes it: the bare language, or a regional variant.
_LATINO_REGIONS = ("419", "mx", "ar", "co", "cl", "pe", "ve", "uy", "ec", "bo", "py", "cr", "pa", "do", "gt", "hn",
                   "ni", "sv", "pr", "cu", "us")
_ADULT_KEYWORDS = ("porn", "hentai", "erotic", "animation", "sex")


def ruta(tracker: str) -> Path:
    return CARPETA / f"{tracker}.json"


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


def spanish_mark(meta: Dict[str, Any]) -> str:
    """" [SUBS]" when Spanish is only subtitles, " [CAST]" when the dub is Castilian, "" for a Latino dub, a
    Spanish original or no Spanish at all (Lat-Team's «Titulo Torrent» wiki)."""
    # TMDb's ISO code first: `original_language` may be IMDb's language name ("Spanish").
    original = str(meta.get("tmdb_original_language") or meta.get("original_language") or "").lower()
    if original in ("es", "spa", "spanish"):
        return ""
    tracks = (meta.get("mediainfo") or {}).get("media", {}).get("track", [])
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


class Unit3dConTabla(Unit3d):
    """A tracker read from its file. The file is read when the class is made: without it, or with a mistake in it,
    there is no class and `load_trackers` doesn't load the tracker (never an upload with an invented "0"). An id
    the table doesn't have is the one in `defaults`: `checks.pre_upload_checks` neither uploads nor searches
    duplicates with a type 0.
    """

    banned_groups = [""]  # the app refuses a tracker's banned groups before it launches: it knows the group

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "tracker" not in cls.__dict__:  # a subclass of a tracker's class is that same tracker, as it stands
            return
        definicion = tracker_definition.load(ruta(cls.tracker))
        cls.definicion = definicion
        cls.nombre = definicion["site"]["name"]
        cls.domain = definicion["site"]["url"]
        cls.source_flag = definicion["upload"]["source_flag"]
        cls.comentario_torrent = definicion["upload"]["torrent_comment"] or COMENTARIO_TORRENT
        cls.allowed_imghosts = list(definicion["image_hosts"])
        cls.defaults = {seccion: str(valor) for seccion, valor in definicion["defaults"].items()}
        cls.category_ids = cls._ids_por_token("categories", str.upper)
        cls.resolution_ids = cls._ids_por_token("resolutions", str.lower)
        cls.type_ids = cls._ids_por_token("types", cls._token_de_tipo)
        cls.type_by_codec = {cls._token_de_tipo(tipo): {codec: str(i) for codec, i in codecs.items()}
                             for tipo, codecs in definicion["type_by_codec"].items()}
        busqueda = definicion["search"]
        cls.resolution_groups = [[str(i) for i in grupo] for grupo in busqueda["resolution_groups"]]
        cls.category_groups = {c.upper(): [str(i) for i in g] for c, g in busqueda["category_groups"].items()}

    @staticmethod
    def _token_de_tipo(token: str) -> str:
        return token.upper().replace("-", "")

    @classmethod
    def _ids_por_token(cls, seccion: str, clave) -> Dict[str, str]:
        """Token as it comes in meta (normalised with `clave`) -> id as text, the way the form sends it."""
        return {clave(t): str(e["id"]) for e in cls.definicion[seccion] for t in e["tokens"]}

    async def get_cat_id(self, meta: Dict[str, Any]) -> str:
        """The one of `--variante` (token `<CATEGORY>_<VARIANT>`, e.g. MOVIE_ANIME) when the table has it; otherwise the
        plain one: eMuwarez has no anime categories and its anime goes to films or series."""
        variante = meta.get("variante")
        if variante:
            cat_id = self.category_ids.get(f"{meta['category']}_{variante.upper()}")
            if cat_id:
                return cat_id
        return self.category_ids.get(meta["category"], self.defaults["categories"])

    async def get_res_id(self, meta: Dict[str, Any]) -> str:
        return self.resolution_ids.get(meta["resolution"], self.defaults["resolutions"])

    async def get_type_id(self, meta: Dict[str, Any]) -> str:
        """The id of the type's token; where the tracker has one type per video codec (`type_by_codec`, OnlyEncodes+'s
        encodes), the one of this codec, or its `*` for any other: never another codec's type."""
        por_codec = self.type_by_codec.get(meta["type"])
        if por_codec:
            tipo = por_codec.get(_codec(meta)) or por_codec.get(tracker_definition.ANY_CODEC)
            if tipo:
                return tipo
        return self.type_ids.get(meta["type"], self.defaults["types"])

    async def banned_content(self, meta: Dict[str, Any]) -> Tuple[bool, bool]:
        """With `rules.bans_adult` (ReelFliX): porn and erotica are refused outright, and anything flagged as adult
        gets a warning."""
        if not self.definicion["rules"]["bans_adult"]:
            return False, False
        adult = meta.get("adult", False)
        keywords = [k.strip() for k in str(meta.get("keywords", "")).lower().split(",")]
        porn = "XXX" in str(meta.get("uuid", "")) or any(k in keywords for k in _ADULT_KEYWORDS)
        if meta.get("xxx") or (porn and adult):
            console.print(f"[bold red]{self.nombre} strictly prohibits Porn/Hentai.")
            return True, True
        if adult:
            console.print(f"[bold red]Flagged as adult content. {self.nombre} bans all porn/erotica.")
            return True, False
        return False, False

    def edit_name(self, meta: Dict[str, Any]) -> str:
        """Uploadrr's name the way the tracker writes it (`naming` in its file); the app's `-mt` goes before this."""
        if self.definicion["naming"]["format"] == "latino":
            name = self._nombre_latino(meta)
        else:
            name = self._nombre_normal(meta)
        for palabra, otra in self.definicion["naming"]["replace"].items():
            name = re.sub(rf"\b{re.escape(palabra)}\b", lambda _: otra, name)
        return name[:255]

    @staticmethod
    def _nombre_normal(meta: Dict[str, Any]) -> str:
        built_name = meta["name"]
        title = meta.get("title", "")
        aka = meta.get("aka", "")
        og_title = meta.get("original_title", "")

        if meta.get("original_language", "") in ("es", "spa"):
            emu_name = built_name.replace(title, "").replace(aka, og_title).strip()
        else:
            emu_name = built_name

        # Over 255: the AKA goes, then the resolution, then the type, until it fits; if it still doesn't, it is cut.
        # One pass: a loop would never end on a name that is still too long without the three.
        for sobra in (aka, meta.get("resolution", ""), meta.get("type", "")):
            if len(emu_name) <= 255:
                break
            if sobra:
                emu_name = emu_name.replace(sobra, "")
        return emu_name[:255]

    @staticmethod
    def _nombre_latino(meta: Dict[str, Any]) -> str:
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


_CLASES: Dict[str, type] = {}


def clase_de(tracker: str) -> type:
    """The class of the tracker with that file (`-tk`'s name), made once. DefinitionError without a usable file."""
    if tracker not in _CLASES:
        _CLASES[tracker] = type(tracker, (Unit3dConTabla,), {"tracker": tracker, "__doc__": f"{tracker}, from its file."})
    return _CLASES[tracker]
