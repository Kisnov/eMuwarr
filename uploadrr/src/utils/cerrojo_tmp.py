"""One lock per `tmp/<uuid>` name, so two Uploadrr processes never work on the same one at once.

Two different files with the same name share `tmp/<uuid>` (a symlinked library file is uploaded under its own name).
eMuwarr only serializes uploads of the same item or prepared file, so with parallel uploads one process could wipe or
rewrite the state the other is using. Each item takes this lock before it touches `tmp/<uuid>` and keeps it until
its state is saved. The lock is an exclusive `flock` on one of a fixed set of files in `tmp/.cerrojos` (picked by a
hash of the name, so the folder never grows): the kernel releases it if the process dies. Two names that land on the
same file only wait for each other. Without `fcntl` (Windows) or a usable file, items run as before.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
from pathlib import Path
from typing import Callable, Optional

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

from src.utils.console import log

CARPETA = ".cerrojos"
_CIFRAS = 3  # 4096 files at most
ESPERA_S = 2.0
_esperar = asyncio.sleep  # tests replace it


def ruta_cerrojo(base_dir: Path, path: str) -> Path:
    nombre = Path(path).name
    cubo = hashlib.sha256(nombre.encode("utf-8", "surrogateescape")).hexdigest()[:_CIFRAS]
    return Path(base_dir) / "tmp" / CARPETA / f"{cubo}.lock"


def _abrir(ruta: Path) -> int:
    """The lock file's descriptor. The app and the CLI may run as different users: the folder is left open to all
    (sticky, like /tmp) and a file another user made is opened read-only, which `flock` takes just the same."""
    if not ruta.parent.is_dir():
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(ruta.parent, 0o1777)
    try:
        fd = os.open(ruta, os.O_RDWR | os.O_CREAT, 0o666)
    except PermissionError:
        return os.open(ruta, os.O_RDONLY)
    with contextlib.suppress(OSError):
        os.fchmod(fd, 0o666)
    return fd


class CerrojoTmp:
    """Holds at most one item's lock: taking the next one releases the previous one."""

    def __init__(self) -> None:
        self._fd: Optional[int] = None

    async def tomar(self, base_dir: Path, path: str, al_esperar: Callable[[], None]) -> None:
        """Waits until no other process holds `path`'s lock; `al_esperar` runs once if it has to wait."""
        self.soltar()
        if fcntl is None:
            return
        ruta = ruta_cerrojo(base_dir, path)
        try:
            fd = _abrir(ruta)
        except OSError as e:
            log.warning(f"[yellow]Sin cerrojo para tmp/{Path(path).name}: {e}[/yellow]")
            return
        try:
            avisado = False
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if not avisado:
                        al_esperar()
                        avisado = True
                    await _esperar(ESPERA_S)
        except OSError as e:
            os.close(fd)
            log.warning(f"[yellow]Sin cerrojo para tmp/{Path(path).name}: {e}[/yellow]")
            return
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd

    def soltar(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(fd)
