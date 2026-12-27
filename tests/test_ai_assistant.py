"""The optional AI assistant: the two chat adapters against recorded answers (OpenAI-style and Anthropic's Messages
API, with their failures), its settings, and the manual-folder pass that asks it about names TMDb couldn't place.
Every HTTP call goes to the fake server (`http_falso`); TMDb is a fake too."""
from __future__ import annotations

import json

import pytest

from emuwarr.database import connect, init_db
from emuwarr.integrations import ai_chat, tmdb
from emuwarr.integrations.base import IntegrationError
from emuwarr.services import ai_assistant, library, media_info_service, scheduler
from emuwarr.services.instances import add_instance, get_instance
from emuwarr.services.library import carpeta
from emuwarr.services.settings import set_setting_canonical
from tests.http_falso import respuesta, tiempo_agotado

OLLAMA = ai_chat.Provider(ai_chat.OPENAI_CHAT, "http://ollama:11434/v1", "qwen3:8b")
CLAUDE = ai_chat.Provider(ai_chat.ANTHROPIC_MESSAGES, "", "claude-haiku-5-5", api_key="sk-ant-secreta")
GUESS = {"title": "The Good, the Bad and the Ugly", "original_title": "Il buono, il brutto, il cattivo",
         "year": 1966, "type": "movie", "season": None, "episodes": [], "confidence": 0.9}


def _openai(content) -> dict:
    """A recorded OpenAI-style /chat/completions answer (Ollama's shape)."""
    return {"id": "chatcmpl-1", "object": "chat.completion", "model": "qwen3:8b",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160}}


def _anthropic(text, stop_reason="end_turn") -> dict:
    """A recorded Messages API answer."""
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": text}] if text is not None else [],
            "stop_reason": stop_reason, "usage": {"input_tokens": 120, "output_tokens": 40}}


@pytest.fixture(autouse=True)
def _sin_memoria_de_razonamiento():
    ai_chat._NEEDS_REASONING_BODY.clear()
    yield
    ai_chat._NEEDS_REASONING_BODY.clear()


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------

def test_endpoint_de_cada_api():
    assert ai_chat.endpoint(OLLAMA) == "http://ollama:11434/v1/chat/completions"
    assert ai_chat.endpoint(ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://x/v1/chat/completions/", "m")) == \
        "https://x/v1/chat/completions"
    assert ai_chat.endpoint(CLAUDE) == "https://api.anthropic.com/v1/messages"
    assert ai_chat.endpoint(ai_chat.Provider(ai_chat.ANTHROPIC_MESSAGES, "https://proxy/v1", "m")) == \
        "https://proxy/v1/messages"
    assert ai_chat.endpoint(ai_chat.Provider(ai_chat.ANTHROPIC_MESSAGES, "https://p/v1/messages", "m")) == \
        "https://p/v1/messages"
    with pytest.raises(IntegrationError):
        ai_chat.endpoint(ai_chat.Provider(ai_chat.OPENAI_CHAT, "", "m"))


def test_openai_chat_responde(http_falso):
    http_falso.responde(respuesta(200, json=_openai("hola")))
    assert ai_chat.complete(OLLAMA, "sys", "user") == "hola"
    pedida = http_falso.ultima
    assert str(pedida.url) == "http://ollama:11434/v1/chat/completions"
    assert "authorization" not in pedida.headers  # a local server without a key gets none
    cuerpo = json.loads(pedida.content)
    assert cuerpo["model"] == "qwen3:8b" and cuerpo["stream"] is False
    assert cuerpo["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]


def test_openai_chat_con_clave_y_respuesta_por_partes(http_falso):
    http_falso.responde(respuesta(200, json=_openai([{"type": "text", "text": "ho"}, {"type": "text", "text": "la"}])))
    p = ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://openrouter.ai/api/v1", "m", api_key="sk-or-1")
    assert ai_chat.complete(p, "s", "u") == "hola"
    assert http_falso.ultima.headers["authorization"] == "Bearer sk-or-1"


def test_anthropic_messages_responde(http_falso):
    http_falso.responde(respuesta(200, json=_anthropic("hola")))
    assert ai_chat.complete(CLAUDE, "sys", "user") == "hola"
    pedida = http_falso.ultima
    assert str(pedida.url) == "https://api.anthropic.com/v1/messages"
    assert pedida.headers["x-api-key"] == "sk-ant-secreta"
    assert pedida.headers["anthropic-version"] == ai_chat.ANTHROPIC_VERSION
    cuerpo = json.loads(pedida.content)
    assert cuerpo["system"] == "sys" and cuerpo["messages"] == [{"role": "user", "content": "user"}]
    # The pinned API version rejects sampling parameters: none is sent.
    assert not {"temperature", "top_p", "top_k"} & set(cuerpo)


@pytest.mark.parametrize("proveedor,cuerpo", [
    (OLLAMA, {"error": {"message": "invalid api key"}}),
    (CLAUDE, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}),
])
def test_clave_rechazada_no_se_reintenta(http_falso, proveedor, cuerpo):
    http_falso.responde(respuesta(401, json=cuerpo))
    with pytest.raises(IntegrationError) as exc:
        ai_chat.complete(proveedor, "s", "u")
    assert exc.value.status == 401 and len(http_falso.peticiones) == 1
    assert "sk-ant-secreta" not in str(exc.value)


@pytest.mark.parametrize("proveedor,cuerpo", [
    (OLLAMA, {"error": {"message": "Rate limit exceeded", "code": 429}}),
    (CLAUDE, {"type": "error", "error": {"type": "rate_limit_error", "message": "rate limited"}}),
])
def test_cuota_agotada_no_se_reintenta(http_falso, proveedor, cuerpo):
    http_falso.responde(respuesta(429, json=cuerpo))
    with pytest.raises(IntegrationError) as exc:
        ai_chat.complete(proveedor, "s", "u")
    assert exc.value.status == 429 and len(http_falso.peticiones) == 1


@pytest.mark.parametrize("proveedor", [OLLAMA, CLAUDE])
def test_tiempo_agotado(http_falso, proveedor):
    http_falso.responde(tiempo_agotado())
    with pytest.raises(IntegrationError):
        ai_chat.complete(proveedor, "s", "u")


def test_un_error_del_servidor_se_prueba_una_vez_mas(http_falso):
    http_falso.responde(respuesta(529, json={"type": "error", "error": {"type": "overloaded_error"}}),
                        respuesta(200, json=_anthropic("ya")))
    assert ai_chat.complete(CLAUDE, "s", "u") == "ya"
    assert len(http_falso.peticiones) == 2
    http_falso.peticiones.clear()
    http_falso.responde(respuesta(500, json={}))
    with pytest.raises(IntegrationError):
        ai_chat.complete(OLLAMA, "s", "u")
    assert len(http_falso.peticiones) == 2  # only one retry


@pytest.mark.parametrize("proveedor,cuerpo", [
    (OLLAMA, _openai("")),
    (OLLAMA, {"choices": []}),
    (OLLAMA, {"choices": {"bad": 1}}),
    (OLLAMA, {"choices": [{"message": "oops"}]}),
    (CLAUDE, _anthropic(None, stop_reason="refusal")),
    (CLAUDE, _anthropic(None)),
])
def test_sin_texto_es_un_error(http_falso, proveedor, cuerpo):
    http_falso.responde(respuesta(200, json=cuerpo))
    with pytest.raises(IntegrationError):
        ai_chat.complete(proveedor, "s", "u")


def test_tipo_o_modelo_que_faltan():
    with pytest.raises(IntegrationError):
        ai_chat.complete(ai_chat.Provider("otro", "http://x", "m"), "s", "u")
    with pytest.raises(IntegrationError):
        ai_chat.complete(ai_chat.Provider(ai_chat.OPENAI_CHAT, "http://x", " "), "s", "u")


# ---------------------------------------------------------------------------
# Answer and path
# ---------------------------------------------------------------------------

def test_la_respuesta_del_modelo():
    guess = ai_assistant.parse_answer("```json\n" + json.dumps(GUESS) + "\n```")
    assert (guess.title, guess.year, guess.type, guess.confidence) == ("The Good, the Bad and the Ugly", 1966,
                                                                       "movie", 0.9)
    serie = ai_assistant.parse_answer('Claro: {"title": "Shogun", "type": "tv", "season": "1", "episodes": [1, "x", 2],'
                                      ' "year": 3000, "confidence": 7}')
    assert (serie.type, serie.season, serie.episodes, serie.year, serie.confidence) == ("series", 1, [1, 2], None, 1.0)
    # A field that makes no sense is dropped, not the whole guess.
    assert ai_assistant.parse_answer('{"title": "x", "year": "pronto"}').year is None


@pytest.mark.parametrize("texto", ["", "no lo sé", "{roto", '{"title": ""}', '["Shogun"]', '{"year": 2020}'])
def test_una_respuesta_que_no_es_el_json_pedido_se_ignora(texto):
    assert ai_assistant.parse_answer(texto) is None


def test_solo_rutas_relativas():
    assert ai_assistant.safe_relative_path("Pelis\\Uno/./dos.mkv") == "Pelis/Uno/dos.mkv"
    for mala in ("/data/media/x.mkv", "C:/media/x.mkv", "c:\\x.mkv", "../fuera.mkv", "a/../../b", ""):
        with pytest.raises(ValueError):
            ai_assistant.safe_relative_path(mala)


# ---------------------------------------------------------------------------
# Settings and API
# ---------------------------------------------------------------------------

@pytest.fixture
def db(isolated_db):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    yield c
    c.close()


def test_apagado_por_defecto(db):
    st = ai_assistant.status(db)
    assert st["enabled"] is False and st["api_type"] == ai_chat.OPENAI_CHAT and not st["api_key_configured"]
    assert ai_assistant.provider(db) is None


def test_guardar_valida_antes_de_escribir(db):
    with pytest.raises(ValueError):
        ai_assistant.save(db, enabled=True)  # no model, no URL
    with pytest.raises(ValueError):
        ai_assistant.save(db, api_type="otro")
    for url in ("ftp://x", "http://user:pw@x", "http://", "http://x:puerto", "http://x/ a"):
        with pytest.raises(ValueError):
            ai_assistant.save(db, base_url=url)
    with pytest.raises(ValueError):
        ai_assistant.save(db, model="m" * 201)
    with pytest.raises(ValueError):
        ai_assistant.save(db, api_key="con espacio")
    assert ai_assistant.status(db)["model"] == "" and not ai_assistant.is_enabled(db)
    # Claude needs no URL: the default one is used.
    ai_assistant.save(db, enabled=True, api_type=ai_chat.ANTHROPIC_MESSAGES, model="claude-haiku-5-5",
                      api_key="sk-ant-secreta")
    p = ai_assistant.provider(db)
    assert (p.api_type, p.model, p.api_key) == (ai_chat.ANTHROPIC_MESSAGES, "claude-haiku-5-5", "sk-ant-secreta")
    st = ai_assistant.status(db)
    assert st["api_key_configured"] and "sk-ant-secreta" not in json.dumps(st)
    ai_assistant.save(db, api_key="")  # empty keeps it
    assert ai_assistant.provider(db).api_key == "sk-ant-secreta"
    ai_assistant.save(db, clear_key=True)
    assert ai_assistant.provider(db).api_key is None


def test_la_clave_es_un_secreto(db):
    from emuwarr.services import settings
    assert "ai.api_key" in settings._OTROS_SECRETOS


def test_api_del_asistente(client, auth_headers, http_falso):
    assert client.get("/api/ai").status_code == 401
    r = client.get("/api/ai", headers=auth_headers)
    assert r.status_code == 200 and r.json()["enabled"] is False
    r = client.post("/api/ai/test", headers=auth_headers)
    assert r.json()["ok"] is False and not http_falso.peticiones
    r = client.put("/api/ai", headers=auth_headers, json={"base_url": "http://u:clave-en-url@x"})
    assert r.status_code == 422 and "clave-en-url" not in r.text
    r = client.put("/api/ai", headers=auth_headers, json={
        "enabled": True, "api_type": "openai-chat", "base_url": "http://ollama:11434/v1", "model": "qwen3:8b",
        "api_key": "sk-local-1"})
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True and "sk-local-1" not in r.text
    assert "sk-local-1" not in client.get("/api/ai", headers=auth_headers).text
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    r = client.post("/api/ai/test", headers=auth_headers)
    assert r.json() == {"ok": True, "message": f"El modelo responde: «{TITULO}» (1966)."}
    enviado = json.loads(http_falso.ultima.content)["messages"][1]["content"]
    assert enviado == "Path: " + ai_assistant.TEST_PATH
    http_falso.responde(respuesta(200, json=_openai("no sé qué es")))
    assert client.post("/api/ai/test", headers=auth_headers).json()["ok"] is False
    http_falso.responde(respuesta(401, json={"error": "bad key"}))
    r = client.post("/api/ai/test", headers=auth_headers).json()
    assert r["ok"] is False and "sk-local-1" not in r["message"]


# ---------------------------------------------------------------------------
# Manual folders
# ---------------------------------------------------------------------------

RARO = "Pelis/xq7.rarisimo.2019.mkv"
TITULO = "The Good, the Bad and the Ugly"


@pytest.fixture
def raiz(tmp_path):
    r = tmp_path / "manual"
    r.mkdir()
    return r


@pytest.fixture
def conn(db, tmp_path):
    set_setting_canonical(db, "library.additional_roots", json.dumps([str(tmp_path)]))
    set_setting_canonical(db, "tmdb.api_key", "clave-tmdb")
    db.commit()
    return db


@pytest.fixture
def tmdb_falso(monkeypatch):
    """TMDb knows only the film the model guesses; the file's own name finds nothing."""
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda ruta: {"video_codec": "H.264", "audio_codec": "AAC", "audio_languages": "ESP"})
    hechas = []

    def buscar(kind, query, *, year=None, conn=None, **_):
        hechas.append((kind, query, year))
        if kind == "movie" and query in (TITULO, "Il buono, il brutto, il cattivo"):
            return [{"id": 429, "title": TITULO, "original_title": "Il buono, il brutto, il cattivo",
                     "release_date": "1966-12-23"}]
        return []

    monkeypatch.setattr(tmdb, "search", buscar)
    monkeypatch.setattr(carpeta, "BUSQUEDAS_POR_ESCANEO", 0)
    return hechas


def _escanear(conn, raiz, *rutas):
    for rel in rutas:
        fichero = raiz / rel
        fichero.parent.mkdir(parents=True, exist_ok=True)
        fichero.write_bytes(b"x" * 10)
    instancia = get_instance(conn, add_instance(conn, "carpeta", "Manual", str(raiz), ""))
    library.sync_instance(conn, instancia)
    return instancia


def _peli(conn) -> dict:
    fila = conn.execute("SELECT * FROM library_items WHERE item_type = 'movie'").fetchone()
    return {**dict(fila), "raw": json.loads(fila["raw_json"])}


def _encender(conn):
    ai_assistant.save(conn, enabled=True, api_type=ai_chat.OPENAI_CHAT, base_url="http://ollama:11434/v1",
                      model="qwen3:8b")


def test_apagado_no_pregunta_nada(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["sugeridas_ia"] == 0 and not http_falso.peticiones
    assert carpeta.contar_para_ia(conn) == 1
    assert carpeta.identificar_pendientes(conn, pausa=0)["estado"] == "nada"


def test_identification_resumes_when_the_library_folder_is_allowed_again(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    carpeta.identificar_pendientes(conn, pausa=0)
    _encender(conn)
    set_setting_canonical(conn, "library.additional_roots", "[]")
    conn.commit()
    carpeta.identificar_pendientes(conn, pausa=0)
    assert not http_falso.peticiones and carpeta.contar_para_ia(conn) == 0
    assert carpeta.nada_que_identificar(conn)
    set_setting_canonical(conn, "library.additional_roots", json.dumps([str(raiz)]))
    conn.commit()
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    assert carpeta.identificar_pendientes(conn, pausa=0)["sugeridas_ia"] == 1


def test_blocked_titles_do_not_take_the_next_folders_batch(conn, raiz, tmdb_falso, http_falso, monkeypatch):
    monkeypatch.setattr(carpeta, "IA_POR_PASADA", 1)
    _escanear(conn, raiz, RARO)
    second = raiz.parent / "second"
    second.mkdir()
    (second / "Otra.2025.mkv").write_bytes(b"movie")
    instance = get_instance(conn, add_instance(conn, "carpeta", "Second", str(second), ""))
    library.sync_instance(conn, instance)
    carpeta.identificar_pendientes(conn, pausa=0)
    assert carpeta.contar_para_ia(conn) == 2
    set_setting_canonical(conn, "library.additional_roots", json.dumps([str(second)]))
    conn.commit()
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    result = carpeta.identificar_pendientes(conn, pausa=0)
    assert (result["sugeridas_ia"], result["quedan_ia"]) == (1, 0)
    assert len(http_falso.peticiones) == 1
    assert json.loads(http_falso.ultima.content)["messages"][1]["content"] == "Path: Otra.2025.mkv"


def test_la_ia_deja_una_sugerencia_que_no_se_confirma_en_bloque(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    carpeta.identificar_pendientes(conn, pausa=0)  # TMDb finds nothing by the name
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert (r["estado"], r["sugeridas_ia"], r["quedan_ia"], r["error_ia"]) == ("hecha", 1, 0, None)
    # Only the path relative to the folder leaves the machine.
    enviado = json.loads(http_falso.ultima.content)["messages"][1]["content"]
    assert enviado == "Path: " + RARO and str(raiz) not in http_falso.ultima.content.decode()
    peli = _peli(conn)
    assert peli["tmdb_id"] is None
    # Kept apart from the name-based suggestion: an older version reading this database can't confirm it in bulk.
    assert peli["raw"].get("sugerencia") is None
    assert peli["raw"]["sugerencia_ia"]["tmdb_id"] == "429" and peli["raw"]["sugerencia_ia"]["origen"] == "ia"
    assert peli["raw"]["ia"]["estado"] == "sugerida"
    assert carpeta.sugerencia_de(peli)["origen"] == "ia"
    # «Confirmar las sugeridas» leaves it for the user.
    assert carpeta.identificar_sugeridas(conn) == 0
    assert _peli(conn)["tmdb_id"] is None
    # Asked once: the next pass doesn't ask again.
    http_falso.peticiones.clear()
    assert carpeta.identificar_pendientes(conn, pausa=0)["estado"] == "nada" and not http_falso.peticiones


def test_una_respuesta_inutil_se_marca_y_no_se_repite(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai("Creo que es una película del oeste.")))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["sugeridas_ia"] == 0 and r["quedan_ia"] == 0
    peli = _peli(conn)
    assert peli["raw"]["ia"] == {"estado": "sin_respuesta", "ruta": RARO} and not peli["raw"].get("sugerencia_ia")


def test_lo_que_tmdb_no_tiene_queda_sin_ficha(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps({"title": "Nada Parecido", "year": 2019}))))
    carpeta.identificar_pendientes(conn, pausa=0)
    peli = _peli(conn)
    assert peli["raw"]["ia"]["estado"] == "sin_ficha" and not peli["raw"].get("sugerencia_ia")


def test_un_proveedor_que_falla_para_sin_marcar(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    http_falso.responde(respuesta(429, json={"error": "quota"}))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["sugeridas_ia"] == 0 and r["error_ia"] and r["quedan_ia"] == 2
    assert len(http_falso.peticiones) == 1  # it stopped at the first failure
    assert all("ia" not in json.loads(f["raw_json"]) for f in conn.execute("SELECT raw_json FROM library_items"))
    # The task says so and waits for its usual interval instead of retrying in a minute.
    http_falso.responde(respuesta(429, json={"error": "quota"}))
    estado, resumen, reintento = scheduler._run_identificar_carpetas(conn)
    assert estado == "completed" and reintento is None
    assert resumen.endswith(" Sugerencias de IA: 0; quedan 2 por preguntar. (la IA ha fallado: "
                            + carpeta.identificar_pendientes(conn, pausa=0)["error_ia"] + ")")


def test_la_tarea_cuenta_las_sugerencias(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    estado, resumen, reintento = scheduler._run_identificar_carpetas(conn)
    assert (estado, reintento) == ("completed", None)
    assert resumen == ("0 identificados por su id, 1 con propuesta de TMDb; quedan 0 por buscar "
                       "Sugerencias de IA: 1; quedan 0 por preguntar.")


def test_ids_nuevos_borran_la_marca_de_la_ia():
    raw = {"candidatos": [], "ia": {"estado": "sin_respuesta"}}
    assert carpeta._anotar_ids(raw, {}, {"tmdb": "2"}) is True
    assert "ia" not in raw and "candidatos" not in raw and raw["ids"] == {"tmdb": "2"}


def test_un_400_de_openai_se_prueba_como_modelo_de_razonamiento(http_falso):
    http_falso.responde(respuesta(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'"}}),
                        respuesta(200, json=_openai("hola")))
    p = ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://api.openai.com/v1", "razonador", api_key="sk-1")
    assert ai_chat.complete(p, "s", "u") == "hola"
    primero, segundo = (json.loads(r.content) for r in http_falso.peticiones)
    assert "temperature" in primero and "max_tokens" in primero
    assert "temperature" not in segundo and "max_tokens" not in segundo
    assert segundo["max_completion_tokens"] == ai_chat.MAX_TOKENS


def test_sin_reintento_si_no_hay_tiempo(http_falso):
    http_falso.responde(respuesta(503, json={}))
    with pytest.raises(IntegrationError):
        ai_chat.complete(OLLAMA, "s", "u", retry=False)
    assert len(http_falso.peticiones) == 1


def test_la_respuesta_de_un_modelo_que_razona():
    texto = ('<think>El formato es {"title": "ejemplo", "year": 2000}; el nombre lleva 1966…</think>\n'
             + json.dumps(GUESS))
    assert ai_assistant.parse_answer(texto).title == TITULO
    # Of two objects, the last one with a title (the answer after an example).
    dos = '{"title": "Ejemplo", "year": 2000} y la respuesta: ' + json.dumps(GUESS) + " {sin json}"
    assert ai_assistant.parse_answer(dos).year == 1966


@pytest.mark.parametrize("fallos", [
    [respuesta(200, json=_openai(""))],
    # A content filter's 400, also with the reasoning models' body.
    [respuesta(400, json={"error": {"message": "content filtered"}})] * 2,
])
def test_un_fallo_de_una_pregunta_marca_ese_titulo_y_sigue(conn, raiz, tmdb_falso, http_falso, fallos):
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    http_falso.responde(*fallos, respuesta(200, json=_openai(json.dumps(GUESS))))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["error_ia"] is None and r["sugeridas_ia"] == 1 and r["quedan_ia"] == 0
    estados = sorted(json.loads(f["raw_json"])["ia"]["estado"] for f in conn.execute(
        "SELECT raw_json FROM library_items WHERE item_type = 'movie'"))
    assert estados == ["sin_respuesta", "sugerida"]


def test_un_modelo_de_razonamiento_contesta_dentro_de_una_pasada(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO)
    ai_assistant.save(conn, enabled=True, api_type=ai_chat.OPENAI_CHAT, base_url="https://api.openai.com/v1",
                      model="o-razonador", api_key="sk-1")
    http_falso.responde(respuesta(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'"}}),
                        respuesta(200, json=_openai(json.dumps(GUESS))))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert (r["sugeridas_ia"], r["error_ia"]) == (1, None)
    assert _peli(conn)["raw"]["ia"]["estado"] == "sugerida"


def test_un_fallo_de_tmdb_tras_la_ia_para_como_fallo_de_tmdb(conn, raiz, tmdb_falso, http_falso, monkeypatch):
    _escanear(conn, raiz, RARO)
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))

    def caido(kind, query, **_):
        if query != TITULO:  # the file's own name, before the AI: nothing found
            return []
        raise IntegrationError("TMDb no contesta: https://api.themoviedb.org/3/search/movie?api_key=clave-tmdb",
                               status=503)

    monkeypatch.setattr(tmdb, "search", caido)
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["error_ia"] is None and r["parada"] == "tmdb"
    assert r["error"] and "clave-tmdb" not in r["error"]
    assert "ia" not in _peli(conn)["raw"]  # not marked: asked again next pass


def test_la_pregunta_cabe_en_el_tiempo_que_queda(conn, raiz, tmdb_falso, monkeypatch):
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    llamadas = []

    def adivina(p, ruta, *, timeout, retry, budget):
        llamadas.append((timeout, retry, budget))
        return None

    monkeypatch.setattr(ai_assistant, "guess_name", adivina)
    ahora = [0.0]

    def reloj():
        ahora[0] += 10
        return ahora[0]

    # Each look at the clock is 10 s later: the first title gets what is left, the second no longer fits.
    carpeta.identificar_pendientes(conn, pausa=0, segundos=75, reloj=reloj)
    assert len(llamadas) == 1
    timeout, retry, budget = llamadas[0]
    # 35 s left: TMDb keeps its 10, the model gets the rest, its margin included.
    assert budget == 25 and timeout + 5 <= budget and retry is False


def test_no_sigue_redirecciones_con_la_clave(http_falso):
    http_falso.responde(respuesta(307, headers={"location": "https://otro.example/v1/messages"}),
                        respuesta(200, json=_anthropic("hola")))
    with pytest.raises(IntegrationError):
        ai_chat.complete(CLAUDE, "s", "u")
    assert len(http_falso.peticiones) == 1


def test_sin_reintento_un_400_aun_prueba_el_cuerpo_de_razonamiento_y_lo_recuerda(http_falso):
    # Not a retry but another request: a pass (retry=False) still reaches a reasoning model.
    p = ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://api.openai.com/v1", "razonador-2", api_key="sk-1")
    http_falso.responde(respuesta(400, json={}), respuesta(200, json=_openai("hola")))
    assert ai_chat.complete(p, "s", "u", retry=False) == "hola"
    assert len(http_falso.peticiones) == 2
    # The next call goes straight to that body.
    http_falso.peticiones.clear()
    http_falso.responde(respuesta(200, json=_openai("otra")))
    assert ai_chat.complete(p, "s", "u", retry=False) == "otra"
    assert len(http_falso.peticiones) == 1 and "temperature" not in json.loads(http_falso.ultima.content)


def test_un_5xx_y_luego_un_400_aun_prueba_el_cuerpo_de_razonamiento(http_falso):
    p = ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://api.openai.com/v1", "razonador-3", api_key="sk-1")
    http_falso.responde(respuesta(503, json={}), respuesta(400, json={}), respuesta(200, json=_openai("hola")))
    assert ai_chat.complete(p, "s", "u") == "hola"
    assert len(http_falso.peticiones) == 3


def test_un_servidor_que_vuelve_al_cuerpo_normal_se_olvida(http_falso):
    p = ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://api.openai.com/v1", "cambiado", api_key="sk-1")
    ai_chat._NEEDS_REASONING_BODY.add((p.api_type, ai_chat.endpoint(p), p.model))
    http_falso.responde(respuesta(400, json={}), respuesta(200, json=_openai("hola")))
    assert ai_chat.complete(p, "s", "u", retry=False) == "hola"
    primero, segundo = (json.loads(r.content) for r in http_falso.peticiones)
    assert "temperature" not in primero and "temperature" in segundo
    assert not ai_chat._NEEDS_REASONING_BODY


def test_un_400_que_sigue_con_el_otro_cuerpo_no_se_recuerda(http_falso):
    p = ai_chat.Provider(ai_chat.OPENAI_CHAT, "https://api.openai.com/v1", "filtrado", api_key="sk-1")
    http_falso.responde(respuesta(400, json={}), respuesta(400, json={}))
    with pytest.raises(IntegrationError):
        ai_chat.complete(p, "s", "u", retry=False)
    assert len(http_falso.peticiones) == 2
    assert not any(k[2] == "filtrado" for k in ai_chat._NEEDS_REASONING_BODY)


@pytest.mark.parametrize("proveedor,cuerpo", [
    (OLLAMA, {"choices": [{"message": {"content": "<think>mucho"}, "finish_reason": "length"}]}),
    (CLAUDE, {**_anthropic("<think>mucho"), "stop_reason": "max_tokens"}),
])
def test_una_respuesta_cortada_es_un_fallo_del_proveedor(http_falso, proveedor, cuerpo):
    http_falso.responde(respuesta(200, json=cuerpo))
    with pytest.raises(IntegrationError) as exc:
        ai_chat.complete(proveedor, "s", "u")
    assert not isinstance(exc.value, ai_chat.NoAnswer)


@pytest.mark.parametrize("proveedor,cuerpo", [
    (CLAUDE, {"content": [{"type": "text", "text": None}], "stop_reason": "end_turn"}),
    (CLAUDE, {"content": "texto", "stop_reason": "end_turn"}),
    (OLLAMA, {"choices": [{"message": {"content": [{"type": "text", "text": None}]}}]}),
    (OLLAMA, ["no", "es", "un", "objeto"]),
])
def test_una_respuesta_mal_formada_no_rompe_nada(http_falso, proveedor, cuerpo):
    http_falso.responde(respuesta(200, json=cuerpo))
    with pytest.raises(ai_chat.NoAnswer):
        ai_chat.complete(proveedor, "s", "u")


def test_cambiar_de_servidor_olvida_la_clave(db):
    ai_assistant.save(db, api_type=ai_chat.OPENAI_CHAT, base_url="https://openrouter.ai/api/v1", model="m",
                      api_key="sk-or-1")
    ai_assistant.save(db, model="otro")  # same server: kept
    assert ai_assistant._provider(db).api_key == "sk-or-1"
    ai_assistant.save(db, base_url="https://openrouter.ai/api/v1")
    assert ai_assistant._provider(db).api_key == "sk-or-1"
    ai_assistant.save(db, base_url="https://otro.example/v1")
    assert ai_assistant._provider(db).api_key is None
    ai_assistant.save(db, base_url="https://tercero.example/v1", api_key="sk-nueva")  # typed with the new URL
    assert ai_assistant._provider(db).api_key == "sk-nueva"
    ai_assistant.save(db, api_type=ai_chat.ANTHROPIC_MESSAGES)
    assert ai_assistant._provider(db).api_key is None


def test_una_sincronizacion_a_media_pasada_cuenta_lo_sugerido(conn, raiz, tmdb_falso, http_falso, monkeypatch):
    from emuwarr.services.library.sync import SyncAlreadyRunning
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    real = carpeta._sugerir_con_ia
    veces = []

    def segunda_sincroniza(*a, **k):
        veces.append(1)
        if len(veces) == 2:
            raise SyncAlreadyRunning()
        return real(*a, **k)

    monkeypatch.setattr(carpeta, "_sugerir_con_ia", segunda_sincroniza)
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert (r["sugeridas_ia"], r["parada"]) == (1, "sincronizacion")


def test_otros_ids_vuelven_a_preguntar():
    raw = {"ids": {"tmdb": "1"}, "ia": {"estado": "sugerida"}, "sugerencia_ia": {"tmdb_id": "2", "origen": "ia"}}
    carpeta._anotar_ids(raw, {"ids": {"tmdb": "1"}}, {})
    # Its suggestion goes with its answer: nothing is left that would keep the title from being asked again.
    assert "ia" not in raw and "sugerencia_ia" not in raw


def test_un_episodio_desbordado_no_tumba_la_respuesta():
    guess = ai_assistant.parse_answer('{"title": "Shogun", "episodes": [1e999, 2]}')
    assert guess.title == "Shogun" and guess.episodes == [2]


def test_el_cambio_de_cuerpo_respeta_el_presupuesto(http_falso, monkeypatch):
    # The 400 comes back late: no time is left for the reasoning body within the budget.
    reloj = iter([0.0, 30.0])
    monkeypatch.setattr(ai_chat.time, "monotonic", lambda: next(reloj))
    http_falso.responde(respuesta(400, json={}), respuesta(200, json=_openai("hola")))
    with pytest.raises(IntegrationError):
        ai_chat.complete(OLLAMA, "s", "u", timeout=30, retry=False, budget=35)
    assert len(http_falso.peticiones) == 1


def test_ajustes_de_una_sola_lectura(db):
    from emuwarr.services.settings import read_settings
    set_setting_canonical(db, "ai.model", "m")
    assert read_settings(db, ["ai.model", "ai.base_url"]) == {"ai.model": "m", "ai.base_url": None}


def test_un_402_para_la_pasada_sin_marcar(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    http_falso.responde(respuesta(402, json={"error": {"message": "insufficient credits"}}))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["error_ia"] and r["quedan_ia"] == 2 and len(http_falso.peticiones) == 1
    assert all("ia" not in json.loads(f["raw_json"]) for f in conn.execute("SELECT raw_json FROM library_items"))


def test_apagarlo_a_media_pasada_no_pregunta_mas(conn, raiz, tmdb_falso, monkeypatch):
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    llamadas = []

    def adivina(p, ruta, **_):
        llamadas.append(ruta)
        ai_assistant.save(conn, enabled=False)  # the user turns it off while the model answers
        return None

    monkeypatch.setattr(ai_assistant, "guess_name", adivina)
    carpeta.identificar_pendientes(conn, pausa=0)
    assert len(llamadas) == 1


def test_sin_tiempo_para_tmdb_queda_sin_marcar(conn, raiz, tmdb_falso, monkeypatch):
    _escanear(conn, raiz, RARO)
    carpeta.identificar_pendientes(conn, pausa=0)  # TMDb finds nothing by the name
    _encender(conn)
    monkeypatch.setattr(ai_assistant, "guess_name", lambda *a, **k: ai_assistant.NameGuess.model_validate(GUESS))
    fila = dict(conn.execute(f"SELECT li.id, li.item_type, li.title, li.path, i.url {carpeta._SQL_PARA_IA}",
                             (carpeta.TIPO, carpeta._ai_folders(conn))).fetchone())
    reloj = iter([0.0, 24.0])  # the model took almost all of it
    assert carpeta._sugerir_con_ia(conn, fila, ai_assistant.provider(conn), 25, lambda: next(reloj)) == "nada"
    assert "ia" not in _peli(conn)["raw"] and ("movie", TITULO, 1966) not in tmdb_falso


def test_la_copia_con_sugerencia_de_ia_espera_al_usuario(conn, raiz, tmdb_falso, monkeypatch):
    _escanear(conn, raiz, "Pelis/The.Good.the.Bad.and.the.Ugly.1966.1080p.mkv",
              "Pelis/The.Good.the.Bad.and.the.Ugly.1966.720p.mkv")
    filas = conn.execute("SELECT id, raw_json FROM library_items WHERE item_type = 'movie' ORDER BY id").fetchall()
    assert len(filas) == 2
    # The first copy has a name-based suggestion, the second (same title and year) an AI one.
    propuesta = {"tmdb_id": "429", "tipo": "movie", "titulo": TITULO, "anio": 1966, "poster_url": None}
    for fila, campo in zip(filas, ("sugerencia", "sugerencia_ia")):
        raw = json.loads(fila["raw_json"])
        raw[campo] = {**propuesta, "origen": "ia"} if campo == "sugerencia_ia" else propuesta
        conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps(raw), fila["id"]))
    conn.commit()
    monkeypatch.setattr(tmdb, "get_details", lambda kind, tmdb_id, **_: {
        "id": 429, "title": TITULO, "original_title": "Il buono, il brutto, il cattivo", "release_date": "1966-12-23"})
    monkeypatch.setattr(carpeta, "recompute_after_sync", lambda conn: None)
    assert carpeta.identificar_sugeridas(conn) == 1
    estados = [f["tmdb_id"] for f in conn.execute(
        "SELECT tmdb_id FROM library_items WHERE item_type = 'movie' ORDER BY id")]
    assert estados == ["429", None]


def test_la_serie_se_pregunta_otra_vez_si_su_capitulo_ya_no_esta(conn, raiz, tmdb_falso, http_falso):
    primero = "Series/xq7.rara/xq7.rara.S01E01.mkv"
    _escanear(conn, raiz, primero, "Series/xq7.rara/xq7.rara.S01E02.mkv")
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai("no sé")))
    carpeta.identificar_pendientes(conn, pausa=0)
    serie = conn.execute("SELECT * FROM library_items WHERE item_type = 'series'").fetchone()
    assert json.loads(serie["raw_json"])["ia"] == {"estado": "sin_respuesta", "ruta": primero}
    (raiz / primero).unlink()
    library.sync_instance(conn, get_instance(conn, serie["instance_id"]))
    serie = conn.execute("SELECT * FROM library_items WHERE item_type = 'series'").fetchone()
    assert "ia" not in json.loads(serie["raw_json"])
    http_falso.peticiones.clear()
    carpeta.identificar_pendientes(conn, pausa=0)
    enviado = json.loads(http_falso.ultima.content)["messages"][1]["content"]
    assert enviado == "Path: Series/xq7.rara/xq7.rara.S01E02.mkv"


def test_un_fichero_cambiado_mientras_contesta_no_se_anota(conn, raiz, tmdb_falso, http_falso, monkeypatch):
    _escanear(conn, raiz, RARO)
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai(json.dumps(GUESS))))
    rutas = iter(["Pelis/xq7.rarisimo.2019.mkv", "Pelis/otro.mkv"])
    monkeypatch.setattr(carpeta, "_ruta_para_ia", lambda conn, fila: next(rutas))
    assert carpeta.identificar_pendientes(conn, pausa=0)["sugeridas_ia"] == 0
    assert "ia" not in _peli(conn)["raw"]


def test_un_400_de_la_cuenta_para_la_pasada_sin_marcar(conn, raiz, tmdb_falso, http_falso):
    _escanear(conn, raiz, RARO, "Pelis/zz9.otra.2020.mkv")
    _encender(conn)
    sin_saldo = {"type": "error", "error": {"type": "invalid_request_error",
                                            "message": "Your credit balance is too low to access the API."}}
    http_falso.responde(respuesta(400, json=sin_saldo), respuesta(400, json=sin_saldo))
    r = carpeta.identificar_pendientes(conn, pausa=0)
    assert r["error_ia"] and r["quedan_ia"] == 2
    assert all("ia" not in json.loads(f["raw_json"]) for f in conn.execute("SELECT raw_json FROM library_items"))


def test_encendido_no_se_puede_dejar_sin_modelo(conn):
    _encender(conn)
    with pytest.raises(ValueError):
        ai_assistant.save(conn, model="")
    with pytest.raises(ValueError):
        ai_assistant.save(conn, base_url="")
    assert ai_assistant.provider(conn) is not None
    ai_assistant.save(conn, enabled=False)
    ai_assistant.save(conn, model="")  # off, it can be left incomplete


def test_la_serie_se_pregunta_otra_vez_si_el_unico_id_era_del_capitulo_borrado(
        conn, raiz, tmdb_falso, http_falso, monkeypatch):
    # Only the second episode's name carries an id, and TMDb doesn't know it: the series is asked about (by its first
    # episode). Once the second one is gone, the series has no ids any more, so the answer given while it had them and
    # its suggestion go and it is asked again, although the episode asked about is still there.
    monkeypatch.setattr(tmdb, "find", lambda *a, **k: {"tv_results": []})
    primero, con_id = "Series/xq7.rara/xq7.rara.S01E01.mkv", "Series/xq7.rara/xq7.rara.S01E02 [imdbid-tt7654321].mkv"
    _escanear(conn, raiz, primero, con_id)
    _encender(conn)
    http_falso.responde(respuesta(200, json=_openai("no sé")))
    carpeta.identificar_pendientes(conn, pausa=0)
    serie = conn.execute("SELECT * FROM library_items WHERE item_type = 'series'").fetchone()
    raw = json.loads(serie["raw_json"])
    assert raw["ids"] == {"imdb": "tt7654321"} and raw["ia"] == {"estado": "sin_respuesta", "ruta": primero}
    raw["sugerencia_ia"] = {"tmdb_id": "77", "origen": "ia"}  # as if it had answered with a title
    conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps(raw), serie["id"]))
    conn.commit()
    (raiz / con_id).unlink()
    library.sync_instance(conn, get_instance(conn, serie["instance_id"]))
    raw = json.loads(conn.execute("SELECT raw_json FROM library_items WHERE item_type = 'series'").fetchone()[0])
    assert "ids" not in raw and "ia" not in raw and "sugerencia_ia" not in raw
    http_falso.peticiones.clear()
    carpeta.identificar_pendientes(conn, pausa=0)
    enviado = json.loads(http_falso.ultima.content)["messages"][1]["content"]
    assert enviado == f"Path: {primero}"
