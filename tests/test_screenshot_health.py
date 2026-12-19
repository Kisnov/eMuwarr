"""Dead hosted screenshots of past uploads (services/screenshot_health.py): the weekly check, the bell, the detail
page and «Subir también a…» not reusing them."""
from __future__ import annotations

import inspect
import itertools
import json
import shutil
import socket
import sqlite3
import ssl

import httpx

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.integrations import http_cliente
from emuwarez_uploadrr.services import screenshot_health as sh
from emuwarez_uploadrr.services.upload_execution import capturas_alojadas as ca
from tests.test_capturas_alojadas import _nobs, _peli_subida, _sembrado
from tests.test_subida_por_tracker import db_conn  # noqa: F401

_FIXTURES_COMPARTIDAS = (db_conn,)

PUBLIC_IP = "93.184.216.34"
PNG = b"\x89PNG\r\n\x1a\n"  # what a real screenshot starts with


@pytest.fixture(autouse=True)
def _own_slots(monkeypatch):
    """Each test has its own request slots: one a stub leaves taken (or a thread gives back late) can't reach another."""
    import threading
    monkeypatch.setattr(sh, "_SLOTS", threading.BoundedSemaphore(sh.WORKERS))


@pytest.fixture(autouse=True)
def _names_resolve_to_a_public_address(monkeypatch):
    """The test hosts don't exist: every name resolves to one public address unless a test says otherwise."""
    monkeypatch.setattr(http_cliente, "_resolver", lambda host, port, **kw: [(2, 1, 6, "", (PUBLIC_IP, port))])


def _saved(conn, tmp_path):
    """A completed upload with 4 hosted screenshots on i.ibb.co, stored as artifacts."""
    uploadrr, ruta, iid, job = _peli_subida(conn, tmp_path)
    assert ca.guardar(job, str(uploadrr), str(ruta), ca.huellas(str(ruta))) == 4
    return uploadrr, ruta, iid, job


def _one_url_each(conn):
    """Drop the screenshots' separate raw_url, so each is asked by one URL (for the tests that count asks)."""
    conn.execute("UPDATE upload_artifacts SET raw_json = json_remove(raw_json, '$.raw_url') "
                 "WHERE artifact_type = 'captura'")
    conn.commit()


def _dead_rows(conn):
    return conn.execute("SELECT upload_job_id, url, value FROM upload_artifacts WHERE artifact_type = 'captura_caida' "
                        "ORDER BY url").fetchall()


# ---- one URL -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer, direct, state", [
    ((200, "image/png", PNG), True, sh.OK),
    ((200, "image/png", b"<html>error</html>"), True, sh.ANSWERED),  # an error page sent as image/png
    ((200, "image/avif", b"\x00\x00\x00\x1cftypavif"), True, sh.OK),
    ((200, "text/html; charset=utf-8"), True, sh.ANSWERED),  # a maintenance or anti-bot page: no verdict
    ((200, "text/html"), False, sh.OK),          # a host's page for the image is a web page
    ((404, "text/html"), True, sh.GONE),
    ((410, "text/html"), True, sh.GONE),
    ((500, "text/html"), True, sh.ANSWERED),     # the host is up, the screenshot can't be judged
    ((403, "text/html"), True, sh.ANSWERED),
    ((200, "application/json"), True, sh.ANSWERED),  # an error in JSON doesn't say the image loads again
    ((204, ""), True, sh.ANSWERED),
    ((200, "application/octet-stream", b"\x89PNG\r\n\x1a\n"), True, sh.OK),  # an image by its first bytes
    ((200, "application/octet-stream", b"RIFF\x00\x00\x00\x00WEBPVP8 "), True, sh.OK),
])
def test_probe_reads_the_answer(monkeypatch, answer, direct, state):
    status, kind, *body = answer
    body = body[0] if body else (b"" if status == 204 else b"x")
    _transport(monkeypatch, lambda request: httpx.Response(status, headers={"content-type": kind} if kind else {},
                                                           stream=httpx.ByteStream(body)))
    assert sh.probe("https://i.ibb.co/a.png", direct) == state


def _by_name(handler):
    """The client connects to the checked address and sends the name as Host: the fake hosts answer by name."""
    def named(request):
        connected.append(request.url.host)
        request.url = request.url.copy_with(host=request.headers["host"].split(":")[0])
        return handler(request)

    connected: list[str] = []
    named.connected = connected
    return named


def _transport(monkeypatch, handler):
    named = _by_name(handler)
    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", httpx.MockTransport(named))
    monkeypatch.setattr(http_cliente, "_clientes", {})
    return named.connected


def _tls_error():
    try:
        raise ssl.SSLCertVerificationError("certificate verify failed: unable to get local issuer certificate")
    except ssl.SSLError as cause:
        try:
            raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed") from cause
        except httpx.ConnectError as exc:
            return exc


@pytest.mark.parametrize("error, state", [
    (httpx.ConnectError("no route"), sh.NO_ANSWER),          # the host can't be reached
    (_tls_error(), sh.UNKNOWN),                              # it answered, with a certificate we don't trust
    (httpx.ReadTimeout("slow"), sh.UNKNOWN),
    (httpx.RemoteProtocolError("cut"), sh.UNKNOWN),         # it answered, badly
])
def test_probe_without_a_connection_or_in_time(monkeypatch, error, state):
    def fail(request):
        raise error

    _transport(monkeypatch, fail)
    assert sh.probe("https://x.example/a.png", True) == state


def test_a_name_that_does_not_resolve_is_no_answer(monkeypatch):
    def unknown_name(host, port, **kw):
        raise socket.gaierror("Name or service not known")

    monkeypatch.setattr(http_cliente, "_resolver", unknown_name)
    _transport(monkeypatch, lambda request: pytest.fail("a name that doesn't resolve is not asked"))
    assert sh.probe("https://gone.example/a.png", True) == sh.NO_ANSWER


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "192.168.1.10", "169.254.169.254", "::1", "fd00::1"])
def test_a_private_address_is_never_asked(monkeypatch, address):
    asked = []

    def resolve(host, port, **kw):
        return [(2, 1, 6, "", ((address if host == "nas.example" else PUBLIC_IP), port))]

    def answer(request):
        asked.append(request.url.host)
        if request.url.host == "i.example":
            return httpx.Response(302, headers={"location": "http://nas.example:8080/admin"})
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG))

    monkeypatch.setattr(http_cliente, "_resolver", resolve)
    _transport(monkeypatch, answer)
    # Neither as the first address nor behind a redirect; it's no verdict either way (behind a redirect the first host
    # did answer, so it counts as up).
    assert sh.probe("https://nas.example/a.png", True) == sh.UNKNOWN
    assert sh.probe("https://i.example/a.png", True) == sh.ANSWERED
    assert asked == ["i.example"]


def test_the_connection_goes_to_the_checked_address(monkeypatch):
    lookups = iter([PUBLIC_IP, "127.0.0.1"])  # a name that answers differently the second time (DNS rebinding)
    monkeypatch.setattr(http_cliente, "_resolver", lambda host, port, **kw: [(2, 1, 6, "", (next(lookups), port))])
    connected = _transport(monkeypatch, lambda request: httpx.Response(
        200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG)))
    assert sh.probe("https://i.example/a.png", True) == sh.OK
    assert connected == [PUBLIC_IP]


def test_a_redirect_body_is_not_read(monkeypatch):
    read = []

    class Endless(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(1024):
                read.append(1)
                yield PNG + b"x" * 1024

    def answer(request):
        if request.url.host == "i.example":
            return httpx.Response(302, headers={"location": "https://cdn.example/a.png"}, stream=Endless())
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=Endless())

    _transport(monkeypatch, answer)
    assert sh.probe("https://i.example/a.png", True) == sh.OK
    assert len(read) <= 2  # only the start of the final image


def test_a_redirect_loop_is_not_a_silent_host(monkeypatch):
    _transport(monkeypatch, lambda request: httpx.Response(302, headers={"location": str(request.url)}))
    assert sh.probe("https://x.example/a.png", True) == sh.ANSWERED  # it answered: up, but no verdict


def test_a_call_that_never_returns_is_unknown(monkeypatch):
    def out_of_time(funcion, segundos):  # a DNS lookup that hangs past the whole-call limit
        raise http_cliente.PlazoAgotado()

    monkeypatch.setattr(http_cliente, "con_plazo", out_of_time)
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


def test_a_silent_host_is_asked_twice(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    asked: list[str] = []

    def flaky(url, direct):
        asked.append(url)
        if "ibb" in url and asked.count(url) == 1:
            return sh.NO_ANSWER  # a reset the first time only
        return sh.OK

    db_conn.execute("UPDATE upload_artifacts SET url = REPLACE(url, 'i.ibb.co', 'other.example') "
                    "WHERE artifact_type = 'captura' AND url LIKE '%Peli-3.png'")
    db_conn.commit()
    result = sh.check(db_conn, probe_fn=flaky)
    assert result["dead"] == [] and _dead_rows(db_conn) == []
    assert len(asked) == 4 + 3


def test_the_second_ask_keeps_to_the_time_too(db_conn, tmp_path, monkeypatch):
    _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    monkeypatch.setattr(sh, "ROUND", 4)
    asked: list[str] = []
    # In time for the deadline and the 4 first asks; past it by the second ask.
    looks = itertools.count()
    result = sh.check(db_conn, probe_fn=lambda url, direct: asked.append(url) or sh.NO_ANSWER, budget_s=3,
                      clock=lambda: 0 if next(looks) < 5 else 5)
    assert len(asked) == 4 and result["checked"] == 4 and result["dead"] == []


def test_a_round_stops_asking_when_the_time_is_up(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    asked: list[str] = []
    looks = itertools.count()
    # One round of 4 (ROUND is 40): the time runs out after the deadline and two asks, inside the round.
    result = sh.check(db_conn, probe_fn=lambda url, direct: asked.append(url) or sh.NO_ANSWER, budget_s=3,
                      clock=lambda: 0 if next(looks) < 3 else 5)
    assert len(asked) == 2 and result["checked"] == 2 and result["dead"] == []


def test_one_run_stops_at_its_time_and_the_next_goes_on(db_conn, tmp_path, monkeypatch):
    _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    monkeypatch.setattr(sh, "ROUND", 1)
    asked: list[str] = []

    def run(**kw):
        return sh.check(db_conn, probe_fn=lambda url, direct: asked.append(url) or sh.OK, **kw)

    # The clock moves one second per look: with 3 s, two rounds fit.
    ticks = iter(range(100))
    assert run(budget_s=3, clock=lambda: next(ticks))["checked"] == 2
    ticks = iter(range(100))
    assert run(budget_s=3, clock=lambda: next(ticks))["checked"] == 2
    assert len(set(asked)) == 4  # the second run went on where the first stopped
    assert run()["checked"] == 4  # one that finishes leaves the cursor at the top
    assert db_conn.execute("SELECT value FROM app_state WHERE key = ?", (sh.CURSOR_KEY,)).fetchone()[0] == ""


def test_a_direct_link_sent_to_a_placeholder_is_not_an_image(monkeypatch):
    def answer(request):
        if request.url.path == "/abc.png":
            return httpx.Response(302, headers={"location": "https://i.example/removed.png"})
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG))

    _transport(monkeypatch, answer)
    assert sh.probe("https://i.example/abc.png", True) == sh.NOT_IMAGE
    assert sh.probe("https://i.example/removed.png", True) == sh.OK
    assert sh.probe("https://i.example/abc.png", False) == sh.OK  # a host's page may move: only direct links count


def test_a_direct_link_sent_to_some_web_page_is_no_verdict(monkeypatch):
    def answer(request):
        if request.url.path == "/abc.png":
            return httpx.Response(302, headers={"location": "https://i.example/"})
        return httpx.Response(200, headers={"content-type": "text/html"}, stream=httpx.ByteStream(b"<html>"))

    _transport(monkeypatch, answer)
    # The host's home page or a maintenance page may be passing: only a «removed» destination says it's gone.
    assert sh.probe("https://i.example/abc.png", True) == sh.ANSWERED


@pytest.mark.parametrize("name, state", [
    ("image_not_found.gif", sh.NOT_IMAGE), ("404.png", sh.NOT_IMAGE), ("deleted-image.jpg", sh.NOT_IMAGE),
    ("a404b.png", sh.OK), ("removedx.png", sh.OK), ("abc.png", sh.OK),
])
def test_only_whole_words_name_a_placeholder(monkeypatch, name, state):
    def answer(request):
        if request.url.host == "i.example":
            return httpx.Response(302, headers={"location": f"https://cdn.example/x/{name}"})
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG))

    _transport(monkeypatch, answer)
    assert sh.probe("https://i.example/abc.png", True) == state


def test_a_direct_link_moved_to_a_cdn_still_loads(monkeypatch):
    def answer(request):
        if request.url.host == "i.example":
            return httpx.Response(301, headers={"location": "https://cdn.example/2026/12/abc.png"})
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG))

    _transport(monkeypatch, answer)
    assert sh.probe("https://i.example/abc.png", True) == sh.OK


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
    assert status == "completed" and summary == "4 capturas comprobadas, 4 caídas en una subida."
    notes = db_conn.execute("SELECT event_type, title, body, entity_type, entity_id, level FROM notifications").fetchall()
    assert [tuple(n)[:2] for n in notes] == [("capturas_caidas", "Capturas caídas en una subida")]
    assert tuple(notes[0])[3:] == ("upload_job", job, "warning")
    sh.run_task(db_conn)
    assert db_conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 1


def test_the_bell_note_is_written_with_the_rows(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import notification_center
    _saved(db_conn, tmp_path)
    forwarded = []
    monkeypatch.setattr(notification_center, "forward", lambda conn, kind, *a, **kw: forwarded.append(
        (kind, conn.in_transaction)))
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE)
    assert db_conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 1
    assert forwarded == [("capturas_caidas", False)]  # the chats are told once it's all committed


def test_a_later_loss_in_the_same_upload_warns_again(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    assert sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)["new_jobs"]
    assert not sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)[
        "new_jobs"]
    assert sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith(("0.png", "1.png")) else sh.OK)[
        "new_jobs"]


def test_a_second_run_while_one_asks_skips(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    assert sh._RUNNING.acquire(blocking=False)
    try:
        status, summary = sh.run_task(db_conn)
    finally:
        sh._RUNNING.release()
    assert (status, summary) == ("already_running", "Ya hay una comprobación de capturas en marcha.")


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
    assert summary == "4 screenshots checked, 4 dead in one upload."


# ---- «Subir también a…» doesn't reuse them -------------------------------------------------------------------------

def test_dead_screenshots_are_not_passed_on(db_conn, tmp_path):
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None
    assert not (uploadrr / "tmp" / ruta.name / "meta.json").exists()


def test_a_failed_upload_with_the_same_screenshots_does_not_pass_them_on(db_conn, tmp_path):
    uploadrr, ruta, iid, job = _saved(db_conn, tmp_path)
    # A later failed job of the same file kept the same hosted screenshots; the weekly check only reads completed ones.
    row = dict(db_conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job,)).fetchone())
    row.pop("id")
    row["status"] = "failed"
    cur = db_conn.execute(f"INSERT INTO upload_jobs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                          tuple(row.values()))
    failed = cur.lastrowid
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, raw_json, created_at) "
                    "SELECT ?, artifact_type, url, value, raw_json, created_at FROM upload_artifacts "
                    "WHERE upload_job_id = ? AND artifact_type IN ('captura', 'huella_capturas')", (failed, job))
    db_conn.commit()
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    assert {r[0] for r in _dead_rows(db_conn)} == {job}
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None


def test_a_kept_preparation_loses_only_its_dead_screenshots(db_conn, tmp_path):
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    meta_path = uploadrr / "tmp" / ruta.name / "meta.json"
    before = json.loads(meta_path.read_text(encoding="utf-8"))
    line = ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))
    assert line == "Capturas: 1 de la preparación anterior ya no cargan; Uploadrr las vuelve a subir."
    after = json.loads(meta_path.read_text(encoding="utf-8"))
    main = after["image_list"]["main"]
    assert [bool(img.get("img_url")) for img in main] == [False, True, True, True]
    assert not any(k in main[0] for k in ("img_url", "raw_url", "web_url"))
    assert main[0]["local_file"] == before["image_list"]["main"][0]["local_file"]
    assert after["pasos_hechos"] == before["pasos_hechos"]  # BASE.torrent and the rest stay as they were
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None  # nothing left to drop


def test_the_open_detail_is_told_when_its_screenshots_change(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import events
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    seen = []
    monkeypatch.setattr(events, "publish", lambda kind, data=None: seen.append((kind, data)))
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)  # no change
    sh.check(db_conn, probe_fn=lambda url, direct: sh.OK)  # back
    assert seen == [("capturas-comprobadas", {"job_ids": [job]})] * 2


def test_the_bell_note_stays_out_of_the_chats_by_default():
    from emuwarez_uploadrr.services.notification_center import SOLO_UI_POR_DEFECTO
    assert "capturas_caidas" in SOLO_UI_POR_DEFECTO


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


def test_a_screenshot_listed_twice_counts_once(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    # A pack lists a main screenshot again under its episode.
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, raw_json, created_at) "
                    "SELECT upload_job_id, artifact_type, url, value, raw_json, created_at FROM upload_artifacts "
                    "WHERE upload_job_id = ? AND artifact_type = 'captura' AND url LIKE '%Peli-0.png'", (job,))
    db_conn.commit()
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    assert sh.counts(db_conn, job) == (1, 4)


# ---- second review: isolation, limits, integrity -------------------------------------------------------------------

def test_the_proxy_is_chosen_on_the_url_as_given(monkeypatch):
    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", None)
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy", "NO_PROXY",
                "no_proxy"):
        monkeypatch.delenv(var, raising=False)
    url = httpx.URL("https://i.example/a.png")
    assert http_cliente._proxy_para(url) is None
    monkeypatch.setenv("ALL_PROXY", "http://proxy.lan:3128")
    assert http_cliente._proxy_para(url) == "http://proxy.lan:3128"
    monkeypatch.setenv("HTTPS_PROXY", "http://other.lan:8080")
    assert http_cliente._proxy_para(url) == "http://other.lan:8080"
    monkeypatch.setenv("NO_PROXY", "i.example")
    assert http_cliente._proxy_para(url) is None  # decided on the name, before it's swapped for the address
    monkeypatch.setenv("NO_PROXY", "i.example:8443")  # a host left out only on one port
    assert http_cliente._proxy_para(httpx.URL("https://i.example:8443/a.png")) is None
    assert http_cliente._proxy_para(url) == "http://other.lan:8080"
    monkeypatch.setenv("NO_PROXY", "i.example:443")  # the scheme's default port, which httpx drops from the URL
    assert http_cliente._proxy_para(httpx.URL("https://i.example:443/a.png")) is None
    assert http_cliente._proxy_para(url) is None


def test_the_next_public_address_is_tried_when_one_doesnt_answer(monkeypatch):
    monkeypatch.setattr(http_cliente, "_resolver",
                        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port)),
                                                  (2, 1, 6, "", ("93.184.216.35", port))])
    tried = []

    def handler(request):
        tried.append(request.url.host)
        if request.url.host == "93.184.216.34":
            raise httpx.ConnectError("connection refused")
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(b"\x89PNG"))

    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", httpx.MockTransport(handler))
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.OK
    assert tried == ["93.184.216.34", "93.184.216.35"]


def test_a_redirect_to_a_host_that_doesnt_answer_isnt_the_first_host_gone(monkeypatch):
    def handler(request):
        if request.headers["host"] == "i.ibb.co":
            return httpx.Response(302, headers={"location": "https://cdn.example/a.png"})
        raise httpx.ConnectError("connection refused")

    _transport(monkeypatch, lambda request: handler(request))
    # i.ibb.co answered (with the redirect): it is up, and nothing can be judged.
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.ANSWERED


def test_a_redirect_to_a_name_that_doesnt_resolve_isnt_the_first_host_gone(monkeypatch):
    def resolve(host, port, **kw):
        if host == "cdn.example":
            raise OSError("Name or service not known")
        return [(2, 1, 6, "", (PUBLIC_IP, port))]

    monkeypatch.setattr(http_cliente, "_resolver", resolve)
    _transport(monkeypatch, lambda request: httpx.Response(302, headers={"location": "https://cdn.example/a.png"}))
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.ANSWERED


def test_a_redirect_that_fails_keeps_the_host_up_for_its_other_screenshots(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    # One screenshot's redirect leads nowhere and the others get no answer: the host did answer, so none is dead.
    sh.check(db_conn, probe_fn=lambda url, direct: sh.ANSWERED if url.endswith("Peli-0.png") else sh.NO_ANSWER)
    assert _dead_rows(db_conn) == []


def test_a_tls_failure_then_a_refused_address_is_no_verdict(monkeypatch):
    monkeypatch.setattr(http_cliente, "_resolver",
                        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port)),
                                                  (2, 1, 6, "", ("93.184.216.35", port))])

    def handler(request):
        if request.url.host == "93.184.216.34":
            raise _tls_error()  # it answered, with a certificate that doesn't check
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", httpx.MockTransport(handler))
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.UNKNOWN


def test_each_hop_has_its_own_client(monkeypatch):
    made = []
    real = http_cliente._cliente_de_un_salto

    def counted(proxy):
        made.append(proxy)
        return real(proxy)

    monkeypatch.setattr(http_cliente, "_cliente_de_un_salto", counted)

    def answer(request):
        if request.url.host == "i.example":
            return httpx.Response(302, headers={"location": "https://cdn.example/a.png"})
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG))

    _transport(monkeypatch, answer)
    assert sh.probe("https://i.example/a.png", True) == sh.OK
    # One per name: a connection pinned for one name never serves another on the same address.
    assert made == [None, None] and http_cliente._clientes == {}


def test_an_abandoned_request_keeps_its_slot(monkeypatch):
    import threading
    release = threading.Event()
    started = []

    def stuck(url, **kw):
        started.append(url)
        release.wait(5)
        raise http_cliente.ErrorConexion("late")

    monkeypatch.setattr(http_cliente, "pedir_publica", stuck)
    monkeypatch.setattr(sh, "TIMEOUT_S", 0.05)
    monkeypatch.setattr(sh, "_SLOTS", threading.BoundedSemaphore(2))
    try:
        assert [sh.probe(f"https://x.example/{i}.png", True) for i in range(3)] == [sh.UNKNOWN, sh.UNKNOWN, None]
        assert len(started) == 2  # the third found no free slot (not asked): the two left behind still hold theirs
    finally:
        release.set()


def test_waiting_for_a_slot_counts_against_the_same_clock_limit(monkeypatch):
    import types
    now = [100.0]
    seen = []

    class Slots:
        def acquire(self, timeout):
            now[0] += 25.0  # a slot frees 25 s into the 30 s limit
            return True

        def release(self):
            pass

    def plazo(fn, seconds):
        seen.append(seconds)
        raise http_cliente.PlazoAgotado()

    monkeypatch.setattr(sh, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(sh, "_SLOTS", Slots())
    monkeypatch.setattr(http_cliente, "con_plazo", plazo)
    assert sh.probe("https://x.example/a.png", True) == sh.UNKNOWN
    assert seen == [sh.TIMEOUT_S * 2 - 25.0]  # only what is left of the one limit
    seen.clear()
    assert sh.probe("https://x.example/a.png", True, limit=20.0) is None  # the run had less time left than that
    assert seen == []


def test_an_upload_deleted_while_asking_is_skipped(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)

    def gone_and_deleted(url, direct):
        from emuwarez_uploadrr.database import db
        with db() as other:  # the user deletes it from the page while the check asks
            other.execute("DELETE FROM upload_artifacts WHERE upload_job_id = ?", (job,))
            other.execute("DELETE FROM upload_jobs WHERE id = ?", (job,))
        return sh.GONE

    result = sh.check(db_conn, probe_fn=gone_and_deleted)
    assert result["new_jobs"] == [] and _dead_rows(db_conn) == []


def test_a_failed_note_keeps_nothing(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import notification_center
    _saved(db_conn, tmp_path)

    def broken(*a, **kw):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(notification_center, "emit", broken)
    with pytest.raises(sqlite3.OperationalError):
        sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE)
    assert _dead_rows(db_conn) == []  # still new for the next run, which warns about them


def _cursor(conn):
    row = conn.execute("SELECT value FROM app_state WHERE key = ?", (sh.CURSOR_KEY,)).fetchone()
    return row[0] if row else None


def test_a_failed_pass_keeps_the_cursor_where_it_was(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import notification_center
    _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    clock = itertools.count()  # each request one second: only the first two fit in the budget

    def broken(*a, **kw):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(notification_center, "emit", broken)
    monkeypatch.setattr(sh, "WORKERS", 1)
    with pytest.raises(sqlite3.OperationalError):
        sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE, budget_s=2, clock=lambda: next(clock))
    assert _cursor(db_conn) is None  # the next run asks those URLs again


def test_a_url_with_no_free_slot_is_not_counted_as_asked(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    urls = sorted(u for (u,) in db_conn.execute("SELECT DISTINCT url FROM upload_artifacts WHERE artifact_type = "
                                                "'captura'").fetchall())
    result = sh.check(db_conn, probe_fn=lambda url, direct: None if url == urls[1] else sh.OK)
    assert urls[1] not in [u for u in urls if u in result.get("dead", [])]
    assert result["checked"] < len(urls)
    assert _cursor(db_conn) == urls[0]  # the next run starts at the one that wasn't asked


def test_the_summary_counts_this_run_only(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE)
    result = sh.check(db_conn, probe_fn=lambda url, direct: sh.UNKNOWN)
    assert (result["dead"], result["jobs"]) == ([], [])
    assert sh.counts(db_conn, job) == (4, 4)  # what was known stays


def test_a_saved_bell_selection_gets_the_note_once(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.settings import get_setting_raw, set_setting
    set_setting(db_conn, "notify.ui.events", "version_available")
    db_conn.commit()
    sh.bell_takes_the_note_once(db_conn)  # at startup, before Settings can save anything
    assert get_setting_raw(db_conn, "notify.ui.events") == "version_available,capturas_caidas"
    set_setting(db_conn, "notify.ui.events", "version_available")  # the user takes it out
    db_conn.commit()
    sh.bell_takes_the_note_once(db_conn)  # the next start
    monkeypatch.setattr(sh, "probe", lambda url, direct: sh.UNKNOWN)
    sh.run_task(db_conn)  # and the task doesn't touch it
    assert get_setting_raw(db_conn, "notify.ui.events") == "version_available"


def test_the_app_start_turns_the_note_on():
    from emuwarez_uploadrr.web import app as web_app
    assert "_bell_defaults()" in inspect.getsource(web_app._lifespan)


def test_a_failed_rewrite_leaves_the_preparation_as_it_was(db_conn, tmp_path, monkeypatch):
    import os
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    meta_path = uploadrr / "tmp" / ruta.name / "meta.json"
    before = meta_path.read_text(encoding="utf-8")

    def full_disk(src, dst):
        raise OSError("No space left on device")

    monkeypatch.setattr(os, "replace", full_disk)
    with pytest.raises(ca.CapturasSinQuitar):  # not launched: Uploadrr would publish the dead link again
        ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))
    assert meta_path.read_text(encoding="utf-8") == before
    assert [p.name for p in meta_path.parent.iterdir() if p.name.endswith(".nuevo")] == []


def test_a_write_cut_halfway_leaves_the_preparation_as_it_was(db_conn, tmp_path, monkeypatch):
    from pathlib import Path
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    meta_path = uploadrr / "tmp" / ruta.name / "meta.json"
    before = meta_path.read_text(encoding="utf-8")
    real_write = Path.write_text

    def cut(self, data, *a, **kw):
        if self.name.endswith(".nuevo"):
            real_write(self, data[: len(data) // 2], *a, **kw)  # half the JSON is on disk, then the disk fills up
            raise OSError("No space left on device")
        return real_write(self, data, *a, **kw)

    monkeypatch.setattr(Path, "write_text", cut)
    with pytest.raises(ca.CapturasSinQuitar):  # not launched: Uploadrr would publish the dead link again
        ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))
    assert meta_path.read_text(encoding="utf-8") == before
    assert [p.name for p in meta_path.parent.iterdir() if p.name.endswith(".nuevo")] == []


def test_a_cleanup_that_fails_too_still_stops_the_upload(db_conn, tmp_path, monkeypatch):
    import os
    from pathlib import Path
    uploadrr, ruta, iid, _job = _saved(db_conn, tmp_path)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    meta_path = uploadrr / "tmp" / ruta.name / "meta.json"
    before = meta_path.read_text(encoding="utf-8")
    real_unlink = Path.unlink

    def full_disk(src, dst):
        raise OSError("No space left on device")

    def stuck(self, *a, **kw):
        if self.name.endswith(".nuevo"):
            raise OSError("Read-only file system")
        return real_unlink(self, *a, **kw)

    monkeypatch.setattr(os, "replace", full_disk)
    monkeypatch.setattr(Path, "unlink", stuck)
    with pytest.raises(ca.CapturasSinQuitar):  # the plain OSError would be swallowed and Uploadrr launched
        ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr))
    assert meta_path.read_text(encoding="utf-8") == before


def _ca_and_cert(tmp_path, name, hosts):
    """A throwaway CA and a server certificate it signs for `hosts`; returns (ca pem, cert file, key file)."""
    import datetime
    x509 = pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    now = datetime.datetime.now(datetime.timezone.utc)
    window = (now - datetime.timedelta(days=1), now + datetime.timedelta(days=1))

    def build(subject, issuer, key, signer, ca, sans=None):
        b = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(window[0]).not_valid_after(window[1])
             .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False))
        if ca:
            b = b.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                              content_commitment=False, key_encipherment=False,
                                              data_encipherment=False, key_agreement=False, encipher_only=False,
                                              decipher_only=False), critical=True)
        if sans:
            b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in sans]), critical=False)
        return b.sign(signer, hashes.SHA256())

    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"test ca {name}")])
    ca_cert = build(ca_name, ca_name, ca_key, ca_key, True)
    key = ec.generate_private_key(ec.SECP256R1())
    cert = build(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])]), ca_name, key, ca_key, False, hosts)
    pem = serialization.Encoding.PEM
    cert_file, key_file = tmp_path / f"{name}.crt", tmp_path / f"{name}.key"
    cert_file.write_bytes(cert.public_bytes(pem))
    key_file.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return ca_cert.public_bytes(pem).decode(), cert_file, key_file


def test_two_names_on_one_address_never_share_a_tls_connection(tmp_path, monkeypatch):
    """good.test has a certificate the app trusts and bad.test one it doesn't, both on the same address. A kept-alive
    connection from the first request must not carry the second past its own certificate check."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    trusted_ca, good_crt, good_key = _ca_and_cert(tmp_path, "good", ["good.test"])
    _other_ca, bad_crt, bad_key = _ca_and_cert(tmp_path, "bad", ["bad.test"])
    contexts = {}
    for host, crt, key in (("good.test", good_crt, good_key), ("bad.test", bad_crt, bad_key)):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)
        contexts[host] = ctx
    server_ctx = contexts["good.test"]
    server_ctx.sni_callback = lambda sock, name, _ctx: setattr(sock, "context", contexts.get(name, server_ctx)) or None

    class Image(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # keep-alive: a pooled connection would be reused

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", "3")
            self.end_headers()
            self.wfile.write(b"png")

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Image)
    server.socket = server_ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", None)
    monkeypatch.setattr(http_cliente, "_proxy_para", lambda url: None)
    monkeypatch.setattr(http_cliente, "_direcciones_publicas", lambda url: ["127.0.0.1"])
    monkeypatch.setattr(http_cliente, "_contexto_ssl", lambda verify: ssl.create_default_context(cadata=trusted_ca))
    try:
        assert http_cliente.pedir_publica(f"https://good.test:{port}/a.png", timeout=5, limite=10).content == b"png"
        with pytest.raises(http_cliente.ErrorConexion) as caught:
            http_cliente.pedir_publica(f"https://bad.test:{port}/a.png", timeout=5, limite=10)
        assert not caught.value.sin_conexion  # a certificate failure: the host answered
    finally:
        server.shutdown()
        server.server_close()


def test_a_set_with_a_dead_secondary_url_isnt_reused(db_conn, tmp_path):
    uploadrr, ruta, iid, job = _saved(db_conn, tmp_path)
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    row = db_conn.execute("SELECT id, raw_json FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = "
                          "'captura' ORDER BY id LIMIT 1", (job,)).fetchone()
    datos = json.loads(row["raw_json"])
    secondary = "https://i.ibb.co/other/raw.png"
    datos["raw_url"] = secondary
    db_conn.execute("UPDATE upload_artifacts SET raw_json = ? WHERE id = ?", (json.dumps(datos), row["id"]))
    # Another upload has that URL as its main one, and the mark goes there.
    cols = ", ".join(r[1] for r in db_conn.execute("PRAGMA table_info(upload_jobs)") if r[1] != "id")
    other = db_conn.execute(f"INSERT INTO upload_jobs ({cols}) SELECT {cols} FROM upload_jobs WHERE id = ?",
                            (job,)).lastrowid
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, raw_json, created_at) "
                    "VALUES (?, 'captura', ?, '{}', '2026-01-01')", (other, secondary))
    db_conn.commit()
    meta = uploadrr / "tmp" / ruta.name / "meta.json"
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is not None  # reused while it isn't marked
    shutil.rmtree(meta.parent)
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, created_at) "
                    "VALUES (?, 'captura_caida', ?, 'gone', '2026-01-01')", (other, secondary))
    db_conn.commit()
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None
    assert not meta.exists()


def test_a_host_that_answered_with_an_error_isnt_a_host_that_doesnt_answer(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    states = {"Peli-0.png": sh.ANSWERED, "Peli-1.png": sh.NO_ANSWER}

    def probe_fn(url, direct):
        if "ibb.co" in url:
            return states.get(url.rsplit("/", 1)[-1], sh.OK)
        return sh.OK

    sh.check(db_conn, probe_fn=probe_fn)
    assert _dead_rows(db_conn) == []  # i.ibb.co answered (a 5xx) for another of its screenshots


def test_the_bell_keeps_a_selection_saved_meanwhile(db_conn):
    from emuwarez_uploadrr import database
    from emuwarez_uploadrr.services.settings import set_setting
    set_setting(db_conn, "notify.ui.events", "version_available")
    db_conn.commit()
    real_execute = db_conn.execute
    saved = []

    class Conn:
        def execute(self, sql, *a):
            result = real_execute(sql, *a)
            if sql.startswith("SELECT value FROM settings") and not saved:
                saved.append(1)  # the user saves an empty selection between the read and the write
                real_execute("UPDATE settings SET value = '' WHERE key = 'notify.ui.events'")
            return result

    database.activar_evento_en_la_campana(Conn(), "capturas_caidas")
    assert real_execute("SELECT value FROM settings WHERE key = 'notify.ui.events'").fetchone()[0] == ""


def test_a_thread_that_cant_start_gives_its_slot_back(monkeypatch):
    import threading

    def no_thread(fn, seconds):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(http_cliente, "con_plazo", no_thread)
    monkeypatch.setattr(sh, "_SLOTS", threading.BoundedSemaphore(1))
    assert sh.probe("https://x.example/a.png", True) == sh.UNKNOWN
    assert sh._SLOTS.acquire(blocking=False)  # the one slot is free again


def test_a_late_request_gives_its_slot_back_where_it_took_it(monkeypatch):
    import threading
    taken = threading.BoundedSemaphore(sh.WORKERS)
    monkeypatch.setattr(sh, "_SLOTS", taken)
    swapped = threading.BoundedSemaphore(sh.WORKERS)

    def answer(request):
        sh._SLOTS = swapped  # another test's semaphore by the time this request ends
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=httpx.ByteStream(PNG))

    _transport(monkeypatch, answer)
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.OK
    # Both full: the slot went back to the semaphore it came from, not to the one in place when it ended.
    assert all(taken.acquire(blocking=False) for _ in range(sh.WORKERS))
    assert all(swapped.acquire(blocking=False) for _ in range(sh.WORKERS))


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_a_compressed_image_still_counts_as_an_image(monkeypatch, encoding):
    import gzip
    import zlib
    packed = gzip.compress(PNG + b"\0" * 4096) if encoding == "gzip" else zlib.compress(PNG + b"\0" * 4096)
    _transport(monkeypatch, lambda request: httpx.Response(
        200, headers={"content-type": "image/png", "content-encoding": encoding}, stream=httpx.ByteStream(packed)))
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.OK


def test_a_pass_over_many_uploads_counts_them_in_batches(db_conn, tmp_path):
    import sqlite3
    uploadrr, ruta, iid, job = _saved(db_conn, tmp_path)
    urls = [r[0] for r in db_conn.execute(
        "SELECT url FROM upload_artifacts WHERE artifact_type = 'captura' AND upload_job_id = ?", (job,))]
    cols = ", ".join(r[1] for r in db_conn.execute("PRAGMA table_info(upload_jobs)") if r[1] != "id")
    # More uploads than one query may take parameters (lowered here), each with the same dead screenshot URL.
    db_conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
    for n in range(1200):
        new = db_conn.execute(f"INSERT INTO upload_jobs ({cols}) SELECT {cols} FROM upload_jobs WHERE id = ?",
                              (job,)).lastrowid
        db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, raw_json, created_at) "
                        "VALUES (?, 'captura', ?, '{}', '')", (new, urls[0]))
    db_conn.commit()
    result = sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url == urls[0] else sh.OK)
    assert len(result["jobs"]) == 1201


def test_a_404_is_gone_without_reading_its_body(monkeypatch):
    class Stuck(httpx.SyncByteStream):
        def __iter__(self):
            raise httpx.ReadTimeout("the body never comes")
            yield b""

    _transport(monkeypatch, lambda request: httpx.Response(410, stream=Stuck()))
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.GONE


def test_a_timed_out_address_then_a_refused_one_is_no_verdict(monkeypatch):
    monkeypatch.setattr(http_cliente, "_resolver",
                        lambda host, port, **kw: [(2, 1, 6, "", ("93.184.216.34", port)),
                                                  (2, 1, 6, "", ("93.184.216.35", port))])

    def handler(request):
        if request.url.host == "93.184.216.34":
            raise httpx.ConnectTimeout("timed out")
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(http_cliente, "_transporte_de_prueba", httpx.MockTransport(handler))
    assert sh.probe("https://i.ibb.co/a.png", True) == sh.UNKNOWN


def test_no_address_is_tried_once_the_call_is_out_of_time(monkeypatch):
    import time
    asked = []
    monkeypatch.setattr(http_cliente, "_transporte_de_prueba",
                        httpx.MockTransport(lambda request: asked.append(1) or httpx.Response(200)))
    with pytest.raises(http_cliente.ErrorConexion) as exc:
        http_cliente.pedir_publica("https://i.ibb.co/a.png", timeout=15, limite=10, plazo=time.monotonic() - 1)
    assert exc.value.tiempo_agotado and asked == []


def test_a_summary_that_fails_undoes_the_pass(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    real_execute = db_conn.execute

    class Conn:
        def __getattr__(self, name):
            return getattr(db_conn, name)

        def execute(self, sql, *a):
            if sql.startswith("SELECT id FROM upload_jobs WHERE id IN"):
                raise sqlite3.OperationalError("disk I/O error")
            return real_execute(sql, *a)

    with pytest.raises(sqlite3.OperationalError):
        sh.check(Conn(), probe_fn=lambda url, direct: sh.GONE if url.endswith("Peli-0.png") else sh.OK)
    assert _dead_rows(db_conn) == []
    assert not real_execute("SELECT 1 FROM notifications WHERE event_type = 'capturas_caidas'").fetchone()


def test_a_dead_raw_url_marks_the_screenshot(db_conn, tmp_path):
    # The tracker page links and shows raw_url (uploadrr's descgen): a dead one is a broken screenshot there.
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    row = db_conn.execute("SELECT id, url, raw_json FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = "
                          "'captura' ORDER BY id LIMIT 1", (job,)).fetchone()
    datos = json.loads(row["raw_json"])
    datos["raw_url"] = "https://i.ibb.co/full/raw.png"
    db_conn.execute("UPDATE upload_artifacts SET raw_json = ? WHERE id = ?", (json.dumps(datos), row["id"]))
    db_conn.commit()
    asked = []

    def probe_fn(url, direct):
        asked.append(url)
        return sh.GONE if url == "https://i.ibb.co/full/raw.png" else sh.OK

    result = sh.check(db_conn, probe_fn=probe_fn)
    assert "https://i.ibb.co/full/raw.png" in asked
    assert result["dead"] == [row["url"]]  # the mark keys on the stored URL, which sembrar matches
    assert [r["url"] for r in _dead_rows(db_conn)] == [row["url"]]
    # It stays marked while the raw one is dead, and clears once both load.
    sh.check(db_conn, probe_fn=probe_fn)
    assert sh.counts(db_conn, job) == (1, 4)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.OK)
    assert sh.counts(db_conn, job) == (0, 4)


def test_a_healthy_screenshot_with_no_mark_deletes_nothing(db_conn, tmp_path):
    _saved(db_conn, tmp_path)
    statements = []
    db_conn.set_trace_callback(statements.append)
    try:
        sh.check(db_conn, probe_fn=lambda url, direct: sh.OK)
    finally:
        db_conn.set_trace_callback(None)
    assert not [s for s in statements if s.lstrip().upper().startswith("DELETE")]


def test_a_meta_json_that_cant_be_read_stops_the_resume(tmp_path, monkeypatch):
    from pathlib import Path
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"image_list": [{"img_url": "https://i.ibb.co/x/a.png"}]}), encoding="utf-8")
    real_read = Path.read_text

    def flaky(self, *a, **kw):
        if self == meta:
            raise OSError("Input/output error")
        return real_read(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", flaky)
    with pytest.raises(ca.CapturasSinQuitar):  # launching with --resume could reuse the dead links on a later read
        ca._quitar_caidas(meta)


def test_a_meta_json_gone_since_lets_uploadrr_make_them_again(tmp_path):
    assert ca._quitar_caidas(tmp_path / "missing" / "meta.json") is None


def test_a_body_dripped_past_the_deadline_is_cut(monkeypatch):
    # httpx's read timeout is per chunk: a host sending a byte at a time must not keep the slot past the deadline.
    now = [1000.0]
    monkeypatch.setattr(http_cliente.time, "monotonic", lambda: now[0])
    sent = []

    class Drip(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(50):
                now[0] += 1
                sent.append(1)
                yield b"x"

    monkeypatch.setattr(http_cliente, "_transporte_de_prueba",
                        httpx.MockTransport(lambda request: httpx.Response(200, stream=Drip())))
    with pytest.raises(http_cliente.ErrorConexion) as exc:
        http_cliente.pedir_publica("https://i.ibb.co/a.png", timeout=15, limite=1000, plazo=now[0] + 5)
    assert exc.value.tiempo_agotado and exc.value.respondio
    assert len(sent) < 10


def test_a_screenshot_cut_by_the_time_is_asked_whole_next_run(db_conn, tmp_path, monkeypatch):
    _saved(db_conn, tmp_path)  # each screenshot has two URLs: the stored one and its raw_url
    monkeypatch.setattr(sh, "ROUND", 1)
    monkeypatch.setattr(sh, "WORKERS", 1)
    asked: list[str] = []

    def run(**kw):
        return sh.check(db_conn, probe_fn=lambda url, direct: asked.append(url) or sh.OK, **kw)

    ticks = iter(range(100))  # deadline at 4: the first screenshot's two asks fit, the second's first only
    assert run(budget_s=4, clock=lambda: next(ticks))["checked"] == 1
    assert len(asked) == 3
    first_run = list(asked)
    asked.clear()
    assert run()["checked"] == 4
    assert asked[:2] == [first_run[2], first_run[2].replace("/t/", "/")]  # the next run starts at the cut one, whole


def test_the_scan_runs_last_in_its_tick(isolated_db, monkeypatch):
    # It waits on outside hosts for up to its budget: a backup or maintenance due in the same tick goes first.
    from emuwarez_uploadrr.services import scheduler
    order: list[str] = []
    monkeypatch.setattr(scheduler, "claim_due_tasks",
                        lambda conn: [scheduler.TASK_SCREENSHOTS, scheduler.TASK_BACKUP, scheduler.TASK_MAINTENANCE])
    monkeypatch.setattr(scheduler, "run_scheduled_task",
                        lambda conn, key, manual: order.append(key) or {"task_key": key, "status": "completed"})
    scheduler.tick_due_tasks()
    assert order == [scheduler.TASK_BACKUP, scheduler.TASK_MAINTENANCE, scheduler.TASK_SCREENSHOTS]


def _add_shot(conn, job, url, **fields):
    conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, raw_json, created_at) "
                 "VALUES (?, 'captura', ?, ?, 'now')", (job, url, json.dumps(fields)))
    conn.commit()


def test_a_screenshot_listed_twice_stays_dead_while_either_raw_link_is(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    shared = "https://img.example/t/shared.png"
    _add_shot(db_conn, job, shared, img_url=shared, raw_url="https://img.example/episode.png")
    _add_shot(db_conn, job, shared, img_url=shared, raw_url="https://img.example/main.png")
    dead_one = lambda url, direct: sh.GONE if url.endswith("episode.png") else sh.OK  # noqa: E731
    sh.check(db_conn, probe_fn=dead_one)
    assert [r["url"] for r in _dead_rows(db_conn)] == [shared]
    sh.check(db_conn, probe_fn=dead_one)  # the healthy row must not take the mark away
    assert [r["url"] for r in _dead_rows(db_conn)] == [shared]


def test_a_raw_link_two_screenshots_share_is_asked_once(db_conn, tmp_path, monkeypatch):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    monkeypatch.setattr(sh, "WORKERS", 1)  # one thread: the order is fixed and the shared answer is what's tested
    raw = "https://img.example/full.png"
    _add_shot(db_conn, job, "https://img.example/t/a.png", img_url="https://img.example/t/a.png", raw_url=raw)
    _add_shot(db_conn, job, "https://img.example/t/b.png", img_url="https://img.example/t/b.png", raw_url=raw)
    answers = iter([sh.GONE, sh.OK])
    asked: list[str] = []

    def probe_fn(url, direct):
        asked.append(url)
        return next(answers) if url == raw else sh.OK

    sh.check(db_conn, probe_fn=probe_fn)
    assert asked.count(raw) == 1
    assert sorted(r["url"] for r in _dead_rows(db_conn)) == ["https://img.example/t/a.png",
                                                              "https://img.example/t/b.png"]


def test_a_link_that_is_an_image_somewhere_is_asked_as_one(db_conn, tmp_path):
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    page = "https://img.example/view/a"
    _add_shot(db_conn, job, "https://img.example/t/a.png", img_url="https://img.example/t/a.png", raw_url=page)
    _add_shot(db_conn, job, page, web_url=page)  # the same link stored as the host's page, listed later
    flags: dict[str, bool] = {}
    sh.check(db_conn, probe_fn=lambda url, direct: flags.setdefault(url, direct) and sh.OK or sh.OK)
    assert flags[page] is True


def test_a_failed_upload_sharing_the_dead_raw_link_isnt_reused(db_conn, tmp_path):
    # A completed upload A and a failed one B keep different stored URLs but the same raw link. The check only reads
    # A; when that raw link dies, B's set must not be reused either.
    uploadrr, ruta, iid, job = _saved(db_conn, tmp_path)
    shutil.rmtree(uploadrr / "tmp" / ruta.name)
    rows = db_conn.execute("SELECT id, raw_json FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = "
                           "'captura' ORDER BY id", (job,)).fetchall()
    cols = ", ".join(r[1] for r in db_conn.execute("PRAGMA table_info(upload_jobs)") if r[1] != "id")
    failed = db_conn.execute(f"INSERT INTO upload_jobs ({cols}) SELECT {cols} FROM upload_jobs WHERE id = ?",
                             (job,)).lastrowid
    db_conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (failed,))
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, raw_json, created_at) "
                    "SELECT ?, artifact_type, url, value, raw_json, created_at FROM upload_artifacts "
                    "WHERE upload_job_id = ? AND artifact_type = 'huella_capturas'", (failed, job))
    shared_raw = json.loads(rows[0]["raw_json"])["raw_url"]
    for row in rows:
        datos = json.loads(row["raw_json"])
        datos["img_url"] = datos["img_url"].replace("/t/", "/thumb-b/")  # B's own stored URL
        db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, raw_json, created_at) "
                        "VALUES (?, 'captura', ?, ?, 'now')", (failed, datos["img_url"], json.dumps(datos)))
    db_conn.commit()
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url == shared_raw else sh.OK)
    assert ca._caidas_entre(db_conn, {shared_raw}) == {shared_raw}
    meta = uploadrr / "tmp" / ruta.name / "meta.json"
    assert ca.sembrar(_nobs(db_conn, iid, ruta), str(uploadrr)) is None  # neither A's set nor B's
    assert not meta.exists()


def test_a_kept_preparation_drops_a_dead_raw_link_marked_under_another_url(db_conn, tmp_path):
    uploadrr, ruta, iid, job = _saved(db_conn, tmp_path)
    meta = uploadrr / "tmp" / ruta.name / "meta.json"
    shared_raw = "https://i.ibb.co/shared/raw.png"
    data = json.loads(meta.read_text(encoding="utf-8"))
    main = data["image_list"]["main"] if isinstance(data["image_list"], dict) else data["image_list"]
    main[0]["raw_url"] = shared_raw
    meta.write_text(json.dumps(data), encoding="utf-8")
    other = "https://img.example/t/other.png"
    db_conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, raw_json, created_at) "
                    "VALUES (?, 'captura_caida', ?, 'gone', ?, 'now')", (job, other, json.dumps({"links": [shared_raw]})))
    db_conn.commit()
    assert ca._quitar_caidas(meta) is not None
    data = json.loads(meta.read_text(encoding="utf-8"))
    main = data["image_list"]["main"] if isinstance(data["image_list"], dict) else data["image_list"]
    assert not any(shared_raw in (img.get("raw_url"), img.get("img_url")) for img in main)


def test_a_shared_link_asked_by_two_threads_is_one_request(db_conn, tmp_path, monkeypatch):
    # Two screenshots in one round share a raw link: only one request goes out and both wait for it, so a second
    # answer can't race the first (and a passing failure is still asked again).
    import threading
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    raw = "https://img.example/full.png"
    for name in ("a", "b", "c", "d"):
        _add_shot(db_conn, job, f"https://img.example/t/{name}.png", img_url=f"https://img.example/t/{name}.png",
                  raw_url=raw)
    calls: list[str] = []
    lock = threading.Lock()

    def probe_fn(url, direct):
        if url != raw:
            return sh.OK
        with lock:
            calls.append(url)
            n = len(calls)
        if n == 1:
            import time
            time.sleep(0.2)  # the other threads reach the shared link while this request is out
            return sh.NO_ANSWER
        return sh.OK  # the one retry of a link that didn't answer

    sh.check(db_conn, probe_fn=probe_fn)
    assert len(calls) == 2  # the first request and its one retry, whatever the threads did
    assert _dead_rows(db_conn) == []


def test_an_overlapping_run_leaves_the_schedule_alone(isolated_db, monkeypatch):
    # "Run now" while the weekly scan is going: the second caller must not retire the first one's claim.
    from emuwarez_uploadrr.database import connect, db_path, init_db
    from emuwarez_uploadrr.services import scheduler
    conn = connect(db_path())
    init_db(conn)
    try:
        scheduler.ensure_default_tasks(conn)
        conn.execute("UPDATE scheduled_tasks SET next_run_at = '2026-01-01T00:05:00+00:00', last_status = NULL "
                     "WHERE task_key = ?", (scheduler.TASK_SCREENSHOTS,))
        conn.commit()
        assert sh._RUNNING.acquire(blocking=False)
        try:
            result = scheduler.run_scheduled_task(conn, scheduler.TASK_SCREENSHOTS, manual=True)
        finally:
            sh._RUNNING.release()
        row = conn.execute("SELECT next_run_at, last_status FROM scheduled_tasks WHERE task_key = ?",
                           (scheduler.TASK_SCREENSHOTS,)).fetchone()
        assert result["status"] == "skipped"
        assert (row["next_run_at"], row["last_status"]) == ("2026-01-01T00:05:00+00:00", None)
        # Its history row says «skipped», a status the UI knows, never the internal one.
        assert not conn.execute("SELECT 1 FROM task_runs WHERE status = 'already_running'").fetchone()
        assert conn.execute("SELECT 1 FROM task_runs WHERE status = 'skipped'").fetchone()
    finally:
        conn.close()


def test_a_raw_link_that_fails_later_joins_the_existing_mark(db_conn, tmp_path):
    # The stored URL fails first, the raw link in a later run: the mark must learn the raw link too, or another
    # upload sharing it could still reuse it.
    _u, _r, _i, job = _saved(db_conn, tmp_path)
    _one_url_each(db_conn)
    stored, raw = "https://img.example/t/a.png", "https://img.example/a.png"
    _add_shot(db_conn, job, stored, img_url=stored, raw_url=raw)
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url == stored else sh.OK)
    assert ca._caidas_entre(db_conn, {raw}) == set()
    sh.check(db_conn, probe_fn=lambda url, direct: sh.GONE if url in (stored, raw) else sh.OK)
    assert ca._caidas_entre(db_conn, {raw}) == {raw}
    assert len(_dead_rows(db_conn)) == 1
