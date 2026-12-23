"""El bus de avisos del servidor a las interfaces (fase 1 del push).

Lo que se vigila aquí son las tres cosas que, si se rompen, rompen algo más
grande que ellas:

1. Que publicar NO lance nunca. Se publica desde el `finally` de una
   sincronización; una excepción ahí la cortaría a medias.
2. Que un cliente atascado no haga crecer la memoria del servidor.
3. Que se siga sirviendo con UN solo proceso, que es la premisa sobre la que
   se sostiene un bus en memoria.
"""
from __future__ import annotations

import asyncio
import pathlib
import re

import pytest

from emuwarez_uploadrr.services import events


@pytest.fixture(autouse=True)
def _sin_suscriptores():
    events.forget_all()
    yield
    events.forget_all()


def test_publish_with_no_listeners_does_not_raise():
    """El caso normal: nadie tiene la aplicación abierta y hay una tarea
    programada sincronizando. No puede pasar nada."""
    assert events.publish(events.EVENT_SYNC_FINISHED) == 0


def test_subscriber_receives_published():
    async def escenario():
        sus = events.subscribe()
        try:
            events.publish(events.EVENT_SYNC_FINISHED, {"que": "biblioteca"})
            aviso = await asyncio.wait_for(sus.queue.get(), timeout=2)
            assert aviso == {"tipo": "sync-terminada", "que": "biblioteca"}
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_all_open_tabs_receive_it():
    async def escenario():
        unos = [events.subscribe() for _ in range(3)]
        try:
            assert events.publish(events.EVENT_SYNC_FINISHED) == 3
            for sus in unos:
                assert (await asyncio.wait_for(sus.queue.get(), timeout=2))["tipo"] == "sync-terminada"
        finally:
            for sus in unos:
                events.unsubscribe(sus)

    asyncio.run(escenario())


def test_unsubscribe_stops_receiving():
    async def escenario():
        sus = events.subscribe()
        events.unsubscribe(sus)
        assert events.publish(events.EVENT_SYNC_FINISHED) == 0
        assert sus.queue.empty()

    asyncio.run(escenario())


def test_unsubscribe_twice_does_not_raise():
    """Pasa de verdad: el `finally` del endpoint corre aunque el cliente ya se
    hubiera ido por otro camino."""
    async def escenario():
        sus = events.subscribe()
        events.unsubscribe(sus)
        events.unsubscribe(sus)
        assert events.listener_count() == 0

    asyncio.run(escenario())


def test_stuck_client_does_not_grow_unbounded():
    """Un navegador que no lee (portátil suspendido, pestaña congelada) no
    puede hacer que la memoria del servidor suba sin tope."""
    async def escenario():
        sus = events.subscribe()
        try:
            for i in range(events._MAX_QUEUED * 3):
                events.publish(events.EVENT_SYNC_FINISHED, {"n": i})
            await asyncio.sleep(0)          # que corran los call_soon
            assert sus.queue.qsize() <= events._MAX_QUEUED
            # Y lo que queda es lo ÚLTIMO, no lo primero: un "recarga" viejo no
            # vale nada cuando hay otro más reciente detrás.
            ultimo = None
            while not sus.queue.empty():
                ultimo = sus.queue.get_nowait()
            assert ultimo["n"] == events._MAX_QUEUED * 3 - 1
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_publish_from_another_thread_arrives():
    """El caso real: la sincronización corre en un thread y el suscriptor vive
    en el bucle de asyncio. Es justo lo que `call_soon_threadsafe` resuelve."""
    import threading

    async def escenario():
        sus = events.subscribe()
        try:
            hilo = threading.Thread(
                target=lambda: events.publish(events.EVENT_SYNC_FINISHED, {"que": "biblioteca"}))
            hilo.start()
            hilo.join()
            aviso = await asyncio.wait_for(sus.queue.get(), timeout=2)
            assert aviso["que"] == "biblioteca"
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_dead_loop_does_not_break_live_ones():
    """Una pestaña que se fue mal deja un suscriptor con el bucle cerrado. El
    aviso tiene que seguir llegando a las demás."""
    bucle_muerto = asyncio.new_event_loop()
    asyncio.set_event_loop(bucle_muerto)
    zombi = bucle_muerto.run_until_complete(_suscribir())
    bucle_muerto.close()

    async def escenario():
        vivo = events.subscribe()
        try:
            assert events.publish(events.EVENT_SYNC_FINISHED) == 1
            assert (await asyncio.wait_for(vivo.queue.get(), timeout=2))["tipo"] == "sync-terminada"
        finally:
            events.unsubscribe(vivo)
            events.unsubscribe(zombi)

    asyncio.run(escenario())


async def _suscribir():
    return events.subscribe()


# ─────────────────────────────────────────────────────────────────────────────
# La premisa: un bus en memoria solo vale con UN proceso.
# ─────────────────────────────────────────────────────────────────────────────

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def test_still_served_with_a_single_process():
    """El bus de avisos vive en la memoria de UN proceso. Con varios workers,
    lo publicado en uno no llegaría a los clientes conectados al otro y la
    interfaz se quedaría muda a medias — un fallo que no da la cara.

    Si algún día hace falta escalar a varios workers, hay que sacar el bus
    fuera (Redis o similar) ANTES, y este test es el que avisa."""
    fuente = (RAIZ / "emuwarez_uploadrr" / "comandos" / "web.py").read_text()
    llamada = re.search(r"uvicorn\.run\((.*?)\n    \)", fuente, re.S)
    assert llamada, "no encuentro la llamada a uvicorn.run en comandos/web.py"
    assert "workers" not in llamada.group(1), (
        "comandos/web.py ahora arranca uvicorn con varios workers, y services/events.py "
        "es un bus EN MEMORIA: los avisos publicados en un proceso no llegan a "
        "los clientes conectados a otro. Saca el bus fuera antes de esto."
    )


def test_stopping_server_does_not_wait_for_event_clients(monkeypatch):
    """/api/eventos deja la conexión abierta mientras la pestaña lo esté, y
    uvicorn, al parar, espera a que se cierren todas. Sin un tope, `docker
    stop` agota el stop_grace_period y acaba en SIGKILL (código 137). El tope
    tiene que caber en los 10 s que Docker da por defecto."""
    import argparse

    import uvicorn

    from emuwarez_uploadrr import cli

    recibido = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: recibido.update(kw))
    cli.cmd_web_serve(argparse.Namespace(host="127.0.0.1", port=9494, reload=False))

    tope = recibido.get("timeout_graceful_shutdown")
    assert tope is not None, "uvicorn.run sin timeout_graceful_shutdown"
    assert 0 < tope < 10


# ─────────────────────────────────────────────────────────────────────────────
# Agrupar: para lo que ocurre a chorro (fase 2)
# ─────────────────────────────────────────────────────────────────────────────

class _Reloj:
    """Un reloj de mentira, para no dormir en los tests."""

    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def avanzar(self, s: float) -> None:
        self.t += s


def test_first_always_goes_out():
    reloj = _Reloj()
    assert events.publish_throttled("log-1", "subida-log", every=1.0, clock=reloj) is True


def test_what_follows_right_after_is_dropped():
    """El registro de una subida escupe cientos de líneas por segundo. Un aviso
    por línea convertiría el canal en una tubería de logs y saldría más caro
    que el sondeo que viene a sustituir."""
    reloj = _Reloj()
    events.publish_throttled("log-1", "subida-log", every=1.0, clock=reloj)
    for _ in range(500):
        reloj.avanzar(0.001)
        assert events.publish_throttled("log-1", "subida-log", every=1.0, clock=reloj) is False


def test_goes_out_again_after_a_while():
    reloj = _Reloj()
    events.publish_throttled("log-1", "subida-log", every=1.0, clock=reloj)
    reloj.avanzar(1.0)
    assert events.publish_throttled("log-1", "subida-log", every=1.0, clock=reloj) is True


def test_each_upload_has_its_own_count():
    """Dos subidas a la vez no pueden taparse la una a la otra."""
    reloj = _Reloj()
    assert events.publish_throttled("log-1", "subida-log", every=1.0, clock=reloj) is True
    assert events.publish_throttled("log-2", "subida-log", every=1.0, clock=reloj) is True


def test_the_one_that_goes_out_carries_what_the_others_missed():
    """Por qué se puede tirar sin miedo: el aviso no lleva estado, solo dice
    'vuelve a pedirlo'. El que sale vale por todos los que no salieron."""
    async def escenario():
        reloj = _Reloj()
        sus = events.subscribe()
        try:
            for i in range(50):
                reloj.avanzar(0.01)
                events.publish_throttled("progreso-7", events.EVENT_UPLOAD_PROGRESS,
                                          {"job_id": 7, "pct": i}, every=1.0, clock=reloj)
            await asyncio.sleep(0)
            # Uno solo, el primero; los 49 siguientes se agruparon en él. Y la
            # interfaz, al recargar, verá el 49 igualmente.
            assert sus.queue.qsize() == 1
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def _drain(sus) -> list[dict]:
    out = []
    while not sus.queue.empty():
        out.append(sus.queue.get_nowait())
    return out


def test_the_last_of_a_burst_goes_out_when_the_window_closes():
    """Without a trailing notice the final state of a burst was never published: the interface stayed on the progress
    of the window's first call until something else happened."""
    async def escenario():
        sus = events.subscribe()
        try:
            for pct in range(4):
                events.publish_throttled("progreso-7", events.EVENT_UPLOAD_PROGRESS, {"job_id": 7, "pct": pct},
                                         every=0.05)
            await asyncio.sleep(0)
            assert [m["pct"] for m in _drain(sus)] == [0]
            for _ in range(100):
                await asyncio.sleep(0.01)
                if not sus.queue.empty():
                    break
            await asyncio.sleep(0.1)  # and nothing else follows: one timer, fired once
            assert [m["pct"] for m in _drain(sus)] == [3]
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_nothing_trails_a_call_that_was_not_dropped():
    async def escenario():
        sus = events.subscribe()
        try:
            events.publish_throttled("log-1", "subida-log", {"job_id": 1}, every=0.02)
            await asyncio.sleep(0.1)
            assert len(_drain(sus)) == 1
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_a_call_after_the_window_takes_the_place_of_the_trailing_one():
    """The one that goes out on its own carries what the dropped one said: no second notice behind it."""
    async def escenario():
        reloj = _Reloj()
        sus = events.subscribe()
        try:
            events.publish_throttled("log-1", "subida-log", {"n": 1}, every=0.2, clock=reloj)
            reloj.avanzar(0.1)
            assert events.publish_throttled("log-1", "subida-log", {"n": 2}, every=0.2, clock=reloj) is False
            reloj.avanzar(0.1)
            assert events.publish_throttled("log-1", "subida-log", {"n": 3}, every=0.2, clock=reloj) is True
            await asyncio.sleep(0.3)
            assert [m["n"] for m in _drain(sus)] == [1, 3]
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_a_timer_that_cannot_start_never_reaches_the_caller(monkeypatch):
    def _sin_hilos(*_a, **_k):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(events.threading, "Timer", _sin_hilos)

    async def escenario():
        sus = events.subscribe()
        try:
            assert events.publish_throttled("log-1", "subida-log", every=1.0) is True
            # dropped: would arm the timer, and still dropped when it can't start
            assert events.publish_throttled("log-1", "subida-log", every=1.0) is False
            await asyncio.sleep(0)
            assert len(_drain(sus)) == 1
        finally:
            events.unsubscribe(sus)

    asyncio.run(escenario())


def test_a_timer_that_cannot_start_still_drops_and_logs_once(monkeypatch, caplog):
    """Under thread exhaustion the drop branch fell through to publish: every call of the window went out and logged a
    traceback. It is still dropped, and the failure is logged once per burst."""
    def _sin_hilos(*_a, **_k):
        raise RuntimeError("can't start new thread")

    async def escenario():
        reloj = _Reloj()
        sus = events.subscribe()
        try:
            assert events.publish_throttled("log-1", "subida-log", {"n": 1}, every=1.0, clock=reloj) is True
            monkeypatch.setattr(events.threading, "Timer", _sin_hilos)
            for n in (2, 3, 4):
                reloj.avanzar(0.1)
                assert events.publish_throttled("log-1", "subida-log", {"n": n}, every=1.0, clock=reloj) is False
            await asyncio.sleep(0)
            assert [m["n"] for m in _drain(sus)] == [1]
            reloj.avanzar(1.0)  # the next window publishes normally again
            assert events.publish_throttled("log-1", "subida-log", {"n": 5}, every=1.0, clock=reloj) is True
            await asyncio.sleep(0)
            assert [m["n"] for m in _drain(sus)] == [5]
        finally:
            events.unsubscribe(sus)

    with caplog.at_level("ERROR", logger=events.logger.name):
        asyncio.run(escenario())
    assert [r.getMessage() for r in caplog.records].count("fallo agrupando un aviso") == 1
