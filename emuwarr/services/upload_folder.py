"""Lo que se le entrega a Uploadrr para subir: enlaces dentro de /config/Uploadrr/uploads.

EL PROBLEMA. `torf` toma el nombre del torrent del nombre de la carpeta, y ese
nombre es la carpeta que recibe QUIEN SE DESCARGUE el release. Entregando la
carpeta de Sonarr tal cual, el torrent se llama "Season 1" — la ficha de
eMuwarez sí sale bien, porque el nombre se le pasa aparte con -mt, pero quien
lo baje se encuentra una carpeta "Season 1" en su disco.

LO QUE SE HACÍA ANTES, y por qué se quita: renombrar la carpeta de Sonarr al
título del release. Funcionaba, pero tocaba la biblioteca del usuario — y
Sonarr es quien gestiona esa carpeta. Además dejaba rutas guardadas apuntando
a un sitio que ya no existía, y de ahí salían nombres calculados con datos de
Radarr/Sonarr en vez de con el fichero.

LO QUE SE HACE AHORA. Una carpeta aparte, con el nombre del release, dentro de
/config/Uploadrr/uploads, y dentro ENLACES DUROS a los ficheros reales:

    …/Sherlock Hound/Season 1/cap1.mkv        ← intacto, de Sonarr
    /config/Uploadrr/uploads/Sherlock Hound S01 …/Sherlock.Hound.S01E01….mkv   ← enlace duro

Un enlace duro es otro nombre para los MISMOS datos: no ocupa disco, no copia
nada, y borrar uno de los dos no toca al otro. Uploadrr recibe la carpeta
nueva, el torrent se llama como debe, y la biblioteca no se toca.

CUÁNDO NO SE PUEDE. Un enlace duro exige que las dos rutas estén en el mismo
sistema de ficheros. Es habitual tener la configuración en un SSD y los medios
en otro disco, y ahí `os.link` falla con EXDEV. En ese caso se cae a un enlace
simbólico, que cruza sistemas de ficheros sin copiar, pero no es lo mismo:
Uploadrr lo resuelve y un archivo suelto sale con el nombre y la carpeta de
la biblioteca, y el original no cuenta el enlace (st_nlink), así que no se edita
en su sitio. La comprobación de la subida lo avisa.

TODO PASA POR AQUÍ, no solo los packs, y el nombre del fichero que se siembra se pone AQUÍ:
el fichero de la biblioteca conserva el nombre de Radarr/Sonarr (Jellyfin lo
lee así) y el enlace de uploads lleva el del release (shared_file_name.py). torf nombra el torrent
con el nombre del fichero o de la carpeta, así que es lo que recibe quien lo baje.

CUANDO HAY QUE EDITAR (nombres de pistas, título interno): un enlace duro es el
MISMO fichero, y escribir en él cambia también el torrent que ya sembrabas.
Entonces se usa una copia por reflink (`clone`): un inodo nuevo que comparte
los datos en disco hasta que se escribe en él, y solo copia lo que cambia.

UNA CARPETA POR TRACKER: cada subida va a `uploads/<TRACKER>/` (tracker_folder) y la del mismo contenido a otro tracker
enlaza lo ya preparado en la suya (link_tree): los mismos datos, sin ocupar más, y borrar una no toca a la otra. Lo de
antes de esto sigue sembrándose en la raíz, donde estaba.

Un fichero suelto se enlaza DIRECTAMENTE en la carpeta del tracker, nunca dentro de una
carpeta propia: metido en una, torf haría un torrent de varios ficheros con esa
carpeta dentro, y eso cambia el release (comprobado: singlefile vs multifile).

LO QUE NO HACE: borrarlo solo. Mientras siembres, esos enlaces son de donde
qBittorrent lee. Se borra al borrar la subida, no antes.
"""
from __future__ import annotations

import errno
import functools
import logging
import os
import secrets
import shutil
import stat
import threading
import time
from contextlib import contextmanager
from typing import Callable, Iterable, Iterator, Optional

from ..i18n import t
from ..integrations.base import texto_de_error

logger = logging.getLogger(__name__)

# Dentro de /config, que es el volumen que el usuario ya monta: no hay nada
# nuevo que configurar, y sobrevive a reconstruir la imagen.
UPLOADS_ROOT = os.environ.get("UPLOADRR_UPLOADS_DIR", "/config/Uploadrr/uploads")


def _parse_roots(raw: str) -> tuple[list[str], list[str]]:
    """`UPLOADRR_EXTRA_UPLOADS_DIRS`: absolute paths separated by ":", like PATH. Returns (paths, entries that are not
    an absolute path), the second for Diagnóstico."""
    entries = [r.strip() for r in raw.split(os.pathsep) if r.strip()]
    return ([os.path.normpath(r) for r in entries if r.startswith("/")],
            [r for r in entries if not r.startswith("/")])


# Extra uploads folders, one per disk, for media spread over disks (movies on one, series on another). A hard link
# can't leave its filesystem, so each file goes to the first folder where it gets one (UPLOADS_ROOT first), and to
# UPLOADS_ROOT with a symlink when none does. Empty (the default): only UPLOADS_ROOT, as before.
EXTRA_UPLOADS_ROOTS, INVALID_EXTRA_UPLOADS_ROOTS = _parse_roots(os.environ.get("UPLOADRR_EXTRA_UPLOADS_DIRS", ""))

# Whether an extra folder holds library items, per (database, folder): (the database's signature then, what was found).
_LIBRARY_CHECK: dict[tuple[str, str], tuple[tuple, Optional[str]]] = {}
# The SQL function that puts a stored path in path_mapping.windows_form, to match a Windows Radarr/Sonarr's paths.
_SQL_WINDOWS_FORM = "emu_windows_form"

# Crear un enlace y guardarlo en prepared_path, o comprobar que nadie lo usa y
# borrarlo, va de uno en uno: un borrado no se lleva el enlace de otra subida.
LINKS_LOCK = threading.Lock()
# El enlace de prueba (check_link) lleva el mismo nombre en todos los hilos y suma un enlace al original mientras
# existe: de uno en uno, y quien cuenta enlaces (reason_not_to_edit) no ve el de otro.
_PROBING = threading.RLock()


@contextmanager
def _pinned(source: str, roots: list[str] | None) -> Iterator[tuple[str, int | None]]:
    """(path to use for `source`, its descriptor). With `roots`, the file is opened first and what is linked or cloned
    is that one, checked to be inside them: a folder swapped for a symlink after checking the path changes nothing."""
    if roots is None or not hasattr(os, "O_PATH"):
        yield source, None
        return
    from .uploadrr_contract import path_within_allowed_roots
    fd = os.open(source, os.O_PATH | os.O_CLOEXEC)
    try:
        opened = f"/proc/self/fd/{fd}"
        if not path_within_allowed_roots(os.readlink(opened), roots):
            raise CouldNotPrepare(t("El archivo está fuera de los allowed_roots configurados: {path}", path=source))
        yield opened, fd
    except OSError as e:
        if e.filename == f"/proc/self/fd/{fd}":
            e.filename = source  # the path the user knows
        raise
    finally:
        os.close(fd)


def _link(source: str, target: str, roots: list[str] | None = None) -> str:
    """Enlace duro si se puede, simbólico si no. Devuelve cuál se usó. `roots`: see _pinned."""
    try:
        with _pinned(source, roots) as (origin, fd):
            if fd is None:
                os.link(origin, target)
            else:  # without src_dir_fd (unused: the path is absolute) Python may link the /proc entry itself
                os.link(origin, target, src_dir_fd=fd, follow_symlinks=True)
        return "duro"
    except OSError as e:
        if e.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK):
            raise
        # EXDEV: distinto sistema de ficheros. EPERM: algunos montajes (CIFS,
        # ciertos NFS) no permiten enlaces duros aunque no crucen nada.
        os.symlink(source, target)
        try:
            with _pinned(target, roots):  # it follows the path again: what it leads to now is what gets uploaded
                return "simbólico"
        except (CouldNotPrepare, OSError):
            os.unlink(target)
            raise


# El ioctl de Linux que usa `cp --reflink=always`.
_FICLONE = 0x40049409


def clone(source: str, target: str, *, approved: list[int] | None = None, roots: list[str] | None = None) -> None:
    """Copia por reflink: inodo propio, mismos datos en disco hasta que se edita. `roots`: see _pinned.

    Lanza OSError si el sistema de ficheros no lo admite (ext4, tmpfs, otro
    disco): nunca cae a una copia entera."""
    try:
        import fcntl
    except ImportError:
        raise OSError(errno.EOPNOTSUPP, "reflink no disponible en este sistema") from None
    with _pinned(source, roots) as (origin, _fd), open(origin, "rb") as src:
        if approved is not None:
            st = os.fstat(src.fileno())
            if not stat.S_ISREG(st.st_mode) or [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns] != approved:
                raise OSError(errno.ESTALE, os.strerror(errno.ESTALE))
        dst = open(target, "xb")
        try:
            with dst:
                fcntl.ioctl(dst.fileno(), _FICLONE, src.fileno())
        except BaseException:
            os.unlink(target)
            raise


def plain_link(source: str, target: str, *, roots: list[str] | None = None) -> str:
    """Lo que se hace con un fichero que no hay que editar. `roots`: see _pinned."""
    return t("enlace duro") if _link(source, target, roots) == "duro" else t("enlace simbólico")


def bare_name(name: str) -> str | None:
    """Un nombre sin carpetas: con "/" o ".." el enlace (y el borrado previo)
    caería fuera de la carpeta de subidas."""
    entry = os.path.basename(name) if name else ""
    return entry if entry == name and entry not in ("", ".", "..") else None


class CouldNotPrepare(Exception):
    """Un fichero no se pudo dejar en la carpeta de subidas; el mensaje dice por qué."""


def prepare_pack_folder(
    release_name: str,
    files: Iterable[tuple[str, str]],
    *,
    root: Optional[str] = None,
    prepare: Callable[[str, str], str] = plain_link,
) -> dict:
    """Deja lista la carpeta que se le pasa a Uploadrr y devuelve qué pasó.

    `nombre_release` es el título del pack, ya saneado como nombre de carpeta.
    `ficheros` son pares (ruta LOCAL del capítulo, nombre que lleva en el pack).
    `preparar(origen, destino)` pone cada uno y devuelve cómo lo hizo.

    Si la carpeta existe de antes (un reintento), se rehace: así no queda un
    capítulo viejo de una tanda anterior, ni un enlace propio que cuente como
    si otro compartiera el fichero.

    Sin `root`, la carpeta de subidas del primer capítulo (root_for): un pack va entero a una.
    """
    # Sin esto, un título vacío daba la propia raíz y se borraba entera.
    if not release_name.strip(" .") or os.path.basename(release_name) != release_name:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("El título del pack no vale como carpeta: «{name}»", name=release_name)]}

    files = [(f, n) for f, n in files if f]
    if not files:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("No hay ficheros que enlazar.")]}

    missing = [f for f, _ in files if not os.path.isfile(f)]
    if missing:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("No existe: {path}", path=f) for f in missing]}
    root = root or root_for(files[0][0])
    target = os.path.join(root, release_name)
    bad = [n for _, n in files if not bare_name(n)]
    if bad:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("Nombre de capítulo no válido: «{name}»", name=n) for n in bad]}

    try:
        if os.path.isdir(target):
            # Solo si es nuestra: nunca se borra algo que no hayamos creado.
            if in_uploads_folder(target, root=root):
                shutil.rmtree(target)
            else:
                return {"status": "blocked", "carpeta": None,
                        "errors": [t("La carpeta de destino no está bajo {root}: {path}", root=root, path=target)]}
        os.makedirs(target, exist_ok=True)
    except OSError as e:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("No se pudo preparar {path}: {error}", path=target, error=texto_de_error(e))]}

    methods: set[str] = set()
    try:
        for source, name in files:
            methods.add(prepare(source, os.path.join(target, name)))
    except (OSError, CouldNotPrepare) as e:
        shutil.rmtree(target, ignore_errors=True)
        return {"status": "blocked", "carpeta": None,
                "errors": [texto_de_error(e) if isinstance(e, CouldNotPrepare)
                           else t("No se pudieron enlazar los capítulos: {error}", error=texto_de_error(e))]}

    _mark_disk(root)
    return {"status": "ready", "carpeta": target, "errors": [],
            "metodos": sorted(methods), "cuantos": len(files)}


def prepare_disc_folder(
    release_name: str,
    disc_root: str,
    *,
    root: Optional[str] = None,
    link: Callable[[str, str], str] = plain_link,
) -> dict:
    """Deja en la carpeta de subidas un Blu-ray completo de carpeta (full_disc): `<nombre del release>/BDMV/…` y
    `CERTIFICATE/…`, con cada fichero enlazado tal cual. torf nombra el torrent con esa carpeta y Uploadrr encuentra en
    ella el BDMV. Lo demás de la carpeta del disco (el .nfo o el póster de Radarr) se queda fuera.

    Como un pack, si la carpeta ya existía (un reintento) se rehace."""
    from .full_disc import disc_files
    if not release_name.strip(" .") or not bare_name(release_name):
        return {"status": "blocked", "carpeta": None,
                "errors": [t("El título del disco no vale como carpeta: «{name}»", name=release_name)]}
    try:
        files = disc_files(disc_root)
    except OSError as e:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("No se pudo leer el disco en {path}: {error}", path=disc_root, error=texto_de_error(e))]}
    if not files:
        return {"status": "blocked", "carpeta": None,
                "errors": [t("No hay ficheros del disco (BDMV) en {path}", path=disc_root)]}
    # Sin `root`, la carpeta de subidas del disco (root_for, con uno de sus ficheros).
    root = root or root_for(files[0][0])
    target = os.path.join(root, release_name)
    real_target, real_disc = os.path.realpath(target), os.path.realpath(disc_root)
    # A disc that is (or holds, or sits inside) the target would be deleted by redoing it.
    if os.path.commonpath((real_target, real_disc)) in (real_target, real_disc):
        return {"status": "blocked", "carpeta": None,
                "errors": [t("El disco ya está en {path}: no se puede preparar encima de él", path=target)]}
    try:
        if os.path.lexists(target):
            # Solo si es nuestra: nunca se borra algo que no hayamos creado.
            if not in_uploads_folder(target, root=root) or not os.path.isdir(target) or os.path.islink(target):
                return {"status": "blocked", "carpeta": None,
                        "errors": [t("La carpeta de destino no está bajo {root}: {path}", root=root, path=target)]}
            shutil.rmtree(target)
        os.makedirs(target)
        methods: set[str] = set()
        for source, relative in files:
            destination = os.path.join(target, relative)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            methods.add(link(source, destination))
    except (OSError, CouldNotPrepare) as e:
        shutil.rmtree(target, ignore_errors=True)
        return {"status": "blocked", "carpeta": None,
                "errors": [texto_de_error(e) if isinstance(e, CouldNotPrepare) else
                           t("No se pudo enlazar el disco en {path}: {error}", path=target, error=texto_de_error(e))]}
    _mark_disk(root)
    return {"status": "ready", "carpeta": target, "errors": [], "metodos": sorted(methods), "cuantos": len(files)}


def prepare_single_file(
    file: str,
    name: Optional[str] = None,
    *,
    root: Optional[str] = None,
    prepare: Callable[[str, str], str] = plain_link,
) -> dict:
    """Pone UN fichero (película o capítulo) en la carpeta de subidas.

    Directamente en `root`, sin carpeta propia: dentro de una, torf haría un
    torrent de varios ficheros con esa carpeta dentro y el release dejaría de
    ser un fichero suelto.

    `nombre` es el de eMuwarez, que es lo que torf usa para nombrar el torrent;
    sin él se conserva el del fichero. Sin `root`, la carpeta de subidas que le toca (root_for).
    """
    if not file or not os.path.isfile(file):
        return {"status": "blocked", "ruta": None,
                "errors": [t("No existe: {path}", path=file or t("(sin ruta)"))]}
    root = root or root_for(file)
    if name is not None and not bare_name(name):
        return {"status": "blocked", "ruta": None, "errors": [t("Nombre no válido: «{name}»", name=name)]}
    if not ensure_root(root):
        return {"status": "blocked", "ruta": None,
                "errors": [t("No se pudo crear la carpeta de subidas: {path}", path=root)]}

    target = os.path.join(root, name or os.path.basename(file))
    try:
        # Lo que dejó un intento anterior: se rehace, y así tampoco cuenta como
        # otro enlace del mismo fichero. Salvo que sea el propio fichero.
        if os.path.lexists(target) and os.path.abspath(target) != os.path.abspath(file):
            os.unlink(target)
        method = prepare(file, target)
    except (OSError, CouldNotPrepare) as e:
        return {"status": "blocked", "ruta": None,
                "errors": [texto_de_error(e) if isinstance(e, CouldNotPrepare)
                           else t("No se pudo enlazar en {path}: {error}", path=root, error=texto_de_error(e))]}

    _mark_disk(root)
    return {"status": "ready", "ruta": target, "errors": [],
            "metodos": [method], "cuantos": 1}


def _db_signature(path) -> tuple:
    """Changes with every write to the database (its file or its WAL), from any connection or process."""
    sig = []
    for f in (str(path), str(path) + "-wal"):
        try:
            st = os.stat(f)
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


def _library_inside(root: str) -> tuple[Optional[str], Optional[str]]:
    """A library item's path inside `root` (as Radarr/Sonarr report it, or through a path mapping that lands inside
    it, or that it sits inside), or None; and, when the database can't be read, the reason instead, so the folder is
    left out rather than trusted. Remembered until the database is next written, so a sync is seen at once.

    A Windows Radarr/Sonarr's mapping (`D:\\Media`) matches its stored paths as resolve_local_path does: both in
    windows_form, so `D:\\Media\\x` and `d:/Media/x` count alike."""
    from ..database import connect, db_path
    from .path_mapping import get_path_mappings, is_windows_source, windows_form
    path = db_path()
    signature = _db_signature(path)
    key = (str(path), root)
    hit = _LIBRARY_CHECK.get(key)
    if hit and hit[0] == signature:
        return hit[1], None
    try:
        if not path.exists():
            return None, None
        conn = connect(path)
        try:
            real_root = os.path.realpath(root)
            # (prefix, whether it is a Windows Radarr/Sonarr's, matched in windows_form)
            prefixes = {(root.rstrip("/"), False), (real_root.rstrip("/"), False)}
            for m in get_path_mappings(conn):  # the reported paths of what the app reaches inside `root`
                windows = is_windows_source(m["from"])
                to = os.path.realpath(m["to"])
                frm = (windows_form(m["from"]) if windows else m["from"]).rstrip("/")
                if is_within(to, real_root):          # the mapping lands inside the folder: all of it
                    prefixes.add((frm, windows))
                elif is_within(real_root, to):        # the folder sits inside the mapping: its part
                    prefixes.add((frm + real_root[len(to.rstrip("/")):], windows))
            if any(windows for _prefix, windows in prefixes):
                conn.create_function(_SQL_WINDOWS_FORM, 1, lambda p: windows_form(p) if p else p, deterministic=True)
            found = None
            # A mapping from "/" leaves "" here: every absolute path, which the same query matches ("/" + anything).
            for prefix, windows in sorted(prefixes):
                column = f"{_SQL_WINDOWS_FORM}(path)" if windows else "path"
                row = conn.execute(f"SELECT path FROM library_items WHERE {column} = ? OR substr({column}, 1, ?) = ? "
                                   "LIMIT 1", (prefix, len(prefix) + 1, prefix + "/")).fetchone()
                if row:
                    found = row[0]
                    break
        finally:
            conn.close()
    except Exception as e:
        return None, t("no se pudo comprobar que no contiene la biblioteca ({error})", error=texto_de_error(e))
    _LIBRARY_CHECK[key] = (signature, found)
    return found, None


def ignored_extra_root(root: str) -> Optional[str]:
    """Why an extra uploads folder is not used, or None (see why_extra_root_is_ignored)."""
    return why_extra_root_is_ignored(root)[0]


def why_extra_root_is_ignored(root: str) -> tuple[Optional[str], Optional[str]]:
    """Why an extra uploads folder is not used (or None), and the library path that reason names (or None), read once
    so the two never disagree.

    - Missing: a disk that isn't mounted, and creating the folder would put uploads on the disk below it.
    - A mount point (a disk mounted on its own): the disk itself, not a folder of its own. Its library would count as
      upload links and be renamed, and media mounted elsewhere can't hard-link into it (a link never crosses mounts).
    - Holding library items: the same, for a folder that isn't a mount (`/data/media/series`, `/data`)."""
    try:
        if not os.path.isdir(root):
            return t("no existe: créala en el disco que le toca"), None
        if os.path.ismount(root):
            return t("es un punto de montaje (el disco entero): usa una carpeta propia dentro, p. ej. {path}",
                     path=os.path.join(root, "uploads", "emu")), None
    except OSError as e:
        return texto_de_error(e), None
    inside, unreadable = _library_inside(root)
    if inside:
        return t("contiene la biblioteca ({path}): usa una carpeta propia, fuera de las de Radarr y Sonarr",
                 path=inside), inside
    return unreadable, None   # a database that can't be read: its reason


def uploads_roots() -> list[str]:
    """Every uploads folder: UPLOADS_ROOT, then each usable extra one (UPLOADRR_EXTRA_UPLOADS_DIRS)."""
    roots = [UPLOADS_ROOT]
    for extra in EXTRA_UPLOADS_ROOTS:
        if extra and os.path.realpath(extra) not in {os.path.realpath(r) for r in roots} \
                and ignored_extra_root(extra) is None:
            roots.append(extra)
    return roots


def same_place(path: str) -> str:
    """`path` with its folder resolved but not itself (it may be a symlink to the media): two spellings of the same
    entry, through an alias of its uploads folder, compare equal."""
    path = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def tracker_folder(root: str, tracker_id: Optional[str]) -> str:
    """The folder of `root` (an uploads folder) that holds the uploads to that tracker, named by its Uploadrr code."""
    from . import trackers
    return os.path.join(root, trackers.obtener(trackers.id_of({"tracker": tracker_id})).uploadrr)


def holds_library_files(conn, path: str) -> bool:
    """Whether a library item is `path` or is in it, whatever spelling the library has: an alias, or the path Radarr or
    Sonarr sees, with its mapping."""
    from .path_mapping import get_path_mappings, resolve_local_path
    here, mappings = same_place(path), get_path_mappings(conn)
    # Every item: an alias may have any name, so the text says nothing. Each folder is resolved once.
    resolved = functools.cache(os.path.realpath)
    for row in conn.execute("SELECT path FROM library_items WHERE path != ''"):
        folder, name = os.path.split(os.path.abspath(resolve_local_path(row["path"], mappings=mappings)))
        item = os.path.join(resolved(folder), name)
        # The item may itself be a symlink to what is in the uploads folder.
        if any((p + os.sep).startswith(here + os.sep)
               for p in ((item, os.path.realpath(item)) if os.path.islink(item) else (item,))):
            return True
    return False


def is_shared_folder(path: str) -> bool:
    """Whether `path` is an uploads folder or a tracker's, or holds one, by any path, also if a pack from before had
    that very name: what is in it is everyone's."""
    from . import trackers
    shared = (f for r in uploads_roots() for f in (r, *(tracker_folder(r, tk) for tk in trackers.TRACKERS)))
    real = os.path.realpath(path)
    return any(is_within(os.path.realpath(f), real) for f in shared)


def folder_of(path: str) -> Optional[tuple[str, str]]:
    """(uploads folder, folder holding `path`), both spelled as configured, when `path` sits right in an uploads folder
    (uploads from before each tracker had its own) or in one of its tracker folders. None anywhere else."""
    from . import trackers
    root = root_of(path)
    if root is None:
        return None
    inside = os.path.relpath(os.path.realpath(os.path.dirname(os.path.abspath(path))), os.path.realpath(root))
    if inside == os.curdir:
        return root, root
    for tracker in trackers.TRACKERS.values():
        if inside == tracker.uploadrr:
            return root, os.path.join(root, tracker.uploadrr)
    return None


def _fail(error: OSError) -> None:
    raise error  # os.walk skips by itself a folder it can't list, and two trees could then look the same


def _tree(folder: str) -> set[str]:
    """Its files, and the symlinks to folders, which os.walk doesn't enter: what they lead to counts too."""
    return {os.path.relpath(os.path.join(d, f), folder) for d, dirs, files in os.walk(folder, onerror=_fail)
            for f in [*files, *(s for s in dirs if os.path.islink(os.path.join(d, s)))]}


def same_content(a: Optional[str], b: Optional[str]) -> bool:
    """Whether two entries make the same torrent without reading them: the same place, or the same name with the same
    data on disk (hard links of one file; a folder, file by file). Uploadrr has its own copy (mismo_contenido in
    uploadrr/src/utils/meta.py): both must agree on whose `tmp/<nombre>` is."""
    if not a or not b:
        return False
    try:
        a, b = os.path.realpath(a), os.path.realpath(b)
        if a == b:
            return True
        if os.path.basename(a) != os.path.basename(b):
            return False
        if not (os.path.isdir(a) and os.path.isdir(b)):
            return os.path.isfile(a) and os.path.isfile(b) and os.path.samefile(a, b)
        files = _tree(a)
        return bool(files) and files == _tree(b) \
            and all(os.path.samefile(os.path.join(a, f), os.path.join(b, f)) for f in files)
    except (OSError, ValueError):  # ValueError: a path with a NUL in it
        return False


def link_tree(source: str, target: str) -> bool:
    """Hard links in `target` what an upload has prepared in `source`; a symlink is made again to the same file, never
    to `source`, which can be deleted. What a failed attempt left in `target` is redone. False, with nothing left
    there, if it can't."""
    def put(origin: str, destination: str) -> None:
        if os.path.islink(origin):
            os.symlink(os.path.join(os.path.dirname(origin), os.readlink(origin)), destination)
        elif os.path.isdir(origin):
            os.mkdir(destination)
            for name in os.listdir(origin):
                put(os.path.join(origin, name), os.path.join(destination, name))
        else:
            os.link(origin, destination)
    if not in_uploads_folder(target):  # its folder is a symlink to elsewhere: nothing there could be deleted later
        return False
    if os.path.lexists(target):
        if same_content(source, target):
            return True
        if not delete_from_uploads(target):
            return False
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        put(source, target)
        return True
    except OSError as e:
        logger.warning("No se pudo enlazar %s en %s: %s", source, target, texto_de_error(e))
        delete_from_uploads(target)
        return False


def root_of(path: Optional[str]) -> Optional[str]:
    """The uploads folder `path` is in, or None. The innermost one, if one sits inside another."""
    if not path:
        return None
    return max((r for r in uploads_roots() if in_uploads_folder(path, root=r)),
               key=lambda r: len(os.path.realpath(r)), default=None)


# Left in an extra uploads folder by the first upload prepared there, so it lives on that disk: when the disk is not
# mounted, whatever sits at the same path underneath (empty or not) lacks it.
DISK_MARKER = ".emuwarr-uploads"


def _used_before(root: str) -> bool:
    """Whether qBittorrent may seed something from `root`: a prepared path there of an upload that went out (completed,
    or its torrent uploaded), or a seeded link remembered after its row went. A failed or cancelled try seeds nothing.
    True when it can't be told: then the folder is not marked."""
    from ..database import db, get_json_state
    from .upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    # By path components, both sides as written and as resolved (a record and the setting may use different
    # spellings of the folder; a symlinked alias still resolves while the disk behind it is unmounted).
    folders = {os.path.abspath(root), os.path.realpath(root)}

    def inside(p: Optional[str]) -> bool:
        if not p:
            return False
        p = os.path.abspath(p)
        spellings = {p, same_place(p)}  # the parent only: the record itself may be a symlink to the media
        return any(is_within(s, f) and s != f for s in spellings for f in folders)
    try:
        with db() as conn:
            rows = conn.execute("SELECT prepared_path FROM upload_jobs WHERE prepared_path IS NOT NULL "
                                "AND (status = 'completed' OR torrent_subido = 1)").fetchall()
            if any(inside(r[0]) for r in rows):
                return True
            return any(inside(p) for p in get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) or [])
    except Exception:
        logger.warning("No se pudo mirar si la carpeta de subidas %s ya se usó", root, exc_info=True)
        return True


def _mark_disk(root: Optional[str]) -> None:
    """Leaves the marker in a new extra uploads folder after its first upload. Not in one an earlier upload already
    seeds from: without its marker that may be the directory underneath while its disk is unmounted, and marking it
    would make the links remembered there look deleted. The marker comes back by hand (the guide says so)."""
    # `root` may be a tracker's folder: the marker goes in the uploads folder that holds it.
    if root and root not in EXTRA_UPLOADS_ROOTS:
        root = configured_root_of(root) or root
    if not root or root == UPLOADS_ROOT:
        return
    marker = os.path.join(root, DISK_MARKER)
    if os.path.lexists(marker) or _used_before(root):
        return
    try:
        with open(marker, "x", encoding="utf-8") as f:
            f.write("eMuwarr uploads folder on this disk (UPLOADRR_EXTRA_UPLOADS_DIRS). Keep this file.\n")
    except FileExistsError:
        pass
    except OSError:
        logger.warning("No se pudo marcar la carpeta de subidas %s", root, exc_info=True)


def disk_marked(root: str) -> bool:
    """Whether an extra uploads folder is fine as to its marker: it has it, or nothing has used it yet."""
    return os.path.isfile(os.path.join(root, DISK_MARKER)) or not _used_before(root)


def folder_reachable(root: Optional[str]) -> bool:
    """Whether what is (or isn't) in uploads folder `root` can be trusted right now. The main one: if it exists, as
    always. An extra one: in use and holding the marker its first upload left, since without it this may be the bare
    directory (empty or not) under an unmounted disk. True for None (not ours to judge)."""
    if root is None:
        return True
    if root == UPLOADS_ROOT:
        return os.path.isdir(root)
    return root in uploads_roots() and os.path.isfile(os.path.join(root, DISK_MARKER))


def configured_root_of(path: Optional[str]) -> Optional[str]:
    """Like root_of, among every configured folder, usable or not (an extra one whose disk is unmounted): the
    innermost that holds `path`, or None."""
    if not path:
        return None
    return max((r for r in [UPLOADS_ROOT, *EXTRA_UPLOADS_ROOTS] if in_uploads_folder(path, root=r)),
               key=lambda r: len(os.path.realpath(r)), default=None)


def root_for(file: Optional[str]) -> str:
    """The uploads folder for `file`: the first one where it gets a hard link, else UPLOADS_ROOT (where it goes with
    a symlink, as with a single folder). With no extra folder, always UPLOADS_ROOT, without probing."""
    roots = uploads_roots()
    if len(roots) == 1 or not file:
        return UPLOADS_ROOT
    if os.path.isdir(file):  # a disc folder: any of its files says which disk it is on
        file = next((os.path.join(d, f) for d, _s, fs in os.walk(file) for f in sorted(fs)
                     if os.path.isfile(os.path.join(d, f)) and not os.path.islink(os.path.join(d, f))), None)
        if not file:
            return UPLOADS_ROOT
    for root in roots:
        if root != UPLOADS_ROOT and not disk_marked(root):
            # Used before and now without its marker: maybe the directory under its unmounted disk. Nothing new goes
            # there (remounting would hide it) until Diagnóstico's warning is dealt with.
            continue
        probe = check_link(file, root=root)
        if probe["ok"] and probe["tipo"] == "duro":
            return root
    logger.info("Ninguna carpeta de subidas admite un enlace duro de %s: va a %s", file, UPLOADS_ROOT)
    return UPLOADS_ROOT


def in_uploads_folder(path: str, *, root: Optional[str] = None) -> bool:
    """Si la ruta está en la carpeta de subidas, aunque sea un enlace simbólico
    que apunta a la biblioteca. Sin `root`, en cualquiera de ellas (uploads_roots).

    Mira el realpath del PADRE, no el de la ruta: resolver el enlace la dejaría
    fuera de la raíz.
    """
    if root is None:
        return any(in_uploads_folder(path, root=r) for r in uploads_roots())
    # La propia carpeta de subidas («uploads/», «uploads/.», «uploads/x/..») no está dentro de sí misma.
    if os.path.basename(os.path.normpath(path)) in ("", ".", "..") or os.path.realpath(path) == os.path.realpath(root):
        return False
    parent, root = os.path.realpath(os.path.dirname(path)), os.path.realpath(root)
    # Por componentes: con startswith, /data/uploads-old pasaba por /data/uploads.
    return os.path.commonpath((parent, root)) == root


def is_within(path: str, folder: str) -> bool:
    """Si `ruta` es `carpeta` o está dentro, por componentes y sin resolver enlaces: «/x/./P/E01» está en «/x/P» y
    «/x/P2/E01», no."""
    path, folder = os.path.abspath(path), os.path.abspath(folder)
    return os.path.commonpath((path, folder)) == folder


def covers_library(roots: Iterable[str], *, root: Optional[str] = None) -> Optional[str]:
    """Por qué no vale la carpeta de subidas si es una ruta permitida (allowed_roots) o la contiene: los archivos de la
    biblioteca contarían como «en la carpeta de subidas» y se renombrarían. None si no. Sin `root`, mira todas."""
    if root is None:
        return next((r for r in (covers_library(roots, root=u) for u in uploads_roots()) if r), None)
    real = os.path.realpath(root)
    inside = next((r for r in roots if r and os.path.commonpath((os.path.realpath(r), real)) == real), None)
    if inside is None:
        return None
    return t("La carpeta de subidas ({root}) es o contiene la ruta permitida {inside}, donde está la biblioteca: sus "
             "archivos se tomarían por enlaces de subida y se renombrarían. Pon UPLOADRR_UPLOADS_DIR en una carpeta "
             "propia, p. ej. /data/uploads/emu.", root=root, inside=inside)


def delete_from_uploads(path: Optional[str], *, root: Optional[str] = None) -> bool:
    """Borra de la carpeta de subidas, sea una carpeta de pack o un fichero
    suelto. Solo borra ENLACES: lo de verdad sigue en la biblioteca.

    Nunca toca nada fuera de la carpeta de subidas — `prepared_path` puede
    apuntar a la biblioteca en subidas viejas, anteriores a que todo pasara por
    aquí, y borrar una subida no puede llevarse el fichero del usuario.
    Sin `root`, vale cualquiera de las carpetas de subidas.
    """
    if not path or not os.path.lexists(path):
        return False
    if not in_uploads_folder(path, root=root):
        logger.warning("No se borra %s: está fuera de %s", path, root or ", ".join(uploads_roots()))
        return False
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
        return True
    except OSError:
        logger.warning("No se pudo borrar de la carpeta de subidas: %s", path, exc_info=True)
        return False


def ensure_root(root: Optional[str] = None) -> bool:
    """Deja la carpeta de subidas creada y lista. Se llama al arrancar, para
    que exista antes de la primera subida en vez de aparecer a mitad. Sin `root`, todas (uploads_roots)."""
    if root is None:
        return all([ensure_root(r) for r in uploads_roots()])
    try:
        os.makedirs(root, exist_ok=True)
        return True
    except OSError:
        logger.warning("No se pudo crear la carpeta de subidas %s", root, exc_info=True)
        return False


def _seeded_through_symlink(file: str, conn) -> Optional[str]:
    """Por qué no se edita `fichero` si una subida que siembra (o la de un enlace sembrado sin fila) apunta a él con
    un enlace simbólico: el fichero suelto que es su `prepared_path`, o un capítulo de la carpeta del pack. También si
    no se pudo mirar una de esas rutas (una que ya no existe no siembra nada). None si no."""
    from ..database import db, get_json_state
    from .upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    if conn is None:
        with db() as own:
            return _seeded_through_symlink(file, own)
    real = os.path.realpath(file)
    paths = {f["prepared_path"] for f in conn.execute(
        "SELECT prepared_path FROM upload_jobs WHERE prepared_path IS NOT NULL "
        "AND (status NOT IN ('cancelled', 'failed') OR torrent_subido = 1)")}
    paths |= set(get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) or [])
    doubtful = None
    for path in paths:
        try:
            links = [e.path for e in os.scandir(path)] if stat.S_ISDIR(os.lstat(path).st_mode) else [path]
        except FileNotFoundError:
            # Gone, unless its uploads folder can't be seen right now (an extra one whose disk is unmounted).
            if not folder_reachable(configured_root_of(path)):
                doubtful = doubtful or t("no se puede mirar {path}: su carpeta de subidas no está disponible ahora",
                                         path=path)
            continue
        except OSError as e:
            doubtful = doubtful or t("no se pudo mirar si {path} lo siembra con un enlace simbólico ({error})", path=path,
                                      error=texto_de_error(e))
            continue
        if any(os.path.islink(e) and os.path.realpath(e) == real for e in links):
            return t("lo siembra una subida a través de un enlace simbólico")
    return doubtful


def reason_not_to_edit(file: str, conn, *, root: Optional[str] = None, replaced: int = 0) -> Optional[str]:
    """Por qué no se edita `fichero` en su sitio (un torrent puede sembrarlo), o None.

    Un enlace simbólico de la carpeta de subidas no suma a `st_nlink`: con la carpeta en otro disco, el original
    parece no compartido aunque otra subida lo siembre a través de él. Sin poder probar el enlace no se sabe, y no se
    edita; y un simbólico de una subida de cuando la carpeta estaba en otro disco tampoco lo dice la prueba de hoy.
    `replaced`: hard links that will be gone by the time it is edited."""
    with _PROBING:  # another thread's probe link doesn't count as a hard link
        links = os.stat(file).st_nlink - replaced
        if links > 1:
            return t("lo comparten {n} enlaces duros (un torrent que siembra o una subida anterior)", n=links)
        probe = check_link(file, root=root)
    if not probe["ok"]:
        return t("no se puede comprobar el enlace en la carpeta de subidas ({error})", error=probe["error"])
    if probe["tipo"] == "simbólico":
        return t("se enlaza con un enlace simbólico (la carpeta de subidas está en otro disco), que no cuenta como "
                 "enlace: puede sembrarlo un torrent")
    return _symlinked_from_another_folder(file) or _seeded_through_symlink(file, conn)


def _several_disks(roots: list[str]) -> bool:
    """Whether uploads may live on more than one disk: several uploads folders, or a tracker's folder mounted apart."""
    from . import trackers

    def device(path: str) -> Optional[int]:
        try:
            return os.stat(path).st_dev
        except OSError:  # not there yet: nothing in it
            return None
    return len(roots) > 1 or any(
        device(tracker_folder(root, tk)) not in (None, device(root)) for root in roots for tk in trackers.TRACKERS)


def _symlinked_from_another_folder(file: str) -> Optional[str]:
    """With several disks for the uploads (_several_disks), a file that now gets a hard link may still be seeded through
    a symlink in another folder, whose row may be gone: so all are looked at, down to a pack inside a tracker's. None if
    no symlink points at it; a folder that can't be read counts as one that might."""
    roots = uploads_roots()
    if not _several_disks(roots):
        return None
    real = os.path.realpath(file)
    for root in roots:
        try:
            entries = level = list(os.scandir(root))
            for _depth in range(2):
                below: list[os.DirEntry] = []
                for entry in level:
                    if entry.is_dir(follow_symlinks=False):
                        try:
                            below.extend(os.scandir(entry.path))
                        except FileNotFoundError:  # a pack deleted meanwhile: the rest still counts
                            pass
                entries, level = entries + below, below
        except FileNotFoundError:
            continue
        except OSError as e:
            return t("no se pudo mirar si {path} lo siembra con un enlace simbólico ({error})", path=root,
                     error=texto_de_error(e))
        if any(e.is_symlink() and os.path.realpath(e.path) == real for e in entries):
            return t("lo siembra una subida a través de un enlace simbólico")
    return None


def check_link(file: str, *, root: Optional[str] = None) -> dict:
    """Si se puede enlazar ESE fichero dentro de la carpeta de subidas.

    Se comprueba haciéndolo de verdad y deshaciéndolo, no deduciéndolo de los
    números de dispositivo: hay montajes (CIFS, algunos NFS) donde los dos
    lados dan el mismo `st_dev` y aun así `os.link` falla con EPERM. Cuesta
    microsegundos y no puede equivocarse.

    Devuelve {ok, tipo, error}. `tipo` es "duro" o "simbólico". El segundo
    significa que la carpeta de subidas está en otro disco: se puede subir, pero
    Uploadrr resuelve el enlace y un archivo suelto sale con el nombre de la
    biblioteca, sembrando el original.

    Sin `root`, la carpeta que le toca (root_for). `root` en la respuesta dice cuál se probó.
    """
    if root is None:
        return check_link(file, root=root_for(file))
    if not ensure_root(root):
        return {"ok": False, "tipo": None, "root": root,
                "error": t("No se pudo crear la carpeta de subidas: {path}", path=root)}
    if not file or not os.path.isfile(file):
        return {"ok": False, "tipo": None, "root": root,
                "error": t("No existe el archivo con el que probar: {path}", path=file or t("(sin ruta)"))}

    probe = os.path.join(root, f".prueba-enlace-{os.getpid()}")
    with _PROBING:
        try:
            if os.path.lexists(probe):
                os.unlink(probe)
            kind = _link(file, probe)
            return {"ok": True, "tipo": kind, "error": None, "root": root}
        except OSError as e:
            return {"ok": False, "tipo": None, "error": f"{root}: {texto_de_error(e)}", "root": root}
        finally:
            try:
                if os.path.lexists(probe):
                    os.unlink(probe)
            except OSError:
                pass


def can_clone(file: str, *, root: Optional[str] = None) -> bool:
    """Whether `file` gets a reflink copy (`clone`) in the uploads folder `root` (without it, the one it would go to):
    tried for real and undone, like check_link."""
    root = root or root_for(file)
    probe = os.path.join(root, f".prueba-enlace-{os.getpid()}")
    with _PROBING:
        try:
            os.makedirs(root, exist_ok=True)
            if os.path.lexists(probe):
                os.unlink(probe)
            clone(file, probe)
            os.unlink(probe)
            return True
        except OSError:
            return False


_VISIBILITY_PROBE = ".prueba-qbit-"
_STALE_PROBE_SECONDS = 3600


def _remove_stale_probes(folder: str) -> None:
    """The probe folders a killed process left in `folder`, by age: a recent one may belong to another check."""
    try:
        with os.scandir(folder) as entries:
            stale = [e.path for e in entries if e.name.startswith(_VISIBILITY_PROBE)
                     and time.time() - e.stat(follow_symlinks=False).st_mtime > _STALE_PROBE_SECONDS]
        for path in stale:
            os.rmdir(path)      # only if it is an empty folder
    except OSError:
        logger.debug("No se pudieron limpiar las carpetas de prueba de %s", folder, exc_info=True)


@contextmanager
def visibility_probes(skip: Callable[[str], bool] = lambda folder: False) -> Iterator[dict[str, str]]:
    """An empty folder with a name of its own inside each uploads folder, as {probe: uploads folder}, removed at the
    end. qBittorrent finding it proves that both see the same folder at the same path, not just one with that name. The
    path is the resolved one, the one Uploadrr gives qBittorrent. An uploads folder where it can't be created is left
    out, and one `skip` says to leave out, by its resolved path, too (qBittorrent gets another path for it)."""
    probes: dict[str, str] = {}
    try:
        for root in uploads_roots():
            folder = os.path.realpath(root)
            if skip(folder):
                continue
            _remove_stale_probes(folder)
            probe = os.path.join(folder, f"{_VISIBILITY_PROBE}{secrets.token_hex(8)}")
            try:
                os.mkdir(probe)
                probes[probe] = root
                os.chmod(probe, 0o755)  # qBittorrent may run as another user
            except OSError as e:
                logger.info("No se pudo crear la carpeta de prueba en %s: %s", root, texto_de_error(e))
        yield probes
    finally:
        for probe in probes:
            try:
                os.rmdir(probe)
            except OSError:
                logger.warning("No se pudo borrar la carpeta de prueba %s", probe, exc_info=True)
