"""Comandos `web`: estado, administrador, contraseña, información, diagnóstico y servidor."""
from __future__ import annotations

import os
import re

from ..database import BaseMasNuevaError, MigrationBackupError, connect, init_db, db_path, preparar_base


def _show_strength_error(error: str) -> None:
    from ..web.security import strength_messages
    for guidance in strength_messages().values():
        if error == guidance:
            print(f"✗ {guidance}")
            return
    print("✗ La contraseña no cumple los requisitos.")


def _show_account_error(exc: Exception) -> None:
    if isinstance(exc, BaseMasNuevaError):
        print("✗ La base de datos es más reciente. Actualiza eMuwarr antes de continuar.")
    elif isinstance(exc, MigrationBackupError):
        print("✗ No se pudo crear la copia previa a la migración. Revisa el espacio libre y los permisos de escritura.")
    else:
        print("✗ No se pudo guardar la cuenta. Comprueba el usuario y el acceso a la base de datos.")


def cmd_web_setup_status() -> int:
    try:
        with connect(db_path()) as conn:
            init_db(conn)
            from ..web.services.setup_service import get_setup_state, next_step
            state = get_setup_state(conn)
    except Exception as exc:
        print(f"✗ No se pudo leer el estado del setup: {exc}")
        return 1
    flags = [
        ("Admin configurado", state["admin_configured"]),
        ("TMDb configurado", state["tmdb_configured"]),
        ("Tracker configurado", state["tracker_configured"]),
        ("Instancias Radarr", state["radarr_instances"]),
        ("Instancias Sonarr", state["sonarr_instances"]),
        ("Inicializado", state["initialized"]),
    ]
    for label, value in flags:
        mark = "✓" if value else "✗"
        print(f"  {mark}  {label}: {value}")
    ns = next_step(state)
    print(f"\nSiguiente paso: {ns or 'ninguno (setup completo)'}")
    return 0


def cmd_web_create_admin(args) -> int:
    import getpass
    password = os.environ.get("EMUWAREZ_ADMIN_PASSWORD")
    if not password:
        try:
            password = getpass.getpass("Contraseña para el admin: ")
            if not password:
                print("✗ La contraseña no puede estar vacía")
                return 1
            confirm = getpass.getpass("Confirmar contraseña: ")
            if password != confirm:
                print("✗ Las contraseñas no coinciden")
                return 1
        except (EOFError, KeyboardInterrupt):
            print("\nCancelado.")
            return 1
    from ..web.security import validate_password_strength
    if error := validate_password_strength(password):
        _show_strength_error(error)
        return 1
    try:
        with connect(db_path()) as conn:
            init_db(conn)
            from ..web.services.auth_service import admin_exists, create_user
            if admin_exists(conn):
                print("✗ Ya existe un usuario administrador.")
                return 1
            uid = create_user(conn, args.username, password, role="admin")
            conn.commit()
        print(f"✓ Usuario administrador '{args.username}' creado con ID {uid}")
    except Exception as exc:
        _show_account_error(exc)
        return 1
    return 0


def cmd_web_reset_password(args) -> int:
    import getpass
    password = os.environ.get("EMUWAREZ_ADMIN_PASSWORD")
    if not password:
        try:
            password = getpass.getpass("Nueva contraseña: ")
            if not password:
                print("✗ La contraseña no puede estar vacía")
                return 1
            confirm = getpass.getpass("Confirmar nueva contraseña: ")
            if password != confirm:
                print("✗ Las contraseñas no coinciden")
                return 1
        except (EOFError, KeyboardInterrupt):
            print("\nCancelado.")
            return 1
    from ..web.security import validate_password_strength
    if error := validate_password_strength(password):
        _show_strength_error(error)
        return 1
    try:
        with connect(db_path()) as conn:
            init_db(conn)
            from ..web.services.auth_service import get_user_by_username, update_password
            user = get_user_by_username(conn, args.username)
            if not user:
                print(f"✗ No existe el usuario '{args.username}'.")
                return 1
            update_password(conn, user["id"], password)
            conn.commit()
        print(f"✓ Contraseña de '{args.username}' restablecida.")
    except Exception as exc:
        _show_account_error(exc)
        return 1
    return 0


def cmd_web_info() -> int:
    print(
        "Backend: FastAPI\n"
        "App: eMuwarr\n"
        "Backend URL:    http://localhost:9494\n"
        "Frontend dev:   http://localhost:5173\n"
        "\n"
        "── Frontend ────────────────────────────────────────\n"
        "  cd frontend && npm install\n"
        "  npm run dev      # servidor de desarrollo (proxy → :9494)\n"
        "  npm run build    # construir para producción en frontend/dist\n"
        "  npm run preview  # previsualizar el build en :4173\n"
        "\n"
        "── Backend + Frontend producción ───────────────────\n"
        "  npm run build    # (en frontend/)\n"
        "  emuwarr web serve --port 9494\n"
        "  # Sirve API en /api/* y frontend en /* desde frontend/dist\n"
        "\n"
        "── Endpoint de salud ───────────────────────────────\n"
        "  GET  http://localhost:9494/api/health\n"
        "\n"
        "── Setup wizard ─────────────────────────────────────\n"
        "  GET  http://localhost:9494/api/setup/status\n"
        "  POST http://localhost:9494/api/setup/admin      (primer arranque, sin auth)\n"
        "  POST http://localhost:9494/api/setup/tmdb       (requiere Bearer token)\n"
        "  POST http://localhost:9494/api/setup/tracker    (requiere Bearer token)\n"
        "  POST http://localhost:9494/api/setup/instances  (requiere Bearer token)\n"
        "  POST http://localhost:9494/api/setup/complete   (requiere Bearer token)\n"
        "\n"
        "── Autenticación ────────────────────────────────────\n"
        "  POST http://localhost:9494/api/auth/login\n"
        "  GET  http://localhost:9494/api/auth/me          (requiere Bearer token)\n"
        "  POST http://localhost:9494/api/auth/logout      (requiere Bearer token)\n"
        "\n"
        "── Biblioteca ───────────────────────────────────────\n"
        "  POST http://localhost:9494/api/sync\n"
        "  GET  http://localhost:9494/api/library\n"
        "  GET  http://localhost:9494/api/library/{id}\n"
        "  GET  http://localhost:9494/api/instances\n"
        "  GET  http://localhost:9494/api/dashboard/summary\n"
        "\n"
        "── Documentación interactiva (con EMUWARR_API_DOCS=1) ─\n"
        "  http://localhost:9494/api/docs\n"
        "  http://localhost:9494/api/openapi.json\n"
        "\n"
        "── Setup desde CLI ──────────────────────────────────\n"
        "  emuwarr web setup-status\n"
        "  emuwarr web create-admin --username admin\n"
        "  emuwarr web reset-password --username admin\n"
        "\n"
        "Instalar dependencias web:\n"
        "  pip install -e \".[web]\"\n"
        "\n"
        "── Docker ───────────────────────────────────────────\n"
        "  Build:    docker build -t emuwarr:local .\n"
        "  Compose:  docker compose up -d --build  (con `build: .` en el compose)\n"
        "  URL:      http://localhost:9494\n"
        "  Config:   /config  (montar como volumen persistente)\n"
        "  Uploadrr: /opt/Uploadrr  (incluido en la imagen)\n"
        "  Media:    monta tu biblioteca en el contenedor (p. ej. -v /mnt/storage:/data,\n"
        "            igual que Radarr/Sonarr) y configura esa misma ruta en\n"
        "            Ajustes > uploadrr_allowed_roots — sin ella, las subidas\n"
        "            reales se bloquean."
    )
    return 0


_DOCTOR_LABELS = {
    "environment": "Entorno", "config_dir": "Carpeta de configuración", "database": "Base de datos",
    "frontend_dist": "Interfaz web", "uploadrr_mount": "Uploadrr", "allowed_roots": "Rutas permitidas",
    "uploads_dirs": "Carpetas de subidas", "required_secrets": "Claves de TMDb y trackers",
    "arr_health_config": "Radarr y Sonarr", "dolby_vision": "Capturas Dolby Vision",
}
_TOOLS = {f"herramienta_{tool}": tool for tool in ("ffmpeg", "mediainfo", "mkvmerge", "mkbrr")}
_DOCTOR_HINTS = {
    "config_dir": "Revisa el montaje y los permisos de CONFIG_DIR.",
    "database": "Comprueba el acceso a la base de datos en CONFIG_DIR.",
    "frontend_dist": "Comprueba la instalación de frontend/dist.",
    "uploadrr_mount": "Comprueba el montaje de Uploadrr.",
    "allowed_roots": "Revisa uploadrr.allowed_roots y los montajes de la biblioteca.",
    "uploads_dirs": "Revisa los montajes y marcadores de las carpetas de subidas.",
    "required_secrets": "Comprueba las claves de TMDb y de al menos un tracker.",
    "arr_health_config": "Revisa las instancias activas de Radarr y Sonarr.",
    "dolby_vision": "Comprueba ffmpeg, libplacebo y Vulkan.",
}


def cmd_web_doctor() -> int:
    from emuwarr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    statuses = {"ok": "✓ Correcto", "warning": "⚠ Aviso", "error": "✗ Error"}
    print("\nDiagnóstico del sistema\n")
    for check in result["checks"]:
        # Console output can be captured by Docker. Only print known labels and typed values.
        name = check["name"]
        tool = _TOOLS.get(name)
        label = tool or _DOCTOR_LABELS.get(name, "Otra comprobación")
        status = statuses.get(check["status"], "? Sin verificar")
        print(f"{label}: {status}")
        details = check.get("details") or {}
        if tool:
            version = details.get("version")
            if isinstance(version, str) and re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){1,5}", version):
                numbers = [str(int(part)).zfill(len(part)) for part in version.split(".")]
                print("    Versión: " + ".".join(numbers))
        elif name == "arr_health_config":
            for service in ("Radarr", "Sonarr"):
                enabled = details.get(f"{service.lower()}_enabled")
                total = details.get(f"{service.lower()}_total")
                if type(enabled) is int and type(total) is int and 0 <= enabled <= total:
                    print(f"    {service}: {int(enabled)}/{int(total)} habilitadas")
                else:
                    print(f"    {service}: recuento no disponible")
        elif name == "required_secrets":
            for key, service in (("tmdb", "TMDb"), ("tracker", "Tracker")):
                state = {"configurado": "configurado", "no configurado": "no configurado"}.get(details.get(key))
                if state:
                    print(f"    {service}: {state}")
        if check["status"] in ("warning", "error"):
            if tool:
                print("    Comprueba que la herramienta esté instalada y responda en el contenedor.")
            elif name in _DOCTOR_HINTS:
                print("    " + _DOCTOR_HINTS[name])
    if result["warnings"] or result["errors"]:
        print("\nConsulta los detalles en Configuración → Diagnóstico.")
    if result["warnings"]:
        print(f"\nAdvertencias: {len(result['warnings'])}")
    if result["errors"]:
        print(f"\nErrores: {len(result['errors'])}")
    if result["ok"]:
        print("\n✓ Sistema listo")
    else:
        print("\n✗ Hay errores que resolver")
    return 0 if result["ok"] else 1


def cmd_web_serve(args) -> int:
    try:
        import uvicorn
    except ImportError:
        print(
            "✗ Faltan dependencias web. Instala el proyecto con las dependencias web:\n"
            "  pip install -e \".[web]\"\n"
            "O instala uvicorn y fastapi directamente:\n"
            "  pip install uvicorn fastapi pydantic"
        )
        return 1
    # Antes de levantar el servidor: una base más nueva se rechaza con un mensaje, no con una traza.
    preparar_base()
    uvicorn.run(
        "emuwarr.web.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        # Al parar, uvicorn espera a que se cierren todas las conexiones, y
        # /api/eventos no se cierra mientras haya una pestaña abierta: sin
        # este tope, `docker stop` acaba siempre en SIGKILL (código 137) tras
        # el stop_grace_period entero. Pasado el tope corta lo que quede.
        timeout_graceful_shutdown=5,
    )
    return 0
