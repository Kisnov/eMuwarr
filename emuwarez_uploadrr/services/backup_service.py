"""Backup and restore of CONFIG_DIR — keys left out unless asked for, confirmation required for restore."""
from __future__ import annotations

import datetime
import errno
import gzip
import io
import json
import logging
import os
import posixpath
import re
import secrets
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from ..database import (
    CANONICAL_SETTING_ALIASES, SCHEMA_VERSION, _version_guardada, connect, db, delete_state, get_state, init_db,
    olvidar_esquema, preparar_base,
)
from ..integrations.base import texto_de_error
from ..i18n import set_language, t
from .settings import all_settings, delete_setting, es_secreto, get_setting_canonical, leer_ajuste, set_setting

logger = logging.getLogger(__name__)

RESTORE_CONFIRMATION = "RESTAURAR_CONFIG"
_DB_NAME = "emuwarez_uploadrr.db"
_PREFIJO_TEMPORAL_EN_CRUDO = ".restore-raw-"
_CABECERA_SQLITE = b"SQLite format 3\x00"
# Las copias de la tarea programada, las de antes de restaurar y las subidas desde el navegador llevan su marca en el
# nombre: la retención solo toca las dos primeras. Las pre-migracion-*.db de database.py no encajan en el patrón.
PREFIJO_AUTOMATICA = "emuwarez_config_auto_"
PREFIJO_ANTES_DE_RESTAURAR = "emuwarez_config_antes_de_restaurar_"
PREFIJO_SUBIDA = "emuwarez_config_subida_"
# What an undo replaced when it is over the limits of a restore: kept apart, not listed with the copies.
PREFIJO_NO_RESTAURABLE = "emuwarez_no_restaurable_"
_COPIAS_ANTES_DE_RESTAURAR = 5
_DIAS_REINTENTOS = 7
# After a failed restore, the copies its retries make hold what it left half done: only the first one has the original.
# This file names the first copy of each of the last series, and says if the last series is still to complete.
_SERIES = ".restauraciones.json"
_SERIES_GUARDADAS = 5
# Una restauración a la vez: dos se pisarían los ficheros, y la base de una podía quedar dada por migrada sin estarlo.
_restaurando = threading.Lock()
# Background threads of this process writing into the database right now (background_db_writer).
_background_writers = 0
_background_writers_lock = threading.Lock()
_NOMBRE_COPIA = re.compile(r"^emuwarez_config_[A-Za-z0-9_]+\.tar\.gz$")
LIMITE_SUBIDA_BYTES = 1024 ** 3
# What a backup may hold once decompressed: far above any real one (a database and small files).
LIMITE_DESCOMPRIMIDO_BYTES = 10 * 1024 ** 3
LIMITE_ARCHIVOS = 100_000
_MAX_LECTURA_DE_UNA_VEZ = 4 * 1024 ** 2
# A header is read whole and what it says takes many times its size in memory; the app's take about 1 KB.
_MAX_CABECERA = 64 * 1024
# All its headers together, about 1.5 KB a file: tarfile keeps what they say in memory while the backup is open.
_LIMITE_CABECERAS = 192 * 1024 ** 2
# Un .tar.gz truncado (disco lleno, contenedor parado a medias) no da TarError sino estos.
_TAR_ILEGIBLE = (tarfile.TarError, OSError, EOFError, zlib.error)
# Lo que no va en la copia: las copias anteriores, los enlaces de subida y los
# temporales de Uploadrr (capturas, torrents; en una instalación real, 1,7 GB).
# Una carpeta "backups" a cualquier profundidad tampoco: la copia no se mete a sí misma.
# config_uploadrr/ son los config de las subidas en curso, con claves: ni en la copia con secretos.
# limitador/, plazas/ y eventos_uploadrr/ son estado en vivo de las subidas: cambian mientras se leen.
_FUERA_DE_LA_COPIA = (
    ("Uploadrr", "uploads"), ("Uploadrr", "tmp"), ("config_uploadrr",), ("limitador",), ("plazas",),
    ("eventos_uploadrr",),
)
# Lo que solo va en la copia con secretos. El config.yaml de Uploadrr (y el
# config.yaml.bak que dejaron las versiones anteriores, también apartado como
# config.yaml.migrado o si no se pudo migrar) pueden llevar claves de cualquier
# tracker y con cualquier nombre: taparlas línea a línea no da garantías. Las cookies
# son sesiones abiertas. config.py, config.json y backup/old_config.py son
# configuraciones antiguas de Uploadrr que aún reconoce (su .gitignore las
# deja fuera por lo mismo). config.json y config.enc.json en la raíz son del
# CLI antiguo y llevan la API key de eMuwarez.
_CON_CLAVES = (
    ("Uploadrr", "data", "config.yaml"),
    ("Uploadrr", "data", "config.yaml.bak"),
    ("Uploadrr", "data", "config.yaml.migrado"),
    ("Uploadrr", "data", "cookies"),
    ("Uploadrr", "data", "config.py"),
    ("Uploadrr", "data", "config.json"),
    ("Uploadrr", "data", "backup", "old_config.py"),
    ("config.json",),
    ("config.enc.json",),
)



@dataclass(frozen=True, repr=False)
class _AjustesRestauracion:
    ajustes: dict[str, str | None]
    columnas_instancias: tuple[str, ...] | None
    instancias: tuple[tuple[str | int | None, ...], ...]
    claves_instancias: dict[tuple[str, str], str]


class _AjustesCambiaron(RuntimeError):
    """The live settings no longer match their undo snapshot."""


class _SinApuntar(Exception):
    """The original of the restore couldn't be noted, so nothing was changed."""


class _UsuariosCambiaron(_AjustesCambiaron):
    """The live users changed after the restore read them (a password changed in another tab or by the CLI)."""

# What a user change the restore must not lose touches; last_login_at is left out, a login does not abort it. Nor does
# the login's upgrade of an older password hash (password_hash): the login skips it while restore_running().
_HUELLA_USUARIOS = ("id", "username", "password_hash", "role", "is_active", "updated_at")


def restore_running() -> bool:
    """Whether a restore is under way in this process (the login leaves an older password hash as it is meanwhile)."""
    return _restaurando.locked()


def _fuera_de_la_copia(rel_parts: tuple[str, ...], include_secrets: bool = False) -> bool:
    fuera = _FUERA_DE_LA_COPIA if include_secrets else _FUERA_DE_LA_COPIA + _CON_CLAVES
    if (len(rel_parts) == 1 and rel_parts[0].startswith(_PREFIJO_TEMPORAL_EN_CRUDO)
            and rel_parts[0].endswith(".part")):
        return True
    return "backups" in rel_parts or any(rel_parts[:len(p)] == p for p in fuera)


def _es_sqlite(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(16) == _CABECERA_SQLITE


def _vaciar_claves(snapshot: Path) -> None:
    """Deja vacías las claves de la instantánea: los ajustes secretos
    (settings.es_secreto) y la API key de cada instancia de Radarr/Sonarr.

    El VACUUM no sobra: un UPDATE cambia la fila pero el valor anterior puede
    seguir en los bytes del fichero, y la base viva ya trae en sus páginas
    libres las claves que se cambiaron antes. VACUUM reescribe el fichero solo
    con lo que está vivo.
    """
    conn = sqlite3.connect(str(snapshot))
    conn.row_factory = sqlite3.Row
    try:
        # La instantánea hereda el modo WAL de la base viva. Fuera de WAL, el
        # VACUUM reescribe el propio .db, que es lo único que entra en la copia.
        conn.execute("PRAGMA journal_mode = DELETE")
        for key, value in all_settings(conn).items():
            if value and es_secreto(key):
                set_setting(conn, key, "")
        try:
            conn.execute("UPDATE instances SET api_key = ''")
        except sqlite3.OperationalError:
            pass  # una base sin la tabla: no hay claves que vaciar
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()


def _add_db_snapshot(
    tar: tarfile.TarFile, db_file: Path, arcname: str, *, include_secrets: bool = False,
    capturar: Callable[[Path], None] | None = None,
) -> None:
    """Mete en la copia una instantánea coherente de la base de datos, con las
    claves vacías salvo que se pidan.

    Con la app en marcha la base está en modo WAL: copiar el .db, el -wal y el
    -shm uno detrás de otro mientras alguien escribe da una copia rota. La API
    de backup de SQLite lee todo dentro de una misma transacción.
    """
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / db_file.name
        # mode=rw: si la base ha desaparecido, falla en vez de crear una vacía.
        src = sqlite3.connect(db_file.resolve().as_uri() + "?mode=rw", uri=True, timeout=30)
        dst = sqlite3.connect(str(snapshot))
        try:
            src.backup(dst)
        except sqlite3.DatabaseError:
            # Una base SQLite que falla no se copia en crudo: saldría rota.
            if _es_sqlite(db_file):
                raise
            snapshot = db_file
        finally:
            dst.close()
            src.close()
        if snapshot != db_file and not include_secrets:
            _vaciar_claves(snapshot)
        if capturar is not None:
            capturar(snapshot)
        tar.add(snapshot, arcname=arcname)


def _get_config_dir() -> Path:
    env = os.environ.get("CONFIG_DIR")
    if env:
        return Path(env)
    return Path.home() / ".config" / "emuwarez-renamer"


def _get_backup_dir(base: Path | None = None) -> Path:
    config = base if base is not None else _get_config_dir()
    d = config / "backups"
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)  # los ficheros ya son 0600; así tampoco se ven sus nombres ni tamaños
    return d


def get_backup_dir() -> Path:
    """Public accessor for the directory backups are read from/written to."""
    return _get_backup_dir()


def _abrir_0600(path: Path):
    """Abre `path` para escribir, creado solo legible por su dueño (la copia puede llevar claves)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.chmod(path, 0o600)  # sin depender de la umask
    return os.fdopen(fd, "wb")


def get_config_inventory() -> dict:
    """Returns a summary of config files — counts only, no secret values."""
    config_dir = _get_config_dir()
    if not config_dir.exists():
        return {"config_dir": str(config_dir), "exists": False, "files": [], "total_size_bytes": 0}
    files = []
    total = 0
    for f in sorted(config_dir.rglob("*")):
        rel_parts = f.relative_to(config_dir).parts
        # Lo mismo que excluye create_config_backup en la copia normal, la que
        # hace la interfaz: este inventario es lo que se le enseña al usuario
        # como "esto es lo que se va a copiar", así que contar aquí algo que la
        # copia no lleva sería mentir.
        if _fuera_de_la_copia(rel_parts):
            continue
        if f.is_file():
            size = f.stat().st_size
            total += size
            files.append({"name": str(f.relative_to(config_dir)), "size_bytes": size})
    return {
        "config_dir": str(config_dir),
        "exists": True,
        "files": files,
        "total_size_bytes": total,
    }


def create_config_backup(
    *,
    output_dir: Path | None = None,
    include_secrets: bool = False,
    confirmation: str | None = None,
    prefijo: str = "emuwarez_config_",
    _capturar_base: Callable[[Path], None] | None = None,
    _aunque_no_se_pueda_restaurar: bool = False,
) -> dict:
    """Creates a .tar.gz backup of CONFIG_DIR in output_dir (or default backups/). One over the limits of a restore
    is an error, not a backup.
    prefijo: PREFIJO_AUTOMATICA o PREFIJO_ANTES_DE_RESTAURAR, que es lo que reconoce la retención de cada una.
    El archivo nace 0600: puede llevar todas las claves.

    By default the keys stay out: the database goes with every secret setting
    and every instance API key empty, and the files that carry keys
    (_CON_CLAVES) are skipped. include_secrets=True keeps them all and
    requires confirmation=RESTAURAR_CONFIG (reused token).
    The archive always excludes the backups/ subdirectory.
    """
    if include_secrets and confirmation != RESTORE_CONFIRMATION:
        return {
            "ok": False,
            "error": t("Para incluir secretos, pasa confirmation='{token}'", token=RESTORE_CONFIRMATION),
        }

    config_dir = _get_config_dir()
    if not config_dir.exists():
        return {"ok": False, "error": t("CONFIG_DIR no existe: {dir}", dir=config_dir)}

    backup_dir = _get_backup_dir(config_dir) if output_dir is None else Path(output_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    ahora = datetime.datetime.now()
    suffix = "_with_secrets" if include_secrets else ""
    while True:
        ts = ahora.strftime("%Y%m%d_%H%M%S")
        archive_name = f"{prefijo}{ts}{suffix}.tar.gz"
        archive_path = backup_dir / archive_name
        aparte = backup_dir / f"{PREFIJO_NO_RESTAURABLE}{ts}{suffix}.tar.gz"
        if prefijo != PREFIJO_ANTES_DE_RESTAURAR or not (archive_path.exists() or aparte.exists()):
            break
        # The restore lock serializes undo creation: don't replace the archive
        # a second restore in this same second may be about to read.
        ahora += datetime.timedelta(seconds=1)
    # Se escribe aparte y se renombra al acabar: una a medias no puede pasar por buena ni contar en la retención.
    parcial = backup_dir / f".{archive_name}.{secrets.token_hex(6)}.part"

    # "backups": no meter copias dentro de copias.
    #
    # "Uploadrr/uploads": ahí viven los enlaces de lo que se está subiendo o
    # sembrando (services/upload_folder.py). Con enlaces SIMBÓLICOS entrarían
    # como enlaces rotos, inútiles; con enlaces DUROS —que es lo que se usa
    # cuando /config y los medios comparten sistema de ficheros— tar no los
    # distingue de un fichero normal y metería CADA PELÍCULA ENTERA en la copia
    # (comprobado: 5 MB de película en una copia que debía pesar 1 KB). Una
    # copia de configuración no puede engordar con el catálogo.
    try:
        with _abrir_0600(parcial) as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            for item in sorted(config_dir.rglob("*")):
                rel = item.relative_to(config_dir)
                if _fuera_de_la_copia(rel.parts, include_secrets):
                    continue
                # La base antes que is_file(): si desaparece por el camino, la copia falla.
                if item.name == _DB_NAME:
                    capturar = _capturar_base if rel.parts == (_DB_NAME,) else None
                    _add_db_snapshot(tar, item, str(rel), include_secrets=include_secrets, capturar=capturar)
                    continue
                if not item.is_file() or item.name in (f"{_DB_NAME}-wal", f"{_DB_NAME}-shm"):
                    continue
                try:
                    tar.add(item, arcname=str(rel))
                except FileNotFoundError:
                    # Un temporal que desaparece entre listarlo y copiarlo.
                    continue
        # Before it counts as a copy: the retention would remove older ones that can be restored.
        motivo = _motivo_para_no_restaurarla(parcial)
        if motivo and not _aunque_no_se_pueda_restaurar:
            return {"ok": False, "error": motivo}
        if motivo:
            archive_path = aparte
        os.replace(parcial, archive_path)
    finally:
        parcial.unlink(missing_ok=True)

    size = archive_path.stat().st_size
    return {
        "ok": True,
        "archive_path": str(archive_path),
        "archive_name": archive_path.name,
        "size_bytes": size,
        "include_secrets": include_secrets,
        "config_dir": str(config_dir),
        "restaurable": motivo is None,
    }


def list_config_backups(directory: Path | None = None) -> list[dict]:
    """Lists existing backup archives, newest first."""
    config_dir = _get_config_dir()
    backup_dir = directory if directory is not None else _get_backup_dir(config_dir)
    if not backup_dir.exists():
        return []
    backups = []
    # By date, not name: «_auto_» sorts after any date, so automatic copies hid newer manual ones.
    copies = [(f, f.stat()) for f in backup_dir.glob("emuwarez_config_*.tar.gz")]
    for f, stat in sorted(copies, key=lambda c: (c[1].st_mtime_ns, c[0].name), reverse=True):
        backups.append({
            "name": f.name,
            "path": str(f),
            "size_bytes": stat.st_size,
            "created_at": datetime.datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "tipo": _tipo_de_copia(f.name),
            # Una subida se guarda con nombre propio sin mirar qué lleva: puede traer claves (None = no se sabe).
            "con_claves": None if _tipo_de_copia(f.name) == "subida" else f.name.endswith("_with_secrets.tar.gz"),
        })
    return backups


def resolver_copia(nombre: str) -> Path | None:
    """La copia con ese nombre dentro de get_backup_dir(), o None si no es una de las que lista
    list_config_backups. La API no acepta rutas: el patrón no admite ni `/` ni `.` fuera de la
    extensión, así que no lee ningún tar de fuera de esa carpeta."""
    if not _NOMBRE_COPIA.match(nombre):
        return None
    ruta = get_backup_dir() / nombre
    # is_file() sigue los enlaces: un enlace con nombre de copia llevaría a un tar de fuera.
    return ruta if ruta.is_file() and not ruta.is_symlink() else None


class _GzipAcotado(gzip.GzipFile):
    """Bounds what tarfile reads at once and, while `listando`, when all it reads is headers, what it reads in total."""
    listando = True
    cabeceras = 0

    def read(self, size: int | None = -1) -> bytes:
        if size is None or not 0 <= size <= (_MAX_CABECERA if self.listando else _MAX_LECTURA_DE_UNA_VEZ):
            raise tarfile.ReadError("header too large")
        if self.listando:
            self.cabeceras += size
            if self.cabeceras > _LIMITE_CABECERAS:
                raise tarfile.ReadError("too many headers")
        return super().read(size)

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        # Going back decompresses from the start again, and a header can lie about a size to get here.
        if self.listando and whence == io.SEEK_SET and not (
                self.tell() <= offset <= LIMITE_DESCOMPRIMIDO_BYTES + _LIMITE_CABECERAS):
            raise tarfile.ReadError("file sizes don't add up")
        return super().seek(offset, whence)


class _MiembroSencillo(tarfile.TarInfo):
    """Refuses what a small backup can use to fill the memory or the disk, and the app never writes: sparse files, and
    global headers, which tarfile copies into every file after them."""

    def _rechazar(self, *_args: object) -> tarfile.TarInfo:
        raise tarfile.ReadError("sparse files and global headers are not allowed")

    _proc_sparse = _proc_gnusparse_00 = _proc_gnusparse_01 = _proc_gnusparse_10 = _rechazar

    def _proc_pax(self, tar: tarfile.TarFile) -> tarfile.TarInfo:
        if self.type == tarfile.XGLTYPE:
            return self._rechazar()
        miembro = super()._proc_pax(tar)
        # Already applied. Thousands of short keys kept for each file would take many times what the header does.
        miembro.pax_headers = {}
        return miembro


@contextmanager
def _sin_recursion() -> Iterator[None]:
    """tarfile calls itself for each extended header in a row: too many of them are one more unreadable backup."""
    try:
        yield
    except RecursionError:
        raise tarfile.ReadError("too many headers in a row") from None


@contextmanager
def _abrir_copia(ruta: Path) -> Iterator[tarfile.TarFile]:
    with _GzipAcotado(ruta, "rb") as gz:
        with _sin_recursion():  # opening it already reads the first header
            tar = tarfile.open(fileobj=gz, mode="r:", tarinfo=_MiembroSencillo)
        with tar:
            yield tar


def _miembros(tar: tarfile.TarFile) -> Iterator[tarfile.TarInfo]:
    """The files of a backup opened with `_abrir_copia`, header by header. Go through it before reading any file."""
    with _sin_recursion():
        yield from tar
    tar.fileobj.listando = False


def _ocupa(config_dir: Path, nombre: str) -> int:
    """The size of the file a restore would replace, 0 if there is none (or its name isn't one inside `config_dir`)."""
    if posixpath.isabs(nombre) or ".." in Path(nombre).parts:
        return 0  # refused later by its name
    ruta = config_dir / nombre
    try:
        return ruta.lstat().st_size if ruta.is_file() else 0
    except (OSError, ValueError):
        return 0


def _motivo_por_tamano(tar: tarfile.TarFile, config_dir: Path | None) -> str | None:
    """Why the backup is too big to unpack here, or None. It goes header by header and stops at the first one over a
    limit, before decompressing that file, so call it before anything that lists the whole archive. Without
    `config_dir` the free disk doesn't count."""
    # The database is unpacked in the temporary folder too, to look at it.
    libre_temporal = shutil.disk_usage(tempfile.gettempdir()).free
    libre = shutil.disk_usage(config_dir).free if config_dir and config_dir.is_dir() else libre_temporal
    total = nuevo = 0
    for n, miembro in enumerate(_miembros(tar), 1):
        tamano = max(0, miembro.size)
        total += tamano
        if n > LIMITE_ARCHIVOS:
            return t("La copia no es válida: tiene demasiados archivos")
        if total > LIMITE_DESCOMPRIMIDO_BYTES:
            return t("La copia no es válida: descomprimida es demasiado grande")
        if config_dir is None:
            continue
        nuevo += tamano if miembro.name == _DB_NAME else max(0, tamano - _ocupa(config_dir, miembro.name))
        if nuevo > libre or (miembro.name == _DB_NAME and miembro.size > libre_temporal):
            return t("La copia no cabe en el disco: descomprimida ocupa más que los {mb} MB libres",
                     mb=(libre if nuevo > libre else libre_temporal) // 1024 ** 2)
    return None


def _motivo_para_no_restaurarla(copia: Path) -> str | None:
    """Why a copy the app has just made couldn't be restored later, whatever the free disk, or None."""
    try:
        with _abrir_copia(copia) as tar:
            return _motivo_por_tamano(tar, None)
    except _TAR_ILEGIBLE as exc:
        return texto_de_error(exc)


def _motivo_de_rechazo(tar: tarfile.TarFile, config_dir: Path, *, mirar_disco: bool = True) -> str | None:
    """Por qué no se puede restaurar esta copia, o None si se puede: algún miembro se saldría de
    config_dir (el filtro "data" de tarfile) o su base es de un esquema más nuevo que este código.
    Se mira antes de tocar nada: la base se coloca primero y un rechazo a medias dejaría la
    instalación a medio restaurar."""
    if motivo := _motivo_por_tamano(tar, config_dir if mirar_disco else None):
        return motivo
    miembros = tar.getmembers()
    for miembro in miembros:
        try:
            tarfile.data_filter(miembro, str(config_dir))
        except tarfile.FilterError as exc:
            return t("La copia no es segura ({name}): {motivo}", name=miembro.name, motivo=exc)
        # Solo nombres canónicos y relativos: «./emuwarez_uploadrr.db», «x/../emuwarez_uploadrr.db» o
        # «/emuwarez_uploadrr.db» (el filtro le quita la barra) son la base para la extracción pero no para
        # las comprobaciones de abajo, que la buscan por su nombre.
        if miembro.name != posixpath.normpath(miembro.name) or miembro.name.startswith("/"):
            return t("La copia no es válida: nombre no canónico «{name}»", name=miembro.name)
    # Lo que el filtro no ve porque mira cada miembro por separado: un nombre repetido (la segunda base se
    # colocaría sin haberse mirado), la base como algo que no es un fichero, o un fichero que es a la vez carpeta
    # (la extracción fallaría con la base ya cambiada). Las copias de la aplicación nunca lo tienen.
    nombres = [posixpath.normpath(m.name) for m in miembros]
    visto: set[str] = set()
    for nombre in nombres:
        if nombre in visto:
            return t("La copia no es válida: repite «{name}»", name=nombre)
        visto.add(nombre)
    ficheros = {n for m, n in zip(miembros, nombres) if not m.isdir()}
    for nombre in nombres:
        padre = posixpath.dirname(nombre)
        while padre:
            if padre in ficheros:
                return t("La copia no es válida: «{name}» es a la vez un fichero y una carpeta", name=padre)
            padre = posixpath.dirname(padre)
    if any(n == _DB_NAME and not m.isfile() for m, n in zip(miembros, nombres)):
        return t("La copia no es válida: su base de datos no es un fichero normal")
    base = next((m for m in miembros if m.name == _DB_NAME), None)
    if base is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        ruta = Path(tmp) / _DB_NAME
        with tar.extractfile(base) as origen, open(ruta, "wb") as destino:
            shutil.copyfileobj(origen, destino)
        version = _version_de_base(ruta)
        base_de_la_copia_es_sqlite = _es_sqlite(ruta)
        legible = _base_legible(ruta) if base_de_la_copia_es_sqlite else True
        ajena = base_de_la_copia_es_sqlite and legible and _es_de_otra_aplicacion(ruta)
    if not legible:
        # La cabecera dice SQLite pero no se puede leer (truncada o dañada): pondría una base rota.
        return t("La copia no es válida: su base de datos está dañada o incompleta")
    if ajena:
        return t("El archivo no es un backup de esta aplicación: su base de datos es de otra aplicación")
    viva = config_dir / _DB_NAME
    if not base_de_la_copia_es_sqlite and viva.exists() and viva.stat().st_size > 0 and _es_sqlite(viva):
        # _colocar_base la copiaría en crudo encima de una base que sí lo es, sin copia previa.
        return t("La copia no es válida: su base de datos no es una base SQLite y la actual sí")
    if version is not None and version > SCHEMA_VERSION:
        return t(
            "La copia es de una versión más nueva (esquema {version}) que esta aplicación (esquema {actual}): "
            "restaurarla dejaría la aplicación sin arrancar. Actualiza la imagen y restaura entonces.",
            version=version, actual=SCHEMA_VERSION,
        )
    return None


def _base_legible(ruta: Path) -> bool:
    """Si SQLite puede leer la base entera (PRAGMA quick_check sin errores)."""
    conn = sqlite3.connect(str(ruta))
    try:
        return conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


def _es_de_otra_aplicacion(ruta: Path) -> bool:
    """Si la base tiene tablas pero no app_state, que toda base de esta aplicación tiene. Una sin tablas sí vale."""
    conn = sqlite3.connect(str(ruta))
    try:
        tablas = {fila[0] for fila in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        conn.close()
    return bool(tablas) and "app_state" not in tablas


def _hay_subidas_en_marcha(viva: Path) -> bool:
    """Si la base viva tiene subidas o reenvíos a qBittorrent en marcha, o una cancelada cuyo hilo aún termina su paso.
    Se mira en la base: vale también desde el CLI, que no ve los hilos del servidor."""
    if not viva.exists() or viva.stat().st_size == 0 or not _es_sqlite(viva):
        return False
    from .upload_queue import _condicion_activa
    condicion, parametros = _condicion_activa()
    conn = sqlite3.connect(str(viva), timeout=30)
    try:
        columnas = {fila[1] for fila in conn.execute("PRAGMA table_info(upload_jobs)")}
        if "status" not in columnas:
            return False  # una base sin la tabla: no hay subidas
        if "reenvio_qbit_estado" in columnas:  # el CLI puede restaurar sobre una base anterior al esquema 55
            condicion += " OR reenvio_qbit_estado = 'en_curso'"
        return conn.execute(f"SELECT 1 FROM upload_jobs WHERE {condicion} LIMIT 1", parametros).fetchone() is not None
    finally:
        conn.close()


def _version_de_base(ruta: Path) -> int | None:
    """El esquema de una base, o None si no es SQLite o no lo dice."""
    conn = sqlite3.connect(str(ruta))
    try:
        return _version_guardada(conn)
    except sqlite3.DatabaseError:
        return None
    finally:
        conn.close()


def _tipo_de_copia(nombre: str) -> str:
    if nombre.startswith(PREFIJO_AUTOMATICA):
        return "automatica"
    if nombre.startswith(PREFIJO_ANTES_DE_RESTAURAR):
        return "antes_de_restaurar"
    return "subida" if nombre.startswith(PREFIJO_SUBIDA) else "manual"


def _retirar_antiguas(carpeta: Path, prefijo: str, conservar: int, salvo: tuple[str, ...] = (),
                      originales: tuple[str, ...] = ()) -> list[str]:
    """Borra las copias con ese prefijo más antiguas y deja las `conservar` últimas (mínimo 1), sin contar `salvo`.
    `originales` are never deleted, but they do count when they are among the last ones."""
    # El nombre lleva la fecha: ordena como el tiempo aunque el fichero se haya copiado o tocado.
    copias = sorted(c for c in carpeta.glob(f"{prefijo}*.tar.gz") if c.name not in salvo)
    retiradas = []
    for vieja in copias[:max(0, len(copias) - max(1, conservar))]:
        if vieja.name in originales:
            continue
        vieja.unlink(missing_ok=True)
        retiradas.append(vieja.name)
    return retiradas


def _leer_series(carpeta: Path) -> tuple[list[str], bool]:
    """A series left for days is over: what there is now may be other than what its first copy has."""
    try:
        datos = json.loads((carpeta / _SERIES).read_text(encoding="utf-8"))
        reciente = time.time() - (carpeta / _SERIES).stat().st_mtime < _DIAS_REINTENTOS * 86400
        return [str(n) for n in datos["primeras"]], bool(datos["abierta"]) and reciente
    except FileNotFoundError:
        return [], False
    except (ValueError, KeyError, TypeError):  # half written: any of the copies may be an original
        return sorted(c.name for prefijo in (PREFIJO_ANTES_DE_RESTAURAR, PREFIJO_NO_RESTAURABLE)
                      for c in carpeta.glob(f"{prefijo}*.tar.gz")), False


def _escribir_series(carpeta: Path, primeras: list[str], *, abierta: bool) -> None:
    parcial = carpeta / f"{_SERIES}.part"
    parcial.unlink(missing_ok=True)  # a restored archive may have left a link here
    with parcial.open("w", encoding="utf-8") as fichero:
        json.dump({"primeras": primeras, "abierta": abierta}, fichero)
        fichero.flush()
        os.fsync(fichero.fileno())
    parcial.replace(carpeta / _SERIES)


def _abrir_serie(carpeta: Path, copia: str) -> list[str]:
    """The first copy of each series, *copia* included unless this restore is a retry. OSError if it can't be noted."""
    primeras, seguia = _leer_series(carpeta)
    if not seguia:
        primeras = [*(p for p in primeras if p != copia), copia]
    _escribir_series(carpeta, primeras, abierta=True)
    return primeras


def _cerrar_serie(carpeta: Path, primeras: list[str]) -> None:
    """It never fails: the restore is already done, or didn't change anything."""
    try:
        _escribir_series(carpeta, primeras, abierta=False)
    except OSError as exc:
        logger.warning("No se pudo apuntar la restauración: %s", texto_de_error(exc))
        with suppress(OSError):  # an old date ends the series: the next restore isn't one of its retries
            os.utime(carpeta / _SERIES, (0, 0))


def _retirar_las_de_antes(carpeta: Path, *salvo: str) -> None:
    """Without the originals of the last series."""
    try:
        originales = tuple(_leer_series(carpeta)[0])
        for prefijo in (PREFIJO_ANTES_DE_RESTAURAR, PREFIJO_NO_RESTAURABLE):
            _retirar_antiguas(carpeta, prefijo, _COPIAS_ANTES_DE_RESTAURAR, salvo=salvo, originales=originales)
    except OSError as exc:  # no reason to refuse the restore
        logger.warning("No se pudieron borrar las copias antiguas: %s", texto_de_error(exc))


def _se_podria_restaurar(copia: Path) -> bool:
    """Whether a restore would take this copy, whatever the free disk."""
    try:
        with _abrir_copia(copia) as tar:
            return _motivo_de_rechazo(tar, _get_config_dir(), mirar_disco=False) is None
    except _TAR_ILEGIBLE:
        return False


def retirar_copias_automaticas(conservar: int, directorio: Path | None = None) -> list[str]:
    """Borra las copias automáticas más antiguas y deja las `conservar` últimas (mínimo 1), y la última que se pueda
    restaurar si ninguna de ellas se puede. Las manuales, las subidas, las de antes de restaurar y las
    pre-migracion-*.db no se tocan."""
    carpeta = directorio if directorio is not None else get_backup_dir()
    copias = sorted(carpeta.glob(f"{PREFIJO_AUTOMATICA}*.tar.gz"), reverse=True)
    if len(copias) <= max(1, conservar):
        return []
    buena = next((c.name for c in copias if _se_podria_restaurar(c)), None)
    fuera = buena is not None and buena not in {c.name for c in copias[:max(1, conservar)]}
    return _retirar_antiguas(carpeta, PREFIJO_AUTOMATICA, conservar, salvo=(buena,) if fuera else ())


def crear_copia_automatica(*, conservar: int, incluir_claves: bool = False, output_dir: Path | None = None) -> dict:
    """La copia de la tarea programada y, si salió bien, la retención. Sin claves salvo que se pida:
    con ellas sigue el camino de la copia manual con claves (nombre `_with_secrets`, archivo 0600)."""
    resultado = create_config_backup(
        output_dir=output_dir, prefijo=PREFIJO_AUTOMATICA, include_secrets=incluir_claves,
        confirmation=RESTORE_CONFIRMATION if incluir_claves else None,
    )
    if resultado["ok"]:
        resultado["retiradas"] = retirar_copias_automaticas(conservar, Path(resultado["archive_path"]).parent)
    return resultado


def _motivo_de_copia_invalida(ruta: Path) -> str | None:
    """Por qué no se queda una copia subida. Pasa las mismas comprobaciones que la restauración
    (_motivo_de_rechazo: filtro "data", nombres canónicos, base de un esquema que este código abre),
    para no guardar en backups/ algo que luego no se podría restaurar."""
    try:
        with _abrir_copia(ruta) as tar:
            if motivo := _motivo_por_tamano(tar, _get_config_dir()):
                return motivo
            if _DB_NAME not in tar.getnames():
                return t("El archivo no es un backup de esta aplicación: no lleva la base de datos")
            return _motivo_de_rechazo(tar, _get_config_dir())
    except _TAR_ILEGIBLE:
        return t("El archivo no es un backup (.tar.gz) válido")


def barrer_copias_a_medias() -> int:
    """Al arrancar: los .part de las copias y subidas que se cortaron con la aplicación (pueden llevar claves)."""
    restos = list(get_backup_dir().glob(".*.part"))
    for resto in restos:
        resto.unlink(missing_ok=True)
    return len(restos)


def avisar_migracion_sin_copia(conn: sqlite3.Connection) -> bool:
    """Al arrancar: si init_db actualizó la base sin poder copiarla antes, lo dice en la campana, una vez."""
    version = get_state(conn, "migracion_sin_copia")
    if not version:
        return False
    from .notification_center import emit
    conn.execute("DELETE FROM app_state WHERE key = 'migracion_sin_copia'")
    # Fuera de EVENT_TYPES a propósito, como backup_failed: la campana lo guarda aunque el usuario cerrara su lista.
    emit(conn, "migration_without_backup", t("La base de datos se actualizó sin copia previa"),
         t("No se pudo guardar la copia de antes de actualizar (esquema {version} → {actual}); comprueba el espacio "
           "libre en el disco. Para volver a la versión anterior solo vale una copia de seguridad de antes.",
           version=version, actual=SCHEMA_VERSION),
         level="warning")
    return True


class CopiaSubida:
    """Una copia que llega del navegador a trozos. Va a un temporal y solo se queda, con nombre propio
    en backups/, si es un .tar.gz con la base de datos dentro. Restaurarla es cosa de restore_config_backup."""

    def __init__(self) -> None:
        self._carpeta = get_backup_dir()
        self._temporal = self._carpeta / f".subida_{secrets.token_hex(6)}.part"
        self._fichero = _abrir_0600(self._temporal)
        self._bytes = 0

    def escribir(self, trozo: bytes) -> None:
        self._bytes += len(trozo)
        if self._bytes > LIMITE_SUBIDA_BYTES:
            raise ValueError(t("El archivo pasa de {mb} MB", mb=LIMITE_SUBIDA_BYTES // 1024 ** 2))
        self._fichero.write(trozo)

    def terminar(self) -> dict:
        self._fichero.close()
        motivo = _motivo_de_copia_invalida(self._temporal)
        if motivo:
            raise ValueError(motivo)
        nombre = f"{PREFIJO_SUBIDA}{datetime.datetime.now():%Y%m%d_%H%M%S}.tar.gz"
        os.replace(self._temporal, self._carpeta / nombre)
        return {"ok": True, "name": nombre, "size_bytes": self._bytes}

    def descartar(self) -> None:
        """Siempre al final: borra el temporal si la copia no llegó a quedarse."""
        self._fichero.close()
        self._temporal.unlink(missing_ok=True)


def restore_config_backup(
    backup_path: str,
    *,
    dry_run: bool = True,
    apply: bool = False,
    confirmation: str | None = None,
) -> dict:
    """Restores a backup archive to CONFIG_DIR.

    dry_run=True (default) previews only.
    apply=True requires confirmation=RESTAURAR_CONFIG and dry_run=False.
    Keys the backup doesn't carry (empty in its database, files not in it)
    stay as they are in the current install, except in a PREFIJO_ANTES_DE_RESTAURAR copy. Before applying, the current
    CONFIG_DIR goes to a PREFIJO_ANTES_DE_RESTAURAR copy with keys; without it nothing is restored.
    """
    path = Path(backup_path)
    if not path.exists():
        return {"ok": False, "dry_run": dry_run, "error": t("Archivo no encontrado: {path}", path=backup_path)}

    do_apply = apply and not dry_run
    if do_apply and confirmation != RESTORE_CONFIRMATION:
        return {
            "ok": False,
            "dry_run": dry_run,
            "error": t("Confirmación requerida: pasa confirmation='{token}'", token=RESTORE_CONFIRMATION),
        }

    config_dir = _get_config_dir()

    try:
        with _abrir_copia(path) as tar:
            motivo = _motivo_de_rechazo(tar, config_dir)
            members = [] if motivo else tar.getnames()
    except _TAR_ILEGIBLE:
        motivo = t("El archivo no es un backup (.tar.gz) válido: está incompleto o dañado")
    if motivo:
        return {"ok": False, "dry_run": dry_run, "error": motivo}

    if dry_run or not do_apply:
        return {
            "ok": True,
            "dry_run": True,
            "action": "preview",
            "archive": str(path),
            "target_dir": str(config_dir),
            "files_in_archive": len(members),
            "files": members[:50],
            "message": t("Previsualización — no se han restaurado archivos"),
        }

    with _restaurando:
        if rechazo := _rechazo_por_trabajo_en_marcha(config_dir):
            return rechazo
        return _aplicar_restauracion(path, config_dir, members)


@contextmanager
def background_db_writer():
    """Held by a background thread of this process (no sync, no task, no upload) while it writes into the database,
    so a restore waits for it instead of having it write into the restored copy. The maintenance operations hold it
    too (services/maintenance_runs.py), a backup being made would mix both databases."""
    global _background_writers
    with _background_writers_lock:
        _background_writers += 1
    try:
        yield
    finally:
        with _background_writers_lock:
            _background_writers -= 1


def _sincronizacion_o_tarea_en_marcha() -> bool:
    """A library, catalog or requests sync, a scheduled task or another background writer (background_db_writer)
    running in this process: it would go on writing into the restored database (its rows under other ids, its
    timestamps over the copy's). A maintenance operation counts from the request that started it, before its thread is
    one of those writers. Kept in memory by each of them, so the CLI, a process of its own, sees none and relies on the
    upload check."""
    from .emu_catalog import get_sync_progress
    from .library import get_lib_sync_progress
    from .maintenance_runs import running_operations
    from .requests import _SYNC_EN_CURSO, get_request_sync_progress
    from .scheduler import running_task_keys
    return bool(get_lib_sync_progress().get("active") or get_sync_progress().get("active")
                or _SYNC_EN_CURSO.locked() or get_request_sync_progress().get("active") or running_task_keys()
                or running_operations() or _background_writers)


def _rechazo_por_trabajo_en_marcha(config_dir: Path) -> dict | None:
    """The refusal of a restore while something would keep writing into the database it replaces. `en_marcha` marks it
    as a conflict that goes away by waiting (409 in the API)."""
    if _sincronizacion_o_tarea_en_marcha():
        return {"ok": False, "dry_run": False, "en_marcha": True,
                "error": t("No se ha restaurado nada: hay una sincronización, una tarea programada o una operación de "
                           "mantenimiento en marcha. Espera a que termine y vuelve a restaurar.")}
    return _rechazo_por_subidas_en_marcha(config_dir)


def _rechazo_por_subidas_en_marcha(config_dir: Path) -> dict | None:
    """El error de una restauración con subidas en marcha: sus hilos seguirían escribiendo en la base restaurada."""
    try:
        en_marcha = _hay_subidas_en_marcha(config_dir / _DB_NAME)
    except sqlite3.OperationalError as e:
        return {"ok": False, "dry_run": False,
                "error": t("No se ha restaurado nada: no se pudo comprobar si hay subidas en marcha ({motivo})",
                           motivo=texto_de_error(e))}
    if en_marcha:
        return {"ok": False, "dry_run": False, "en_marcha": True,
                "error": t("No se ha restaurado nada: hay subidas en marcha (o un reenvío a qBittorrent). Espera a "
                           "que terminen o cancélalas en Subidas, y vuelve a restaurar.")}
    return None


def _cerrar_subidas_de_la_copia() -> None:
    """Las subidas que la copia trae en marcha no tienen hilo: quedan fallidas, como al arrancar. Nunca lanza."""
    try:
        from .upload_queue import reconcile_interrupted_jobs
        reconcile_interrupted_jobs()
    except Exception:
        logger.warning("No se pudieron cerrar las subidas en marcha de la copia restaurada", exc_info=True)


def _forget_closed_trackers() -> None:
    """The requests the copy brings back of a tracker that has closed since, and the re-match the copy still owed:
    startup won't run again. Never raises."""
    try:
        from .requests import REMATCHED_KEY, forget_closed_trackers, rematch_in_background
        with db() as conn:
            forget_closed_trackers(conn)
            pending = (not get_state(conn, REMATCHED_KEY)
                       and conn.execute("SELECT 1 FROM request_items LIMIT 1").fetchone())
        if pending:
            rematch_in_background(done_key=REMATCHED_KEY)
    except Exception:
        logger.warning("No se pudieron borrar las peticiones de un tracker que ha cerrado", exc_info=True)


def _secuencia_mcp(conn: sqlite3.Connection) -> int:
    """The last MCP token id handed out in this database (0 without the table)."""
    try:
        row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'mcp_tokens'").fetchone()
    except sqlite3.OperationalError:  # no AUTOINCREMENT table yet: no sqlite_sequence
        return 0
    return int(row[0]) if row else 0


def _secuencia_mcp_de(db_file: Path) -> int:
    if not db_file.exists() or not _es_sqlite(db_file):
        return 0
    with closing(sqlite3.connect(str(db_file))) as conn:
        return _secuencia_mcp(conn)


def _vaciar_tokens_mcp(conn: sqlite3.Connection, desde_id: int = 0) -> int:
    """Deletes every MCP token and keeps new ids above `desde_id`, so an id the old database handed out (still
    shown in an open Settings page) never names a new client's token. NO confirma."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'mcp_tokens'").fetchone() is None:
        return 0  # a copy from before the table: nothing to revoke
    borrados = conn.execute("DELETE FROM mcp_tokens").rowcount  # any other failure stops the restore
    if desde_id > _secuencia_mcp(conn):
        if conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'mcp_tokens'", (desde_id,)).rowcount == 0:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('mcp_tokens', ?)", (desde_id,))
    return borrados


def _revocar_tokens_mcp(db_file: Path, desde_id: int = 0) -> None:
    """The restored copy may bring back MCP tokens revoked after it was made (a leaked one): none survive a restore,
    each client gets a new one. The copy's own file is emptied before it goes live (`_colocar_base`); this runs again
    after the migration, which may have created the table. A failure here fails the restore."""
    with closing(connect(db_file)) as conn:
        if _vaciar_tokens_mcp(conn, desde_id):
            logger.warning("Restaurada una copia: revocados los tokens MCP que traía")
        conn.commit()


def _cerrar_sesiones(conn: sqlite3.Connection) -> int:
    """Revokes every web session of a restored copy: one revoked after it was made (a leaked token) must not come back.
    Everyone logs in again, the admin too. NO confirma."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'auth_sessions'").fetchone() is None:
        return 0
    return conn.execute("UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP WHERE revoked_at IS NULL").rowcount


def _olvidar_enlaces_por_quitar(conn: sqlite3.Connection) -> None:
    """The links a restored copy still had to remove may be back in use since it was made, by an upload the copy does
    not know: at worst one is left over. NO confirma."""
    from .upload_execution.ciclo_de_vida import ENLACES_POR_QUITAR
    delete_state(conn, ENLACES_POR_QUITAR)


def _huella_usuarios(conn: sqlite3.Connection) -> tuple | None:
    """The live users as far as a restore must not lose them (see _HUELLA_USUARIOS); None without the table."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'").fetchone() is None:
        return None
    disponibles = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    columnas = [c for c in _HUELLA_USUARIOS if c in disponibles]
    lista = ", ".join(columnas)  # Only the fixed names above enter this SQL.
    return tuple(conn.execute(f"SELECT {lista} FROM users ORDER BY {lista}").fetchall()) if columnas else ()


def _leer_huella_usuarios(viva: Path) -> tuple | None:
    with closing(sqlite3.connect(viva.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as conn:
        return _huella_usuarios(conn)


def _conservar_usuarios(copia: sqlite3.Connection, viva: Path) -> tuple | None:
    """Puts the live users (their current passwords) in the migrated copy instead of the copy's own, so a restore
    never brings back a password changed since. On a fresh install, with no active admin yet, the copy's stay.
    Returns the fingerprint of the live users it decided on, for _colocar_base to check right before publishing
    (None without a live users table). NO confirma."""
    if not viva.exists() or not _es_sqlite(viva):
        return None
    with closing(sqlite3.connect(viva.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as conn:
        conn.execute("BEGIN")  # The fingerprint and the rows copied come from the same snapshot.
        huella = _huella_usuarios(conn)
        if huella is None:
            return None
        if conn.execute("SELECT 1 FROM users WHERE role = 'admin' AND is_active = 1").fetchone() is None:
            return huella
        en_la_copia = {r[1] for r in copia.execute("PRAGMA table_info(users)")}
        columnas = [r[1] for r in conn.execute("PRAGMA table_info(users)") if r[1] in en_la_copia]
        lista = ", ".join(f'"{c}"' for c in columnas)
        filas = conn.execute(f"SELECT {lista} FROM users").fetchall()
    copia.execute("DELETE FROM users")
    copia.executemany(f"INSERT INTO users ({lista}) VALUES ({', '.join('?' * len(columnas))})", filas)
    # The copy's sessions are already revoked: drop those whose user is gone, as the foreign key would.
    copia.execute("DELETE FROM auth_sessions WHERE user_id NOT IN (SELECT id FROM users)")
    return huella


def _aplicar_restauracion(path: Path, config_dir: Path, members: list[str]) -> dict:
    """La parte de restore_config_backup que escribe: la copia de lo que hay, la base, los ficheros y la migración."""
    # La de antes de restaurar va tal cual: también las claves vacías y los ficheros con claves que no estaban.
    exacta = path.name.startswith(PREFIJO_ANTES_DE_RESTAURAR)
    previa = guardada = None
    ajustes_previos: _AjustesRestauracion | None = None

    def capturar_ajustes(snapshot: Path) -> None:
        nonlocal ajustes_previos
        ajustes_previos = _leer_ajustes_para_restaurar(snapshot)

    if config_dir.exists():
        # Lo que se va a sobrescribir, con claves: es lo único con lo que se deshace una restauración equivocada.
        try:
            previa = create_config_backup(
                include_secrets=True, confirmation=RESTORE_CONFIRMATION, prefijo=PREFIJO_ANTES_DE_RESTAURAR,
                _capturar_base=capturar_ajustes, _aunque_no_se_pueda_restaurar=exacta)
        except (OSError, sqlite3.Error) as exc:
            return {"ok": False, "dry_run": False,
                    "error": t("No se ha restaurado nada: no se pudo guardar antes la configuración actual "
                               "({motivo})", motivo=texto_de_error(exc))}
        if not previa["ok"]:
            return {"ok": False, "dry_run": False,
                    "error": t("No se ha restaurado nada: no se pudo guardar antes la configuración actual "
                               "({motivo})", motivo=previa["error"])}
        guardada = Path(previa["archive_path"])
        if not previa["restaurable"]:
            # Undoing a restore always goes ahead.
            logger.warning("La copia %s no se podrá restaurar desde la aplicación", guardada.name)

        # Otra vez, ya con la copia hecha (tarda): una subida encolada mientras tanto no se pisa.
        if rechazo := _rechazo_por_trabajo_en_marcha(config_dir):
            guardada.unlink(missing_ok=True)
            return rechazo

    def donde_esta_lo_de_antes() -> str:
        if not guardada:
            return ""
        if not previa["restaurable"]:
            return t(". Lo que había antes está en {name}, pero supera los límites para restaurarla desde la aplicación",
                     name=guardada.name)
        return t(". Lo que había antes está en {name}: restáurala para deshacerlo", name=guardada.name)

    primeras: list[str] = []

    def abrir_serie() -> None:
        # Before the first change, or a restore cut short would leave its original as one more copy to be deleted.
        nonlocal primeras
        if guardada and not primeras:
            try:
                primeras = _abrir_serie(guardada.parent, guardada.name)
            except OSError as exc:
                raise _SinApuntar from exc

    def nada_ha_cambiado() -> None:
        nonlocal primeras
        if guardada and primeras and primeras[-1] == guardada.name:
            _cerrar_serie(guardada.parent, primeras[:-1])
        primeras = []

    base_colocada = sesiones_cerradas = False
    usuarios_previos = None
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
        ultimo_id_mcp = _secuencia_mcp_de(config_dir / _DB_NAME)
        conservadas: list[str] = []
        with _abrir_copia(path) as tar:
            # Again: the copy of what there was has just taken its part of the disk.
            if motivo := _motivo_por_tamano(tar, config_dir):
                if guardada:
                    guardada.unlink(missing_ok=True)
                return {"ok": False, "dry_run": False, "error": motivo}
            if guardada:
                _retirar_las_de_antes(guardada.parent, path.name, guardada.name)
            resto = []
            for member in tar.getmembers():
                if member.name.startswith(f"backups/{_SERIES}"):
                    continue  # which copies are kept here isn't for a restored archive to say
                if member.name != _DB_NAME or not member.isfile():
                    resto.append(member)
                    continue
                # Stage on the config filesystem, inside backups/ so a concurrent
                # archive won't include this private working copy.
                with tempfile.TemporaryDirectory(prefix=".restore-", dir=_get_backup_dir(config_dir)) as tmp:
                    restaurada = Path(tmp) / _DB_NAME
                    with tar.extractfile(member) as origen, _abrir_0600(restaurada) as destino:
                        shutil.copyfileobj(origen, destino)
                    viva = config_dir / _DB_NAME
                    es_sqlite = _es_sqlite(restaurada)
                    if not es_sqlite and ajustes_previos is not None:
                        # The live SQLite database may have appeared after preflight.
                        return {"ok": False, "dry_run": False, "error": t(
                            "La copia no es válida: su base de datos no es una base SQLite y la actual sí")}
                    if es_sqlite:
                        # Old tokens must not enter the pre-migration snapshot either.
                        with closing(sqlite3.connect(str(restaurada))) as copia:
                            _vaciar_tokens_mcp(copia, ultimo_id_mcp)
                            _cerrar_sesiones(copia)
                            copia.commit()
                    conservadas, en_crudo = _preparar_base_restaurada(
                        restaurada, viva, es_sqlite, ajustes_previos, exacta=exacta)
                    # The staged migration can take time. Don't overwrite a job
                    # that started after the earlier check.
                    if rechazo := _rechazo_por_trabajo_en_marcha(config_dir):
                        return rechazo
                    if es_sqlite:
                        # The migration may have created the table, and the live
                        # sequence may have advanced while the copy was staged.
                        ultimo_id_mcp = max(ultimo_id_mcp, _secuencia_mcp_de(viva))
                        with closing(sqlite3.connect(str(restaurada))) as copia:
                            _vaciar_tokens_mcp(copia, ultimo_id_mcp)
                            _cerrar_sesiones(copia)
                            _olvidar_enlaces_por_quitar(copia)
                            usuarios_previos = _conservar_usuarios(copia, viva)
                            copia.commit()
                    abrir_serie()
                    try:
                        _colocar_base(restaurada, viva, en_crudo=en_crudo, ajustes_previos=ajustes_previos,
                                      usuarios_previos=usuarios_previos)
                    except Exception:  # all or nothing: the live database is still the one there was
                        nada_ha_cambiado()
                        raise
                    base_colocada = True
                    sesiones_cerradas = es_sqlite
            abrir_serie()
            tar.extractall(path=config_dir, members=resto, filter="data")
        if exacta:
            _quitar_claves_que_no_estaban(config_dir, set(members))
        if (config_dir / _DB_NAME).exists() and _es_sqlite(config_dir / _DB_NAME):
            # The restored file is already migrated; cache its live schema.
            preparar_base(config_dir / _DB_NAME)
            _cerrar_subidas_de_la_copia()
            _revocar_tokens_mcp(config_dir / _DB_NAME, ultimo_id_mcp)
            _forget_closed_trackers()
    except _SinApuntar as exc:
        return {"ok": False, "dry_run": False, "error": t(
            "No se ha restaurado nada: no se pudo guardar antes la configuración actual ({motivo})",
            motivo=texto_de_error(exc.__cause__))}
    except _UsuariosCambiaron:
        return {"ok": False, "dry_run": False, "error": t(
            "No se ha restaurado nada: un usuario cambió durante la restauración (por ejemplo, su contraseña). "
            "Vuelve a intentarlo.")}
    except _AjustesCambiaron:
        return {"ok": False, "dry_run": False, "error": t(
            "No se ha restaurado nada: los ajustes cambiaron durante la restauración. Vuelve a intentarlo.")}
    except Exception as exc:
        logger.exception("La restauración de %s no se completó", path.name)
        if guardada and primeras:
            with suppress(OSError):  # again: what was unpacked may have replaced the note
                _escribir_series(guardada.parent, primeras, abierta=True)
        # Con la base ya colocada, sus subidas en marcha impedirían restaurar la copia que lo deshace.
        if base_colocada:
            _cerrar_subidas_de_la_copia()
        error = t("La restauración no se completó ({motivo})", motivo=texto_de_error(exc))
        error += donde_esta_lo_de_antes()
        if sesiones_cerradas:
            error += t(". Se han cerrado todas las sesiones: vuelve a iniciar sesión")
        # The copy's database may already be in place, its sessions all revoked: the UI must know it to keep this on screen.
        return {"ok": False, "dry_run": False, "error": error, "sesiones_cerradas": sesiones_cerradas}
    finally:
        # Whichever database is live now, restored or not, may carry another language; set_setting didn't write it.
        if (config_dir / _DB_NAME).exists():
            with suppress(sqlite3.Error), closing(connect(config_dir / _DB_NAME)) as conn:
                set_language(leer_ajuste(conn, "ui_language"))

    message = t("Restauración completada: {n} archivos", n=len(members))
    if conservadas:
        message += t(". Se han conservado {n} claves de la instalación actual que el backup no llevaba",
                     n=len(conservadas))
    message += donde_esta_lo_de_antes()
    if guardada:
        _cerrar_serie(guardada.parent, primeras[-_SERIES_GUARDADAS:])
    if sesiones_cerradas:
        message += t(". Se han cerrado todas las sesiones: vuelve a iniciar sesión")
    return {
        "ok": True,
        "dry_run": False,
        "action": "restored",
        "archive": str(path),
        "target_dir": str(config_dir),
        "files_restored": len(members),
        "secrets_kept": conservadas,
        "copia_previa": previa["archive_name"] if previa and previa["restaurable"] else None,
        # Every web session is revoked, the caller's too: the UI must not make authenticated requests after this.
        "sesiones_cerradas": sesiones_cerradas,
        "message": message,
    }


def _quitar_claves_que_no_estaban(config_dir: Path, en_la_copia: set[str]) -> None:
    """Borra los ficheros de _CON_CLAVES que la copia no lleva: en una copia con claves, es que no estaban."""
    for partes in _CON_CLAVES:
        ruta = config_dir.joinpath(*partes)
        # La copia no entra por un enlace: lo que hay detrás no falta, no lo vio.
        if any(config_dir.joinpath(*partes[:i]).is_symlink() for i in range(1, len(partes) + 1)):
            continue
        for f in ruta.rglob("*") if ruta.is_dir() else [ruta]:
            if f.is_file() and f.relative_to(config_dir).as_posix() not in en_la_copia:
                f.unlink()


def _canonica(key: str) -> str:
    """La grafía con punto de un alias antiguo (tmdb_api_key -> tmdb.api_key)."""
    return next((punto for punto, alias in CANONICAL_SETTING_ALIASES.items() if alias == key), key)


def _leer_ajustes_para_restaurar(ruta: Path) -> _AjustesRestauracion | None:
    """Read live configuration, excluding background instance health updates."""
    if not ruta.exists() or not _es_sqlite(ruta):
        return None
    with closing(sqlite3.connect(ruta.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        tablas = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('settings', 'instances')")}
        ajustes = all_settings(conn, strict=True) if "settings" in tablas else {}
        columnas = None
        filas = []
        if "instances" in tablas:
            disponibles = {r[1] for r in conn.execute("PRAGMA table_info(instances)")}
            # Older databases may not yet have every setting; retain their
            # actual column list so a missing field is not an empty value.
            columnas = tuple(c for c in ("type", "name", "url", "api_key", "enabled", "is_4k", "is_anime")
                             if c in disponibles)
            if columnas:
                proyeccion = ", ".join(columnas)  # Only the fixed names above enter this SQL.
                filas = conn.execute(f"SELECT {proyeccion} FROM instances ORDER BY {proyeccion}").fetchall()
        claves = {}
        if columnas is not None and {"type", "name", "api_key"}.issubset(columnas):
            claves = {(r["type"], r["name"]): r["api_key"] for r in filas if r["api_key"]}
        return _AjustesRestauracion(ajustes, columnas, tuple(tuple(r) for r in filas), claves)


def _conservar_claves(restaurada: Path, anteriores: _AjustesRestauracion) -> list[str]:
    """Preserve omitted secrets from the same database saved in the undo archive."""
    ajustes = {k: v for k, v in anteriores.ajustes.items() if v and es_secreto(k)}
    conservadas: list[str] = []
    conn = sqlite3.connect(str(restaurada))
    conn.row_factory = sqlite3.Row
    try:
        # Por la grafía con punto: si la copia trae el alias antiguo con valor,
        # la clave está, y ponerle al lado la actual la taparía. Se decide
        # antes de escribir nada, o la clave con punto recién puesta haría
        # creer que su alias también venía en la copia.
        faltan = [k for k in ajustes if not get_setting_canonical(conn, _canonica(k))]
        for key in faltan:
            set_setting(conn, key, ajustes[key])
            conservadas.append(key)
        for (tipo, nombre), api_key in anteriores.claves_instancias.items():
            try:
                cur = conn.execute(
                    "UPDATE instances SET api_key = ? WHERE type = ? AND name = ? AND api_key = ''",
                    (api_key, tipo, nombre),
                )
            except sqlite3.OperationalError:
                break  # una copia sin la tabla: no hay instancias que completar
            if cur.rowcount:
                conservadas.append(f"{tipo}:{nombre}")
        conn.commit()
    finally:
        conn.close()
    return conservadas


def _conservar_uploadrr(copia: sqlite3.Connection, anteriores: _AjustesRestauracion | None) -> None:
    """Which program runs an upload stays as it is here: an uploaded backup must not choose it."""
    actuales = anteriores.ajustes if anteriores is not None else {}
    for punto in ("uploadrr.path", "uploadrr.python_path"):
        for key in (punto, CANONICAL_SETTING_ALIASES[punto]):
            delete_setting(copia, key)
            if actuales.get(key):
                set_setting(copia, key, actuales[key])
    copia.commit()


def _preparar_base_restaurada(
    restaurada: Path, viva: Path, es_sqlite: bool, ajustes_previos: _AjustesRestauracion | None, *, exacta: bool,
) -> tuple[list[str], bool]:
    """Merge settings and migrate a SQLite copy before changing live files. `exacta` (undoing a restore) keeps its keys
    as they were, but not its Uploadrr: see _conservar_uploadrr."""
    # An empty live file still counts as a database for SQLite.
    viva_no_es_base = viva.exists() and viva.stat().st_size > 0 and not _es_sqlite(viva)
    en_crudo = viva_no_es_base or not es_sqlite
    fundir = not en_crudo and not exacta and ajustes_previos is not None
    conservadas = _conservar_claves(restaurada, ajustes_previos) if fundir else []
    if es_sqlite:
        # Keep the migration gate on the staged copy. The input archive and the
        # undo archive survive cleanup of the scratch database and its snapshot.
        with closing(connect(restaurada)) as copia:
            init_db(copia)
            _conservar_uploadrr(copia, ajustes_previos)
    return conservadas, en_crudo


def _publicar_base_en_crudo(restaurada: Path, viva: Path) -> None:
    """Publish atomically even if backups/ and the live database use different filesystems."""
    with restaurada.open("rb+") as fichero:
        os.fsync(fichero.fileno())
    try:
        os.replace(restaurada, viva)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise

    fd, nombre = tempfile.mkstemp(prefix=_PREFIJO_TEMPORAL_EN_CRUDO, suffix=".part", dir=viva.parent)
    parcial = Path(nombre)
    try:
        with os.fdopen(fd, "wb") as destino:
            os.chmod(parcial, 0o600)
            with restaurada.open("rb") as origen:
                shutil.copyfileobj(origen, destino)
            destino.flush()
            os.fsync(destino.fileno())
        os.replace(parcial, viva)
    finally:
        try:
            parcial.unlink(missing_ok=True)
        except OSError:
            logger.warning("No se pudo retirar el temporal de la restauración")


def _colocar_base(
    restaurada: Path, viva: Path, *, en_crudo: bool, ajustes_previos: _AjustesRestauracion | None,
    usuarios_previos: tuple | None = None,
) -> None:
    """Publish a prepared database using SQLite's backup API to preserve live WAL semantics.
    With *ajustes_previos* or *usuarios_previos*, abort if the live settings or users no longer match them."""
    vigilar = ajustes_previos is not None or usuarios_previos is not None
    if en_crudo:
        if vigilar:
            raise _AjustesCambiaron  # A previously readable database can no longer be compared.
        _publicar_base_en_crudo(restaurada, viva)
        olvidar_esquema()
        return
    try:
        with closing(sqlite3.connect(restaurada)) as src:
            paginas = src.execute("PRAGMA page_count").fetchone()[0]
            if vigilar and paginas <= 1:
                raise sqlite3.OperationalError("No se puede comprobar la restauración de una base de una sola página")
            with closing(sqlite3.connect(viva, timeout=30)) as dst:
                if not vigilar:
                    src.backup(dst)
                    return
                # connect() normally uses WAL; the guard relies on WAL readers
                # seeing committed settings while the backup holds the write lock.
                if dst.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                    raise sqlite3.OperationalError("La base viva necesita WAL para comprobar la restauración")
                comprobado = False

                def verificar_ajustes(estado: int, _restantes: int, _total: int) -> None:
                    nonlocal comprobado
                    if estado == sqlite3.SQLITE_OK and not comprobado:
                        # The first nonfinal step already holds the destination
                        # write lock. WAL still lets this reader see committed
                        # values; raising here rolls back the incomplete backup.
                        if ajustes_previos is not None and _leer_ajustes_para_restaurar(viva) != ajustes_previos:
                            raise _AjustesCambiaron
                        if usuarios_previos is not None and _leer_huella_usuarios(viva) != usuarios_previos:
                            raise _UsuariosCambiaron
                        comprobado = True

                # Never finish in the first step: its callback would run after commit.
                src.backup(dst, pages=min(128, paginas - 1), progress=verificar_ajustes)
    finally:
        olvidar_esquema()
