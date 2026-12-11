"""The main title of a Blu-ray (an ISO or a disc root), read with libbluray: its playlist and its streams by PID.

Run as a separate process (`python -I bluray_title.py <disc> [<sample.m2ts> <bytes>]`), never imported by the server:
libbluray is C code reached through ctypes, and a disc it chokes on must not take the web server down with it. Only
the standard library, so it runs with `-I` from its own file.

It prints one JSON object: `playlist` (the number of its `.mpls`), `duration` (seconds) and `video`, `audio`
(primary audio) and `subtitles` (PG), each a list of `{"pid", "coding", "format", "language"}` in the playlist's own
order. With a sample path it also writes the first `<bytes>` of that title, as the `.m2ts` a player would read (an ISO
has no file to hand MediaInfo); `sample` says how many bytes it wrote. Exit 1 with a message on stderr when the disc
can't be opened or has no title.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import sys

TITLES_RELEVANT = 0x03  # libbluray: leave out duplicate titles and titles that reuse the same clips
READ_CHUNK = 6144 * 32  # aligned units of 32 source packets


class StreamInfo(ctypes.Structure):
    _fields_ = [("coding_type", ctypes.c_uint8), ("format", ctypes.c_uint8), ("rate", ctypes.c_uint8),
                ("char_code", ctypes.c_uint8), ("lang", ctypes.c_char * 4), ("pid", ctypes.c_uint16),
                ("aspect", ctypes.c_uint8), ("subpath_id", ctypes.c_uint8)]


class ClipInfo(ctypes.Structure):
    _fields_ = [("pkt_count", ctypes.c_uint32), ("still_mode", ctypes.c_uint8), ("still_time", ctypes.c_uint16),
                ("video_stream_count", ctypes.c_uint8), ("audio_stream_count", ctypes.c_uint8),
                ("pg_stream_count", ctypes.c_uint8), ("ig_stream_count", ctypes.c_uint8),
                ("sec_audio_stream_count", ctypes.c_uint8), ("sec_video_stream_count", ctypes.c_uint8),
                ("video_streams", ctypes.POINTER(StreamInfo)), ("audio_streams", ctypes.POINTER(StreamInfo)),
                ("pg_streams", ctypes.POINTER(StreamInfo)), ("ig_streams", ctypes.POINTER(StreamInfo)),
                ("sec_audio_streams", ctypes.POINTER(StreamInfo)), ("sec_video_streams", ctypes.POINTER(StreamInfo)),
                ("start_time", ctypes.c_uint64), ("in_time", ctypes.c_uint64), ("out_time", ctypes.c_uint64),
                ("clip_id", ctypes.c_char * 6)]


class TitleInfo(ctypes.Structure):
    _fields_ = [("idx", ctypes.c_uint32), ("playlist", ctypes.c_uint32), ("duration", ctypes.c_uint64),
                ("clip_count", ctypes.c_uint32), ("angle_count", ctypes.c_uint8),
                ("chapter_count", ctypes.c_uint32), ("mark_count", ctypes.c_uint32),
                ("clips", ctypes.POINTER(ClipInfo))]  # chapters, marks… follow: never read here


def _library():
    lib = ctypes.CDLL(ctypes.util.find_library("bluray") or "libbluray.so.2")
    lib.bd_open.restype = ctypes.c_void_p
    lib.bd_open.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    lib.bd_close.argtypes = [ctypes.c_void_p]
    lib.bd_get_titles.restype = ctypes.c_uint32
    lib.bd_get_titles.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32]
    lib.bd_get_main_title.argtypes = [ctypes.c_void_p]
    lib.bd_get_title_info.restype = ctypes.POINTER(TitleInfo)
    lib.bd_get_title_info.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint]
    lib.bd_free_title_info.argtypes = [ctypes.POINTER(TitleInfo)]
    lib.bd_select_playlist.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.bd_read.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    return lib


def _streams(pointer, count: int) -> list[dict]:
    return [{"pid": pointer[i].pid, "coding": pointer[i].coding_type, "format": pointer[i].format,
             "language": pointer[i].lang.decode("ascii", "replace").strip("\x00 ") or None}
            for i in range(count)]


def main_title(lib, bd) -> dict | None:
    if not lib.bd_get_titles(bd, TITLES_RELEVANT, 0):
        return None
    index = lib.bd_get_main_title(bd)
    if index < 0:
        return None
    info = lib.bd_get_title_info(bd, index, 0)
    if not info:
        return None
    try:
        title = info.contents
        if not title.clip_count:
            return None
        # Each clip's streams (the STN table of its play item, the same for every clip of a normal title), in the
        # first clip's order and then any a later clip adds.
        found: dict[str, dict[int, dict]] = {"video": {}, "audio": {}, "subtitles": {}}
        for index in range(title.clip_count):
            clip = title.clips[index]
            for kind, pointer, count in (("video", clip.video_streams, clip.video_stream_count),
                                         ("audio", clip.audio_streams, clip.audio_stream_count),
                                         ("subtitles", clip.pg_streams, clip.pg_stream_count)):
                for stream in _streams(pointer, count):
                    found[kind].setdefault(stream["pid"], stream)
        return {"playlist": title.playlist, "duration": round(title.duration / 90000),
                **{kind: list(streams.values()) for kind, streams in found.items()}}
    finally:
        lib.bd_free_title_info(info)


def write_sample(lib, bd, playlist: int, path: str, limit: int) -> int:
    if not lib.bd_select_playlist(bd, playlist):
        return 0
    written = 0
    buffer = ctypes.create_string_buffer(READ_CHUNK)
    with open(path, "wb") as out:
        while written < limit:
            got = lib.bd_read(bd, buffer, READ_CHUNK)
            if got <= 0:
                break
            out.write(buffer.raw[:got])
            written += got
    return written


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4):
        print("usage: bluray_title.py <disc> [<sample.m2ts> <bytes>]", file=sys.stderr)
        return 2
    lib = _library()
    bd = lib.bd_open(argv[1].encode(), None)
    if not bd:
        print(f"bd_open failed: {argv[1]}", file=sys.stderr)
        return 1
    try:
        title = main_title(lib, bd)
        if title is None:
            print(f"no main title: {argv[1]}", file=sys.stderr)
            return 1
        if len(argv) == 4:
            title["sample"] = write_sample(lib, bd, title["playlist"], argv[2], int(argv[3]))
    finally:
        lib.bd_close(bd)
    print(json.dumps(title))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
