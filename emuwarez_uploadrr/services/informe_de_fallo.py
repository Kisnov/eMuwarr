"""El registro entero de una subida y el diagnóstico para un informe de fallo, sin claves y, con `ocultar`, sin rutas,
release ni grupos."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Callable, Iterable, Optional

from ..database import get_setting_canonical
from . import trackers
from .runtime_diagnostics import get_runtime_diagnostics
from .upload_execution.comun import _collect_secrets, redact_secrets
from .upload_execution.consultas import get_upload_job
from .uploadrr_contract import get_runtime_settings
from .uploadrr_eventos import admite_config, admite_eventos
from .version_info import version_local

LINEAS_DEL_FINAL = 40
# append_upload_log guarda como mucho 8000 caracteres por línea: una de ese largo llegó cortada.
LARGO_MAXIMO_DE_LINEA = 8000
# Una ruta absoluta fuera de una URL; las de la API (`POST /api/uploads/12/retry`) no dicen nada de quien sube.
_RUTA = re.compile(r"(?<![\w:/.~-])/(?!api/)[^\s'\"<>|,;)\]]+")
# Una ruta absoluta entre comillas, entera aunque lleve espacios (`'/mnt/Juan Perez/x'`).
_RUTA_ENTRE_COMILLAS = re.compile(r"'/(?!api/)[^'\n]*'|\"/(?!api/)[^\"\n]*\"")
_EXTENSION = re.compile(r"\.(?:mkv|mp4|avi|m2ts|ts|iso|wmv)$", re.IGNORECASE)
# Cualquier nombre de vídeo, también el de un capítulo que no es de la subida (sale en el registro sin su ruta).
_FICHERO_DE_VIDEO = re.compile(r"[^\s/'\"<>]+\.(?:mkv|mp4|avi|m2ts|ts|iso|wmv)\b", re.IGNORECASE)
_SIMBOLO = {"ok": "✓", "warning": "⚠", "error": "✗"}


def _nombres_de_la_subida(job: Optional[dict]) -> tuple[set[str], set[str], set[str]]:
    """Rutas, nombres (con y sin extensión) y grupos de la subida y, en un pack, de cada fichero de su carpeta."""
    rutas: set[str] = set()
    nombres: set[str] = set()
    for ruta in (job or {}).get("source_path"), (job or {}).get("prepared_path"), (job or {}).get("path"):
        if not ruta:
            continue
        p = Path(str(ruta))
        rutas |= {str(p), str(p.parent)}
        nombres.add(p.name)
        if p.is_dir():
            nombres |= {f.name for f in p.rglob("*") if f.is_file()}
    nombres |= {_EXTENSION.sub("", n) for n in nombres}
    grupos = {m.group(1) for n in nombres if (m := re.search(r"-([A-Za-z0-9]+)$", _EXTENSION.sub("", n)))}
    return {r for r in rutas if r not in ("/", ".")}, {n for n in nombres if len(n) > 3}, grupos


def _tapador(conn: sqlite3.Connection, job: Optional[dict], ocultar: bool,
             rutas_extra: Iterable[str] = ()) -> Callable[[str], str]:
    """Lo que se aplica a cada texto antes de que salga: las claves siempre; con `ocultar`, lo que identifica al que sube."""
    secretos = _collect_secrets(conn)
    # Las rutas conocidas enteras primero: con espacios (`La Peli (2020)/`), `_RUTA` se pararía a medias.
    rutas, nombres, grupos_del_release = _nombres_de_la_subida(job)
    rutas |= {r for r in rutas_extra if r not in ("/", ".")}
    try:
        grupos = [g for g in json.loads(get_setting_canonical(conn, "upload_tags") or "[]") if str(g).strip()]
    except ValueError:
        grupos = []
    grupos += sorted(grupos_del_release)
    patron_grupos = (re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(str(g).strip()) for g in grupos)
                                + r")(?![A-Za-z0-9])", re.IGNORECASE) if grupos else None)

    def tapar(texto: str) -> str:
        texto = redact_secrets(texto or "", secretos)
        if not ocultar:
            return texto
        for ruta in sorted(rutas, key=len, reverse=True):
            texto = texto.replace(ruta, "<ruta>")
        for nombre in sorted(nombres, key=len, reverse=True):
            texto = texto.replace(nombre, "<release>")
        texto = _RUTA_ENTRE_COMILLAS.sub(lambda m: f"{m.group(0)[0]}<ruta>{m.group(0)[0]}", texto)
        texto = _RUTA.sub("<ruta>", _FICHERO_DE_VIDEO.sub("<release>", texto))
        return patron_grupos.sub("<grupo>", texto) if patron_grupos else texto

    return tapar


def _version() -> str:
    v = version_local()
    return f"eMuwarr {v['version']} (commit {v['commit_corto'] or 'sin sellar'})"


def _lineas(conn: sqlite3.Connection, job_id: int, ultimas: Optional[int] = None) -> list[sqlite3.Row]:
    if ultimas is None:
        return conn.execute(
            "SELECT sequence, created_at, level, stream, message FROM upload_job_logs WHERE upload_job_id = ? "
            "ORDER BY sequence, id", (job_id,)).fetchall()
    filas = conn.execute(
        "SELECT sequence, created_at, level, stream, message FROM upload_job_logs WHERE upload_job_id = ? "
        "ORDER BY sequence DESC, id DESC LIMIT ?", (job_id, ultimas)).fetchall()
    return filas[::-1]


def _cabecera(conn: sqlite3.Connection, job: dict, tapar: Callable[[str], str], ocultar: bool) -> list[str]:
    tracker = trackers.TRACKERS.get(job.get("tracker") or trackers.POR_DEFECTO)
    salida = job.get("exit_code")
    cabecera = [
        f"# {_version()}",
        f"# Subida {job['id']} · {tracker.nombre if tracker else job.get('tracker')} · estado {job.get('status')}"
        + (f" · código de salida {salida}" if salida is not None else ""),
    ]
    if job.get("error_message"):
        cabecera.append(f"# Error: {tapar(job['error_message'])}")
    primera = conn.execute("SELECT MIN(sequence) FROM upload_job_logs WHERE upload_job_id = ?", (job["id"],)).fetchone()[0]
    # La limpieza nocturna deja solo las últimas líneas de las subidas terminadas sin fallo.
    if primera and primera > 1:
        cabecera.append(f"# Registro recortado: faltan las {primera - 1} primeras líneas")
    cortadas = conn.execute(
        "SELECT COUNT(*) FROM upload_job_logs WHERE upload_job_id = ? AND length(message) >= ?",
        (job["id"], LARGO_MAXIMO_DE_LINEA)).fetchone()[0]
    if cortadas:
        cabecera.append(f"# {cortadas} línea(s) cortadas a {LARGO_MAXIMO_DE_LINEA} caracteres")
    if ocultar:
        cabecera.append("# Rutas, nombre del release y grupos ocultos")
    return cabecera


def _formato(fila: sqlite3.Row, tapar: Callable[[str], str]) -> str:
    return f"{fila['created_at']} {fila['level'].upper():<7} [{fila['stream']}] {tapar(fila['message'])}"


def registro_de_subida(conn: sqlite3.Connection, job_id: int, *, ocultar: bool = False) -> Optional[str]:
    """El registro entero de una subida como texto, con su cabecera; None si la subida no existe."""
    job = get_upload_job(job_id, conn=conn)
    if not job:
        return None
    tapar = _tapador(conn, job, ocultar)
    filas = _lineas(conn, job_id)
    lineas = _cabecera(conn, job, tapar, ocultar) + [f"# {len(filas)} líneas", ""]
    lineas += [_formato(f, tapar) for f in filas]
    return "\n".join(lineas) + "\n"


def diagnostico(conn: sqlite3.Connection, *, job_id: Optional[int] = None, ocultar: bool = True) -> Optional[str]:
    """Versión, contrato de Uploadrr-EMU, comprobaciones, trackers y, con `job_id`, el final de su registro.
    None si se pide una subida que no existe."""
    job = get_upload_job(job_id, conn=conn) if job_id is not None else None
    if job_id is not None and not job:
        return None
    checks = get_runtime_diagnostics()["checks"]
    # Las rutas que nombran las comprobaciones (CONFIG_DIR, la base, las raíces…), enteras aunque lleven espacios.
    rutas = [r for c in checks for v in c["details"].values() for r in (v if isinstance(v, list) else [v])
             if isinstance(r, str) and r.startswith("/")]
    tapar = _tapador(conn, job, ocultar, rutas)
    uploadrr = get_runtime_settings(conn)["uploadrr_path"]
    lineas = [
        _version(),
        "Uploadrr-EMU: " + (("contrato de eventos" + (" y config por subida" if admite_config(uploadrr) else ""))
                            if admite_eventos(uploadrr) else "sin contrato de eventos (versión antigua)"),
        "Trackers: " + ", ".join(f"{t.nombre} ({'con clave' if trackers.tiene_clave(conn, t) else 'sin clave'})"
                                 for t in trackers.TRACKERS.values()),
        "",
        "Comprobaciones:",
    ]
    lineas += [f"{_SIMBOLO.get(c['status'], '?')} {c['name']}: {tapar(c['message'])}"
               for c in checks]
    if job:
        filas = _lineas(conn, job["id"], LINEAS_DEL_FINAL)
        lineas += ["", *_cabecera(conn, job, tapar, ocultar), f"# Últimas {len(filas)} líneas", ""]
        lineas += [_formato(f, tapar) for f in filas]
    return "\n".join(lineas) + "\n"
