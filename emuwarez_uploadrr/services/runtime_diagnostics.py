"""Runtime diagnostics — read-only checks for Docker and local runtime health."""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from ..integrations.base import texto_de_error
from .settings import ajuste_de_tracker
from .source_engine import proc


def _check(name: str, status: str, message: str, details: dict | None = None) -> dict:
    return {"name": name, "status": status, "message": message, "details": details or {}}


def check_config_dir() -> dict:
    """Verifica que CONFIG_DIR existe y es escribible."""
    config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
    path = Path(config_dir)
    if not path.exists():
        return _check("config_dir", "warning", f"{config_dir} no existe (se creará al arrancar)")
    if not path.is_dir():
        return _check("config_dir", "error", f"{config_dir} existe pero no es directorio")
    if not os.access(path, os.W_OK):
        return _check("config_dir", "error", f"{config_dir} no es escribible")
    return _check("config_dir", "ok", f"{config_dir} existe y es escribible", {"path": str(path)})


def check_database_path() -> dict:
    """Verifica que la BD SQLite existe o puede crearse."""
    config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
    db_path = Path(config_dir) / "emuwarez_uploadrr.db"
    if db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path))
            conn.execute("SELECT 1")
            conn.close()
            return _check("database", "ok", f"BD accesible en {db_path}", {"path": str(db_path)})
        except Exception as e:
            return _check("database", "error", f"BD no accesible: {texto_de_error(e)}", {"path": str(db_path)})
    else:
        return _check(
            "database",
            "warning",
            f"BD no existe aún en {db_path} (se creará en db init)",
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
            return _check("frontend_dist", "ok", f"frontend/dist encontrado en {path}", {"path": str(path)})
    return _check("frontend_dist", "warning", "frontend/dist no encontrado (API sigue disponible)", {})


def check_uploadrr_mount() -> dict:
    """Verifica que Uploadrr esté montado/configurado."""
    uploadrr_env = os.environ.get("UPLOADRR_PATH", "")
    candidates = [Path("/opt/Uploadrr")]
    if uploadrr_env:
        candidates.append(Path(uploadrr_env))
    for path in candidates:
        if path.exists() and path.is_dir():
            return _check("uploadrr_mount", "ok", f"Uploadrr encontrado en {path}", {"path": str(path)})
    return _check(
        "uploadrr_mount",
        "warning",
        "Uploadrr no montado en /opt/Uploadrr (configurable en setup)",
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
            source = "por defecto"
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
                source = "configurado"
            else:
                roots = list(DEFAULT_ALLOWED_ROOTS)
                source = "por defecto"

        if not roots:
            return _check(
                "allowed_roots", "warning",
                "uploadrr.allowed_roots configurado como vacío — las subidas reales se bloquearán hasta configurarlo en Ajustes",
                {},
            )
        from .carpeta_subida import abarca_la_biblioteca
        amplia = abarca_la_biblioteca(roots)
        if amplia:
            return _check("allowed_roots", "warning", amplia, {"roots": roots})
        missing = [r for r in roots if not Path(r).exists()]
        if missing:
            return _check(
                "allowed_roots", "warning",
                f"uploadrr.allowed_roots ({source}), pero no existe: {', '.join(missing)}",
                {"roots": roots},
            )
        return _check("allowed_roots", "ok", f"uploadrr.allowed_roots ({source}): {', '.join(roots)}", {"roots": roots})
    except Exception:
        return _check("allowed_roots", "warning", "No se pudo leer uploadrr.allowed_roots de la BD", {})


def check_environment() -> dict:
    """Verifica variables de entorno relevantes (sin secretos)."""
    config_dir = os.environ.get("CONFIG_DIR", "(no establecido, usando default)")
    tz = os.environ.get("TZ", "(no establecido)")
    details = {
        "CONFIG_DIR": config_dir,
        "TZ": tz,
        "PYTHONUNBUFFERED": os.environ.get("PYTHONUNBUFFERED", "(no establecido)"),
    }
    return _check("environment", "ok", "Variables de entorno leídas", details)


def check_required_secrets() -> dict:
    """Verifica que los secretos obligatorios estén configurados (sin exponerlos)."""
    try:
        config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
        db_path = Path(config_dir) / "emuwarez_uploadrr.db"
        if not db_path.exists():
            return _check("required_secrets", "warning", "BD no existe aún, secretos sin verificar", {})
        # get_setting_canonical y no un SELECT a pelo: la clave canónica es la
        # de punto ('tmdb.api_key'), que es la única que escriben el asistente
        # y la interfaz, y el guion bajo es el alias antiguo que solo tienen
        # las instalaciones que vienen del CLI. Preguntando solo por el alias,
        # esto decía "Secretos sin configurar" a todo el mundo.
        from ..database import connect as _connect, get_setting_canonical
        conn = _connect(db_path)
        try:
            tmdb_ok = bool((get_setting_canonical(conn, "tmdb.api_key") or "").strip())
            emu_ok = bool((ajuste_de_tracker(conn, "api_key") or "").strip())
        finally:
            conn.close()
        if tmdb_ok and emu_ok:
            return _check("required_secrets", "ok", "Secretos de TMDb y eMuwarez configurados", {
                "tmdb": "configurado",
                "emu": "configurado",
            })
        missing_count = (0 if tmdb_ok else 1) + (0 if emu_ok else 1)
        services = []
        if not tmdb_ok:
            services.append("TMDb")
        if not emu_ok:
            services.append("eMuwarez")
        label = " y ".join(services)
        return _check("required_secrets", "warning", f"Secretos sin configurar: {label}", {
            "missing_count": missing_count,
            "tmdb": "configurado" if tmdb_ok else "no configurado",
            "emu": "configurado" if emu_ok else "no configurado",
        })
    except Exception:
        return _check("required_secrets", "warning", "No se pudieron verificar los secretos", {})


def check_arr_health_configuration() -> dict:
    """Devuelve resumen de instancias Radarr/Sonarr: count, enabled, last_sync."""
    try:
        config_dir = os.environ.get("CONFIG_DIR", str(Path.home() / ".config" / "emuwarez-renamer"))
        db_path = Path(config_dir) / "emuwarez_uploadrr.db"
        if not db_path.exists():
            return _check("arr_health_config", "warning", "BD no existe, configuración ARR sin verificar", {})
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
            f"Radarr: {radarr_enabled}/{radarr_total} habilitadas, Sonarr: {sonarr_enabled}/{sonarr_total} habilitadas",
            {
                "radarr_total": radarr_total,
                "radarr_enabled": radarr_enabled,
                "sonarr_total": sonarr_total,
                "sonarr_enabled": sonarr_enabled,
                "last_sync": last_sync,
            },
        )
    except Exception as exc:
        return _check("arr_health_config", "warning", f"No se pudo verificar configuración ARR: {texto_de_error(exc)}", {})


# Lo que pasa si falta cada herramienta, en el orden de la tarjeta. mediainfo y ffmpeg hacen falta para subir.
_HERRAMIENTAS = (
    ("ffmpeg", ("-version",), "error", "no se pueden sacar las capturas"),
    ("mediainfo", ("--Version",), "error", "no se puede leer la información técnica del vídeo"),
    ("mkvmerge", ("--version",), "warning", "no se pueden corregir las pistas de un MKV"),
    ("mkbrr", ("version",), "warning", "el .torrent se crea con torf, más lento"),
)
_TIEMPO_LIMITE = 5.0
# Vulkan por CPU tarda en arrancar: un segundo en un equipo normal, más en un NAS ocupado.
_TIEMPO_LIMITE_VULKAN = 15.0
_NUMERO_DE_VERSION = re.compile(r"\d+(?:\.\d+)+")


def check_herramienta(tool: str, args: tuple[str, ...], si_falta: str, consecuencia: str) -> dict:
    """Si la herramienta está y responde, con su versión; nunca con su ruta."""
    nombre = f"herramienta_{tool}"
    if not proc.which(tool):
        return _check(nombre, si_falta, f"{tool} no está instalado: {consecuencia}")
    r = proc.run(tool, list(args), timeout=_TIEMPO_LIMITE)
    if not r.ok:
        return _check(nombre, si_falta, f"{tool} no responde: {consecuencia}")
    version = _NUMERO_DE_VERSION.search(r.stdout or r.stderr)
    if not version:
        return _check(nombre, "ok", f"{tool} instalado (versión desconocida)")
    return _check(nombre, "ok", f"{tool} {version.group(0)}", {"version": version.group(0)})


def check_dolby_vision() -> dict:
    """Las capturas de Dolby Vision perfil 5 pasan por libplacebo sobre Vulkan: se prueba con un fotograma.
    Solo con un ffmpeg que responde (get_runtime_diagnostics)."""
    nombre = "dolby_vision"
    consecuencia = "no se pueden sacar las capturas de un Dolby Vision perfil 5"
    filtros = proc.run("ffmpeg", ["-hide_banner", "-filters"], timeout=_TIEMPO_LIMITE)
    if not filtros.ok:
        return _check(nombre, "warning", f"ffmpeg no responde: {consecuencia}")
    if "libplacebo" not in filtros.stdout:
        return _check(nombre, "warning", f"ffmpeg sin libplacebo: {consecuencia}")
    # Los mismos argumentos que las capturas (-init_hw_device vulkan + libplacebo), sobre un fotograma generado.
    prueba = proc.run("ffmpeg", [
        "-hide_banner", "-loglevel", "error", "-init_hw_device", "vulkan",
        "-f", "lavfi", "-i", "color=c=black:s=64x64", "-frames:v", "1",
        "-vf", "libplacebo=w=64:h=64", "-f", "null", "-",
    ], timeout=_TIEMPO_LIMITE_VULKAN)
    if not prueba.ok:
        return _check(nombre, "warning", f"Vulkan no funciona con libplacebo: {consecuencia}")
    return _check(nombre, "ok", "Capturas de Dolby Vision perfil 5: libplacebo y Vulkan funcionan")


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
