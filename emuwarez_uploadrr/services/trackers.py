"""Los trackers a los que sube eMuwarr.

Cada fila que es de un tracker (una subida, una petición, el catálogo, «Tus subidas», el historial del perfil) lleva
su id en la columna `tracker`. eMuwarez (`emu`) es el valor por defecto de esa columna: quien solo usa eMuwarez no ve
ningún cambio.

Each tracker is one file, `uploadrr/data/trackers/<X>.json` (services/tracker_definition.py says what it holds), read
once when this module is imported: a new tracker is a new file, not a row here. A file that can't be read stops the
app with the reason; it never starts with a tracker missing or half-read.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..constants import DEFAULT_UPLOADRR_PATH
from ..i18n import t
from . import tracker_definition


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


def definitions_dir() -> Path:
    """Where the tracker files are, Uploadrr's `data/trackers`: the image's or, in a checkout, the repo's."""
    candidates = [Path(root) / "data" / "trackers"
                  for root in (DEFAULT_UPLOADRR_PATH, Path(__file__).resolve().parents[2] / "uploadrr")]
    return next((c for c in candidates if (c / "EMU.json").is_file()), candidates[0])


def from_definition(definition: dict) -> Tracker:
    """The row of a tracker file (services/tracker_definition.py), already validated."""
    site, rules = definition["site"], definition["rules"]
    return Tracker(
        id=site["id"], nombre=site["name"], url=site["url"], plataforma=site["platform"],
        prefijo_ajustes=site["id"], uploadrr=definition["tracker"], hosts_imagen=definition["image_hosts"],
        banned_groups=rules["banned_groups"], movies_only=rules["movies_only"],
        min_resolution=rules["min_resolution"], language_rules=rules["language"],
        accepts_catalan=rules["accepts_catalan"], latino_category=rules["latino_category"],
        accepts_vose=rules["accepts_vose"], naming=definition["naming"]["style"],
        group_required_types=rules["group_required_types"], ids_checked=site["ids_checked"],
        has_requests_api=site["requests_api"])


def load_trackers(directory: Path | None = None) -> dict[str, Tracker]:
    """Every tracker with a file, by id and in the order they are listed everywhere. Without eMuwarez's nothing
    works (the library's own columns and every default are its): an error that says so, never a half-read list."""
    directory = directory or definitions_dir()
    trackers = {row.id: row for row in map(from_definition, tracker_definition.load_all(directory))}
    if _EMU_ID not in trackers:
        raise tracker_definition.DefinitionError(f"No eMuwarez tracker file (EMU.json) in {directory}")
    return trackers


_EMU_ID = "emu"
TRACKERS: dict[str, Tracker] = load_trackers()
EMU = TRACKERS[_EMU_ID]
# `trackers.NOBS`, `trackers.MNV`…: each one also by its Uploadrr name, as when they were written here.
globals().update({t.uploadrr: t for t in TRACKERS.values() if t.uploadrr not in globals()})

# El de las filas de antes de que hubiera varios, y el de toda llamada que aún no dice cuál.
POR_DEFECTO = EMU.id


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
           "definitions_dir", "from_definition", "load_trackers", "EMU", "TRACKERS", "POR_DEFECTO", "obtener",
           "tiene_clave", "with_key", "para_subir", "motivo_para_no_subir"]
