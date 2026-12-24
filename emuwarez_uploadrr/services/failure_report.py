"""El registro entero de una subida y el diagnóstico para un informe de fallo, sin claves y, con `ocultar`, sin rutas,
release, grupos ni el número de torrent de los enlaces a sus torrents."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Callable, Iterable, Optional

from ..database import get_setting_canonical
from . import trackers
from .path_mapping import is_windows_source
from .runtime_diagnostics import get_runtime_diagnostics
from .upload_execution.comun import _collect_secrets, redact_secrets
from .upload_execution.consultas import get_upload_job
from .uploadrr_contract import get_runtime_settings
from .uploadrr_events import reads_tracker_files, supports_config, supports_events
from .version_info import version_local

TAIL_LINES = 40
# append_upload_log guarda como mucho 8000 caracteres por línea: una de ese largo llegó cortada.
MAX_LINE_LENGTH = 8000
# Una ruta absoluta fuera de una URL; las de la API (`POST /api/uploads/12/retry`) no dicen nada de quien sube.
_PATH = re.compile(r"(?<![\w:/.~-])/(?!api/)[^\s'\"<>|,;)\]]+")
# Una ruta absoluta entre comillas, entera aunque lleve espacios (`'/mnt/Juan Perez/x'`).
_QUOTED_PATH = re.compile(r"'/(?!api/)[^'\n]*'|\"/(?!api/)[^\"\n]*\"")
_EXTENSION = re.compile(r"\.(?:mkv|mp4|avi|m2ts|ts|iso|wmv)$", re.IGNORECASE)
# Cualquier nombre de vídeo, también el de un capítulo que no es de la subida (sale en el registro sin su ruta).
_VIDEO_FILE = re.compile(r"[^\s/'\"<>]+\.(?:mkv|mp4|avi|m2ts|ts|iso|wmv)\b", re.IGNORECASE)
_SYMBOL = {"ok": "✓", "warning": "⚠", "error": "✗"}
# A tracker's torrent page or download link (`Torrent URL: https://…/torrents/12345`): its number says who uploaded
# what, and `_PATH` leaves URLs alone. The rest of a URL (host, API endpoint) stays: it helps to read the report.
_TORRENT_URL = re.compile(r"(\bhttps?://[^\s/'\"<>]+/(?:api/)?torrents?/(?:download/)?)\d+[^\s'\"<>|,;)\]]*",
                          re.IGNORECASE)


def _upload_names(job: Optional[dict]) -> tuple[set[str], set[str], set[str]]:
    """Rutas, nombres (con y sin extensión) y grupos de la subida y, en un pack, de cada fichero de su carpeta."""
    paths: set[str] = set()
    names: set[str] = set()
    for path in (job or {}).get("source_path"), (job or {}).get("prepared_path"), (job or {}).get("path"):
        if not path:
            continue
        p = Path(str(path))
        paths |= {str(p), str(p.parent)}
        names.add(p.name)
        if p.is_dir():
            names |= {f.name for f in p.rglob("*") if f.is_file()}
    names |= {_EXTENSION.sub("", n) for n in names}
    groups = {m.group(1) for n in names if (m := re.search(r"-([A-Za-z0-9]+)$", _EXTENSION.sub("", n)))}
    return {r for r in paths if r not in ("/", ".")}, {n for n in names if len(n) > 3}, groups


def _library_groups(conn: sqlite3.Connection, job: Optional[dict]) -> set[str]:
    """The release groups the library has now for the upload's item, and the one the upload (or the upload it copies)
    went up with: an error can name both (the original was replaced by another group's release,
    upload_queue.copy_source_changed_reason)."""
    job = job or {}
    groups: set[str] = set()
    snapshots = [job.get("nomenclature_snapshot_json")]
    if job.get("copia_de_job_id"):
        row = conn.execute("SELECT nomenclature_snapshot_json FROM upload_jobs WHERE id = ?",
                           (job["copia_de_job_id"],)).fetchone()
        snapshots.append(row[0] if row else None)
    for snapshot in snapshots:
        try:
            tag = (json.loads(snapshot or "{}") or {}).get("release_tag")
        except (ValueError, AttributeError):
            tag = None
        if str(tag or "").strip():
            groups.add(str(tag).strip())
    if job.get("library_item_id"):
        rows = conn.execute("SELECT DISTINCT release_group FROM library_items WHERE release_group IS NOT NULL "
                            "AND (id = ? OR parent_id = ?)", (job["library_item_id"], job["library_item_id"]))
        groups |= {str(r[0]).strip() for r in rows if str(r[0]).strip()}
    return groups


def _redactor(conn: sqlite3.Connection, job: Optional[dict], hide: bool,
              extra_paths: Iterable[str] = ()) -> Callable[[str], str]:
    """Lo que se aplica a cada texto antes de que salga: las claves siempre; con `ocultar`, lo que identifica al que sube."""
    secret_values = _collect_secrets(conn)
    # Las rutas conocidas enteras primero: con espacios (`La Peli (2020)/`), `_PATH` se pararía a medias.
    paths, names, release_groups = _upload_names(job)
    paths |= {r for r in extra_paths if r not in ("/", ".")}
    try:
        groups = [g for g in json.loads(get_setting_canonical(conn, "upload_tags") or "[]") if str(g).strip()]
    except ValueError:
        groups = []
    groups += sorted(release_groups | _library_groups(conn, job))
    # Longest first: with TEAM and TEAM-X, TEAM-X has to be tried first or «-X» would be left showing.
    groups = sorted({str(g).strip() for g in groups}, key=len, reverse=True)
    groups_pattern = (re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(str(g).strip()) for g in groups)
                                 + r")(?![A-Za-z0-9])", re.IGNORECASE) if groups else None)

    def redact(text: str) -> str:
        text = redact_secrets(text or "", secret_values)
        if not hide:
            return text
        text = _TORRENT_URL.sub(r"\1<id>", text)
        for path in sorted(paths, key=len, reverse=True):
            text = text.replace(path, "<ruta>")
        for name in sorted(names, key=len, reverse=True):
            text = text.replace(name, "<release>")
        text = _QUOTED_PATH.sub(lambda m: f"{m.group(0)[0]}<ruta>{m.group(0)[0]}", text)
        text = _PATH.sub("<ruta>", _VIDEO_FILE.sub("<release>", text))
        return groups_pattern.sub("<grupo>", text) if groups_pattern else text

    return redact


def _key_state(conn: sqlite3.Connection, tracker: trackers.Tracker) -> str:
    if trackers.hold_reason(conn, tracker):
        return "cerrado" if tracker.closed else "en pausa"
    return "con clave" if trackers.tiene_clave(conn, tracker) else "sin clave"


def _version() -> str:
    v = version_local()
    return f"eMuwarr {v['version']} (commit {v['commit_corto'] or 'sin sellar'})"


def _lines(conn: sqlite3.Connection, job_id: int, last: Optional[int] = None) -> list[sqlite3.Row]:
    if last is None:
        return conn.execute(
            "SELECT sequence, created_at, level, stream, message FROM upload_job_logs WHERE upload_job_id = ? "
            "ORDER BY sequence, id", (job_id,)).fetchall()
    rows = conn.execute(
        "SELECT sequence, created_at, level, stream, message FROM upload_job_logs WHERE upload_job_id = ? "
        "ORDER BY sequence DESC, id DESC LIMIT ?", (job_id, last)).fetchall()
    return rows[::-1]


def _header(conn: sqlite3.Connection, job: dict, redact: Callable[[str], str], hide: bool) -> list[str]:
    tracker = trackers.TRACKERS.get(job.get("tracker") or trackers.POR_DEFECTO)
    output = job.get("exit_code")
    header = [
        f"# {_version()}",
        f"# Subida {job['id']} · {tracker.nombre if tracker else job.get('tracker')} · estado {job.get('status')}"
        + (f" · código de salida {output}" if output is not None else ""),
    ]
    if job.get("error_message"):
        header.append(f"# Error: {redact(job['error_message'])}")
    first = conn.execute("SELECT MIN(sequence) FROM upload_job_logs WHERE upload_job_id = ?", (job["id"],)).fetchone()[0]
    # La limpieza nocturna deja solo las últimas líneas de las subidas terminadas sin fallo.
    if first and first > 1:
        header.append(f"# Registro recortado: faltan las {first - 1} primeras líneas")
    truncated = conn.execute(
        "SELECT COUNT(*) FROM upload_job_logs WHERE upload_job_id = ? AND length(message) >= ?",
        (job["id"], MAX_LINE_LENGTH)).fetchone()[0]
    if truncated:
        header.append(f"# {truncated} línea(s) cortadas a {MAX_LINE_LENGTH} caracteres")
    if hide:
        header.append("# Rutas, nombre del release y grupos ocultos")
    return header


def _format(row: sqlite3.Row, redact: Callable[[str], str]) -> str:
    return f"{row['created_at']} {row['level'].upper():<7} [{row['stream']}] {redact(row['message'])}"


def upload_log(conn: sqlite3.Connection, job_id: int, *, hide: bool = False) -> Optional[str]:
    """El registro entero de una subida como texto, con su cabecera; None si la subida no existe."""
    job = get_upload_job(job_id, conn=conn)
    if not job:
        return None
    redact = _redactor(conn, job, hide)
    rows = _lines(conn, job_id)
    lines = _header(conn, job, redact, hide) + [f"# {len(rows)} líneas", ""]
    lines += [_format(f, redact) for f in rows]
    return "\n".join(lines) + "\n"


def uploadrr_contract(uploadrr: Optional[str]) -> str:
    """What the Uploadrr checkout at `uploadrr` says it can do, and what an upload needs that it lacks."""
    if not supports_events(uploadrr):
        return "sin contrato de eventos (versión antigua)"
    needed = (("config por subida", supports_config(uploadrr)),
              ("ficheros de tracker por subida", reads_tracker_files(uploadrr)))
    line = ", ".join(["contrato de eventos"] + [name for name, has in needed if has])
    # «Not like this version's»: a checkout that reads the tracker files another way can be older or newer.
    missing = [name for name, has in needed if not has]
    return line + (f"; no como esta versión: {', '.join(missing)} (no se lanza ninguna subida)" if missing else "")


def diagnostics(conn: sqlite3.Connection, *, job_id: Optional[int] = None, hide: bool = True) -> Optional[str]:
    """Versión, contrato de Uploadrr, comprobaciones, trackers y, con `job_id`, el final de su registro.
    None si se pide una subida que no existe."""
    job = get_upload_job(job_id, conn=conn) if job_id is not None else None
    if job_id is not None and not job:
        return None
    checks = get_runtime_diagnostics()["checks"]
    # Las rutas que nombran las comprobaciones (CONFIG_DIR, la base, las raíces…), enteras aunque lleven espacios.
    # A library path from a Windows Radarr/Sonarr (`D:\\Media\\…`) too.
    paths = [r for c in checks for v in c["details"].values() for r in (v if isinstance(v, list) else [v])
             if isinstance(r, str) and (r.startswith("/") or is_windows_source(r))]
    redact = _redactor(conn, job, hide, paths)
    uploadrr = get_runtime_settings(conn)["uploadrr_path"]
    lines = [
        _version(),
        "Uploadrr: " + uploadrr_contract(uploadrr),
        "Trackers: " + ", ".join(f"{t.nombre} ({_key_state(conn, t)})"
                                 for t in trackers.TRACKERS.values()),
        "",
        "Comprobaciones:",
    ]
    lines += [f"{_SYMBOL.get(c['status'], '?')} {c['name']}: {redact(c['message'])}"
              for c in checks]
    if job:
        rows = _lines(conn, job["id"], TAIL_LINES)
        lines += ["", *_header(conn, job, redact, hide), f"# Últimas {len(rows)} líneas", ""]
        lines += [_format(f, redact) for f in rows]
    return "\n".join(lines) + "\n"
