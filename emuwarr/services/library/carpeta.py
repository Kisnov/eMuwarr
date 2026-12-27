"""Carpeta manual: una instancia de tipo `carpeta` es una carpeta del disco con vídeos que no vienen de Radarr/Sonarr.

El escaneo crea las mismas filas que una sincronización (película, o serie → temporada → capítulo) con lo que guessit
lee del nombre y MediaInfo del fichero. La ficha de TMDb la confirma el usuario: hasta entonces la fila no tiene
`tmdb_id` y no se puede subir. El escaneo conserva lo confirmado leyendo la fila guardada antes de escribirla.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import stat
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

from ... import i18n
from ...database import delete_state, get_json_state, get_state, set_json_state, set_state
from ...integrations import ai_chat, tmdb
from ...integrations.base import IntegrationError, extract_release_group, texto_de_error
from ...models import InstanceConfig, LibraryItem, LocalStatus, MediaKind, NomenclatureStatus
from ..full_disc import BDMV, DISC_FOLDERS, VIDEO_TS, disc_folder_root, disc_size, disc_source, main_stream
from .sync import (
    MIN_HELD_REMOVALS, SyncAlreadyRunning, _marcar_vistos, _sin_sincronizar, _update_season_rollup,
    recompute_after_sync, upsert_library_item,
)

logger = logging.getLogger(__name__)

TIPO = "carpeta"
EXTENSIONES_VIDEO = {".mkv", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".mov", ".wmv"}
# TMDb searches a scan makes itself, so a big folder doesn't hold the sync: the rest (and every id in a name or .nfo)
# goes to the «identificar-carpetas» task, which spreads them over passes (identificar_pendientes).
BUSQUEDAS_POR_ESCANEO = 40
# One pass of that task: how long it works, and the pause after each title (one to three TMDb calls), which keeps it
# far below TMDb's limit (about 40 requests a second).
SEGUNDOS_POR_PASADA = 120
PAUSA_ENTRE_TITULOS = 0.25
_POSTER = "https://image.tmdb.org/t/p/original"
_RE_MUESTRA = re.compile(r"(^|[\W_])sample([\W_]|$)", re.IGNORECASE)
# Lo que el escaneo copia de la fila guardada: lo confirmado en TMDb no sale del nombre del fichero.
_FICHA = ("tmdb_id", "imdb_id", "tvdb_id", "title", "original_title", "english_title", "year", "poster_url",
          "backdrop_url")
# What a scan keeps from the stored raw_json of a film or series: the TMDb proposal, how it was identified
# («identificacion»: id, usuario, sugerencia or copia), whether its ids were already tried and TMDb doesn't have
# them, and whether the AI assistant was already asked about it («ia»).
_RAW_GUARDADO = ("candidatos", "sugerencia", "identificacion", "ids_fallidos", "ia", "sugerencia_ia", "fichero_identificado",
                 "carpeta_confirmada")

# Ids the way Radarr, Sonarr, Jellyfin and Plex write them in folder and file names: {tmdb-123}, {tmdbid-123},
# [tmdbid=123], {imdb-tt123}, [imdbid-tt123], {tvdb-123}.
# An id has at most 9 digits (IMDb: «tt» and up to 10): a longer number is not an id, and would only make TMDb calls
# that fail on every pass.
_ID = r"(tt\d{1,10}|\d{1,9})"
_RE_ID_EN_NOMBRE = re.compile(r"[\[{]\s*(tmdb|imdb|tvdb)(?:id)?\s*[-=]\s*" + _ID + r"\s*[\]}]", re.IGNORECASE)
# The same ids in a Kodi/Jellyfin .nfo, and the TMDb or IMDb link a scene .nfo carries. Read with regular expressions,
# never an XML parser: the file is whatever came with the download. The attribute runs are bounded, so a crafted file
# can't make them backtrack over the whole text.
_RE_NFO_UNIQUEID = re.compile(
    r"<uniqueid\b[^<>]{0,200}?\btype\s*=\s*[\"']?(tmdb|imdb|tvdb)[\"']?[^<>]{0,200}>\s*" + _ID + r"\s*</uniqueid>",
    re.IGNORECASE)
_RE_NFO_ETIQUETA = re.compile(r"<(tmdb|imdb|tvdb)_?id>\s*" + _ID + r"\s*</\1_?id>", re.IGNORECASE)
_RE_NFO_TMDB = re.compile(r"themoviedb\.org/(movie|tv)/(\d{1,9})(?!\d)", re.IGNORECASE)
_RE_NFO_IMDB = re.compile(r"imdb\.com/title/(tt\d{1,10})(?!\d)", re.IGNORECASE)
_NFO_MAXIMO = 256 * 1024
# The videos the last scan of a folder held (what Instancias offers to remove), {"folder": the folder it scanned, "ids"}:
# a confirmation removes only those, never what a later scan stopped seeing.
RETENIDOS = "carpeta_retenidos_{}"


def held_set_id(conn, instance_id: int, ids) -> str:
    """A short id of a set of held videos: the list of instances shows it and the confirmation sends it back, so it
    removes only the set the user was shown and not another one with as many videos. Library ids are never reused, and
    each goes with when its hold began (`missing_since`, kept while it lasts and cleared when a scan finds the file):
    a video that came back and was held again, maybe with another file, is another set."""
    desde = dict(conn.execute("SELECT id, missing_since FROM library_items WHERE instance_id = ? AND missing_since "
                              "IS NOT NULL AND item_type IN ('movie', 'episode')", (instance_id,)).fetchall())
    return hashlib.sha256(",".join(f"{i}@{desde.get(i)}" for i in sorted(ids)).encode()).hexdigest()[:16]


def _ultimos_retenidos(conn, instance_id: int, raiz: str) -> set[int]:
    """The ids the last scan held, if it scanned this same folder (what it held of another one says nothing here)."""
    guardado = get_json_state(conn, RETENIDOS.format(instance_id))
    if not isinstance(guardado, dict) or guardado.get("folder") != raiz or not isinstance(guardado.get("ids"), list):
        return set()
    return {i for i in guardado["ids"] if isinstance(i, int)}


class FolderNotAllowed(ValueError):
    """A temporary lack of permission is not an identification result."""


def additional_library_roots(conn: sqlite3.Connection) -> list[str]:
    from ...database import get_setting_canonical
    try:
        roots = json.loads(get_setting_canonical(conn, "library.additional_roots") or "[]")
    except ValueError:
        return []
    return [r for r in roots if isinstance(r, str) and r.startswith("/")] if isinstance(roots, list) else []


def ruta_de_carpeta(ruta: str, conn: sqlite3.Connection | None = None) -> str:
    from ..upload_folder import uploads_roots
    ruta = (ruta or "").strip()
    if not ruta.startswith("/") or "\x00" in ruta:
        raise ValueError(i18n.t("La ruta de la carpeta debe ser absoluta (empieza por /)"))
    from ..uploadrr_contract import get_allowed_roots
    if conn is None:
        from contextlib import closing
        from ...database import connect
        with closing(connect()) as reader:
            return ruta_de_carpeta(ruta, reader)
    ruta = os.path.normpath(ruta)
    roots = get_allowed_roots(conn) + additional_library_roots(conn)
    resolved = os.path.realpath(ruta)
    for root in roots:
        if not os.path.isabs(root) or "\x00" in root:
            continue
        base = os.path.realpath(root)
        if resolved == base or resolved.startswith(os.path.join(base, "")):
            break
    else:
        raise FolderNotAllowed(i18n.t("Autoriza esta carpeta en Configuración → Acceso a la biblioteca."))
    # Sus enlaces saldrían como elementos de la biblioteca; una carpeta de dentro sí vale.
    subidas = next((r for r in uploads_roots() if resolved == os.path.realpath(r)), None)
    if subidas:
        raise ValueError(i18n.t("La carpeta manual no puede ser la carpeta de subidas ({ruta})", ruta=subidas))
    return ruta


def _no_se_puede_leer(exc: OSError) -> None:
    # Un recorrido a medias no vale: lo que no se ha visto se podaría con lo confirmado en TMDb.
    raise IntegrationError(i18n.t("No se puede leer {ruta}: {motivo}", ruta=exc.filename, motivo=exc.strerror)) from exc


def _escapada(ruta: str) -> str:
    """A path for the log: the bytes of a name that isn't valid UTF-8 escaped (\\xed), never lone surrogates."""
    return os.fsencode(ruta).decode("utf-8", "backslashreplace")


def _nombre_legible(carpeta: str, nombre: str) -> bool:
    """Whether a name is valid UTF-8 (SQLite and JSON can't store it otherwise); one that isn't is logged and skipped,
    so it doesn't stop the scan of the whole folder."""
    try:
        nombre.encode("utf-8")
    except UnicodeEncodeError:
        logger.warning("Se salta «%s»: su nombre no es UTF-8 válido; renómbralo para que se escanee",
                       _escapada(os.path.join(carpeta, nombre)))
        return False
    return True


def _videos(raiz: str) -> list[str]:
    from ..upload_folder import uploads_roots
    subidas = {os.path.realpath(r) for r in uploads_roots()}
    # A manual folder set to a disc's own BDMV or VIDEO_TS is that one disc, not its streams one by one.
    if os.path.basename(os.path.normpath(raiz)) in (BDMV, VIDEO_TS):
        try:
            stream = main_stream(os.path.dirname(os.path.normpath(raiz)))
        except OSError as exc:
            _no_se_puede_leer(exc)
        if stream:
            return [stream] if _nombre_legible(os.path.dirname(stream), os.path.basename(stream)) else []
    encontrados = []
    for carpeta, subcarpetas, ficheros in os.walk(raiz, onerror=_no_se_puede_leer):
        # La carpeta de subidas no: sus enlaces son copias de lo que ya está en la biblioteca.
        subcarpetas[:] = sorted(d for d in subcarpetas if not d.startswith(".") and not _RE_MUESTRA.search(d)
                                and _nombre_legible(carpeta, d)
                                and os.path.realpath(os.path.join(carpeta, d)) not in subidas)
        # A full disc folder is one film, its largest stream (as Radarr keeps), not one per .m2ts or .VOB.
        # Only a real disc (a stream in BDMV/STREAM, a VOB in VIDEO_TS): a folder that is merely called BDMV is walked
        # like any other.
        if BDMV in subcarpetas or VIDEO_TS in subcarpetas:
            try:
                stream = main_stream(carpeta)
            except OSError as exc:
                _no_se_puede_leer(exc)
            if stream:
                subcarpetas[:] = [d for d in subcarpetas if d not in DISC_FOLDERS]
                if _nombre_legible(os.path.dirname(stream), os.path.basename(stream)):
                    encontrados.append(stream)
        for nombre in ficheros:
            ruta = os.path.join(carpeta, nombre)
            # «._x.mkv» es lo que deja un Mac al copiar; isfile descarta un enlace roto.
            if (os.path.splitext(nombre)[1].lower() in EXTENSIONES_VIDEO and not nombre.startswith(".")
                    and not _RE_MUESTRA.search(nombre) and _nombre_legible(carpeta, nombre) and os.path.isfile(ruta)):
                encontrados.append(ruta)
    return sorted(encontrados)


def _dispositivo(ruta: str) -> int:
    """The device a path is on (st_dev). OSError when it can't be read."""
    return os.stat(ruta).st_dev


def _sin_montar(conn, instance_id: int, raiz: str, ficheros: list[str]) -> list[tuple[int, str]]:
    """The stored files a scan didn't find whose filesystem is not there now (or not the same): [(id, path)].

    Each row keeps the device its file was on (raw_json «file_id»). A file that is gone from a filesystem still mounted
    leaves its nearest folder that still exists on that same device, or other files of that device that the scan found
    still on it; an unmounted disk leaves its empty mount point (or nothing) on the filesystem below, another device.
    Those rows are held: an unmounted sub-mount (or one that can't be read now) is not a removal. So are rows from
    before the device was kept: nothing says their disk is here. Rows outside the folder (it moved) are not held."""
    encontrados = set(ficheros)
    base = os.path.normpath(raiz)
    prefijo = base if base.endswith(os.sep) else base + os.sep
    dispositivos: dict[str, Optional[int]] = {}

    def dispositivo(carpeta: str) -> Optional[int]:
        """The folder's device; -1 when it can't be read (held like an unmounted one); None when it isn't there."""
        if carpeta not in dispositivos:
            try:
                dispositivos[carpeta] = _dispositivo(carpeta)
            except (FileNotFoundError, NotADirectoryError):
                dispositivos[carpeta] = None
            except OSError:
                dispositivos[carpeta] = -1
        return dispositivos[carpeta]

    filas = conn.execute(
        "SELECT id, path, CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.file_id[0]') END AS dev "
        "FROM library_items WHERE instance_id = ? AND item_type IN ('movie', 'episode') AND path IS NOT NULL",
        (instance_id,),
    ).fetchall()
    candidatas = [f for f in filas if f["path"] not in encontrados and os.path.normpath(f["path"]).startswith(prefijo)]
    if not candidatas:
        return []
    # The devices of what this scan found still on the device it was stored with: a filesystem with files still there
    # is mounted, wherever it is. A found file now on another device says nothing about the one it was stored on.
    vistos: set[int] = set()
    for f in filas:
        if f["path"] in encontrados and isinstance(f["dev"], int) and f["dev"] not in vistos:
            try:
                if _dispositivo(f["path"]) == f["dev"]:
                    vistos.add(f["dev"])
            except OSError:
                pass
    retenidas: list[tuple[int, str]] = []
    for fila in candidatas:
        if not isinstance(fila["dev"], int):
            retenidas.append((fila["id"], fila["path"]))
            continue
        carpeta = os.path.dirname(os.path.normpath(fila["path"]))
        while dispositivo(carpeta) is None and carpeta.startswith(prefijo):
            carpeta = os.path.dirname(carpeta)
        actual = dispositivo(carpeta)
        if actual == fila["dev"] or (actual != -1 and fila["dev"] in vistos):
            continue   # its filesystem is here: the file is gone
        retenidas.append((fila["id"], fila["path"]))
    return retenidas


def _seguir_reteniendo(conn, instance_id: int, raiz: str, visto: str, ultimo_id: Optional[int], ficheros: list[str],
                       anteriores: set[int], retenidas: list[tuple[int, str]], marcas: dict[int, Optional[str]],
                       confirmando: bool = False) -> list[tuple[int, str]]:
    """After the scan, what else it didn't see is held too: [(id, path)], with `retenidas` first.

    - What `retenidas` (taken before the scan) has and the scan found after all is not held: a full disc whose largest
      stream is now another one is written again under the same row, named by its folder, with its old path gone.
    - Nor is one that another process (the CLI's `sync` on the same database) found while this scan ran: its mark isn't
      the one it had at the start (`marcas`) and it is Disponible.
    - A video already held (Faltante, from `_conservar`) stays held until it comes back or the user confirms: an
      outage that goes on is not a removal because one video of the folder is back, nor because its stored device is
      the folder's (a share or pool keeps it). Only inside the folder, or when the last scan of this same folder held
      it (`anteriores`): once the instance points elsewhere, what it had outside goes, held or not, like any row.
    - When most of the folder's videos go at once (at least MIN_HELD_REMOVALS, and more than half), as Radarr/Sonarr's
      held removals, a pool that lost one of its disks looks just like it: all of them are held.
    - While the user confirms a removal (`confirmando`), whatever else of the folder isn't seen: it was not in what
      they were shown.
    Only rows from before the scan count (`ultimo_id`); the mass loss counts the rows inside the folder alone (one that
    moved drops what it had elsewhere). A row whose file the scan found (`ficheros`) under another row, as when the
    folder is now one above, lost nothing: it is not held (a film's new row takes over what the user confirmed)."""
    base = os.path.normpath(raiz)
    prefijo = base if base.endswith(os.sep) else base + os.sep
    filas = conn.execute(
        "SELECT id, path, local_status, last_seen_at FROM library_items "
        "WHERE instance_id = ? AND item_type IN ('movie', 'episode') AND id <= ?",
        (instance_id, ultimo_id or 0),
    ).fetchall()

    def dentro(ruta) -> bool:
        return ruta is not None and os.path.normpath(ruta).startswith(prefijo)

    encontrados = set(ficheros)
    vistas = {f["id"] for f in filas if f["last_seen_at"] == visto or (
        f["last_seen_at"] != marcas.get(f["id"]) and f["local_status"] != LocalStatus.MISSING.value)}
    no_vistas = [f for f in filas if f["id"] not in vistas and f["path"] not in encontrados]
    retenidas = [(i, ruta) for i, ruta in retenidas if i not in vistas]
    perdidas = sum(1 for f in no_vistas if dentro(f["path"]))
    masiva = perdidas >= MIN_HELD_REMOVALS and perdidas * 2 > sum(1 for f in filas if dentro(f["path"]))
    ya = {i for i, _ in retenidas}
    for fila in no_vistas:
        if fila["id"] in ya:
            continue
        en_la_carpeta = dentro(fila["path"])
        ya_retenida = fila["local_status"] == LocalStatus.MISSING.value and (en_la_carpeta or fila["id"] in anteriores)
        if ya_retenida or ((masiva or confirmando) and en_la_carpeta):
            retenidas.append((fila["id"], fila["path"]))
    return retenidas


def _conservar(conn, retenidas: list[tuple[int, str]], visto: str) -> None:
    """Keeps those rows, and their season and series, past the prune (seen by this scan), and marks the files Faltante
    while they can't be seen, so no upload or season pack takes them; their seasons and series follow their episodes
    once the prune is done (recalcular_padres). The next scan that finds a file makes it Disponible again. Does NOT
    commit."""
    ids = [i for i, _ in retenidas]
    ahora = datetime.now(timezone.utc).isoformat()
    for desde in range(0, len(ids), 500):
        lote = ids[desde:desde + 500]
        marcas = ",".join("?" * len(lote))
        conn.execute(
            "WITH RECURSIVE rama(id, parent_id) AS ("
            f"SELECT id, parent_id FROM library_items WHERE id IN ({marcas}) "
            "UNION SELECT p.id, p.parent_id FROM library_items p JOIN rama ON p.id = rama.parent_id) "
            "UPDATE library_items SET last_seen_at = ? WHERE id IN (SELECT id FROM rama)",
            (*lote, visto),
        )
        conn.execute(
            f"UPDATE library_items SET local_status = ?, missing_since = COALESCE(missing_since, ?) "
            f"WHERE id IN ({marcas}) AND item_type IN ('movie', 'episode')",
            (LocalStatus.MISSING.value, ahora, *lote),
        )


def marcas_de_filas(conn, instance_id: int) -> dict[int, Optional[str]]:
    """{id: last_seen_at} of the folder's rows, read before a scan (see filas_a_podar)."""
    return dict(conn.execute("SELECT id, last_seen_at FROM library_items WHERE instance_id = ?",
                             (instance_id,)).fetchall())


def filas_a_podar(conn, instance_id: int, visto: str, marcas: dict[int, Optional[str]]) -> list[int]:
    """The rows the scan `visto` didn't see and may remove: those that were there when it started (`marcas`) with their
    mark as it was. A row another process added or saw meanwhile (the CLI's `sync` on the same database) stays, with
    its season and series. Takes the write lock first, so nothing changes before the caller removes them."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    filas = conn.execute("SELECT id, parent_id, last_seen_at FROM library_items WHERE instance_id = ?",
                         (instance_id,)).fetchall()
    padres = {f["id"]: f["parent_id"] for f in filas}
    podar = {f["id"] for f in filas if f["last_seen_at"] != visto and f["id"] in marcas
             and marcas[f["id"]] == f["last_seen_at"]}
    for padre in [padres[i] for i in padres if i not in podar]:
        while padre is not None:
            podar.discard(padre)
            padre = padres.get(padre)
    return sorted(podar)


def recalcular_padres(conn, instance_id: int) -> None:
    """The status of the seasons and series with held episodes (Faltante), from the episodes they have. After the prune:
    an episode it removes would still count as available. Does NOT commit."""
    from .rollups import _batch_rollups
    temporadas: set[int] = set()
    series: set[int] = set()
    for temporada, serie in conn.execute(
            "SELECT DISTINCT s.id, s.parent_id FROM library_items e JOIN library_items s ON s.id = e.parent_id "
            "WHERE e.instance_id = ? AND e.item_type = 'episode' AND e.local_status = ?",
            (instance_id, LocalStatus.MISSING.value)):
        temporadas.add(temporada)
        if serie is not None:
            series.add(serie)
    for fila_id, agregado in sorted(_batch_rollups(conn, list(series), list(temporadas), False).items()):
        conn.execute("UPDATE library_items SET local_status = ? WHERE id = ?", (agregado["local_status"], fila_id))


def _relative_path(ruta: str, raiz: str) -> str:
    """The path of a video relative to the folder; for a full disc, its disc root's ("." when it is the folder
    itself, or when the folder is the disc's own BDMV or VIDEO_TS), which names the film and doesn't change when
    another stream becomes the largest."""
    disc = disc_folder_root(ruta)
    if disc and os.path.dirname(os.path.normpath(raiz)) == os.path.normpath(disc):
        return "."
    return os.path.relpath(disc or ruta, raiz)


def probar_carpeta(ruta: str, conn: sqlite3.Connection | None = None) -> dict:
    """{ok, message, warning | error} para el botón «Comprobar carpeta». Nunca lanza."""
    try:
        ruta = ruta_de_carpeta(ruta, conn)
    except ValueError as exc:
        return {"ok": False, "error": texto_de_error(exc)}
    if not os.path.isdir(ruta) or not os.access(ruta, os.R_OK | os.X_OK):
        return {"ok": False, "error": i18n.t("No existe o no se puede leer la carpeta {ruta} dentro del contenedor",
                                             ruta=ruta)}
    avisos = []
    if not os.access(ruta, os.W_OK):
        # La nomenclatura renombra en la carpeta de subidas; lo que escribe aquí es la edición de pistas y título.
        avisos.append(i18n.t(
            "no se puede escribir en ella, así que al preparar las pistas y el título no se editan en el original"))
    if conn is not None:
        from ..uploadrr_contract import get_allowed_roots, path_within_allowed_roots
        if not path_within_allowed_roots(ruta, get_allowed_roots(conn)):
            avisos.append(i18n.t("está fuera de las rutas permitidas para subir (Ajustes)"))
    try:
        n = len(_videos(ruta))
    except IntegrationError as exc:
        return {"ok": False, "error": texto_de_error(exc)}
    return {"ok": True,
            "message": i18n.t("1 vídeo en la carpeta") if n == 1 else i18n.t("{n} vídeos en la carpeta", n=n),
            "warning": i18n.t("La carpeta {avisos}", avisos=i18n.t(" y ").join(avisos)) if avisos else None}


def _clave(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plano.lower())


def _fuente(g: dict) -> Optional[str]:
    """El código de eMuwarez para lo que guessit llama `source` (+ `other`: Rip, Remux)."""
    fuente = g.get("source")
    otros = g.get("other") or []
    otros = otros if isinstance(otros, list) else [otros]
    if fuente == "Web":
        return "WEBRip" if "Rip" in otros else "WEB-DL"
    if fuente in ("Blu-ray", "Ultra HD Blu-ray"):
        return "BDRemux" if "Remux" in otros else "BluRay"
    if fuente in ("HDTV", "Digital TV", "TV"):
        return "HDTV"
    if fuente in ("DVD", "Video on Demand"):
        return "SD"
    return None


def analizar_nombre(relativa: str) -> dict:
    """Lo que guessit lee de la ruta relativa (las carpetas también cuentan: «Serie/Season 1/05.mkv»)."""
    from guessit import guessit
    # An id tag would end up in guessit's title or group.
    g = guessit(_RE_ID_EN_NOMBRE.sub(" ", relativa))
    episodios = g.get("episode")
    episodios = sorted({int(e) for e in (episodios if isinstance(episodios, list) else [episodios])
                        if isinstance(e, int)}) if episodios is not None else []
    temporada = g.get("season")
    if isinstance(temporada, list):
        temporada = temporada[0] if temporada else None
    es_capitulo = g.get("type") == "episode" and bool(episodios)
    resolucion = str(g.get("screen_size") or "")
    resolucion = "2160p" if resolucion == "4K" else resolucion
    return {
        "tipo": "episode" if es_capitulo else "movie",
        "titulo": str(g.get("title") or os.path.splitext(os.path.basename(relativa))[0]),
        "anio": g.get("year") if isinstance(g.get("year"), int) else None,
        # Sin temporada en el nombre (numeración absoluta del anime) va a la 1, como hace Sonarr con la mayoría.
        "temporada": int(temporada) if isinstance(temporada, int) else (1 if es_capitulo else None),
        "episodios": episodios if es_capitulo else [],
        "resolucion": resolucion if re.fullmatch(r"\d{3,4}p", resolucion) else None,
        "fuente": _fuente(g),
        "grupo": extract_release_group({"releaseGroup": str(g.get("release_group") or "")}),
    }


def _anadir_id(ids: dict, fuente: str, valor: str) -> None:
    fuente, valor = fuente.lower(), valor.lower()
    # An IMDb id is «tt» and digits; TMDb's and TVDB's, digits only.
    if (fuente == "imdb") == valor.startswith("tt"):
        ids.setdefault(fuente, valor)


def _leer_nfo(ruta: str, raiz: Optional[str]) -> Optional[str]:
    """The start of a .nfo, only if it is a regular file inside the manual folder (a link pointing out of it, a pipe or
    a device is not read: a pipe would hold the scan, and the library sync with it)."""
    try:
        if raiz is not None:
            real, base = os.path.realpath(ruta), os.path.realpath(raiz)
            if os.path.commonpath([real, base]) != base:
                return None
        fd = os.open(ruta, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb") as f:
            fd = -1
            return f.read(_NFO_MAXIMO).decode("utf-8", "replace")
    except OSError:
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def ids_en_nfo(ruta: str, kind: str, raiz: Optional[str] = None) -> dict[str, str]:
    """The ids of a .nfo ({} when it isn't there or can't be read). A TMDb link counts only for its own kind: TMDb
    numbers films and series apart. With `raiz`, a .nfo outside that folder is not read."""
    texto = _leer_nfo(ruta, raiz)
    if texto is None:
        return {}
    ids: dict[str, str] = {}
    for patron in (_RE_NFO_UNIQUEID, _RE_NFO_ETIQUETA):
        for fuente, valor in patron.findall(texto):
            _anadir_id(ids, fuente, valor)
    for tipo, valor in _RE_NFO_TMDB.findall(texto):
        if tipo.lower() == kind:
            _anadir_id(ids, "tmdb", valor)
    for valor in _RE_NFO_IMDB.findall(texto):
        _anadir_id(ids, "imdb", valor)
    return ids


def _nfos_de_pelicula(ruta: str, raiz: str) -> list[str]:
    """Where a film's .nfo can be: beside the file with its name, or «movie.nfo» in its own folder (not in the manual
    folder itself, which holds many films); for a full disc, beside or inside its folder."""
    disc = disc_folder_root(ruta)
    if disc:
        return [disc.rstrip("/") + ".nfo", os.path.join(disc, "movie.nfo")]
    rutas = [os.path.splitext(ruta)[0] + ".nfo"]
    if os.path.normpath(os.path.dirname(ruta)) != os.path.normpath(raiz):
        rutas.append(os.path.join(os.path.dirname(ruta), "movie.nfo"))
    return rutas


def _nfos_de_serie(carpeta: str, raiz: str) -> list[str]:
    """«tvshow.nfo» in the series' folder or above it, below the manual folder (whose own one could be any of the
    series loose in it)."""
    rutas = []
    carpeta, raiz = os.path.normpath(carpeta), os.path.normpath(raiz)
    prefijo = raiz if raiz.endswith(os.sep) else raiz + os.sep  # a manual folder at «/» is already its own prefix
    while carpeta != raiz and carpeta.startswith(prefijo):
        rutas.append(os.path.join(carpeta, "tvshow.nfo"))
        carpeta = os.path.dirname(carpeta)
    return rutas


def huella_de_fichero(ruta: Optional[str]) -> Optional[dict]:
    """Which file it is: its inode (the same while it is written or renamed, another for a file put in its place) and
    its size and time. Both must differ to call it another file: some shares (CIFS without server inodes, FUSE after a
    restart) give the same file a new inode."""
    try:
        estado = os.stat(ruta) if ruta else None
    except OSError:
        return None
    return {"ino": estado.st_ino, "firma": f"{estado.st_size}:{estado.st_mtime_ns}"} if estado else None


def otro_fichero(huella: Optional[dict], ahora: Optional[dict]) -> bool:
    """Whether the file now at the path is not the one that got the record (or that can't be told: unreadable now, or
    unreadable when it got it). No record of it at all (identified before this was kept): not."""
    if not isinstance(huella, dict):
        return False
    if ahora is None or huella.get("ilegible"):
        return True
    if huella.get("ino") == ahora["ino"]:
        return False
    size, _, mtime = ahora["firma"].partition(":")
    # A record from before nanoseconds were kept has whole seconds.
    return huella.get("firma") not in (ahora["firma"], f"{size}:{int(mtime) // 10**9}")


def _todos_los_ids(nombre: str) -> list[tuple[str, str]]:
    """Every valid id written in a name, repeated sources too."""
    encontrados = []
    for fuente, valor in _RE_ID_EN_NOMBRE.findall(nombre or ""):
        uno: dict[str, str] = {}
        _anadir_id(uno, fuente, valor)
        encontrados += list(uno.items())
    return encontrados


def _ids(nombres: list[str], nfos: list[str], kind: str, raiz: str) -> dict[str, str]:
    """The ids of the names, completed with those of the first .nfo that has any (a name wins over a .nfo). In that
    order: the names' ids come first and are tried first (_tmdb_de_ids), whatever their source."""
    ids: dict[str, str] = {}
    conflicto: set[str] = set()
    for nombre in nombres:
        # Every one in the name, not only the outermost: «Film [tmdb-100]/Film [tmdb-200].mkv» disagrees with itself.
        for fuente, valor in _todos_los_ids(nombre):
            if ids.setdefault(fuente, valor) != valor:
                conflicto.add(fuente)
    for nfo in nfos:
        del_nfo = ids_en_nfo(nfo, kind, raiz)
        if del_nfo:
            for fuente, valor in del_nfo.items():
                ids.setdefault(fuente, valor)
            break
    # Names that disagree (two episodes of one series naming different shows) leave that source out: the title isn't
    # taken as identified by an id it may not have; with no other, it is searched by name and the user confirms it.
    return {fuente: valor for fuente, valor in ids.items() if fuente not in conflicto}


def _anotar_ids(raw: dict, anterior: dict, ids: dict) -> bool:
    """Puts the ids in raw (they change with the name). Ids TMDb didn't have are not tried again until they change.
    True when the title still has ids to try, so the scan doesn't search it by name."""
    if ids != (anterior.get("ids") or {}):
        raw.pop("ids_fallidos", None)
        raw.pop("ia", None)  # asked with other ids: ask again, and its suggestion goes with its answer
        raw.pop("sugerencia_ia", None)
        if ids:
            # A proposal searched by name before these ids were there: the ids are tried first.
            raw.pop("candidatos", None)
            raw.pop("sugerencia", None)
    if ids:
        raw["ids"] = ids
    return bool(ids) and not raw.get("ids_fallidos")


def _olvidar_ia_de_otro_capitulo(raw: dict, relativas: set[str]) -> None:
    """The AI was asked about a series by one of its episodes: when that episode is no longer there, its answer
    (and the suggestion it made) go, and the series is asked again by one that is."""
    ia = raw.get("ia")
    if not isinstance(ia, dict) or not ia.get("ruta"):
        return
    if ia["ruta"] in {r.replace("\\", "/") for r in relativas}:
        return
    raw.pop("ia", None)
    raw.pop("sugerencia_ia", None)


def _anio(fecha) -> Optional[int]:
    return int(fecha[:4]) if isinstance(fecha, str) and re.match(r"\d{4}", fecha) else None


def _candidato(kind: str, r: dict) -> dict:
    return {
        "tmdb_id": str(r["id"]),
        "titulo": r.get("title" if kind == "movie" else "name") or "",
        "titulo_original": r.get("original_title" if kind == "movie" else "original_name") or "",
        "anio": _anio(r.get("release_date" if kind == "movie" else "first_air_date")),
        "poster_url": f"{_POSTER}{r['poster_path']}" if r.get("poster_path") else None,
        "resumen": (r.get("overview") or "")[:300],
    }


def _buscar(kind: str, titulo: str, anio: Optional[int], conn, plazo=None) -> list[dict]:
    """`plazo`, when given, is called before each TMDb request for the timeout it may take (_SinTiempo if none)."""
    resultados = tmdb.search(kind, titulo, year=anio, conn=conn, **({"timeout": plazo()} if plazo else {}))
    if not resultados and anio:
        resultados = tmdb.search(kind, titulo, conn=conn, **({"timeout": plazo()} if plazo else {}))
    return [_candidato(kind, r) for r in resultados[:8]]


def _sugerencia(kind: str, titulo: str, anio: Optional[int], candidatos: list[dict]) -> Optional[dict]:
    """El candidato con el mismo título (o el original) y el mismo año; sin año en el nombre, solo si es el único con
    ese título. Es una propuesta: no se aplica sin que el usuario la confirme."""
    clave = _clave(titulo)
    iguales = [c for c in candidatos if clave and clave in (_clave(c["titulo"]), _clave(c["titulo_original"]))]
    if anio:
        iguales = [c for c in iguales if c["anio"] == anio]
    if len(iguales) != 1:
        return None
    c = iguales[0]
    return {"tmdb_id": c["tmdb_id"], "tipo": kind, "titulo": c["titulo"], "anio": c["anio"], "poster_url": c["poster_url"]}


def _guardada(conn, instance_id: int, item_type: str, external_id: str) -> dict:
    row = conn.execute(
        "SELECT * FROM library_items WHERE instance_id = ? AND item_type = ? AND external_id = ?",
        (instance_id, item_type, external_id),
    ).fetchone()
    return dict(row) if row else {}


def _raw(fila: dict) -> dict:
    try:
        datos = json.loads(fila.get("raw_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _titulo_temporada(serie: str, n: int) -> str:
    return f"{serie} - Especiales" if n == 0 else f"{serie} - Temporada {n}"


def _titulo_capitulo(serie: str, temporada: int, episodios: list[int]) -> str:
    titulo = f"{serie} S{temporada:02d}E{episodios[0]:02d}"
    return titulo + (f"-E{episodios[-1]:02d}" if len(episodios) > 1 else "")


def _sin_cambios(guardada: dict, ruta: str, mtime: int, size: int) -> bool:
    """El fichero es el que leyó el último escaneo."""
    raw = _raw(guardada)
    # A row from before nanoseconds were kept has whole seconds: the first scan after updating doesn't read every file again.
    igual = raw["mtime_ns"] == mtime if "mtime_ns" in raw else raw.get("mtime") == mtime // 10**9
    return guardada.get("path") == ruta and guardada.get("size_bytes") == size and igual


def _peso(ruta: str, size: int) -> int:
    """`size` of a file; of a disc's stream, the whole disc's (full_disc.disc_size), as the library shows it."""
    root = disc_folder_root(ruta)
    return (disc_size(root) if root else None) or size


def _media(ruta: str, guardada: dict, mtime: int, size: int) -> dict:
    """Códec e idiomas de MediaInfo; si el fichero no ha cambiado desde el último escaneo, los guardados."""
    campos = ("video_codec", "audio_codec", "audio_languages", "subtitle_languages")
    if _sin_cambios(guardada, ruta, mtime, size) and guardada.get("video_codec"):
        return {c: guardada.get(c) for c in campos}
    from ..media_info_service import read_media_info_summary
    leido = read_media_info_summary(ruta) or {}
    return {c: leido.get(c) for c in campos}


def _resolucion_medida(conn, instance_id: int, ruta: str, external_id: str) -> Optional[str]:
    """La resolución de MediaInfo de un capítulo sin ella en el nombre; la guardada si el fichero no ha cambiado."""
    guardada = _guardada(conn, instance_id, MediaKind.EPISODE.value, external_id)
    estado = os.stat(ruta)
    if _sin_cambios(guardada, ruta, estado.st_mtime_ns, int(estado.st_size)) and guardada.get("resolution"):
        return guardada["resolution"]
    from ..media_info_service import read_resolution
    return read_resolution(ruta)


class _Busquedas:
    """Las búsquedas de TMDb de un escaneo, con tope; sin clave de TMDb no busca."""

    def __init__(self, conn) -> None:
        from ..tmdb_titles import tmdb_configured
        self.conn = conn
        self.activas = tmdb_configured(conn)
        self.quedan = BUSQUEDAS_POR_ESCANEO if self.activas else 0

    def completar(self, kind: str, titulo: str, anio: Optional[int], raw: dict) -> None:
        if "candidatos" in raw or self.quedan <= 0:
            return
        self.quedan -= 1
        try:
            candidatos = _buscar(kind, titulo, anio, self.conn)
        except IntegrationError as exc:
            logger.warning("No se pudo buscar «%s» en TMDb: %s", titulo, texto_de_error(exc))
            return
        raw["candidatos"] = candidatos
        raw["sugerencia"] = _sugerencia(kind, titulo, anio, candidatos)


def _item(instance: InstanceConfig, item_type: str, external_id: str, **campos) -> LibraryItem:
    return LibraryItem(id=None, item_type=item_type, instance_id=int(instance.id), instance_type=TIPO,
                       instance_name=instance.name, external_id=external_id, **campos)


def escanear(conn: sqlite3.Connection, instance: InstanceConfig, *, visto: str, tiene_filas: bool,
             on_progress=None, on_total=None, accepted_removals: int = 0, accepted_set: Optional[str] = None,
             held: Optional[dict] = None, marcas: Optional[dict[int, Optional[str]]] = None) -> tuple[int, int]:
    """Escribe una fila por vídeo de la carpeta (con `seen_at=visto`); lo que ya no está lo poda sync_instance.
    Devuelve (importados, retenidos): todo lo que hay en una carpeta está disponible.

    Lo que no se ve y quizá no se ha ido (la carpeta entera sin vídeos, un disco que no está, lo ya retenido o la mayor
    parte de la carpeta de golpe) no se poda: se retiene como Faltante hasta que el usuario confirme quitarlo
    (`accepted_removals`, como library.RemovalsHeld de Radarr/Sonarr). La confirmación solo quita lo que retuvo el
    último escaneo (RETENIDOS), lo que se ve en Instancias; todo lo demás que no se vea en ese escaneo se retiene.
    `accepted_set` es el held_set_id de lo que vio el usuario al confirmar: si el último escaneo retuvo otro conjunto,
    aunque sea de los mismos vídeos en número, o alguno volvió entretanto, no se quita ninguno y hay que volver a
    confirmar.
    `held`, si se pasa, recibe {"n", "set", "message"} de lo retenido.
    `marcas` (marcas_de_filas, read before the scan) tells what another process saw meanwhile. What isn't seen is judged
    under the write lock, which the caller keeps until it has pruned: a folder moved meanwhile stops there, with
    nothing held or removed."""
    raiz = ruta_de_carpeta(instance.url, conn)
    if not os.path.isdir(raiz) or not os.access(raiz, os.R_OK | os.X_OK):
        raise IntegrationError(i18n.t("No existe o no se puede leer la carpeta {ruta}", ruta=raiz))
    if marcas is None:
        marcas = marcas_de_filas(conn, instance.id)
    ficheros = _videos(raiz)
    ultimo_id = conn.execute("SELECT MAX(id) FROM library_items").fetchone()[0]
    vistos_en_instancias = _ultimos_retenidos(conn, instance.id, raiz)
    # Before the scan writes its rows: one that comes back in it doesn't undo the confirmation of the others.
    confirmado = bool(vistos_en_instancias and len(vistos_en_instancias) <= accepted_removals
                      and accepted_set == held_set_id(conn, instance.id, vistos_en_instancias))
    vacia = not ficheros and tiene_filas
    if vacia:
        # No video at all but rows: a share or pool whose storage went (NFS, SMB, mergerfs and Unraid's shfs keep their
        # device then) looks just like a folder emptied on purpose. Nothing is removed until the user says so.
        sin_ver = [(r["id"], r["path"]) for r in conn.execute(
            "SELECT id, path FROM library_items WHERE instance_id = ? AND item_type IN ('movie', 'episode')",
            (instance.id,))]
    else:
        sin_ver = _sin_montar(conn, instance.id, raiz, ficheros) if tiene_filas else []
    if on_total:
        on_total(len(ficheros))
    busquedas = _Busquedas(conn)
    peliculas: list[tuple[str, dict]] = []
    series: dict[str, list[tuple[str, dict]]] = {}
    for ruta in ficheros:
        rel = _relative_path(ruta, raiz)
        if disc := disc_folder_root(ruta):
            # The disc's folder names it; a disc is always a film here (a season isn't uploaded from discs).
            info = {**analizar_nombre(os.path.basename(disc) if rel == "." else rel), "tipo": "movie",
                    "temporada": None, "episodios": [], "fuente": disc_source(ruta)}
        else:
            info = analizar_nombre(rel)
        if info["tipo"] == "movie":
            peliculas.append((ruta, info))
        else:
            # Una serie por año (el Shōgun de 1980 no es el de 2024) y por resolución, como una instancia de Sonarr 4K
            # aparte: un pack nunca mezcla 1080p y 2160p. Sin ella en el nombre, la del fichero.
            info["resolucion"] = info["resolucion"] or _resolucion_medida(conn, instance.id, ruta, f"episode:{rel}")
            clave = f"{_clave(info['titulo']) or info['titulo']}:{info['anio'] or ''}:{info['resolucion'] or ''}"
            series.setdefault(clave, []).append((ruta, info))
    hechos = 0
    vistos: list[int] = []  # unchanged rows: their mark goes in one UPDATE at the end

    def _fichero(ruta: str, info: dict, item_type: str, external_id: str, ficha: dict, raw: dict, **campos) -> LibraryItem:
        nonlocal hechos
        guardada = _guardada(conn, instance.id, item_type, external_id)
        estado = os.stat(ruta)
        mtime, size = estado.st_mtime_ns, int(estado.st_size)
        size = _peso(ruta, size)
        if entrada := _raw(guardada).get("entrada"):
            # What the intake folder did with this file (services/intake_folder.py); it compares it with mtime and size.
            if "mtime_ns" not in _raw(guardada) and entrada.get("firma") == f"{size}:{int(estado.st_mtime)}":
                # Upgrading precision alone must never turn an announced file into a new arrival.
                entrada = {**entrada, "firma": f"{size}:{mtime}"}
            raw = {**raw, "entrada": entrada}
        item = _item(
            instance, item_type, external_id, path=ruta, size_bytes=size, resolution=info["resolucion"],
            source=info["fuente"], release_group=info["grupo"], local_status=LocalStatus.AVAILABLE.value,
            nomenclature_status=NomenclatureStatus.UNCHECKED.value,
            raw_json=json.dumps({**raw, "mtime": int(estado.st_mtime), "mtime_ns": mtime,
                                 "file_id": [estado.st_dev, estado.st_ino]}, ensure_ascii=False),
            **_media(ruta, guardada, mtime, size), **ficha, **campos,
        )
        upsert_library_item(conn, item, notify_missing=False, seen_at=visto, seen_ids=vistos)
        hechos += 1
        if on_progress:
            on_progress(hechos)
        return item

    por_ruta: dict[str, str] = {}
    de_otra_carpeta: dict[tuple, str] = {}   # films stored outside this folder (it moved), by their file
    for f in conn.execute(
            "SELECT path, external_id, tmdb_id, raw_json FROM library_items WHERE instance_id = ? AND item_type = ? "
            "AND path IS NOT NULL", (instance.id, MediaKind.MOVIE.value)):
        por_ruta[f["path"]] = f["external_id"]
        if f["tmdb_id"] and os.path.relpath(f["path"], raiz).startswith(".." + os.sep):
            raw = _raw(dict(f))
            if raw.get("identificacion") == "usuario" and raw.get("file_id") and raw.get("mtime_ns"):
                de_otra_carpeta[(*raw["file_id"], raw["mtime_ns"])] = f["external_id"]
    sustituidas: set[int] = set()   # the rows of those films, now under another name in this folder
    for ruta, info in peliculas:
        rel = _relative_path(ruta, raiz)
        external_id = f"peli:{rel}"
        movida = False
        guardada = _guardada(conn, instance.id, MediaKind.MOVIE.value, external_id)
        if not guardada and ruta in por_ruta:
            # The folder is now one above or below: the same file under another name keeps what the user confirmed.
            guardada = _guardada(conn, instance.id, MediaKind.MOVIE.value, por_ruta[ruta])
        elif not guardada and de_otra_carpeta:
            # It moved and the film was renamed too: the same file (device, inode and time; its size is checked below).
            estado = os.stat(ruta)
            if misma := de_otra_carpeta.get((estado.st_dev, estado.st_ino, estado.st_mtime_ns)):
                guardada = _guardada(conn, instance.id, MediaKind.MOVIE.value, misma)
                movida = True
        # Con la carpeta en otra ruta, otro fichero con el mismo nombre no hereda la ficha: solo si pesa lo mismo.
        # A disc whose largest stream is now another one is still the same disc.
        same_disc = disc_folder_root(ruta) is not None and disc_folder_root(guardada.get("path")) == disc_folder_root(ruta)
        if (guardada.get("path") not in (None, ruta) and not same_disc
                and guardada.get("size_bytes") != _peso(ruta, os.path.getsize(ruta))):
            guardada = {}
        if movida and guardada:
            sustituidas.add(guardada["id"])
        anterior = _raw(guardada)
        raw = {k: v for k, v in anterior.items() if k in _RAW_GUARDADO}
        ficha = _ficha_de(guardada) or {"title": info["titulo"], "year": info["anio"]}
        if not guardada.get("tmdb_id"):
            disc = disc_folder_root(ruta)
            # A disc that is the folder itself is named by its own folder, as guessit reads it above.
            nombre = os.path.basename(os.path.normpath(disc)) if disc and rel == "." else rel
            ids = _ids([nombre], _nfos_de_pelicula(ruta, raiz), "movie", raiz)
            if not _anotar_ids(raw, anterior, ids):
                busquedas.completar("movie", info["titulo"], info["anio"], raw)
        raw["guessit"] = {"titulo": info["titulo"], "anio": info["anio"], "tipo": "movie"}
        _fichero(ruta, info, MediaKind.MOVIE.value, external_id, ficha, raw)

    for clave, capitulos in series.items():
        _escanear_serie(conn, instance, raiz, clave, capitulos, visto=visto, busquedas=busquedas, fichero=_fichero,
                        vistos=vistos)
    _marcar_vistos(conn, vistos, visto)
    conn.commit()
    if busquedas.activas and contar_pendientes(conn, instance.id):
        # The ids and the searches left go to the task's next pass, in a minute rather than in an hour.
        from ..scheduler import TASK_CARPETAS, pedir_pronto
        pedir_pronto(conn, TASK_CARPETAS)
    clave_retenidos = RETENIDOS.format(instance.id)
    # From here to the prune in one transaction: neither an edit of the instance nor another process's scan comes between.
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    ahora = conn.execute("SELECT url FROM instances WHERE id = ?", (instance.id,)).fetchone()
    if ahora is not None and ahora["url"] != instance.url:
        # What this scan didn't see was missing from the folder it had, not from the one it has now.
        conn.commit()
        raise IntegrationError(i18n.t("La carpeta «{nombre}» ha cambiado de ruta mientras se sincronizaba: no se ha "
                                      "quitado nada. Vuelve a sincronizarla.", nombre=instance.name))
    if tiene_filas:
        sin_ver = _seguir_reteniendo(conn, instance.id, raiz, visto, ultimo_id, ficheros, vistos_en_instancias, sin_ver,
                                     marcas, confirmando=accepted_removals > 0)
        sin_ver = [(i, ruta) for i, ruta in sin_ver if i not in sustituidas]
    quitados = 0
    if confirmado:
        # The user confirmed what Instancias showed: the prune takes those like any file that is gone. What else isn't
        # seen now was not in it, and is held again; so is one that another process held anew (the prune leaves it).
        se_quitan = vistos_en_instancias & set(filas_a_podar(conn, instance.id, visto, marcas))
        quitados = sum(1 for i, _ in sin_ver if i in se_quitan)
        sin_ver = [(i, ruta) for i, ruta in sin_ver if i not in se_quitan]
        if quitados:
            logger.info("Carpeta «%s»: se quitan %d vídeo(s) que no se ven, como se ha confirmado", instance.name,
                        quitados)
    if not sin_ver:
        delete_state(conn, clave_retenidos)
        return hechos, 0
    # After the scan: it writes the seasons and series of what it found as available; theirs follow their episodes.
    _conservar(conn, sin_ver, visto)
    retenidos = sorted(i for i, _ in sin_ver)
    set_json_state(conn, clave_retenidos, {"folder": raiz, "ids": retenidos})
    logger.warning("Carpeta «%s»: %d vídeo(s) no se ven (como %s); no se borran ni se suben hasta que vuelvan o se "
                   "confirme quitarlos en Instancias", instance.name, len(sin_ver), _escapada(sin_ver[0][1] or ""))
    if held is not None:
        held["n"] = len(sin_ver)
        held["set"] = held_set_id(conn, instance.id, retenidos)
        held["message"] = i18n.t(
            "No se ve ningún vídeo en la carpeta «{nombre}» y su biblioteca tiene {n}: no se ha borrado nada, por si "
            "el disco no está montado, y no se suben mientras. Si la has vaciado a propósito, quítalos desde "
            "Instancias.", nombre=instance.name, n=len(sin_ver)) if vacia else i18n.t(
            "{n} vídeo(s) de la carpeta «{nombre}» no se ven, quizá porque su disco no está montado o ha cambiado: no "
            "se ha borrado ninguno y no se suben mientras. Si ya no están, quítalos desde Instancias.",
            nombre=instance.name, n=len(sin_ver))
        if quitados:
            held["message"] = i18n.t(
                "Se han quitado los vídeos que confirmaste ({quitados}). Hay otros {n} de la carpeta «{nombre}» que "
                "tampoco se ven, quizá porque su disco no está montado o ha cambiado: esos no se han borrado y no se "
                "suben mientras. Si ya no están, quítalos desde Instancias.",
                quitados=quitados, n=len(sin_ver), nombre=instance.name)
        elif accepted_removals and not confirmado:
            held["message"] = i18n.t("Los vídeos retenidos ya no son los que confirmaste quitar: no se ha quitado "
                                     "ninguno de ellos; vuelve a confirmarlo en Instancias.") + " " + held["message"]
    return hechos, len(sin_ver)


def _ficha_de(guardada: dict) -> dict:
    """Lo confirmado en TMDb de una fila guardada ({} si no lo está)."""
    return {k: guardada.get(k) for k in _FICHA} if guardada.get("tmdb_id") else {}


def _escanear_serie(conn, instance: InstanceConfig, raiz: str, clave: str, capitulos: list[tuple[str, dict]], *,
                    visto: str, busquedas: _Busquedas, fichero, vistos: list[int]) -> None:
    titulo = capitulos[0][1]["titulo"]
    anio = next((info["anio"] for _, info in capitulos if info["anio"]), None)
    external_id = f"serie:{clave}"
    guardada = _guardada(conn, instance.id, MediaKind.SERIES.value, external_id)
    anterior = _raw(guardada)
    raw = {k: v for k, v in anterior.items() if k in (*_RAW_GUARDADO, "temporadas")}
    ficha = _ficha_de(guardada) or {"title": titulo, "year": anio}
    if not guardada.get("tmdb_id"):
        carpeta_serie = os.path.commonpath(sorted({os.path.dirname(ruta) for ruta, _ in capitulos}))
        ids = _ids([os.path.relpath(ruta, raiz) for ruta, _ in capitulos], _nfos_de_serie(carpeta_serie, raiz), "tv",
                   raiz)
        if not _anotar_ids(raw, anterior, ids):
            busquedas.completar("tv", titulo, anio, raw)
        _olvidar_ia_de_otro_capitulo(raw, {os.path.relpath(ruta, raiz) for ruta, _ in capitulos})
    raw["guessit"] = {"titulo": titulo, "anio": anio, "tipo": "tv"}
    carpetas = {os.path.dirname(ruta) for ruta, _ in capitulos}
    serie_id = upsert_library_item(conn, _item(
        instance, MediaKind.SERIES.value, external_id, path=os.path.commonpath(sorted(carpetas)),
        local_status=LocalStatus.AVAILABLE.value, nomenclature_status=NomenclatureStatus.NA.value,
        raw_json=json.dumps(raw, ensure_ascii=False), **ficha,
    ), notify_missing=False, seen_at=visto, seen_ids=vistos)
    nombre = ficha["title"]
    ids = {k: ficha.get(k) for k in ("tmdb_id", "imdb_id", "tvdb_id")}
    temporadas = raw.get("temporadas") or {}
    por_temporada: dict[int, list[tuple[str, dict]]] = {}
    for ruta, info in capitulos:
        por_temporada.setdefault(info["temporada"], []).append((ruta, info))
    for n, lista in sorted(por_temporada.items()):
        temporada_id = upsert_library_item(conn, _item(
            instance, MediaKind.SEASON.value, f"season:{clave}:{n}", title=_titulo_temporada(nombre, n),
            year=ficha.get("year"), season_number=n, parent_id=serie_id, local_status=LocalStatus.AVAILABLE.value,
            nomenclature_status=NomenclatureStatus.NA.value, **ids,
        ), notify_missing=False, seen_at=visto, seen_ids=vistos)
        estreno = (temporadas.get(str(n)) or {}).get("estreno")
        items = []
        for ruta, info in sorted(lista, key=lambda c: c[1]["episodios"]):
            raw_capitulo = {"episodios": info["episodios"]}
            if estreno:
                # nomenclature.anio_de_temporada lee aquí el año de la temporada, como el airDate de Sonarr.
                raw_capitulo["episode"] = {"airDate": estreno}
            items.append(fichero(
                ruta, info, MediaKind.EPISODE.value, f"episode:{os.path.relpath(ruta, raiz)}",
                {"title": _titulo_capitulo(nombre, n, info["episodios"]), "year": ficha.get("year"),
                 "original_title": ficha.get("original_title"), "english_title": ficha.get("english_title"), **ids},
                raw_capitulo, season_number=n, episode_number=info["episodios"][0], parent_id=temporada_id,
            ))
        _update_season_rollup(conn, temporada_id, items)
        conn.commit()


# ---------------------------------------------------------------------------
# Identificar en TMDb
# ---------------------------------------------------------------------------

def ficha_principal(conn, item_id: int) -> dict:
    """La película o la serie de una fila de carpeta (sube de capítulo y temporada). LookupError si no es de carpeta."""
    fila = conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
    for _ in range(2):
        if fila is None or fila["item_type"] not in (MediaKind.SEASON.value, MediaKind.EPISODE.value):
            break
        fila = conn.execute("SELECT * FROM library_items WHERE id = ?", (fila["parent_id"],)).fetchone()
    if fila is None or fila["instance_type"] != TIPO or fila["item_type"] not in (MediaKind.MOVIE.value,
                                                                                  MediaKind.SERIES.value):
        raise LookupError(i18n.t("El elemento {item_id} no es de una carpeta manual", item_id=item_id))
    return dict(fila)


def _kind(fila: dict) -> str:
    return "movie" if fila["item_type"] == MediaKind.MOVIE.value else "tv"


def candidatos(conn, item_id: int, *, consulta: str | None = None, anio: int | None = None,
               tipo: str | None = None) -> dict:
    fila = ficha_principal(conn, item_id)
    guessit = _raw(fila).get("guessit") or {}
    kind = tipo if tipo in ("movie", "tv") else _kind(fila)
    consulta = (consulta or "").strip()
    if not consulta:
        # Sin texto, lo que leyó guessit del nombre, con su año.
        consulta = guessit.get("titulo") or fila["title"]
        anio = guessit.get("anio") if anio is None else anio
    return {"tipo": kind, "consulta": consulta, "anio": anio, "candidatos": _buscar(kind, consulta, anio, conn)}


def _ids_compatibles(fila: dict, ficha: dict) -> bool:
    """Whether a row's own ids (from its name or .nfo) agree with the TMDb record: none, or at least one matching and
    none that the record has with another value (a tag that points to another title keeps the copy out)."""
    ids = _raw(fila).get("ids") or {}
    if not ids:
        return True
    suyos = {"tmdb": ficha.get("tmdb_id"), "imdb": ficha.get("imdb_id"), "tvdb": ficha.get("tvdb_id")}
    comparables = [(str(suyos[fuente]).lower(), str(valor).lower()) for fuente, valor in ids.items() if suyos.get(fuente)]
    return bool(comparables) and all(suyo == valor for suyo, valor in comparables)


class Superada(LookupError):
    """An automatic identification whose row changed while TMDb answered (the user confirmed it, a scan changed its
    ids, its folder was turned off): nothing is written."""


def _iguales(conn, fila: dict) -> list[dict]:
    """La fila y las de su carpeta por identificar con el mismo título y año de guessit (la misma película o serie en
    otra resolución): se identifican juntas. Solo con año (sin él, la Dune de 1984 y la de 2021 serían la misma) y con
    un título comparable (_clave deja vacío uno en otro alfabeto)."""
    guessit = _raw(fila).get("guessit") or {}
    filas = [fila]
    clave = _clave(guessit.get("titulo"))
    if not guessit.get("anio") or not clave:
        return filas
    for otra in conn.execute(
        "SELECT * FROM library_items WHERE instance_id = ? AND item_type = ? AND tmdb_id IS NULL AND id != ?",
        (fila["instance_id"], fila["item_type"], fila["id"]),
    ).fetchall():
        suya = _raw(dict(otra)).get("guessit") or {}
        if _clave(suya.get("titulo")) == clave and suya.get("anio") == guessit["anio"]:
            filas.append(dict(otra))
    return filas


def identificar(conn, item_id: int, tmdb_id: str, tipo: str | None = None, *, recalcular: bool = True,
                origen: str = "usuario", ids_usados: dict | None = None) -> int:
    """Pone la ficha de TMDb (título en castellano, original, año, IMDb/TVDb, póster) en la película o la serie, en
    sus temporadas y capítulos, y en sus copias en otra resolución. Devuelve el id de la película o la serie. Con una
    sincronización de biblioteca en marcha lanza SyncAlreadyRunning: el escaneo pisaría lo confirmado.

    `origen` is kept as raw_json «identificacion»: "usuario" (chosen in the dialog), "sugerencia" (a name-based
    proposal confirmed in bulk) or "id" (an id in its name or .nfo); a copy that only shares title and year gets
    "copia". Anything but the user's own choice doesn't touch a
    copy whose own ids say it is another title. With `ids_usados` (automatic, by those ids) it raises Superada instead
    of writing when the row was identified meanwhile, its ids are no longer those, or its folder was turned off."""
    fila = ficha_principal(conn, item_id)
    kind = _kind(fila)
    if tipo and tipo != kind:
        raise ValueError(i18n.t("Esta ficha es una película: elige una película de TMDb") if kind == "movie"
                         else i18n.t("Esta ficha es una serie: elige una serie de TMDb"))
    tmdb_id = str(tmdb_id).strip()
    if not tmdb_id.isdigit():
        raise ValueError(i18n.t("El id de TMDb es un número"))
    # Which file each film got the record on: read before TMDb answers (a file put at its path meanwhile then differs
    # from it) and outside the write lock (a share can be slow to answer).
    huellas = {f["id"]: huella_de_fichero(f.get("path")) for f in _iguales(conn, fila)} if kind == "movie" else {}
    datos = tmdb.get_details(kind, tmdb_id, conn=conn)
    externos = datos.get("external_ids") or {}
    titulo = datos.get("title" if kind == "movie" else "name") or datos.get("original_title" if kind == "movie"
                                                                             else "original_name") or fila["title"]
    ficha = {
        "tmdb_id": tmdb_id,
        "imdb_id": datos.get("imdb_id") or externos.get("imdb_id") or None,
        "tvdb_id": str(externos["tvdb_id"]) if externos.get("tvdb_id") else None,
        "title": titulo,
        "original_title": datos.get("original_title" if kind == "movie" else "original_name") or None,
        "year": _anio(datos.get("release_date" if kind == "movie" else "first_air_date")),
        "poster_url": f"{_POSTER}{datos['poster_path']}" if datos.get("poster_path") else None,
        "backdrop_url": f"{_POSTER}{datos['backdrop_path']}" if datos.get("backdrop_path") else None,
    }
    temporadas = {
        str(t["season_number"]): {"capitulos": t.get("episode_count"), "estreno": t.get("air_date")}
        for t in datos.get("seasons") or [] if isinstance(t, dict) and t.get("season_number") is not None
    }
    comunes = {k: ficha[k] for k in ("tmdb_id", "imdb_id", "tvdb_id", "year", "original_title")}
    # TMDb ya está leído: con el candado solo se escribe, y se relee lo guardado por si un escaneo lo cambió mientras.
    with _sin_sincronizar(), _escritura_inmediata(conn):
        actual = ficha_principal(conn, item_id)
        if ids_usados is not None and (actual.get("tmdb_id") or (_raw(actual).get("ids") or {}) != ids_usados
                                       or not _instancia_activa(conn, actual["instance_id"])):
            raise Superada(str(item_id))
        for principal in _iguales(conn, actual):
            if origen != "usuario" and principal["id"] != actual["id"] and not _ids_compatibles(principal, ficha):
                continue
            # A copy holding an AI suggestion waits for the user too, even when its twin's is confirmed in bulk.
            if origen == "sugerencia" and principal["id"] != actual["id"] and _raw(principal).get("sugerencia_ia"):
                continue
            raw = {k: v for k, v in _raw(principal).items() if k in ("guessit", "mtime", "mtime_ns", "file_id", "entrada")}
            # A copy matched only by title and year inherits the record, not how it was found: "copia" unless its own
            # ids agree (the intake folder only uploads alone what was identified directly).
            propia = principal["id"] == actual["id"] or bool(_raw(principal).get("ids")
                                                         and _ids_compatibles(principal, ficha))
            raw["identificacion"] = origen if propia else "copia"
            if kind == "movie":
                # Which file got the record: another one put later at the same path doesn't inherit it as identified.
                # Unreadable then: said so, and nothing at that path goes up alone on it.
                raw["fichero_identificado"] = huellas.get(principal["id"]) or {"ilegible": True}
            if kind == "tv":
                raw["temporadas"] = temporadas
                if origen == "usuario" and principal.get("path"):
                    # The folder the user saw when choosing: a season folder that comes later isn't covered by it.
                    raw["carpeta_confirmada"] = principal["path"]
            _escribir(conn, principal["id"], {**ficha, "raw_json": json.dumps(raw, ensure_ascii=False)})
            if kind == "tv":
                _identificar_capitulos(conn, principal["id"], titulo, temporadas, comunes)
    if recalcular:
        recompute_after_sync(conn)
    return int(fila["id"])


def _identificar_capitulos(conn, serie_id: int, titulo: str, temporadas: dict, comunes: dict) -> None:
    for temporada in conn.execute("SELECT id, season_number FROM library_items WHERE parent_id = ? AND "
                                  "item_type = 'season'", (serie_id,)).fetchall():
        n = temporada["season_number"]
        _escribir(conn, temporada["id"], {**comunes, "title": _titulo_temporada(titulo, n)})
        estreno = (temporadas.get(str(n)) or {}).get("estreno")
        for capitulo in conn.execute("SELECT id, raw_json FROM library_items WHERE parent_id = ? AND "
                                     "item_type = 'episode'", (temporada["id"],)).fetchall():
            raw = _raw(dict(capitulo))
            raw.pop("episode", None)
            if estreno:
                raw["episode"] = {"airDate": estreno}
            episodios = raw.get("episodios") or [0]
            _escribir(conn, capitulo["id"], {**comunes, "title": _titulo_capitulo(titulo, n, episodios),
                                             "raw_json": json.dumps(raw, ensure_ascii=False)})


def _escribir(conn, item_id: int, campos: dict) -> None:
    columnas = ", ".join(f"{c} = ?" for c in campos)
    conn.execute(f"UPDATE library_items SET {columnas}, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                 (*campos.values(), item_id))


def identificar_sugeridas(conn, instance_id: int | None = None) -> int:
    """Confirma la sugerencia de cada película o serie de carpeta por identificar que la tenga. Devuelve cuántas. Si
    empieza una sincronización a medias, para ahí; SyncAlreadyRunning solo si aún no había confirmado ninguna."""
    sql = ("SELECT id, raw_json FROM library_items WHERE instance_type = ? AND tmdb_id IS NULL "
           "AND item_type IN ('movie', 'series')")
    params: list = [TIPO]
    if instance_id is not None:
        sql += " AND instance_id = ?"
        params.append(instance_id)
    hechas = 0
    sincronizando = False
    try:
        for fila in conn.execute(sql, params).fetchall():
            # Only name-based suggestions: an AI one is kept apart («sugerencia_ia», which older versions don't read
            # either) and the user confirms each one in the dialog, never in bulk.
            sugerencia = _raw(dict(fila)).get("sugerencia")
            if not sugerencia or sugerencia.get("origen") == "ia":
                continue
            # La copia en otra resolución ya la identificó la suya (_iguales), o una sincronización la quitó.
            actual = conn.execute("SELECT tmdb_id FROM library_items WHERE id = ?", (fila["id"],)).fetchone()
            if actual is None or actual["tmdb_id"]:
                continue
            try:
                identificar(conn, fila["id"], sugerencia["tmdb_id"], sugerencia.get("tipo"), recalcular=False,
                            origen="sugerencia")
                hechas += 1
            except SyncAlreadyRunning:
                if not hechas:
                    raise
                sincronizando = True
                break
            except (IntegrationError, ValueError, LookupError) as exc:
                logger.warning("No se pudo confirmar la sugerencia del elemento %s: %s", fila["id"], texto_de_error(exc))
    finally:
        # Una vez para todas: recorre la biblioteca entera. La sincronización en marcha ya recalcula al acabar.
        if hechas and not sincronizando:
            recompute_after_sync(conn)
    return hechas


# ---------------------------------------------------------------------------
# Identifying a big folder over several passes (the «identificar-carpetas» task)
# ---------------------------------------------------------------------------

_PASADA = threading.Lock()
# Films and series of manual folders not identified yet whose ids or TMDb search are still to be tried.
# Only of folders that are turned on, like the background library sync.
_SQL_PENDIENTES = (
    "FROM library_items WHERE instance_type = ? AND tmdb_id IS NULL AND item_type IN ('movie', 'series') "
    "AND (raw_json IS NULL OR NOT json_valid(raw_json) OR json_extract(raw_json, '$.candidatos') IS NULL) "
    "AND instance_id IN (SELECT id FROM instances WHERE enabled = 1)"
)
# Identified titles whose catalog comparisons and request matches (recompute_after_sync) are still owed.
_RECALCULO_PENDIENTE = "carpetas.recalculo_pendiente"
# Titles the TMDb search left without a proposal and the AI assistant hasn't been asked about yet.
_SQL_PARA_IA = (
    "FROM library_items li JOIN instances i ON i.id = li.instance_id WHERE li.instance_type = ? "
    "AND li.tmdb_id IS NULL AND li.item_type IN ('movie', 'series') AND i.enabled = 1 AND json_valid(li.raw_json) "
    "AND json_extract(li.raw_json, '$.candidatos') IS NOT NULL AND json_extract(li.raw_json, '$.sugerencia') IS NULL "
    "AND json_extract(li.raw_json, '$.ia') IS NULL AND i.id IN (SELECT value FROM json_each(?))"
)
# At most this many AI questions a pass: a local model on a NAS can take a minute for each one.
IA_POR_PASADA = 10


@contextmanager
def _escritura_inmediata(conn):
    """A write transaction taken before the checks it guards (BEGIN IMMEDIATE): an instance edit that turns the folder
    off can't commit between the check and the write. What the connection had pending is committed first."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def _instancia_activa(conn, instance_id) -> bool:
    fila = conn.execute("SELECT enabled FROM instances WHERE id = ?", (instance_id,)).fetchone()
    return bool(fila and fila["enabled"])


def contar_pendientes(conn, instance_id: int | None = None) -> int:
    """How many films and series of manual folders still wait for their ids or their TMDb search."""
    sql, params = f"SELECT COUNT(*) {_SQL_PENDIENTES}", [TIPO]
    if instance_id is not None:
        sql += " AND instance_id = ?"
        params.append(instance_id)
    return conn.execute(sql, params).fetchone()[0]


def pendientes_y_por_que(conn, instance_id: int) -> tuple[int, Optional[str]]:
    """How many of the folder's titles wait for the task, and why it won't get to them: "sin_clave" (no TMDb key) or
    None (it will: scheduled tasks can't be switched off)."""
    n = contar_pendientes(conn, instance_id)
    if not n:
        return 0, None
    from ..tmdb_titles import tmdb_configured
    return n, (None if tmdb_configured(conn) else "sin_clave")


def _anotar(conn, item_id: int, campos: dict, raw_usado: dict, ruta_usada: Optional[str] = None) -> bool:
    """Merges `campos` into the raw_json of a row still not identified, only if its ids and guessit are still the ones
    the result came from and its folder is on (read again: a scan or the user may have changed it while TMDb
    answered). False when it is gone, identified or changed: the result is dropped and the row stays pending. With
    `ruta_usada`, also when the path the AI was asked about is no longer the one it would be asked now."""
    with _sin_sincronizar(), _escritura_inmediata(conn):
        fila = conn.execute("SELECT li.id, li.item_type, li.path, li.tmdb_id, li.raw_json, li.instance_id, i.url "
                            "FROM library_items li JOIN instances i ON i.id = li.instance_id WHERE li.id = ?",
                            (item_id,)).fetchone()
        if fila is None or fila["tmdb_id"] or not _instancia_activa(conn, fila["instance_id"]):
            return False
        raw = _raw(dict(fila))
        if any((raw.get(k) or None) != (raw_usado.get(k) or None) for k in ("ids", "guessit")):
            return False
        if ruta_usada is not None and _ruta_para_ia(conn, dict(fila)) != ruta_usada:
            return False
        raw = {**raw, **campos}
        conn.execute("UPDATE library_items SET raw_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (json.dumps(raw, ensure_ascii=False), item_id))
    return True


def _ai_folders(conn) -> str:
    """Apply the same folder selection before counting and limiting the batch."""
    allowed = []
    for row in conn.execute("SELECT id, url FROM instances WHERE type = ? AND enabled = 1", (TIPO,)):
        try:
            ruta_de_carpeta(row["url"], conn)
        except ValueError:
            continue
        allowed.append(row["id"])
    return json.dumps(allowed)


def contar_para_ia(conn) -> int:
    """How many titles wait for the AI assistant (counted whether or not it is on)."""
    return conn.execute(f"SELECT COUNT(*) {_SQL_PARA_IA}", (TIPO, _ai_folders(conn))).fetchone()[0]


def nada_que_identificar(conn) -> bool:
    """True when a pass would find nothing: no title waits for its ids or its TMDb search, none for the AI assistant
    (when it is on), and no refresh of what depends on the identified titles is owed. The scheduler asks this before
    running the task, so an app with no manual folders (or all of them identified) doesn't run it every hour."""
    from ..ai_assistant import provider as proveedor_ia
    if get_state(conn, _RECALCULO_PENDIENTE) or contar_pendientes(conn):
        return False
    return not (proveedor_ia(conn) and contar_para_ia(conn))


def _ruta_para_ia(conn, fila: dict) -> Optional[str]:
    """What is sent to the model: the file's path relative to its folder (a series': one of its episodes, whose name
    says the most), or None if it can't be made relative. Never an absolute path."""
    from ..ai_assistant import safe_relative_path
    ruta = fila.get("path")
    if fila["item_type"] == MediaKind.SERIES.value:
        capitulo = conn.execute(
            "SELECT e.path FROM library_items e JOIN library_items t ON e.parent_id = t.id WHERE t.parent_id = ? "
            "AND e.item_type = 'episode' AND e.path IS NOT NULL ORDER BY e.id LIMIT 1", (fila["id"],)).fetchone()
        ruta = capitulo["path"] if capitulo else ruta
    if not ruta:
        return None
    try:
        return safe_relative_path(os.path.relpath(ruta, ruta_de_carpeta(fila["url"], conn)))
    except FolderNotAllowed:
        raise
    except ValueError:
        return None


def _propuesta_de_ia(kind: str, guess, conn, plazo=None) -> Optional[dict]:
    """TMDb searched with the model's title (then its original title): the candidate with that title and year, or
    the only one of that year. Lets a TMDb failure through, except one about this title. `plazo`: see _buscar."""
    candidatos_: list[dict] = []
    for titulo in dict.fromkeys(x for x in (guess.title, guess.original_title) if x):
        try:
            encontrados = _buscar(kind, titulo, guess.year, conn, plazo)
        except IntegrationError as exc:
            if not _del_titulo(exc):
                raise
            continue
        vistos = {c["tmdb_id"] for c in candidatos_}
        candidatos_ += [c for c in encontrados if c["tmdb_id"] not in vistos]
        sugerida = _sugerencia(kind, titulo, guess.year, encontrados)
        if sugerida:
            return sugerida
    del_anio = [c for c in candidatos_ if guess.year and c["anio"] == guess.year]
    if len(del_anio) != 1:
        return None
    c = del_anio[0]
    return {"tmdb_id": c["tmdb_id"], "tipo": kind, "titulo": c["titulo"], "anio": c["anio"], "poster_url": c["poster_url"]}


def _rechazo_de_la_pregunta(exc: IntegrationError) -> bool:
    """A provider answer about this one question (a 4xx such as a content filter's 400), not the provider, its URL,
    its key or its quota failing: the title is marked and the pass goes on with the next one."""
    # 402: the account can't pay for the call (credits, budget), not this question. Some providers say the same, or
    # that the key is wrong, with a 400 (Anthropic's low credit balance, Gemini's invalid key): their words tell.
    if exc.status == 400 and _DE_LA_CUENTA.search(getattr(exc, "detalle", None) or ""):
        return False
    return exc.status is not None and 400 <= exc.status < 500 and exc.status not in (401, 402, 403, 404, 408, 429)


_DE_LA_CUENTA = re.compile(r"credit|billing|balance|payment|quota|insufficient|api[ _-]?key|unauthori[sz]ed|"
                           r"permission|expired", re.IGNORECASE)


# The least time left in a pass worth starting a title with: the model gets it minus TMDB_RESERVA.
IA_PLAZO_MINIMO = 25
# Seconds kept for the TMDb searches after the model answers.
TMDB_RESERVA = 10
# The shortest TMDb request worth starting.
TMDB_PLAZO_MINIMO = 3


class _SinTiempo(Exception):
    """The pass ran out of time before TMDb was asked: the title is left as it was, for the next pass."""


class _FalloTmdb(Exception):
    """TMDb failed while looking up the model's guess: the pass stops as a TMDb failure, not the AI's."""

    def __init__(self, causa: IntegrationError):
        super().__init__()
        self.causa = causa


def _sugerir_con_ia(conn, fila: dict, proveedor, plazo: float | None = None, reloj=time.monotonic) -> str:
    """One title for the AI assistant: «sugerida» (TMDb has what it guessed; left as an AI suggestion for the user to
    confirm), «sin_ficha» (TMDb has nothing like it) or «sin_respuesta» (no usable answer). Marked either way, so it
    isn't asked again until its ids change. A provider or TMDb failure goes through unmarked: the next pass retries.
    With `plazo` (the seconds a pass has left) the model and TMDb both fit in it; «nada» when they didn't."""
    from ..ai_assistant import guess_name
    fin = None if plazo is None else reloj() + plazo
    actual = conn.execute("SELECT tmdb_id, raw_json FROM library_items WHERE id = ?", (fila["id"],)).fetchone()
    if actual is None or actual["tmdb_id"]:
        return "nada"
    raw = _raw(dict(actual))
    if raw.get("sugerencia") or raw.get("sugerencia_ia") or raw.get("ia"):
        return "nada"
    relativa = _ruta_para_ia(conn, fila)
    if relativa is None:
        _anotar(conn, fila["id"], {"ia": {"estado": "sin_respuesta"}}, raw)
        return "sin_respuesta"
    if conn.in_transaction:
        conn.commit()  # nothing held while the model thinks
    if plazo is None:
        timeout, retry, presupuesto = ai_chat.TIMEOUT_SECONDS, True, None
    else:
        # The model gets what is left minus TMDb's share. Each call may take its timeout plus request_json's 5 s
        # margin; a retry after a server error only when two of them fit.
        presupuesto = max(IA_PLAZO_MINIMO - TMDB_RESERVA, plazo - TMDB_RESERVA)
        timeout = int(min(ai_chat.TIMEOUT_SECONDS, presupuesto - 5))
        retry = presupuesto >= 2 * (timeout + 5)
    try:
        guess = guess_name(proveedor, relativa, timeout=timeout, retry=retry, budget=presupuesto)
    except IntegrationError as exc:
        if not _rechazo_de_la_pregunta(exc):
            raise
        logger.info("IA: el proveedor rechaza la pregunta por «%s» (HTTP %s); se pasa al siguiente", fila["title"],
                    exc.status)
        guess = None

    def plazo_tmdb() -> int:
        if fin is None:
            return 20
        queda = int(min(20, fin - reloj() - 5))
        if queda < TMDB_PLAZO_MINIMO:
            raise _SinTiempo()
        return queda

    sugerida = None
    if guess is not None:
        try:
            sugerida = _propuesta_de_ia(_kind(fila), guess, conn, plazo_tmdb if fin is not None else None)
        except _SinTiempo:
            logger.info("IA: no queda tiempo para buscar «%s» en TMDb; se pregunta en la próxima pasada", guess.title)
            return "nada"
        except IntegrationError as exc:
            raise _FalloTmdb(exc) from exc
    if guess is None:
        if not _anotar(conn, fila["id"], {"ia": {"estado": "sin_respuesta", "ruta": relativa}}, raw, relativa):
            return "nada"  # a scan changed the file it was asked about while the model answered: asked again later
        return "sin_respuesta"
    ia = {"estado": "sugerida" if sugerida else "sin_ficha", "titulo": guess.title, "anio": guess.year,
          "confianza": guess.confidence, "ruta": relativa}
    campos: dict = {"ia": ia}
    if sugerida:
        # Apart from the name-based «sugerencia»: older versions don't read it, so they can't confirm it in bulk.
        campos["sugerencia_ia"] = {**sugerida, "origen": "ia", "confianza": guess.confidence}
    if not _anotar(conn, fila["id"], campos, raw, relativa):
        return "nada"
    logger.info("IA: «%s» parece «%s» (%s); %s", fila["title"], guess.title, guess.year or "?",
                "TMDb lo tiene, queda como sugerencia" if sugerida else "TMDb no tiene nada así")
    return ia["estado"]


def _pasada_ia(conn, fin: float, reloj, dormir,
               pausa: float) -> tuple[int, Optional[str], Optional[tuple[str, Optional[str]]]]:
    """The AI part of a pass: up to IA_POR_PASADA titles while time lasts. (suggestions made, why the provider
    failed or None, (parada, error) when it stopped for something else: "sincronizacion" when a library sync
    started, "tmdb" when TMDb failed). Stops at the first failure or when a sync starts: the rest wait for the next
    pass, and what was saved is counted. The settings are read again before each title: turning the assistant off,
    or changing its server or key, applies from the next question on."""
    from ..ai_assistant import provider as proveedor_actual
    filas = [dict(f) for f in conn.execute(
        f"SELECT li.id, li.item_type, li.title, li.path, i.url {_SQL_PARA_IA} ORDER BY li.id LIMIT ?",
        (TIPO, _ai_folders(conn), IA_POR_PASADA)).fetchall()]
    sugeridas = 0
    for fila in filas:
        queda = fin - reloj()
        if queda < IA_PLAZO_MINIMO:  # not enough left for a model call and TMDb: the next pass goes on
            break
        proveedor = proveedor_actual(conn)
        if proveedor is None:
            break
        try:
            if _sugerir_con_ia(conn, fila, proveedor, queda, reloj) == "sugerida":
                sugeridas += 1
        except FolderNotAllowed:
            continue  # Leave it pending until this folder is authorized again.
        except SyncAlreadyRunning:
            return sugeridas, None, ("sincronizacion", i18n.t("ha empezado una sincronización de biblioteca"))
        except _FalloTmdb as fallo:
            error = texto_de_error(fallo.causa)
            logger.warning("Las sugerencias de IA paran en «%s»: TMDb ha fallado: %s", fila["title"], error)
            return sugeridas, None, ("tmdb", error)
        except IntegrationError as exc:
            error = texto_de_error(exc, proveedor.api_key)
            logger.warning("Las sugerencias de IA paran en «%s»: %s", fila["title"], error)
            return sugeridas, error, None
        dormir(pausa)
    return sugeridas, None, None


def _del_titulo(exc: IntegrationError) -> bool:
    """A TMDb answer about this title (not found, or a request it refuses for it), not TMDb or the key failing: the
    title is passed over and the pass goes on with the others."""
    return exc.status is not None and 400 <= exc.status < 500 and exc.status not in (401, 403, 408, 429)


def _tmdb_de_ids(kind: str, ids: dict, conn):
    """The TMDb ids those ids point to, one at a time and lazily, in their order (a name's before a .nfo's): a TMDb id
    as it is, an IMDb or a TVDB one through /find. The next is tried only if the one before didn't work out: a stale
    TMDb id doesn't hide a good IMDb one."""
    for fuente, valor in ids.items():
        if fuente == "tmdb":
            yield valor
            continue
        if fuente not in ("imdb", "tvdb"):
            continue
        try:
            encontrado = tmdb.find(valor, f"{fuente}_id", conn=conn)
        except IntegrationError as exc:
            if _del_titulo(exc):
                continue
            raise
        resultados = encontrado.get("movie_results" if kind == "movie" else "tv_results") or []
        if resultados and isinstance(resultados[0], dict) and resultados[0].get("id"):
            yield str(resultados[0]["id"])


def _identificar_pendiente(conn, fila: dict) -> str:
    """One title of the pass: by its ids if it has them («identificada»), else a TMDb search that leaves its proposal
    for the user («propuesta»). Lets a network IntegrationError and SyncAlreadyRunning through: the pass stops there."""
    actual = conn.execute("SELECT tmdb_id, raw_json FROM library_items WHERE id = ?", (fila["id"],)).fetchone()
    if actual is None or actual["tmdb_id"]:
        # Gone with a scan, or identified meanwhile (with its copy in another resolution, or by the user).
        return "nada"
    raw = _raw(dict(actual))
    kind = _kind(fila)
    ids = raw.get("ids") or {}
    if ids and not raw.get("ids_fallidos"):
        for tmdb_id in _tmdb_de_ids(kind, ids, conn):
            try:
                identificar(conn, fila["id"], tmdb_id, kind, recalcular=False, origen="id", ids_usados=ids)
                return "identificada"
            except LookupError:
                return "nada"
            except IntegrationError as exc:
                if not _del_titulo(exc):
                    raise
        logger.warning("TMDb no tiene «%s» con los ids de su nombre o .nfo (%s): se busca por el título",
                       fila["title"], ", ".join(f"{k} {v}" for k, v in sorted(ids.items())))
        if not _anotar(conn, fila["id"], {"ids_fallidos": True}, raw):
            return "nada"
        raw = {**raw, "ids_fallidos": True}
    guessit = raw.get("guessit") or {}
    titulo = guessit.get("titulo") or fila["title"]
    anio = guessit.get("anio")
    try:
        candidatos_ = _buscar(kind, titulo, anio, conn)
    except IntegrationError as exc:
        if not _del_titulo(exc):
            raise
        logger.warning("TMDb no acepta la búsqueda de «%s»: %s", titulo, texto_de_error(exc))
        candidatos_ = []   # nothing to propose: it waits for the user, and doesn't stop the others
    if not _anotar(conn, fila["id"], {"candidatos": candidatos_,
                                      "sugerencia": _sugerencia(kind, titulo, anio, candidatos_)}, raw):
        return "nada"
    return "propuesta"


def identificar_pendientes(conn, *, segundos: float | None = None, pausa: float | None = None,
                           reloj=time.monotonic, dormir=time.sleep, instance_id: int | None = None) -> dict:
    """One pass over the manual-folder titles still to identify, for at most `segundos`: each one by the ids in its
    name or .nfo (one TMDb call, two for an IMDb/TVDB id), or else searched by name, its proposal left for the user.
    The next pass goes on where this one stopped: what is done is stored in each row. `instance_id`: only that folder's
    (an intake folder's check, which mustn't run the pass for folders that didn't ask for it), without the AI part.

    {"estado": "sin_clave" | "en_marcha" | "nada" | "hecha", "identificadas", "propuestas", "quedan",
    "error": None or why it stopped early, "parada": None, "sincronizacion" (a library sync started: go on right
    after it) or "tmdb" (TMDb failed: wait for the usual interval), "sugeridas_ia", "quedan_ia", "error_ia"}.

    With the AI assistant on, the time left in the pass asks it about titles the TMDb search left without a
    proposal (_pasada_ia): its guess, once TMDb has it, is an AI suggestion the user confirms."""
    from ..ai_assistant import provider as proveedor_ia
    from ..tmdb_titles import tmdb_configured
    vacio = {"identificadas": 0, "propuestas": 0, "quedan": 0, "error": None, "parada": None, "sugeridas_ia": 0,
             "quedan_ia": 0, "error_ia": None}
    if not tmdb_configured(conn):
        return {**vacio, "estado": "sin_clave", "quedan": contar_pendientes(conn, instance_id)}
    if not _PASADA.acquire(blocking=False):
        return {**vacio, "estado": "en_marcha"}
    try:
        if get_state(conn, _RECALCULO_PENDIENTE):
            # A pass that identified titles stopped before refreshing what depends on them (the app was stopped).
            recompute_after_sync(conn)
            delete_state(conn, _RECALCULO_PENDIENTE)
            conn.commit()
        solo = " AND instance_id = ?" if instance_id is not None else ""
        filas = [dict(f) for f in conn.execute(
            f"SELECT id, item_type, title, raw_json {_SQL_PENDIENTES}{solo} ORDER BY id",
            (TIPO,) + ((int(instance_id),) if instance_id is not None else ())).fetchall()]
        # The AI pass covers every folder: an intake folder's own pass leaves it to the scheduled task.
        ia = proveedor_ia(conn) if instance_id is None else None
        if not filas and not (ia and contar_para_ia(conn)):
            return {**vacio, "estado": "nada"}
        if filas:
            logger.info("Identificando en TMDb %d películas o series de carpetas manuales", len(filas))
        hechas = {"identificada": 0, "propuesta": 0, "nada": 0}
        error = parada = error_ia = None
        sugeridas_ia = 0
        fin = reloj() + (SEGUNDOS_POR_PASADA if segundos is None else segundos)
        pausa = PAUSA_ENTRE_TITULOS if pausa is None else pausa
        try:
            for fila in filas:
                if reloj() >= fin:
                    break
                try:
                    hecha = _identificar_pendiente(conn, fila)
                    if hecha == "identificada" and not hechas["identificada"]:
                        set_state(conn, _RECALCULO_PENDIENTE, "1")
                        conn.commit()
                    hechas[hecha] += 1
                except SyncAlreadyRunning:
                    error, parada = i18n.t("ha empezado una sincronización de biblioteca"), "sincronizacion"
                    break
                except IntegrationError as exc:
                    error, parada = texto_de_error(exc), "tmdb"
                    logger.warning("La identificación de carpetas manuales para: TMDb ha fallado con «%s»: %s",
                                   fila["title"], error)
                    break
                dormir(pausa)
            if ia and parada is None and reloj() < fin:
                sugeridas_ia, error_ia, otra_parada = _pasada_ia(conn, fin, reloj, dormir, pausa)
                if otra_parada:
                    parada, error = otra_parada
        finally:
            if hechas["identificada"]:
                recompute_after_sync(conn)
                delete_state(conn, _RECALCULO_PENDIENTE)
                conn.commit()
            if hechas["identificada"] or hechas["propuesta"] or sugeridas_ia:
                from ..events import EVENT_SYNC_FINISHED, publish
                publish(EVENT_SYNC_FINISHED, {"que": "biblioteca"})
        quedan = contar_pendientes(conn, instance_id)
        logger.info("Identificación de carpetas manuales: %d por sus ids, %d con propuesta; quedan %d",
                    hechas["identificada"], hechas["propuesta"], quedan)
        quedan_ia = contar_para_ia(conn) if ia else 0
        if ia:
            logger.info("Sugerencias de IA: %d; quedan %d por preguntar", sugeridas_ia, quedan_ia)
        return {"estado": "hecha", "identificadas": hechas["identificada"], "propuestas": hechas["propuesta"],
                "quedan": quedan, "error": error, "parada": parada, "sugeridas_ia": sugeridas_ia,
                "quedan_ia": quedan_ia, "error_ia": error_ia}
    finally:
        _PASADA.release()


def error_de_varios_capitulos(fila: dict) -> Optional[str]:
    """Un capítulo de carpeta con varios en el fichero (S01E01-E02): la nomenclatura solo nombra `episode_number`, y el
    nombre se quedaría con el primero."""
    if fila.get("instance_type") != TIPO or fila.get("item_type") != MediaKind.EPISODE.value:
        return None
    if len(_raw(fila).get("episodios") or []) < 2:
        return None
    return i18n.t("«{title}» lleva varios capítulos en un fichero y el nombre solo tendría el primero: todavía no se "
                  "puede subir.", title=fila.get("title"))


def missing_episodes(season: dict, series: dict | None, episodes: list[dict]) -> tuple[int, int, list[int]] | None:
    """(present, expected by TMDb, missing) for a manual-folder season whose series is identified and has no
    several-episodes file; None when none is missing or it is not known."""
    if season.get("instance_type") != TIPO or not (series or {}).get("tmdb_id"):
        return None
    if any(error_de_varios_capitulos(row) for row in episodes):
        return None
    expected = ((_raw(series).get("temporadas") or {}).get(str(season.get("season_number"))) or {}).get("capitulos")
    present = {e for row in episodes for e in (_raw(row).get("episodios") or [row.get("episode_number")]) if e}
    planned = set(range(1, (expected or 0) + 1))
    if planned <= present:
        return None
    return len(planned & present), expected, sorted(planned - present)


def errores_de_temporada(season: dict, series: dict | None, episodios: list[dict]) -> list[str]:
    """Lo que impide el pack de una temporada de carpeta: la serie sin identificar, o que falte alguno de los capítulos
    que dice TMDb (en una carpeta solo hay filas de lo que hay en el disco, así que nada más lo detecta)."""
    if season.get("instance_type") != TIPO:
        return []
    if not (series or {}).get("tmdb_id"):
        return [i18n.t("Identifica la serie en TMDb antes de subir la temporada (viene de una carpeta manual).")]
    varios = [e for e in (error_de_varios_capitulos(fila) for fila in episodios) if e]
    if varios:
        return varios[:1]
    missing = missing_episodes(season, series, episodios)
    if missing is None:
        return []
    present, expected, absent = missing
    return [i18n.t("Temporada incompleta: hay {n} de {total} capítulos según TMDb (faltan {missing}).",
                   n=present, total=expected, missing=", ".join(str(e) for e in absent[:20]))]


def contar_por_identificar(conn, instance_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM library_items WHERE instance_id = ? AND tmdb_id IS NULL AND item_type IN ('movie', 'series')",
        (instance_id,),
    ).fetchone()[0]


def por_identificar(fila: dict) -> bool:
    return fila.get("instance_type") == TIPO and not fila.get("tmdb_id")


def sugerencias(conn, ids: list[int]) -> dict[int, dict]:
    """{id: sugerencia} de esas filas (la lista de la biblioteca no lee raw_json)."""
    if not ids:
        return {}
    filas = conn.execute(
        "SELECT id, item_type, instance_type, tmdb_id, raw_json FROM library_items WHERE id IN "
        "(SELECT value FROM json_each(?))", (json.dumps(ids),),
    ).fetchall()
    return {f["id"]: s for f in filas if (s := sugerencia_de(dict(f)))}


def sugerencia_de(fila: dict) -> Optional[dict]:
    """The name-based suggestion, or else the AI's (its «origen» is "ia")."""
    if not por_identificar(fila) or fila.get("item_type") not in (MediaKind.MOVIE.value, MediaKind.SERIES.value):
        return None
    raw = _raw(fila)
    return raw.get("sugerencia") or raw.get("sugerencia_ia") or None
