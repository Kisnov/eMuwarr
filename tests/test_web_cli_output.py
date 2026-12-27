"""Console output for the web commands, using only synthetic inputs."""
import pytest

from emuwarr import cli, database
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
    assert capsys.readouterr().out == "✗ La contraseña no cumple los requisitos.\n"


def test_known_rule_shows_specific_guidance(monkeypatch, capsys):
    monkeypatch.setenv("EMUWAREZ_ADMIN_PASSWORD", "sample")
    assert _web(monkeypatch, "create-admin", "--username", "example") == 1
    assert capsys.readouterr().out == "✗ La contraseña debe tener al menos 12 caracteres\n"


@pytest.mark.parametrize("command", ["create-admin", "reset-password"])
@pytest.mark.parametrize("failure, guidance", [
    (OSError, "No se pudo guardar la cuenta. Comprueba el usuario y el acceso a la base de datos."),
    (database.BaseMasNuevaError, "La base de datos es más reciente. Actualiza eMuwarr antes de continuar."),
    (database.MigrationBackupError, "No se pudo crear la copia previa a la migración. "
     "Revisa el espacio libre y los permisos de escritura."),
])
def test_account_command_keeps_database_errors_private(monkeypatch, capsys, command, failure, guidance):
    def unavailable(_path):
        raise failure("internal detail")

    monkeypatch.setenv("EMUWAREZ_ADMIN_PASSWORD", "sample")
    monkeypatch.setattr(security, "validate_password_strength", lambda _: None)
    monkeypatch.setattr("emuwarr.comandos.web.connect", unavailable)
    assert _web(monkeypatch, command, "--username", "example") == 1
    output = capsys.readouterr()
    assert output.out == f"✗ {guidance}\n"
    assert "internal detail" not in output.out + output.err


def test_doctor_only_prints_known_fields(monkeypatch, capsys):
    checks = [
        {"name": "arr_health_config", "status": "ok", "message": "private",
         "details": {"radarr_enabled": 1, "radarr_total": 2, "sonarr_enabled": 0, "sonarr_total": 0,
                     "last_sync": "private"}},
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
    assert output.out == (
        "\nDiagnóstico del sistema\n\nRadarr y Sonarr: ✓ Correcto\n"
        "    Radarr: 1/2 habilitadas\n    Sonarr: 0/0 habilitadas\nClaves de TMDb y trackers: ⚠ Aviso\n"
        "    TMDb: configurado\n    Tracker: no configurado\n"
        "    Comprueba las claves de TMDb y de al menos un tracker.\n"
        "ffmpeg: ✓ Correcto\n    Versión: 7.1\nmkbrr: ✗ Error\n"
        "    Comprueba que la herramienta esté instalada y responda en el contenedor.\n"
        "Otra comprobación: ? Sin verificar\n\nConsulta los detalles en Configuración → Diagnóstico.\n"
        "\nAdvertencias: 1\n\nErrores: 1\n\n✗ Hay errores que resolver\n"
    )


def test_doctor_warning_alone_keeps_success_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(runtime_diagnostics, "get_runtime_diagnostics", lambda: {
        "checks": [{"name": "arr_health_config", "status": "warning", "message": "private",
                    "details": {"radarr_enabled": "private", "radarr_total": 1}}],
        "warnings": ["private"], "errors": [], "ok": True,
    })
    assert _web(monkeypatch, "doctor") == 0
    output = capsys.readouterr().out
    assert output == (
        "\nDiagnóstico del sistema\n\nRadarr y Sonarr: ⚠ Aviso\n"
        "    Radarr: recuento no disponible\n    Sonarr: recuento no disponible\n"
        "    Revisa las instancias activas de Radarr y Sonarr.\n"
        "\nConsulta los detalles en Configuración → Diagnóstico.\n\nAdvertencias: 1\n\n✓ Sistema listo\n"
    )
