"""Configuración → «Asistente de IA»: the language-model connection used to suggest names in manual folders.

GET  /api/ai        — the saved connection (never the key, only whether it is set and masked)
PUT  /api/ai        — `enabled`, `api_type`, `base_url`, `model`, `api_key` (empty keeps it), `clear_key`
POST /api/ai/test   — one short question to the saved provider, on or off
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ...services import ai_assistant
from ..dependencies import get_db, require_auth

router = APIRouter(prefix="/ai", tags=["ai"])


class AiStatus(BaseModel):
    enabled: bool
    api_type: str
    base_url: str
    model: str
    api_key_configured: bool
    api_key_masked: Optional[str] = None
    api_types: list[str]


class AiUpdate(BaseModel):
    enabled: Optional[bool] = None
    api_type: Optional[str] = Field(None, max_length=50)
    # No max_length here: pydantic's 422 echoes the input, and a URL or a key may be in it (save() checks lengths).
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    clear_key: bool = False


class AiTestResult(BaseModel):
    ok: bool
    message: str


@router.get("", response_model=AiStatus)
def get_ai(current_user: dict = Depends(require_auth), conn: sqlite3.Connection = Depends(get_db)) -> AiStatus:
    return AiStatus(**ai_assistant.status(conn))


@router.put("", response_model=AiStatus)
def update_ai(
    body: AiUpdate, current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> AiStatus:
    try:
        ai_assistant.save(conn, enabled=body.enabled, api_type=body.api_type, base_url=body.base_url,
                          model=body.model, api_key=body.api_key, clear_key=body.clear_key)
    except ValueError as exc:
        # Not a pydantic validator: its 422 would echo the input back, and a URL or a key may be in it.
        raise HTTPException(status_code=422, detail=str(exc))
    return AiStatus(**ai_assistant.status(conn))


@router.post("/test", response_model=AiTestResult)
def test_ai(
    current_user: dict = Depends(require_auth), conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> AiTestResult:
    return AiTestResult(**ai_assistant.test_connection(conn))
