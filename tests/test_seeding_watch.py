"""The notice for uploads that stop seeding (services/seeding_watch.py). qBittorrent's list is fake."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services import notification_center, scheduler, seeding_qbit, seeding_watch
from emuwarez_uploadrr.services.settings import get_setting_raw, set_setting

ROOT = "/data/uploads"
START = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    set_setting(c, "qbit.url", "http://qbit.lan:8080")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def qbit(monkeypatch):
    """{upload name: qBittorrent state}, or None when it doesn't answer."""
    state = {"torrents": {}, "reads": 0, "now": START}

    def listing(url, port, user, password, timeout):
        state["reads"] += 1
        if state["torrents"] is None:
            raise seeding_qbit.ErrorQbit("sin respuesta")
        return [{"hash": name, "name": name, "save_path": ROOT, "content_path": f"{ROOT}/{name}", "state": s,
                 "progress": 1.0} for name, s in state["torrents"].items()]
    monkeypatch.setattr(seeding_qbit, "qbit_listar_torrents", listing)
    return state


@pytest.fixture
def chats(monkeypatch):
    sent = []
    monkeypatch.setattr(notification_center, "_dispatch", lambda _c, event, message, **_k: sent.append(event))
    return sent


def _upload(conn, name, *, finished=START - timedelta(days=30)):
    job_id = conn.execute("INSERT INTO upload_jobs (title, path, prepared_path, status, tracker, finished_at) "
                          "VALUES (?, '/x', ?, 'completed', 'emu', ?)",
                          (f"Peli {name}", f"{ROOT}/{name}", finished.isoformat())).lastrowid
    conn.commit()
    return job_id


def _read(conn, qbit, *, after=timedelta(hours=1), **torrents):
    """The next reading, an hour after the last one unless said otherwise."""
    qbit["torrents"] = torrents
    qbit["now"] += after
    return seeding_watch.run_task(conn, qbit["now"])


def _notes(conn):
    return [(n["title"], n["content_title"], n["link"], n["entity_id"])
            for n in reversed(notification_center.list_notifications(conn))]


def test_one_notice_for_all_after_two_broken_readings(conn, qbit, chats):
    for name in "abc":
        _upload(conn, name)
    _read(conn, qbit, a="stalledUP", b="uploading", c="stoppedUP")
    status, summary = _read(conn, qbit, a="missingFiles", b="error", c="stoppedUP")
    assert (status, summary) == ("completed", "Subidas en qBittorrent: 3. Con archivos perdidos o en error: 2.")
    assert _notes(conn) == []
    _read(conn, qbit, a="missingFiles", b="error", c="stoppedUP")
    assert _notes(conn) == [("2 subidas han dejado de sembrarse", None, "/uploads", None)]
    _read(conn, qbit, a="missingFiles", b="error", c="stoppedUP")
    assert len(_notes(conn)) == 1 and chats == ["seeding_broken"]


def test_a_single_one_opens_its_own_page(conn, qbit, chats):
    job_id = _upload(conn, "a")
    for state in ("uploading", "missingFiles", "missingFiles"):
        _read(conn, qbit, a=state)
    assert _notes(conn) == [("Una subida ha dejado de sembrarse", "Peli a", None, job_id)]


def test_a_restart_or_a_disk_that_takes_a_while_says_nothing(conn, qbit, chats):
    _upload(conn, "a")
    for state in ("uploading", "missingFiles", "uploading", "missingFiles", "uploading"):
        _read(conn, qbit, a=state)
    assert _notes(conn) == []


def test_what_the_first_reading_finds_broken_is_not_news_until_it_seeds_again(conn, qbit, chats):
    _upload(conn, "a")
    for _ in range(3):
        _read(conn, qbit, a="missingFiles")
    assert _notes(conn) == []
    for state in ("uploading", "missingFiles", "missingFiles"):
        _read(conn, qbit, a=state)
    assert len(_notes(conn)) == 1


def test_checking_it_in_between_changes_nothing(conn, qbit, chats):
    _upload(conn, "a")
    for state in ("uploading", "missingFiles", "checkingUP", "missingFiles", "checkingUP", "missingFiles"):
        _read(conn, qbit, a=state)
    assert len(_notes(conn)) == 1


def test_an_upload_broken_from_the_start_is_told_too(conn, qbit, chats):
    _upload(conn, "a")
    _read(conn, qbit, a="uploading")
    _upload(conn, "b")
    for _ in range(2):
        _read(conn, qbit, a="uploading", b="missingFiles")
    assert [n[1] for n in _notes(conn)] == ["Peli b"]


def test_paused_or_taken_out_is_the_users_choice(conn, qbit, chats):
    for name in "ab":
        _upload(conn, name)
    _read(conn, qbit, a="uploading", b="uploading")
    for _ in range(3):
        _read(conn, qbit, a="stoppedUP")
    assert _notes(conn) == []


def test_after_qbittorrent_was_off_it_needs_two_readings_again(conn, qbit, chats):
    """One reading while shutting down and one before the disk mounts the next morning are not two in a row."""
    for name in "ab":
        _upload(conn, name)
    _read(conn, qbit, a="missingFiles", b="uploading")          # «a» was already broken: not news
    _read(conn, qbit, a="missingFiles", b="missingFiles")
    qbit["torrents"] = None
    assert seeding_watch.run_task(conn, qbit["now"] + timedelta(hours=1))[0] == "skipped"
    qbit["now"] += timedelta(hours=2)
    _read(conn, qbit, a="missingFiles", b="missingFiles")
    assert _notes(conn) == []
    _read(conn, qbit, a="missingFiles", b="missingFiles")
    assert [n[1] for n in _notes(conn)] == ["Peli b"]


def test_two_runs_by_hand_are_not_two_readings(conn, qbit, chats):
    _upload(conn, "a")
    _read(conn, qbit, a="uploading")
    for _ in range(3):
        _read(conn, qbit, after=timedelta(seconds=5), a="missingFiles")
    assert _notes(conn) == []


def test_a_dying_disk_gives_two_notices_not_one_per_torrent(conn, qbit, chats):
    names = "abcdef"
    for name in names:
        _upload(conn, name)
    _read(conn, qbit, **dict.fromkeys(names, "uploading"))
    for hour in range(16):
        _read(conn, qbit, **{n: "error" if i <= hour else "uploading" for i, n in enumerate(names)})
    assert [n[0] for n in _notes(conn)] == ["Una subida ha dejado de sembrarse", "5 subidas han dejado de sembrarse"]


def test_first_upload_of_a_new_install_is_told(conn, qbit, chats):
    """With the wrong path in qBittorrent, the first reading already finds it broken."""
    _upload(conn, "a", finished=START)
    for _ in range(2):
        _read(conn, qbit, a="missingFiles")
    assert len(_notes(conn)) == 1


def test_one_torrent_of_two_uploads_counts_once(conn, qbit, chats):
    _upload(conn, "a")
    latest = _upload(conn, "a")
    for state in ("uploading", "missingFiles", "missingFiles"):
        _status, summary = _read(conn, qbit, a=state)
    assert _notes(conn) == [("Una subida ha dejado de sembrarse", "Peli a", None, latest)]
    assert summary == "Subidas en qBittorrent: 1. Con archivos perdidos o en error: 1."


def test_a_notice_that_fails_is_told_later(conn, qbit, chats, monkeypatch):
    _upload(conn, "a")
    _read(conn, qbit, a="uploading")
    _read(conn, qbit, a="missingFiles")
    real = notification_center.emit

    def fail(*_a, **_k):
        raise RuntimeError("no")
    monkeypatch.setattr(notification_center, "emit", fail)
    with pytest.raises(RuntimeError):
        _read(conn, qbit, a="missingFiles")
    conn.commit()       # what run_scheduled_task does to save the failure
    monkeypatch.setattr(notification_center, "emit", real)
    _read(conn, qbit, a="missingFiles")
    assert len(_notes(conn)) == 1


def test_a_second_run_while_one_is_reading_skips(conn, qbit):
    _upload(conn, "a")
    with seeding_watch._RUNNING:
        assert seeding_watch.run_task(conn)[0] == scheduler.ALREADY_RUNNING
    assert qbit["reads"] == 0


def test_the_task_reads_nothing_without_uploads_or_qbittorrent(conn, qbit):
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_SEEDING)["summary"] == "Aún no has subido nada"
    _upload(conn, "a")
    set_setting(conn, "qbit.url", "")
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_SEEDING)["summary"] == "qBittorrent no está configurado"
    assert qbit["reads"] == 0
    set_setting(conn, "qbit.url", "http://qbit.lan:8080")
    qbit["torrents"] = {"a": "uploading"}
    assert scheduler.run_scheduled_task(conn, scheduler.TASK_SEEDING)["status"] == "completed"


def test_bell_with_chosen_events_gets_it_once(conn):
    set_setting(conn, "notify.ui.events", "upload_completed")
    seeding_watch.bell_takes_the_note_once(conn)
    assert "seeding_broken" in get_setting_raw(conn, "notify.ui.events")
    set_setting(conn, "notify.ui.events", "upload_completed")
    seeding_watch.bell_takes_the_note_once(conn)
    assert "seeding_broken" not in get_setting_raw(conn, "notify.ui.events")
