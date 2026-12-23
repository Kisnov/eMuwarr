"""`emuwarr logs` shows the end of the file the web server writes (web/logging_setup.py)."""
from __future__ import annotations

import logging

import pytest

from emuwarez_uploadrr import cli
from emuwarez_uploadrr.web import logging_setup


@pytest.fixture
def log_dir(tmp_path, monkeypatch):
    """The logs folder of an installation with its data in CONFIG_DIR, as in Docker: nothing else tells either side."""
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    return tmp_path / "logs"


def _logs(monkeypatch, *args: str) -> int:
    monkeypatch.setattr("sys.argv", ["emuwarr", "logs", *args])
    return cli.main()


def test_logs_shows_what_the_server_wrote(log_dir, monkeypatch, capsys):
    root = logging.getLogger()
    monkeypatch.setattr(logging_setup, "_configured", False)
    monkeypatch.setattr(root, "handlers", [])
    logging_setup.setup_app_logging()
    logging.getLogger("emuwarez.prueba").info("sincronización terminada")
    for handler in root.handlers:
        handler.close()
    assert (log_dir / "app.log").is_file()
    capsys.readouterr()  # the server's own stdout copy
    assert _logs(monkeypatch) == 0
    assert "INFO emuwarez.prueba: sincronización terminada" in capsys.readouterr().out


def test_tail_goes_on_into_the_file_just_rotated(log_dir, monkeypatch, capsys):
    log_dir.mkdir()
    (log_dir / "app.log.1").write_text("uno\ndos\ntres\n", encoding="utf-8")
    (log_dir / "app.log").write_text("cuatro\ncinco\n", encoding="utf-8")
    for count, expected in (("1", ["cinco"]), ("3", ["tres", "cuatro", "cinco"]), ("0", []),
                            ("80", ["uno", "dos", "tres", "cuatro", "cinco"])):
        assert _logs(monkeypatch, "--tail", count) == 0
        assert capsys.readouterr().out.splitlines() == expected


def test_without_a_log_yet_it_says_so(log_dir, monkeypatch, capsys):
    assert _logs(monkeypatch) == 1
    assert "No existe todavía" in capsys.readouterr().out
