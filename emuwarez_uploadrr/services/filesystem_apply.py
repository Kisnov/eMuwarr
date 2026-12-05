"""Filesystem apply service for nomenclature preparation.

Renames a file IN PLACE to the Emuwarez nomenclature (same directory → same
filesystem, so it works across SSHFS/NFS mounts). This is the only sanctioned
path that renames a file.

SAFETY CONTRACT:
- Only allowed filesystem write: os.rename (when dry_run=False).
- Solo dentro de la carpeta de subidas (p. ej. lo de las instancias "Up"). La
  biblioteca conserva el nombre de Radarr/Sonarr: Jellyfin la lee así.
- Destination must stay in the same directory as the source.
- No path traversal (/../).
- No symlinks as source.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .upload_folder import in_uploads_folder
from ..i18n import N_, t
from ..integrations.base import texto_de_error

SOLO_EN_SUBIDAS = N_("Los archivos de la biblioteca no se renombran: conservan el nombre de "
                   "Radarr/Sonarr y el de eMuwarez lo lleva el enlace de la carpeta de subidas.")

VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".mov", ".ts", ".m2ts",
    ".wmv", ".flv", ".webm", ".iso", ".m4v",
}


def ensure_path_under_base(path: str, base: str) -> bool:
    """Return True if path is strictly inside base (no traversal)."""
    try:
        resolved_path = Path(path).resolve()
        resolved_base = Path(base).resolve()
        resolved_path.relative_to(resolved_base)
        return True
    except ValueError:
        return False


def build_safe_rename_plan(source_path: str, destination_path: str) -> dict[str, Any]:
    """Validate an in-place rename of the original file (same directory).
    Never touches the filesystem."""
    errors: list[str] = []
    warnings: list[str] = []

    src = Path(source_path) if source_path else None
    if not source_path:
        errors.append(t("source_path no proporcionado."))
    elif not src.exists():
        errors.append(t("El archivo origen no existe: {ruta}", ruta=source_path))
    elif src.is_symlink():
        errors.append(t("El archivo origen es un symlink. No se permite renombrar symlinks."))
    elif not src.is_file():
        errors.append(t("El origen no es un archivo regular: {ruta}", ruta=source_path))
    elif src.suffix.lower() not in VIDEO_EXTENSIONS:
        warnings.append(t("El archivo origen no parece un vídeo ({ext}). Continuando con precaución.",
                          ext=src.suffix))

    if source_path and not in_uploads_folder(source_path):
        errors.append(t(SOLO_EN_SUBIDAS))
    if not destination_path:
        errors.append(t("destination_path no proporcionado."))
    elif src is not None and src.exists():
        dst = Path(destination_path)
        # Stay in the same directory as the source: a rename in place is on the
        # same filesystem (no EXDEV), and we never move files between folders.
        if dst.parent.resolve() != src.parent.resolve():
            errors.append(t("El destino debe estar en la misma carpeta que el origen."))
        if dst.resolve() == src.resolve():
            warnings.append(t("El archivo ya tiene la nomenclatura correcta; no hay nada que renombrar."))
        elif dst.exists():
            errors.append(t("El destino ya existe: {ruta}.", ruta=destination_path))
        if not os.access(str(src.parent), os.W_OK):
            errors.append(t("La carpeta del origen no es escribible: {ruta}", ruta=src.parent))

    status = "blocked" if errors else "ready"
    return {
        "status": status,
        "operation_type": "nomenclature_rename",
        "source_path": source_path,
        "destination_path": destination_path,
        "parent_dir": str(Path(destination_path).parent) if destination_path else None,
        "errors": errors,
        "warnings": warnings,
    }


def _destino_seguro(src: str | None, dst: str | None) -> str | None:
    """Repite aquí las comprobaciones del plan, o devuelve el motivo del veto.

    La función que construye el plan ya las hace, pero esta es la que escribe
    en disco y no puede depender de que la llamen bien: recibe un diccionario
    y hasta ahora se fiaba de que `status` dijera "ready". Que hoy los dos
    únicos llamantes construyan el plan justo encima es una costumbre, no una
    garantía."""
    if not src or not dst:
        return t("Faltan las rutas de origen o destino.")
    if not in_uploads_folder(src):
        return t(SOLO_EN_SUBIDAS)
    origen, destino = Path(src), Path(dst)
    if ".." in destino.parts:
        return t("El destino no puede contener '..': {ruta}", ruta=dst)
    try:
        if destino.parent.resolve() != origen.parent.resolve():
            return t("El destino debe estar en la misma carpeta que el origen.")
    except OSError as exc:
        return t("No se pudo resolver la ruta: {error}", error=texto_de_error(exc))
    return None


def apply_rename_plan(plan: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
    """Execute or simulate the in-place rename. Only os.rename is allowed."""
    result = dict(plan)
    now = datetime.now(timezone.utc).isoformat()
    result["dry_run"] = dry_run
    result["applied_at"] = None

    src = plan.get("source_path")
    dst = plan.get("destination_path")

    # Nothing to do when the file already matches (a warning, not an error).
    if src and dst and Path(src).exists() and Path(dst).exists() and Path(src).resolve() == Path(dst).resolve():
        result["status"] = "applied"
        result["applied_at"] = now
        result["message"] = t("El archivo ya tiene la nomenclatura correcta.")
        return result

    if plan["status"] == "blocked":
        result["message"] = t("Plan bloqueado. Ver errors para más detalles.")
        return result

    if dry_run:
        result["status"] = "ready"
        result["message"] = t("Dry-run: se renombraría '{origen}' → '{destino}'. No se ha escrito nada.",
                              origen=src, destino=dst)
        return result

    veto = _destino_seguro(src, dst)
    if veto:
        result["status"] = "blocked"
        result["errors"] = list(plan.get("errors", [])) + [veto]
        result["message"] = t("Renombrado bloqueado: {motivo}", motivo=veto)
        return result

    try:
        if Path(dst).exists():
            result["status"] = "blocked"
            result["errors"] = list(plan.get("errors", [])) + [t("El destino ya existe: {ruta}.", ruta=dst)]
            result["message"] = t("Renombrado bloqueado: el destino ya existe.")
            return result
        os.rename(src, dst)
        result["status"] = "applied"
        result["applied_at"] = now
        result["message"] = t("Archivo renombrado correctamente: '{ruta}'.", ruta=dst)
    except OSError as exc:
        result["status"] = "failed"
        result["errors"] = list(plan.get("errors", [])) + [t("Error de sistema: {error}", error=texto_de_error(exc))]
        result["message"] = t("Falló el renombrado: {error}", error=texto_de_error(exc))

    return result
