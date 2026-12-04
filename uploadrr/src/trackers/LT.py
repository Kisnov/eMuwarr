import re
from typing import Any, Dict

from src.trackers.unit3d_tabla import Unit3dConTabla

_COMMENTARY = ("comment", "comentario", "director", "review")
_LATINO_WORDS = {"latino", "latin", "latam", "latinoamericano"}
# Spanish as MediaInfo writes it: the bare language, or a regional variant.
_LATINO_REGIONS = ("419", "mx", "ar", "co", "cl", "pe", "ve", "uy", "ec", "bo", "py", "cr", "pa", "do", "gt", "hn",
                   "ni", "sv", "pr", "cu", "us")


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


class LT(Unit3dConTabla):
    """Lat-Team. Ids from data/trackers/LT.json. Its name is Uploadrr's, with [SUBS] or [CAST] before the group tag."""

    tracker = "LT"
    source_flag = 'Lat-Team "Poder Latino"'
    domain = "https://lat-team.com"
    comentario_torrent = "Torrent descargado de Lat-Team."
    allowed_imghosts = []
    banned_groups = [""]  # EVO, BTM and ZAX are refused by the app (services/trackers.py), which knows the group

    def language_tag(self, meta: Dict[str, Any]) -> str:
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

    def edit_name(self, meta: Dict[str, Any]) -> str:
        name = meta["name"]
        aka = meta.get("aka", "")
        if aka:
            name = name.replace(aka, "").replace("  ", " ")
        tag = "" if meta.get("no_tag") else meta.get("tag", "")
        name = name.strip()
        suffix = tag if tag and name.endswith(tag) else ""
        base = name[:-len(suffix)] if suffix else name
        # Cut the title end, never the [SUBS]/[CAST] mark or the group tag.
        suffix = self.language_tag(meta) + suffix
        return base[:255 - len(suffix)].rstrip() + suffix
