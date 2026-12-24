"""FastAPI application factory for eMuwarr web backend."""
from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.staticfiles import NotModifiedResponse

from .api.router import api_router
from .body_limit import STREAMED_PATHS, BodyLimit
from .errors import db_busy_handler, generic_error_handler, validation_error_handler
from .runtime import get_app_version
from .security_headers import API_DOCS_PATHS, SecurityHeaders

# Phase 11D — automatic tasks scheduler tick interval (seconds). Checking
# every 60s is cheap (a couple of SQLite reads) regardless of how long the
# configured task intervals are (minimum 15 minutes).
_SCHEDULER_TICK_SECONDS = 60


async def _scheduler_loop() -> None:
    from ..services.scheduler import tick_due_tasks
    while True:
        try:
            await asyncio.to_thread(tick_due_tasks)
        except Exception:
            # A scheduler tick must never crash the app — errors from
            # individual tasks are already captured per-task by
            # run_scheduled_task(); this is a last-resort guard.
            logging.getLogger("emuwarez.web").exception("Falló un ciclo del planificador")
        await asyncio.sleep(_SCHEDULER_TICK_SECONDS)


def _backfill_spanish_flags() -> None:
    """Fill in the Castilian audio/subtitle flags on boot so an already
    populated library shows the Español column right away (and lets a season
    pack through on its subtitles) instead of waiting for the next Radarr/
    Sonarr sync. It's a handful of aggregate queries over library_items, and it
    keeps both flags correct after an upgrade even if nothing else changes.
    Best-effort: never blocks startup."""
    try:
        from emuwarez_uploadrr.database import db
        from emuwarez_uploadrr.services.library import recompute_spanish_flags
        with db() as conn:
            recompute_spanish_flags(conn)
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudo recalcular el castellano (audio/subtítulos) al arrancar", exc_info=True)


def _rematch_for_excluded_groups() -> threading.Thread | None:
    """On boot until it has worked once: matches saved before the excluded-groups filter still offer those copies.
    Also after _forget_closed_trackers deleted something, which clears the mark.
    Best-effort: never blocks startup."""
    try:
        from emuwarez_uploadrr.database import db, get_state
        from emuwarez_uploadrr.services import requests
        with db() as conn:
            if get_state(conn, requests.REMATCHED_KEY):
                return None
        return requests.rematch_in_background(done_key=requests.REMATCHED_KEY)
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudieron volver a cruzar las peticiones por los grupos excluidos al arrancar", exc_info=True)
        return None


def _forget_closed_trackers() -> None:
    """The requests of a tracker this version says has closed. Best-effort: never blocks startup."""
    try:
        from emuwarez_uploadrr.database import db
        from emuwarez_uploadrr.services.requests import forget_closed_trackers
        with db() as conn:
            forget_closed_trackers(conn)
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudieron borrar las peticiones de un tracker que ha cerrado", exc_info=True)


def _reconcile_interrupted_jobs() -> None:
    """Los jobs que se quedaron a medias cuando se paró la aplicación.

    Ninguno puede tener un hilo o un subproceso vivo: murieron con el proceso
    anterior. Sin esto, parar el contenedor a media subida dejaba el job
    congelado para siempre, sin ningún botón capaz de moverlo.
    Best-effort: nunca bloquea el arranque."""
    try:
        from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
        reconcile_interrupted_jobs()
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudieron reconciliar las subidas interrumpidas al arrancar", exc_info=True)


def _prepare_uploadrr_configs() -> None:
    """Los config propios de las subidas que murieron con la aplicación (claves dentro) y, una vez, el config.yaml.bak
    de las versiones anteriores. Best-effort: nunca bloquea el arranque."""
    log = logging.getLogger("emuwarez.web")
    try:
        from emuwarez_uploadrr.services.upload_execution import barrer_configs_de_subidas, migrar_config_bak
        if barrer_configs_de_subidas():
            log.warning("Borrados los config de Uploadrr que dejaron subidas interrumpidas")
    except Exception:
        log.warning("No se pudieron borrar los config de Uploadrr de subidas interrumpidas", exc_info=True)
    try:
        if migrar_config_bak():
            log.warning("config.yaml.bak de Uploadrr migrado: a partir de ahora se edita config.yaml "
                        "(el .bak queda como config.yaml.migrado)")
    except Exception:
        log.warning("No se pudo migrar el config.yaml.bak de Uploadrr", exc_info=True)


def _bell_defaults() -> None:
    """New bell notices that a saved selection of events doesn't list yet, added once before Settings can save one.
    Best-effort: never blocks the startup."""
    try:
        from emuwarez_uploadrr.database import db
        from emuwarez_uploadrr.services import screenshot_health, seeding_watch, upload_followup
        with db() as conn:
            screenshot_health.bell_takes_the_note_once(conn)
            upload_followup.bell_takes_the_notes_once(conn)
            seeding_watch.bell_takes_the_note_once(conn)
    except Exception:
        logging.getLogger("emuwarez.web").warning("No se pudieron activar los avisos nuevos de la campana",
                                                  exc_info=True)


def _load_language() -> None:
    """The language the backend writes its text in, before anything at startup writes some."""
    try:
        from emuwarez_uploadrr.database import db
        from emuwarez_uploadrr.i18n import set_language
        from emuwarez_uploadrr.services.settings import leer_ajuste
        with db() as conn:
            set_language(leer_ajuste(conn, "ui_language"))
    except Exception:
        logging.getLogger("emuwarez.web").warning("No se pudo leer el idioma de la interfaz", exc_info=True)


def _close_interrupted() -> None:
    """Las tareas que seguían «running» y los ficheros de eventos de subidas que murieron con la aplicación."""
    log = logging.getLogger("emuwarez.web")
    try:
        from emuwarez_uploadrr.database import db
        from emuwarez_uploadrr.services.tasks import cerrar_tareas_interrumpidas
        with db() as conn:
            if cerrar_tareas_interrumpidas(conn):
                log.warning("Marcadas como fallidas las tareas que se quedaron a medias")
    except Exception:
        log.warning("No se pudieron cerrar las tareas interrumpidas", exc_info=True)
    try:
        from emuwarez_uploadrr.services.uploadrr_events import sweep_event_files
        sweep_event_files()
    except Exception:
        log.warning("No se pudieron borrar los ficheros de eventos de subidas interrumpidas", exc_info=True)


def _sweep_partial_backups() -> None:
    log = logging.getLogger("emuwarez.web")
    try:
        from emuwarez_uploadrr.services.backup_service import barrer_copias_a_medias
        if barrer_copias_a_medias():
            log.warning("Borradas las copias de seguridad que quedaron a medias")
    except Exception:
        log.warning("No se pudieron borrar las copias de seguridad a medias", exc_info=True)


def _warn_migration_without_backup() -> None:
    try:
        from emuwarez_uploadrr.database import db
        from emuwarez_uploadrr.services.backup_service import avisar_migracion_sin_copia
        with db() as conn:
            avisar_migracion_sin_copia(conn)
    except Exception:
        logging.getLogger("emuwarez.web").warning("No se pudo avisar de la migración sin copia", exc_info=True)


def _warn_no_admin() -> None:
    try:
        from emuwarez_uploadrr.database import db
        from .services.auth_service import admin_exists
        with db() as conn:
            if admin_exists(conn):
                return
    except Exception:
        logging.getLogger("emuwarez.web").warning("No se pudo comprobar si hay administrador", exc_info=True)
        return
    logging.getLogger("emuwarez.web").warning(
        "No hay ningún administrador: quien abra la web primero lo crea. Si el puerto se ve desde fuera, "
        "créalo antes con «python3 emuwarez_uploader.py web create-admin --username admin».")


def _stop_processes() -> None:
    """Uploadrr y mkvmerge van en su propia sesión: al apagar el servidor ya no
    caen con él (antes caían con el Ctrl-C del terminal)."""
    try:
        from emuwarez_uploadrr.services.mkv_remux import detener_remuxes
        from emuwarez_uploadrr.services.upload_execution import detener_procesos_en_marcha
        detener_procesos_en_marcha()
        detener_remuxes()
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudieron detener los procesos de subida al apagar", exc_info=True)
    # Apart, so a failure above doesn't leave a decode check's ffmpeg running.
    try:
        from emuwarez_uploadrr.services.decode_check import stop_all
        stop_all()
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudo detener la comprobación de descodificación al apagar", exc_info=True)


def _prepare_db() -> None:
    """Comprueba y migra la base una sola vez, antes de atender nada. Si es de
    una versión más nueva o la migración falla, la aplicación no arranca."""
    from emuwarez_uploadrr.database import BaseMasNuevaError, MigrationBackupError, preparar_base
    log = logging.getLogger("emuwarez.web")
    try:
        preparar_base()
    except (BaseMasNuevaError, MigrationBackupError) as exc:
        log.critical("%s", exc)
        raise
    except Exception:
        log.critical("La migración de la base de datos falló; no se arranca", exc_info=True)
        raise


@asynccontextmanager
async def _lifespan(app: FastAPI):
    _prepare_db()
    _load_language()
    # La carpeta donde se preparan los packs para subir, creada de entrada:
    # así existe antes de la primera subida en vez de aparecer a mitad, y la
    # comprobación del asistente puede probar el enlace sin crearla ella.
    try:
        from emuwarez_uploadrr.services.upload_folder import ensure_root
        ensure_root()
    except Exception:
        logging.getLogger("emuwarez.web").warning(
            "No se pudo preparar la carpeta de subidas", exc_info=True)
    _backfill_spanish_flags()
    _forget_closed_trackers()
    _rematch_for_excluded_groups()
    _reconcile_interrupted_jobs()
    from emuwarez_uploadrr.services.upload_queue import start_dispatching_uploads, stop_dispatching_uploads
    _prepare_uploadrr_configs()
    start_dispatching_uploads()
    _bell_defaults()
    _close_interrupted()
    _sweep_partial_backups()
    _warn_migration_without_backup()
    _warn_no_admin()
    scheduler_task = None
    # EMUWAREZ_DISABLE_SCHEDULER=1 — escape hatch for scripted Docker
    # smoke/E2E runs that don't want a background scheduler tick firing
    # mid-demo. Off (scheduler enabled) by default.
    if os.environ.get("EMUWAREZ_DISABLE_SCHEDULER") != "1":
        scheduler_task = asyncio.create_task(_scheduler_loop())
    try:
        yield
    finally:
        if scheduler_task is not None:
            scheduler_task.cancel()
        stop_dispatching_uploads()
        _stop_processes()

_DESCRIPTION = """
**eMuwarr** — backend web para cruzar biblioteca Radarr/Sonarr con
peticiones de eMuwarez, detectar compatibilidad, adaptar nomenclatura y subir
contenido usando Uploadrr.

## Documentación

- [Health](/api/health)
- [Setup status](/api/setup/status)

## Notas

- CLI disponible: `python3 emuwarez_uploader.py --help`
- UNIT3D no permite crear peticiones por API: «Crear petición» abre el
  formulario de eMuwarez ya rellenado.
"""

# Path to the built frontend (frontend/dist relative to repo root)
_REPO_ROOT = Path(__file__).parent.parent.parent
_FRONTEND_DIST = _REPO_ROOT / "frontend" / "dist"


# /assets lleva el hash del contenido en el nombre: se cachea un año sin revalidar (index.html va con no-cache).
ASSETS_CACHE = "public, max-age=31536000, immutable"

# La imagen (python:3.15-slim, sin /etc/mime.types) no conoce .woff2: las fuentes saldrían como octet-stream y el
# GZipMiddleware, que deja estar font/woff2, las recomprimiría en cada petición.
mimetypes.add_type("font/woff2", ".woff2")


# Junto a cada JS, CSS y SVG de /assets, `npm run build` deja su versión precomprimida (frontend/vite.config.ts): se
# prefiere brotli y después gzip. Se sirven tal cual, con su Content-Encoding, en vez de comprimir en cada petición
# (el GZipMiddleware de abajo no toca una respuesta que ya lleva Content-Encoding).
_COMPRESSED_VARIANTS = (("br", ".br"), ("gzip", ".gz"))


def _accepted_encodings(accept_encoding: str) -> set[str]:
    """Las codificaciones que el cliente admite (`q=0` es «no la quiero»)."""
    accepted = set()
    for part in accept_encoding.split(","):
        name, _, params = part.partition(";")
        name = name.strip().lower()
        q = 1.0
        for param in params.split(";"):
            key, _, value = param.strip().partition("=")
            if key.strip().lower() == "q":
                try:
                    q = float(value)
                except ValueError:
                    q = 0.0
        if name and q > 0:
            accepted.add(name)
    return accepted


class _ImmutableAssets(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code=200):
        variants = [(c, f"{full_path}{ext}") for c, ext in _COMPRESSED_VARIANTS if os.path.isfile(f"{full_path}{ext}")]
        if status_code != 200 or not variants:
            return super().file_response(full_path, stat_result, scope, status_code)
        request_headers = Headers(scope=scope)
        accepted = _accepted_encodings(request_headers.get("accept-encoding", ""))
        encoding, variant_path = next(((c, r) for c, r in variants if c in accepted), (None, str(full_path)))
        variant_response = FileResponse(
            variant_path,
            media_type=mimetypes.guess_type(str(full_path))[0],
            stat_result=os.stat(variant_path) if encoding else stat_result,
        )
        if encoding:
            variant_response.headers["Content-Encoding"] = encoding
        # La respuesta depende de lo que acepte el cliente: una caché intermedia no debe darle a uno la del otro.
        variant_response.headers["Vary"] = "Accept-Encoding"
        if self.is_not_modified(variant_response.headers, request_headers):
            return NotModifiedResponse(variant_response.headers)
        return variant_response

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = ASSETS_CACHE
        return response


def create_app() -> FastAPI:
    import logging
    import time
    from .logging_setup import setup_app_logging

    setup_app_logging()
    _req_log = logging.getLogger("emuwarez.request")

    # Swagger UI and ReDoc load third-party scripts on the app's origin, where the session token lives: off unless
    # asked for. Nothing in the app reads the schema, so it goes with them.
    api_docs = os.environ.get("EMUWARR_API_DOCS") == "1"
    app = FastAPI(
        title="eMuwarr",
        version=get_app_version(),
        description=_DESCRIPTION,
        docs_url="/api/docs" if api_docs else None,
        redoc_url="/api/redoc" if api_docs else None,
        openapi_url="/api/openapi.json" if api_docs else None,
        lifespan=_lifespan,
    )
    # Added first, so the innermost: its 413 also goes through the log and the security headers.
    app.add_middleware(BodyLimit, streamed=STREAMED_PATHS)
    # La lista de Biblioteca son decenas de MB de JSON. El canal de avisos
    # (text/event-stream) queda fuera: Starlette no lo comprime. Nivel 6 y no
    # el 9 por defecto: un 10 % más grande en la mitad de tiempo.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    app.add_middleware(SecurityHeaders, no_csp=API_DOCS_PATHS if api_docs else ())

    # HTTP request logging. To keep the INFO stream meaningful (not drowned in
    # polling), we classify each request:
    #   • 5xx                     → ERROR   (server broke)
    #   • 4xx (non-benign paths)  → WARNING (bad request / auth)
    #   • mutations POST/PUT/…    → INFO    (a real state change)
    #   • GET reads, polling,     → DEBUG   (dropped: the root logs at INFO, so
    #     static assets, SPA         these never reach the buffer/file at all)
    # High-frequency pollers and static assets are always DEBUG so they never
    # clutter the stream even when they 4xx (e.g. a 401 while logged out).
    _MUTATIONS = {"POST", "PUT", "DELETE", "PATCH"}
    _SKIP_PATHS = {
        "/api/logs", "/api/notifications", "/api/auth/me", "/api/setup/status",
        "/api/library/sync-status", "/api/library/sync-progress",
        "/api/library/emu-sync-status", "/api/library/emu-sync-progress",
        "/api/requests/sync-status",
    }
    _SKIP_SUFFIXES = ("/sync-status", "/sync-progress", "/emu-sync-status", "/emu-sync-progress")

    def _level_for(method: str, path: str, status: int) -> int:
        if status >= 500:
            return logging.ERROR
        is_quiet = (
            path.startswith("/assets/")
            or not path.startswith("/api/")            # SPA fallback / static
            or path in _SKIP_PATHS
            or path.endswith(_SKIP_SUFFIXES)
        )
        if is_quiet:
            return logging.DEBUG
        if status >= 400:
            return logging.WARNING
        return logging.INFO if method in _MUTATIONS else logging.DEBUG

    @app.middleware("http")
    async def _log_requests(request, call_next):
        start = time.time()
        try:
            response = await call_next(request)
        except RuntimeError as exc:
            # El navegador cerró la conexión antes de la respuesta: no es un fallo, va en DEBUG y con un 204 que nadie recibe.
            if exc.args == ("No response returned.",) and await request.is_disconnected():
                _req_log.debug("%s %s → el cliente cerró la conexión", request.method, request.url.path)
                return Response(status_code=204)
            _req_log.exception("%s %s → EXCEPCIÓN", request.method, request.url.path)
            raise
        except Exception:
            _req_log.exception("%s %s → EXCEPCIÓN", request.method, request.url.path)
            raise
        dur_ms = (time.time() - start) * 1000
        path = request.url.path
        _req_log.log(
            _level_for(request.method, path, response.status_code),
            "%s %s → %s (%.0f ms)", request.method, path, response.status_code, dur_ms,
        )
        return response

    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(sqlite3.OperationalError, db_busy_handler)
    app.add_exception_handler(Exception, generic_error_handler)

    app.include_router(api_router)

    # The MCP server (web/mcp/): before the SPA fallback, which would otherwise take GET /mcp.
    from starlette.routing import Route
    from .mcp.http import McpEndpoint
    app.router.routes.append(Route("/mcp", McpEndpoint(), methods=["GET", "POST", "DELETE"]))

    # Serve built frontend if dist exists (optional — backend works without it)
    if _FRONTEND_DIST.exists() and (_FRONTEND_DIST / "index.html").exists():
        _assets = _FRONTEND_DIST / "assets"
        if _assets.exists():
            app.mount("/assets", _ImmutableAssets(directory=str(_assets)), name="assets")

        _dist_resolved = _FRONTEND_DIST.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_fallback(full_path: str) -> FileResponse:
            # Never intercept /api/* routes (already handled above)
            if full_path.startswith("api/") or full_path == "api":
                from fastapi import HTTPException
                raise HTTPException(status_code=404)
            # Any real static file sitting at the repo root of dist/ (favicon.ico,
            # the various icon PNGs, site.webmanifest, robots.txt, ...) gets
            # served directly with its real content-type — instead of only
            # favicon.svg as a one-off special case, which silently left every
            # OTHER root-level static file falling through to index.html
            # (wrong content-type: text/html for a PNG/manifest/ico is rejected
            # by browsers and any tool auto-discovering these icons).
            if full_path:
                candidate = (_FRONTEND_DIST / full_path).resolve()
                if candidate.is_file() and _dist_resolved in candidate.parents:
                    # CORS: lets a third-party dashboard (Homarr, Homepage...) on a
                    # different origin fetch this app's own icon/manifest to preview
                    # it — those tools' icon pickers commonly validate a pasted URL
                    # via a cross-origin fetch() first, which the browser silently
                    # blocks without this header (a plain curl/img tag wouldn't show
                    # the problem, since CORS is enforced by the browser, not by us).
                    return FileResponse(str(candidate), headers={"Access-Control-Allow-Origin": "*"})
            index = _FRONTEND_DIST / "index.html"
            # The SPA shell must never be cached: it points at hash-named bundles
            # in /assets, so a stale index.html leaves the browser running old
            # code (or requesting a deleted bundle). Force revalidation on every
            # load; the hashed assets themselves can still cache normally.
            return FileResponse(
                str(index),
                media_type="text/html",
                headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
            )

    return app


app = create_app()
