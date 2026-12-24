"""The trailer pasted in the wizard's Resumen: the API takes a YouTube link (or id) and keeps the id on the job, its
retries and «Subir también a…» carry it, and Uploadrr gets it as `--youtube=<id>`."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services import also_upload as st
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.trailer_check import youtube_id
from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command, get_upload_job
from tests.test_uploadrr_events import _crear_job, _poner_ajustes
from tests.test_subida_por_tracker import _clave, _fila, _peli, _trabajo, db_conn  # noqa: F401 (fixture)
from tests.test_also_upload import _emu_completada, _entero, _pistas_con_idioma, _qbit, sin_hilos  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("emu_key")

_FIXTURES_COMPARTIDAS = (db_conn, sin_hilos)

ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("texto", [
    ID, f"https://www.youtube.com/watch?v={ID}", f"https://youtu.be/{ID}?si=x", f"youtube.com/shorts/{ID}",
    f"https://www.youtube.com/watch?feature=share&v={ID}", f"  https://m.youtube.com/embed/{ID}  ",
])
def test_youtube_id_saca_el_id(texto):
    assert youtube_id(texto) == ID


@pytest.mark.parametrize("texto", [None, "", "trailer", "https://vimeo.com/123", f"https://evil.example/watch?v={ID}",
                                   f"{ID}X", "https://www.youtube.com/watch?v=corto",
                                   f"https://www.youtube.com/watch?v={ID}%58"])
def test_youtube_id_rechaza_lo_que_no_es_youtube(texto):
    assert youtube_id(texto) is None


@pytest.mark.parametrize(("enviado", "guardado"), [(f"https://youtu.be/{ID}", ID), (ID, ID), ("  ", None), (None, None)])
def test_la_cola_guarda_el_id(client, auth_headers, db_conn, tmp_path, sin_hilos, enviado, guardado):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = client.post(f"/api/library/{iid}/upload/queue", json={"trailer": enviado}, headers=auth_headers)
    assert r.status_code == 200, r.text
    job_id = r.json()["job"]["id"]
    assert _fila(db_conn, job_id)["trailer"] == guardado
    assert client.get(f"/api/uploads/{job_id}", headers=auth_headers).json()["trailer"] == guardado


def test_la_api_rechaza_un_enlace_que_no_es_de_youtube(client, auth_headers, db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = client.post(f"/api/library/{iid}/upload/queue", json={"trailer": "https://vimeo.com/1"}, headers=auth_headers)
    assert r.status_code == 422


def test_los_reintentos_llevan_el_mismo(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    fallida = _trabajo(db_conn, iid, status="failed", stage="failed", trailer=ID)
    r = uq.queue_retry_for_job(fallida, conn=db_conn)
    assert _fila(db_conn, r["job"]["id"])["trailer"] == ID


def test_subir_tambien_copia_el_de_emuwarez(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path, trailer=ID)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])
    r = st.also_upload(db_conn, [emu], ["nobs"])
    assert r["encolados"] == 1
    assert _fila(db_conn, r["resultados"][0]["nuevo_job_id"])["trailer"] == ID


def test_el_comando_lleva_youtube_solo_con_trailer(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _crear_job(db_conn, tmp_path)
    job = get_upload_job(jid, conn=db_conn)
    assert not any(a.startswith("--youtube") for a in build_uploadrr_execution_command(job, conn=db_conn)["args"])
    con = build_uploadrr_execution_command({**job, "trailer": ID}, conn=db_conn)
    assert f"--youtube={ID}" in con["args"]
    # «Reenviar a qBittorrent» no sube descripción: no lo lleva.
    reenvio = build_uploadrr_execution_command({**job, "trailer": ID}, conn=db_conn, solo_cliente="4242")
    assert not any(a.startswith("--youtube") for a in reenvio["args"])
