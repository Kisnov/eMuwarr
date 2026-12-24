"""Setup wizard endpoints.

GET  /api/setup/status         — current wizard state (public)
POST /api/setup/admin          — create first admin user (public — only before admin exists)
POST /api/setup/tmdb           — TMDb API key (requires auth)
POST /api/setup/tracker        — the first tracker's API key (requires auth); /api/setup/emu is its old name
POST /api/setup/providers      — marks the providers step as done (requires auth)
POST /api/setup/instances      — add Radarr/Sonarr instance (requires auth)
POST /api/setup/complete       — finalize setup (requires auth)
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, status

from ...i18n import t
from ...integrations.base import texto_de_error
from ..dependencies import DB_ERRORS, db_unavailable, get_db, open_db, require_auth
from ..schemas import (
    CreateAdminRequest,
    OkResponse,
    SetupEmuRequest,
    SetupInstanceRequest,
    SetupImghostsRequest,
    SetupQbitRequest,
    SetupStatusResponse,
    SetupTmdbRequest,
)

router = APIRouter(tags=["setup"])


# ---------------------------------------------------------------------------
# GET /api/setup/status — public
# ---------------------------------------------------------------------------

@router.get("/setup/status", response_model=SetupStatusResponse)
def setup_status(conn: sqlite3.Connection = Depends(get_db)) -> SetupStatusResponse:
    from ...services.settings import leer_ajuste
    from ..services.setup_service import get_setup_state, next_step, tracker_options
    try:
        state = get_setup_state(conn)
        language = leer_ajuste(conn, "ui_language")
    except DB_ERRORS:
        # Un error de la base no es «aún no hay admin»: eso mandaría al asistente de primer arranque.
        raise db_unavailable("setup/status")
    return SetupStatusResponse(**state, next_step=next_step(state), language=language,
                               trackers=tracker_options())


# ---------------------------------------------------------------------------
# POST /api/setup/admin — public (only allowed before admin exists)
# ---------------------------------------------------------------------------

@router.post("/setup/admin", response_model=OkResponse, status_code=201)
def setup_admin(body: CreateAdminRequest) -> OkResponse:
    from ..services.auth_service import admin_exists
    from ..services.setup_service import SetupError, setup_admin as _setup_admin
    with open_db() as conn:
        if admin_exists(conn):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=t("Ya existe un usuario administrador. Inicia sesión para continuar el setup."),
            )
        try:
            _setup_admin(conn, body.username, body.password)
            conn.commit()
        except SetupError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return OkResponse(message=t("Usuario administrador '{usuario}' creado correctamente", usuario=body.username))



# ---------------------------------------------------------------------------
# POST /api/setup/tmdb — requires auth
# ---------------------------------------------------------------------------

@router.post("/setup/tmdb", response_model=OkResponse)
def setup_tmdb(
    body: SetupTmdbRequest,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from ..services.setup_service import SetupError, setup_tmdb as _setup_tmdb
    with open_db() as conn:
        try:
            _setup_tmdb(conn, body.api_key, body.region or "ES",
                        localize_series_titles=body.localize_series_titles)
            conn.commit()
        except SetupError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=texto_de_error(exc, body.api_key))
    return OkResponse(message=t("API key de TMDb guardada correctamente"))


# ---------------------------------------------------------------------------
# POST /api/setup/qbit — requires auth (optional/skippable)
# ---------------------------------------------------------------------------

@router.post("/setup/qbit", response_model=OkResponse)
def setup_qbit(
    body: SetupQbitRequest,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from ..services.setup_service import SetupError, setup_qbit as _setup_qbit
    with open_db() as conn:
        try:
            _setup_qbit(conn, body.url, body.username, body.password, body.tag)
            conn.commit()
        except SetupError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=texto_de_error(exc, body.password))
    return OkResponse(message=t("Configuración de qBittorrent guardada correctamente"))


@router.post("/setup/providers", response_model=OkResponse)
def setup_providers(current_user: dict = Depends(require_auth)) -> OkResponse:
    """Sin cuerpo: el orden de los proveedores va por PUT /settings; esto solo apunta que el paso está hecho."""
    from ..services.setup_service import setup_providers as _setup_providers
    with open_db() as conn:
        _setup_providers(conn)
        conn.commit()
    return OkResponse(message=t("Paso de proveedores guardado correctamente"))


@router.post("/setup/imghosts", response_model=OkResponse)
def setup_imghosts(
    body: SetupImghostsRequest,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from ..services.setup_service import setup_imghosts as _setup_imghosts
    with open_db() as conn:
        _setup_imghosts(conn, body.enabled, body.keys)
        conn.commit()
    return OkResponse(message=t("Proveedores de imágenes guardados correctamente"))


# ---------------------------------------------------------------------------
# POST /api/setup/tracker — requires auth
# ---------------------------------------------------------------------------

# Its own path: a version from before it knew other trackers would send any key to eMuwarez.
@router.post("/setup/tracker", response_model=OkResponse)
@router.post("/setup/emu", response_model=OkResponse, include_in_schema=False)
def setup_emu(
    body: SetupEmuRequest,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from ..services.setup_service import SetupError, setup_emu as _setup_emu
    with open_db() as conn:
        try:
            _setup_emu(conn, body.api_key, body.tracker)
            conn.commit()
        except SetupError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=texto_de_error(exc, body.api_key))
    return OkResponse(message=t("API key guardada correctamente"))


# ---------------------------------------------------------------------------
# POST /api/setup/instances — requires auth
# ---------------------------------------------------------------------------

@router.post("/setup/instances", response_model=OkResponse, status_code=201)
def setup_instances(
    body: SetupInstanceRequest,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from ..services.setup_service import setup_add_instance
    with open_db() as conn:
        try:
            instance_id = setup_add_instance(
                conn,
                body.type,
                body.name,
                body.url,
                body.api_key,
                is_4k=body.is_4k,
                is_anime=body.is_anime,
            )
            conn.commit()
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=texto_de_error(exc, body.api_key))
    return OkResponse(
        message=t("Instancia {tipo} '{nombre}' añadida con ID {id}", tipo=body.type.capitalize(), nombre=body.name,
                  id=instance_id)
    )


# ---------------------------------------------------------------------------
# POST /api/setup/complete — requires auth
# ---------------------------------------------------------------------------

@router.post("/setup/complete", response_model=OkResponse)
def setup_complete(
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from ..services.setup_service import SetupError, setup_complete as _setup_complete
    with open_db() as conn:
        try:
            _setup_complete(conn)
            conn.commit()
        except SetupError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return OkResponse(message=t("Setup completado. La aplicación está lista para usar."))
