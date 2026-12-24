"""Runtime diagnostics — read-only checks for Docker and local runtime health."""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from ..i18n import N_, t
from ..integrations.base import texto_de_error
from . import external_tools as proc
from .settings import saved_tracker_key
from .trackers import TRACKERS


def _check(name: str, status: str, message: str, details: dict | None = None) -> dict:
    return {"name": name, "status": status, "message": message, "details": details or {}}


def check_config_dir() -> dict:
    """Verifica que CONFIG_DIR existe y es escribible."""
    config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
    path = Path(config_dir)
    if not path.exists():
        return _check("config_dir", "warning", t("{dir} no existe (se creará al arrancar)", dir=config_dir))
    if not path.is_dir():
        return _check("config_dir", "error", t("{dir} existe pero no es directorio", dir=config_dir))
    if not os.access(path, os.W_OK):
        return _check("config_dir", "error", t("{dir} no es escribible", dir=config_dir))
    return _check("config_dir", "ok", t("{dir} existe y es escribible", dir=config_dir), {"path": str(path)})


def check_database_path() -> dict:
    """Verifica que la BD SQLite existe o puede crearse."""
    config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
    db_path = Path(config_dir) / "emuwarez_uploadrr.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path))
            conn.execute("SELECT 1")
            conn.close()
            return _check("database", "ok", t("BD accesible en {path}", path=db_path), {"path": str(db_path)})
        except Exception as e:
            return _check("database", "error", t("BD no accesible: {motivo}", motivo=texto_de_error(e)), {"path": str(db_path)})
    else:
        return _check(
            "database",
            "warning",
            t("BD no existe aún en {path} (se creará en db init)", path=db_path),
            {"path": str(db_path)},
        )


def check_frontend_dist() -> dict:
    """Verifica que frontend/dist existe y contiene index.html."""
    candidates = [
        Path(__file__).parent.parent.parent / "frontend" / "dist",  # repo dev + Docker /app
        Path("/app/frontend/dist"),  # Docker fallback explícito
    ]
    for path in candidates:
        if path.exists() and (path / "index.html").exists():
            return _check("frontend_dist", "ok", t("frontend/dist encontrado en {path}", path=path), {"path": str(path)})
    return _check("frontend_dist", "warning", t("frontend/dist no encontrado (API sigue disponible)"), {})


def check_uploadrr_mount() -> dict:
    """Verifica que Uploadrr esté montado/configurado."""
    uploadrr_env = os.environ.get("UPLOADRR_PATH", "")
    candidates = [Path("/opt/Uploadrr")]
    if uploadrr_env:
        candidates.append(Path(uploadrr_env))
    for path in candidates:
        if path.exists() and path.is_dir():
            return _check("uploadrr_mount", "ok", t("Uploadrr encontrado en {path}", path=path), {"path": str(path)})
    return _check(
        "uploadrr_mount",
        "warning",
        t("Uploadrr no montado en /opt/Uploadrr (configurable en setup)"),
        {},
    )


def check_allowed_roots_setting() -> dict:
    """Verifica uploadrr.allowed_roots en settings (sin secretos) — cuando
    nunca se ha configurado, get_allowed_roots() usa DEFAULT_ALLOWED_ROOTS
    ("/data", la misma convención de montaje que Radarr/Sonarr), así que
    esto comprueba ESE default en vez de avisar de un bloqueo que ya no
    existe (ver services/uploadrr_contract.py::get_allowed_roots)."""
    from .uploadrr_contract import DEFAULT_ALLOWED_ROOTS
    try:
        config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
        db_path = Path(config_dir) / "emuwarez_uploadrr.db"
        if not db_path.exists():
            roots = list(DEFAULT_ALLOWED_ROOTS)
            source = t("por defecto|origen")
        else:
            from ..database import connect as _connect, get_setting_canonical
            conn = _connect(db_path)
            try:
                # Canónica: 'uploadrr.allowed_roots' tiene alias antiguo
                # ('uploadrr_allowed_roots'), y preguntando a pelo por la de
                # punto una instalación vieja parecía no tenerlo configurado.
                valor = get_setting_canonical(conn, "uploadrr.allowed_roots")
            finally:
                conn.close()
            if valor:
                import json as _json
                try:
                    roots = [r for r in _json.loads(valor) if r]
                except Exception:
                    roots = []
                source = t("configurado|origen")
            else:
                roots = list(DEFAULT_ALLOWED_ROOTS)
                source = t("por defecto|origen")

        if not roots:
            return _check(
                "allowed_roots", "warning",
                t("uploadrr.allowed_roots configurado como vacío — las subidas reales se bloquearán hasta configurarlo "
                  "en Ajustes"),
                {},
            )
        from .upload_folder import covers_library
        amplia = covers_library(roots)
        if amplia:
            return _check("allowed_roots", "warning", amplia, {"roots": roots})
        missing = [r for r in roots if not Path(r).exists()]
        if missing:
            return _check(
                "allowed_roots", "warning",
                t("uploadrr.allowed_roots ({source}), pero no existe: {rutas}", source=source, rutas=", ".join(missing)),
                {"roots": roots},
            )
        return _check("allowed_roots", "ok", t("uploadrr.allowed_roots ({source}): {rutas}", source=source, rutas=", ".join(roots)), {"roots": roots})
    except Exception:
        return _check("allowed_roots", "warning", t("No se pudo leer uploadrr.allowed_roots de la BD"), {})


def check_uploads_dirs() -> dict:
    """The uploads folders (UPLOADRR_UPLOADS_DIR and UPLOADRR_EXTRA_UPLOADS_DIRS): which are used, and every reason one
    is not (an entry that isn't an absolute path, a missing main folder, an extra one left out)."""
    from . import upload_folder
    roots = upload_folder.uploads_roots()
    problems = [t("«{entry}» no es una ruta absoluta", entry=e) for e in upload_folder.INVALID_EXTRA_UPLOADS_ROOTS]
    if not os.path.isdir(upload_folder.UPLOADS_ROOT):
        problems.append(t("No existe la carpeta de subidas: {rutas}", rutas=upload_folder.UPLOADS_ROOT))
    ignored = [(r, why, library) for r in upload_folder.EXTRA_UPLOADS_ROOTS if r not in roots
               for why, library in [upload_folder.why_extra_root_is_ignored(r)] if why]
    problems += [t("{path} no se usa como carpeta de subidas: {motivo}", path=r, motivo=why) for r, why, _l in ignored]
    problems += [t("Falta {marca} en {path}: sin él, lo que se borre de ahí no se da por borrado. Con el disco montado, "
                   "créalo vacío", marca=upload_folder.DISK_MARKER, path=r)
                 for r in roots[1:] if not upload_folder.disk_marked(r)]
    details = {"roots": roots, "ignored": [r for r, _why, _l in ignored],
               "invalid": list(upload_folder.INVALID_EXTRA_UPLOADS_ROOTS),
               # The library paths the reasons name, whole, so a shared report hides them even with spaces.
               "library": [library for _r, _why, library in ignored if library]}
    if problems:
        return _check("uploads_dirs", "warning", "; ".join(problems), details)
    return _check("uploads_dirs", "ok", t("Carpetas de subidas: {rutas}", rutas=", ".join(roots)), details)


def check_environment() -> dict:
    """Verifica variables de entorno relevantes (sin secretos)."""
    config_dir = os.environ.get("CONFIG_DIR", "(no establecido, usando default)")
    tz = os.environ.get("TZ", "(no establecido)")
    details = {
        "CONFIG_DIR": config_dir,
        "TZ": tz,
        "PYTHONUNBUFFERED": os.environ.get("PYTHONUNBUFFERED", "(no establecido)"),
    }
    return _check("environment", "ok", t("Variables de entorno leídas"), details)


def check_required_secrets() -> dict:
    """Verifica que los secretos obligatorios estén configurados (sin exponerlos)."""
    try:
        config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
        db_path = Path(config_dir) / "emuwarez_uploadrr.db"
        if not db_path.exists():
            return _check("required_secrets", "warning", t("BD no existe aún, secretos sin verificar"), {})
        # get_setting_canonical y no un SELECT a pelo: la clave canónica es la
        # de punto ('tmdb.api_key'), que es la única que escriben el asistente
        # y la interfaz, y el guion bajo es el alias antiguo que solo tienen
        # las instalaciones que vienen del CLI. Preguntando solo por el alias,
        # esto decía "Secretos sin configurar" a todo el mundo.
        from ..database import connect as _connect, get_setting_canonical
        conn = _connect(db_path)
        try:
            tmdb_ok = bool((get_setting_canonical(conn, "tmdb.api_key") or "").strip())
            # A paused one counts: its key is there, and pausing it was the user's choice.
            tracker_ok = any(tr.ids_checked and not tr.closed and saved_tracker_key(conn, tr) for tr in TRACKERS.values())
        finally:
            conn.close()
        if tmdb_ok and tracker_ok:
            return _check("required_secrets", "ok", t("Secretos de TMDb y de algún tracker configurados"), {
                "tmdb": "configurado",
                "tracker": "configurado",
            })
        missing_count = (0 if tmdb_ok else 1) + (0 if tracker_ok else 1)
        services = []
        if not tmdb_ok:
            services.append("TMDb")
        if not tracker_ok:
            services.append(t("un tracker"))
        label = t(" y ").join(services)
        return _check("required_secrets", "warning", t("Secretos sin configurar: {servicios}", servicios=label), {
            "missing_count": missing_count,
            "tmdb": "configurado" if tmdb_ok else "no configurado",
            "tracker": "configurado" if tracker_ok else "no configurado",
        })
    except Exception:
        return _check("required_secrets", "warning", t("No se pudieron verificar los secretos"), {})


def check_arr_health_configuration() -> dict:
    """Devuelve resumen de instancias Radarr/Sonarr: count, enabled, last_sync."""
    try:
        config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
        db_path = Path(config_dir) / "emuwarez_uploadrr.db"
        if not db_path.exists():
            return _check("arr_health_config", "warning", t("BD no existe, configuración ARR sin verificar"), {})
        conn = sqlite3.connect(str(db_path))
        try:
            rows = conn.execute(
                "SELECT type, COUNT(*) AS cnt, SUM(enabled) AS enabled_cnt FROM instances GROUP BY type"
            ).fetchall()
            radarr_total = 0
            radarr_enabled = 0
            sonarr_total = 0
            sonarr_enabled = 0
            for r in rows:
                if r[0] == "radarr":
                    radarr_total = r[1]
                    radarr_enabled = int(r[2] or 0)
                elif r[0] == "sonarr":
                    sonarr_total = r[1]
                    sonarr_enabled = int(r[2] or 0)

            last_sync_row = conn.execute(
                "SELECT started_at FROM task_runs WHERE name='sync-library' AND status='completed' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            last_sync = last_sync_row[0] if last_sync_row else None
        finally:
            conn.close()

        total_enabled = radarr_enabled + sonarr_enabled
        status = "ok" if total_enabled > 0 else "warning"
        return _check(
            "arr_health_config",
            status,
            t("Radarr: {radarr_on}/{radarr_total} habilitadas, Sonarr: {sonarr_on}/{sonarr_total} habilitadas",
              radarr_on=radarr_enabled, radarr_total=radarr_total, sonarr_on=sonarr_enabled, sonarr_total=sonarr_total),
            {
                "radarr_total": radarr_total,
                "radarr_enabled": radarr_enabled,
                "sonarr_total": sonarr_total,
                "sonarr_enabled": sonarr_enabled,
                "last_sync": last_sync,
            },
        )
    except Exception as exc:
        return _check("arr_health_config", "warning", t("No se pudo verificar configuración ARR: {motivo}", motivo=texto_de_error(exc)), {})


# Lo que pasa si falta cada herramienta, en el orden de la tarjeta. mediainfo y ffmpeg hacen falta para subir.
_HERRAMIENTAS = (
    ("ffmpeg", ("-version",), "error", N_("no se pueden sacar las capturas")),
    ("mediainfo", ("--Version",), "error", N_("no se puede leer la información técnica del vídeo")),
    ("mkvmerge", ("--version",), "warning", N_("no se pueden corregir las pistas de un MKV")),
    ("mkbrr", ("version",), "warning", N_("el .torrent se crea con torf, más lento")),
)
_TIEMPO_LIMITE = 5.0
# Vulkan por CPU tarda en arrancar: un segundo en un equipo normal, más en un NAS ocupado.
_TIEMPO_LIMITE_VULKAN = 15.0
_NUMERO_DE_VERSION = re.compile(r"\d+(?:\.\d+)+")


def check_herramienta(tool: str, args: tuple[str, ...], si_falta: str, consecuencia: str) -> dict:
    """Si la herramienta está y responde, con su versión; nunca con su ruta."""
    nombre = f"herramienta_{tool}"
    consecuencia = t(consecuencia)
    if not proc.which(tool):
        return _check(nombre, si_falta, t("{tool} no está instalado: {consecuencia}", tool=tool, consecuencia=consecuencia))
    r = proc.run(tool, list(args), timeout=_TIEMPO_LIMITE)
    if not r.ok:
        return _check(nombre, si_falta, t("{tool} no responde: {consecuencia}", tool=tool, consecuencia=consecuencia))
    version = _NUMERO_DE_VERSION.search(r.stdout or r.stderr)
    if not version:
        return _check(nombre, "ok", t("{tool} instalado (versión desconocida)", tool=tool))
    return _check(nombre, "ok", f"{tool} {version.group(0)}", {"version": version.group(0)})


def check_dolby_vision() -> dict:
    """Las capturas de Dolby Vision perfil 5 pasan por libplacebo sobre Vulkan: se prueba con un fotograma.
    Solo con un ffmpeg que responde (get_runtime_diagnostics)."""
    nombre = "dolby_vision"
    consecuencia = t("no se pueden sacar las capturas de un Dolby Vision perfil 5")
    filtros = proc.run("ffmpeg", ["-hide_banner", "-filters"], timeout=_TIEMPO_LIMITE)
    if not filtros.ok:
        return _check(nombre, "warning", t("ffmpeg no responde: {consecuencia}", consecuencia=consecuencia))
    if "libplacebo" not in filtros.stdout:
        return _check(nombre, "warning", t("ffmpeg sin libplacebo: {consecuencia}", consecuencia=consecuencia))
    # Los mismos argumentos que las capturas (-init_hw_device vulkan + libplacebo), sobre un fotograma generado.
    prueba = proc.run("ffmpeg", [
        "-hide_banner", "-loglevel", "error", "-init_hw_device", "vulkan",
        "-f", "lavfi", "-i", "color=c=black:s=64x64", "-frames:v", "1",
        "-vf", "libplacebo=w=64:h=64", "-f", "null", "-",
    ], timeout=_TIEMPO_LIMITE_VULKAN)
    if not prueba.ok:
        return _check(nombre, "warning", t("Vulkan no funciona con libplacebo: {consecuencia}", consecuencia=consecuencia))
    return _check(nombre, "ok", t("Capturas de Dolby Vision perfil 5: libplacebo y Vulkan funcionan"))


def get_runtime_diagnostics() -> dict:
    """Ejecuta todos los checks y devuelve diagnóstico completo."""
    herramientas = [check_herramienta(*h) for h in _HERRAMIENTAS]
    checks = [
        check_environment(),
        check_config_dir(),
        check_database_path(),
        check_frontend_dist(),
        check_uploadrr_mount(),
        check_allowed_roots_setting(),
        check_uploads_dirs(),
        check_required_secrets(),
        check_arr_health_configuration(),
        *herramientas,
    ]
    # Con ffmpeg sin responder, probar Vulkan solo alargaría la espera.
    if herramientas[0]["status"] == "ok":
        checks.append(check_dolby_vision())
    warnings = [c["message"] for c in checks if c["status"] == "warning"]
    errors = [c["message"] for c in checks if c["status"] == "error"]
    ok = len(errors) == 0
    return {
        "ok": ok,
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
    }
