"""Dead hosted screenshots of past uploads (services/screenshot_health.py): the weekly check, the bell, the detail
page and «Subir también a…» not reusing them."""
from __future__ import annotations

import shutil

import httpx
import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.integrations import http_cliente
from emuwarez_uploadrr.services import screenshot_health as sh
from emuwarez_uploadrr.services.upload_execution import capturas_alojadas as ca
from tests.test_capturas_alojadas import _nobs, _peli_subida, _sembrado
from tests.test_subida_por_tracker import db_conn  # noqa: F401

_FIXTURES_COMPARTIDAS = (db_conn,)


def _saved(conn, tmp_path):
    """A completed upload with 4 hosted screenshots on i.ibb.co, stored as artifacts."""
    uploadrr, ruta, iid, job = _peli_subida(conn, tmp_path)
    assert ca.guardar(job, str(uploadrr), str(ruta), ca.huellas(str(ruta))) == 4
    return uploadrr, ruta, iid, job


def _dead_rows(conn):
    return conn.execute("SELECT upload_job_id, url, value FROM upload_artifacts WHERE artifact_type = 'captura_caida' "
                        "ORDER BY url").fetchall()


# ---- one URL -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer, direct, state", [
    ((200, "image/png"), True, sh.OK),
    ((200, "text/html; charset=utf-8"), True, sh.NOT_IMAGE),
    ((200, "text/html"), False, sh.OK),          # a host's page for the image is a web page
    ((404, "text/html"), True, sh.GONE),
    ((410, "text/html"), True, sh.GONE),
    ((500, "text/html"), True, sh.UNKNOWN),
    ((403, "text/html"), True, sh.UNKNOWN),
])
def test_probe_reads_the_answer(monkeypatch, answer, direct, state):
    status, kind = answer
    transport = httpx.MockTransport(lambda request: httpx.Response(status, headers={"content-type": kind},
                                                                    stream=httpx.ByteStream(b"x")))
    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", transport)
    monkeypatch.setattr(http_cliente, "_clientes", {})
    assert sh.probe("https://i.ibb.co/a.png", direct) == state


def test_probe_without_a_connection_or_in_time(monkeypatch):
    def refuse(*a, **k):
        raise http_cliente.ErrorConexion("no route")

    def slow(*a, **k):
        raise http_cliente.ErrorConexion("timeout", tiempo_agotado=True)

    monkeypatch.setattr(http_cliente, "pedir", refuse)
    assert sh.probe("https://x.example/a.png", True) == sh.NO_ANSWER
    monkeypatch.setattr(http_cliente, "pedir", slow)
    assert sh.probe("https://x.example/a.png", True) == sh.UNKNOWN


# ---- the check -----------------------------------------------------------------------------------------------------

def test_dead_ones_are_stored_and_cleared_when_back(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    gone = {"https://i.ibb.co/t/Peli-1.png"}
    result = sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url in gone else sh.OK)
    assert result == {"checked": 4, "dead": sorted(gone), "jobs": [job], "new_jobs": [job]}
    assert [tuple(r) for r in _dead_rows(db_conn)] == [(job, "https://i.ibb.co/t/Peli-1.png", "El host la ha borrado.")]
    assert sh.counts(db_conn, job) == (1, 4)
    # Again: the same one, not new and not stored twice.
    again = sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url in gone else sh.OK)
    assert again["new_jobs"] == [] and len(_dead_rows(db_conn)) == 1
    # Back online: cleared. Unknown says nothing either way.
    sh.check(db_conn, probe_fn=lambda url, direct: sh.OK)
    assert _dead_rows(db_conn) == [] and sh.counts(db_conn, job) == (0, 4)


def test_an_unknown_answer_keeps_what_was_known(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.UNKNOWN)
    assert sh.counts(db_conn, job) == (4, 4)


def test_no_answer_anywhere_is_our_network(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    result = sh.check(db_conn, probe_fn=lambda url, direct: sh.NO_ANSWER)
    assert result["dead"] == [] and _dead_rows(db_conn) == []


def test_a_silent_host_is_dead_when_others_answer(db_conn, tmp_path):
    _u, _r, iid, job = _saved(db_conn, tmp_path)
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, raw_json, created_at) "
                    "VALUES (?, 'captura', 'https://otro.example/x.png', '{}', 'now')", (job,))
    db_conn.commit()
    result = sh.check(db_conn, probe_fn=lambda url, direct: sh.NO_ANSWER if "ibb" in url else sh.OK)
    assert len(result["dead"]) == 4 and all("i.ibb.co" in u for u in result["dead"])
    assert _dead_rows(db_conn)[0]["value"] == "El host no responde."


def test_one_silent_image_of_a_host_that_answers_is_not_dead(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    result = sh.check(db_conn, probe_fn=lambda url, direct: sh.NO_ANSWER if url.endswith("Peli-2.png") else sh.OK)
    assert result["dead"] == []


def test_the_direct_link_is_told_from_the_page(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    seen = []
    sh.check(db_conn, probe_fn=lambda url, direct: seen.append(direct) or sh.OK)
    assert seen and all(seen)  # the stored URL is img_url


def test_unfinished_uploads_are_not_checked(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    db_conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (job,))
    db_conn.commit()
    assert sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE)["checked"] == 0


# ---- the task and the bell -----------------------------------------------------------------------------------------

def test_the_task_warns_once_about_new_ones(db_conn, tmp_path, monkeypatch):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    monkeypatch.setattr(sh, "probe", lambda url, direct: sh.GONE)
    status, summary = sh.run_task(db_conn)
    assert status == "completed" and summary == "4 capturas comprobadas, 4 caídas en 1 subidas."
    notes = db_conn.execute("SELECT event_type, title, body, entity_type, entity_id, level FROM notifications").fetchall()
    assert [tuple(n)[:2] for n in notes] == [("capturas_caidas", "Capturas caídas en una subida")]
    assert tuple(notes[0])[3:] == ("upload_job", job, "warning")
    sh.run_task(db_conn)
    assert db_conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 1


def test_the_task_is_scheduled_weekly():
    from emuwarez_uploadrr.services.scheduler import DEFAULT_TASKS, TASK_SCREENSHOTS, _EXECUTORS
    row = next(r for r in DEFAULT_TASKS if r[0] == TASK_SCREENSHOTS)
    assert row[3] == 10080 and TASK_SCREENSHOTS in _EXECUTORS


def test_english_text(db_conn, tmp_path, monkeypatch):
    _saved(db_conn, tmp_path)
    monkeypatch.setattr(sh, "probe", lambda url, direct: sh.GONE)
    set_language("en")
    try:
        _status, summary = sh.run_task(db_conn)
    finally:
        set_language("es")
    assert summary == "4 screenshots checked, 4 dead in 1 uploads."


# ---- «Subir también a…» doesn't reuse them -------------------------------------------------------------------------

def test_dead_screenshots_are_not_passed_on(db_conn, tmp_path):
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None
    assert not (uploadrr / "tmp" / ruta.name / "meta.json").exists()


def test_once_back_they_are_passed_on_again(db_conn, tmp_path):
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.OK)
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))
    assert len(_sembrado(uploadrr, ruta)["image_list"]["main"]) == 4


# ---- the detail page -----------------------------------------------------------------------------------------------

def test_the_detail_says_how_many_are_dead(db_conn, tmp_path, client, auth_headers):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith(("0.png", "1.png")) else sh.OK)
    detail = client.get(f"/api/uploads/{job}", headers=auth_headers).json()
    assert (detail["capturas_caidas"], detail["capturas_total"]) == (2, 4)
