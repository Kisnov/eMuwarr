"""A full Blu-ray kept as a folder: a disc root with `BDMV/` (and usually `CERTIFICATE/`) inside.

Radarr has no notion of a disc folder: its disk scan keeps every `.m2ts` under `BDMV/STREAM/` and imports one of them,
so a disc reaches the library as `<movie>/BDMV/STREAM/00800.m2ts`. The manual folder stores the same (the largest
stream), so one rule covers both: a path inside a `BDMV` folder belongs to the disc whose root holds that folder.

What gets uploaded is that root's `BDMV/` and `CERTIFICATE/` trees, linked file by file under a folder named after
the release (`upload_folder.prepare_disc_folder`): Uploadrr finds the `BDMV` folder itself (videoprocessor._get_disc)
and reads it with BDInfo. Nothing inside a disc is ever renamed or edited: its files reference each other by name.
"""
from __future__ import annotations

import os
from typing import Optional

BDMV = "BDMV"
# The folders of a Blu-ray that go in its torrent; anything else in the root (Radarr's .nfo, a poster) stays out.
DISC_FOLDERS = (BDMV, "CERTIFICATE")
DISC_IMAGE = ".iso"


def bdmv_root(path: Optional[str]) -> Optional[str]:
    """The disc root of a path inside a `BDMV` folder (the folder that holds it), or None. Only a folder named BDMV
    counts, in any case, and the innermost one wins: «/m/Film/BDMV/STREAM/00800.m2ts» → «/m/Film»."""
    if not path:
        return None
    parts = os.path.normpath(path).split(os.sep)
    # The last part is the file itself: a file named BDMV is not a disc.
    for i in range(len(parts) - 2, 0, -1):
        if parts[i].upper() == BDMV:
            return os.sep.join(parts[:i]) or os.sep
    return None


def is_disc_image(path: Optional[str]) -> bool:
    return os.path.splitext(path or "")[1].lower() == DISC_IMAGE


def is_full_disc(path: Optional[str]) -> bool:
    """A Blu-ray ISO or a file inside a disc folder: both upload as a full disc."""
    return is_disc_image(path) or bdmv_root(path) is not None


def disc_files(root: str) -> list[tuple[str, str]]:
    """(path, path relative to `root`) of every file in the disc's folders, sorted. A symlinked folder is not followed
    (os.walk's default): a disc doesn't have one, and following it could link files from anywhere."""
    found = []
    try:
        entries = os.listdir(root)
    except OSError:
        return []
    for name in sorted(entries):
        top = os.path.join(root, name)
        if name.upper() not in DISC_FOLDERS or not os.path.isdir(top) or os.path.islink(top):
            continue
        for folder, subfolders, files in os.walk(top):
            subfolders.sort()
            for file in sorted(files):
                path = os.path.join(folder, file)
                if os.path.isfile(path):
                    found.append((path, os.path.relpath(path, root)))
    return found


def main_stream(root: str) -> Optional[str]:
    """The largest `.m2ts` in the disc's `BDMV/STREAM`, the one that stands for the disc in the library, as Radarr's
    import keeps; None if there is none."""
    streams = []
    for bdmv in (n for n in _list(root) if n.upper() == BDMV):
        for stream in (n for n in _list(os.path.join(root, bdmv)) if n.upper() == "STREAM"):
            folder = os.path.join(root, bdmv, stream)
            for name in _list(folder):
                path = os.path.join(folder, name)
                if name.lower().endswith(".m2ts") and os.path.isfile(path):
                    streams.append((os.path.getsize(path), path))
    # The biggest; on a tie, the first by name, so a rescan picks the same one.
    return min(streams, key=lambda s: (-s[0], s[1]))[1] if streams else None


def _list(folder: str) -> list[str]:
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []
