"""Los trackers a los que sube eMuwarr.

Cada fila que es de un tracker (una subida, una petición, el catálogo, «Tus subidas», el historial del perfil) lleva
su id en la columna `tracker`. eMuwarez (`emu`) es el valor por defecto de esa columna: quien solo usa eMuwarez no ve
ningún cambio.

Each tracker is one file, `uploadrr/data/trackers/<X>.json` (services/tracker_definition.py says what it holds), read
once when this module is imported: a new tracker is a new file, not a row here. A file that can't be read stops the
app with the reason; it never starts with a tracker missing or half-read.
"""
from __future__ import annotations

import functools
import logging
import stat
from dataclasses import dataclass
from pathlib import Path

from ..constants import DEFAULT_UPLOADRR_PATH
from ..i18n import t
from . import tracker_definition

logger = logging.getLogger("emuwarez.trackers")

@dataclass(frozen=True)
class Tracker:
    id: str               # lo que se guarda en la columna `tracker`; corto y para siempre
    nombre: str           # lo que ve el usuario
    url: str              # origen fijo: si el tracker cambia de dominio, se cambia en su fichero
    plataforma: str       # "unit3d": habla con integrations/cliente_unit3d.py
    prefijo_ajustes: str  # espacio de nombres de sus ajustes: `emu` → emu.api_key, emu.username…
    uploadrr: str         # su nombre en Uploadrr: `-tk`, TRACKERS.<uploadrr> y src/trackers/<uploadrr>.py
    hosts_imagen: tuple[str, ...] = ()  # los `allowed_imghosts` de su clase en Uploadrr; vacío: cualquiera
    # What it refuses besides the language (tracker_rules.rules_for_upload): release groups, series, low resolutions.
    banned_groups: tuple[str, ...] = ()
    movies_only: bool = False
    min_resolution: int = 0  # lowest video height it takes (1080 → 1080p/1080i and up); 0: any
    # Which language rules apply (services/tracker_rules.py): EMU_RULES, SPANISH_RULES, ENGLISH_RULES or LATIN_RULES.
    language_rules: str = "spanish"
    accepts_catalan: bool = False  # Catalan (or Valencian) audio is enough, without Castilian
    latino_category: bool = False  # Latin American Spanish without Castilian goes to its own categories (`latino`)
    accepts_vose: bool = True  # Spanish subtitles alone are enough; False: Castilian or Latino audio is required
    # Another resolution lives beside what is there (emu_catalog.conclusion_duplicados): a higher one is never a trump.
    # True: a copy below 1080 is still compared with a 1080p (or 1080i), since the tracker takes it only when there
    # is no 1080p (Milnueve's 720p «solo si no hay 1080p»).
    prefers_1080: bool = False
    # The same for series only (N.O.B.S: 720p for series, «1080p si existe»; no minimum for films).
    prefers_1080_series: bool = False
    # The upload's name on the tracker: NAMING_EMU, eMuwarez's (sent as `-mt`), or NAMING_UPLOADRR, the one Uploadrr
    # makes (its tracker class's `edit_name`, or the standard English name). The uploads-folder file keeps eMuwarez's.
    naming: str = "emu"
    # Upload types (Uploadrr's `-t`) that must carry a release group on this tracker: without one the app refuses them.
    group_required_types: tuple[str, ...] = ()
    # Its ids were read from its upload form (docs/trackers-ids.md). False: they weren't, so nothing is uploaded there
    # (para_subir, motivo_para_no_subir) until they are checked; its key, catalog and profile still work.
    ids_checked: bool = True
    # Its UNIT3D serves /api/requests/filter. False (OnlyEncodes+ answers 404 «route not found»): the requests sync skips it.
    has_requests_api: bool = True

    def clave(self, nombre: str) -> str:
        """La clave en la tabla `settings` del ajuste `nombre` de este tracker: `api_key` → `emu.api_key`."""
        return f"{self.prefijo_ajustes}.{nombre}"


EMU_RULES, SPANISH_RULES, ENGLISH_RULES, LATIN_RULES = tracker_definition.LANGUAGE_RULES
NAMING_EMU, NAMING_UPLOADRR = tracker_definition.NAMING_STYLES
_EMU_ID, _EMU_FILE = "emu", "EMU.json"


# What was said of the folders of tracker files when this module was imported (one left out, or the files read from
# another place than the app's own copy). The app's log doesn't exist yet at that point (the lines only reach
# stderr), so log_import_warnings says them again once it does.
_SAID_AT_IMPORT: list[str] = []
# Where Uploadrr is, for the package installed without its own copy of the files: the configured one, then the image's.
_UPLOADRR_ROOTS = (Path(DEFAULT_UPLOADRR_PATH), Path("/opt/Uploadrr"))


def _say(line: str, said: list[str] | None) -> None:
    logger.warning(line)
    if said is not None:
        said.append(line)


def _mode(path: Path) -> int | None:
    """The file type of `path`, None when there is nothing there. An answer the system refuses (no permission to
    look) is an error on every Python: since 3.14 `Path.is_file` and `is_dir` say False for it, and the folder would
    be left out without a word."""
    try:
        return path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None


def _is_file(path: Path) -> bool:
    mode = _mode(path)
    return mode is not None and stat.S_ISREG(mode)


def _is_dir(path: Path) -> bool:
    mode = _mode(path)
    return mode is not None and stat.S_ISDIR(mode)


def _first_readable(roots: tuple[Path, ...], said: list[str] | None = None) -> Path:
    """Of the Uploadrr folders in `roots`, the `data/trackers` of the first this version reads whole, eMuwarez's file
    and every other. They are looked at in order and only as far as needed: a later folder that can't even be opened
    never matters when an earlier one is good. With none readable, the first that has eMuwarez's file (load_trackers
    then says what is wrong with it). A folder passed over is logged with the reason (and kept in `said`): the app
    then runs with another copy of the files, and nothing else would say so."""
    def pass_over(candidate: Path, reason: object) -> None:
        _say(f"Los ficheros de tracker de {candidate} no se usan: {reason}", said)

    candidates = list(dict.fromkeys(root / "data" / "trackers" for root in roots))
    fallback = None
    for candidate in candidates:
        try:
            if not _is_file(candidate / _EMU_FILE):
                continue
            fallback = fallback or candidate
            definitions = tracker_definition.load_all(candidate)
        except (OSError, tracker_definition.DefinitionError) as exc:  # no permission to look, or a file it can't use
            pass_over(candidate, exc)
            continue
        if any(d["site"]["id"] == _EMU_ID for d in definitions):
            return candidate
        pass_over(candidate, "falta el de eMuwarez")
    return fallback or candidates[0]


@functools.lru_cache(maxsize=1)
def definitions_dir() -> Path:
    """Where the tracker files are: the `uploadrr/data/trackers` next to this package (the checkout's, or the copy
    the Dockerfile puts there), of this app's own commit. When that folder is there it is the only one read, whatever
    it holds: the address each tracker's key is sent to comes from these files, so a mistake in the app's copy stops
    the app and never hands the choice to a folder someone else may write (`/opt/Uploadrr/data` in the image is open
    to every user). Only the package installed alone, with no copy of its own, reads Uploadrr's: the first of
    `_UPLOADRR_ROOTS` it reads whole (`UPLOADRR_PATH` can point at an older or newer Uploadrr whose files this
    version doesn't read), and the log says which. The Uploadrr an upload is launched with (`uploadrr.path`) can be
    yet another: it must have the same file for that tracker (upload_execution.config.check_tracker_file)."""
    own = Path(__file__).resolve().parents[2] / "uploadrr" / "data" / "trackers"
    if _is_dir(own):
        return own
    chosen = _first_readable(_UPLOADRR_ROOTS, _SAID_AT_IMPORT)
    _say(f"Los ficheros de tracker se leen de {chosen}: esta instalación no trae su copia", _SAID_AT_IMPORT)
    return chosen


def log_import_warnings() -> None:
    """What was said of the folders of tracker files at import, said once in the app's log (web/app.py calls it when
    the log is set up): until then the warning only reached stderr, where `/api/logs` and app.log don't look."""
    while _SAID_AT_IMPORT:
        logger.warning(_SAID_AT_IMPORT.pop(0))


def from_definition(definition: dict) -> Tracker:
    """The row of a tracker file (services/tracker_definition.py), already validated."""
    site, rules = definition["site"], definition["rules"]
    return Tracker(
        id=site["id"], nombre=site["name"], url=site["url"], plataforma=site["platform"],
        prefijo_ajustes=site["id"], uploadrr=definition["tracker"], hosts_imagen=definition["image_hosts"],
        banned_groups=rules["banned_groups"], movies_only=rules["movies_only"],
        min_resolution=rules["min_resolution"], language_rules=rules["language"],
        accepts_catalan=rules["accepts_catalan"], latino_category=rules["latino_category"],
        accepts_vose=rules["accepts_vose"], prefers_1080=rules["prefers_1080"],
        prefers_1080_series=rules["prefers_1080_series"], naming=definition["naming"]["style"],
        group_required_types=rules["group_required_types"], ids_checked=site["ids_checked"],
        has_requests_api=site["requests_api"])


def load_trackers(directory: Path | None = None, raw: dict[str, bytes] | None = None) -> dict[str, Tracker]:
    """Every tracker with a file, by id and in the order they are listed everywhere. Without eMuwarez's nothing
    works (the library's own columns and every default are its): an error that says so, never a half-read list.
    With `raw`, each file's bytes as they were read are left in it under the file's name."""
    directory = directory or definitions_dir()
    trackers = {row.id: row for row in map(from_definition, tracker_definition.load_all(directory, raw))}
    if _EMU_ID not in trackers:
        raise tracker_definition.DefinitionError(f"No eMuwarez tracker file ({_EMU_FILE}) in {directory}")
    return trackers


# Each tracker file as it was read to build TRACKERS, by its name: what file_as_read gives.
_FILES: dict[str, bytes] = {}
TRACKERS: dict[str, Tracker] = load_trackers(raw=_FILES)
EMU = TRACKERS[_EMU_ID]
# `trackers.NOBS`, `trackers.MNV`…: each one also by its Uploadrr name, as when they were written here.
globals().update({t.uploadrr: t for t in TRACKERS.values() if t.uploadrr not in globals()})

# El de las filas de antes de que hubiera varios, y el de toda llamada que aún no dice cuál.
POR_DEFECTO = EMU.id


def file_as_read(tracker: Tracker) -> bytes | None:
    """The bytes of `tracker`'s file as the app read them when it started, which its rules, names and ids come from
    (None for a row that came from no file). An upload is launched only with an Uploadrr that has those same bytes
    (upload_execution.config.check_tracker_file): the file on disk can have changed since, and the app hasn't."""
    return _FILES.get(f"{tracker.uploadrr}.json")


def obtener(tracker_id: str) -> Tracker:
    """El tracker con ese id; un id desconocido es un error de programación, no un dato que se pueda callar."""
    try:
        return TRACKERS[tracker_id]
    except KeyError:
        raise ValueError(f"Tracker desconocido: {tracker_id!r}") from None


def nombre_de(uploadrr: str) -> str:
    """El nombre que ve el usuario del tracker con ese nombre en Uploadrr (EMU, NOBS…); si no se conoce, el
    mismo código."""
    return next((t.nombre for t in TRACKERS.values() if t.uploadrr == uploadrr), uploadrr)


def tiene_clave(conn, tracker: Tracker) -> bool:
    """Si su clave de API está puesta en Configuración (`<prefijo>.api_key`)."""
    from .settings import ajuste_de_tracker  # settings importa este módulo: aquí, no arriba
    return bool((ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip())


def with_key(conn) -> list[Tracker]:
    """The trackers whose account the app can read: eMuwarez always, the others with their key set. Unlike para_subir,
    a tracker whose ids are not checked yet is here, so its existing uploads keep being read."""
    return [t for t in TRACKERS.values() if t is EMU or tiene_clave(conn, t)]


def para_subir(conn) -> list[Tracker]:
    """Los trackers a los que se puede subir ahora: eMuwarez siempre (sin su clave, la subida lo dice como siempre) y
    los demás solo con su clave puesta y sus ids comprobados (`ids_checked`)."""
    return [t for t in with_key(conn) if t.ids_checked]


def motivo_para_no_subir(conn, tracker_id: str) -> str | None:
    """None si se puede crear una subida a ese tracker; si no, por qué (para el usuario)."""
    tracker = TRACKERS.get(tracker_id)
    if tracker is None:
        return t("Tracker desconocido: {tracker}.", tracker=repr(tracker_id))
    if not tracker.ids_checked:
        return t("Todavía no se sube a {nombre}: faltan por comprobar los ids de su formulario de subida.",
                 nombre=tracker.nombre)
    if tracker is not EMU and not tiene_clave(conn, tracker):
        return t("Falta la clave de API de {nombre}: ponla en Configuración → Otros trackers.", nombre=tracker.nombre)
    return None


__all__ = ["Tracker", "EMU_RULES", "SPANISH_RULES", "ENGLISH_RULES", "LATIN_RULES", "NAMING_EMU", "NAMING_UPLOADRR",
           "definitions_dir", "from_definition", "load_trackers", "file_as_read", "log_import_warnings", "EMU",
           "TRACKERS", "POR_DEFECTO", "obtener",
           "tiene_clave", "with_key", "para_subir", "motivo_para_no_subir"]
