"""Avisos del servidor a las interfaces abiertas.

Hasta ahora la interfaz PREGUNTA cada pocos segundos si ha cambiado algo: once
sondeos distintos, unas 25 peticiones por minuto con la aplicación quieta. Esto
es el camino contrario, que el servidor AVISE cuando algo cambia de verdad.

Es un bus en memoria, y eso se sostiene sobre un hecho concreto: `cli.py` llama
a `uvicorn.run()` sin `workers`, o sea un único proceso web. Con varios procesos
un aviso publicado en uno no llegaría a los clientes conectados al otro, y haría
falta algo por fuera (Redis o similar). Si algún día se pasa a varios workers,
ESTE módulo es el que hay que cambiar, y no se enterará solo: lo vigila
tests/test_events.py.

Las subidas corren en otro proceso (`subprocess.Popen`), pero eso no rompe nada
aquí: el proceso web es quien lee su salida línea a línea y la parsea, así que
ya tiene el progreso en la mano antes de escribirlo en la base de datos. Cuando
toque publicarlo (fase 2) el gancho estará dentro de este proceso.

Publicar NUNCA puede tumbar a quien publica. Un aviso perdido cuesta que la
interfaz tarde un poco más en enterarse; una excepción propagada desde aquí
cortaría una sincronización a medias. Por eso todo lo de abajo traga.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Un aviso significa "esto ha cambiado, vuelve a pedirlo", no lleva los datos.
# El cliente recarga por la API de siempre, así que un aviso perdido o repetido
# no descuadra nada.
EVENT_SYNC_FINISHED = "sync-terminada"
# Una subida cambió de estado (encolada, subiendo, terminada, fallida...).
EVENT_UPLOAD_STATUS = "subida-estado"
# Una subida avanzó dentro de su fase.
EVENT_UPLOAD_PROGRESS = "subida-progreso"
# Hay líneas nuevas en el registro de una subida. No lleva las líneas: el
# proceso escupe cientos por segundo y mandarlas por aquí sería convertir el
# canal en una tubería de logs. Solo dice que las hay, y quien mire esa pantalla
# las pide.
EVENT_UPLOAD_LOG = "subida-log"

# --- Fase 3: el asistente de subida -----------------------------------------
# Avanzó la verificación previa de un elemento, o el plan de un pack de
# temporada. Son los dos sondeos más agresivos que había (cada 0,4 y 0,5
# segundos), y encima corren justo mientras el asistente está haciendo trabajo
# pesado por detrás.
EVENT_CHECKS = "comprobaciones-progreso"
EVENT_SEASON_PLAN = "plan-temporada-progreso"

# --- Fase 4: el resto --------------------------------------------------------
# Entró una notificación nueva en la campana.
EVENT_NOTIFICATION = "notificacion"
# Terminó una tarea programada.
EVENT_TASK = "tarea-terminada"
# A scheduled task started (on the clock or «Ejecutar ahora»): Tareas shows it running without waiting for its poll.
EVENT_TASK_STARTED = "tarea-empezada"
# A task that started but stepped aside (an upload is running; it retries on the next tick), or that had nothing to do
# and did not run: no `tarea-terminada` (the Panel and Instancias reload on that), but Tareas must stop showing it busy
# or show why it was skipped.
EVENT_TASK_SKIPPED = "tarea-aplazada"
# Empezó una sincronización. Hace falta aparte de `sync-terminada` porque la
# barra de progreso de arriba tiene que aparecer al EMPEZAR, y hasta ahora eso
# se descubría con un sondeo cada 8 segundos por si alguien había lanzado una
# desde otra pestaña o desde una tarea programada.
EVENT_SYNC_STARTED = "sync-empezada"
# A whole-file decode check (services/decode_check.py) started, moved on or finished: the item's page asks again.
EVENT_DECODE_CHECK = "comprobacion-descodificacion"
# The weekly screenshot check (services/screenshot_health.py) marked or cleared dead screenshots of these uploads
# (`job_ids`): an open upload detail asks for its counts again.
EVENT_SCREENSHOTS = "capturas-comprobadas"
# The check of which seeded season packs are the library's own files (services/external_uploads.py) found something new:
# an open «Subidas hechas fuera» reads its list again.
EVENT_EXTERNAL_UPLOADS = "subidas-externas"
# A backup, an integrity check or a VACUUM run in the background (services/maintenance_runs.py) ended.
EVENT_MAINTENANCE = "mantenimiento-terminado"

# Cuántos avisos se le guardan a un cliente que no lee. Al llenarse se tira el
# más viejo: son órdenes de recargar, y la última vale por todas las anteriores.
# Un cliente atascado no puede hacer crecer la memoria del servidor.
_MAX_QUEUED = 32


@dataclass
class _Subscriber:
    queue: asyncio.Queue
    # El bucle en el que vive esta cola. Se guarda porque quien publica es casi
    # siempre un HILO (la sincronización corre en un thread), y una asyncio.Queue
    # no se puede tocar desde fuera de su bucle sin call_soon_threadsafe.
    loop: asyncio.AbstractEventLoop
    id: int = field(default=0)


_subscribers: list[_Subscriber] = []
_lock = threading.Lock()
_next_id = 0


def _new_id() -> int:
    global _next_id
    _next_id += 1
    return _next_id


def subscribe() -> _Subscriber:
    """Da de alta una conexión. Se llama DESDE el bucle de eventos."""
    global _subscribers
    sub = _Subscriber(queue=asyncio.Queue(maxsize=_MAX_QUEUED),
                      loop=asyncio.get_running_loop())
    with _lock:
        sub.id = _new_id()
        _subscribers = [*_subscribers, sub]
    return sub


def unsubscribe(sub: _Subscriber) -> None:
    """Da de baja una conexión. Llamarlo siempre, también si se cortó mal."""
    global _subscribers
    with _lock:
        _subscribers = [s for s in _subscribers if s.id != sub.id]


def listener_count() -> int:
    with _lock:
        return len(_subscribers)


def _enqueue(sub: _Subscriber, message: dict) -> None:
    """Mete el aviso en la cola de un suscriptor, desde el bucle de este."""
    try:
        sub.queue.put_nowait(message)
    except asyncio.QueueFull:
        # Cliente atascado: se tira el más viejo y entra el nuevo. Perder un
        # "recarga" antiguo no importa cuando hay otro más reciente detrás.
        try:
            sub.queue.get_nowait()
            sub.queue.put_nowait(message)
        except Exception:
            pass


def publish(kind: str, data: Optional[dict[str, Any]] = None) -> int:
    """Avisa a todas las interfaces conectadas. Devuelve a cuántas.

    Se puede llamar desde cualquier hilo, y no lanza nunca: quien publica está
    terminando una sincronización o una subida, y eso no se corta porque un
    cliente se haya desconectado mal.
    """
    try:
        message = {"tipo": kind, **(data or {})}
        with _lock:
            recipients = list(_subscribers)
        sent = 0
        for sub in recipients:
            try:
                if sub.loop.is_closed():
                    continue
                sub.loop.call_soon_threadsafe(_enqueue, sub, message)
                sent += 1
            except Exception:                   # bucle parado, cola muerta, lo que sea
                logger.debug("no se pudo avisar a un suscriptor", exc_info=True)
        return sent
    except Exception:
        # La red exterior, y no es paranoia: esto se llama desde el `finally` de
        # una sincronización, así que cualquier cosa que se escape de aquí la
        # cortaría a medias. Un aviso perdido cuesta que la interfaz tarde un
        # poco más en enterarse; una sincronización rota cuesta bastante más.
        logger.exception("fallo publicando un aviso")
        return 0


_last_throttled: dict[str, float] = {}
# The last call each key dropped, and the one-shot timer that publishes it when the window closes.
_pending_throttled: dict[str, tuple[str, Optional[dict[str, Any]], Any]] = {}
_trailing_timers: dict[str, threading.Timer] = {}
_throttle_lock = threading.Lock()


def publish_throttled(key: str, kind: str, data: Optional[dict[str, Any]] = None,
                      every: float = 1.0, *, clock=None) -> bool:
    """Publica como mucho una vez cada `cada` segundos para la misma `clave`.

    Para lo que ocurre a chorro. El registro de una subida escupe cientos de
    líneas por segundo, y un aviso por línea convertiría el canal en una
    tubería de logs: la interfaz recargaría sin parar y sería más caro que el
    sondeo que viene a sustituir.

    Se puede tirar sin miedo porque un aviso solo dice "esto ha cambiado, vuelve
    a pedirlo": el que sí sale trae consigo todo lo que se perdieron los que no.
    The last call of a burst is not lost, though: when the window closes, the
    latest dropped one goes out once (a single timer per key, armed only after a
    drop), so the interface sees the final state and not the one at the start
    of the window.

    Devuelve True si lo publicó ya.
    """
    try:
        now = (clock or time.monotonic)()
        timer_error: Optional[BaseException] = None
        with _throttle_lock:
            previous = _last_throttled.get(key)
            dropped = previous is not None and (now - previous) < every
            if dropped:
                already_pending = key in _pending_throttled
                _pending_throttled[key] = (kind, data, clock)
                if key not in _trailing_timers:
                    try:
                        timer = threading.Timer(max(0.0, every - (now - previous)), _flush_throttled, args=(key,))
                        timer.name, timer.daemon = f"aviso-agrupado-{key}", True
                        _trailing_timers[key] = timer
                        timer.start()
                    except Exception as exc:
                        # Still dropped: a timer that can't start loses the trailing notice, never the throttle.
                        # Logged once per pending burst, not on every call of the window.
                        _trailing_timers.pop(key, None)
                        timer_error = None if already_pending else exc
            else:
                _last_throttled[key] = now
                # This one carries everything a pending trailing call would have said.
                _pending_throttled.pop(key, None)
                timer = _trailing_timers.pop(key, None)
        if dropped:
            if timer_error is not None:
                logger.error("fallo agrupando un aviso", exc_info=timer_error)
            return False
        if timer is not None:
            timer.cancel()
    except Exception:
        logger.exception("fallo agrupando un aviso")
    publish(kind, data)
    return True


def _flush_throttled(key: str) -> None:
    """The window of `key` closed with a dropped call: publish the latest one. Runs in the timer's thread; never
    raises."""
    try:
        with _throttle_lock:
            _trailing_timers.pop(key, None)
            pending = _pending_throttled.pop(key, None)
            if pending is None:
                return
            kind, data, clock = pending
            _last_throttled[key] = (clock or time.monotonic)()
        publish(kind, data)
    except Exception:
        logger.exception("fallo publicando el último aviso agrupado")


def forget_all() -> None:
    """Vacía la lista de suscriptores. Para los tests."""
    global _subscribers
    with _lock:
        _subscribers = []
    with _throttle_lock:
        _last_throttled.clear()
        _pending_throttled.clear()
        timers = list(_trailing_timers.values())
        _trailing_timers.clear()
    for timer in timers:
        timer.cancel()
