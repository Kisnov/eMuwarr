"""/api/requests/auto: the automatic requests' settings and what they would request now."""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ...i18n import N_, t
from ...services import auto_requests
from ..dependencies import get_db, require_auth

router = APIRouter(prefix="/requests/auto", tags=["requests"])


class AutoRequestsConfig(BaseModel):
    tracker: str
    days: int
    movies: bool
    seasons: bool
    type: str
    resolution: str
    bounty: int


class AutoRequestsConfigUpdate(BaseModel):
    tracker: Optional[str] = None
    days: Optional[int] = None
    movies: Optional[bool] = None
    seasons: Optional[bool] = None
    type: Optional[str] = None
    resolution: Optional[str] = None
    bounty: Optional[int] = None


class AutoRequestTracker(BaseModel):
    id: str
    name: str
    types: list[str]
    resolutions: list[str]
    series: bool


class AutoRequestCandidate(BaseModel):
    library_item_id: int
    item_type: str
    name: str
    poster_url: Optional[str] = None
    season_number: Optional[int] = None
    tmdb_id: Optional[str] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    mal_id: Optional[str] = None
    wanted_since: str
    days_waiting: int
    due_at: str
    create_url: str


class AutoRequestCandidates(BaseModel):
    tracker: str
    tracker_name: str
    # "paused": the tracker is paused in Configuración. "catalog_not_read" / "requests_not_read": the tracker's catalog, or all its open requests, were never read, so
    # what it already has or what is already asked can't be told apart.
    blocked: Optional[str] = None
    candidates: list[AutoRequestCandidate]
    waiting: list[AutoRequestCandidate]


_FIELD_ERRORS = {
    "tracker": N_("Elige un tracker con su clave de API puesta en Configuración."),
    "no_requests_api": N_("Ese tracker no da sus peticiones por la API, así que no se sabe qué hay ya pedido: elige otro."),
    "days": N_("Los días deben estar entre 1 y 365."),
    "bounty": N_("La recompensa mínima es de 100 de bonus."),
    "type": N_("Ese tracker no tiene ese tipo."),
    "resolution": N_("Ese tracker no tiene esa resolución."),
}


@router.get("/config", response_model=AutoRequestsConfig)
def get_config(current_user: dict = Depends(require_auth),
               conn: sqlite3.Connection = Depends(get_db)) -> AutoRequestsConfig:
    return AutoRequestsConfig(**auto_requests.read_config(conn))


@router.put("/config", response_model=AutoRequestsConfig)
def put_config(body: AutoRequestsConfigUpdate, current_user: dict = Depends(require_auth),
               conn: sqlite3.Connection = Depends(get_db, scope="function")) -> AutoRequestsConfig:
    try:
        saved = auto_requests.save_config(conn, body.model_dump(exclude_none=True))
    except auto_requests.ConfigError as exc:
        field = exc.field
        message = _FIELD_ERRORS.get(exc.reason or field)
        raise HTTPException(status_code=422, detail=t(message) if message
                            else t("Valor no válido en las peticiones automáticas: {campo}.", campo=field)) from None
    return AutoRequestsConfig(**saved)


@router.get("/candidates", response_model=AutoRequestCandidates)
def get_candidates(current_user: dict = Depends(require_auth),
                   conn: sqlite3.Connection = Depends(get_db)) -> AutoRequestCandidates:
    return AutoRequestCandidates(**auto_requests.find_candidates(conn))


@router.get("/trackers", response_model=list[AutoRequestTracker])
def get_trackers(current_user: dict = Depends(require_auth),
                 conn: sqlite3.Connection = Depends(get_db)) -> list[AutoRequestTracker]:
    """The trackers a request can go to, with the types and resolutions of their form."""
    return [AutoRequestTracker(**o) for o in auto_requests.options(conn)]
