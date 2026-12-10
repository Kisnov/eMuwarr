"""A full Blu-ray kept as a folder: a disc root with `BDMV/` (and usually `CERTIFICATE/`) inside.

Radarr has no notion of a disc folder: its disk scan keeps every `.m2ts` under `BDMV/STREAM/` and imports one of them,
so a disc reaches the library as `<movie>/BDMV/STREAM/00800.m2ts`. The manual folder stores the same (the largest
stream), so one rule covers both: a path inside a `BDMV` folder belongs to the disc whose root holds that folder.

What gets uploaded is that root's `BDMV/` and `CERTIFICATE/` trees, linked file by file under a folder named after
the release (`upload_folder.prepare_disc_folder`): Uploadrr finds the `BDMV` folder itself (videoprocessor._get_disc)
and reads it with BDInfo. Nothing inside a disc is ever renamed or edited: its files reference each other by name.
"""
from __future__ import annotations

import errno
import os
from typing import Optional

BDMV = "BDMV"
# The folders of a Blu-ray that go in its torrent; anything else in the root (Radarr's .nfo, a poster) stays out.
DISC_FOLDERS = (BDMV, "CERTIFICATE")
DISC_IMAGE = ".iso"
STREAM = "STREAM"
STREAM_EXTENSION = ".m2ts"


def bdmv_root(path: Optional[str]) -> Optional[str]:
    """The disc root of a stream of a disc folder, or None: only a `.m2ts` right inside `BDMV/STREAM` counts, with
    those exact names, as on every real disc and as Uploadrr looks for them. «/m/Film/BDMV/STREAM/00800.m2ts» →
    «/m/Film». Any other file under a folder that happens to be called BDMV (a library folder of Blu-ray rips, say)
    is just a file: taking it for a disc would put that whole folder in the uploads folder."""
    if not path:
        return None
    parts = os.path.normpath(path).split(os.sep)
    if len(parts) < 4 or parts[-3:-1] != [BDMV, STREAM] or not parts[-1].lower().endswith(STREAM_EXTENSION):
        return None
    return os.sep.join(parts[:-3]) or os.sep


def is_disc_image(path: Optional[str]) -> bool:
    return os.path.splitext(path or "")[1].lower() == DISC_IMAGE


def is_full_disc(path: Optional[str]) -> bool:
    """A Blu-ray ISO or a file inside a disc folder: both upload as a full disc."""
    return is_disc_image(path) or bdmv_root(path) is not None


def _raise(error: OSError) -> None:
    raise error


def disc_files(root: str) -> list[tuple[str, str]]:
    """(path, path relative to `root`) of every file in the disc's folders, sorted. Raises OSError if a folder of the
    disc can't be read, or holds a symlinked file: half a disc is not a disc, and following the link could put a file
    from anywhere in the torrent (a real disc has none). A symlinked folder is not followed either."""
    found = []
    for name in sorted(os.listdir(root)):
        top = os.path.join(root, name)
        if name not in DISC_FOLDERS or not os.path.isdir(top) or os.path.islink(top):
            continue
        for folder, subfolders, files in os.walk(top, onerror=_raise):
            subfolders.sort()
            for file in sorted(files):
                if file.startswith("."):  # a Mac's .DS_Store or ._x: never part of a disc
                    continue
                path = os.path.join(folder, file)
                if os.path.islink(path):
                    raise OSError(errno.ELOOP, "symlink inside the disc", path)
                if os.path.isfile(path):
                    found.append((path, os.path.relpath(path, root)))
    return found


def disc_size(root: str) -> Optional[int]:
    """Bytes of everything that goes in the disc's torrent (disc_files): what the library shows as its size, not its
    one stream's. None if the disc can't be read."""
    try:
        return sum(os.path.getsize(path) for path, _rel in disc_files(root)) or None
    except OSError:
        return None


def prepared_matches(target: str, root: str) -> bool:
    """Whether `target` (a disc prepared in the uploads folder) holds exactly the disc at `root` now: the same files,
    each one a link to the current file. False if anything can't be read."""
    try:
        expected = disc_files(root)
        present = {os.path.relpath(os.path.join(folder, f), target)
                   for folder, _subfolders, files in os.walk(target, onerror=_raise) for f in files}
        return bool(expected) and present == {rel for _p, rel in expected} and all(
            os.path.samefile(os.path.join(target, rel), path) for path, rel in expected)
    except OSError:
        return False


def main_stream(root: str) -> Optional[str]:
    """The largest `.m2ts` in the disc's `BDMV/STREAM`, the one that stands for the disc in the library, as Radarr's
    import keeps; None if there is none. Raises OSError if a folder that is there can't be read: the scan must not take
    a disc it couldn't look into for a missing one."""
    streams = []
    folder = os.path.join(root, BDMV, STREAM)
    for name in _list(folder):
        path = os.path.join(folder, name)
        if name.lower().endswith(STREAM_EXTENSION) and os.path.isfile(path):
            streams.append((os.path.getsize(path), path))
    # The biggest; on a tie, the first by name, so a rescan picks the same one.
    return min(streams, key=lambda s: (-s[0], s[1]))[1] if streams else None


def _list(folder: str) -> list[str]:
    try:
        return sorted(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return []
