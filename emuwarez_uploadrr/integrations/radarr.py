"""Radarr v3 API connector."""
from __future__ import annotations

import json
from typing import Any, Optional

from .arr_base import (
    ArrClientError, ArrConnectionError, ArrAuthError,
    _source_from_quality, arr_request, join_api_path, registros_de, todas_las_paginas,
)
from .base import (
    texto_de_error,
    IntegrationError, build_url, es_lista_de_fichas, extract_backdrop_url, extract_media_info, extract_poster_url,
    extract_release_group, request_json,
)
from ..i18n import t
from ..services.full_disc import FULL_BLURAY, FULL_DVD, dvd_root, is_full_disc
from ..models import LibraryItem, LocalStatus, MediaKind, NomenclatureStatus
from ..release_names import arr_release_name


# ---------------------------------------------------------------------------
# Legacy-style helpers (used by existing services/library.py)
# ---------------------------------------------------------------------------

def test_connection(url: str, api_key: str) -> dict[str, Any]:
    return request_json("GET", build_url(url, "/api/v3/system/status"), api_key=api_key)


def get_root_folders(url: str, api_key: str) -> list[dict[str, Any]]:
    data = request_json("GET", build_url(url, "/api/v3/rootfolder"), api_key=api_key)
    return data if isinstance(data, list) else []


def refresh_movie(url: str, api_key: str, movie_id: int) -> dict[str, Any]:
    """Ask Radarr to refresh this movie's metadata AND rescan its folder in
    one command (same as its own "Refresh & Scan" button) — used right after
    we rename/hardlink its file, so Radarr actually adopts the new filename
    as this movie's file instead of just noticing the old one is gone. A
    disk-scan-only RescanMovie is not enough: Radarr's own reconciliation
    between "file went missing" and "here's a new file" runs as part of the
    fuller refresh, not the bare rescan."""
    return request_json(
        "POST", build_url(url, "/api/v3/command"), api_key=api_key,
        data={"name": "RefreshMovie", "movieIds": [movie_id]},
    )


def get_movie(url: str, api_key: str, movie_id: int) -> dict[str, Any]:
    data = request_json("GET", build_url(url, f"/api/v3/movie/{movie_id}"), api_key=api_key)
    # Un cuerpo vacío llega como {}: con él se guardaría una ficha «Sin título» con id None.
    if not es_lista_de_fichas([data]):
        raise IntegrationError(t("Radarr no ha devuelto la película {id}", id=movie_id))
    return data


def get_command_status(url: str, api_key: str, command_id: int) -> dict[str, Any]:
    """Poll a previously-issued command (e.g. RefreshMovie) — Radarr commands
    run async; `status` becomes "completed"/"failed" once done."""
    return request_json("GET", build_url(url, f"/api/v3/command/{command_id}"), api_key=api_key)


def get_movies(url: str, api_key: str) -> list[dict[str, Any]]:
    # The whole library in one answer: a long read (on a big library it can pass the usual limit).
    data = request_json("GET", build_url(url, "/api/v3/movie"), api_key=api_key, lectura_larga=True)
    if not es_lista_de_fichas(data):
        raise IntegrationError(t("Radarr no ha devuelto la lista de películas"))
    return data


def get_queue(url: str, api_key: str) -> list[dict[str, Any]]:
    """La cola de descargas de Radarr entera. Si falla o llega cortada lanza: una cola vacía por fallo dejaría
    como Faltante, y avisaría, todo lo que se está descargando."""
    return todas_las_paginas(
        lambda pagina, tamano: request_json(
            "GET",
            build_url(url, "/api/v3/queue", {"page": pagina, "pageSize": tamano, "includeMovie": "false"}),
            api_key=api_key,
        ),
        t("La cola de Radarr"),
    )


# ---------------------------------------------------------------------------
# New instance-dict style API (for web layer and Phase 4+)
# ---------------------------------------------------------------------------

def _get(instance: dict, path: str, params: Optional[dict] = None, *, larga: bool = False) -> Any:
    """`larga`: a read that can be big (the whole library, a queue or history page) gets a longer clock limit."""
    return arr_request("GET", join_api_path(instance["url"], path, params), instance["api_key"], lectura_larga=larga)


def radarr_test_connection(instance: dict) -> dict:
    """Return {ok, version, instance_name} or {ok=False, error}."""
    try:
        data = _get(instance, "system/status")
        return {
            "ok": True,
            "version": data.get("version"),
            "instance_name": instance.get("name"),
        }
    except ArrAuthError:
        return {"ok": False, "error": t("API key incorrecta o permisos insuficientes")}
    except ArrConnectionError as exc:
        # The message already says what failed and where (integrations/error_messages.py).
        return {"ok": False, "error": texto_de_error(exc, instance.get("api_key"))}
    except ArrClientError as exc:
        return {"ok": False, "error": texto_de_error(exc, instance.get("api_key"))}


def radarr_get_system_status(instance: dict) -> dict:
    return _get(instance, "system/status")


def radarr_get_movies(instance: dict) -> list[dict]:
    data = _get(instance, "movie", larga=True)
    return data if isinstance(data, list) else []


def radarr_get_queue(instance: dict) -> list[dict]:
    return todas_las_paginas(
        lambda pagina, tamano: _get(instance, "queue", {"page": pagina, "pageSize": tamano, "includeMovie": "false"},
                                    larga=True),
        t("La cola de Radarr"),
    )


def radarr_get_history(instance: dict, page_size: int = 50) -> list[dict]:
    return registros_de(_get(instance, "history", {"pageSize": page_size}, larga=True), t("El historial de Radarr"))


def radarr_get_quality_profiles(instance: dict) -> list[dict]:
    data = _get(instance, "qualityprofile")
    return data if isinstance(data, list) else []


# ---------------------------------------------------------------------------
# Queue-status mapping
# ---------------------------------------------------------------------------

_QUEUE_STATUS_MAP: dict[str, str] = {
    "queued": LocalStatus.QUEUED.value,
    "delay": LocalStatus.QUEUED.value,
    "paused": LocalStatus.QUEUED.value,
    "downloading": LocalStatus.DOWNLOADING.value,
    "importPending": LocalStatus.PENDING_IMPORT.value,
    "completed": LocalStatus.PENDING_IMPORT.value,
    "failed": LocalStatus.IMPORT_ERROR.value,
    "downloadClientUnavailable": LocalStatus.ERROR.value,
    "warning": LocalStatus.IMPORT_ERROR.value,
    "fallback": LocalStatus.QUEUED.value,
}


def build_queue_map(queue_records: list[dict]) -> dict[int, str]:
    """Build a movieId → local_status map from Radarr queue records."""
    result: dict[int, str] = {}
    for rec in queue_records:
        movie_id = rec.get("movieId")
        if not movie_id:
            continue
        q_status = (rec.get("status") or "").lower()
        local = _QUEUE_STATUS_MAP.get(q_status, LocalStatus.QUEUED.value)
        # If there are status messages hinting at errors, downgrade
        for msg in rec.get("statusMessages") or []:
            if any("error" in str(m).lower() or "import" in str(m).lower()
                   for m in ([msg] if isinstance(msg, str) else msg.get("messages", []))):
                local = LocalStatus.IMPORT_ERROR.value
                break
        result[int(movie_id)] = local
    return result


# ---------------------------------------------------------------------------
# Movie → LibraryItem mapping
# ---------------------------------------------------------------------------

def _resolution_from_quality(value: str | None) -> str | None:
    if not value:
        return None
    text = value.lower()
    if "2160" in text or "4k" in text:
        return "2160p"
    if "1080" in text:
        return "1080p"
    if "720" in text:
        return "720p"
    if "576" in text:
        return "576p"
    if "480" in text:
        return "480p"
    return None


def _nomenclature(path: str | None, available: bool) -> str:
    # Nomenclature can only be judged by reading MediaInfo (per-track audio),
    # which the sync doesn't do — so a file starts 'No comprobada' until the
    # user runs the check. No file → N/A.
    return NomenclatureStatus.NA.value if not available else NomenclatureStatus.UNCHECKED.value


# Lo único que se lee de raw_json (Panel, el aviso de contenido nuevo y las peticiones automáticas, que cuentan la
# espera desde el estreno digital o físico); el resto ya va en columnas.
CAMPOS_RAW_JSON = ("added", "monitored", "status", "digitalRelease", "physicalRelease")


def movie_to_library_item(
    movie: dict[str, Any],
    *,
    instance_id: int,
    instance_name: str,
    queue_map: Optional[dict[int, str]] = None,
) -> LibraryItem:
    movie_file = movie.get("movieFile") or {}
    has_file = bool(movie_file and isinstance(movie_file, dict) and movie_file.get("id"))
    quality_name = None
    if isinstance(movie_file, dict):
        quality_name = (((movie_file.get("quality") or {}).get("quality") or {}).get("name"))
    file_path = movie_file.get("path") if isinstance(movie_file, dict) else None
    path = file_path or movie.get("path")
    media_info = extract_media_info(movie_file)
    title = movie.get("title") or movie.get("originalTitle") or "Sin título"
    tmdb_id = str(movie.get("tmdbId")) if movie.get("tmdbId") else None
    imdb_id = movie.get("imdbId")
    year = movie.get("year")
    movie_id = movie.get("id")

    # Determine local status
    if has_file:
        local_status = LocalStatus.AVAILABLE.value
    elif queue_map and movie_id and int(movie_id) in queue_map:
        local_status = queue_map[int(movie_id)]
    else:
        local_status = LocalStatus.MISSING.value

    return LibraryItem(
        id=None,
        item_type=MediaKind.MOVIE.value,
        title=title,
        year=int(year) if str(year).isdigit() else None,
        original_title=movie.get("originalTitle"),
        # OJO: no es original_title. El original de un anime japonés es
        # japonés, y la opción "Inglés" pide el inglés. Lo resuelve la
        # sincronización contra TMDb (ver services/library.py).
        english_title=movie.get("englishTitle"),
        original_language=(movie.get("originalLanguage") or {}).get("name"),
        instance_id=instance_id,
        instance_type="radarr",
        instance_name=instance_name,
        external_id=str(movie_id),
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        path=path,
        quality=quality_name,
        # El nombre de calidad primero; si no lleva número ("SDTV", "DVD",
        # "Raw-HD"), la resolución real que ya manda *Arr en su mediaInfo.
        resolution=_resolution_from_quality(quality_name) or media_info.get("resolution"),
        # A file of a VIDEO_TS folder is a full DVD; an ISO or a file of a BDMV folder, a full Blu-ray (the only disc
        # image Uploadrr uploads), even when Radarr calls it DVD for its name.
        source=(FULL_DVD if dvd_root(file_path) else FULL_BLURAY if is_full_disc(file_path)
                else _source_from_quality(quality_name)),
        release_group=extract_release_group(movie_file),
        video_codec=media_info.get("video_codec"),
        audio_codec=media_info.get("audio_codec"),
        audio_languages=media_info.get("audio_languages"),
        audio_channels=media_info.get("audio_channels"),
        dynamic_range=media_info.get("dynamic_range"),
        subtitle_languages=media_info.get("subtitle_languages"),
        size_bytes=movie_file.get("size") if isinstance(movie_file, dict) else None,
        local_status=local_status,
        nomenclature_status=_nomenclature(path, has_file),
        raw_json=json.dumps({**{c: movie.get(c) for c in CAMPOS_RAW_JSON}, **arr_release_name(movie_file)},
                            ensure_ascii=False),
        poster_url=extract_poster_url(movie.get("images")),
        backdrop_url=extract_backdrop_url(movie.get("images")),
    )
