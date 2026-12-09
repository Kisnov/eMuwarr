"""API endpoints for season-pack planning + per-episode views — one release
for a whole Temporada, mirroring the single-item nomenclature/mediainfo/
track-remux endpoints in web/api/nomenclature.py but scoped to a season_id.

Applying/uploading a season is NOT triggered here — that's the same
POST /library/{item_id}/upload/queue endpoint a single file uses
(web/api/uploads.py), pointed at the season's own library_items id;
services/upload_queue.py's season branch drives services/season_pack.py's
apply_season_pack() internally once the job gets its turn."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query

from ...database import connect, init_db
from ...i18n import t
from ...services import trackers
from ...services.season_pack import (
    build_season_pack_plan,
    get_season_episode_mediainfo,
    get_season_episode_names,
    get_season_episode_remux_previews,
    get_season_plan_progress,
    preview_season_pack_title,
    recalcular_audio_del_pack,
)
from ..dependencies import require_auth
from ..runtime import _db_path
from ..schemas import SeasonPackFieldsPreviewBody, SeasonPackPlanResponse

router = APIRouter(tags=["season-pack"])


def _get_conn():
    conn = connect(_db_path())
    init_db(conn)
    return conn


def _languages(raw_value: str | None) -> dict | None:
    """{"2": "spa"} del parámetro `idiomas`; un JSON roto cuenta como nada elegido.
    Lo que no sea una opción válida lo descarta el servicio (idiomas_por_posicion)."""
    try:
        data = json.loads(raw_value) if raw_value else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


@router.get("/library/season/{season_id}/pack-preview", response_model=SeasonPackPlanResponse)
def preview_season_pack(
    season_id: int,
    provider: str | None = Query(None),
    # {"2": "spa"}: el idioma elegido para la pista de audio 2 de todos los capítulos.
    idiomas: str | None = Query(None),
    # El tracker de cuyas normas de idioma es el plan (emu, nobs…); sin él, eMuwarez.
    tracker: str | None = Query(None),
    # The Tag chosen in the wizard ("" = «Sin Tag»); without it, the pack's own. It decides the tracker's banned groups.
    tag: str | None = Query(None),
    current_user: dict = Depends(require_auth),
):
    """Can take a while for a big season (real work per episode) — poll
    GET .../pack-preview/progress concurrently for a live "N de M" counter.

    `provider`: el Proveedor elegido en el asistente, sobre todo para salir de
    un plan bloqueado por capítulos con proveedores distintos.

    `tracker`: el primero de los elegidos en el asistente; un pack que solo admite otro tracker no se bloquea por las
    normas de eMuwarez. Uno desconocido es un 422."""
    try:
        tracker = trackers.obtener(tracker or trackers.POR_DEFECTO).id
    except ValueError:
        raise HTTPException(status_code=422, detail=t("Tracker desconocido: {tracker}.", tracker=tracker)) from None
    with _get_conn() as conn:
        # "" (?provider=) es "Sin proveedor" elegido a mano; sin parámetro, se detecta.
        plan = build_season_pack_plan(season_id, conn=conn,
                                      provider_override=None if provider is None else provider.strip(),
                                      idiomas_audio=_languages(idiomas), tag_override=tag,
                                      **({} if tracker == trackers.POR_DEFECTO else {"tracker": tracker}))
    if plan["status"] == "blocked" and plan["errors"] == [t("Temporada no encontrada.")]:
        raise HTTPException(status_code=404, detail=t("Temporada no encontrada."))
    return SeasonPackPlanResponse(**plan)


@router.get("/library/season/{season_id}/pack-audio")
def season_pack_audio(
    season_id: int,
    idiomas: str | None = Query(None),
    current_user: dict = Depends(require_auth),
) -> dict:
    """El audio del pack con los idiomas elegidos para las pistas sin idioma,
    sin rehacer el plan entero: respalda el selector de idioma del asistente."""
    with _get_conn() as conn:
        return recalcular_audio_del_pack(season_id, _languages(idiomas), conn=conn)


@router.post("/library/season/{season_id}/pack-preview-fields")
def preview_season_pack_fields(
    season_id: int, body: SeasonPackFieldsPreviewBody, current_user: dict = Depends(require_auth),
) -> dict:
    """Cheap live preview of the season pack title while editing Source/
    Proveedor/Tag in the wizard (season_id unused — every value needed is
    already in the request body, no DB/disk work at all; kept in the URL
    only for consistency with the rest of this file's per-season routes)."""
    return preview_season_pack_title(body.model_dump())


@router.post("/library/season/{season_id}/pack-preview/cancel")
def cancel_season_pack_preview(season_id: int, current_user: dict = Depends(require_auth)) -> dict:
    """Abandon an in-flight pack-preview build. Called when the user closes the
    wizard while "Comprobando N de M capítulos…" is still running: building a
    plan is one build_nomenclature_proposal per episode, so without this the
    server kept working through a whole season nobody was waiting for. The
    build stops at its next episode boundary. Safe to call when nothing is
    running: solo alcanza a las peticiones que ya habían entrado, calculando o
    esperando su turno, y nunca al plan de un trabajo de la cola."""
    from emuwarez_uploadrr.services.season_pack import request_season_plan_cancel
    request_season_plan_cancel(season_id)
    return {"status": "cancelling"}


@router.get("/library/season/{season_id}/pack-preview/progress")
def preview_season_pack_progress(season_id: int, current_user: dict = Depends(require_auth)) -> dict:
    """Live progress of a pack-preview build in flight for this season —
    {done, total, current_title}. Meant to be polled while the GET above is
    running; returns the empty/initial shape if none is running."""
    return get_season_plan_progress(season_id)


@router.get("/library/season/{season_id}/episode-names")
def season_episode_names(
    season_id: int,
    provider: str | None = Query(default=None),
    idiomas: str | None = Query(default=None),
    current_user: dict = Depends(require_auth),
) -> dict:
    """Per-episode final torrent name + internal MKV title — backs "Ver
    nombre de todos los capítulos" (a season pack has no single "título del
    archivo interno", each episode file has its own).

    `provider`: el Proveedor del pack, que vale para todos sus capítulos. El
    Source y el Tag del pack no: cada capítulo lleva los suyos."""
    with _get_conn() as conn:
        return get_season_episode_names(
            season_id, conn=conn, provider_override=provider, idiomas_audio=_languages(idiomas),
        )


@router.get("/library/season/{season_id}/episode-mediainfo")
def season_episode_mediainfo(season_id: int, current_user: dict = Depends(require_auth)) -> dict:
    """Per-episode MediaInfo report — backs "Ver MediaInfo" for a season target."""
    with _get_conn() as conn:
        return get_season_episode_mediainfo(season_id, conn=conn)


@router.get("/library/season/{season_id}/episode-remux-preview")
def season_episode_remux_preview(
    season_id: int,
    idiomas: str | None = Query(default=None),
    current_user: dict = Depends(require_auth),
) -> dict:
    """Per-episode track remux plan — backs "Ver Pistas" for a season target
    (read-only preview; no manual per-track overrides for season packs, salvo
    el idioma de las pistas sin idioma, elegido una vez para todo el pack)."""
    with _get_conn() as conn:
        return get_season_episode_remux_previews(season_id, conn=conn, idiomas_audio=_languages(idiomas))
