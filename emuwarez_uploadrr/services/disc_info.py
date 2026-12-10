"""What a full Blu-ray holds, for its release name: MediaInfo of its main title, each track with the playlist's language.

MediaInfo can't open a Blu-ray ISO (UDF), and a stream of a disc folder carries no languages: those live in the
playlist. So the main title is read with libbluray (`bluray_title.py`, in its own process) and then:

- a disc folder: MediaInfo reads that title's `.mpls`, which follows its clips and has the languages already;
- an ISO: libbluray writes the first `SAMPLE_BYTES` of the title to a temporary `.m2ts` and MediaInfo reads that.

Either way each audio and subtitle track gets its language from the playlist by PID, and a track the playlist doesn't
list (a picture-in-picture commentary, a stream left in the clip) is left out, as a player never offers it. The
result is cached per disc (path, size, mtime) once it reads: reading an ISO costs a few seconds over a network share.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from . import media_probe
from .full_disc import BDMV, bdmv_root, is_disc_image

logger = logging.getLogger(__name__)

HELPER = Path(__file__).with_name("bluray_title.py")
# Enough of the title for MediaInfo to tell the codecs, channels and HDR of every stream: a few seconds of a disc.
SAMPLE_BYTES = 32 * 1024 * 1024
PLAYLIST = "PLAYLIST"
_CACHE: OrderedDict[tuple, tuple[Optional[dict], Optional[dict]]] = OrderedDict()
_CACHE_SIZE = 16
_LOCK = threading.Lock()


def disc_root(path: Optional[str]) -> Optional[str]:
    """What libbluray opens for `path`: an ISO itself, or the root of the disc folder a `BDMV/STREAM` file is in."""
    if not path:
        return None
    return path if is_disc_image(path) else bdmv_root(path)


def main_title(root: str, sample: Optional[str] = None) -> Optional[dict]:
    """bluray_title.py's answer for the disc at `root`, or None if libbluray can't read it. Never raises."""
    args = [sys.executable, "-I", str(HELPER), root] + ([sample, str(SAMPLE_BYTES)] if sample else [])
    try:
        proc = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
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


def _with_playlist_languages(info: dict, title: dict) -> dict:
    """`info` (MediaInfo JSON) with the playlist's language on each audio and subtitle track, matched by PID, and
    without the audio and subtitle tracks the playlist doesn't list. Unchanged when the playlist lists none."""
    languages = {s["pid"]: s.get("language") for kind in ("audio", "subtitles") for s in title.get(kind) or []}
    if not languages:
        return info
    tracks = []
    for track in media_probe.media_tracks(info):
        if track.get("@type") in ("Audio", "Text"):
            try:
                pid = int(str(track.get("ID") or "").split("-")[0])
            except ValueError:
                pid = None
            if pid not in languages:
                continue
            if languages[pid] and not (track.get("Language") or "").strip():
                track = {**track, "Language": languages[pid]}
        tracks.append(track)
    return {**info, "media": {**(info.get("media") or {}), "track": tracks}}


def _read(path: str, root: str) -> tuple[Optional[dict], Optional[dict]]:
    if is_disc_image(path):
        with tempfile.TemporaryDirectory(prefix="emuwarr-disco-") as folder:
            sample = os.path.join(folder, "titulo.m2ts")
            title = main_title(root, sample)
            if not title or not title.get("sample"):
                return title, None
            return title, _with_playlist_languages(media_probe.run_mediainfo_json(Path(sample)), title)
    title = main_title(root)
    if not title:
        return None, None
    playlist = Path(root, BDMV, PLAYLIST, f"{title['playlist']:05d}.mpls")
    return title, _with_playlist_languages(media_probe.run_mediainfo_json(playlist), title)


def read(path: Optional[str]) -> tuple[Optional[dict], Optional[dict]]:
    """(main title, MediaInfo JSON of it) for a Blu-ray ISO or a stream of a disc folder (an already mapped, local
    path); (None, None) for anything else or a disc libbluray can't open, (title, None) when only MediaInfo failed.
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
    except Exception:  # noqa: BLE001 - MediaInfo failing on the title must leave the caller its fallback
        logger.warning("MediaInfo falló para el título principal de %s", root, exc_info=True)
        return None, None
    if result[1] is not None:  # a failure (a share that dropped, say) is tried again next time
        with _LOCK:
            _CACHE[key] = result
            while len(_CACHE) > _CACHE_SIZE:
                _CACHE.popitem(last=False)
    return result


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
