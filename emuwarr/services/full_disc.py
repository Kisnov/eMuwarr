"""A full disc kept as a folder: a Blu-ray root with `BDMV/` (and usually `CERTIFICATE/`) inside, or a DVD root with
`VIDEO_TS/` (and usually an empty `AUDIO_TS/`).

Radarr has no notion of a disc folder: its disk scan keeps every `.m2ts` under `BDMV/STREAM/` and imports one of them,
so a disc reaches the library as `<movie>/BDMV/STREAM/00800.m2ts`. The manual folder stores the same (the largest
stream), so one rule covers both: a path inside a `BDMV` folder belongs to the disc whose root holds that folder.

What gets uploaded is that root's `BDMV/` and `CERTIFICATE/` trees, linked file by file under a folder named after
the release (`upload_folder.prepare_disc_folder`): Uploadrr finds the `BDMV` folder itself (videoprocessor._get_disc)
and reads it with BDInfo. Nothing inside a disc is ever renamed or edited: its files reference each other by name.

A DVD works the same way: its library path is a `.VOB` of `VIDEO_TS` (the manual folder stores the largest one) and
Uploadrr finds the `VIDEO_TS` folder in what is uploaded. A DVD image is not uploadable: Uploadrr only reads a DVD as
a folder (is_dvd_image tells it from a Blu-ray one). Nor is a Blu-ray image with an ISO 9660 bridge
(has_iso9660_volume): go-bdinfo only reads a pure UDF one.
"""
from __future__ import annotations

import errno
import os
from typing import Optional

BDMV = "BDMV"
VIDEO_TS = "VIDEO_TS"
# The folders of a disc that go in its torrent; anything else in the root (Radarr's .nfo, a poster) stays out.
DISC_FOLDERS = (BDMV, "CERTIFICATE", VIDEO_TS, "AUDIO_TS")
DISC_IMAGE = ".iso"
STREAM = "STREAM"
STREAM_EXTENSION = ".m2ts"
VOB_EXTENSION = ".VOB"
FULL_BLURAY = "Full BluRay"
FULL_DVD = "FDVD"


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


def is_dvd_vob(name: str) -> bool:
    """A DVD's VOB by its name, all in capitals as on every DVD: Uploadrr looks for `VTS_*.VOB` and its IFO by those
    exact names, so a lower-case copy would fail there."""
    return name.endswith(VOB_EXTENSION) and name == name.upper()


def dvd_lower_case_names(root: str) -> list[str]:
    """The files of a DVD's VIDEO_TS whose names aren't all capitals (`vts_01_0.ifo`), which Uploadrr, looking for
    `VTS_01_0.IFO`, wouldn't find. Empty if they all are, or if the folder can't be read (the upload says why then)."""
    try:
        files = disc_files(root)
    except OSError:
        return []
    return [rel.split(os.sep, 1)[1] for _path, rel in files
            if rel.startswith(VIDEO_TS + os.sep) and rel != rel.upper()]


def dvd_root(path: Optional[str]) -> Optional[str]:
    """The disc root of a `.VOB` right inside a `VIDEO_TS` folder (those exact names, as on every DVD), or None.
    «/m/Film/VIDEO_TS/VTS_01_1.VOB» → «/m/Film»."""
    if not path:
        return None
    parts = os.path.normpath(path).split(os.sep)
    if len(parts) < 3 or parts[-2] != VIDEO_TS or not is_dvd_vob(parts[-1]):
        return None
    return os.sep.join(parts[:-2]) or os.sep


def disc_folder_root(path: Optional[str]) -> Optional[str]:
    """The root of the disc folder (Blu-ray or DVD) that `path` belongs to, or None for a loose file."""
    return bdmv_root(path) or dvd_root(path)


def is_disc_image(path: Optional[str]) -> bool:
    return os.path.splitext(path or "")[1].lower() == DISC_IMAGE


def is_full_disc(path: Optional[str]) -> bool:
    """A disc image or a file inside a disc folder: both upload as a full disc."""
    return is_disc_image(path) or disc_folder_root(path) is not None


def disc_source(path: Optional[str]) -> Optional[str]:
    """The eMuwarez source of a full disc, whatever its name says: «FDVD» for a DVD (folder or image), «Full BluRay»
    for any other disc; None for a loose file."""
    if dvd_root(path) or (is_disc_image(path) and is_dvd_image(path)):
        return FULL_DVD
    return FULL_BLURAY if is_full_disc(path) else None


ISO_SECTOR = 2048


def has_iso9660_volume(path: Optional[str]) -> bool:
    """Whether an image starts its volume descriptors with an ISO 9660 one (a UDF "bridge" image). go-bdinfo only
    takes a pure UDF image, as a Blu-ray is (it stops at that descriptor), so it can't report on such a Blu-ray ISO.
    False if it can't be read."""
    try:
        with open(path or "", "rb") as image:
            image.seek(16 * ISO_SECTOR)
            return image.read(6)[1:6] == b"CD001"
    except OSError:
        return False


def is_dvd_image(path: Optional[str]) -> bool:
    """Whether an ISO holds a DVD-Video: a `VIDEO_TS` folder in the root of its ISO 9660 file system (every DVD has
    that bridge; a Blu-ray image is UDF only, or has no `VIDEO_TS` in it). False if it can't be read."""
    try:
        with open(path or "", "rb") as image:
            image.seek(16 * ISO_SECTOR)
            volume = image.read(ISO_SECTOR)
            if volume[1:6] != b"CD001":
                return False
            root = volume[156:190]  # the root directory record of the primary volume descriptor
            extent, size = int.from_bytes(root[2:6], "little"), int.from_bytes(root[10:14], "little")
            image.seek(extent * ISO_SECTOR)
            directory = image.read(min(size, 16 * ISO_SECTOR))
    except OSError:
        return False
    position = 0
    while position < len(directory):
        length = directory[position]
        if length == 0:  # records don't cross sectors: the rest of this one is padding
            position = (position // ISO_SECTOR + 1) * ISO_SECTOR
            continue
        if length < 34 or position + length > len(directory):  # a cut or damaged record: not a DVD we can read
            return False
        name_length = directory[position + 32]
        if 33 + name_length > length:  # a name longer than its own record
            return False
        name = directory[position + 33:position + 33 + name_length].split(b";")[0]
        if name.upper() == VIDEO_TS.encode():
            return True
        position += length
    return False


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
    """The file that stands for the disc in the library: the largest `.m2ts` in a Blu-ray's `BDMV/STREAM`, as Radarr's
    import keeps, or the largest `.VOB` in a DVD's `VIDEO_TS`; None if there is none. Raises OSError if a folder that
    is there can't be read: the scan must not take a disc it couldn't look into for a missing one."""
    streams = []
    for folder, extension in ((os.path.join(root, BDMV, STREAM), STREAM_EXTENSION),
                              (os.path.join(root, VIDEO_TS), VOB_EXTENSION)):
        for entry in _entries(folder):
            name_fits = is_dvd_vob(entry.name) if extension == VOB_EXTENSION else entry.name.lower().endswith(extension)
            # is_file and stat follow a symlink, as Radarr's import would.
            if name_fits and entry.name != "VIDEO_TS.VOB" and entry.is_file():
                streams.append((entry.stat().st_size, entry.path))
        if streams:
            break
    # The biggest; on a tie, the first by name, so a rescan picks the same one.
    return min(streams, key=lambda s: (-s[0], s[1]))[1] if streams else None


def _entries(folder: str) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as entries:
            return list(entries)
    except (FileNotFoundError, NotADirectoryError):
        return []
