"""Una subida que falla por duplicado guarda con qué torrents del tracker chocó (los `candidatos` del evento `resultado`)
y la API los da en su detalle; «Subir igualmente» la reintenta, ella sola, con `-sdc` (sin buscar duplicados)."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command, get_upload_job
from emuwarez_uploadrr.services.uploadrr_events import duplicate_candidates
from tests.test_uploadrr_events import INICIO_G, _crear_job, _lanzar, _mensajes, _poner_ajustes, _terminal, ev, fase
from tests.test_subida_por_tracker import _fila, _peli, _trabajo, db_conn  # noqa: F401 (fixture)
from tests.test_also_upload import sin_hilos  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("emu_key")

_FIXTURES_COMPARTIDAS = (db_conn, sin_hilos)

CANDIDATO = {"nombre": "Peli 2024 1080p WEB-DL-GRP", "tamaño": 4096, "enlace": "https://fake-emu.invalid.test/torrents/7"}
DUPLICADO = {"ok": False, "codigo": "duplicado", "detalle": "Potential duplicate on EMU"}


@pytest.mark.parametrize(("candidatos", "esperados"), [
    ([CANDIDATO], [CANDIDATO]),
    # Sin claves en la ficha, y solo una URL http(s).
    ([{**CANDIDATO, "enlace": "https://fake-emu.invalid.test/torrents/7?api_token=secreta"}],
     [{**CANDIDATO, "enlace": "https://fake-emu.invalid.test/torrents/7?api_token=***"}]),
    ([{**CANDIDATO, "enlace": "javascript:alert(1)"}, {**CANDIDATO, "enlace": None}, {**CANDIDATO, "enlace": "http://["}],
     [{**CANDIDATO, "enlace": None}] * 3),
    # Lo que no se entiende se deja fuera; como mucho cinco.
    ([{"nombre": 3, "tamaño": 1, "enlace": None}, {**CANDIDATO, "tamaño": "4096"}, {**CANDIDATO, "tamaño": True}, "x"], []),
    ([CANDIDATO] * 7, [CANDIDATO] * 5),
])
def test_los_candidatos_del_duplicado(candidatos, esperados):
    assert duplicate_candidates({**DUPLICADO, "candidatos": candidatos}) == esperados


def test_solo_un_duplicado_trae_candidatos():
    assert duplicate_candidates({"ok": False, "codigo": "rechazado", "candidatos": [CANDIDATO]}) is None
    assert duplicate_candidates(None) is None
    # `candidatos` es opcional: un duplicado sin ellos sigue siéndolo.
    assert duplicate_candidates(DUPLICADO) == []


def test_un_duplicado_guarda_sus_candidatos_y_la_api_los_da(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([INICIO_G, fase("duplicados", "empieza"), fase("duplicados", "fallida"),
                    ev("resultado", **DUPLICADO, candidatos=[CANDIDATO]), {"exit": 1}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "failed" and "Potential duplicate on EMU" in job["error_message"]
    assert json.loads(job["duplicados_json"]) == [CANDIDATO]
    assert client.get(f"/api/uploads/{jid}", headers=auth_headers).json()["duplicados"] == [CANDIDATO]


def test_otro_fallo_no_guarda_candidatos(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([INICIO_G, ev("resultado", ok=False, codigo="rechazado"), {"exit": 1}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)

    assert _terminal(db_conn, jid)["duplicados_json"] is None
    assert client.get(f"/api/uploads/{jid}", headers=auth_headers).json()["duplicados"] is None


def test_un_duplicado_sin_candidatos_tambien_se_puede_subir_igualmente(
        client, auth_headers, db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path, guion_uploadrr):
    guion_uploadrr([INICIO_G, ev("resultado", **DUPLICADO), {"exit": 1}])
    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)

    assert _terminal(db_conn, jid)["duplicados_json"] == "[]"
    assert client.get(f"/api/uploads/{jid}", headers=auth_headers).json()["duplicados"] == []


def test_subir_igualmente_solo_de_un_duplicado_y_solo_ese_intento(db_conn, tmp_path, sin_hilos):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    otro_fallo = _trabajo(db_conn, iid, status="failed", stage="failed")
    r = uq.queue_retry_for_job(otro_fallo, conn=db_conn, subir_igualmente=True)
    assert r["status"] == "blocked" and "falló por duplicado" in r["errors"][0]

    duplicada = _trabajo(db_conn, iid, status="failed", stage="failed", duplicados_json=json.dumps([CANDIDATO]))
    forzada = uq.queue_retry_for_job(duplicada, conn=db_conn, subir_igualmente=True)["job"]["id"]
    assert _fila(db_conn, forzada)["subir_igualmente"] == 1

    # Si ese intento falla, su reintento normal vuelve a buscar duplicados.
    db_conn.execute("UPDATE upload_jobs SET status = 'failed', stage = 'failed' WHERE id = ?", (forzada,))
    db_conn.commit()
    assert _fila(db_conn, uq.queue_retry_for_job(forzada, conn=db_conn)["job"]["id"])["subir_igualmente"] == 0


def test_la_api_de_reintento_pasa_subir_igualmente(client, auth_headers, db_conn, tmp_path, sin_hilos):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    duplicada = _trabajo(db_conn, iid, status="failed", stage="failed", duplicados_json=json.dumps([CANDIDATO]))
    r = client.post(f"/api/uploads/{duplicada}/retry-queued?subir_igualmente=true", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _fila(db_conn, r.json()["job"]["id"])["subir_igualmente"] == 1


def test_el_comando_lleva_sdc_solo_con_subir_igualmente(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = get_upload_job(_crear_job(db_conn, tmp_path), conn=db_conn)
    assert "-sdc" not in build_uploadrr_execution_command(job, conn=db_conn)["args"]
    con = build_uploadrr_execution_command({**job, "subir_igualmente": 1}, conn=db_conn)
    assert "-sdc" in con["args"] and con["subir_igualmente"] is True


def test_la_subida_forzada_lo_dice_en_el_registro(db_conn, tmp_path, monkeypatch, fake_uploadrr_emu_dir,
                                                   fake_uploadrr_python_path):
    def _crear(conn, ruta):
        jid = _crear_job(conn, ruta)
        conn.execute("UPDATE upload_jobs SET subir_igualmente = 1 WHERE id = ?", (jid,))
        conn.commit()
        return jid
    monkeypatch.setattr("tests.test_uploadrr_events._crear_job", _crear)

    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    assert _terminal(db_conn, jid)["status"] == "completed"

    mensajes = _mensajes(db_conn, jid)
    assert any(m.startswith("Comando:") and " -sdc" in m for m in mensajes)
    assert "Sin buscar duplicados en eMuwarez (-sdc): lo pidió el usuario con «Subir igualmente»." in mensajes
