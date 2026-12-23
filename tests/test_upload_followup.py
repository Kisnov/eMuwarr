"""What becomes of an upload on its tracker: approved, never listed, or gone (services/upload_followup.py)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_json_state, init_db
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import emu_torrent_stats, my_torrents, notification_center, upload_followup
from emuwarez_uploadrr.services.settings import get_setting_raw, set_setting

START = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn(isolated_db):
    c = connect(db_path())
    init_db(c)
    set_setting(c, "emu.api_key", "clave")
    set_setting(c, "emu.username", "Kisnov")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def tracker(monkeypatch):
    """What eMuwarez lists, which pages answer (and how the others fail), and what was asked."""
    state = {"listed": [], "pages": set(), "status": 404, "asked": []}

    def read(api_key, base_url=None, **kwargs):
        return [{"id": str(i), "attributes": {"name": f"Torrent {i}", "seeders": 1}} for i in state["listed"]]

    def page(api_key, torrent_id, base_url=None, **kwargs):
        state["asked"].append(torrent_id)
        if torrent_id not in state["pages"]:
            raise IntegrationError("no", status=state["status"])
        return {"name": f"Torrent {torrent_id}"}

    monkeypatch.setattr(my_torrents, "emu_fetch_all_torrents", read)
    monkeypatch.setattr(upload_followup, "emu_get_torrent", page)
    return state


@pytest.fixture
def chats(monkeypatch):
    sent = []
    monkeypatch.setattr(notification_center, "_dispatch", lambda _c, event, message, **_k: sent.append((event, message)))
    return sent


def _upload(conn, torrent_id, *, finished=START - timedelta(hours=1), command="upload.py X", tracker="emu"):
    cur = conn.execute(
        "INSERT INTO upload_jobs (title, path, status, tracker, result_torrent_id, result_tracker, finished_at, "
        "safe_command_json) VALUES (?, '/x', 'completed', ?, ?, ?, ?, ?)",
        (f"Peli {torrent_id}", tracker, str(torrent_id), f"https://emu-warez.com/torrents/{torrent_id}",
         finished.isoformat(), json.dumps({"args_preview": command})))
    conn.commit()
    return cur.lastrowid


def _read(conn, tracker, listed, after_hours):
    tracker["listed"] = listed
    assert my_torrents.sync(conn, START + timedelta(hours=after_hours))[0] == "completed"


def _notes(conn):
    return [(n["event_type"], n["title"], n["content_title"]) for n in reversed(notification_center.list_notifications(conn))]


def _status(conn, job_id):
    job = dict(conn.execute("SELECT * FROM upload_jobs WHERE id = ?", (job_id,)).fetchone())
    return upload_followup.status(job, my_torrents.reading_for_moderation(conn), upload_followup.marks(conn))


def test_pending_then_approved_warns_once(conn, tracker, chats):
    job = _upload(conn, 7)
    _read(conn, tracker, [], 0)
    assert _status(conn, job) == "pendiente" and _notes(conn) == []
    _read(conn, tracker, [7], 6)
    _read(conn, tracker, [7], 12)
    assert _status(conn, job) is None
    assert _notes(conn) == [("upload_approved", "Subida aprobada en eMuwarez", "Peli 7")]
    assert [event for event, _ in chats] == ["upload_approved"] and tracker["asked"] == []


def test_several_approved_at_once_are_one_notice_in_the_plural(conn, tracker, chats):
    for i in (7, 8):
        _upload(conn, i)
    _read(conn, tracker, [], 0)
    _read(conn, tracker, [7, 8], 6)
    [notice] = notification_center.list_notifications(conn)
    assert notice["title"] == "2 subidas aprobadas en eMuwarez"
    assert notice["body"] == "Peli 7, Peli 8. Ya salen en tus subidas del tracker."


def test_listed_from_its_first_reading_is_not_news(conn, tracker, chats):
    _read(conn, tracker, [], 0)
    _upload(conn, 7, finished=START + timedelta(hours=1))
    _read(conn, tracker, [7], 6)
    assert _notes(conn) == []


def test_gone_needs_two_readings_and_its_page_missing(conn, tracker, chats):
    job = _upload(conn, 7)
    _read(conn, tracker, [7, 8], 0)
    _read(conn, tracker, [8], 6)
    assert _notes(conn) == [] and tracker["asked"] == [] and _status(conn, job) is None
    _read(conn, tracker, [8], 12)
    assert _notes(conn) == [("upload_missing", "Una subida ya no aparece en eMuwarez", "Peli 7")]
    assert _status(conn, job) == "desaparecida"
    _read(conn, tracker, [8], 18)
    assert len(_notes(conn)) == 1 and tracker["asked"] == [7]


def test_back_after_one_absence_says_nothing(conn, tracker, chats):
    _upload(conn, 7)
    for hours, listed in ((0, [7]), (6, []), (12, [7]), (18, [])):
        _read(conn, tracker, listed, hours)
    assert _notes(conn) == [] and tracker["asked"] == []


def test_missing_from_the_list_with_its_page_alive_is_not_gone(conn, tracker, chats):
    """Made anonymous on the tracker: it leaves your list and still exists."""
    job = _upload(conn, 7)
    tracker["pages"] = {7}
    for hours, listed in ((0, [7]), (6, []), (12, []), (18, [])):
        _read(conn, tracker, listed, hours)
    assert _notes(conn) == [] and _status(conn, job) is None and tracker["asked"] == [7]


def test_a_failing_page_does_not_hold_back_the_others(conn, tracker, chats, monkeypatch):
    for torrent_id in (7, 8):
        _upload(conn, torrent_id)
    _read(conn, tracker, [7, 8], 0)
    _read(conn, tracker, [], 6)

    def page(api_key, torrent_id, base_url=None, **kwargs):
        raise IntegrationError("no", status=500 if torrent_id == 7 else 404)

    monkeypatch.setattr(upload_followup, "emu_get_torrent", page)
    _read(conn, tracker, [], 12)
    assert _notes(conn) == [("upload_missing", "Una subida ya no aparece en eMuwarez", "Peli 8")]


def test_a_rejected_key_leaves_the_rest_for_the_next_reading(conn, tracker, chats):
    for torrent_id in (7, 8):
        _upload(conn, torrent_id)
    _read(conn, tracker, [7, 8], 0)
    _read(conn, tracker, [], 6)
    tracker["status"] = 429
    _read(conn, tracker, [], 12)
    assert _notes(conn) == [] and tracker["asked"] == [7]       # the second one would fail the same
    tracker["status"] = 404
    _read(conn, tracker, [], 18)
    assert _notes(conn) == [("upload_missing", "2 subidas ya no aparecen en eMuwarez", None)]


def test_one_that_failed_still_goes_before_the_old_ones(conn, tracker, chats):
    old = list(range(100, 112))
    for torrent_id in old:
        _upload(conn, torrent_id, finished=START - timedelta(days=30))
    _upload(conn, 7)
    _read(conn, tracker, [7], 0)
    _read(conn, tracker, [], 6)
    tracker["status"] = 500
    _read(conn, tracker, [], 12)
    tracker["status"] = 404
    tracker["asked"].clear()
    _read(conn, tracker, [], 18)
    assert tracker["asked"][0] == 7


@pytest.mark.parametrize("status", [None, 403])
def test_no_answer_at_all_stops_and_that_one_goes_last_next_time(conn, tracker, chats, status):
    for torrent_id in (7, 8):
        _upload(conn, torrent_id)
    _read(conn, tracker, [7, 8], 0)
    _read(conn, tracker, [], 6)
    tracker["status"] = status
    _read(conn, tracker, [], 12)
    assert tracker["asked"] == [7]
    tracker["asked"].clear()
    _read(conn, tracker, [], 18)
    assert tracker["asked"] == [8]


def test_confirmations_wait_their_turn_in_the_budget(conn, tracker, chats, monkeypatch):
    _upload(conn, 7)
    _read(conn, tracker, [7], 0)
    _read(conn, tracker, [], 6)
    asked = []

    def page(api_key, torrent_id, base_url=None, **kwargs):
        asked.append(kwargs["interactiva"])
        return {}
    monkeypatch.setattr(upload_followup, "emu_get_torrent", page)
    _read(conn, tracker, [], 12)
    assert asked == [False]


def test_confirmations_are_capped_per_reading(conn, tracker, chats):
    ids = list(range(1, upload_followup.MAX_CONFIRMATIONS + 3))
    for torrent_id in ids:
        _upload(conn, torrent_id)
    # 99 stays listed: an answer without any upload would not be stored.
    _read(conn, tracker, [*ids, 99], 0)
    _read(conn, tracker, [99], 6)
    _read(conn, tracker, [99], 12)
    assert len(tracker["asked"]) == upload_followup.MAX_CONFIRMATIONS
    _read(conn, tracker, [99], 18)
    assert sorted(tracker["asked"]) == ids


def test_pages_that_always_fail_do_not_take_every_confirmation(conn, tracker, chats):
    """With more failing pages than the cap, each reading asks for the ones that have waited the longest."""
    ids = list(range(500, 512))
    for i in ids:
        _upload(conn, i)
    _read(conn, tracker, ids, 0)
    _read(conn, tracker, [1], 6)
    tracker["status"] = 500
    turns = []
    for n in range(3):
        tracker["asked"].clear()
        _read(conn, tracker, [1], 12 + 6 * n)
        turns.append(list(tracker["asked"]))
    assert turns == [ids[:5], ids[5:10], [510, 511, 500, 501, 502]]


def test_never_listed_after_some_days_warns_once_and_approval_still_counts(conn, tracker, chats):
    _read(conn, tracker, [], 0)
    job = _upload(conn, 7, finished=START + timedelta(hours=1))
    _read(conn, tracker, [], 48)
    assert _status(conn, job) == "pendiente" and tracker["asked"] == []
    for hours in (80, 86):
        _read(conn, tracker, [], hours)
    assert _notes(conn) == [("upload_missing", "Una subida sigue sin aparecer en eMuwarez", "Peli 7")]
    assert _status(conn, job) == "sin_aparecer"
    _read(conn, tracker, [7], 92)
    assert _notes(conn)[1][0] == "upload_approved" and _status(conn, job) is None


def test_first_reading_marks_old_missing_uploads_without_a_notice(conn, tracker, chats):
    old, hidden = (_upload(conn, i, finished=START - timedelta(days=60)) for i in (7, 8))
    tracker["pages"] = {8}                     # made anonymous on the tracker long ago
    for hours in (0, 6, 12):
        _read(conn, tracker, [], hours)
    assert _notes(conn) == [] and chats == [] and tracker["asked"] == [7, 8]
    assert (_status(conn, old), _status(conn, hidden)) == ("sin_aparecer", None)


def test_an_old_upload_missed_by_the_first_reading_is_not_approved_later(conn, tracker, chats):
    _upload(conn, 7, finished=START - timedelta(days=60))
    tracker["status"] = 429                    # not confirmed yet
    _read(conn, tracker, [], 0)
    _read(conn, tracker, [7], 6)
    assert _notes(conn) == []


def test_missing_from_a_short_reading_is_not_approved_later(conn, tracker, chats, monkeypatch):
    listed = list(range(20, 39))
    _read(conn, tracker, listed, 0)
    _upload(conn, 7, finished=START + timedelta(hours=1))

    def short(api_key, base_url=None, **kwargs):
        kwargs["progress"](1, 1, 19, 20)
        return [{"id": str(i), "attributes": {"name": f"Torrent {i}"}} for i in listed]

    with monkeypatch.context() as m:
        m.setattr(my_torrents, "emu_fetch_all_torrents", short)
        assert my_torrents.sync(conn, START + timedelta(hours=6))[0] == "completed"
    _read(conn, tracker, [*listed, 7], 12)
    assert _notes(conn) == []


def test_approved_between_the_list_and_its_page_is_still_news(conn, tracker, chats):
    _read(conn, tracker, [], 0)
    _upload(conn, 7, finished=START + timedelta(hours=1))
    tracker["pages"] = {7}
    _read(conn, tracker, [], 80)
    assert _notes(conn) == []
    _read(conn, tracker, [7], 86)
    assert [n[0] for n in _notes(conn)] == ["upload_approved"]


def test_anonymous_uploads_are_left_out(conn, tracker, chats):
    job = _upload(conn, 7, command="upload.py X -a")
    for hours, listed in ((0, [7]), (6, []), (12, [])):
        _read(conn, tracker, listed, hours)
    assert _notes(conn) == [] and tracker["asked"] == [] and _status(conn, job) is None


def test_another_user_starts_over(conn, tracker, chats):
    _upload(conn, 7)
    _read(conn, tracker, [7], 0)
    set_setting(conn, "emu.username", "Otro")
    conn.commit()
    for hours in (6, 12):
        _read(conn, tracker, [], hours)
    assert _notes(conn) == [] and tracker["asked"] == []
    assert get_json_state(conn, "emu.seguimiento")["usuario"] == "Otro"


def test_a_failure_in_the_follow_up_keeps_the_reading(conn, tracker, chats, monkeypatch):
    _upload(conn, 7)
    _read(conn, tracker, [7, 8], 0)
    _read(conn, tracker, [8], 6)
    monkeypatch.setattr(upload_followup, "emu_get_torrent", lambda *a, **k: 1 / 0)
    _read(conn, tracker, [8], 12)
    assert my_torrents.summary(conn)["totales"]["subidas"] == 1


def test_only_its_own_tracker(conn, tracker, chats):
    _upload(conn, 7, tracker="nobs")
    for hours, listed in ((0, [7]), (6, []), (12, [])):
        _read(conn, tracker, listed, hours)
    assert _notes(conn) == [] and tracker["asked"] == []


def test_api_gives_the_state_and_the_stats_agree(client, auth_headers, conn, tracker, chats, monkeypatch):
    job = _upload(conn, 7)
    for hours, listed in ((0, [7]), (6, []), (12, [])):
        _read(conn, tracker, listed, hours)
    row = client.get(f"/api/uploads/{job}", headers=auth_headers).json()
    assert row["estado_en_tracker"] == "desaparecida" and row["pendiente_moderacion"] is False
    listed_row = client.get("/api/uploads", headers=auth_headers).json()[0]
    assert listed_row["estado_en_tracker"] == "desaparecida"

    def missing(*_a, **_k):
        raise IntegrationError("no", status=404)

    monkeypatch.setattr(emu_torrent_stats, "emu_get_torrent", missing)
    emu_torrent_stats.olvidar_cache()
    stats = emu_torrent_stats.estadisticas_de_la_subida(conn, job)
    assert not stats.get("pendiente_moderacion") and "ya no enseña este torrent" in stats["mensaje"]


def test_stats_of_one_listed_in_the_last_reading_are_not_pending(conn, tracker, chats, monkeypatch):
    job = _upload(conn, 7)
    _read(conn, tracker, [7], 0)
    monkeypatch.setattr(emu_torrent_stats, "emu_get_torrent", upload_followup.emu_get_torrent)
    for hours, listed in ((6, [7]), (12, [])):
        _read(conn, tracker, listed, hours)
        emu_torrent_stats.olvidar_cache()
        stats = emu_torrent_stats.estadisticas_de_la_subida(conn, job)
        assert not stats.get("pendiente_moderacion") and "ya no enseña este torrent" in stats["mensaje"]


def test_bell_with_chosen_events_gets_the_new_ones_once(conn):
    set_setting(conn, "notify.ui.events", "version_available")
    conn.commit()
    upload_followup.bell_takes_the_notes_once(conn)
    assert get_setting_raw(conn, "notify.ui.events") == "version_available,upload_approved,upload_missing"
    set_setting(conn, "notify.ui.events", "version_available")
    conn.commit()
    upload_followup.bell_takes_the_notes_once(conn)
    assert get_setting_raw(conn, "notify.ui.events") == "version_available"
