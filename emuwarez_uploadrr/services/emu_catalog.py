"""eMuwarez catalog sync + comparison.

On-demand (button, 1/hour, no scheduled task): download the whole eMuwarez
torrent catalog, index it, and for every movie/season in the local library work
out whether it's already on eMuwarez and, if so, what your copy would *add*
(resolution / source / a more efficient codec / Spanish audio it lacks).

Each run also downloads the catalog of every other tracker with a key (N.O.B.S, Milnueve), one after another, into
the same table under its `tracker`: the library columns (`emu_in_catalog`, `emu_aportes`) stay eMuwarez's, and
"is it already on X" is read from the table by tracker (filas_del_catalogo, get_item_comparison).

eMuwarez has no language field, so "has Spanish" is parsed from the torrent name
(same nomenclature the tracker uses). What your copy adds (`emu_aportes`) comes from
conclusion_duplicados, the same rule as the detail card — see _aportes.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import sqlite3
import threading
from functools import cached_property
from typing import Optional

from ..database import get_state, set_state, get_json_state, set_json_state
from ..i18n import t
from .settings import leer_ajuste
from ..integrations import emu
from ..integrations.base import IntegrationError, texto_de_error
from .tasks import start_task, finish_task
from .upload_states import ACTIVE_JOB_STATUSES
from .events import EVENT_SYNC_STARTED, EVENT_SYNC_FINISHED, publish
from .trackers import EMU, EMU_RULES, SPANISH_RULES, TRACKERS, Tracker, no_key_reason, pause_reason, tiene_clave
from .settings import ajuste_de_tracker
from .compatibility import compare_resolution, compare_source
from .emu_format import format_hdr, has_castellano

logger = logging.getLogger("emuwarez.emu")

SYNC_STATE_KEY = "last_emu_catalog_sync_utc"
# Written only when a sync genuinely finishes (unlike SYNC_STATE_KEY, which is
# stamped at the START of a sync — before anything is downloaded — so a page
# refresh can't relaunch a stalled one). get_item_comparison() must check THIS
# key, not SYNC_STATE_KEY: otherwise a sync that started but got stuck/crashed
# before finishing still reads as "synced", and every item confidently shows
# "no está en eMuwarez" against a catalog table that's actually still empty.
SYNC_COMPLETED_STATE_KEY = "last_emu_catalog_completed_utc"
# Highest torrent id stored, so the next sync only fetches newer torrents
# (incremental). Empty/unset → the catalog has never been fully downloaded, so
# the next sync is a full pass.
MAX_ID_STATE_KEY = "last_emu_catalog_max_id"
# Torrent count of the last full download, used only to estimate the progress
# bar's total on a (rare) subsequent full sync.
COUNT_STATE_KEY = "last_emu_catalog_torrents"
# Timestamp of the last FULL download, throttled apart from the incremental one.
FULL_SYNC_STATE_KEY = "last_emu_catalog_full_utc"
# Last {movies, seasons, episodes} "contenido único" counts we notified about —
# so a resync that doesn't change anything doesn't re-notify (see
# _notify_if_unique_content_changed below).
UNIQUE_CONTENT_COUNTS_STATE_KEY = "notify.content_unique_last_counts"
# Pages a «only new» walk reads past the first known torrent, for uploads a moderator approved after a newer one was
# read (they sit below the known id). Up to 200 known torrents read again: two calls.
INCREMENTAL_EXTRA_PAGES = 2
# Pages a catalog walk may read (100 torrents each). The API only says how many there are at the end, so a bigger
# catalog is read up to here and then dropped: some trackers have well over 50,000 torrents.
CATALOG_MAX_PAGES = 3000
MIN_SYNC_SECONDS = 3600        # incremental: 1/hour
MIN_FULL_SYNC_SECONDS = 86400  # full re-download: 1/day
# Una descarga completa que trae menos que esto de lo que se esperaba no sustituye al catálogo guardado.
MIN_CATALOG_VS_TOTAL = 0.98     # contra el meta.total de eMuwarez, si lo manda
MIN_CATALOG_VS_PREVIOUS = 0.90  # contra lo que había, si no


def _clave(base: str, tracker: Tracker) -> str:
    """La clave de estado del catálogo de `tracker`: la de siempre para eMuwarez, con su id detrás para los demás."""
    return base if tracker is EMU else f"{base}.{tracker.id}"

# --- Parsing -----------------------------------------------------------------

_CODEC_TIER = {"AV1": 3, "HEVC": 2, "X265": 2, "H265": 2, "AVC": 1, "H264": 1, "X264": 1, "VP9": 1}
_CODEC_LABEL = {"AV1": "AV1", "HEVC": "H.265", "X265": "H.265", "H265": "H.265",
                "AVC": "H.264", "H264": "H.264", "X264": "H.264", "VP9": "VP9"}
_CODEC_RE = re.compile(r"\b(AV1|x265|H\.?265|HEVC|x264|H\.?264|AVC|VP9)\b", re.I)

_ES_TOKENS = {"ESP", "CAST", "CASTELLANO", "ESPANOL", "LATINO", "LAT", "DUAL", "MULTI"}
_ORIG_TOKENS = {"ING", "ENG", "JAP", "JPN", "COR", "KOR", "ITA", "FRA", "ALE", "GER", "RUS", "POR", "VO", "VOSE", "VOST", "VOSTFR"}
_SEASON_RE = re.compile(r"\bS(\d{1,3})(?:E\d{1,4})?\b", re.I)
_SEASON_RANGE_RE = re.compile(r"\bS(\d{1,3})\s*-\s*S?(\d{1,3})\b", re.I)
_SEASON_WORD_RE = re.compile(r"\b(?:temporadas?|seasons?)\s+(\d{1,3})(?:\s*-\s*(\d{1,3}))?\b", re.I)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def _norm_codec(name: str) -> Optional[str]:
    m = _CODEC_RE.search(name or "")
    if not m:
        return None
    key = m.group(1).upper().replace(".", "")
    return _CODEC_LABEL.get(key)


def _codec_tier(codec: Optional[str]) -> int:
    if not codec:
        return 0
    return _CODEC_TIER.get(codec.upper().replace(".", ""), 0)


def _has_spanish(name: str) -> Optional[int]:
    """1 = Spanish audio, 0 = explicitly non-Spanish, None = unknown."""
    tokens = set(re.findall(r"[A-Za-z0-9+]+", (name or "").upper()))
    if tokens & _ES_TOKENS:
        return 1
    if tokens & _ORIG_TOKENS:
        return 0
    return None


def _season_range(first: int, last: int) -> list[int]:
    return list(range(first, last + 1)) if first <= last and last - first < 100 else [first]


def _seasons_in(text: str) -> list[int]:
    m = _SEASON_RANGE_RE.search(text)
    if m:
        return _season_range(int(m.group(1)), int(m.group(2)))
    tokens = _SEASON_RE.findall(text)
    if tokens:
        return [int(tokens[-1])]  # el último: «The S1 Files S02» es la 2
    m = _SEASON_WORD_RE.search(text)
    if m:
        return _season_range(int(m.group(1)), int(m.group(2) or m.group(1)))
    return []


def _parse_seasons(name: str) -> list[int]:
    """Las temporadas que trae un torrent: S02, S01-S03, S01-03, «Temporada 2». Lo que va antes del año es el título."""
    name = name or ""
    year = _YEAR_RE.search(name)
    return (_seasons_in(name[year.end():]) if year else []) or _seasons_in(name)


def _row_seasons(row: dict, unica: Optional[int] = None) -> list[int]:
    """Las temporadas de una fila del catálogo: se leen del nombre, y lo guardado (la primera) es el respaldo. En la
    nomenclatura de eMuwarez un pack sin temporada es la serie entera: trae `unica`, la temporada de una serie que solo
    tiene una (en los otros trackers puede ser un arco, unos extras o una parte)."""
    seasons = _parse_seasons(row["name"]) or ([row["season_number"]] if row["season_number"] is not None else [])
    if (seasons or unica is None or row["tracker"] != EMU.id or not _es_pack(row["name"])
            or emu._ESPECIALES.search(row["name"] or "")):
        return seasons
    return [unica]


def _temporada_unica(conn: sqlite3.Connection, series_id: Optional[int]) -> Optional[int]:
    """La temporada de una serie de la biblioteca que solo tiene una, sin contar los especiales; None si no. Una serie de
    carpeta solo tiene filas de las temporadas con ficheros: allí cuentan las de TMDb (`raw_json.temporadas`)."""
    serie = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (series_id,)).fetchone()
    raw = _safe_json(serie["raw_json"]) if serie else []
    tmdb = raw.get("temporadas") if isinstance(raw, dict) else None
    ns = ([int(n) for n in tmdb] if isinstance(tmdb, dict) else
          [n for (n,) in conn.execute("SELECT season_number FROM library_items WHERE parent_id = ? "
                                      "AND item_type = 'season'", (series_id,))])
    ns = [n for n in ns if n and n > 0]
    return ns[0] if len(ns) == 1 else None


# Each tracker's series categories, from its id table (Milnueve's «Anime en Catalan» takes both, so it is not one).
# Per tracker: one tracker's label can name another kind elsewhere (InfinityHD's «Anime» is series only, Lat-Team's
# takes films too).
_CATEGORIAS_SERIE = {t.id: emu.categorias_de_serie([t.uploadrr]) for t in TRACKERS.values()}


def _is_series(row: dict) -> bool:
    series = _CATEGORIAS_SERIE.get(row.get("tracker") or EMU.id, frozenset())
    return row["category"] in series or bool(_row_seasons(row))


# --- Throttle ----------------------------------------------------------------

def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_iso(v: Optional[str]) -> Optional[dt.datetime]:
    if not v:
        return None
    try:
        return dt.datetime.fromisoformat(v)
    except ValueError:
        return None


def seconds_until_next_sync(conn: sqlite3.Connection, mode: str = "incremental") -> int:
    """Seconds left on the throttle for a given mode. Incremental is gated by the
    last sync of any kind (1/hour); full by the last full sync (1/day)."""
    if mode == "full":
        last = _parse_iso(get_state(conn, FULL_SYNC_STATE_KEY))
        interval = MIN_FULL_SYNC_SECONDS
    else:
        last = _parse_iso(get_state(conn, SYNC_STATE_KEY))
        interval = MIN_SYNC_SECONDS
    if not last:
        return 0
    return max(0, int(interval - (_utcnow() - last).total_seconds()))


def get_sync_status(conn: sqlite3.Connection) -> dict:
    last = get_state(conn, SYNC_STATE_KEY)
    last_full = get_state(conn, FULL_SYNC_STATE_KEY)
    wait = seconds_until_next_sync(conn, "incremental")
    wait_full = seconds_until_next_sync(conn, "full")
    return {
        "last_sync_at": last, "can_sync": wait <= 0, "wait_seconds": wait,
        "min_interval_seconds": MIN_SYNC_SECONDS,
        # Per-mode throttles for the two-button sync card.
        "incremental_can_sync": wait <= 0, "incremental_wait_seconds": wait,
        "full_can_sync": wait_full <= 0, "full_wait_seconds": wait_full,
        "last_full_sync_at": last_full,
    }


# --- Catalog storage ---------------------------------------------------------

def _index_catalog(torrents: list[dict]) -> list[dict]:
    """Flatten raw torrent objects into catalog rows. A row that is already flat (the walk compacts each page as it
    arrives) stays as it is."""
    rows: list[dict] = []
    for torrent in torrents:
        if "torrent_id" in torrent:
            rows.append(torrent)
            continue
        a = torrent.get("attributes", {})
        name = a.get("name") or ""
        rows.append({
            "torrent_id": str(torrent.get("id") or ""),
            "category": a.get("category"),
            "tmdb_id": str(a["tmdb_id"]) if a.get("tmdb_id") else None,
            "tvdb_id": str(a["tvdb_id"]) if a.get("tvdb_id") else None,
            "season_number": min(_parse_seasons(name), default=None),
            "resolution": a.get("resolution"),
            "source": a.get("type"),
            "codec": _norm_codec(name),
            "has_spanish": _has_spanish(name),
            "size": a.get("size"),
            "name": name,
        })
    return rows


_INSERT_CATALOG_SQL = (
    "INSERT INTO emu_catalog (tracker, torrent_id, category, tmdb_id, tvdb_id, season_number, "
    "resolution, source, codec, has_spanish, size, name) VALUES "
    "(:tracker, :torrent_id, :category, :tmdb_id, :tvdb_id, :season_number, :resolution, :source, "
    ":codec, :has_spanish, :size, :name)"
)


def _sin_repetidos(rows: list[dict], tracker: Tracker = EMU) -> list[dict]:
    """Una fila por torrent: si el tracker recibe una subida mientras se pagina, la lista se desplaza y el último
    torrent de una página vuelve a salir en la siguiente (contaba dos veces en los aportes). Cada fila sale ya con su
    tracker."""
    return [{**r, "tracker": tracker.id} for r in {r["torrent_id"]: r for r in rows}.values()]


# Held while a tracker's catalog is written, and taken before any write of that connection. The intake folder holds it
# from its last read of the catalog until the upload is queued, so a catalog read landing in between waits for it.
CATALOG_WRITES = threading.RLock()


def _store_catalog(conn: sqlite3.Connection, rows: list[dict], tracker: Tracker = EMU) -> None:
    """Full replace — used on the first (complete) download."""
    with CATALOG_WRITES:
        conn.execute("DELETE FROM emu_catalog WHERE tracker = ?", (tracker.id,))
        conn.executemany(_INSERT_CATALOG_SQL, _sin_repetidos(rows, tracker))
        conn.commit()


def _append_catalog(conn: sqlite3.Connection, rows: list[dict], tracker: Tracker = EMU) -> None:
    """Incremental — add newly-uploaded torrents without dropping the rest. Los que ya estaban (una lectura anterior
    que se cortó antes de apuntar hasta dónde llegó) se sustituyen."""
    rows = _sin_repetidos(rows, tracker)
    if rows:
        with CATALOG_WRITES:
            conn.executemany("DELETE FROM emu_catalog WHERE tracker = ? AND torrent_id = ?",
                             [(tracker.id, r["torrent_id"]) for r in rows])
            conn.executemany(_INSERT_CATALOG_SQL, rows)
            conn.commit()


def _check_catalog_complete(rows: list[dict], total: Optional[int], previous: int) -> None:
    """Sustituir el catálogo con una descarga cortada a mitad (una página vacía o corta con un 200) lo dejaría
    sin torrents y daría por únicos los que ya están en eMuwarez: sin cambiar nada, se avisa del fallo."""
    got = len({r["torrent_id"] for r in rows})
    expected, minimum = (total, MIN_CATALOG_VS_TOTAL) if total else (previous, MIN_CATALOG_VS_PREVIOUS)
    if expected and got < expected * minimum:
        raise IntegrationError(t("La descarga del catálogo está incompleta ({got} de unos {expected} torrents); se "
                                 "conserva el anterior", got=got, expected=expected))


def _row_id(row: dict) -> int:
    try:
        return int(row.get("torrent_id") or 0)
    except (TypeError, ValueError):
        return 0


def _not_in_catalog(conn: sqlite3.Connection, rows: list[dict], tracker: Tracker) -> int:
    """How many of `rows` (a few hundred at most: an incremental read) `tracker`'s stored catalog doesn't have."""
    ids = {str(r.get("torrent_id") or "") for r in rows} - {""}
    stored: set[str] = set()
    pending = sorted(ids)
    for i in range(0, len(pending), 500):
        batch = pending[i:i + 500]
        stored.update(r[0] for r in conn.execute(
            f"SELECT torrent_id FROM emu_catalog WHERE tracker = ? AND torrent_id IN ({','.join('?' * len(batch))})",
            (tracker.id, *batch)))
    return len(ids - stored)


def _known_max_id(conn: sqlite3.Connection, tracker: Tracker) -> int:
    """The highest torrent id a finished read of `tracker` stored; 0 when it was never read whole.

    A catalog stored before that bookkeeping existed gives its own highest id, so it isn't walked whole again."""
    try:
        known = int(get_state(conn, _clave(MAX_ID_STATE_KEY, tracker)) or 0)
    except (TypeError, ValueError):
        known = 0
    if known:
        return known
    row = conn.execute("SELECT MAX(CAST(torrent_id AS INTEGER)) FROM emu_catalog WHERE tracker = ?",
                       (tracker.id,)).fetchone()
    return int(row[0] or 0)


def _max_torrent_id(rows: list[dict]) -> int:
    return max((_row_id(r) for r in rows), default=0)


# --- Comparison --------------------------------------------------------------

def _fmt_size(n: Optional[int]) -> str:
    if not n:
        return ""
    gb = n / 1e9
    return f"{gb:.1f} GB" if gb >= 1 else f"{n / 1e6:.0f} MB"


# Real-quality ranking. An "aporte" only counts when your copy *improves* on
# the best eMuwarez has — a lower resolution or a worse source is not a
# contribution, even if it's a combo the tracker technically lacks. Ranks are
# case-insensitive and span BOTH vocabularies: Radarr/Sonarr's source labels
# (BluRay, BDRemux, WEBRip…) and eMuwarez's UNIT3D `type` values (Encode = a
# BluRay re-encode ≈ local "BluRay"; Remux ≈ "BDRemux"; Full Disc = untouched
# disc; WEBRIP is uppercase there; SD is low).
_RES_RANK = {"4320p": 8, "2160p": 7, "1080p": 6, "1080i": 5, "720p": 4, "576p": 3, "540p": 2, "480p": 1}
_SRC_RANK = {
    "full disc": 7, "bdremux": 6, "remux": 6, "bluray": 5, "encode": 5,
    "web-dl": 4, "webdl": 4, "webrip": 3, "hdtv": 2, "dvd": 1, "sd": 1,
}


def _res_rank(v: Optional[str]) -> int:
    return _RES_RANK.get((v or "").strip(), 0)


def _src_rank(v: Optional[str]) -> int:
    return _SRC_RANK.get((v or "").strip().lower(), 0)


# Source tokens as they appear in release names — used to recover the true
# source when eMuwarez's `type` field is mislabeled (e.g. a BluRay encode
# tagged "WEBRIP"). Order doesn't matter; we take the best-ranked hit.
_NAME_SRC_RE = re.compile(
    r"\b(BDRemux|BD-Remux|Remux|Full[\s.]?Disc|BluRay|Blu-Ray|BDRip|BRRip|WEB[\s.-]?DL|WEBRip|WEB|HDTV|DVDRip|DVD)\b",
    re.I,
)
_NAME_SRC_NORM = {"bd-remux": "bdremux", "blu-ray": "bluray", "bdrip": "bluray", "brrip": "bluray",
                  "web": "web-dl", "web.dl": "web-dl", "webdl": "web-dl", "dvdrip": "dvd", "full disc": "full disc"}


def _name_src_rank(name: Optional[str]) -> int:
    """Best source rank among the source tokens found in a release name."""
    best = 0
    for tok in _NAME_SRC_RE.findall(name or ""):
        key = re.sub(r"[\s.]+", " ", tok).strip().lower()
        key = _NAME_SRC_NORM.get(key, key)
        best = max(best, _src_rank(key))
    return best


def _match_src_rank(m: dict) -> int:
    """Effective source rank of an eMuwarez torrent: the better of its `type`
    field and whatever the release name reveals (names beat mislabeled types)."""
    return max(_src_rank(m.get("source")), _name_src_rank(m.get("name")))


# Las palabras de HDR y Dolby Vision de un nombre (las de Uploadrr y HLG), también pegadas («HDR10+DV», «2160pDV»).
_HDR_RE = re.compile(r"(?<![a-z0-9])(?:\d{3,4}[pi])?(hdr10\+|hdr10plus|hdr10|hdr|pq10|hlg|dv|dovi)(?=[^a-z0-9]|$)", re.I)


def _hdr_del_nombre(name: Optional[str]) -> set[str]:
    """{"DV", "HDR"}, uno de los dos o nada (SDR): lo que dice el nombre de un torrent."""
    return {"DV" if p.lower() in ("dv", "dovi") else "HDR" for p in _HDR_RE.findall(name or "")}


def _hdr_de_temporada(eps: list[dict]) -> Optional[str]:
    """El HDR de la mayoría de los capítulos (format_hdr), SDR incluido: uno en HDR no hace HDR el pack, y un empate
    cuenta como SDR."""
    hdrs = [format_hdr(e["dynamic_range"]) or "" for e in eps]
    cuantos = {h: hdrs.count(h) for h in hdrs}
    mas = [h for h, n in cuantos.items() if n == max(cuantos.values(), default=0)]
    return mas[0] or None if len(mas) == 1 else None


def _aporta_audio(mine: dict, row: dict) -> bool:
    """Tienes audio en castellano y ese torrent dice expresamente que no (desconocido no cuenta)."""
    return bool(mine.get("has_es")) and row["has_spanish"] == 0


# Lo que acaba un nombre de eMuwarez tras el último guion es el grupo de release («Peli (2020) 1080p WEB-DL x265-Ryodan»);
# «DL» de un WEB-DL sin grupo no lo es.
_GRUPO_FINAL_RE = re.compile(r"-([A-Za-z0-9][A-Za-z0-9_.]{0,24})\s*$")
_NO_ES_GRUPO = frozenset({"dl", "rip", "ray", "disc", "remux"})  # «WEB-DL», «WEB-Rip», «Blu-Ray»…


def grupo_del_nombre(name: Optional[str]) -> Optional[str]:
    """El grupo de release que cierra el nombre de un torrent (tras el último guion), o None si no lo lleva."""
    m = _GRUPO_FINAL_RE.search(name or "")
    if not m or m.group(1).lower() in _NO_ES_GRUPO:
        return None
    return m.group(1)


def _decide(mine: dict, match: dict) -> tuple[Optional[str], Optional[str]]:
    """Tu copia frente a un torrent del catálogo: "mejor", "igual" o "peor", y la dimensión que lo decide. Resolución,
    luego source, luego HDR, luego códec; solo cuenta lo que se sabe de los dos lados (None si no hay nada que comparar).
    Un nombre sin source o sin códec, obligatorios en la nomenclatura de los trackers privados, pierde frente a tu copia
    si ella lo dice. Una versión HDR o Dolby Vision mejora la SDR; la SDR frente a una HDR, o un HDR distinto (DV frente
    a HDR10), queda sin veredicto: se revisa a mano."""
    pares = (("resolucion", _res_rank(mine.get("resolution")), _res_rank(match.get("resolution")), False),
             ("source", _src_rank(mine.get("source")), _match_src_rank(match), not match.get("source")),
             ("codec", _codec_tier(mine.get("codec")), _codec_tier(match.get("codec")), not match.get("codec")))
    comparado = False
    for dim, mio, suyo, falta in pares:
        if dim == "codec":
            hdr_mio, hdr_suyo = set((mine.get("hdr") or "").split()), _hdr_del_nombre(match.get("name"))
            if hdr_mio != hdr_suyo:
                # Solo mejora frente a la SDR, y sabiendo que lo demás es igual.
                return ("mejor", "hdr") if comparado and not hdr_suyo else (None, None)
        if mio and not suyo and falta:
            return "mejor", dim
        if mio and suyo:
            if mio != suyo:
                return ("mejor" if mio > suyo else "peor"), dim
            comparado = True
    return ("igual" if comparado else None), None


def _other_resolution(mine: dict, row: dict) -> Optional[str]:
    """"mayor" or "menor" when your copy has another resolution than that torrent (both known), None when it is the
    same or unknown. Another resolution doesn't compete with what is there: trackers look for duplicates per
    resolution. "menor-hd": yours below 1080 against a 1080 one (what a tracker with `prefers_1080` still compares:
    «720p only without a 1080p»; a 2160p alone doesn't count). 1080i and 1080p are the same resolution here (both 1080 lines): the quality comparison still ranks them."""
    mia, suya = _res_altura(mine.get("resolution")), _res_altura(row.get("resolution"))
    if not mia or not suya or mia == suya:
        return None
    if mia > suya:
        return "mayor"
    return "menor-hd" if mia < _RES_RANK["1080p"] == suya else "menor"


def _res_altura(v: Optional[str]) -> int:
    """The resolution's rank with 1080i counted as 1080p: what decides whether two torrents are the same resolution."""
    rank = _res_rank(v)
    return _RES_RANK["1080p"] if rank == _RES_RANK["1080i"] else rank


def _comparados(mine: dict, rows: list[dict], itype: str) -> list[dict]:
    """Tu copia frente a cada torrent del catálogo: lo que lee conclusion_duplicados."""
    return [{"name": r["name"], "resolution": r["resolution"], "source": r["source"],
             "codec": r["codec"], "has_spanish": r["has_spanish"], "size": r["size"],
             "release_group": grupo_del_nombre(r["name"]),
             "aporta_audio": _aporta_audio(mine, r),
             "otra_resolucion": _other_resolution(mine, r),
             # A season or an episode: some trackers want the 1080p of a series when there is one (N.O.B.S).
             "serie": itype in ("season", "episode"),
             # El pack de la temporada de un capítulo: ya lo tiene.
             "pack": itype == "episode" and _es_pack(r["name"]),
             # A loose episode next to your season: the pack isn't there, and there is nothing to compare it with.
             "suelto": itype == "season" and _parse_episode_number(r["name"]) is not None,
             # Un capítulo suelto no es el pack de la temporada: no se le compara.
             "veredicto": None if itype == "season" and _parse_episode_number(r["name"]) is not None
             else _decide(mine, r)[0]}
            for r in rows]


def _solo_capitulos(rows: list[dict], eps: list[dict]) -> tuple[bool, bool]:
    """Si de una temporada el catálogo solo tiene capítulos sueltos, y si tienes todos esos capítulos."""
    sueltos = {_parse_episode_number(r["name"]) for r in rows}
    tuyos = {e["episode_number"] for e in eps if e["local_status"] in ("Disponible", "Subido", "Subiendo")}
    return bool(sueltos) and None not in sueltos, bool(sueltos - {None}) and sueltos - {None} <= tuyos


def _aportes(mine: dict, matches: list[dict], eps: Optional[list[dict]] = None, tracker: Tracker = EMU) -> list[dict]:
    """What your copy improves ({dim, detail}), only when conclusion_duplicados says it is a trump or that there are
    only other resolutions, by `tracker`'s rules (eMuwarez's for the stored `emu_aportes`). `eps`: a season's episodes."""
    if eps is not None:
        solo, todos = _solo_capitulos(matches, eps)
        if solo:
            # Sin pack en el catálogo, la ficha dice «Aportas» si tienes todos sus capítulos.
            return [{"dim": "pack", "detail": t("Pack de temporada")}] if todos else []
    conclusion = conclusion_duplicados(matches, tracker)
    if conclusion and conclusion["nivel"] == "otra-resolucion":
        # Only other resolutions there: a higher one is one the tracker lacks, and so is Spanish audio none of them has.
        return ([{"dim": "resolucion", "detail": mine["resolution"]}] if conclusion["clase"] == "mejor" else []) + \
            ([{"dim": "idioma", "detail": "ESP"}] if all(m["aporta_audio"] for m in matches) else [])
    if not conclusion or conclusion["nivel"] != "trump":
        return []
    matches = [m for m in matches if not _coexists(m, tracker)]
    veredictos = [m["veredicto"] for m in matches]
    aportes: list[dict] = []
    if "mejor" in veredictos and "igual" not in veredictos and "peor" not in veredictos:
        # La dimensión frente al torrent más parecido: la última en decidir.
        decididos = [(_decide(mine, m)[1], m) for m in matches if m["veredicto"] == "mejor"]
        dim = max((d for d, _ in decididos), key=("resolucion", "source", "hdr", "codec").index)
        detail = mine[{"resolucion": "resolution", "source": "source", "hdr": "hdr", "codec": "codec"}[dim]]
        sizes = [m["size"] for d, m in decididos if d == "codec" and m["size"]]
        if dim == "codec" and sizes and mine.get("size") and min(sizes) > mine["size"]:
            detail += f" (−{_fmt_size(min(sizes) - mine['size'])})"
        aportes.append({"dim": dim, "detail": detail})
    if all(m["aporta_audio"] for m in matches):
        aportes.append({"dim": "idioma", "detail": "ESP"})
    return aportes


def _temporada_en_castellano(eps: list[dict]) -> bool:
    """Si el pack va en castellano: todos los capítulos con fichero, no uno solo."""
    con_fichero = [e for e in eps if e["size_bytes"]]
    return bool(con_fichero) and all(_audio_en_castellano(e["audio_languages"]) for e in con_fichero)


def _audio_en_castellano(langs: Optional[str]) -> bool:
    """El audio de la biblioteca, con la misma regla que la columna Español."""
    return has_castellano(langs) == 1


def _episode_lang_has_es(langs: Optional[str]) -> bool:
    """El resumen de audio del nombre (ESP-ENG, DUAL, MULTI…)."""
    if not langs:
        return False
    up = langs.upper()
    return any(tok in up for tok in ("ESP", "ES ", "SPA", "CAST", "DUAL", "MULTI", "LATINO"))


def recompute_emu_catalog_status(conn: sqlite3.Connection) -> int:
    """Re-run the (purely local, no network) eMuwarez comparison against
    whatever catalog snapshot is already stored — safe to call after a plain
    Radarr/Sonarr library sync so newly-added/changed items get emu_in_catalog
    computed right away, instead of staying NULL (and so invisible to
    Recomendaciones' Group 2/3, which require it resolved to exactly 0) until
    someone happens to also run a full eMuwarez catalog sync.

    No-ops (returns 0) if eMuwarez has never actually finished a catalog sync
    — same SYNC_COMPLETED_STATE_KEY guard get_item_comparison() uses — so a
    fresh install with no eMu API key yet doesn't get every single item
    confidently marked "not on eMuwarez" against an empty catalog table."""
    if not get_state(conn, SYNC_COMPLETED_STATE_KEY):
        return 0
    return _compute_and_store_item_status(conn)


def _compute_and_store_item_status(conn: sqlite3.Connection) -> int:
    """Compute emu_in_catalog/emu_aportes for every movie, season and series."""
    # Load the catalog into in-memory indexes.
    cat = [dict(r) for r in conn.execute("SELECT * FROM emu_catalog WHERE tracker = ?", (EMU.id,)).fetchall()]
    # TMDb numera aparte películas y series: un mismo id no es el mismo contenido. Las series se indexan por su
    # tvdb y por su tmdb (hay torrents con uno solo), y una temporada de un pack S01-S03 está en las tres.
    movies: dict[str, list] = {}
    seasons_idx: dict[tuple, list] = {}
    for c in cat:
        if _is_series(c):
            # None: sin temporada en el nombre, se decide con la temporada única de la serie (season_rows).
            for n in _row_seasons(c) or [None]:
                for kind in ("tvdb", "tmdb"):
                    if c[f"{kind}_id"]:
                        seasons_idx.setdefault((kind, c[f"{kind}_id"], n), []).append(c)
        elif c["tmdb_id"]:
            movies.setdefault(c["tmdb_id"], []).append(c)

    def season_rows(tvdb, tmdb, n, unica) -> list[dict]:
        found: dict[int, dict] = {}
        for kind, ident in (("tvdb", tvdb), ("tmdb", tmdb)):
            if ident:
                sin_temporada = [c for c in seasons_idx.get((kind, str(ident), None), [])
                                 if n == unica and n in _row_seasons(c, unica)]
                for c in seasons_idx.get((kind, str(ident), n), []) + sin_temporada:
                    found[c["id"]] = c
        return list(found.values())

    # Honor the same "Ignorar especiales" setting the Estado/Nomenclatura
    # rollups use, so the three series statuses stay consistent. Default True
    # (only an explicit "false" counts specials).
    ignore_specials = leer_ajuste(conn, "series_ignore_specials")

    updated = 0

    def save(item_id: int, in_cat: Optional[int], aportes: list[dict]) -> None:
        nonlocal updated
        conn.execute(
            "UPDATE library_items SET emu_in_catalog = ?, emu_aportes = ? WHERE id = ?",
            (in_cat, json.dumps(aportes, ensure_ascii=False), item_id),
        )
        updated += 1

    # Movies
    for m in conn.execute("SELECT id, tmdb_id, resolution, source, video_codec, dynamic_range, audio_languages, "
                          "size_bytes FROM library_items WHERE item_type = 'movie'").fetchall():
        m = dict(m)
        matches = movies.get(str(m["tmdb_id"]), []) if m["tmdb_id"] else []
        if not matches:
            save(m["id"], 0, [])
            continue
        mine = {"resolution": m["resolution"], "source": m["source"],
                "codec": _norm_codec(m["video_codec"] or "") or m["video_codec"], "hdr": format_hdr(m["dynamic_range"]),
                "has_es": _audio_en_castellano(m["audio_languages"]), "size": m["size_bytes"]}
        save(m["id"], 1, _aportes(mine, _comparados(mine, matches, "movie")))

    # Seasons (aggregate their episodes) — series' tvdb_id + id come from the join.
    seasons = conn.execute(
        "SELECT se.id AS id, se.season_number AS season_number, "
        "sr.id AS series_id, sr.tvdb_id AS tvdb_id, sr.tmdb_id AS tmdb_id "
        "FROM library_items se JOIN library_items sr ON se.parent_id = sr.id "
        "WHERE se.item_type = 'season'"
    ).fetchall()
    unicas = {sid: _temporada_unica(conn, sid) for sid in {s["series_id"] for s in seasons}}
    # For the series rollup we count real seasons on/off eMuwarez. Specials
    # (season 0/None) are excluded from the count — the tracker rarely carries
    # them, so counting them would flag almost every complete series as partial
    # (the special still gets its own "No" badge when you expand the series).
    series_total: dict[int, int] = {}
    series_in_count: dict[int, int] = {}
    series_aportes: dict[int, list] = {}
    for s in seasons:
        s = dict(s)
        eps = [dict(e) for e in conn.execute(
            "SELECT resolution, source, video_codec, dynamic_range, audio_languages, size_bytes, episode_number, "
            "local_status FROM library_items WHERE parent_id = ? AND item_type = 'episode'", (s["id"],)
        ).fetchall()]
        matches = (season_rows(s["tvdb_id"], s["tmdb_id"], s["season_number"], unicas.get(s["series_id"]))
                   if s["season_number"] is not None else [])
        mine = {
            "resolution": _mode([e["resolution"] for e in eps]),
            "source": _mode([e["source"] for e in eps]),
            "codec": _best_codec([e["video_codec"] for e in eps]),
            "hdr": _hdr_de_temporada(eps),
            "has_es": _temporada_en_castellano(eps),
            "size": sum(e["size_bytes"] or 0 for e in eps) or None,
        }
        aportes = _aportes(mine, _comparados(mine, matches, "season"), eps)
        save(s["id"], 1 if matches else 0, aportes)
        # Accumulate into the parent series' rollup. A numberless season is
        # never counted; season 0 (specials) counts unless "Ignorar especiales".
        pid = s["series_id"]
        sn = s["season_number"]
        counts = sn is not None and not (ignore_specials and sn == 0)
        if counts:
            series_total[pid] = series_total.get(pid, 0) + 1
            series_in_count[pid] = series_in_count.get(pid, 0) + (1 if matches else 0)
        for a in aportes:
            series_aportes.setdefault(pid, [])
            if a["detail"] not in [x["detail"] for x in series_aportes[pid]]:
                series_aportes[pid].append(a)

    # Episodes — each matched to its own eMuwarez torrent (parsed SxxExx), so a
    # series that only exists as loose episodes still shows "Sí" per capítulo.
    for e in conn.execute(
        "SELECT e.id AS id, e.season_number AS season_number, e.episode_number AS episode_number, "
        "e.resolution AS resolution, e.source AS source, e.video_codec AS video_codec, e.dynamic_range AS dynamic_range, "
        "e.audio_languages AS audio_languages, e.size_bytes AS size_bytes, sr.tvdb_id AS tvdb_id, "
        "sr.tmdb_id AS tmdb_id, sr.id AS series_id "
        "FROM library_items e JOIN library_items se ON e.parent_id = se.id "
        "JOIN library_items sr ON se.parent_id = sr.id "
        "WHERE e.item_type = 'episode'"
    ).fetchall():
        e = dict(e)
        matches = []
        if e["season_number"] is not None and e["episode_number"] is not None:
            # The catalog has no episode_number column — parse it from the name (e.g. "…S01E08…") so each
            # episode can be matched to its torrent, and to the season pack that holds it.
            unica = unicas.get(e["series_id"])
            matches = [c for c in season_rows(e["tvdb_id"], e["tmdb_id"], e["season_number"], unica)
                       if _parse_episode_number(c["name"] or "") == e["episode_number"] or _es_pack(c["name"])]
        if not matches:
            save(e["id"], 0, [])
            continue
        mine = {"resolution": e["resolution"], "source": e["source"],
                "codec": _norm_codec(e["video_codec"] or "") or e["video_codec"], "hdr": format_hdr(e["dynamic_range"]),
                "has_es": _audio_en_castellano(e["audio_languages"]), "size": e["size_bytes"]}
        save(e["id"], 1, _aportes(mine, _comparados(mine, matches, "episode")))

    # Series rollup: 0 = no seasons on eMuwarez, 1 = all seasons on eMuwarez,
    # 2 = partial (some seasons on, some off) — so a mixed series is no longer
    # hidden behind a plain "Sí".
    for sr in conn.execute("SELECT id FROM library_items WHERE item_type = 'series'").fetchall():
        sid = sr["id"]
        total = series_total.get(sid, 0)
        incount = series_in_count.get(sid, 0)
        if total == 0 or incount == 0:
            status = 0
        elif incount == total:
            status = 1
        else:
            status = 2
        save(sid, status, series_aportes.get(sid, []))

    conn.commit()
    return updated


_SXXEXX_RE = re.compile(r"S\d{1,3}\s*E(\d{1,4})", re.I)


# Un capítulo que no lleva SxxExx («Serie S01 Ep 5»): no es el pack de la temporada. «S01-03» sí es un pack (_seasons_in).
_OTRO_CAPITULO_RE = re.compile(r"\b(?:E|Ep\.?|Episodio|Cap(?:[ií]tulo)?\.?)\s*\d{1,4}\b", re.I)


def _es_pack(name: Optional[str]) -> bool:
    """Si el torrent es una temporada entera (o varias), no un capítulo."""
    return _parse_episode_number(name or "") is None and not _OTRO_CAPITULO_RE.search(name or "")


def _parse_episode_number(name: str) -> Optional[int]:
    """Episode number from a torrent name (…S01E08… → 8). None for a season
    pack / anything without an SxxExx marker."""
    m = _SXXEXX_RE.search(name or "")
    return int(m.group(1)) if m else None


def _mode(values: list) -> Optional[str]:
    vals = [v for v in values if v]
    if not vals:
        return None
    return max(set(vals), key=vals.count)


def _best_codec(codecs: list) -> Optional[str]:
    best, best_tier = None, -1
    for c in codecs:
        nc = _norm_codec(c or "") or c
        t = _codec_tier(nc)
        if t > best_tier:
            best, best_tier = nc, t
    return best


# --- Per-item catalog rows ----------------------------------------------------

def _series_ids(conn: sqlite3.Connection, series_id: Optional[int]) -> tuple[Optional[str], Optional[str]]:
    row = conn.execute("SELECT tvdb_id, tmdb_id FROM library_items WHERE id = ?", (series_id,)).fetchone()
    return (row["tvdb_id"], row["tmdb_id"]) if row else (None, None)


def _series_rows(conn: sqlite3.Connection, tvdb, tmdb, tracker: Tracker = EMU) -> list[dict]:
    """Los torrents de series con ese tvdb o ese tmdb: el mismo criterio que _compute_and_store_item_status."""
    ids = [(col, str(v)) for col, v in (("tvdb_id", tvdb), ("tmdb_id", tmdb)) if v]
    if not ids:
        return []
    rows = conn.execute("SELECT * FROM emu_catalog WHERE tracker = ? AND ("
                        + " OR ".join(f"{col} = ?" for col, _ in ids) + ")",
                        [tracker.id, *(v for _, v in ids)]).fetchall()
    return [r for r in map(dict, rows) if _is_series(r)]


def filas_del_catalogo(conn: sqlite3.Connection, item: dict, tracker: Tracker = EMU) -> list[dict]:
    """Los torrents de `tracker` de una película, temporada, capítulo o serie de la biblioteca."""
    kind = item["item_type"]
    if kind == "movie":
        if not item["tmdb_id"]:
            return []
        rows = conn.execute("SELECT * FROM emu_catalog WHERE tracker = ? AND tmdb_id = ?",
                            (tracker.id, str(item["tmdb_id"]))).fetchall()
        return [r for r in map(dict, rows) if not _is_series(r)]
    if kind == "series":
        return _series_rows(conn, item["tvdb_id"], item["tmdb_id"], tracker)
    if kind == "season":
        if item["season_number"] is None:
            return []
        tvdb, tmdb = _series_ids(conn, item["parent_id"])
        unica = _temporada_unica(conn, item["parent_id"])
        return [r for r in _series_rows(conn, tvdb, tmdb, tracker) if item["season_number"] in _row_seasons(r, unica)]
    if kind == "episode":
        # Series → temporada → capítulo: el tvdb/tmdb salen de la serie y el capítulo se reconoce por su SxxExx; el pack
        # de su temporada también cuenta.
        season = conn.execute("SELECT parent_id FROM library_items WHERE id = ?", (item["parent_id"],)).fetchone()
        series_id = season["parent_id"] if season else None
        tvdb, tmdb = _series_ids(conn, series_id)
        season_n, ep_n = item["season_number"], item["episode_number"]
        if season_n is None or ep_n is None:
            return []
        unica = _temporada_unica(conn, series_id)
        return [r for r in _series_rows(conn, tvdb, tmdb, tracker)
                if season_n in _row_seasons(r, unica)
                and (_parse_episode_number(r["name"]) == ep_n or _es_pack(r["name"]))]
    return []


def _cumple(pedido: Optional[str], valor: Optional[str], comparar, o_mejor: bool) -> bool:
    """Si `valor` cumple lo `pedido` (None = da igual): igual, o con `o_mejor` también uno de rango mayor. Lo que el
    rango no reconoce solo vale si es igual."""
    if not pedido:
        return True
    if (valor or "").lower() == pedido.lower():
        return True
    return o_mejor and comparar(pedido, valor) is True


def catalogo_cubre(conn: sqlite3.Connection, item_id: int, resolucion: Optional[str], tipo: Optional[str],
                   tracker: Tracker = EMU, o_mejor: bool = False) -> bool:
    """Si `tracker` ya tiene un torrent de ese contenido con la resolución y el tipo pedidos (None = da igual). Con
    `o_mejor`, una copia de más resolución o mejor fuente también cuenta (lo que «Para pedir» no debe volver a pedir);
    sin él, solo la variante exacta (una petición de 1080p no se llena con un 2160p)."""
    item = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
    if not item:
        return False
    item = dict(item)
    filas = filas_del_catalogo(conn, item, tracker)
    if item["item_type"] in ("season", "series"):
        # Un capítulo suelto no cubre una temporada entera.
        filas = [r for r in filas if _parse_episode_number(r["name"] or "") is None]
    cumplen = [r for r in filas
               if _cumple(resolucion, r["resolution"], compare_resolution, o_mejor)
               and _cumple(tipo, r["source"], compare_source, o_mejor)]
    if item["item_type"] != "series":
        return bool(cumplen)
    # Una serie entera está cubierta si cada temporada que cuenta (como en el resumen de la serie) tiene la variante.
    ignorar_especiales = leer_ajuste(conn, "series_ignore_specials")
    temporadas = [n for (n,) in conn.execute(
        "SELECT season_number FROM library_items WHERE parent_id = ? AND item_type = 'season' "
        "AND season_number IS NOT NULL", (item_id,)) if not (ignorar_especiales and n == 0)]
    unica = _temporada_unica(conn, item_id)
    return bool(temporadas) and all(any(n in _row_seasons(r, unica) for r in cumplen) for n in temporadas)


# --- Per-item comparison detail (for the detail card) ------------------------

def catalogo_leido(conn: sqlite3.Connection, tracker: Tracker) -> Optional[str]:
    """Cuándo acabó la última lectura entera del catálogo local de `tracker`; None si no se ha leído nunca."""
    return get_state(conn, _clave(SYNC_COMPLETED_STATE_KEY, tracker))


def _coexists(match: dict, tracker: Tracker) -> bool:
    """Whether that torrent is of another resolution that doesn't compete with your copy on `tracker`."""
    otra = match.get("otra_resolucion")
    if otra == "menor-hd":
        return not (tracker.prefers_1080 or (tracker.prefers_1080_series and match.get("serie")))
    return otra in ("mayor", "menor")


def conclusion_duplicados(matches: list[dict], tracker: Tracker = EMU) -> Optional[dict]:
    """La conclusión de «En <tracker> ya hay», de lo que aporta tu copia frente a cada torrent (`veredicto` de
    calidad y `aporta_audio`): `nivel` (duplicado, trump, mixto, peor, sin-comparar u otra-resolucion), `clase` (el veredicto con que se
    pinta), `texto` y `ya_lo_tiene` (duplicado o peor: el lote lo salta para ese tracker y «Subir también» no lo
    ofrece). None sin torrents. Un capítulo cuya temporada ya está en pack es un duplicado. Audio en castellano que no
    tiene ninguno es una mejora aunque la calidad no lo sea. No es un permiso: cada tracker tiene sus reglas de trumps y
    solo ellas deciden si una subida se acepta."""
    if not matches:
        return None

    def dicho(nivel: str, clase: Optional[str], texto: str) -> dict:
        return {"nivel": nivel, "clase": clase, "texto": texto, "ya_lo_tiene": nivel in ("duplicado", "peor")}

    # The season's pack makes a loose episode a duplicate whatever its resolution.
    if any(m.get("pack") for m in matches):
        return dicho("duplicado", "igual",
                     t("Ya está el pack de la temporada: un capítulo suelto no se puede subir."))
    # Over all of them: a pack in another resolution, set aside below, is a pack too.
    only_loose = all(m.get("suelto") for m in matches)
    # Another resolution lives beside yours: a 1080p is not a trump of a 720p, nor a 720p a duplicate of a 1080p. Only
    # the torrents in your resolution are compared (and, where the tracker takes a lower one only when nothing higher
    # exists, the higher ones too).
    aparte = [m for m in matches if _coexists(m, tracker)]
    if len(aparte) == len(matches):
        mayor = all(m.get("otra_resolucion") == "mayor" for m in aparte)
        resoluciones = ", ".join(sorted({m["resolution"] for m in aparte}, key=lambda r: -_res_rank(r)))
        return dicho("otra-resolucion", "mejor" if mayor else None,
                     t("Solo hay otras resoluciones ({resoluciones}): la tuya convive con ellas, así que no es un "
                       "trump ni un duplicado.", resoluciones=resoluciones))
    matches = [m for m in matches if not _coexists(m, tracker)]
    veredictos = [m["veredicto"] for m in matches]
    mejor, igual, peor = (veredictos.count(v) for v in ("mejor", "igual", "peor"))
    # Si algún torrent no se pudo comparar, lo que sigue solo vale para los que sí.
    parcial = None in veredictos
    nota = t(" Alguna comparación falta: la conclusión es parcial.") if parcial else ""
    # Castilian audio is an improvement only where Castilian is what the tracker asks for (not English or Latin ones).
    if tracker.language_rules in (EMU_RULES, SPANISH_RULES) and all(m["aporta_audio"] for m in matches):
        aunque = t(", aunque tu copia empeora {peor} de lo que hay", peor=peor) if peor else ""
        return dicho("trump", "mejor", t("Aportas audio ESP que no tiene ninguno{aunque}: puede ser un trump. "
                                         "Revisa las reglas de trumps antes de subir.", aunque=aunque))
    if only_loose:
        # The level stays «sin-comparar»: whether the pack may join the loose episodes is for a person to judge.
        return dicho("sin-comparar", None,
                     t("Solo hay capítulos sueltos de la temporada, no el pack. Revisa las reglas del tracker antes de "
                       "subirlo."))
    if mejor + igual + peor == 0:
        return dicho("sin-comparar", None,
                     t("No se pudo comparar la calidad con lo que ya hay: revisa a mano si sería un duplicado."))
    if igual:
        return dicho("duplicado", "igual",
                     t("Ya hay 1 torrent con tu misma calidad: la subida sería un duplicado.") if igual == 1
                     else t("Ya hay {n} torrents con tu misma calidad: la subida sería un duplicado.", n=igual))
    if mejor and not peor:
        return dicho("trump", "mejor",
                     t("Tu copia mejora el torrent que hay: puede ser un trump. Revisa las reglas de trumps antes de "
                       "subir.{nota}", nota=nota) if mejor == 1
                     else t("Tu copia mejora los {n} torrents que hay: puede ser un trump. Revisa las reglas de trumps "
                            "antes de subir.{nota}", n=mejor, nota=nota))
    if mejor:
        return dicho("mixto", "igual", t("Tu copia mejora {mejor} y empeora {peor} de lo que hay: no es un trump "
                                         "claro.{nota}", mejor=mejor, peor=peor, nota=nota))
    return dicho("peor", "peor",
                 t("Tu copia es peor que todo lo comparado: {tracker} probablemente la rechace.{nota}",
                   tracker=tracker.nombre, nota=nota) if parcial
                 else t("Tu copia es peor que todo lo que ya hay: {tracker} probablemente la rechace.{nota}",
                        tracker=tracker.nombre, nota=nota))


def motivo_ya_lo_tiene(tracker: Tracker) -> str:
    return t("Ya hay uno igual o mejor en {tracker} (catálogo local).", tracker=tracker.nombre)


class ComparisonInput:
    """Request-scoped local media data shared by comparisons against several trackers."""

    def __init__(self, conn: sqlite3.Connection, item_id: int):
        self.conn = conn
        row = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
        self.item = dict(row) if row else None

    @cached_property
    def media(self) -> tuple[dict, list[dict]]:
        assert self.item is not None
        return _comparison_media(self.conn, self.item)


def _comparison_media(conn: sqlite3.Connection, item: dict) -> tuple[dict, list[dict]]:
    itype = item["item_type"]
    eps = []
    if itype in ("movie", "episode"):
        mine = {"resolution": item["resolution"], "source": item["source"],
                "codec": _norm_codec(item["video_codec"] or "") or item["video_codec"],
                "hdr": format_hdr(item["dynamic_range"]),
                "has_es": _audio_en_castellano(item["audio_languages"]), "size": item["size_bytes"],
                "release_groups": [item["release_group"]] if item["release_group"] else []}
    elif itype == "season":
        eps = [dict(e) for e in conn.execute(
            "SELECT resolution, source, video_codec, dynamic_range, audio_languages, size_bytes, release_group, "
            "episode_number, local_status FROM library_items WHERE parent_id = ? AND item_type = 'episode'", (item["id"],)
        ).fetchall()]
        mine = {
            "resolution": _mode([e["resolution"] for e in eps]),
            "source": _mode([e["source"] for e in eps]),
            "codec": _best_codec([e["video_codec"] for e in eps]),
            "hdr": _hdr_de_temporada(eps),
            "has_es": _temporada_en_castellano(eps),
            "size": sum(e["size_bytes"] or 0 for e in eps) or None,
            "release_groups": sorted({e["release_group"] for e in eps if e["release_group"]}, key=str.casefold),
        }
    else:
        mine = {}
    return mine, eps


def get_item_comparison(conn: sqlite3.Connection, item_id: int, *,
                        resolution: Optional[str] = None, source: Optional[str] = None, codec: Optional[str] = None,
                        audio: Optional[str] = None, tracker: Tracker = EMU,
                        local: ComparisonInput | None = None) -> dict:
    """Your copy vs every `tracker` torrent that matches this movie/season, for
    the detail-card comparison table. Movies match by tmdb_id, seasons by
    (series tvdb_id, season_number). `resolution` y `source`, si vienen, sustituyen a los de tu copia: son los
    que el asistente de subida va a poner en el nombre; `codec` y `audio` (el resumen de audio del nombre), igual. `synced_at`: cuándo acabó la última lectura de su catálogo."""
    if local is None:
        local = ComparisonInput(conn, item_id)
    item = local.item
    if not item:
        return {"available": False, "message": t("Elemento no encontrado"), "matches": []}
    itype = item["item_type"]

    # The catalog table is empty both when it's genuinely never been synced
    # AND (indistinguishably, by row count alone) when it HAS been synced but
    # this specific title just isn't there — an empty `matches` list further
    # down can't tell those apart. Check the *completed* marker (not the
    # attempt-started throttle timestamp), so a never-finished sync (stuck,
    # crashed, or still running) reads as "not yet synced" instead of
    # confidently claiming "contenido único" for every single item.
    synced_at = catalogo_leido(conn, tracker)
    if not synced_at:
        return {"available": False, "matches": [],
                "message": t("Sincroniza el catálogo de {tracker} para ver la comparación.", tracker=tracker.nombre)}

    rows = filas_del_catalogo(conn, item, tracker)
    if itype not in ("movie", "season", "episode"):
        # Series is a rollup (drill into its seasons).
        # El resumen de una serie solo lo hay de eMuwarez (sus columnas de la biblioteca).
        return {"available": False, "message": t("La comparación es a nivel de película, temporada o capítulo"),
                "matches": [], **({"in_catalog": item.get("emu_in_catalog"),
                                   "aportes": _safe_json(item.get("emu_aportes"))} if tracker is EMU else {})}

    mine, eps = local.media
    mine = dict(mine)  # each comparison can override the title's media metadata
    if resolution:
        mine["resolution"] = resolution
    if source:
        mine["source"] = source
    if codec:
        mine["codec"] = _norm_codec(codec) or codec
    if audio:
        mine["has_es"] = _episode_lang_has_es(audio)
    matches = _comparados(mine, rows, itype)
    result = {
        "available": True,
        "message": None,
        "synced_at": synced_at,
        "mine": mine,
        # Whether you actually have the file on disk. For a "Faltante" item there
        # is no local copy, so the "Tu copia" comparison would be meaningless.
        "mine_available": mine.get("size") is not None,
        "matches": matches,
        "in_catalog": 1 if matches else 0,
        "aportes": _aportes(mine, matches, eps if itype == "season" else None, tracker),
        "conclusion": conclusion_duplicados(matches, tracker),
    }
    if itype == "season":
        # Distinguish "there is a season pack" from "only loose episodes": contributing the pack could be new, but
        # only if you have all the episodes.
        result["only_episodes"], result["have_all_episodes"] = _solo_capitulos(matches, eps)
    return result


def get_items_comparison(conn: sqlite3.Connection, item_ids: list[int], *, resolution: Optional[str] = None,
                         source: Optional[str] = None, tracker: Tracker = EMU) -> dict:
    """La comparación de cada elemento (una tanda del asistente, una fila del lote) y la conclusión de todos sus
    torrents juntos."""
    comparaciones = [get_item_comparison(conn, i, resolution=resolution, source=source, tracker=tracker)
                     for i in item_ids]
    return {"comparaciones": comparaciones,
            "conclusion": conclusion_duplicados([m for c in comparaciones for m in c["matches"]], tracker)}


def _safe_json(raw):
    if not raw:
        return []
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return []


# --- Public sync -------------------------------------------------------------

# Live progress of the catalog sync, so the UI can show a card of what it's
# doing. Single-process app → an in-memory dict is enough (the sync is on-demand,
# 1/hour). Polled via GET /library/emu-sync-progress.
_SYNC_LOCK = threading.Lock()
# `error`: no tracker could be read, or the run was cut short. `error_otros`: the ones that failed while others were read (theirs is saved).
# `tracker`/`tracker_nombre`: the tracker being read now, `tracker_n` of `trackers_total` in this run; `trackers_read`:
# how many were read, once done.
_SYNC_PROGRESS: dict = {"active": False, "done": False, "phase": "", "torrents": 0, "items": 0,
                        "page": 0, "total_pages": None, "eta_seconds": None, "error": None, "error_otros": None,
                        "tracker": EMU.id, "tracker_nombre": EMU.nombre, "tracker_n": 1, "trackers_total": 1,
                        "trackers_read": 0,
                        "mode": "incremental"}


def get_sync_progress() -> dict:
    with _SYNC_LOCK:
        return dict(_SYNC_PROGRESS)


def _set_progress(**kw) -> None:
    with _SYNC_LOCK:
        _SYNC_PROGRESS.update(kw)


# Las subidas que gastan llamadas de eMuwarez: todas las activas menos las que esperan en la cola.
ESTADOS_EN_MARCHA = ACTIVE_JOB_STATUSES - {"queued"}


def motivo_subida_en_marcha(conn: sqlite3.Connection) -> Optional[str]:
    """Una subida en cola (`queued`) no gasta llamadas, así que no cuenta: si no, un lote largo dejaría horas sin sincronizar.
    Las que se preparan o suben, sí."""
    en_marcha = tuple(sorted(ESTADOS_EN_MARCHA))
    if conn.execute(
        f"SELECT 1 FROM upload_jobs WHERE status IN ({','.join('?' * len(en_marcha))}) LIMIT 1", en_marcha
    ).fetchone():
        return t("Hay una subida en marcha; vuelve a probar cuando termine.")
    return None


def _trackers_in_run(conn: sqlite3.Connection) -> int:
    """How many trackers have a key: only the progress bar's «n/total» uses it."""
    try:
        return max(1, sum(1 for tr in TRACKERS.values() if tiene_clave(conn, tr)))
    except Exception:  # noqa: BLE001 — a count for the bar never stops the run
        logger.exception("No se pudo contar los trackers con clave")
        return 1


def failure_text(tracker: Tracker, exc: BaseException) -> str:
    """A tracker's error for a run that reads several: with its name, unless the message already has it."""
    texto = texto_de_error(exc)
    return texto if tracker.nombre in texto else f"{tracker.nombre}: {texto}"


def start_emu_sync_background(force: bool = False, mode: str = "incremental") -> dict:
    """Start the catalog sync in a background thread (so the UI can poll
    progress). Returns {status:'started'} or {status:'throttled', wait_seconds}.
    mode: "incremental" (only new torrents) or "full" (re-download + reconcile).
    Con una subida en marcha devuelve {status:'busy', message}."""
    from ..database import connect, db_path, get_state
    conn = connect(db_path())
    is_full = mode == "full"
    try:
        motivo = motivo_subida_en_marcha(conn)
        if motivo:
            return {"status": "busy", "message": motivo}
        # Check and claim in one step under the lock: two starts at once (two tabs, the button and an MCP client)
        # can't both pass the throttle, and only the run that claimed it may restore the timestamps it saved.
        with _SYNC_LOCK:
            wait = seconds_until_next_sync(conn, mode)
            if wait > 0 and not force:
                return {"status": "throttled", "wait_seconds": wait}
            if _SYNC_PROGRESS.get("active"):
                return {"status": "started", "ya_en_marcha": True}  # one already running
            # Record the throttle NOW (at start), not at the end — otherwise a slow
            # or stalled download leaves no throttle and a page refresh lets you
            # relaunch it. Saved so a failed run can restore it. A full pass also
            # counts as a sync, so it bumps both timestamps.
            prev = get_state(conn, SYNC_STATE_KEY)
            prev_full = get_state(conn, FULL_SYNC_STATE_KEY)
            now_iso = _utcnow().isoformat()
            set_state(conn, SYNC_STATE_KEY, now_iso)
            if is_full:
                set_state(conn, FULL_SYNC_STATE_KEY, now_iso)
            conn.commit()
            _SYNC_PROGRESS["active"] = True
    finally:
        conn.close()
    _set_progress(active=True, done=False, error=None, error_otros=None, phase=t("Iniciando…"), torrents=0, items=0,
                  page=0, total_pages=None, eta_seconds=None, tracker=EMU.id, tracker_nombre=EMU.nombre,
                  tracker_n=1, trackers_total=1, trackers_read=0, mode=mode)
    publish(EVENT_SYNC_STARTED, {"que": "catalogo"})

    def _run() -> None:
        c = connect(db_path())
        # The trackers with a key, in order and one by one (each spends its own API budget): one's failure doesn't stop
        # the others. The run fails only when none could be read.
        leidos: list[Tracker] = []
        fallidos: list[tuple[Tracker, BaseException]] = []
        torrents = 0
        # A failed run shouldn't lock you out: the previous throttle timestamp(s) come back. Not after a 429 from any
        # of them: that tracker asked us to slow down.
        error: Optional[str] = None
        restaurar = False
        try:
            _set_progress(trackers_total=_trackers_in_run(c))
            # A tracker's key is checked when its turn comes, so one added during the run is read too.
            for n, tracker in enumerate((tr for tr in TRACKERS.values() if tiene_clave(c, tr)), start=1):
                _set_progress(tracker_n=n, trackers_total=max(n, _trackers_in_run(c)))
                try:
                    torrents += sync_emu_catalog(c, force=True, mode=mode, tracker=tracker).get("torrents", 0)
                    leidos.append(tracker)
                except Exception as exc:  # noqa: BLE001 — shown in the bar once every tracker has been read
                    fallidos.append((tracker, exc))
            if not leidos:
                error = ("; ".join(failure_text(*f) for f in fallidos) if len(fallidos) > 1
                         else texto_de_error(fallidos[0][1]) if fallidos
                         else no_key_reason(c))
                restaurar = all(getattr(exc, "status", None) != 429 for _, exc in fallidos)
            _refresh_requests_readiness(c)
        except Exception as exc:  # noqa: BLE001 — surface the error to the card
            logger.exception("La sincronización del catálogo se ha cortado")
            error = texto_de_error(exc)
            restaurar = not leidos and all(getattr(e, "status", None) != 429 for _, e in fallidos)
        finally:
            c.close()
            if restaurar:
                _restore_throttle(prev, prev_full, is_full)
            if error:
                _set_progress(error=error, phase=t("Error"))
            elif fallidos:
                _set_progress(error_otros="; ".join(failure_text(*f) for f in fallidos))
            # The end notice counts every tracker read, and names it when it is only one.
            primero = (leidos or [tr for tr, _ in fallidos] or [EMU])[0]
            _set_progress(active=False, done=True, torrents=torrents, trackers_read=len(leidos),
                          tracker=primero.id, tracker_nombre=primero.nombre)
            # Aquí termina la sincronización del catálogo, salga bien o mal.
            publish(EVENT_SYNC_FINISHED, {"que": "catalogo"})

    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        _restore_throttle(prev, prev_full, is_full)  # nothing ran, so the next start mustn't wait for it
        _set_progress(active=False)
        publish(EVENT_SYNC_FINISHED, {"que": "catalogo"})
        raise
    return {"status": "started"}


def _restore_throttle(prev: Optional[str], prev_full: Optional[str], is_full: bool) -> None:
    """Put back the throttle timestamps a start recorded, for a run that failed or never ran. Never raises."""
    from ..database import connect, db_path
    try:
        cc = connect(db_path())
        try:
            set_state(cc, SYNC_STATE_KEY, prev or "")
            if is_full:
                set_state(cc, FULL_SYNC_STATE_KEY, prev_full or "")
            cc.commit()
        finally:
            cc.close()
    except Exception:  # noqa: BLE001
        logger.warning("Catálogo: no se pudo restaurar el freno de la sincronización", exc_info=True)


def _notify_if_unique_content_changed(conn: sqlite3.Connection) -> None:
    """"Contenido único" (movies/seasons/episodes not yet on eMuwarez) just got
    recomputed above — reuse the exact same counts already shown on the
    Dashboard (get_dashboard_summary) so the notification always matches what
    the user sees there, and only actually notify when one of them grew since the
    last sync (comparing every sync would spam the same numbers repeatedly, and
    a drop -every upload makes one- is not new content).
    Best-effort — never raises, mirrors services/library.py::_notify_new_missing.
    """
    try:
        from .library import get_dashboard_summary
        from .notification_center import emit
        summary = get_dashboard_summary(conn)
        counts = {
            "movies": summary["unique_movies"],
            "seasons": summary["unique_seasons"],
            "episodes": summary["unique_episodes"],
        }
        prev = get_json_state(conn, UNIQUE_CONTENT_COUNTS_STATE_KEY)
        set_json_state(conn, UNIQUE_CONTENT_COUNTS_STATE_KEY, counts)
        prev = prev if isinstance(prev, dict) else {}
        # A count missing from the stored state (first sync) counts as 0.
        if not any(n > (v if isinstance(v := prev.get(k), int) else 0) for k, n in counts.items()):
            return
        emit(
            conn, "content_unique_changed",
            t("Nuevo contenido único"),
            t("Tu biblioteca tiene {movies} películas, {seasons} temporadas y {episodes} episodios que todavía no "
              "están en eMuwarez.", **counts),
            link="/library",
            level="info",
        )
    except Exception:
        logger.exception("No se pudo emitir la notificación de contenido único")


def _refresh_requests_readiness(conn: sqlite3.Connection) -> None:
    """After a catalog sync, the requests' readiness: what a tracker already has (`already_exists`) comes from the
    catalog, and it used to wait for the next requests or library sync. Never raises."""
    try:
        if conn.execute("SELECT 1 FROM request_items LIMIT 1").fetchone():
            from .requests import _CRUZANDO, _preparar_peticiones
            _set_progress(phase=t("Calculando qué está listo para subir…"))
            with _CRUZANDO:
                _preparar_peticiones(conn)
    except Exception:  # noqa: BLE001 — the catalog itself is already saved
        conn.rollback()
        logger.exception("No se pudo recalcular la preparación de las peticiones tras el catálogo")


def sync_emu_catalog(conn: sqlite3.Connection, *, force: bool = False, mode: str = "incremental",
                     tracker: Tracker = EMU) -> dict:
    """Download `tracker`'s catalog (eMuwarez by default) and, for eMuwarez, recompute per-item status. 1/hour.

    mode="full" re-downloads the whole catalog and replaces it (reconciles
    torrents deleted on the tracker); mode="incremental" only fetches torrents
    newer than the last sync and appends them (fast, but can't detect deletions).
    A first sync with no baseline is always full regardless of mode: a tracker never read can't tell new from old."""
    wait = seconds_until_next_sync(conn, mode)
    if wait > 0 and not force:
        return {"status": "throttled", "wait_seconds": wait, "torrents": 0, "items": 0}

    nombre = tracker.nombre
    task_id = start_task(conn, "sync-emu-catalog", t("Sincronizando catálogo {name} (completo)", name=nombre)
                         if mode == "full" else t("Sincronizando catálogo {name} (nuevo)", name=nombre))
    try:
        api_key = ajuste_de_tracker(conn, "api_key", tracker.id)
        if not api_key:
            raise IntegrationError(pause_reason(conn, tracker)
                                   or t("No hay API key de {nombre} configurada", nombre=nombre))

        # Fail fast (and clearly) if the tracker itself is unreachable, instead of only
        # discovering it mid-download — this is a single cheap request (perPage=1)
        # bound by request_json's own timeout, so a down/unreachable tracker surfaces
        # as an error within seconds rather than the sync silently hanging.
        # The top bar names the tracker being read; its count starts again from zero.
        _set_progress(phase=t("Comprobando conexión con {nombre}…", nombre=nombre), page=0, total_pages=None,
                      eta_seconds=None, torrents=0, tracker=tracker.id, tracker_nombre=nombre)
        try:
            # primer paso del recorrido: espera su turno
            emu.emu_test_connection(api_key, tracker.url, interactiva=False, tracker=tracker.uploadrr)
        except IntegrationError as exc:
            # The message already names the site and says what failed (integrations/error_messages.py).
            raise IntegrationError(emu.mensaje_de_rechazo(exc, nombre) or texto_de_error(exc),
                                   status=exc.status) from exc

        import time
        # Incremental: only fetch torrents newer than the highest id we already have.
        # First sync ever (no stored max) → full download.
        known_max_id = _known_max_id(conn, tracker)
        # Incremental unless a full pass is requested (or there's no baseline yet).
        incremental = (mode != "full") and known_max_id > 0
        # Estimate the page total (the API doesn't send last_page): a full pass is
        # ~ceil(previous_count / 100). Only meaningful for a full re-download.
        try:
            prev_count = int(get_state(conn, _clave(COUNT_STATE_KEY, tracker)) or 0)
        except (TypeError, ValueError):
            prev_count = 0
        if not prev_count:
            # Fall back to whatever is already stored (e.g. a catalog downloaded
            # before this bookkeeping existed) so the first full bar has an estimate.
            prev_count = int(conn.execute("SELECT COUNT(*) AS n FROM emu_catalog WHERE tracker = ?",
                                          (tracker.id,)).fetchone()["n"])
        est_full_pages = ((prev_count + 99) // 100) if (prev_count and not incremental) else None

        phase_label = (t("Buscando torrents nuevos en {nombre}…", nombre=nombre) if incremental
                       else t("Descargando catálogo de {nombre}…", nombre=nombre))
        logger.info("Sincronización de %s iniciada (modo %s)", nombre, "incremental" if incremental else "completo")
        _set_progress(phase=phase_label, page=0, total_pages=None, eta_seconds=None)
        _dl_start = time.time()
        reported_total: dict[str, Optional[int]] = {"n": None}

        def _on_page(page: int, total_pages, items_so_far: int, total_items) -> None:
            reported_total["n"] = total_items or reported_total["n"]
            tp = total_pages or est_full_pages
            elapsed = time.time() - _dl_start
            eta = None
            if tp and page > 0 and page < tp:
                eta = max(0, int(elapsed / page * (tp - page)))
            _set_progress(phase=phase_label, page=page,
                          total_pages=tp, torrents=items_so_far, eta_seconds=eta)

        torrents = emu.emu_fetch_all_torrents(
            api_key, tracker.url, progress=_on_page, max_pages=CATALOG_MAX_PAGES, compact=_index_catalog,
            stop_after_id=known_max_id if incremental else None, tracker=tracker.uploadrr,
            extra_pages=INCREMENTAL_EXTRA_PAGES if incremental else 0,
        )
        rows = _index_catalog(torrents)
        # The margin pages bring known torrents back too: new are the ones the catalog doesn't have yet (past the known
        # id, or approved late below it).
        new_count = _not_in_catalog(conn, rows, tracker) if incremental else len(rows)

        if incremental:
            _set_progress(phase=t("Guardando torrents nuevos…"), torrents=new_count, eta_seconds=None)
            _append_catalog(conn, rows, tracker)
        else:
            _check_catalog_complete(rows, reported_total["n"], prev_count)
            _set_progress(phase=t("Guardando catálogo…"), torrents=len(rows), eta_seconds=None)
            _store_catalog(conn, rows, tracker)

        # Track the highest id + total count for the next incremental / estimate.
        new_max_id = max(known_max_id, _max_torrent_id(rows))
        total_now = int(conn.execute("SELECT COUNT(*) AS n FROM emu_catalog WHERE tracker = ?",
                                      (tracker.id,)).fetchone()["n"])
        if new_max_id > 0:
            set_state(conn, _clave(MAX_ID_STATE_KEY, tracker), str(new_max_id))
        set_state(conn, _clave(COUNT_STATE_KEY, tracker), str(total_now))

        items = 0
        if tracker is EMU:  # las columnas de la biblioteca son las de eMuwarez
            _set_progress(phase=t("Calculando comparaciones con tu biblioteca…"))
            items = _compute_and_store_item_status(conn)
            _set_progress(items=items)
        _set_progress(phase=t("Listo"))
        now_iso = _utcnow().isoformat()
        set_state(conn, _clave(SYNC_COMPLETED_STATE_KEY, tracker), now_iso)
        if tracker is EMU:  # los límites de 1/hora y 1/día ya se anotaron al empezar la tanda; esto los pone al día
            set_state(conn, SYNC_STATE_KEY, now_iso)
            if not incremental:  # a full pass also refreshes the 1/day full throttle
                set_state(conn, FULL_SYNC_STATE_KEY, now_iso)
            _notify_if_unique_content_changed(conn)
        conn.commit()
        summary = (t("{n} torrents nuevos, {total} en catálogo", n=new_count, total=total_now) if incremental
                   else t("{n} torrents descargados, {total} en catálogo", n=len(rows), total=total_now))
        if tracker is EMU:
            summary += t(", {n} elementos comparados", n=items)
        finish_task(conn, task_id, "completed", summary)
        logger.info("Sincronización de %s terminada (%s): %s", nombre, "incremental" if incremental else "completo",
                    summary)
        return {"status": "ok", "torrents": new_count, "items": items, "incremental": incremental}
    except Exception as exc:
        finish_task(conn, task_id, "failed", texto_de_error(exc))
        raise
