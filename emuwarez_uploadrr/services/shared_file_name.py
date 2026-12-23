"""The name of the uploads folder's file, the one every tracker's torrent seeds.

It is the release's own (DarkPeers and ReelFliX refuse a renamed file). One is made, in English, only when the release's
isn't known or the file is the user's own encode. The torrent's title is another matter, but on the trackers whose names
Uploadrr composes it reads the edition, the REPACK and the streaming service from this name.

A name already used by another upload of the same content stays: its torrent seeds from that file, and the new one has to
share it (upload_queue._names_in_use)."""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import unicodedata
from typing import Iterable, Optional

from ..models import MediaKind
from ..release_names import as_release_name, pack_release_name

logger = logging.getLogger(__name__)

RELEASE, GENERATED = "release", "generated"
_AUDIO = re.compile(r"(TrueHD|MLP|DTS:X|DTS-HD MA|DTS-HD HRA|DTS|DD\+|DD|FLAC|ALAC|L?PCM|AAC(?: [LH][CED])?|OPUS|MP3|MP2)"
                    r"( Atmos)?(?: (\d\.\d))?", re.I)
_AUDIO_NAMES = {"DD+": "DDP", "DTS:X": "DTS-X"}
_SOURCES = {"BDRemux": "BluRay REMUX", "Full BluRay": "COMPLETE BLURAY", "FDVD": "DVD", "SD": "", "MHD": "BluRay"}
_CODECS = {"WEB-DL": {"HEVC": "H.265", "AVC": "H.264"}}


def is_latin(text: Optional[str]) -> bool:
    """Whether `text` can be read in the Latin alphabet: no letter of another one. "1917" can; "まじっく快斗" can't."""
    letters = [c for c in unicodedata.normalize("NFKD", text or "") if c.isalpha()]
    return bool(re.search(r"\w", text or "")) and all(unicodedata.name(c, "").startswith("LATIN") for c in letters)


def release_name(item: dict) -> Optional[str]:
    """The release name of a library item's file, or None. A manual folder's file keeps the name it came with."""
    from .full_disc import disc_folder_root
    from .library.carpeta import TIPO
    if item.get("instance_type") == TIPO:
        return as_release_name(disc_folder_root(item.get("path")) or item.get("path"))
    try:
        raw = json.loads(item.get("raw_json") or "{}")
    except (TypeError, ValueError):
        return None
    return as_release_name(raw.get("releaseName")) if isinstance(raw, dict) else None


def _is_own_encode(conn: sqlite3.Connection, item: dict) -> bool:
    """A file of a group marked as the user's own (Personal Release)."""
    from .tracker_options import personal_release_groups
    group = (item.get("release_group") or "").strip().casefold()
    return bool(group) and group in {g.casefold() for g in personal_release_groups(conn)}


def _work(conn: sqlite3.Connection, item: dict) -> dict:
    """The film or the series the item belongs to."""
    for _ in range(2):
        if item.get("item_type") not in (MediaKind.EPISODE.value, MediaKind.SEASON.value) or not item.get("parent_id"):
            break
        row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item["parent_id"],)).fetchone()
        if not row:
            break
        item = dict(row)
    return item


def english_title(conn: sqlite3.Connection, item: dict) -> Optional[str]:
    """The work's title in English, else one that at least reads in the Latin alphabet; None if there is none. TMDb
    answers with the original title, Japanese for an anime, when it has no translation."""
    from ..integrations.tmdb import get_alternative_titles
    from .tmdb_titles import resolve_english_title, tmdb_configured
    work = _work(conn, item)
    if is_latin(work.get("english_title")):
        return work["english_title"]
    kind = "movie" if work.get("item_type") == MediaKind.MOVIE.value else "tv"
    title = resolve_english_title(conn, kind, work.get("tmdb_id"), None)
    conn.commit()  # it caches the title without committing
    if is_latin(title):
        return title
    slug = (work.get("title_slug") or "").replace("-", " ").strip()
    # An episode without its series' row has "Show S01E01 - Title" as its own title.
    own = work.get("title") if work.get("item_type") in (MediaKind.MOVIE.value, MediaKind.SERIES.value) else None
    for title in (slug.title() if re.search(r"[a-z]", slug) else None, own, work.get("original_title")):
        if is_latin(title):
            return title
    if work.get("tmdb_id") and tmdb_configured(conn):
        try:
            return next((t for t in get_alternative_titles(kind, work["tmdb_id"], conn=conn) if is_latin(t)), None)
        except Exception:  # noqa: BLE001 - a title is never worth the upload
            logger.warning("TMDb no ha dado los títulos alternativos de %s", work["tmdb_id"])
    return None


def dynamic_range(item: dict, fields: dict) -> Optional[str]:
    """What the proposal resolved, which a proposal keeps in its raw_json; the library's only when it says nothing."""
    from .season_pack import _hdr_de
    if any('"dynamic_range"' in (fields.get(column) or "") for column in ("raw_json", "fields_json")):
        return _hdr_de(fields)
    return fields.get("dynamic_range", item.get("dynamic_range"))


def _title(conn: sqlite3.Connection, item: dict) -> str:
    return english_title(conn, item) or f"TMDb {item.get('tmdb_id') or item.get('id')}"


def generated_name(conn: sqlite3.Connection, item: dict, fields: dict, *, season_only: bool = False,
                   title: Optional[str] = None) -> str:
    """`Title.2014.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRP`: the usual tracker name, in English, from the proposal's (or the
    pack plan's) `fields`. `title`: the work's, when it is already known."""
    from .emu_format import format_hdr, resolution_code_of
    from .mkv_title import to_filesystem_name
    season, episode = item.get("season_number"), item.get("episode_number")
    when = str(fields.get("year") or item.get("year") or "")
    if season is not None and item.get("item_type") != MediaKind.MOVIE.value:
        when = f"S{int(season):02d}" + (f"E{int(episode):02d}" if episode is not None and not season_only else "")
    source = fields.get("source") or item.get("source") or ""
    codec = fields.get("video_codec") or ""
    audio = _AUDIO.search(fields.get("audio_summary") or "")
    sound = ""
    if audio:
        base = re.sub(r"^AAC .*", "AAC", _AUDIO_NAMES.get(audio.group(1).upper(), audio.group(1)))
        glue = "" if base in ("DD", "DDP", "AAC", "FLAC", "OPUS") else " "
        sound = base + (glue + audio.group(3) if audio.group(3) else "") + (" Atmos" if audio.group(2) else "")
    title = title or _title(conn, item)
    provider = fields.get("provider") or fields.get("provider_final") or ""
    words = [title, when, resolution_code_of(fields.get("resolution") or item.get("resolution")), provider if source == "WEB-DL" else "",
             _SOURCES.get(source, source), sound, format_hdr(dynamic_range(item, fields)),
             _CODECS.get(source, {}).get(codec, codec)]
    name = " ".join(str(w) for w in words if w)
    group = (fields.get("release_tag") or "").strip()
    return to_filesystem_name(f"{name}-{group}" if group else name)


def _of_another_episode(name: str, item: dict) -> bool:
    """Whether `name` says a season without this episode (Sonarr may note the whole pack's name for each file). Daily
    shows and absolute numbers say no season, and pass."""
    if item.get("item_type") != MediaKind.EPISODE.value:
        return False
    said = re.search(r"(?<![a-z0-9])S(\d{1,4})((?:[. _-]?E\d+)*)(?![a-z0-9])", name, re.I)
    return bool(said) and (int(said.group(1)) != item.get("season_number")
                           or item.get("episode_number") not in {int(n) for n in re.findall(r"\d+", said.group(2))})


def _own_release_name(conn: sqlite3.Connection, item: dict) -> Optional[str]:
    """The release's name when the file has to carry it."""
    name = None if _is_own_encode(conn, item) else release_name(item)
    return None if name and _of_another_episode(name, item) else name


def file_name(conn: sqlite3.Connection, item: dict, fields: dict) -> tuple[str, str]:
    """(name without extension, RELEASE or GENERATED) for the file of a film or an episode."""
    own = _own_release_name(conn, item)
    return (own, RELEASE) if own else (generated_name(conn, item, fields), GENERATED)


def pack_names(conn: sqlite3.Connection, season: dict, plan: dict,
               episodes: Iterable[tuple[dict, dict]]) -> tuple[str, dict[int, str], str]:
    """(folder, {episode id: name without extension}, RELEASE or GENERATED) of a season pack. `episodes`: each one's
    library row and the fields of its proposal. A release name only counts when it says that episode's SxxEyy: that is
    how the pack's files are told apart later. GENERATED as soon as one of the names was made."""
    names: dict[int, str] = {}
    title = None  # one for the whole pack, asked for once
    for item, fields in episodes:
        name = _own_release_name(conn, item)
        code = f"S{int(item.get('season_number') or 0):02d}E{int(item.get('episode_number') or 0):02d}"
        # Not "E01E02", "E01.E02" nor "E01-02", which are more than this episode; "E01-1080p" is only a separator.
        only = rf"(?<![a-z0-9]){code}(?![0-9E]|[. _-]+(?:S\d+)?E\d|-(?:S\d+)?\d{{1,3}}(?![0-9pik]|bit))"
        if not name or not re.search(only, name, re.I) or name in names.values():
            title = title or _title(conn, season)
            name = generated_name(conn, item, fields, title=title)
        names[item["id"]] = name
    folder = None if title else pack_release_name(list(names.values()))
    if folder:
        return folder, names, RELEASE
    return generated_name(conn, season, plan, season_only=True, title=title), names, GENERATED


def fits(name: str) -> bool:
    return bool(name) and os.path.basename(name) == name and len(name.encode("utf-8")) <= 255
