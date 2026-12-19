"""Los logs de la app también salen por stdout, que es lo que lee `docker logs`."""
from __future__ import annotations

import logging

from emuwarez_uploadrr.web import logging_setup


def test_los_logs_de_la_app_salen_por_stdout_sin_duplicar_uvicorn(monkeypatch, tmp_path, capsys):
    root = logging.getLogger()
    uvicorn = logging.getLogger("uvicorn")
    monkeypatch.setattr(logging_setup, "_configured", False)
    monkeypatch.setattr(logging_setup, "get_config_dir", lambda: str(tmp_path))
    monkeypatch.setattr(root, "handlers", [h for h in root.handlers if not isinstance(h, logging_setup._StdoutHandler)])
    # Lo que deja el dictConfig de uvicorn antes de importar la app.
    monkeypatch.setattr(uvicorn, "handlers", [logging.StreamHandler()])
    monkeypatch.setattr(uvicorn, "propagate", False)

    logging_setup.setup_app_logging()
    logging.getLogger("emuwarez.prueba").info("sincronización terminada")
    logging.getLogger("uvicorn.error").info("Started server process")

    out, err = capsys.readouterr()
    assert "emuwarez.prueba: sincronización terminada" in out
    assert out.count("Started server process") == 1
    assert "Started server process" not in err


def test_the_logs_page_gets_the_traceback_of_an_exception(monkeypatch):
    """«Exception in ASGI application» alone says nothing: the line in Logs carries the traceback, without keys."""
    monkeypatch.setattr(logging_setup, "_ring", type(logging_setup._ring)(maxlen=10))
    handler = logging_setup.RingBufferHandler()
    log = logging.getLogger("uvicorn.error.prueba")
    monkeypatch.setattr(log, "propagate", False)
    log.addHandler(handler)
    try:
        try:
            raise ValueError("https://emu-warez.com/api/user?api_token=secreta failed")
        except ValueError:
            log.error("Exception in ASGI application\n", exc_info=True)
        log.error("sin traceback")
    finally:
        log.removeHandler(handler)
    with_tb, plain = [r["message"] for r in logging_setup._ring]
    assert with_tb.startswith("Exception in ASGI application\nTraceback (most recent call last):")
    assert "ValueError" in with_tb and "secreta" not in with_tb
    assert plain == "sin traceback"


def test_a_traceback_another_handler_formatted_first_is_still_masked(monkeypatch):
    monkeypatch.setattr(logging_setup, "_ring", type(logging_setup._ring)(maxlen=10))
    record = logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1, "Exception in ASGI application", None, None)
    record.exc_text = "Traceback (most recent call last):\nValueError: https://x.org/api/user?api_token=secreta"
    logging_setup.RingBufferHandler().emit(record)
    assert "secreta" not in logging_setup._ring[0]["message"]
