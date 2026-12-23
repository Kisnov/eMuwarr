"""Sincronización de la biblioteca con Radarr/Sonarr: alta y actualización de elementos, avisos de faltantes,
progreso y bloqueo de la sincronización."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator, Optional

from ...database import borrar_biblioteca, db, delete_state, get_json_state, get_state, set_json_state, set_state
from ...i18n import t
from ...integrations import radarr, sonarr
from ...integrations.base import IntegrationError, texto_de_error
from ...models import InstanceConfig, LibraryItem, LocalStatus, MediaKind
from ..background_runs import BackgroundRuns, Finish
from ..instances import get_instance, list_instances, record_instance_sync
from ..tasks import start_task, finish_task
from ..events import EVENT_SYNC_STARTED, EVENT_SYNC_FINISHED, publish
from ..structured_log import duration_ms, log_event

from .castellano import recompute_spanish_flags
from .valores import olvidar_valores_de_filtro


_NOTIFIABLE_ITEM_TYPES = (MediaKind.MOVIE.value, MediaKind.EPISODE.value)

logger = logging.getLogger("emuwarez.library")

# Lo que una ficha sin archivo solo sabe por la cola de descargas (o por no haberla podido leer).
_ESTADOS_QUE_DA_LA_COLA = (
    LocalStatus.QUEUED.value, LocalStatus.DOWNLOADING.value, LocalStatus.PENDING_IMPORT.value,
    LocalStatus.IMPORT_ERROR.value, LocalStatus.ERROR.value, LocalStatus.UNKNOWN.value,
)


# ---------------------------------------------------------------------------
# Upsert
# ---------------------------------------------------------------------------

# Columns the upsert copies as they come: one that differs is what makes the row worth rewriting. The CASE columns
# follow from these (nomenclature from path and size) or are compared on their own (missing_since).
_COLUMNAS_COPIADAS = (
    "title", "year", "original_title", "english_title", "original_language", "instance_type", "instance_name",
    "tmdb_id", "imdb_id", "tvdb_id", "tvmaze_id", "title_slug", "season_number", "episode_number", "parent_id",
    "path", "quality", "resolution", "source", "release_group", "video_codec", "audio_codec", "audio_languages",
    "audio_channels", "dynamic_range", "subtitle_languages", "size_bytes", "local_status", "raw_json", "poster_url",
    "backdrop_url", "mal_id",
)
# The season-level "Información técnica" fields — a value only appears when
# every AVAILABLE episode agrees on it, same idea as the movie-level fields
# but rolled up across a season's episodes instead of read from one file.
_SEASON_ROLLUP_FIELDS = (
    "resolution", "source", "video_codec", "audio_codec",
    "audio_languages", "subtitle_languages",
)

# Only bump on a genuine transition INTO Faltante: an item that was already Faltante and stays Faltante keeps its
# original missing_since, so a resync never makes it look freshly missing. Ya no falta (Disponible): sin esto,
# Recomendaciones ordenaba lo disponible por cuándo faltó una vez.
_MISSING_SINCE = (
    "CASE WHEN excluded.local_status = 'Faltante' AND library_items.local_status IS NOT 'Faltante' "
    "THEN excluded.missing_since WHEN excluded.local_status = 'Disponible' THEN NULL "
    "ELSE library_items.missing_since END"
)


def _cambia_algo(columnas: tuple[str, ...]) -> str:
    return " OR ".join(
        [f"library_items.{c} IS NOT excluded.{c}" for c in columnas]
        + [f"library_items.missing_since IS NOT ({_MISSING_SINCE})"]
    )


# A season's technical fields and size are not Sonarr's: _update_season_rollup writes them from its episodes after
# the upsert, which brings them empty. Compared, every season would be rewritten twice on every sync.
_COLUMNAS_DE_LA_TEMPORADA = (*_SEASON_ROLLUP_FIELDS, "size_bytes")
_CAMBIA_ALGO = _cambia_algo(_COLUMNAS_COPIADAS)
_CAMBIA_ALGO_TEMPORADA = _cambia_algo(tuple(c for c in _COLUMNAS_COPIADAS if c not in _COLUMNAS_DE_LA_TEMPORADA))

# Ids per UPDATE in _marcar_vistos, well below SQLite's bound-parameter limit.
_VISTOS_POR_LOTE = 500


def _marcar_vistos(conn: sqlite3.Connection, ids: list[int], visto: str) -> None:
    """Write the walk's mark on rows the upsert left untouched, in bulk. Does not commit."""
    for i in range(0, len(ids), _VISTOS_POR_LOTE):
        lote = ids[i:i + _VISTOS_POR_LOTE]
        conn.execute(
            f"UPDATE library_items SET last_seen_at = ? WHERE id IN ({', '.join('?' * len(lote))}) "
            "AND last_seen_at IS NOT ?", (visto, *lote, visto))
    ids.clear()


def upsert_library_item(
    conn: sqlite3.Connection, item: LibraryItem, *, notify_missing: bool = True,
    defer_to: Optional[list] = None, seen_at: Optional[str] = None, sin_perder_disponible: bool = False,
    cola_desconocida: bool = False, seen_ids: Optional[list] = None, commit: bool = True,
) -> int:
    """`defer_to`: collect the "turned Faltante" notification into this list as
    (item, item_id) instead of emitting it right away. Used by the Sonarr sync
    so a season whose episodes ALL went missing at once can send one season
    notification instead of one per episode (see _emit_missing_notifications).
    `seen_at`: la marca del recorrido que lo ve (ver sync_instance).
    `sin_perder_disponible`: una ficha Disponible no pasa a otro estado (la resincronización de una ficha).
    `cola_desconocida`: no se leyó la cola de descargas; una ficha sin archivo conserva su estado de cola, y una
    nueva queda en Desconocido, en vez de pasar a Faltante (y avisar).

    A row whose stored values already match is not rewritten (no new `updated_at`): every sync used to rewrite every
    row, raw_json included, about 32 KiB of WAL per unchanged row. Its `seen_at` mark still has to land, or the end
    of the walk would delete it: with `seen_ids` its id is collected there for one bulk `_marcar_vistos` per batch,
    otherwise it is written right away. `commit=False` leaves the transaction to the caller, which must commit
    before its next network call."""
    # Captured BEFORE the upsert overwrites it — this is what lets us fire a
    # notification on the exact sync pass where the item turns Faltante,
    # instead of guessing from a date (see services/notification_center.py's
    # "content_missing_new" event). A row that doesn't exist yet counts as
    # "wasn't Faltante" too, since a brand-new item that's already missing on
    # its very first sync is exactly the case we want to catch (the user's
    # Monday-request scenario) — not just later status flips.
    check_transition = notify_missing and item.item_type in _NOTIFIABLE_ITEM_TYPES
    prev_row = None
    if check_transition or sin_perder_disponible or cola_desconocida:
        prev_row = conn.execute(
            "SELECT id, local_status FROM library_items WHERE instance_id = ? AND item_type = ? AND external_id = ?",
            (item.instance_id, item.item_type, item.external_id),
        ).fetchone()
    prev_status = prev_row["local_status"] if prev_row else None
    if sin_perder_disponible and prev_status == LocalStatus.AVAILABLE.value and item.local_status != prev_status:
        return int(prev_row["id"])
    if cola_desconocida and item.local_status == LocalStatus.MISSING.value:
        if prev_status is None:
            item.local_status = LocalStatus.UNKNOWN.value
        elif prev_status in _ESTADOS_QUE_DA_LA_COLA:
            item.local_status = prev_status

    data = item.to_dict()
    # mal_id: Radarr/Sonarr never provide this — resolve it against the local
    # Fribb/anime-lists mirror instead (see services/anime_lists.py). Runs on
    # every upsert (not just new rows), so a mal_id that disappears from a
    # later refresh of that table self-corrects back to None on the next
    # sync instead of staying permanently stale. La tabla la deja al día
    # sync_instance una vez por recorrido, no cada ficha.
    has_relevant_id = item.tmdb_id if item.item_type == MediaKind.MOVIE.value else item.tvdb_id
    if has_relevant_id:
        from ..anime_lists import get_mal_id as _get_mal_id
        data["mal_id"] = _get_mal_id(
            conn, item_type=item.item_type, tvdb_id=item.tvdb_id,
            tmdb_id=item.tmdb_id, season_number=item.season_number,
        )
    # Only meaningful on the INSERT path (a brand-new row) — the DO UPDATE
    # SET clause below overrides it with a CASE that only bumps it on a
    # genuine transition INTO Faltante, never on a resync that leaves an
    # already-missing item missing (see _migrate_library_items_missing_since).
    first_read = datetime.now(timezone.utc).isoformat()
    data["missing_since"] = first_read if item.local_status == LocalStatus.MISSING.value else None
    # When this app first read the row (kept by the DO UPDATE below, which never touches it): a row inserted already
    # missing has `missing_since` == `added_at`, so «Para pedir» counts its wait from Radarr/Sonarr's own date instead.
    data["added_at"] = data.get("added_at") or first_read
    data["last_seen_at"] = seen_at
    columns = [
        "item_type", "title", "year", "original_title", "english_title", "original_language", "instance_id", "instance_type",
        "instance_name", "external_id", "tmdb_id", "imdb_id", "tvdb_id", "tvmaze_id", "title_slug",
        "season_number", "episode_number", "parent_id", "path",
        "quality", "resolution", "source", "release_group", "video_codec", "audio_codec", "audio_languages",
        "audio_channels", "dynamic_range", "subtitle_languages", "size_bytes", "local_status",
        "request_status", "nomenclature_status", "request_id", "added_at", "raw_json",
        "poster_url", "backdrop_url", "mal_id", "missing_since", "last_seen_at",
    ]
    values = [data.get(col) for col in columns]
    cur = conn.execute(
        f"""
        INSERT INTO library_items({', '.join(columns)}, updated_at)
        VALUES ({', '.join(['?'] * len(columns))}, CURRENT_TIMESTAMP)
        ON CONFLICT(instance_id, item_type, external_id) DO UPDATE SET
            title = excluded.title,
            year = excluded.year,
            original_title = excluded.original_title,
            english_title = excluded.english_title,
            original_language = excluded.original_language,
            instance_type = excluded.instance_type,
            instance_name = excluded.instance_name,
            tmdb_id = excluded.tmdb_id,
            imdb_id = excluded.imdb_id,
            tvdb_id = excluded.tvdb_id,
            tvmaze_id = excluded.tvmaze_id,
            title_slug = excluded.title_slug,
            season_number = excluded.season_number,
            episode_number = excluded.episode_number,
            parent_id = excluded.parent_id,
            path = excluded.path,
            quality = excluded.quality,
            resolution = excluded.resolution,
            source = excluded.source,
            release_group = excluded.release_group,
            video_codec = excluded.video_codec,
            audio_codec = excluded.audio_codec,
            audio_languages = excluded.audio_languages,
            audio_channels = excluded.audio_channels,
            dynamic_range = excluded.dynamic_range,
            subtitle_languages = excluded.subtitle_languages,
            size_bytes = excluded.size_bytes,
            local_status = excluded.local_status,
            -- Keep the strict nomenclature verdict while the FILE is unchanged
            -- (same path + size); reset to whatever the sync brings ('No
            -- comprobada') when the file is new or changed (e.g. renamed after
            -- an upload / re-downloaded).
            nomenclature_status = CASE
                WHEN library_items.path IS excluded.path
                 AND library_items.size_bytes IS excluded.size_bytes
                THEN library_items.nomenclature_status
                ELSE excluded.nomenclature_status END,
            nomenclature_expected = CASE
                WHEN library_items.path IS excluded.path
                 AND library_items.size_bytes IS excluded.size_bytes
                THEN library_items.nomenclature_expected ELSE NULL END,
            nomenclature_checked_at = CASE
                WHEN library_items.path IS excluded.path
                 AND library_items.size_bytes IS excluded.size_bytes
                THEN library_items.nomenclature_checked_at ELSE NULL END,
            raw_json = excluded.raw_json,
            poster_url = excluded.poster_url,
            backdrop_url = excluded.backdrop_url,
            mal_id = excluded.mal_id,
            missing_since = {_MISSING_SINCE},
            last_seen_at = COALESCE(excluded.last_seen_at, library_items.last_seen_at),
            updated_at = CURRENT_TIMESTAMP
        WHERE {_CAMBIA_ALGO_TEMPORADA if item.item_type == MediaKind.SEASON.value else _CAMBIA_ALGO}
        """,
        values,
    )
    row = conn.execute(
        "SELECT id FROM library_items WHERE instance_id = ? AND item_type = ? AND external_id = ?",
        (item.instance_id, item.item_type, item.external_id),
    ).fetchone()
    item_id = int(row["id"])
    if cur.rowcount == 0 and seen_at is not None:
        # Unchanged row: only the walk's mark is new.
        if seen_ids is None:
            _marcar_vistos(conn, [item_id], seen_at)
        else:
            seen_ids.append(item_id)
    if commit:
        conn.commit()

    if (
        check_transition
        and item.local_status == LocalStatus.MISSING.value
        and prev_status != LocalStatus.MISSING.value
    ):
        if defer_to is None:
            _notify_new_missing(conn, item, item_id)
        else:
            defer_to.append((item, item_id))

    return item_id


def _notify_new_missing(conn: sqlite3.Connection, item: LibraryItem, item_id: int) -> None:
    """Best-effort — never raises, mirrors the existing notification call
    sites (see upload_execution.py::_notify_upload_completed)."""
    try:
        from ..notification_center import emit
        title = item.title or t("Contenido|titulo")
        year_part = f" ({item.year})" if item.year else ""
        # A movie added to Radarr before it's actually released (still
        # "inCinemas"/"announced") can't be requested on eMuwarez yet — same
        # status='released' gate get_dashboard_recommendations' "Faltante"
        # group already requires. Say so instead of unconditionally
        # suggesting "you may want to create a request" for something with
        # no downloadable release to request in the first place.
        body = t("No está disponible. Puede que quieras crear una petición en eMuwarez.")
        if item.item_type == MediaKind.MOVIE.value and item.raw_json:
            try:
                radarr_status = json.loads(item.raw_json).get("status")
            except (TypeError, ValueError):
                radarr_status = None
            if radarr_status and radarr_status != "released":
                body = t("Todavía no se ha estrenado (según Radarr) — no se puede pedir en eMuwarez hasta que salga.")
        emit(
            conn, "content_missing_new",
            t("Contenido nuevo faltante"),
            body,
            link="/library",
            level="warning",
            entity_type="library_item",
            entity_id=item_id,
            poster_url=item.poster_url,
            content_title=f"{title}{year_part}",
        )
    except Exception:
        logger.exception("No se pudo emitir la notificación de contenido faltante para el item %s", item_id)


def _notify_new_missing_series(
    conn: sqlite3.Connection, series_item: LibraryItem, series_row_id: Optional[int],
    season_count: int, episode_count: int,
) -> None:
    """One notification for a series that is missing in its entirety, instead of
    one per season. Best-effort — never raises."""
    try:
        from ..notification_center import emit
        year_part = f" ({series_item.year})" if series_item.year else ""
        emit(
            conn, "content_missing_new",
            t("Serie nueva faltante"),
            t("No tienes ningún capítulo de sus {temporadas} temporadas ({capitulos} capítulos en total). "
              "Puede que quieras crear una petición en eMuwarez.", temporadas=season_count, capitulos=episode_count),
            link="/library",
            level="warning",
            entity_type="library_item",
            entity_id=series_row_id,
            poster_url=series_item.poster_url,
            content_title=f"{series_item.title or t('Serie|titulo')}{year_part}",
        )
    except Exception:
        logger.exception(
            "No se pudo emitir la notificación de serie faltante (%s)", series_item.title,
        )


def _notify_new_missing_season(
    conn: sqlite3.Connection, series_title: str, year, season_number: int,
    season_row_id: Optional[int], poster_url: Optional[str], episode_count: int,
) -> None:
    """One notification for a whole season that went missing, instead of one per
    episode. Best-effort — never raises, same as _notify_new_missing."""
    try:
        from ..notification_center import emit
        year_part = f" ({year})" if year else ""
        emit(
            conn, "content_missing_new",
            t("Temporada nueva faltante"),
            t("No tienes ninguno de sus {capitulos} capítulos. Puede que quieras crear una petición en eMuwarez.",
              capitulos=episode_count),
            link="/library",
            level="warning",
            entity_type="library_item",
            entity_id=season_row_id,
            poster_url=poster_url,
            content_title=t("{titulo} - Temporada {n}", titulo=f"{series_title}{year_part}", n=season_number),
        )
    except Exception:
        logger.exception(
            "No se pudo emitir la notificación de temporada faltante (%s T%s)",
            series_title, season_number,
        )


# A season notification replaces the per-episode ones only when there is more
# than one episode to replace: for a single-episode season the two say exactly
# the same thing, and the episode-level one is the more precise of the two.
_MIN_EPISODES_FOR_SEASON_NOTIFICATION = 2


# Below this, one notification per season is already quiet enough, and naming
# the seasons is more useful than collapsing them into the series.
_MIN_SEASONS_FOR_SERIES_NOTIFICATION = 2


def _emit_missing_notifications(
    conn: sqlite3.Connection,
    pending: list,
    ep_items_by_season: dict,
    season_row_id_by_number: dict,
    series_item: LibraryItem,
    series_row_id: Optional[int] = None,
) -> None:
    """Decide, per season, whether to send one season notification or the
    individual episode ones collected during the sync pass.

    Adding a series to Sonarr with nothing downloaded used to fire one
    notification per episode — twenty for a normal season, hundreds for a long
    running show — which buried everything else in the bell. A season whose
    episodes are ALL missing says the same thing in one line, and a series
    whose seasons are ALL missing says it in one line for the whole show."""
    if not pending:
        return

    deferred_ids = {id(item) for item, _ in pending}
    handled: set[int] = set()

    # Seasons that actually hold episodes — an empty (unaired) season says
    # nothing about whether the series is missing, so it must not be what
    # stops the whole series from collapsing into one notification.
    seasons_with_episodes = {n: eps for n, eps in ep_items_by_season.items() if eps}

    # The whole series missing → one notification for it, not one per season.
    # This is the "just added an 8 season show to Sonarr" case, which was ~150
    # notifications before any of this and would still be 8 with only the
    # per-season grouping below.
    if len(seasons_with_episodes) >= _MIN_SEASONS_FOR_SERIES_NOTIFICATION and all(
        all(e.local_status == LocalStatus.MISSING.value for e in eps)
        for eps in seasons_with_episodes.values()
    ) and any(id(e) in deferred_ids for eps in seasons_with_episodes.values() for e in eps):
        _notify_new_missing_series(
            conn, series_item, series_row_id, len(seasons_with_episodes),
            sum(len(eps) for eps in seasons_with_episodes.values()),
        )
        return

    for season_num, eps in ep_items_by_season.items():
        if len(eps) < _MIN_EPISODES_FOR_SEASON_NOTIFICATION:
            continue
        # Every episode of the season missing, and at least one of them newly
        # so — a season already fully missing on the previous pass has nothing
        # new to report.
        if not all(e.local_status == LocalStatus.MISSING.value for e in eps):
            continue
        if not any(id(e) in deferred_ids for e in eps):
            continue
        _notify_new_missing_season(
            conn, series_item.title or "Serie", series_item.year, season_num,
            season_row_id_by_number.get(season_num), series_item.poster_url, len(eps),
        )
        handled.update(id(e) for e in eps)

    for item, item_id in pending:
        if id(item) not in handled:
            _notify_new_missing(conn, item, item_id)


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

def _update_season_rollup(conn: sqlite3.Connection, season_row_id: int, episode_items: list[LibraryItem]) -> None:
    available = [e for e in episode_items if e.local_status == LocalStatus.AVAILABLE.value]
    values: dict[str, str | None] = {}
    for field in _SEASON_ROLLUP_FIELDS:
        distinct = {getattr(e, field) for e in available}
        values[field] = next(iter(distinct)) if len(distinct) == 1 and None not in distinct else None
    # Tamaño (size_bytes) is a SUM, not an agreement rollup — episodes are
    # naturally different sizes, that's not a "disagreement" to hide.
    sizes = [e.size_bytes for e in available if e.size_bytes is not None]
    total_size = sum(sizes) if sizes else None
    nuevos = (
        values["resolution"], values["source"], values["video_codec"],
        values["audio_codec"], values["audio_languages"], values["subtitle_languages"], total_size,
    )
    # Only when something differs: a season left as it was is not rewritten (raw_json and all) on every sync.
    conn.execute(
        "UPDATE library_items SET resolution = ?, source = ?, video_codec = ?, "
        "audio_codec = ?, audio_languages = ?, subtitle_languages = ?, size_bytes = ? WHERE id = ? "
        "AND (resolution IS NOT ? OR source IS NOT ? OR video_codec IS NOT ? OR audio_codec IS NOT ? "
        "OR audio_languages IS NOT ? OR subtitle_languages IS NOT ? OR size_bytes IS NOT ?)",
        (*nuevos, season_row_id, *nuevos),
    )


def _comprobar_capitulos(
    conn: sqlite3.Connection, series: dict, series_row_id: int, episodes: list[dict], files_by_id: dict,
) -> None:
    """Lanza si los capítulos de Sonarr no cuadran con lo que se sabe de la serie: ninguno cuando tiene o tenía, o
    capítulos con un archivo que no ha mandado. Guardarlo los borraría o los daría por faltantes, con su aviso."""
    nombre = series.get("title") or series["id"]
    if not episodes:
        estadisticas = [series.get("statistics") or {}] + [t.get("statistics") or {} for t in series.get("seasons") or []]
        esperados = max(int(e.get("totalEpisodeCount") or e.get("episodeCount") or 0) for e in estadisticas)
        guardados = conn.execute(
            "SELECT 1 FROM library_items e JOIN library_items s ON e.parent_id = s.id "
            "WHERE s.parent_id = ? AND e.item_type = 'episode' LIMIT 1", (series_row_id,),
        ).fetchone()
        if esperados or guardados:
            raise IntegrationError(t("Sonarr no ha devuelto los capítulos de la serie {nombre}", nombre=nombre))
    if {e["episodeFileId"] for e in episodes if e.get("episodeFileId")} - files_by_id.keys():
        raise IntegrationError(t("Sonarr no ha devuelto todos los archivos de la serie {nombre}", nombre=nombre))


def _sync_one_series(
    conn: sqlite3.Connection,
    instance: InstanceConfig,
    series: dict,
    *,
    localize_titles: bool,
    series_queue: Optional[dict] = None,
    ep_queue: Optional[dict] = None,
    include_episodes: bool = True,
    bump_fn=None,
    notify_missing: bool = True,
    seen_at: Optional[str] = None,
    sin_perder_disponible: bool = False,
    cola_desconocida: bool = False,
    on_missing=None,
) -> int:
    """Upsert one series row (+ its seasons/episodes if include_episodes) from
    a single Sonarr `series` dict. Extracted from sync_instance's own Sonarr
    loop body so a single-item resync (resync_single_item, below) can reuse
    the exact same conversion/assembly logic for just one series instead of
    re-fetching and re-walking the whole instance. Calls `bump_fn()` once per
    row written (mirrors sync_instance's own progress bump) and returns the
    missing-count for just this series. `bump_fn()` and `on_missing()` only hear of committed rows, so a caller
    keeps the right counts even when a later step of this series fails and rolls the rest back.

    Seasons and episodes are committed once, after the last of them, with the walk's mark on the unchanged ones:
    nothing between the episode list fetch and that commit goes to the network. Their counts are handed over after
    that commit."""
    missing = 0
    vistos: list[int] = []
    # Seasons and episodes written but not yet committed: (rows, missing among them).
    pendientes = [0, 0]

    def _bump() -> None:
        pendientes[0] += 1

    def _miss() -> None:
        pendientes[1] += 1

    def _entregar() -> None:
        """Hand the committed rows' counts to the caller."""
        nonlocal missing
        filas, faltan = pendientes
        pendientes[0] = pendientes[1] = 0
        for _ in range(filas):
            if bump_fn:
                bump_fn()
        for _ in range(faltan):
            missing += 1
            if on_missing:
                on_missing()

    if localize_titles and series.get("title") and series.get("tmdbId"):
        from ..tmdb_titles import resolve_series_title
        # El título que manda Sonarr se guarda ANTES de pisarlo con el español.
        # Sonarr no tiene un campo `originalTitle` como Radarr, así que el
        # mapeador lo buscaba y no lo encontraba nunca: el inglés se perdía
        # aquí mismo y después el asistente pagaba una llamada a TMDb para
        # recuperar lo que ya habíamos tenido delante.
        #
        # Se guarda solo si de verdad cambia. Si TMDb devuelve lo mismo que
        # Sonarr (una serie nunca retitulada, como One Piece), no hay dos
        # títulos que ofrecer y anotarlo haría que el desplegable enseñara la
        # misma cadena dos veces.
        titulo_de_sonarr = series["title"]
        series["title"] = resolve_series_title(conn, series.get("tmdbId"), titulo_de_sonarr)
        if series["title"] != titulo_de_sonarr:
            series["englishTitle"] = titulo_de_sonarr
    series_item = sonarr.series_to_library_item(
        series,
        instance_id=int(instance.id),
        instance_name=instance.name,
        series_queue_map=series_queue,
    )
    series_row_id = upsert_library_item(
        conn, series_item, notify_missing=notify_missing, seen_at=seen_at, sin_perder_disponible=sin_perder_disponible,
        cola_desconocida=cola_desconocida, seen_ids=vistos, commit=False)
    _marcar_vistos(conn, vistos, seen_at)
    conn.commit()  # before the episode requests below
    _bump()
    if series_item.local_status in LocalStatus.not_available():
        _miss()
    _entregar()

    if include_episodes and series.get("id"):
        files = sonarr.get_episode_files(instance.url, instance.api_key, int(series["id"]))
        files_by_id = {f.get("id"): f for f in files if f.get("id") is not None}
        episodes = sonarr.get_episodes(instance.url, instance.api_key, int(series["id"]))
        _comprobar_capitulos(conn, series, series_row_id, episodes, files_by_id)

        episodes_by_season: dict[int, list[dict]] = {}
        for ep in episodes:
            season_num = ep.get("seasonNumber")
            if season_num is None:
                continue
            episodes_by_season.setdefault(int(season_num), []).append(ep)

        def _file_count(season_eps: list[dict]) -> int:
            return sum(
                1 for ep in season_eps
                if ep.get("episodeFileId") and files_by_id.get(ep.get("episodeFileId"))
            )

        season_row_id_by_number: dict[int, int] = {}
        seen_season_numbers: set[int] = set()
        for season_entry in series.get("seasons") or []:
            season_num = season_entry.get("seasonNumber")
            if season_num is None:
                continue
            season_num = int(season_num)
            seen_season_numbers.add(season_num)
            season_eps = episodes_by_season.get(season_num, [])
            stats_present = bool(season_entry.get("statistics"))
            season_item = sonarr.season_to_library_item(
                series, season_entry,
                instance_id=int(instance.id),
                instance_name=instance.name,
                parent_id=series_row_id,
                episode_count_override=None if stats_present else len(season_eps),
                file_count_override=None if stats_present else _file_count(season_eps),
            )
            season_row_id_by_number[season_num] = upsert_library_item(
                conn, season_item, notify_missing=notify_missing, seen_at=seen_at,
                sin_perder_disponible=sin_perder_disponible, seen_ids=vistos, commit=False)
            _bump()
            if season_item.local_status in LocalStatus.not_available():
                _miss()

        for season_num, season_eps in episodes_by_season.items():
            if season_num in seen_season_numbers:
                continue
            synthetic_entry = {"seasonNumber": season_num, "statistics": {}}
            season_item = sonarr.season_to_library_item(
                series, synthetic_entry,
                instance_id=int(instance.id),
                instance_name=instance.name,
                parent_id=series_row_id,
                episode_count_override=len(season_eps),
                file_count_override=_file_count(season_eps),
            )
            season_row_id_by_number[season_num] = upsert_library_item(
                conn, season_item, notify_missing=notify_missing, seen_at=seen_at,
                sin_perder_disponible=sin_perder_disponible, seen_ids=vistos, commit=False)
            _bump()
            if season_item.local_status in LocalStatus.not_available():
                _miss()

        ep_items_by_season: dict[int, list[LibraryItem]] = {}
        # (item, item_id) for every episode that turned Faltante on this pass.
        pending_missing: list[tuple[LibraryItem, int]] = []
        for episode in episodes:
            ep_file = (
                files_by_id.get(episode.get("episodeFileId"))
                if episode.get("episodeFileId")
                else None
            )
            season_num = episode.get("seasonNumber")
            parent_season_id = (
                season_row_id_by_number.get(int(season_num))
                if season_num is not None else None
            )
            ep_item = sonarr.episode_to_library_item(
                episode, ep_file, series,
                instance_id=int(instance.id),
                instance_name=instance.name,
                ep_queue_map=ep_queue,
                parent_id=parent_season_id,
            )
            # Collected, not emitted: the decision of "one season notification
            # or twenty episode ones" can only be made once every episode of
            # the season has been through here.
            upsert_library_item(
                conn, ep_item, notify_missing=notify_missing, defer_to=pending_missing, seen_at=seen_at,
                sin_perder_disponible=sin_perder_disponible, cola_desconocida=cola_desconocida,
                seen_ids=vistos, commit=False,
            )
            _bump()
            if ep_item.local_status != LocalStatus.AVAILABLE.value:
                _miss()
            if season_num is not None:
                ep_items_by_season.setdefault(int(season_num), []).append(ep_item)

        # Season-level rollup (resolution/source/codecs/audio/subs): only
        # set when every AVAILABLE episode agrees, so the "Información
        # técnica" card's "–" genuinely means "these episodes disagree"
        # instead of the field simply never having been computed at all
        # (season_to_library_item never sets these — they defaulted to None
        # unconditionally, for every season, agreeing or not).
        for season_num, season_row_id in season_row_id_by_number.items():
            _update_season_rollup(conn, season_row_id, ep_items_by_season.get(season_num, []))
        _marcar_vistos(conn, vistos, seen_at)
        conn.commit()
        _entregar()

        _emit_missing_notifications(
            conn, pending_missing, ep_items_by_season, season_row_id_by_number, series_item,
            series_row_id,
        )

    return missing


def volver_a_cruzar_peticiones(conn: sqlite3.Connection, peticiones: list[int]) -> None:
    """Las peticiones que casaban con algo que se ha borrado casan ya con la copia que quede (la de 4K) o con
    nada, y entonces enseñan el póster de TMDb, sin esperar a la sincronización de peticiones, que es diaria.
    Nunca lanza: el borrado ya está hecho, y esa sincronización vuelve a cruzarlas todas."""
    if not peticiones:
        return
    from ..requests import match_single_request, rellenar_posters
    try:
        for rid in peticiones:
            match_single_request(conn, rid)  # its readiness too
        # Solo estas: tras actualizar, todas las que no casan esperan aún su primer póster.
        rellenar_posters(conn, peticiones)
    except Exception:
        conn.rollback()
        logger.exception("No se pudieron volver a cruzar las peticiones de lo borrado de la biblioteca")


class SincronizacionParcial(IntegrationError):
    """El recorrido de la instancia terminó pero alguna serie falló: el resto está al día y esas siguen como estaban."""

    def __init__(self, mensaje: str, imported: int, missing: int, *, cut_short: bool = False):
        super().__init__(mensaje)
        self.imported = imported
        self.missing = missing
        self.cut_short = cut_short  # Sonarr stopped answering: the series after that were not even asked for


class RemovalsHeld(SincronizacionParcial):
    """Radarr/Sonarr no longer lists so many of its titles that none was removed (`held` of them) until the user says
    so; everything it did list is up to date. For a manual folder, `held` is the videos it can't see now (kept as
    Faltante), and `held_set` which ones (carpeta.held_set_id); the rest of the folder is up to date."""

    def __init__(self, message: str, imported: int, missing: int, held: int, held_set: Optional[str] = None):
        super().__init__(message, imported, missing)
        self.held = held
        self.held_set = held_set


# A list that lacks this many titles at once, and more than half of what the instance had, is not trusted to remove them.
MIN_HELD_REMOVALS = 10

# What the instance had before the walk that added titles without removing any (held back, or cut halfway): how many
# titles, and the highest row id. The next walks measure the loss on those rows alone: counting what that walk added, the
# same loss would no longer look like more than half, or the wrong server's titles would pass for a loss of their own.
_TITLES_BEFORE = "library_titles_before_{}"


# Marca de la instancia cuyo primer recorrido no ha acabado: sin filas aún, o cortado por un error o una parada.
_PRIMERA_SYNC_SIN_ACABAR = "biblioteca_primera_sync_sin_acabar_{}"

MAX_SERIES_SIN_RESPUESTA = 3  # in a row: then the sync stops asking Sonarr for the rest


def _sonarr_responds(instance: InstanceConfig) -> bool:
    try:
        sonarr.test_connection(instance.url, instance.api_key)
        return True
    except IntegrationError as exc:
        return not exc.agotado


def _marcar_serie_vista(conn: sqlite3.Connection, instance_id: int, series_id, visto: str) -> None:
    """Que su recorrido fallara no es que ya no estén: la serie y lo que cuelga de ella cuentan como vistos."""
    conn.execute(
        "WITH RECURSIVE rama(id) AS ("
        "SELECT id FROM library_items WHERE instance_id = ? AND item_type = 'series' AND external_id = ? "
        "UNION SELECT h.id FROM library_items h JOIN rama ON h.parent_id = rama.id) "
        "UPDATE library_items SET last_seen_at = ? WHERE id IN (SELECT id FROM rama)",
        (instance_id, str(series_id), visto),
    )


def _with_disc_size(conn: sqlite3.Connection, item: LibraryItem) -> None:
    """A disc folder (Blu-ray or DVD) weighs the whole disc, not the one stream Radarr took for the film's file. Left
    as Radarr says when the disc can't be read from here."""
    from ..full_disc import disc_folder_root, disc_size
    from ..path_mapping import resolve_local_path
    if disc_folder_root(item.path):
        root = disc_folder_root(resolve_local_path(item.path, conn=conn) or item.path)
        size = disc_size(root) if root else None
        if size is None:
            logger.warning("No se pudo medir el disco en %s: se queda el tamaño que da Radarr", root or item.path)
        item.size_bytes = size or item.size_bytes


def _prepare_movie(conn: sqlite3.Connection, movie: dict) -> None:
    """Deja en la ficha de Radarr el título en español y el inglés (TMDb, con caché), para que generar la nomenclatura
    no salga a la red. `originalTitle` no vale de inglés: en un anime es japonés."""
    if movie.get("tmdbId") and movie.get("title"):
        from ..tmdb_titles import resolve_english_title, resolve_movie_title
        movie["title"] = resolve_movie_title(conn, movie.get("tmdbId"), movie["title"])
        movie["englishTitle"] = resolve_english_title(conn, "movie", movie.get("tmdbId"), movie.get("originalTitle"))


def sync_instance(
    conn: sqlite3.Connection,
    instance: InstanceConfig,
    *,
    include_episodes: bool = False,
    on_progress=None,
    on_total=None,
    reached: Optional[dict] = None,
    accepted_removals: int = 0,
    accepted_set: Optional[str] = None,
) -> tuple[int, int]:
    """`reached`, when given, holds the unavailable count so far (`missing`): a walk cut by an error keeps it.
    `accepted_removals`: how many titles the user said it may remove at once (see `RemovalsHeld`); for a manual folder,
    how many videos it can't see, and `accepted_set` which ones (`RemovalsHeld.held_set`), needed to remove them."""
    imported = 0
    missing = 0
    folder_held: dict = {}   # a manual folder's videos not seen now and not removed (carpeta.escanear)
    # Lo que acabe el recorrido sin esta marca ya no está en Radarr/Sonarr.
    visto = datetime.now(timezone.utc).isoformat()

    # Suppress "content_missing_new" notifications during this instance's very
    # first sync — a fresh Radarr/Sonarr connection can insert hundreds of
    # already-missing rows in one pass, and none of those were "just
    # requested" the way the feature is meant to catch. Later, incremental
    # syncs (this instance already has rows) behave normally. Un primer
    # recorrido cortado deja filas a medias: la marca hace que el siguiente
    # siga contando como primero.
    sin_acabar = _PRIMERA_SYNC_SIN_ACABAR.format(instance.id)
    tiene_filas = conn.execute(
        "SELECT 1 FROM library_items WHERE instance_id = ? LIMIT 1", (instance.id,)
    ).fetchone() is not None
    titles_before = conn.execute(
        "SELECT COUNT(*) FROM library_items WHERE instance_id = ? AND parent_id IS NULL", (instance.id,)).fetchone()[0]
    titles_key = _TITLES_BEFORE.format(instance.id)
    before = {"titles": titles_before, "last_id": conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]}
    if instance.type != "carpeta" and titles_before:
        stored = get_json_state(conn, titles_key)
        before = stored if isinstance(stored, dict) else before
        set_json_state(conn, titles_key, before)
        conn.commit()
    if not tiene_filas:
        set_state(conn, sin_acabar, "1")
        conn.commit()
    notify_missing = tiene_filas and get_state(conn, sin_acabar) != "1"
    fallos: list[str] = []
    cortada = False  # Sonarr hung halfway
    cola_desconocida = False

    def _bump() -> None:
        nonlocal imported
        imported = imported + 1
        if on_progress:
            on_progress(imported)

    def _vacio(que: str) -> IntegrationError:
        return IntegrationError(t(
            "{tipo} «{nombre}» ha devuelto 0 {que} y su biblioteca ya tiene elementos: no se borra nada. Si la has "
            "vaciado a propósito, quita la instancia.",
            tipo=instance.type.capitalize(), nombre=instance.name, que=que))

    def _sin_cola(exc: Exception) -> None:
        # La cola no es un listado de lo que tienes: sin ella se sigue, y lo que se descarga conserva su estado.
        nonlocal cola_desconocida
        cola_desconocida = True
        logger.warning("No se pudo leer la cola de %s «%s»; lo que se descarga conserva su estado: %s",
                       instance.type, instance.name, texto_de_error(exc, instance.api_key))

    from ..anime_lists import ensure_anime_id_map
    if instance.type == "radarr":
        queue_map = {}
        try:
            queue_map = radarr.build_queue_map(radarr.get_queue(instance.url, instance.api_key))
        except Exception as exc:
            _sin_cola(exc)
        movies = list(radarr.get_movies(instance.url, instance.api_key))
        # [] solo es de fiar si la instancia aún no tiene nada: si no, borraría todo lo suyo.
        if not movies and tiene_filas:
            raise _vacio(t("películas"))
        ensure_anime_id_map(conn)
        if on_total:
            on_total(len(movies))  # total items to import from this instance
        vistos: list[int] = []  # unchanged films, marked in bulk
        for movie in movies:
            _prepare_movie(conn, movie)
            item = radarr.movie_to_library_item(
                movie,
                instance_id=int(instance.id),
                instance_name=instance.name,
                queue_map=queue_map,
            )
            _with_disc_size(conn, item)
            upsert_library_item(
                conn, item, notify_missing=notify_missing, seen_at=visto, cola_desconocida=cola_desconocida,
                seen_ids=vistos)
            if len(vistos) >= _VISTOS_POR_LOTE:
                _marcar_vistos(conn, vistos, visto)
                conn.commit()  # the next film may ask TMDb for its titles
            _bump()
            if item.local_status != LocalStatus.AVAILABLE.value:
                missing += 1
                if reached is not None:
                    reached["missing"] = missing
        _marcar_vistos(conn, vistos, visto)
        conn.commit()

    elif instance.type == "sonarr":
        from ..tmdb_titles import series_titles_localized
        localize_titles = series_titles_localized(conn)
        series_queue, ep_queue = {}, {}
        try:
            queue_records = sonarr.get_queue(instance.url, instance.api_key)
            series_queue = sonarr.build_series_queue_map(queue_records)
            ep_queue = sonarr.build_episode_queue_map(queue_records)
        except Exception as exc:
            _sin_cola(exc)
        series_list = list(sonarr.get_series(instance.url, instance.api_key))
        if not series_list and tiene_filas:
            raise _vacio(t("series"))
        ensure_anime_id_map(conn)
        if on_total:
            # One row per series + one per season + all their episodes (from
            # Sonarr's own stats) — _bump() below fires once for EACH of
            # these three levels, so all three must be counted here or
            # "done" runs past "total" partway through (seasons were
            # missing from this count entirely before). series["seasons"]
            # is already present on each series from get_series() above, no
            # extra request needed. totalEpisodeCount is Sonarr's own cached
            # stat and can drift slightly from the episode list fetched
            # per-series below — an occasional few-off "total" from that is
            # expected and self-corrects next sync, unlike the season gap.
            total = len(series_list) + sum(len(s.get("seasons") or []) for s in series_list)
            if include_episodes:
                total += sum(int((s.get("statistics") or {}).get("totalEpisodeCount") or 0) for s in series_list)
            on_total(total)
        def _count_missing() -> None:
            # Counted as rows are committed: a series that fails halfway keeps its own committed row, not the rest.
            nonlocal missing
            missing += 1
            if reached is not None:
                reached["missing"] = missing

        seguidas = 0  # series in a row that Sonarr left without an answer
        for pos, series in enumerate(series_list):
            # Una serie que falla (un error de Sonarr con sus capítulos) no frena a las demás.
            try:
                _sync_one_series(
                    conn, instance, series,
                    localize_titles=localize_titles, series_queue=series_queue, ep_queue=ep_queue,
                    include_episodes=include_episodes, bump_fn=_bump,
                    notify_missing=notify_missing, seen_at=visto, cola_desconocida=cola_desconocida,
                    on_missing=_count_missing,
                )
                seguidas = 0
            except sqlite3.Error:
                raise
            except Exception as exc:
                # Its seasons and episodes written so far were not committed: they stay as they were.
                conn.rollback()
                fallos.append(f"{series.get('title') or series.get('id')}: {texto_de_error(exc, instance.api_key)}")
                logger.warning("No se pudo sincronizar la serie %s de «%s»: %s", series.get("title"), instance.name,
                               texto_de_error(exc, instance.api_key))
                _marcar_serie_vista(conn, instance.id, series.get("id"), visto)
                conn.commit()  # before the next series' requests
                seguidas = seguidas + 1 if isinstance(exc, IntegrationError) and exc.agotado else 0
                resto = series_list[pos + 1:]
                if seguidas >= MAX_SERIES_SIN_RESPUESTA and resto and _sonarr_responds(instance):
                    seguidas = 0  # only those series are slow
                elif seguidas >= MAX_SERIES_SIN_RESPUESTA and resto:
                    # Sonarr is hung: waiting over a minute for each remaining series would take hours.
                    logger.warning("«%s» no ha contestado en %d series seguidas: las %d que faltan quedan como estaban "
                                   "hasta la próxima sincronización", instance.name, seguidas, len(resto))
                    for otra in resto:
                        fallos.append(f"{otra.get('title') or otra.get('id')}: {texto_de_error(exc, instance.api_key)}")
                        _marcar_serie_vista(conn, instance.id, otra.get("id"), visto)
                    conn.commit()
                    cortada = True
                    break

    elif instance.type == "carpeta":
        from .carpeta import escanear, filas_a_podar, marcas_de_filas
        marcas = marcas_de_filas(conn, instance.id)
        imported, missing = escanear(conn, instance, visto=visto, tiene_filas=tiene_filas,
                                     on_progress=on_progress, on_total=on_total,
                                     accepted_removals=accepted_removals, accepted_set=accepted_set,
                                     held=folder_held, marcas=marcas)

    # Solo se llega aquí tras recorrer los listados: uno que falla lanza y no se borra nada.
    donde = "instance_id = ? AND (last_seen_at IS NULL OR last_seen_at != ?)"
    if not include_episodes and instance.type != "carpeta":  # la carpeta siempre escribe sus capítulos
        # Sin capítulos no se recorren temporadas ni capítulos: no haberlos visto no dice que ya no estén.
        donde += " AND item_type IN ('movie', 'series')"
    # Like the empty answer above, a very short one can be a Radarr/Sonarr still starting or with another database.
    # Nothing is removed then, not even episodes: the next whole answer does it.
    held = 0
    if instance.type != "carpeta":
        gone, lost = conn.execute(
            f"SELECT COUNT(*), COUNT(CASE WHEN id <= ? THEN 1 END) FROM library_items WHERE {donde} AND parent_id IS NULL",
            (before["last_id"] or 0, instance.id, visto)).fetchone()
        # A confirmed removal never takes more than the count that was confirmed, whatever part of it is a loss.
        most_lost = lost >= MIN_HELD_REMOVALS and lost * 2 > before["titles"]
        if gone > accepted_removals and (most_lost or accepted_removals):
            held = gone
        else:
            delete_state(conn, titles_key)
    params: tuple = (instance.id, visto)
    if instance.type == "carpeta":
        donde = "id IN (SELECT value FROM json_each(?))"
        params = (json.dumps(filas_a_podar(conn, instance.id, visto, marcas)),)
    borrados, peticiones = (0, []) if held else borrar_biblioteca(conn, donde, params)
    if folder_held:
        from .carpeta import recalcular_padres
        recalcular_padres(conn, instance.id)
    # Con series sin sincronizar, sin saber qué se descarga o sin capítulos (`sync` del CLI sin --episodes), el
    # primer recorrido sigue sin acabar: lo que falta saldría como nuevo faltante en el siguiente.
    sin_capitulos = instance.type == "sonarr" and not include_episodes
    set_state(conn, sin_acabar, "1" if (fallos or cola_desconocida or sin_capitulos) and not notify_missing else "0")
    conn.commit()
    if borrados:
        logger.info("Borrados %d elementos que %s «%s» ya no tiene", borrados, instance.type, instance.name)
    volver_a_cruzar_peticiones(conn, peticiones)
    failed = t("{n} serie(s) sin sincronizar, siguen como estaban: {fallos}",
               n=len(fallos), fallos="; ".join(fallos[:3])) if fallos else ""
    if folder_held:
        # The folder synced; only the videos it can't see now wait (as Faltante) for the user to confirm removing them.
        raise RemovalsHeld(f"{folder_held['message']} {failed}".strip(), imported, missing, folder_held["n"],
                           folder_held["set"])
    if held:
        message = t("{tipo} «{nombre}» ya no lista {n} de los {total} títulos que tenía: no se ha quitado ninguno, por si "
                    "su respuesta no era completa. Míralo en {tipo} y, si es correcto, quítalos desde Instancias.",
                    tipo=instance.type.capitalize(), nombre=instance.name, n=held, total=max(before["titles"], held))
        raise RemovalsHeld(f"{message} {failed}".strip(), imported, missing, held)
    if fallos:
        raise SincronizacionParcial(failed, imported, missing, cut_short=cortada)
    return imported, missing


# Live progress of the library sync, so the UI can show a card with the running
# element count. Single-process app → an in-memory dict is enough.
_LIB_SYNC_LOCK = threading.Lock()
_LIB_SYNC_PROGRESS: dict = {"active": False, "done": False, "phase": "", "imported": 0,
                           "missing": 0, "total": 0, "instance": "", "instance_type": "", "error": None}


def get_lib_sync_progress() -> dict:
    with _LIB_SYNC_LOCK:
        return dict(_LIB_SYNC_PROGRESS)


def _set_lib_progress(**kw) -> None:
    with _LIB_SYNC_LOCK:
        _LIB_SYNC_PROGRESS.update(kw)


class SyncAlreadyRunning(Exception):
    """Raised by _lib_sync_guard() when a library sync is already active."""


def _reserve_lib_sync() -> None:
    """Claim and reset progress for a new sync, including while its worker is starting."""
    with _LIB_SYNC_LOCK:
        if _LIB_SYNC_PROGRESS.get("active"):
            raise SyncAlreadyRunning()
        _LIB_SYNC_PROGRESS.update(active=True, done=False, error=None, phase="Iniciando…",
                                  imported=0, missing=0, total=0, instance="", instance_type="")


@contextmanager
def _lib_sync_guard() -> Iterator[None]:
    """Run a direct or scheduled sync under the shared progress and overlap guard."""
    _reserve_lib_sync()
    with _reserved_lib_sync():
        yield


@contextmanager
def _reserved_lib_sync() -> Iterator[None]:
    """Finish the sync already reserved by this caller, even if startup fails."""
    # Fuera del candado, que publicar no tiene por qué sujetarlo. La barra de
    # arriba tiene que aparecer al EMPEZAR, y hasta ahora eso se descubría con
    # un sondeo cada 8 segundos por si la había lanzado otra pestaña o una
    # tarea programada.
    publish(EVENT_SYNC_STARTED, {"que": "biblioteca"})
    try:
        yield
    except Exception as exc:  # noqa: BLE001 — surfaced to the progress card
        _set_lib_progress(error=texto_de_error(exc), phase="Error")
        raise
    finally:
        _set_lib_progress(active=False, done=True)
        # Los planes de pack ya calculados salían de la biblioteca de antes.
        from ..season_pack import olvidar_planes
        olvidar_planes()
        # Aquí termina TODA sincronización de biblioteca, la arranque quien la
        # arranque (el botón, la tarea programada o el asistente de setup), así
        # que es el único sitio donde hace falta avisar.
        publish(EVENT_SYNC_FINISHED, {"que": "biblioteca"})


@contextmanager
def _sin_sincronizar() -> Iterator[None]:
    """Para lo que no puede pasar a la vez que una sincronización de biblioteca: con una en marcha lanza
    SyncAlreadyRunning, y la que quiera empezar espera a que acabe. Sin la barra ni los avisos de _lib_sync_guard."""
    with _LIB_SYNC_LOCK:
        if _LIB_SYNC_PROGRESS.get("active"):
            raise SyncAlreadyRunning()
        yield


def start_library_sync_background(include_episodes: bool = True) -> dict:
    """Run sync_all in a background thread so the UI can poll the element count."""
    try:
        _reserve_lib_sync()
    except SyncAlreadyRunning:
        return {"status": "started"}  # one already starting or running — just watch it

    def _run() -> None:
        try:
            with _reserved_lib_sync():
                from ...database import connect, db_path
                c = connect(db_path())
                try:
                    sync_all(c, include_episodes=include_episodes)
                finally:
                    c.close()
        except Exception:
            logger.exception("No se pudo completar la sincronización de biblioteca en segundo plano")

    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        # No worker took ownership: release the reservation and surface the error.
        with _reserved_lib_sync():
            raise
    return {"status": "started"}


def recompute_after_sync(conn: sqlite3.Connection) -> None:
    """Derived columns every library sync must refresh once its rows are in —
    the global one and the per-instance button alike."""
    # Newly-added/changed items have emu_in_catalog=NULL until compared —
    # recompute now (against whatever eMu catalog snapshot is already
    # stored, no network call) so they're immediately eligible for
    # Recomendaciones' Group 2/3 instead of waiting on a separate eMu
    # catalog sync that may not run again for a while.
    try:
        from ..emu_catalog import recompute_emu_catalog_status
        recompute_emu_catalog_status(conn)
    except Exception:
        logger.warning("No se pudo recalcular el estado de eMuwarez tras la sincronización de biblioteca", exc_info=True)
    # Same reasoning for the Castilian flags: audio_languages and
    # subtitle_languages just changed for whatever came in, and the season/
    # series rollups above them can only be recomputed once every episode
    # of the pass is stored.
    try:
        recompute_spanish_flags(conn)
    except Exception:
        logger.warning("No se pudo recalcular el castellano (audio/subtítulos) tras la sincronización de biblioteca", exc_info=True)
    # El cruce con las peticiones solo lo rehacía su propia sincronización, una vez al día: lo que Radarr/Sonarr
    # acababa de bajar no salía como «listo para subir» hasta entonces. Es local, no llama a eMuwarez.
    try:
        from ..requests import volver_a_cruzar_tras_la_biblioteca
        volver_a_cruzar_tras_la_biblioteca(conn)
    except Exception:
        conn.rollback()
        logger.warning("No se pudieron volver a cruzar las peticiones tras la sincronización de biblioteca", exc_info=True)
    olvidar_valores_de_filtro()


def _note(conn: sqlite3.Connection, instance: InstanceConfig, **outcome) -> None:
    """The instance's last-sync note, bound to the server or folder this sync read. Only Sonarr's walk depends on
    the episodes flag: Radarr and a folder read everything either way, so their note always has the full scope."""
    if instance.type != "sonarr":
        outcome["episodes"] = True
    record_instance_sync(conn, instance.id, destination=(instance.url, instance.api_key), **outcome)


def sync_instance_con_candado(conn: sqlite3.Connection, instance_id: int,
                              accepted_removals: int = 0,
                              accepted_set: Optional[str] = None) -> Optional[tuple[int, int]]:
    """Sincroniza una sola instancia con el mismo candado y la misma barra que la sincronización global: el botón de la
    instancia y la vigilancia de instancias que vuelven entran por aquí. Devuelve (importados, faltantes), o None si la
    instancia se borró antes de empezar; con otra sincronización en marcha lanza SyncAlreadyRunning."""
    with _lib_sync_guard():
        return _sync_guarded_instance(conn, instance_id, accepted_removals, accepted_set)


def _sync_guarded_instance(conn: sqlite3.Connection, instance_id: int,
                           accepted_removals: int, accepted_set: Optional[str]) -> Optional[tuple[int, int]]:
    """sync_instance_con_candado once the guard is held."""
    # Ya con el candado: si se borró mientras, sincronizarla volvería a escribir lo suyo.
    instance = get_instance(conn, instance_id)
    if instance is None:
        return None
    _set_lib_progress(phase=f"Sincronizando {instance.type.capitalize()}: {instance.name}…",
                      instance=instance.name, instance_type=instance.type)
    reached = {"imported": 0, "missing": 0}  # what a walk cut by an error had written: the note keeps it

    def _progress(c: int) -> None:
        reached["imported"] = c
        _set_lib_progress(imported=c)
    try:
        result = sync_instance(
            conn, instance, include_episodes=True,
            on_progress=_progress, reached=reached,
            on_total=lambda t: _set_lib_progress(total=t), accepted_removals=accepted_removals,
            accepted_set=accepted_set,
        )
        _note(conn, instance, imported=result[0], missing=result[1])
        # The bar's closing message reads these: without them it said «0 no disponibles».
        _set_lib_progress(imported=result[0], missing=result[1])
        return result
    except SincronizacionParcial as exc:
        _set_lib_progress(imported=exc.imported, missing=exc.missing)
        _note(conn, instance, imported=exc.imported, missing=exc.missing,
              error=texto_de_error(exc, instance.api_key), partial=True,
              held=getattr(exc, "held", 0), held_set=getattr(exc, "held_set", None))
        raise
    except Exception as exc:
        _note(conn, instance, imported=reached["imported"], missing=reached["missing"],
              error=texto_de_error(exc, instance.api_key))
        raise
    finally:
        recompute_after_sync(conn)


# The last sync of each instance started from Instancias (start_instance_sync_background), by its id.
_INSTANCE_RUNS = BackgroundRuns("sincronizar-instancia")


def last_instance_run(instance_id: int) -> Optional[dict]:
    """Its `result` is {imported, missing, errors, message}, with `errors` when part of it couldn't be read."""
    return _INSTANCE_RUNS.last(instance_id)


def start_instance_sync_background(instance: InstanceConfig, accepted_removals: int = 0,
                                   accepted_set: Optional[str] = None) -> dict:
    """«Sincronizar» and «Escanear» of one instance: a big Sonarr or folder takes minutes. Returns the run, to follow
    with last_instance_run; SyncAlreadyRunning while any library sync is going."""
    _reserve_lib_sync()

    def _work(finish: Finish) -> None:
        began = time.monotonic()
        log_event(logger, "library_sync", "start", "Sincronización de una instancia", instance=instance.name)
        error: Optional[str] = None
        try:
            with _reserved_lib_sync():
                try:
                    with db() as conn:
                        done = _sync_guarded_instance(conn, instance.id, accepted_removals, accepted_set)
                        result = None if done is None else {
                            "imported": done[0], "missing": done[1], "errors": [],
                            "message": _instance_sync_message(conn, instance, *done)}
                except SincronizacionParcial as exc:
                    # Lo demás sí se sincronizó: se cuenta, con el aviso de lo que no.
                    error = texto_de_error(exc, instance.api_key)
                    finish(result={"imported": exc.imported, "missing": exc.missing, "errors": [error],
                                   "message": t("Instancia '{nombre}' sincronizada con errores: {error}",
                                                nombre=instance.name, error=error)})
                    raise
                except Exception as exc:
                    error = texto_de_error(exc, instance.api_key)
                    finish(error=t("Error en sync: {error}", error=error))
                    raise
                if result is None:
                    error = t("Instancia no encontrada")
                finish(result=result, error=error)
        except Exception:  # noqa: BLE001 - told in the run, in the progress and below
            logger.debug("Sincronización de una instancia sin completar", exc_info=True)
        log_event(logger, "library_sync", "fail" if error else "end", "Sincronización de una instancia",
                  instance=instance.name, durationMs=duration_ms(began), error=error)

    try:
        return _INSTANCE_RUNS.start(instance.id, _work)
    except Exception:
        # No worker took ownership: release the reservation and surface the error.
        with _reserved_lib_sync():
            raise


def _instance_sync_message(conn: sqlite3.Connection, instance: InstanceConfig, imported: int, missing: int) -> str:
    if instance.type != "carpeta":
        return t("Instancia '{nombre}' sincronizada: {imported} elementos, {missing} no disponibles",
                 nombre=instance.name, imported=imported, missing=missing)
    from .carpeta import contar_por_identificar, pendientes_y_por_que
    message = t("Carpeta '{nombre}' escaneada: {imported} vídeos, {pendientes} por identificar en TMDb",
                nombre=instance.name, imported=imported, pendientes=contar_por_identificar(conn, instance.id))
    left, why = pendientes_y_por_que(conn, instance.id)
    if left and why == "sin_clave":
        message += ". " + t("{n} esperan a que pongas la clave de TMDb en Configuración para buscarse.", n=left)
    elif left:
        message += ". " + t("La tarea «Identificar carpetas manuales» sigue en segundo plano con {n} (por su "
                            "id o buscando el título).", n=left)
    return message


def sync_all(conn: sqlite3.Connection, *, include_episodes: bool = False) -> dict:
    task_id = start_task(conn, "sync-library", t("Sincronizando Radarr/Sonarr"))
    total = 0
    missing = 0
    grand_total = 0  # total items expected (all instances), for the progress bar
    details: list[str] = []
    errors: list[str] = []
    sincronizadas = 0  # instancias que se leyeron, aunque alguna serie de ellas fallara
    partial_count = 0  # read in part (SincronizacionParcial)
    failed_count = 0  # not read at all

    def _report_total(t: int) -> None:
        nonlocal grand_total
        grand_total += t
        _set_lib_progress(total=grand_total)

    logger.info("Sincronización de biblioteca iniciada (episodios=%s)", include_episodes)
    try:
        for instance in list_instances(conn, enabled_only=True):
            base = total  # cumulative count before this instance
            reached = {"imported": 0, "missing": 0}  # what a walk cut by an error had written: the note keeps it

            def _progress(c: int, b: int = base, r: dict = reached) -> None:
                r["imported"] = c
                _set_lib_progress(imported=b + c)
            _set_lib_progress(phase=f"Sincronizando {instance.type.capitalize()}: {instance.name}…",
                              instance=instance.name, instance_type=instance.type)
            try:
                imported, miss = sync_instance(
                    conn, instance, include_episodes=include_episodes,
                    on_progress=_progress, reached=reached,
                    on_total=_report_total,
                )
                total += imported
                missing += miss
                sincronizadas += 1
                _note(conn, instance, imported=imported, missing=miss, episodes=include_episodes)
                _set_lib_progress(imported=total, missing=missing)
                details.append(t("{instancia}: {imported} importados, {missing} faltantes",
                                  instancia=f"{instance.type}:{instance.name}", imported=imported, missing=miss))
                logger.info("Sincronizado %s «%s»: %d importados, %d faltantes",
                            instance.type, instance.name, imported, miss)
            except SincronizacionParcial as exc:
                total += exc.imported
                missing += exc.missing
                sincronizadas += 1
                partial_count += 1
                _set_lib_progress(imported=total, missing=missing)
                _note(conn, instance, imported=exc.imported, missing=exc.missing,
                                     error=texto_de_error(exc, instance.api_key), partial=True,
                                     episodes=include_episodes, held=getattr(exc, "held", 0),
                                     held_set=getattr(exc, "held_set", None))
                err = f"{instance.type}:{instance.name}: {texto_de_error(exc, instance.api_key)}"
                errors.append(err)
                details.append(f"ERROR — {err}")
                logger.warning("Sincronización parcial de %s «%s»: %s", instance.type, instance.name,
                               texto_de_error(exc, instance.api_key))
            except Exception as exc:
                _note(conn, instance, imported=reached["imported"], missing=reached["missing"],
                                     error=texto_de_error(exc, instance.api_key), episodes=include_episodes)
                failed_count += 1
                err = f"{instance.type}:{instance.name}: {texto_de_error(exc, instance.api_key)}"
                errors.append(err)
                details.append(f"ERROR — {err}")
                logger.warning("Error sincronizando %s «%s»: %s", instance.type, instance.name,
                               texto_de_error(exc, instance.api_key))
        recompute_after_sync(conn)
        summary = t("{total} elementos sincronizados; {missing} no disponibles", total=total, missing=missing)
        # Con todas caídas no se ha leído nada: «completada» diría al Panel que la biblioteca está al día.
        estado = "failed" if errors and not sincronizadas else "completed"
        if estado == "failed":
            summary = t("No se pudo leer ninguna instancia ({n} con error)", n=len(errors))
            _set_lib_progress(error="; ".join(errors)[:300], phase="Error")
        finish_task(conn, task_id, estado, summary, "\n".join(details))
        logger.info("Sincronización de biblioteca terminada: %d elementos, %d no disponibles%s",
                    total, missing, f" ({len(errors)} instancias con error)" if errors else "")
        # `errors` holds both kinds; `failed` counts instances not read at all and `partial` those read in part.
        return {"imported": total, "missing": missing, "instances": len(list_instances(conn)), "errors": errors,
                "failed": failed_count, "partial": partial_count, "status": estado}
    except Exception as exc:
        finish_task(conn, task_id, "failed", texto_de_error(exc), "\n".join(details))
        logger.error("Sincronización de biblioteca fallida: %s", texto_de_error(exc))
        raise
