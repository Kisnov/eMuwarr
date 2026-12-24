"""Console entry point of eMuwarr: the server, users, backups, the log and MCP. The rest is done in the web UI."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from .database import BaseMasNuevaError, MigrationBackupError
from .comandos.parser import build_parser
from .comandos.comunes import _open_conn
from .comandos.registro import cmd_logs
from .comandos.web import (
    cmd_web_create_admin, cmd_web_doctor, cmd_web_info, cmd_web_reset_password,
    cmd_web_serve, cmd_web_setup_status,
)
from .comandos.mantenimiento import cmd_demo, cmd_maintenance


def modern_main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "db":
            if args.db_command == "path":
                print(args.db)
                return 0
            with _open_conn(args):
                print(f"✓ SQLite lista: {args.db}")
                return 0
        if args.command == "logs":
            return cmd_logs(args)
        if args.command == "web":
            if args.web_command == "info":
                return cmd_web_info()
            if args.web_command == "serve":
                return cmd_web_serve(args)
            if args.web_command == "setup-status":
                return cmd_web_setup_status()
            if args.web_command == "doctor":
                return cmd_web_doctor()
            if args.web_command == "create-admin":
                return cmd_web_create_admin(args)
            if args.web_command == "reset-password":
                return cmd_web_reset_password(args)
        if args.command == "mcp":
            from .database import db_path
            from .web.mcp.stdio import main as mcp_main
            if Path(args.db).resolve() != db_path().resolve():
                # The tools go through the web routes, which open the install's own database.
                print("✗ «emuwarr mcp» usa la base de la instalación: para otra, cambia CONFIG_DIR en vez de --db.",
                      file=sys.stderr)
                return 2
            return mcp_main()
        if args.command == "maintenance":
            return cmd_maintenance(args)
        if args.command == "demo":
            return cmd_demo(args)
        parser.error("Comando no soportado")
        return 2
    except (BaseMasNuevaError, MigrationBackupError) as exc:
        print(f"✗ {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nInterrumpido.")
        return 130


def main(argv: Optional[list[str]] = None) -> int:
    return modern_main(list(sys.argv[1:] if argv is None else argv))


__all__ = ["main", "modern_main", "build_parser"]
