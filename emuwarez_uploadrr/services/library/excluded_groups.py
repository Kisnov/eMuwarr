"""Other trackers' release groups that forbid re-uploading their releases (Ajustes → Otros → Peticiones): their
copies are never recommended for upload and are hidden from the library list."""
from __future__ import annotations

import sqlite3
from itertools import product

from ..settings import leer_ajuste


def _sqlite_spellings(group: str) -> set[str]:
    """What SQLite's LOWER() can return for `group` in any case: it lowers ASCII only, so every non-ASCII letter
    may come back upper or lower (ÑáTEAM → Ñáteam)."""
    options = [{c} if c.isascii() else {c.lower(), c.upper()} for c in group]
    return {"".join(p) for p in product(*options)}


def excluded_groups(conn: sqlite3.Connection) -> set[str]:
    """The excluded groups, lowercased (not casefolded: SQLite keeps ß); empty with the filter off."""
    if not leer_ajuste(conn, "requests_exclude_groups"):
        return set()
    return {g.strip().lower() for g in leer_ajuste(conn, "requests_excluded_groups").split(",") if g.strip()}


def _in_groups(column: str, groups: set[str]) -> tuple[str, list]:
    spellings = sorted({v for g in groups for v in _sqlite_spellings(g)})
    return f"LOWER(COALESCE({column}, '')) IN ({','.join('?' * len(spellings))})", spellings


def _episodes_on_disk(row: str, condition: str) -> str:
    """EXISTS: an episode of `row` (a season, or a series through its seasons) that is on disk and meets `condition`
    (on alias `d`)."""
    return f"""EXISTS (SELECT 1 FROM library_items d WHERE d.item_type = 'episode'
        AND (d.parent_id = {row}.id OR d.parent_id IN (SELECT s.id FROM library_items s WHERE s.parent_id = {row}.id))
        AND d.local_status IN ('Disponible', 'Subiendo', 'Subido') AND {condition})"""


def has_excluded_copy_sql(row: str, groups: set[str]) -> tuple[str, list]:
    """A movie or episode from an excluded group, or a season or series with an episode on disk from one (its pack
    would carry it). Needs a non-empty `groups`."""
    own, params = _in_groups(f"{row}.release_group", groups)
    episode, _ = _in_groups("d.release_group", groups)
    return (f"(CASE WHEN {row}.item_type IN ('series', 'season') THEN {_episodes_on_disk(row, episode)} "
            f"ELSE {own} END)", params * 2)


def hidden_sql(row: str, groups: set[str]) -> tuple[str, list]:
    """Hidden from the library: a movie or episode from an excluded group, or a season or series whose episodes on
    disk all come from one. Needs a non-empty `groups`."""
    own, params = _in_groups(f"{row}.release_group", groups)
    episode, _ = _in_groups("d.release_group", groups)
    return (f"(CASE WHEN {row}.item_type IN ('series', 'season') THEN {_episodes_on_disk(row, episode)} "
            f"AND NOT {_episodes_on_disk(row, f'NOT {episode}')} ELSE {own} END)", params * 3)
