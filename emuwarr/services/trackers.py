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

from ..i18n import t
from . import tracker_definition


@dataclass(frozen=True)
class TrackerValidation:
    name_fields: tuple[str, ...] = ()
    min_screens: int = 0
    max_screens: int = 0
    movie_trailer: bool = False
    english_description: bool = False
    synopsis: bool = False


@dataclass(frozen=True)
class Tracker:
    id: str               # lo que se guarda en la columna `tracker`; corto y para siempre
    nombre: str           # lo que ve el usuario
    url: str              # origen fijo: si el tracker cambia de dominio, se cambia en su fichero
    plataforma: str       # "unit3d": habla con integrations/cliente_unit3d.py
    prefijo_ajustes: str  # espacio de nombres de sus ajustes: `emu` → emu.api_key, emu.username…
    uploadrr: str         # su nombre en Uploadrr: `-tk`, TRACKERS.<uploadrr> y data/trackers/<uploadrr>.json
    hosts_imagen: tuple[str, ...] = ()  # `image_hosts` de su fichero (los `allowed_imghosts` de Uploadrr); vacío: cualquiera
    # What it refuses besides the language (tracker_rules.rules_for_upload): release groups, series, low resolutions.
    banned_groups: tuple[str, ...] = ()
    movies_only: bool = False
    min_resolution: int = 0  # lowest video height it takes (1080 → 1080p/1080i and up); 0: any
    # Which language rules apply (services/tracker_rules.py): EMU_RULES, SPANISH_RULES, ENGLISH_RULES or LATIN_RULES.
    language_rules: str = "spanish"
    accepts_catalan: bool = False  # Catalan (or Valencian) audio is enough, without Castilian
    latino_category: bool = False  # Latin American Spanish without Castilian goes to its own categories (`latino`)
    accepts_vose: bool = True  # Spanish subtitles alone are enough; False: Castilian or Latino audio is required
    # The English family (tracker_rules._english_rules): Nordic counts as English; what the English subtitles and the
    # original audio must be (tracker_definition.ENGLISH_SUBTITLES / ORIGINAL_AUDIO).
    accepts_nordic: bool = False
    english_subtitles: str = "or_audio"
    original_audio: str = "advisory"
    # Another resolution lives beside what is there (emu_catalog.conclusion_duplicados): a higher one is never a trump.
    # True: a copy below 1080 is still compared with a 1080p (or 1080i), since the tracker takes it only when there
    # is no 1080p (Milnueve's 720p «solo si no hay 1080p»).
    prefers_1080: bool = False
    # The same for series only (N.O.B.S: 720p for series, «1080p si existe»; no minimum for films).
    prefers_1080_series: bool = False
    # The upload's name on the tracker: NAMING_EMU, eMuwarez's (sent as `-mt`), or NAMING_UPLOADRR, the one Uploadrr
    # makes (the standard English name, written the way its file's `naming.format` and `replace` say). The uploads-folder file keeps eMuwarez's.
    naming: str = "emu"
    # Upload types (Uploadrr's `-t`) that must carry a release group on this tracker: without one the app refuses them.
    group_required_types: tuple[str, ...] = ()
    group_only_types: tuple[tuple[str, tuple[str, ...]], ...] = ()
    # Its ids were read from its upload form (docs/trackers-ids.md). False: they weren't, so nothing is uploaded there
    # (para_subir, motivo_para_no_subir) until they are checked; its key, catalog and profile still work.
    ids_checked: bool = False
    # Its UNIT3D serves /api/requests/filter. False (OnlyEncodes+ answers 404 «route not found»): the requests sync skips it.
    has_requests_api: bool = True
    # The site is gone (`site.status` closed): nothing calls it, whatever key is saved, and it is never offered.
    closed: bool = False
    old_domains: tuple[str, ...] = ()  # hosts it had before: its old torrents still name them (seeding_qbit)
    requests_per_minute: int | None = None
    validation: TrackerValidation = TrackerValidation()
    # Its description (`upload` in its file): False, never the title logo nor a pack's other episodes' screenshots,
    # whatever the user's settings say; the width of the screenshot thumbnails, 0 for the one in Uploadrr's config.
    logo: bool = True
    episode_screens: bool = True
    thumbnail_width: int = 0

    def clave(self, nombre: str) -> str:
        """La clave en la tabla `settings` del ajuste `nombre` de este tracker: `api_key` → `emu.api_key`."""
        return f"{self.prefijo_ajustes}.{nombre}"


EMU_RULES, SPANISH_RULES, ENGLISH_RULES, LATIN_RULES = tracker_definition.LANGUAGE_RULES
NAMING_EMU, NAMING_UPLOADRR = tracker_definition.NAMING_STYLES
_EMU_ID, _EMU_FILE = "emu", "EMU.json"


def definitions_dir() -> Path:
    """Where the tracker files are: the `uploadrr/data/trackers` next to this package (the checkout's, or the copy
    the Dockerfile puts there), of this app's own commit. It is the only folder read, whatever it holds or lacks: the
    address each tracker's key is sent to comes from these files, so they are part of the app, and a mistake in them
    (or an installation that left them out) stops it and never hands the choice to a folder someone else may write
    (`/opt/Uploadrr/data` in the image is open to every user). The Uploadrr an upload is launched with
    (`uploadrr.path`) has files of its own, which it doesn't read then: each launch brings it the ones read here
    (upload_execution.config.prepare_tracker_files)."""
    return Path(__file__).resolve().parents[2] / "uploadrr" / "data" / "trackers"


def from_definition(definition: dict) -> Tracker:
    """The row of a tracker file (services/tracker_definition.py), already validated."""
    site, rules = definition["site"], definition["rules"]
    return Tracker(
        id=site["id"], nombre=site["name"], url=site["url"], plataforma=site["platform"],
        prefijo_ajustes=site["id"], uploadrr=definition["tracker"], hosts_imagen=definition["image_hosts"],
        validation=TrackerValidation(**definition["validation"]),
        banned_groups=rules["banned_groups"], movies_only=rules["movies_only"],
        min_resolution=rules["min_resolution"], language_rules=rules["language"],
        accepts_catalan=rules["accepts_catalan"], latino_category=rules["latino_category"],
        accepts_vose=rules["accepts_vose"], accepts_nordic=rules["accepts_nordic"],
        english_subtitles=rules["english_subtitles"], original_audio=rules["original_audio"],
        prefers_1080=rules["prefers_1080"],
        prefers_1080_series=rules["prefers_1080_series"], naming=definition["naming"]["style"],
        group_required_types=rules["group_required_types"], group_only_types=tuple(rules["group_only_types"].items()),
        ids_checked=site["ids_checked"],
        has_requests_api=site["requests_api"], requests_per_minute=rules["requests_per_minute"],
        closed=site["status"] == "closed", old_domains=site["old_domains"],
        logo=definition["upload"]["logo"], episode_screens=definition["upload"]["episode_screens"],
        thumbnail_width=definition["upload"]["thumbnail_width"])


def load_trackers(directory: Path | None = None, raw: dict[str, bytes] | None = None) -> dict[str, Tracker]:
    """Every tracker with a file, by id and in the order they are listed everywhere. Without eMuwarez's nothing
    works (the library's own columns and every default are its): an error that says so, never a half-read list.
    With `raw`, each file's bytes as they were read are left in it under the file's name."""
    directory = directory or definitions_dir()
    trackers = {row.id: row for row in map(from_definition, tracker_definition.load_all(directory, raw))}
    if _EMU_ID not in trackers:
        raise tracker_definition.DefinitionError(
            f"No eMuwarez tracker file ({_EMU_FILE}) in {directory}: the app only reads the files that come with it "
            "(its repository's uploadrr/data/trackers, or the image's copy)")
    return trackers


# Each tracker file as it was read to build TRACKERS, by its name: what file_as_read and files_as_read give.
_FILES: dict[str, bytes] = {}
TRACKERS: dict[str, Tracker] = load_trackers(raw=_FILES)
EMU = TRACKERS[_EMU_ID]
# `trackers.NOBS`, `trackers.MNV`…: each one also by its Uploadrr name, as when they were written here.
globals().update({t.uploadrr: t for t in TRACKERS.values() if t.uploadrr not in globals()})

# The tracker of a row saved before there were several, forever eMuwarez. A choice nobody has made yet starts with
# `principal(conn)` instead.
POR_DEFECTO = EMU.id


def file_as_read(tracker: Tracker) -> bytes | None:
    """The bytes of `tracker`'s file as the app read them when it started, which its rules, names and ids come from
    (None for a row that came from no file): the file on disk can have changed since, and the app hasn't."""
    return _FILES.get(f"{tracker.uploadrr}.json")


def files_as_read() -> dict[str, bytes]:
    """Every tracker file as the app read it when it started, by its name: what each launch hands to Uploadrr
    (upload_execution.config.prepare_tracker_files) and what the id labels come from (integrations/emu.py)."""
    return dict(_FILES)


def obtener(tracker_id: str) -> Tracker:
    """El tracker con ese id; un id desconocido es un error de programación, no un dato que se pueda callar."""
    try:
        return TRACKERS[tracker_id]
    except KeyError:
        raise ValueError(f"Tracker desconocido: {tracker_id!r}") from None


def id_of(row: dict) -> str:
    """The id of the tracker of a job or request: a row from before there were several is eMuwarez's."""
    return row.get("tracker") or POR_DEFECTO


def nombre_de(uploadrr: str) -> str:
    """El nombre que ve el usuario del tracker con ese nombre en Uploadrr (EMU, NOBS…); si no se conoce, el
    mismo código."""
    return next((t.nombre for t in TRACKERS.values() if t.uploadrr == uploadrr), uploadrr)


def tiene_clave(conn, tracker: Tracker) -> bool:
    """Si su clave de API está puesta en Configuración (`<prefijo>.api_key`) and the tracker is neither paused nor closed."""
    from .settings import ajuste_de_tracker  # settings importa este módulo: aquí, no arriba
    return bool((ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip())


def pause_reason(conn, tracker: Tracker) -> str | None:
    """What to say instead of «falta su clave» when the tracker has one but is paused; None if it is not paused."""
    from .settings import is_paused, saved_tracker_key
    if not is_paused(conn, tracker) or not saved_tracker_key(conn, tracker):   # a restored backup keeps only the switch
        return None
    return t("{nombre} está en pausa: reanúdalo en Configuración.", nombre=tracker.nombre)


def hold_reason(conn, tracker: Tracker) -> str | None:
    """What to say instead of «falta su clave» when the tracker can't be used with one either: closed or paused."""
    if tracker.closed:
        return t("{nombre} ha cerrado: ya no se lee ni se le sube nada. Lo que tenías allí se conserva.",
                 nombre=tracker.nombre)
    return pause_reason(conn, tracker)


def no_key_reason(conn) -> str:
    """Why no tracker is read: none has a key, or the ones that have it are paused or closed."""
    from .settings import saved_tracker_key
    if any(pause_reason(conn, tracker) for tracker in TRACKERS.values()):
        return t("Los trackers con clave están en pausa en Configuración")
    if any(tracker.closed and saved_tracker_key(conn, tracker) for tracker in TRACKERS.values()):
        return t("El tracker de la clave guardada ha cerrado: pon la de otro en Configuración")
    return t("Sin ninguna API key de tracker en Configuración")


def in_order(conn) -> list[Tracker]:
    """Every tracker, the one chosen as the principal first."""
    from .settings import leer_ajuste
    chosen = leer_ajuste(conn, "principal_tracker")
    return sorted(TRACKERS.values(), key=lambda t: t.id != chosen)


def with_key(conn) -> list[Tracker]:
    """The trackers whose account the app can read: those with their key set, not paused nor closed, the principal
    first. Unlike para_subir, a tracker whose ids are not checked yet is here, so its existing uploads keep being read."""
    return [t for t in in_order(conn) if tiene_clave(conn, t)]


def para_subir(conn) -> list[Tracker]:
    """Los trackers a los que se puede subir ahora: los que tienen su clave puesta y sus ids comprobados
    (`ids_checked`)."""
    return [t for t in with_key(conn) if t.ids_checked]


def default_among(options: list[Tracker]) -> Tracker:
    """The one of `options` (a list of para_subir or with_key, so the principal goes first) a choice starts with;
    eMuwarez when there is none, so what follows says whose key is missing."""
    return options[0] if options else EMU


def principal(conn) -> Tracker:
    """The tracker used where only one fits: the one chosen in Configuración (`trackers.principal`) while it can be
    uploaded to; without it, the first one that can, in the order of the list."""
    return default_among(para_subir(conn) or with_key(conn))


def motivo_para_no_subir(conn, tracker_id: str) -> str | None:
    """None si se puede crear una subida a ese tracker; si no, por qué (para el usuario)."""
    tracker = TRACKERS.get(tracker_id)
    if tracker is None:
        return t("Tracker desconocido: {tracker}.", tracker=repr(tracker_id))
    if tracker.closed:
        return hold_reason(conn, tracker)
    if not tracker.ids_checked:
        return t("Todavía no se sube a {nombre}: faltan por comprobar los ids de su formulario de subida.",
                 nombre=tracker.nombre)
    if paused := pause_reason(conn, tracker):
        return paused
    if not tiene_clave(conn, tracker):
        if tracker is EMU:  # its key has its own area in Configuración
            return t("Falta la clave de API de {nombre}: ponla en Configuración.", nombre=tracker.nombre)
        return t("Falta la clave de API de {nombre}: ponla en Configuración → Otros trackers.", nombre=tracker.nombre)
    return None


__all__ = ["Tracker", "EMU_RULES", "SPANISH_RULES", "ENGLISH_RULES", "LATIN_RULES", "NAMING_EMU", "NAMING_UPLOADRR",
           "definitions_dir", "from_definition", "load_trackers", "file_as_read", "files_as_read", "EMU",
           "TRACKERS", "POR_DEFECTO", "obtener", "id_of",
           "tiene_clave", "in_order", "with_key", "para_subir", "default_among", "principal", "motivo_para_no_subir", "pause_reason", "hold_reason",
           "no_key_reason"]
