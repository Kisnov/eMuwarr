"""Real MediaInfo invocation for the web nomenclature flow (Phase 6B).

Builds on the pure pieces of `media_probe.py` (run_mediainfo_json,
media_tracks/first_track, detect_video_codec, audio_codec) and resolves each
track's language with `emu_format.resolve_language`, the one language table
of the app. Nothing here prompts: a web request must always complete. It
never raises: a missing `mediainfo` binary or any parse failure returns None
(or `available: False`), letting callers fall back to the cheaper
Radarr/Sonarr-sourced mediaInfo from Phase 6A instead of failing the whole
"Adaptar nomenclatura" flow.
"""
from __future__ import annotations

import logging
import shutil
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from . import disc_info, emu_format, media_probe, spam_signatures, track_notices, transient_failures
from .full_disc import disc_folder_root, is_full_disc
from ..i18n import language, t
from ..integrations.base import texto_de_error


logger = logging.getLogger(__name__)

# Cache of build_mediainfo_report() results, keyed by (resolved path,
# radarr_source, idiomas elegidos) → ((path, mtime, size, …), report). El source
# y los idiomas van en la clave: el pack pide el mismo fichero con y sin ellos,
# y con una entrada por ruta cada petición echaba a la otra y volvía a leer el
# fichero. Avoids re-reading MediaInfo of the same file (slow over remote
# mounts) within the upload wizard / nomenclature flow.
# Al llenarse sale la entrada que más tiempo lleva sin usarse, no todas: una
# tanda de 31 temporadas son más de mil ficheros, y vaciándola entera la segunda
# pasada volvía a leerlos todos.
_REPORT_CACHE: OrderedDict[tuple, tuple[tuple, dict]] = OrderedDict()
_REPORT_CACHE_MAX = 4096
_REPORT_CACHE_LOCK = threading.Lock()


def _informe_guardado(clave: tuple, cache_key: tuple) -> Optional[dict]:
    with _REPORT_CACHE_LOCK:
        guardado = _REPORT_CACHE.get(clave)
        if not guardado or guardado[0] != cache_key:
            return None
        _REPORT_CACHE.move_to_end(clave)
        return guardado[1]


def _guardar_informe(clave: tuple, cache_key: tuple, report: dict) -> None:
    with _REPORT_CACHE_LOCK:
        _REPORT_CACHE[clave] = (cache_key, report)
        _REPORT_CACHE.move_to_end(clave)
        while len(_REPORT_CACHE) > _REPORT_CACHE_MAX:
            _REPORT_CACHE.popitem(last=False)


_NO_TRACK_NOTICES = {"forced_subtitles": [], "audio_duration": []}


def _track_notices_of(info: dict, path: Path) -> dict:
    """The report's track notices (services/track_notices.py). Advisory only: whatever goes wrong there leaves them empty
    and never breaks the report, which «never raises»."""
    if is_full_disc(str(path)):
        return dict(_NO_TRACK_NOTICES)
    try:
        return track_notices.track_notices(info)
    except Exception:  # noqa: BLE001
        logger.warning("Avisos de pistas fallaron para %s", path, exc_info=True)
        return dict(_NO_TRACK_NOTICES)


def _spam_of(info: dict, path: Path) -> list[dict]:
    """The report's signature findings (services/spam_signatures.py), advisory like the track notices."""
    if is_full_disc(str(path)):
        return []
    try:
        return spam_signatures.findings(info)
    except Exception:  # noqa: BLE001
        logger.warning("Firmas en metadatos fallaron para %s", path, exc_info=True)
        return []


# The track notices of each file read, apart from the reports: they depend only on the file (as it is now, to the
# nanosecond) and the interface language, not on the source or the chosen languages, and they are kept even when the
# report isn't (a partial Source tool result). `cached_track_notices` reads them; the upload checks read nothing else.
_NOTICE_CACHE: OrderedDict[tuple, dict] = OrderedDict()


def _file_stamp(path) -> Optional[tuple]:
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return str(Path(path)), st.st_mtime_ns, st.st_size


def _keep_track_notices(stamp: Optional[tuple], idioma: str, notices: dict) -> None:
    if stamp is None:
        return
    with _REPORT_CACHE_LOCK:
        _NOTICE_CACHE[(*stamp, idioma)] = notices
        _NOTICE_CACHE.move_to_end((*stamp, idioma))
        while len(_NOTICE_CACHE) > _REPORT_CACHE_MAX:
            _NOTICE_CACHE.popitem(last=False)


def cached_track_notices(path: str) -> dict:
    """The track notices of this file as it is now, in the current language, from a report already built for it with
    any source or chosen languages. Nothing is read: without such a report (the file was never named in the wizard or a
    batch) there are none."""
    stamp = _file_stamp(path)
    with _REPORT_CACHE_LOCK:
        notices = _NOTICE_CACHE.get((*stamp, language())) if stamp else None
    return notices or {**_NO_TRACK_NOTICES, "spam_signatures": []}


def source_engine_enabled(conn=None) -> bool:
    """Whether the Internal Source Tool (services/source_engine) may run.

    Off by default: the tool analyses the real file with FFprobe/MKVToolNix
    and is still in development, so it stays opt-in from Ajustes -> Otros
    rather than deciding sources for everyone out of the box.

    `conn`: la conexión de quien llama. Sin ella se abre una para esta lectura,
    y el plan de un pack la pide varias veces por capítulo.
    """
    from ..database import connect
    from .settings import leer_ajuste
    try:
        if conn is not None:
            return leer_ajuste(conn, "source_engine_enabled")
        propia = connect()
        try:
            return leer_ajuste(propia, "source_engine_enabled")
        finally:
            propia.close()
    except Exception:                      # nunca romper una lectura de MediaInfo por esto
        return False


def mediainfo_available() -> bool:
    """Whether the `mediainfo` binary is on PATH. The dev/test sandbox for
    this project doesn't have it installed — only the Docker homelab image
    does (via apt) — so callers must treat its absence as a normal,
    expected condition, not an error."""
    return shutil.which("mediainfo") is not None


def track_language(track: dict) -> str:
    """El código de eMuwarez de una pista de MediaInfo, con su BCP-47
    ("es-MX") y su nombre ("Latino"). An untagged audio track, as mkv_remux.build_track_plan would tag it."""
    resolve = emu_format.resolve_audio_language if track.get("@type") == "Audio" else emu_format.resolve_language
    return resolve(track.get("Language") or track.get("Language_String"), title=track.get("Title"))


# ServiceKind de AC-3 (C = comentarios, VI = audiodescripción): MediaInfo no da las banderas del MKV.
_SERVICE_KIND = {"C": "flag_commentary", "VI": "flag_visual_impaired"}


def es_secundaria(track: dict) -> bool:
    """Pista de audio de comentarios o audiodescripción, por su título o su ServiceKind."""
    banderas = {_SERVICE_KIND.get(track.get("ServiceKind")): True}
    return bool(emu_format.SECUNDARIAS & set(emu_format.cualificadores(track.get("Title"), banderas)))


def pistas_principales(audio: list[dict]) -> list[dict]:
    """Las pistas de audio que cuentan para el idioma; todas si no queda ninguna principal."""
    return [tr for tr in audio if not es_secundaria(tr)] or audio


def read_media_info_summary(path: str) -> Optional[dict]:
    """Invoke real MediaInfo against `path` and return a flat summary
    compatible with library_items' video_codec/audio_codec/audio_languages/
    subtitle_languages columns (Phase 6A), or None if unavailable/failed.

    Never raises."""
    from .path_mapping import resolve_local_path
    path = resolve_local_path(path)
    if path and is_full_disc(path) and Path(path).is_file():
        return _disc_summary(path)
    if not path or not mediainfo_available():
        return None
    return _read_with_mediainfo(path)


def _disc_summary(path: str) -> Optional[dict]:
    """A disc's summary is its main title's (disc_info): MediaInfo of that title with the disc's languages. Without
    MediaInfo, or when it can't read the title, the languages alone; a file of a disc folder then falls back on
    MediaInfo of the file itself, with the disc's languages over its own (it may be only part of it)."""
    if not mediainfo_available():
        return disc_info.languages(disc_info.title_of(path))
    title, info = disc_info.read(path)
    summary = _summary_of(info, path) if info else None
    if summary is not None:
        return summary
    languages = disc_info.languages(title)
    summary = _read_with_mediainfo(path) if disc_folder_root(path) else None
    if summary is None or not languages:
        return summary or languages
    return {**summary, "audio_languages": languages.get("audio_languages"),
            "subtitle_languages": languages.get("subtitle_languages")}


# Summaries of read_media_info_summary() for plain files, keyed by path → ((mtime, size), summary): the upload rules
# read the file's own languages on every check (with_file_languages), and a batch or the requests list asks for the
# same file once per tracker.
_SUMMARY_CACHE: OrderedDict[str, tuple[tuple, Optional[dict]]] = OrderedDict()
_SUMMARY_CACHE_MAX = 4096


def forget_summaries() -> None:
    with _REPORT_CACHE_LOCK:
        _SUMMARY_CACHE.clear()


def _read_with_mediainfo(path: str) -> Optional[dict]:
    try:
        file_path = Path(path)
        if not file_path.is_file():
            return None
        st = file_path.stat()
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        with _REPORT_CACHE_LOCK:
            saved = _SUMMARY_CACHE.get(path)
            if saved and saved[0] == stamp:
                _SUMMARY_CACHE.move_to_end(path)
                return dict(saved[1]) if saved[1] else None
        # MediaInfo raising (a timeout on a slow mount) is not kept: the next call tries again. An answer without a
        # video track is, until the file changes.
        summary = _summary_of(media_probe.run_mediainfo_json(file_path), path)
        _keep_summary(path, stamp, summary)
        return summary
    except Exception:
        logger.warning("MediaInfo falló para %s", path, exc_info=True)
        return None


def _keep_summary(path: str, stamp: tuple, summary: Optional[dict]) -> None:
    with _REPORT_CACHE_LOCK:
        _SUMMARY_CACHE[path] = (stamp, dict(summary) if summary else None)
        _SUMMARY_CACHE.move_to_end(path)
        while len(_SUMMARY_CACHE) > _SUMMARY_CACHE_MAX:
            _SUMMARY_CACHE.popitem(last=False)


def _stamp(path: Path) -> Optional[tuple]:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _summary_from_report_read(path: Path, stamp: Optional[tuple], info: dict) -> None:
    """A plain file's MediaInfo read for its report also fills the summary cache, so the upload rules that read its
    languages next (with_file_languages: a season plan, every episode) don't run MediaInfo on it again. `stamp`: the
    file's, taken before the read; if the file changed during it (Radarr replaced it), nothing is kept."""
    if stamp is not None and _stamp(path) == stamp:
        _keep_summary(str(path), stamp, _summary_of(info, str(path)))


def _summary_of(info: dict, path: str) -> Optional[dict]:
    try:
        file_path = Path(path)
        video = media_probe.first_track(info, "Video")
        # Un MKV vacío o roto también da JSON, solo sin pistas: eso no es leerlo.
        if not video:
            logger.warning("MediaInfo no encuentra pista de vídeo en %s", path)
            return None

        audio_langs: list[str] = []
        audio_codecs: list[str] = []
        for track in pistas_principales([tr for tr in media_probe.media_tracks(info) if tr.get("@type") == "Audio"]):
            lang = track_language(track)
            if lang not in audio_langs:
                audio_langs.append(lang)
            codec = media_probe.audio_codec(track)
            if codec not in audio_codecs:
                audio_codecs.append(codec)

        subtitle_langs: list[str] = []
        for track in media_probe.media_tracks(info):
            if track.get("@type") != "Text":
                continue
            lang = track_language(track)
            if lang not in subtitle_langs:
                subtitle_langs.append(lang)

        return {
            "video_codec": media_probe.detect_video_codec(video, file_path),
            "audio_codec": " / ".join(audio_codecs) or None,
            "audio_languages": " / ".join(audio_langs) or None,
            "subtitle_languages": " / ".join(subtitle_langs) or None,
        }
    except Exception:
        logger.warning("MediaInfo falló para %s", path, exc_info=True)
        return None


def with_file_languages(item: dict) -> dict:
    """`item` with the languages its file really has, in memory only: the upload checks and the enqueue rules see the
    same languages.

    A plain file's when MediaInfo reads it: Radarr/Sonarr only report ISO 639-2 codes, so a Latin American track
    tagged es-419 (or named «Latino») reaches the library as "spa", the same as Castilian, and only the file tells
    them apart. Without a read (no MediaInfo, unreachable path, no audio found), what the library has.

    A disc's main-title languages: an ISO's only when the library has none (Radarr can't read its tracks); a disc
    folder's always, since what Radarr read is that one file's alone, not the disc's main title."""
    path = item.get("path") or ""  # read_media_info_summary applies the path mapping
    if path and not is_full_disc(path):
        read = read_media_info_summary(path)
        if not read or not read.get("audio_languages"):
            return item
        return {**item, "audio_languages": read["audio_languages"],
                "subtitle_languages": read.get("subtitle_languages")}
    if not is_full_disc(path) or (item.get("audio_languages") and not disc_folder_root(path)):
        return item
    read = read_media_info_summary(path)
    if not read:
        return item
    # A read disc rules its subtitles even when it has none: what the library had came from one stream or VOB.
    return {**item, "audio_languages": read.get("audio_languages") or item.get("audio_languages"),
            "subtitle_languages": read.get("subtitle_languages")}


def with_prepared_file_languages(item: dict, prepared: str | None) -> dict:
    """with_file_languages for what is about to go up: the prepared file in the uploads folder (it already carries the
    tracks chosen in «Ver pistas»). A disc is read from the library instead: nothing is remuxed into it, and its link
    in the uploads folder needn't look like a disc to is_full_disc. Without a prepared file, the library's."""
    if not prepared or is_full_disc(item.get("path") or ""):
        return with_file_languages(item)
    read = with_file_languages({**item, "path": prepared})
    # Only its languages: the rest (the path the source or the name is inferred from) stays the library item's.
    return {**item, "audio_languages": read.get("audio_languages"), "subtitle_languages": read.get("subtitle_languages")}


def _mediainfo_json(path: Path) -> dict:
    """MediaInfo of `path`; of a Blu-ray, its main title's with the playlist's languages (disc_info), when libbluray
    and MediaInfo can read it."""
    return (disc_info.mediainfo(str(path)) if is_full_disc(str(path)) else None) or media_probe.run_mediainfo_json(path)


def read_resolution(path: str) -> Optional[str]:
    """La resolución de la pista de vídeo («1080p»…, la de resolution_code), o None si MediaInfo no la lee. Nunca lanza."""
    from .path_mapping import resolve_local_path
    path = resolve_local_path(path)
    if not path or not mediainfo_available():
        return None
    try:
        video = media_probe.first_track(_mediainfo_json(Path(path)), "Video")
    except Exception:
        logger.warning("MediaInfo falló para %s", path, exc_info=True)
        return None
    return media_probe.video_resolution_code(video, Path(path)) if video else None


def read_encoder(path: str) -> Optional[str]:
    """The hand encoder in the video track (media_probe.encoder_fingerprint: "x264"…, "" unnamed), or None when it has
    none or MediaInfo can't read it. One MediaInfo read, without the Source tool. Never raises."""
    from .path_mapping import resolve_local_path
    path = resolve_local_path(path)
    if not path or not mediainfo_available():
        return None
    try:
        video = media_probe.first_track(_mediainfo_json(Path(path)), "Video")
    except Exception:
        logger.warning("MediaInfo falló para %s", path, exc_info=True)
        return None
    return media_probe.encoder_fingerprint(video)


def build_mediainfo_report(path: str, radarr_source: str | None = None,
                           idiomas_audio: dict[int, str] | None = None, conn=None) -> dict:
    """Run MediaInfo on the actual file and return, for each field, the raw
    MediaInfo value alongside the value that goes to eMuwarez. Never raises;
    returns {available: False, message} when the binary/file isn't there.

    `radarr_source` is Radarr/Sonarr's own reported source (library_items.
    source) — needed only for the Source row's eMuwarez column, which follows
    the same name → Radarr/Sonarr → MediaInfo-bitrate priority used for the
    actually-applied nomenclature (see nomenclature.py::_infer_source_from_item).

    `idiomas_audio` ({posición de la pista de audio, desde 1: idioma}) es el
    idioma que el usuario eligió en el asistente para una pista que no lo trae.
    Solo cuenta para una pista sin idioma (igual que mkv_remux.build_track_plan):
    así el nombre y el remux nunca dicen cosas distintas. Una pista que sigue sin idioma no entra en el nombre y sale en
    `pistas_sin_idioma`. `untagged_audio`: every track without a tag and with nothing chosen, also those whose name
    says the language: preparing the upload writes it (build_track_plan), unless the tracks are in «Ninguno».

    `conn`: la conexión de quien llama, para leer los mappings y el ajuste de la
    herramienta de Source sin abrir otra en cada fichero.

    Shape: {available: bool, message: str|None, rows: [{field, mediainfo, emu}],
            audio_summary: str|None, pistas_sin_idioma: [int], untagged_audio: [int]}
    """
    from .path_mapping import resolve_local_path

    if not path:
        return {"available": False, "message": t("El item no tiene ruta de archivo."), "rows": []}
    path = resolve_local_path(path, conn=conn)
    if not mediainfo_available():
        return {"available": False, "message": t("El binario `mediainfo` no está instalado en este entorno."), "rows": []}
    p = Path(path)
    # Como build_track_plan: el idioma elegido solo se escribe en un MKV, así que en otro no cuenta para el nombre.
    if p.suffix.lower() != ".mkv":
        idiomas_audio = None
    if not p.is_file():
        return {"available": False, "message": t("Archivo no accesible desde la app: {path}", path=path), "rows": []}

    # Un disco (imagen o carpeta BDMV) queda fuera: el motor da por hecho un vídeo suelto y
    # nunca puede decir Full BluRay ni FDVD, así que avisaría siempre.
    _engine_on = not is_full_disc(str(p)) and source_engine_enabled(conn)

    # The file as it is before the read, for its track notices (`cached_track_notices`).
    _stamp_informe, _idioma_informe = _file_stamp(p), language()

    # MediaInfo over a remote (SSHFS/NFS) mount is slow, and the upload wizard
    # reads the same file twice (once to generate the nomenclature, once for
    # the "Ver MediaInfo" button). Cache the report per file and radarr_source
    # (invalidated by mtime+size) so the second read is instant.
    try:
        st = p.stat()
        # `_engine_on` entra en la clave: sin él, apagar la herramienta no se
        # notaría hasta que el fichero cambiase de tamaño o de fecha.
        # The report holds translated text: each interface language has its own entry.
        _elegidos, _idioma = tuple(sorted((idiomas_audio or {}).items())), language()
        cache_key = (str(p), int(st.st_mtime), int(st.st_size), radarr_source, _engine_on, _elegidos, _idioma)
        _clave = (str(p), radarr_source, _elegidos, _idioma)
        cached = _informe_guardado(_clave, cache_key)
        if cached is not None:
            return cached
    except OSError:
        cache_key = None

    try:
        # A disc whose main title couldn't be read (libbluray, a share that dropped) falls back to the file's own
        # MediaInfo, without the playlist's languages: that report isn't kept, so the next read tries the title again.
        disc = disc_info.mediainfo(str(p)) if is_full_disc(str(p)) else None
        _sin_titulo = disc is None and is_full_disc(str(p))
        antes = _stamp(p)
        info = disc or media_probe.run_mediainfo_json(p)
        if disc is None and not is_full_disc(str(p)):
            _summary_from_report_read(p, antes, info)
    except Exception as exc:  # noqa: BLE001
        # Puede ser pasajero (un tiempo de espera agotado): lo calculado sin este informe no se guarda.
        transient_failures.record()
        return {"available": False, "message": t("MediaInfo falló: {error}", error=texto_de_error(exc)), "rows": []}

    video = media_probe.first_track(info, "Video")
    rows: list[dict] = []

    def add(field: str, mi, emu, help_text: str | None = None):
        rows.append({"field": field, "mediainfo": str(mi) if mi not in (None, "") else "—",
                     "emu": str(emu) if emu not in (None, "") else "—", "help": help_text})

    # Resolution
    w = video.get("Width") or video.get("Stored_Width")
    h = video.get("Height") or video.get("Stored_Height")
    resolution = media_probe.video_resolution_code(video, p) if video else None
    add(t("Resolución"), f"{w}x{h}" if w and h else None, emu_format.format_resolution(resolution))
    # Source: MediaInfo doesn't literally report a "source" field.
    # - "MediaInfo" column: always the bitrate/audio tool's own estimate,
    #   deliberately ignoring the name/Radarr — what the file itself suggests.
    # - "eMuwarez" column: the value that would actually be applied, following
    #   the same priority as the real nomenclature (nombre del archivo →
    #   Radarr/Sonarr → MediaInfo bitrate tool — see
    #   nomenclature.py::_infer_source_from_item).
    _audio_codecs = [media_probe.audio_codec(tr) for tr in media_probe.media_tracks(info) if tr.get("@type") == "Audio"]
    _general = media_probe.first_track(info, "General")
    _duration = media_probe.duration_seconds(_general)
    _name_source = media_probe._detect_source_by_name(p)
    try:
        _size_bytes = p.stat().st_size
    except OSError:
        _size_bytes = 0

    # Internal Source Tool (services/source_engine) — multi-tool (MediaInfo +
    # FFprobe + MKVToolNix), bitrate normalized by resolution/fps, always
    # scores all 9 eMuwarez source candidates. Falls back to the old simple
    # bitrate/audio heuristic only if the engine couldn't run at all (missing
    # tools, unreadable file) so this row never goes empty.
    if _engine_on:
        from . import source_engine
        _engine_result = source_engine.analyze_for_app(str(p))
        _engine_source = source_engine.winning_app_source(_engine_result)
    else:
        _engine_result = _engine_source = None
    if _engine_source is not None:
        _bitrate_source = _engine_source
    else:
        _bitrate_source = media_probe.estimate_source_from_bitrate(_size_bytes, _duration, _audio_codecs, resolution, video=video)
        if _bitrate_source is None:
            _bitrate_source = media_probe.heuristic_source(_audio_codecs, _size_bytes / (1024 ** 3), resolution)
    _final_source = _name_source or radarr_source or _bitrate_source
    # Whether the video has a hand-encoder fingerprint — used by the bitrate
    # reference table (below) to explain why a given bitrate range does or
    # doesn't confirm WEB-DL, and by source_comparison's mediainfo_confirmed.
    _reencoded = media_probe.looks_reencoded(video)
    _source_help = t("MediaInfo: se calcula a través de una tool interna de la aplicación (analiza audio y "
                     "bitrate del archivo), sin mirar el nombre del archivo. "
                     "eMuwarez: nombre del archivo → Radarr/Sonarr → tool interna de la aplicación.")
    # Que se vea cuando la herramienta no ha podido hacer su trabajo entero.
    if _engine_on and _engine_result is None:
        _source_help += " " + t("Herramienta de Source: no ha podido analizar el archivo; se usa la estimación simple por bitrate.")
    elif _engine_result and _engine_result.get("partial"):
        _source_help += " " + t("Herramienta de Source: análisis parcial (falta {partial}); se repetirá la próxima vez.",
                                partial=_engine_result["partial"])
    add("Source", _bitrate_source, _final_source, help_text=_source_help)

    # Bitrate reference table (Ver MediaInfo's "MediaInfo (bitrate)" link):
    # every eMuwarez source code and the bitrate range that maps to it at
    # THIS file's resolution, so the user can see where their file lands and
    # why. Full BluRay/MHD are name-only — the tool can't tell them apart
    # from BDRemux/BluRay or from a WEBRip by bitrate alone.
    _remux_thr, _bluray_thr, _webdl_thr = media_probe.bitrate_thresholds(resolution)
    def _mbps(v: float) -> str:
        return f"{v:g}"
    bitrate_table = [
        {"source": "Full BluRay", "bitrate": "—",
         "comment": t("Solo se detecta por el nombre del archivo; no hay heurística de bitrate que lo distinga de un BDRemux/BluRay normal.")},
        {"source": "BDRemux", "bitrate": t("≥ {mbps} Mbps, con audio sin pérdida (DTS-HD MA, TrueHD, PCM…)", mbps=_mbps(_remux_thr)),
         "comment": t("Bitrate cercano al disco original, prácticamente sin recomprimir.")},
        {"source": "BluRay", "bitrate": t("< {mbps} Mbps, con audio sin pérdida", mbps=_mbps(_remux_thr)),
         "comment": t("Audio sin pérdida pero bitrate menor que un remux: recompresión del disco.")},
        {"source": "MHD", "bitrate": "—",
         "comment": t("Solo se detecta por el nombre del archivo (MicroHD); con audio normal y re-encode es indistinguible de un WEBRip por bitrate.")},
        {"source": "WEB-DL", "bitrate": t("≥ {mbps} Mbps con audio con pérdida, o cualquier bitrate si el archivo NO está re-encodeado",
                      mbps=_mbps(_webdl_thr)),
         "comment": t("Si el archivo no está re-encodeado y el bitrate cae aquí, es un WEB-DL confirmado (rip directo de la plataforma).")},
        {"source": "WEBRip", "bitrate": t("≥ {mbps} Mbps con audio con pérdida, con el archivo re-encodeado", mbps=_mbps(_webdl_thr)),
         "comment": t("Mismo rango que un WEB-DL re-encodeado, indistinguible por bitrate de un WEB-DL recomprimido o de un MicroHD.")},
        {"source": "HDTV", "bitrate": t("< {mbps} Mbps con audio con pérdida", mbps=_mbps(_webdl_thr)),
         "comment": t("Bitrate bajo, típico de una captura de TV o una recompresión agresiva.")},
    ]

    # Three-way source cross-check (name / MediaInfo bitrate tool), used by
    # the nomenclature field editor to warn when Radarr/Sonarr's own source
    # disagrees with what the file itself suggests — Radarr/Sonarr wins
    # silently otherwise whenever it happens to report *a* valid-looking
    # source, even a wrong one (e.g. "BluRay" for an actual MicroHD rip).
    source_signals = {
        "from_name": _name_source,
        # Con la herramienta apagada su columna sale vacía y queda fuera de la
        # comparación (ver source_assistant), pero _bitrate_source se sigue
        # calculando arriba: es el último recurso de _final_source cuando ni
        # el nombre ni Radarr/Sonarr dicen nada, y sin él esos ficheros se
        # quedarían sin source ninguno.
        "from_mediainfo_bitrate": _bitrate_source if _engine_on else None,
        "mediainfo_reencoded": _reencoded,
        # Which hand encoder (x264, x265…; "" unnamed), for the Source notice's concrete reason.
        # Not for a real disc: an ISO or BDMV can carry x264 metadata and still be the untouched disc.
        "mediainfo_encoder": None if is_full_disc(str(p)) else media_probe.encoder_fingerprint(video),
        "bitrate_table": bitrate_table,
        # Full Internal Source Tool result (9-candidate ranking, evidence,
        # explanation) — None when the engine couldn't run at all.
        "engine": _engine_result,
    }
    # HDR / Dolby Vision
    hdr = media_probe.detect_hdr(video) if video else []
    add("HDR/DV", video.get("HDR_Format") or video.get("HDR_Format_String"), " ".join(hdr) or None)
    # Video codec — when the real encoder fingerprint says x264/x265 (the
    # eMuwarez value below), the raw MediaInfo Format alone (AVC/HEVC, the
    # generic codec family) looks contradictory next to it. Showing "AVC
    # (x264)" here makes both true facts visible at once instead of one
    # column apparently disagreeing with the other.
    _video_codec_label = media_probe.detect_video_codec(video, p) if video else None
    _mi_video_codec = video.get("Format") or video.get("CodecID")
    if _mi_video_codec and _video_codec_label in ("x264", "x265") and _video_codec_label not in str(_mi_video_codec).lower():
        _mi_video_codec = f"{_mi_video_codec} ({_video_codec_label})"
    add(t("Códec de vídeo"), _mi_video_codec, _video_codec_label)

    # Audio tracks (one row each) + combined eMuwarez segment
    audio_tracks = [tr for tr in media_probe.media_tracks(info) if tr.get("@type") == "Audio"]
    codecs, langs, channels = [], [], []
    # One "IDIOMA CÓDEC CANALES" per real track, in track order. Built here
    # rather than zipped together afterwards from the three parallel lists,
    # because `langs` is de-duplicated (it has to be: the DUAL/MULTI rules
    # below count DISTINCT languages) while codecs/channels are not. Zipping
    # them shifted every entry after the first repeated language onto the wrong
    # codec and silently dropped the last track — a release with two Japanese
    # tracks came out as "JPN TrueHD 5.1 CAT DD 5.1 ESP DD+ 2.0", giving
    # Catalan the second Japanese track's codec and losing the fourth track
    # entirely. And this string is not just for show: it goes into the release
    # name (services/source_assistant.py's audio_summary).
    # Grouped by (codec, channels): tracks that share both are ONE entry whose
    # languages join with a hyphen, which is what the spec asks for — see the
    # guide's own "ESP-CAT TrueHD 5.1". Listing them separately would claim two
    # audio tracks where the release states one shared one.
    # Un idioma que viene en varias pistas se queda con UNA sola: la de mejor
    # códec (emu_format.audio_codec_quality). El nombre del release dice qué
    # calidad ofrece, no cuántas pistas trae, así que "JPN TrueHD 5.1 JPN DD
    # 5.1" es "JPN TrueHD 5.1": quien lo lea busca lo mejor que va a oír.
    best_by_lang: dict[str, tuple[tuple[int, int], str, str]] = {}
    sin_idioma: list[int] = []
    untagged: list[int] = []
    principales = pistas_principales(audio_tracks)
    for i, tr in enumerate(audio_tracks, 1):
        # Comentarios y audiodescripción salen en la ficha, pero no en el nombre.
        cuenta = tr in principales
        raw_lang = tr.get("Language") or tr.get("Language_String") or ""
        lang = track_language(tr)
        elegido = (idiomas_audio or {}).get(i)
        if not emu_format.has_language_tag(raw_lang):
            if elegido:
                lang = emu_format.resolve_language(elegido)
            else:
                untagged.append(i)
        codec = media_probe.audio_codec(tr)
        ch = media_probe.audio_channels(tr)
        codecs.append(codec)
        channels.append(ch)
        if lang == "UND":
            # Sin idioma no se escribe "UND" en el nombre: la pista se queda fuera.
            sin_idioma.append(i)
        elif cuenta and lang != emu_format.SIN_DIALOGO and lang not in langs:
            langs.append(lang)
        quality = emu_format.audio_track_quality(codec, ch)
        previous = best_by_lang.get(lang)
        if cuenta and lang != "UND" and (previous is None or quality < previous[0]):
            best_by_lang[lang] = (quality, codec, ch)
        mi = " ".join(x for x in (tr.get("Format"), raw_lang or "?", tr.get("Channel_s_") or tr.get("Channels")) if x)
        # La ficha técnica SÍ sigue enseñando todas las pistas, una por fila:
        # ahí lo que interesa es qué hay dentro del archivo de verdad. Lo que
        # se recorta es solo el segmento que va al nombre.
        add(f"Audio {i}", mi, f"{lang} {codec} {ch or '?'}")

    groups: dict[tuple[str, str], list[str]] = {}
    # Sin diálogo (zxx) solo se nombra si es todo el audio, y sin idioma: su códec y canales.
    nombrados = langs or [c for c in (emu_format.SIN_DIALOGO,) if c in best_by_lang]
    for lang in nombrados:
        chosen = best_by_lang.get(lang)
        if not chosen:
            continue
        groups.setdefault((chosen[1], chosen[2]), []).append(lang)

    # La mejor pista de cada idioma, en estructura y no en cadena. El pack de
    # temporada la necesita para comparar capítulo con capítulo: volver a
    # parsear "ENG DD+ Atmos 5.1 ESP-JPN DD+ 5.1" sería frágil, y esto ya está
    # calculado aquí arriba.
    audio_by_language = {lang: {"codec": best_by_lang[lang][1], "channels": best_by_lang[lang][2]}
                         for lang in nombrados if lang in best_by_lang}

    audio_summary = None
    if audio_tracks:
        # Same DUAL/MULTI rules as emu_format.build_audio_string, but applied
        # per group instead of once over every track: they describe ONE audio
        # entry, so a file whose tracks don't all share a codec still gets them
        # on the entries that do.
        entries = []
        for (codec, ch), group_langs in groups.items():
            ordered = sorted((c for c in group_langs if c != emu_format.SIN_DIALOGO),
                             key=lambda c: (0 if c == "ESP" else 1))
            if len(ordered) == 2 and "ESP" in ordered and "ENG" in ordered:
                token = "DUAL"
            elif len(ordered) >= 4:
                token = "MULTI"
            else:
                token = "-".join(ordered)
            entries.append(" ".join(x for x in (token, codec, ch) if x))
        audio_summary = " ".join(entries) or None
        add("Audio (eMuwarez)", t("{n} pista(s)", n=len(audio_tracks)), audio_summary)

    # Subtitles
    sub_tracks = [tr for tr in media_probe.media_tracks(info) if tr.get("@type") == "Text"]
    sub_langs = ", ".join(track_language(tr) for tr in sub_tracks)
    add(t("Subtítulos"), sub_langs or None, "SUBS" if sub_tracks else None)

    report = {"available": True, "message": None, "rows": rows, "audio_summary": audio_summary,
              "resolution": resolution, "pistas_sin_idioma": sin_idioma,
              "untagged_audio": untagged,
               "audio_by_language": audio_by_language,
               "source_signals": source_signals,
               # Forced subtitles marked wrong and audio tracks that don't last as long as the video: notices only.
               # Not for a disc, whose report is a playlist's.
               "track_notices": _track_notices_of(info, p),
               # Signatures and ads someone left in the metadata (a site in the title, a one-line advert subtitle).
               "spam_signatures": _spam_of(info, p)}
    if language() == _idioma_informe:
        _keep_track_notices(_stamp_informe, _idioma_informe,
                            {**report["track_notices"], "spam_signatures": report["spam_signatures"]})
    # A medias no se guarda: la próxima lectura vuelve a pasar la herramienta.
    _incompleto = _engine_on and (_engine_result is None or bool(_engine_result.get("partial")))
    if _incompleto:
        transient_failures.record()
    # Not stored if the language changed while it was being built: it could mix two languages.
    if cache_key is not None and not _incompleto and not _sin_titulo and language() == _idioma:
        _guardar_informe(_clave, cache_key, report)
    return report
