"""Configuración → «Integración MCP»: switch the MCP server on, choose its hosts and manage its clients' tokens.

GET    /api/mcp               — state, hosts and tokens (never the tokens themselves)
PUT    /api/mcp               — `enabled`, `allowed_hosts`
POST   /api/mcp/tokens        — a new token; the answer is the only time it is shown
DELETE /api/mcp/tokens/{id}   — revoke one
DELETE /api/mcp/tokens        — revoke all
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

from ...i18n import t
from ...services import mcp_tokens
from ..dependencies import _resolve_token, get_db, require_auth
from ..services.auth_service import create_mcp_token_for_session

log = logging.getLogger("emuwarez.mcp")
router = APIRouter(prefix="/mcp", tags=["mcp"])

_NO_CACHE = {"Cache-Control": "no-store"}


class McpToken(BaseModel):
    id: int
    name: str
    scope: str
    created_at: str
    last_used_at: Optional[str] = None


class McpStatus(BaseModel):
    enabled: bool
    path: str = "/mcp"
    # Always allowed / set with EMUWARR_MCP_ALLOWED_HOSTS / added here.
    local_hosts: list[str]
    env_hosts: list[str]
    allowed_hosts: list[str]
    scopes: list[str]
    tokens: list[McpToken]


class McpUpdate(BaseModel):
    enabled: Optional[bool] = None
    allowed_hosts: Optional[list[str]] = Field(None, max_length=50)


class McpTokenCreate(BaseModel):
    name: str = Field(..., max_length=200)
    scope: str = mcp_tokens.READ


class McpTokenCreated(BaseModel):
    token: McpToken
    secret: str


def _status(conn: sqlite3.Connection) -> McpStatus:
    return McpStatus(
        enabled=mcp_tokens.is_enabled(conn),
        local_hosts=list(mcp_tokens.LOCAL_HOSTS),
        env_hosts=mcp_tokens.env_hosts(),
        allowed_hosts=mcp_tokens.saved_hosts(conn),
        scopes=list(mcp_tokens.CREATABLE_SCOPES),
        tokens=[McpToken(**row) for row in mcp_tokens.list_tokens(conn)],
    )


@router.get("", response_model=McpStatus)
def get_mcp(current_user: dict = Depends(require_auth), conn: sqlite3.Connection = Depends(get_db)) -> McpStatus:
    return _status(conn)


@router.put("", response_model=McpStatus)
def update_mcp(
    body: McpUpdate, current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> McpStatus:
    if body.allowed_hosts is not None:
        bad = [h for h in body.allowed_hosts if h.strip() and mcp_tokens.normalize_host(h) is None]
        if bad:
            raise HTTPException(status_code=422, detail=t("No es un host válido: {host}.", host=bad[0]))
        mcp_tokens.set_saved_hosts(conn, body.allowed_hosts)
    if body.enabled is not None:
        mcp_tokens.set_enabled(conn, body.enabled)
    return _status(conn)


@router.post("/tokens", response_model=McpTokenCreated)
def create_mcp_token(
    body: McpTokenCreate, response: Response, current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),  # committed before the token is shown
    authorization: Annotated[Optional[str], Header()] = None,
) -> McpTokenCreated:
    try:
        created = create_mcp_token_for_session(conn, _resolve_token(authorization) or "", body.name, body.scope)
    except mcp_tokens.InvalidToken as exc:
        if exc.field == "scope":
            raise HTTPException(status_code=422, detail=t("Permiso desconocido: {scope}.", scope=body.scope))
        raise HTTPException(status_code=422, detail=t(
            "Ponle un nombre de 1 a {n} caracteres (el cliente que lo usará).", n=mcp_tokens.NAME_MAX))
    if created is None:  # the session died (a password change) while this was on its way
        raise HTTPException(status_code=401, detail=t("Token inválido o expirado"), headers={"WWW-Authenticate": "Bearer"})
    token_id, secret = created
    response.headers.update(_NO_CACHE)
    row = next(r for r in mcp_tokens.list_tokens(conn) if r["id"] == token_id)
    conn.commit()
    try:
        mcp_tokens.remember_hashes(conn)
    except sqlite3.Error:  # only a hint: the next bad token reads them again, and this answer is the secret's only copy
        log.warning("MCP: no se pudo releer la lista de tokens tras crear uno", exc_info=True)
    return McpTokenCreated(token=McpToken(**row), secret=secret)


@router.delete("/tokens/{token_id}", response_model=McpStatus)
def revoke_mcp_token(
    token_id: int, current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> McpStatus:
    if not mcp_tokens.revoke(conn, token_id):
        raise HTTPException(status_code=404, detail=t("Ese token ya no existe."))
    return _status(conn)


@router.delete("/tokens", response_model=McpStatus)
def revoke_all_mcp_tokens(
    current_user: dict = Depends(require_auth), conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> McpStatus:
    mcp_tokens.revoke_all(conn)
    return _status(conn)
