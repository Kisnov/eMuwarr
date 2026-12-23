"""Phase 8B — Request readiness evaluation and prioritization.

Computes per-request:
  - best local candidate
  - compatibility score
  - upload readiness score
  - priority bucket and score
  - recommended action
  - blockers

All operations are read-only against ARR and eMuwarez.
Only local tables (request_readiness, request_candidates, request_items) are written.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from ..i18n import N_, t
from ..models import LocalStatus
from .compatibility import (
    classify_request_match,
    estado_emu_de,
    match_request_to_library,
    parse_resolution,
    parse_source,
    reclamada_por,
)
from .settings import leer_ajuste
from .trackers import EMU, POR_DEFECTO, obtener


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------

def _compute_upload_readiness_score(lib: dict) -> tuple[float, list[str]]:
    """
    Returns (score 0-100, reasons).

    Scoring:
        +20  local_status available
        +20  file_exists true
        +15  no queue blockers
        +15  no history errors
        +15  nomenclature correct/prepared
        +15  preflight ready (prepared_path exists)
    """
    score = 0.0
    reasons: list[str] = []

    local_status = lib.get("local_status") or ""
    if local_status == "Disponible":
        score += 20
        reasons.append(t("disponible"))

    file_exists = lib.get("file_exists")
    if file_exists is True or file_exists == 1:
        score += 20
        reasons.append(t("archivo en disco"))

    queue_status = lib.get("arr_queue_status") or ""
    if queue_status not in ("import_error",):
        score += 15
        reasons.append(t("sin bloqueo de cola"))

    history_status = lib.get("arr_history_status") or ""
    history_event = lib.get("arr_history_event_type") or ""
    history_error = lib.get("arr_history_error")
    has_history_error = history_status == "error" or "Fail" in history_event or bool(history_error)
    if not has_history_error:
        score += 15
        reasons.append(t("sin error historial"))

    nomenclature = lib.get("nomenclature_status") or ""
    prepared_path = lib.get("prepared_path")
    if nomenclature in ("Correcta", "correct") or prepared_path:
        score += 15
        reasons.append(t("nomenclatura ok"))

    if prepared_path:
        score += 15
        reasons.append(t("preflight listo"))

    return round(min(100.0, score), 1), reasons


# ---------------------------------------------------------------------------
# Readiness rules
# ---------------------------------------------------------------------------

# Estados de preparación, el más accionable primero. Es el único orden: desempata entre los candidatos de una
# misma petición (select_best_candidate) y ordena la lista (list_request_readiness).
_STATUS_RANK: dict[str, int] = {
    "ready_to_upload": 0,
    "preflight_needed": 1,
    "needs_nomenclature": 2,
    "downloading": 3,
    "pending_import": 4,
    "uploading": 5,
    "partially_available": 6,
    "spec_mismatch": 7,
    "excluded_group": 8,
    "no_castellano": 9,
    "not_allowed": 10,
    "no_local_match": 11,
    "file_missing": 12,
    "import_error": 13,
    "claimed": 14,
    "claimed_unknown": 15,
    "pending_approval": 16,
    "filled": 17,
    "already_exists": 18,
    "uploaded": 19,
}

# A request in one of these states is no longer yours to fill: someone else claimed it, it waits for approval, it is
# already filled, the tracker already has it, or you have uploaded it (or are uploading it). Requests shows them under
# «Cerradas» (frontend `GRUPO_POR_PREPARACION`), and the Panel's recommendations leave them out.
CLOSED_STATUSES: frozenset[str] = frozenset({
    "claimed", "claimed_unknown", "pending_approval", "filled", "already_exists", "uploaded", "uploading",
})

# A request in one of these states can be filled with what you have: Requests shows them under «Lista para subir»
# (frontend `GRUPO_POR_PREPARACION`), and they are the only ones the Panel recommends, the notices announce and the
# widget counts. The wizard prepares the file and adapts the name itself, so the last two count too.
READY_STATUSES: frozenset[str] = frozenset({"ready_to_upload", "preflight_needed", "needs_nomenclature"})

# Por qué una petición que no está abierta para ti no es «lista para subir». La reclamada por ti no está aquí:
# esa sí se puede subir. Si no se sabe quién la reclamó, se trata como de otro. `{tracker}` es el tracker de la petición.
_ESTADO_EMU_BLOQUEA = {
    ("Reclamado", "otro"): ("claimed", N_("petición reclamada por otro usuario en {tracker}")),
    ("Reclamado", "desconocido"): (
        "claimed_unknown", N_("petición reclamada en {tracker}; no se sabe por quién y se trata como de otro")),
    ("Pendiente", None): ("pending_approval", N_("petición pendiente de aprobación en {tracker}")),
    ("Llena", None): ("filled", N_("petición ya llena en {tracker}")),
}


def _evaluate_readiness(
    lib: Optional[dict],
    req: dict,
    cls: Optional[dict],
    compat_reasons: list[str],
    readiness_reasons: list[str],
    variante_en_emuwarez: bool = True,
    mi_usuario: "dict[str, str] | str | None" = None,
) -> dict:
    """Apply readiness rules. Returns status, action, blockers, reasons.

    `cls` es la clasificación de classify_request_match (la misma que enseña la lista de peticiones).
    `variante_en_emuwarez`: si eMuwarez ya tiene la resolución y el tipo que pide la petición."""
    blockers: list[str] = []
    reasons: list[str] = list(compat_reasons) + list(readiness_reasons)

    # No candidate at all
    if not lib:
        return {
            "status": "no_local_match",
            "action": "review_arr",
            "blockers": [t("sin candidato local")],
            "reasons": reasons,
        }

    local_status = lib.get("local_status") or ""
    file_exists = lib.get("file_exists")
    nomenclature = lib.get("nomenclature_status") or ""
    prepared_path = lib.get("prepared_path")
    queue_status = lib.get("arr_queue_status") or ""
    history_error = lib.get("arr_history_error")
    history_status = lib.get("arr_history_status") or ""
    history_event = lib.get("arr_history_event_type") or ""
    has_history_error = history_status == "error" or "Fail" in history_event or bool(history_error)
    upload_status = lib.get("local_status") or ""
    tracker = obtener(req.get("tracker") or POR_DEFECTO).nombre

    # Already uploaded/uploading
    if upload_status in ("Subiendo", "uploading"):
        return {"status": "uploading", "action": "view_upload", "blockers": [], "reasons": reasons}
    if upload_status in ("Subido", "uploaded"):
        return {"status": "uploaded", "action": "view_upload", "blockers": [], "reasons": reasons}

    # La petición no está abierta para ti: otro la ha reclamado, espera aprobación o ya está llena.
    estado = estado_emu_de(req, mi_usuario)
    if estado:
        quien = reclamada_por(req, mi_usuario) if estado == "Reclamado" else None
        status, motivo = _ESTADO_EMU_BLOQUEA[(estado, quien)]
        return {"status": status, "action": "none", "blockers": [t(motivo, tracker=tracker)], "reasons": reasons}
    if reclamada_por(req, mi_usuario) == "ti":
        reasons.append(t("petición reclamada por ti"))

    # Ya está en el tracker y tu copia no aporta nada (ni resolución, ni fuente, ni idioma): sería un duplicado.
    # Pero una petición está abierta porque falta SU variante: si el tracker no la tiene, no es un duplicado.
    if (lib.get("emu_in_catalog") == 1 and not json.loads(lib.get("emu_aportes") or "[]")
            and variante_en_emuwarez):
        blockers.append(t("ya existe en {tracker}", tracker=tracker))
        return {"status": "already_exists", "action": "ignore_already_exists", "blockers": blockers, "reasons": reasons}

    # Queue states
    if queue_status == "downloading":
        return {"status": "downloading", "action": "wait_download", "blockers": [], "reasons": reasons}
    if queue_status == "queued":
        return {"status": "downloading", "action": "wait_download", "blockers": [], "reasons": reasons}
    if queue_status == "pending_import":
        blockers.append(t("pendiente de importación ARR"))
        return {"status": "pending_import", "action": "review_arr", "blockers": blockers, "reasons": reasons}
    if queue_status == "import_error":
        blockers.append(t("error de importación ARR"))
        return {"status": "import_error", "action": "review_arr", "blockers": blockers, "reasons": reasons}

    # File missing
    if local_status == "Disponible" and (file_exists is False or file_exists == 0):
        blockers.append(t("archivo no encontrado en disco"))
        return {"status": "file_missing", "action": "verify_file", "blockers": blockers, "reasons": reasons}

    # History error + not available
    if has_history_error and local_status != "Disponible":
        blockers.append(t("error historial ARR: {error}", error=history_error or history_event))
        return {"status": "import_error", "action": "review_arr", "blockers": blockers, "reasons": reasons}

    # Another tracker's release that it forbids re-uploading (see requests.clasificar_peticion).
    def _excluded() -> dict:
        blockers.append(t("copia de un grupo de otro tracker que no permite resubirla: {grupos}",
                          grupos=", ".join(cls["excluded_groups"])))
        return {"status": "excluded_group", "action": "review_arr", "blockers": blockers, "reasons": reasons}
    excluded = bool(cls and cls.get("excluded_groups"))

    # Partially available (some but not all children present, series/season
    # rollup only) — distinct from a true no-match: a real local candidate
    # exists, it's just incomplete.
    if local_status == LocalStatus.PARTIAL.value:
        if excluded:
            return _excluded()
        faltan = lib.get("capitulos_que_faltan")
        if faltan and faltan["n"] == 1:
            blockers.append(t("te falta 1 capítulo: {lista}", lista=faltan["lista"]))
        elif faltan:
            blockers.append(t("te faltan {n} capítulos: {lista}", n=faltan["n"], lista=faltan["lista"]))
        else:
            blockers.append(t("serie/temporada parcialmente disponible"))
        return {"status": "partially_available", "action": "review_arr", "blockers": blockers, "reasons": reasons}

    # Not locally available
    if local_status != "Disponible":
        return {"status": "no_local_match", "action": "review_arr", "blockers": [f"local_status={local_status}"], "reasons": reasons}

    # Available from here — file must exist or be unverified
    if file_exists is False or file_exists == 0:
        blockers.append(t("archivo no encontrado en disco"))
        return {"status": "file_missing", "action": "verify_file", "blockers": blockers, "reasons": reasons}

    # La copia tiene que cumplir lo pedido (igual o mejor): una de 1080p WEB-DL no atiende un 2160p Remux.
    if cls and (cls["resolution_match"] is False or cls["source_match"] is False):
        faltan = [n for n, ok in ((t("resolución"), cls["resolution_match"]), (t("fuente"), cls["source_match"])) if ok is False]
        blockers.append(t("la copia no cumple lo pedido ({faltan})", faltan=", ".join(faltan)))
        return {"status": "spec_mismatch", "action": "review_arr", "blockers": blockers, "reasons": reasons}
    if excluded:
        return _excluded()

    # eMuwarez es un tracker español: solo admite contenido con castellano, en el audio o, si no, en los subtítulos
    # (la misma regla que la comprobación «Tiene castellano» de la subida y las cifras de la biblioteca). Solo bloquea
    # lo confirmado sin castellano en ninguno de los dos; si aún no se ha leído, lo decide la comprobación previa.
    if lib.get("has_spanish_ok") == 0:
        blockers.append(t("sin castellano: ni el audio ni los subtítulos están en castellano"))
        return {"status": "no_castellano", "action": "review_arr", "blockers": blockers, "reasons": reasons}
    # Another tracker's own rules (languages, banned groups, minimum resolution, films only): see build_request_candidates.
    if lib.get("motivo_tracker"):
        blockers.append(lib["motivo_tracker"])
        return {"status": "not_allowed", "action": "review_arr", "blockers": blockers, "reasons": reasons}

    # Nomenclature
    if nomenclature in ("No adaptada", "not_adapted"):
        return {"status": "needs_nomenclature", "action": "adapt_nomenclature", "blockers": [], "reasons": reasons}

    # Preflight needed
    if nomenclature in ("Correcta", "correct") and not prepared_path:
        return {"status": "preflight_needed", "action": "run_preflight", "blockers": [], "reasons": reasons}

    # Ready to upload
    if prepared_path:
        return {"status": "ready_to_upload", "action": "upload", "blockers": [], "reasons": reasons}

    # Fallback available
    return {"status": "preflight_needed", "action": "run_preflight", "blockers": [], "reasons": reasons}


# ---------------------------------------------------------------------------
# Core evaluation
# ---------------------------------------------------------------------------

def _estado_de_subida(conn: sqlite3.Connection, req: dict, rows: list[int]) -> Optional[str]:
    """«uploaded» or «uploading» if you have uploaded (or are uploading) this request to its tracker; None otherwise.

    An upload counts when it is linked to the request, or when it is of a row the request asks for (`rows`: each
    candidate's season or episode that gives what was asked, not the series) to the same tracker and was created after the request was: an
    older upload of that row is what the tracker already had when someone asked for it. Uploaded means completed or
    with its torrent on the tracker (`torrent_subido`, a job that failed afterwards in qBittorrent); uploading, a live
    job, or one in 'ready' waiting for its slot."""
    from .upload_queue import original_cambiado
    from .upload_states import ACTIVE_JOB_STATUSES
    created = req.get("created_at")
    jobs = conn.execute(
        """SELECT status, stage, torrent_subido, request_item_id, library_item_id, huellas_preparacion_json
           FROM upload_jobs
           WHERE tracker = ? AND (request_item_id = ? OR (
               library_item_id IN (SELECT value FROM json_each(?))
               AND (? IS NULL OR datetime(created_at) >= datetime(?))))""",
        (req.get("tracker") or POR_DEFECTO, req["id"], json.dumps(rows), created, created),
    ).fetchall()
    # An unlinked upload counts only for the file it uploaded: one Radarr/Sonarr has since replaced on that row (an
    # upgrade from 720p to the 2160p asked for) is not what the request asks for, even if the row now is. Without the
    # fingerprints of what it uploaded (before they were recorded) that can't be told, so it doesn't count either: the
    # request then closes when the tracker shows it filled. A live job that hasn't prepared yet (queued, waiting for its
    # slot) has none either, but it is about to upload the row's current file, so it counts as uploading.
    def _live(j: sqlite3.Row) -> bool:
        return j["status"] in ACTIVE_JOB_STATUSES or (j["status"] == "ready" and j["stage"] == "queued")

    jobs = [j for j in jobs if j["request_item_id"] == req["id"]
            or (j["huellas_preparacion_json"] and not original_cambiado(conn, dict(j)))
            or (not j["huellas_preparacion_json"] and _live(j))]
    if any(j["status"] == "completed" or j["torrent_subido"] for j in jobs):
        return "uploaded"
    if any(_live(j) for j in jobs):
        return "uploading"
    return None


def requests_of_upload(conn: sqlite3.Connection, job_id: int) -> set[int]:
    """The requests an upload can change the readiness of: the one it is linked to, and those of its tracker with a
    candidate on its row or the season or series above it (a candidate is the row the matcher found)."""
    job = conn.execute("SELECT request_item_id, library_item_id, tracker FROM upload_jobs WHERE id = ?",
                       (job_id,)).fetchone()
    if not job:
        return set()
    ids = {int(job["request_item_id"])} if job["request_item_id"] is not None else set()
    if job["library_item_id"] is not None:
        # Candidates, and matches too: a request matched but not evaluated yet has no candidate row.
        ids |= {int(r[0]) for r in conn.execute(
            """WITH line(id) AS (
                   SELECT ?2 UNION SELECT parent_id FROM library_items WHERE id = ?2
                   UNION SELECT p.parent_id FROM library_items h JOIN library_items p ON p.id = h.parent_id
                         WHERE h.id = ?2)
               SELECT rc.request_item_id FROM request_candidates rc JOIN request_items ri ON ri.id = rc.request_item_id
               WHERE ri.tracker = ?1 AND rc.library_item_id IN (SELECT id FROM line)
               UNION
               SELECT rm.request_item_id FROM request_matches rm JOIN request_items ri ON ri.id = rm.request_item_id
               WHERE ri.tracker = ?1 AND rm.library_item_id IN (SELECT id FROM line)""",
            (job["tracker"] or POR_DEFECTO, job["library_item_id"]))}
    return ids


def refresh_after_upload(job_id: int) -> None:
    """Re-evaluate, in the background, the requests an upload that was queued or has finished can change, and tell
    the interface. Never raises: the upload's own state is already written."""
    import threading

    def _run() -> None:
        from ..database import connect
        from .backup_service import background_db_writer
        from .events import EVENT_SYNC_FINISHED, publish
        from .requests import _CRUZANDO
        try:
            with background_db_writer():  # a restore waits for it
                conn = connect()
                try:
                    with _CRUZANDO:
                        ids = requests_of_upload(conn, job_id)
                        if not ids:
                            return
                        library = _biblioteca(conn)
                        for rid in sorted(ids):
                            evaluate_request_readiness(rid, conn, library)
                finally:
                    conn.close()
            publish(EVENT_SYNC_FINISHED, {"que": "peticiones"})
        except Exception:
            logging.getLogger("emuwarez.requests").exception(
                "No se pudo recalcular la preparación de las peticiones de la subida %s", job_id)

    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        logging.getLogger("emuwarez.requests").exception("No se pudo lanzar el recálculo tras la subida %s", job_id)


def score_request_candidate(
    req: dict, lib: dict, cls: Optional[dict] = None, variante_en_emuwarez: bool = True,
    mi_usuario: "dict[str, str] | str | None" = None,
) -> dict:
    """Score a single (request, library_item) pair. `cls`: su clasificación, si ya se calculó con lo que de verdad
    tiene lo pedido (los capítulos de una temporada); si no, se clasifica `lib` tal cual."""
    if cls is None:
        cls = classify_request_match(req, lib, mi_usuario=mi_usuario)
    readiness_score, readiness_reasons = _compute_upload_readiness_score(lib)

    readiness_result = _evaluate_readiness(
        lib, req, cls, cls["reasons"], readiness_reasons, variante_en_emuwarez, mi_usuario)

    return {
        "library_item_id": lib.get("id"),
        "match_status": cls["status"],
        "match_score": cls["confidence"],
        "compatibility_status": cls["status"],
        "compatibility_score": round(cls["confidence"] * 100, 1),
        "readiness_status": readiness_result["status"],
        "readiness_score": readiness_score,
        "blockers": readiness_result["blockers"],
        "reasons": readiness_result["reasons"],
        "recommended_action": readiness_result["action"],
    }


def select_best_candidate(candidates: list[dict]) -> Optional[dict]:
    """Pick the best candidate from a scored list: the surest match first (an ID
    match before a title one, so a wrong title match that happens to be ready
    never beats the right item), then the copy that meets more of what the
    request asks (resolution and source: with Radarr and Radarr 4K, a ready 1080p
    copy must not beat the 2160p one a 2160p request asks for), then real
    readiness status (most-actionable first, see _STATUS_RANK), and only then
    compatibility_score. This is candidate matching, not a "priority" ranking — no
    numeric priority score/bucket involved."""
    if not candidates:
        return None
    return sorted(
        candidates,
        key=lambda c: (-c["match_confidence"], -c["cumple"], _STATUS_RANK.get(c["readiness_status"], 99),
                       -c["compatibility_score"]),
    )[0]


# Lo que se puntúa de la fila que pide la petición; ids, título y tipo siguen siendo los de la fila emparejada.
_LEER_FILA_PEDIDA = (
    "SELECT item_type, local_status, resolution, source, nomenclature_status, prepared_path, file_exists, "
    "arr_queue_status, arr_history_status, arr_history_event_type, arr_history_error, emu_in_catalog, emu_aportes, "
    "has_spanish_ok, id, instance_id FROM library_items WHERE id = ?"
)


def _biblioteca(conn: sqlite3.Connection) -> list[dict]:
    """Las filas candidatas, sin los capítulos ni el raw_json. Recorre la tabla entera: un refresco la lee una vez.
    Without the *Arr queue/history diagnosis that is too old to trust (arr_health.sin_diagnostico_viejo)."""
    from .arr_health import diagnosticos_vigentes, sin_diagnostico_viejo
    vigentes = diagnosticos_vigentes(conn)
    return [sin_diagnostico_viejo(dict(r), vigentes) for r in conn.execute(
        """
        SELECT id, item_type, title, year, tmdb_id, imdb_id, tvdb_id, local_status,
               resolution, source, nomenclature_status, prepared_path,
               file_exists, arr_queue_status, arr_history_status,
               arr_history_event_type, arr_history_error, season_number,
               emu_in_catalog, emu_aportes, has_spanish_ok, release_group, instance_id
        FROM library_items
        WHERE item_type != 'episode'
        ORDER BY updated_at DESC
        """
    ).fetchall()]


# An episode that counts as had: on disk, or already uploaded or uploading (requests._AVAILABLE, without the rollup's
# «Parcial»).
_CAPITULO_TENIDO = (LocalStatus.AVAILABLE.value, LocalStatus.UPLOADED.value, LocalStatus.UPLOADING.value)
# A series with many incomplete seasons names the first ones only; the count is always the whole.
_TEMPORADAS_NOMBRADAS = 5


def _capitulos_que_faltan(conn: sqlite3.Connection, fila_id: int, item_type: str) -> Optional[dict]:
    """{n, lista} of the episodes an incomplete season or series doesn't have yet: «3, 5-8» for a season,
    «temporada 1: 3; temporada 2: 1-10» for a series (leaving out specials when Ajustes says so). One query, only for
    an incomplete candidate. None when there is nothing to name."""
    if item_type == "season":
        filas = conn.execute(
            "SELECT NULL AS season_number, episode_number FROM library_items WHERE parent_id = ? "
            "AND item_type = 'episode' AND episode_number IS NOT NULL AND local_status NOT IN (?, ?, ?) "
            "ORDER BY episode_number", (fila_id, *_CAPITULO_TENIDO)).fetchall()
    elif item_type == "series":
        sin_especiales = bool(leer_ajuste(conn, "series_ignore_specials"))
        filas = conn.execute(
            "SELECT se.season_number, e.episode_number FROM library_items e JOIN library_items se ON e.parent_id = se.id "
            "WHERE se.parent_id = ? AND se.item_type = 'season' AND e.item_type = 'episode' "
            "AND e.episode_number IS NOT NULL AND e.local_status NOT IN (?, ?, ?) "
            "AND NOT (? AND IFNULL(se.season_number, -1) = 0) ORDER BY se.season_number, e.episode_number",
            (fila_id, *_CAPITULO_TENIDO, sin_especiales)).fetchall()
    else:
        return None
    if not filas:
        return None
    from .season_pack import _numeros
    por_temporada: dict[Any, list[int]] = {}
    for fila in filas:
        por_temporada.setdefault(fila["season_number"], []).append(fila["episode_number"])
    if item_type == "season":
        lista = _numeros(por_temporada[None])
    else:
        partes = [t("temporada {season}: {episodes}", season="?" if temporada is None else temporada, episodes=_numeros(caps))
                  for temporada, caps in list(por_temporada.items())[:_TEMPORADAS_NOMBRADAS]]
        lista = "; ".join(partes) + ("; …" if len(por_temporada) > _TEMPORADAS_NOMBRADAS else "")
    return {"n": len(filas), "lista": lista}


def build_request_candidates(
    request_item_id: int, conn: sqlite3.Connection, library: Optional[list[dict]] = None,
) -> list[dict]:
    """Find and score all library candidates for a request."""
    req_row = conn.execute(
        "SELECT * FROM request_items WHERE id = ?", (request_item_id,)
    ).fetchone()
    if not req_row:
        return []
    req = dict(req_row)

    raw_matches = match_request_to_library(req, _biblioteca(conn) if library is None else library)
    if not raw_matches:
        return []

    from .arr_health import diagnosticos_vigentes, sin_diagnostico_viejo
    from .emu_catalog import catalogo_cubre, get_item_comparison
    from .tracker_rules import rules_for_upload
    from .requests import _scoped_library_id, clasificar_peticion, mis_usuarios

    mi_usuario = mis_usuarios(conn)
    vigentes = diagnosticos_vigentes(conn)
    tracker = obtener(req.get("tracker") or POR_DEFECTO)

    candidates = []
    for rank, m in enumerate(raw_matches[:10], start=1):
        lib = dict(m["item"])
        # La temporada o el capítulo pedidos se puntúan con sus propios datos, no con el resumen de la serie.
        destino = _scoped_library_id(conn, lib, req)
        pedida = sin_diagnostico_viejo(dict(conn.execute(_LEER_FILA_PEDIDA, (destino,)).fetchone()), vigentes)
        del pedida["id"], pedida["instance_id"]  # only read to tell the diagnosis' age
        fuera_de_alcance = req.get("req_scope") in ("season", "episode") and pedida["item_type"] != req["req_scope"]
        if tracker is not EMU and not fuera_de_alcance:
            # Las columnas de la biblioteca son de eMuwarez: lo que ya hay sale del catálogo local de ese tracker
            # (igual o mejor que tu copia = está y no aportas), y lo que admite, de sus normas. Una serie, temporada a
            # temporada (las que cuentan en su resumen).
            partes = [destino] if pedida["item_type"] != "series" else [i for (i,) in conn.execute(
                "SELECT id FROM library_items WHERE parent_id = ? AND item_type = 'season' AND NOT (? AND season_number = 0)",
                (destino, bool(leer_ajuste(conn, "series_ignore_specials"))))]
            conclusiones = [get_item_comparison(conn, i, tracker=tracker).get("conclusion") for i in partes]
            pedida.update(emu_in_catalog=int(bool(partes) and all(c and c["ya_lo_tiene"] for c in conclusiones)),
                          emu_aportes="[]")
            # Its rules always, not only when the copy has no Castilian: an English-only tracker refuses a Spanish dub,
            # and a banned group or a resolution below its minimum is refused whatever the languages. The Castilian
            # column is eMuwarez's rule, so it no longer decides here.
            if partes:
                reglas = [rules_for_upload(conn, dict(conn.execute("SELECT * FROM library_items WHERE id = ?",
                                                                   (i,)).fetchone()), tracker.id) for i in partes]
                refused = next((r for r in reglas if not r.permitido), None)
                pedida.update(has_spanish_ok=None, motivo_tracker=refused.motivo if refused else None)
        if fuera_de_alcance:
            # Lo pedido no está en la biblioteca, solo su serie o su temporada: no hay nada que preparar.
            pedida.update(local_status="Faltante", emu_in_catalog=None)
        if pedida["local_status"] == LocalStatus.PARTIAL.value and not fuera_de_alcance:
            pedida["capitulos_que_faltan"] = _capitulos_que_faltan(conn, destino, pedida["item_type"])
        del pedida["item_type"]
        # «Compatible» lo decide la misma función que la lista de peticiones (resolución y fuente pedidas, y la
        # temporada por su peor capítulo); aquí solo se añade lo que hace falta para poder subirlo.
        _, cls = clasificar_peticion(conn, req, lib, id_match=m["id_match"], title_match=m["title_match"],
                                     base_confidence=m["confidence"], mi_usuario=mi_usuario)
        lib.update(pedida)
        variante = True
        if lib.get("emu_in_catalog") == 1 and not json.loads(lib.get("emu_aportes") or "[]"):
            pide_res = req.get("requested_resolution") if parse_resolution(req.get("requested_resolution")) else None
            pide_tipo = req.get("requested_source") if parse_source(req.get("requested_source")) else None
            variante = not (pide_res or pide_tipo) or catalogo_cubre(conn, destino, pide_res, pide_tipo, tracker)
        scored = score_request_candidate(req, lib, cls, variante, mi_usuario)
        scored["candidate_rank"] = rank
        scored["destino"] = destino
        scored["fuera_de_alcance"] = fuera_de_alcance
        # Whether the row asked for is complete, apart from the status that won (an incomplete season of a banned group
        # reads «excluded_group», not «partially_available»).
        scored["incomplete"] = pedida["local_status"] == LocalStatus.PARTIAL.value
        scored["library_item_id"] = lib["id"]
        scored["match_confidence"] = m["confidence"]
        # Cuántas de las dos cosas que se piden (resolución y fuente) cumple esta copia.
        scored["cumple"] = sum(r is not False for r in (cls["resolution_match"], cls["source_match"]))
        candidates.append(scored)

    return candidates


def evaluate_request_readiness(
    request_item_id: int, conn: sqlite3.Connection, library: Optional[list[dict]] = None,
) -> dict[str, Any]:
    """Compute and persist readiness for a single request."""
    req_row = conn.execute(
        "SELECT * FROM request_items WHERE id = ?", (request_item_id,)
    ).fetchone()
    if not req_row:
        return {"ok": False, "error": t("Petición {id} no encontrada", id=request_item_id)}
    req = dict(req_row)

    candidates = build_request_candidates(request_item_id, conn, library)
    best = select_best_candidate(candidates)
    # Only a copy that gives what was asked can close the request through an unlinked upload: a 720p upload of the same
    # film doesn't fill a 2160p request, nor an incomplete season (or the whole series, when the season asked for isn't
    # in the library) a season request.
    upload_state = _estado_de_subida(conn, req, sorted({
        c["destino"] for c in candidates
        if c["cumple"] == 2 and not c["fuera_de_alcance"] and not c["incomplete"]}))

    now = _now_utc()

    if best:
        best_lib_id = best["library_item_id"]
        status = best["readiness_status"]
        action = best["recommended_action"]
        compat_score = best["compatibility_score"]
        readiness_score = best["readiness_score"]
        blockers = best["blockers"]
        reasons = best["reasons"]
    else:
        best_lib_id = None
        status = "no_local_match"
        action = "review_arr"
        compat_score = 0.0
        readiness_score = 0.0
        blockers = [t("sin candidato local")]
        reasons = [t("sin candidato local en biblioteca")]
    # Your own upload for it closes it (Requests' «Cerradas»), unless the tracker already says filled or pending: that
    # is further along. Before this it stayed «Lista para subir» until a moderator approved the upload and a later
    # sync saw it, and could be uploaded again in the meantime.
    if upload_state and status not in ("filled", "pending_approval"):
        status, action, blockers = upload_state, "view_upload", []

    candidate_summary = [
        {
            "rank": c["candidate_rank"],
            "library_item_id": c["library_item_id"],
            "compatibility_score": c["compatibility_score"],
            "readiness_status": c["readiness_status"],
        }
        for c in candidates[:5]
    ]

    # Upsert request_readiness
    existing = conn.execute(
        "SELECT id FROM request_readiness WHERE request_item_id = ?", (request_item_id,)
    ).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE request_readiness SET
                best_library_item_id = ?, status = ?, recommended_action = ?,
                compatibility_score = ?, upload_readiness_score = ?,
                blockers_json = ?, reasons_json = ?,
                candidate_summary_json = ?, last_evaluated_at = ?, updated_at = ?
            WHERE request_item_id = ?
            """,
            (
                best_lib_id, status, action,
                compat_score, readiness_score,
                json.dumps(blockers, ensure_ascii=False),
                json.dumps(reasons, ensure_ascii=False),
                json.dumps(candidate_summary, ensure_ascii=False),
                now, now, request_item_id,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO request_readiness
            (request_item_id, best_library_item_id, status, recommended_action,
             compatibility_score, upload_readiness_score,
             blockers_json, reasons_json, candidate_summary_json, last_evaluated_at,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_item_id, best_lib_id, status, action,
                compat_score, readiness_score,
                json.dumps(blockers, ensure_ascii=False),
                json.dumps(reasons, ensure_ascii=False),
                json.dumps(candidate_summary, ensure_ascii=False),
                now, now, now,
            ),
        )

    # Delete old candidates then insert new
    conn.execute("DELETE FROM request_candidates WHERE request_item_id = ?", (request_item_id,))
    for c in candidates:
        conn.execute(
            """
            INSERT INTO request_candidates
            (request_item_id, library_item_id, candidate_rank, match_status,
             match_score, compatibility_status, compatibility_score,
             readiness_status, readiness_score, blockers_json, reasons_json,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_item_id, c["library_item_id"], c["candidate_rank"],
                c["match_status"], c["match_score"],
                c["compatibility_status"], c["compatibility_score"],
                c["readiness_status"], c["readiness_score"],
                json.dumps(c["blockers"], ensure_ascii=False),
                json.dumps(c["reasons"], ensure_ascii=False),
                now, now,
            ),
        )

    # Update request_items readiness columns
    conn.execute(
        """
        UPDATE request_items SET
            readiness_status = ?, readiness_action = ?,
            readiness_best_library_item_id = ?, readiness_updated_at = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (status, action, best_lib_id, now, now, request_item_id),
    )
    conn.commit()

    return {
        "ok": True,
        "request_item_id": request_item_id,
        "title": req.get("title"),
        "status": status,
        "recommended_action": action,
        "compatibility_score": compat_score,
        "upload_readiness_score": readiness_score,
        "best_library_item_id": best_lib_id,
        "blockers": blockers,
        "reasons": reasons,
        "candidates_count": len(candidates),
    }


def refresh_request_readiness(
    conn: sqlite3.Connection,
    filters: Optional[dict] = None,
    limit: Optional[int] = None,
) -> dict[str, Any]:
    """Recalculate readiness for all (or filtered) requests."""
    filters = filters or {}
    sql = "SELECT id FROM request_items ORDER BY updated_at DESC"
    params: list[Any] = []

    effective_limit = limit or filters.get("limit")
    if effective_limit:
        sql += " LIMIT ?"
        params.append(int(effective_limit))

    rows = conn.execute(sql, params).fetchall()
    try:
        library = _biblioteca(conn)
    except Exception:
        # Como cuando se leía por petición: todas cuentan como error, en vez de un 500 en «Recalcular».
        logging.getLogger("emuwarez.requests").exception("No se pudo leer la biblioteca para calcular la preparación")
        return {"ok": True, "items_updated": 0, "errors": len(rows)}
    updated = 0
    errors = 0

    for row in rows:
        try:
            evaluate_request_readiness(row["id"], conn, library)
            updated += 1
        except Exception:
            # Lo que la petición rota llegara a escribir no se cuela en el commit de la siguiente.
            conn.rollback()
            logging.getLogger("emuwarez.requests").exception(
                "No se pudo calcular la preparación de la petición %s", row["id"])
            errors += 1

    return {"ok": True, "items_updated": updated, "errors": errors}


def get_request_readiness(request_item_id: int, conn: sqlite3.Connection) -> Optional[dict[str, Any]]:
    """Return stored readiness for a request."""
    row = conn.execute(
        """
        SELECT rr.*, ri.title, ri.emu_id
        FROM request_readiness rr
        JOIN request_items ri ON ri.id = rr.request_item_id
        WHERE rr.request_item_id = ?
        """,
        (request_item_id,),
    ).fetchone()
    if not row:
        return None
    r = dict(row)
    for field in ("blockers_json", "reasons_json", "candidate_summary_json"):
        try:
            r[field.replace("_json", "")] = json.loads(r.pop(field) or "[]")
        except Exception:
            r[field.replace("_json", "")] = []
    return r


def list_request_readiness(
    conn: sqlite3.Connection,
    filters: Optional[dict] = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List all readiness records with optional filters."""
    filters = filters or {}
    clauses = []
    params: list[Any] = []

    if filters.get("status"):
        clauses.append("rr.status = ?")
        params.append(filters["status"])
    if filters.get("action"):
        clauses.append("rr.recommended_action = ?")
        params.append(filters["action"])
    if filters.get("search"):
        clauses.append("ri.title LIKE ?")
        params.append(f"%{filters['search']}%")

    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    # Order by real readiness status (most-actionable first), con el mismo ranking que _STATUS_RANK.
    orden = " ".join(f"WHEN '{estado}' THEN {n}" for estado, n in _STATUS_RANK.items())
    sql = f"""
        SELECT rr.*, ri.title, ri.emu_id, ri.category, ri.points,
               ri.requested_resolution, ri.requested_source
        FROM request_readiness rr
        JOIN request_items ri ON ri.id = rr.request_item_id
        {where}
        ORDER BY
            CASE rr.status {orden} ELSE 99 END,
            rr.last_evaluated_at DESC
        LIMIT ? OFFSET ?
    """
    params += [limit, offset]
    rows = conn.execute(sql, params).fetchall()

    results = []
    for row in rows:
        r = dict(row)
        for field in ("blockers_json", "reasons_json", "candidate_summary_json"):
            try:
                r[field.replace("_json", "")] = json.loads(r.pop(field) or "[]")
            except Exception:
                r[field.replace("_json", "")] = []
        results.append(r)
    return results


def get_candidates_for_request(request_item_id: int, conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Return scored candidate list for a request."""
    rows = conn.execute(
        """
        SELECT rc.*, li.title AS lib_title, li.local_status, li.resolution, li.source
        FROM request_candidates rc
        LEFT JOIN library_items li ON li.id = rc.library_item_id
        WHERE rc.request_item_id = ?
        ORDER BY rc.candidate_rank
        """,
        (request_item_id,),
    ).fetchall()
    results = []
    for row in rows:
        r = dict(row)
        for field in ("blockers_json", "reasons_json"):
            try:
                r[field.replace("_json", "")] = json.loads(r.pop(field) or "[]")
            except Exception:
                r[field.replace("_json", "")] = []
        results.append(r)
    return results


def get_dashboard_readiness_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Aggregate readiness counts for the dashboard. requests_blocked is
    (and always was) status-based, not priority-based — removing the
    priority ranking system doesn't affect it."""
    try:
        row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN status IN (SELECT value FROM json_each(?)) THEN 1 ELSE 0 END) AS requests_ready_to_upload,
                SUM(CASE WHEN status = 'needs_nomenclature' THEN 1 ELSE 0 END) AS requests_need_nomenclature,
                SUM(CASE WHEN status IN ('downloading', 'pending_import') THEN 1 ELSE 0 END) AS requests_waiting_download,
                SUM(CASE WHEN status IN ('no_local_match', 'file_missing', 'import_error') THEN 1 ELSE 0 END) AS requests_blocked
            FROM request_readiness
            """,
            (json.dumps(sorted(READY_STATUSES)),),
        ).fetchone()
        if row:
            return {k: (v or 0) for k, v in dict(row).items()}
    except Exception:
        pass
    return {
        "requests_ready_to_upload": 0,
        "requests_need_nomenclature": 0,
        "requests_waiting_download": 0,
        "requests_blocked": 0,
    }


__all__ = [
    "evaluate_request_readiness",
    "refresh_request_readiness",
    "get_request_readiness",
    "list_request_readiness",
    "build_request_candidates",
    "score_request_candidate",
    "select_best_candidate",
    "get_candidates_for_request",
    "get_dashboard_readiness_counts",
]


def request_exists(request_id: int, conn) -> bool:
    """Si la petición existe. Lo comprobaba el endpoint con su propio SELECT."""
    return conn.execute(
        "SELECT 1 FROM request_items WHERE id = ?", (request_id,)
    ).fetchone() is not None
