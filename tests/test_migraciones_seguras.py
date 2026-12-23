"""La cascada de migraciones no calla un bloqueo, no rehace `instances` en cada salto, corre una sola vez aunque
lleguen varios hilos y no empieza una copia previa sin sitio. Que restaurar una copia vieja la migra en el acto
está en test_base_al_arrancar.py.

Bloque 3 del análisis de la base de 2026-11-19 (MIG-3, MIG-5, MIG-6, MIG-7).
"""
from __future__ import annotations

import datetime
import errno
import os
import sqlite3
import stat
import threading
import time
from contextlib import closing
from types import SimpleNamespace

import pytest

from emuwarez_uploadrr import database
from emuwarez_uploadrr.database import (
    SCHEMA_VERSION,
    _anadir_columna,
    connect,
    db,
    db_path,
    get_state,
    init_db,
    olvidar_esquema,
    preparar_base,
    set_state,
)
from emuwarez_uploadrr.services import backup_service


@pytest.fixture(autouse=True)
def _esquema_limpio():
    olvidar_esquema()
    yield
    olvidar_esquema()


def _base_de_la_version_anterior() -> None:
    """Una base ya creada a la que se le pone el esquema anterior: el próximo init_db corre la cascada."""
    with db() as conn:
        set_state(conn, "schema_version", str(SCHEMA_VERSION - 1))
    olvidar_esquema()


def _copias_previas() -> list:
    return sorted((db_path().parent / "backups").glob("pre-migracion-*.db"))


# ---------------------------------------------------------------------------
# MIG-6: añadir una columna solo calla si ya está
# ---------------------------------------------------------------------------

class _Bloqueada:
    """Una conexión cuyo ALTER TABLE encuentra la base ocupada."""

    def __init__(self, real):
        self.real = real

    def execute(self, sql, *args):
        if sql.startswith("ALTER TABLE"):
            raise sqlite3.OperationalError("database is locked")
        return self.real.execute(sql, *args)


def test_anadir_una_columna_que_ya_esta_no_falla():
    with db() as conn:
        _anadir_columna(conn, "upload_jobs", "lote_id", "TEXT")
        _anadir_columna(conn, "upload_jobs", "columna_de_prueba", "TEXT")
        assert "columna_de_prueba" in {f[1] for f in conn.execute("PRAGMA table_info(upload_jobs)")}


def test_un_bloqueo_al_anadir_una_columna_no_se_calla():
    with db() as conn:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            _anadir_columna(_Bloqueada(conn), "upload_jobs", "columna_de_prueba", "TEXT")


def test_quitar_las_columnas_de_prioridad_dos_veces_no_falla():
    with db() as conn:
        database._migrate_drop_priority_columns(conn)
        assert "priority_score" not in {f[1] for f in conn.execute("PRAGMA table_info(request_readiness)")}


# ---------------------------------------------------------------------------
# MIG-7: `instances` no se reconstruye en cada salto de esquema
# ---------------------------------------------------------------------------

def test_un_salto_de_esquema_no_reutiliza_el_id_de_una_instancia_borrada():
    with db() as conn:
        for nombre in ("uno", "dos", "tres"):
            conn.execute("INSERT INTO instances (type, name, url, api_key) VALUES ('radarr', ?, 'http://x', 'k')",
                         (nombre,))
        conn.execute("DELETE FROM instances WHERE name = 'tres'")
    _base_de_la_version_anterior()

    preparar_base()

    with db() as conn:
        nueva = conn.execute(
            "INSERT INTO instances (type, name, url, api_key) VALUES ('sonarr', 'cuatro', 'http://x', 'k')").lastrowid
    assert nueva == 4


def test_la_cascada_repetida_deja_el_mismo_esquema():
    def esquema() -> list:
        with db() as conn:
            return conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()

    antes = [tuple(f) for f in esquema()]
    _base_de_la_version_anterior()
    preparar_base()

    assert [tuple(f) for f in esquema()] == antes


# ---------------------------------------------------------------------------
# MIG-5: una sola cascada aunque lleguen varios hilos
# ---------------------------------------------------------------------------

def test_varios_hilos_a_la_vez_migran_una_sola_vez(monkeypatch):
    _base_de_la_version_anterior()
    copias = []

    def copia_lenta(conn, version):
        copias.append(version)
        time.sleep(0.2)  # los demás hilos llegan mientras este migra
        return True

    monkeypatch.setattr(database, "_copia_antes_de_migrar", copia_lenta)
    errores = []

    def abrir():
        try:
            conn = connect()
            try:
                init_db(conn)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - se comprueba abajo
            errores.append(exc)

    hilos = [threading.Thread(target=abrir) for _ in range(6)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert errores == []
    assert copias == [SCHEMA_VERSION - 1]


# ---------------------------------------------------------------------------
# MIG-3: a migration cannot touch a database until its recovery snapshot exists
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("fallo", ["disco_lleno", "copia_no_valida", "fsync_fichero", "publicacion"])
def test_failed_backup_leaves_old_schema_intact_and_allows_retry(monkeypatch, fallo):
    with db() as conn:
        conn.execute("ALTER TABLE upload_jobs DROP COLUMN personal_signature")
        set_state(conn, "schema_version", "71")
        set_state(conn, "migration_test", "keep")
    olvidar_esquema()
    ruta = db_path()

    def inspect_db():
        with closing(sqlite3.connect(ruta)) as conn:
            return conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()

    old_schema = inspect_db()
    with monkeypatch.context() as m:
        if fallo == "disco_lleno":
            disco = database.shutil.disk_usage(ruta.parent)
            m.setattr(database.shutil, "disk_usage", lambda _: disco._replace(free=0))
        elif fallo == "copia_no_valida":
            m.setattr(database, "_copia_valida", lambda *_: False)
        elif fallo == "fsync_fichero":
            def failed_fsync(_):
                raise OSError(errno.EINVAL, "the snapshot file could not be synced")
            m.setattr(database.os, "fsync", failed_fsync)
        else:
            def failed_replace(*_):
                raise OSError("the snapshot could not be published")
            m.setattr(database.os, "replace", failed_replace)

        with pytest.raises(sqlite3.OperationalError, match=r"no se ha migrado.*backups"):
            preparar_base()

    assert str(ruta) not in database._esquema_listo
    assert inspect_db() == old_schema
    assert not list((ruta.parent / "backups").iterdir())
    with closing(connect(ruta)) as conn:
        assert get_state(conn, "schema_version") == "71"
        assert get_state(conn, "migration_test") == "keep"

    preparar_base()
    with db() as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
        assert get_state(conn, "migration_test") == "keep"
    [snapshot] = _copias_previas()
    with closing(sqlite3.connect(snapshot)) as conn:
        assert database._version_guardada(conn) == 71
        assert conn.execute("SELECT value FROM app_state WHERE key = 'migration_test'").fetchone() == ("keep",)


def test_same_second_snapshot_does_not_allow_migration_without_a_fresh_copy(monkeypatch):
    stamp = datetime.datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(database, "datetime", SimpleNamespace(datetime=SimpleNamespace(now=lambda: stamp)))
    _base_de_la_version_anterior()
    ruta = db_path()
    with closing(connect(ruta)) as conn:
        set_state(conn, "migration_test", "older")
        assert database._copia_antes_de_migrar(conn, SCHEMA_VERSION - 1)
        set_state(conn, "migration_test", "latest")
        conn.commit()

    disco = database.shutil.disk_usage(ruta.parent)
    monkeypatch.setattr(database.shutil, "disk_usage", lambda _: disco._replace(free=0))

    with pytest.raises(sqlite3.OperationalError, match="no se ha migrado"):
        preparar_base()
    [snapshot] = _copias_previas()
    with closing(sqlite3.connect(snapshot)) as conn:
        assert conn.execute("SELECT value FROM app_state WHERE key = 'migration_test'").fetchone() == ("older",)
    with closing(connect(ruta)) as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION - 1)
        assert get_state(conn, "migration_test") == "latest"


def test_an_old_in_memory_database_does_not_need_a_file_snapshot():
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        set_state(conn, "schema_version", "71")
        conn.commit()

        init_db(conn)

        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
    assert not _copias_previas()


def _fallo_sincronizar_directorio(monkeypatch, codigo):
    fsync_real = database.os.fsync
    directorios = []

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            directorios.append(fd)
            raise OSError(codigo, "synthetic directory sync failure")
        return fsync_real(fd)

    monkeypatch.setattr(database.os, "fsync", fsync)
    return directorios


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is used only on POSIX")
@pytest.mark.parametrize("codigo", [errno.EINVAL, errno.ENOTSUP])
def test_unsupported_directory_fsync_still_allows_validated_migration(monkeypatch, caplog, codigo):
    _base_de_la_version_anterior()
    directorios = _fallo_sincronizar_directorio(monkeypatch, codigo)

    preparar_base()

    assert len(directorios) == 2  # backups/ and its parent are tried
    with db() as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
    [copia] = _copias_previas()
    assert database._copia_valida(copia, SCHEMA_VERSION - 1)
    assert "no permite sincronizar" in caplog.text
    assert "synthetic directory sync failure" not in caplog.text


@pytest.mark.skipif(os.name != "posix", reason="directory fsync is used only on POSIX")
def test_directory_io_error_stops_migration_and_limits_retry_snapshots(monkeypatch):
    stamp = datetime.datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(database, "datetime", SimpleNamespace(datetime=SimpleNamespace(now=lambda: stamp)))
    with db() as conn:
        conn.execute("ALTER TABLE upload_jobs DROP COLUMN personal_signature")
        set_state(conn, "schema_version", "71")
        set_state(conn, "migration_test", "pristine")
        assert database._copia_antes_de_migrar(conn, 71)
    olvidar_esquema()
    [first] = _copias_previas()

    _fallo_sincronizar_directorio(monkeypatch, errno.EIO)
    for intento in range(6):
        with closing(connect()) as conn:
            set_state(conn, "migration_test", f"retry-{intento}")
            conn.commit()
        with pytest.raises(sqlite3.OperationalError, match="no se ha migrado"):
            preparar_base()

    retained = _copias_previas()
    assert len(retained) == 4 and first in retained
    assert all(database._copia_valida(copia, 71) for copia in retained)
    with closing(sqlite3.connect(first)) as conn:
        assert conn.execute("SELECT value FROM app_state WHERE key = 'migration_test'").fetchone() == ("pristine",)
    with closing(connect()) as conn:
        assert get_state(conn, "schema_version") == "71"
        assert get_state(conn, "migration_test") == "retry-5"
        assert "personal_signature" not in {row[1] for row in conn.execute("PRAGMA table_info(upload_jobs)")}


def test_con_copia_previa_no_hay_aviso():
    _base_de_la_version_anterior()

    preparar_base()

    assert len(_copias_previas()) == 1
    with db() as conn:
        assert backup_service.avisar_migracion_sin_copia(conn) is False


def test_no_poder_retirar_copias_antiguas_no_cuenta_como_migrar_sin_copia(monkeypatch):
    _base_de_la_version_anterior()
    carpeta = db_path().parent / "backups"
    carpeta.mkdir(exist_ok=True)
    for dia in range(1, 5):
        (carpeta / f"pre-migracion-2020010{dia}_000000-v1.db").write_bytes(b"")

    def no_se_puede(self, missing_ok=False):
        raise PermissionError("no se puede borrar")

    with monkeypatch.context() as m:
        m.setattr(database.Path, "unlink", no_se_puede)
        preparar_base()

    assert len(_copias_previas()) == 5
    with db() as conn:
        assert get_state(conn, "migracion_sin_copia") is None


# ---------------------------------------------------------------------------
# Una restauración a la vez
# ---------------------------------------------------------------------------

def test_una_restauracion_espera_a_que_acabe_la_que_esta_en_marcha():
    with db() as conn:
        set_state(conn, "marca", "copia")
    copia = backup_service.create_config_backup()["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "ahora")
    resultado = []
    hilo = threading.Thread(target=lambda: resultado.append(backup_service.restore_config_backup(
        copia, dry_run=False, apply=True, confirmation=backup_service.RESTORE_CONFIRMATION)))

    with backup_service._restaurando:  # otra restauración en marcha
        hilo.start()
        hilo.join(0.5)
        assert hilo.is_alive()
        with db() as conn:
            assert get_state(conn, "marca") == "ahora"
    hilo.join(30)

    assert resultado and resultado[0]["ok"] is True
    with db() as conn:
        assert get_state(conn, "marca") == "copia"


def test_personal_signature_upgrade_preserves_existing_bbcode():
    with db() as conn:
        init_db(conn)
        conn.execute("ALTER TABLE upload_jobs DROP COLUMN personal_signature")
        set_state(conn, "schema_version", "71")
        conn.execute("""INSERT INTO upload_jobs (title, path, status, stage, descripcion, created_at, updated_at)
                        VALUES ('movie', '', 'failed', 'failed', '[img]cover[/img]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""")
        conn.commit()
        init_db(conn)
        assert tuple(conn.execute("SELECT descripcion, personal_signature FROM upload_jobs").fetchone()) == ("[img]cover[/img]", 0)
        conn.execute("UPDATE upload_jobs SET personal_signature = 1")
        set_state(conn, "schema_version", "71")
        conn.commit()
        init_db(conn)
        assert conn.execute("SELECT personal_signature FROM upload_jobs").fetchone()[0] == 1
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)


# ---------------------------------------------------------------------------
# Data backfills run only when crossing their schema, not on every bump
# ---------------------------------------------------------------------------

def _item(conn, status: str, checked_at=None) -> int:
    return conn.execute(
        "INSERT INTO library_items (item_type, title, local_status, path, nomenclature_status, nomenclature_checked_at)"
        " VALUES ('movie', 'Movie', 'Disponible', '/data/movies/Movie.mkv', ?, ?)", (status, checked_at)).lastrowid


def _nomenclatura(item_id: int) -> str:
    with db() as conn:
        return conn.execute("SELECT nomenclature_status FROM library_items WHERE id = ?", (item_id,)).fetchone()[0]


def test_a_schema_bump_keeps_the_verdict_of_an_applied_rename():
    """Applying a rename sets 'Correcta' without nomenclature_checked_at; the schema 23 cleanup reset it on every bump."""
    with db() as conn:
        renombrado = _item(conn, "Correcta")
    _base_de_la_version_anterior()

    preparar_base()

    assert _nomenclatura(renombrado) == "Correcta"


def test_crossing_schema_24_still_clears_stale_nomenclature_verdicts():
    with db() as conn:
        viejo = _item(conn, "No adaptada")
        comprobado = _item(conn, "No adaptada", checked_at="2026-01-01T00:00:00")
        set_state(conn, "schema_version", "23")
    olvidar_esquema()

    preparar_base()

    assert _nomenclatura(viejo) == "No comprobada"
    assert _nomenclatura(comprobado) == "No adaptada"


def test_a_schema_bump_does_not_bring_back_deleted_default_settings():
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM settings WHERE key IN ('default_release_tag', 'uploadrr.timeout')"
                            ).fetchone()[0] == 2  # a new database gets them
        conn.execute("DELETE FROM settings WHERE key IN ('default_release_tag', 'uploadrr.timeout')")
    _base_de_la_version_anterior()

    preparar_base()

    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM settings WHERE key IN ('default_release_tag', 'uploadrr.timeout')"
                            ).fetchone()[0] == 0


def test_crossing_schema_13_seeds_the_default_settings():
    with db() as conn:
        conn.execute("DELETE FROM settings WHERE key IN ('default_release_tag', 'uploadrr.timeout')")
        set_state(conn, "schema_version", "11")
    olvidar_esquema()

    preparar_base()

    with db() as conn:
        assert dict(conn.execute("SELECT key, value FROM settings WHERE key IN ('default_release_tag', 'uploadrr.timeout')"
                                 ).fetchall()) == {"default_release_tag": "EMUWAREZ", "uploadrr.timeout": "7200"}


def test_a_schema_bump_does_not_rerun_old_upload_backfills():
    """The torrent_subido (schema 44), trailer_estado (54) and domain (39) backfills only run when crossing them."""
    with db() as conn:
        job = conn.execute(
            "INSERT INTO upload_jobs (title, path, status, stage, result_url, created_at, updated_at) VALUES"
            " ('X', '', 'completed', 'completed', 'https://emuwarez.com/torrents/1', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ).lastrowid
        conn.execute("INSERT INTO upload_job_logs (upload_job_id, level, message, stream, created_at, sequence)"
                     " VALUES (?, 'info', 'Torrent URL: https://emu-warez.com/torrents/1', 'stdout', CURRENT_TIMESTAMP, 1)",
                     (job,))
        conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, created_at)"
                     " VALUES (?, 'trailer_url', 'https://youtube.com/watch?v=a', CURRENT_TIMESTAMP)", (job,))
        conn.execute("UPDATE upload_jobs SET torrent_subido = 0, trailer_estado = NULL WHERE id = ?", (job,))
    _base_de_la_version_anterior()

    preparar_base()

    with db() as conn:
        fila = conn.execute("SELECT torrent_subido, trailer_estado, result_url FROM upload_jobs WHERE id = ?",
                            (job,)).fetchone()
    assert tuple(fila) == (0, None, "https://emuwarez.com/torrents/1")


# ---------------------------------------------------------------------------
# Schema 74: indexes for lookups that scanned whole tables
# ---------------------------------------------------------------------------

_INDICES_74 = {
    "idx_emu_catalog_tracker_torrent": "emu_catalog",
    "idx_request_matches_request_confidence": "request_matches",
    "idx_nomenclature_proposals_item": "nomenclature_proposals",
    "idx_upload_artifacts_job": "upload_artifacts",
    "idx_task_runs_name": "task_runs",
}

_CONSULTAS_74 = {
    "idx_emu_catalog_tracker_torrent": ("DELETE FROM emu_catalog WHERE tracker = ? AND torrent_id = ?", ("emu", "1")),
    "idx_request_matches_request_confidence": (
        ("SELECT ri.id FROM request_items ri WHERE (SELECT rm.status FROM request_matches rm"
         " WHERE rm.request_item_id = ri.id ORDER BY rm.confidence DESC LIMIT 1) = ?"), ("Compatible",)),
    "idx_nomenclature_proposals_item": (
        ("SELECT * FROM nomenclature_proposals WHERE library_item_id = ? AND status != 'expired'"
         " ORDER BY created_at DESC LIMIT 1"), (1,)),
    "idx_upload_artifacts_job": ("SELECT * FROM upload_artifacts WHERE upload_job_id = ? ORDER BY id ASC", (1,)),
    "idx_task_runs_name": ("SELECT * FROM task_runs WHERE name = ? ORDER BY id DESC LIMIT ?", ("sync-library", 20)),
}


def _indices(conn) -> dict:
    return {nombre: tabla for nombre, tabla in conn.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' AND name LIKE 'idx_%'")}


def test_upgrading_from_schema_73_adds_the_query_indexes_and_uses_them():
    with db() as conn:
        for nombre in _INDICES_74:
            conn.execute(f"DROP INDEX {nombre}")
        set_state(conn, "schema_version", "73")
    olvidar_esquema()

    preparar_base()

    with db() as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)
        assert _INDICES_74.items() <= _indices(conn).items()
        for nombre, (sql, args) in _CONSULTAS_74.items():
            plan = " ".join(fila[-1] for fila in conn.execute(f"EXPLAIN QUERY PLAN {sql}", args))
            assert nombre in plan, (nombre, plan)
    assert list((db_path().parent / "backups").glob("pre-migracion-*-v73.db"))


def test_the_index_migration_runs_twice_and_tolerates_duplicate_catalog_rows():
    with db() as conn:
        for _ in range(2):  # a legacy duplicate: a UNIQUE index would refuse it
            conn.execute("INSERT INTO emu_catalog (tracker, torrent_id, name) VALUES ('emu', '7', 'GRUPO')")
        database._migrate_query_indexes(conn)
        database._migrate_query_indexes(conn)
        assert _INDICES_74.items() <= _indices(conn).items()
    _base_de_la_version_anterior()
    preparar_base()
    with db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM emu_catalog WHERE torrent_id = '7'").fetchone()[0] == 2


def test_the_best_match_index_keeps_picking_the_highest_confidence():
    with db() as conn:
        items = [_item(conn, "N/A") for _ in range(3)]
        peticion = conn.execute("INSERT INTO request_items (emu_id, title) VALUES ('1', 'X')").lastrowid
        for item, confianza, estado in zip(items, (0.4, 0.9, 0.9), ("Parcial", "Compatible", "No compatible")):
            conn.execute("INSERT INTO request_matches (library_item_id, request_item_id, status, confidence)"
                         " VALUES (?, ?, ?, ?)", (item, peticion, estado, confianza))
        mejor = conn.execute("SELECT library_item_id FROM request_matches WHERE request_item_id = ?"
                             " ORDER BY confidence DESC LIMIT 1", (peticion,)).fetchone()[0]
    assert mejor == items[1]  # on a tie, the oldest match, as without the index
