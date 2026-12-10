"""Límite de peticiones por minuto a la API de un tracker, compartido entre procesos.

La misma API key la usan a la vez el servidor de eMuwarr (sus hilos), su CLI y cada Uploadrr que lanza. El estado
de cada (tracker, huella de la key) vive en `<dir>/<TRACKER>-<huella16>.json`, que se lee y se reescribe con un
`flock` exclusivo cogido un instante; se duerme siempre fuera. El núcleo suelta el cerrojo si el proceso muere.

- Formato: {"marcas": [epoch, ...], "penalizado_hasta": epoch}, más "limite_servidor" (int) cuando una respuesta del
  tracker lo ha dicho. Nunca se guarda la key, solo su huella.
- Reloj de pared (time.time): el monótono no se puede comparar entre procesos. Al leer se descartan las marcas que ya
  salieron de la ventana y las del futuro (un salto de reloj); un fichero ilegible (un kill a mitad de escritura)
  cuenta como vacío.
- Ventana deslizante. `subida` e `interactiva` pueden llenar la capacidad; `recorrido` (catálogo, peticiones) se
  queda en `capacidad - reserva`, así una subida no espera a un catálogo de 130 páginas.
- Every tracker is limited: to DEFAULT_CAPACITY, or to its own entry in CAPACIDAD.
- UNIT3D counts per user, not per key, and other apps (Prowlarr, autobrr, a second eMuwarr) spend the same budget
  without passing through here. Each response carries `X-RateLimit-Limit`/`X-RateLimit-Remaining`: `sincronizar`
  adds marks until this file counts at least what the tracker counts, and remembers the tracker's limit, which can
  only lower the capacity (to that limit minus MARGEN).
- A pause the tracker asked for (a 429) is always waited out: `esperar` only gives up after the longest possible
  pause plus a window.
- Without a usable file (no `fcntl`, a directory that can't be created, a lock held too long) each process counts
  alone in memory (`reservar_local`), with at most CAPACIDAD_SIN_FICHERO a minute and the tracker's limit if a
  response said it. What it counted there goes into the file the next time the file works. With no directory in the
  environment at all (Uploadrr run by hand, its tests) nothing is limited: eMuwarr always sets one.

Este fichero existe dos veces, idéntico: emuwarez_uploadrr/integrations/limitador_compartido.py (la app) y
uploadrr/src/utils/limitador.py (Uploadrr, que no importa la app). Solo stdlib y Python 3.9.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Sequence, Tuple

try:
    import fcntl
except ImportError:  # Windows: no hay límite entre procesos
    fcntl = None  # type: ignore[assignment]

VENTANA = 60.0
# eMuwarez allows 30 a minute; two spare for other apps with the same key. The other trackers don't publish theirs:
# the same as eMuwarez until they say otherwise.
DEFAULT_CAPACITY = 28
# A tracker whose limit is not the default one, by its Uploadrr name.
CAPACIDAD: dict = {}
MARGEN = 2  # below the limit a tracker reports, for the requests of other apps already on their way
# Slots long walks can't use: they stay at 15 a minute, leaving room for other apps' bursts and for uploads.
RESERVA = 13
ESPERA_429 = 60.0  # tras un 429 sin Retry-After: una ventana entera
PENALIZACION_MAXIMA = 600.0  # un Retry-After mayor, o una pausa más lejana en el fichero, no se cree
# Past this the request goes anyway. It is longer than any pause the file can hold plus a window, so a pause the
# tracker asked for is never cut short; it only guards against a wait that never ends.
ESPERA_MAXIMA_SUBIDA = PENALIZACION_MAXIMA + VENTANA
CAPACIDAD_SIN_FICHERO = 10  # per process, when the shared file can't be used
_LIMITE_SERVIDOR_MAXIMO = 10000  # a larger X-RateLimit-Limit is not believed
_MARCAS_MAXIMAS = 1000  # marks `sincronizar` may add up to: far above any capacity, and the file stays ~20 KB
_LECTURA = 1 << 18  # bytes read from the file: room for every mark it can hold
_ESPERA_CERROJO = 2.0
_FUTURO = 1.0  # una marca más adelantada que esto es de un reloj que ha saltado
_AVISO_ESPERA = 10.0
_TRAMO = 1.0

_avisado = False


class NoDisponible(Exception):
    """El fichero compartido no se puede usar: sin fcntl, sin directorio o con el cerrojo ocupado demasiado rato."""


def directorio_por_entorno(entorno=os.environ) -> Optional[Path]:
    """`LIMITADOR_DIR` o `CONFIG_DIR/limitador`; None si no hay ninguno."""
    if entorno.get("LIMITADOR_DIR"):
        return Path(entorno["LIMITADOR_DIR"])
    if entorno.get("CONFIG_DIR"):
        return Path(entorno["CONFIG_DIR"]) / "limitador"
    return None


def huella(clave: Optional[str]) -> str:
    return hashlib.sha256((clave or "").strip().encode()).hexdigest()


def ruta(directorio: Path, tracker: str, clave: Optional[str]) -> Path:
    return Path(directorio) / f"{tracker}-{huella(clave)[:16]}.json"


def capacity(tracker: str) -> int:
    return CAPACIDAD.get(tracker, DEFAULT_CAPACITY)


def limite(prioridad: str, capacidad: int, reserva: int = RESERVA) -> int:
    """How many marks the window may hold for this priority. A long walk keeps `reserva` free, but never more than
    half of a small capacity, and always gets at least one."""
    if prioridad != "recorrido":
        return capacidad
    return max(1, capacidad - min(reserva, capacidad // 2))


def capacidad_efectiva(capacidad: int, limite_servidor: Optional[int]) -> int:
    """The capacity, lowered to what the tracker said its limit is (minus MARGEN). Never raised."""
    if limite_servidor is None:
        return capacidad
    return max(1, min(capacidad, limite_servidor - MARGEN))


def cuota_de(cabeceras) -> Optional[Tuple[int, int]]:
    """(limit, remaining) from a response's `X-RateLimit-Limit` and `X-RateLimit-Remaining`, or None if either is
    missing or not a plain number. Header names are matched without case."""
    try:
        propias = {str(k).lower(): str(v).strip() for k, v in (cabeceras or {}).items()}
    except (AttributeError, TypeError, ValueError):
        return None
    limite_txt, restantes_txt = propias.get("x-ratelimit-limit", ""), propias.get("x-ratelimit-remaining", "")
    if not (limite_txt.isdecimal() and restantes_txt.isdecimal()):
        return None
    limite_servidor = int(limite_txt)
    if not 0 < limite_servidor <= _LIMITE_SERVIDOR_MAXIMO:
        return None
    return limite_servidor, min(int(restantes_txt), limite_servidor)


def espera(marcas: Sequence[float], penalizado_hasta: float, ahora: float, limite: int, ventana: float = VENTANA) -> float:
    """Segundos hasta que cabe otra petición (0 = cabe). `marcas`: ordenadas y ya dentro de la ventana."""
    if penalizado_hasta > ahora:
        return penalizado_hasta - ahora
    if len(marcas) < limite:
        return 0.0
    # Hay hueco cuando la marca que deja `limite - 1` más nuevas sale de la ventana.
    return marcas[len(marcas) - limite] + ventana - ahora


def segundos_retry_after(valor: Optional[str], defecto: float = ESPERA_429) -> float:
    """Retry-After en segundos más uno (el entero puede quedarse corto); una fecha o nada da `defecto`."""
    texto = (valor or "").strip()
    return float(int(texto) + 1) if texto.isdecimal() else defecto


def leer(contenido: bytes, ahora: float, ventana: float = VENTANA) -> Tuple[List[float], float]:
    """(marcas vigentes ordenadas, penalizado_hasta) de un fichero; uno ilegible cuenta como vacío."""
    marcas, penalizado_hasta, _ = _leer_estado(contenido, ahora, ventana)
    return marcas, penalizado_hasta


def _leer_estado(contenido: bytes, ahora: float, ventana: float) -> Tuple[List[float], float, Optional[int]]:
    """Like `leer`, plus the tracker's limit if a response said it (None if not, or if it makes no sense)."""
    try:
        datos = json.loads(contenido.decode("utf-8"))
        marcas = [float(t) for t in datos.get("marcas", [])]
        penalizado_hasta = float(datos.get("penalizado_hasta", 0.0))
    except (ValueError, TypeError, AttributeError):
        return [], 0.0, None
    marcas = sorted(t for t in marcas if ahora - ventana < t <= ahora + _FUTURO)
    if penalizado_hasta > ahora + PENALIZACION_MAXIMA:
        penalizado_hasta = 0.0
    limite_servidor = datos.get("limite_servidor")
    if not (isinstance(limite_servidor, int) and not isinstance(limite_servidor, bool)
            and 0 < limite_servidor <= _LIMITE_SERVIDOR_MAXIMO):
        limite_servidor = None
    return marcas, penalizado_hasta, limite_servidor


@contextlib.contextmanager
def _cerrojo(directorio: Path, tracker: str, clave: Optional[str]) -> Iterator[int]:
    if fcntl is None:
        raise NoDisponible("sin fcntl")
    try:
        Path(directorio).mkdir(parents=True, exist_ok=True)
        fd = os.open(ruta(directorio, tracker, clave), os.O_RDWR | os.O_CREAT, 0o666)
    except OSError as exc:
        raise NoDisponible(str(exc)) from exc
    try:
        try:
            os.fchmod(fd, 0o666)  # que la app y el CLI, con usuarios distintos, abran el mismo fichero
        except OSError:
            pass
        hasta = time.monotonic() + _ESPERA_CERROJO
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= hasta:
                    raise NoDisponible("cerrojo ocupado") from None
                time.sleep(0.005)
            except OSError as exc:
                raise NoDisponible(str(exc)) from exc
        try:
            yield fd
        except OSError as exc:
            raise NoDisponible(str(exc)) from exc
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)  # aunque un hijo recién lanzado tenga el descriptor duplicado
    finally:
        os.close(fd)


def _leer_fd(fd: int, ahora: float, ventana: float) -> Tuple[List[float], float, Optional[int]]:
    return _leer_estado(os.pread(fd, _LECTURA, 0), ahora, ventana)


def _escribir_fd(fd: int, marcas: Sequence[float], penalizado_hasta: float,
                 limite_servidor: Optional[int] = None) -> None:
    estado: dict = {"marcas": list(marcas), "penalizado_hasta": penalizado_hasta}
    if limite_servidor is not None:
        estado["limite_servidor"] = limite_servidor
    datos = json.dumps(estado).encode()
    os.ftruncate(fd, 0)
    os.pwrite(fd, datos, 0)


def reservar(directorio: Path, tracker: str, clave: Optional[str], prioridad: str = "subida", *,
             capacidad: Optional[int] = None, reserva: int = RESERVA, ventana: float = VENTANA,
             reloj: Callable[[], float] = time.time) -> float:
    """Apunta una petición si cabe y devuelve 0; si no, devuelve lo que falta sin apuntar nada. Lanza NoDisponible."""
    return _reservar(directorio, tracker, clave, prioridad, capacidad=capacidad, reserva=reserva, ventana=ventana,
                     reloj=reloj)[0]


def _reservar(directorio: Path, tracker: str, clave: Optional[str], prioridad: str = "subida", *,
              capacidad: Optional[int] = None, reserva: int = RESERVA, ventana: float = VENTANA,
              reloj: Callable[[], float] = time.time) -> Tuple[float, bool]:
    """`reservar`, plus whether the wait is a pause the tracker asked for (a 429)."""
    capacidad = capacity(tracker) if capacidad is None else capacidad
    with _cerrojo(directorio, tracker, clave) as fd:
        ahora = reloj()
        marcas, penalizado_hasta, limite_servidor, escrito = _fundir_locales(
            tracker, clave, *_leer_fd(fd, ahora, ventana), ahora, ventana)
        tope = limite(prioridad, capacidad_efectiva(capacidad, limite_servidor), reserva)
        falta = espera(marcas, penalizado_hasta, ahora, tope, ventana)
        if falta <= 0:
            marcas.append(ahora)
        _escribir_fd(fd, marcas, penalizado_hasta, limite_servidor)
        escrito()
    return max(falta, 0.0), penalizado_hasta > ahora


def penalizar(directorio: Path, tracker: str, clave: Optional[str], segundos: float = ESPERA_429, *,
              ventana: float = VENTANA, reloj: Callable[[], float] = time.time) -> float:
    """Un 429: nadie usa esta key en este tracker hasta dentro de `segundos`. Devuelve hasta cuándo (epoch).
    Lanza NoDisponible."""
    with _cerrojo(directorio, tracker, clave) as fd:
        ahora = reloj()
        marcas, penalizado_hasta, limite_servidor, escrito = _fundir_locales(
            tracker, clave, *_leer_fd(fd, ahora, ventana), ahora, ventana)
        penalizado_hasta = max(penalizado_hasta, ahora + min(max(segundos, 0.0), PENALIZACION_MAXIMA))
        _escribir_fd(fd, marcas, penalizado_hasta, limite_servidor)
        escrito()
    return penalizado_hasta


def sincronizar(directorio: Path, tracker: str, clave: Optional[str], limite_servidor: int, restantes: int, *,
                ventana: float = VENTANA, reloj: Callable[[], float] = time.time) -> int:
    """A response said the tracker has `restantes` of `limite_servidor` left this minute. If the file counts fewer
    than the tracker does (other apps, another eMuwarr), add marks now until it doesn't, and remember the limit.
    Returns how many marks were added. Lanza NoDisponible."""
    with _cerrojo(directorio, tracker, clave) as fd:
        ahora = reloj()
        marcas, penalizado_hasta, _, escrito = _fundir_locales(tracker, clave, *_leer_fd(fd, ahora, ventana), ahora,
                                                               ventana)
        faltan = _anadir_ajenas(marcas, limite_servidor, restantes, ahora)
        _escribir_fd(fd, marcas, penalizado_hasta, limite_servidor)
        escrito()
    return faltan


def _anadir_ajenas(marcas: List[float], limite_servidor: int, restantes: int, ahora: float) -> int:
    """Add to `marcas` (sorted, in place) the requests the tracker counts and they don't."""
    usadas = max(0, min(limite_servidor, limite_servidor - restantes, _MARCAS_MAXIMAS))
    faltan = usadas - len(marcas)
    if faltan > 0:
        marcas.extend([ahora] * faltan)
        marcas.sort()
    return max(faltan, 0)


# -- without the shared file: each process counts alone ------------------------------------------------------

_locales: dict = {}
_cerrojo_locales = threading.Lock()  # the app calls these from several threads


def _estado_local(tracker: str, clave: Optional[str], ahora: float, ventana: float) -> dict:
    estado = _locales.setdefault((tracker, huella(clave)),
                                 {"marcas": [], "penalizado_hasta": 0.0, "limite_servidor": None})
    estado["marcas"] = sorted(t for t in estado["marcas"] if ahora - ventana < t <= ahora + _FUTURO)
    return estado


def _fundir_locales(tracker: str, clave: Optional[str], marcas: List[float], penalizado_hasta: float,
                    limite_servidor: Optional[int], ahora: float, ventana: float
                    ) -> Tuple[List[float], float, Optional[int], Callable[[], None]]:
    """The file works again: add what this process counted in memory meanwhile, and keep the lower of the two
    limits. Call the returned function once the file is written: only then do the marks and the limit leave the
    memory, so a failed write loses nothing. A pause stays in memory too until it ends, in case the file fails
    again before that."""
    llave = (tracker, huella(clave))
    with _cerrojo_locales:
        estado = _locales.get(llave)
        if estado is None:
            return marcas, penalizado_hasta, limite_servidor, lambda: None
        propias = [t for t in estado["marcas"] if ahora - ventana < t <= ahora + _FUTURO]
        pausa, local = estado["penalizado_hasta"], estado["limite_servidor"]
    if pausa <= ahora + PENALIZACION_MAXIMA:
        penalizado_hasta = max(penalizado_hasta, pausa)
    if local is not None:
        limite_servidor = local if limite_servidor is None else min(limite_servidor, local)

    def escrito() -> None:
        with _cerrojo_locales:
            actual = _locales.get(llave)
            if actual is None:
                return
            quedan = list(actual["marcas"])
            for t in propias:  # only the ones that went into the file; others may have been added meanwhile
                if t in quedan:
                    quedan.remove(t)
            actual["marcas"] = quedan
            if actual["limite_servidor"] == local:
                actual["limite_servidor"] = None
            if not quedan and actual["limite_servidor"] is None and actual["penalizado_hasta"] <= ahora:
                del _locales[llave]

    return sorted(marcas + propias), penalizado_hasta, limite_servidor, escrito


def reservar_local(tracker: str, clave: Optional[str], prioridad: str = "subida", *,
                   capacidad: Optional[int] = None, reserva: int = RESERVA, ventana: float = VENTANA,
                   reloj: Callable[[], float] = time.time) -> float:
    """Like `reservar`, in this process's memory and with at most CAPACIDAD_SIN_FICHERO a minute (or `capacidad`)."""
    return _reservar_local(tracker, clave, prioridad, capacidad=capacidad, reserva=reserva, ventana=ventana,
                           reloj=reloj)[0]


def _reservar_local(tracker: str, clave: Optional[str], prioridad: str = "subida", *,
                    capacidad: Optional[int] = None, reserva: int = RESERVA, ventana: float = VENTANA,
                    reloj: Callable[[], float] = time.time) -> Tuple[float, bool]:
    capacidad = min(capacity(tracker), CAPACIDAD_SIN_FICHERO) if capacidad is None else capacidad
    with _cerrojo_locales:
        ahora = reloj()
        estado = _estado_local(tracker, clave, ahora, ventana)
        tope = limite(prioridad, capacidad_efectiva(capacidad, estado["limite_servidor"]), reserva)
        falta = espera(estado["marcas"], estado["penalizado_hasta"], ahora, tope, ventana)
        if falta <= 0:
            estado["marcas"].append(ahora)
        return max(falta, 0.0), estado["penalizado_hasta"] > ahora


def penalizar_local(tracker: str, clave: Optional[str], segundos: float = ESPERA_429, *, ventana: float = VENTANA,
                    reloj: Callable[[], float] = time.time) -> float:
    with _cerrojo_locales:
        ahora = reloj()
        estado = _estado_local(tracker, clave, ahora, ventana)
        estado["penalizado_hasta"] = max(estado["penalizado_hasta"],
                                         ahora + min(max(segundos, 0.0), PENALIZACION_MAXIMA))
        return estado["penalizado_hasta"]


def sincronizar_local(tracker: str, clave: Optional[str], limite_servidor: int, restantes: int, *,
                      ventana: float = VENTANA, reloj: Callable[[], float] = time.time) -> int:
    with _cerrojo_locales:
        ahora = reloj()
        estado = _estado_local(tracker, clave, ahora, ventana)
        estado["limite_servidor"] = limite_servidor
        return _anadir_ajenas(estado["marcas"], limite_servidor, restantes, ahora)


def _avisar_una_vez(avisar: Callable[[str], object], exc: Exception) -> None:
    global _avisado
    if not _avisado:
        _avisado = True
        avisar(f"El límite de peticiones compartido no está disponible ({exc}); este proceso cuenta solo, "
               f"con {CAPACIDAD_SIN_FICHERO} por minuto como mucho")


async def esperar(tracker: str, clave: Optional[str], prioridad: str = "subida", *,
                  espera_maxima: Optional[float] = None, avisar: Callable[[str], object] = print) -> float:
    """Espera con asyncio.sleep a que haya hueco y apunta la petición; devuelve lo esperado. Sin directorio en el
    entorno no hace nada; si el fichero no sirve, avisa una vez por proceso y cuenta en memoria (reservar_local).
    Past `espera_maxima` the request goes anyway, but never during a pause the tracker asked for: nobody sends while
    it lasts, so nothing can make it longer than PENALIZACION_MAXIMA."""
    directorio = directorio_por_entorno()
    if directorio is None:
        return 0.0
    espera_maxima = ESPERA_MAXIMA_SUBIDA if espera_maxima is None else espera_maxima
    inicio = time.monotonic()
    avisado = False
    while True:
        try:
            falta, en_pausa = _reservar(directorio, tracker, clave, prioridad)
        except NoDisponible as exc:
            _avisar_una_vez(avisar, exc)
            falta, en_pausa = _reservar_local(tracker, clave, prioridad)
        esperado = time.monotonic() - inicio
        if falta <= 0:
            return esperado
        if esperado >= espera_maxima and not en_pausa:
            avisar(f"{tracker}: {esperado:.0f} s esperando al límite de peticiones; se pide igualmente")
            return esperado
        if not avisado and falta >= _AVISO_ESPERA:
            avisado = True
            avisar(f"{tracker}: límite de peticiones por minuto de la API; espera de {falta:.0f} s")
        await asyncio.sleep(min(falta, _TRAMO) if en_pausa else min(falta, _TRAMO, espera_maxima - esperado))


def apuntar_429(tracker: str, clave: Optional[str], retry_after: Optional[str] = None, *,
                avisar: Callable[[str], object] = print) -> None:
    """Un 429 recibido: pausa a todos los procesos con esta key. Sin directorio en el entorno no hace nada."""
    directorio = directorio_por_entorno()
    if directorio is None:
        return
    segundos = segundos_retry_after(retry_after)
    try:
        penalizar(directorio, tracker, clave, segundos)
    except NoDisponible as exc:
        _avisar_una_vez(avisar, exc)
        penalizar_local(tracker, clave, segundos)


def apuntar_cuota(tracker: str, clave: Optional[str], cabeceras, *, avisar: Callable[[str], object] = print) -> None:
    """A response's `X-RateLimit-*` headers: count what the tracker counts (`sincronizar`). Without a directory in
    the environment, or without those headers, does nothing. Never raises: it runs inside every request."""
    cuota = cuota_de(cabeceras)
    directorio = directorio_por_entorno()
    if cuota is None or directorio is None:
        return
    try:
        try:
            sincronizar(directorio, tracker, clave, *cuota)
        except NoDisponible as exc:
            _avisar_una_vez(avisar, exc)
            sincronizar_local(tracker, clave, *cuota)
    except Exception:  # noqa: BLE001 — the request itself already went well
        pass
