"""Other trackers' release groups that forbid re-uploading their releases (Ajustes → Otros → Peticiones): their
copies are never recommended for upload and are hidden from the library list."""
from __future__ import annotations

import sqlite3

from ..settings import leer_ajuste


def excluded_groups(conn: sqlite3.Connection) -> set[str]:
    """The excluded groups, lowercased; empty with the filter off. Registers `py_lower` on `conn` for the SQL below:
    SQLite's LOWER() only lowers ASCII, so both sides use Python's str.lower()."""
    conn.create_function("py_lower", 1, lambda v: v.lower() if isinstance(v, str) else v, deterministic=True)
    if not leer_ajuste(conn, "requests_exclude_groups"):
        return set()
    return {g.strip().lower() for g in leer_ajuste(conn, "requests_excluded_groups").split(",") if g.strip()}


def _in_groups(column: str, groups: set[str]) -> tuple[str, list]:
    return f"py_lower(COALESCE({column}, '')) IN ({','.join('?' * len(groups))})", sorted(groups)


def _episodes_on_disk(row: str, condition: str) -> str:
    """EXISTS: an episode of `row` (a season, or a series through its seasons) that is on disk and meets `condition`
    (on alias `d`). `+local_status` keeps its index out: SQLite, without statistics, chose it over parent_id's and read
    every episode on disk for each season and series."""
    return f"""EXISTS (SELECT 1 FROM library_items d WHERE d.item_type = 'episode'
        AND (d.parent_id = {row}.id OR d.parent_id IN (SELECT s.id FROM library_items s WHERE s.parent_id = {row}.id))
        AND +d.local_status IN ('Disponible', 'Subiendo', 'Subido') AND {condition})"""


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
