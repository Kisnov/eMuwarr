"""Uploads made outside eMuwarr that could also go to other trackers: a read-only report, and sending the chosen ones.

Someone with thousands of uploads made with their own tools can't use «Subir también a…», which starts from a completed
upload made with eMuwarr. This puts together what the app already knows, asking no tracker anything:

- your uploads on each tracker: the last «Tus subidas» reading (services/my_torrents.py), which has no anonymous
  uploads and none still waiting for a moderator;
- the torrents qBittorrent has: one read of its list (services/seeding_qbit.py, from its short cache);
- the library: movies, episodes and seasons, manual folders included.

Each upload is matched to one whole qBittorrent torrent, that torrent's content to one library item, and for every other
tracker with a key it says whether it could go there: already there, that tracker's rules (tracker_rules.rules_for_upload,
without reading any file) and its local catalog (emu_catalog.conclusion_duplicados). The report writes nothing.

SENDING THE CHOSEN ONES (also_upload). Each chosen upload still ready is recorded as a completed upload of its tracker
(an `upload_jobs` row with `adoptada_qbit_hash`) whose `prepared_path` is qBittorrent's content where it is (any
path within `allowed_roots`, the uploads folder too): nothing is linked, moved or renamed (the new torrent needs the
same name and pieces), and deleting that row never deletes it (a completed upload's file is kept, and upload_folder
only deletes inside the uploads folder). Then «Subir también a…»
(services/also_upload.py) takes it like any completed upload: qBittorrent has a whole torrent with that content (that
very info-hash, for a copy that starts from it), the copy reuses it with `--resume`, and Uploadrr builds the new torrent
from that `QBIT:<hash>` or else that upload's .torrent on its tracker, never from another one (consultas.base_desde_para).
From Subidas it keeps this report's «already on the target» checks too (already_yours_on). The row keeps the
fingerprints of the library's files (upload_queue.library_fingerprints), taken only while they are still the content
qBittorrent seeds, so a copy is refused once the library replaces them, as for any upload. A movie seeded as a folder of its own (a video file plus .nfo and the
like, not a full disc) goes nowhere yet: a copy of a movie prepares one file or a disc. An upload eMuwarr already has
is not sent from here: it is in Subidas, where «Subir también a…» takes it. A record left with no copy (the app stopped
between the two) is offered again, and sending it reuses that record.

MATCHING AN UPLOAD TO ITS TORRENT. UNIT3D gives neither the info-hash nor the file name, only the torrent's name and
size. In order:
1. The torrent whose comment carries that upload's page on that tracker (…/torrents/<id>): a .torrent downloaded from
   it, or made by Uploadrr.
2. The torrents of exactly that size (qBittorrent's `total_size`, every file), without those known to be another
   tracker's and, when several are left, only that tracker's (seeding_qbit.of_tracker); still several, those whose name
   without punctuation or extension is the upload's. When another of your uploads on that tracker has the same size,
   only that name decides: a size can't tell the two apart.
3. Without a size, by that name alone, the same way.
More than one left is ambiguous: nothing is guessed.

MATCHING A TORRENT TO A LIBRARY ITEM. Its content as qBittorrent reports it must exist here at that same path: the new
torrent is added to qBittorrent with it. Then, for a single file: the movie or episode whose file is that path (with the
library's path mappings), else the only one of exactly that size; unless that is the very same file (a hardlink), it
may be another copy, so where it could go is only something to review. For a folder: a full disc's root (BDMV or VIDEO_TS
inside) is that movie; else the movie or season whose files are in it, if the torrent holds all of them plus at most
PACK_EXTRAS_MAX of extras (.nfo, subtitles), so a pack with episodes missing is not the season; else, for a folder the
library doesn't know, the only item whose files add up to its size that way and whose year (a movie) or season number
(a season, «S01») is in the torrent's name: a size window alone would take whatever title happens to fall in it. That
last match may still be another copy than the library's, so where it could go is only something to review, unless the
library's files are those very files (hardlinks inside the torrent's folder). Opening the view lists no folder for
that: it takes what the last check saw, and starts another in the background (_check_packs_later); sending looks there
and then.

ALREADY ON THE TARGET. An upload made with eMuwarr of that item to it (not a failed or cancelled one), a torrent of the
same content qBittorrent announces to it, or one of your uploads there with the same size and name. Anything else is
the target's catalog's call.

The language rules see the library's languages, not the file's (no file is read for a report of thousands): Radarr and
Sonarr report a Latin American track as "spa" too. Enqueuing checks them again with the file, as always.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import logging
import os
import posixpath
import re
import sqlite3
import threading
from collections import Counter
from typing import Any, NamedTuple, Optional
from urllib.parse import urlencode

from .. import i18n
from ..i18n import N_
from ..integrations.base import texto_de_error
from ..models import LocalStatus
from . import emu_catalog, events, my_torrents, seeding_qbit, trackers
from .also_upload import targets as upload_targets
from .full_disc import disc_folder_root
from .path_mapping import get_path_mappings, resolve_local_path
from .upload_folder import in_uploads_folder
from .tracker_rules import Rules, rules_for_upload, tracker_reason

logger = logging.getLogger("emuwarez.upload")
_SETTLE_LOCK = threading.Lock()

# What a folder torrent may hold besides its video files: .nfo, subtitles, artwork.
PACK_EXTRAS_MAX = 16 * 1024 * 1024
_CHUNK = 500  # ids per IN (…): well under SQLite's variable limit

_EXTENSION = re.compile(r"\.(mkv|mp4|m4v|avi|ts|m2ts|iso|wmv|mov|mpe?g|webm)$", re.I)
_NOT_ALNUM = re.compile(r"[\W_]+")

# Row states, best first: the order of the list.
READY, NOWHERE, NO_ITEM, UNREACHABLE, INCOMPLETE, AMBIGUOUS, NO_TORRENT = (
    "ready", "nowhere", "no_item", "unreachable", "incomplete", "ambiguous", "no_torrent")
_ORDER = (READY, NOWHERE, NO_ITEM, UNREACHABLE, INCOMPLETE, AMBIGUOUS, NO_TORRENT)
# Destination states: `possible` and `review` (offered, but what it has isn't clearly worse) could go.
POSSIBLE, REVIEW, ALREADY, HAS_IT, REFUSED = "possible", "review", "already", "has_it", "refused"
_UNSETTLED = ("mixto", "sin-comparar")

_SEVERAL_ITEMS = "several_items"  # a reason, not a state: the row is NO_ITEM
_REASONS = {
    NO_TORRENT: N_("qBittorrent no tiene ningún torrent que case con esta subida (por enlace, tamaño o nombre)."),
    AMBIGUOUS: N_("Varios torrents de qBittorrent casan con esta subida: no se adivina cuál es."),
    INCOMPLETE: N_("Su torrent no está entero en qBittorrent ({status}, {pct} %)."),
    UNREACHABLE: N_("qBittorrent lo siembra desde {path}, y eMuwarr no lo ve en esa ruta."),
    NO_ITEM: N_("Ningún elemento de la biblioteca tiene este fichero."),
    _SEVERAL_ITEMS: N_("Varios elementos de la biblioteca casan con este fichero: no se adivina cuál es."),
    NOWHERE: N_("No va a ningún otro tracker."),
}


def name_key(name: Any) -> str:
    """A release name without extension, punctuation or case: «Movie (2020) 1080p WEB-DL» and
    «Movie.2020.1080p.WEB-DL.mkv» give the same key."""
    return _NOT_ALNUM.sub("", _EXTENSION.sub("", str(name or "").strip())).casefold()


def _norm(path: Any) -> str:
    return str(path or "").replace("\\", "/").rstrip("/")


# --- qBittorrent side ------------------------------------------------------------------------------------------------

def _torrent_indexes(torrents: list[dict]) -> dict[str, dict]:
    by_page: dict[tuple[str, int], list[dict]] = {}
    by_size: dict[int, list[dict]] = {}
    by_name: dict[str, list[dict]] = {}
    by_content: dict[str, list[dict]] = {}
    for t in torrents:
        for tracker_id in trackers.TRACKERS:
            for torrent_id in seeding_qbit.torrent_ids_in_comment(t, tracker_id):
                by_page.setdefault((tracker_id, torrent_id), []).append(t)
        if t.get("total_size"):
            by_size.setdefault(t["total_size"], []).append(t)
        if t["name"]:
            by_name.setdefault(name_key(t["name"]), []).append(t)
        content = _content(t)
        if content:
            by_content.setdefault(content, []).append(t)
    return {"page": by_page, "size": by_size, "name": by_name, "content": by_content}


def _content(t: dict) -> str:
    """Where qBittorrent has the torrent's content: its `content_path`, else `save_path` + `name`."""
    if t["content_path"]:
        return t["content_path"]
    return f"{t['save_path']}/{t['name']}" if t["save_path"] and t["name"] else ""


def find_torrent(upload: dict, tracker_id: str, indexes: dict[str, dict], *, twins: int = 1, namesakes: int = 1,
                 sized_namesakes: frozenset = frozenset(), sizeless_namesake: bool = False
                 ) -> tuple[Optional[dict], bool]:
    """(the qBittorrent torrent of `upload` on `tracker_id`, or None; whether None is because it is ambiguous).
    `twins`: how many of your uploads on that tracker have its size. With more than one, a size says nothing about
    which of them a torrent is: only its name can, or it is ambiguous. `namesakes`: how many have its size (or, with
    none, no size either) and its name_key too; with more than one, only the torrent's page link can tell them apart.
    `sized_namesakes`: for one with no size, the sizes of your uploads there with its name_key: a torrent found by
    name with one of those sizes may be theirs, so it is ambiguous. `sizeless_namesake`: for one with a size, whether
    one with its name_key and no size is there too: a torrent of that size with that name may be that one's (found by
    name alone), so it is ambiguous; one of that size under another name can't be."""
    by_page = indexes["page"].get((tracker_id, upload["torrent_id"])) or []
    if by_page:
        return (by_page[0], False) if len(by_page) == 1 else (None, True)
    key = name_key(upload["nombre"])

    def of_tracker(found: Optional[list[dict]]) -> list[dict]:
        # One whose comment names another upload of that tracker is that one's, whatever its size or name: dropped
        # before seeding_qbit.of_tracker narrows to the tracker's own, so it can't hide one with no known host.
        return seeding_qbit.of_tracker(
            [t for t in found or [] if not seeding_qbit.torrent_ids_in_comment(t, tracker_id)], tracker_id)
    if namesakes > 1:
        found = indexes["size"].get(upload["tamano"]) if upload.get("tamano") else indexes["name"].get(key)
        return None, bool(of_tracker(found))
    if upload.get("tamano"):
        candidates = of_tracker(indexes["size"].get(upload["tamano"]))
        if twins > 1:
            named = [t for t in candidates if name_key(t["name"]) == key]
            return (named[0], False) if len(named) == 1 and not sizeless_namesake else (None, bool(candidates))
        if len(candidates) > 1:
            candidates = [t for t in candidates if name_key(t["name"]) == key] or candidates
        if sizeless_namesake and any(name_key(t["name"]) == key for t in candidates):
            return None, True
    else:
        candidates = of_tracker(indexes["name"].get(key))
        if any(t["total_size"] in sized_namesakes for t in candidates):
            return None, True
    if len(candidates) == 1:
        return candidates[0], False
    return None, len(candidates) > 1


# --- Library side ----------------------------------------------------------------------------------------------------

# A pack: a folder qBittorrent seeds and the library's files it may be made of.
_Pack = tuple[str, tuple[str, ...]]
# Which packs of the last report were the library's own files when last looked at, in memory: opening the view
# never lists a pack's folder, and each reading starts another look, so an answer that no longer holds corrects itself.
_PACKS_LINKED: dict[_Pack, bool] = {}
_PACKS_LOCK = threading.Lock()
_packs_due: Optional[set[_Pack]] = None  # what the running check looks at next
_packs_checking = False


def _is_linked(pack: _Pack) -> bool:
    """Whether every library file of the pack is, whatever its name there, one of the files right inside its folder
    (hardlinks): it was made from the library's own files, so it is no other copy. A reflink or a plain copy is another
    file and says nothing."""
    folder, files = pack
    try:
        with os.scandir(folder) as entries:
            here = {(s.st_dev, s.st_ino) for s in (e.stat() for e in entries if e.is_file())}
        mine = {(s.st_dev, s.st_ino) for s in map(os.stat, files)}
    except OSError:
        return False
    return bool(mine) and mine <= here


def _check_packs() -> None:
    """Looks at the packs due until there are none, and tells the open views when an answer changed."""
    global _PACKS_LINKED, _packs_due, _packs_checking
    while True:
        with _PACKS_LOCK:
            packs, _packs_due = _packs_due, None
            if packs is None:
                _packs_checking = False
                return
        try:
            seen = {pack: _is_linked(pack) for pack in packs}
        except Exception:  # noqa: BLE001 - whatever happened, the next report has to be able to check again
            logger.warning("No se pudo comprobar si las temporadas de qBittorrent son las de la biblioteca",
                           exc_info=True)
            continue
        with _PACKS_LOCK:
            changed = any(linked != _PACKS_LINKED.get(pack, False) for pack, linked in seen.items())
            _PACKS_LINKED = seen
        if changed:
            events.publish(events.EVENT_EXTERNAL_UPLOADS)


def _check_packs_later(packs: set[_Pack]) -> None:
    """Has these packs looked at in the background, one check at a time. The view reads the report again only when an
    answer changed, so the check that second report starts finds nothing new and it ends there."""
    global _packs_due, _packs_checking
    if not packs:
        return
    with _PACKS_LOCK:
        _packs_due = packs
        if _packs_checking:
            return
        _packs_checking = True
    try:
        threading.Thread(target=_check_packs, name="external-packs", daemon=True).start()
    except RuntimeError:  # no thread to be had: they stay to review, and the next report tries again
        logger.warning("No se pudo lanzar la comprobación de las temporadas de qBittorrent", exc_info=True)
        with _PACKS_LOCK:
            _packs_due, _packs_checking = None, False


class _Library:
    """The library's files, read once: by path (as stored and mapped), by folder, and by size. `look`: whether a pack's
    files are looked at now, or its last check answers (_PACKS_LINKED); `packs` gathers the ones asked about."""

    def __init__(self, conn: sqlite3.Connection, *, look: bool = True):
        self.look = look
        self.packs: set[_Pack] = set()
        mappings = get_path_mappings(conn)
        self.by_path: dict[str, set[int]] = {}
        self.by_folder: dict[str, set[int]] = {}
        sizes: dict[int, int] = {}
        files = conn.execute(
            "SELECT id, item_type, parent_id, path, size_bytes, year FROM library_items "
            "WHERE item_type IN ('movie', 'episode') AND local_status = ? AND path IS NOT NULL AND path != ''",
            (LocalStatus.AVAILABLE.value,)).fetchall()
        # What a folder torrent's name must carry to match by size: a movie's year, a season's «S01».
        self.name_marks: dict[int, str] = {f["id"]: str(f["year"]) for f in files
                                           if f["item_type"] == "movie" and f["year"]}
        self.name_marks.update((r["id"], f"s{r['season_number']:02d}") for r in conn.execute(
            "SELECT id, season_number FROM library_items WHERE item_type = 'season' AND season_number IS NOT NULL"))
        self.file_sizes: dict[int, list[int]] = {}
        self.file_paths: dict[int, str] = {}  # where each file is seen here (mapped)
        self.owner_files: dict[int, list[int]] = {}  # movie or season → its files
        # A full disc's root (the folder holding BDMV or VIDEO_TS) is the torrent: it matches by path alone, since
        # the disc's other streams and menus are not in the library's size.
        self.disc_roots: dict[str, set[int]] = {}
        for f in files:
            owner = f["parent_id"] if f["item_type"] == "episode" else f["id"]  # a folder holds a movie or a season
            for path in {_norm(f["path"]), _norm(resolve_local_path(f["path"], mappings=mappings))}:
                if not path:
                    continue
                self.by_path.setdefault(path, set()).add(f["id"])
                if owner is None:
                    continue
                self.by_folder.setdefault(posixpath.dirname(path), set()).add(owner)
                if f["item_type"] == "movie" and (root := disc_folder_root(path)):
                    self.disc_roots.setdefault(_norm(root), set()).add(owner)
            self.file_paths[f["id"]] = resolve_local_path(f["path"], mappings=mappings) or f["path"]
            if owner is not None:
                self.owner_files.setdefault(owner, []).append(f["id"])
            if f["size_bytes"]:
                self.file_sizes.setdefault(f["size_bytes"], []).append(f["id"])
                if owner is not None:
                    sizes[owner] = sizes.get(owner, 0) + f["size_bytes"]
        self.owner_sizes = sizes
        # A folder holds a movie or a whole season: (size of its files, item), sorted for a range search.
        self.folder_sizes = sorted((size, item_id) for item_id, size in sizes.items())

    def place_of(self, item_id: int, *, folder: bool) -> Optional[str]:
        """Where the library has `item_id`, as seen here: its file, or the folder of its first one."""
        path = self.file_paths.get(item_id) or next((self.file_paths[i] for i in self.owner_files.get(item_id, ())), None)
        return posixpath.dirname(_norm(path)) if path and folder else path

    def match_id(self, torrent: dict, item_id: int) -> str:
        """What an upload was matched to, in short: that torrent, where its content is and the item with its files. The
        view sends it back with what was ticked, so what goes is what was on screen."""
        files = sorted(self.file_paths[i] for i in self.owner_files.get(item_id) or [item_id] if i in self.file_paths)
        matched = json.dumps([torrent["hash"], _content(torrent), item_id, files])
        return hashlib.sha256(matched.encode()).hexdigest()[:16]

    def _fits(self, item_id: int, size: Optional[int]) -> bool:
        """A folder torrent of `size` holds all of `item_id`'s files plus at most PACK_EXTRAS_MAX of extras: a pack
        with episodes missing (or more than the library has) is not that season."""
        own = self.owner_sizes.get(item_id)
        return bool(size and own and own <= size <= own + PACK_EXTRAS_MAX)

    def _same_file(self, content: str, item_id: int) -> bool:
        try:
            return os.path.samefile(content, self.file_paths[item_id])
        except (OSError, KeyError):
            return False

    def _same_files(self, folder: str, item_id: int) -> bool:
        """Whether the pack in `folder` is made of `item_id`'s own files (_is_linked)."""
        pack = (folder, tuple(self.file_paths[i] for i in self.owner_files.get(item_id, ())))
        if self.look:
            return _is_linked(pack)
        self.packs.add(pack)
        return _PACKS_LINKED.get(pack, False)

    def item_for(self, content: str, size: Optional[int], is_folder: bool) -> tuple[Optional[int], bool]:
        """(the item, or None; whether it was only guessed by a size window, so the files may be another copy)."""
        if not is_folder:
            if ids := self.by_path.get(content):
                return _only(ids), False
            # By size alone: verified only if it is the library's very file (a hardlink), else another copy.
            item_id = _only(set(self.file_sizes.get(size or 0) or ()))
            return item_id, item_id not in (None, SEVERAL_ITEMS) and not self._same_file(content, item_id)
        # An item whose path is this very folder, or a full disc's root.
        if ids := self.by_path.get(content) or self.disc_roots.get(content):
            return _only(ids), False
        ids = {item_id for item_id in self.by_folder.get(content) or () if self._fits(item_id, size)}
        if ids or not size or content in self.by_folder:
            return _only(ids), False
        low = bisect.bisect_left(self.folder_sizes, (size - PACK_EXTRAS_MAX, -1))
        high = bisect.bisect_right(self.folder_sizes, (size, float("inf")))
        # «2019» must stand alone in the name, not inside «20190»: the key has no separators, so check the raw one.
        words = set(re.findall(r"[a-z0-9]+", posixpath.basename(content).casefold()))
        ids = {item_id for _s, item_id in self.folder_sizes[low:high]
               if self.name_marks.get(item_id) in words}
        item_id = _only(ids)
        return item_id, item_id not in (None, SEVERAL_ITEMS) and not self._same_files(content, item_id)


def _only(ids: set[int]) -> Optional[int]:
    """The one item, None for none, or SEVERAL_ITEMS when more than one match (nothing is guessed)."""
    return next(iter(ids)) if len(ids) == 1 else (SEVERAL_ITEMS if ids else None)


SEVERAL_ITEMS = -1  # item_for's answer when several items match


def _items(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    found: dict[int, dict] = {}
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start:start + _CHUNK]
        found.update((r["id"], dict(r)) for r in conn.execute(
            f"SELECT * FROM library_items WHERE id IN ({','.join('?' * len(chunk))})", chunk))
    return found


# --- Destinations ----------------------------------------------------------------------------------------------------

_ORPHAN = ("adoptada_qbit_hash IS NOT NULL AND NOT EXISTS "
           "(SELECT 1 FROM upload_jobs AS c WHERE c.copia_de_job_id = upload_jobs.id)")


def _app_uploads(conn: sqlite3.Connection) -> tuple[dict[tuple[int, str], int], set[tuple[str, str]]]:
    """({(item, tracker): its latest upload made with eMuwarr}, {(tracker, torrent id) eMuwarr uploaded}). A record of
    an upload made outside with no copy (the app stopped between recording it and queueing them) is left out: the
    report offers it again, and sending it reuses that record."""
    by_item: dict[tuple[int, str], int] = {}
    made: set[tuple[str, str]] = set()
    for r in conn.execute(
            "SELECT id, library_item_id, tracker, status, result_torrent_id FROM upload_jobs "
            f"WHERE NOT (CASE WHEN adoptada_qbit_hash IS NULL THEN 0 ELSE {_ORPHAN} END) ORDER BY id"):
        tracker_id = r["tracker"] or trackers.POR_DEFECTO
        uploaded = bool(str(r["result_torrent_id"] or "").strip())
        # A failed or cancelled job left nothing on the tracker (unless it got a torrent id): the item can still go.
        if r["library_item_id"] is not None and (uploaded or r["status"] not in ("failed", "cancelled")):
            by_item[(r["library_item_id"], tracker_id)] = r["id"]
        if uploaded:
            made.add((tracker_id, str(r["result_torrent_id"]).strip()))
    return by_item, made


def _rules(conn: sqlite3.Connection, item: dict, target: trackers.Tracker) -> Rules:
    """`target`'s rules for `item` without reading any file. A season gets the tracker's own limits (films only) and
    the language rule of each episode (season_pack.reglas_del_pack, one read of its episodes): the full check
    (rules_for_upload) reads every episode's proposal, a thousand reads for an anime pack, so the resolution and group
    limits of a pack are left to enqueuing."""
    if item.get("item_type") != "season":
        return rules_for_upload(conn, item, target.id, read_file=False)
    if reason := tracker_reason(target, {"item_type": "season"}):
        return Rules(False, reason, None)
    from .season_pack import reglas_del_pack
    return reglas_del_pack(item, target.id, conn, read_file=False)


class _Destinations:
    """Whether an item can go to each target, with the catalog and rules asked once per (item, tracker)."""

    def __init__(self, conn: sqlite3.Connection, targets: list[trackers.Tracker], items: dict[int, dict],
                 app_uploads: dict[tuple[int, str], int], your_sizes: dict[str, set[tuple[int, str]]],
                 by_content: dict[str, list[dict]]):
        self.conn, self.targets, self.items = conn, targets, items
        # What a season or an episode hangs from, up to its series.
        self.parents = _items(conn, sorted({i["parent_id"] for i in items.values() if i["parent_id"]}))
        self.parents.update(_items(conn, sorted({p["parent_id"] for p in self.parents.values() if p["parent_id"]})))
        self.app_uploads, self.your_sizes, self.by_content = app_uploads, your_sizes, by_content
        self._cache: dict[tuple[int, str], dict] = {}

    def of(self, source: str, item_id: int, size: Optional[int], name: str, content: str) -> list[dict]:
        """`name`: the upload's; one of yours on the target with the same size and name is this release (a size alone
        could be anything), the rest is left to the catalog."""
        out = []
        for target in self.targets:
            if target.id == source:
                continue
            seeded = any(seeding_qbit.announces_to(t, target.id) for t in self.by_content.get(content) or [])
            if (item_id, target.id) in self.app_uploads:
                out.append(self._entry(target, ALREADY, i18n.t("Ya hay una subida de esto a {tracker} (#{id}).",
                                                               tracker=target.nombre,
                                                               id=self.app_uploads[(item_id, target.id)])))
            elif seeded or (size and (size, name_key(name)) in self.your_sizes.get(target.id, ())):
                out.append(self._entry(target, ALREADY, i18n.t("Ya lo tienes subido a {tracker}.",
                                                               tracker=target.nombre)))
            else:
                out.append(self._judged(item_id, target))
        return out

    @staticmethod
    def _entry(target: trackers.Tracker, state: str, text: Optional[str] = None,
               search_url: Optional[str] = None, doubt: Optional[str] = None) -> dict:
        return {"tracker": target.id, "state": state, "text": text, "search_url": search_url,
                "doubts": [doubt] if doubt else []}

    def _search_url(self, item: dict, target: trackers.Tracker) -> str:
        """That tracker's own search for the title (a season's or an episode's: its series'), to look by hand at what
        it has."""
        while item["parent_id"] in self.parents:
            item = self.parents[item["parent_id"]]
        return f"{target.url.rstrip('/')}/torrents?{urlencode({'name': item['title'] or ''})}"

    def _judged(self, item_id: int, target: trackers.Tracker) -> dict:
        key = (item_id, target.id)
        if key not in self._cache:
            self._cache[key] = self._judge(self.items[item_id], target)
        return self._cache[key]

    def _judge(self, item: dict, target: trackers.Tracker) -> dict:
        comparison = emu_catalog.get_item_comparison(self.conn, item["id"], tracker=target)
        conclusion = comparison.get("conclusion") or {}
        if conclusion.get("ya_lo_tiene"):
            return self._entry(target, HAS_IT, emu_catalog.motivo_ya_lo_tiene(target))
        rules = _rules(self.conn, item, target)
        if not rules.permitido:
            # Most reasons name the tracker already.
            return self._entry(target, REFUSED, rules.motivo if target.nombre in (rules.motivo or "") else i18n.t(
                "No va a {tracker}: {motivo}", tracker=target.nombre, motivo=rules.motivo))
        if not comparison.get("available"):  # no catalog of the target read yet: whether it has it is unknown
            return self._entry(target, REVIEW, i18n.t("No se sabe si {tracker} ya la tiene: búscala antes de subirla.",
                                                      tracker=target.nombre), self._search_url(item, target),
                               "no_catalog")
        if conclusion.get("nivel") in _UNSETTLED:
            return self._entry(target, REVIEW, i18n.t("En {tracker}: {texto}", tracker=target.nombre,
                                                      texto=conclusion["texto"]), self._search_url(item, target),
                               conclusion["nivel"])
        return self._entry(target, POSSIBLE)


# --- The report ------------------------------------------------------------------------------------------------------

def _your_uploads(conn: sqlite3.Connection, tracker: trackers.Tracker) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT torrent_id, nombre, tamano FROM emu_mis_torrents WHERE tracker = ? ORDER BY torrent_id DESC",
        (tracker.id,))]


GUESSED_FOLDER = N_("Reconocida solo por el tamaño y el nombre: comprueba que es el mismo release que el de la biblioteca.")
GUESSED_FILE = N_("Reconocida solo por el tamaño: comprueba que es el mismo release que el de la biblioteca.")
MOVIE_FOLDER = N_("Es una película en una carpeta: de momento solo se llevan a otros trackers las de un fichero, "
                  "los discos completos y las temporadas.")
SYMLINK = N_("qBittorrent lo siembra desde un enlace simbólico ({path}) fuera de la carpeta de subidas, y una subida no "
             "arranca desde ahí.")


def _unverified(destination: dict, why: str) -> dict:
    """A folder matched only by its size and name may hold another copy than the library's, whose languages and
    quality the advice used: what looked possible becomes something to check, and what was to check has one more
    thing. A refusal or «it has it» keeps its own sentence, which says what it was judged on."""
    if destination["state"] not in (POSSIBLE, REVIEW):
        return destination
    return {**destination, "state": REVIEW, "doubts": [*destination["doubts"], "guessed"], "text": " ".join(x for x in (destination["text"], i18n.t(why)) if x)}


def _row(source: trackers.Tracker, upload: dict, state: str, *, torrent: Optional[dict] = None,
         item: Optional[dict] = None, destinations: Optional[list[dict]] = None, reason: Optional[str] = None,
         **values: Any) -> dict:
    reason = reason or _REASONS.get(state)
    return {
        "source": source.id, "torrent_id": upload["torrent_id"], "name": upload["nombre"], "size": upload["tamano"],
        "url": f"{source.url.rstrip('/')}/torrents/{upload['torrent_id']}",
        "state": state, "reason": i18n.t(reason, **values) if reason else None,
        "hash": torrent["hash"] if torrent else None, "path": _content(torrent) if torrent else None,
        "item_id": item["id"] if item else None, "item_title": item["title"] if item else None,
        "item_type": item["item_type"] if item else None, "item_year": item["year"] if item else None,
        "poster_url": item["poster_url"] if item else None, "destinations": destinations or [],
    }


def other_trackers(conn: sqlite3.Connection) -> bool:
    """Whether some upload of yours could go to another tracker, by where they are: one that can be uploaded to, and
    uploads (made with eMuwarr, or in a last reading) on a different one, even paused or without its key now."""
    targets = {tracker.id for tracker in upload_targets(conn)}
    if not targets:
        return False
    sources = {r[0] for r in conn.execute(
        "SELECT DISTINCT tracker FROM upload_jobs WHERE status = 'completed' AND result_torrent_id IS NOT NULL")}
    sources |= {tracker.id for tracker in trackers.TRACKERS.values() if tracker.id not in sources
                and my_torrents.reading_of(conn, tracker)
                and conn.execute("SELECT 1 FROM emu_mis_torrents WHERE tracker = ? LIMIT 1", (tracker.id,)).fetchone()}
    return any(source != target for source in sources for target in targets)


def report(conn: sqlite3.Connection, *, only: Optional[set[tuple[str, int]]] = None) -> dict[str, Any]:
    """Your uploads on each tracker made outside eMuwarr, matched to qBittorrent and the library, and where each could
    also go. {qbit_available, message, sources, targets, ready_by_target, notices, rows}; see the module docstring.
    `only`: just these (tracker, torrent id), as `also_upload` asks; the counts then cover only them, and a pack's files
    are looked at now instead of in the background."""
    targets = upload_targets(conn)
    notices: list[str] = []
    sources = []
    readable = trackers.with_key(conn)
    for tracker in trackers.TRACKERS.values():
        reading = my_torrents.reading_of(conn, tracker)
        if reading:
            # Paused, or without its key now: qBittorrent still seeds those uploads, so they can go to other trackers.
            sources.append((tracker, reading))
        elif tracker in readable:
            notices.append(i18n.t("Aún no se han leído tus subidas de {tracker}: lo hace la tarea «Leer tus subidas».",
                                  tracker=tracker.nombre))
    torrents, message = seeding_qbit.torrent_list(conn)
    empty = {"qbit_available": torrents is not None, "message": message, "sources": [], "targets": targets,
             "ready_by_target": {}, "notices": notices, "not_read_now": [], "rows": []}
    if torrents is None or not sources:
        return empty

    indexes = _torrent_indexes(torrents)
    library = _Library(conn, look=only is not None)
    app_by_item, app_made = _app_uploads(conn)
    uploads = {tracker.id: _your_uploads(conn, tracker) for tracker, _r in sources}
    your_sizes = {tracker_id: {(u["tamano"], name_key(u["nombre"])) for u in rows if u["tamano"]}
                  for tracker_id, rows in uploads.items()}
    size_counts = {tracker_id: Counter(u["tamano"] for u in rows if u["tamano"]) for tracker_id, rows in uploads.items()}
    pair_counts = {tracker_id: Counter((u["tamano"] or None, name_key(u["nombre"])) for u in rows)
                   for tracker_id, rows in uploads.items()}
    # One with no size is looked for by its name alone: a torrent of that name with the size of another of your
    # uploads of that name may be that one's.
    sized_by_name: dict[str, dict[str, set]] = {}
    for tracker_id, rows in uploads.items():
        for u in rows:
            if u["tamano"]:
                sized_by_name.setdefault(tracker_id, {}).setdefault(name_key(u["nombre"]), set()).add(u["tamano"])

    # First pass: torrent and item of each upload; the items are then read in one go.
    matched: list[tuple] = []
    summaries = []
    for tracker, reading in sources:
        summary = {"tracker": tracker.id, "name": tracker.nombre, "read_at": reading["leido_at"], "uploads": 0, "made_with_app": 0,
                   "in_qbit": 0, "matched": 0, "ready": 0}
        summaries.append(summary)
        for upload in uploads[tracker.id]:
            if only is not None and (tracker.id, upload["torrent_id"]) not in only:
                continue
            summary["uploads"] += 1
            if (tracker.id, str(upload["torrent_id"])) in app_made:
                summary["made_with_app"] += 1  # «Subir también a…» already offers it
                continue
            torrent, ambiguous = find_torrent(
                upload, tracker.id, indexes, twins=size_counts[tracker.id][upload["tamano"]] if upload["tamano"] else 1,
                namesakes=pair_counts[tracker.id][(upload["tamano"] or None, name_key(upload["nombre"]))],
                sized_namesakes=frozenset() if upload["tamano"] else frozenset(
                    sized_by_name.get(tracker.id, {}).get(name_key(upload["nombre"]), ())),
                sizeless_namesake=bool(upload["tamano"]) and pair_counts[tracker.id][(None, name_key(upload["nombre"]))] > 0)
            if torrent is None:
                matched.append((tracker, upload, AMBIGUOUS if ambiguous else NO_TORRENT, None, None, {}))
                continue
            summary["in_qbit"] += 1
            if not seeding_qbit.is_whole(torrent):
                matched.append((tracker, upload, INCOMPLETE, torrent, None, {
                    "status": i18n.t(seeding_qbit.estado_de(torrent)[1]).lower(),
                    "pct": int((torrent["progress"] or 0) * 100)}))
                continue
            content = _content(torrent)
            if not os.path.exists(content):
                matched.append((tracker, upload, UNREACHABLE, torrent, None, {"path": content}))
                continue
            if os.path.islink(content.rstrip("/")) and not in_uploads_folder(content):
                # An upload never starts from a symlink outside the uploads folder (consultas: the launch checks).
                matched.append((tracker, upload, UNREACHABLE, torrent, None, {"path": content, "reason": SYMLINK}))
                continue
            is_folder = os.path.isdir(content)
            item_id, guessed = library.item_for(content, torrent.get("total_size") or upload["tamano"], is_folder)
            if item_id is None or item_id == SEVERAL_ITEMS:
                matched.append((tracker, upload, NO_ITEM, torrent, None,
                                {"reason": _REASONS[_SEVERAL_ITEMS]} if item_id == SEVERAL_ITEMS else {}))
                continue
            matched.append((tracker, upload, READY, torrent, item_id, {
                "guessed": (GUESSED_FOLDER if is_folder else GUESSED_FILE) if guessed else None,
                "folder": is_folder and content not in library.disc_roots
                and _norm(content) not in library.disc_roots}))

    _check_packs_later(library.packs)
    items = _items(conn, sorted({m[4] for m in matched if m[4] is not None}))
    destinations = _Destinations(conn, targets, items, app_by_item, your_sizes, indexes["content"])
    by_source = {s["tracker"]: s for s in summaries}
    ready_by_target: dict[str, int] = {}
    rows = []
    for tracker, upload, state, torrent, item_id, values in matched:
        guessed = values.pop("guessed", None)
        folder = values.pop("folder", False)
        item = items.get(item_id) if item_id is not None else None
        if state == READY and item is None:
            state = NO_ITEM  # deleted meanwhile
        found = []
        if state == READY and folder and item["item_type"] == "movie":
            by_source[tracker.id]["matched"] += 1
            rows.append(_row(tracker, upload, NOWHERE, torrent=torrent, item=item, reason=MOVIE_FOLDER))
            continue
        if state == READY:
            by_source[tracker.id]["matched"] += 1
            found = destinations.of(tracker.id, item["id"], torrent.get("total_size") or upload["tamano"],
                                    upload["nombre"], _content(torrent))
            if guessed:
                found = [_unverified(d, guessed) for d in found]
            open_to = [d["tracker"] for d in found if d["state"] in (POSSIBLE, REVIEW)]
            if open_to:
                by_source[tracker.id]["ready"] += 1
                for tracker_id in open_to:
                    ready_by_target[tracker_id] = ready_by_target.get(tracker_id, 0) + 1
            else:
                state = NOWHERE
        rows.append(_row(tracker, upload, state, torrent=torrent, item=item, destinations=found, **values))
        # What to compare it with by hand when the match was only a guess.
        rows[-1]["library_path"] = library.place_of(item["id"], folder=item["item_type"] == "season") \
            if guessed and item is not None else None
        # Internal (the API leaves it out): the library's files were these very files, not just of their size.
        rows[-1]["linked"] = state in (READY, NOWHERE) and item is not None and not guessed
        rows[-1]["match"] = library.match_id(torrent, item["id"]) if item is not None else None
    rows.sort(key=lambda r: (_ORDER.index(r["state"]), r["source"], name_key(r["name"])))
    notices += [i18n.t("Sin catálogo local de {tracker}: no se ha mirado si ya lo tiene.", tracker=t.nombre)
                for t in targets if ready_by_target.get(t.id) and not emu_catalog.catalogo_leido(conn, t)]
    keyed = {tracker.id for tracker in readable}
    not_read_now = [s["name"] for s in summaries if s["tracker"] not in keyed and s["uploads"] > s["made_with_app"]]
    return {**empty, "sources": summaries, "ready_by_target": ready_by_target, "notices": notices,
            "not_read_now": not_read_now, "rows": rows}


# --- Adoption: «Subir también a…» from an upload made outside eMuwarr -----------------------------------------------------

def _existing_source(conn: sqlite3.Connection, source: str, torrent_id: int, *,
                     orphans: bool = True) -> Optional[int]:
    """The completed upload eMuwarr already has of that torrent (made with it, or adopted before), if any.
    `orphans=False`: not a record of one made outside that has no copy yet (_app_uploads)."""
    row = conn.execute(
        "SELECT id FROM upload_jobs WHERE tracker = ? AND TRIM(result_torrent_id) = ? AND status = 'completed' "
        "AND library_item_id IS NOT NULL AND prepared_path IS NOT NULL "
        f"{'' if orphans else f'AND NOT (CASE WHEN adoptada_qbit_hash IS NULL THEN 0 ELSE {_ORPHAN} END) '}"
        "ORDER BY id DESC LIMIT 1", (source, str(torrent_id))).fetchone()
    return row["id"] if row else None


CREATED, REUSED, IN_UPLOADS, CHANGED = "created", "reused", "in_uploads", "changed"

# How many requests of this process (the only one, AGENTS.md) are between recording each adopted upload and settling
# it. Two can adopt the same one, even with the same values: only the last to finish may delete it, so neither takes it
# away from the other. The lock goes with the write that creates, reuses or deletes the record.
_ADOPTING: Counter[int] = Counter()
_ADOPTING_LOCK = threading.Lock()


def _done_adopting(job_id: int) -> bool:
    """One request stops using that record; whether another one still does. Called with _ADOPTING_LOCK held."""
    _ADOPTING[job_id] -= 1
    if _ADOPTING[job_id] > 0:
        return True
    del _ADOPTING[job_id]
    return False


def _adopt_row(conn: sqlite3.Connection, row: dict, *,
               state: Optional[dict] = None) -> tuple[Optional[int], str, Optional[str]]:
    """Records `row` (a READY one of the report) as a completed upload to its tracker, so «Subir también a…» can start
    from it: its file is the content qBittorrent seeds, used where it is (no link, nothing is touched or moved), and
    its name on the other trackers is the one it has on its own (_titulo_de_la_copia; eMuwarez gets its nomenclature).
    The row is told apart by `adoptada_qbit_hash`, dated when it went up to that tracker (no date when the tracker
    gave none; it never counts as uploaded today) and keeps the fingerprints of the library's files, taken only while
    they are still what qBittorrent seeds (a copy is refused once they are replaced). Checked again in the same
    transaction, so two requests at once record it once; a record of it with no copy yet is brought up to this row
    (another torrent, path or item may have been matched since), one with a copy is left alone.
    Returns (its id or None, CREATED/REUSED/IN_UPLOADS/CHANGED, why when it is None). `state` gets id → the record's
    upload_queue._COPY_SOURCE_STATE as this call left it, read in the same transaction: the version this request
    copies from (another request may adopt it again before then). With CREATED or REUSED the caller has to call
    _settle_adopted once (_ADOPTING)."""
    from datetime import datetime, timezone

    from .upload_queue import library_fingerprints
    source = trackers.obtener(row["source"])
    prints, differs = library_fingerprints(conn, row["item_id"], row["path"], row["item_type"] == "season",
                                           linked=row.get("linked", False))
    if differs:
        return None, CHANGED, i18n.t(
            "La biblioteca ya no tiene lo que siembra qBittorrent ({files}): vuelve a abrir el informe.",
            files=", ".join(differs[:3]) + ("…" if len(differs) > 3 else ""))
    uploaded = conn.execute("SELECT subido_at FROM emu_mis_torrents WHERE tracker = ? AND torrent_id = ?",
                            (source.id, row["torrent_id"])).fetchone()
    now = datetime.now(timezone.utc).isoformat()
    when = uploaded["subido_at"] if uploaded else None
    snapshot = (row["item_id"], row["name"], row["path"], row["path"], row["path"], row["url"],
                json.dumps({"title": row["name"]}, ensure_ascii=False), row["hash"].lower(), prints)
    conn.commit()
    with _ADOPTING_LOCK:
        job_id, status = _record_adopted(conn, row, source, snapshot, when, now, state)
        if status != IN_UPLOADS:
            _ADOPTING[job_id] += 1
    return job_id, status, None


def _record_adopted(conn: sqlite3.Connection, row: dict, source: trackers.Tracker, snapshot: tuple,
                    when: Optional[str], now: str, state: Optional[dict]) -> tuple[int, str]:
    """_adopt_row's transaction: creates the record, or brings the one without copies up to date."""
    from .upload_queue import _COPY_SOURCE_STATE
    prior_isolation = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        job_id = _existing_source(conn, source.id, row["torrent_id"])
        if job_id is None:
            job_id = conn.execute(
                "INSERT INTO upload_jobs (library_item_id, title, path, source_path, prepared_path, result_url, "
                "uploadrr_command_json, adoptada_qbit_hash, huellas_preparacion_json, status, stage, tracker, "
                "result_torrent_id, torrent_subido, created_at, updated_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', 'completed', ?, ?, 1, ?, ?, ?)",
                (*snapshot, source.id, str(row["torrent_id"]), when or now, when or now, when)).lastrowid
            status = CREATED
        else:
            # Only a record nothing copies yet takes the new match; one with a copy is in Subidas.
            status = REUSED if conn.execute(
                "UPDATE upload_jobs SET library_item_id = ?, title = ?, path = ?, source_path = ?, prepared_path = ?, "
                "result_url = ?, uploadrr_command_json = ?, adoptada_qbit_hash = ?, huellas_preparacion_json = ?, "
                "finished_at = COALESCE(?, finished_at) "
                f"WHERE id = ? AND {_ORPHAN}", (*snapshot, when, job_id)).rowcount else IN_UPLOADS
        if state is not None and status != IN_UPLOADS:
            state[job_id] = tuple(conn.execute(f"SELECT {', '.join(_COPY_SOURCE_STATE)} FROM upload_jobs WHERE id = ?",
                                               (job_id,)).fetchone())
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.isolation_level = prior_isolation
    return job_id, status


def adopted_of(conn: sqlite3.Connection, job: dict) -> Optional[dict]:
    """The record of an upload made outside eMuwarr that `job` (a completed upload) seeds from: itself, or the one its
    chain of «Subir también a…» copies started from (upload_queue.adopted_ancestor_id). None for one made with
    eMuwarr, even of the same file."""
    from .upload_queue import adopted_ancestor_id
    if job.get("adoptada_qbit_hash"):
        return job
    if job.get("id") is None or (found_id := adopted_ancestor_id(conn, job["id"])) is None:
        return None
    found = conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (found_id,)).fetchone()
    return dict(found) if found else None


def already_yours_on(conn: sqlite3.Connection, job: dict, tracker_id: str,
                     memo: Optional[dict] = None) -> Optional[str]:
    """For a completed upload that seeds an upload made outside eMuwarr (adopted_of), why it is already on
    `tracker_id` by the report's own checks, which «Subir también a…» doesn't have: a torrent of that same content
    qBittorrent announces to it, or one of your uploads there with the size and name of the one made outside. None
    otherwise, and for one made with eMuwarr (its uploads are in the app). `memo`: one dict for a whole request that
    asks about many uploads and trackers, so each upload's record is looked up once and qBittorrent's list is indexed
    by content once, not walked again for every pair."""
    memo = {} if memo is None else memo
    key = ("adopted", job.get("id"))
    if job.get("id") is None or key not in memo:
        memo[key] = adopted_of(conn, job)
    adopted = memo[key]
    if adopted is None:
        return None
    target = trackers.obtener(tracker_id)
    said = i18n.t("Ya lo tienes subido a {tracker}.", tracker=target.nombre)
    if "seeded" not in memo:
        torrents, _message = seeding_qbit.torrent_list(conn)
        seeded: dict[str, list[dict]] = {}
        for t in torrents or ():
            if (content := _norm(_content(t))):
                seeded.setdefault(content, []).append(t)
        memo["seeded"] = seeded
    if any(seeding_qbit.announces_to(t, target.id) for t in memo["seeded"].get(_norm(adopted["prepared_path"]), ())):
        return said
    own_key = ("own", adopted.get("id"))
    if adopted.get("id") is None or own_key not in memo:
        torrent_id = str(adopted["result_torrent_id"] or "").strip()
        own = conn.execute("SELECT nombre, tamano FROM emu_mis_torrents WHERE tracker = ? AND torrent_id = ?",
                           (adopted["tracker"] or trackers.POR_DEFECTO, int(torrent_id))).fetchone() \
            if torrent_id.isdecimal() else None
        memo[own_key] = (own["tamano"], name_key(own["nombre"])) if own and own["tamano"] else None
    if memo[own_key] is None:
        return None
    # Your uploads on the target by size, read once per target (its key is the tracker, not the size).
    mine_key = ("mine", target.id)
    if mine_key not in memo:
        mine: dict[int, set[str]] = {}
        # Only a reading of the account set now: one of another user (the key changed since) says nothing about yours.
        if my_torrents.reading_of(conn, target) is not None:
            for r in conn.execute("SELECT nombre, tamano FROM emu_mis_torrents WHERE tracker = ?", (target.id,)):
                if r["tamano"]:
                    mine.setdefault(r["tamano"], set()).add(name_key(r["nombre"]))
        memo[mine_key] = mine
    size, key = memo[own_key]
    return said if key in memo[mine_key].get(size, ()) else None


def _settle_adopted(conn: sqlite3.Connection, job_id: int, row: dict, queued: bool,
                    state: Optional[tuple] = None) -> bool:
    """After «Subir también a…» ran for a row `_adopt_row` created or brought up to date: with a copy queued it stays,
    with a line that says where it came from (once per content, though two requests can both settle it); with none
    (its checks blocked them all: the torrent not whole, an `und` track…) it is deleted, so nothing stands in Subidas
    for an upload the app never handled and the report offers it again; unless a copy of it exists (`copia_de_job_id`,
    checked in the same transaction) or another request that adopted it too hasn't finished (_ADOPTING): the last one
    settles it. `state`, _adopt_row's: the line is about what this request adopted, so it isn't written once another
    request put other content in the record. The line is only a note: failing to write it is logged, never raised (the
    copies are queued already). Returns whether the record stays: with no copy, another request
    that still uses it can delete it at any moment."""
    from .events import EVENT_UPLOAD_STATUS, publish
    from .upload_execution import append_upload_log
    from .upload_queue import _COPY_SOURCE_STATE
    try:
        # BEGIN IMMEDIATE can't open inside a transaction a caller left. Before the lock: whoever has it may be waiting
        # for that transaction.
        conn.commit()
    except BaseException:
        with _ADOPTING_LOCK:
            _done_adopting(job_id)
        raise
    prior = conn.isolation_level
    conn.isolation_level = None
    deleted = False
    with _ADOPTING_LOCK:
        others = _done_adopting(job_id)
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = conn.execute(f"SELECT {', '.join(_COPY_SOURCE_STATE)} FROM upload_jobs "
                               "WHERE id = ? AND adoptada_qbit_hash IS NOT NULL", (job_id,)).fetchone()
            copied = conn.execute("SELECT 1 FROM upload_jobs WHERE copia_de_job_id = ? LIMIT 1", (job_id,)).fetchone()
            if now is not None and not queued and not copied and not others:
                # Its own lines first: they point at it.
                conn.execute("DELETE FROM upload_job_logs WHERE upload_job_id = ?", (job_id,))
                conn.execute("DELETE FROM upload_artifacts WHERE upload_job_id = ?", (job_id,))
                conn.execute("DELETE FROM upload_jobs WHERE id = ?", (job_id,))
                deleted = True
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.isolation_level = prior
    if deleted:  # a page that read it meanwhile drops it
        publish(EVENT_UPLOAD_STATUS, {"job_id": job_id})
    if now is None or not (queued or copied):  # deleted here, or by the last of the other requests
        return False
    if state is not None and tuple(now) != tuple(state):
        return True
    try:
        with _SETTLE_LOCK:  # one process (CLAUDE.md): two requests settling it at once write the line once
            # Once per content: a record reused with another torrent's content says so again.
            if conn.execute("SELECT 1 FROM upload_job_logs WHERE upload_job_id = ? AND instr(message, ?) > 0 LIMIT 1",
                            (job_id, f"({row['path']})")).fetchone():
                return True  # already settled by another request
            append_upload_log(job_id, "info", i18n.t(
                "Subida hecha fuera de eMuwarr ({tracker}, torrent {id}): se añade para subirla también a otros "
                "trackers con el contenido que siembra qBittorrent ({path}), sin tocarlo.",
                tracker=trackers.obtener(row["source"]).nombre, id=row["torrent_id"], path=row["path"]),
                stream="system", conn=conn)
    except Exception:
        logger.exception("Subida %s hecha fuera de eMuwarr: no se pudo apuntar de dónde viene", job_id)
        if conn.in_transaction:
            conn.rollback()
        return True
    publish(EVENT_UPLOAD_STATUS, {"job_id": job_id, "status": "completed", "stage": "completed"})
    return True


def _result(source: str, torrent_id: int, tracker_id: str, status: str = "blocked", *, job_id: Optional[int] = None,
            new_job_id: Optional[int] = None, reason: Optional[str] = None) -> dict:
    return {"source": source, "torrent_id": torrent_id, "tracker": tracker_id, "status": status, "job_id": job_id,
            "nuevo_job_id": new_job_id, "motivo": reason}


class Pick(NamedTuple):
    """What the view had on screen for an upload when it was sent: its trackers, each with the doubts it showed (the
    destination's `doubts`), and what it was matched to (the row's `match`)."""
    trackers: dict[str, list[str]]
    match: str


CHANGED_SINCE = N_("Ha cambiado desde que la marcaste: mírala otra vez en la lista y vuelve a marcarla.")


def also_upload(conn: sqlite3.Connection, uploads: list[tuple[str, int]], tracker_ids: list[str],
                batch_id: Optional[str] = None, *, picks: Optional[dict[tuple[str, int], Pick]] = None) -> dict:
    """«Subir también a…» for uploads made outside eMuwarr, chosen in the report: each (tracker, torrent id) of
    `uploads` that the report still finds ready is recorded as a completed upload (_adopt_row) and goes, with the same
    pieces, to each tracker of `tracker_ids` its row offers (possible or to review); every other pair is skipped with
    the report's reason. Nothing is recorded for one that goes nowhere. All go as one batch (also_upload.also_upload);
    with `batch_id`, the one of an earlier request (the window sends more than MAX_BATCH_ITEMS in several).
    `picks`: what each upload was sent with. It goes only to its own trackers and only while it is still what was on
    screen: matched to something else since, or with a doubt it didn't show, it is skipped and has to be ticked again.
    Returns {lote_id, encolados, saltados, resultados}, a result per (upload, tracker). Raises AlsoUploadRejected,
    with nothing recorded, when something would fail them all (a tracker without its key, an empty request)."""
    from . import also_upload as also
    from .batches import MAX_BATCH_ITEMS, new_batch_id
    from .upload_queue import pack_names_missing
    from .uploadrr_contract import get_allowed_roots, path_within_allowed_roots

    uploads = list(dict.fromkeys((str(s), int(i)) for s, i in uploads))
    tracker_ids = list(dict.fromkeys(tracker_ids))
    # Where each upload is to go: never its own tracker.
    wanted_by = {key: [t for t in (picks[key].trackers if picks else tracker_ids) if t != key[0]] for key in uploads}
    if not uploads or not tracker_ids:
        raise also.AlsoUploadRejected([i18n.t("Elige al menos una subida y un tracker.")])
    if len(uploads) > MAX_BATCH_ITEMS:
        raise also.AlsoUploadRejected([i18n.t("Como mucho {n} subidas a la vez.", n=MAX_BATCH_ITEMS)])
    unknown = sorted({s for s, _i in uploads if s not in trackers.TRACKERS})
    if unknown:
        raise also.AlsoUploadRejected([i18n.t("Tracker desconocido: {tracker}.", tracker=repr(s)) for s in unknown])
    unable = {t: m for t in tracker_ids if (m := trackers.motivo_para_no_subir(conn, t))}
    if unable and all(t in unable for wanted in wanted_by.values() for t in wanted):
        raise also.AlsoUploadRejected(list(unable.values()))

    if not any(wanted_by.values()):
        raise also.AlsoUploadRejected([i18n.t("Elige un tracker distinto del de esas subidas.")])

    results = [_result(*key, t, reason=unable[t]) for key, wanted in wanted_by.items() for t in wanted if t in unable]
    wanted_by = {key: [t for t in wanted if t not in unable] for key, wanted in wanted_by.items()}
    # Source job → the trackers it goes to.
    plan: dict[int, tuple[tuple[str, int], list[str]]] = {}
    pending: set[tuple[str, int]] = set()
    for source, torrent_id in uploads:
        job_id = _existing_source(conn, source, torrent_id, orphans=False)
        if job_id is None:  # (one recorded without copies is offered again, and _adopt_row reuses it)
            pending.add((source, torrent_id))
            continue
        # The report no longer lists it, so it can't say where it may go: «Subir también a…» in Subidas does.
        reason = i18n.t("Ya está en Subidas (#{id}): llévala a otros trackers desde allí, con «Subir también a…».",
                        id=job_id)
        results += [_result(source, torrent_id, t, job_id=job_id, reason=reason)
                    for t in wanted_by[(source, torrent_id)]]
    rows = {(r["source"], r["torrent_id"]): r for r in report(conn, only=pending)["rows"]} if pending else {}
    allowed_roots = get_allowed_roots(conn)
    to_adopt: list[tuple[dict, list[str]]] = []
    for key in sorted(pending):
        source, torrent_id = key
        row = rows.get(key)
        wanted = wanted_by[key]
        if row is None or row["state"] not in (READY, NOWHERE):  # NOWHERE: each tracker's own reason below
            reason = (row or {}).get("reason") or i18n.t(
                "Ya no está entre tus subidas leídas de {tracker}, o qBittorrent no responde.",
                tracker=trackers.obtener(source).nombre)
            results += [_result(source, torrent_id, t, reason=reason) for t in wanted]
            continue
        if picks and row["state"] == READY and picks[key].match != row["match"]:
            results += [_result(source, torrent_id, t, reason=i18n.t(CHANGED_SINCE)) for t in wanted]
            continue
        if not path_within_allowed_roots(row["path"], allowed_roots):
            reason = i18n.t("Su contenido ({path}) está fuera de los allowed_roots configurados.", path=row["path"])
            results += [_result(source, torrent_id, t, reason=reason) for t in wanted]
            continue
        if row["item_type"] == "season" and (missing := pack_names_missing(conn, row["item_id"], row["path"])):
            reason = i18n.t("En la carpeta no se reconoce por su SxxEyy: {files}.", files=", ".join(missing[:3]) + (
                "…" if len(missing) > 3 else ""))
            results += [_result(source, torrent_id, t, reason=reason) for t in wanted]
            continue
        destinations = {d["tracker"]: d for d in row["destinations"]}
        go = []
        for t in wanted:
            d = destinations.get(t)
            if d and picks and not set(d["doubts"]) <= set(picks[key].trackers[t]):
                results.append(_result(source, torrent_id, t, reason=i18n.t(CHANGED_SINCE)))
            elif d and d["state"] in (POSSIBLE, REVIEW):
                go.append(t)
            else:  # a NOWHERE row without destinations (a movie folder) says why in its own reason
                results.append(_result(source, torrent_id, t, reason=(d or {}).get("text") or (
                    None if row["destinations"] else row["reason"]) or i18n.t(
                    "No va a {tracker}.", tracker=trackers.obtener(t).nombre)))
        if go:
            to_adopt.append((row, go))
    created: dict[int, dict] = {}
    adopted: dict[int, tuple] = {}  # the version of each record this request adopted (_adopt_row's `state`)
    try:
        for row, go in to_adopt:
            job_id, status, why = _adopt_row(conn, row, state=adopted)
            if status in (CHANGED, IN_UPLOADS):  # (another request queued a copy of it meanwhile)
                why = why or i18n.t("Ya está en Subidas (#{id}): llévala a otros trackers desde allí, con «Subir "
                                    "también a…».", id=job_id)
                results += [_result(row["source"], row["torrent_id"], t, job_id=job_id, reason=why) for t in go]
                continue
            plan[job_id] = ((row["source"], row["torrent_id"]), go)
            created[job_id] = row  # CREATED or REUSED: a record this request stands for

        pairs = sum(len(go) for _key, go in plan.values())
        batch_id = batch_id or (new_batch_id() if pairs > 1 else None)
        # «Subir también a…» crosses its job ids with its trackers: one call per set of trackers.
        groups: dict[tuple[str, ...], list[int]] = {}
        for job_id, (_key, go) in plan.items():
            if go:
                groups.setdefault(tuple(go), []).append(job_id)
        for go, job_ids in groups.items():
            partial: list[dict] = []
            writes: dict[tuple[int, str], tuple[int, bool]] = {}
            try:
                outcome = also.also_upload(conn, job_ids, list(go), batch_id, partial=partial, writes=writes,
                                           expected={j: adopted[j] for j in job_ids if j in adopted})
            except also.AlsoUploadRejected as e:  # checked above; only if something changed meanwhile
                results += [_result(*plan[j][0], t, job_id=j, reason=" ".join(e.args[0])) for j in job_ids for t in go]
                continue
            except Exception as e:
                # One group failing halfway (qBittorrent, a file, a bug) doesn't take the others down, nor hide what
                # it already decided: each copy is committed as it is written and each result kept in `partial`.
                # Only the pairs it never reached take the error; the records with no copy go below like any other.
                logger.exception("«Subir también a…» de subidas hechas fuera: falló un grupo (%s)", ", ".join(go))
                if conn.in_transaction:
                    conn.rollback()
                outcome = {"resultados": partial}
                reached = {(r["job_id"], r["tracker"]) for r in partial}
                reason = i18n.t("No se pudo encolar por un error inesperado: {error}", error=texto_de_error(e) or type(e).__name__)
                for j in job_ids:
                    for t in go:
                        if (j, t) in reached:
                            continue
                        # A copy this call wrote (and committed) before the error, without its result: queued once
                        # its thread started, whatever it did next; one whose thread never started (_lanzar_trabajo
                        # fails it) keeps its id and the reason.
                        new_id, started = writes.get((j, t), (None, False))
                        results.append(_result(*plan[j][0], t, "queued" if started else "blocked", job_id=j,
                                               new_job_id=new_id, reason=None if started else reason))
            for r in outcome["resultados"]:
                (source, torrent_id), _go = plan[r["job_id"]]
                results.append(_result(source, torrent_id, r["tracker"], r["status"], job_id=r["job_id"],
                                       new_job_id=r["nuevo_job_id"], reason=r["motivo"]))
    except BaseException:
        # Something failed halfway: what this request recorded and nothing copies yet goes (_settle_adopted keeps one
        # another request's copy uses), so no completed upload stands for nothing.
        if conn.in_transaction:
            conn.rollback()
        for job_id, row in created.items():
            try:
                _settle_adopted(conn, job_id, row, queued=False, state=adopted.get(job_id))
            except Exception:  # the first error is the one to report
                pass
        raise
    for job_id, row in created.items():
        queued = any(r["job_id"] == job_id and r["status"] == "queued" for r in results)
        try:
            stays = _settle_adopted(conn, job_id, row, queued, state=adopted.get(job_id))
        except Exception:
            # (the write lock held past busy_timeout, say) The copies are queued: the results still go back, and a
            # record left unsettled is offered again by the report or stands in Subidas with its copies.
            logger.exception("Subida %s hecha fuera de eMuwarr: no se pudo cerrar su registro", job_id)
            if conn.in_transaction:
                conn.rollback()
            stays = queued
        if not stays:  # the results don't point at it
            for r in results:
                if r["job_id"] == job_id:
                    r["job_id"] = None
    enqueued = sum(1 for r in results if r["status"] == "queued")
    return {"lote_id": batch_id if enqueued else None, "encolados": enqueued, "saltados": len(results) - enqueued,
            "resultados": results}


__all__ = ["report", "find_torrent", "name_key", "also_upload", "adopted_of", "already_yours_on", "PACK_EXTRAS_MAX"]
