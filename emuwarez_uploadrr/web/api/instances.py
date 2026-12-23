"""Real instance management endpoints (Phase 4)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError

from ...i18n import t
from ...integrations.base import texto_de_error
from ..dependencies import require_auth
from ..runtime import _db_path
from ..schemas import (
    AddInstanceRequest, InstanceLastSync, InstanceSafeResponse, InstanceTestResponse, IntakeRules, IntakeRulesResponse,
    IntakeTracker, OkResponse, SyncResponse, UpdateInstanceRequest,
)

router = APIRouter(prefix="/instances", tags=["instances"])


def _get_conn():
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(_db_path())
    init_db(conn)
    return conn


def _row_to_safe(row: dict) -> InstanceSafeResponse:
    from emuwarez_uploadrr.integrations.arr_base import safe_api_key
    return InstanceSafeResponse(
        id=row["id"],
        type=row["type"],
        name=row["name"],
        url=row["url"],
        api_key_masked=safe_api_key(row["api_key"]) if row.get("api_key") else "",  # una carpeta no tiene
        enabled=bool(row["enabled"]),
        is_4k=bool(row.get("is_4k") or 0),
        is_anime=bool(row.get("is_anime") or 0),
        last_test_status=row.get("last_test_status"),
        last_test_at=row.get("last_test_at"),
        created_at=row["created_at"],
        updated_at=row.get("updated_at"),
    )


@router.get("", response_model=list[InstanceSafeResponse])
def list_instances(current_user: dict = Depends(require_auth)) -> list[InstanceSafeResponse]:
    with _get_conn() as conn:
        from ...services.instances import instance_list_snapshot
        rows, counts, syncs = instance_list_snapshot(conn)
    result = []
    for r in rows:
        safe = _row_to_safe(r)
        safe.item_count = counts.get(r["id"], 0)
        outcome = syncs.get(r["id"])
        if outcome:
            try:
                safe.last_sync = InstanceLastSync(**outcome)
            except ValidationError:
                pass  # an entry written by another version: shown as never synced rather than failing the list
        result.append(safe)
    return result


@router.post("", response_model=OkResponse, status_code=201)
def create_instance(
    body: AddInstanceRequest,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    from emuwarez_uploadrr.services.instances import add_instance
    with _get_conn() as conn:
        try:
            # Verify the *arr connection before persisting — a well-formed but
            # unreachable/unauthorized instance must not be created.
            iid = add_instance(conn, body.type, body.name, body.url, body.api_key, test_connection=True)
            if body.is_4k or body.is_anime:
                from ...services.instances import set_instance_flags
                set_instance_flags(iid, is_4k=body.is_4k, is_anime=body.is_anime, conn=conn)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=texto_de_error(exc, body.api_key))
    return OkResponse(message=t("Instancia '{nombre}' ({tipo}) creada con ID {id}", nombre=body.name, tipo=body.type,
                                   id=iid))


@router.put("/{instance_id}", response_model=InstanceSafeResponse)
def update_instance_endpoint(
    instance_id: int,
    body: UpdateInstanceRequest,
    current_user: dict = Depends(require_auth),
) -> InstanceSafeResponse:
    """Phase 11B — edit an existing instance in place (keeps its ID/history).
    Leaving api_key blank keeps the currently stored key, same convention
    as the Settings API keys, but only while the URL stays the same."""
    from emuwarez_uploadrr.services.instances import clave_para_el_destino, get_instance, update_instance
    with _get_conn() as conn:
        inst = get_instance(conn, instance_id)
        if not inst:
            raise HTTPException(status_code=404, detail=t("Instancia no encontrada"))
        try:
            # Another URL needs its own key: nothing is saved or sent with the stored one.
            clave_para_el_destino(inst, url=body.url, api_key=body.api_key)
            update_instance(
                conn,
                instance_id,
                name=body.name,
                url=body.url,
                api_key=body.api_key,
                enabled=body.enabled,
                is_4k=body.is_4k,
                is_anime=body.is_anime,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=texto_de_error(exc, body.api_key))
        from ...services.instances import aviso_si_cambia_el_destino, get_instance_row
        row = get_instance_row(instance_id, conn)
        notice = aviso_si_cambia_el_destino(inst, url=body.url, api_key=body.api_key)
    return _row_to_safe(row).model_copy(update={"warning": notice})


@router.delete("/{instance_id}", response_model=OkResponse)
def delete_instance_endpoint(
    instance_id: int,
    current_user: dict = Depends(require_auth),
) -> OkResponse:
    """Borra la instancia y lo que se sincronizó de ella; sus subidas se quedan en el historial."""
    from emuwarez_uploadrr.services.instances import get_instance, remove_instance
    from emuwarez_uploadrr.services.library import SyncAlreadyRunning
    with _get_conn() as conn:
        inst = get_instance(conn, instance_id)
        if not inst:
            raise HTTPException(status_code=404, detail=t("Instancia no encontrada"))
        try:
            remove_instance(conn, instance_id)
        except SyncAlreadyRunning:
            raise HTTPException(status_code=429, detail=t("Hay una sincronización de biblioteca en marcha; borra la "
                                                          "instancia cuando termine"))
    return OkResponse(message=t("Instancia '{nombre}' eliminada", nombre=inst.name))


def _intake_response(conn, rules: dict) -> IntakeRulesResponse:
    from emuwarez_uploadrr.services.trackers import para_subir
    return IntakeRulesResponse(**rules, available_trackers=[IntakeTracker(id=tr.id, name=tr.nombre)
                                                            for tr in para_subir(conn)])


@router.get("/{instance_id}/entrada", response_model=IntakeRulesResponse)
def get_intake_rules(instance_id: int, current_user: dict = Depends(require_auth)) -> IntakeRulesResponse:
    """A manual folder's intake rules: whether new files are prepared and announced, for which trackers, with which
    group and marks, and whether they upload by themselves."""
    from emuwarez_uploadrr.services.instances import get_instance
    from emuwarez_uploadrr.services.intake_folder import get_rules
    with _get_conn() as conn:
        inst = get_instance(conn, instance_id)
        if not inst or inst.type != "carpeta":
            raise HTTPException(status_code=404, detail=t("Carpeta manual no encontrada"))
        return _intake_response(conn, get_rules(conn, instance_id))


@router.put("/{instance_id}/entrada", response_model=IntakeRulesResponse)
def put_intake_rules(instance_id: int, body: IntakeRules,
                     current_user: dict = Depends(require_auth)) -> IntakeRulesResponse:
    from emuwarez_uploadrr.services.intake_folder import save_rules
    from emuwarez_uploadrr.services.library import SyncAlreadyRunning
    with _get_conn() as conn:
        try:
            rules = save_rules(conn, instance_id, body.model_dump())
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=texto_de_error(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=texto_de_error(exc))
        except SyncAlreadyRunning:
            raise HTTPException(status_code=429, detail=t("Hay una sincronización de biblioteca en marcha: "
                                                          "actívala cuando termine"))
        return _intake_response(conn, rules)


@router.post("/{instance_id}/test", response_model=InstanceTestResponse)
def test_instance(
    instance_id: int,
    current_user: dict = Depends(require_auth),
) -> InstanceTestResponse:
    from emuwarez_uploadrr.services.instances import get_instance, mark_instance_test_result, test_instance_safe
    with _get_conn() as conn:
        inst = get_instance(conn, instance_id)
        if not inst:
            raise HTTPException(status_code=404, detail=t("Instancia no encontrada"))
        result = test_instance_safe(inst)
        mark_instance_test_result(conn, instance_id, result.get("ok", False), result.get("error"))
    return InstanceTestResponse(
        ok=bool(result.get("ok")),
        instance_id=instance_id,
        instance_name=inst.name,
        version=result.get("version"),
        username=result.get("username"),
        error=result.get("error"),
        message=result.get("message"),
        warning=result.get("warning"),
    )


@router.post("/{instance_id}/sync", response_model=SyncResponse)
def sync_instance(
    instance_id: int,
    accepted_removals: int = Query(0, ge=0, description="Titles (videos, for a manual folder) the user accepts to remove at once"),
    accepted_set: Optional[str] = Query(
        None, max_length=64,
        description="For a manual folder, which videos: the `last_sync.held_set` the user was shown. If the held videos "
                    "are others now, none is removed"),
    current_user: dict = Depends(require_auth),
) -> SyncResponse:
    from emuwarez_uploadrr.services.instances import get_instance
    from emuwarez_uploadrr.services.library import SincronizacionParcial, SyncAlreadyRunning, sync_instance_con_candado
    with _get_conn() as conn:
        inst = get_instance(conn, instance_id)
        if not inst:
            raise HTTPException(status_code=404, detail=t("Instancia no encontrada"))
        if inst.type not in ("radarr", "sonarr", "carpeta"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=t("Sincronización de biblioteca no soportada para el tipo '{tipo}'.", tipo=inst.type),
            )
        try:
            # Mismo candado y barra de progreso que la sincronización global.
            sync_result = sync_instance_con_candado(conn, instance_id, accepted_removals, accepted_set)
        except SyncAlreadyRunning:
            raise HTTPException(status_code=429, detail=t("Ya hay una sincronización de biblioteca en marcha"))
        except SincronizacionParcial as exc:
            # Lo demás sí se sincronizó: se cuenta, con el aviso de lo que no.
            return SyncResponse(
                imported=exc.imported, missing=exc.missing, instances=1, errors=[texto_de_error(exc, inst.api_key)],
                message=t("Instancia '{nombre}' sincronizada con errores: {error}", nombre=inst.name,
                          error=texto_de_error(exc, inst.api_key)),
            )
        except Exception as exc:
            raise HTTPException(status_code=500,
                                detail=t("Error en sync: {error}", error=texto_de_error(exc, inst.api_key)))
        if sync_result is None:
            raise HTTPException(status_code=404, detail=t("Instancia no encontrada"))
        imported, missing = sync_result
    if inst.type == "carpeta":
        from emuwarez_uploadrr.services.library.carpeta import contar_por_identificar, pendientes_y_por_que
        pending = contar_por_identificar(conn, inst.id)
        message = t("Carpeta '{nombre}' escaneada: {imported} vídeos, {pendientes} por identificar en TMDb",
                    nombre=inst.name, imported=imported, pendientes=pending)
        left, why = pendientes_y_por_que(conn, inst.id)
        if left and why == "sin_clave":
            message += ". " + t("{n} esperan a que pongas la clave de TMDb en Configuración para buscarse.", n=left)
        elif left:
            message += ". " + t("La tarea «Identificar carpetas manuales» sigue en segundo plano con {n} (por su id o "
                                "buscando el título).", n=left)
    else:
        message = t("Instancia '{nombre}' sincronizada: {imported} elementos, {missing} no disponibles",
                    nombre=inst.name, imported=imported, missing=missing)
    return SyncResponse(imported=imported, missing=missing, instances=1, message=message)
