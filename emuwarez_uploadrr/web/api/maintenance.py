"""Maintenance API endpoints — backup, restore and DB maintenance."""
from __future__ import annotations

import asyncio
from functools import partial
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from ...i18n import t
from ...services import maintenance_runs
from ..dependencies import require_auth
from ..schemas import (
    BackgroundRun,
    BackupRequest,
    RestoreRequest,
    RunStartedResponse,
    VacuumRequest,
)

router = APIRouter(prefix="/maintenance", tags=["maintenance"])


@router.get("/status")
def maintenance_status(current_user: dict = Depends(require_auth)) -> dict:
    """Estado general de mantenimiento: inventario config, estado BD y logs."""
    from emuwarez_uploadrr.services.backup_service import get_config_inventory, list_config_backups
    from emuwarez_uploadrr.services.maintenance_service import get_database_maintenance_status
    inventory = get_config_inventory()
    db_status = get_database_maintenance_status()
    backups = list_config_backups()
    return {
        "ok": True,
        "config_inventory": inventory,
        "database": db_status,
        "backups_count": len(backups),
        "latest_backup": backups[0] if backups else None,
    }


def _start(operation: str, service: Callable[[], dict]) -> RunStartedResponse:
    from emuwarez_uploadrr.services.background_runs import AlreadyRunning
    try:
        return RunStartedResponse(run=maintenance_runs.start(operation, service))
    except AlreadyRunning:
        raise HTTPException(status_code=409, detail=t("Ya hay una operación de mantenimiento en marcha. Espera a que "
                                                      "termine."))


@router.get("/operations", response_model=dict[str, Optional[BackgroundRun]])
def maintenance_operations(current_user: dict = Depends(require_auth)) -> dict:
    """The last background run of each operation (backup, integrity_check, vacuum), null if none since the start.
    Read it again on `mantenimiento-terminado`."""
    return maintenance_runs.last_runs()


@router.post("/backup", response_model=None)
def create_backup(
    body: BackupRequest,
    current_user: dict = Depends(require_auth),
) -> RunStartedResponse | dict:
    """Crea en segundo plano un backup comprimido del directorio de configuración."""
    from emuwarez_uploadrr.services.backup_service import RESTORE_CONFIRMATION, create_config_backup
    create = partial(create_config_backup, include_secrets=body.include_secrets, confirmation=body.confirmation)
    if body.include_secrets and body.confirmation != RESTORE_CONFIRMATION:
        return create()  # refused before doing anything
    return _start(maintenance_runs.BACKUP, create)


@router.get("/backups")
def list_backups(current_user: dict = Depends(require_auth)) -> dict:
    """Lista los backups existentes (nombre, ruta, tamaño, fecha)."""
    from emuwarez_uploadrr.services.backup_service import get_backup_dir, list_config_backups
    backups = list_config_backups()
    return {"ok": True, "backups": backups, "count": len(backups), "backup_dir": str(get_backup_dir())}


@router.get("/backups/{name}/download")
def download_backup(name: str, current_user: dict = Depends(require_auth)) -> FileResponse:
    """Descarga un backup de la carpeta de backups, por su nombre."""
    from emuwarez_uploadrr.services.backup_service import resolver_copia
    ruta = resolver_copia(name)
    if ruta is None:
        raise HTTPException(status_code=404, detail=t("No hay ningún backup con ese nombre"))
    return FileResponse(ruta, media_type="application/gzip", filename=ruta.name)


@router.post("/backups/upload")
async def upload_backup(request: Request, current_user: dict = Depends(require_auth)) -> dict:
    """Guarda en la carpeta de backups el .tar.gz que va en el cuerpo de la petición (sin multipart).
    Restaurarlo es cosa de /restore, que lo toma de ahí."""
    from emuwarez_uploadrr.services.backup_service import LIMITE_SUBIDA_BYTES, CopiaSubida
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > LIMITE_SUBIDA_BYTES:
        raise HTTPException(status_code=413, detail=t("El archivo pasa de {mb} MB", mb=LIMITE_SUBIDA_BYTES // 1024 ** 2))
    uploaded = CopiaSubida()
    try:
        async for chunk in request.stream():
            await asyncio.to_thread(uploaded.escribir, chunk)  # writing to disk doesn't block the event loop
        return await asyncio.to_thread(uploaded.terminar)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    finally:
        uploaded.descartar()


@router.post("/restore")
def restore_backup(
    body: RestoreRequest,
    current_user: dict = Depends(require_auth),
) -> dict:
    """Restaura un backup por su nombre (el de /backups). dry_run=True por defecto; apply=True + confirmation para ejecutar."""
    from emuwarez_uploadrr.services.backup_service import resolver_copia, restore_config_backup
    path = resolver_copia(body.backup_name)
    if path is None:
        return {"ok": False, "dry_run": body.dry_run, "error": t("Backup no encontrado: {name}", name=body.backup_name)}
    result = restore_config_backup(
        str(path),
        dry_run=body.dry_run,
        apply=body.apply,
        confirmation=body.confirmation,
    )
    if result.get("en_marcha"):
        # A sync, a scheduled task or an upload would keep writing into the restored database: retry once it ends.
        raise HTTPException(status_code=409, detail=result["error"])
    return result


@router.post("/db/integrity-check", response_model=RunStartedResponse)
def db_integrity_check(current_user: dict = Depends(require_auth)) -> RunStartedResponse:
    """Ejecuta en segundo plano PRAGMA integrity_check — solo lectura, sin confirmación."""
    from emuwarez_uploadrr.services.maintenance_service import run_database_integrity_check
    return _start(maintenance_runs.INTEGRITY, run_database_integrity_check)


@router.post("/db/vacuum", response_model=None)
def db_vacuum(
    body: VacuumRequest,
    current_user: dict = Depends(require_auth),
) -> RunStartedResponse | dict:
    """Ejecuta VACUUM en la BD, en segundo plano. dry_run=True (por defecto) lo previsualiza y contesta al momento."""
    from emuwarez_uploadrr.services.maintenance_service import VACUUM_CONFIRMATION, run_database_vacuum
    vacuum = partial(run_database_vacuum, dry_run=body.dry_run, apply=body.apply, confirmation=body.confirmation)
    if body.dry_run or not body.apply or body.confirmation != VACUUM_CONFIRMATION:
        return vacuum()  # the preview, or refused before doing anything
    return _start(maintenance_runs.VACUUM, vacuum)
