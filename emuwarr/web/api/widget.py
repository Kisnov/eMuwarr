"""Widget para Homepage (gethomepage.dev).

GET    /api/widget        — contadores; se abre con la clave del widget, no con una sesión
GET    /api/widget/clave  — si hay clave (requiere sesión)
POST   /api/widget/clave  — genera o regenera la clave y la devuelve esa única vez (requiere sesión)
DELETE /api/widget/clave  — desactiva el widget (requiere sesión)
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Response

from ..dependencies import get_db, require_auth, require_widget_key
from ..schemas import WidgetKeyGenerated, WidgetKeyStatus, WidgetCounters

router = APIRouter(prefix="/widget", tags=["widget"])

# Ni la clave recién generada ni los contadores se guardan en cachés intermedias.
_NO_CACHE = {"Cache-Control": "no-store"}


@router.get("", response_model=WidgetCounters, dependencies=[Depends(require_widget_key)])
def widget(response: Response, conn: sqlite3.Connection = Depends(get_db)) -> WidgetCounters:
    from ...services.widget import contadores
    response.headers.update(_NO_CACHE)
    return WidgetCounters(**contadores(conn))


@router.get("/clave", response_model=WidgetKeyStatus)
def key_status(
    current_user: dict = Depends(require_auth), conn: sqlite3.Connection = Depends(get_db),
) -> WidgetKeyStatus:
    from ...services.widget import clave_configurada
    return WidgetKeyStatus(configurada=clave_configurada(conn))


@router.post("/clave", response_model=WidgetKeyGenerated)
def generate_key(
    response: Response, current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),  # se confirma antes de enseñar la clave
) -> WidgetKeyGenerated:
    from ...services.widget import generar_clave
    response.headers.update(_NO_CACHE)
    return WidgetKeyGenerated(clave=generar_clave(conn))


@router.delete("/clave", response_model=WidgetKeyStatus)
def remove_key(
    current_user: dict = Depends(require_auth), conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> WidgetKeyStatus:
    from ...services.widget import quitar_clave
    quitar_clave(conn)
    return WidgetKeyStatus(configurada=False)
