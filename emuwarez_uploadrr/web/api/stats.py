"""Estadísticas: la evolución de tu cuenta en cada tracker a partir de las instantáneas diarias."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from ...i18n import t
from ...services.trackers import TRACKERS, Tracker
from ..dependencies import get_db, require_auth
from ..schemas import AccountStatsResponse, MyTorrentsResponse, AccountGoals, StatsTracker

router = APIRouter(prefix="/estadisticas", tags=["estadisticas"])


def _tracker(tracker: str = "emu") -> Tracker:
    """El tracker de `?tracker=` (eMuwarez sin él), o un 422 si no existe."""
    if tracker not in TRACKERS:
        raise HTTPException(status_code=422, detail=t("Tracker desconocido: {tracker}.", tracker=tracker))
    return TRACKERS[tracker]


@router.get("/trackers", response_model=list[StatsTracker])
def stats_trackers(
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[StatsTracker]:
    """The trackers with an account to show: those you can upload to, then the paused or closed ones with saved figures."""
    from emuwarez_uploadrr.services.profile_history import trackers_with_figures
    return [StatsTracker(**row) for row in trackers_with_figures(conn)]


@router.get("/cuenta", response_model=AccountStatsResponse)
def account_stats(
    dias: int = Query(default=90, ge=1, le=730),
    tracker: Tracker = Depends(_tracker),
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> AccountStatsResponse:
    """Una instantánea por día de tu cuenta en `tracker`, de la más antigua a la más reciente, y los ritmos de la última
    semana."""
    from emuwarez_uploadrr.services.profile_history import account_rates, account_series
    return AccountStatsResponse(dias=dias, puntos=account_series(conn, dias, tracker=tracker),
                                ritmos=account_rates(conn, tracker=tracker))


@router.get("/objetivos", response_model=AccountGoals)
def goals_stats(
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> AccountGoals:
    """Tu fecha de alta en eMuwarez y tus objetivos."""
    from emuwarez_uploadrr.services.account_goals import read
    return AccountGoals(**read(conn))


@router.put("/objetivos", response_model=AccountGoals)
def save_goals(
    body: AccountGoals,
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> AccountGoals:
    """Sustituye tu fecha de alta y tus objetivos por los que llegan."""
    from emuwarez_uploadrr.services.account_goals import save
    return AccountGoals(**save(conn, body.fecha_alta, [o.model_dump() for o in body.objetivos]))


@router.get("/mis-subidas", response_model=MyTorrentsResponse)
def my_uploads_stats(
    tracker: Tracker = Depends(_tracker),
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> MyTorrentsResponse:
    """Tus subidas en `tracker` de la última lectura (la tarea «Leer tus subidas»), sin llamar al tracker."""
    from emuwarez_uploadrr.services.my_torrents import summary
    return MyTorrentsResponse(**summary(conn, tracker))
