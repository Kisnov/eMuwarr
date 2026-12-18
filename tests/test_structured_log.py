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


def test_an_exception_whose_text_fails_keeps_its_type_and_is_raised_again(caplog):
    class Rota(Exception):
        def __str__(self):
            raise RuntimeError("boom")

    caplog.set_level(logging.INFO, logger=LOGGER.name)
    with pytest.raises(Rota):
        with operation(LOGGER, "sync"):
            raise Rota()
    assert _fields(caplog.records[-1].getMessage())["error"] == "Rota"


def test_an_explicit_fail_overrides_an_error_field(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    with operation(LOGGER, "sync", error="del principio") as op:
        op["fail"] = "sin clave"
    assert _fields(caplog.records[-1].getMessage())["error"] == "sin clave"


def test_a_busy_task_logs_its_retries_at_debug(db_conn, caplog):
    from emuwarez_uploadrr.services import scheduler

    caplog.set_level(logging.INFO, logger="emuwarez.scheduler")
    tarea = scheduler.TASK_EMU_SYNC
    with patch.dict(scheduler._EXECUTORS, {tarea: lambda conn: ("busy", "subida en marcha")}):
        assert scheduler.run_scheduled_task(db_conn, tarea)["status"] == "skipped"
        primera = _task_lines(caplog)
        scheduler.run_scheduled_task(db_conn, tarea)
    assert primera == [f"[task] [start] task={tarea} manual=false - Tarea programada"]
    assert _task_lines(caplog) == primera  # the end and every retry at DEBUG
    with patch.dict(scheduler._EXECUTORS, {tarea: lambda conn: ("completed", "ok")}):
        scheduler.run_scheduled_task(db_conn, tarea)
    assert _task_lines(caplog)[-1].startswith(f"[task] [end] task={tarea} manual=false status=completed")
    assert tarea not in scheduler._BUSY_LAST_TIME


def test_a_task_whose_result_cant_be_saved_logs_fail_not_end(db_conn, caplog, monkeypatch):
    from emuwarez_uploadrr.services import scheduler

    caplog.set_level(logging.INFO, logger="emuwarez.scheduler")
    tarea = scheduler.TASK_LIBRARY_SYNC
    monkeypatch.setattr(scheduler, "_proxima_ejecucion", lambda *a: (_ for _ in ()).throw(RuntimeError("roto")))
    with patch.dict(scheduler._EXECUTORS, {tarea: lambda conn: ("completed", "ok")}):
        with pytest.raises(RuntimeError):
            scheduler.run_scheduled_task(db_conn, tarea)
    lineas = _task_lines(caplog)
    assert lineas[-1].startswith(f"[task] [fail] task={tarea} manual=false status=completed durationMs=")
    assert not any("[end]" in linea for linea in lineas)


@pytest.fixture
def job(db_conn):
    cur = db_conn.execute(
        """INSERT INTO upload_jobs (library_item_id, title, path, status, stage, created_at, updated_at)
           VALUES (NULL, 'Prueba', '/x.mkv', 'queued', 'queued', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
    db_conn.commit()
    return cur.lastrowid


def _upload_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "emuwarez.upload"]


def test_preparation_end_line_says_how_it_ended(db_conn, job, caplog):
    import time

    from emuwarez_uploadrr.services.upload_queue import _log_fin_de_preparacion

    caplog.set_level(logging.INFO, logger="emuwarez.upload")
    _log_fin_de_preparacion(db_conn, job, True, "iniciar", time.monotonic())
    assert _upload_lines(caplog)[-1].startswith(f"[upload_prep] [end] job={job} resultado=lanzada durationMs=")
    db_conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (job,))
    _log_fin_de_preparacion(db_conn, job, False, "nomenclatura", time.monotonic())
    assert _upload_lines(caplog)[-1].startswith(
        f"[upload_prep] [end] job={job} paso=nomenclatura resultado=cancelled durationMs=")
    db_conn.execute("UPDATE upload_jobs SET status = 'failed', error_message = ? WHERE id = ?",
                    (f"falta el fichero (apikey={SECRET})", job))
    _log_fin_de_preparacion(db_conn, job, False, "remux", time.monotonic())
    fail = _upload_lines(caplog)[-1]
    assert fail.startswith(f"[upload_prep] [fail] job={job} paso=remux durationMs=")
    assert "falta el fichero" in fail and SECRET not in fail


def test_preparation_end_line_never_raises(caplog):
    import time

    from emuwarez_uploadrr.services.upload_queue import _log_fin_de_preparacion

    class Cerrada:
        def execute(self, *a):
            raise RuntimeError("cerrada")

    _log_fin_de_preparacion(Cerrada(), 1, False, None, time.monotonic())


def test_upload_status_for_the_log_never_raises(job, monkeypatch):
    from emuwarez_uploadrr.services.upload_execution import ejecucion

    assert ejecucion._estado_para_el_log(job) == "queued"
    monkeypatch.setattr(ejecucion, "get_upload_job", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert ejecucion._estado_para_el_log(job) == "?"


def _run_upload(tmp_path, jid, *, returncode, stdout):
    from unittest.mock import MagicMock

    from emuwarez_uploadrr.services.upload_execution import _run_uploadrr_subprocess

    proc = MagicMock()
    proc.pid = 4242
    proc.returncode = returncode
    proc.wait.return_value = returncode
    proc.stdout = iter(stdout.splitlines(keepends=True))
    proc.stderr = iter([])
    with patch("subprocess.Popen", return_value=proc):
        _run_uploadrr_subprocess(jid, {"executable": "/usr/bin/python3", "args": ["/fake/upload.py", "x"],
                                       "cwd": str(tmp_path), "command_preview": "python3 upload.py x"}, [])


def test_an_upload_gets_one_closing_line_even_if_a_later_step_fails(db_conn, job, tmp_path, caplog):
    from emuwarez_uploadrr.services.upload_execution import ejecucion

    db_conn.execute("UPDATE upload_jobs SET status = 'ready', stage = 'ready' WHERE id = ?", (job,))
    db_conn.commit()
    caplog.set_level(logging.INFO, logger="emuwarez.upload")
    with patch.object(ejecucion, "_notify_upload_completed", side_effect=RuntimeError("aviso roto")):
        _run_upload(tmp_path, job, returncode=0, stdout="Torrent URL: https://emu-warez.com/torrents/7\n")
    cierres = [linea for linea in _upload_lines(caplog) if linea.startswith("[upload] [") and "[start]" not in linea]
    assert len(cierres) == 1 and cierres[0].startswith(f"[upload] [end] job={job}")


def test_a_failed_upload_logs_fail_even_if_the_db_write_fails(db_conn, job, tmp_path, caplog):
    from emuwarez_uploadrr.services.upload_execution import ejecucion

    db_conn.execute("UPDATE upload_jobs SET status = 'ready', stage = 'ready' WHERE id = ?", (job,))
    db_conn.commit()
    caplog.set_level(logging.INFO, logger="emuwarez.upload")
    with patch("subprocess.Popen", side_effect=FileNotFoundError("python3")), \
            patch.object(ejecucion, "_finalize_job_status", side_effect=RuntimeError("database is locked")):
        from emuwarez_uploadrr.services.upload_execution import _run_uploadrr_subprocess
        with pytest.raises(RuntimeError):
            _run_uploadrr_subprocess(job, {"executable": "/nope", "args": [], "cwd": str(tmp_path),
                                           "command_preview": "x"}, [])
    cierres = [linea for linea in _upload_lines(caplog) if linea.startswith("[upload] [")]
    assert len(cierres) == 1 and cierres[0].startswith(f"[upload] [fail] job={job}")


def test_a_cancelled_upload_still_closes_its_line(db_conn, job, tmp_path, caplog):
    db_conn.execute("UPDATE upload_jobs SET status = 'cancelled', stage = 'cancelled' WHERE id = ?", (job,))
    db_conn.commit()
    caplog.set_level(logging.INFO, logger="emuwarez.upload")
    from emuwarez_uploadrr.services.upload_execution.ejecucion import _run_uploadrr_subprocess_body

    _run_uploadrr_subprocess_body(job, {"executable": "/usr/bin/python3", "args": [], "cwd": str(tmp_path),
                                        "command_preview": "x"}, [])
    assert _upload_lines(caplog)[-1].startswith(f"[upload] [end] job={job} resultado=cancelled durationMs=")


def test_a_failed_account_task_doesnt_log_the_other_trackers_stats(db_conn, caplog):
    from emuwarez_uploadrr.services import scheduler

    caplog.set_level(logging.INFO, logger="emuwarez.scheduler")
    tarea = scheduler.TASK_EMU_CUENTA
    resumen = "eMuwarez: Ratio 3.2 · bonus 12000 · N.O.B.S: clave rechazada"
    with patch.dict(scheduler._EXECUTORS, {tarea: lambda conn: ("failed", resumen)}):
        scheduler.run_scheduled_task(db_conn, tarea)
    fail = _task_lines(caplog)[-1]
    assert fail.startswith(f"[task] [fail] task={tarea}") and "Ratio" not in fail


def test_a_resend_logs_end_only_once_its_state_is_saved(job, monkeypatch, caplog):
    from emuwarez_uploadrr.services.upload_execution import reenvio_qbit

    caplog.set_level(logging.INFO, logger="emuwarez.upload")
    monkeypatch.setattr(reenvio_qbit, "_lanzar", lambda *a, **k: (reenvio_qbit.OK, "hecho"))
    monkeypatch.setattr(reenvio_qbit, "_write_final_state", lambda *a: False)
    reenvio_qbit._reenviar(job, "77", {}, [])
    linea = _upload_lines(caplog)[-1]
    assert linea.startswith(f"[qbit_resend] [fail] job={job} torrent=77 resultado=")
    assert "guardado=false" in linea
    monkeypatch.setattr(reenvio_qbit, "_write_final_state", lambda *a: True)
    reenvio_qbit._reenviar(job, "77", {}, [])
    assert _upload_lines(caplog)[-1].startswith(f"[qbit_resend] [end] job={job} torrent=77")
