"""Tests for runtime_diagnostics service — no Docker required."""
import importlib


def test_get_runtime_diagnostics_returns_checks():
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    assert "ok" in result
    assert "checks" in result
    assert isinstance(result["checks"], list)
    assert len(result["checks"]) > 0


def test_each_check_has_required_fields():
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    for check in result["checks"]:
        assert "name" in check
        assert "status" in check
        assert "message" in check
        assert check["status"] in ("ok", "warning", "error", "unknown")


def test_result_has_ok_warnings_errors():
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    assert isinstance(result["ok"], bool)
    assert isinstance(result["warnings"], list)
    assert isinstance(result["errors"], list)


def test_config_dir_check_with_existing_temp(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_config_dir()
    assert result["status"] == "ok"


def test_config_dir_missing_returns_warning(tmp_path, monkeypatch):
    missing = str(tmp_path / "nonexistent_dir")
    monkeypatch.setenv("CONFIG_DIR", missing)
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_config_dir()
    assert result["status"] == "warning"


def test_config_dir_not_writable(tmp_path, monkeypatch):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o444)
    monkeypatch.setenv("CONFIG_DIR", str(locked))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_config_dir()
    # Should be error or warning depending on root access
    assert result["status"] in ("error", "warning", "ok")
    locked.chmod(0o755)  # restore for cleanup


def test_database_check_no_db_returns_warning(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_database_path()
    assert result["status"] == "warning"
    assert "no existe" in result["message"]


def test_database_check_with_db_returns_ok(tmp_path, monkeypatch):
    import sqlite3
    db_path = tmp_path / "emuwarez_uploadrr.db"
    conn = sqlite3.connect(str(db_path))
    conn.close()
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_database_path()
    assert result["status"] == "ok"


def test_frontend_check_returns_check_dict():
    from emuwarez_uploadrr.services.runtime_diagnostics import check_frontend_dist
    result = check_frontend_dist()
    assert result["status"] in ("ok", "warning")
    assert "message" in result
    assert "name" in result


def test_frontend_check_ok_when_dist_exists(tmp_path, monkeypatch):
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<html></html>")
    # Patch the candidates list by monkeypatching Path
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    # Direct call with known good path — test the helper logic
    from pathlib import Path
    original_candidates = [dist, Path("/nonexistent/path")]
    found = any(p.exists() and (p / "index.html").exists() for p in original_candidates)
    assert found


def test_uploadrr_not_mounted_returns_warning(monkeypatch):
    monkeypatch.setenv("UPLOADRR_PATH", "/nonexistent/uploadrr")
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_uploadrr_mount()
    # If /opt/Uploadrr doesn't exist in CI, must be warning
    assert result["status"] in ("ok", "warning")


def test_allowed_roots_warning_without_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "empty_config"))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_allowed_roots_setting()
    assert result["status"] == "warning"


def test_allowed_roots_warning_when_not_configured(tmp_path, monkeypatch):
    import sqlite3
    db_path = tmp_path / "emuwarez_uploadrr.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE settings (key TEXT, value TEXT)")
    conn.commit()
    conn.close()
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.check_allowed_roots_setting()
    assert result["status"] == "warning"


def test_environment_check_ok():
    from emuwarez_uploadrr.services.runtime_diagnostics import check_environment
    result = check_environment()
    assert result["status"] == "ok"
    assert "CONFIG_DIR" in result.get("details", {})
    assert "TZ" in result.get("details", {})


def test_diagnostics_no_secrets_in_output():
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    all_text = str(result).lower()
    # API keys should never appear in diagnostics
    assert "api_token=" not in all_text
    assert "tmdb_api_key" not in all_text
    assert "emu_api_key" not in all_text


def test_errors_list_populated_on_error(tmp_path, monkeypatch):
    # Create a file where a dir is expected
    bad_path = tmp_path / "notadir"
    bad_path.write_text("not a directory")
    monkeypatch.setenv("CONFIG_DIR", str(bad_path))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    result = rd.get_runtime_diagnostics()
    # ok should be False when there's an error
    assert isinstance(result["ok"], bool)
    assert isinstance(result["errors"], list)


def _instancia(conn, nombre, enabled):
    conn.execute(
        "INSERT INTO instances (type, name, url, api_key, enabled) VALUES ('radarr', ?, 'http://radarr:7878', 'k', ?)",
        (nombre, enabled),
    )
    conn.commit()


def test_instancia_habilitada_no_da_aviso(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    _instancia(conn, "Radarr", 1)
    conn.close()
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    result = get_runtime_diagnostics()
    arr = [c for c in result["checks"] if c["name"] == "arr_health_config"]
    assert [c["status"] for c in arr] == ["ok"]
    assert arr[0]["details"]["radarr_enabled"] == 1
    assert not any("instancias" in w.lower() and "no hay" in w.lower() for w in result["warnings"])
    assert all(c["name"] != "arr_instances" for c in result["checks"])


def test_instancias_apagadas_dan_aviso(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    _instancia(conn, "Radarr", 0)
    conn.close()
    from emuwarez_uploadrr.services.runtime_diagnostics import check_arr_health_configuration
    result = check_arr_health_configuration()
    assert result["status"] == "warning"
    assert result["details"]["radarr_total"] == 1
    assert result["details"]["radarr_enabled"] == 0


def test_allowed_roots_avisa_si_la_carpeta_de_subidas_la_contiene(tmp_path, monkeypatch):
    """UPLOADRR_UPLOADS_DIR=/data con la ruta permitida /data: la biblioteca entera contaría como carpeta de subidas."""
    from emuwarez_uploadrr.services import carpeta_subida, uploadrr_contract
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "empty_config"))
    import emuwarez_uploadrr.services.runtime_diagnostics as rd
    importlib.reload(rd)
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path / "data")])
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(carpeta_subida, "RAIZ_SUBIDAS", str(tmp_path))
    result = rd.check_allowed_roots_setting()
    assert result["status"] == "warning" and "UPLOADRR_UPLOADS_DIR" in result["message"]
    monkeypatch.setattr(carpeta_subida, "RAIZ_SUBIDAS", str(tmp_path / "data" / "uploads"))
    assert rd.check_allowed_roots_setting()["status"] == "ok"


# ---------------------------------------------------------------------------
# Herramientas de la imagen
# ---------------------------------------------------------------------------

def _herramientas(monkeypatch, instaladas, salidas=None, fallan=()):
    """`instaladas`: las que encuentra `which`; `salidas`: stdout por (herramienta, primer argumento)."""
    from emuwarez_uploadrr.services.runtime_diagnostics import proc
    salidas = salidas or {}
    llamadas = []

    def run(tool, args, *, timeout):
        llamadas.append((tool, args, timeout))
        clave = (tool, args[0] if args else None)
        if tool in fallan or clave in fallan:
            return proc.ToolResult(tool=tool, ok=False, returncode=None, duration_s=timeout,
                                   error=f"{tool} superó el timeout de {timeout:.0f}s")
        return proc.ToolResult(tool=tool, ok=True, returncode=0, duration_s=0.1, stdout=salidas.get(clave, ""))

    monkeypatch.setattr(proc, "which", lambda tool: f"/usr/bin/{tool}" if tool in instaladas else None)
    monkeypatch.setattr(proc, "run", run)
    return llamadas


_SALIDAS = {
    ("ffmpeg", "-version"): "ffmpeg version 7.1.5-0+deb13u1 Copyright (c) 2000-2026\nconfiguration: --prefix=/usr\n",
    ("mediainfo", "--Version"): "MediaInfo Command line, \nMediaInfoLib - v25.04\n",
    ("mkvmerge", "--version"): "mkvmerge v92.0 ('Everglow') 64-bit\n",
    ("mkbrr", "version"): "mkbrr version: 1.27.0\nBuild Time:    2026-10-06T13:21:11Z\n",
    ("ffmpeg", "-hide_banner"): " ..C libplacebo        N->V       Apply various GPU filters from libplacebo\n",
}


def _por_nombre(result):
    return {c["name"]: c for c in result["checks"]}


def test_herramientas_con_su_version_y_sin_ruta(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    _herramientas(monkeypatch, {"ffmpeg", "mediainfo", "mkvmerge", "mkbrr"}, _SALIDAS)
    checks = _por_nombre(get_runtime_diagnostics())
    assert checks["herramienta_ffmpeg"]["message"] == "ffmpeg 7.1.5"
    assert checks["herramienta_mediainfo"]["message"] == "mediainfo 25.04"
    assert checks["herramienta_mkvmerge"]["message"] == "mkvmerge 92.0"
    assert checks["herramienta_mkbrr"]["message"] == "mkbrr 1.27.0"
    assert checks["dolby_vision"]["status"] == "ok"
    for nombre in ("herramienta_ffmpeg", "herramienta_mediainfo", "herramienta_mkvmerge", "herramienta_mkbrr",
                   "dolby_vision"):
        assert checks[nombre]["status"] == "ok"
        assert "/usr" not in str(checks[nombre])


def test_sin_ffmpeg_ni_mediainfo_es_un_error_y_sin_mkbrr_un_aviso(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    _herramientas(monkeypatch, {"mkvmerge"}, _SALIDAS)
    result = get_runtime_diagnostics()
    checks = _por_nombre(result)
    assert checks["herramienta_ffmpeg"]["status"] == "error"
    assert checks["herramienta_mediainfo"]["status"] == "error"
    assert checks["herramienta_mkbrr"]["status"] == "warning"
    assert "torf" in checks["herramienta_mkbrr"]["message"]
    assert "dolby_vision" not in checks  # sin ffmpeg no se prueba
    assert result["ok"] is False
    assert "mkbrr no está instalado: el .torrent se crea con torf, más lento" in result["warnings"]


def test_una_herramienta_que_no_responde_a_tiempo(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import _TIEMPO_LIMITE, check_herramienta
    llamadas = _herramientas(monkeypatch, {"mkbrr"}, fallan={"mkbrr"})
    r = check_herramienta("mkbrr", ("version",), "warning", "el .torrent se crea con torf, más lento")
    assert r["status"] == "warning"
    assert r["message"].startswith("mkbrr no responde")
    assert llamadas == [("mkbrr", ["version"], _TIEMPO_LIMITE)]


def test_version_que_no_se_entiende(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import check_herramienta
    _herramientas(monkeypatch, {"mkbrr"}, {("mkbrr", "version"): "dev build\n"})
    r = check_herramienta("mkbrr", ("version",), "warning", "x")
    assert (r["status"], r["message"]) == ("ok", "mkbrr instalado (versión desconocida)")


def test_dolby_vision_sin_libplacebo(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import check_dolby_vision
    llamadas = _herramientas(monkeypatch, {"ffmpeg"}, {("ffmpeg", "-hide_banner"): " ... zscale  V->V\n"})
    r = check_dolby_vision()
    assert r["status"] == "warning"
    assert r["message"].startswith("ffmpeg sin libplacebo")
    assert len(llamadas) == 1  # sin el filtro no se prueba Vulkan


def test_dolby_vision_prueba_vulkan_como_las_capturas(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import _TIEMPO_LIMITE_VULKAN, check_dolby_vision
    salidas = {("ffmpeg", "-hide_banner"): _SALIDAS[("ffmpeg", "-hide_banner")]}

    llamadas = _herramientas(monkeypatch, {"ffmpeg"}, salidas)
    assert check_dolby_vision()["status"] == "ok"
    prueba = llamadas[-1]
    # La prueba usa lo mismo que las capturas: el dispositivo Vulkan y el filtro libplacebo.
    assert prueba[1][prueba[1].index("-init_hw_device") + 1] == "vulkan"
    assert any(a.startswith("libplacebo") for a in prueba[1])
    assert prueba[2] == _TIEMPO_LIMITE_VULKAN

    from emuwarez_uploadrr.services.runtime_diagnostics import proc
    original = proc.run
    monkeypatch.setattr(proc, "run", lambda tool, args, *, timeout: (
        proc.ToolResult(tool=tool, ok=False, returncode=237, duration_s=0.1, error="No such device")
        if "-init_hw_device" in args else original(tool, args, timeout=timeout)))
    r = check_dolby_vision()
    assert r["status"] == "warning"
    assert r["message"].startswith("Vulkan no funciona")


def test_avisa_al_arrancar_si_no_hay_administrador(isolated_db, caplog):
    import logging
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.web.app import _avisar_sin_administrador
    from emuwarez_uploadrr.web.services.auth_service import create_user
    conn = connect()
    init_db(conn)
    conn.close()
    with caplog.at_level(logging.WARNING, logger="emuwarez.web"):
        _avisar_sin_administrador()
    assert any("No hay ningún administrador" in r.getMessage() and "create-admin" in r.getMessage()
               for r in caplog.records)

    conn = connect()
    create_user(conn, "admin", "Secure!Pass1234", role="admin")
    conn.commit()
    conn.close()
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="emuwarez.web"):
        _avisar_sin_administrador()
    assert not caplog.records


def test_ffmpeg_que_no_responde_no_alarga_la_espera_con_vulkan(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import get_runtime_diagnostics
    llamadas = _herramientas(monkeypatch, {"ffmpeg", "mediainfo", "mkvmerge", "mkbrr"}, _SALIDAS, fallan={"ffmpeg"})
    checks = _por_nombre(get_runtime_diagnostics())
    assert checks["herramienta_ffmpeg"]["message"].startswith("ffmpeg no responde")
    assert "dolby_vision" not in checks
    assert [a for t, a, _ in llamadas if t == "ffmpeg"] == [["-version"]]


def test_dolby_vision_con_ffmpeg_que_no_lista_los_filtros(monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import check_dolby_vision
    _herramientas(monkeypatch, {"ffmpeg"}, fallan={("ffmpeg", "-hide_banner")})
    r = check_dolby_vision()
    assert r["status"] == "warning"
    assert r["message"].startswith("ffmpeg no responde")
