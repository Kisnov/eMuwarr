"""Uploadrr CLI contract.

SAFETY CONTRACT:
- Never executes anything. Only builds argv lists and validates inputs.
- Never accepts a source_path — only prepared_path/applied_path.
- Never puts secrets (API keys) on the command line: Uploadrr reads them from the per-upload config.yaml the app writes
  (`--config`, see upload_execution/config.py), never from CLI args or env.
- shell=False always — callers must pass the returned list directly to
  subprocess, never join it into a string.

The base command (the rest of the flags are documented in build_uploadrr_emu_command):

    python upload.py <prepared_path> -tk EMU -mt "<title>" -tmdb <id> \
        -ua -c movie|tv -res <resolution> [-season Sxx] [-episode Exx]
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Optional, Sequence

from .. import i18n

# Uploadrr is bundled inside the Docker image as an internal dependency
# (like mediainfo/ffmpeg) — the user configures nothing. These defaults point
# at the in-image location and interpreter; both can still be overridden by a
# setting or an env var for local development.
DEFAULT_UPLOADRR_PYTHON = os.environ.get("UPLOADRR_PYTHON", sys.executable)

from ..constants import DEFAULT_UPLOADRR_PATH
from .full_disc import (DISC_IMAGE, disc_folder_root, dvd_lower_case_names, dvd_root, has_iso9660_volume,
                        is_dvd_image)
from ..database import get_setting_canonical
from .filesystem_apply import ensure_path_under_base

RUNTIME_EMU = "uploadrr_emu"

DEFAULT_TIMEOUT_SECONDS = 7200

VALID_CATEGORIES = ("movie", "tv")


def get_runtime_settings(conn: sqlite3.Connection) -> dict:
    """Resolve the Uploadrr runtime settings needed to build/validate a command."""
    timeout_raw = get_setting_canonical(conn, "uploadrr.timeout")
    try:
        timeout = int(timeout_raw) if timeout_raw else DEFAULT_TIMEOUT_SECONDS
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT_SECONDS

    return {
        # The environment decides, never the API: these two say which program is run. A value an older version stored
        # still counts without them (migration 13 stored the image's Python in every install).
        "uploadrr_path": (os.environ.get("UPLOADRR_PATH") or get_setting_canonical(conn, "uploadrr.path")
                          or DEFAULT_UPLOADRR_PATH),
        "python_path": (os.environ.get("UPLOADRR_PYTHON") or get_setting_canonical(conn, "uploadrr.python_path")
                        or DEFAULT_UPLOADRR_PYTHON),
        "timeout": timeout,
        "allowed_roots": get_allowed_roots(conn),
    }


DEFAULT_ALLOWED_ROOTS = ["/data"]


def get_allowed_roots(conn: sqlite3.Connection) -> list[str]:
    """Return the configured allowed roots for prepared_path checks.

    This is the folder(s) where THIS app's own container reaches the media,
    not necessarily the same path Radarr/Sonarr themselves report. Defaults
    to DEFAULT_ALLOWED_ROOTS ("/data") when `uploadrr.allowed_roots` has
    never been set — the same mount point convention used by Radarr/Sonarr's
    own generic docker-compose (see Settings > Acceso a la biblioteca),
    so a fresh install works without touching this setting. Set it
    explicitly to override (e.g. a split /movies + /tv layout), or to an
    empty list to fail closed and block real uploads entirely.
    """
    raw = get_setting_canonical(conn, "uploadrr.allowed_roots")
    if raw is None:
        return list(DEFAULT_ALLOWED_ROOTS)
    roots: list[str] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                roots = [str(r) for r in parsed if r]
        except (TypeError, ValueError):
            pass
    return roots


def path_within_allowed_roots(path: str, allowed_roots: list[str]) -> bool:
    """Return True if path resolves inside at least one allowed root.

    Returns False (never grants access) when allowed_roots is empty.
    """
    if not path or not allowed_roots:
        return False
    return any(ensure_path_under_base(path, root) for root in allowed_roots if root)


# Formato de la nomenclatura → `-t` de Uploadrr, que si no lo deduce del nombre (y «Charlotte's Web»
# pasaba por WEB-DL).
_UPLOADRR_TYPES = {
    "Full BluRay": "disc",
    "FBD": "disc",
    "FDVD": "disc",
    "BDRemux": "remux",
    "BDReMux": "remux",
    "BluRay": "encode",
    "MHD": "encode",
    "WEB-DL": "webdl",
    "WEBRip": "webrip",
    "WEBRIP": "webrip",
    "HDTV": "hdtv",
    "SD": "sd",
}


# El tipo con el que va una copia a un tracker que no tiene el suyo. «SD» solo existe en eMuwarez: en un UNIT3D sin él
# (N.O.B.S, Milnueve) un DVDRip es un «Encode», y que es SD ya lo dice su resolución (576p, 480p).
_SI_EL_TRACKER_NO_LO_TIENE = {"sd": "encode"}


def tipo_de_subida(release_format, tracker: Optional[str] = None) -> Optional[str]:
    """El `-t` de un formato de la nomenclatura; None si eMuwarez no tiene tipo para él. Con `tracker` (su nombre en
    Uploadrr: EMU, NOBS…), el tipo con el que va a ese: el suyo o, si no lo tiene, el que lo sustituye allí."""
    tipo = _UPLOADRR_TYPES.get(str(release_format or "").strip())
    if tipo and tracker:
        from ..integrations.emu import tiene_tipo
        otro = _SI_EL_TRACKER_NO_LO_TIENE.get(tipo)
        if otro and not tiene_tipo(tracker, tipo) and tiene_tipo(tracker, otro):
            return otro
    return tipo


def motivo_sin_tipo(tracker: str, release_format) -> Optional[str]:
    """Por qué `tracker` (su id) no puede recibir una copia de este formato; None si tiene su tipo (o el que lo
    sustituye allí: «SD» va como «Encode» a N.O.B.S y Milnueve) o no se sabe cuál es (eso lo dice su propia
    comprobación)."""
    from ..integrations.emu import tiene_tipo
    from .trackers import obtener
    destino = obtener(tracker)
    tipo = tipo_de_subida(release_format, destino.uploadrr)
    if not tipo or tiene_tipo(destino.uploadrr, tipo):
        return None
    return i18n.t("{tracker} no tiene el tipo «{format}»: esta copia no se puede subir ahí",
                  tracker=destino.nombre, format=release_format)


# Lo único que Uploadrr sube (src/videoprocessor.py::get_video): con otro formato acaba sin vídeo que subir.
EXTENSIONES_SUBIBLES = (".mkv", ".mp4", ".ts")
# A Blu-ray image (DISC_IMAGE) or a disc folder (full_disc.disc_folder_root: BDMV or VIDEO_TS) uploads as a full disc
# on its own (Uploadrr's videoprocessor._get_disc), never inside a pack. A DVD image doesn't: Uploadrr reads a DVD only
# as a folder.


def motivo_formato_no_subible(ruta: str | None, *, in_pack: bool = False) -> Optional[str]:
    """Por qué no se sube este fichero por su formato; None si es MKV, MP4, TS o, fuera de un pack, un ISO de Blu-ray
    o un fichero de una carpeta de disco (el disco entero). `ruta`, la local: un ISO se abre para ver si es un DVD."""
    ext = os.path.splitext(ruta or "")[1].lower()
    disc_folder = disc_folder_root(ruta) is not None
    if ext == DISC_IMAGE and is_dvd_image(ruta):
        return i18n.t("Es un DVD en ISO: Uploadrr solo sube un DVD como carpeta (VIDEO_TS). Extrae la imagen en una "
                      "carpeta y súbela desde ahí.")
    if ext == DISC_IMAGE and not in_pack and has_iso9660_volume(ruta):
        return i18n.t("Este ISO de Blu-ray lleva también un sistema de archivos ISO 9660, y BDInfo, que hace el informe "
                      "del disco para el tracker, solo lee una imagen UDF pura. Extrae la imagen en una carpeta (la que "
                      "tiene BDMV) y súbela desde ahí.")
    dvd = dvd_root(ruta)
    if dvd and not in_pack and (minusculas := dvd_lower_case_names(dvd)):
        return i18n.t("Este DVD tiene ficheros con el nombre en minúsculas ({files}): Uploadrr busca los de VIDEO_TS "
                      "en mayúsculas, como en el disco. Renómbralos en mayúsculas antes de subirlo.",
                      files=", ".join(minusculas[:3]) + ("…" if len(minusculas) > 3 else ""))
    if (ext in EXTENSIONES_SUBIBLES and not disc_folder) or ((ext == DISC_IMAGE or disc_folder) and not in_pack):
        return None
    if ext == DISC_IMAGE:
        return i18n.t("Es un ISO: una imagen de disco se sube sola, no dentro de un pack.")
    if dvd:
        return i18n.t("Es un DVD completo (carpeta VIDEO_TS): un disco se sube solo, no dentro de un pack.")
    if disc_folder:
        return i18n.t("Es un Blu-ray completo (carpeta BDMV): un disco se sube solo, no dentro de un pack.")
    return i18n.t("Es un {format}: Uploadrr solo sube MKV, MP4 y TS. Conviértelo a MKV antes de subirlo.",
                  format=ext.lstrip(".").upper() or i18n.t("archivo sin extensión"))


def _format_season(value) -> str:
    if isinstance(value, int):
        return f"S{value:02d}"
    return str(value)


def _format_episode(value) -> str:
    if isinstance(value, int):
        return f"E{value:02d}"
    return str(value)


# Uploadrr's `-res` argument is an argparse `choices=[...]` field: any value
# outside that set makes upload.py abort before it starts. legacy.py guarded
# against this with uploadrr_resolution() (regex → `\d+p` or "other"); we
# replicate that here so the contract is robust by construction, not just by
# convention on whatever upstream stored in proposal.resolution.
_UPLOADRR_RES_CHOICES = {
    "2160p", "1080p", "1080i", "720p", "576p", "576i",
    "540p", "480p", "480i", "8640p", "4320p", "other",
}


def _normalize_resolution(value: str) -> str:
    """Coerce an arbitrary resolution string into a value Uploadrr `-res` accepts.

    Returns "" when there is no resolution to pass (caller then omits `-res`
    entirely and lets Uploadrr auto-detect). A non-empty but unrecognized
    value collapses to "other" — matching legacy.py::uploadrr_resolution.
    """
    if not value:
        return ""
    text = str(value).strip().lower()
    if text in _UPLOADRR_RES_CHOICES:
        return text
    m = re.match(r"(\d+p)", text)
    if m and m.group(1) in _UPLOADRR_RES_CHOICES:
        return m.group(1)
    return "other"


# Por debajo de 720p, eMuwarez solo acepta la subida con el aviso de que es temporal: Uploadrr lo pone arriba de
# la descripción con -avbc (el texto vive allí, en src/utils/descgen.py::AVISO_BAJA_CALIDAD).
AVISO_BAJA_CALIDAD_FLAG = "-avbc"
_ALTURA_MINIMA_SIN_AVISO = 720


def pide_aviso_baja_calidad(resolution) -> bool:
    """Si la resolución es de menos de 720p (480p, 576i, SD…). Vacía o sin número que leer, no: mejor sin aviso
    que ponérselo a un 1080p."""
    text = str(resolution or "").strip().lower()
    if text == "sd":
        return True
    m = re.match(r"(\d{3,4})[pi]?$", text)
    return bool(m) and int(m.group(1)) < _ALTURA_MINIMA_SIN_AVISO


def build_uploadrr_emu_command(
    *,
    python_path: str,
    uploadrr_script_path: str,
    prepared_path: str,
    torrent_name: Optional[str],
    tmdb_id: Optional[int | str] = None,
    category: str,
    resolution: str = "",
    season: Optional[int | str] = None,
    episode: Optional[int | str] = None,
    release_format: Optional[str] = None,
    reanudar: bool = False,
    anonimo: bool = False,
    personal_release: bool = False,
    solo_cliente: Optional[int | str] = None,
    base_desde: Optional[str | Sequence[str]] = None,
    eventos: Optional[str] = None,
    config: Optional[str] = None,
    tracker_files: Optional[str] = None,
    tracker: str = "EMU",
    variante: Optional[str] = None,
    descripcion: Optional[str] = None,
    sin_buscar_duplicados: bool = False,
    grupo: Optional[str] = None,
    trailer: Optional[str] = None,
) -> list[str]:
    """Build the real Uploadrr argv. Always a list[str], never a shell string.

    `tracker` es su nombre en Uploadrr (`services.trackers.Tracker.uploadrr`: EMU, NOBS…), el `-tk`. Una
    subida va a un solo tracker: cada uno es su propio trabajo.

    `solo_cliente` (el id del torrent en eMuwarez) añade `--resume --solo-cliente <id>`: Uploadrr no sube nada,
    solo baja el .torrent firmado de ese id y lo vuelve a añadir a qBittorrent, que lo comprueba.

    `base_desde` («EMU:<id>», el tracker en Uploadrr y el id del torrent en él, o «QBIT:<info-hash>» del torrent en
    qBittorrent; uno o varios, en orden) añade `--resume` y un `--base-desde <valor>` por cada uno: el mismo contenido
    ya está subido y en su `tmp/<nombre>` ya no queda un BASE.torrent reutilizable, así que Uploadrr lo hace con el
    primero de esos torrents que consiga (mismas piezas, sin hashear) en vez de crear otro que no se podría sembrar junto.

    `release_format` is the nomenclature's source code (WEB-DL, BDRemux…), sent as `-t`.

    Without `torrent_name` there is no `-mt`: a tracker with Uploadrr's naming (trackers.NAMING_UPLOADRR) gets the
    name Uploadrr makes, written the way its file's `naming` says.

    `grupo`, for those trackers, is the group that name carries: `-g <grupo>`, or `-g0` when it is "" (none). None
    adds neither, and Uploadrr guesses the group from the file name (tracker_rules.uploadrr_group).

    `reanudar` añade `--resume`: Uploadrr conserva y reutiliza lo que dejó hecho en su `tmp/<nombre>` (capturas,
    torrent). Sin él lo borra al empezar, para no mezclar un torrent o unas capturas de otra versión del fichero.

    `anonimo` / `personal_release` añaden `-a` / `-pr` (services/tracker_options.py decide cuándo).

    `eventos` añade `--eventos <ruta absoluta>`: Uploadrr escribe ahí un evento JSON por línea (uploadrr_events.py).
    Es una bandera global: va tras la ruta del vídeo, con las demás.

    `config` añade `--config <ruta absoluta>`: Uploadrr lee ese config.yaml (el de esta subida) en vez del suyo.
    También es global.

    `tracker_files` adds `--tracker-files <absolute folder>`, global too: Uploadrr reads every tracker's file from
    that folder (this upload's copy of the ones the app read when it started) and none from its own `data/trackers`.

    Una `resolution` de menos de 720p añade `-avbc` (ver pide_aviso_baja_calidad), solo para eMuwarez: el aviso es
    una norma suya.

    `variante` (la de services/tracker_rules.py: anime, latino, anime_catalan) añade `--variante <v>`: Uploadrr
    elige con ella la categoría del tracker (MOVIE_ANIME…). Sin ella, la de siempre.

    `descripcion` (la ruta del fichero con la descripción propia de la subida) añade `-df <ruta absoluta>`: Uploadrr
    la pone tras el tráiler y antes de las capturas y la firma.

    `trailer` (the YouTube id pasted in the Resumen) adds `--youtube=<id>`: Uploadrr puts it in the description
    instead of TMDb's or AniList's trailer.

    `sin_buscar_duplicados` añade `-sdc`: «Subir igualmente» de una subida que falló por duplicado. Es global.

    Only accepts prepared_path (or applied_path passed as prepared_path by
    the caller) — there is intentionally no source_path parameter, so the
    original library file can never be passed to this builder by mistake.
    """
    cmd: list[str] = [
        python_path,
        uploadrr_script_path,
        prepared_path,
        "-tk", tracker,
    ]
    if torrent_name:
        cmd += ["-mt", torrent_name]
    if tmdb_id:
        cmd += ["-tmdb", str(tmdb_id)]
    cmd += ["-ua", "-c", "tv" if category == "tv" else "movie"]
    aviso = tracker == "EMU" and pide_aviso_baja_calidad(resolution)
    resolution = _normalize_resolution(resolution)
    if resolution:
        cmd += ["-res", resolution]
    if aviso:
        cmd.append(AVISO_BAJA_CALIDAD_FLAG)
    # La temporada 0 (especiales) también cuenta: «if season» la perdía.
    if season is not None and season != "":
        cmd += ["-season", _format_season(season)]
    if episode is not None and episode != "":
        cmd += ["-episode", _format_episode(episode)]
    release_type = tipo_de_subida(release_format, tracker)
    if release_type:
        cmd += ["-t", release_type]
    if grupo is not None:
        cmd += ["-g", grupo] if grupo.strip() else ["-g0"]
    # Un pack es una carpeta: sin -fd, Uploadrr cambia una carpeta con un
    # solo vídeo por ese fichero y el torrent se llama como él, no como el release.
    if season is not None and season != "" and (episode is None or episode == ""):
        cmd.append("-fd")
    if sin_buscar_duplicados:
        cmd.append("-sdc")
    if anonimo:
        cmd.append("-a")
    if personal_release:
        cmd.append("-pr")
    cmd += argv_variante(variante)
    if descripcion:
        cmd += ["-df", os.path.abspath(descripcion)]
    if trailer:
        cmd.append(f"--youtube={trailer}")  # with "=": a YouTube id can start with "-"
    if reanudar or solo_cliente or base_desde:
        cmd.append("--resume")
    if solo_cliente:
        cmd += ["--solo-cliente", str(solo_cliente)]
    elif base_desde:
        for fuente in [base_desde] if isinstance(base_desde, str) else base_desde:
            cmd += ["--base-desde", fuente]
    if eventos:
        cmd += ["--eventos", os.path.abspath(eventos)]
    if config:
        cmd += ["--config", os.path.abspath(config)]
    if tracker_files:
        cmd += ["--tracker-files", os.path.abspath(tracker_files)]
    return cmd


def argv_variante(variante: Optional[str]) -> list[str]:
    """`--variante <v>` para Uploadrr, o nada si es la categoría normal. Va con las banderas del ítem, como `-c`."""
    return ["--variante", variante] if variante else []


def render_command_preview(command: list[str]) -> str:
    """Render an argv list as a human-readable, quoted command line."""
    return " ".join(f'"{a}"' if " " in a else a for a in command)


def redact_uploadrr_command(command: list[str], secrets: Optional[list[str]] = None) -> list[str]:
    """Return a redacted copy of an argv list.

    Uploadrr never receives API keys as CLI args (they live only in its
    own config.yaml), so this is a defensive second layer in case a secret
    value ever leaks into an unrelated field (e.g. a torrent_name).
    """
    secrets = [s for s in (secrets or []) if s and len(s) > 3]
    redacted = []
    for arg in command:
        value = arg
        for secret in secrets:
            if secret in value:
                value = value.replace(secret, "***REDACTED***")
        redacted.append(value)
    return redacted


def validate_uploadrr_emu_contract(
    *,
    prepared_path: str,
    torrent_name: str,
    tmdb_id: Optional[int | str],
    category: str,
    resolution: str,
    allowed_roots: list[str],
    python_path: str,
    uploadrr_script_path: str,
) -> dict:
    """Validate all preconditions for building/using an Uploadrr command.

    Never executes anything. Returns {"valid", "errors", "warnings"}.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not prepared_path:
        errors.append(i18n.t("No hay una ruta preparada (prepared_path/applied_path) para Uploadrr."))
    elif not path_within_allowed_roots(prepared_path, allowed_roots):
        errors.append(i18n.t("La ruta preparada está fuera de los allowed_roots configurados: {path}",
                             path=prepared_path))

    if not torrent_name or not torrent_name.strip():
        errors.append(i18n.t("Falta el título (torrent_name) requerido para -mt."))

    if not tmdb_id:
        warnings.append(i18n.t("No hay tmdb_id asociado; el comando real no incluirá -tmdb."))

    if category not in VALID_CATEGORIES:
        errors.append(i18n.t("category inválida para Uploadrr: {category} (debe ser movie|tv).", category=repr(category)))

    if not resolution:
        warnings.append(i18n.t("No hay resolución configurada; el comando real no incluirá -res."))

    if not python_path:
        errors.append(i18n.t("uploadrr.python_path no configurado."))
    elif not Path(python_path).exists():
        errors.append(i18n.t("uploadrr.python_path no existe: {path}", path=python_path))

    if not uploadrr_script_path:
        errors.append(i18n.t("uploadrr.path no configurado."))
    elif not Path(uploadrr_script_path).exists():
        errors.append(i18n.t("Script de Uploadrr no encontrado: {path}", path=uploadrr_script_path))

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings}


__all__ = [
    "RUNTIME_EMU",
    "DEFAULT_TIMEOUT_SECONDS",
    "VALID_CATEGORIES",
    "get_runtime_settings",
    "get_allowed_roots",
    "path_within_allowed_roots",
    "build_uploadrr_emu_command",
    "argv_variante",
    "render_command_preview",
    "redact_uploadrr_command",
    "validate_uploadrr_emu_contract",
]
