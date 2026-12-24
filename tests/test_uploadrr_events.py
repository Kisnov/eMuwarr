"""Los eventos JSON Lines de Uploadrr (`--eventos`): su traducción, el seguimiento del fichero y el camino real.

Las transcripciones `tests/fixtures/golden_uploadrr/*.jsonl` son las que emite Uploadrr; el resto lanza el
subproceso de verdad (`upload_execution`) contra tests/fixtures/fake_uploadrr_emu.py en modo guion.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from emuwarez_uploadrr.services import upload_steps as sp
from emuwarez_uploadrr.services.upload_execution import (
    CONFIRMATION_TOKEN,
    build_uploadrr_execution_command,
    get_upload_job,
    get_upload_job_logs,
    puede_reenviar_qbit,
    start_upload_job,
)
from emuwarez_uploadrr.services import uploadrr_events
from emuwarez_uploadrr.services.upload_execution.comun import QBIT_LOGIN_INCORRECTO
from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command
from emuwarez_uploadrr.services.uploadrr_events import (
    EventState,
    EventFollower,
    supports_events,
    classify_with_events,
    state_record,
    events_path,
)
from emuwarez_uploadrr.services.uploadrr_progress import RUNNING_DISPLAY_ORDER, PHASE_KEY_ALIASES

FIXTURES = Path(__file__).parent / "fixtures"
CONTRATO = FIXTURES / "contrato_eventos.json"
GOLDEN = sorted((FIXTURES / "golden_uploadrr").glob("*.jsonl"))
GOLDEN_BUENAS = [g for g in GOLDEN if "duplicado" not in g.name]
GOLDEN_DUPLICADO = [g for g in GOLDEN if "duplicado" in g.name]


def _eventos(ruta: Path) -> list[dict]:
    return [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines() if linea.strip()]


def _reproducir(ruta: Path) -> tuple[EventState, list[tuple]]:
    estado, efectos = EventState(), []
    for ev in _eventos(ruta):
        efectos += estado.apply(ev)
    return estado, efectos


# ---------------------------------------------------------------------------
# Las transcripciones doradas, por la traducción de eventos
# ---------------------------------------------------------------------------

def test_golden_event_transcripts_exist():
    assert len(GOLDEN_BUENAS) >= 2 and len(GOLDEN_DUPLICADO) == 1


@pytest.mark.parametrize("ruta", GOLDEN_BUENAS, ids=lambda r: r.name)
def test_event_phases_advance_in_order_up_to_qbittorrent(ruta):
    _estado, efectos = _reproducir(ruta)
    fases = [(e[1], e[2]) for e in efectos if e[0] == "fase"]
    mostradas = [PHASE_KEY_ALIASES.get(clave, clave) for clave, _pct in fases]
    posiciones = [RUNNING_DISPLAY_ORDER.index(f) for f in mostradas]
    assert posiciones == sorted(posiciones), f"una fase retrocede: {[c for c, _p in fases]}"
    for esperada in ("torrent_create", "uploading_emu", "qbittorrent_add"):
        assert esperada in {c for c, _p in fases}
    assert fases[-1] == ("qbittorrent_add", 100)


@pytest.mark.parametrize("ruta", GOLDEN_BUENAS, ids=lambda r: r.name)
def test_steps_sheet_and_qbittorrent_come_from_events(ruta):
    estado, efectos = _reproducir(ruta)
    assert [e[1] for e in efectos if e[0] == "paso"] == ["screenshots", "torrent", "tracker"]
    assert ("qbit_ok", False) in efectos and not [e for e in efectos if e[0] == "qbit_fallo"]
    assert (estado.url, estado.torrent_id) == ("https://emu-warez.com/torrents/42", "42")

    veredicto = classify_with_events(estado, 0)
    assert (veredicto["status"], veredicto["result_url"], veredicto["torrent_id"], veredicto["error_summary"]) == (
        "completed", "https://emu-warez.com/torrents/42", "42", None)


def test_a_whole_upload_with_notices_ends_well_and_keeps_them():
    estado, _efectos = _reproducir(FIXTURES / "golden_uploadrr" / "subida_emu_avisos.jsonl")
    veredicto = classify_with_events(estado, 0)
    assert veredicto["status"] == "completed"
    assert veredicto["tracker_warnings"] == [
        "Capturas en la descripción: 1, y el tracker pide 4 como mínimo. Añade las que faltan en su ficha.",
        "En el nombre subido no se reconoce: el año. Revísalo en el tracker.",
    ]


@pytest.mark.parametrize("ruta", GOLDEN_DUPLICADO, ids=lambda r: r.name)
def test_duplicate_via_events_fails_as_duplicate_without_id(ruta):
    estado, efectos = _reproducir(ruta)
    claves = {e[1] for e in efectos if e[0] == "fase"}
    assert "duplicates" in claves and not claves & {"torrent_create", "uploading_emu", "qbittorrent_add"}
    assert not [e for e in efectos if e[0] == "paso"]

    veredicto = classify_with_events(estado, 1)
    assert veredicto["status"] == "failed"
    assert veredicto["result_url"] is None and veredicto["torrent_id"] is None
    assert "duplic" in veredicto["error_summary"].lower() and "Potential duplicate on" in veredicto["error_summary"]
    assert state_record(estado) == {}
    # Con qué torrent chocó: su ficha, sin el rsskey de `download_link`.
    assert [c["enlace"] for c in veredicto["duplicados"]] == ["https://emu-warez.com/torrents/1"]


# ---------------------------------------------------------------------------
# El veredicto cuando resultado y código de salida no se ponen de acuerdo
# ---------------------------------------------------------------------------

def _estado(*eventos: dict) -> EventState:
    estado = EventState()
    for ev in eventos:
        estado.apply({"v": 1, **ev})
    return estado


INICIO = {"ev": "inicio", "uuid": "X.mkv", "modo": "subida", "reanuda": False}
SUBIDO = {"ev": "subido", "torrent_id": 4242, "url": "https://emu-warez.com/torrents/4242"}
OK = {"ev": "resultado", "ok": True, "codigo": "subido"}
MAL = {"ev": "resultado", "ok": False, "codigo": "rechazado", "detalle": "EMU Rejected Upload"}


@pytest.mark.parametrize("eventos, codigo, estado, error", [
    ([INICIO, SUBIDO, OK], 0, "completed", None),
    ([INICIO, OK], 0, "completed", None),  # el tracker no dio enlace: ok sin `subido`
    ([INICIO, MAL], 1, "failed", "eMuwarez rechazó la subida"),
    ([INICIO, MAL], 0, "failed", "eMuwarez rechazó la subida"),   # exit 0 pero resultado ok:false
    ([INICIO, OK], 1, "failed", "dijo que la subida fue bien, pero salió con exit code 1"),  # exit != 0 con ok:true
    ([INICIO], 0, "failed", "sin dar un resultado"),
    ([INICIO], -9, "failed", "murió a mitad de la subida (exit code -9)"),
])
def test_result_and_exit_code_must_agree(eventos, codigo, estado, error):
    veredicto = classify_with_events(_estado(*eventos), codigo)
    assert veredicto["status"] == estado
    assert (error in veredicto["error_summary"]) if error else veredicto["error_summary"] is None


def test_failure_after_uploaded_keeps_the_sheet():
    for eventos, codigo in (([INICIO, SUBIDO], -9), ([INICIO, SUBIDO, MAL], 1), ([INICIO, SUBIDO, OK], 1)):
        estado = _estado(*eventos)
        veredicto = classify_with_events(estado, codigo)
        assert veredicto["status"] == "failed" and veredicto["torrent_id"] == "4242"
        assert "sí llegó a subirse" in veredicto["error_summary"]
        assert state_record(estado) == {
            "result_url": "https://emu-warez.com/torrents/4242", "result_torrent_id": "4242", "torrent_subido": 1}


@pytest.mark.parametrize("codigo, marca", [
    ("duplicado", "Potential duplicate on"), ("busqueda_caida", "Dupe search failed"), ("tmdb", "TMDb ID not found"),
    ("grupo_prohibido", "Banned group on"), ("contenido_prohibido", "Banned content on"),
    ("tipo_desconocido", "Unknown type on"),
])
def test_per_item_failures_stay_per_item_for_batches(codigo, marca):
    """batches.failure_reason decide por estas marcas si un fallo frena el lote entero: no pueden perderse."""
    from emuwarez_uploadrr.services.batches import failure_reason
    veredicto = classify_with_events(_estado(INICIO, {"ev": "resultado", "ok": False, "codigo": codigo}), 1)
    assert marca in veredicto["error_summary"]
    if codigo != "busqueda_caida":
        assert failure_reason(veredicto["error_summary"]) is None


def test_every_contract_result_code_has_a_message():
    from emuwarez_uploadrr.services.uploadrr_events import RESULT_MESSAGES
    codigos = json.loads(CONTRATO.read_text(encoding="utf-8"))["valores"]["codigo_resultado"]
    assert sorted(set(codigos) - set(RESULT_MESSAGES) - {"subido", "cliente_ok"}) == []


def test_every_contract_client_reason_has_a_message():
    from emuwarez_uploadrr.services.uploadrr_events import CLIENT_REASONS
    assert sorted(set(json.loads(CONTRATO.read_text(encoding="utf-8"))["valores"]["motivo"]) - set(CLIENT_REASONS)) == []


def test_incomplete_pack_notice_matches_the_text():
    from emuwarez_uploadrr.services.upload_result_parser import season_pack_warning
    estado = _estado({"ev": "aviso", "codigo": "pack_incompleto", "datos": {"temporada": 2, "faltan": [3, 5]}})
    assert estado.pack_notice == season_pack_warning("Incomplete season pack: season 2, missing episodes 3, 5")
    sin_temporada = _estado({"ev": "aviso", "codigo": "pack_incompleto", "datos": {"temporada": None, "faltan": []}})
    assert sin_temporada.pack_notice == season_pack_warning("Incomplete season pack: season ?")


@pytest.mark.parametrize(("codigo", "datos", "texto"), [
    ("nombre_incompleto", {"faltan": ["año", "capitulo"]},
     "En el nombre subido no se reconoce: el año, el capítulo (S01E01). Revísalo en el tracker."),
    ("capturas_fuera_de_rango", {"capturas": 1, "minimo": 3, "maximo": 6},
     "Capturas en la descripción: 1, y el tracker pide 3 como mínimo. Añade las que faltan en su ficha."),
    ("capturas_fuera_de_rango", {"capturas": 9, "minimo": 3, "maximo": 6},
     "Capturas añadidas por Uploadrr: 9, y el tracker admite 6 como máximo. Quita las que sobran en su ficha."),
    ("nombre_incompleto", {"faltan": ["otro"]}, None),
    ("nombre_incompleto", None, None),
    ("capturas_fuera_de_rango", {"capturas": True, "minimo": 3, "maximo": 6}, None),
    ("capturas_fuera_de_rango", {"capturas": 4, "minimo": 3, "maximo": 6}, None),
])
def test_the_trackers_own_notices_reach_the_verdict(codigo, datos, texto):
    aviso = {"ev": "aviso", "codigo": codigo, "datos": datos}
    veredicto = classify_with_events(_estado(INICIO, aviso, aviso, {"ev": "resultado", "ok": True, "codigo": "subido"}), 0)
    assert veredicto["status"] == "completed" and veredicto["season_pack_warning"] is None
    assert veredicto["tracker_warnings"] == ([texto] if texto else [])


def test_every_contract_notice_is_known():
    from emuwarez_uploadrr.services import upload_result_parser, uploadrr_events
    valores = json.loads(CONTRATO.read_text(encoding="utf-8"))["valores"]
    assert set(valores["codigo_aviso"]) == {"pack_incompleto", *uploadrr_events._TRACKER_NOTICES}
    assert set(valores["campo_nombre"]) == set(upload_result_parser.NAME_FIELDS)


def test_client_with_no_client_configured_is_not_a_qbittorrent_failure():
    estado = EventState()
    assert estado.apply({"ev": "cliente", "ok": False, "cliente": "ninguno", "motivo": "sin_cliente"}) == []
    assert estado.apply({"ev": "cliente", "ok": False, "cliente": "qbit", "motivo": "login"}) == [("qbit_fallo", "login", None)]


# ---------------------------------------------------------------------------
# Seguir el fichero
# ---------------------------------------------------------------------------

def test_follower_waits_for_full_line_and_tolerates_garbage(tmp_path):
    ruta, vistos = tmp_path / "e.jsonl", []
    seguidor = EventFollower(ruta, vistos.append)
    seguidor.read()  # the file doesn't exist yet
    ruta.write_bytes(b'{"v": 1, "ev": "inicio"}\nesto no es json\n[1, 2]\n{"v": 1, "ev": "fase", "cl')
    seguidor.read()
    assert [e["ev"] for e in vistos] == ["inicio"]
    with open(ruta, "ab") as f:
        f.write('ave": "analisis", "estado": "empieza"}\n{"v": 2, "ev": "futuro"}\n'.encode())
        f.write(b'{"v": 1, "ev": "resultado", "ok": true, "codigo": "subido"}')  # la última, sin salto de línea
    seguidor.read()
    assert [e["ev"] for e in vistos] == ["inicio", "fase"]
    seguidor.finish()
    assert [e["ev"] for e in vistos] == ["inicio", "fase", "resultado"]


def test_follower_does_not_let_listener_exception_through(tmp_path):
    ruta = tmp_path / "e.jsonl"
    ruta.write_text('{"v": 1, "ev": "a"}\n{"v": 1, "ev": "b"}\n', encoding="utf-8")
    vistos = []

    def escucha(ev):
        vistos.append(ev["ev"])
        raise RuntimeError("falla")

    EventFollower(ruta, escucha).read()
    assert vistos == ["a", "b"]


def test_unknown_event_is_ignored_and_warned_once(caplog):
    estado = EventState()
    with caplog.at_level("WARNING", logger="emuwarez.upload"):
        for _ in range(3):
            assert estado.apply({"ev": "inventado"}) == []
            assert estado.apply({"ev": "fase", "clave": "nueva", "estado": "empieza"}) == []
            assert estado.apply({"ev": "paso_hecho", "paso": "otro"}) == []
    assert len([r for r in caplog.records if "desconocid" in r.getMessage()]) == 3


# ---------------------------------------------------------------------------
# El argv
# ---------------------------------------------------------------------------

_BASE = dict(python_path="/usr/bin/python3", uploadrr_script_path="/opt/Uploadrr/upload.py",
             prepared_path="/data/subidas/Peli.mkv", torrent_name="Peli.2024.1080p.WEB-DL", tmdb_id="603",
             category="movie", resolution="1080p", release_format="WEB-DL")


def test_flag_goes_after_the_path_and_is_absolute(tmp_path):
    sin = build_uploadrr_emu_command(**_BASE)
    con = build_uploadrr_emu_command(**_BASE, eventos=str(tmp_path / "ev" / "1.jsonl"))
    assert con == sin + ["--eventos", str(tmp_path / "ev" / "1.jsonl")]
    assert con.index("--eventos") > con.index("/data/subidas/Peli.mkv")
    assert Path(con[-1]).is_absolute()
    assert build_uploadrr_emu_command(**_BASE, eventos="relativa.jsonl")[-1] == os.path.abspath("relativa.jsonl")


@pytest.mark.parametrize("contenido, admite", [
    (None, False), ('{"version": 1}', True), ('{"version": 2}', False), ("no es json", False), ("[1]", False)])
def test_flag_only_passed_if_checkout_has_a_contract_the_app_knows(tmp_path, contenido, admite):
    if contenido is not None:
        (tmp_path / "contrato_eventos.json").write_text(contenido, encoding="utf-8")
    assert supports_events(tmp_path) is admite


def _poner_ajustes(db_conn, carpeta, python_path):
    for k, v in {"uploadrr.path": str(carpeta), "uploadrr.python_path": python_path,
                 "tmdb.api_key": "tmdb_secret_abc123", "emu.api_key": "emu_secret_xyz789",
                 "uploadrr.timeout": "30"}.items():
        db_conn.execute("INSERT OR REPLACE INTO settings (key, value, is_secret) VALUES (?, ?, 0)", (k, v))


def _crear_job(db_conn, tmp_path):
    prepared = tmp_path / "prepared.mkv"
    prepared.write_bytes(b"\x00" * 16)
    cur = db_conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, source_path, prepared_path, uploadrr_command_json, "
        "created_at, updated_at) VALUES ('T', ?, 'ready', 'preflight', ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (str(prepared), str(prepared), str(prepared),
         json.dumps({"category": "movie", "tmdb_id": "1", "resolution": "1080p", "title": "T"})))
    db_conn.commit()
    return cur.lastrowid


def test_job_command_has_events_only_with_contract(db_conn, tmp_path, fake_uploadrr_emu_dir,
                                                                  fake_uploadrr_python_path):
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _crear_job(db_conn, tmp_path)
    job = get_upload_job(jid, conn=db_conn)

    (fake_uploadrr_emu_dir / "contrato_eventos.json").unlink()
    sin = build_uploadrr_execution_command(job, conn=db_conn)
    assert "--eventos" not in sin["args"] and sin["eventos"] is None

    shutil.copy(CONTRATO, fake_uploadrr_emu_dir / "contrato_eventos.json")
    con = build_uploadrr_execution_command(job, conn=db_conn)
    # (tras él van `--config` y `--tracker-files`, que el contrato también anuncia: test_config_uploadrr_por_subida.py)
    assert con["args"][:len(sin["args"]) + 2] == sin["args"] + ["--eventos", str(events_path(jid))]
    assert con["eventos"] == str(events_path(jid))
    # El reenvío a qBittorrent usa su propio fichero: puede repetirse sobre el mismo trabajo.
    reenvio = build_uploadrr_execution_command(job, conn=db_conn, solo_cliente="4242")
    assert reenvio["args"][-6:-4] == ["--eventos", reenvio["eventos"]]
    assert str(events_path(jid)) != reenvio["eventos"]


# ---------------------------------------------------------------------------
# Con el subproceso de verdad (el fake en modo guion)
# ---------------------------------------------------------------------------

def _lanzar(db_conn, tmp_path, carpeta, python_path, *, contrato=True):
    if contrato:
        shutil.copy(CONTRATO, carpeta / "contrato_eventos.json")
    else:
        (carpeta / "contrato_eventos.json").unlink(missing_ok=True)
    _poner_ajustes(db_conn, carpeta, python_path)
    jid = _crear_job(db_conn, tmp_path)
    assert start_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN,
                            conn=db_conn)["action"] == "started"
    return jid


def _esperar(condicion, plazo=20.0):
    limite = time.monotonic() + plazo
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.05)
    return False


def _terminal(db_conn, jid):
    """Espera a que la subida termine del todo: estado final, su línea de cierre en el registro y el fichero de eventos borrado."""
    def hecho():
        if get_upload_job(jid, conn=db_conn)["status"] not in ("completed", "failed", "cancelled"):
            return False
        mensajes = [m["message"] for m in get_upload_job_logs(jid, limit=2000, conn=db_conn)["logs"]]
        return any(m.startswith("Proceso ") or "timeout" in m for m in mensajes) and not events_path(jid).exists()
    assert _esperar(hecho), "la subida no terminó"
    return get_upload_job(jid, conn=db_conn)


def _mensajes(db_conn, jid):
    return [m["message"] for m in get_upload_job_logs(jid, limit=2000, conn=db_conn)["logs"]]


def _fase(job, clave):
    fases = json.loads(job["progress_json"] or "{}").get("phases", [])
    return next((f["status"] for f in fases if f["key"] == clave), None)


def ev(nombre, **campos):
    return {"evento": {"ev": nombre, **campos}}


def fase(clave, estado, **campos):
    return ev("fase", clave=clave, estado=estado, **campos)


INICIO_G = ev("inicio", uuid="prepared.mkv", modo="subida", reanuda=False)
HASTA_EL_POST = [
    INICIO_G, fase("analisis", "empieza"), fase("analisis", "hecha"), fase("duplicados", "empieza"),
    fase("duplicados", "hecha"), fase("capturas", "empieza"), ev("paso_hecho", paso="screenshots"),
    fase("capturas", "hecha"), fase("torrent", "empieza"), ev("paso_hecho", paso="torrent"), fase("torrent", "hecha"),
    fase("subida", "empieza"),
]
SUBIDO_G = ev("subido", torrent_id=4242, url="https://fake-emu.invalid.test/torrents/4242")
CLIENTE_OK = [fase("cliente", "empieza"), fase("cliente", "hecha"),
              ev("cliente", ok=True, cliente="qbit", ruta="/downloads/x")]
RESULTADO_OK = ev("resultado", ok=True, codigo="subido")
TEXTO_BUENO = [{"out": "Torrent URL: https://fake-emu.invalid.test/torrents/4242"},
               {"out": "Torrent uploaded successfully!"}, {"out": "Added to: /downloads/x"}]


def test_normal_upload_is_decided_by_events_and_deletes_its_file(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert (job["status"], job["exit_code"]) == ("completed", 0)
    assert (job["result_url"], job["result_torrent_id"]) == ("https://fake-emu.invalid.test/torrents/999999", "999999")
    assert job["torrent_subido"] == 1
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent", "tracker"]
    assert _fase(job, "uploading_emu") == "done" and _fase(job, "qbittorrent_add") == "done"
    assert not events_path(jid).exists()


def test_an_upload_whose_events_file_is_refused_launches_uploadrr_without_it(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, monkeypatch):
    """With its events path refused (a linked folder), Uploadrr doesn't get `--eventos`: it would write there with its
    own umask. The text decides, as without events."""
    from emuwarez_uploadrr.services.upload_execution import ejecucion
    monkeypatch.setattr(ejecucion, "prepare_file", lambda _ruta: False)
    lanzados, lanzar = [], ejecucion._lanzar_uploadrr

    def espiar(job_id, argv, cwd):
        lanzados.append(list(argv))
        return lanzar(job_id, argv, cwd)
    monkeypatch.setattr(ejecucion, "_lanzar_uploadrr", espiar)

    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert len(lanzados) == 1 and "--eventos" not in lanzados[0]
    # It had the flag: the builder still adds it, the launcher drops it. And the refused path is left alone.
    assert "--eventos" in build_uploadrr_execution_command(job, conn=db_conn)["args"]
    assert not events_path(jid).exists()
    assert "--config" in lanzados[0]
    assert (job["status"], job["exit_code"]) == ("completed", 0)
    assert any("fichero de eventos" in m for m in _mensajes(db_conn, jid))


def test_the_trackers_own_notices_go_to_the_log_and_the_notification(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST,
                    ev("aviso", codigo="pack_incompleto", datos={"temporada": 1, "faltan": [2]}),
                    ev("aviso", codigo="capturas_fuera_de_rango", datos={"capturas": 2, "minimo": 3, "maximo": 0}),
                    ev("aviso", codigo="nombre_incompleto", datos={"faltan": ["resolucion"]}),
                    SUBIDO_G, *CLIENTE_OK, RESULTADO_OK])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    assert _terminal(db_conn, jid)["status"] == "completed"
    avisos = ["Pack de temporada posiblemente incompleto (temporada 1): falta el episodio 2.",
              "Capturas en la descripción: 2, y el tracker pide 3 como mínimo. Añade las que faltan en su ficha.",
              "En el nombre subido no se reconoce: la resolución. Revísalo en el tracker."]
    assert _esperar(lambda: set(avisos) <= set(_mensajes(db_conn, jid)))
    def cuerpos():
        return [r["body"] for r in db_conn.execute(
            "SELECT body FROM notifications WHERE entity_type = 'upload_job' AND entity_id = ?", (jid,))]
    assert _esperar(cuerpos) and cuerpos()[0].endswith(" ".join(avisos))


def test_events_win_when_the_text_says_otherwise(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    """El texto cuenta una subida buena (URL, «Added to:»), los eventos un duplicado: es un duplicado."""
    guion_uploadrr([INICIO_G, *TEXTO_BUENO, {"out": "Step done: screenshots"},
                    fase("duplicados", "fallida"),
                    ev("resultado", ok=False, codigo="duplicado", detalle="Potential duplicate on EMU"), {"exit": 1}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert (job["status"], job["exit_code"]) == ("failed", 1)
    assert "Potential duplicate on EMU" in job["error_message"] and "Exit code: 1" in job["error_message"]
    # (`torrent_subido` no se mira: el registro lo marca al ver la línea `Torrent URL:`, también con eventos.)
    assert not job["result_url"] and not job["result_torrent_id"]
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == []
    # El texto sí queda en el registro.
    assert "Torrent URL: https://fake-emu.invalid.test/torrents/4242" in _mensajes(db_conn, jid)


def test_id_and_sheet_come_from_uploaded_not_the_text(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, {"out": "Torrent URL: https://fake-emu.invalid.test/torrents/1"},
                    *CLIENTE_OK, RESULTADO_OK])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert job["status"] == "completed" and job["result_torrent_id"] == "4242"
    assert job["result_url"] == "https://fake-emu.invalid.test/torrents/4242"


def test_without_events_the_text_decides_as_before(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    """Un Uploadrr que trae el contrato pero no escribe eventos (fichero sin `inicio`): camino de texto."""
    guion_uploadrr([{"out": "Step done: screenshots"}, {"out": "Step done: torrent"}, *TEXTO_BUENO])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "completed" and job["result_torrent_id"] == "4242"
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent", "tracker"]
    assert _fase(job, "qbittorrent_add") == "done"


def test_without_contract_it_is_not_launched(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    # Sin el contrato tampoco hay --config: un Uploadrr así de viejo ya no se lanza (upload_execution/config.py).
    guion_uploadrr([{"out": "Step done: screenshots"}, *TEXTO_BUENO])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, contrato=False)
    assert _esperar(lambda: get_upload_job(jid, conn=db_conn)["status"] == "failed")  # sin proceso que esperar
    job = get_upload_job(jid, conn=db_conn)

    assert "es anterior a esta versión de eMuwarr" in job["error_message"]
    assert "--eventos" not in job["safe_command_json"] and not events_path(jid).exists()


def test_dies_after_uploaded_without_result_keeps_the_torrent(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, {"kill": 9}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert (job["status"], job["exit_code"]) == ("failed", -9)
    assert (job["result_url"], job["result_torrent_id"], job["torrent_subido"]) == (
        "https://fake-emu.invalid.test/torrents/4242", "4242", 1)
    assert "murió a mitad de la subida" in job["error_message"] and "sí llegó a subirse" in job["error_message"]
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent", "tracker"]


def test_restart_after_uploaded_allows_resending_to_qbittorrent(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    """La app se reinicia mientras Uploadrr espera a qBittorrent: la fila ya tiene el id que pide «Reenviar»."""
    llegado, senal = tmp_path / "llegado", tmp_path / "sigue"
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, {"touch": str(llegado)}, {"wait_for": str(senal)}, RESULTADO_OK])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    try:
        assert _esperar(llegado.exists) and _esperar(lambda: get_upload_job(jid, conn=db_conn)["torrent_subido"] == 1)

        reconcile_interrupted_jobs()

        job = get_upload_job(jid, conn=db_conn)
        assert job["status"] == "failed" and "Reenviar a qBittorrent" in job["error_message"]
        assert (job["result_url"], job["result_torrent_id"]) == ("https://fake-emu.invalid.test/torrents/4242", "4242")
        assert puede_reenviar_qbit(job) is True
    finally:
        senal.write_text("")
        _terminal(db_conn, jid)


def test_exit_0_without_result_is_failed(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, *TEXTO_BUENO, {"exit": 0}])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert (job["status"], job["exit_code"]) == ("failed", 0)
    assert "sin dar un resultado" in job["error_message"]
    assert job["result_url"] and job["torrent_subido"] == 1  # la ficha impresa se conserva aunque falten eventos


def test_ok_result_with_nonzero_exit_is_failed(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, *CLIENTE_OK, RESULTADO_OK, {"exit": 1}])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert (job["status"], job["exit_code"]) == ("failed", 1)
    assert "salió con exit code 1" in job["error_message"] and job["torrent_subido"] == 1


def test_failed_result_with_exit_0_is_failed(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([INICIO_G, ev("resultado", ok=False, codigo="tmdb")])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert (job["status"], job["exit_code"]) == ("failed", 0)
    assert "TMDb" in job["error_message"]


def test_failed_qbittorrent_login_keeps_upload_done_and_phase_failed(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, fase("cliente", "empieza"), fase("cliente", "fallida"),
                    ev("cliente", ok=False, cliente="qbit", motivo="login"), RESULTADO_OK])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "completed" and job["result_torrent_id"] == "4242"
    assert _fase(job, "uploading_emu") == "done" and _fase(job, "qbittorrent_add") == "failed"
    assert QBIT_LOGIN_INCORRECTO in _mensajes(db_conn, jid)


def test_qbittorrent_not_finding_files_says_so_with_path_and_phase_fails(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([*HASTA_EL_POST, SUBIDO_G, fase("cliente", "empieza"), fase("cliente", "fallida"),
                    ev("cliente", ok=False, cliente="qbit", motivo="faltan_ficheros", ruta="/downloads/Peli.mkv"),
                    RESULTADO_OK])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "completed" and _fase(job, "qbittorrent_add") == "failed"
    assert any("no encuentra los ficheros en «/downloads/Peli.mkv»" in m for m in _mensajes(db_conn, jid))


def test_broken_line_garbage_and_unknown_event_do_not_interfere(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([
        {"evento_raw": "esto no es json\n"}, INICIO_G, ev("evento_de_un_futuro", cosa=1),
        fase("fase_nueva", "empieza"), {"evento_raw": '{"v": 1, "ev": "fase", "cl'},  # una línea a medias...
        {"sleep": 0.3}, {"evento_raw": 'ave": "analisis", "estado": "empieza"}\n'},  # ...que se completa luego
        *HASTA_EL_POST[2:], SUBIDO_G, *CLIENTE_OK, RESULTADO_OK,
        {"evento_raw": '{"v": 1, "ev": "resultado", "ok": false, "codigo": "rech'},  # y una cortada al final
    ])
    job = _terminal(db_conn, _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path))

    assert (job["status"], job["exit_code"]) == ("completed", 0)
    assert job["result_torrent_id"] == "4242"
    assert sp.read_substeps(job["pasos_uploadrr_json"]) == ["screenshots", "torrent", "tracker"]


def test_file_from_a_previous_attempt_is_not_read(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    """Un fichero con un `resultado` viejo en la ruta del trabajo se vacía antes de lanzar."""
    guion_uploadrr([INICIO_G, ev("resultado", ok=False, codigo="tmdb")])
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    shutil.copy(CONTRATO, fake_uploadrr_emu_dir / "contrato_eventos.json")
    jid = _crear_job(db_conn, tmp_path)
    ruta = events_path(jid)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps({"v": 1, "ev": "resultado", "ok": True, "codigo": "subido"}) + "\n", encoding="utf-8")
    start_upload_job(jid, dry_run=False, start=True, confirmation=CONFIRMATION_TOKEN, conn=db_conn)

    job = _terminal(db_conn, jid)
    assert job["status"] == "failed" and "TMDb" in job["error_message"]


def test_follower_runs_alongside_the_process(
        db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    """Las fases se escriben mientras el proceso sigue vivo, no al terminar."""
    senal = tmp_path / "sigue"
    guion_uploadrr([INICIO_G, fase("analisis", "empieza"), fase("analisis", "hecha"), fase("duplicados", "hecha"),
                    {"touch": str(tmp_path / "llegado")}, {"wait_for": str(senal)}, RESULTADO_OK])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)

    def en_vivo():
        job = get_upload_job(jid, conn=db_conn)
        return job["status"] == "running" and _fase(job, "verificacion_presubida") == "done"
    try:
        assert _esperar(en_vivo, 15), "la fase no se vio con el proceso vivo"
    finally:
        senal.write_text("")
    assert _terminal(db_conn, jid)["status"] == "completed"


def test_failure_of_upload_to_other_tracker_names_that_tracker():
    """Un duplicado en N.O.B.S no dice «en eMuwarez», y el fragmento que buscan los frenos del lote sigue ahí."""
    from emuwarez_uploadrr.services import batches
    from emuwarez_uploadrr.services.uploadrr_events import failure_message
    duplicado = {"ok": False, "codigo": "duplicado", "detalle": "Potential duplicate on NOBS"}
    assert failure_message(duplicado, "N.O.B.S", "NOBS") == "Ya hay un torrent igual en N.O.B.S (Potential duplicate on NOBS)"
    assert batches.failure_reason(failure_message(duplicado, "N.O.B.S", "NOBS")) is None
    # Con eMuwarez, lo de siempre.
    assert failure_message({"ok": False, "codigo": "duplicado"}) == "Ya hay un torrent igual en eMuwarez (Potential duplicate on EMU)"


def test_unresponsive_tracker_is_not_treated_as_rejection():
    """Caído no es «rechazó la subida», y cuenta para el freno del lote: las siguientes también fallarían."""
    from emuwarez_uploadrr.services import batches
    from emuwarez_uploadrr.services.uploadrr_events import failure_message
    mensaje = failure_message({"ok": False, "codigo": "sin_respuesta"})
    assert mensaje.startswith("eMuwarez no ha respondido") and "rechaz" not in mensaje
    assert batches.failure_reason(mensaje) == mensaje
    assert failure_message({"ok": False, "codigo": "sin_respuesta"}, "N.O.B.S", "NOBS").startswith("N.O.B.S no ha respondido")


def test_qbittorrent_notices_name_the_upload_tracker():
    from emuwarez_uploadrr.services.upload_execution.comun import mensaje_qbit_fallo
    assert mensaje_qbit_fallo("no_aceptado").endswith("La subida a eMuwarez sí se completó.")
    assert mensaje_qbit_fallo("no_aceptado", nombre="Milnueve").endswith("La subida a Milnueve sí se completó.")
    assert "eMuwarez" not in mensaje_qbit_fallo("sin_torrent", nombre="Milnueve")
    assert "eMuwarez" not in mensaje_qbit_fallo("no_visible", reenvio=True, nombre="Milnueve")


def test_client_without_files_carries_path_where_qbittorrent_looks():
    ev = {"ev": "cliente", "ok": False, "cliente": "qbit", "motivo": "faltan_ficheros", "ruta": "/downloads/Peli.mkv"}
    assert EventState().apply(ev) == [("qbit_fallo", "faltan_ficheros", "/downloads/Peli.mkv")]


def test_client_already_present_counts_as_added_and_says_so():
    ev = {"ev": "cliente", "ok": True, "cliente": "qbit", "ruta": "/data/subidas/", "ya_estaba": True}
    assert EventState().apply(ev) == [("qbit_ok", True)]


@pytest.mark.parametrize(("motivo", "fragmento"), [
    ("faltan_ficheros", "no encuentra los ficheros en «/downloads/Peli.mkv»"),
    ("error_ficheros", "da error al leer los ficheros en «/downloads/Peli.mkv»"),
])
def test_unreadable_files_message_says_where_and_what_to_do(motivo, fragmento):
    from emuwarez_uploadrr.services.upload_execution.comun import mensaje_qbit_fallo
    texto = mensaje_qbit_fallo(motivo, nombre="N.O.B.S", ruta="/downloads/Peli.mkv")
    assert fragmento in texto and "fuerza una comprobación" in texto
    assert texto.endswith("La subida a N.O.B.S sí se completó.")
    assert "sí se completó" not in mensaje_qbit_fallo(motivo, reenvio=True, ruta="/x")
    assert "«" not in mensaje_qbit_fallo(motivo)  # sin ruta en el evento, no se inventa


@pytest.mark.parametrize("chunk", [7, 1024 ** 2])
def test_follower_skips_a_line_that_is_too_long_and_goes_on(tmp_path, monkeypatch, chunk):
    monkeypatch.setattr(uploadrr_events, "_MAX_LINE_BYTES", 60)
    monkeypatch.setattr(uploadrr_events, "_READ_BYTES", chunk)
    path, seen = tmp_path / "e.jsonl", []
    follower = EventFollower(path, seen.append)
    path.write_bytes(b'{"v": 1, "ev": "a"}\n{"v": 1, "ev": "' + b"x" * 500)
    follower.read()
    assert len(follower._rest) <= 60
    with open(path, "ab") as f:
        f.write(b'y"}\n{"v": 1, "ev": "b"}\n{"v": 1, "ev": "c"}')
    follower.finish()
    assert [e["ev"] for e in seen] == ["a", "b", "c"]
