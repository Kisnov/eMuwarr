"""Console output for the web commands, using only synthetic inputs."""
import pytest

from emuwarr import cli
from emuwarr.services import runtime_diagnostics
from emuwarr.web import security


def _web(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["emuwarr", "web", *args])
    return cli.main()


@pytest.mark.parametrize("command", ["create-admin", "reset-password"])
def test_password_hint_is_independent_of_validator_text(monkeypatch, capsys, command):
    monkeypatch.setenv("EMUWAREZ_ADMIN_PASSWORD", "sample")
    monkeypatch.setattr(security, "validate_password_strength", lambda value: f"invalid: {value}")
    assert _web(monkeypatch, command, "--username", "example") == 1
    assert capsys.readouterr().out == "✗ Usa al menos 12 caracteres con minúsculas, mayúsculas, números y símbolos.\n"


@pytest.mark.parametrize("command", ["create-admin", "reset-password"])
def test_account_command_keeps_database_errors_private(monkeypatch, capsys, command):
    def unavailable(_path):
        raise OSError("internal detail")

    monkeypatch.setenv("EMUWAREZ_ADMIN_PASSWORD", "sample")
    monkeypatch.setattr(security, "validate_password_strength", lambda _: None)
    monkeypatch.setattr("emuwarr.comandos.web.connect", unavailable)
    assert _web(monkeypatch, command, "--username", "example") == 1
    output = capsys.readouterr()
    assert "base de datos" in output.out
    assert "internal detail" not in output.out + output.err


def test_doctor_only_prints_known_fields(monkeypatch, capsys):
    checks = [
        {"name": "required_secrets", "status": "warning", "message": "private",
         "details": {"tmdb": "configurado", "tracker": "no configurado", "private": "private"}},
        {"name": "herramienta_ffmpeg", "status": "ok", "message": "private", "details": {"version": "7.1"}},
        {"name": "herramienta_mkbrr", "status": "error", "message": "private", "details": {"version": "1.2 private"}},
        {"name": "private", "status": "private", "message": "private"},
    ]
    monkeypatch.setattr(runtime_diagnostics, "get_runtime_diagnostics", lambda: {
        "checks": checks, "warnings": ["private"], "errors": ["private"], "ok": False,
    })
    assert _web(monkeypatch, "doctor") == 1
    output = capsys.readouterr()
    assert "private" not in output.out + output.err
    assert "TMDb: configurado" in output.out and "Tracker: no configurado" in output.out
    assert "ffmpeg: ✓ Correcto\n    Versión: 7.1" in output.out
    assert "mkbrr: ✗ Error" in output.out and "Otra comprobación: ? Sin verificar" in output.out
    assert "Advertencias: 1" in output.out and "Errores: 1" in output.out


def test_doctor_warning_alone_keeps_success_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(runtime_diagnostics, "get_runtime_diagnostics", lambda: {
        "checks": [{"name": "allowed_roots", "status": "warning", "message": "private"}],
        "warnings": ["private"], "errors": [], "ok": True,
    })
    assert _web(monkeypatch, "doctor") == 0
    output = capsys.readouterr().out
    assert "Rutas permitidas: ⚠ Aviso" in output and "Advertencias: 1" in output
    assert "✓ Sistema listo" in output and "private" not in output
