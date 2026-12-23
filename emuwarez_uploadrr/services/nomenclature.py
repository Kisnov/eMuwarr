"""Nomenclature proposal service.

SAFETY CONTRACT: This module never modifies the filesystem.
It only reads library_items from the database and generates proposals.
"""
from __future__ import annotations

import functools
import json
import logging
import ntpath
import os
import re
import unicodedata
from datetime import datetime, timezone

from ..database import connect, row_to_dict, get_state
from .filesystem_safety import safe_stat
from .source_assistant import EMU_PROVIDERS, PROVIDER_SOURCES
from ..integrations.base import texto_de_error
from ..i18n import N_, t

logger = logging.getLogger("emuwarez.nomenclature")

STATUS_DRAFT = "draft"
STATUS_VALID = "valid"
STATUS_WARNING = "warning"
STATUS_BLOCKED = "blocked"
STATUS_APPLIED = "applied"   # reserved for future phase
STATUS_EXPIRED = "expired"


# Lo que dice si una propuesta guardada sigue valiendo: el tamaño del fichero
# (cambia cuando Radarr/Sonarr lo sustituye) y los datos de la biblioteca que no
# salen de leerlo. La ruta no, que cambia al renombrar la propia app.
_CAMPOS_HUELLA = ("size_bytes", "resolution", "quality", "source", "release_group",
                  "title", "year", "season_number", "episode_number", "tmdb_id")
# Se sube cuando cambian las reglas que construyen la propuesta, para que las
# guardadas con la regla vieja se rehagan. 2: el proveedor ya no sale de una
# carpeta de la ruta, solo del nombre del archivo. 3: una pista sin idioma (UND)
# avisa en vez de bloquear y el nombre sale sin ella. 4: un capítulo lleva el
# año de estreno de su temporada, no el de la serie (anio_de_temporada). 5: una pista zxx (sin diálogo) tiene idioma:
# no avisa y, si es todo el audio, su códec entra en el nombre sin idioma. 6: un pack ya no guarda su Source y su
# Tag en la propuesta de cada capítulo. 7: an interlaced 1080 is 1080i. 8: HE-AAC is AAC HE. 9: one built without
# the file's MediaInfo is not reused (raw_json `mediainfo_ok`); older ones didn't say, so they are all rebuilt once.
# 10: an untagged audio track only takes the language of its name when it is beyond doubt (emu_format).
_VERSION_REGLAS = 10


def _huella(item: dict, conn=None) -> list:
    """Lo que, si cambia, invalida una propuesta automática guardada. «Subir sin grupo» solo entra con el ajuste activo:
    las propuestas guardadas antes siguen valiendo hasta que se active."""
    from .settings import leer_ajuste
    base = [_VERSION_REGLAS, *(item.get(c) for c in _CAMPOS_HUELLA)]
    return [*base, "sin_grupo"] if conn is not None and leer_ajuste(conn, "upload_sin_grupo") else base


def aviso_pistas_sin_idioma(posiciones: list[int], ruta: str | None) -> str:
    """El aviso de una o varias pistas de audio sin idioma en `ruta`. Solo un MKV se bloquea sin elegirlo: los demás
    no se pueden etiquetar (tracker_rules.non_mkv_notice)."""
    from .tracker_rules import non_mkv_notice
    cuales = ", ".join(str(p) for p in posiciones)
    base = (t("La pista de audio {cuales} no tiene idioma (und) y el nombre no la incluye", cuales=cuales)
            if len(posiciones) == 1
            else t("Las pistas de audio {cuales} no tienen idioma (und) y el nombre no las incluye", cuales=cuales))
    if (ruta or "").lower().endswith(".mkv"):
        return t("{base}: elige su idioma en Ver Pistas, que sin él no se puede subir.", base=base)
    return f"{base}. {non_mkv_notice(ruta)}" if non_mkv_notice(ruta) else f"{base}."


def _same_file(proposal: dict, item: dict, conn=None) -> bool:
    """Whether a saved proposal still describes the library's file. A hand-edited one only checks the file and library
    data (not the rule version or «Subir sin grupo»: those don't undo a choice made by hand); one saved before it kept
    a fingerprint counts as current."""
    guardada = _huella_guardada(proposal)
    actual = _huella(item, conn)
    if not proposal.get("fields_json"):
        return guardada == actual
    if not isinstance(guardada, list):
        return True
    n = len(_CAMPOS_HUELLA)
    return guardada[1:1 + n] == actual[1:1 + n]


def sin_mediainfo(proposal: dict) -> bool:
    """Whether an automatic proposal was built without the file's MediaInfo (a timeout on a sleeping disk, a file
    the app couldn't reach): its audio and subtitles came from Radarr/Sonarr's coarser columns. A hand-edited one is
    what the user wrote, so it never counts."""
    if not proposal or proposal.get("fields_json"):
        return False
    try:
        return json.loads(proposal.get("raw_json") or "{}").get("mediainfo_ok") is False
    except (TypeError, ValueError, AttributeError):
        return False


def _huella_guardada(proposal: dict):
    try:
        return json.loads(proposal.get("raw_json") or "{}").get("huella")
    except (TypeError, ValueError, AttributeError):
        return None


def get_library_item_for_nomenclature(item_id: int, conn=None) -> dict | None:
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
        return row_to_dict(row)
    finally:
        if own:
            conn.close()


def anio_de_temporada(item: dict, conn) -> int | None:
    """El año en que se estrenó la temporada de un capítulo o temporada, o None si no se sabe.

    eMuwarez pide en las series el año de la temporada, no el de la serie: la temporada 17 de una serie de 2000
    que empezó en 2020 lleva 2020. Sale de la primera fecha de emisión que Sonarr da a los capítulos de esa
    temporada (`airDate`, la fecha local de la cadena: `airDateUtc` puede caer ya en el año siguiente). Los
    Especiales (temporada 0) no son una temporada que empiece en un año: None, y el que llama pone el de la serie."""
    tipo = item.get("item_type")
    temporada = item.get("season_number")
    if tipo not in ("season", "episode") or not temporada:
        return None
    id_temporada = item.get("id") if tipo == "season" else item.get("parent_id")
    fecha = ("CASE WHEN json_valid(raw_json) THEN COALESCE(json_extract(raw_json, '$.episode.airDate'), "
             "json_extract(raw_json, '$.episode.airDateUtc')) END")
    try:
        row = conn.execute(
            f"SELECT MIN({fecha}) FROM library_items "
            "WHERE item_type = 'episode' AND season_number = ? AND (parent_id = ? OR id = ?)",
            (temporada, id_temporada, item.get("id")),
        ).fetchone()
    except Exception:  # noqa: BLE001 — sin el año de la temporada queda el de la serie
        logger.debug("No se pudo leer el año de la temporada del item %s", item.get("id"), exc_info=True)
        return None
    m = re.match(r"(\d{4})-", str((row[0] if row else None) or ""))
    return int(m.group(1)) if m and 1900 <= int(m.group(1)) <= 2100 else None


# Lo más largo que admite un nombre de fichero o carpeta (ext4, btrfs).
_MAX_BYTES_NOMBRE = 255


def error_de_longitud(nombre: str) -> str | None:
    """El error si `nombre` no cabe como nombre de fichero; None si cabe."""
    n = len((nombre or "").encode("utf-8"))
    if n <= _MAX_BYTES_NOMBRE:
        return None
    return t("El nombre ocupa {n} bytes y un nombre de archivo admite {maximo}: acorta el título. ({nombre}…)",
             n=n, maximo=_MAX_BYTES_NOMBRE, nombre=nombre[:60])


def _normalize_title_for_emu(title: str) -> str:
    if not title:
        return ""
    normalized = unicodedata.normalize("NFC", title)
    # «:» y «?» se quedan: eMuwarez los conserva en el título («Anacleto: Agente secreto»).
    # El nombre de archivo los quita en to_filesystem_name.
    # La barra separa palabras: «Fate/Zero» es «Fate Zero», no «FateZero».
    cleaned = re.sub(r"[/\\]", " ", normalized)
    cleaned = re.sub(r'[<>"|*]', "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _build_proposed_filename(
    title: str,
    year: int | None,
    resolution: str | None,
    source: str | None,
    video_codec: str | None,
    audio_summary: str | None,
    subtitle_summary: str | None,
    release_tag: str | None,
    media_type: str,
    season: int | None = None,
    episode: int | None = None,
    provider: str | None = None,
    dynamic_range: str | None = None,
    custom: bool = False,
) -> str:
    """El nombre eMuwarez de un fichero, o de un pack (season sin episode)."""
    from .emu_format import format_resolution, format_hdr
    from .source_assistant import _build_source_string

    parts = [_normalize_title_for_emu(title)]
    # SxxExx comes right after the title, BEFORE the year — matches
    # source_assistant.py's update_nomenclature_fields_preview() (the
    # wizard's own live preview), which the two must stay in sync with.
    if media_type in ("tv", "series", "anime", "season", "episode") and season is not None:
        season_str = f"S{season:02d}"
        if episode is not None:
            season_str += f"E{episode:02d}"
        parts.append(season_str)
    if year:
        parts.append(str(year))
    if resolution:
        # eMuwarez suffixes 4K/8K with UHD/FUHD ("2160p UHD"), not just "2160p".
        parts.append(format_resolution(resolution) or resolution)
    # CUSTOM va entre la resolución y el proveedor, como en el catálogo de
    # eMuwarez ("… 2160p 4K UHD CUSTOM AMZN WEB-DL HEVC …"): un pack cuyos
    # capítulos no traen todos el mismo audio.
    if custom:
        parts.append("CUSTOM")
    # Provider (AMZN/NF/DSNP...) attaches to Source, in front of it — "AMZN
    # WEB-DL", never after — matching the eMuwarez nomenclature guide. Reuses
    # source_assistant's own combiner so the two never drift apart again.
    source_str = _build_source_string(source, provider)
    if source_str:
        parts.append(source_str)
    # HDR/Dolby Vision goes right before the video codec.
    hdr = format_hdr(dynamic_range) if dynamic_range else None
    if hdr:
        parts.append(hdr)
    if video_codec:
        parts.append(video_codec)
    if audio_summary:
        parts.append(audio_summary)
    if subtitle_summary:
        parts.append(subtitle_summary)
    name = " ".join(p for p in parts if p)
    if release_tag:
        # Tag attaches to the hyphen with no surrounding spaces, e.g.
        # "... SUBS-EMUWAREZ" (matches legacy.py::build_emu_title).
        name = f"{name}-{release_tag}"
    return name


# Alternate spellings uploaders use in filenames for a platform whose canonical
# EMU code is different, mapped to that code so detection recognises them too
# (found by auditing the real library + eMuwarez catalog).
_PROVIDER_FILENAME_ALIASES: dict[str, str] = {
    "HBOMAX": "HMAX",
    "APTV": "ATVP", "APTV+": "ATVP", "ATPV": "ATVP",
    "DNSP": "DSNP", "DSN+": "DSNP", "DSNY": "DSNP",
    "AMZ": "AMZN", "AMZNP": "AMZN",
}

# token -> canonical EMU code, for every real code (token == code) plus the
# aliases above. Ordered longest-first so a longer token/alias is matched
# before a shorter code contained inside it (e.g. "HBOMAX" before "MAX").
_PROVIDER_TOKEN_MAP: dict[str, str] = {
    **{p["code"]: p["code"] for p in EMU_PROVIDERS},
    **_PROVIDER_FILENAME_ALIASES,
}
_PROVIDER_TOKENS_BY_LENGTH: list[str] = sorted(
    _PROVIDER_TOKEN_MAP, key=len, reverse=True
)


def _buscar_proveedor(texto: str) -> str | None:
    """El primer código de proveedor que aparece como palabra suelta en `texto`."""
    for token in _PROVIDER_TOKENS_BY_LENGTH:
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", texto):
            return _PROVIDER_TOKEN_MAP[token]
    return None


# Un provider_override con este valor es "Sin proveedor" elegido a mano, que
# no es lo mismo que no elegir nada (None): con None el proveedor se detecta.
SIN_PROVEEDOR = ""

# Dónde se encontró el proveedor (ver detectar_proveedor).
ORIGEN_NOMBRE = "nombre"
ORIGEN_CARPETA = "carpeta"


def detectar_proveedor(item: dict, source: str | None) -> tuple[str | None, str | None]:
    """(código, origen) del proveedor (AMZN, NF, DSNP…) que ya trae el elemento.

    Regla: solo vale el NOMBRE del propio elemento (el último componente de la
    ruta: el fichero, o la carpeta si el elemento es una carpeta). Un código que
    solo aparece en una carpeta de más arriba es una coincidencia débil (la
    carpeta de la serie, un punto de montaje "/mnt/NF", "IT Crowd"…) y no se
    aplica: se devuelve con origen "carpeta" para poder avisar, nunca como
    proveedor. Antes se buscaba en toda la ruta y una carpeta podía poner el
    proveedor a unos capítulos y no a otros.

    Solo con un source que lleva proveedor (WEB-DL, la misma puerta
    PROVIDER_SOURCES de source_assistant): códigos cortos como IT, HS o SL
    darían falsos positivos en cualquier BluRay/HDTV/DVD."""
    if source not in PROVIDER_SOURCES:
        return None, None
    ruta = (item.get("path") or "").replace("\\", "/").rstrip("/")
    if not ruta:
        return None, None
    carpeta, _, nombre = ruta.rpartition("/")
    codigo = _buscar_proveedor(nombre)
    if codigo:
        return codigo, ORIGEN_NOMBRE
    codigo = _buscar_proveedor(carpeta)
    return (codigo, ORIGEN_CARPETA) if codigo else (None, None)


def _infer_provider_from_item(item: dict, source: str | None) -> str | None:
    """El proveedor que ya trae el NOMBRE del elemento (p. ej. '...WEB-DL AMZN
    x265...'), para que la propuesta no lo pierda. Solo texto: sin TMDb. Una
    coincidencia solo en la carpeta no cuenta (ver detectar_proveedor)."""
    codigo, origen = detectar_proveedor(item, source)
    return codigo if origen == ORIGEN_NOMBRE else None


def infer_provider_from_item(item: dict) -> str | None:
    """Public: detect the EMU provider code (AMZN/NF/DSNP…) from an item's
    filename, inferring the source first (provider is only meaningful for
    provider-carrying sources like WEB-DL). Returns None when not detectable."""
    return _proveedor_de(item.get("path"), item.get("source"), item.get("quality"))


# En caché: Biblioteca lo pide para cada fila y cada capítulo en cada carga.
@functools.lru_cache(maxsize=131072)
def _proveedor_de(path: str | None, source: str | None, quality: str | None) -> str | None:
    item = {"path": path, "source": source, "quality": quality}
    return _infer_provider_from_item(item, _infer_source_from_item(item))


_MARCAS_RESOLUCION = ("2160p", "4K", "1080p", "720p", "576p", "540p", "480p")


def _infer_resolution_from_item(item: dict) -> str | None:
    """La etiqueta de Radarr/Sonarr. Solo de reserva: la propuesta usa la del
    fichero cuando MediaInfo lo puede leer."""
    res = item.get("resolution")
    if res:
        return res
    quality = item.get("quality") or ""
    for marker in _MARCAS_RESOLUCION:
        if marker.lower() in quality.lower():
            return marker
    path = item.get("path") or ""
    for marker in _MARCAS_RESOLUCION:
        if marker.lower() in path.lower():
            return marker
    return None


def _infer_source_from_item(item: dict) -> str | None:
    """Source for the item, in priority order: 1) the file/folder NAME (most
    reliable, and free — pure text match, no file access); 2) Radarr/Sonarr's
    own reported source; 3) a loose text match over quality profile + path as
    a last resort. Radarr/Sonarr used to win outright even when the name said
    otherwise (e.g. reporting "BluRay" for an actual MicroHD rip) — the name
    is checked first now so it isn't silently overridden. A further fallback,
    MediaInfo's bitrate/audio estimate, needs to actually read the file — too
    expensive to do here (this must stay cheap, called even for whole-season
    batches); it's applied downstream instead, only where that I/O is already
    being paid for (source_assistant.py's field editor)."""
    path = item.get("path") or ""
    if path:
        from pathlib import Path
        from .media_probe import _detect_source_by_name
        by_name = _detect_source_by_name(Path(path))
        if by_name:
            return by_name
    src = item.get("source")
    if src:
        return src
    # La misma tabla que el nombre (constants.SOURCE_PATTERNS), sobre la
    # calidad y la ruta: una tercera copia escribía "BDReMux" y "DVD".
    from ..constants import SOURCE_PATTERNS
    combined = f"{item.get('quality') or ''} {path}"
    for pattern, value in SOURCE_PATTERNS:
        if pattern.search(combined):
            return value
    return None


def _get_release_tag(conn=None) -> str:
    own = conn is None
    _conn = conn or connect()
    try:
        # Phase 10A: prefer settings table
        try:
            from .settings import get_setting_canonical
            raw = get_setting_canonical(_conn, "default_release_tag")
            if raw:
                return raw
        except Exception:
            pass
        tag = get_state(_conn, "release_tag") or get_state(_conn, "default_release_tag")
        return tag or "EMUWAREZ"
    except Exception:
        return "EMUWAREZ"
    finally:
        if own:
            _conn.close()


def tag_por_defecto(grupos, conn=None) -> str:
    """El grupo de release que comparten los archivos (la columna Grupo de
    Biblioteca) o, si no tienen uno solo, el tag de Ajustes (o ninguno, con «Subir sin grupo»)."""
    distintos = {(g or "").strip() for g in grupos}
    if len(distintos) == 1 and "" not in distintos:
        return distintos.pop()
    from .settings import leer_ajuste
    own = conn is None
    _conn = conn or connect()
    try:
        if leer_ajuste(_conn, "upload_sin_grupo"):
            return ""
    finally:
        if own:
            _conn.close()
    return _get_release_tag(conn=conn)


_AVISO_SIN_RESOLUCION = N_("Resolución no detectada. Se usará campo vacío.")


def validate_nomenclature_preconditions(library_item: dict, conn=None) -> dict:
    errors = []
    warnings = []

    if not library_item:
        return {"ok": False, "errors": [t("Item no encontrado.")], "warnings": []}

    local_status = library_item.get("local_status", "")
    if local_status in ("Faltante", "Missing", "missing", "faltante"):
        errors.append(t("El ítem no está disponible localmente (faltante)."))

    # Cuál de las dos rutas se lee: path_mapping.py::ruta_de_lectura.
    from .path_mapping import get_path_mappings, ruta_de_lectura
    path = ruta_de_lectura(library_item, conn=conn)
    if not path:
        errors.append(t("El ítem no tiene ruta de archivo registrada."))
    else:
        stat_info = safe_stat(path, get_path_mappings(conn))
        if not stat_info["exists"]:
            warnings.append(t("La ruta registrada no existe en disco: {path}", path=path))
        else:
            # Applying the proposal renames the original file in place, so the
            # containing folder must be writable NOW. Being readable/accessible
            # isn't enough — a read-only mount (e.g. sshfs -o ro) passes the
            # exists() check above but rejects the rename later, and that
            # failure was only surfacing deep inside "Ver MediaInfo"/"Ver
            # remux" instead of here.
            # Only a file already in the uploads folder is renamed in place; a library file keeps its name (its
            # link carries the eMuwarez one), so a read-only library folder is fine.
            from .path_mapping import resolve_local_path
            from .upload_folder import in_uploads_folder
            resolved = resolve_local_path(path, conn=conn) or path
            parent = os.path.dirname(resolved)
            if parent and in_uploads_folder(resolved) and not os.access(parent, os.W_OK):
                errors.append(t("La carpeta del archivo no es escribible: {parent}", parent=parent))

    title = library_item.get("title")
    if not title:
        errors.append(t("El ítem no tiene título."))

    if not _infer_resolution_from_item(library_item):
        warnings.append(t(_AVISO_SIN_RESOLUCION))

    if not _infer_source_from_item(library_item):
        warnings.append(t("Source/medio no detectado. Se usará campo vacío."))

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


def build_nomenclature_proposal(
    item_id: int, *, force_refresh: bool = False, conn=None,
    source_override: str | None = None, provider_override: str | None = None,
    tag_override: str | None = None, title_override: str | None = None,
    guardar: bool = True, idiomas_audio: dict[int, str] | None = None,
) -> dict:
    """Generate a nomenclature proposal for a library item. Never modifies the
    filesystem. `guardar=False` la calcula sin guardarla ni reutilizar la
    guardada: es lo que compara Comprobar nomenclatura.

    `source_override`/`provider_override`/`tag_override`/`title_override` let a
    caller that already resolved an ambiguity by hand (the automated-upload
    source-disparity gate, or a season pack's own field overrides) force
    that choice instead of the usual name -> Radarr/Sonarr -> bitrate-tool
    inference — an override always forces a fresh build (a cached proposal
    predates the user's choice and must not be reused).

    `title_override` is the Título dropdown's pick. A season pack passes it to
    EVERY episode so the files inside end up named after the same title as the
    pack itself — without it the torrent read "The Tudors S02" while the files
    inside stayed "Los.Tudor.S02E01".

    `idiomas_audio` ({posición de la pista de audio: código}): el idioma elegido
    en el asistente para las pistas sin idioma (el pack lo aplica a todos sus
    capítulos). Como los demás overrides, fuerza una propuesta nueva."""
    own = conn is None
    conn = conn or connect()
    try:
        if (source_override is not None or provider_override is not None
                or tag_override is not None or title_override is not None or not guardar
                or idiomas_audio):
            force_refresh = True
        item = get_library_item_for_nomenclature(item_id, conn=conn)
        # The automatic proposal built without MediaInfo that this call rebuilds, if that is why it builds.
        reconstruye = None
        if not force_refresh and item:
            existing = get_latest_nomenclature_proposal(item_id, conn=conn)
            # La editada a mano se respeta; la automática, solo si el fichero
            # sigue siendo el mismo (Radarr/Sonarr no lo ha cambiado).
            # Hand-edited or not, only while the file is the same one (Radarr/Sonarr didn't replace it).
            # An automatic one built without MediaInfo is rebuilt: the read may work this time.
            if (existing and existing.get("status") not in (STATUS_EXPIRED,) and _same_file(existing, item, conn)
                    and not sin_mediainfo(existing)):
                return existing
            if existing and sin_mediainfo(existing):
                reconstruye = existing["id"]

        if not item:
            return {
                "library_item_id": item_id,
                "status": STATUS_BLOCKED,
                "errors_json": json.dumps([t("Item no encontrado.")]),
                "warnings_json": json.dumps([]),
            }
        preconditions = validate_nomenclature_preconditions(item, conn=conn)
        errors = preconditions["errors"]
        warnings = list(preconditions["warnings"])

        title = item.get("title") or "Sin título"
        year = anio_de_temporada(item, conn) or item.get("year")
        media_type = item.get("item_type") or "movie"
        tmdb_id = item.get("tmdb_id")
        imdb_id = item.get("imdb_id")
        # Cuál de las dos rutas se lee: path_mapping.py::ruta_de_lectura.
        from .path_mapping import ruta_de_lectura
        path = ruta_de_lectura(item, conn=conn)

        # For episodes/seasons the eMuwarez title must be the SERIES name
        # (not the per-episode title Sonarr stores, e.g. "Serie S01E01 -
        # Nombre del capítulo") — same resolution
        # build_editable_nomenclature_fields() (the wizard's live preview)
        # already does; without this the REAL applied name diverged from
        # what the wizard showed and the user approved.
        if media_type in ("season", "episode"):
            from .source_assistant import _resolve_series_row
            srow = _resolve_series_row(item, conn)
            if srow:
                title = srow.get("title") or title
                tmdb_id = srow.get("tmdb_id") or tmdb_id
        from .tmdb_titles import resolve_localized_title
        title, _title_warning = resolve_localized_title(conn, media_type, tmdb_id, title)
        if _title_warning:
            warnings.append(_title_warning)
        # An explicit pick wins over whatever TMDb resolved: the user chose it
        # in the Título dropdown precisely to override the default.
        if (title_override or "").strip():
            title = title_override.strip()
        # `title` above is already the series name for season/episode (see the
        # resolution above) — surfaced again under its own key so consumers
        # that show "Serie" and "Título propuesto" as separate rows (the
        # automated upload job's nomenclature snapshot table) have both.
        series_title = title if media_type in ("season", "episode") else None

        resolution = _infer_resolution_from_item(item)
        source = source_override or _infer_source_from_item(item)
        # tag_override "" es «Sin Tag».
        release_tag = (tag_override if tag_override is not None
                       else tag_por_defecto([item.get("release_group")], conn=conn))

        from .path_mapping import get_path_mappings
        stat_info = safe_stat(path, get_path_mappings(conn)) if path else {}
        current_name = stat_info.get("name") or (path.split("/")[-1] if path else None)

        # Phase 6A: real values parsed from Radarr/Sonarr's own movieFile/
        # episodeFile mediaInfo at sync time (integrations/base.py::
        # extract_media_info), not a guess against the quality profile NAME —
        # the starting point/fallback. Real MediaInfo of the actual file
        # (below) wins when it's reachable, since it has proper per-track
        # codec labels and the DUAL/MULTI-aware audio summary the eMuwarez
        # guide expects — Radarr/Sonarr's own columns are coarser.
        video_codec = item.get("video_codec")
        if video_codec is None:
            quality = item.get("quality") or ""
            for codec in ("HEVC", "H.265", "x265", "AVC", "H.264", "x264", "AV1", "VP9"):
                if codec.lower() in quality.lower():
                    video_codec = codec
                    break
        if not video_codec:
            warnings.append(t("Codec de vídeo no detectado. Sincroniza de nuevo la biblioteca o invoca MediaInfo desde 'Adaptar nomenclatura'."))

        # Lo de Radarr/Sonarr, pero ya con los tokens del tracker: sin MediaInfo
        # llegaban tal cual ("DD+ spa / eng spa / eng") al nombre.
        from .emu_format import build_audio_string, format_video_codec
        video_codec = format_video_codec(video_codec)
        audio_summary = build_audio_string(item.get("audio_codec"), item.get("audio_languages"),
                                           item.get("audio_channels"))
        subtitle_summary = "SUBS" if (item.get("subtitle_languages") or "").strip() else None
        dynamic_range = item.get("dynamic_range")

        # Real MediaInfo read of the actual file (cached per file by mtime+
        # size, so repeat calls for the same unchanged file are instant) —
        # same source build_editable_nomenclature_fields() uses. Best-effort:
        # any failure just keeps the Radarr/Sonarr-derived values above.
        # None: no file or no MediaInfo binary. False: MediaInfo couldn't read the file (a timeout, a share that
        # dropped).
        mediainfo_ok = None
        if path:
            from .path_mapping import resolve_local_path
            from .media_info_service import build_mediainfo_report, mediainfo_available
            local_path = resolve_local_path(path, conn=conn) or path
            # The stored path: build_mediainfo_report applies the mappings itself.
            mi_report = build_mediainfo_report(path, idiomas_audio=idiomas_audio, conn=conn)
            # Without the binary (a dev machine) another try can't do better: that one is reused.
            mediainfo_ok = True if mi_report.get("available") else (False if mediainfo_available() else None)
            from .full_disc import is_full_disc
            if mediainfo_ok is False and is_full_disc(local_path):
                # A disc's tracks are read by BDInfo at upload time, which says so if it can't: MediaInfo not reading
                # the image or the folder says nothing about the name.
                mediainfo_ok = None
            if mediainfo_ok:
                emu_by_field = {
                    r["field"]: (None if r["emu"] in (None, "—", "") else r["emu"])
                    for r in mi_report.get("rows", [])
                }
                # La resolución del fichero, no la etiqueta de calidad de Radarr/Sonarr.
                if mi_report.get("resolution"):
                    resolution = mi_report["resolution"]
                    warnings = [w for w in warnings if w != t(_AVISO_SIN_RESOLUCION)]
                video_codec = emu_by_field.get(t("Códec de vídeo")) or video_codec
                # Con pistas sin idioma manda MediaInfo aunque no quede ninguna:
                # lo de Radarr/Sonarr colaría el idioma que el aviso dice omitir.
                audio_summary = (mi_report.get("audio_summary") if mi_report.get("pistas_sin_idioma")
                                 else mi_report.get("audio_summary") or audio_summary)
                subtitle_summary = emu_by_field.get(t("Subtítulos")) or subtitle_summary
                dynamic_range = emu_by_field.get("HDR/DV") or dynamic_range
                # El nombre no bloquea: avisa y sale sin esa pista (la subida sí, en upload_checks).
                if mi_report.get("pistas_sin_idioma"):
                    warnings.append(aviso_pistas_sin_idioma(mi_report["pistas_sin_idioma"], local_path))
            else:
                warnings.append(t("Sin MediaInfo del archivo: el audio y los subtítulos del nombre salen "
                                  "de Radarr/Sonarr y pueden no ser exactos."))

        # Phase 6E — provider (AMZN/NF/DSNP...) already present in the
        # current filename, kept in the proposal instead of silently
        # dropped. Detection only, no TMDb re-recommendation here.
        # provider_override: None = sin elegir (se detecta); SIN_PROVEEDOR ("")
        # = "Sin proveedor" elegido a mano; un código = ese.
        provider = provider_override or None
        if provider_override is None:
            provider, origen_proveedor = detectar_proveedor(item, source)
            if origen_proveedor == ORIGEN_CARPETA:
                warnings.append(t("El proveedor {provider} solo aparece en una carpeta de la ruta, no en el "
                                  "nombre del archivo: no se añade. Elígelo en Proveedor si es correcto.",
                                  provider=provider))
                provider = None

        # Full nomenclature with spaces + accents = the torrent/aporte title.
        proposed_torrent_name = _build_proposed_filename(
            title=title,
            year=year,
            resolution=resolution,
            source=source,
            video_codec=video_codec,
            audio_summary=audio_summary,
            subtitle_summary=subtitle_summary,
            release_tag=release_tag,
            media_type=media_type,
            provider=provider,
            season=item.get("season_number"),
            episode=item.get("episode_number"),
            dynamic_range=dynamic_range,
        )
        # File name (and folder) use the cleaned, accent-free, dotted form.
        from .mkv_title import to_filesystem_name
        proposed_filename = to_filesystem_name(proposed_torrent_name)

        proposed_folder = proposed_filename
        proposed_path = None
        if path and proposed_filename:
            parent = os.path.dirname(path)
            ext = os.path.splitext(path)[1] if os.path.isfile(path) else ""
            proposed_path = os.path.join(parent, proposed_filename + ext) if ext else os.path.join(parent, proposed_filename)
        largo = error_de_longitud(proposed_filename + (os.path.splitext(path)[1] if path else ""))
        if largo:
            errors.append(largo)

        if errors:
            status = STATUS_BLOCKED
        elif warnings:
            status = STATUS_WARNING
        else:
            status = STATUS_VALID

        proposal = {
            "library_item_id": item_id,
            "status": status,
            "current_name": current_name,
            "current_path": path,
            "proposed_title": title,
            "proposed_torrent_name": proposed_torrent_name,
            "proposed_filename": proposed_filename,
            "proposed_folder": proposed_folder,
            "proposed_path": proposed_path,
            "media_type": media_type,
            "tmdb_id": tmdb_id,
            "imdb_id": imdb_id,
            "year": year,
            "series_title": series_title,
            "season_number": item.get("season_number"),
            "resolution": resolution,
            "source": source,
            # Stored under the same provider_final column name the 'editar
            # campos' flow already uses (web/api/nomenclature.py's
            # save-fields endpoint) — same underlying table, same meaning.
            "provider_final": provider,
            "video_codec": video_codec,
            "audio_summary": audio_summary,
            "subtitle_summary": subtitle_summary,
            "release_tag": release_tag,
            "warnings_json": json.dumps(warnings, ensure_ascii=False),
            "errors_json": json.dumps(errors, ensure_ascii=False),
            # dynamic_range no tiene columna y el pack lo necesita para su título.
            "raw_json": json.dumps({"item_id": item_id, "title": title, "huella": _huella(item, conn),
                                    "dynamic_range": dynamic_range, "mediainfo_ok": mediainfo_ok},
                                   ensure_ascii=False),
        }
        return save_nomenclature_proposal(proposal, conn=conn, reemplaza=reconstruye) if guardar else proposal
    finally:
        if own:
            conn.close()


def save_nomenclature_proposal(proposal: dict, conn=None, *, reemplaza: int | None = None) -> dict:
    """Save `proposal` as the item's current one. `reemplaza`: the id of the automatic proposal built without
    MediaInfo that this one rebuilds. A name saved by hand after it (while MediaInfo was being read, which can take
    minutes) is kept and returned instead: an automatic rebuild never replaces the user's choice."""
    own = conn is None
    conn = conn or connect()
    try:
        now = datetime.now(timezone.utc).isoformat()
        propia = False
        if reemplaza is not None:
            # The check and the write in one transaction, so a manual save can't slip in between.
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
                propia = True
            try:
                manual = conn.execute(
                    "SELECT * FROM nomenclature_proposals WHERE library_item_id = ? AND id > ? "
                    "AND COALESCE(fields_json, '') != '' AND status != 'expired' ORDER BY id DESC LIMIT 1",
                    (proposal["library_item_id"], reemplaza),
                ).fetchone()
            except Exception:
                if propia:
                    conn.rollback()
                raise
            if manual:
                if propia:
                    conn.rollback()
                return row_to_dict(manual)
        try:
            return _guardar_propuesta(conn, proposal, now)
        except Exception:
            if propia:
                conn.rollback()
            raise
    finally:
        if own:
            conn.close()


def _guardar_propuesta(conn, proposal: dict, now: str) -> dict:
    """Expire the item's open proposals and insert `proposal` as its current one, then commit."""
    conn.execute(
        "UPDATE nomenclature_proposals SET status = 'expired', updated_at = ? "
        "WHERE library_item_id = ? AND status NOT IN ('applied', 'expired')",
        (now, proposal["library_item_id"]),
    )
    cursor = conn.execute(
        """
        INSERT INTO nomenclature_proposals (
            library_item_id, status, current_name, current_path,
            proposed_title, proposed_torrent_name, proposed_filename, proposed_folder, proposed_path,
            media_type, tmdb_id, imdb_id, year, series_title, season_number,
            resolution, source, provider_final,
            video_codec, audio_summary, subtitle_summary, release_tag,
            warnings_json, errors_json, raw_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            proposal["library_item_id"],
            proposal["status"],
            proposal.get("current_name"),
            proposal.get("current_path"),
            proposal.get("proposed_title"),
            proposal.get("proposed_torrent_name"),
            proposal.get("proposed_filename"),
            proposal.get("proposed_folder"),
            proposal.get("proposed_path"),
            proposal.get("media_type"),
            proposal.get("tmdb_id"),
            proposal.get("imdb_id"),
            proposal.get("year"),
            proposal.get("series_title"),
            proposal.get("season_number"),
            proposal.get("resolution"),
            proposal.get("source"),
            proposal.get("provider_final"),
            proposal.get("video_codec"),
            proposal.get("audio_summary"),
            proposal.get("subtitle_summary"),
            proposal.get("release_tag"),
            proposal.get("warnings_json", "[]"),
            proposal.get("errors_json", "[]"),
            proposal.get("raw_json"),
            now, now,
        ),
    )
    conn.commit()
    proposal["id"] = cursor.lastrowid
    proposal["created_at"] = now
    proposal["updated_at"] = now
    return proposal


def get_latest_nomenclature_proposal(item_id: int, conn=None) -> dict | None:
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute(
            """
            SELECT * FROM nomenclature_proposals
            WHERE library_item_id = ? AND status != 'expired'
            ORDER BY created_at DESC LIMIT 1
            """,
            (item_id,),
        ).fetchone()
        return row_to_dict(row)
    finally:
        if own:
            conn.close()


def mark_nomenclature_status(item_id: int, status: str, conn=None) -> None:
    own = conn is None
    conn = conn or connect()
    try:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            UPDATE nomenclature_proposals SET status = ?, updated_at = ?
            WHERE library_item_id = ? AND id = (
                SELECT id FROM nomenclature_proposals
                WHERE library_item_id = ? AND status != 'expired'
                ORDER BY created_at DESC LIMIT 1
            )
            """,
            (status, now, item_id, item_id),
        )
        conn.commit()
    finally:
        if own:
            conn.close()


# ---------------------------------------------------------------------------
# Phase 6B — el nombre que lleva el enlace de la carpeta de subidas
# ---------------------------------------------------------------------------

CONFIRMATION_TOKEN = "APLICAR_NOMENCLATURA"


def _refresh_media_info_from_real_file(item: dict, *, conn) -> None:
    """Phase 6B: overwrite library_items' video_codec/audio_codec/
    audio_languages/subtitle_languages with a real MediaInfo read of the
    actual file, when it disagrees with what's there (usually Radarr/
    Sonarr's own sync-time mediaInfo, or nothing at all for older rows).
    Silently does nothing if MediaInfo is unavailable/fails — the existing
    Phase 6A values (or lack thereof) are always a safe fallback."""
    from .media_info_service import read_media_info_summary

    # Cuál de las dos rutas se lee: path_mapping.py::ruta_de_lectura. Esta
    # función existe para corregir con el fichero real lo que dice
    # Radarr/Sonarr, así que leer de una ruta muerta la deja sin sentido.
    from .path_mapping import ruta_de_lectura
    path = ruta_de_lectura(item)
    if not path:
        return
    real = read_media_info_summary(path)
    if not real:
        return

    changed = any(item.get(k) != real.get(k) for k in real)
    if not changed:
        return

    conn.execute(
        """UPDATE library_items SET video_codec = ?, audio_codec = ?,
           audio_languages = ?, subtitle_languages = ?, updated_at = CURRENT_TIMESTAMP
           WHERE id = ?""",
        (real.get("video_codec"), real.get("audio_codec"),
         real.get("audio_languages"), real.get("subtitle_languages"), item.get("id")),
    )
    conn.commit()

    # audio_languages/subtitle_languages just changed from a real file read,
    # which is exactly what the Español column and the season pack's subtitle
    # rule are derived from — refresh them (and the season/series rollups above
    # this item) instead of leaving them stale until the next library sync.
    # Best-effort: a failure here must not break the nomenclature proposal
    # that's actually being built.
    try:
        from .library import recompute_spanish_flags
        recompute_spanish_flags(conn)
    except Exception:
        logger.warning("No se pudo recalcular el castellano (audio/subtítulos) tras leer el MediaInfo real", exc_info=True)

    # A manually-edited proposal (fields_json is only ever written by the
    # field editor's save_nomenclature_fields()) must not be silently
    # discarded just because the corrected codec/audio metadata differs from
    # what was stored — force_refresh=True below recomputes EVERY field from
    # scratch, including `source` from the raw filename, which overwrote a
    # user's own manual "BluRay" choice back to "BDReMux" in production the
    # moment any of the four narrow fields above disagreed even slightly.
    latest = get_latest_nomenclature_proposal(item.get("id"), conn=conn)
    if latest and latest.get("fields_json"):
        return
    build_nomenclature_proposal(item.get("id"), force_refresh=True, conn=conn)


def build_nomenclature_apply_plan(
    item_id: int,
    *,
    proposal_id: int | None = None,
    conn=None,
    source_override: str | None = None,
    provider_override: str | None = None,
) -> dict:
    """Con qué nombre de eMuwarez va el archivo a la carpeta de subidas. No toca nada.

    Devuelve la propuesta, el archivo (`source_path`, ruta local) y el nombre
    de eMuwarez (`nombre`, con extensión). Un archivo de la biblioteca conserva
    el nombre de Radarr/Sonarr y el de eMuwarez lo lleva su enlace; solo uno que
    ya está en la carpeta de subidas (`renombrable`) se renombra en su sitio,
    a `destination_path`."""
    from .upload_folder import in_uploads_folder
    from .path_mapping import ruta_de_lectura
    import os as _os

    own = conn is None
    conn = conn or connect()
    try:
        item = get_library_item_for_nomenclature(item_id, conn=conn)
        if not item:
            return {
                "status": "blocked",
                "errors": [t("Item no encontrado.")],
                "warnings": [],
                "source_path": None,
                "destination_path": None,
            }

        if source_override is not None or provider_override is not None:
            # The user already resolved a source-disparity by hand (the
            # automated-upload gate) — that choice must win over whatever
            # proposal_id/cached-latest would otherwise be reused, and forces
            # a fresh build (see build_nomenclature_proposal's own guard).
            proposal = build_nomenclature_proposal(
                item_id, conn=conn, source_override=source_override, provider_override=provider_override,
            )
        elif proposal_id:
            row = conn.execute(
                "SELECT * FROM nomenclature_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
            proposal = row_to_dict(row)
        else:
            # Phase 6B: invoke real MediaInfo against the actual file at
            # apply time (never during the cheap 6A preview) — its result
            # wins over Radarr/Sonarr's own mediaInfo when it disagrees,
            # since it inspects the file directly rather than trusting
            # whatever the *arr app reported at sync time. Best-effort: a
            # missing `mediainfo` binary or a parse failure just leaves the
            # Phase 6A values in place, it never blocks the apply flow.
            _refresh_media_info_from_real_file(item, conn=conn)
            proposal = get_latest_nomenclature_proposal(item_id, conn=conn)
            if sin_mediainfo(proposal):
                # Built while MediaInfo couldn't read the file: try again rather than apply that name.
                proposal = build_nomenclature_proposal(item_id, conn=conn)

        if not proposal:
            proposal = build_nomenclature_proposal(item_id, conn=conn)

        if proposal.get("status") == "blocked":
            prop_errors: list[str] = []
            try:
                prop_errors = json.loads(proposal.get("errors_json") or "[]")
            except Exception:
                pass
            return {
                "status": "blocked",
                "errors": [t("La propuesta de nomenclatura está bloqueada.")] + prop_errors,
                "warnings": [],
                "proposal": proposal,
                "source_path": ruta_de_lectura(item, conn=conn),
                "destination_path": None,
            }

        # La ruta de Radarr/Sonarr (/data/media/…) traducida a donde esta app
        # llega al fichero (un montaje SSHFS/NFS, por ejemplo).
        from .path_mapping import resolve_local_path
        elegida = ruta_de_lectura(item, conn=conn)
        source_path = (resolve_local_path(elegida, conn=conn) or elegida) if elegida else elegida
        # Un prepared_path en la carpeta de subidas con `path` fuera es un enlace
        # viejo de una subida, no el archivo: se parte del de Radarr/Sonarr.
        biblioteca = resolve_local_path(item.get("path"), conn=conn) or item.get("path")
        if (source_path and biblioteca and in_uploads_folder(source_path)
                and not in_uploads_folder(biblioteca)):
            source_path = biblioteca
        if not source_path:
            return {
                "status": "blocked",
                "errors": [t("El elemento no tiene ruta de archivo.")],
                "warnings": [], "proposal": proposal,
                "source_path": None, "destination_path": None,
            }
        from .mkv_title import to_filesystem_name
        # El título a pelo puede traer "/": pasa por la misma limpieza que el nombre.
        proposed_filename = (
            proposal.get("proposed_filename")
            or to_filesystem_name(proposal.get("proposed_title") or "")
            or "archivo"
        )
        from .full_disc import disc_folder_root
        from .upload_folder import covers_library
        from .uploadrr_contract import get_allowed_roots
        # A disc folder goes as a folder named after the release, and nothing inside a disc is ever renamed.
        disc = disc_folder_root(source_path) is not None
        nombre = proposed_filename + ("" if disc else _os.path.splitext(source_path)[1])
        renombrable = not disc and in_uploads_folder(source_path) and not covers_library(get_allowed_roots(conn))
        # `path` se guarda en el convenio de Radarr/Sonarr: tras renombrar, la misma carpeta.
        raw_source = item.get("path")
        return {
            "status": "ready",
            "errors": [],
            "warnings": [],
            "proposal": proposal,
            "item": {"id": item_id, "title": item.get("title")},
            "source_path": source_path,
            "nombre": nombre,
            "renombrable": renombrable,
            "destination_path": _os.path.join(_os.path.dirname(source_path), nombre) if renombrable else None,
            "raw_destination_path": destino_arr(raw_source, nombre) if renombrable and raw_source else None,
        }
    finally:
        if own:
            conn.close()


def destino_arr(raw: str, nombre: str) -> str:
    """`nombre` in the folder of `raw`, a path as Radarr/Sonarr stores it. A Windows one (`D:\\Media\\x.mkv`) keeps
    its folder and separators: posixpath would leave a bare file name there, which no mapping can find again."""
    from .path_mapping import is_windows_source
    if is_windows_source(raw):
        destino = ntpath.join(ntpath.dirname(raw), nombre)
        # Stored with `/` (`D:/Media/x.mkv`): it stays that way.
        return destino if "\\" in raw else destino.replace("\\", "/")
    return os.path.join(os.path.dirname(raw), nombre)


def renombrar_en_subidas(item_id: int, origen: str, destino: str, *, conn,
                         raw_destino: str | None = None, proposal_id: int | None = None,
                         dry_run: bool = False) -> dict:
    """Renombra en su sitio un archivo de la carpeta de subidas (filesystem_apply
    veta cualquier otro) y apunta la fila de la biblioteca al nombre nuevo."""
    from .filesystem_apply import apply_rename_plan, build_safe_rename_plan

    now = datetime.now(timezone.utc).isoformat()
    plan = build_safe_rename_plan(origen, destino)
    result = apply_rename_plan(plan, dry_run=dry_run)
    if dry_run:
        return result
    if result.get("status") == "applied":
        logger.info("Renombrado en la carpeta de subidas: %s → %s", origen, destino)
    else:
        logger.warning("No se renombró %s [%s]: %s", origen, result.get("status"),
                       "; ".join(result.get("errors", [])) or result.get("message") or "")
    try:
        cursor = conn.execute(
            """
            INSERT INTO filesystem_operations (
                operation_type, status, library_item_id, proposal_id,
                source_path, destination_path, base_path,
                dry_run, warnings_json, errors_json, result_json,
                created_at, updated_at, applied_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan.get("operation_type", "nomenclature_rename"), result.get("status", "planned"),
                item_id, proposal_id, origen, destino, None, 0,
                json.dumps(result.get("warnings", []), ensure_ascii=False),
                json.dumps(result.get("errors", []), ensure_ascii=False),
                json.dumps(result, ensure_ascii=False, default=str),
                now, now, result.get("applied_at"),
            ),
        )
        result["operation_id"] = cursor.lastrowid
        conn.commit()
    except Exception:
        # El historial es opcional; lo de abajo no.
        logger.warning("No se pudo guardar el historial del renombrado de %s", origen, exc_info=True)
    if result.get("status") == "applied":
        try:
            # `path` en el convenio de Radarr/Sonarr; prepared_path, el archivo local.
            conn.execute(
                """UPDATE library_items
                   SET path = ?, prepared_path = ?, nomenclature_applied_at = ?,
                       nomenclature_status = 'Correcta', updated_at = ?
                   WHERE id = ?""",
                (raw_destino or destino, destino, now, now, item_id),
            )
            conn.commit()
        except Exception as exc:
            # El fichero ya se movió: si la biblioteca no lo sigue, los pasos
            # siguientes lo buscarían en la ruta vieja.
            conn.rollback()
            logger.exception("Renombrado hecho pero sin anotar en la biblioteca (item %s)", item_id)
            result["status"] = "failed"
            result["errors"] = list(result.get("errors") or []) + [
                t("El archivo se renombró a {destino}, pero no se pudo anotar en la base de datos: {error}",
                  destino=destino, error=texto_de_error(exc))]
    return result


def apply_nomenclature_proposal(
    item_id: int,
    *,
    proposal_id: int | None = None,
    dry_run: bool = True,
    apply: bool = False,
    confirmation: str | None = None,
    conn=None,
    source_override: str | None = None,
    provider_override: str | None = None,
) -> dict:
    """Renombra en su sitio, solo si el archivo está en la carpeta de subidas.

    Uno de la biblioteca no se renombra nunca (Jellyfin lo lee con el nombre de
    Radarr/Sonarr): para ese queda en vista previa, con `renombrable` a False."""
    from .filesystem_apply import SOLO_EN_SUBIDAS

    own = conn is None
    conn = conn or connect()
    try:
        if dry_run:
            apply = False
        plan = build_nomenclature_apply_plan(
            item_id, proposal_id=proposal_id, conn=conn,
            source_override=source_override, provider_override=provider_override,
        )
        base_result = {
            "dry_run": True,
            "apply": False,
            "status": plan["status"],
            "source_path": plan.get("source_path"),
            "destination_path": plan.get("destination_path"),
            "nombre": plan.get("nombre"),
            "renombrable": bool(plan.get("renombrable")),
            "proposal": plan.get("proposal"),
            "warnings": plan.get("warnings", []),
            "errors": list(plan.get("errors", [])),
            "message": None,
            "operation_id": None,
        }
        if plan["status"] == "blocked":
            base_result["message"] = t("Plan bloqueado. Ver errors.")
            return base_result
        if not plan.get("renombrable"):
            base_result["status"] = "blocked"
            base_result["message"] = t(SOLO_EN_SUBIDAS)
            if apply:
                base_result["errors"].append(t(SOLO_EN_SUBIDAS))
            return base_result
        if apply and confirmation != CONFIRMATION_TOKEN:
            base_result["status"] = "blocked"
            base_result["errors"].append(
                t("Para aplicar cambios reales debes confirmar escribiendo {token}.", token=CONFIRMATION_TOKEN))
            base_result["message"] = t("Confirmación requerida: {token}", token=CONFIRMATION_TOKEN)
            return base_result

        pid = (plan.get("proposal") or {}).get("id")
        result = renombrar_en_subidas(
            item_id, plan["source_path"], plan["destination_path"], conn=conn,
            raw_destino=plan.get("raw_destination_path"), proposal_id=pid, dry_run=not apply,
        )
        if apply and result.get("status") == "applied" and pid:
            marcar_nombre_aplicado(item_id, plan["destination_path"], conn=conn, proposal_id=pid)
        return {**base_result, **{k: v for k, v in result.items() if k != "proposal"},
                "dry_run": not apply, "apply": apply,
                "destination_path": plan["destination_path"]}
    finally:
        if own:
            conn.close()


def marcar_nombre_aplicado(item_id: int, ruta: str, *, conn, proposal_id: int | None = None) -> None:
    """La propuesta se aplicó a `ruta`, en la carpeta de subidas: el enlace, la
    copia o el propio archivo renombrado.

    Solo la propuesta: la fila de un archivo de la biblioteca sigue describiendo
    el de Radarr/Sonarr, que no cambia de nombre (su nomenclature_status es el
    veredicto sobre ESE nombre)."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """UPDATE nomenclature_proposals SET status = 'applied', applied_path = ?,
               applied_at = ?, updated_at = ?
           WHERE id = COALESCE(?, (SELECT id FROM nomenclature_proposals
                                   WHERE library_item_id = ? AND status != 'expired'
                                   ORDER BY created_at DESC LIMIT 1))""",
        (ruta, now, now, proposal_id, item_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Consultas que vivían dentro de los endpoints (auditoría, hallazgo 6.2)
# ---------------------------------------------------------------------------

def item_tmdb_reference(item_id: int, *, conn=None) -> tuple[str | None, str | None]:
    """(tmdb_id, item_type) de un elemento, para consultar sus proveedores en
    TMDb. Devuelve (None, None) si no existe."""
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute(
            "SELECT tmdb_id, item_type FROM library_items WHERE id = ?", (item_id,)
        ).fetchone()
        return (row["tmdb_id"], row["item_type"]) if row else (None, None)
    finally:
        if own:
            conn.close()


def save_manual_nomenclature_fields(item_id: int, fields: dict, preview: dict, *, conn) -> None:
    """Guarda una propuesta editada a mano, expirando la anterior.

    Vivía dentro del endpoint: un INSERT de dieciséis columnas escrito en el
    controlador HTTP, con seis líneas de comentario explicando en qué columna
    escribir y por qué la de al lado era huérfana. Eso es conocimiento de
    dominio y este es su sitio."""
    import json as _json
    from datetime import datetime, timezone

    ahora = datetime.now(timezone.utc).isoformat()
    item = get_library_item_for_nomenclature(item_id, conn=conn)
    conn.execute(
        "UPDATE nomenclature_proposals SET status='expired', updated_at=? "
        "WHERE library_item_id=? AND status NOT IN ('applied','expired')",
        (ahora, item_id),
    )
    conn.execute(
        """INSERT INTO nomenclature_proposals
           (library_item_id, status, proposed_torrent_name, proposed_filename, proposed_title,
            fields_json, year, resolution, source, provider_final,
            video_codec, audio_summary, subtitle_summary, release_tag,
            internal_mkv_title, raw_json, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            item_id, "valid",
            preview.get("torrent_name") or "",
            # Con esta columna se renombra el archivo, así que va en la forma de archivo.
            preview.get("internal_mkv_title") or "",
            fields.get("title"),
            _json.dumps(fields, ensure_ascii=False),
            fields.get("year"),
            fields.get("resolution"),
            # La columna `source`, la misma que escriben build_nomenclature_proposal
            # y save_nomenclature_proposal y la que lee la ficha de la subida —
            # NO la columna source_final, huérfana que nadie más lee y en la que
            # esto escribía por error, dejando `source` (y todos los demás campos
            # técnicos) a NULL en una propuesta editada a mano.
            fields.get("source"),
            fields.get("provider"),
            fields.get("video_codec"),
            fields.get("audio_summary"),
            fields.get("subs"),
            fields.get("tag"),
            preview.get("internal_mkv_title") or "",
            # Like an automatic proposal: the file it was made for (so it expires when the file is replaced) and its
            # DV/HDR, which has no column and a season pack reads from here.
            _json.dumps({"item_id": item_id, "huella": _huella(item, conn) if item else None,
                         "dynamic_range": fields.get("dynamic_range")}, ensure_ascii=False),
            ahora, ahora,
        ),
    )
    conn.commit()
