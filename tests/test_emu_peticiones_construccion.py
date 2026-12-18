"""Cómo se construyen las peticiones a eMuwarez y cómo se recorren sus páginas.

Todo con `request_json` falso: ningún test habla con el tracker."""
from __future__ import annotations

import urllib.parse

import pytest

from emuwarez_uploadrr.integrations import cliente_unit3d, emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from tests.http_falso import respuesta as respuesta_falsa


@pytest.fixture
def pedidas(monkeypatch, limitador_emuwarez):
    """Guarda cada URL pedida y responde con lo que haya en `respuestas` (o {}); si es una
    excepción, la lanza. Las esperas del limitador no duermen: se anotan en `dormidas`."""
    registro = {"urls": [], "respuestas": [], "dormidas": limitador_emuwarez.reloj.dormidas}

    def falso(method, url, **kw):
        registro["urls"].append(url)
        respuesta = registro["respuestas"].pop(0) if registro["respuestas"] else {}
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    monkeypatch.setattr(emu, "request_json", falso)
    return registro


def _partes(url):
    p = urllib.parse.urlsplit(url)
    return p.netloc, p.path, dict(urllib.parse.parse_qsl(p.query))


def _pagina_de(url):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["page"][0]


def test_probar_conexion_pide_un_solo_torrent(pedidas):
    emu.emu_test_connection("KEY", base_url="https://t.x/")
    assert _partes(pedidas["urls"][0]) == ("t.x", "/api/torrents/filter", {"perPage": "1"})


def test_peticiones_abiertas_de_peliculas_series_y_documentales(pedidas):
    emu.emu_get_requests("KEY", base_url="https://t.x", page=3, per_page=50)
    url = pedidas["urls"][0]
    assert _partes(url)[:2] == ("t.x", "/api/requests/filter")
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query) == {
        "page": ["3"], "perPage": ["50"],
        "filled": ["0"], "category_id[]": ["1", "2", "4"],
    }


def test_por_defecto_pide_paginas_de_cien(pedidas):
    emu.emu_get_requests("KEY")
    assert _partes(pedidas["urls"][0])[2]["perPage"] == "100"


def test_detalle_de_una_peticion(pedidas):
    emu.emu_get_request_detail("KEY", 42, base_url="https://t.x")
    assert _partes(pedidas["urls"][0])[1] == "/api/requests/42"


def test_por_defecto_va_al_dominio_de_emuwarez(pedidas):
    emu.emu_get_requests("KEY")
    assert _partes(pedidas["urls"][0])[0] == urllib.parse.urlsplit(emu.EMU_BASE_URL).netloc


# --- Recorrer las páginas de peticiones ------------------------------------

def _pagina_peticiones(ids, pagina=1, ultima=1, total=None):
    return {
        "data": [{"id": i} for i in ids],
        "meta": {"current_page": pagina, "last_page": ultima, "total": len(ids) if total is None else total},
    }


def test_recorre_todas_las_paginas_sin_pausas_propias(pedidas):
    """El ritmo lo pone el limitador compartido: tres páginas caben de sobra en su minuto."""
    pedidas["respuestas"] = [
        _pagina_peticiones([1, 2], 1, 3, total=5),
        _pagina_peticiones([3, 4], 2, 3, total=5),
        _pagina_peticiones([5], 3, 3, total=5),
    ]
    filas, total = emu.emu_fetch_all_pages("KEY")
    assert [f["id"] for f in filas] == [1, 2, 3, 4, 5]
    assert total == 5
    assert [_pagina_de(u) for u in pedidas["urls"]] == ["1", "2", "3"]
    assert pedidas["dormidas"] == []


def test_una_sola_pagina_no_espera(pedidas):
    pedidas["respuestas"] = [_pagina_peticiones([1, 2])]
    assert emu.emu_fetch_all_pages("KEY") == ([{"id": 1}, {"id": 2}], 2)
    assert pedidas["dormidas"] == []


def test_sin_peticiones_abiertas_es_un_recorrido_completo_y_vacio(pedidas):
    pedidas["respuestas"] = [_pagina_peticiones([])]
    assert emu.emu_fetch_all_pages("KEY") == ([], 0)


def test_un_429_espera_un_minuto_y_repite_la_misma_pagina(pedidas):
    pedidas["respuestas"] = [IntegrationError("HTTP 429", status=429), _pagina_peticiones([1])]
    filas, _ = emu.emu_fetch_all_pages("KEY")
    assert filas == [{"id": 1}]
    assert sum(pedidas["dormidas"]) == pytest.approx(60.0)
    assert [_pagina_de(u) for u in pedidas["urls"]] == ["1", "1"]


def test_un_429_que_no_se_va_acaba_en_un_error_claro(pedidas):
    pedidas["respuestas"] = [IntegrationError("HTTP 429 en https://emu-warez.com/api/requests/filter", status=429)] * 4
    with pytest.raises(IntegrationError) as e:
        emu.emu_fetch_all_pages("KEY")
    assert str(e.value) == "eMuwarez ha limitado las peticiones; prueba en unos minutos"
    assert e.value.status == 429
    assert sum(pedidas["dormidas"]) == pytest.approx(180.0)
    assert len(pedidas["urls"]) == 4


@pytest.mark.parametrize("estado, tipo, texto", [
    (401, cliente_unit3d.JSON, "eMuwarez no acepta la API key: no es válida o ha caducado"),
    (403, cliente_unit3d.JSON, "eMuwarez rechaza la petición: la cuenta no tiene permiso (¿ratio por debajo de 1?)"),
    (403, cliente_unit3d.OTRA,
     "eMuwarez ha bloqueado la petición antes de llegar a la API (¿bloqueo de red o de la IP?)"),
    (401, cliente_unit3d.OTRA,
     "eMuwarez ha respondido 401 sin pasar por la API (¿un proxy que pide su propia autenticación?)"),
])
def test_una_clave_rechazada_para_enseguida(pedidas, estado, tipo, texto):
    pedidas["respuestas"] = [IntegrationError(f"HTTP {estado} en https://emu-warez.com/x", status=estado,
                                              tipo_respuesta=tipo)] * 2
    with pytest.raises(IntegrationError) as e:
        emu.emu_fetch_all_pages("KEY")
    assert str(e.value) == texto
    # Bearer y, una vez, con la clave en la URL (cliente_unit3d); nada más
    assert len(pedidas["urls"]) == 2 and "api_token=KEY" in pedidas["urls"][1] and pedidas["dormidas"] == []


@pytest.mark.parametrize("estado, texto", [
    (401, "eMuwarez no acepta la API key: no es válida o ha caducado"),
    (429, "eMuwarez ha limitado las peticiones; prueba en unos minutos"),
    (500, None),
])
def test_ningun_error_lleva_la_clave(monkeypatch, http_falso, estado, texto):
    """Con request_json de verdad: ni el mensaje claro ni el que pasa tal cual enseñan la clave."""
    clave = "CLAVESECRETA123"
    http_falso.responde(lambda req: respuesta_falsa(estado, json={"message": f"error con {req.url}"}))
    with pytest.raises(IntegrationError) as e:
        emu.emu_fetch_all_pages(clave)
    assert clave not in str(e.value)
    assert texto is None or str(e.value) == texto


@pytest.mark.parametrize("estado", [403, 503])
def test_la_comprobacion_anti_bot_no_es_la_clave(http_falso, estado):
    """Con request_json de verdad: la página de reto de un proxy no se repite con la clave en la URL."""
    http_falso.responde(respuesta_falsa(estado, cuerpo='<!DOCTYPE html><html><head><title>Just a moment...</title></head><body><script src="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1"></script></body></html>',
                                        headers={"Content-Type": "text/html; charset=UTF-8"}))
    with pytest.raises(IntegrationError) as e:
        emu.emu_fetch_all_pages("KEY")
    assert str(e.value) == "eMuwarez pide una comprobación anti-bot desde esta IP; la API key no se ha llegado a probar"
    assert len(http_falso.peticiones) == 1


def test_un_403_de_la_api_se_prueba_con_la_clave_en_la_url(http_falso):
    http_falso.responde(respuesta_falsa(403, json={"message": "This action is unauthorized."},
                                        headers={"Content-Type": "application/json"}))
    with pytest.raises(IntegrationError, match="ratio por debajo de 1"):
        emu.emu_fetch_all_pages("KEY")
    assert len(http_falso.peticiones) == 2


@pytest.mark.parametrize("respuesta", [[{"id": 1}], "texto", {"data": None}, {"otra": 1}])
def test_una_respuesta_que_no_se_reconoce_no_se_da_por_buena(pedidas, respuesta):
    pedidas["respuestas"] = [respuesta]
    with pytest.raises(IntegrationError, match="no se reconoce"):
        emu.emu_fetch_all_pages("KEY")


def test_mas_paginas_de_las_permitidas_es_un_error_sin_seguir_pidiendo(pedidas):
    pedidas["respuestas"] = [_pagina_peticiones([1], 1, emu.EMU_PETICIONES_MAX_PAGINAS + 1)]
    with pytest.raises(IntegrationError, match="más de"):
        emu.emu_fetch_all_pages("KEY")
    assert len(pedidas["urls"]) == 1


def test_si_el_total_cambia_a_mitad_del_recorrido_no_se_da_por_completo(pedidas):
    pedidas["respuestas"] = [_pagina_peticiones([1], 1, 2, total=3), _pagina_peticiones([2], 2, 2, total=2)]
    _, total = emu.emu_fetch_all_pages("KEY")
    assert total is None


def test_sin_meta_es_una_pagina_y_no_hay_total(pedidas):
    pedidas["respuestas"] = [{"data": [{"id": 1}]}]
    assert emu.emu_fetch_all_pages("KEY") == ([{"id": 1}], None)


# --- Catálogo de torrents ---------------------------------------------------

def _pagina(ids, last_page=1, total=None):
    return {"data": [{"id": i} for i in ids], "meta": {"last_page": last_page, "total": total or len(ids)}}


def test_catalogo_completo_hasta_una_pagina_corta(pedidas):
    pedidas["respuestas"] = [_pagina([5, 4], last_page=2, total=3), _pagina([3], last_page=2, total=3)]
    progreso = []
    out = emu.emu_fetch_all_torrents("KEY", per_page=2, progress=lambda *a: progreso.append(a))
    assert [t["id"] for t in out] == [5, 4, 3]
    assert progreso == [(1, 2, 2, 3), (2, 2, 3, 3)]
    assert [_partes(u)[2]["page"] for u in pedidas["urls"]] == ["1", "2"]


def test_una_pagina_corta_no_es_la_ultima_si_el_tracker_dice_que_hay_mas(pedidas):
    """Un tracker que limita `perPage` por debajo de lo pedido: todas sus páginas llegan cortas."""
    pedidas["respuestas"] = [_pagina([5, 4], last_page=2, total=4), _pagina([3, 2], last_page=2, total=4)]
    assert [t["id"] for t in emu.emu_fetch_all_torrents("KEY", per_page=100)] == [5, 4, 3, 2]
    assert len(pedidas["urls"]) == 2


def test_sin_last_page_una_pagina_corta_tampoco_es_la_ultima_si_el_total_dice_que_faltan(pedidas):
    pedidas["respuestas"] = [{"data": [{"id": i} for i in ids], "meta": {"total": 3}} for ids in ([5, 4], [3])]
    assert [t["id"] for t in emu.emu_fetch_all_torrents("KEY", per_page=100)] == [5, 4, 3]
    assert len(pedidas["urls"]) == 2


def test_el_incremental_sin_last_page_sigue_hasta_el_id_conocido_aunque_las_paginas_sean_cortas(pedidas):
    pedidas["respuestas"] = [{"data": [{"id": i} for i in ids], "meta": {"total": 9000}} for ids in ([9, 8], [7, 6])]
    assert [t["id"] for t in emu.emu_fetch_all_torrents("KEY", per_page=100, stop_after_id=6)] == [9, 8, 7]
    assert len(pedidas["urls"]) == 2


def test_each_page_is_compacted_as_it_arrives_and_new_only_stops_at_the_known_id(pedidas):
    pedidas["respuestas"] = [{"data": [{"id": i, "attributes": {"description": "x" * 50}} for i in ids],
                              "meta": {"total": 9000}} for ids in ([9, 8], [7, 6])]
    lotes = []

    def compact(lote):
        lotes.append([t["id"] for t in lote])
        return [{"torrent_id": str(t["id"])} for t in lote]

    out = emu.emu_fetch_all_torrents("KEY", per_page=100, stop_after_id=6, compact=compact)
    assert out == [{"torrent_id": "9"}, {"torrent_id": "8"}, {"torrent_id": "7"}]
    assert lotes == [[9, 8], [7]]  # the known id and what follows it never reach the caller


def test_el_incremental_con_margen_lee_extra_pages_tras_el_id_conocido(pedidas):
    """A torrent a moderator approved late (id 5, below the known 6) is caught by the margin."""
    pedidas["respuestas"] = [{"data": [{"id": i} for i in ids], "meta": {"total": 9000}}
                             for ids in ([9, 8], [7, 6], [5, 4], [3, 2], [1])]
    out = emu.emu_fetch_all_torrents("KEY", per_page=2, stop_after_id=6, extra_pages=1)
    assert [t["id"] for t in out] == [9, 8, 7, 6, 5, 4]
    assert len(pedidas["urls"]) == 3


def test_new_only_that_found_the_known_torrent_on_the_last_allowed_page_keeps_what_it_read(pedidas):
    pedidas["respuestas"] = [{"data": [{"id": i} for i in ids], "meta": {"total": 9000}} for ids in ([9, 8], [7, 6])]
    out = emu.emu_fetch_all_torrents("KEY", per_page=2, max_pages=2, stop_after_id=6, extra_pages=2)
    assert [t["id"] for t in out] == [9, 8, 7, 6]


def test_un_catalogo_con_mas_paginas_de_las_permitidas_no_se_da_por_completo(pedidas):
    pedidas["respuestas"] = [_pagina([4, 3], last_page=3), _pagina([2, 1], last_page=3)]
    with pytest.raises(IntegrationError, match="más de 2 páginas"):
        emu.emu_fetch_all_torrents("KEY", per_page=2, max_pages=2)


def test_un_catalogo_de_justo_max_pages_paginas_llenas_esta_completo(pedidas):
    pedidas["respuestas"] = [_pagina([4, 3], last_page=2, total=4), _pagina([2, 1], last_page=2, total=4)]
    out = emu.emu_fetch_all_torrents("KEY", per_page=2, max_pages=2)
    assert [t["id"] for t in out] == [4, 3, 2, 1]
    assert len(pedidas["urls"]) == 2


def test_catalogo_incremental_para_en_el_primer_torrent_conocido(pedidas):
    pedidas["respuestas"] = [_pagina([9, 8], last_page=5), _pagina([7, 6], last_page=5)]
    out = emu.emu_fetch_all_torrents("KEY", per_page=2, stop_after_id=7)
    assert [t["id"] for t in out] == [9, 8]
    assert len(pedidas["urls"]) == 2


def test_un_fallo_del_progreso_no_corta_la_descarga(pedidas):
    pedidas["respuestas"] = [_pagina([1])]

    def roto(*a):
        raise RuntimeError("barra rota")

    assert [t["id"] for t in emu.emu_fetch_all_torrents("KEY", progress=roto)] == [1]


def test_el_catalogo_se_pide_ordenado_por_fecha_de_creacion(pedidas):
    """PET-5: sin orden explícito UNIT3D usa bumped_at y un torrent resubido cortaba el recorrido incremental."""
    pedidas["respuestas"] = [_pagina([3, 2, 1])]
    emu.emu_fetch_all_torrents("KEY")
    consulta = _partes(pedidas["urls"][0])[2]
    assert (consulta["sortField"], consulta["sortDirection"]) == ("created_at", "desc")


def test_si_el_tracker_rechaza_el_orden_se_sigue_sin_el(pedidas):
    """El orden no se ha podido probar contra el tracker real: si lo rechaza, la sincronización no puede quedarse sin ir."""
    pedidas["respuestas"] = [IntegrationError("HTTP 422", status=422), _pagina([3, 2, 1])]
    assert [t["id"] for t in emu.emu_fetch_all_torrents("KEY")] == [3, 2, 1]
    con, sin = (_partes(u)[2] for u in pedidas["urls"])
    assert "sortField" in con and "sortField" not in sin


def test_un_fallo_que_no_es_del_orden_no_se_reintenta_sin_el(pedidas):
    pedidas["respuestas"] = [IntegrationError("HTTP 401", status=401)] * 2
    with pytest.raises(IntegrationError):
        emu.emu_fetch_all_torrents("KEY")
    assert len(pedidas["urls"]) == 2 and all("sortField" in u for u in pedidas["urls"])  # Bearer y en la URL


def test_el_recorrido_incremental_no_sigue_sin_orden(pedidas):
    """Sin orden, un torrent antiguo resubido saldría el primero y cortaría el recorrido: el incremental falla."""
    pedidas["respuestas"] = [IntegrationError("HTTP 422", status=422), _pagina([9, 8, 7])]
    with pytest.raises(IntegrationError):
        emu.emu_fetch_all_torrents("KEY", stop_after_id=5)
    assert len(pedidas["urls"]) == 1
