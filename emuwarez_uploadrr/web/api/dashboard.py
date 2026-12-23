"""Real dashboard endpoints (Phase 4 / Phase 6D)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..dependencies import open_db, require_auth
from ..schemas import (
    DashboardRecommendationItem, DashboardRecommendationsResponse,
    DashboardSummaryResponse, EmuProfileResponse,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def dashboard_summary(current_user: dict = Depends(require_auth)) -> DashboardSummaryResponse:
    from emuwarez_uploadrr.services.library import get_dashboard_summary
    with open_db() as conn:
        summary = get_dashboard_summary(conn)
        # Los contadores de peticiones y de subidas los calculan sus propios
        # servicios: el criterio de "Compatible", "Mías" y "Reclamadas" es de
        # dominio, no de HTTP (auditoría, hallazgo 6.2).
        from emuwarez_uploadrr.services.requests import dashboard_request_counters
        summary.update(dashboard_request_counters(conn))

        from emuwarez_uploadrr.services.upload_queue import dashboard_upload_counters
        summary.update(dashboard_upload_counters(conn))

        from emuwarez_uploadrr.services.instance_watch import down_instances
        summary["instancias_caidas"] = down_instances(conn)
        from emuwarez_uploadrr.services.tmdb_health import tmdb_error
        summary["tmdb_error"] = tmdb_error(conn)
        from emuwarez_uploadrr.services.system_stats import config_low_space
        summary["config_low_space"] = config_low_space(conn)

        # Phase 8A: diagnostic counts
        try:
            from emuwarez_uploadrr.services.library import get_dashboard_diagnostics
            diag_counts = get_dashboard_diagnostics(conn)
            summary.update(diag_counts)
        except Exception:
            pass

        # Phase 8B: request readiness counts
        try:
            from emuwarez_uploadrr.services.request_readiness import get_dashboard_readiness_counts
            readiness_counts = get_dashboard_readiness_counts(conn)
            summary.update(readiness_counts)
        except Exception:
            pass

    return DashboardSummaryResponse(**summary)


@router.get("/recommendations", response_model=DashboardRecommendationsResponse)
def dashboard_recommendations(
    limit: int = Query(default=100, ge=0, le=100000),  # 0 = sin límite
    current_user: dict = Depends(require_auth),
) -> DashboardRecommendationsResponse:
    """Phase 11G — 'Recomendaciones': actionable content in three ranked groups
    (compatible request → unique/upload → missing/request). Replaces the old
    request-priority feed shown under 'Actividad reciente'."""
    from emuwarez_uploadrr.services.library import get_dashboard_recommendations
    totals: dict[int, int] = {}
    with open_db() as conn:
        rows = get_dashboard_recommendations(conn, limit=limit, totals=totals)
    return DashboardRecommendationsResponse(
        group_totals={str(g): n for g, n in totals.items()},
        items=[
            DashboardRecommendationItem(**{k: r.get(k) for k in DashboardRecommendationItem.model_fields})
            for r in rows
        ]
    )


@router.get("/emu-perfil", response_model=EmuProfileResponse)
def dashboard_emu_profile(current_user: dict = Depends(require_auth)) -> EmuProfileResponse:
    """Tu cuenta de eMuwarez y la de cada otro tracker con clave; se vuelven a leer como mucho una vez por hora."""
    from emuwarez_uploadrr.services.emu_profile import profiles
    with open_db() as conn:
        return EmuProfileResponse(**profiles(conn))


@router.post("/emu-perfil/actualizar", response_model=EmuProfileResponse)
def dashboard_emu_profile_refresh(current_user: dict = Depends(require_auth)) -> EmuProfileResponse:
    """«Actualizar»: las vuelve a leer si la última vez fue hace más de un minuto."""
    from emuwarez_uploadrr.services.emu_profile import profiles
    with open_db() as conn:
        return EmuProfileResponse(**profiles(conn, refresh=True))
