"""La salud del seeding de cada subida completada, leída de qBittorrent. Solo lectura.

CÓMO SE CASA UNA SUBIDA CON SU TORRENT. La aplicación no guarda el info-hash: Uploadrr no lo imprime, y sacarlo
pediría una columna nueva y leer el .torrent (que vive en su `tmp`, que se limpia). Lo que sí sabe es la ruta que le
entregó (`upload_jobs.prepared_path`, dentro de `UPLOADRR_UPLOADS_DIR`), y Uploadrr se la pasa a qBittorrent como
ruta de guardado, así que el torrent acaba con `content_path` igual a esa ruta. En orden de fiabilidad:

1. `content_path` == ruta de la subida.
2. `save_path` + `name` == ruta de la subida (qBittorrent sin `content_path`, o con otro `content_layout`).
3. El nombre == el último trozo de la ruta, y solo si el torrent es de las subidas: lleva la etiqueta de Ajustes o,
   sin etiqueta, su `save_path` cuelga de la carpeta de subidas. Un torrent bajado con el mismo nombre de release
   desde otro sitio no cuenta.

Con varios trackers el mismo fichero lo siembran varios torrents (eMuwarez, N.O.B.S, Milnueve: misma ruta, otro
info-hash). Cada subida se queda con el de su tracker (`upload_jobs.tracker`): el que anuncia a su dominio o lleva su
URL en el comentario que le pone Uploadrr («Torrent descargado de …» + la URL del torrent), y entre esos el que
lleva la URL de esa subida (`result_url`). Un torrent que se sabe de otro tracker no cuenta; uno del que qBittorrent
no dice nada (sin anuncio que funcione ni comentario) sí, como antes.

En cada paso, si hay varios candidatos se estrecha por la etiqueta (la de Ajustes) y, si siguen siendo varios, el
casamiento es ambiguo: NO se adivina ni se baja al paso siguiente, la subida queda en «No se encuentra».

«FALTAN FICHEROS»: el estado `missingFiles` de qBittorrent, o `error` con el progreso por debajo del 100 %.

Una sola consulta en bloque a qBittorrent (`/torrents/info` de todos), con una caché corta en memoria: la lista de
Subidas y el detalle piden lo mismo a la vez. Un fallo también se recuerda unos segundos, para que un qBittorrent
caído no haga esperar cada petición. Ni la URL ni las credenciales salen de aquí, ni en la respuesta ni en el registro.
"""
from __future__ import annotations

import logging
import math
import os
import posixpath
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

from .. import i18n
from ..i18n import N_
from ..integrations import http_cliente
from ..integrations.base import ERROR_URL_CON_PARAMETROS
from ..integrations.qbittorrent import ErrorQbit, qbit_listar_torrents
from .ajustes_registro import error_de_url_publica
from . import upload_folder
from .settings import get_setting_canonical
from .trackers import POR_DEFECTO, TRACKERS

logger = logging.getLogger(__name__)

TTL_CACHE = 60.0            # segundos que vale una lista bien leída
TTL_FALLO = 15.0            # y uno fallido
_TIMEOUT = 5                # por intento
_INTENTOS = 2               # un reintento si no hay conexión (no si las credenciales fallan)
_PLAZO_TOTAL = 20.0         # reloj de toda la consulta, DNS incluido

# estado de qBittorrent -> (clave estable, etiqueta). `error` y `missingFiles` se miran aparte.
_ESTADOS: dict[str, tuple[str, str]] = {
    "uploading": ("sembrando", N_("Sembrando")),
    "stalledUP": ("sembrando", N_("Sembrando")),
    "forcedUP": ("sembrando", N_("Sembrando")),
    "queuedUP": ("en_cola", N_("En cola")),
    "pausedUP": ("pausado", N_("Pausado")),
    "stoppedUP": ("pausado", N_("Pausado")),
    "pausedDL": ("pausado", N_("Pausado")),
    "stoppedDL": ("pausado", N_("Pausado")),
    "checkingUP": ("comprobando", N_("Comprobando")),
    "checkingDL": ("comprobando", N_("Comprobando")),
    "checkingResumeData": ("comprobando", N_("Comprobando")),
    "moving": ("moviendo", N_("Moviendo")),
    "allocating": ("incompleto", N_("Incompleto")),
    "downloading": ("incompleto", N_("Incompleto")),
    "forcedDL": ("incompleto", N_("Incompleto")),
    "stalledDL": ("incompleto", N_("Incompleto")),
    "queuedDL": ("incompleto", N_("Incompleto")),
    "metaDL": ("incompleto", N_("Incompleto")),
    "forcedMetaDL": ("incompleto", N_("Incompleto")),
}
ETIQUETAS = {
    "error": N_("Error"), "faltan_ficheros": N_("Faltan ficheros"), "no_encontrado": N_("No se encuentra"),
    "desconocido": N_("Desconocido"),
}

# Translated when sent (i18n.t).
MENSAJE_SIN_CONFIGURAR = N_("qBittorrent no está configurado")
MENSAJE_SIN_RESPUESTA = N_("No se pudo conectar con qBittorrent")

_candado = threading.Lock()
# (huella de la configuración, cuándo, lista | None si falló, mensaje del fallo)
_cache: Optional[tuple[tuple[str, str, str], float, Optional[list[dict[str, Any]]], str]] = None


def olvidar_cache() -> None:
    global _cache
    with _candado:
        _cache = None


def _norm(ruta: Any) -> str:
    return str(ruta or "").replace("\\", "/").rstrip("/")


def _etiquetas(t: dict[str, Any]) -> set[str]:
    return {e.strip() for e in str(t.get("tags") or "").split(",") if e.strip()}


def _numero(valor: Any, por_defecto: Optional[float] = None) -> Optional[float]:
    if not isinstance(valor, (int, float)) or isinstance(valor, bool):
        return por_defecto
    numero = float(valor)
    return numero if math.isfinite(numero) else por_defecto  # inf y nan no caben en el JSON de la respuesta


_URL_RE = re.compile(r"https?://\S+", re.I)


def _host(url: Any) -> str:
    try:
        host = (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _urls_del_comentario(t: dict[str, Any]) -> list[str]:
    return [u.rstrip("/") for u in _URL_RE.findall(str(t.get("comment") or ""))]


def _hosts_de(t: dict[str, Any]) -> list[str]:
    """Los dominios que dicen de qué tracker es un torrent: el de su anuncio (`tracker`, el que funciona; sin la clave
    de paso, que no se guarda) y los de las URL de su comentario."""
    hosts = {_host(t.get("tracker"))} | {_host(u) for u in _urls_del_comentario(t)}
    return sorted(h for h in hosts if h)


def _es_de(hosts: list[str], dominios: set[str]) -> bool:
    return any(h == d or h.endswith("." + d) for h in hosts for d in dominios)


def _dominios(tracker_id: str, result_url: Optional[str] = None) -> set[str]:
    tracker = TRACKERS.get(tracker_id)
    # The ones it had before (`site.old_domains`) are still in the comments of its old torrents.
    dominios = {_host(tracker.url), *tracker.old_domains} if tracker else set()
    if result_url:
        dominios.add(_host(result_url))  # el origen que usó de verdad, aunque se haya cambiado en sus ajustes
    return {d for d in dominios if d}


def _resumir(t: dict[str, Any]) -> dict[str, Any]:
    """Lo único que se guarda de cada torrent de qBittorrent."""
    return {
        "hosts": _hosts_de(t), "urls": _urls_del_comentario(t),
        "hash": str(t.get("hash") or ""), "name": str(t.get("name") or ""),
        "save_path": _norm(t.get("save_path")), "content_path": _norm(t.get("content_path")),
        "state": str(t.get("state") or ""), "tags": str(t.get("tags") or ""),
        "progress": _numero(t.get("progress"), 0.0), "ratio": _numero(t.get("ratio"), 0.0),
        "uploaded": int(_numero(t.get("uploaded"), 0) or 0),
        "num_complete": _numero(t.get("num_complete")), "num_incomplete": _numero(t.get("num_incomplete")),
        # Every file of the torrent, selected or not (`size` is only the selected ones): what a tracker reports.
        # The whole torrent's size; `size` is only the files selected for download, so it is not a fallback.
        "total_size": int(_numero(t.get("total_size"), 0) or 0),
    }


def _configuracion(conn: sqlite3.Connection) -> tuple[str, str, str, str]:
    """(url, usuario, contraseña, etiqueta). Con el proxy de qui se consulta ese, sin credenciales (como la subida)."""
    qui = (get_setting_canonical(conn, "qbit.qui_proxy_url") or "").strip()
    etiqueta = (get_setting_canonical(conn, "qbit.tag") or "").strip()
    if qui:
        return qui, "", "", etiqueta
    return ((get_setting_canonical(conn, "qbit.url") or "").strip(),
            get_setting_canonical(conn, "qbit.username") or "", get_setting_canonical(conn, "qbit.password") or "",
            etiqueta)


def _public_error(error: ErrorQbit) -> str:
    """Keep the known public explanations in the shared cache, never exception text."""
    if error.credenciales:
        return i18n.t("Usuario o contraseña de qBittorrent incorrectos")
    for message in (i18n.t("La URL de qBittorrent no es válida"), i18n.t(ERROR_URL_CON_PARAMETROS),
                    i18n.t(MENSAJE_SIN_CONFIGURAR), i18n.t("qBittorrent no devolvió la lista de torrents")):
        if str(error) == message:
            return message
    return i18n.t(MENSAJE_SIN_RESPUESTA)


def _consultar(url: str, usuario: str, clave: str) -> list[dict[str, Any]]:
    """La lista de qBittorrent con un reintento si no hay conexión y un reloj para toda la consulta."""
    def _una_vez() -> list[dict[str, Any]]:
        ultimo: Optional[ErrorQbit] = None
        for _ in range(_INTENTOS):
            try:
                return [_resumir(t) for t in qbit_listar_torrents(url, None, usuario, clave, timeout=_TIMEOUT)]
            except ErrorQbit as exc:
                if exc.credenciales:
                    raise
                ultimo = exc
        raise ultimo or ErrorQbit(i18n.t(MENSAJE_SIN_RESPUESTA))

    try:
        return http_cliente.con_plazo(_una_vez, _PLAZO_TOTAL)
    except http_cliente.PlazoAgotado:
        raise ErrorQbit(i18n.t(MENSAJE_SIN_RESPUESTA)) from None


def _torrents(url: str, usuario: str, clave: str, *, refrescar: bool) -> tuple[Optional[list[dict[str, Any]]], str, float]:
    """(torrents | None, motivo del fallo, cuándo se leyó), de la caché si sigue vigente."""
    global _cache
    huella = (url, usuario, clave)
    with _candado:  # uno solo consulta; el que espera detrás encuentra la caché
        ahora = time.time()
        if _cache and _cache[0] == huella and not refrescar:
            ttl = TTL_CACHE if _cache[2] is not None else TTL_FALLO
            if ahora - _cache[1] < ttl:
                return _cache[2], _cache[3], _cache[1]
        try:
            lista, motivo = _consultar(url, usuario, clave), ""
        except ErrorQbit as exc:
            lista, motivo = None, _public_error(exc)
            # Ni la excepción ni la URL: solo que falló. Once per outage: it is read every hour, also with the PC off.
            repeated = _cache is not None and _cache[0] == huella and _cache[2] is None and _cache[3] == motivo
            logger.log(logging.DEBUG if repeated else logging.WARNING,
                       "Seeding: no se pudo leer qBittorrent (%s)", motivo)
        _cache = (huella, time.time(), lista, motivo)
        return lista, motivo, _cache[1]


def torrent_list(conn: sqlite3.Connection) -> tuple[Optional[list[dict[str, Any]]], Optional[str]]:
    """(qBittorrent's torrents, already summarised, or None; why not). From the short cache: for a read-only report."""
    url, usuario, clave, _etiqueta = _configuracion(conn)
    if not url:
        return None, i18n.t(MENSAJE_SIN_CONFIGURAR)
    torrents, motivo, _leido = _torrents(url, usuario, clave, refrescar=False)
    return torrents, None if torrents is not None else (motivo or i18n.t(MENSAJE_SIN_RESPUESTA))


def is_whole(t: dict[str, Any]) -> bool:
    """Whether qBittorrent has the whole torrent and can seed it (100 %, no error, not checking)."""
    return (t.get("progress") or 0) >= 1 and estado_de(t)[0] in ("sembrando", "en_cola", "pausado")


def estado_de(t: dict[str, Any]) -> tuple[str, str]:
    """(clave, etiqueta) del estado de un torrent ya resumido."""
    estado, progreso = t.get("state", ""), t.get("progress") or 0.0
    if estado == "missingFiles" or (estado == "error" and progreso < 1):
        return "faltan_ficheros", ETIQUETAS["faltan_ficheros"]
    if estado == "error":
        return "error", ETIQUETAS["error"]
    if estado in _ESTADOS:
        clave, etiqueta = _ESTADOS[estado]
        # Un torrent que debía estar entero y no lo está: parado o en cola sin todos los datos.
        if clave in ("pausado", "en_cola") and progreso < 1:
            return "incompleto", N_("Incompleto")
        return clave, etiqueta
    return "desconocido", ETIQUETAS["desconocido"]


def _del_tracker(candidatos: list[dict[str, Any]], tracker_id: str, result_url: Optional[str]) -> list[dict[str, Any]]:
    """Los candidatos que pueden ser del torrent de esa subida: fuera los que se sabe que son de otro tracker y, si
    quedan varios, los que se sabe que son del suyo (y de ellos, el que lleva su URL en el comentario)."""
    mios = _dominios(tracker_id, result_url)
    otros = set().union(*(_dominios(t) for t in TRACKERS if t != tracker_id)) - mios
    suyos = [t for t in candidatos if _es_de(t["hosts"], mios)]
    candidatos = [t for t in candidatos if t in suyos or not _es_de(t["hosts"], otros)]
    if len(candidatos) > 1 and suyos:
        candidatos = suyos
    if len(candidatos) > 1 and result_url:
        candidatos = [t for t in candidatos if result_url.rstrip("/") in t["urls"]] or candidatos
    return candidatos


def of_tracker(candidates: list[dict[str, Any]], tracker_id: str) -> list[dict[str, Any]]:
    """`candidates` that may be `tracker_id`'s torrent (_del_tracker): without those known to be another tracker's
    and, when several are left, only those known to be its own."""
    return _del_tracker(candidates, tracker_id, None)


_TORRENT_URL = re.compile(r"/torrents/(\d+)(?:[/?#]|$)")


def torrent_ids_in_comment(t: dict[str, Any], tracker_id: str) -> set[int]:
    """The ids of the `tracker_id` torrent pages (…/torrents/<id>) in a summarised torrent's comment: a .torrent
    downloaded from a UNIT3D tracker, or made by Uploadrr, carries its own."""
    mios = _dominios(tracker_id)
    return {int(m[1]) for u in t["urls"] if _es_de([_host(u)], mios) and (m := _TORRENT_URL.search(u))}


def announces_to(t: dict[str, Any], tracker_id: str) -> bool:
    """Whether a summarised torrent is known to be `tracker_id`'s (its announce or its comment's URLs)."""
    return _es_de(t["hosts"], _dominios(tracker_id))


def _unico(candidatos: list[dict[str, Any]], etiqueta: str) -> Optional[dict[str, Any]]:
    """El torrent si solo hay uno (estrechando por la etiqueta si hace falta); None si no hay o es ambiguo."""
    if len(candidatos) > 1 and etiqueta:
        candidatos = [t for t in candidatos if etiqueta in _etiquetas(t)]
    return candidatos[0] if len(candidatos) == 1 else None


def _indices(torrents: list[dict[str, Any]]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    por_contenido: dict[str, list[dict[str, Any]]] = {}
    por_guardado: dict[str, list[dict[str, Any]]] = {}
    por_nombre: dict[str, list[dict[str, Any]]] = {}
    for t in torrents:
        if t["content_path"]:
            por_contenido.setdefault(t["content_path"], []).append(t)
        if t["save_path"] and t["name"]:
            por_guardado.setdefault(f"{t['save_path']}/{t['name']}", []).append(t)
        if t["name"]:
            por_nombre.setdefault(t["name"], []).append(t)
    return {"contenido": por_contenido, "guardado": por_guardado, "nombre": por_nombre}


def _como_contenido(ruta: str, por_contenido: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The torrents with `ruta` as content. A file linked into the uploads folder with a symlink is seeded from the
    library (Uploadrr resolves the link and gives qBittorrent the library folder): then its target's path counts."""
    candidatos = por_contenido.get(_norm(ruta), [])
    if not candidatos and os.path.islink(ruta):
        candidatos = por_contenido.get(_norm(os.path.realpath(ruta)), [])
    return candidatos


def casar(ruta: Optional[str], indices: dict[str, dict[str, list[dict[str, Any]]]], etiqueta: str,
          raiz: str | Iterable[str] | None = None, *, tracker: str = POR_DEFECTO,
          result_url: Optional[str] = None) -> tuple[Optional[dict[str, Any]], str]:
    """(torrent, cómo se casó: 'ruta' | 'nombre' | ''). Sin torrent si no hay ninguno o el casamiento es ambiguo.
    `tracker` y `result_url` son los de la subida: escogen su torrent entre los de otros trackers (ver arriba).
    `raiz`: la carpeta de subidas, o varias; sin ella, todas (upload_folder.uploads_roots)."""
    ruta = _norm(ruta)
    if not ruta:
        return None, ""
    for indice in (indices["contenido"], indices["guardado"]):
        candidatos = _del_tracker(indice.get(ruta) or [], tracker, result_url)
        if candidatos:
            elegido = _unico(candidatos, etiqueta)
            return elegido, "ruta" if elegido else ""
    raices = [_norm(r) for r in ([raiz] if isinstance(raiz, str) else raiz or upload_folder.uploads_roots())]
    raices = [r for r in raices if r]

    def en_subidas(save_path: str) -> bool:
        return any(save_path == r or save_path.startswith(r + "/") for r in raices)

    # Primero lo que es de eMuwarr (etiqueta o carpeta de subidas) y después el tracker: al revés, una descarga del
    # mismo nombre con el anuncio de ese tracker se quedaba sola y luego caía por no tener la etiqueta.
    propios = _del_tracker([
        t for t in indices["nombre"].get(posixpath.basename(ruta), [])
        if (etiqueta in _etiquetas(t) if etiqueta else en_subidas(t["save_path"]))
    ], tracker, result_url)
    elegido = _unico(propios, etiqueta)
    return elegido, "nombre" if elegido else ""


def _entrada(job_id: int, t: Optional[dict[str, Any]], como: str) -> dict[str, Any]:
    if t is None:
        return {"job_id": job_id, "estado": "no_encontrado", "etiqueta": i18n.t(ETIQUETAS["no_encontrado"])}
    clave, etiqueta = estado_de(t)
    etiqueta = i18n.t(etiqueta)
    peers = t["num_incomplete"]
    seeds = t["num_complete"]
    return {
        "job_id": job_id, "estado": clave, "etiqueta": etiqueta,
        "ratio": round(t["ratio"], 2), "subido": t["uploaded"], "progreso": round(t["progress"], 4),
        # El enjambre entero (num_complete / num_incomplete); -1 es que qBittorrent no lo sabe.
        "seeds": int(seeds) if seeds is not None and seeds >= 0 else None,
        "peers": int(peers) if peers is not None and peers >= 0 else None,
        "hash": t["hash"], "casamiento": como,
    }


def url_publica(conn: sqlite3.Connection) -> Optional[str]:
    """La URL con la que el usuario abre la WebUI de qBittorrent (ajuste opcional), o None. Se vuelve a comprobar
    al leerla: una copia de configuración restaurada no pasó por la validación del PUT, y una URL con credenciales
    no sale nunca."""
    url = (get_setting_canonical(conn, "qbit.public_url") or "").strip()
    return url if url and error_de_url_publica(url) is None else None


def salud_del_seeding(conn: sqlite3.Connection, *, refrescar: bool = False) -> dict[str, Any]:
    """Para cada subida con torrent subido, su estado en qBittorrent.

    Devuelve {configurado, disponible, mensaje, actualizado, items, url_publica}. Sin qBittorrent configurado o
    sin respuesta,
    `items` va vacío y `disponible` es False: quien lo pide enseña «Sin datos de qBittorrent» y sigue."""
    url, usuario, clave, etiqueta = _configuracion(conn)
    publica = url_publica(conn)
    if not url:
        return {"configurado": False, "disponible": False, "mensaje": i18n.t(MENSAJE_SIN_CONFIGURAR),
                "actualizado": None, "items": [], "url_publica": publica}
    torrents, motivo, leido = _torrents(url, usuario, clave, refrescar=refrescar)
    actualizado = datetime.fromtimestamp(leido, tz=timezone.utc).isoformat(timespec="seconds")
    if torrents is None:
        return {"configurado": True, "disponible": False, "mensaje": motivo or i18n.t(MENSAJE_SIN_RESPUESTA),
                "actualizado": actualizado, "items": [], "url_publica": publica}
    indices = _indices(torrents)
    filas = conn.execute(
        "SELECT id, prepared_path, tracker, result_url FROM upload_jobs"
        " WHERE status = 'completed' OR torrent_subido = 1 ORDER BY id"
    ).fetchall()
    items = []
    for fila in filas:
        t, como = casar(fila["prepared_path"], indices, etiqueta, tracker=fila["tracker"] or POR_DEFECTO,
                        result_url=fila["result_url"])
        items.append(_entrada(fila["id"], t, como))
    return {"configurado": True, "disponible": True, "mensaje": None, "actualizado": actualizado,
            "items": items, "url_publica": publica}


def completo_en_qbit(conn: sqlite3.Connection, rutas: dict[str, str]) -> dict[str, Optional[str]]:
    """Para cada ruta de la carpeta de subidas (→ el nombre del tracker de su subida), None si qBittorrent tiene entero
    (100 %, sin error) un torrent con esa ruta como contenido (`content_path`, el casamiento por ruta de arriba; el
    nombre no basta); si no, por qué no.
    Lee qBittorrent en ese momento (sin la caché): «Subir también a…» se fía de esto para no comprobar los datos."""
    url, usuario, clave, _etiqueta = _configuracion(conn)
    unchecked = N_("{motivo}: no se puede comprobar que el torrent de {tracker} se siembra entero.")
    if not url:
        return {r: i18n.t(unchecked, motivo=i18n.t(MENSAJE_SIN_CONFIGURAR), tracker=t) for r, t in rutas.items()}
    torrents, motivo, _leido = _torrents(url, usuario, clave, refrescar=True)
    if torrents is None:
        return {r: i18n.t(unchecked, motivo=motivo or i18n.t(MENSAJE_SIN_RESPUESTA), tracker=t)
                for r, t in rutas.items()}
    por_contenido = _indices(torrents)["contenido"]
    salida: dict[str, Optional[str]] = {}
    for ruta in rutas:
        nombre = posixpath.basename(_norm(ruta))
        candidatos = _como_contenido(ruta, por_contenido)
        if not candidatos:
            salida[ruta] = i18n.t("qBittorrent no tiene ningún torrent con «{nombre}» de la carpeta de subidas como "
                                  "contenido.", nombre=nombre)
            continue
        enteros = [t for t in candidatos
                   if (t["progress"] or 0) >= 1 and estado_de(t)[0] in ("sembrando", "en_cola", "pausado")]
        if enteros:
            salida[ruta] = None
            continue
        t = candidatos[0]
        salida[ruta] = i18n.t("El torrent de «{nombre}» no está entero en qBittorrent ({estado}, {pct} %).",
                              nombre=nombre, estado=i18n.t(estado_de(t)[1]).lower(),
                              pct=int((t["progress"] or 0) * 100))
    return salida


_INFO_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def content_infohashes_by_path(conn: sqlite3.Connection, rutas: Iterable[str]) -> dict[str, list[str]]:
    """For each of `rutas`, the info-hashes of the torrents of any tracker qBittorrent has whole with it as content:
    each has its pieces, so Uploadrr can build a BASE.torrent from it (`--base-desde QBIT:<hash>`). Empty without
    qBittorrent or an answer; the short cache is fine (Uploadrr checks the files)."""
    rutas = [r for r in rutas if r]
    url, usuario, clave, _etiqueta = _configuracion(conn)
    if not url or not rutas:
        return {}
    torrents, _motivo, _leido = _torrents(url, usuario, clave, refrescar=False)
    if torrents is None:
        return {}
    contenido = _indices(torrents)["contenido"]
    return {r: [t["hash"].lower() for t in _como_contenido(r, contenido)
                if (t["progress"] or 0) >= 1 and estado_de(t)[0] in ("sembrando", "en_cola", "pausado")
                and _INFO_HASH.fullmatch(t["hash"].lower())] for r in rutas}
