"""Whole-file decode check: does every video and audio frame of a library file decode without errors?

MediaInfo and the upload checks only read the headers, so a file with a damaged stretch in the middle (a bad sector,
an interrupted copy, a broken download that was "repaired") passes them and gets uploaded. This runs the file
through ffmpeg's decoders end to end, discarding the output, and reports what the decoders complained about. It takes
about as long as reading the file and decoding it (minutes for a film), so it is on demand, one file at a time, never
part of an upload.

Read-only: ffmpeg writes to the null muxer. The result lives in memory (lost on restart), per library item, and each
change is pushed as `EVENT_DECODE_CHECK` so the page that started it follows it without polling.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Optional

from ..i18n import t
from ..integrations.base import texto_de_error
from .events import EVENT_DECODE_CHECK, publish

logger = logging.getLogger(__name__)

# The error lines kept for the page. A broken file can print thousands.
MAX_ERROR_LINES = 8
# Progress events at most this often: ffmpeg reports twice a second.
PROGRESS_EVERY_S = 2.0
# A run that decodes less than this share of the expected length stopped early (a truncated file).
MIN_COVERED = 0.98

_lock = threading.Lock()
_state: dict[int, dict[str, Any]] = {}
# Only one runs at a time: decoding a 4K file takes every core it can get.
# `stop` is set by a cancel or a shutdown that comes before ffmpeg has started: the worker checks it once it has.
_running: dict[str, Any] = {"item_id": None, "process": None, "stop": False}

# ffmpeg's progress keys for how far it has decoded. Some builds (the NAS's ffmpeg 7.1) print `out_time_us=N/A`,
# a negative value or a stuck 0 while `out_time=` still moves, so the furthest position any of them gave counts.
# `out_time_ms` is in microseconds too, despite its name.
_PROGRESS = re.compile(r"^(out_time_us|out_time|out_time_ms)=(.*)$")
_CLOCK_VALUE = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)$")


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def command(path: str) -> list[str]:
    """Decode the video and audio streams to nothing. `-xerror` stops at the first fatal error; decoder complaints
    that don't stop it still go to stderr at `-v error`, which is what is judged."""
    return ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-i", path, "-map", "0:v?", "-map", "0:a?",
            "-f", "null", "-", "-progress", "pipe:1", "-nostats"]


def identity(path: Optional[str]) -> Optional[list]:
    """Which file a verdict is about: path, size and modification time. A file Radarr/Sonarr replaced under the same
    item is another file, and an earlier verdict doesn't speak for it."""
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [os.path.realpath(path), st.st_size, st.st_mtime_ns]


def status(item_id: int, path: Optional[str] = None) -> dict[str, Any]:
    """The last run for this item: `status` is idle, running, ok, errors, failed or cancelled. With `path`, a finished
    run of another file (the item's file was replaced since) counts as none."""
    with _lock:
        current = dict(_state.get(item_id) or {"status": "idle"})
    if (path is not None and current.get("status") not in ("idle", "running")
            and current.get("file") != identity(path)):
        return {"status": "idle"}
    return current


def _set(item_id: int, **changes: Any) -> dict[str, Any]:
    with _lock:
        current = {**(_state.get(item_id) or {}), **changes}
        _state[item_id] = current
        snapshot = dict(current)
    publish(EVENT_DECODE_CHECK, {"item_id": item_id, "status": snapshot.get("status")})
    return snapshot


def read_progress(line: str, seen: dict[str, float]) -> None:
    """Note in `seen` the furthest position each progress key has given. N/A, negative or unreadable values are
    left out, so they never count as «decoded up to 0:00:00»."""
    found = _PROGRESS.match(line.strip())
    if not found:
        return
    key, value = found.group(1), found.group(2).strip()
    seconds: Optional[float] = None
    if key == "out_time":
        clock = _CLOCK_VALUE.match(value)
        if clock:
            seconds = int(clock.group(1)) * 3600 + int(clock.group(2)) * 60 + float(clock.group(3))
    elif value.isdigit():
        seconds = int(value) / 1_000_000
    if seconds is not None:
        seen[key] = max(seen.get(key, 0.0), seconds)


def decoded_seconds(seen: dict[str, float]) -> Optional[float]:
    """How far the run decoded: the furthest position of any progress key; None when ffmpeg gave no number."""
    return max(seen.values()) if seen else None


def verdict(returncode: int, error_lines: list[str], decoded_s: Optional[float],
            duration_s: Optional[float]) -> dict:
    """What a finished run means. Pure, for the tests. `decoded_s` None: ffmpeg never said how far it got."""
    if returncode != 0 or error_lines:
        return {"status": "errors", "message": t("El archivo tiene errores al descodificarse: puede verse o oírse mal "
                                                 "en algún punto. Conviene conseguir otra copia antes de subirlo.")}
    if duration_s and decoded_s is None:
        return {"status": "failed", "message": t("Se ha descodificado sin errores, pero ffmpeg no ha dicho hasta "
                                                 "dónde: no se sabe si el archivo está cortado.")}
    if duration_s and decoded_s < duration_s * MIN_COVERED:
        return {"status": "errors", "message": t("La descodificación se paró en {at} de {total}: el archivo parece "
                                                 "cortado.", at=_clock(decoded_s), total=_clock(duration_s))}
    return {"status": "ok", "message": t("Se ha descodificado entero sin errores.")}


def _clock(seconds: float) -> str:
    whole = int(round(seconds))
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def start(item_id: int, path: str, duration_s: Optional[float]) -> dict[str, Any]:
    """Start a run in a thread. Returns the new state, or `{"status": "busy", ...}` when another file is being checked,
    or an error state when the file or ffmpeg is missing."""
    if not ffmpeg_available():
        return {"status": "failed", "message": t("ffmpeg no está instalado.")}
    if not path or not os.path.isfile(path):
        return {"status": "failed", "message": t("No se encuentra el archivo en el disco.")}
    with _lock:
        if _running["item_id"] is not None:
            return {"status": "busy", "busy_item_id": _running["item_id"],
                    "message": t("Ya se está comprobando otro archivo. Espera a que acabe.")}
        _running.update(item_id=item_id, process=None, stop=False)
    state = _set(item_id, status="running", cancelled=False, percent=0, started_at=time.time(), finished_at=None,
                 message=None, error_lines=[], error_count=0, duration_s=duration_s, file=identity(path))
    try:
        threading.Thread(target=_run, args=(item_id, path, duration_s), name=f"decode-check-{item_id}",
                         daemon=True).start()
    except Exception as exc:  # noqa: BLE001 - a thread that can't start must not keep the only slot
        logger.warning("No se pudo lanzar la comprobación de descodificación de %s", path, exc_info=True)
        with _lock:
            _running.update(item_id=None, process=None, stop=False)
        return _set(item_id, status="failed", finished_at=time.time(),
                    message=t("No se pudo comprobar el archivo: {error}", error=texto_de_error(exc)))
    return state


def cancel(item_id: int) -> bool:
    """Stop this item's run. True when one was running."""
    with _lock:
        if _running["item_id"] != item_id:
            return False
        # Before ffmpeg has started there is no process yet: the worker sees `stop` and doesn't go on.
        _running["stop"] = True
        process = _running["process"]
        _state[item_id] = {**_state[item_id], "cancelled": True}
    _terminate(process)
    return True


def _terminate(process) -> None:
    if process is None:
        return
    try:
        process.terminate()
    except OSError:
        pass


def _run(item_id: int, path: str, duration_s: Optional[float]) -> None:
    errors: list[str] = []
    error_count = 0
    seen: dict[str, float] = {}
    process = None
    try:
        process = subprocess.Popen(command(path), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   errors="replace")
        with _lock:
            _running["process"] = process
            stop = _running["stop"]
        if stop:  # cancelled or shutting down while it was starting
            _terminate(process)

        def read_errors() -> None:
            nonlocal error_count
            for line in process.stderr:  # type: ignore[union-attr]
                line = line.strip()
                if not line:
                    continue
                error_count += 1
                if len(errors) < MAX_ERROR_LINES:
                    errors.append(line[:300])

        reader = threading.Thread(target=read_errors, daemon=True)
        reader.start()
        last = 0.0
        for line in process.stdout:  # type: ignore[union-attr]
            read_progress(line, seen)
            decoded_s = decoded_seconds(seen)
            if decoded_s is None:
                continue
            now = time.monotonic()
            if duration_s and now - last >= PROGRESS_EVERY_S:
                last = now
                _set(item_id, percent=min(99, int(decoded_s * 100 / duration_s)), error_count=error_count)
        returncode = process.wait()
        reader.join(timeout=5)
        if status(item_id).get("cancelled"):
            _set(item_id, status="cancelled", message=t("Comprobación cancelada."), finished_at=time.time())
            return
        result = verdict(returncode, errors, decoded_seconds(seen), duration_s)
        _set(item_id, **result, percent=100 if result["status"] == "ok" else status(item_id).get("percent", 0),
             error_lines=errors, error_count=error_count, finished_at=time.time())
    except Exception as exc:  # never leave a run stuck as «running», nor an ffmpeg behind it
        logger.warning("Comprobación de descodificación de %s fallida", path, exc_info=True)
        _terminate(process)
        _set(item_id, status="failed",
             message=t("No se pudo comprobar el archivo: {error}", error=texto_de_error(exc)),
             finished_at=time.time())
    finally:
        with _lock:
            _running.update(item_id=None, process=None, stop=False)


def file_of(conn, item_id: int) -> tuple[Optional[str], Optional[str]]:
    """The local file of a film or an episode, or None and why not (a series, a season, a full disc, no file).
    LookupError when there is no such item."""
    from .full_disc import is_full_disc
    from .library import get_library_item
    from .path_mapping import resolve_local_path, ruta_de_lectura
    row = get_library_item(conn, item_id)
    if not row:
        raise LookupError(item_id)
    row = dict(row)
    if row.get("item_type") not in ("movie", "episode"):
        return None, t("Solo se comprueba el archivo de una película o de un capítulo.")
    # The file the upload would read: a prepared copy that still exists, else the library's.
    chosen = ruta_de_lectura(row, conn=conn)
    path = resolve_local_path(chosen, conn=conn) or chosen
    if not path:
        return None, t("No se encuentra el archivo en el disco.")
    if is_full_disc(path):
        return None, t("Un disco completo no se comprueba así.")
    return path, None


def duration_of(path: str) -> Optional[float]:
    """The file's length in seconds from MediaInfo, for the progress; None when it can't be read."""
    from pathlib import Path
    from . import media_probe
    try:
        value = float(media_probe.first_track(media_probe.run_mediainfo_json(Path(path)), "General").get("Duration"))
    except (RuntimeError, OSError, TypeError, ValueError):
        return None
    return value if value > 0 else None


def stop_all() -> None:
    """At shutdown: don't leave an ffmpeg behind."""
    with _lock:
        if _running["item_id"] is not None:
            _running["stop"] = True
        process = _running["process"]
    _terminate(process)
