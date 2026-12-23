"""La descripción propia de una subida (BBCode escrito en el Resumen): se guarda en el trabajo, sigue en sus reintentos y en
«Subir también a…», y Uploadrr la recibe como `-df <fichero>`, que la app escribe al lanzar y borra al acabar."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services import also_upload as st
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.upload_execution import build_uploadrr_execution_command, get_upload_job
from emuwarez_uploadrr.services.upload_execution import config as ue
from tests.test_uploadrr_events import _crear_job, _lanzar, _poner_ajustes, _terminal
from tests.test_subida_por_tracker import _clave, _fila, _peli, _trabajo, db_conn  # noqa: F401 (fixture)
from tests.test_also_upload import _emu_completada, _entero, _pistas_con_idioma, _qbit, sin_hilos  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("emu_key")

_FIXTURES_COMPARTIDAS = (db_conn, sin_hilos)

TEXTO = "[b]Notas del encode[/b]\n[spoiler]log[/spoiler]"


@pytest.mark.parametrize(("enviada", "guardada"), [(TEXTO, TEXTO), ("  \n ", None), (None, None)])
def test_la_cola_guarda_la_descripcion(client, auth_headers, db_conn, tmp_path, sin_hilos, enviada, guardada):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = client.post(f"/api/library/{iid}/upload/queue", json={"descripcion": enviada, "personal_signature": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    job_id = r.json()["job"]["id"]
    assert _fila(db_conn, job_id)["descripcion"] == guardada
    assert _fila(db_conn, job_id)["personal_signature"] == bool(guardada)
    assert client.get(f"/api/uploads/{job_id}", headers=auth_headers).json()["descripcion"] == guardada


def test_la_api_rechaza_una_descripcion_enorme(client, auth_headers, db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    r = client.post(f"/api/library/{iid}/upload/queue", json={"descripcion": "x" * 30001}, headers=auth_headers)
    assert r.status_code == 422


def test_la_plantilla_se_guarda_en_ajustes(client, auth_headers):
    r = client.put("/api/settings", json={"template_personal_signature": True, "descripcion_plantilla": f"  {TEXTO}\n"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert client.get("/api/settings", headers=auth_headers).json()["descripcion_plantilla"] == TEXTO
    assert client.get("/api/settings", headers=auth_headers).json()["template_personal_signature"] is True
    client.put("/api/settings", json={"descripcion_plantilla": ""}, headers=auth_headers)
    assert client.get("/api/settings", headers=auth_headers).json()["descripcion_plantilla"] is None
    r = client.put("/api/settings", json={"descripcion_plantilla": "x" * 30001}, headers=auth_headers)
    assert r.status_code == 422


def test_el_reintento_lleva_la_misma(db_conn, tmp_path):
    iid = _peli(db_conn, str(tmp_path / "a.mkv"))
    fallida = _trabajo(db_conn, iid, status="failed", stage="failed", descripcion=TEXTO, personal_signature=1)
    r = uq.queue_retry_for_job(fallida, conn=db_conn)
    assert _fila(db_conn, r["job"]["id"])["descripcion"] == TEXTO
    assert _fila(db_conn, r["job"]["id"])["personal_signature"] == 1


def test_subir_tambien_copia_la_de_emuwarez(db_conn, monkeypatch, tmp_path, sin_hilos):
    _clave(db_conn, "nobs")
    _clave(db_conn, "mnv")
    _iid, emu, ruta = _emu_completada(db_conn, tmp_path, descripcion=TEXTO, personal_signature=1)
    _qbit(monkeypatch, db_conn, [_entero(ruta)])

    r = st.also_upload(db_conn, [emu], ["nobs", "mnv"])

    assert r["encolados"] == 2
    assert all(_fila(db_conn, x["nuevo_job_id"])["personal_signature"] for x in r["resultados"])
    assert [_fila(db_conn, x["nuevo_job_id"])["descripcion"] for x in r["resultados"]] == [TEXTO, TEXTO]


def test_el_comando_lleva_df_solo_con_descripcion(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    _poner_ajustes(db_conn, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    jid = _crear_job(db_conn, tmp_path)
    job = get_upload_job(jid, conn=db_conn)
    sin = build_uploadrr_execution_command(job, conn=db_conn)
    assert "-df" not in sin["args"] and sin["descripcion"] is None

    con = build_uploadrr_execution_command({**job, "descripcion": TEXTO}, conn=db_conn)
    assert con["args"][con["args"].index("-df") + 1] == str(ue.ruta_descripcion(jid))
    assert (con["descripcion"], con["descripcion_texto"]) == (str(ue.ruta_descripcion(jid)), TEXTO)
    # «Reenviar a qBittorrent» no sube nada: no la lleva.
    reenvio = build_uploadrr_execution_command({**job, "descripcion": TEXTO}, conn=db_conn, solo_cliente="4242")
    assert "-df" not in reenvio["args"] and reenvio["descripcion"] is None


def test_la_subida_lanza_con_su_descripcion_y_la_borra(db_conn, tmp_path, monkeypatch, fake_uploadrr_emu_dir,
                                                        fake_uploadrr_python_path):
    copia = tmp_path / "descripcion_leida.txt"
    monkeypatch.setenv("FAKE_UPLOADRR_DESCRIPCION_COPIA", str(copia))
    monkeypatch.setattr("tests.test_uploadrr_events._crear_job", _con_descripcion(_crear_job))

    jid = _lanzar(db_conn, tmp_path, fake_uploadrr_emu_dir, fake_uploadrr_python_path)
    job = _terminal(db_conn, jid)

    assert job["status"] == "completed"
    assert copia.read_bytes().decode("utf-8") == TEXTO  # la tuvo, tal cual, mientras corría
    assert not ue.ruta_descripcion(jid).exists()


def _con_descripcion(crear):
    def _crear(conn, tmp_path):
        jid = crear(conn, tmp_path)
        conn.execute("UPDATE upload_jobs SET descripcion = ? WHERE id = ?", (TEXTO, jid))
        conn.commit()
        return jid
    return _crear


def test_si_no_se_puede_escribir_no_se_lanza(tmp_path):
    bloqueo = tmp_path / "no-es-carpeta"
    bloqueo.write_text("x", encoding="utf-8")
    with pytest.raises(ue.ConfigNoPreparada, match="saldría sin ella"):
        ue.preparar_descripcion_de_la_subida(bloqueo / "7-descripcion.txt", TEXTO)


def test_la_carpeta_que_ya_estaba_queda_solo_para_el_dueno(tmp_path):
    """Like the config beside it: mkdir leaves the mode of a folder that was already there."""
    import os
    import stat

    carpeta = tmp_path / "config_uploadrr"
    carpeta.mkdir(mode=0o755)
    os.chmod(carpeta, 0o755)
    ue.preparar_descripcion_de_la_subida(carpeta / "7-descripcion.txt", TEXTO)
    assert stat.S_IMODE(carpeta.stat().st_mode) == 0o700
    assert stat.S_IMODE((carpeta / "7-descripcion.txt").stat().st_mode) == 0o600


def test_al_arrancar_se_barre_la_que_quedo(isolated_db):
    ruta = ue.ruta_descripcion(7)
    ue.preparar_descripcion_de_la_subida(ruta, TEXTO)
    assert ruta.read_text(encoding="utf-8") == TEXTO
    assert ue.barrer_configs_de_subidas() == 1 and not ruta.exists()
