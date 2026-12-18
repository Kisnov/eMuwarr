"""Structured log lines (`services/structured_log.py`): shape, masking, and the upload and scheduler lines."""
from __future__ import annotations

import logging
import shlex
from unittest.mock import patch

import pytest

from emuwarez_uploadrr.services.structured_log import MAX_VALUE, format_event, log_event, operation

LOGGER = logging.getLogger("emuwarez.test_structured_log")
SECRET = "abcd1234secretvalue"


def _fields(line: str) -> dict[str, str]:
    """The key=value pairs of a line, split back the way a log reader would."""
    head, _, _ = line.partition(" - ")
    return dict(part.split("=", 1) for part in shlex.split(head)[2:])


def test_line_shape():
    line = format_event("upload", "end", "Subida completada", job=12, tracker="EMU", durationMs=1500)
    assert line == "[upload] [end] job=12 tracker=EMU durationMs=1500 - Subida completada"


def test_none_is_left_out_and_bools_are_lowercase():
    assert format_event("task", "start", task="backup", url=None, manual=False) == "[task] [start] task=backup manual=false"


def test_values_with_spaces_or_quotes_split_back_into_the_same_fields():
    line = format_event("upload", "start", "x", titulo='La "peli" = 2024', ruta="C:\\a b", job=1)
    assert _fields(line) == {"titulo": 'La "peli" = 2024', "ruta": "C:\\a b", "job": "1"}


def test_newlines_collapse_and_long_values_are_cut():
    line = format_event("upload", "fail", error="línea 1\nlínea 2\t" + "x" * 500)
    error = _fields(line)["error"]
    assert "\n" not in line and error.startswith("línea 1 línea 2 x")
    assert len(error) == MAX_VALUE and error.endswith("…")


def test_credentials_never_reach_the_line():
    line = format_event(
        "task", "fail", f"falló con apikey={SECRET}",
        url=f"https://user:pw@tracker.example/api/torrents?api_token={SECRET}&page=2",
        error=f"GET https://tmdb.example/3/movie?api_key={SECRET} → 401",
        qbit_password=SECRET, api_key=SECRET, key=SECRET, task_key="backup",
    )
    assert SECRET not in line and "pw@" not in line
    campos = _fields(line)
    assert campos["qbit_password"] == campos["api_key"] == campos["key"] == "***"
    assert campos["task_key"] == "backup"  # a field merely ending in `key` is not a credential
    assert "page=2" in campos["url"]


def test_logging_never_raises():
    class Roto:
        def __str__(self):
            raise RuntimeError("boom")

    assert _fields(format_event("x", "start", valor=Roto()))["valor"] == "?"
    log_event(LOGGER, "x", "start", valor=Roto())


def test_event_and_key_names_are_kept_to_safe_characters():
    assert format_event("upload prep]", "start", **{"a b": 1}) == "[upload_prep_] [start] a_b=1"


def test_operation_logs_start_and_end_with_duration(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    with operation(LOGGER, "sync", "Sincronización", tracker="EMU") as op:
        op["items"] = 3
    start, end = (r.getMessage() for r in caplog.records)
    assert start == "[sync] [start] tracker=EMU - Sincronización"
    assert end.startswith("[sync] [end] tracker=EMU items=3 durationMs=")
    assert caplog.records[1].levelno == logging.INFO


def test_operation_logs_fail_and_raises_again(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    with pytest.raises(ValueError):
        with operation(LOGGER, "sync", tracker="EMU"):
            raise ValueError(f"token={SECRET}")
    fail = caplog.records[-1]
    assert fail.levelno == logging.WARNING
    assert fail.getMessage().startswith("[sync] [fail] tracker=EMU durationMs=")
    assert "ValueError: token=***" in fail.getMessage() and SECRET not in caplog.text


def test_operation_can_end_as_fail_without_an_exception(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    with operation(LOGGER, "sync") as op:
        op["fail"] = "sin clave"
    assert caplog.records[-1].getMessage().startswith("[sync] [fail] durationMs=")
    assert _fields(caplog.records[-1].getMessage())["error"] == "sin clave"


# --- Where it is used -----------------------------------------------------------------------------------------------

@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, db_path, init_db

    conn = connect(db_path())
    init_db(conn)
    yield conn
    conn.close()


def _task_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "emuwarez.scheduler"]


def test_a_scheduled_task_logs_start_and_end(db_conn, caplog):
    from emuwarez_uploadrr.services import scheduler

    caplog.set_level(logging.INFO, logger="emuwarez.scheduler")
    tarea = scheduler.TASK_LIBRARY_SYNC
    with patch.dict(scheduler._EXECUTORS, {tarea: lambda conn: ("completed", "3 elementos")}):
        scheduler.run_scheduled_task(db_conn, tarea, manual=True)
    start, end = _task_lines(caplog)
    assert start == f"[task] [start] task={tarea} manual=true - Tarea programada"
    assert end.startswith(f"[task] [end] task={tarea} manual=true status=completed durationMs=")


def test_a_failed_scheduled_task_logs_fail_with_its_masked_error(db_conn, caplog):
    from emuwarez_uploadrr.services.scheduler import TASK_LIBRARY_SYNC, run_scheduled_task

    caplog.set_level(logging.INFO, logger="emuwarez.scheduler")
    with patch("emuwarez_uploadrr.services.library.sync_all",
               side_effect=RuntimeError(f"GET http://radarr/api?apikey={SECRET}")):
        assert run_scheduled_task(db_conn, TASK_LIBRARY_SYNC)["status"] == "failed"
    fail = _task_lines(caplog)[-1]
    assert fail.startswith(f"[task] [fail] task={TASK_LIBRARY_SYNC} manual=false durationMs=")
    assert SECRET not in caplog.text


def test_frequent_tasks_log_at_debug_unless_they_fail(db_conn, caplog):
    from emuwarez_uploadrr.services import scheduler

    caplog.set_level(logging.INFO, logger="emuwarez.scheduler")
    with patch.dict(scheduler._EXECUTORS, {scheduler.TASK_INSTANCE_WATCH: lambda conn: ("completed", "ok")}):
        scheduler.run_scheduled_task(db_conn, scheduler.TASK_INSTANCE_WATCH)
    assert _task_lines(caplog) == []
    with patch.dict(scheduler._EXECUTORS, {scheduler.TASK_INSTANCE_WATCH: lambda conn: ("failed", "caída")}):
        scheduler.run_scheduled_task(db_conn, scheduler.TASK_INSTANCE_WATCH)
    assert _task_lines(caplog)[-1].startswith(f"[task] [fail] task={scheduler.TASK_INSTANCE_WATCH}")


def test_single_quotes_are_quoted_too():
    line = format_event("upload", "start", titulo="Don't Look Up", error="can't connect")
    assert _fields(line) == {"titulo": "Don't Look Up", "error": "can't connect"}


def test_operation_fields_set_again_override_instead_of_raising(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    with operation(LOGGER, "sync", tracker="EMU") as op:
        op["tracker"] = "NOBS"
        op["error"] = "previo"
    assert _fields(caplog.records[-1].getMessage())["tracker"] == "NOBS"
    with pytest.raises(KeyError):
        with operation(LOGGER, "sync", tracker="EMU") as op:
            op["error"] = "previo"
            op["durationMs"] = 1
            raise KeyError("x")
    assert caplog.records[-1].getMessage().startswith("[sync] [fail] tracker=EMU error=\"KeyError: 'x'\"")
