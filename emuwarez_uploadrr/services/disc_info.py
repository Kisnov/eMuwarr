"""What a full disc holds, for its release name: MediaInfo of its main title, each track with the disc's language.

MediaInfo can't open a Blu-ray ISO (UDF), and a stream of a disc folder carries no languages: those live in the
playlist. So the main title is read with libbluray (`bluray_title.py`, in its own process) and then:

- a disc folder: MediaInfo reads that title's `.mpls`, which follows its clips and has the languages already;
- an ISO: libbluray writes the first `SAMPLE_BYTES` of the title to a temporary `.m2ts` and MediaInfo reads that.

Either way each audio and subtitle track gets its language from the playlist by PID, and a track the playlist doesn't
list (a picture-in-picture commentary, a stream left in the clip) is left out, as a player never offers it.

A DVD folder is read the same way without libbluray: its main title set is the one whose VOBs weigh most, MediaInfo
reads its first VOB and the languages come from that set's IFO (MediaInfo drops them when it follows the IFO to its
VOB), matched by stream number. The result is cached per disc (path, size, mtime) once it reads: reading an ISO costs a
few seconds over a network share.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from . import media_probe
from .full_disc import BDMV, VIDEO_TS, bdmv_root, dvd_root, is_disc_image

logger = logging.getLogger(__name__)

HELPER = Path(__file__).with_name("bluray_title.py")
# Enough of the title for MediaInfo to tell the codecs, channels and HDR of every stream: a few seconds of a disc.
SAMPLE_BYTES = 32 * 1024 * 1024
PLAYLIST = "PLAYLIST"
_CACHE: OrderedDict[tuple, tuple[Optional[dict], Optional[dict]]] = OrderedDict()
_CACHE_SIZE = 16
_LOCK = threading.Lock()


def disc_root(path: Optional[str]) -> Optional[str]:
    """What is read for `path`: an ISO itself, or the root of the disc folder a `BDMV/STREAM` or `VIDEO_TS` file is in."""
    if not path:
        return None
    return path if is_disc_image(path) else bdmv_root(path) or dvd_root(path)


def main_title(root: str, sample: Optional[str] = None) -> Optional[dict]:
    """bluray_title.py's answer for the disc at `root`, or None if libbluray can't read it. Never raises."""
    args = [sys.executable, "-I", str(HELPER), root] + ([sample, str(SAMPLE_BYTES)] if sample else [])
    try:
        # An argument list without a shell: the disc path is one argv element, never parsed as a command.
        proc = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                              timeout=media_probe.MEDIAINFO_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("libbluray no pudo leer %s", root, exc_info=True)
        return None
    if proc.returncode != 0:
        # libbluray writes a line per file it looks for and doesn't find: only the last one says why.
        logger.warning("libbluray no encuentra el título principal de %s: %s", root,
                       (proc.stderr.strip().splitlines() or ["?"])[-1])
        return None
    try:
        title = json.loads(proc.stdout)
    except ValueError:
        logger.warning("Respuesta inesperada al leer %s: %r", root, proc.stdout[:200])
        return None
    return title if isinstance(title, dict) and isinstance(title.get("playlist"), int) else None


def _pid(track: dict) -> Optional[int]:
    """A Blu-ray track's PID: the number MediaInfo's ID starts with («4352», «4352 (0x1100)» in its text output)."""
    number = re.match(r"\s*(\d+)", str(track.get("ID") or ""))
    return int(number.group(1)) if number else None


def _with_playlist_languages(info: dict, title: dict, key=_pid) -> dict:
    """`info` (MediaInfo JSON) with the disc's language on each audio and subtitle track that has one, matched by `key`
    (a Blu-ray's PID, a DVD's stream number), and without the audio and subtitle tracks the disc doesn't list.
    Unchanged when it lists none."""
    languages = {(kind, s["pid"]): s.get("language") for kind in ("audio", "subtitles") for s in title.get(kind) or []}
    if not languages:
        return info
    tracks = []
    for track in media_probe.media_tracks(info):
        kind = {"Audio": "audio", "Text": "subtitles"}.get(track.get("@type"))
        if kind:
            number = key(track)
            if (kind, number) not in languages:
                continue
            if languages[kind, number]:  # the disc's own: MediaInfo may have none (an ISO's sample, a VOB)
                track = {**track, "Language": languages[kind, number]}
        tracks.append(track)
    return {**info, "media": {**(info.get("media") or {}), "track": tracks}}


# A DVD's VTS IFO (VTS_MAT): the number of audio streams and their 8-byte attributes, then the number of subpicture
# streams and their 6-byte attributes. In each, the language type (1 = there is a language) and the ISO 639-1 code.
_AUDIO_COUNT, _AUDIO_AT, _AUDIO_SIZE = 0x202, 0x204, 8
_SUBPICTURE_COUNT, _SUBPICTURE_AT, _SUBPICTURE_SIZE = 0x254, 0x256, 6


def ifo_languages(ifo: Path) -> dict:
    """{"audio": [...], "subtitles": [...]} of a VTS IFO, each `{"pid": stream number, "language"}` (None without
    one). Raises OSError if it can't be read, ValueError if it is not a VTS IFO."""
    data = ifo.read_bytes()[:0x400]
    if not data.startswith(b"DVDVIDEO-VTS") or len(data) < _SUBPICTURE_AT + 32 * _SUBPICTURE_SIZE:
        raise ValueError(f"not a VTS IFO: {ifo}")

    def streams(count_at: int, first: int, size: int, has_language) -> list[dict]:
        found = []
        for number in range(min(int.from_bytes(data[count_at:count_at + 2], "big"), 32)):
            attributes = data[first + number * size:first + (number + 1) * size]
            code = attributes[2:4].decode("ascii", "replace").strip("\x00 ")
            found.append({"pid": number, "language": code if has_language(attributes[0]) and code.isalpha() else None})
        return found

    return {"audio": streams(_AUDIO_COUNT, _AUDIO_AT, _AUDIO_SIZE, lambda b: (b >> 2) & 3 == 1),
            "subtitles": streams(_SUBPICTURE_COUNT, _SUBPICTURE_AT, _SUBPICTURE_SIZE, lambda b: b & 3 == 1)}


def _dvd_stream(track: dict) -> Optional[int]:
    """A DVD track's stream number from MediaInfo's ID: «189-128» (AC-3 0x80+n, DTS 0x88+n, LPCM 0xA0+n) or «192»
    (MPEG audio 0xC0+n) is audio stream n; «189-32» (0x20+n) is subpicture n."""
    parts = str(track.get("ID") or "").split("-")
    try:
        number = int(parts[-1])
    except ValueError:
        return None
    return number & 0x1F if track.get("@type") == "Text" else number & 0x07


def main_title_set(folder: Path) -> Optional[str]:
    """The title set («01») of a VIDEO_TS whose title VOBs (VTS_xx_1.VOB on) weigh most: the film, not the extras."""
    sizes: dict[str, int] = {}
    for vob in folder.iterdir():
        name = vob.name.upper()
        if name.startswith("VTS_") and name.endswith(".VOB") and not name.endswith("_0.VOB"):
            sizes[name[4:6]] = sizes.get(name[4:6], 0) + vob.stat().st_size
    return max(sizes, key=lambda s: (sizes[s], -int(s) if s.isdigit() else 0)) if sizes else None


def _read_dvd(root: str) -> tuple[Optional[dict], Optional[dict]]:
    folder = Path(root, VIDEO_TS)
    title_set = main_title_set(folder)
    if not title_set:
        return None, None
    title = {"title_set": title_set, **ifo_languages(folder / f"VTS_{title_set}_0.IFO")}
    info = _mediainfo_or_none(folder / f"VTS_{title_set}_1.VOB")
    return title, _with_playlist_languages(info, title, key=_dvd_stream) if info else None


def _mediainfo_or_none(path: Path) -> Optional[dict]:
    """MediaInfo of a title's file, or None: the title already read still gives the caller its languages."""
    try:
        return media_probe.run_mediainfo_json(path)
    except Exception:  # noqa: BLE001
        logger.warning("MediaInfo falló para %s", path, exc_info=True)
        return None


def _read(path: str, root: str) -> tuple[Optional[dict], Optional[dict]]:
    if dvd_root(path):
        return _read_dvd(root)
    if is_disc_image(path):
        with tempfile.TemporaryDirectory(prefix="emuwarr-disco-") as folder:
            sample = os.path.join(folder, "titulo.m2ts")
            title = main_title(root, sample)
            if not title or not title.get("sample"):
                return title, None
            info = _mediainfo_or_none(Path(sample))
            return title, _with_playlist_languages(info, title) if info else None
    title = main_title(root)
    if not title:
        return None, None
    info = _mediainfo_or_none(Path(root, BDMV, PLAYLIST, f"{title['playlist']:05d}.mpls"))
    return title, _with_playlist_languages(info, title) if info else None


def read(path: Optional[str]) -> tuple[Optional[dict], Optional[dict]]:
    """(main title, MediaInfo JSON of it) for a Blu-ray ISO or a file of a disc folder (an already mapped, local
    path); (None, None) for anything else or a disc that can't be opened, (title, None) when only MediaInfo failed.
    Never raises."""
    root = disc_root(path)
    if not root:
        return None, None
    try:
        stat = os.stat(path)
        key = (path, stat.st_size, stat.st_mtime_ns)
    except OSError:
        return None, None
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    try:
        result = _read(path, root)
    except (OSError, ValueError):  # a DVD's folder or IFO that can't be read
        logger.warning("No se pudo leer el disco en %s", root, exc_info=True)
        return None, None
    if result[1] is not None:  # a failure (a share that dropped, say) is tried again next time
        with _LOCK:
            _CACHE[key] = result
            while len(_CACHE) > _CACHE_SIZE:
                _CACHE.popitem(last=False)
    return result


def title_of(path: Optional[str]) -> Optional[dict]:
    """The disc's main title without MediaInfo (its languages), or None. Never raises."""
    root = disc_root(path)
    if not root:
        return None
    if not dvd_root(path):
        return main_title(root)
    try:
        title_set = main_title_set(Path(root, VIDEO_TS))
        return {"title_set": title_set, **ifo_languages(Path(root, VIDEO_TS, f"VTS_{title_set}_0.IFO"))} \
            if title_set else None
    except (OSError, ValueError):
        logger.warning("No se pudo leer el IFO del DVD en %s", root, exc_info=True)
        return None


def mediainfo(path: Optional[str]) -> Optional[dict]:
    """MediaInfo JSON of a disc's main title (see read), or None."""
    return read(path)[1]


def languages(title: Optional[dict]) -> Optional[dict]:
    """audio_languages and subtitle_languages of a main title, as eMuwarez codes joined by « / », in the playlist's
    order (a track without a language is UND); None without a title."""
    if not title:
        return None
    from .emu_format import resolve_language

    def joined(kind: str) -> Optional[str]:
        codes = [resolve_language(s.get("language") or "") for s in title.get(kind) or []]
        return " / ".join(dict.fromkeys(codes)) or None

    return {"video_codec": None, "audio_codec": None,
            "audio_languages": joined("audio"), "subtitle_languages": joined("subtitles")}
