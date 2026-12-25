"""Restaurar una copia: solo por nombre, sin salirse de la carpeta y sin una base más nueva.

F8 de la revisión de 2026-10-31.
"""
from __future__ import annotations

import contextlib
import datetime
import gzip
import io
import os
import shutil
import sqlite3
import tarfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from emuwarez_uploadrr.database import SCHEMA_VERSION, db, get_state, olvidar_esquema, set_state
from emuwarez_uploadrr.services import backup_service
from emuwarez_uploadrr.services.backup_service import (
    RESTORE_CONFIRMATION,
    create_config_backup,
    restore_config_backup,
)
from tests.segundo_plano import lanzar


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    d = tmp_path / "config"
    d.mkdir()
    monkeypatch.setenv("CONFIG_DIR", str(d))
    olvidar_esquema()
    with db() as conn:
        set_state(conn, "marca", "antes")
    return d


def _tar_malo(ruta, miembro: tarfile.TarInfo, datos: bytes = b"x") -> str:
    with tarfile.open(ruta, "w:gz") as tar:
        tar.addfile(miembro, io.BytesIO(datos))
    return str(ruta)


def _marca(cfg) -> str | None:
    conn = sqlite3.connect(str(cfg / "emuwarez_uploadrr.db"))
    try:
        fila = conn.execute("SELECT value FROM app_state WHERE key = 'marca'").fetchone()
        return fila[0] if fila else None
    finally:
        conn.close()


def _aplicar(archivo: str) -> dict:
    return restore_config_backup(archivo, dry_run=False, apply=True, confirmation=RESTORE_CONFIRMATION)


# ---------------------------------------------------------------------------
# Un miembro que se sale de la carpeta no se extrae
# ---------------------------------------------------------------------------

def test_un_miembro_con_barras_dobles_no_escribe_fuera(cfg, tmp_path):
    info = tarfile.TarInfo("../escapado.txt")
    info.size = 1
    archivo = _tar_malo(tmp_path / "malo.tar.gz", info)

    r = _aplicar(archivo)

    assert r["ok"] is False and "no es segura" in r["error"]
    assert not (tmp_path / "escapado.txt").exists()
    assert _marca(cfg) == "antes"


def test_un_enlace_que_apunta_fuera_no_se_extrae(cfg, tmp_path):
    info = tarfile.TarInfo("enlace")
    info.type = tarfile.SYMTYPE
    info.linkname = "../fuera"
    archivo = _tar_malo(tmp_path / "malo.tar.gz", info, b"")

    r = _aplicar(archivo)

    assert r["ok"] is False and "no es segura" in r["error"]
    assert not (cfg / "enlace").exists() and not (cfg / "enlace").is_symlink()


def test_la_previsualizacion_tambien_avisa(cfg, tmp_path):
    info = tarfile.TarInfo("../escapado.txt")
    info.size = 1
    archivo = _tar_malo(tmp_path / "malo.tar.gz", info)

    r = restore_config_backup(archivo, dry_run=True)

    assert r["ok"] is False and "no es segura" in r["error"]


def test_un_miembro_malo_tras_la_base_no_deja_la_base_cambiada(cfg, tmp_path):
    """La base se coloca primero: sin mirar todo antes, un rechazo tardío dejaba la instalación a medias."""
    bueno = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    malo = tmp_path / "mezcla.tar.gz"
    with tarfile.open(bueno, "r:gz") as origen, tarfile.open(malo, "w:gz") as destino:
        for m in origen.getmembers():
            destino.addfile(m, origen.extractfile(m) if m.isfile() else None)
        info = tarfile.TarInfo("../escapado.txt")
        info.size = 1
        destino.addfile(info, io.BytesIO(b"x"))

    r = _aplicar(str(malo))

    assert r["ok"] is False
    assert _marca(cfg) == "despues"
    assert not (tmp_path / "escapado.txt").exists()


def _base_en_bytes(cfg, tmp_path, version: int | None = None, marca: str | None = None) -> bytes:
    """Una copia de la base viva, con otro esquema y/u otra marca."""
    copia = tmp_path / f"base-{version}-{marca}.db"
    conn = sqlite3.connect(str(cfg / "emuwarez_uploadrr.db"))
    dst = sqlite3.connect(str(copia))
    conn.backup(dst)
    conn.close()
    if version is not None:
        dst.execute("UPDATE app_state SET value = ? WHERE key = 'schema_version'", (str(version),))
    if marca is not None:
        dst.execute("UPDATE app_state SET value = ? WHERE key = 'marca'", (marca,))
    dst.commit()
    dst.close()
    return copia.read_bytes()


def _anadir(tar: tarfile.TarFile, nombre: str, datos: bytes = b"x", tipo=tarfile.REGTYPE, enlace: str = "") -> None:
    info = tarfile.TarInfo(nombre)
    info.type = tipo
    info.linkname = enlace
    info.size = len(datos) if tipo == tarfile.REGTYPE else 0
    tar.addfile(info, io.BytesIO(datos) if tipo == tarfile.REGTYPE else None)


def test_una_segunda_base_con_otro_esquema_no_se_cuela(cfg, tmp_path):
    """El esquema se miraba en la primera: la segunda, más nueva, se colocaba sin mirarla."""
    archivo = tmp_path / "doble.tar.gz"
    with tarfile.open(archivo, "w:gz") as tar:
        _anadir(tar, "emuwarez_uploadrr.db", _base_en_bytes(cfg, tmp_path, marca="una"))
        _anadir(tar, "emuwarez_uploadrr.db", _base_en_bytes(cfg, tmp_path, version=SCHEMA_VERSION + 1, marca="dos"))

    r = _aplicar(str(archivo))

    assert r["ok"] is False and "repite" in r["error"]
    assert _marca(cfg) == "antes"
    with db() as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)


def test_la_base_que_es_un_enlace_no_se_restaura(cfg, tmp_path):
    archivo = tmp_path / "enlace.tar.gz"
    with tarfile.open(archivo, "w:gz") as tar:
        _anadir(tar, "emuwarez_uploadrr.db", tipo=tarfile.SYMTYPE, enlace="otra.db")

    r = _aplicar(str(archivo))

    assert r["ok"] is False and "no es un fichero normal" in r["error"]
    assert not (cfg / "emuwarez_uploadrr.db").is_symlink()
    assert _marca(cfg) == "antes"


def test_un_fichero_que_a_la_vez_es_carpeta_se_rechaza_antes_de_tocar_la_base(cfg, tmp_path):
    """La extracción fallaba al crear el hijo, con la base ya cambiada: una restauración a medias."""
    archivo = tmp_path / "choque.tar.gz"
    with tarfile.open(archivo, "w:gz") as tar:
        _anadir(tar, "emuwarez_uploadrr.db", _base_en_bytes(cfg, tmp_path, marca="otra"))
        _anadir(tar, "settings.json", b"{}")
        _anadir(tar, "settings.json/hijo", b"x")

    r = _aplicar(str(archivo))

    assert r["ok"] is False and "a la vez un fichero y una carpeta" in r["error"]
    assert _marca(cfg) == "antes"
    assert not (cfg / "settings.json").exists()


def test_una_carpeta_con_ficheros_dentro_no_es_un_choque(cfg, tmp_path):
    archivo = tmp_path / "bien.tar.gz"
    with tarfile.open(archivo, "w:gz") as tar:
        _anadir(tar, "emuwarez_uploadrr.db", _base_en_bytes(cfg, tmp_path, marca="otra"))
        _anadir(tar, "Uploadrr", tipo=tarfile.DIRTYPE)
        _anadir(tar, "Uploadrr/data/a.txt", b"a")
        _anadir(tar, "Uploadrr/data/b.txt", b"b")

    r = _aplicar(str(archivo))

    assert r["ok"] is True, r
    assert _marca(cfg) == "otra"
    assert (cfg / "Uploadrr" / "data" / "b.txt").read_text() == "b"


# ---------------------------------------------------------------------------
# Una copia con la base de un esquema más nuevo
# ---------------------------------------------------------------------------

def _copia_de_esquema(cfg, tmp_path, version: int) -> str:
    conn = sqlite3.connect(str(cfg / "emuwarez_uploadrr.db"))
    try:
        conn.execute("UPDATE app_state SET value = ? WHERE key = 'schema_version'", (str(version),))
        conn.commit()
    finally:
        conn.close()
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    conn = sqlite3.connect(str(cfg / "emuwarez_uploadrr.db"))
    try:
        conn.execute("UPDATE app_state SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),))
        conn.execute("UPDATE app_state SET value = 'despues' WHERE key = 'marca'")
        conn.commit()
    finally:
        conn.close()
    return archivo


def test_una_copia_de_un_esquema_mas_nuevo_no_se_restaura(cfg, tmp_path):
    """Restaurarla dejaba toda petición en 503: la base no la abre este código."""
    archivo = _copia_de_esquema(cfg, tmp_path, SCHEMA_VERSION + 1)

    r = _aplicar(archivo)

    assert r["ok"] is False and "más nueva" in r["error"] and str(SCHEMA_VERSION + 1) in r["error"]
    assert _marca(cfg) == "despues"
    with db() as conn:
        assert get_state(conn, "schema_version") == str(SCHEMA_VERSION)


def test_la_previsualizacion_de_una_copia_mas_nueva_tambien_avisa(cfg, tmp_path):
    archivo = _copia_de_esquema(cfg, tmp_path, SCHEMA_VERSION + 1)
    r = restore_config_backup(archivo, dry_run=True)
    assert r["ok"] is False and "más nueva" in r["error"]


@pytest.mark.parametrize("delta", [0, -1])
def test_una_copia_del_esquema_actual_o_anterior_si_se_restaura(cfg, tmp_path, delta):
    archivo = _copia_de_esquema(cfg, tmp_path, SCHEMA_VERSION + delta)

    r = _aplicar(archivo)

    assert r["ok"] is True, r
    assert _marca(cfg) == "antes"


def test_una_copia_sin_base_se_restaura_y_deja_la_actual(cfg, tmp_path):
    info = tarfile.TarInfo("settings.json")
    info.size = 2
    archivo = _tar_malo(tmp_path / "sin-base.tar.gz", info, b"{}")

    r = _aplicar(archivo)

    assert r["ok"] is True, r
    assert (cfg / "settings.json").read_text() == "{}"
    assert _marca(cfg) == "antes"


def test_una_copia_cuya_base_no_es_sqlite_no_se_confunde_con_una_mas_nueva(tmp_path, monkeypatch):
    d = tmp_path / "config"
    d.mkdir()
    (d / "emuwarez_uploadrr.db").write_text("no es una base")
    monkeypatch.setenv("CONFIG_DIR", str(d))
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]

    r = _aplicar(archivo)

    assert r["ok"] is True, r


# ---------------------------------------------------------------------------
# La API: por nombre, no por ruta
# ---------------------------------------------------------------------------

def _crear_copia_por_api(client, auth_headers) -> str:
    run = lanzar(client, auth_headers, "/api/maintenance/backup", json={})
    assert run["result"]["ok"], run
    return run["result"]["archive_name"]


def test_la_api_restaura_una_copia_por_su_nombre(client, auth_headers):
    nombre = _crear_copia_por_api(client, auth_headers)

    previa = client.post("/api/maintenance/restore", json={"backup_name": nombre}, headers=auth_headers).json()
    assert previa["ok"] is True and previa["action"] == "preview"

    real = client.post(
        "/api/maintenance/restore",
        json={"backup_name": nombre, "dry_run": False, "apply": True, "confirmation": RESTORE_CONFIRMATION},
        headers=auth_headers,
    ).json()
    assert real["ok"] is True and real["action"] == "restored"


def test_restaurar_cierra_las_sesiones_y_conserva_la_contrasena_actual(client, auth_headers):
    """A token revoked by a password change, and the old password, must not come back with last night's copy."""
    vieja, nueva = "TestPass1!secret", "OtraClave2!segura"
    filtrado = client.post("/api/auth/login", json={"username": "testadmin", "password": vieja}).json()["token"]
    nombre = _crear_copia_por_api(client, auth_headers)
    cambio = client.post("/api/auth/change-credentials",
                         json={"current_password": vieja, "new_password": nueva}, headers=auth_headers)
    assert cambio.status_code == 200, cambio.text
    filtrado_h = {"Authorization": f"Bearer {filtrado}"}
    assert client.get("/api/auth/me", headers=filtrado_h).status_code == 401

    real = client.post(
        "/api/maintenance/restore",
        json={"backup_name": nombre, "dry_run": False, "apply": True, "confirmation": RESTORE_CONFIRMATION},
        headers=auth_headers,
    ).json()

    assert real["ok"] is True, real
    assert real["sesiones_cerradas"] is True
    assert "vuelve a iniciar sesión" in real["message"]
    assert client.get("/api/auth/me", headers=filtrado_h).status_code == 401
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 401  # the admin logs in again too
    assert client.post("/api/auth/login", json={"username": "testadmin", "password": vieja}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "testadmin", "password": nueva}).status_code == 200


def test_en_una_instalacion_sin_admin_la_copia_trae_sus_usuarios(cfg, tmp_path):
    from emuwarez_uploadrr.web.services.auth_service import authenticate, create_user
    with db() as conn:
        create_user(conn, "ana", "Clave1!claveclave")
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        conn.execute("DELETE FROM users")

    assert _aplicar(archivo)["ok"] is True

    with db() as conn:
        assert authenticate(conn, "ana", "Clave1!claveclave")["username"] == "ana"


def test_restaurar_no_repite_la_limpieza_de_enlaces_que_traia_la_copia(cfg, tmp_path, monkeypatch):
    """A link the copy still had to remove may be seeded again since, by an upload the copy does not know."""
    from emuwarez_uploadrr.database import get_json_state, set_json_state
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_POR_QUITAR
    subidas = tmp_path / "subidas"
    subidas.mkdir()
    enlace = subidas / "Peli.mkv"
    enlace.write_bytes(b"x")
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(subidas))
    with db() as conn:
        set_json_state(conn, ENLACES_POR_QUITAR, {"quitar": [str(enlace)], "siembra": []})
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]

    assert _aplicar(archivo)["ok"] is True

    assert enlace.exists()
    with db() as conn:
        assert get_json_state(conn, ENLACES_POR_QUITAR) is None


def test_una_clave_cambiada_mientras_se_restaura_no_se_pierde(cfg, tmp_path, monkeypatch):
    """The live users are read before the database is published: a password changed in between aborts the restore."""
    from emuwarez_uploadrr.services import backup_service as bs
    from emuwarez_uploadrr.web.services.auth_service import AuthError, authenticate, create_user, update_password
    with db() as conn:
        ana = create_user(conn, "ana", "Clave1!claveclave")
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "viva")
    colocar = bs._colocar_base

    def cambia_la_clave_antes(*args, **kwargs):
        with db() as conn:
            update_password(conn, ana, "Nueva2!claveclave")
        return colocar(*args, **kwargs)

    monkeypatch.setattr(bs, "_colocar_base", cambia_la_clave_antes)
    resultado = _aplicar(archivo)

    assert resultado["ok"] is False and "un usuario cambió" in resultado["error"]
    assert _marca(cfg) == "viva"
    with db() as conn:
        assert authenticate(conn, "ana", "Nueva2!claveclave")["username"] == "ana"
        with pytest.raises(AuthError):
            authenticate(conn, "ana", "Clave1!claveclave")


def test_la_api_ya_no_acepta_una_ruta(client, auth_headers):
    resp = client.post("/api/maintenance/restore", json={"backup_path": "/tmp/x.tar.gz"}, headers=auth_headers)
    assert resp.status_code == 422


def test_la_api_no_sale_de_la_carpeta_de_copias(client, auth_headers, isolated_db):
    # Un tar válido fuera de backups/, con un nombre que cumple el patrón.
    fuera = isolated_db / "emuwarez_config_fuera.tar.gz"
    with tarfile.open(fuera, "w:gz") as tar:
        info = tarfile.TarInfo("settings.json")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"{}"))

    for nombre in (str(fuera), "../emuwarez_config_fuera.tar.gz", "..\\emuwarez_config_fuera.tar.gz",
                   "/etc/passwd", "otra.tar.gz", "emuwarez_config_no_existe.tar.gz"):
        r = client.post("/api/maintenance/restore", json={"backup_name": nombre}, headers=auth_headers).json()
        assert r["ok"] is False and "no encontrado" in r["error"].lower(), nombre


def test_resolver_copia_solo_devuelve_las_de_la_carpeta(cfg, tmp_path):
    from emuwarez_uploadrr.services.backup_service import resolver_copia

    nombre = create_config_backup()["archive_name"]
    assert resolver_copia(nombre) == cfg / "backups" / nombre
    assert resolver_copia("../" + nombre) is None
    assert resolver_copia(nombre + "\x00") is None
    assert resolver_copia("pre-migracion-1-v1.db") is None


@pytest.mark.parametrize("nombre", ["./emuwarez_uploadrr.db", "x/../emuwarez_uploadrr.db", "/emuwarez_uploadrr.db", "a//b.txt"])
def test_un_nombre_no_canonico_se_rechaza_sin_tocar_la_base(cfg, tmp_path, nombre):
    """«./emuwarez_uploadrr.db» se saltaba la comprobación del esquema y caía encima de la base."""
    info = tarfile.TarInfo(nombre)
    info.size = 1
    archivo = _tar_malo(tmp_path / "malo.tar.gz", info)

    r = _aplicar(archivo)

    assert r["ok"] is False and "canónico" in r["error"]
    assert _marca(cfg) == "antes"


def test_resolver_copia_no_sigue_un_enlace(cfg, tmp_path):
    from emuwarez_uploadrr.services.backup_service import resolver_copia

    fuera = tmp_path / "fuera.tar.gz"
    fuera.write_bytes(b"x")
    (cfg / "backups").mkdir(exist_ok=True)
    (cfg / "backups" / "emuwarez_config_enlace.tar.gz").symlink_to(fuera)
    assert resolver_copia("emuwarez_config_enlace.tar.gz") is None


def test_una_base_que_no_es_sqlite_no_pisa_una_que_si_lo_es(cfg, tmp_path):
    """_colocar_base la copiaría en crudo encima de la base viva, sin copia previa."""
    info = tarfile.TarInfo("emuwarez_uploadrr.db")
    datos = b"esto no es una base"
    info.size = len(datos)
    archivo = _tar_malo(tmp_path / "malo.tar.gz", info, datos)

    assert restore_config_backup(archivo, dry_run=True)["ok"] is False
    r = _aplicar(archivo)

    assert r["ok"] is False and "no es una base SQLite" in r["error"]
    assert _marca(cfg) == "antes"


def test_una_base_sqlite_truncada_se_rechaza(cfg, tmp_path):
    from emuwarez_uploadrr.database import db_path
    entera = open(db_path(), "rb").read()
    info = tarfile.TarInfo("emuwarez_uploadrr.db")
    datos = entera[: len(entera) // 2]
    info.size = len(datos)
    archivo = _tar_malo(tmp_path / "malo.tar.gz", info, datos)

    r = _aplicar(archivo)

    assert r["ok"] is False and "dañada" in r["error"]
    assert _marca(cfg) == "antes"


def _otra_sqlite(tmp_path, *sentencias: str) -> bytes:
    ruta = tmp_path / "otra.db"
    conn = sqlite3.connect(str(ruta))
    for sentencia in sentencias:
        conn.execute(sentencia)
    conn.commit()
    conn.close()
    return ruta.read_bytes()


def test_la_base_de_otra_aplicacion_se_rechaza(cfg, tmp_path):
    """Sin app_state pasaba: se colocaba y volvía el asistente inicial, o fallaba con «no such table: settings»."""
    info = tarfile.TarInfo("emuwarez_uploadrr.db")
    datos = _otra_sqlite(tmp_path, "CREATE TABLE notas (id INTEGER, texto TEXT)")
    info.size = len(datos)
    archivo = _tar_malo(tmp_path / "ajena.tar.gz", info, datos)

    assert "no es un backup de esta aplicación" in restore_config_backup(archivo, dry_run=True)["error"]
    r = _aplicar(archivo)

    assert r["ok"] is False and "no es un backup de esta aplicación" in r["error"]
    assert _marca(cfg) == "antes"


def test_una_base_sqlite_vacia_si_se_restaura(cfg, tmp_path):
    info = tarfile.TarInfo("emuwarez_uploadrr.db")
    datos = _otra_sqlite(tmp_path, "PRAGMA user_version = 1")
    info.size = len(datos)
    archivo = _tar_malo(tmp_path / "vacia.tar.gz", info, datos)

    assert _aplicar(archivo)["ok"] is True


# ---------------------------------------------------------------------------
# Subidas en marcha
# ---------------------------------------------------------------------------

def _subida(status: str, reenvio: str | None = None) -> int:
    with db() as conn:
        return conn.execute(
            "INSERT INTO upload_jobs (title, path, status, reenvio_qbit_estado, created_at, updated_at) "
            "VALUES ('Peli', '/media/peli.mkv', ?, ?, '2026-11-26', '2026-11-26')", (status, reenvio)).lastrowid


@pytest.mark.parametrize("status, reenvio", [("running", None), ("queued", None), ("completed", "en_curso")])
def test_con_una_subida_en_marcha_no_se_restaura(cfg, tmp_path, status, reenvio):
    """Su hilo seguía escribiendo en la base restaurada: en otra fila con el mismo id, o un IntegrityError."""
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    _subida(status, reenvio)

    r = _aplicar(archivo)

    assert r["ok"] is False and "subidas en marcha" in r["error"] and "cancélalas" in r["error"]
    assert _marca(cfg) == "despues"
    assert not list(cfg.glob("backups/emuwarez_config_antes_de_restaurar_*"))


def test_con_una_cancelada_que_aun_termina_su_paso_no_se_restaura(cfg, tmp_path, monkeypatch):
    """Cancelar cambia la fila al momento, pero su hilo sigue escribiendo hasta acabar el paso (un remux largo)."""
    from emuwarez_uploadrr.services import upload_queue

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    monkeypatch.setattr(upload_queue, "_EN_CURSO", {_subida("cancelled")})

    r = _aplicar(archivo)

    assert r["ok"] is False and "subidas en marcha" in r["error"]


def test_una_base_viva_sin_la_columna_del_reenvio_se_puede_restaurar(cfg, tmp_path):
    """El CLI restaura sin migrar antes la base viva: una anterior al esquema 55 no tiene `reenvio_qbit_estado`."""
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        conn.execute("ALTER TABLE upload_jobs DROP COLUMN reenvio_qbit_estado")

    assert _aplicar(archivo)["ok"] is True


def test_una_subida_encolada_mientras_se_guarda_lo_actual_tampoco_se_pisa(cfg, tmp_path, monkeypatch):
    """La copia de lo actual tarda: lo que se encole entre la comprobación y la restauración se vuelve a mirar."""
    from emuwarez_uploadrr.services import backup_service

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    copiar = backup_service.create_config_backup

    def _copiar_y_encolar(*args, **kwargs):
        previa = copiar(*args, **kwargs)
        _subida("queued")
        return previa

    monkeypatch.setattr(backup_service, "create_config_backup", _copiar_y_encolar)

    r = _aplicar(archivo)

    assert r["ok"] is False and "subidas en marcha" in r["error"]
    assert _marca(cfg) == "despues"


def test_una_subida_terminada_no_impide_restaurar(cfg, tmp_path):
    _subida("completed", "ok")
    _subida("failed", "fallido")
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]

    assert _aplicar(archivo)["ok"] is True


def _estado(job_id: int) -> tuple:
    with db() as conn:
        return tuple(conn.execute(
            "SELECT status, reenvio_qbit_estado FROM upload_jobs WHERE id = ?", (job_id,)).fetchone())


def test_las_subidas_que_la_copia_trae_en_marcha_quedan_fallidas(cfg, tmp_path):
    """Nadie las movía: la fila seguía «en marcha» y bloqueaba «Subir» hasta cancelarla o reiniciar."""
    subida, reenvio = _subida("running"), _subida("completed", "en_curso")
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        conn.execute("UPDATE upload_jobs SET status = 'cancelled', reenvio_qbit_estado = 'ok'")

    assert _aplicar(archivo)["ok"] is True
    assert _estado(subida) == ("failed", None)
    assert _estado(reenvio) == ("completed", "fallido")


def test_una_restauracion_que_falla_a_medias_no_deja_subidas_en_marcha(cfg, tmp_path, monkeypatch):
    """La base ya colocada las traía en marcha, y restaurar la copia que lo deshace se negaba por ellas."""
    subida = _subida("running")
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        conn.execute("UPDATE upload_jobs SET status = 'cancelled'")

    def _disco_lleno(*_, **__):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(tarfile.TarFile, "extractall", _disco_lleno)
        r = _aplicar(archivo)

    assert r["ok"] is False and "no se completó" in r["error"]
    # The copy's database was already in place, its sessions revoked: the UI keeps this answer on screen.
    assert r["sesiones_cerradas"] is True
    assert "Se han cerrado todas las sesiones" in r["error"]
    assert _estado(subida) == ("failed", None)
    previa = next(cfg.glob("backups/emuwarez_config_antes_de_restaurar_*"))
    assert _aplicar(str(previa))["ok"] is True


def test_si_no_se_pueden_cerrar_las_subidas_la_restauracion_sigue_hecha(cfg, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_queue

    def _falla(*_, **__):
        raise sqlite3.OperationalError("database is locked")

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    monkeypatch.setattr(upload_queue, "reconcile_interrupted_jobs", _falla)

    assert _aplicar(archivo)["ok"] is True
    assert _marca(cfg) == "antes"


# ---------------------------------------------------------------------------
# Ni con una sincronización o una tarea programada en marcha
# ---------------------------------------------------------------------------

def _en_marcha(monkeypatch, que: str) -> None:
    """Leave one kind of background work running in this process, as its own code marks it."""
    from emuwarez_uploadrr.services import emu_catalog, requests, scheduler
    from emuwarez_uploadrr.services.library import sync

    if que == "biblioteca":
        monkeypatch.setitem(sync._LIB_SYNC_PROGRESS, "active", True)
    elif que == "catalogo":
        monkeypatch.setitem(emu_catalog._SYNC_PROGRESS, "active", True)
    elif que == "peticiones":
        monkeypatch.setitem(requests._PROGRESO, "active", True)
    elif que == "tarea":
        monkeypatch.setitem(scheduler._RUNNING, scheduler.TASK_MAINTENANCE, 1)


@pytest.mark.parametrize("que", ["biblioteca", "catalogo", "peticiones", "tarea"])
def test_con_una_sincronizacion_o_una_tarea_en_marcha_no_se_restaura(cfg, tmp_path, monkeypatch, que):
    """It would go on writing into the restored database: its rows under the copy's ids, its timestamps over the
    copy's. Only uploads were checked."""
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    _en_marcha(monkeypatch, que)

    r = _aplicar(archivo)

    assert r["ok"] is False and r["en_marcha"] is True
    assert "sincronización, una tarea programada o una operación de mantenimiento" in r["error"]
    assert _marca(cfg) == "despues"
    assert not list(cfg.glob("backups/emuwarez_config_antes_de_restaurar_*"))


def test_una_sincronizacion_de_peticiones_que_aun_arranca_tambien_cuenta(cfg, tmp_path):
    """Its lock is taken before its progress says active."""
    from emuwarez_uploadrr.services import requests

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    assert requests._SYNC_EN_CURSO.acquire(blocking=False)
    try:
        r = _aplicar(archivo)
    finally:
        requests._SYNC_EN_CURSO.release()

    assert r["ok"] is False and r["en_marcha"] is True


def test_una_sincronizacion_que_empieza_mientras_se_guarda_lo_actual_tampoco_se_pisa(cfg, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import backup_service

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    copiar = backup_service.create_config_backup

    def _copiar_y_sincronizar(*args, **kwargs):
        previa = copiar(*args, **kwargs)
        _en_marcha(monkeypatch, "biblioteca")
        return previa

    monkeypatch.setattr(backup_service, "create_config_backup", _copiar_y_sincronizar)

    r = _aplicar(archivo)

    assert r["ok"] is False and r["en_marcha"] is True
    assert _marca(cfg) == "despues"


def test_el_recalculo_de_peticiones_tras_una_subida_tambien_cuenta(cfg, tmp_path, monkeypatch):
    """The readiness recompute an upload starts runs in a thread of its own and writes into the database: no sync, no
    task, no upload marked it, so a restore went ahead under it."""
    import threading

    from emuwarez_uploadrr.services import backup_service, request_readiness

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    dentro, seguir = threading.Event(), threading.Event()

    def _peticiones_de_la_subida(_conn, _job_id):
        dentro.set()
        seguir.wait(5)
        return set()

    monkeypatch.setattr(request_readiness, "requests_of_upload", _peticiones_de_la_subida)
    request_readiness.refresh_after_upload(1)
    try:
        assert dentro.wait(5)
        r = _aplicar(archivo)
    finally:
        seguir.set()

    assert r["ok"] is False and r["en_marcha"] is True
    assert _marca(cfg) == "despues"
    for _ in range(500):  # once it ends, it no longer counts
        if not backup_service._background_writers:
            break
        threading.Event().wait(0.01)
    assert _aplicar(archivo)["ok"] is True


def test_un_escritor_en_segundo_plano_deja_de_contar_aunque_falle(cfg, tmp_path):
    from emuwarez_uploadrr.services.backup_service import background_db_writer

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with pytest.raises(RuntimeError), background_db_writer():
        assert _aplicar(archivo)["en_marcha"] is True
        raise RuntimeError("boom")

    assert _aplicar(archivo)["ok"] is True


def test_terminada_la_sincronizacion_se_restaura(cfg, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import emu_catalog

    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    monkeypatch.setitem(emu_catalog._SYNC_PROGRESS, "active", False)
    monkeypatch.setitem(emu_catalog._SYNC_PROGRESS, "done", True)

    assert _aplicar(archivo)["ok"] is True


@pytest.mark.parametrize("que", ["sincronizacion", "subida"])
def test_la_api_contesta_409_con_trabajo_en_marcha(client, auth_headers, monkeypatch, que):
    nombre = _crear_copia_por_api(client, auth_headers)
    if que == "sincronizacion":
        _en_marcha(monkeypatch, "catalogo")
        esperado = "sincronización, una tarea programada o una operación de mantenimiento"
    else:
        _subida("running")
        esperado = "subidas en marcha"

    resp = client.post(
        "/api/maintenance/restore",
        json={"backup_name": nombre, "dry_run": False, "apply": True, "confirmation": RESTORE_CONFIRMATION},
        headers=auth_headers,
    )

    assert resp.status_code == 409, resp.text
    assert esperado in resp.json()["detail"]
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 200  # nothing restored, sessions kept


# ---------------------------------------------------------------------------
# Límites de tamaño
# ---------------------------------------------------------------------------

def _tar_con(ruta, ficheros: dict[str, bytes]) -> str:
    with tarfile.open(ruta, "w:gz") as tar:
        for nombre, datos in ficheros.items():
            info = tarfile.TarInfo(nombre)
            info.size = len(datos)
            tar.addfile(info, io.BytesIO(datos))
    return str(ruta)


@pytest.mark.parametrize("limite, valor, motivo", [("LIMITE_DESCOMPRIMIDO_BYTES", 1000, "demasiado grande"),
                                                   ("LIMITE_ARCHIVOS", 1, "demasiados archivos")])
def test_una_copia_demasiado_grande_se_rechaza_sin_descomprimir_la_base(cfg, tmp_path, monkeypatch, limite, valor, motivo):
    monkeypatch.setattr(backup_service, limite, valor)
    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda *a: pytest.fail("unpacked"))
    archivo = _tar_con(tmp_path / "x.tar.gz", {"nota.txt": b"x", "emuwarez_uploadrr.db": bytes(2000)})
    assert motivo in _aplicar(archivo)["error"]
    assert motivo in backup_service._motivo_de_copia_invalida(tmp_path / "x.tar.gz")
    assert _marca(cfg) == "antes"


def test_una_copia_que_no_cabe_en_el_disco_se_rechaza(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_service.shutil, "disk_usage", lambda _c: SimpleNamespace(free=1024 ** 2))
    archivo = _tar_con(tmp_path / "x.tar.gz", {"nota.txt": bytes(1024 ** 2 + 1)})
    assert "no cabe en el disco" in _aplicar(archivo)["error"]
    assert not (cfg / "nota.txt").exists()


def test_una_cabecera_enorme_no_se_lee_entera(cfg, tmp_path, monkeypatch):
    ruta = tmp_path / "x.tar.gz"
    with tarfile.open(ruta, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo("nota.txt")
        info.pax_headers = {"comment": "x" * 200_000}
        tar.addfile(info)
    assert "no es un backup" in _aplicar(str(ruta))["error"]


def test_se_vuelve_a_mirar_el_disco_tras_guardar_lo_que_habia(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    carpeta = backup_service.get_backup_dir()
    viejas = {f"emuwarez_config_antes_de_restaurar_2026010{n}.tar.gz" for n in range(1, 7)}
    for nombre in viejas:
        (carpeta / nombre).write_bytes(b"x")
    monkeypatch.setattr(backup_service.shutil, "disk_usage", lambda _c: SimpleNamespace(
        free=0 if len(list(carpeta.iterdir())) > len(viejas) else 1024 ** 3))

    assert "no cabe en el disco" in _aplicar(archivo)["error"]
    assert _marca(cfg) == "despues" and {f.name for f in carpeta.iterdir()} == viejas

    # An undo whose copy of what there was can't be restored leaves none behind either.
    deshacer = carpeta / "emuwarez_config_antes_de_restaurar_20260107.tar.gz"
    shutil.copy(archivo, deshacer)
    viejas.add(deshacer.name)
    for n in range(5):
        (cfg / f"nota{n}.txt").write_text("x")
    monkeypatch.setattr(backup_service, "LIMITE_ARCHIVOS", 3)
    assert "no cabe en el disco" in _aplicar(str(deshacer))["error"]
    assert {f.name for f in carpeta.iterdir()} == viejas


def test_un_fichero_que_sustituye_a_otro_igual_de_grande_no_cuenta_como_espacio_nuevo(cfg, tmp_path, monkeypatch):
    (cfg / "nota.txt").write_bytes(bytes(2000))
    ruta = tmp_path / "x.tar.gz"
    _tar_con(ruta, {"nota.txt": b"n" * 2000})
    monkeypatch.setattr(backup_service.shutil, "disk_usage", lambda _c: SimpleNamespace(free=1000))
    assert restore_config_backup(str(ruta))["ok"]


@pytest.mark.parametrize("globales, limite", [(False, 5000), (True, 5000), (True, 1024 ** 3)])
def test_demasiadas_cabeceras_se_rechazan(cfg, tmp_path, monkeypatch, globales, limite):
    monkeypatch.setattr(backup_service, "_LIMITE_CABECERAS", limite)
    ruta = tmp_path / "x.tar.gz"
    with gzip.open(ruta, "wb") as gz:
        for n in range(2000):
            campos = {f"comment{n}": "x" * 100}
            if globales:
                gz.write(tarfile.TarInfo.create_pax_global_header(campos))
            else:
                info = tarfile.TarInfo(f"nota{n}.txt")
                info.pax_headers = campos
                gz.write(info.tobuf(tarfile.PAX_FORMAT))
        gz.write(tarfile.TarInfo("nota.txt").tobuf() + bytes(1024))
    resultado = _aplicar(str(ruta))
    assert not resultado["ok"] and "no es un backup" in resultado["error"]


def _cabecera_pax(datos: bytes) -> bytes:
    info = tarfile.TarInfo("p")
    info.type, info.size = tarfile.XHDTYPE, len(datos)
    return info.tobuf() + datos.ljust(512, b"\0")


def test_un_fichero_que_miente_sobre_su_tamano_no_se_descomprime(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_service, "LIMITE_DESCOMPRIMIDO_BYTES", 10_000)
    monkeypatch.setattr(backup_service, "_LIMITE_CABECERAS", 100_000)
    ruta = tmp_path / "x.tar.gz"
    info = tarfile.TarInfo("nota.txt")
    info.size = 1024 ** 2
    with gzip.open(ruta, "wb") as gz:
        gz.write(_cabecera_pax(b"25 GNU.sparse.realsize=0\n") + info.tobuf()
                 + bytes(info.size) + bytes(1024))
    with tarfile.open(ruta) as tar:
        assert tar.getmembers()[0].size == 0
    assert "no es un backup" in _aplicar(str(ruta))["error"]


def test_una_copia_que_hace_volver_atras_se_rechaza(cfg, tmp_path):
    """Volver atrás descomprime otra vez desde el principio, una vez por cada cabecera preparada para eso."""
    ruta = tmp_path / "x.tar.gz"
    dentro = tarfile.TarInfo("dentro")
    dentro.size = 4096
    largo = tarfile.TarInfo("largo")
    largo.type, largo.size = tarfile.GNUTYPE_LONGNAME, 512 + 4096 - 512
    with gzip.open(ruta, "wb") as gz:
        gz.write(_cabecera_pax(b"9 size=0\n") + largo.tobuf() + dentro.tobuf() + bytes(largo.size - 512)
                 + tarfile.TarInfo("fuera").tobuf() + bytes(1024))
    assert "no es un backup" in _aplicar(str(ruta))["error"]


def test_no_se_guardan_en_memoria_las_cabeceras_de_cada_fichero(tmp_path):
    """Miles de claves cortas por fichero ocupan muchas veces lo que ocupa la cabecera."""
    ruta = tmp_path / "copia.tar.gz"
    largo = "ñ" * 150 + ".txt"
    with tarfile.open(ruta, "w:gz", format=tarfile.PAX_FORMAT) as tar:
        for i in range(3):
            info = tarfile.TarInfo(f"{i}{largo}")
            info.pax_headers = {f"{k:x}": "" for k in range(1000)}
            tar.addfile(info)
    with backup_service._abrir_copia(ruta) as tar:
        miembros = list(backup_service._miembros(tar))
    assert [m.name for m in miembros] == [f"{i}{largo}" for i in range(3)]
    assert not any(m.pax_headers for m in miembros)


def test_los_datos_de_los_ficheros_no_cuentan_como_cabeceras(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_service, "_LIMITE_CABECERAS", 20_000)
    archivo = _tar_con(tmp_path / "x.tar.gz", {"nota.txt": b"n" * 500_000, "otra.txt": b"o"})
    assert _aplicar(archivo)["ok"]
    assert (cfg / "nota.txt").stat().st_size == 500_000


def test_el_tamano_de_un_fichero_de_fuera_no_se_mira(cfg, tmp_path):
    (tmp_path / "fuera.txt").write_bytes(bytes(100))
    assert backup_service._ocupa(cfg, "../fuera.txt") == 0
    assert backup_service._ocupa(cfg, str(tmp_path / "fuera.txt")) == 0


@pytest.mark.parametrize("campos", [{"comment": "x"}, {"path": "carpeta/"}])
def test_una_copia_con_cabeceras_globales_se_rechaza(cfg, tmp_path, campos):
    """tarfile copies them into every file after them, also as a new name when it ends in a slash."""
    ruta = tmp_path / "x.tar.gz"
    with gzip.open(ruta, "wb") as gz:
        gz.write(tarfile.TarInfo.create_pax_global_header(campos) + tarfile.TarInfo("nota.txt").tobuf() + bytes(1024))
    assert "no es un backup" in _aplicar(str(ruta))["error"]


def _disperso_antiguo() -> bytes:
    info = tarfile.TarInfo("nota.txt")
    info.type, info.size = tarfile.GNUTYPE_SPARSE, 512
    cabecera = bytearray(info.tobuf(tarfile.GNU_FORMAT))
    cabecera[483:495] = b"00000000000\0"  # the size it declares once unpacked
    cabecera[148:156] = b" " * 8
    cabecera[148:156] = b"%06o\0 " % sum(cabecera)
    return bytes(cabecera) + bytes(512)


def _disperso_pax(campos: dict[str, str], datos: bytes = b"") -> bytes:
    info = tarfile.TarInfo("nota.txt")
    info.size, info.pax_headers = len(datos), campos
    return info.tobuf(tarfile.PAX_FORMAT) + datos


@pytest.mark.parametrize("miembro", [
    _disperso_antiguo(),
    _disperso_pax({"GNU.sparse.map": "0,1,2,1", "GNU.sparse.size": "3"}),
    _disperso_pax({"GNU.sparse.size": "3", "GNU.sparse.numblocks": "1"}),
    _disperso_pax({"GNU.sparse.major": "1", "GNU.sparse.minor": "0", "GNU.sparse.realsize": "3"},
                  b"1\n0\n0\n".ljust(512, b"\0")),
], ids=["antiguo", "0.1", "0.0", "1.0"])
def test_una_copia_con_un_fichero_disperso_se_rechaza(cfg, tmp_path, miembro):
    ruta = tmp_path / "x.tar.gz"
    with gzip.open(ruta, "wb") as gz:
        gz.write(miembro + bytes(1024))
    with tarfile.open(ruta) as tar:
        assert tar.getmembers()[0].issparse()
    assert "no es un backup" in _aplicar(str(ruta))["error"]


def test_no_se_restaura_si_la_copia_para_deshacerlo_no_se_podria_restaurar(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    for n in range(5):
        (cfg / f"nota{n}.txt").write_text("x")
    monkeypatch.setattr(backup_service, "LIMITE_ARCHIVOS", 3)

    resultado = _aplicar(archivo)

    assert not resultado["ok"] and "demasiados archivos" in resultado["error"]
    assert _marca(cfg) == "despues"
    assert not list(backup_service.get_backup_dir().glob("*antes_de_restaurar*"))


def test_deshacer_una_restauracion_sigue_aunque_lo_de_ahora_no_se_pudiera_restaurar(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    previa = _aplicar(archivo)["copia_previa"]
    for n in range(5):
        (cfg / f"nota{n}.txt").write_text("x")
    with db() as conn:
        set_state(conn, "marca", "despues")
    monkeypatch.setattr(backup_service, "LIMITE_ARCHIVOS", 3)

    resultado = _aplicar(str(backup_service.get_backup_dir() / previa))

    assert resultado["ok"] and resultado["copia_previa"] is None
    assert "restáurala para deshacerlo" not in resultado["message"]
    assert _marca(cfg) == "antes"
    [guardada] = backup_service.get_backup_dir().glob("emuwarez_no_restaurable_*")
    assert guardada.name in resultado["message"]
    assert [c["name"] for c in backup_service.list_config_backups()] == [previa]


@pytest.fixture
def un_minuto_por_copia(monkeypatch):
    """Copies made in the same second could take the name of a deleted one, and then the names don't follow their order."""
    minutos = iter(range(10_000))
    inicio = datetime.datetime(2026, 1, 1)
    reloj = SimpleNamespace(now=lambda: inicio + datetime.timedelta(minutes=next(minutos)))
    monkeypatch.setattr(backup_service, "datetime", SimpleNamespace(datetime=reloj, timedelta=datetime.timedelta))


def _marca_guardada(copia, tmp_path) -> str:
    with tarfile.open(copia) as tar:
        tar.extract("emuwarez_uploadrr.db", tmp_path / copia.name, filter="data")
    with contextlib.closing(sqlite3.connect(tmp_path / copia.name / "emuwarez_uploadrr.db")) as conn:
        return conn.execute("SELECT value FROM app_state WHERE key = 'marca'").fetchone()[0]


@pytest.mark.parametrize("fallos", [1, 8])
@pytest.mark.usefixtures("un_minuto_por_copia")
def test_repetir_un_deshacer_que_fallo_no_pierde_lo_que_habia(cfg, tmp_path, monkeypatch, fallos):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    previa = str(carpeta / _aplicar(archivo)["copia_previa"])
    for n in range(5):
        (cfg / f"nota{n}.txt").write_text("x")
    with db() as conn:
        set_state(conn, "marca", "despues")
    monkeypatch.setattr(backup_service, "LIMITE_ARCHIVOS", 3)
    with monkeypatch.context() as m:
        m.setattr(tarfile.TarFile, "extractall", Mock(side_effect=OSError(28, "No space left on device")))
        fallidas = [_aplicar(previa) for _ in range(fallos)]
    assert all(not f["ok"] and "emuwarez_no_restaurable_" in f["error"] for f in fallidas)
    _envejecer(carpeta, 10)

    assert _aplicar(previa)["ok"]

    assert "despues" in [_marca_guardada(c, tmp_path) for c in carpeta.glob("emuwarez_no_restaurable_*")]


def test_las_copias_no_restaurables_antiguas_se_borran_y_un_fallo_al_borrarlas_no_oculta_el_resultado(
        cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    previa = str(carpeta / _aplicar(archivo)["copia_previa"])
    for n in range(1, 8):
        (carpeta / f"emuwarez_no_restaurable_2020010{n}_000000.tar.gz").write_bytes(b"x")
    with monkeypatch.context() as m:
        m.setattr(backup_service, "_retirar_antiguas", lambda _carpeta, prefijo, *a, **kw: _no_se_puede(prefijo))
        assert _aplicar(previa)["sesiones_cerradas"] is True

    assert _aplicar(previa)["ok"]

    assert len(list(carpeta.glob("emuwarez_no_restaurable_2020*"))) == 5


def _envejecer(carpeta, dias):
    """As if everything in the folder were some days older."""
    for ruta in carpeta.iterdir():
        antes = ruta.stat().st_mtime - dias * 86400
        os.utime(ruta, (antes, antes))


def _no_se_puede(prefijo):
    if prefijo == backup_service.PREFIJO_NO_RESTAURABLE:
        raise PermissionError(13, "Permission denied")
    return []


def test_la_retencion_guarda_la_ultima_copia_automatica_que_se_puede_restaurar(cfg, tmp_path):
    """A symlink to another place is stored as it is, and a restore refuses it."""
    buenas = [backup_service.crear_copia_automatica(conservar=9)["archive_name"]]
    carpeta = backup_service.get_backup_dir()
    (carpeta / buenas[0]).rename(carpeta / "emuwarez_config_auto_20200101_000000.tar.gz")
    fuera = tmp_path / "fuera.yaml"
    fuera.write_text("x")
    (cfg / "enlace.yaml").symlink_to(fuera)
    mala = Path(backup_service.crear_copia_automatica(conservar=9)["archive_path"])
    for n in (2, 3):
        shutil.copy(mala, carpeta / f"emuwarez_config_auto_2020010{n}_000000.tar.gz")

    backup_service.retirar_copias_automaticas(1)

    assert sorted(c.name for c in carpeta.glob("emuwarez_config_auto_*")) == [
        "emuwarez_config_auto_20200101_000000.tar.gz", mala.name]


def test_la_retencion_no_cuenta_como_buena_una_copia_con_la_base_danada(cfg):
    buena = Path(backup_service.crear_copia_automatica(conservar=9)["archive_path"])
    danada = buena.with_name("emuwarez_config_auto_20990101_000000.tar.gz")
    with tarfile.open(danada, "w:gz") as tar:
        datos = b"SQLite format 3\0" + b"x" * 5000
        info = tarfile.TarInfo("emuwarez_uploadrr.db")
        info.size = len(datos)
        tar.addfile(info, io.BytesIO(datos))

    assert backup_service.retirar_copias_automaticas(1) == []
    assert buena.exists()


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_repetir_una_restauracion_que_fallo_no_pierde_lo_que_habia(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 8)
    carpeta = backup_service.get_backup_dir()
    _envejecer(carpeta, 10)

    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


def _restauraciones_que_fallan(archivo, monkeypatch, veces):
    with monkeypatch.context() as m:
        m.setattr(tarfile.TarFile, "extractall", Mock(side_effect=OSError(28, "No space left on device")))
        assert not any(_aplicar(archivo)["ok"] for _ in range(veces))


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_repetir_tras_mas_de_una_semana_no_pierde_lo_que_habia(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    assert _aplicar(archivo)["ok"] and _aplicar(archivo)["ok"]
    _envejecer(carpeta, 30)
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 7)
    _envejecer(carpeta, 10)

    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_deshacer_dias_despues_no_pierde_lo_que_habia_antes_de_los_fallos(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 6)
    previa = str(carpeta / _aplicar(archivo)["copia_previa"])
    _envejecer(carpeta, 8)

    assert _aplicar(previa)["ok"]
    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_los_fallos_no_borran_la_copia_que_deshace_la_ultima_restauracion(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    previa = carpeta / _aplicar(archivo)["copia_previa"]
    _envejecer(carpeta, 8)

    _restauraciones_que_fallan(archivo, monkeypatch, 7)

    assert previa.exists()


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_las_copias_no_restaurables_de_los_reintentos_no_se_acumulan_sin_limite(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    previa = str(carpeta / _aplicar(archivo)["copia_previa"])
    for n in range(5):
        (cfg / f"nota{n}.txt").write_text("x")
    monkeypatch.setattr(backup_service, "LIMITE_ARCHIVOS", 3)
    _restauraciones_que_fallan(previa, monkeypatch, 6)
    primera = min(carpeta.glob("emuwarez_no_restaurable_*"))

    _restauraciones_que_fallan(previa, monkeypatch, 3)

    copias = sorted(carpeta.glob("emuwarez_no_restaurable_*"))
    assert len(copias) == 7 and copias[0] == primera  # the first, the last five and the one just made


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_varios_reintentos_muy_separados_no_pierden_lo_que_habia(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 7)
    for _ in range(6):
        _envejecer(carpeta, 8)
        _restauraciones_que_fallan(archivo, monkeypatch, 1)

    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_sin_fallos_solo_quedan_las_ultimas_copias(cfg, tmp_path):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    hechas = [_aplicar(archivo)["copia_previa"] for _ in range(12)]

    copias = backup_service.get_backup_dir().glob("emuwarez_config_antes_de_restaurar_*")
    assert sorted(c.name for c in copias) == hechas[-6:]  # the last five and the one just made


def test_el_apunte_de_las_series_no_crece_sin_limite(cfg, tmp_path):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    assert all(_aplicar(archivo)["ok"] for _ in range(7))

    assert len(backup_service._leer_series(backup_service.get_backup_dir())[0]) == 5


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_un_intento_abandonado_hace_tiempo_no_quita_su_sitio_a_lo_que_hay_ahora(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    _restauraciones_que_fallan(archivo, monkeypatch, 1)
    _envejecer(carpeta, 30)
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 7)
    _envejecer(carpeta, 10)

    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_las_copias_de_los_reintentos_no_se_acumulan_sin_limite(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    _restauraciones_que_fallan(archivo, monkeypatch, 9)
    primera = min(carpeta.glob("emuwarez_config_antes_de_restaurar_*"))
    _envejecer(carpeta, 10)

    _restauraciones_que_fallan(archivo, monkeypatch, 1)

    copias = sorted(carpeta.glob("emuwarez_config_antes_de_restaurar_*"))
    # The first, the last five and the one just made.
    assert len(copias) == 7 and copias[0] == primera


@pytest.mark.usefixtures("un_minuto_por_copia")
@pytest.mark.parametrize("fallo, mensaje", [
    (backup_service._AjustesCambiaron, "los ajustes cambiaron"),
    (sqlite3.OperationalError("database or disk is full"), "database or disk is full"),
])
def test_una_restauracion_que_no_llego_a_cambiar_nada_no_cuenta_como_el_primer_intento(
        cfg, tmp_path, monkeypatch, fallo, mensaje):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    with monkeypatch.context() as m:
        m.setattr(backup_service, "_colocar_base", Mock(side_effect=fallo))
        assert mensaje in _aplicar(archivo)["error"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 8)

    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_con_el_apunte_estropeado_no_se_pierde_lo_que_habia(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 1)
    (carpeta / backup_service._SERIES).write_text("")
    _restauraciones_que_fallan(archivo, monkeypatch, 8)

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_un_corte_justo_al_cambiar_la_base_no_pierde_lo_que_habia(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    with db() as conn:
        set_state(conn, "marca", "despues")
    colocar = backup_service._colocar_base

    def colocar_y_cortar(*args, **kwargs):
        colocar(*args, **kwargs)
        raise SystemExit  # nothing after it runs, as when the process is killed

    with monkeypatch.context() as m:
        m.setattr(backup_service, "_colocar_base", colocar_y_cortar)
        with pytest.raises(SystemExit):
            _aplicar(archivo)
    _restauraciones_que_fallan(archivo, monkeypatch, 8)

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]


@pytest.mark.parametrize("paso", ["_leer_series", "_escribir_series"])
def test_si_no_se_puede_apuntar_el_original_no_se_cambia_nada(cfg, tmp_path, monkeypatch, paso):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    with monkeypatch.context() as m:
        m.setattr(backup_service, paso, Mock(side_effect=OSError(28, "No space left on device")))
        resultado = _aplicar(archivo)

    assert not resultado["ok"] and resultado["error"].startswith("No se ha restaurado nada")
    assert "No space left" in resultado["error"] or "espacio" in resultado["error"]
    with db() as conn:
        assert get_state(conn, "marca") == "despues"


@pytest.mark.usefixtures("un_minuto_por_copia")
@pytest.mark.parametrize("fallo", [None, OSError(5, "Input/output error"), SystemExit()])
def test_una_copia_que_lleva_su_propio_apunte_no_cambia_el_de_aqui(cfg, tmp_path, monkeypatch, fallo):
    archivo = Path(create_config_backup(output_dir=tmp_path / "copias")["archive_path"])
    with tarfile.open(archivo) as tar:
        tar.extractall(tmp_path / "dentro", filter="data")
    apunte = tmp_path / "dentro" / "backups" / backup_service._SERIES
    apunte.parent.mkdir()
    apunte.write_text('{"primeras": [], "abierta": false}')
    (apunte.parent / f"{backup_service._SERIES}.part").symlink_to("../emuwarez_uploadrr.db")
    with tarfile.open(archivo, "w:gz") as tar:
        for ruta in sorted((tmp_path / "dentro").rglob("*")):
            tar.add(ruta, ruta.relative_to(tmp_path / "dentro").as_posix(), recursive=False)
    if fallo:
        monkeypatch.setattr(backup_service, "preparar_base", Mock(side_effect=fallo))

    with pytest.raises(SystemExit) if isinstance(fallo, SystemExit) else contextlib.nullcontext():
        assert _aplicar(str(archivo))["ok"] is (fallo is None)

    carpeta = backup_service.get_backup_dir()
    copia = next(carpeta.glob("emuwarez_config_antes_de_restaurar_*"))
    assert backup_service._leer_series(carpeta) == ([copia.name], fallo is not None)
    assert (cfg / "emuwarez_uploadrr.db").read_bytes().startswith(b"SQLite format 3")


@pytest.mark.usefixtures("un_minuto_por_copia")
def test_si_no_se_apunta_que_la_restauracion_termino_la_siguiente_no_pasa_por_un_reintento(cfg, tmp_path, monkeypatch):
    archivo = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    carpeta = backup_service.get_backup_dir()
    with monkeypatch.context() as m:
        apuntar = Path.replace
        veces = iter([apuntar, Mock(side_effect=OSError(28, "No space left on device"))])
        m.setattr(Path, "replace", lambda ruta, destino: (
            next(veces) if ruta.name.startswith(backup_service._SERIES) else apuntar)(ruta, destino))
        primera = _aplicar(archivo)["copia_previa"]
    with db() as conn:
        set_state(conn, "marca", "despues")
    _restauraciones_que_fallan(archivo, monkeypatch, 8)

    assert _aplicar(archivo)["ok"]

    copias = carpeta.glob("emuwarez_config_antes_de_restaurar_*")
    assert "despues" in [_marca_guardada(c, tmp_path) for c in copias]
    assert (carpeta / primera).exists()


def test_una_copia_automatica_que_no_se_podria_restaurar_no_retira_las_buenas(cfg, monkeypatch):
    buena = backup_service.crear_copia_automatica(conservar=1)["archive_name"]
    for n in range(5):
        (cfg / f"nota{n}.txt").write_text("x")
    monkeypatch.setattr(backup_service, "LIMITE_ARCHIVOS", 3)

    resultado = backup_service.crear_copia_automatica(conservar=1)

    assert not resultado["ok"] and "demasiados archivos" in resultado["error"]
    assert [f.name for f in backup_service.get_backup_dir().iterdir()] == [buena]
