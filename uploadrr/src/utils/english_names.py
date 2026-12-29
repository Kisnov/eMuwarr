"""The name of an upload the way the English-speaking trackers' guides write it (`naming.format` `english` in a tracker
file, read on 23/12/2026: docs/trackers-ids.md):

    Name AKA Original Year S##E## LANGUAGE Cut Ratio Hybrid REPACK Resolution Edition Region 3D SOURCE TYPE Dub Audio HDR Video

A disc or a remux ends in `HDR Video Dub Audio` instead, as in Uploadrr's own templates.

It differs from Uploadrr's own (src/name.py) in the order, in the audio codec (`DD+`) and, above all, in the language tag:
theirs is about the English dub (`Dual-Audio`, `Dubbed`), not about how many languages there are. Each guide has its own
idea of the rest (`naming.dub`), so the tag is worked out here from the audio tracks.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

import langcodes

from src.name import NameGenerator

_NOT_DIALOGUE = ("comment", "comentario", "director", "review", "score")
_NORDIC = {"sv", "no", "da", "fi", "is"}
# One language written several ways: ISO 639-3 Chinese, TMDb's own `cn` for Cantonese and the two written Norwegians.
_SAME = {**dict.fromkeys(("cmn", "yue", "nan", "hak", "wuu", "cn"), "zh"), "nb": "no", "nn": "no"}
_NO_LANGUAGE = {"", "und", "mis", "mul", "zxx"}


def media_tracks(meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The file's MediaInfo tracks: the ones in meta, or the MediaInfo.json of the run (a video's never get to meta)."""
    info = meta.get("mediainfo")
    if not info and meta.get("base_dir") and meta.get("uuid"):
        try:
            path = Path(meta["base_dir"]) / "tmp" / str(meta["uuid"]) / "MediaInfo.json"
            info = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = None
    media = (info or {}).get("media") or {}
    return [track for track in media.get("track") or [] if isinstance(track, dict)]


def _language(value: Any) -> str:
    """The language alone, two letters if it has them: `es-419`, `spa` and "Spanish" are `es`. "" if there is none."""
    text = str(value or "").strip()
    if text.lower() in _NO_LANGUAGE or re.fullmatch(r"q[a-t][a-z]", text.lower()):  # qaa-qtz: for private use
        return ""
    if text.lower() in _SAME:
        return _SAME[text.lower()]
    try:
        code = langcodes.get(text).language or ""
        if not langcodes.Language.get(code).is_valid():
            code = langcodes.find(text).language or ""
    except (LookupError, ValueError):
        try:
            code = langcodes.find(text).language or ""
        except LookupError:
            return ""
    return "" if code in _NO_LANGUAGE else _SAME.get(code, code)


def _language_name(code: str) -> str:
    return langcodes.Language.get(code).display_name("en")


def _original(meta: Dict[str, Any]) -> str:
    return _language(meta.get("tmdb_original_language") or meta.get("original_language"))


def audio_languages(meta: Dict[str, Any]) -> List[str]:
    """The languages the file is spoken in, in the order of its tracks: no commentaries, no isolated score. None at all
    when a track doesn't say its own: it may be the original, and a tag that guesses is worse than none."""
    found: List[str] = []
    tracks = media_tracks(meta)
    if not tracks:  # a Blu-ray: its languages come from BDInfo ("Japanese")
        tracks = [{"@type": "Audio", "Language": track.get("language")}
                  for track in (meta.get("bdinfo") or {}).get("audio") or []]
    for track in tracks:
        if str(track.get("StreamKind_String") or track.get("@type") or "").lower() != "audio":
            continue
        if any(word in str(track.get("Title") or "").lower() for word in _NOT_DIALOGUE):
            continue
        written = track.get("Language") or track.get("Language_String2") or track.get("Language_String")
        if str(written or "").lower() == "zxx":
            continue
        language = _language(written)
        if not language:
            return []
        if language not in found:
            found.append(language)
    return found


def dub_tag(original: str, audio: List[str], style: str) -> str:
    """`style` is the file's `naming.dub`. `english`: only the English dub counts. `multi`: and `Multi` when there is
    any other second language. `matrix`: DarkPeers' decision matrix, which names the other language of two."""
    languages: Set[str] = set(audio)
    if not original or not languages or languages == {original}:
        return ""
    if original != "en" and languages == {"en"}:
        return "Dubbed"
    if original != "en" and languages == {original, "en"}:
        return "Dual-Audio"
    if style == "english":
        return "Dual-Audio" if original != "en" and {original, "en"} <= languages else ""
    if style == "multi":
        return "Multi" if len(languages) > 1 else ""
    if len(languages) == 1:
        (only,) = languages
        return f"{_language_name(only)} Dubbed" if only in _NORDIC and original not in _NORDIC | {"en"} else ""
    if len(languages) == 2:
        for main in (original, "en", *sorted(_NORDIC)):
            if main in languages:
                (other,) = languages - {main}
                return f"{_language_name(other)} MULTi"
    return "MULTi"


def _in_their_order(template: str, series: bool) -> str:
    if series:
        template = template.replace(" {year}", "", 1).replace("{title} {aka}", "{title} {aka} {year}", 1)
        if "{season}{episode}" not in template:  # Uploadrr's own HD DVD forgets it
            template = template.replace("{year}", "{year} {season}{episode}", 1)
    slot = "{season}{episode}" if "{season}{episode}" in template else "{year}"
    template = template.replace(slot, slot + " {language}", 1).replace(" {3D}", "", 1)
    after = "{resolution}" if "{resolution}" in template else "{repack}"  # a DVD has no resolution in its name
    template = template.replace("{edition}", "{hybrid}", 1).replace(after, after + " {only_edition}", 1)
    before = "{region}" if "{region}" in template else "{only_edition}"
    template = template.replace(before, before + " {3D}", 1)
    if "{hdr}" not in template and template.endswith("{video_encode}"):
        template = template.replace("{video_encode}", "{hdr} {video_encode}")
    return template


def _templates(node: Any, series: bool) -> Any:
    if isinstance(node, dict):
        return {key: _templates(value, series) for key, value in node.items()}
    return _in_their_order(node, series)


_TEMPLATES = {kind: _templates(NameGenerator.NAMING_TEMPLATES[kind], kind == "TV") for kind in ("MOVIE", "TV")}


def english_name(meta: Dict[str, Any], naming: Dict[str, Any]) -> str:
    """The upload's name, or "" when meta doesn't hold what its template needs."""
    if meta.get("category") not in _TEMPLATES:
        return ""
    disc = meta.get("type") == "DISC"
    original, audio = _original(meta), audio_languages(meta)
    silent = bool(meta.get("is_silent"))
    dub = "" if disc or silent else dub_tag(original, audio, naming["dub"])
    if meta.get("no_dub") and dub.endswith("Dubbed"):
        dub = ""
    language = ""
    if naming["language"] and audio and not silent and "en" not in audio:
        language = _language_name(original if original in audio else audio[0]).upper()
    edition = str(meta.get("edition") or "")
    hybrid = re.search(r"\bhybrid\b", edition, re.IGNORECASE)
    overrides = {
        "lang": dub, "language": language, "hybrid": "Hybrid" if hybrid else "",
        "only_edition": " ".join(re.sub(r"\bhybrid\b", "", edition, flags=re.IGNORECASE).split()),
        "audio": re.sub(r"\bDDP(?=\s|$)", "DD+", str(meta.get("audio") or "")),
    }
    # A resume with a corrected TMDb id can still carry the previous series' answer.
    ours = str(meta.get("series_name_shared_id", meta.get("tmdb"))) == str(meta.get("tmdb"))
    if meta["category"] == "TV" and ours and meta.get("series_name_shared") is False:
        overrides["year"] = ""  # only to tell apart several series with one name; not known, it stays
    return NameGenerator().build(meta, _TEMPLATES, overrides)
