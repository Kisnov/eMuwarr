"""Automatic tasks scheduler endpoints — Phase 11D.

GET  /api/tasks/scheduled                 — list all scheduled tasks + bookkeeping
PUT  /api/tasks/scheduled/{task_key}      — cambia el horario: cada N minutos (con mínimo por tarea) o cada día a las HH:MM
PUT  /api/tasks/scheduled/{task_key}/opciones — ajustes numéricos de la tarea (retención, copias que se guardan)
POST /api/tasks/scheduled/{task_key}/run  — run now (blocked for tasks with manual_allowed=False)
GET  /api/tasks/scheduled/{task_key}/logs — recent run history (reuses task_runs)

All endpoints require auth. A manual run answers at once and goes on in the
background, since some tasks take minutes and a reverse proxy would cut the
request: its outcome is each task's `manual_run` in the list, to read again on
the `tarea-terminada` / `tarea-aplazada` events.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..dependencies import open_db, require_auth
from ..schemas import (
    RunScheduledTaskResponse,
    ScheduledTaskResponse,
    TaskRunLogsResponse,
    UpdateScheduledTaskRequest,
    UpdateTaskOptionsRequest,
)
from ...i18n import t
from ...integrations.base import texto_de_error

router = APIRouter(prefix="/tasks/scheduled", tags=["tasks"])


def _to_response(task: dict, options: list[dict]) -> ScheduledTaskResponse:
    from emuwarez_uploadrr.services.scheduler import last_manual_run, nombre_zona_horaria, running_task_keys
    return ScheduledTaskResponse(
        task_key=task["task_key"],
        name=t(task["name"]),
        description=t(task["description"]),
        interval_minutes=task["interval_minutes"],
        min_interval_minutes=task["min_interval_minutes"],
        run_at=task.get("run_at"),
        timezone=nombre_zona_horaria(),
        manual_allowed=bool(task["manual_allowed"]),
        enabled=bool(task["enabled"]),
        last_run_at=task.get("last_run_at"),
        last_status=task.get("last_status"),
        last_summary=task.get("last_summary"),
        next_run_at=task.get("next_run_at"),
        running=task["task_key"] in running_task_keys(),
        manual_run=last_manual_run(task["task_key"]),
        opciones=options,
    )


@router.get("", response_model=list[ScheduledTaskResponse])
def list_scheduled_tasks(current_user: dict = Depends(require_auth)) -> list[ScheduledTaskResponse]:
    from emuwarez_uploadrr.services.scheduler import list_scheduled_tasks as _list, opciones_de_tarea
    with open_db() as conn:
        return [_to_response(task, opciones_de_tarea(conn, task["task_key"])) for task in _list(conn)]


@router.put("/{task_key}", response_model=ScheduledTaskResponse)
def update_scheduled_task(
    task_key: str,
    body: UpdateScheduledTaskRequest,
    current_user: dict = Depends(require_auth),
) -> ScheduledTaskResponse:
    from emuwarez_uploadrr.services.scheduler import UnknownTask, opciones_de_tarea, set_task_schedule
    with open_db() as conn:
        try:
            task = set_task_schedule(conn, task_key, interval_minutes=body.interval_minutes, run_at=body.run_at)
        except ValueError as exc:
            raise HTTPException(status_code=404 if isinstance(exc, UnknownTask) else 422, detail=texto_de_error(exc))
        return _to_response(task, opciones_de_tarea(conn, task_key))


@router.put("/{task_key}/opciones", response_model=ScheduledTaskResponse)
def update_scheduled_task_options(
    task_key: str,
    body: UpdateTaskOptionsRequest,
    current_user: dict = Depends(require_auth),
) -> ScheduledTaskResponse:
    from emuwarez_uploadrr.services.scheduler import UnknownTask, get_scheduled_task, set_task_options
    with open_db() as conn:
        try:
            options = set_task_options(conn, task_key, body.valores)
        except ValueError as exc:
            raise HTTPException(status_code=404 if isinstance(exc, UnknownTask) else 422, detail=texto_de_error(exc))
        return _to_response(get_scheduled_task(conn, task_key), options)


@router.post("/{task_key}/run", response_model=RunScheduledTaskResponse)
def run_scheduled_task_now(
    task_key: str,
    current_user: dict = Depends(require_auth),
) -> RunScheduledTaskResponse:
    from emuwarez_uploadrr.services.background_runs import AlreadyRunning
    from emuwarez_uploadrr.services.scheduler import UnknownTask, start_scheduled_task
    with open_db() as conn:
        try:
            run = start_scheduled_task(conn, task_key)
        except AlreadyRunning:
            raise HTTPException(status_code=409, detail=t("Esta tarea ya se está ejecutando."))
        except ValueError as exc:
            code = status.HTTP_404_NOT_FOUND if isinstance(exc, UnknownTask) else status.HTTP_400_BAD_REQUEST
            raise HTTPException(status_code=code, detail=texto_de_error(exc))
    return RunScheduledTaskResponse(task_key=task_key, status="started", run=run)


@router.get("/{task_key}/logs", response_model=TaskRunLogsResponse)
def get_scheduled_task_logs(
    task_key: str,
    limit: int = Query(default=20, ge=1, le=200),
    current_user: dict = Depends(require_auth),
) -> TaskRunLogsResponse:
    from emuwarez_uploadrr.services.scheduler import historial_de_tarea
    with open_db() as conn:
        try:
            history = historial_de_tarea(conn, task_key, limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=texto_de_error(exc)) from None
    return TaskRunLogsResponse(task_key=task_key, **history)
