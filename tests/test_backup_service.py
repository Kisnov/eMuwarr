"""Tests for backup_service."""
from __future__ import annotations

import os
import sqlite3
import tarfile
from pathlib import Path

import pytest

from emuwarez_uploadrr.services.backup_service import (
    RESTORE_CONFIRMATION,
    create_config_backup,
    get_config_inventory,
    list_config_backups,
    restore_config_backup,
)


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    d = tmp_path / "config"
    d.mkdir()
    (d / "emuwarez_uploadrr.db").write_text("fake db")
    (d / "settings.json").write_text("{}")
    monkeypatch.setenv("CONFIG_DIR", str(d))
    return d


def test_get_config_inventory_exists(config_dir):
    result = get_config_inventory()
    assert result["exists"] is True
    assert result["total_size_bytes"] > 0
    names = [f["name"] for f in result["files"]]
    assert any("emuwarez_uploadrr.db" in n for n in names)


def test_get_config_inventory_no_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "nonexistent"))
    result = get_config_inventory()
    assert result["exists"] is False
    assert result["files"] == []


def test_create_backup_ok(config_dir):
    result = create_config_backup()
    assert result["ok"] is True
    assert Path(result["archive_path"]).exists()
    assert result["size_bytes"] > 0


def test_create_backup_no_secrets_by_default(config_dir):
    result = create_config_backup()
    assert result["include_secrets"] is False


def test_create_backup_include_secrets_requires_confirmation(config_dir):
    result = create_config_backup(include_secrets=True, confirmation=None)
    assert result["ok"] is False
    assert RESTORE_CONFIRMATION in result["error"]


def test_create_backup_include_secrets_with_confirmation(config_dir):
    result = create_config_backup(include_secrets=True, confirmation=RESTORE_CONFIRMATION)
    assert result["ok"] is True
    assert result["include_secrets"] is True


def test_list_config_backups(config_dir):
    create_config_backup()
    backups = list_config_backups()
    assert len(backups) >= 1
    for b in backups:
        assert "name" in b
        assert "size_bytes" in b
        assert "created_at" in b


def test_backups_are_listed_newest_first_whatever_their_name(config_dir):
    folder = config_dir / "backups"
    folder.mkdir(exist_ok=True)
    names = ["emuwarez_config_20260103_000000.tar.gz", "emuwarez_config_auto_20260102_000000.tar.gz",
             "emuwarez_config_20260101_000000.tar.gz"]
    for age, name in enumerate(names):
        (folder / name).write_bytes(b"x")
        os.utime(folder / name, (1_800_000_000 - age, 1_800_000_000 - age))
    assert [b["name"] for b in list_config_backups()] == names


def test_restore_config_backup_dry_run(config_dir):
    create_result = create_config_backup()
    archive = create_result["archive_path"]
    result = restore_config_backup(archive, dry_run=True)
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["action"] == "preview"
    assert result["files_in_archive"] > 0


def test_restore_config_backup_requires_confirmation(config_dir):
    create_result = create_config_backup()
    archive = create_result["archive_path"]
    result = restore_config_backup(archive, dry_run=False, apply=True, confirmation="WRONG")
    assert result["ok"] is False
    assert RESTORE_CONFIRMATION in result["error"]


def test_restore_config_backup_not_found(config_dir):
    result = restore_config_backup("/nonexistent/path.tar.gz")
    assert result["ok"] is False
    assert "no encontrado" in result["error"].lower()


def test_la_copia_de_una_base_en_uso_se_puede_abrir(tmp_path, monkeypatch):
    """Con la app escribiendo, copiar el .db, el -wal y el -shm por separado
    daba copias rotas. La copia lleva una instantánea, sin -wal ni -shm."""
    import sqlite3
    import threading

    from emuwarez_uploadrr.database import connect

    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setenv("CONFIG_DIR", str(config))
    db = config / "emuwarez_uploadrr.db"
    conn = connect(db)
    conn.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, pad TEXT)")
    conn.commit()
    conn.close()

    parar = threading.Event()
    escritas = threading.Event()

    def escribir():
        conn = connect(db)
        # The .db itself changes at almost every commit, not once every 1,000 pages: with a database this small, copying
        # the files one by one would otherwise rarely meet a checkpoint and the test would not notice it.
        conn.execute("PRAGMA wal_autocheckpoint = 10")
        vuelta = 0
        while not parar.is_set():
            # Past 20,000 rows each round also drops the 50 oldest: the pages keep being split, freed and reused (an UPDATE
            # in place would not show a torn copy), but the database stays at a few MB instead of growing without a limit.
            conn.executemany("INSERT INTO t(pad) VALUES (?)", [("x" * 300,)] * 50)
            if vuelta >= 400:
                conn.execute("DELETE FROM t WHERE id <= ?", ((vuelta - 399) * 50,))
            conn.commit()
            vuelta += 1
            escritas.set()
        conn.close()

    hilo = threading.Thread(target=escribir)
    hilo.start()
    try:
        assert escritas.wait(10)
        maximos = []
        for i in range(12):
            result = create_config_backup()
            assert hilo.is_alive(), "the writer died: the database was not in use"
            destino = tmp_path / f"restaurada{i}"
            with tarfile.open(result["archive_path"]) as tar:
                assert tar.getnames() == ["emuwarez_uploadrr.db"]
                tar.extractall(destino, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
            copia = sqlite3.connect(destino / "emuwarez_uploadrr.db")
            assert copia.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            filas, minimo, maximo = copia.execute("SELECT count(*), min(id), max(id) FROM t").fetchone()
            assert filas == maximo - minimo + 1 > 0
            # Whole rounds only: a commit is in the copy entirely or not at all.
            assert filas % 50 == 0 and filas <= 20_000
            maximos.append(maximo)
            copia.close()
        assert maximos[-1] > maximos[0]
    finally:
        parar.set()
        hilo.join()


def test_una_base_que_desaparece_no_se_copia_vacia(tmp_path):
    from emuwarez_uploadrr.services.backup_service import _add_db_snapshot
    db = tmp_path / "emuwarez_uploadrr.db"
    with tarfile.open(tmp_path / "c.tar.gz", "w:gz") as tar, pytest.raises(sqlite3.OperationalError):
        _add_db_snapshot(tar, db, db.name)
    assert not db.exists()
