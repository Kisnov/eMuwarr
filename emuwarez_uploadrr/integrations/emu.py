"""eMuwarez API connector.

eMuwarez runs on the UNIT3D platform (https://emu-warez.com). Every request goes out through `cliente`
(cliente_unit3d, the same client Uploadrr uses), which also puts the key in the request: `Authorization: Bearer`,
or `?api_token=` once if the tracker rejects that.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.parse
from typing import Any, Callable, Iterable, Optional

from . import cliente_unit3d, emu_limitador
from .base import IntegrationError, normalize_base_url, request_json
from .emu_limitador import EMU_ESPERA_429
from .limitador_compartido import segundos_retry_after
from .. import __version__, i18n
from ..constants import EMU_BASE_URL
from ..models import RequestItem
from ..services.trackers import TRACKERS, files_as_read

logger = logging.getLogger("emuwarez.emu")

def _tracker_file(tracker: str) -> bytes:
    """A tracker's file (by its Uploadrr name) as the app read it when it started (services/trackers.py): its id table
    comes from the same bytes as its row, whatever the file on disk says now. KeyError without one."""
    return files_as_read()[f"{tracker}.json"]


def _token(t: str) -> str:
    """Como los compara Uploadrr (src/trackers/unit3d_tabla.py)."""
    return t.upper().replace("-", "")


def _cargar_etiquetas(tracker: str, nombre: str = "eMuwarez") -> Optional[dict[str, Any]]:
    """id -> etiqueta por sección (las entradas sin `label` no se enseñan); en `subibles`, las categorías con token, y
    en `tokens_de_tipo`, los `-t` que tiene. None y un aviso si no se puede leer."""
    try:
        tabla = json.loads(_tracker_file(tracker))
        etiquetas = {s: {e["id"]: e["label"] for e in tabla[s] if "label" in e}
                     for s in ("categories", "types", "resolutions")}
        return {**etiquetas, "subibles": {e["id"]: e.get("label") for e in tabla["categories"] if e.get("tokens")},
                "tokens_de_tipo": {_token(t) for e in tabla["types"] for t in e.get("tokens", ())},
                # Series categories: every token is a tv one (a category that also takes films is not one).
                "series": {e["label"] for e in tabla["categories"]
                           if "label" in e and e.get("tokens") and all(t.lower().startswith("tv") for t in e["tokens"])},
                # Movie categories, the same way: every token a movie one.
                "peliculas": {e["label"] for e in tabla["categories"] if "label" in e and e.get("tokens")
                              and all(t.lower().startswith("movie") for t in e["tokens"])}}
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("No se puede leer la tabla de ids de %s (%s): las peticiones llevarán el id, no el nombre",
                       nombre, exc)
        return None


_ETIQUETAS = _cargar_etiquetas("EMU")
# El filtro de categorías de la API sale de EMU_CATEGORIAS.
EMU_CATEGORIAS = (_ETIQUETAS or {}).get("categories", {})
EMU_TIPOS = (_ETIQUETAS or {}).get("types", {})
EMU_RESOLUCIONES = (_ETIQUETAS or {}).get("resolutions", {})
# The other UNIT3D trackers' tables, by their Uploadrr name, read the first time they are needed.
_ETIQUETAS_OTROS: dict[str, Optional[dict[str, Any]]] = {}


def _etiquetas_de(tracker: str) -> Optional[dict[str, Any]]:
    if tracker == "EMU":
        return _ETIQUETAS
    if tracker not in _ETIQUETAS_OTROS:
        _ETIQUETAS_OTROS[tracker] = _cargar_etiquetas(tracker, tracker)
    return _ETIQUETAS_OTROS[tracker]


def tabla_de_peticiones(tracker: str) -> dict[str, Any]:
    """For a request on `tracker` (Uploadrr name): the category id of a movie and of a series (the first category whose
    tokens are `movie` / all `tv`), and the type and resolution labels its form offers. Empty without its table."""
    try:
        tabla = json.loads(_tracker_file(tracker))
        categorias = tabla["categories"]
        pelicula = next((e["id"] for e in categorias if "movie" in [t.lower() for t in e.get("tokens", ())]), None)
        serie = next((e["id"] for e in categorias
                      if e.get("tokens") and all(t.lower().startswith("tv") for t in e["tokens"])), None)
        return {"movie": pelicula, "tv": serie,
                "types": [e["label"] for e in tabla["types"] if e.get("label") and e.get("tokens")],
                "resolutions": [e["label"] for e in tabla["resolutions"] if e.get("label") and e.get("tokens")]}
    except (ValueError, KeyError, TypeError):
        return {"movie": None, "tv": None, "types": [], "resolutions": []}


def categorias_de_serie(trackers: Iterable[str]) -> frozenset[str]:
    """The labels of the series categories of these trackers (Uploadrr names), from their id tables."""
    return frozenset().union(*((_etiquetas_de(t) or {}).get("series", ()) for t in trackers))


def categorias_de_pelicula(trackers: Iterable[str]) -> frozenset[str]:
    """The labels of the movie-only categories of these trackers (Uploadrr names), from their id tables."""
    return frozenset().union(*((_etiquetas_de(t) or {}).get("peliculas", ()) for t in trackers))


def tiene_tipo(tracker: str, tipo: str) -> bool:
    """Si `tracker` tiene el tipo `tipo` (el `-t` de Uploadrr); sin su tabla no se sabe, y no se dice que no."""
    etiquetas = _etiquetas_de(tracker)
    return etiquetas is None or _token(tipo) in etiquetas["tokens_de_tipo"]


def _categorias_de_peticiones(tracker: str) -> list[int]:
    """Las categorías cuyas peticiones se leen: en eMuwarez las que tienen nombre; en otro, las de vídeo a las que se
    sube (las que tienen token: fuera libros, juegos o música)."""
    if tracker == "EMU":
        return list(EMU_CATEGORIAS)
    # Sin su tabla no se sabe cuáles son de vídeo: sin filtro llegarían también libros, juegos y música.
    if _etiquetas_de(tracker) is None:
        raise IntegrationError(
            i18n.t("No se puede leer la tabla de ids de {tracker}: no se leen sus peticiones", tracker=tracker))
    return list(_etiquetas_de(tracker)["subibles"])


def _etiqueta(etiquetas: Optional[dict], seccion: str, nombre: str, valor: Any) -> Optional[str]:
    """Sin tabla, «Categoría 4» en vez de nada."""
    n = _entero(valor)
    if n is None:
        return None
    return etiquetas[seccion].get(n) if etiquetas is not None else f"{nombre} {n}"


# ---------------------------------------------------------------------------
# UNIT3D-pattern functions
# ---------------------------------------------------------------------------

USER_AGENT = cliente_unit3d.user_agent(__version__)


# Keys a tracker rejected (a JSON 401 to the key in the header and in the URL), by (tracker, key), in memory only. Long walks
# (catalog, requests, «Tus subidas») don't try them again until the key changes, a later request with it works (the
# connection test, «Actualizar» on the profile) or the app restarts: an admin sees no stream of 401s from a revoked key.
_RECHAZADAS: set[tuple[str, str]] = set()  # never written anywhere: the key is already in this process
_RECHAZADAS_LOCK = threading.Lock()
MENSAJE_CLAVE_RECHAZADA = i18n.N_(
    "{nombre} rechazó la API key en la última llamada: no se vuelve a probar sola hasta que la cambies o pruebes "
    "la conexión en Configuración")


def _rechazo(api_key: Optional[str], tracker: str) -> tuple[str, str]:
    return tracker, (api_key or "").strip()


def clave_rechazada(api_key: Optional[str], tracker: str = "EMU") -> bool:
    """Whether the last answer of `tracker` to this key was a rejection of the key itself."""
    with _RECHAZADAS_LOCK:
        return _rechazo(api_key, tracker) in _RECHAZADAS


def _anotar_rechazo(api_key: Optional[str], tracker: str, rechazada: bool) -> None:
    with _RECHAZADAS_LOCK:
        (_RECHAZADAS.add if rechazada else _RECHAZADAS.discard)(_rechazo(api_key, tracker))


def _clave_en_la_url(url: str) -> bool:
    return any(k == cliente_unit3d.PARAMETRO_CLAVE for k, _ in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def _vigilar_rechazos(enviar, api_key: str, tracker: str):
    """`enviar`, noting whether the tracker rejects the key: only its last try (the key in the URL) counts."""
    def vigilado(metodo: str, url: str, cabeceras: dict[str, str], **opciones: Any) -> Any:
        try:
            resultado = enviar(metodo, url, cabeceras, **opciones)
        except Exception as exc:
            if (getattr(exc, "status", None) == 401 and getattr(exc, "tipo_respuesta", None) == cliente_unit3d.JSON
                    and _clave_en_la_url(url)):
                _anotar_rechazo(api_key, tracker, True)
            raise
        if _respuesta_de_la_api(resultado):  # not a maintenance or anti-bot page that came back as a 200
            _anotar_rechazo(api_key, tracker, False)
        return resultado
    return vigilado


def _respuesta_de_la_api(resultado: Any) -> bool:
    """Whether a successful send was the API answering: `request_json` only returns parsed JSON; the connection
    test's sender returns the raw response, which may be a 200 page that isn't the API."""
    contenido = getattr(resultado, "content", None)
    if contenido is None:
        return resultado != {}  # request_json turns an empty body into {}: the API never answers with nothing
    return cliente_unit3d.tipo_de_respuesta(getattr(resultado, "headers", None) or {}, contenido) == cliente_unit3d.JSON


def _turno(api_key: str, tracker: str, prioridad: str) -> None:
    if prioridad == "recorrido" and clave_rechazada(api_key, tracker):
        from ..services.trackers import nombre_de
        # Without a status: mensaje_de_rechazo would swap this for its generic «no acepta la API key».
        raise IntegrationError(i18n.t(MENSAJE_CLAVE_RECHAZADA, nombre=nombre_de(tracker)))
    emu_limitador.esperar_turno(api_key, interactiva=prioridad == "interactiva", tracker=tracker)


def cliente(api_key: str, base_url: str | None = None, enviar=None, *, tracker: str = "EMU") -> cliente_unit3d.Cliente:
    """El cliente de eMuwarez: cada petición espera su turno en el limitador compartido (emu_limitador) y un 429 pausa
    a todos. `enviar` (por defecto request_json, que devuelve el JSON y lanza IntegrationError) lo cambia la prueba de
    conexión, que quiere los errores de http_cliente. Otro UNIT3D va con su `base_url` y su `tracker` (NOBS, MNV).
    The `X-RateLimit-*` headers of every answer go to the limiter, so it counts what other apps spend too. A long walk
    with a key the tracker rejected fails before asking (`clave_rechazada`)."""
    if closed := next((tr for tr in TRACKERS.values() if tr.uploadrr == tracker and tr.closed), None):
        # Last barrier, whoever asks: the address may belong to someone else now, and the key would go to them.
        raise IntegrationError(i18n.t("{nombre} ha cerrado: ya no se lee ni se le sube nada. Lo que tenías allí se conserva.",
                                      nombre=closed.nombre))

    def cuota(cabeceras: Any) -> None:
        emu_limitador.sincronizar(api_key, cabeceras, tracker)

    def por_defecto(metodo: str, url: str, cabeceras: dict[str, str]) -> Any:
        # The api_token retry puts the key in the URL: a redirect must not carry it to plain http or another host.
        return request_json(metodo, url, headers=cabeceras, al_responder=cuota, solo_seguras=True)

    return cliente_unit3d.Cliente(
        cliente_unit3d.Tracker(normalize_base_url(base_url or EMU_BASE_URL), api_key, USER_AGENT),
        _vigilar_rechazos(enviar or por_defecto, api_key, tracker),
        turno=lambda prioridad: _turno(api_key, tracker, prioridad),
        apuntar_429=lambda retry_after: emu_limitador.penalizar(
            api_key, segundos_retry_after(retry_after, EMU_ESPERA_429), tracker),
        apuntar_cuota=cuota,
    )


def emu_test_connection(api_key: str, base_url: str | None = None, *, interactiva: bool = True,
                        tracker: str = "EMU") -> dict[str, Any]:
    """Test connectivity to eMuwarez (GET /api/torrents/filter?perPage=1).

    `interactiva=False` cuando es el primer paso de un recorrido largo: espera su turno en vez de fallar."""
    return _pedir(api_key, base_url, "/api/torrents/filter", {"perPage": "1"}, interactiva=interactiva, tracker=tracker)


def emu_get_requests(
    api_key: str,
    base_url: str | None = None,
    page: int = 1,
    per_page: int = 100,
    tracker: str = "EMU",
) -> dict[str, Any]:
    """Una página de las peticiones abiertas (sin llenar o reclamadas) de `tracker`, de las categorías de
    _categorias_de_peticiones; el filtro lo aplica el servidor.

    Devuelve la respuesta entera: data[] y meta.last_page / meta.total.
    """
    return _pedir_pagina(api_key, base_url, "/api/requests/filter", {
        "page": page, "perPage": per_page, "filled": 0, "category_id[]": _categorias_de_peticiones(tracker)}, tracker)


def emu_get_torrent(api_key: str, torrent_id: int, base_url: str | None = None, *,
                    tracker: str = "EMU", nombre: str = "eMuwarez", interactiva: bool = True) -> dict[str, Any]:
    """Un torrent (/api/torrents/{id}) con sus contadores del tracker: seeders, leechers, times_completed...
    UNIT3D los da en `attributes` (con o sin el envoltorio `data`); devuelve ese diccionario, o la respuesta entera
    si viene plana. `interactiva=False` desde una tarea: espera su turno y no gasta el margen de quien está mirando."""
    data = _pedir(api_key, base_url, f"/api/torrents/{int(torrent_id)}", interactiva=interactiva, tracker=tracker)
    try:
        return cliente_unit3d.atributos_torrent(data)
    except ValueError:
        raise IntegrationError(i18n.t("{nombre} ha devuelto el torrent en un formato que no se reconoce",
                                      nombre=nombre)) from None


def emu_get_user(api_key: str, base_url: str | None = None, *, tracker: str = "EMU",
                 nombre: str = "eMuwarez") -> dict[str, Any]:
    """Tu cuenta (/api/user): usuario, grupo, subido, bajado, ratio, buffer, seeding, leeching, bonus y H&R."""
    try:
        data = _pedir(api_key, base_url, "/api/user", interactiva=True, tracker=tracker)
    except IntegrationError as exc:
        mensaje = mensaje_de_rechazo(exc, nombre)
        if mensaje:
            raise IntegrationError(mensaje, status=exc.status) from None
        raise
    if not isinstance(data, dict) or not data.get("username"):
        raise IntegrationError(i18n.t("{nombre} ha devuelto tu perfil en un formato que no se reconoce", nombre=nombre))
    return data


def emu_fetch_all_pages(
    api_key: str, base_url: str | None = None, progress=None, tracker: str = "EMU", nombre: str = "eMuwarez",
) -> tuple[list[dict[str, Any]], Optional[int]]:
    """Recorre las peticiones abiertas página a página, al ritmo del limitador compartido (emu_limitador), con el cupo
    de `tracker` (EMU, NOBS…); `nombre` es el que sale en los errores.

    Devuelve (filas, total). `total` es el meta.total del tracker, o None si no
    vino o cambió durante el recorrido: entonces no se puede dar por completo.
    Lanza IntegrationError si el recorrido no puede terminar.

    `progress(pagina, ultima_pagina, filas_hasta_ahora)` se llama tras cada página.
    """
    filas: list[dict[str, Any]] = []
    totales: set[Optional[int]] = set()
    vistas: set[tuple[str, ...]] = set()
    pagina = ultima = 1
    while pagina <= ultima:
        try:
            data = emu_get_requests(api_key, base_url=base_url, page=pagina, tracker=tracker)
        except IntegrationError as exc:
            mensaje = mensaje_de_rechazo(exc, nombre)
            if mensaje:
                raise IntegrationError(mensaje, status=exc.status) from None
            raise
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise IntegrationError(
                i18n.t("{nombre} ha devuelto las peticiones en un formato que no se reconoce", nombre=nombre))
        _comprobar_avance(vistas, data["data"], pagina, nombre, "/api/requests/filter")
        filas.extend(data["data"])
        meta = data["meta"] if isinstance(data.get("meta"), dict) else {}
        ultima = _entero(meta.get("last_page")) or 1
        if ultima > EMU_PETICIONES_MAX_PAGINAS:
            raise IntegrationError(i18n.t(
                "{nombre} tiene más de {max} páginas de peticiones abiertas; no se sincronizan",
                nombre=nombre, max=EMU_PETICIONES_MAX_PAGINAS))
        totales.add(_entero(meta.get("total")))
        if progress:
            try:
                progress(pagina, ultima, len(filas))
            except Exception:  # noqa: BLE001 — el progreso es lo de menos
                pass
        pagina += 1
    return filas, (totales.pop() if len(totales) == 1 else None)


# eMuwarez limita la API a 30 peticiones por minuto por clave (x-ratelimit-limit: 30) y perPage a 100, así que el
# catálogo entero (~13k torrents) son ~130 páginas seguidas. El ritmo lo pone emu_limitador, compartido por todas
# las peticiones de la key, también las de otros procesos: cada recorrido ya no se pausa por su cuenta.
EMU_PETICIONES_MAX_PAGINAS = 50
# Si aun así llega un 429, el limitador pausa a todos lo que pida Retry-After (o EMU_ESPERA_429 s) y la página se repite.
EMU_REINTENTOS_429 = 3

# Con estos estados, en la primera página, se prueba otra vez sin pedir un orden (puede ser lo que rechaza).
_RECHAZO_DE_ORDEN = (400, 422, 500)


def mensaje_de_rechazo(exc: Any, nombre: str) -> Optional[str]:
    """Lo que se enseña de un 401, 403 o 429 del tracker, o de su comprobación anti-bot, en vez del texto de
    request_json, que lleva la URL; None con otro error. `exc`: un IntegrationError o un http_cliente.ErrorHTTP."""
    status, tipo = getattr(exc, "status", None), getattr(exc, "tipo_respuesta", None)
    if tipo == cliente_unit3d.RETO:
        return i18n.t("{nombre} pide una comprobación anti-bot desde esta IP; la API key no se ha llegado a probar",
                      nombre=nombre)
    if status == 401 and tipo != cliente_unit3d.OTRA:
        return i18n.t("{nombre} no acepta la API key: no es válida o ha caducado", nombre=nombre)
    if status == 401:
        return i18n.t("{nombre} ha respondido 401 sin pasar por la API (¿un proxy que pide su propia autenticación?)",
                      nombre=nombre)
    if status == 403 and tipo == cliente_unit3d.JSON:
        return i18n.t("{nombre} rechaza la petición: la cuenta no tiene permiso (¿ratio por debajo de 1?)", nombre=nombre)
    if status == 403:
        return i18n.t("{nombre} ha bloqueado la petición antes de llegar a la API (¿bloqueo de red o de la IP?)",
                      nombre=nombre)
    if status == 429:
        return i18n.t("{nombre} ha limitado las peticiones; prueba en unos minutos", nombre=nombre)
    return None


def _pedir(api_key: str, base_url: str | None, ruta: str, params: dict[str, Any] | None = None, *,
           interactiva: bool, tracker: str = "EMU") -> Any:
    return cliente(api_key, base_url, tracker=tracker).pedir(
        "GET", ruta, params, prioridad="interactiva" if interactiva else "recorrido")


def _pedir_pagina(api_key: str, base_url: str | None, ruta: str, params: dict[str, Any], tracker: str = "EMU") -> Any:
    """Una página de un recorrido largo: un 429 se repite, tras la pausa que ya ha puesto el cliente."""
    for intento in range(EMU_REINTENTOS_429 + 1):
        try:
            return _pedir(api_key, base_url, ruta, params, interactiva=False, tracker=tracker)
        except IntegrationError as e:
            if e.status != 429 or intento == EMU_REINTENTOS_429:
                raise


def emu_fetch_all_torrents(
    api_key: str,
    base_url: str | None = None,
    per_page: int = 100,
    max_pages: int = 500,
    progress=None,
    stop_after_id: int | None = None,
    uploader: str | None = None,
    tracker: str = "EMU",
    compact: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
    extra_pages: int = 0,
) -> list[dict[str, Any]]:
    """Fetch eMuwarez torrents (paginated /api/torrents/filter), newest first. Con `uploader`, solo los de ese usuario
    (UNIT3D deja fuera los anónimos).
    Returns the flat list of raw torrent objects ({type, id, attributes}).

    Incremental: when `stop_after_id` is given, the walk stops as soon as a
    torrent already known (id <= stop_after_id) is reached — so only the
    newly-uploaded torrents come back, instead of re-downloading the whole
    catalog. Se pide ordenado por created_at desc (UNIT3D ordena por defecto por bumped_at, y un torrent
    antiguo resubido saldría el primero y cortaría el recorrido): los ids bajan página a página y el primer
    id conocido significa que lo que sigue también se conoce. Si el tracker rechaza el orden en la primera
    página, el recorrido completo sigue sin él (su orden por defecto) en vez de dejar la sincronización sin
    funcionar; el incremental falla, porque sin orden no puede fiarse de dónde parar.

    El ritmo lo pone el limitador compartido (emu_limitador), con el cupo de `tracker` (EMU, NOBS…).

    `progress(page, total_pages, items_so_far, total_items)` is called after each
    page (total_pages/total_items from the API `meta`, or None if absent).

    `extra_pages`: an incremental walk also reads this many pages past the one where the first known torrent shows
    up, and returns them whole (known ones included). eMuwarez only shows an upload once a moderator approves it, so one approved after a newer
    torrent was read sits below the known id: these pages catch it.

    `compact` turns each page into what the caller keeps, as it arrives: a raw torrent carries its description and
    mediainfo, and a whole catalog of them would not fit in a small NAS's memory."""
    all_items: list[dict[str, Any]] = []
    total_pages: int | None = None
    total_items: int | None = None
    page = 1
    reached_known = False
    known_page = 0  # the page where the first known torrent showed up
    vistas: set[tuple[str, ...]] = set()
    orden = {"sortField": "created_at", "sortDirection": "desc"}
    filtro = {"uploader": uploader} if uploader else {}

    def pedir(n: int) -> Any:
        return _pedir_pagina(api_key, base_url, "/api/torrents/filter", {
            "perPage": str(per_page), "page": str(n), **filtro, **orden}, tracker)

    while page <= max_pages and not reached_known:
        try:
            data = pedir(page)
        except IntegrationError as exc:
            # Sin orden, un torrent resubido saldría el primero y cortaría el recorrido incremental: solo se prueba
            # sin él en el completo.
            if page > 1 or not orden or exc.status not in _RECHAZO_DE_ORDEN or stop_after_id is not None:
                raise
            orden = {}
            data = pedir(page)
        items = data.get("data") if isinstance(data, dict) else None
        meta = data.get("meta") if isinstance(data, dict) else None
        if isinstance(meta, dict):
            total_pages = meta.get("last_page") or total_pages
            total_items = meta.get("total") or total_items
        # A full walk that can't end within max_pages would read them all and then keep nothing: stop at the first.
        if page == 1 and stop_after_id is None and _demasiadas_paginas(total_pages, total_items, per_page, max_pages):
            raise IntegrationError(
                i18n.t("El catálogo tiene más de {max_pages} páginas: no se guarda una lectura a medias", max_pages=max_pages))
        # Una página que no trae la lista no es el final: cortar ahí daría por completa una lectura a medias.
        if not isinstance(items, list):
            from ..services.trackers import nombre_de
            raise IntegrationError(i18n.t("{nombre} ha devuelto la página {page} en un formato que no se reconoce",
                                          nombre=nombre_de(tracker), page=page))
        if not items:
            _avisar(progress, page, total_pages, len(all_items), total_items)
            break
        from ..services.trackers import nombre_de
        _comprobar_avance(vistas, items, page, nombre_de(tracker), "/api/torrents/filter")
        fresh = items
        if stop_after_id is not None and not known_page:
            fresh = []
            for t in items:
                try:
                    tid = int(t.get("id") or 0)
                except (TypeError, ValueError):
                    tid = 0
                if tid <= stop_after_id:
                    known_page = page
                    if extra_pages > 0:
                        fresh = items  # with a margin, the rest of this page is read too
                    break
                fresh.append(t)
        reached_known = bool(known_page) and page - known_page >= extra_pages
        all_items.extend(compact(fresh) if compact else fresh)
        _avisar(progress, page, total_pages, len(all_items), total_items)
        # Una página corta solo es la última si el tracker no dice cuántas páginas o cuántos torrents hay: uno que
        # limite `perPage` por debajo de lo pedido las da todas cortas.
        if total_pages:
            ultima = page >= total_pages
        elif total_items:
            # El incremental acaba al dar con el id conocido (o en una página vacía): el total es el del catálogo.
            ultima = stop_after_id is None and len(all_items) >= total_items
        else:
            ultima = len(items) < per_page
        if ultima:
            break
        page += 1
    # Acabar las páginas permitidas sin ver el final no es el catálogo entero: guardarlo borraría lo que falta.
    if page > max_pages and not known_page:
        raise IntegrationError(
            i18n.t("El catálogo tiene más de {max_pages} páginas: no se guarda una lectura a medias", max_pages=max_pages))
    return all_items


MENSAJE_SIN_AVANCE = i18n.N_(
    "{nombre} ha devuelto en la página {page} una que ya había dado: no avanza, y el recorrido se para sin "
    "guardar una lectura a medias")


def _comprobar_avance(vistas: set[tuple[str, ...]], items: list[Any], pagina: int, nombre: str, ruta: str) -> None:
    """Stop a `page=` walk whose tracker doesn't advance: a page whose ids are those of one it already gave (it
    ignores `page`, or keeps answering the same one). Walking on would spend a limiter slot per page up to the page
    limit and then keep nothing, so it fails now: IntegrationError, the run's error. `vistas` keeps each page's ids.
    A page with an item without an id isn't compared: two pages of id-less items would look the same and stop a walk
    that does advance."""
    crudos = [i.get("id") if isinstance(i, dict) else None for i in items]
    if not crudos or any(id_ is None or id_ == "" for id_ in crudos):
        return
    ids = tuple(str(id_) for id_ in crudos)
    if ids in vistas:
        logger.warning("%s ha devuelto otra vez la misma página en %s (pedida la %s): se para el recorrido",
                       nombre, ruta, pagina)
        raise IntegrationError(i18n.t(MENSAJE_SIN_AVANCE, nombre=nombre, page=pagina))
    vistas.add(ids)


def _demasiadas_paginas(total_pages: Any, total_items: Any, per_page: int, max_pages: int) -> bool:
    """Whether the tracker's `meta` says the walk has more than `max_pages` pages: either its last page or its total."""
    paginas = _entero(total_pages)
    elementos = _entero(total_items)
    por_total = -(-elementos // per_page) if elementos is not None and per_page > 0 else None
    return any(n is not None and n > max_pages for n in (paginas, por_total))


def _avisar(progress, *datos) -> None:
    if progress:
        try:
            progress(*datos)
        except Exception:  # noqa: BLE001 — progress is best-effort
            pass


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

def _entero(value: Any) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _id_externo(value: Any) -> Optional[str]:
    """tmdb/tvdb/mal como texto; None si falta o es 0 (UNIT3D guarda 0 para «sin id»)."""
    n = _entero(value)
    return str(n) if n else None


_ESPECIALES = re.compile(r"\b(?:especiales?|specials?)\b", re.I)


def normalize_request(raw: dict[str, Any], tracker: str = "EMU", base_url: str | None = None) -> RequestItem:
    """Una fila plana de /api/requests/filter de `tracker`, con los nombres de su tabla y el enlace a su web
    (`base_url`). Sea cual sea el campo que falte, no falla."""
    etiquetas = _etiquetas_de(tracker)
    emu_id = str(raw.get("id", ""))
    imdb = _entero(raw.get("imdb"))
    usuario = raw.get("user")
    autor = usuario if usuario and str(usuario).lower() != "anonymous" else None
    titulo = str(raw.get("name") or "Sin título")
    temporada, capitulo = _entero(raw.get("season_number")), _entero(raw.get("episode_number"))
    # UNIT3D guarda 0 para «sin temporada»: es la serie entera salvo que el nombre diga Especiales.
    if temporada == 0 and not capitulo and not _ESPECIALES.search(titulo):
        temporada = None
    return RequestItem(
        id=None,
        emu_id=emu_id,
        title=titulo,
        category=_etiqueta(etiquetas, "categories", "Categoría", raw.get("category_id")),
        requested_source=_etiqueta(etiquetas, "types", "Tipo", raw.get("type_id")),
        requested_resolution=_etiqueta(etiquetas, "resolutions", "Resolución", raw.get("resolution_id")),
        emu_status=raw.get("status"),
        points=_entero(raw.get("bounty")),
        created_at=raw.get("created"),
        tmdb_id=_id_externo(raw.get("tmdb")),
        imdb_id=f"tt{imdb:07d}" if imdb else None,
        tvdb_id=_id_externo(raw.get("tvdb")),
        mal_id=_id_externo(raw.get("mal")),
        url=f"{normalize_base_url(base_url or EMU_BASE_URL)}/requests/{emu_id}",
        author=autor,
        author_visible=autor is not None,
        req_scope="episode" if capitulo else "season" if temporada is not None else None,
        req_season=temporada,
        req_episode=capitulo,
        raw_json=json.dumps(raw, ensure_ascii=False),
    )


def normalize_requests(raw_items: Iterable[dict[str, Any]], tracker: str = "EMU",
                       base_url: str | None = None) -> list[RequestItem]:
    return [normalize_request(item, tracker, base_url) for item in raw_items
            if isinstance(item, dict) and item.get("id") is not None]
