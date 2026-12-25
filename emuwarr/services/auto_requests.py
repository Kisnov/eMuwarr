"""Automatic requests: what Radarr/Sonarr have been missing for too long, as requests for a tracker.

For now the app lists them and opens the tracker's form already filled (one click each): UNIT3D's API can't create a
request, only its web form can, and sending it unattended waits on the tracker's staff. `bounty` is what the list
reminds you to type there.

A movie or a season that Radarr/Sonarr monitor, that has been released and that still has no file N days after it
became wanted (and released) is a candidate. It is left out when the chosen tracker already has it in the wanted
variant (its local catalog, `emu_catalog.catalogo_cubre`) or already has an open request for it. The settings (tracker, days, type, resolution, bounty…) live in one JSON
setting, `requests.auto`; type and resolution are labels of the tracker's id table (`uploadrr/data/trackers/<X>.json`),
empty meaning «any».

Only whole seasons with no file at all are candidates: a season with some episodes is Sonarr still finding it, and a
request for one episode is rarely worth a bounty.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import urllib.parse
from typing import Any, Optional

from ..database import get_state
from .emu_catalog import _clave, catalogo_cubre, catalogo_leido
from .requests import FILLED_STATUSES, SYNC_COMPLETA_KEY, trackers_to_read
from .library.panel import _rec_content_name
from .settings import get_setting_canonical, leer_ajuste, set_setting_canonical
from .trackers import EMU, TRACKERS, Tracker, default_among, pause_reason
from ..integrations import emu

SETTING_KEY = "requests.auto"

# UNIT3D's own floor for a bounty (StoreTorrentRequestRequest: min 100).
MIN_BOUNTY = 100
MAX_DAYS = 365

DEFAULTS: dict[str, Any] = {
    "tracker": EMU.id,
    "days": 7,
    "movies": True,
    "seasons": True,
    "type": "",
    # 1080p unless the user picks another (2160p for everything, or any): a copy at least that good covers it.
    "resolution": "1080p",
    "bounty": 1000,
}


class ConfigError(ValueError):
    """A value the settings can't take, in `field`; `reason`, when that field has more than one."""

    def __init__(self, field: str, reason: str = ""):
        super().__init__(field)
        self.field = field
        self.reason = reason


def _saved(conn: sqlite3.Connection) -> dict[str, Any]:
    try:
        saved = json.loads(get_setting_canonical(conn, SETTING_KEY) or "{}")
    except ValueError:
        return {}
    return saved if isinstance(saved, dict) else {}


def read_config(conn: sqlite3.Connection) -> dict[str, Any]:
    """The saved settings over the defaults; anything unreadable is the default."""
    saved = _saved(conn)
    config = {**DEFAULTS, "tracker": leer_ajuste(conn, "principal_tracker") or DEFAULTS["tracker"]}
    for key, default in DEFAULTS.items():
        value = saved.get(key)
        if value is not None and isinstance(value, type(default)):
            config[key] = value
    # A tracker whose key was removed since, or without a requests API, is not read: back to the one a new choice
    # starts with. A paused one stays chosen, with its type and resolution, for when it is resumed.
    usable = _usable(conn)
    if config["tracker"] not in {tracker.id for tracker in usable} and not _paused(conn, config["tracker"]):
        config["tracker"] = default_among(usable).id
    table = emu.tabla_de_peticiones(TRACKERS[config["tracker"]].uploadrr)
    for key, labels in (("type", table["types"]), ("resolution", table["resolutions"])):
        if config[key] and config[key] not in labels:
            config[key] = DEFAULTS[key] if DEFAULTS[key] in labels else ""
    return config


def _paused(conn: sqlite3.Connection, tracker_id: str) -> bool:
    tracker = TRACKERS.get(tracker_id)
    return tracker is not None and pause_reason(conn, tracker) is not None


def _usable(conn: sqlite3.Connection) -> list[Tracker]:
    """The trackers a request can go to: the ones whose requests are read (`trackers_to_read`). Without them nobody can
    tell what is already asked there, so nothing would ever be proposed."""
    return [tracker for tracker, _key in trackers_to_read(conn)]


def validate(changes: dict[str, Any], current: dict[str, Any], usable: set[str]) -> dict[str, Any]:
    """`current` with `changes` applied, or ConfigError for the first value that doesn't fit. `usable`: the trackers
    that can be chosen."""
    config = dict(current)
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise ConfigError(key)
        default = DEFAULTS[key]
        if isinstance(default, bool):
            if not isinstance(value, bool):
                raise ConfigError(key)
        elif isinstance(default, int):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(key)
        elif not isinstance(value, str):
            raise ConfigError(key)
        config[key] = value.strip() if isinstance(value, str) else value
    if config["tracker"] not in usable:
        chosen = TRACKERS.get(config["tracker"])
        raise ConfigError("tracker", "no_requests_api" if chosen and not chosen.has_requests_api else "")
    if not 1 <= config["days"] <= MAX_DAYS:
        raise ConfigError("days")
    if config["bounty"] < MIN_BOUNTY:
        raise ConfigError("bounty")
    table = emu.tabla_de_peticiones(TRACKERS[config["tracker"]].uploadrr)
    for key, labels in (("type", table["types"]), ("resolution", table["resolutions"])):
        if config[key] and config[key] not in labels:
            raise ConfigError(key)
    return config


# Two quick changes from the panel arrive as two requests on the server's thread pool: without this, both read the old
# settings and the second write drops the first change.
_SAVE_LOCK = threading.Lock()


def save_config(conn: sqlite3.Connection, changes: dict[str, Any]) -> dict[str, Any]:
    with _SAVE_LOCK:
        current = read_config(conn)
        usable = {tracker.id for tracker in _usable(conn)}
        if _paused(conn, current["tracker"]):
            usable.add(current["tracker"])  # already chosen: saving anything else leaves it
        config = validate(changes, current, usable)
        # Only what was changed: a tracker shown because the chosen one has no key now doesn't replace it for good.
        # With none chosen yet, the one shown is the choice.
        stored = {"tracker": config["tracker"], **_saved(conn), **{key: config[key] for key in changes}}
        set_setting_canonical(conn, SETTING_KEY, json.dumps(stored, ensure_ascii=False))
        conn.commit()
    return config


def _parse(value: Optional[str]) -> Optional[dt.datetime]:
    if not value:
        return None
    try:
        when = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        try:
            when = dt.datetime.fromisoformat(str(value)[:10])
        except ValueError:
            return None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


_NOT_OUT_YET = object()


def _movie_released(row: dict, now: dt.datetime):
    """When the movie could first be found: its earliest digital or physical release already past. None when Radarr
    sends neither (older syncs), so the wait counts from when it went missing; `_NOT_OUT_YET` when every date it sends
    is still to come (Radarr can say `released` from the cinema date alone)."""
    dates = [d for d in (_parse(row.get("digital_release")), _parse(row.get("physical_release"))) if d]
    past = [d for d in dates if d <= now]
    if dates and not past:
        return _NOT_OUT_YET
    return min(past) if past else None


def _wanted_since(row: dict, released: Optional[dt.datetime]) -> Optional[dt.datetime]:
    """From when it has been both wanted (missing in Radarr/Sonarr) and out: the later of the two. A row that was
    already missing when this app first read it (a new install, or a first sync) counts from when Radarr/Sonarr added
    it, not from that first read: the library sync stamps both `added_at` and `missing_since` with the same instant then.
    One that lost its file later counts from then."""
    missing = _parse(row.get("missing_since"))
    inserted = _parse(row.get("added_at"))
    arr_added = _parse(row.get("arr_added"))
    if arr_added and (missing is None or (inserted is not None and missing == inserted)):
        missing = arr_added
    missing = missing or inserted
    if missing is None:
        return released
    return max(missing, released) if released else missing


def _open_request(conn: sqlite3.Connection, tracker: Tracker, row: dict) -> Optional[dict]:
    """An open request of `tracker` for that movie or season (or the whole series, which covers the season). TMDb ids
    of movies and series overlap, so a request matched by its TMDb id counts only when its category is of the same
    kind; one without a category needs an IMDb or TVDB id in common."""
    ids = [(col, row.get(col)) for col in ("tmdb_id", "imdb_id", "tvdb_id") if row.get(col)]
    if not ids:
        return None
    where = " OR ".join(f"{col} = ?" for col, _ in ids)
    params: list[Any] = [tracker.id, *(str(v) for _, v in ids), *FILLED_STATUSES]
    # A request filled since the last full read keeps its row until the next one: it is not open any more.
    sql = (f"SELECT emu_id, title, url, category, tmdb_id, imdb_id, tvdb_id FROM request_items "
           f"WHERE tracker = ? AND ({where}) "
           f"AND LOWER(COALESCE(emu_status, '')) NOT IN ({','.join('?' * len(FILLED_STATUSES))})")
    if row["item_type"] == "season":
        sql += " AND COALESCE(req_scope, '') != 'episode' AND (req_season IS NULL OR req_season = ?)"
        params.append(row["season_number"])
    series_labels = emu.categorias_de_serie([tracker.uploadrr])
    movie_labels = emu.categorias_de_pelicula([tracker.uploadrr])
    wanted_series = row["item_type"] != "movie"
    for found in map(dict, conn.execute(sql, params)):
        category = found["category"]
        if category in series_labels or category in movie_labels:
            if (category in series_labels) == wanted_series:
                return found
        # No category, or one holding both movies and series (documentaries, a mixed anime one): only an IMDb or
        # TVDB id in common says it is the same work, since TMDb ids of movies and series overlap.
        elif any(row.get(col) and str(row[col]) == str(found[col] or "") for col in ("imdb_id", "tvdb_id")):
            return found
    return None


def create_url(tracker: Tracker, candidate: dict) -> str:
    """The tracker's request form, filled with what `/requests/create` takes from the URL (UNIT3D's
    RequestController::create): the rest (type, resolution, season, bounty) is typed there. Same parameters as the
    frontend's `urlCrearPeticion`, title encoded twice (the controller urldecodes it once more)."""
    is_movie = candidate["item_type"] == "movie"
    query: dict[str, Any] = {}
    category = emu.tabla_de_peticiones(tracker.uploadrr)["movie" if is_movie else "tv"]
    if category is not None:
        query["category_id"] = category
    query["title"] = urllib.parse.quote(candidate["name"], safe="")
    imdb = str(candidate.get("imdb_id") or "").lower().removeprefix("tt")
    if imdb.isdigit():
        query["imdb"] = imdb
    if candidate.get("tmdb_id"):
        query["tmdb_movie_id" if is_movie else "tmdb_tv_id"] = candidate["tmdb_id"]
    if not is_movie and candidate.get("tvdb_id"):
        query["tvdb"] = candidate["tvdb_id"]
    if candidate.get("mal_id"):
        query["mal"] = candidate["mal_id"]
    return f"{tracker.url}/requests/create?{urllib.parse.urlencode(query)}"


def options(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """The trackers a request can go to (`_usable`), and the chosen one while it is paused, with the types and
    resolutions their form offers."""
    result = []
    chosen = TRACKERS[read_config(conn)["tracker"]]
    for tracker in _usable(conn) + ([chosen] if _paused(conn, chosen.id) else []):
        table = emu.tabla_de_peticiones(tracker.uploadrr)
        result.append({"id": tracker.id, "name": tracker.nombre, "types": table["types"],
                       "resolutions": table["resolutions"], "series": table["tv"] is not None
                       and not tracker.movies_only})
    return result


_COLUMNS = ("id, item_type, title, year, poster_url, added_at, missing_since, season_number, parent_id, "
            "tmdb_id, imdb_id, tvdb_id, mal_id")


def _movies(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        f"""SELECT {_COLUMNS}, json_extract(raw_json, '$.added') AS arr_added,
                   json_extract(raw_json, '$.digitalRelease') AS digital_release,
                   json_extract(raw_json, '$.physicalRelease') AS physical_release
            FROM library_items
            WHERE item_type = 'movie' AND local_status = 'Faltante'
              AND json_valid(raw_json) AND json_extract(raw_json, '$.monitored') = 1
              AND json_extract(raw_json, '$.status') = 'released'""")]


def _seasons(conn: sqlite3.Connection, now_iso: str, ignore_specials: bool) -> list[dict]:
    """Seasons with no file whose monitored episodes have all aired, with the last air date: a season still airing
    is not requested. The series ids come from the series row (a season row has them too, from Sonarr)."""
    rows = conn.execute(
        f"""SELECT {", ".join("s." + c.strip() for c in _COLUMNS.split(","))}, agg.last_air,
                   (SELECT json_extract(p.raw_json, '$.added') FROM library_items p
                     WHERE p.id = s.parent_id AND json_valid(p.raw_json)) AS arr_added
            FROM library_items s
            JOIN (
                SELECT parent_id AS sid,
                       MAX(json_extract(raw_json, '$.episode.airDateUtc')) AS last_air,
                       SUM(CASE WHEN json_extract(raw_json, '$.episode.airDateUtc') IS NULL
                                  OR json_extract(raw_json, '$.episode.airDateUtc') > ?
                                  OR UPPER(COALESCE(json_extract(raw_json, '$.episode.title'), '')) = 'TBA'
                                THEN 1 ELSE 0 END) AS not_aired
                FROM library_items
                WHERE item_type = 'episode' AND json_valid(raw_json)
                  AND json_extract(raw_json, '$.episode.monitored') = 1
                GROUP BY parent_id
            ) agg ON agg.sid = s.id
            WHERE s.item_type = 'season' AND s.local_status = 'Faltante' AND agg.not_aired = 0
              -- An episode queued or downloading (any status but missing) means Sonarr already found something.
              AND NOT EXISTS (SELECT 1 FROM library_items e WHERE e.parent_id = s.id AND e.item_type = 'episode'
                              AND e.local_status != 'Faltante')
              -- An unmonitored series keeps its episodes' own flag: the series' says no (an older sync lacks it).
              AND NOT EXISTS (SELECT 1 FROM library_items p WHERE p.id = s.parent_id AND json_valid(p.raw_json)
                              AND json_extract(p.raw_json, '$.monitored') = 0)""",
        (now_iso,)).fetchall()
    return [dict(r) for r in rows if not (ignore_specials and r["season_number"] == 0)]


def find_candidates(conn: sqlite3.Connection, config: Optional[dict] = None, *,
                    now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """What the automatic requests would ask for now, and what each one is waiting on.

    `candidates` are due (wanted for at least `days`); `waiting` are the rest of the eligible ones, with the date
    they become due. `blocked` says why nothing can be decided yet (the tracker is paused or closed, or its catalog
    was never read)."""
    config = config or read_config(conn)
    now = now or dt.datetime.now(dt.timezone.utc)
    tracker = TRACKERS[config["tracker"]]
    result: dict[str, Any] = {"tracker": tracker.id, "tracker_name": tracker.nombre, "candidates": [],
                              "waiting": [], "blocked": None}
    if tracker.closed or _paused(conn, tracker.id):
        result["blocked"] = "closed" if tracker.closed else "paused"
        return result
    if catalogo_leido(conn, tracker) is None:
        result["blocked"] = "catalog_not_read"
        return result
    # Without one complete read of its open requests, a duplicate (and its bounty) can't be ruled out.
    if get_state(conn, _clave(SYNC_COMPLETA_KEY, tracker)) != "1":
        result["blocked"] = "requests_not_read"
        return result
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: list[dict] = []
    if config["movies"]:
        rows += _movies(conn)
    if config["seasons"] and not tracker.movies_only and emu.tabla_de_peticiones(tracker.uploadrr)["tv"] is not None:
        rows += _seasons(conn, now_iso, bool(leer_ajuste(conn, "series_ignore_specials")))
    due_after = dt.timedelta(days=config["days"])
    for row in rows:
        released = (_movie_released(row, now) if row["item_type"] == "movie"
                    else _parse(row.get("last_air")))
        if released is _NOT_OUT_YET:
            continue
        since = _wanted_since(row, released)
        if since is None:
            continue
        if catalogo_cubre(conn, row["id"], config["resolution"] or None, config["type"] or None, tracker,
                          o_mejor=True):
            continue
        if _open_request(conn, tracker, row):
            continue
        candidate = {
            "library_item_id": row["id"],
            "item_type": row["item_type"],
            "name": _rec_content_name(conn, row),
            "poster_url": row.get("poster_url"),
            "season_number": row.get("season_number"),
            "tmdb_id": row.get("tmdb_id"),
            "imdb_id": row.get("imdb_id"),
            "tvdb_id": row.get("tvdb_id"),
            "mal_id": row.get("mal_id"),
            "wanted_since": since.isoformat(),
            "days_waiting": max(0, (now - since).days),
            "due_at": (since + due_after).isoformat(),
        }
        candidate["create_url"] = create_url(tracker, candidate)
        (result["candidates"] if now - since >= due_after else result["waiting"]).append(candidate)
    result["candidates"].sort(key=lambda c: c["wanted_since"])
    result["waiting"].sort(key=lambda c: c["due_at"])
    return result
