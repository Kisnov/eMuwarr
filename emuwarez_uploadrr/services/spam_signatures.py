"""Signatures and ads left inside a file's metadata by whoever ripped or shared it before.

A copy that went through other hands often carries their mark: a website in the internal title, "Subido por …" as a
track name, a COMMENT tag pointing to a Telegram channel, a logo attached to the MKV, or a subtitle track that is not a
subtitle at all but a one-line advert. Trackers treat that as spam in the release. This module finds it in a MediaInfo
report; the upload checks turn it into a yellow notice, never a block.

What counts as a signature is a subject (a site, a channel, a handle, a credit line), never technical text: codecs,
languages, resolutions and the statistics tags mkvmerge writes are left alone. The rules below are deliberately
narrow, because a false alarm on a real title («Por un puñado de dólares») is worse than a missed signature.

Pure: it takes the parsed MediaInfo JSON and returns structured findings; the caller words them.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from . import media_probe

# A subtitle track with this many lines or fewer and a signature in its name is an advert, not a subtitle.
AD_MAX_LINES = 3

# Sites whose name is stamped on copies they spread. A word on its own, in any case.
_SITES = ("rarbg", "yts", "yify", "eztv", "ettv", "torrentgalaxy", "tgx", "1337x", "psarips", "mkvcage",
          "mejortorrent", "divxtotal", "dontorrent", "elitetorrent", "grantorrent", "newpct", "pctfenix", "pctnew",
          "atomixhq", "todotorrents", "cinecalidad", "cuevana", "hdfull", "pelisplus")

# Top-level domains that are not common words in a dotted release title ("Fall.in.Love", "Born.to.Run" are why
# `in`, `me` or `co` are missing, and why a match followed by another dotted word doesn't count).
_TLDS = ("com", "net", "org", "info", "biz", "xyz", "club", "site", "top", "online", "link", "vip", "ws", "cx", "io",
         "cc", "to", "tv", "es", "eu", "ru", "li", "nu", "se")

_PATTERNS = (
    re.compile(r"(?:https?://|www\.)[^\s\]\[)(<>\"']+", re.IGNORECASE),
    # A domain, also inside a dotted title, but not when another dotted word follows («Welcome.to.Marwen»), unless
    # it is a file extension («logo-site.com.jpg»).
    re.compile(r"(?<![\w@-])[a-z0-9][a-z0-9-]{2,62}\.(?:" + "|".join(_TLDS) + r")"
               r"(?![\w-]|\.(?!(?:jpe?g|png|gif|webp|bmp|txt|nfo|mkv|mp4|srt|ass)\b)\w)", re.IGNORECASE),
    re.compile(r"\bt\.me/\S+|\bdiscord\.gg/\S+|\btelegram\b|\bwhatsapp\b", re.IGNORECASE),
    # A handle, but not the «@» of «DD+ 5.1 @ 640 kbps» (a space follows it there).
    re.compile(r"(?<![\w@])@[A-Za-z_][\w.]{2,}"),
    # A credit: «Ripeado por …», «Encoded by …», «Subtítulos traducidos por …».
    re.compile(r"\b(?:ripped|rip|ripeado|ripeada|encoded|codificado|comprimido|uploaded|subido|subida|montado|montada|"
               r"remuxed|remuxeado|traducido|traducidos|subtitulado|subtitulados|sincronizado|sincronizados|editado|"
               r"compartido|aportado|presented|brought\s+to\s+you)[\s._-]*(?:by|por)\b[\s:._-]*\S*"
               r"|\bcortes[ií]a\s+de\s+\S+", re.IGNORECASE),
    # «By: Fulano», «Por: Fulano». Without the colon «por» and «by» are ordinary words in real titles.
    re.compile(r"\b(?:by|por)\s*:\s*\S+", re.IGNORECASE),
    # «bySANDISKO», «by_fulano»: glued to the name. Case-sensitive so «byte» or «bypass» don't count.
    re.compile(r"(?<![A-Za-z])by(?:_[A-Za-z0-9]{3,}|[A-Z][A-Za-z0-9]{2,})"),
    re.compile(r"(?<![a-z0-9])(?:" + "|".join(_SITES) + r")(?![a-z0-9])", re.IGNORECASE),
)

# Fields of the General track that hold text a person wrote. The rest (formats, dates, sizes, the muxing
# application) is technical and never a signature.
_GENERAL_FIELDS = ("Title", "Movie", "Comment", "Description", "EncodedBy", "Copyright", "Publisher", "DistributedBy",
                   "Producer", "Encoded_Library_Name")
# Tags MediaInfo leaves under `extra` that the muxer or ffmpeg wrote, or that identify the title (an IMDb id).
_TECHNICAL_TAGS = re.compile(r"^(?:_STATISTICS.*|BPS.*|DURATION.*|NUMBER_OF_.*|SOURCE_ID.*|ENCODER.*|HANDLER_NAME|"
                             r"VENDOR_ID|CREATION_TIME|IMDB|TMDB|TVDB.*|Attachments)$", re.IGNORECASE)

_TRACK_TYPES = {"Video": "video", "Audio": "audio", "Text": "subtitles"}


def signature_in(text: Any) -> Optional[str]:
    """The part of `text` that is a signature, or None."""
    if not isinstance(text, str) or not text.strip():
        return None
    for pattern in _PATTERNS:
        found = pattern.search(text)
        if found:
            return found.group(0).strip(" .,;:-_")
    return None


def _lines(track: dict) -> Optional[int]:
    try:
        return int(float(track.get("ElementCount")))
    except (TypeError, ValueError):
        return None


def _tags(fields: dict) -> list[tuple[str, str]]:
    extra = fields.get("extra")
    if not isinstance(extra, dict):
        return []
    return [(name, value) for name, value in extra.items()
            if isinstance(value, str) and not _TECHNICAL_TAGS.match(name)]


def findings(info: dict) -> list[dict]:
    """Every signature in the report, in file order. Each finding has `kind` (title, tag, attachment, track_name or
    ad_subtitle), the `value` it was found in and the `match`; track findings add `track` (video, audio, subtitles),
    `position` (1-based among the tracks of that type) and, for an advert, `lines`. Tags give their `name`."""
    found: list[dict] = []
    general = media_probe.first_track(info, "General")
    seen_title = None
    for field in _GENERAL_FIELDS:
        value = general.get(field)
        match = signature_in(value)
        if not match:
            continue
        if field in ("Title", "Movie"):
            # MediaInfo repeats the internal title as both.
            if value == seen_title:
                continue
            seen_title = value
            found.append({"kind": "title", "value": value, "match": match})
        else:
            found.append({"kind": "tag", "name": field, "value": value, "match": match})
    for name, value in _tags(general):
        if match := signature_in(value):
            found.append({"kind": "tag", "name": name, "value": value, "match": match})
    attachments = (general.get("extra") or {}).get("Attachments") if isinstance(general.get("extra"), dict) else None
    for name in (attachments or "").split(" / "):
        if match := signature_in(name.strip()):
            found.append({"kind": "attachment", "value": name.strip(), "match": match})

    positions: dict[str, int] = {}
    for track in media_probe.media_tracks(info):
        kind = _TRACK_TYPES.get(track.get("@type"))
        if not kind:
            continue
        positions[kind] = positions.get(kind, 0) + 1
        where = {"track": kind, "position": positions[kind]}
        title = track.get("Title")
        if match := signature_in(title):
            lines = _lines(track) if kind == "subtitles" else None
            if lines is not None and lines <= AD_MAX_LINES:
                found.append({"kind": "ad_subtitle", "value": title, "match": match, "lines": lines, **where})
            else:
                found.append({"kind": "track_name", "value": title, "match": match, **where})
        for name, value in _tags(track):
            if match := signature_in(value):
                found.append({"kind": "tag", "name": name, "value": value, "match": match, **where})
    return found
