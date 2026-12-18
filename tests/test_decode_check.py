"""Whole-file decode check (services/decode_check.py) and its routes under /api/library/{id}/decode-check."""
from __future__ import annotations

import os
import shutil
import subprocess
import time

import pytest

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import decode_check as dc

HAS_FFMPEG = shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="needs ffmpeg")


@pytest.fixture(autouse=True)
def _clean_state():
    dc._state.clear()
    dc._running.update(item_id=None, process=None)
    yield
    dc.stop_all()
    dc._state.clear()
    dc._running.update(item_id=None, process=None)


def _wait(item_id: int, timeout: float = 60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        state = dc.status(item_id)
        if state["status"] not in ("running",):
            return state
        time.sleep(0.1)
    raise AssertionError("the check did not finish")


def _make(path, seconds: int = 4) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=d={seconds}:s=320x240",
                    "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-c:a", "aac", str(path)],
                   check=True, capture_output=True)


# ---- the verdict ---------------------------------------------------------------------------------------------------

def test_clean_run_is_ok():
    assert dc.verdict(0, [], 120.0, 120.5)["status"] == "ok"


def test_error_lines_or_exit_code_are_errors():
    assert dc.verdict(0, ["[aac] Invalid data"], 120.0, 120.0)["status"] == "errors"
    assert dc.verdict(1, [], 120.0, 120.0)["status"] == "errors"


def test_a_run_that_stops_early_is_a_cut_file():
    result = dc.verdict(0, [], 3000.0, 6000.0)
    assert result == {"status": "errors",
                      "message": "La descodificación se paró en 0:50:00 de 1:40:00: el archivo parece cortado."}


def test_without_a_known_length_only_errors_count():
    assert dc.verdict(0, [], 10.0, None)["status"] == "ok"


def test_english_text():
    set_language("en")
    try:
        assert dc.verdict(0, [], 10.0, None)["message"] == "It decoded all the way through without errors."
    finally:
        set_language("es")


def test_command_maps_only_video_and_audio():
    cmd = dc.command("/m/a.mkv")
    assert cmd[:2] == ["ffmpeg", "-nostdin"] and "-xerror" in cmd
    assert cmd[cmd.index("-i") + 1] == "/m/a.mkv" and ["-map", "0:v?", "-map", "0:a?"] == cmd[8:12]
    assert cmd[-3:] == ["-progress", "pipe:1", "-nostats"]


# ---- starting and running ------------------------------------------------------------------------------------------

def test_missing_file_is_refused(tmp_path):
    assert dc.start(1, str(tmp_path / "none.mkv"), None)["status"] == "failed"
    assert dc.status(1) == {"status": "idle"}


@needs_ffmpeg
def test_a_good_file_decodes(tmp_path):
    good = tmp_path / "good.mkv"
    _make(good)
    assert dc.start(7, str(good), 4.0)["status"] == "running"
    state = _wait(7)
    assert state["status"] == "ok" and state["percent"] == 100 and state["error_lines"] == []


@needs_ffmpeg
def test_a_damaged_file_reports_errors(tmp_path):
    bad = tmp_path / "bad.mkv"
    _make(bad, seconds=10)
    size = bad.stat().st_size
    with open(bad, "r+b") as f:
        f.seek(size // 2)
        f.write(os.urandom(max(4096, size // 5)))
    dc.start(8, str(bad), 10.0)
    state = _wait(8)
    assert state["status"] == "errors" and state["error_count"] >= 1 and state["error_lines"]


@needs_ffmpeg
def test_one_at_a_time(tmp_path, monkeypatch):
    good = tmp_path / "good.mkv"
    _make(good)
    dc._running["item_id"] = 99
    assert dc.start(7, str(good), 4.0)["status"] == "busy"
    dc._running["item_id"] = None


@needs_ffmpeg
def test_cancel(tmp_path, monkeypatch):
    long = tmp_path / "long.mkv"
    _make(long, seconds=4)
    # Read the input slowly so the run is still going when it is cancelled.
    monkeypatch.setattr(dc, "command", lambda p: ["ffmpeg", "-nostdin", "-v", "error", "-re", "-i", p, "-f", "null",
                                                  "-", "-progress", "pipe:1", "-nostats"])
    dc.start(9, str(long), 4.0)
    for _ in range(50):
        if dc._running["process"] is not None:
            break
        time.sleep(0.05)
    assert dc.cancel(9) is True
    assert _wait(9)["status"] == "cancelled"
    assert dc.cancel(9) is False


def test_events_are_published(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(dc, "publish", lambda kind, data: seen.append((kind, data)))
    dc._set(5, status="running")
    assert seen == [("comprobacion-descodificacion", {"item_id": 5, "status": "running"})]


# ---- the routes ----------------------------------------------------------------------------------------------------

def _insert(item_type: str, path: str | None) -> int:
    from emuwarez_uploadrr.database import connect, db_path, init_db
    conn = connect(db_path())
    init_db(conn)
    cur = conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, path, instance_id, instance_type,
                                      instance_name, external_id)
           VALUES (?, 'X', 'Disponible', ?, 1, 'radarr', 'Radarr', ?)""", (item_type, path, f"{item_type}-{path}"))
    conn.commit()
    item_id = cur.lastrowid
    conn.close()
    return item_id


def test_routes(client, auth_headers, tmp_path, monkeypatch):
    f = tmp_path / "film.mkv"
    f.write_bytes(b"x")
    film = _insert("movie", str(f))
    series = _insert("series", None)
    started = {}
    monkeypatch.setattr(dc, "duration_of", lambda p: 60.0)
    monkeypatch.setattr(dc, "start", lambda i, p, d: started.update(i=i, p=p, d=d) or {"status": "running"})

    assert client.get(f"/api/library/{film}/decode-check", headers=auth_headers).json() == {"status": "idle"}
    r = client.post(f"/api/library/{film}/decode-check", headers=auth_headers)
    assert r.status_code == 200 and r.json() == {"status": "running"}
    assert started == {"i": film, "p": str(f), "d": 60.0}
    r = client.post(f"/api/library/{series}/decode-check", headers=auth_headers)
    assert r.status_code == 400 and "película" in r.json()["detail"]
    assert client.post("/api/library/999999/decode-check", headers=auth_headers).status_code == 404
    assert client.delete(f"/api/library/{film}/decode-check", headers=auth_headers).json() == {"cancelled": False}


def test_busy_is_a_409(client, auth_headers, tmp_path, monkeypatch):
    f = tmp_path / "film.mkv"
    f.write_bytes(b"x")
    film = _insert("movie", str(f))
    monkeypatch.setattr(dc, "duration_of", lambda p: None)
    monkeypatch.setattr(dc, "start", lambda i, p, d: {"status": "busy", "message": "ocupado"})
    r = client.post(f"/api/library/{film}/decode-check", headers=auth_headers)
    assert r.status_code == 409 and r.json()["detail"] == "ocupado"


def test_routes_need_a_session(client):
    assert client.get("/api/library/1/decode-check").status_code == 401
