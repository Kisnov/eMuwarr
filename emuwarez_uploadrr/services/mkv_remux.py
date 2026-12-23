"""MKV track reordering + professional track naming via mkvmerge (Phase 12A).

Reorders and renames the EXISTING audio/subtitle/video tracks of a .mkv — a
real remux (stream copy, no re-encode): mkvmerge rewrites the container with
the tracks in the desired order and each one relabeled with a clear,
human-readable name (so a player's track-selector menu shows e.g. "Español
(Castellano) - DD+ 5.1" instead of a blank name or "Track 2"). Video/audio/
subtitle DATA is never touched — this changes container metadata/structure
only, nothing is re-encoded.

Default priority order (audio AND subtitles, independently): Español
(Castellano) → Català → Inglés → everything else, in original relative order.

SAFETY CONTRACT:
- dry_run=True by default; apply_remux() requires confirmation=REMUX_CONFIRMATION_TOKEN.
- Nunca escribe en un fichero con más de un enlace duro: sería escribir también
  en el torrent que lo siembra. La cola edita entonces una copia por reflink en
  la carpeta de subidas (upload_queue._preparar_fichero).
- Output is written to a temp file in the SAME directory as the original (same
  filesystem — works over SSHFS/NFS where a cross-device write would fail),
  then atomically replaces the original with os.replace(). If mkvmerge fails,
  the temp file is removed and the original is left untouched.
- mkvmerge is never called in tests (caller must mock subprocess / read_tracks_json).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import weakref
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

from .. import i18n
from ..database import connect
from .emu_format import (SECUNDARIAS, cualificadores, format_channels, has_language_tag, resolve_audio_language,
                         resolve_language)
from .uploadrr_progress import parse_mkvmerge_gui_progress

logger = logging.getLogger("emuwarez.mkv_remux")

# Los mkvmerge en marcha, para pararlos al apagar el servidor (detener_remuxes).
_REMUXES: set[subprocess.Popen] = set()
_REMUXES_LOCK = threading.Lock()
_apagando = False

# One lock per file being edited, dropped once nobody holds or waits for it.
_FILE_LOCKS: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()
_FILE_LOCKS_GUARD = threading.Lock()

REMUX_CONFIRMATION_TOKEN = "REORDENAR_PISTAS"


@contextmanager
def editing_file(path: str, on_wait: Callable[[], None] | None = None) -> Iterator[None]:
    """Only one thread at a time edits (or links, or clones) the same real file: two uploads preparing one source
    wrote the same temporary file and left the original truncated. Whoever waited must read the file again: the other
    one may have edited or linked it. `on_wait` is called once if there is somebody to wait for. The locks live in
    this process (one server process): the CLI, a process of its own, neither holds nor waits for them.

    Reentrant, so a caller can cover «look, edit and link» around apply_remux. To never deadlock: hold one file at a
    time (release the original before editing its copy), don't enter with an open write transaction, and don't take
    LINKS_LOCK or enter holding _REMUXES_LOCK."""
    real = os.path.realpath(path)
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.get(real)
        if lock is None:
            lock = _FILE_LOCKS[real] = threading.RLock()
    if not lock.acquire(blocking=False):
        if on_wait:
            on_wait()
        lock.acquire()
    try:
        yield
    finally:
        lock.release()


def _get_target_path(library_item_id: int, conn) -> tuple[str | None, bool]:
    """Track reorder/rename is independent of nomenclature — it only needs a
    real .mkv on disk, so it can be tried before nomenclature has ever run.
    Prefers `prepared_path` (the copy about to be uploaded, from a hardlink or
    a rename) when nomenclature already ran AND that copy still exists on
    disk; otherwise falls back to the item's own file, resolved to the local
    mount — same rule as everywhere else that reads from a library item, see
    path_mapping.py::ruta_de_lectura. Returns (path, is_prepared)."""
    from .path_mapping import resolve_local_path, ruta_de_lectura
    row = conn.execute(
        "SELECT path, prepared_path FROM library_items WHERE id = ?", (library_item_id,)
    ).fetchone()
    if not row:
        return None, False
    item = {"path": row["path"], "prepared_path": row["prepared_path"]}
    elegida = ruta_de_lectura(item, conn=conn)
    if not elegida:
        return None, False
    local = resolve_local_path(elegida, conn=conn) or elegida
    is_prepared = bool(item["prepared_path"]) and elegida == item["prepared_path"]
    return local, is_prepared

# ---------------------------------------------------------------------------
# Language: display name + sort priority + Latin-Spanish detection
# ---------------------------------------------------------------------------

# Spanish display names for a track's language, keyed by normalized ISO 639-1/
# 639-2 (both bibliographic and terminological where they differ) codes —
# mirrors the ESP/CAT/ENG/... codes emu_format.LANG_MAP already uses elsewhere
# in the app, spelled out here for a track-selector menu. Covers the ISO 639-1
# set (not just the handful realistic for a Spanish tracker) so an unusual
# language still gets a proper Spanish name instead of falling back to the
# raw code — see lang_display_name().
_LANG_DISPLAY: dict[str, str] = {
    "es": "Español (Castellano)", "spa": "Español (Castellano)",
    "ca": "Català", "cat": "Català",
    "en": "Inglés", "eng": "Inglés",
    "fr": "Francés", "fra": "Francés", "fre": "Francés",
    "de": "Alemán", "deu": "Alemán", "ger": "Alemán",
    "it": "Italiano", "ita": "Italiano",
    "pt": "Portugués", "por": "Portugués",
    "ja": "Japonés", "jpn": "Japonés",
    "ko": "Coreano", "kor": "Coreano",
    "ru": "Ruso", "rus": "Ruso",
    "zh": "Chino", "chi": "Chino", "zho": "Chino",
    "eu": "Euskera", "baq": "Euskera", "eus": "Euskera",
    "gl": "Gallego", "glg": "Gallego",
    "af": "Afrikáans", "afr": "Afrikáans",
    "sq": "Albanés", "sqi": "Albanés", "alb": "Albanés",
    "am": "Amárico", "amh": "Amárico",
    "ar": "Árabe", "ara": "Árabe",
    "hy": "Armenio", "hye": "Armenio", "arm": "Armenio",
    "az": "Azerí", "aze": "Azerí",
    "be": "Bielorruso", "bel": "Bielorruso",
    "bn": "Bengalí", "ben": "Bengalí",
    "bs": "Bosnio", "bos": "Bosnio",
    "bg": "Búlgaro", "bul": "Búlgaro",
    "my": "Birmano", "mya": "Birmano", "bur": "Birmano",
    "hr": "Croata", "hrv": "Croata",
    "cs": "Checo", "ces": "Checo", "cze": "Checo",
    "da": "Danés", "dan": "Danés",
    "nl": "Neerlandés", "nld": "Neerlandés", "dut": "Neerlandés",
    "eo": "Esperanto", "epo": "Esperanto",
    "et": "Estonio", "est": "Estonio",
    "fi": "Finlandés", "fin": "Finlandés",
    "ka": "Georgiano", "kat": "Georgiano", "geo": "Georgiano",
    "el": "Griego", "ell": "Griego", "gre": "Griego",
    "gu": "Guyaratí", "guj": "Guyaratí",
    "he": "Hebreo", "heb": "Hebreo",
    "hi": "Hindi", "hin": "Hindi",
    "hu": "Húngaro", "hun": "Húngaro",
    "is": "Islandés", "isl": "Islandés", "ice": "Islandés",
    "id": "Indonesio", "ind": "Indonesio",
    "ga": "Irlandés", "gle": "Irlandés",
    "kn": "Canarés", "kan": "Canarés",
    "kk": "Kazajo", "kaz": "Kazajo",
    "km": "Jemer", "khm": "Jemer",
    "ku": "Kurdo", "kur": "Kurdo",
    "lo": "Lao", "lao": "Lao",
    "la": "Latín", "lat": "Latín",
    "lv": "Letón", "lav": "Letón",
    "lt": "Lituano", "lit": "Lituano",
    "mk": "Macedonio", "mkd": "Macedonio", "mac": "Macedonio",
    "ms": "Malayo", "msa": "Malayo", "may": "Malayo",
    "ml": "Malayalam", "mal": "Malayalam",
    "mt": "Maltés", "mlt": "Maltés",
    "mr": "Maratí", "mar": "Maratí",
    "mn": "Mongol", "mon": "Mongol",
    "ne": "Nepalí", "nep": "Nepalí",
    "no": "Noruego", "nor": "Noruego",
    "nb": "Noruego (Bokmål)", "nob": "Noruego (Bokmål)",
    "nn": "Noruego (Nynorsk)", "nno": "Noruego (Nynorsk)",
    "fil": "Filipino",
    "fa": "Persa", "fas": "Persa", "per": "Persa",
    "pl": "Polaco", "pol": "Polaco",
    "pa": "Panyabí", "pan": "Panyabí",
    "ro": "Rumano", "ron": "Rumano", "rum": "Rumano",
    "sr": "Serbio", "srp": "Serbio",
    "si": "Cingalés", "sin": "Cingalés",
    "sk": "Eslovaco", "slk": "Eslovaco", "slo": "Eslovaco",
    "sl": "Esloveno", "slv": "Esloveno",
    "so": "Somalí", "som": "Somalí",
    "sw": "Suajili", "swa": "Suajili",
    "sv": "Sueco", "swe": "Sueco",
    "tl": "Tagalo", "tgl": "Tagalo",
    "ta": "Tamil", "tam": "Tamil",
    "te": "Telugu", "tel": "Telugu",
    "th": "Tailandés", "tha": "Tailandés",
    "tr": "Turco", "tur": "Turco",
    "uk": "Ucraniano", "ukr": "Ucraniano",
    "ur": "Urdu", "urd": "Urdu",
    "uz": "Uzbeko", "uzb": "Uzbeko",
    "vi": "Vietnamita", "vie": "Vietnamita",
    "cy": "Galés", "cym": "Galés", "wel": "Galés",
    "xh": "Xhosa", "xho": "Xhosa",
    "yi": "Yidis", "yid": "Yidis",
    "zu": "Zulú", "zul": "Zulú",
}
_LATIN_SPANISH_NAME = "Español (Latinoamérica)"
_VALENCIAN_NAME = "Valencià"
_UNKNOWN_LANG_NAME = "Desconocido"

# Sort priority for the top 3 (0 = highest); everything else is bucket 3 and
# keeps its original relative order (Python's sort is stable).
_PRIORITY_CASTILIAN, _PRIORITY_CATALAN, _PRIORITY_ENGLISH, _PRIORITY_OTHER = 0, 1, 2, 3

# El idioma de la pista lo decide emu_format.resolve_language, el mismo que
# usan el nombre del release y la columna Español: latino y valenciano solo se
# distinguen por el BCP-47 (`language_ietf`) o por el nombre de la pista.
_NOMBRE_POR_CODIGO = {
    "ESP": "Español (Castellano)", "LAT": _LATIN_SPANISH_NAME,
    "CAT": "Català", "VAL": _VALENCIAN_NAME,
    "ENG": "Inglés", "UND": _UNKNOWN_LANG_NAME, "ZXX": "Sin diálogo",
}


def _normalize_lang_code(lang: str | None) -> str:
    return (lang or "und").strip().lower()


def lang_display_name(lang: str | None, lang_ietf: str | None = None, existing_name: str | None = None) -> str:
    """Human-readable, Spanish-audience display name for a track's language."""
    codigo = resolve_language(lang, lang_ietf, existing_name)
    if codigo in _NOMBRE_POR_CODIGO:
        return _NOMBRE_POR_CODIGO[codigo]
    code = _normalize_lang_code(lang)
    return _LANG_DISPLAY.get(code) or _LANG_DISPLAY.get(code.split("-")[0], code.upper())


# Lo que se puede elegir en Ver Pistas para una pista de audio sin idioma. El
# código va tal cual a mkvpropedit/mkvmerge; el nombre, de lang_display_name.
IDIOMAS_ELEGIBLES = ("spa", "es-419", "cat", "ca-valencia", "eng", "fra", "ger", "ita", "por", "jpn", "kor", "zxx")


# The tag to write when only the track's name says the language («Castellano» on an `und` track): without it the file
# reaches the tracker with no language, whatever its name says. Which names say it: emu_format.resolve_audio_language.
TAG_BY_CODE = {"ESP": "spa", "LAT": "es-419", "CAT": "cat", "VAL": "ca-valencia", "ENG": "eng"}


def opciones_de_idioma() -> list[dict]:
    return [{"code": c, "label": lang_display_name(c) + (" (zxx)" if c == "zxx" else "")} for c in IDIOMAS_ELEGIBLES]


def _por_id(overrides: dict | None) -> dict[int, dict]:
    """Los overrides por id de pista. Guardados en el trabajo vuelven del JSON
    con la clave en texto ("5"), y así no casaban con ninguna pista."""
    salida: dict[int, dict] = {}
    for clave, ov in (overrides or {}).items():
        try:
            salida[int(clave)] = ov or {}
        except (TypeError, ValueError):
            continue
    return salida


def _misma_pista(pista: dict, vista: dict) -> bool:
    """Si `pista` (de mkvmerge -J) es la que se vio como `vista`. Un reordenado conserva el UID; el resto descarta otro
    archivo con los mismos UID (1, 2, 3…). El UID tiene 64 bits y `vista` pasó por el navegador, que lo redondea a un
    double: se compara redondeado. Lo que cambia una edición (nombre, banderas, un idioma que faltaba) no cuenta."""
    props = pista.get("properties") or {}
    idioma = lang_display_name(vista.get("language"))
    return (float(props.get("uid") or 0) == float(vista.get("uid") or 0)
            and pista.get("type") == vista.get("type") and pista.get("codec") == vista.get("codec")
            and idioma in (_UNKNOWN_LANG_NAME, lang_display_name(props.get("language"))))


def fijar_pistas(overrides: dict | None, vistas: list[dict] | None) -> dict | None:
    """Los overrides con la pista a la que se refiere cada uno (`pista`), según la tabla que vio el usuario
    (`ordered_tracks`): el id de mkvmerge es una posición, y cambia si otra subida reordena el archivo antes de
    aplicarlos. Los que ya la llevan se quedan como están. `repeated_uid`: the UID (zero or none too) doesn't tell that
    track from another one of the file. A pin without it is from before it was noted."""
    por_id = {str(v.get("id")): v for v in vistas or [] if v.get("type")}
    uids = [float(v.get("uid") or 0) for v in por_id.values()]

    def pin(vista: dict) -> dict:
        uid = float(vista.get("uid") or 0)
        return {**{k: vista.get(k) for k in ("uid", "type", "codec", "language")},
                "repeated_uid": not uid or uids.count(uid) > 1}

    return {tid: {**ov, "pista": pin(por_id[str(tid)])}
            if ov and not ov.get("pista") and str(tid) in por_id else ov
            for tid, ov in (overrides or {}).items()} or None


def overrides_al_dia(overrides: dict | None, mkv_json: dict) -> dict[int, dict] | None:
    """Los overrides con el id que tiene ahora cada pista fijada (fijar_pistas), o None si alguna ya no está. Uno sin
    fijar se queda con su id. La que sigue donde se vio vale aunque otra case también: hay MKV con los UID repetidos o a
    cero. Also None when another upload has since tagged an untagged track with a language other than the chosen one."""
    salida: dict[int, dict] = {}
    por_id = {p["id"]: p.get("properties") or {} for p in mkv_json.get("tracks") or []}
    for tid, ov in _por_id(overrides).items():
        if ov.get("pista"):
            iguales = [p["id"] for p in mkv_json.get("tracks") or [] if _misma_pista(p, ov["pista"])]
            if tid not in iguales:
                if len(iguales) != 1:
                    return None
                tid = iguales[0]
            if tid in salida:  # dos elecciones no pueden ir a la misma pista
                return None
            now = por_id[tid].get("language"), por_id[tid].get("language_ietf")
            if (ov.get("language") in IDIOMAS_ELEGIBLES and not has_language_tag(ov["pista"].get("language"))
                    and has_language_tag(*now) and resolve_language(*now) != resolve_language(ov["language"])):
                return None
        salida[tid] = ov
    return salida


def refijar_pistas(overrides: dict[int, dict], quedaron: list[dict], mkv_json: dict) -> dict | None:
    """Los overrides, por el id de antes de apply_remux, fijados a las pistas del archivo que dejó: `quedaron` son sus
    `ordered_tracks`, en el orden que tienen ahora. Al reordenar, mkvmerge da otro UID a los repetidos o a cero, y un
    reintento no los encontraría."""
    ahora = {p["id"]: n for n, p in enumerate(quedaron)}
    return fijar_pistas({ahora[tid]: {k: v for k, v in ov.items() if k != "pista"}
                         for tid, ov in overrides.items() if tid in ahora}, build_track_plan(mkv_json)["tracks"])


def idiomas_elegidos(overrides: dict | None) -> dict[int, str]:
    """El idioma elegido para cada pista sin idioma, sacado de los overrides."""
    return {tid: ov["language"] for tid, ov in _por_id(overrides).items()
            if ov.get("language") in IDIOMAS_ELEGIBLES}


def idiomas_por_posicion(idiomas: dict | None) -> dict[int, str]:
    """{posición de la pista de audio, desde 1: código} limpio: las claves que
    vuelven del JSON del trabajo en texto pasan a número y lo que no es una
    opción de IDIOMAS_ELEGIBLES se descarta."""
    salida: dict[int, str] = {}
    for clave, codigo in (idiomas or {}).items():
        try:
            posicion = int(clave)
        except (TypeError, ValueError):
            continue
        if posicion > 0 and codigo in IDIOMAS_ELEGIBLES:
            salida[posicion] = codigo
    return salida


def overrides_de_idiomas(mkv_json: dict | None, idiomas: dict | None, *, keep_named: bool = False) -> dict[int, dict]:
    """Los overrides de remux ({id de pista: {"language": código}}) de UN fichero
    para los idiomas elegidos por posición de audio, la misma posición que usan
    el asistente y build_mediainfo_report. Solo para pistas sin idioma: un pack
    elige una vez para todos sus capítulos, y en uno que sí trae el idioma no se
    pisa (build_track_plan tampoco lo haría). The choice wins over what the track's name says, except with
    `keep_named` (a pack): the same position can be another language in an episode whose track says so."""
    elegidos = idiomas_por_posicion(idiomas)
    if not elegidos or not mkv_json:
        return {}
    audio = [t for t in (mkv_json.get("tracks") or []) if t.get("type") == "audio"]
    salida: dict[int, dict] = {}
    for posicion, codigo in elegidos.items():
        if posicion > len(audio):
            continue
        pista = audio[posicion - 1]
        props = pista.get("properties") or {}
        tags = props.get("language"), props.get("language_ietf")
        if not has_language_tag(*tags) and not (
                keep_named and resolve_audio_language(*tags, props.get("track_name")) != "UND"):
            salida[pista["id"]] = {"language": codigo}
    return salida


def _secundarias_por_mediainfo(ruta: str) -> list[bool]:
    """Si cada pista de audio es secundaria según MediaInfo, en orden: el ServiceKind de AC-3 no sale en mkvmerge."""
    from .media_info_service import es_secundaria
    from .media_probe import media_tracks, run_mediainfo_json
    try:
        info = run_mediainfo_json(Path(ruta))
    except (OSError, RuntimeError, ValueError):
        return []
    return [es_secundaria(t) for t in media_tracks(info) if t.get("@type") == "Audio"]


def idiomas_de_las_pistas(ruta: str | None, *, overrides: dict | None = None,
                          idiomas: dict | None = None, solo_principales: bool = False,
                          only_tags: bool = False, read: dict | None = None) -> list[str] | None:
    """El código de cada pista de audio de un MKV, en su orden, con el idioma elegido en «Ver pistas» puesto en las que
    no traen (`overrides` por id de pista, o `idiomas` por posición): lo que tendrá el fichero preparado. Las que siguen
    sin idioma salen "UND". None si no es un MKV o no se leen sus pistas.
    `solo_principales`: sin comentarios ni audiodescripción, salvo que todas lo sean (lo que miran las normas).
    `only_tags`: what the file itself carries; a language that only the track's name says is "UND" too.
    `read`: its read_tracks_json, for a caller that already has it."""
    if not ruta or not ruta.lower().endswith(".mkv"):
        return None
    leido = read or read_tracks_json(ruta)
    if not leido.get("ok"):
        return None
    elegidos = (idiomas_elegidos(overrides_al_dia(overrides, leido["data"]))
                or idiomas_elegidos(overrides_de_idiomas(leido["data"], idiomas)))
    audio = [p for p in leido["data"].get("tracks") or [] if p.get("type") == "audio"]
    if solo_principales:
        por_mediainfo = _secundarias_por_mediainfo(ruta)
        if len(por_mediainfo) != len(audio):
            por_mediainfo = [False] * len(audio)
        audio = [p for p, secundaria in zip(audio, por_mediainfo) if not secundaria and not SECUNDARIAS & set(
            cualificadores((p.get("properties") or {}).get("track_name"), p.get("properties")))] or audio
    salida = []
    for pista in audio:
        props = pista.get("properties") or {}
        if pista.get("id") in elegidos and not has_language_tag(props.get("language"), props.get("language_ietf")):
            salida.append(resolve_language(elegidos[pista["id"]]))
        else:
            salida.append(resolve_audio_language(props.get("language"), props.get("language_ietf"),
                                                 None if only_tags else props.get("track_name")))
    return salida


def lang_priority(lang: str | None, lang_ietf: str | None = None, existing_name: str | None = None) -> int:
    codigo = resolve_language(lang, lang_ietf, existing_name)
    if codigo == "ESP":
        return _PRIORITY_CASTILIAN
    if codigo in ("CAT", "VAL"):
        return _PRIORITY_CATALAN
    if codigo == "ENG":
        return _PRIORITY_ENGLISH
    return _PRIORITY_OTHER


# ---------------------------------------------------------------------------
# Codec / resolution labels for the track name
# ---------------------------------------------------------------------------

def _audio_codec_label(mkv_codec: str | None) -> str:
    text = (mkv_codec or "").lower()
    if "truehd" in text:
        return "TrueHD"
    # MLP is TrueHD's underlying codec name — mkvmerge/MediaInfo sometimes
    # report it as e.g. "MLP FBA 16-ch" with no "TrueHD" substring at all
    # (confirmed against a real library: 3 tracks would've fallen through to
    # the raw codec string otherwise). Kept as its own label ("MLP"), matching
    # legacy.py's existing audio_codec() convention.
    if "mlp" in text:
        return "MLP"
    if "dts-hd master" in text or "dts-hd ma" in text:
        return "DTS-HD MA"
    if "dts-hd" in text:
        return "DTS-HD HRA"
    if "dts" in text:
        return "DTS"
    if "e-ac-3" in text or "eac3" in text or "dolby digital plus" in text:
        return "DD+"
    if "ac-3" in text or "ac3" in text or "dolby digital" in text:
        return "DD"
    if "aac" in text:
        return "AAC"
    if "flac" in text:
        return "FLAC"
    if "opus" in text:
        return "Opus"
    if "pcm" in text:
        return "PCM"
    return (mkv_codec or "").strip() or "?"


def _video_codec_label(mkv_codec: str | None) -> str:
    text = (mkv_codec or "").lower()
    if "hevc" in text or "h.265" in text or "h265" in text:
        return "HEVC"
    if "avc" in text or "h.264" in text or "h264" in text:
        return "AVC"
    if "av1" in text:
        return "AV1"
    if "vp9" in text:
        return "VP9"
    return (mkv_codec or "").strip() or "?"


def _subtitle_codec_label(mkv_codec: str | None) -> str:
    text = (mkv_codec or "").lower()
    if "pgs" in text:
        return "PGS"
    if "srt" in text or "subrip" in text:
        return "SRT"
    if "substation" in text:
        return "ASS"
    if "vobsub" in text:
        return "VobSub"
    return (mkv_codec or "").strip() or "?"


def _resolution_label(pixel_dimensions: str | None) -> str | None:
    if not pixel_dimensions or "x" not in pixel_dimensions:
        return None
    try:
        _, h = pixel_dimensions.lower().split("x", 1)
        height = int(h.strip())
    except (ValueError, TypeError):
        return None
    if height >= 2000:
        return "2160p"
    if height >= 1000:
        return "1080p"
    if height >= 700:
        return "720p"
    if height >= 550:
        return "576p"
    return "480p"


# ---------------------------------------------------------------------------
# mkvmerge availability + track reading
# ---------------------------------------------------------------------------

# Qué se le hace a las pistas antes de subir. Son DOS cosas independientes
# —colocarlas en orden y ponerles nombre— y hasta ahora el ajuste solo decidía
# la primera, dando por hecho que renombrar se hacía siempre.
#
# Los dos costes son muy distintos, y por eso interesa poder elegirlos por
# separado:
#
#   renombrar   mkvpropedit edita la cabecera EN EL SITIO, sin copiar los
#               datos. Casi instantáneo por grande que sea el fichero.
#   reordenar   obliga a rehacer el contenedor con mkvmerge y a sustituir el
#               fichero (os.replace), y tarda en proporción al tamaño.
#
# Los dos escriben en el fichero, así que solo se hacen en uno que no comparte
# nadie (st_nlink == 1). Si lo comparte un torrent, renombrar va a una copia
# por reflink y reordenar se omite (ver upload_queue._preparar_fichero).
MODO_REORDENAR_Y_RENOMBRAR = "reordenar_y_renombrar"
MODO_SOLO_RENOMBRAR = "solo_renombrar"
MODO_SOLO_REORDENAR = "solo_reordenar"
MODO_NINGUNO = "ninguno"

MODOS_PISTAS = (
    MODO_REORDENAR_Y_RENOMBRAR,
    MODO_SOLO_RENOMBRAR,
    MODO_SOLO_REORDENAR,
    MODO_NINGUNO,
)

# Lo que enseña la interfaz. Aquí y no en el frontend para que no haya dos
# listas que se puedan desincronizar (lo vigila tests/test_copias_frontend).
ETIQUETAS_MODO_PISTAS = {
    MODO_REORDENAR_Y_RENOMBRAR: "Reordenar y renombrar",
    MODO_SOLO_RENOMBRAR: "Solo renombrar",
    MODO_SOLO_REORDENAR: "Solo reordenar",
    MODO_NINGUNO: "Ninguno",
}

# Sigue siendo el de antes: reordenar reescribe el fichero entero, así que de
# fábrica solo se renombra.
MODO_PISTAS_POR_DEFECTO = MODO_SOLO_RENOMBRAR


def modo_pistas(conn=None) -> str:
    """Qué se le hace a las pistas: uno de MODOS_PISTAS.

    Lee el ajuste nuevo (`remux.track_mode`) y, si no está escrito todavía,
    traduce el viejo de sí/no (`remux.reorder_tracks`) en vez de caer al valor
    de fábrica: quien tuviera reordenar activado se lo encontraría apagado
    después de actualizar, sin haber tocado nada.
    """
    own = conn is None
    if own:
        from ..database import connect as _connect
        conn = _connect()
    try:
        from .settings import get_setting_canonical
        valor = (get_setting_canonical(conn, "remux.track_mode") or "").strip()
        if valor in MODOS_PISTAS:
            return valor
        viejo = get_setting_canonical(conn, "remux.reorder_tracks")
        if viejo is not None:
            return (MODO_REORDENAR_Y_RENOMBRAR if (viejo or "") == "true"
                    else MODO_SOLO_RENOMBRAR)
        return MODO_PISTAS_POR_DEFECTO
    except Exception:
        return MODO_PISTAS_POR_DEFECTO
    finally:
        if own:
            conn.close()


def reordena(modo: str) -> bool:
    return modo in (MODO_REORDENAR_Y_RENOMBRAR, MODO_SOLO_REORDENAR)


def renombra(modo: str) -> bool:
    return modo in (MODO_REORDENAR_Y_RENOMBRAR, MODO_SOLO_RENOMBRAR)


def toca_el_fichero(modo: str) -> bool:
    """Con "Ninguno" no hay nada que ejecutar y la fase se salta entera."""
    return modo != MODO_NINGUNO


def check_mkvmerge_available() -> dict:
    path = shutil.which("mkvmerge")
    if path:
        return {"available": True, "path": path}
    return {"available": False, "path": None, "message": i18n.t("mkvmerge no encontrado en PATH (instala mkvtoolnix)")}


def read_tracks_json(path: str) -> dict:
    """Run `mkvmerge -J <path>` and return the parsed identification JSON, or
    {"ok": False, "error": ...} on any failure. Never raises."""
    try:
        result = subprocess.run(
            ["mkvmerge", "-J", path],
            capture_output=True, text=True, timeout=60, shell=False,
        )
    except FileNotFoundError:
        return {"ok": False, "error": i18n.t("mkvmerge no encontrado al ejecutar.")}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": i18n.t("mkvmerge -J agotó el timeout de 60s.")}
    # mkvmerge -J still prints valid JSON even with warnings (exit 1); only a
    # genuine failure (exit 2, or unparsable output) counts as an error here.
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError):
        return {"ok": False, "error": (result.stderr or i18n.t("Salida de mkvmerge -J no es JSON válido.")).strip()}
    # Un fichero vacío o con basura también da JSON (y sale con 0).
    if (data.get("container") or {}).get("recognized") is False or not data.get("tracks"):
        return {"ok": False, "error": i18n.t("mkvmerge no reconoce el archivo o no tiene pistas (¿vacío o dañado?).")}
    return {"ok": True, "data": data}


# ---------------------------------------------------------------------------
# Plan building (pure — testable without the mkvmerge binary)
# ---------------------------------------------------------------------------

# Forced subtitles: the MKV container's own forced_track bit is the reliable
# signal and the one players obey, but plenty of releases never set it and only
# say so in the track NAME ("Spanish [ForcedNarrative]"), which used to be
# ignored entirely here — so a genuinely forced track showed up as a regular
# one, both in the label and in the ordering below (`forced` is the tiebreaker
# that keeps a regular track ahead of a forced one, and the first track is the
# one marked default).
#
# The lookbehind stops "reinforced" from counting, and the negative pattern
# keeps names that explicitly say the opposite ("Full, not forced",
# "NonForced") from being flipped into forced by the word they contain.
_FORCED_NAME_RE = re.compile(r"(?<![a-záéíóúñ])for[cz](?:ed|ad[oa]s?)", re.IGNORECASE)
_NOT_FORCED_NAME_RE = re.compile(r"(?:non|not|no|un|sin)[\s._·-]*for[cz]", re.IGNORECASE)


def _is_forced(props: dict) -> bool:
    """Whether a track is forced, from the container flag first and the track
    name second. The flag wins when set: it is what a player actually acts on,
    so a name that disagrees with it doesn't get to override it."""
    if props.get("forced_track"):
        return True
    name = props.get("track_name") or ""
    if _NOT_FORCED_NAME_RE.search(name):
        return False
    return bool(_FORCED_NAME_RE.search(name))


def _secundaria(t: dict) -> bool:
    """Audio de comentarios o audiodescripción: nunca el principal."""
    return bool(SECUNDARIAS & set(t.get("qualifiers") or ()))


def _default_subtitle_id(audio_sorted: list[dict], subs_sorted: list[dict]) -> int | None:
    """Which subtitle track (if any) should come out flagged as default.

    Audio just takes the first track after sorting, but subtitles can't: which
    one you want on depends on what the audio gives you.

    | Audio                     | Subtítulo activado                          |
    |---------------------------|---------------------------------------------|
    | Castellano                | el castellano FORZADO — ves el doblaje y se |
    |                           | traducen carteles y diálogos en otro idioma |
    | Castellano, sin forzado   | ninguno — doblada y sin subtítulos          |
    | Sin castellano            | el castellano COMPLETO — ves la versión     |
    |                           | original y hacen falta todos los diálogos   |

    Last resort, when there's no Castilian subtitle at all (say a Japanese film
    subtitled only in English): the first of the sorted order, so the file
    isn't shipped with every subtitle off.

    Returns the track id, or None when nothing should be default.
    """
    # Un castellano de comentarios o audiodescripción no es "audio en castellano".
    castilian_audio = any(t["_priority"] == _PRIORITY_CASTILIAN and not _secundaria(t) for t in audio_sorted)
    castilian_subs = [t for t in subs_sorted if t["_priority"] == _PRIORITY_CASTILIAN]

    if castilian_audio:
        forced = next((t for t in castilian_subs if t["forced"]), None)
        return forced["id"] if forced else None

    # Completo: ni forzado ni de comentarios.
    full = next((t for t in castilian_subs if not t["forced"] and "Comentarios" not in t["qualifiers"]), None)
    if full:
        return full["id"]
    return subs_sorted[0]["id"] if subs_sorted else None

def build_track_plan(mkv_json: dict, *, known_resolution: str | None = None,
                     reorder: bool = True, rename: bool = True,
                     mark_default: bool = True, idiomas: dict[int, str] | None = None) -> dict:
    """Turn a parsed `mkvmerge -J` structure into a reorder+rename plan: which
    track ids go where, and what name each gets. Pure function — no I/O.

    `rename=False`: cada pista conserva el nombre que ya tiene. No es lo mismo
    que "no calcular nombres": el plan sigue teniendo su columna `new_name`
    para que la tabla de Ver Pistas se lea igual, solo que repitiendo el actual.
    Así lo que se enseña es exactamente lo que va a quedar en el fichero, sin
    que la tabla tenga que saber en qué modo está.

    `known_resolution` (e.g. "1080p", already resolved elsewhere in the app
    from Radarr/Sonarr's quality profile) is preferred over deriving it from
    the raw pixel height — a cropped/letterboxed encode (common for 2.35:1/
    2.40:1 sources) can store fewer pixel rows than its nominal resolution
    (e.g. 1920x800 for an actual 1080p master), which would otherwise mislabel
    the video track.

    `idiomas` ({id de pista: código}): el idioma elegido para una pista de
    audio que no trae ninguno. Cuenta para su nombre, su orden y la bandera, y
    se escribe en el fichero (`language_after`). A track whose name states its
    language beyond doubt gets that tag when none was chosen, unless the file
    isn't touched."""
    raw_tracks = mkv_json.get("tracks") or []
    tracks: list[dict] = []
    ietf_by_id: dict[int, str | None] = {}
    for t in raw_tracks:
        props = t.get("properties") or {}
        tid = t.get("id")
        ietf_by_id[tid] = props.get("language_ietf")
        sin_idioma = t.get("type") == "audio" and not has_language_tag(props.get("language"),
                                                                       props.get("language_ietf"))
        elegido = (idiomas or {}).get(tid) if sin_idioma else None
        if sin_idioma and mark_default and elegido not in IDIOMAS_ELEGIBLES:
            elegido = TAG_BY_CODE.get(resolve_audio_language(props.get("language"), props.get("language_ietf"),
                                                              props.get("track_name")))
        if elegido in IDIOMAS_ELEGIBLES:
            ietf_by_id[tid] = None
        else:
            elegido = None
        tracks.append({
            "id": tid,
            "type": t.get("type"),
            "codec": t.get("codec"),
            "language": props.get("language"),
            # El BCP-47, cuando el archivo lo trae. Es lo ÚNICO que distingue
            # el valenciano del catalán y el latino del castellano: el código
            # ISO de `language` es el mismo para los dos ("cat", "spa"). La
            # columna Idioma de "Ver Pistas" enseñaba solo `language`, así que
            # un valenciano salía como "cat" aunque Ver MediaInfo lo dijera.
            "language_ietf": props.get("language_ietf"),
            # Audio track with no language tag: «Ver pistas» offers to choose it (IDIOMAS_ELEGIBLES), also when its
            # name already gives one. It is still missing while there is no `language_after`.
            "sin_idioma": sin_idioma,
            "language_after": elegido,
            "current_name": props.get("track_name"),
            "default_before": bool(props.get("default_track")),
            "forced": _is_forced(props),
            # La bandera del contenedor, que es la que obedece el reproductor.
            "forced_flag": bool(props.get("forced_track")),
            "qualifiers": cualificadores(props.get("track_name"), props),
            "audio_channels": props.get("audio_channels"),
            "pixel_dimensions": props.get("pixel_dimensions"),
            # UID de la pista dentro del MKV: es como mkvpropedit la
            # selecciona sin depender de su posición.
            "uid": props.get("uid"),
        })

    video = [t for t in tracks if t["type"] == "video"]
    audio = [t for t in tracks if t["type"] == "audio"]
    subs = [t for t in tracks if t["type"] == "subtitles"]

    for t in audio + subs:
        # An untagged audio track is what gets written in it (`language_after`), not whatever its name contains.
        t["_name_hint"] = None if t["sin_idioma"] else t["current_name"]
        t["_priority"] = lang_priority(t.get("language_after") or t["language"], ietf_by_id.get(t["id"]),
                                       t["_name_hint"])

    # Dentro de un idioma, los comentarios y la audiodescripción van detrás:
    # la primera pista es la que queda predeterminada.
    audio_sorted = sorted(audio, key=lambda t: (t["_priority"], _secundaria(t)))
    # Secondary key `not t["forced"]` (False < True, so forced wins the tie):
    # within a language the forced track goes FIRST, giving
    #   Español Forzado, Español, Català Forzado, Català, Inglés Forzado, Inglés, resto
    # The language priority is untouched — forced only reorders inside its own
    # group, it never jumps ahead of a higher-priority language.
    subs_sorted = sorted(subs, key=lambda t: (t["_priority"], not t["forced"]))

    # `reorder=False`: las pistas se quedan donde están y solo se renombran y
    # se marcan las predeterminadas. Los nombres y el flag se siguen decidiendo
    # con el orden de prioridad de arriba (es una regla de IDIOMA, no de
    # posición), así que el castellano queda igual de marcado; simplemente no
    # se mueve de sitio.
    if reorder:
        new_order = [t["id"] for t in video] + [t["id"] for t in audio_sorted] + [t["id"] for t in subs_sorted]
    else:
        new_order = [t["id"] for t in tracks]

    for t in video:
        res = known_resolution or _resolution_label(t["pixel_dimensions"])
        codec = _video_codec_label(t["codec"])
        t["new_name"] = " ".join(x for x in (res, codec) if x) or codec
        t["default_after"] = t["default_before"]  # never touch video default

    principal = next((t for t in audio_sorted if not _secundaria(t)), audio_sorted[0] if audio_sorted else None)
    for t in audio_sorted:
        lang_name = lang_display_name(t.get("language_after") or t["language"], ietf_by_id.get(t["id"]),
                                      t["_name_hint"])
        codec = _audio_codec_label(t["codec"])
        # Los mismos canales que el nombre del release; ninguno si no se sabe.
        ch = format_channels(t["audio_channels"])
        t["new_name"] = " - ".join([lang_name, " ".join(x for x in (codec, ch) if x)] + t["qualifiers"])
        if t["sin_idioma"] and not t["language_after"] and t["current_name"]:
            # Its own name may be the only clue to the language still to be chosen: «Desconocido» would erase it.
            t["new_name"] = t["current_name"]
        # La predeterminada es la primera que no es de comentarios ni audiodescripción.
        t["default_after"] = t is principal

    default_sub_id = _default_subtitle_id(audio_sorted, subs_sorted)
    for t in subs_sorted:
        lang_name = lang_display_name(t["language"], ietf_by_id.get(t["id"]), t["current_name"])
        # Same "{Idioma} - {Cualificador}" format as audio's "{Idioma} - {Códec}
        # {Canales}" — consistent separator across track types, whatever the
        # qualifier ends up being (Forzado today; Full/SDH etc. would follow
        # the same pattern if ever added).
        quals = (["Forzado"] if t["forced"] else []) + [q for q in t["qualifiers"] if q in ("SDH", "Comentarios")]
        t["new_name"] = " - ".join([lang_name] + quals)
        # Unlike audio, the default subtitle is NOT simply the first one: it
        # depends on what the audio offers (see _default_subtitle_id).
        t["default_after"] = (t["id"] == default_sub_id)
    # El mismo subtítulo en dos formatos (SRT y PGS) quedaba con el mismo nombre: ahí se añade el formato.
    formatos: dict[str, set[str]] = {}
    for t in subs_sorted:
        formatos.setdefault(t["new_name"], set()).add(_subtitle_codec_label(t["codec"]))
    for t in subs_sorted:
        if len(formatos[t["new_name"]]) > 1:
            t["new_name"] += f" ({_subtitle_codec_label(t['codec'])})"

    # Sin renombrar, cada pista se queda con el nombre que ya tiene. Se hace
    # AQUÍ y no antes para no repetir la regla del nombre predeterminado: los
    # `default_after` de arriba se calculan igual, porque marcar la pista no es
    # renombrarla y se sigue haciendo en los tres modos que tocan el fichero.
    # Except an audio name that would turn the language written in the track into its variant («Latino» on one chosen as
    # Castilian): whatever reads the file later would go by the name.
    if not rename:
        for t in video + audio_sorted + subs_sorted:
            tag = t.get("language_after") if mark_default else None
            if not tag or resolve_language(tag, None, t.get("current_name")) == resolve_language(tag):
                t["new_name"] = t.get("current_name")

    # Igual con la pista predeterminada cuando no se va a tocar el fichero
    # ("Ninguno"): la columna tiene que enseñar la que ya trae, no la que se
    # elegiría. Marcada la que se elegiría, la tabla prometía un cambio que
    # nadie iba a hacer (visto en el navegador con un MKV real).
    # Un subtítulo forzado solo por el nombre se marca también en el contenedor.
    for t in video + audio_sorted + subs_sorted:
        t["forced_flag_after"] = t["forced_flag"] or (t["type"] == "subtitles" and t["forced"])
    if not mark_default:
        for t in video + audio_sorted + subs_sorted:
            t["default_after"] = t["default_before"]
            t["forced_flag_after"] = t["forced_flag"]

    # La tabla de "Ver Pistas" sigue el orden que va a quedar en el fichero.
    by_id = {t["id"]: t for t in (video + audio_sorted + subs_sorted)}
    ordered_tracks = [by_id[i] for i in new_order if i in by_id]
    order_changed = [t["id"] for t in tracks] != new_order
    for t in ordered_tracks:
        t["changed"] = (
            order_changed
            or t.get("current_name") != t.get("new_name")
            or t.get("default_before") != t.get("default_after")
            or t.get("forced_flag") != t.get("forced_flag_after")
            or bool(t.get("language_after"))
        )
        t.pop("_priority", None)
        t.pop("_name_hint", None)

    return {
        "tracks": tracks,                  # original file order
        "ordered_tracks": ordered_tracks,  # video, then audio (sorted), then subs (sorted)
        "new_order": new_order,
        "order_changed": order_changed,
        "any_changed": any(t["changed"] for t in ordered_tracks),
    }


def _sin_nombres(overrides: dict[int, dict] | None) -> dict[int, dict] | None:
    """Los mismos overrides pero sin la parte del nombre, para los modos que no
    renombran. Se quedan los `default_after`, que sí se aplican."""
    if not overrides:
        return overrides
    limpios = {tid: {k: v for k, v in ov.items() if k != "new_name"}
               for tid, ov in overrides.items()}
    return {tid: ov for tid, ov in limpios.items() if ov}


def apply_track_overrides(plan: dict, overrides: dict[int, dict] | None) -> dict:
    """Layer manual edits (from the upload wizard's editable table) on top of
    an auto-computed plan — the user can override the proposed `new_name`
    and/or `default_after` per track id. Pure function: returns a NEW plan,
    doesn't mutate the input. Track order/grouping (video→audio→subs, language
    priority) is never overridable — only the name and the default flag."""
    if not overrides:
        return plan
    overrides = _por_id(overrides)

    def _apply(t: dict) -> dict:
        ov = overrides.get(t["id"])
        if not ov:
            return t
        t = dict(t)
        if ov.get("new_name") is not None and str(ov["new_name"]).strip():
            t["new_name"] = str(ov["new_name"]).strip()
        if ov.get("default_after") is not None and t["type"] != "video":
            t["default_after"] = bool(ov["default_after"])
        t["changed"] = (
            plan["order_changed"]
            or t.get("current_name") != t.get("new_name")
            or t.get("default_before") != t.get("default_after")
            or t.get("forced_flag") != t.get("forced_flag_after")
            or bool(t.get("language_after"))
        )
        return t

    ordered_tracks = [_apply(t) for t in plan["ordered_tracks"]]
    return {
        **plan,
        "ordered_tracks": ordered_tracks,
        "any_changed": any(t["changed"] for t in ordered_tracks),
    }


def overrides_cambian(plan: dict, overrides: dict[int, dict] | None, modo: str) -> bool:
    """Si lo elegido a mano cambia algo de un plan de build_remux_plan que por sí solo no cambia nada."""
    if not overrides or plan.get("status") != "warning":
        return False
    return apply_track_overrides(plan, overrides if renombra(modo) else _sin_nombres(_por_id(overrides))).get(
        "any_changed", False)


def build_mkvmerge_args(
    output_path: str, source_path: str, plan: dict, *, gui_mode: bool = False
) -> list[str]:
    args: list[str] = ["mkvmerge"]
    if gui_mode:
        # Emits "#GUI#progress N%" lines on stdout as it works — real,
        # precise progress instead of a fabricated estimate.
        args.append("--gui-mode")
    args += ["-o", output_path]
    for t in plan["ordered_tracks"]:
        # Sin nombre nuevo (solo reordenar) se queda el que tiene: antes salía "None".
        if t.get("new_name") is not None and t.get("new_name") != t.get("current_name"):
            args += ["--track-name", f"{t['id']}:{t['new_name']}"]
        if t["type"] in ("audio", "subtitles"):
            args += ["--default-track-flag", f"{t['id']}:{'1' if t['default_after'] else '0'}"]
        if t.get("forced_flag_after") and not t.get("forced_flag"):
            args += ["--forced-display-flag", f"{t['id']}:1"]
        if t.get("language_after"):
            args += ["--language", f"{t['id']}:{t['language_after']}"]
    args += ["--track-order", ",".join(f"0:{tid}" for tid in plan["new_order"])]
    args += [source_path]
    return args


def build_mkvpropedit_args(path: str, plan: dict) -> list[str]:
    """Aplicar SOLO nombres y banderas de predeterminada, editando la cabecera.

    Cuando el plan no cambia el orden de las pistas, mkvmerge está de más:
    reescribe el contenedor entero para tocar unas cadenas de la cabecera. Eso
    significa leer y escribir el fichero completo (20 GB en una película), y
    además sustituirlo por uno nuevo, lo que rompe cualquier hardlink que
    compartiera con el cliente de torrent.

    mkvpropedit edita en el sitio: no copia los datos, no cambia el inodo y no
    escala con el tamaño del fichero. Medido sobre un MKV de 52 MB, 5 veces
    más rápido; sobre uno de 20 GB la diferencia es de otro orden, porque
    mkvmerge crece con el tamaño y esto se queda plano.

    Las pistas se seleccionan por UID (`track:=<uid>`), no por posición: es
    estable aunque el fichero se lea de otra manera. Sin UID se cae a la
    posición 1-based, que es como las numera mkvpropedit.
    """
    args: list[str] = ["mkvpropedit", path]
    for t in plan["ordered_tracks"]:
        # Solo lo que cambia: sin nombre nuevo (solo reordenar) antes salía "None".
        cambios: list[str] = []
        if t.get("new_name") is not None and t.get("new_name") != t.get("current_name"):
            cambios += ["--set", f"name={t['new_name']}"]
        if t["type"] in ("audio", "subtitles") and t.get("default_after") != t.get("default_before"):
            cambios += ["--set", f"flag-default={'1' if t['default_after'] else '0'}"]
        if t.get("forced_flag_after") and not t.get("forced_flag"):
            cambios += ["--set", "flag-forced=1"]
        if t.get("language_after"):
            cambios += ["--set", f"language={t['language_after']}"]
        if cambios:
            uid = t.get("uid")
            selector = f"track:={uid}" if uid else f"track:{int(t['id']) + 1}"
            args += ["--edit", selector, *cambios]
    return args


def _mkvpropedit_commands(path: str, plan: dict) -> list[list[str]]:
    """The mkvpropedit runs that apply the plan: one, unless several tracks share a UID (or have none). It takes two of
    those for the same track within one run, and by UID it always edits the first, so then it is one run per track, by
    position."""
    tracks = plan["ordered_tracks"]
    if len({t.get("uid") for t in tracks}) == len(tracks):
        return [build_mkvpropedit_args(path, plan)]
    runs = [build_mkvpropedit_args(path, {**plan, "ordered_tracks": [{**t, "uid": None}]}) for t in tracks]
    return [args for args in runs if "--edit" in args] or runs[:1]


def _preview_command(args: list[str]) -> str:
    return " ".join(f'"{a}"' if " " in a else a for a in args)


# ---------------------------------------------------------------------------
# Preview / apply — DB + filesystem orchestration
# ---------------------------------------------------------------------------

def _get_known_resolution(library_item_id: int, conn) -> str | None:
    """The resolution already resolved elsewhere in the app (from Radarr/
    Sonarr's quality profile), preferred over deriving it from raw pixel
    height for the video track's name — see build_track_plan's docstring."""
    row = conn.execute(
        "SELECT resolution FROM library_items WHERE id = ?", (library_item_id,)
    ).fetchone()
    return (row["resolution"] or None) if row else None


def build_remux_plan(library_item_id: int, conn=None, *, ruta: str | None = None,
                     reordenar: bool = True, idiomas: dict[int, str] | None = None) -> dict:
    """`ruta`: el fichero que se mira, si no es el del elemento. `reordenar=False`:
    aunque el modo reordene, el orden no se toca (fichero compartido). `idiomas`:
    el elegido para cada pista de audio sin idioma (build_track_plan)."""
    own = conn is None
    conn = conn or connect()
    try:
        mkvmerge_check = check_mkvmerge_available()
        prepared_path, using_prepared_copy = (ruta, False) if ruta else _get_target_path(library_item_id, conn)
        base = {
            "library_item_id": library_item_id,
            "prepared_path": prepared_path,
            "using_prepared_copy": using_prepared_copy,
            "mkvmerge_available": mkvmerge_check.get("available", False),
            "mkvmerge_path": mkvmerge_check.get("path"),
            "tracks": [], "ordered_tracks": [], "warnings": [],
            "idiomas_elegibles": opciones_de_idioma(),
        }
        if not prepared_path:
            return {**base, "status": "blocked",
                    "errors": [i18n.t("El elemento no tiene ningún archivo (ni preparado ni original) para operar.")]}
        p = Path(prepared_path)
        if p.suffix.lower() != ".mkv":
            return {**base, "status": "blocked",
                    "errors": [i18n.t("El archivo no es .mkv: {suffix}", suffix=p.suffix)]}
        if not p.is_file():
            return {**base, "status": "blocked",
                    "errors": [i18n.t("El archivo no existe o no es accesible: {path}", path=prepared_path)]}
        if not mkvmerge_check.get("available"):
            return {**base, "status": "blocked",
                    "errors": [i18n.t("mkvmerge no está instalado. Instala mkvtoolnix para reordenar/renombrar "
                                      "pistas.")]}

        read = read_tracks_json(prepared_path)
        if not read.get("ok"):
            return {**base, "status": "blocked",
                    "errors": [i18n.t("mkvmerge -J falló: {error}", error=read.get("error"))]}

        modo = modo_pistas(conn)
        plan = build_track_plan(read["data"], known_resolution=_get_known_resolution(library_item_id, conn),
                                reorder=reordena(modo) and reordenar, rename=renombra(modo),
                                mark_default=toca_el_fichero(modo), idiomas=idiomas)
        # Si el modo reordena y aquí no se puede, para avisar de lo que se omite.
        reorden_omitido = bool(reordena(modo) and not reordenar
                               and build_track_plan(read["data"], reorder=True)["order_changed"])
        if not plan["tracks"]:
            return {**base, "status": "blocked", "errors": [i18n.t("mkvmerge no encontró pistas en el archivo.")]}

        warnings: list[str] = []
        if not any(t["type"] == "audio" for t in plan["tracks"]):
            warnings.append(i18n.t("El archivo no tiene pistas de audio."))
        if not plan["any_changed"]:
            warnings.append(i18n.t(
                "Las pistas ya están en el orden y con los nombres correctos; no hay nada que aplicar."))

        args = build_mkvmerge_args(prepared_path, prepared_path, plan)

        return {
            **base,
            "status": "ready" if plan["any_changed"] else "warning",
            "errors": [],
            "warnings": warnings,
            "tracks": plan["tracks"],
            "ordered_tracks": plan["ordered_tracks"],
            "order_changed": plan["order_changed"],
            # Sin esto la vista previa es correcta pero se lee mal: enseña las
            # pistas en su orden actual y no hay nada que distinga "ya están
            # bien" de "no se van a tocar porque está desactivado". La tarjeta
            # de Ver Pistas usa `track_mode` para decir en qué modo está y para
            # saber si la columna de nombre se puede editar.
            "track_mode": modo,
            "reorden_omitido": reorden_omitido,
            "reorder_enabled": reordena(modo),
            "rename_enabled": renombra(modo),
            "command_preview": _preview_command(args),
        }
    finally:
        if own:
            conn.close()


def apply_remux(
    library_item_id: int,
    *,
    dry_run: bool = True,
    apply: bool = False,
    confirmation: str | None = None,
    overrides: dict[int, dict] | None = None,
    conn=None,
    on_progress: Callable[[int], None] | None = None,
    ruta: str | None = None,
    reordenar: bool = True,
) -> dict:
    """Apply or preview the track reorder/rename.

    Real execution requires: dry_run=False, apply=True,
    confirmation=REMUX_CONFIRMATION_TOKEN.

    `overrides` (track id -> {new_name?, default_after?}) lets a caller (the
    upload wizard's editable table) override the auto-computed name/default
    per track — grouping and priority order are never overridable, only what
    each track ends up called and whether it's marked default.

    `on_progress`, if given, is called with a 0-100 int each time mkvmerge's
    `--gui-mode` output reports a new percentage — lets the caller surface
    real remux progress (e.g. a job's progress_json) instead of a binary
    0/100 state.

    `ruta`/`reordenar`: como en build_remux_plan. El resultado dice si se
    escribió en el fichero (`escrito`) y con qué pistas quedó (`ordered_tracks`).

    Un fichero lo edita un hilo cada vez (editing_file): el plan se hace ya con
    el turno cogido, así que quien esperó ve lo que dejó el otro (su edición o su
    enlace duro) y ni lo repite ni lo deshace.
    """
    own = conn is None
    conn = conn or connect()
    turno = ExitStack()
    try:
        if apply and not dry_run:
            fichero = ruta or _get_target_path(library_item_id, conn)[0]
            if fichero:
                turno.enter_context(editing_file(fichero))
        # El idioma elegido para una pista sin idioma viaja en los overrides.
        idiomas = idiomas_elegidos(overrides)
        preview = build_remux_plan(library_item_id, conn=conn, ruta=ruta, reordenar=reordenar, idiomas=idiomas)

        if preview["status"] == "blocked":
            return {**preview, "dry_run": True, "apply": False}

        if dry_run or not apply:
            return {**preview, "dry_run": True, "apply": False}

        if confirmation != REMUX_CONFIRMATION_TOKEN:
            return {
                **preview, "status": "blocked", "dry_run": dry_run, "apply": False,
                "errors": preview.get("errors", []) + [
                    i18n.t("Para reordenar/renombrar pistas debes confirmar escribiendo: {token}",
                           token=REMUX_CONFIRMATION_TOKEN)
                ],
            }

        # "Ninguno": el fichero se sube tal cual. La cola ya se salta la fase
        # entera, así que aquí no debería llegar nadie; se comprueba igual
        # porque este es el único punto por el que se toca el fichero, y una
        # llamada suelta (un reintento, el endpoint a mano) no puede saltarse
        # el ajuste.
        if not toca_el_fichero(modo_pistas(conn)):
            return {**preview, "status": "skipped", "dry_run": False, "apply": False,
                    "errors": [],
                    "warnings": preview.get("warnings", []) + [
                        i18n.t("Renombrar/Ordenar pistas está en Ninguno: el archivo se sube sin tocar.")]}

        prepared_path = preview["prepared_path"]
        p = Path(prepared_path)
        if not p.is_file():
            return {**preview, "status": "blocked", "dry_run": False, "apply": False,
                     "errors": [i18n.t("El archivo no existe: {path}", path=prepared_path)]}

        read = read_tracks_json(prepared_path)
        if not read.get("ok"):
            return {**preview, "status": "blocked", "dry_run": False, "apply": False,
                     "errors": [i18n.t("mkvmerge -J falló: {error}", error=read.get("error"))]}
        modo = modo_pistas(conn)
        plan = build_track_plan(read["data"], known_resolution=_get_known_resolution(library_item_id, conn),
                                reorder=reordena(modo) and reordenar, rename=renombra(modo),
                                mark_default=toca_el_fichero(modo), idiomas=idiomas)
        # Sin renombrar, la columna del nombre sale bloqueada en la tarjeta y
        # aquí se descarta lo que traiga: un nombre escrito ANTES de cambiar el
        # ajuste sigue guardado en el trabajo y se colaría por detrás.
        #
        # Solo el nombre. La pista predeterminada se marca en los tres modos
        # que tocan el fichero y se puede seguir eligiendo cuál, así que esa
        # mitad del override se respeta.
        plan = apply_track_overrides(plan, overrides if renombra(modo) else _sin_nombres(overrides))

        if not plan["any_changed"]:
            # Tracks already in the right order with the right names (even
            # after overrides) — skip mkvmerge entirely instead of doing a
            # full rewrite of the file for nothing (same total runtime as a
            # real remux, just to produce an ~identical file).
            now = datetime.now(timezone.utc).isoformat()
            _update_status(conn, library_item_id, "aplicado", None, applied_at=now)
            logger.info("Reordenar/renombrar pistas: sin cambios que aplicar (item %s), mkvmerge omitido.", library_item_id)
            if on_progress:
                on_progress(100)
            return {
                **preview, "status": "applied", "dry_run": False, "apply": True,
                "applied_at": now, "exit_code": 0, "escrito": False,
                "ordered_tracks": plan["ordered_tracks"],
            }

        # Un enlace duro es el MISMO fichero: escribir aquí cambiaría también el
        # torrent que lo siembra, y sus piezas dejarían de cuadrar.
        from .upload_folder import reason_not_to_edit
        motivo = reason_not_to_edit(str(p), conn)
        if motivo:
            return {**preview, "status": "blocked", "dry_run": False, "apply": False,
                    "errors": [i18n.t("No se edita {name}: {reason}.", name=p.name, reason=motivo)]}

        if not plan["order_changed"]:
            # Solo cambian nombres y banderas: eso se edita EN LA CABECERA con
            # mkvpropedit, sin reescribir el contenedor ni leer el fichero
            # entero (20 GB en una película).
            #
            # mkvmerge se reserva para cuando de verdad hay que mover pistas,
            # que es lo único que obliga a rehacer el contenedor.
            logger.info("Renombrado de pistas del item %s con mkvpropedit (sin reordenar): "
                        "edición en el sitio, sin reescribir el contenedor.", library_item_id)
            try:
                for args in _mkvpropedit_commands(prepared_path, plan):
                    proc = subprocess.run(args, capture_output=True, text=True, timeout=300)
                    if proc.returncode != 0:
                        break
            except FileNotFoundError:
                return {**preview, "status": "error", "dry_run": False, "apply": True,
                        "errors": [i18n.t("mkvpropedit no encontrado al ejecutar (instala mkvtoolnix).")]}
            except subprocess.TimeoutExpired:
                return {**preview, "status": "error", "dry_run": False, "apply": True,
                        "errors": [i18n.t("mkvpropedit agotó el timeout de 300s.")]}
            if proc.returncode != 0:
                salida = (proc.stdout or "") + (proc.stderr or "")
                return {**preview, "status": "error", "dry_run": False, "apply": True,
                        "exit_code": proc.returncode,
                        "errors": [i18n.t("mkvpropedit falló: {output}", output=salida.strip()[:500])]}
            now = datetime.now(timezone.utc).isoformat()
            _update_status(conn, library_item_id, "aplicado", None, applied_at=now)
            if on_progress:
                on_progress(100)
            return {
                **preview, "status": "applied", "dry_run": False, "apply": True,
                "applied_at": now, "exit_code": 0, "escrito": True,
                "ordered_tracks": plan["ordered_tracks"],
            }

        # Write to a temp file in the SAME directory (same filesystem — works
        # over SSHFS/NFS), then atomically replace the original. Nombre fijo:
        # un reintento pisa el que dejó un intento matado en vez de sumar otro.
        tmp_path = str(p.with_name(p.stem + _SUFIJO_PARTE))
        _barrer_restos(p.parent, tmp_path)
        falta = _falta_espacio(p)
        if falta:
            return {**preview, "status": "error", "dry_run": False, "apply": True, "errors": [falta]}
        antes = _huella(p)

        args = build_mkvmerge_args(tmp_path, prepared_path, plan, gui_mode=True)
        # Lanzar y apuntar, bajo el candado con que se apaga el servidor: una vez
        # empezado el apagado no se lanza otro, y ninguno se escapa de la lista.
        with _REMUXES_LOCK:
            if _apagando:
                return {**preview, "status": "error", "dry_run": False, "apply": True,
                        "errors": [i18n.t("El servidor se está apagando; no se lanza mkvmerge.")]}
            try:
                proc = subprocess.Popen(
                    args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1, start_new_session=True,
                )
            except FileNotFoundError:
                return {**preview, "status": "error", "dry_run": False, "apply": True,
                        "errors": [i18n.t("mkvmerge no encontrado al ejecutar.")]}
            _REMUXES.add(proc)

        output_lines: list[str] = []

        def _read_output() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                output_lines.append(line)
                if on_progress:
                    pct = parse_mkvmerge_gui_progress(line)
                    if pct is not None:
                        on_progress(pct)

        reader = threading.Thread(target=_read_output, daemon=True)
        reader.start()
        reader.join(timeout=1800)
        if reader.is_alive():
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # el grupo entero, no solo mkvmerge
            except (ProcessLookupError, PermissionError):
                pass
            reader.join(timeout=5)
            with _REMUXES_LOCK:
                _REMUXES.discard(proc)
            _cleanup(tmp_path)
            _update_status(conn, library_item_id, "error", i18n.t("mkvmerge agotó el timeout (30 min)."))
            return {**preview, "status": "error", "dry_run": False, "apply": True,
                     "errors": [i18n.t("mkvmerge agotó el timeout (30 min).")]}
        returncode = proc.wait()
        with _REMUXES_LOCK:
            _REMUXES.discard(proc)

        # mkvmerge: 0 = OK, 1 = OK with warnings, 2 = failed (no output file).
        if returncode not in (0, 1) or not os.path.isfile(tmp_path):
            _cleanup(tmp_path)
            err = ("".join(output_lines) or f"exit code {returncode}").strip()
            _update_status(conn, library_item_id, "error", err[:2000])
            logger.warning("Reordenar/renombrar pistas falló (item %s): %s", library_item_id, err[:300])
            return {**preview, "status": "error", "dry_run": False, "apply": True, "errors": [err[:2000]]}

        # Si mientras tanto Radarr/Sonarr lo sustituyó (o lo borró), o alguien lo enlazó, no se pisa.
        try:
            cambio = _huella(p) != antes
        except OSError:
            cambio = True
        if cambio:
            _cleanup(tmp_path)
            return {**preview, "status": "error", "dry_run": False, "apply": True,
                    "errors": [i18n.t("{name} cambió mientras se reordenaba; no se sustituye.", name=p.name)]}
        os.replace(tmp_path, prepared_path)
        now = datetime.now(timezone.utc).isoformat()
        _update_status(conn, library_item_id, "aplicado", None, applied_at=now)
        logger.info("Pistas reordenadas/renombradas (item %s): %s", library_item_id, prepared_path)
        if on_progress:
            on_progress(100)

        return {
            **preview, "status": "applied", "dry_run": False, "apply": True,
            "applied_at": now, "exit_code": returncode, "escrito": True,
            "ordered_tracks": plan["ordered_tracks"],
        }
    finally:
        turno.close()
        if own:
            conn.close()


# El temporal de un reordenado; el patrón viejo es el de tempfile.mkstemp.
_SUFIJO_PARTE = ".remux.mkv.part"
_PARTE_VIEJA = re.compile(r"^tmp[a-z0-9_]{8}\.mkv\.part$")
# Más que el timeout de mkvmerge: lo que pase de aquí ya no lo escribe nadie.
_RESTO_ABANDONADO_S = 1800 + 300


def _barrer_restos(carpeta: Path, propio: str) -> None:
    """Borra los .mkv.part que dejó un reordenado matado (docker restart, OOM)."""
    limite = time.time() - _RESTO_ABANDONADO_S
    try:
        for f in carpeta.iterdir():
            if str(f) == propio or (
                    (f.name.endswith(_SUFIJO_PARTE) or _PARTE_VIEJA.match(f.name))
                    and f.stat().st_mtime < limite):
                _cleanup(str(f))
    except OSError:
        logger.warning("No se pudieron barrer los restos de %s", carpeta, exc_info=True)


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f} GB"


def _falta_espacio(p: Path) -> str | None:
    """Reordenar escribe el fichero entero otra vez antes de sustituirlo."""
    necesario = p.stat().st_size * 102 // 100
    libre = shutil.disk_usage(p.parent).free
    if libre >= necesario:
        return None
    return i18n.t("No hay espacio para reordenar {name}: hacen falta {needed} y quedan {free} libres en {folder}.",
                  name=p.name, needed=_gb(necesario), free=_gb(libre), folder=p.parent)


def _huella(p: Path) -> tuple:
    st = p.stat()
    return (st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink)


def detener_remuxes() -> None:
    """Al apagar el servidor: mkvmerge va en su propia sesión y ya no cae con él.
    Desde aquí no se lanza ningún remux más."""
    global _apagando
    with _REMUXES_LOCK:
        _apagando = True
        procesos = list(_REMUXES)
    for proc in procesos:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


def _cleanup(tmp_path: str) -> None:
    try:
        os.remove(tmp_path)
    except OSError:
        pass


def _update_status(conn, library_item_id: int, status: str, error: str | None, *, applied_at: str | None = None) -> None:
    try:
        conn.execute(
            """UPDATE library_items
               SET track_remux_status = ?, track_remux_error = ?, track_remux_applied_at = ?,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (status, error, applied_at, library_item_id),
        )
        conn.commit()
    except Exception:
        pass
