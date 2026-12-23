"""The name a file had in its release, as Radarr and Sonarr keep it apart from the one they gave it in the library.

Trackers such as DarkPeers and ReelFliX refuse a renamed file, and nobody wants the library's name (with its tmdbid) in a
torrent, so only a name that reads as a release's counts. Pure functions: the sync stores the result in raw_json
(`releaseName`) and services/shared_file_name.py decides with it."""
from __future__ import annotations

import ntpath
import os
import re
from typing import Any, Optional

_VIDEO = re.compile(r"\.(?:mkv|mp4|avi|mov|ts|m2ts|wmv|flv|webm|iso|m4v|mpe?g|vob)$", re.I)
# What Radarr/Sonarr (or the user's naming format) add and a release never has: an id, or the quality in their own words.
_LIBRARY = re.compile(r"\b(?:tmdb|tvdb|imdb|tvmaze)(?:id)?[-=_ ]?\w*\d|\btt\d{7,}|"
                      r"\b(?:bluray|web-?dl|webrip|hdtv|dvd|remux)-\d{3,4}[pi]\b", re.I)
# A resolution or a source. The second kind are also words of a title (Charlotte's Web).
_QUALITY = re.compile(r"(?<![a-z0-9])(?:\d{3,4}[pi]|web-?dl|web-?rip|blu-?ray|b[dr]-?rip|dvd(?:-?rip|[59])?|hd-?tv|hd-?rip|"
                      r"pdtv|sdtv|remux|bdremux|bdmux|vhs-?rip)(?![a-z0-9])", re.I)
_WEAK_QUALITY = re.compile(r"(?<![a-z0-9])(?:web|bd|uhd|4k)(?![a-z0-9])", re.I)
_CODEC = re.compile(r"(?<![a-z0-9])(?:[xh][. ]?26[45]|hevc|avc|av1|vp9|vc-?1|mpeg-?2|xvid|divx)(?![a-z0-9])", re.I)
_GROUP = re.compile(r"-(?!(?:dl|rip|ray|\d{3,4}[pi])$)[\w@]{2,}(?:\[[\w.-]+\])?$|^\[[^\]]+\]", re.I)
_UNSAFE = re.compile(r'[\x00-\x1f/\\<>:"|?*{}]')
_MAX_BYTES = 240  # room for the extension within the 255 a file name can take


def as_release_name(name: Any) -> Optional[str]:
    """`name` (a file name or a path, with its video extension or without) if it reads as a release's; None if not."""
    if not isinstance(name, str):
        return None
    stem = _VIDEO.sub("", ntpath.basename(name.strip()))  # ntpath splits on both separators
    quality = _QUALITY.search(stem) or (_CODEC.search(stem) and _WEAK_QUALITY.search(stem))
    # A quality alone is also how a library names its files; a release says its codec or its group too.
    if (not stem or stem != stem.strip(" .") or _UNSAFE.search(stem) or len(stem.encode("utf-8")) > _MAX_BYTES
            or _LIBRARY.search(stem) or not quality or not (_CODEC.search(stem) or _GROUP.search(stem))):
        return None
    # Something has to come before the quality: the title.
    return stem if re.search(r"\w", stem[:quality.start()]) else None


def arr_release_name(file_entry: Any) -> dict[str, str]:
    """What raw_json keeps of a movieFile/episodeFile: its `releaseName`, from the file as it was downloaded
    (`originalFilePath`, only Radarr sends it), else `sceneName`. Nothing when neither reads as a release's."""
    if not isinstance(file_entry, dict):
        return {}
    name = as_release_name(file_entry.get("originalFilePath")) or as_release_name(file_entry.get("sceneName"))
    return {"releaseName": name} if name else {}


_AFTER_TITLE = re.compile(rf"(?:{_QUALITY.pattern}|{_WEAK_QUALITY.pattern}|{_CODEC.pattern}|(?<![a-z0-9])(?:(?:19|20)\d\d|"
                          r"REPACK\d?|PROPER\d?|MULTi|DUAL|AMZN|NF|DSNP|ATVP|HMAX|MAX|HULU|CR)(?![a-z0-9]))", re.I)


def pack_release_name(names: list[str]) -> Optional[str]:
    """The season's name shared by its episodes' (`Show.S01E01.Pilot.1080p.WEB-DL-GRP`, … gives
    `Show.S01.1080p.WEB-DL-GRP`), or None when they don't come from one release."""
    parts = [re.match(r"(.*?\bS\d{1,3})E\d+(?:-?E\d+)*(?=[. _-]|$)(.*)$", name, re.I) for name in names]
    if len(names) < 2 or not all(parts) or len({m.group(1) for m in parts}) != 1:
        return None
    tails = [m.group(2) for m in parts]
    shared = os.path.commonprefix([tail[::-1] for tail in tails])[::-1]
    # From the first word that isn't the episode's title ("Part" may end all of them), and whole in every name.
    for word in _AFTER_TITLE.finditer(shared):
        if all(re.match(r"[. _\[(-]", tail[len(tail) - len(shared) + word.start() - 1:]) for tail in tails):
            return as_release_name(f"{parts[0].group(1)}{tails[0][0]}{shared[word.start():]}")
    return None
