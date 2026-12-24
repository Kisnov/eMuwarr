"""Construcción del parser de argumentos (`build_parser`)."""
from __future__ import annotations

import argparse

from ..database import db_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="emuwarr",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="CLI de eMuwarr: servidor, usuarios, copias, registro y MCP. Lo demás se hace en la web.",
    )
    parser.add_argument("--db", default=str(db_path()), help="Ruta de SQLite. Por defecto: ~/.config/emuwarez-renamer/emuwarez_uploadrr.db")
    sub = parser.add_subparsers(dest="command", required=True)

    p_db = sub.add_parser("db", help="Operaciones de base de datos local")
    db_sub = p_db.add_subparsers(dest="db_command", required=True)
    db_sub.add_parser("init", help="Crear/actualizar tablas SQLite")
    db_sub.add_parser("path", help="Mostrar ruta de SQLite")

    p_logs = sub.add_parser("logs", help="Últimas líneas del registro del servidor web")
    p_logs.add_argument("--tail", type=int, default=80, help="Número de líneas (default: 80)")

    p_web = sub.add_parser("web", help="Servidor web backend FastAPI")
    web_sub = p_web.add_subparsers(dest="web_command", required=True)
    web_sub.add_parser("info", help="Mostrar información del servidor web")
    p_serve = web_sub.add_parser("serve", help="Arrancar servidor web")
    p_serve.add_argument("--host", default="0.0.0.0", help="Host (default: 0.0.0.0)")
    p_serve.add_argument("--port", type=int, default=9494, help="Puerto (default: 9494)")
    p_serve.add_argument("--reload", action="store_true", help="Recarga automática (solo desarrollo)")
    web_sub.add_parser("setup-status", help="Mostrar estado del asistente de configuración")
    web_sub.add_parser("doctor", help="Diagnóstico del runtime de la aplicación")
    p_create_admin = web_sub.add_parser("create-admin", help="Crear usuario administrador web")
    p_create_admin.add_argument("--username", required=True, help="Nombre de usuario admin")

    p_reset_password = web_sub.add_parser("reset-password", help="Restablecer la contraseña de un usuario existente (requiere acceso al servidor)")
    p_reset_password.add_argument("--username", required=True, help="Nombre de usuario a restablecer")

    sub.add_parser(
        "mcp", help="Servidor MCP por stdio, para clientes de IA que lanzan un comando "
                    "(docker exec -i emuwarr emuwarr mcp). Hay que activarlo antes en Configuración.")

    p_maint = sub.add_parser("maintenance", help="Mantenimiento: backup, configuración, BD y logs")
    maint_sub = p_maint.add_subparsers(dest="maintenance_command", required=True)

    maint_sub.add_parser("status", help="Estado general: inventario config, BD y backups")

    p_backup = maint_sub.add_parser("backup", help="Crear backup comprimido del directorio de configuración")
    p_backup.add_argument(
        "--include-secrets", action="store_true",
        help="Incluir las claves (sin esto van vacías, y sin el config.yaml ni las cookies de Uploadrr)",
    )
    p_backup.add_argument("--confirm", metavar="TOKEN", dest="confirm", help="Token de confirmación para incluir secretos: RESTAURAR_CONFIG")

    maint_sub.add_parser("list-backups", help="Listar backups existentes")

    p_restore = maint_sub.add_parser("restore", help="Restaurar un backup")
    p_restore.add_argument("backup_path", help="Ruta del archivo .tar.gz a restaurar")
    p_restore.add_argument("--dry-run", action="store_true", default=True, help="Solo previsualización (por defecto)")
    p_restore.add_argument("--apply", action="store_true", dest="maint_apply", help="Aplicar restauración real")
    p_restore.add_argument("--confirm", metavar="TOKEN", dest="confirm", help="Token: RESTAURAR_CONFIG")

    maint_sub.add_parser("db-integrity", help="PRAGMA integrity_check (solo lectura)")

    p_vacuum = maint_sub.add_parser("db-vacuum", help="VACUUM en la BD SQLite")
    p_vacuum.add_argument("--dry-run", action="store_true", default=True, help="Solo previsualización (por defecto)")
    p_vacuum.add_argument("--apply", action="store_true", dest="maint_apply", help="Ejecutar VACUUM real")
    p_vacuum.add_argument("--confirm", metavar="TOKEN", dest="confirm", help="Token: MANTENIMIENTO_DB")

    # Phase 9B — Demo / E2E dev commands (clearly marked, require explicit confirmation)
    p_demo = sub.add_parser("demo", help="[DEV] Datos demo para E2E controlado. Requiere confirmación explícita.")
    demo_sub = p_demo.add_subparsers(dest="demo_command", required=True)
    p_demo_seed = demo_sub.add_parser("seed", help="Sembrar datos demo en una BD temporal (requiere --confirm DEMO_SEED)")
    p_demo_seed.add_argument("--media-root", required=True, help="Raíz de media simulada (ej: /data/media o tmpdir/data/media)")
    p_demo_seed.add_argument("--prepared-root", required=True, help="Raíz de archivos preparados (ej: /data/uploads/emu)")
    p_demo_seed.add_argument("--confirm", metavar="TOKEN", dest="confirm_token",
                             required=True, help="Token de seguridad obligatorio: DEMO_SEED")
    p_demo_reset = demo_sub.add_parser("reset", help="Eliminar datos demo de la BD (requiere --confirm DEMO_RESET)")
    p_demo_reset.add_argument("--confirm", metavar="TOKEN", dest="confirm_token",
                              required=True, help="Token de seguridad obligatorio: DEMO_RESET")

    return parser
