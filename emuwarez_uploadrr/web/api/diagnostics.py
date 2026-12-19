"""Runtime diagnostics endpoint — GET /api/runtime/diagnostics."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse

from ...i18n import t
from ..dependencies import get_db, require_auth
from ..runtime import get_app_version
from ..schemas import RuntimeDiagnosticsResponse, VersionResponse

router = APIRouter(tags=["diagnostics"])


@router.get("/runtime/diagnostics", response_model=RuntimeDiagnosticsResponse)
def runtime_diagnostics(current_user: dict = Depends(require_auth)) -> RuntimeDiagnosticsResponse:
    """Diagnóstico del runtime de la aplicación. Requiere autenticación."""
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    return RuntimeDiagnosticsResponse(**result)


@router.get("/runtime/diagnostics/informe", response_class=PlainTextResponse)
def failure_report(
    job_id: int | None = None,
    ocultar: bool = True,
    current_user: dict = Depends(require_auth),
) -> str:
    """El diagnóstico para pegar en un informe de fallo; con `job_id`, también el final del registro de esa subida."""
    from emuwarez_uploadrr.database import db
    from emuwarez_uploadrr.services.failure_report import diagnostics
    from ..runtime import _db_path
    with db(_db_path()) as conn:
        text = diagnostics(conn, job_id=job_id, hide=ocultar)
    if text is None:
        raise HTTPException(status_code=404, detail=t("Job no encontrado."))
    return text


@router.get("/runtime/version", response_model=VersionResponse)
def runtime_version(
    refrescar: bool = False,
    current_user: dict = Depends(require_auth),
) -> VersionResponse:
    """Versión en ejecución y si hay uno más nuevo publicado.

    `refrescar=true` salta la caché de una hora: es lo que hace el botón
    "Comprobar ahora" de la tarjeta."""
    from emuwarez_uploadrr.services.version_info import estado_de_version
    return VersionResponse(**estado_de_version(forzar=refrescar))


@router.get("/runtime/novedades")
def runtime_novedades(
    todas: bool = False,
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """The highlights of the versions the user has not seen yet, in the UI language; `todas=true`: the whole history."""
    from emuwarez_uploadrr.services.novedades import estado, historial
    if todas:
        return {"version": get_app_version(), "versiones": historial()}
    return estado(conn)


@router.post("/runtime/novedades/vistas")
def runtime_novedades_vistas(
    current_user: dict = Depends(require_auth),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    """The user closed the pop-up: this version's highlights are not shown again."""
    from emuwarez_uploadrr.services.novedades import marcar_vista
    marcar_vista(conn)
    return {"ok": True}
