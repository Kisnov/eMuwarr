"""Los backups y la copia de antes de migrar se guardan solo legibles por su dueño (0600).

INFRA-9 de la revisión de 2026-10-31.
"""
from __future__ import annotations

import datetime
import os
import sqlite3
import stat
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from emuwarez_uploadrr.database import connect, db_path, init_db
from emuwarez_uploadrr.services import backup_service as bs

solo_posix = pytest.mark.skipif(os.name == "nt", reason="los permisos 0600 son de POSIX")


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    d = tmp_path / "config"
    d.mkdir()
    (d / "emuwarez_uploadrr.db").write_text("fake db")
    (d / "settings.json").write_text("{}")
    monkeypatch.setenv("CONFIG_DIR", str(d))
    return d


@solo_posix
@pytest.mark.parametrize("con_claves", [False, True])
def test_el_backup_nace_solo_legible_por_su_dueno(config_dir, con_claves):
    old = os.umask(0)  # sin umask que lo recorte: el modo es cosa del código
    try:
        r = bs.create_config_backup(include_secrets=con_claves, confirmation=bs.RESTORE_CONFIRMATION if con_claves else None)
    finally:
        os.umask(old)
    assert r["ok"]
    assert stat.S_IMODE(os.stat(r["archive_path"]).st_mode) == 0o600


@solo_posix
def test_un_backup_que_ya_existia_con_otro_modo_tambien_acaba_en_0600(config_dir, monkeypatch):
    class Reloj:
        @staticmethod
        def now():
            return datetime.datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(bs, "datetime", SimpleNamespace(datetime=Reloj))
    destino = bs._get_backup_dir() / "emuwarez_config_20260102_030405.tar.gz"
    destino.write_bytes(b"viejo")
    destino.chmod(0o644)

    r = bs.create_config_backup()

    assert Path(r["archive_path"]) == destino
    assert stat.S_IMODE(os.stat(destino).st_mode) == 0o600
    assert tarfile.is_tarfile(str(destino))


@solo_posix
def test_la_copia_antes_de_migrar_tambien_va_en_0600(isolated_db):
    from emuwarez_uploadrr.database import SCHEMA_VERSION, olvidar_esquema, preparar_base, set_state
    olvidar_esquema()
    c = connect(db_path())
    init_db(c)
    set_state(c, "schema_version", str(SCHEMA_VERSION - 1))
    c.commit()
    c.close()
    olvidar_esquema()

    preparar_base()

    copias = list((db_path().parent / "backups").glob("pre-migracion-*.db"))
    assert len(copias) == 1
    assert stat.S_IMODE(os.stat(copias[0]).st_mode) == 0o600


class _ConexionEspia:
    """Una conexión que avisa justo antes del VACUUM INTO y deja que corra (o falle) a voluntad."""

    def __init__(self, real, antes_del_vacuum):
        self.real, self.antes_del_vacuum = real, antes_del_vacuum

    def execute(self, sql, *args):
        if sql.startswith("VACUUM INTO"):
            self.antes_del_vacuum(args[0][0])
        return self.real.execute(sql, *args)

    def commit(self):
        self.real.commit()


@pytest.fixture
def copia_previa(isolated_db, monkeypatch):
    from emuwarez_uploadrr import database
    c = connect(db_path())
    init_db(c)
    database.set_state(c, "schema_version", "44")
    c.commit()

    class Reloj(datetime.datetime):
        @classmethod
        def now(cls):
            return cls(2026, 1, 2, 3, 4, 5)

    monkeypatch.setattr(database, "datetime", SimpleNamespace(datetime=Reloj))
    try:
        yield c, db_path().parent / "backups" / "pre-migracion-20260102_030405-v44.db"
    finally:
        c.close()


@solo_posix
def test_la_copia_previa_ya_es_0600_mientras_se_escribe(copia_previa):
    """El parcial es privado desde el principio y la copia no se anuncia hasta estar lista."""
    from contextlib import closing
    from emuwarez_uploadrr.database import _copia_antes_de_migrar
    c, copia = copia_previa
    modos = []

    def antes_del_vacuum(ruta):
        parcial = Path(ruta)
        assert parcial.parent == copia.parent and parcial.name.startswith(".") and parcial.suffix == ".part"
        assert not copia.exists()
        modos.append(stat.S_IMODE(parcial.stat().st_mode))

    old = os.umask(0)
    try:
        assert _copia_antes_de_migrar(_ConexionEspia(c, antes_del_vacuum), 44)
    finally:
        os.umask(old)
    assert modos == [0o600]
    assert stat.S_IMODE(copia.stat().st_mode) == 0o600
    assert list(copia.parent.iterdir()) == [copia]
    with closing(sqlite3.connect(copia)) as guardada:
        assert guardada.execute("SELECT value FROM app_state WHERE key = 'schema_version'").fetchone() == ("44",)


def test_si_el_vacuum_falla_no_queda_una_copia_vacia(copia_previa):
    from emuwarez_uploadrr.database import _copia_antes_de_migrar
    c, copia = copia_previa

    def falla(ruta):
        Path(ruta).write_bytes(b"partial snapshot")
        raise sqlite3.OperationalError("database or disk is full")

    assert not _copia_antes_de_migrar(_ConexionEspia(c, falla), 44)
    assert list(copia.parent.iterdir()) == []


@pytest.mark.parametrize("estado", ["vacia", "rota", "otra_version"])
def test_copia_con_el_mismo_nombre_debe_ser_valida_y_de_su_version(copia_previa, estado):
    from contextlib import closing
    from emuwarez_uploadrr.database import _copia_antes_de_migrar
    c, copia = copia_previa
    copia.parent.mkdir()
    if estado == "otra_version":
        with closing(sqlite3.connect(copia)) as anterior:
            anterior.executescript("CREATE TABLE app_state(key, value); "
                                   "INSERT INTO app_state VALUES ('schema_version', '43');")
    else:
        copia.write_bytes(b"" if estado == "vacia" else b"incomplete snapshot")

    assert _copia_antes_de_migrar(c, 44)
    assert list(copia.parent.iterdir()) == [copia]
    with closing(sqlite3.connect(copia)) as nueva:
        assert nueva.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert nueva.execute("SELECT value FROM app_state WHERE key = 'schema_version'").fetchone() == ("44",)

    from emuwarez_uploadrr.database import set_state

    set_state(c, "marker", "new data in the same second")
    assert _copia_antes_de_migrar(c, 44)
    siguiente = copia.with_name(copia.name.replace("-v44", "_0001-v44"))
    assert sorted(copia.parent.iterdir()) == [copia, siguiente]
    with closing(sqlite3.connect(copia)) as guardada, closing(sqlite3.connect(siguiente)) as reciente:
        assert guardada.execute("SELECT value FROM app_state WHERE key = 'marker'").fetchone() is None
        assert reciente.execute("SELECT value FROM app_state WHERE key = 'marker'").fetchone() == (
            "new data in the same second",)


def test_rotation_preserves_the_earliest_valid_schema_71_snapshot(copia_previa, monkeypatch):
    from contextlib import closing
    from emuwarez_uploadrr import database

    conn, example = copia_previa
    backups = example.parent
    backups.mkdir()
    invalid = backups / "pre-migracion-20260102_030404-v71.db"
    invalid.write_bytes(b"incomplete snapshot from an earlier second")
    timestamp = datetime.datetime(2026, 1, 2, 3, 4, 5)
    earliest = backups / "pre-migracion-20260102_030405-v71.db"
    monkeypatch.setattr(database, "datetime", SimpleNamespace(datetime=SimpleNamespace(now=lambda: timestamp)))

    database.set_state(conn, "schema_version", "71")
    database.set_state(conn, "snapshot_marker", "original")
    assert database._copia_antes_de_migrar(conn, 71)
    assert invalid.exists()  # No deletion except through ordinary retention.

    for second in range(6, 12):
        timestamp = timestamp.replace(second=second)
        database.set_state(conn, "snapshot_marker", f"later-{second}")
        assert database._copia_antes_de_migrar(conn, 71)

    assert not invalid.exists()
    assert earliest.exists()
    with closing(sqlite3.connect(earliest)) as snapshot:
        assert snapshot.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert database._version_guardada(snapshot) == 71
        assert snapshot.execute("SELECT value FROM app_state WHERE key = 'snapshot_marker'").fetchone() == ("original",)


def test_rotation_preserves_first_snapshot_after_the_clock_moves_back(copia_previa, monkeypatch):
    from contextlib import closing
    from emuwarez_uploadrr import database

    conn, example = copia_previa
    backups = example.parent
    stamp = datetime.datetime(2026, 1, 10, 3, 4, 5)
    monkeypatch.setattr(database, "datetime", SimpleNamespace(datetime=SimpleNamespace(now=lambda: stamp)))
    database.set_state(conn, "schema_version", "71")
    database.set_state(conn, "snapshot_marker", "first")
    assert database._copia_antes_de_migrar(conn, 71)
    [first] = list(backups.glob("pre-migracion-*-v71.db"))

    for day in (2, 11, 12, 13, 14):
        stamp = stamp.replace(day=day)
        database.set_state(conn, "snapshot_marker", f"retry-{day}")
        assert database._copia_antes_de_migrar(conn, 71)
        if day == 2:
            [retry] = (path for path in backups.glob("pre-migracion-*-v71.db") if path != first)
            with closing(sqlite3.connect(retry)) as snapshot:
                assert snapshot.execute("SELECT value FROM app_state WHERE key = 'snapshot_marker'").fetchone() == (
                    "retry-2",)

    assert first.is_file()
    with closing(sqlite3.connect(first)) as snapshot:
        assert snapshot.execute("SELECT value FROM app_state WHERE key = 'snapshot_marker'").fetchone() == ("first",)


def test_rotation_orders_retry_suffixes_numerically(copia_previa):
    from emuwarez_uploadrr import database

    conn, first = copia_previa
    assert database._copia_antes_de_migrar(conn, 44)
    near_boundary = first.with_name(first.name.replace("-v44", "_9999-v44"))
    near_boundary.write_bytes(first.read_bytes())

    for _ in range(3):
        assert database._copia_antes_de_migrar(conn, 44)

    retained = {path.name for path in first.parent.glob("pre-migracion-*-v44.db")}
    assert retained == {first.name, *(first.name.replace("-v44", f"_{n}-v44") for n in range(10000, 10003))}


def test_no_se_publica_una_copia_con_la_version_incorrecta(copia_previa):
    from emuwarez_uploadrr.database import _copia_antes_de_migrar
    c, copia = copia_previa
    assert not _copia_antes_de_migrar(c, 43)
    assert list(copia.parent.iterdir()) == []


def test_si_falla_publicar_la_copia_no_quedan_parciales(copia_previa, monkeypatch):
    from emuwarez_uploadrr import database
    c, copia = copia_previa

    def falla(origen, destino):
        assert origen.exists() and destino == copia and not destino.exists()
        raise OSError("the snapshot could not be renamed")

    monkeypatch.setattr(database.os, "replace", falla)
    assert not database._copia_antes_de_migrar(c, 44)
    assert list(copia.parent.iterdir()) == []


@solo_posix
def test_la_base_viva_nace_solo_legible_por_su_dueno(tmp_path):
    """The live database holds every key, like a backup with keys: 0600 whatever the umask, -wal and -shm too."""
    ruta = tmp_path / "emuwarez_uploadrr.db"
    old = os.umask(0o022)
    try:
        conn = connect(ruta)
        try:
            init_db(conn)
            conn.commit()
            for fichero in (ruta, Path(f"{ruta}-wal"), Path(f"{ruta}-shm")):
                assert fichero.exists(), fichero
                assert stat.S_IMODE(fichero.stat().st_mode) == 0o600, fichero
        finally:
            conn.close()
    finally:
        os.umask(old)


@solo_posix
def test_una_base_que_ya_era_legible_por_todos_se_cierra_al_abrirla(tmp_path):
    """An install from before this keeps its 0644 database, -wal and -shm until the next connection fixes them."""
    ruta = tmp_path / "emuwarez_uploadrr.db"
    conn = connect(ruta)
    init_db(conn)
    conn.commit()
    try:
        ficheros = (ruta, Path(f"{ruta}-wal"), Path(f"{ruta}-shm"))
        for fichero in ficheros:
            os.chmod(fichero, 0o644)
        connect(ruta).close()
        assert [stat.S_IMODE(f.stat().st_mode) for f in ficheros] == [0o600] * 3
    finally:
        conn.close()


def test_sin_permisos_que_cambiar_la_base_abre_igual(tmp_path, monkeypatch):
    """A filesystem that refuses chmod (some NAS shares) must not stop the app from opening its database."""
    def falla(*_a, **_k):
        raise PermissionError("chmod no soportado")
    monkeypatch.setattr(os, "chmod", falla)
    conn = connect(tmp_path / "emuwarez_uploadrr.db")
    try:
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    finally:
        conn.close()


@solo_posix
def test_sin_permisos_que_cambiar_la_base_avisa_una_vez_por_fichero(tmp_path, monkeypatch, caplog):
    """The database stays open, but the refused change is logged: once per file and process, not on every connection."""
    import errno
    import logging
    from emuwarez_uploadrr import database
    ruta = tmp_path / "emuwarez_uploadrr.db"
    connect(ruta).close()
    os.chmod(ruta, 0o644)

    def falla(*_a, **_k):
        raise PermissionError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(os, "chmod", falla)
    monkeypatch.setattr(database, "_sin_permisos_avisados", set())
    with caplog.at_level(logging.WARNING, logger="emuwarez_uploadrr.database"):
        for _ in range(3):
            conn = connect(ruta)
            assert conn.execute("SELECT 1").fetchone()[0] == 1
            conn.close()
    avisos = [r.getMessage() for r in caplog.records if r.name == "emuwarez_uploadrr.database"]
    assert avisos == [f"No se pudieron restringir al dueño los permisos de {ruta} (Operation not permitted): otros "
                      "usuarios del sistema podrían leerlo"]


@solo_posix
def test_un_fichero_que_desaparece_entre_el_stat_y_el_chmod_no_avisa(tmp_path, monkeypatch, caplog):
    """SQLite drops -wal/-shm when the last connection closes: one gone since the stat needs no change and no warning."""
    import errno
    import logging
    from emuwarez_uploadrr import database
    ruta = tmp_path / "emuwarez_uploadrr.db"
    connect(ruta).close()
    os.chmod(ruta, 0o644)

    def desaparece(*_a, **_k):
        raise FileNotFoundError(errno.ENOENT, "No such file or directory")
    monkeypatch.setattr(os, "chmod", desaparece)
    monkeypatch.setattr(database, "_sin_permisos_avisados", set())
    with caplog.at_level(logging.WARNING, logger="emuwarez_uploadrr.database"):
        database._solo_para_el_dueno(str(ruta))
    assert [r for r in caplog.records if r.name == "emuwarez_uploadrr.database"] == []
    assert database._sin_permisos_avisados == set()
