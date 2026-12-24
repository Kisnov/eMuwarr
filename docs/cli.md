# Referencia de la CLI

Generada con `python3 scripts/referencia_cli.py` a partir de `build_parser()`: no se edita a mano.

```bash
docker exec emuwarr python3 emuwarez_uploader.py <comando>
```

Sin Docker, `python3 emuwarez_uploader.py <comando>`. La opción global `--db RUTA` elige otra base SQLite.
Los argumentos entre corchetes son opcionales.

## `db` — Operaciones de base de datos local

| Comando | Qué hace |
|---|---|
| `db init` | Crear/actualizar tablas SQLite |
| `db path` | Mostrar ruta de SQLite |

## `logs` — Últimas líneas del registro del servidor web

| Comando | Qué hace |
|---|---|
| `logs [--tail TAIL]` | Últimas líneas del registro del servidor web. `--tail`: Número de líneas (default: 80) |

## `web` — Servidor web backend FastAPI

| Comando | Qué hace |
|---|---|
| `web info` | Mostrar información del servidor web |
| `web serve [--host HOST] [--port PORT] [--reload]` | Arrancar servidor web. `--host`: Host (default: 0.0.0.0); `--port`: Puerto (default: 9494); `--reload`: Recarga automática (solo desarrollo) |
| `web setup-status` | Mostrar estado del asistente de configuración |
| `web doctor` | Diagnóstico del runtime de la aplicación |
| `web create-admin --username USERNAME` | Crear usuario administrador web. `--username`: Nombre de usuario admin |
| `web reset-password --username USERNAME` | Restablecer la contraseña de un usuario existente (requiere acceso al servidor). `--username`: Nombre de usuario a restablecer |

## `mcp` — Servidor MCP por stdio, para clientes de IA que lanzan un comando (docker exec -i emuwarr emuwarr mcp). Hay que activarlo antes en Configuración.

| Comando | Qué hace |
|---|---|
| `mcp` | Servidor MCP por stdio, para clientes de IA que lanzan un comando (docker exec -i emuwarr emuwarr mcp). Hay que activarlo antes en Configuración. |

## `maintenance` — Mantenimiento: backup, configuración, BD y logs

| Comando | Qué hace |
|---|---|
| `maintenance status` | Estado general: inventario config, BD y backups |
| `maintenance backup [--include-secrets] [--confirm TOKEN]` | Crear backup comprimido del directorio de configuración. `--include-secrets`: Incluir las claves (sin esto van vacías, y sin el config.yaml ni las cookies de Uploadrr); `--confirm`: Token de confirmación para incluir secretos: RESTAURAR_CONFIG |
| `maintenance list-backups` | Listar backups existentes |
| `maintenance restore BACKUP_PATH [--dry-run] [--apply] [--confirm TOKEN]` | Restaurar un backup. `backup_path`: Ruta del archivo .tar.gz a restaurar; `--dry-run`: Solo previsualización (por defecto); `--apply`: Aplicar restauración real; `--confirm`: Token: RESTAURAR_CONFIG |
| `maintenance db-integrity` | PRAGMA integrity_check (solo lectura) |
| `maintenance db-vacuum [--dry-run] [--apply] [--confirm TOKEN]` | VACUUM en la BD SQLite. `--dry-run`: Solo previsualización (por defecto); `--apply`: Ejecutar VACUUM real; `--confirm`: Token: MANTENIMIENTO_DB |

## `demo` — [DEV] Datos demo para E2E controlado. Requiere confirmación explícita.

| Comando | Qué hace |
|---|---|
| `demo seed --media-root MEDIA_ROOT --prepared-root PREPARED_ROOT --confirm TOKEN` | Sembrar datos demo en una BD temporal (requiere --confirm DEMO_SEED). `--media-root`: Raíz de media simulada (ej: /data/media o tmpdir/data/media); `--prepared-root`: Raíz de archivos preparados (ej: /data/uploads/emu); `--confirm`: Token de seguridad obligatorio: DEMO_SEED |
| `demo reset --confirm TOKEN` | Eliminar datos demo de la BD (requiere --confirm DEMO_RESET). `--confirm`: Token de seguridad obligatorio: DEMO_RESET |
