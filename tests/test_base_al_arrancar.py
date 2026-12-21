"""La base se comprueba y migra una vez al arrancar: una más nueva se rechaza,
una más vieja se copia antes de migrar, y cerrar la conexión ya no es cosa de cada llamada.

C1 e INFRA-1 de la revisión de 2026-10-31.
"""
from __future__ import annotations

import datetime
import errno
import os
import logging
import shutil
import sqlite3
import stat
import tarfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from emuwarez_uploadrr import database
from emuwarez_uploadrr.database import (
    SCHEMA_VERSION,
    BaseMasNuevaError,
    connect,
    db,
    db_path,
    get_state,
    init_db,
    olvidar_esquema,
    preparar_base,
    set_state,
)


@pytest.fixture(autouse=True)
def _esquema_limpio():
    olvidar_esquema()
    yield
    olvidar_esquema()


def _version(ruta) -> str:
    conn = sqlite3.connect(str(ruta))
    try:
        return conn.execute("SELECT value FROM app_state WHERE key = 'schema_version'").fetchone()[0]
    finally:
        conn.close()


def _poner_version(ruta, version) -> None:
    conn = sqlite3.connect(str(ruta))
    try:
        conn.execute("UPDATE app_state SET value = ? WHERE key = 'schema_version'", (str(version),))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# C1: db()
# ---------------------------------------------------------------------------

def test_db_confirma_al_salir_bien_y_cierra():
    with db() as conn:
        set_state(conn, "prueba", "uno")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    with db() as otra:
        assert get_state(otra, "prueba") == "uno"


def test_db_deshace_si_falla_y_cierra():
    with pytest.raises(ValueError):
        with db() as conn:
            set_state(conn, "prueba", "uno")
            raise ValueError("a medias")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    with db() as otra:
        assert get_state(otra, "prueba") is None


def test_si_deshacer_tambien_falla_se_ve_el_error_original(monkeypatch):
    conectar = database.connect

    def _con_rollback_roto(*args, **kwargs):
        conn = conectar(*args, **kwargs)

        def _roto():
            raise sqlite3.OperationalError("conexión rota")

        conn.rollback = _roto
        return conn

    monkeypatch.setattr(database, "connect", _con_rollback_roto)
    with pytest.raises(ValueError, match="el de verdad"):
        with db():
            raise ValueError("el de verdad")


# ---------------------------------------------------------------------------
# C1: el esquema se comprueba una vez
# ---------------------------------------------------------------------------

def test_tras_preparar_la_base_init_db_ya_no_la_mira():
    preparar_base()
    ruta = db_path()
    _poner_version(ruta, SCHEMA_VERSION - 1)

    conn = connect()
    init_db(conn)
    conn.close()
    assert _version(ruta) == str(SCHEMA_VERSION - 1)   # no ha migrado: no la ha mirado

    olvidar_esquema()
    conn = connect()
    init_db(conn)
    conn.close()
    assert _version(ruta) == str(SCHEMA_VERSION)


def test_sin_preparar_la_base_init_db_comprueba_como_siempre():
    """Los tests y los scripts que llaman a init_db sin arrancar la app."""
    with db():
        pass
    ruta = db_path()
    _poner_version(ruta, SCHEMA_VERSION - 1)
    with db():
        pass
    assert _version(ruta) == str(SCHEMA_VERSION)


def test_cada_carpeta_de_config_se_prepara_por_separado(tmp_path):
    """El aviso va por fichero: otra CONFIG_DIR no hereda el de la anterior."""
    preparar_base()
    otra = tmp_path / "otra"
    otra.mkdir()
    conn = connect(otra / "x.db")
    init_db(conn)
    try:
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'users'").fetchone()[0] == 1
    finally:
        conn.close()


def test_restaurar_una_copia_de_otro_esquema_la_migra_en_el_acto(tmp_path):
    from emuwarez_uploadrr.services.backup_service import (
        RESTORE_CONFIRMATION,
        create_config_backup,
        restore_config_backup,
    )

    preparar_base()
    ruta = db_path()
    _poner_version(ruta, SCHEMA_VERSION - 1)
    copia = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    _poner_version(ruta, SCHEMA_VERSION)

    res = restore_config_backup(copia, dry_run=False, apply=True, confirmation=RESTORE_CONFIRMATION)
    assert res["ok"], res
    # Sin esperar a la próxima petición: tras restaurar, cada hilo que llegaba empezaba la cascada por su cuenta.
    assert _version(ruta) == str(SCHEMA_VERSION)
    assert str(ruta) in database._esquema_listo


def test_failed_staged_migration_leaves_live_database_and_settings_untouched(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs

    ruta = db_path()
    settings = ruta.parent / "settings.json"
    with db() as conn:
        set_state(conn, "restore_marker", "archive")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    settings.write_text('{"marker":"archive"}')
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]

    _poner_version(ruta, SCHEMA_VERSION)
    with db() as conn:
        set_state(conn, "restore_marker", "live")
    settings.write_text('{"marker":"live"}')
    copias_que_fallan = []

    def failed_backup(conn, _):
        copias_que_fallan.append(conn.execute("PRAGMA database_list").fetchone()[2])
        return False

    monkeypatch.setattr(database, "_copia_antes_de_migrar", failed_backup)
    result = bs.restore_config_backup(archive, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert result["ok"] is False and "no se ha migrado" in result["error"]
    assert _version(ruta) == str(SCHEMA_VERSION)
    with db() as conn:
        assert get_state(conn, "restore_marker") == "live"
    assert settings.read_text() == '{"marker":"live"}'
    [staged] = copias_que_fallan
    assert ruta.parent / "backups" in Path(staged).parents
    assert not Path(staged).exists()


def test_staged_old_restore_preserves_keys_and_revokes_tokens(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs
    from emuwarez_uploadrr.services import mcp_tokens
    from emuwarez_uploadrr.services.settings import get_setting_canonical, set_setting

    ruta = db_path()
    with db() as conn:
        set_state(conn, "restore_marker", "archive")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
        set_setting(conn, "tmdb.api_key", "key-excluded-from-backup")
        mcp_tokens.create_token(conn, "archived client", "read")
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]

    _poner_version(ruta, SCHEMA_VERSION)
    with db() as conn:
        set_state(conn, "restore_marker", "live")
        set_setting(conn, "tmdb.api_key", "live-key-to-keep")
        live_id, _ = mcp_tokens.create_token(conn, "live client", "read")

    preparar_real = bs._preparar_base_restaurada
    ids_durante_restauracion = []

    def advance_live_sequence(*args, **kwargs):
        staged = preparar_real(*args, **kwargs)
        with db() as conn:
            mcp_id, _ = mcp_tokens.create_token(conn, "while staging", "read")
            ids_durante_restauracion.append(mcp_id)
        return staged

    monkeypatch.setattr(bs, "_preparar_base_restaurada", advance_live_sequence)
    result = bs.restore_config_backup(archive, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert result["ok"], result
    assert "tmdb.api_key" in result["secrets_kept"]
    with db() as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
        assert get_state(conn, "restore_marker") == "archive"
        assert get_setting_canonical(conn, "tmdb.api_key") == "live-key-to-keep"
        assert mcp_tokens.list_tokens(conn) == []
        new_id, _ = mcp_tokens.create_token(conn, "after restore", "read")
        assert new_id > ids_durante_restauracion[0] > live_id


def test_an_upload_started_during_staging_is_not_overwritten(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs

    ruta = db_path()
    with db() as conn:
        set_state(conn, "restore_marker", "archive")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]

    _poner_version(ruta, SCHEMA_VERSION)
    with db() as conn:
        set_state(conn, "restore_marker", "live")

    preparar_real = bs._preparar_base_restaurada

    def start_live_upload(*args, **kwargs):
        staged = preparar_real(*args, **kwargs)
        with db() as conn:
            conn.execute("INSERT INTO upload_jobs (title, path, status, stage, created_at, updated_at) "
                         "VALUES ('ordinary job', '', 'running', 'running', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
        return staged

    monkeypatch.setattr(bs, "_preparar_base_restaurada", start_live_upload)
    result = bs.restore_config_backup(archive, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert result["ok"] is False and "hay subidas en marcha" in result["error"]
    with db() as conn:
        assert get_state(conn, "restore_marker") == "live"
        assert conn.execute("SELECT status FROM upload_jobs").fetchone()[0] == "running"


def test_same_second_undo_uses_prior_archive_without_overwriting_it(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs

    class FrozenDatetime(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 2, 3, 4, 5, tzinfo=tz)

    monkeypatch.setattr(bs, "datetime", SimpleNamespace(datetime=FrozenDatetime, timedelta=datetime.timedelta))
    with db() as conn:
        set_state(conn, "restore_marker", "archive")
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]
    with db() as conn:
        set_state(conn, "restore_marker", "live before restoring")

    def apply(path):
        result = bs.restore_config_backup(str(path), dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)
        assert result["ok"], result
        return result

    first = apply(archive)
    undo = bs.get_backup_dir() / first["copia_previa"]
    original = undo.read_bytes()
    second = apply(undo)

    assert second["copia_previa"] != undo.name
    assert undo.read_bytes() == original
    with db() as conn:
        assert get_state(conn, "restore_marker") == "live before restoring"


def test_old_archive_restores_into_a_new_config_directory(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs

    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "existing config"))
    ruta = db_path()
    with db() as conn:
        set_state(conn, "restore_marker", "source installation")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    (ruta.parent / "settings.json").write_text('{"marker":"source"}')
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]

    nueva = tmp_path / "new config"
    monkeypatch.setenv("CONFIG_DIR", str(nueva))
    assert not nueva.exists()
    result = bs.restore_config_backup(archive, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert result["ok"] and result["copia_previa"] is None
    assert (nueva / "backups").is_dir() and not list((nueva / "backups").iterdir())
    assert (nueva / "settings.json").read_text() == '{"marker":"source"}'
    assert _version(nueva / ruta.name) == str(SCHEMA_VERSION)
    with db() as conn:
        assert get_state(conn, "restore_marker") == "source installation"


def test_failed_raw_restore_publication_does_not_truncate_live_file(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs

    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "legacy config"))
    ruta = db_path()
    ruta.write_bytes(b"legacy archive file")
    archivo = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]
    ruta.write_bytes(b"legacy live file")
    replace_real, copy_real = os.replace, shutil.copyfile

    def failed_replace(origen, destino):
        if Path(destino) == ruta:
            raise OSError(errno.ENOSPC, "simulated publication failure")
        return replace_real(origen, destino)

    def interrupted_in_place_copy(origen, destino, *args, **kwargs):
        if Path(destino) == ruta:
            ruta.write_bytes(b"partial")
            raise OSError(errno.ENOSPC, "simulated publication failure")
        return copy_real(origen, destino, *args, **kwargs)

    monkeypatch.setattr(bs.os, "replace", failed_replace)
    monkeypatch.setattr(bs.shutil, "copyfile", interrupted_in_place_copy)
    result = bs.restore_config_backup(archivo, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert result["ok"] is False
    assert ruta.read_bytes() == b"legacy live file"


@pytest.mark.parametrize("fallo", [None, "copiar", "sincronizar", "publicar"])
def test_raw_restore_across_mounts_publishes_only_a_synced_private_file(tmp_path, monkeypatch, fallo):
    from emuwarez_uploadrr.services import backup_service as bs

    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "legacy config"))
    ruta = db_path()
    ruta.write_bytes(b"legacy archive file")
    archivo = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]
    ruta.write_bytes(b"legacy live file")
    replace_real, fsync_real, copiar_real = os.replace, os.fsync, shutil.copyfileobj
    sincronizados = set()
    intento_en_destino = []

    def temporales():
        return list(ruta.parent.glob(".restore-raw-*.part"))

    def copiar(origen, destino, *args, **kwargs):
        if fallo == "copiar" and temporales():
            destino.write(b"partial")
            raise OSError(errno.ENOSPC, "simulated destination copy error")
        return copiar_real(origen, destino, *args, **kwargs)

    def sync(fd):
        st = os.fstat(fd)
        if fallo == "sincronizar" and temporales():
            raise OSError(errno.EIO, "simulated destination fsync error")
        fsync_real(fd)
        sincronizados.add((st.st_dev, st.st_ino))

    def publicar(origen, destino):
        origen = Path(origen)
        if Path(destino) == ruta:
            if origen.parent != ruta.parent:
                raise OSError(errno.EXDEV, "simulated separate backups mount")
            intento_en_destino.append(origen)
            st = origen.stat()
            assert (st.st_dev, st.st_ino) in sincronizados
            if os.name == "posix":
                assert stat.S_IMODE(st.st_mode) == 0o600
            assert bs._fuera_de_la_copia((origen.name,), include_secrets=True)
            assert origen.read_bytes() == b"legacy archive file"
            if fallo == "publicar":
                raise OSError(errno.EIO, "simulated atomic replace error")
        return replace_real(origen, destino)

    monkeypatch.setattr(bs.shutil, "copyfileobj", copiar)
    monkeypatch.setattr(bs.os, "fsync", sync)
    monkeypatch.setattr(bs.os, "replace", publicar)
    result = bs.restore_config_backup(archivo, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    previas = list(bs.get_backup_dir().glob(f"{bs.PREFIJO_ANTES_DE_RESTAURAR}*.tar.gz"))
    assert len(previas) == 1
    with tarfile.open(previas[0], "r:gz") as previa:
        assert previa.extractfile(ruta.name).read() == b"legacy live file"
    assert not temporales()
    assert result["ok"] is (fallo is None)
    if fallo is None:
        assert ruta.read_bytes() == b"legacy archive file"
    else:
        assert ruta.read_bytes() == b"legacy live file"
    assert len(intento_en_destino) == (0 if fallo in ("copiar", "sincronizar") else 1)


def test_raw_backup_is_rejected_if_live_database_is_created_after_preview(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service as bs

    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "live config"))
    ruta = db_path()
    ruta.write_bytes(b"legacy archive file")
    archivo = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]
    ruta.unlink()
    preflight = bs._motivo_de_rechazo

    def initialize_after_preflight(tar, config_dir):
        motivo = preflight(tar, config_dir)
        assert motivo is None
        with db() as conn:
            set_state(conn, "restore_marker", "live initialized after preflight")
        return motivo

    monkeypatch.setattr(bs, "_motivo_de_rechazo", initialize_after_preflight)
    result = bs.restore_config_backup(archivo, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert not result["ok"] and "no es una base SQLite" in result["error"]
    assert "los ajustes cambiaron" not in result["error"]
    with db() as conn:
        assert get_state(conn, "restore_marker") == "live initialized after preflight"
    [undo] = list(bs.get_backup_dir().glob(f"{bs.PREFIJO_ANTES_DE_RESTAURAR}*.tar.gz"))
    sqlite_anterior = tmp_path / "undo.db"
    with tarfile.open(undo, "r:gz") as tar:
        sqlite_anterior.write_bytes(tar.extractfile(ruta.name).read())
    with closing(sqlite3.connect(sqlite_anterior)) as conn:
        conn.row_factory = sqlite3.Row
        assert get_state(conn, "restore_marker") == "live initialized after preflight"


@pytest.mark.parametrize("fase", ["migrar", "publicar"])
def test_restore_refuses_concurrent_settings_change_and_keeps_undo(tmp_path, monkeypatch, fase):
    from emuwarez_uploadrr.services import backup_service as bs
    from emuwarez_uploadrr.services.settings import get_setting_raw, set_setting

    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "live config"))
    ruta = db_path()
    settings_file = ruta.parent / "settings.json"
    with db() as conn:
        set_state(conn, "restore_marker", "archive")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    settings_file.write_text('{"marker":"archive"}')
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]

    _poner_version(ruta, SCHEMA_VERSION)
    with db() as conn:
        set_state(conn, "restore_marker", "live")
        set_setting(conn, "default_release_tag", "before")
    settings_file.write_text('{"marker":"live"}')

    def commit_settings():
        with db() as conn:
            set_setting(conn, "default_release_tag", "new")

    if fase == "migrar":
        preparar = bs._preparar_base_restaurada

        def change_during_stage(*args, **kwargs):
            result = preparar(*args, **kwargs)
            commit_settings()
            return result

        monkeypatch.setattr(bs, "_preparar_base_restaurada", change_during_stage)
    else:
        colocar = bs._colocar_base

        def change_before_final_backup(*args, **kwargs):
            commit_settings()
            return colocar(*args, **kwargs)

        monkeypatch.setattr(bs, "_colocar_base", change_before_final_backup)

    result = bs.restore_config_backup(archive, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    assert result["ok"] is False and "los ajustes cambiaron" in result["error"]
    with db() as conn:
        assert get_state(conn, "restore_marker") == "live"
        assert get_setting_raw(conn, "default_release_tag") == "new"
    assert settings_file.read_text() == '{"marker":"live"}'
    [undo] = list(bs.get_backup_dir().glob(f"{bs.PREFIJO_ANTES_DE_RESTAURAR}*.tar.gz"))
    sqlite_anterior = tmp_path / "undo.db"
    with tarfile.open(undo, "r:gz") as tar:
        sqlite_anterior.write_bytes(tar.extractfile(ruta.name).read())
    with closing(sqlite3.connect(sqlite_anterior)) as conn:
        conn.row_factory = sqlite3.Row
        assert get_state(conn, "restore_marker") == "live"
        assert get_setting_raw(conn, "default_release_tag") == "before"


@pytest.mark.parametrize("cambio", ["configuration", "remove_keyless", "health"])
def test_restore_distinguishes_instance_configuration_changes_from_health(tmp_path, monkeypatch, cambio):
    from emuwarez_uploadrr.services import backup_service as bs
    from emuwarez_uploadrr.services.instances import (
        add_instance, get_instance, mark_instance_test_result, remove_instance, update_instance,
    )

    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "live config"))
    ruta = db_path()
    with db() as conn:
        instancia = add_instance(conn, "radarr", "test library", "http://archive.local", "")
        set_state(conn, "restore_marker", "archive")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    archive = bs.create_config_backup(output_dir=tmp_path / "source")["archive_path"]

    _poner_version(ruta, SCHEMA_VERSION)
    with db() as conn:
        set_state(conn, "restore_marker", "live")
        update_instance(conn, instancia, url="http://live.local",
                        api_key="" if cambio == "remove_keyless" else "test-key")

    colocar = bs._colocar_base

    def change_before_final_backup(*args, **kwargs):
        with db() as conn:
            if cambio == "configuration":
                assert update_instance(conn, instancia, url="http://new.local", enabled=False)
            elif cambio == "remove_keyless":
                assert remove_instance(conn, instancia)
            else:
                mark_instance_test_result(conn, instancia, True)
        return colocar(*args, **kwargs)

    monkeypatch.setattr(bs, "_colocar_base", change_before_final_backup)
    result = bs.restore_config_backup(archive, dry_run=False, apply=True, confirmation=bs.RESTORE_CONFIRMATION)

    with db() as conn:
        instance = get_instance(conn, instancia)
        marker = get_state(conn, "restore_marker")
    if cambio == "health":
        assert result["ok"] and marker == "archive"
        assert instance.url == "http://archive.local" and instance.api_key == "test-key"
    else:
        assert not result["ok"] and "los ajustes cambiaron" in result["error"]
        assert marker == "live"
        if cambio == "remove_keyless":
            assert instance is None
        else:
            assert instance.url == "http://new.local" and not instance.enabled
            assert instance.api_key == "test-key"


def test_restore_compares_supported_legacy_instance_columns(tmp_path):
    from emuwarez_uploadrr.services import backup_service as bs

    ruta = tmp_path / "legacy.db"
    with closing(sqlite3.connect(ruta)) as conn:
        conn.execute("CREATE TABLE app_state (key, value)")
        sin_tabla = bs._leer_ajustes_para_restaurar(ruta)
        conn.execute("CREATE TABLE instances (type, name, url)")
        tabla_vacia = bs._leer_ajustes_para_restaurar(ruta)
        conn.execute("INSERT INTO instances VALUES ('radarr', 'test library', 'http://old.local')")
        conn.commit()
        original = bs._leer_ajustes_para_restaurar(ruta)
        conn.execute("UPDATE instances SET url = 'http://new.local'")
        conn.commit()
        editada = bs._leer_ajustes_para_restaurar(ruta)

    assert sin_tabla is not None and tabla_vacia is not None and original is not None and editada is not None
    assert sin_tabla != tabla_vacia
    assert tabla_vacia != original
    assert original != editada
    assert not original.claves_instancias


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_restore_observes_committed_settings_under_the_backup_write_lock(tmp_path, monkeypatch, journal):
    from emuwarez_uploadrr.services import backup_service as bs

    viva, restaurada = tmp_path / "live.db", tmp_path / "stage.db"
    for ruta, value in ((viva, "live"), (restaurada, "archive")):
        with closing(sqlite3.connect(ruta)) as conn:
            conn.execute(f"PRAGMA journal_mode = {journal}")
            conn.execute("CREATE TABLE settings (key TEXT, value TEXT)")
            conn.execute("INSERT INTO settings VALUES ('setting', ?)", (value,))
            conn.commit()

    with closing(sqlite3.connect(restaurada)) as conn:
        assert conn.execute("PRAGMA page_count").fetchone()[0] == 2
    leer = bs._leer_ajustes_para_restaurar
    anteriores = leer(viva)
    verificadas = []

    def observe_under_barrier(ruta):
        with closing(sqlite3.connect(ruta, timeout=0)) as escritor:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                escritor.execute("UPDATE settings SET value = 'competing write'")
        ajustes = leer(ruta)
        verificadas.append(ajustes.ajustes["setting"])
        return ajustes

    monkeypatch.setattr(bs, "_leer_ajustes_para_restaurar", observe_under_barrier)
    bs._colocar_base(restaurada, viva, en_crudo=False, ajustes_previos=anteriores)

    assert verificadas == ["live"]
    assert leer(viva).ajustes["setting"] == "archive"


def test_restore_rejects_a_source_too_small_for_a_guarded_backup(tmp_path):
    from emuwarez_uploadrr.services import backup_service as bs

    viva, restaurada = tmp_path / "live.db", tmp_path / "stage.db"
    with closing(sqlite3.connect(viva)) as conn:
        conn.executescript("CREATE TABLE settings (key, value); INSERT INTO settings VALUES ('setting', 'live');")
    with closing(sqlite3.connect(restaurada)) as conn:
        conn.execute("PRAGMA user_version = 1")
        assert conn.execute("PRAGMA page_count").fetchone()[0] == 1
    anteriores = bs._leer_ajustes_para_restaurar(viva)
    anterior = viva.read_bytes()

    with pytest.raises(sqlite3.OperationalError, match="una sola página"):
        bs._colocar_base(restaurada, viva, en_crudo=False, ajustes_previos=anteriores)

    assert viva.read_bytes() == anterior


# ---------------------------------------------------------------------------
# INFRA-1: una base más nueva se rechaza, una más vieja se copia antes de migrar
# ---------------------------------------------------------------------------

def test_una_base_mas_nueva_se_rechaza_sin_tocarla():
    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION + 1))
    ruta = db_path()

    with pytest.raises(BaseMasNuevaError) as exc:
        init_db(connect())
    assert str(SCHEMA_VERSION + 1) in str(exc.value)
    assert _version(ruta) == str(SCHEMA_VERSION + 1)   # no le pone el número viejo encima


def test_la_aplicacion_no_arranca_con_una_base_mas_nueva(caplog):
    from emuwarez_uploadrr.web.app import create_app

    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION + 1))

    with caplog.at_level(logging.CRITICAL, logger="emuwarez.web"):
        with pytest.raises(BaseMasNuevaError):
            with TestClient(create_app()):
                pass
    assert any("más nueva" in r.getMessage() for r in caplog.records)


def test_el_arranque_de_la_aplicacion_prepara_la_base():
    from emuwarez_uploadrr.web.app import create_app

    with TestClient(create_app()):
        assert str(db_path()) in database._esquema_listo


def test_web_serve_rechaza_una_base_mas_nueva_con_un_mensaje(capsys):
    from emuwarez_uploadrr.cli import modern_main

    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION + 1))

    assert modern_main(["--db", str(db_path()), "web", "serve"]) == 1
    assert "más nueva" in capsys.readouterr().out


def test_migrar_una_base_vieja_deja_antes_una_copia():
    with db() as conn:
        conn.execute("INSERT INTO app_state(key, value) VALUES ('marca', 'antes')")
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    ruta = db_path()

    with db():
        pass

    assert _version(ruta) == str(SCHEMA_VERSION)
    copias = list((ruta.parent / "backups").glob("pre-migracion-*.db"))
    assert len(copias) == 1 and copias[0].name.endswith(f"-v{SCHEMA_VERSION - 1}.db")
    copia = sqlite3.connect(str(copias[0]))
    try:
        assert copia.execute("SELECT value FROM app_state WHERE key = 'schema_version'").fetchone()[0] == str(SCHEMA_VERSION - 1)
        assert copia.execute("SELECT value FROM app_state WHERE key = 'marca'").fetchone()[0] == "antes"
    finally:
        copia.close()


def test_una_base_nueva_o_al_dia_no_deja_copia():
    with db():
        pass
    with db():
        pass
    assert not list((db_path().parent / "backups").glob("pre-migracion-*.db"))


def test_solo_se_guardan_las_ultimas_copias_antes_de_migrar():
    carpeta = db_path().parent / "backups"
    carpeta.mkdir()
    for dia in range(1, 6):
        (carpeta / f"pre-migracion-2026010{dia}_000000-v1.db").write_bytes(b"x")
    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))

    with db():
        pass

    nombres = sorted(p.name for p in carpeta.glob("pre-migracion-*.db"))
    assert nombres[:2] == ["pre-migracion-20260104_000000-v1.db", "pre-migracion-20260105_000000-v1.db"]
    assert len(nombres) == 3 and nombres[2].endswith(f"-v{SCHEMA_VERSION - 1}.db")


def test_un_arranque_en_bucle_no_borra_la_copia_limpia():
    """Cada reintento tras una migración fallida copia la base a medias: la primera
    copia de esa versión es la única buena y no puede salir de las últimas 3."""
    carpeta = db_path().parent / "backups"
    carpeta.mkdir()
    limpia = carpeta / f"pre-migracion-20260101_000000-v{SCHEMA_VERSION - 1}.db"
    with closing(sqlite3.connect(limpia)) as copia:
        copia.executescript(
            "CREATE TABLE app_state(key, value); "
            f"INSERT INTO app_state VALUES ('schema_version', '{SCHEMA_VERSION - 1}');"
        )
    for dia in range(2, 5):
        (carpeta / f"pre-migracion-2026010{dia}_000000-v{SCHEMA_VERSION - 1}.db").write_bytes(b"a medias")
    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))

    with db():
        pass

    nombres = sorted(p.name for p in carpeta.glob("pre-migracion-*.db"))
    assert limpia.name in nombres
    assert f"pre-migracion-20260102_000000-v{SCHEMA_VERSION - 1}.db" not in nombres
    assert len(nombres) == 4


def test_backup_permission_failure_prevents_cli_startup(capsys):
    from emuwarez_uploadrr.cli import modern_main

    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    ruta = db_path()
    (ruta.parent / "backups").write_text("un fichero donde debería ir la carpeta")

    assert modern_main(["--db", str(ruta), "web", "serve"]) == 1
    assert "no se ha migrado" in capsys.readouterr().out
    assert _version(ruta) == str(SCHEMA_VERSION - 1)
