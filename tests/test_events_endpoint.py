"""GET /api/eventos, el canal abierto, y quién publica en él.

El bus por dentro está en test_events.py. Aquí, las dos cosas que solo se ven
desde fuera: que el canal esté protegido igual que el resto de la API, y que
una sincronización que termina avise de verdad, que es todo el sentido de la
fase 1.

El flujo se prueba tirando del generador a mano en vez de con `client.stream`.
No es por comodidad: la respuesta NO TERMINA nunca —esa es su gracia— y el
cliente de pruebas se queda esperando un final que no llega. Tirando del
generador se lee exactamente lo que se quiere comprobar y se cierra.
"""
from __future__ import annotations

import asyncio

import pytest

from emuwarez_uploadrr.services import events
from emuwarez_uploadrr.web.api import events as endpoint


@pytest.fixture(autouse=True)
def _sin_suscriptores():
    events.forget_all()
    yield
    events.forget_all()


class _PeticionFalsa:
    """Lo justo que el endpoint usa de Request: si el cliente sigue ahí."""

    def __init__(self, cortes: int | None = None):
        self.consultas = 0
        self._cortar_en = cortes

    async def is_disconnected(self) -> bool:
        self.consultas += 1
        return self._cortar_en is not None and self.consultas > self._cortar_en


async def _abrir(peticion) -> object:
    respuesta = await endpoint.event_stream(peticion, _={})
    return respuesta.body_iterator


async def _siguiente(flujo, timeout: float = 2.0) -> str:
    trozo = await asyncio.wait_for(flujo.__anext__(), timeout)
    return trozo.decode() if isinstance(trozo, bytes) else trozo


# ─────────────────────────── el canal ───────────────────────────

def test_stream_requires_auth(client):
    """Un canal abierto sin token sería una forma de saber cuándo alguien está
    sincronizando sin haber entrado."""
    assert client.get("/api/eventos").status_code == 401


def test_sends_heartbeat_right_after_opening():
    """El primer latido sale de inmediato a propósito: hasta que no llega algo,
    el `fetch` del cliente no resuelve y no sabría si está conectado o colgado."""
    async def escenario():
        flujo = await _abrir(_PeticionFalsa())
        assert (await _siguiente(flujo)).startswith(":")
        await flujo.aclose()

    asyncio.run(escenario())


def test_headers_keep_proxies_from_buffering_the_stream():
    async def escenario():
        respuesta = await endpoint.event_stream(_PeticionFalsa(), _={})
        assert respuesta.media_type == "text/event-stream"
        # Sin esto, un nginx por delante bufferiza y no llega nada hasta que se
        # llena su búfer. El fallo es silencioso y desconcertante.
        assert respuesta.headers.get("x-accel-buffering") == "no"
        assert respuesta.headers.get("cache-control") == "no-cache"

    asyncio.run(escenario())


def test_published_notice_goes_out_on_the_stream():
    async def escenario():
        peticion = _PeticionFalsa()
        flujo = await _abrir(peticion)
        await _siguiente(flujo)                         # el latido de bienvenida
        events.publish(events.EVENT_SYNC_FINISHED, {"que": "biblioteca"})
        trozo = await _siguiente(flujo)
        assert trozo.startswith("data: ")
        assert trozo.endswith("\n\n")                   # el fin de mensaje de SSE
        assert '"tipo": "sync-terminada"' in trozo
        assert '"que": "biblioteca"' in trozo
        await flujo.aclose()

    asyncio.run(escenario())


def test_idle_stream_sends_a_heartbeat(monkeypatch):
    """Sirve para detectar la conexión muerta y para que un proxy no corte un
    flujo que lleva mucho callado."""
    monkeypatch.setattr(endpoint, "_HEARTBEAT_S", 0.05)

    async def escenario():
        flujo = await _abrir(_PeticionFalsa())
        await _siguiente(flujo)                         # bienvenida
        assert (await _siguiente(flujo)).startswith(":")
        await flujo.aclose()

    asyncio.run(escenario())


def test_client_disconnect_releases_its_subscription(monkeypatch):
    """Un navegador cerrado no puede dejar su suscriptor y su cola vivos."""
    monkeypatch.setattr(endpoint, "_HEARTBEAT_S", 0.05)

    async def escenario():
        flujo = await _abrir(_PeticionFalsa(cortes=1))
        await _siguiente(flujo)
        assert events.listener_count() == 1
        with pytest.raises(StopAsyncIteration):         # el flujo se cierra solo
            while True:
                await _siguiente(flujo)
        assert events.listener_count() == 0

    asyncio.run(escenario())


def test_closing_the_stream_also_releases_the_subscription():
    """El otro camino: el servidor se apaga y cancela los generadores."""
    async def escenario():
        flujo = await _abrir(_PeticionFalsa())
        await _siguiente(flujo)
        assert events.listener_count() == 1
        await flujo.aclose()
        assert events.listener_count() == 0

    asyncio.run(escenario())


# ─────────────────────────── quién publica ───────────────────────────

def test_library_sync_end_publishes_a_notice(monkeypatch):
    """El gancho está en el `finally` de `_lib_sync_guard`, que es por donde
    pasan las tres formas de lanzar una sincronización (el botón, la tarea
    programada y el asistente de setup). En cualquier otro sitio se dejaría
    alguna fuera."""
    from emuwarez_uploadrr.services import library

    avisos: list[tuple] = []
    monkeypatch.setattr(library.sync, "publish",
                        lambda tipo, datos=None: avisos.append((tipo, datos)) or 0)

    with library._lib_sync_guard():
        pass

    # Desde la fase 4 el guard avisa también al EMPEZAR, para que la barra de
    # arriba aparezca sin esperar al sondeo (ver test_eventos_fases_3_y_4.py).
    assert avisos == [("sync-empezada", {"que": "biblioteca"}),
                      ("sync-terminada", {"que": "biblioteca"})]


def test_failed_sync_also_publishes_a_notice(monkeypatch):
    """Una sincronización que revienta a la mitad deja datos a medio importar,
    así que lo que hubiera cargado tampoco vale: hay que avisar igual."""
    from emuwarez_uploadrr.services import library

    avisos: list[tuple] = []
    monkeypatch.setattr(library.sync, "publish",
                        lambda tipo, datos=None: avisos.append((tipo, datos)) or 0)

    with pytest.raises(RuntimeError):
        with library._lib_sync_guard():
            raise RuntimeError("se cayó Sonarr")

    assert avisos == [("sync-empezada", {"que": "biblioteca"}),
                      ("sync-terminada", {"que": "biblioteca"})]


def test_publishing_cannot_break_a_sync():
    """La garantía que sostiene todo esto.

    El aviso se publica desde el `finally` de una sincronización, o sea desde
    dentro de algo que ya está terminando. Si `publicar` dejara escapar una
    excepción, la cortaría a medias — y encima justo al final, con el trabajo
    hecho y sin marcarlo. Así que `publicar` traga con todo y devuelve 0.
    """
    class _SuscriptorRoto:
        id = 1

        @property
        def loop(self):
            raise RuntimeError("esto no debería tumbar nada")

    events._subscribers = [_SuscriptorRoto()]
    try:
        assert events.publish(events.EVENT_SYNC_FINISHED) == 0
    finally:
        events.forget_all()
