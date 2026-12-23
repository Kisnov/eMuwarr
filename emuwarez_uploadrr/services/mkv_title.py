"""MKV internal title service (Phase 10A).

SAFETY CONTRACT:
- dry_run=True by default.
- apply_internal_title_update() requires confirmation="APLICAR_TITULO_MKV".
- Como los nombres de pista: solo en un fichero que no comparte nadie
  (st_nlink == 1), y nunca con las pistas en "Ninguno". Jellyfin no lo lee.
- Uses subprocess without shell=True.
- mkvpropedit is never called in tests (caller must mock subprocess).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

from .. import i18n
from ..database import connect

MKV_CONFIRMATION_TOKEN = "APLICAR_TITULO_MKV"
_MKV_EXTENSION = ".mkv"

# Characters that break filesystems / torrent clients / players — stripped from
# the FILE name and the MKV internal title (but NOT from the torrent/aporte
# title, which keeps its accents and punctuation per the eMuwarez guide).
# Includes brackets/parentheses () [] {} — forbidden in the file name and the
# internal MKV title per the eMuwarez nomenclature guide.
_UNSAFE_CHARS = re.compile(r'[:/\\?*!¡¿"|<>%()\[\]{}]')


def to_filesystem_name(name: str) -> str:
    """Filesystem/MKV-title form of a name: strip accents (á→a, ñ→n…) and
    problematic characters, and collapse spaces into dots. The torrent/aporte
    title keeps accents + punctuation; only the file name and MKV internal title
    use this cleaned form."""
    if not name:
        return ""
    n = unicodedata.normalize("NFKD", name)
    n = "".join(ch for ch in n if not unicodedata.combining(ch))
    n = _UNSAFE_CHARS.sub(" ", n)
    n = re.sub(r"\s+", ".", n.strip())
    return re.sub(r"\.{2,}", ".", n).strip(".")


def build_internal_mkv_title(torrent_name: str) -> str:
    """Internal MKV title: accent/special-char-free, dotted (see
    to_filesystem_name)."""
    return to_filesystem_name(torrent_name)


TITULO_CON_NINGUNO = i18n.N_("Renombrar/Ordenar pistas está en Ninguno: no se toca el título interno.")


def _por_que_no_se_escribe(ruta: str | None, conn) -> str | None:
    """None si se puede escribir el título en `ruta` (sin otro enlace duro y con
    las pistas en un modo que toca el fichero); si no, el motivo."""
    from .mkv_remux import modo_pistas, toca_el_fichero
    if not toca_el_fichero(modo_pistas(conn)):
        return i18n.t(TITULO_CON_NINGUNO)
    from .upload_folder import reason_not_to_edit
    motivo = reason_not_to_edit(ruta, conn) if ruta and Path(ruta).exists() else None
    return i18n.t("No se edita {name}: {reason}.", name=Path(ruta).name, reason=motivo) if motivo else None


def check_mkvpropedit_available() -> dict:
    """Check whether mkvpropedit is installed and callable."""
    path = shutil.which("mkvpropedit")
    if path:
        return {"available": True, "path": path}
    return {"available": False, "path": None, "message": i18n.t("mkvpropedit no encontrado en PATH")}


def _get_prepared_path(library_item_id: int, conn) -> str | None:
    """El archivo del elemento ya renombrado (prepared_path).

    No el applied_path de la propuesta: ahora es el enlace o la copia que
    siembra qBittorrent para eMuwarez, y retitularlo rompería ese torrent."""
    row = conn.execute(
        "SELECT prepared_path FROM library_items WHERE id = ?",
        (library_item_id,),
    ).fetchone()
    return row["prepared_path"] if row and row["prepared_path"] else None


def _get_torrent_name_for_item(library_item_id: int, conn) -> str | None:
    """Return the latest proposed torrent name for the item."""
    row = conn.execute(
        """SELECT proposed_torrent_name, proposed_filename FROM nomenclature_proposals
           WHERE library_item_id = ? AND status != 'expired'
           ORDER BY created_at DESC LIMIT 1""",
        (library_item_id,),
    ).fetchone()
    if row and (row["proposed_torrent_name"] or row["proposed_filename"]):
        return row["proposed_torrent_name"] or row["proposed_filename"]
    row2 = conn.execute(
        """SELECT fields_json FROM nomenclature_proposals
           WHERE library_item_id = ? AND status != 'expired'
           ORDER BY created_at DESC LIMIT 1""",
        (library_item_id,),
    ).fetchone()
    if row2 and row2["fields_json"]:
        try:
            import json
            fields = json.loads(row2["fields_json"])
            return fields.get("torrent_name")
        except Exception:
            pass
    return None


def titulo_actual(ruta: str) -> str | None:
    """El título interno que trae el MKV, o None si no tiene o no se lee."""
    from .mkv_remux import read_tracks_json
    leido = read_tracks_json(ruta)
    if not leido.get("ok"):
        return None
    return ((leido["data"].get("container") or {}).get("properties") or {}).get("title")


def preview_internal_title_update(library_item_id: int, conn=None, *, ruta: str | None = None,
                                  nombre: str | None = None) -> dict:
    """Return a dry-run preview of the MKV title update. Never modifies anything.

    `ruta`: el fichero sobre el que se aplicaría, si no es el del elemento.
    `nombre`: el nombre del que sale el título, si no es el de su propuesta (un capítulo dentro de un pack)."""
    own = conn is None
    conn = conn or connect()
    try:
        mkv_check = check_mkvpropedit_available()

        prepared_path = ruta or _get_prepared_path(library_item_id, conn)
        if not prepared_path:
            return {
                "status": "blocked",
                "library_item_id": library_item_id,
                "prepared_path": None,
                "internal_mkv_title": None,
                "mkvpropedit_available": mkv_check.get("available", False),
                "errors": [i18n.t("No hay prepared_path disponible. Aplica la nomenclatura primero.")],
                "warnings": [],
            }

        p = Path(prepared_path)
        if p.suffix.lower() != _MKV_EXTENSION:
            return {
                "status": "blocked",
                "library_item_id": library_item_id,
                "prepared_path": prepared_path,
                "internal_mkv_title": None,
                "mkvpropedit_available": mkv_check.get("available", False),
                "errors": [i18n.t("El archivo no es .mkv: {suffix}", suffix=p.suffix)],
                "warnings": [],
            }

        torrent_name = nombre or _get_torrent_name_for_item(library_item_id, conn)
        internal_title = build_internal_mkv_title(torrent_name or p.stem)

        warnings: list[str] = []
        if not mkv_check.get("available"):
            warnings.append(i18n.t("mkvpropedit no está instalado. Instala mkvtoolnix para aplicar el título interno."))
        if not p.exists():
            warnings.append(i18n.t("El archivo preparado no existe todavía en disco: {path}", path=prepared_path))
        veto = _por_que_no_se_escribe(prepared_path, conn)
        if veto:
            warnings.append(veto)

        cmd_preview = [
            "mkvpropedit",
            prepared_path,
            "--edit", "info",
            "--set", f"title={internal_title}",
        ]

        return {
            "status": "ready" if not warnings else "warning",
            "library_item_id": library_item_id,
            "prepared_path": prepared_path,
            "torrent_name": torrent_name,
            "internal_mkv_title": internal_title,
            "mkvpropedit_available": mkv_check.get("available", False),
            "mkvpropedit_path": mkv_check.get("path"),
            "command_preview": " ".join(f'"{a}"' if " " in a else a for a in cmd_preview),
            "errors": [],
            "warnings": warnings,
        }
    finally:
        if own:
            conn.close()


def apply_internal_title_update(
    library_item_id: int,
    *,
    dry_run: bool = True,
    apply: bool = False,
    confirmation: str | None = None,
    conn=None,
    ruta: str | None = None,
    nombre: str | None = None,
) -> dict:
    """Apply or preview the MKV internal title update.

    Real execution requires:
      dry_run=False, apply=True, confirmation='APLICAR_TITULO_MKV',
      y un fichero sin otro enlace duro.
    """
    own = conn is None
    conn = conn or connect()
    turno = ExitStack()
    try:
        preview = preview_internal_title_update(library_item_id, conn=conn, ruta=ruta, nombre=nombre)

        if preview["status"] == "blocked":
            return {**preview, "dry_run": True, "apply": False}

        if dry_run or not apply:
            return {**preview, "dry_run": True, "apply": False}

        if confirmation != MKV_CONFIRMATION_TOKEN:
            return {
                **preview,
                "status": "blocked",
                "dry_run": dry_run,
                "apply": False,
                "errors": preview.get("errors", []) + [
                    i18n.t("Para aplicar el título MKV debes confirmar escribiendo: {token}",
                           token=MKV_CONFIRMATION_TOKEN)
                ],
            }

        mkv_check = check_mkvpropedit_available()
        if not mkv_check.get("available"):
            return {
                **preview,
                "status": "blocked",
                "dry_run": False,
                "apply": False,
                "errors": [i18n.t("mkvpropedit no disponible en el sistema.")],
            }

        prepared_path = preview["prepared_path"]
        internal_title = preview["internal_mkv_title"]

        # Not while another upload edits or links it: see mkv_remux.editing_file.
        from .mkv_remux import editing_file
        turno.enter_context(editing_file(prepared_path))
        if not Path(prepared_path).exists():
            return {
                **preview,
                "status": "blocked",
                "dry_run": False,
                "apply": False,
                "errors": [i18n.t("El archivo no existe: {path}", path=prepared_path)],
            }

        veto = _por_que_no_se_escribe(prepared_path, conn)
        if veto:
            return {**preview, "status": "blocked", "dry_run": False, "apply": False, "errors": [veto]}

        cmd = [
            "mkvpropedit",
            prepared_path,
            "--edit", "info",
            "--set", f"title={internal_title}",
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
                shell=False,
            )
        except FileNotFoundError:
            return {
                **preview,
                "status": "error",
                "dry_run": False,
                "apply": True,
                "errors": [i18n.t("mkvpropedit no encontrado al ejecutar.")],
            }
        except subprocess.TimeoutExpired:
            return {
                **preview,
                "status": "error",
                "dry_run": False,
                "apply": True,
                "errors": [i18n.t("mkvpropedit agotó el timeout de 60s.")],
            }

        now = datetime.now(timezone.utc).isoformat()
        # 1 son avisos con el cambio escrito. mkvpropedit escribe los errores en
        # stdout, así que el motivo se busca en las dos salidas.
        status_val = "applied" if result.returncode in (0, 1) else "error"
        salida = "\n".join(x.strip() for x in (result.stdout, result.stderr) if x and x.strip())
        error_msg = None
        if status_val == "error":
            error_msg = salida or i18n.t("mkvpropedit salió con código {code}", code=result.returncode)

        try:
            conn.execute(
                """UPDATE nomenclature_proposals
                   SET internal_mkv_title = ?,
                       internal_title_status = ?,
                       internal_title_applied_at = ?,
                       internal_title_error = ?,
                       updated_at = ?
                   WHERE library_item_id = ? AND id = (
                       SELECT id FROM nomenclature_proposals
                       WHERE library_item_id = ? AND status != 'expired'
                       ORDER BY created_at DESC LIMIT 1
                   )""",
                (internal_title, status_val, now if status_val == "applied" else None,
                 error_msg, now, library_item_id, library_item_id),
            )
            conn.commit()
        except Exception:
            pass

        return {
            **preview,
            "status": status_val,
            "dry_run": False,
            "apply": True,
            "applied_at": now if status_val == "applied" else None,
            "exit_code": result.returncode,
            "stdout": result.stdout.strip()[:500] if result.stdout else None,
            "error_message": error_msg,
            "errors": [error_msg] if error_msg else [],
        }
    finally:
        turno.close()
        if own:
            conn.close()
