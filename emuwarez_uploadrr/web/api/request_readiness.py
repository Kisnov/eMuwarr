"""Phase 8B — Request readiness and prioritization endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from emuwarez_uploadrr.i18n import t
from ..dependencies import open_db, require_auth
from ..schemas import (
    RequestReadinessResponse,
    RequestReadinessListResponse,
    RequestCandidateResponse,
)

router = APIRouter(tags=["request_readiness"])


def _rr_to_response(r: dict) -> RequestReadinessResponse:
    return RequestReadinessResponse(
        id=r.get("id", 0),
        request_item_id=r["request_item_id"],
        title=r.get("title"),
        emu_id=r.get("emu_id"),
        best_library_item_id=r.get("best_library_item_id"),
        status=r["status"],
        recommended_action=r.get("recommended_action"),
        compatibility_score=r.get("compatibility_score"),
        upload_readiness_score=r.get("upload_readiness_score"),
        blockers=r.get("blockers") or [],
        reasons=r.get("reasons") or [],
        candidate_summary=r.get("candidate_summary") or [],
        last_evaluated_at=r.get("last_evaluated_at"),
        updated_at=r.get("updated_at"),
    )


def _candidate_to_response(c: dict) -> RequestCandidateResponse:
    return RequestCandidateResponse(
        id=c.get("id", 0),
        request_item_id=c["request_item_id"],
        library_item_id=c["library_item_id"],
        candidate_rank=c.get("candidate_rank", 0),
        match_status=c.get("match_status", ""),
        match_score=c.get("match_score"),
        compatibility_status=c.get("compatibility_status"),
        compatibility_score=c.get("compatibility_score"),
        readiness_status=c.get("readiness_status"),
        readiness_score=c.get("readiness_score"),
        blockers=c.get("blockers") or [],
        reasons=c.get("reasons") or [],
        lib_title=c.get("lib_title"),
        local_status=c.get("local_status"),
        resolution=c.get("resolution"),
        source=c.get("source"),
    )


# ---------------------------------------------------------------------------
# GET /api/requests/readiness
# ---------------------------------------------------------------------------

@router.get("/requests/readiness", response_model=RequestReadinessListResponse)
def list_readiness(
    status: str | None = Query(None),
    action: str | None = Query(None),
    search: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(require_auth),
) -> RequestReadinessListResponse:
    from emuwarez_uploadrr.services.request_readiness import list_request_readiness
    filters = {k: v for k, v in {
        "status": status, "action": action, "search": search,
    }.items() if v is not None}
    with open_db() as conn:
        items = list_request_readiness(conn, filters=filters, limit=limit, offset=offset)
    return RequestReadinessListResponse(
        items=[_rr_to_response(i) for i in items],
        total=len(items),
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# GET /api/requests/{id}/readiness
# ---------------------------------------------------------------------------

@router.get("/requests/{request_id}/readiness", response_model=RequestReadinessResponse)
def get_readiness(
    request_id: int,
    current_user: dict = Depends(require_auth),
) -> RequestReadinessResponse:
    from emuwarez_uploadrr.services.request_readiness import get_request_readiness
    with open_db() as conn:
        data = get_request_readiness(request_id, conn)
    if not data:
        raise HTTPException(status_code=404, detail=t("Readiness no calculado para esta petición"))
    return _rr_to_response(data)


# ---------------------------------------------------------------------------
# GET /api/requests/{id}/candidates
# ---------------------------------------------------------------------------

@router.get("/requests/{request_id}/candidates", response_model=list[RequestCandidateResponse])
def list_candidates(
    request_id: int,
    current_user: dict = Depends(require_auth),
) -> list[RequestCandidateResponse]:
    from emuwarez_uploadrr.services.request_readiness import get_candidates_for_request
    with open_db() as conn:
        # Verify request exists
        from ...services.request_readiness import request_exists
        if not request_exists(request_id, conn):
            raise HTTPException(status_code=404, detail=t("Petición no encontrada"))
        items = get_candidates_for_request(request_id, conn)
    return [_candidate_to_response(c) for c in items]
