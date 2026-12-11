"""A tiny Blu-ray folder for tests: a real `.m2ts` made by ffmpeg plus the smallest `.mpls`/`.clpi` libbluray accepts.

No `index.bdmv` (libbluray then calls it an incomplete disc and still lists its titles). The playlist starts where
ffmpeg's timestamps do (1.4 s) and the clip has a one-entry EP map: without it libbluray crashes on the first seek.
`streams` is a list of (pid, coding type, format, language) in playlist order; ffmpeg's outputs must come in the
same order, each muxed at its pid.
"""
from __future__ import annotations

import os
import struct
import subprocess
from pathlib import Path

START = 63000  # 1.4 s in 45 kHz ticks: where ffmpeg's mpegts timestamps begin
VIDEO_CODINGS = (0x02, 0x1B, 0x24, 0xEA)
SUBTITLE_CODINGS = (0x90, 0x91)


def _u8(v: int) -> bytes:
    return struct.pack(">B", v)


def _u16(v: int) -> bytes:
    return struct.pack(">H", v)


def _u32(v: int) -> bytes:
    return struct.pack(">I", v)


def _attributes(coding: int, fmt: int, language: str) -> bytes:
    if coding in VIDEO_CODINGS:
        return _u8(coding) + _u8(fmt << 4 | 3)
    if coding in SUBTITLE_CODINGS:
        return _u8(coding) + language.encode()
    return _u8(coding) + _u8(fmt << 4 | 1) + language.encode()


def clpi(streams, packets: int, duration: int) -> bytes:
    clip_info = _u16(0) + _u8(1) + _u8(1) + _u32(0) + _u32(48_000_000) + _u32(packets) + b"\0" * 128 + _u16(0)
    clip_info = _u32(len(clip_info)) + clip_info
    sequence = _u8(0) + _u8(1) + _u32(0) + _u8(1) + _u8(0) + _u16(0x1001) + _u32(0) + _u32(START) + _u32(START + duration)
    sequence = _u32(len(sequence)) + sequence
    program = _u8(0) + _u8(1) + _u32(0) + _u16(0x100) + _u8(len(streams)) + _u8(0)
    for pid, coding, fmt, language in streams:
        attributes = (_attributes(coding, fmt, language) + b"\0" * 21)[:21]
        program += _u16(pid) + _u8(21) + attributes
    program = _u32(len(program)) + program
    # EP map: one coarse and one fine entry on the first stream, at packet 0.
    ep_map = _u8(0) + _u8(1) + _u16(streams[0][0]) + ((1 << 34) | (1 << 18) | 1).to_bytes(6, "big") + _u32(14)
    ep_map += _u32(12) + _u32(0) + _u32(0) + _u32(0)
    cpi = _u32(len(ep_map) + 2) + _u16(1) + ep_map
    sequence_at = 40 + len(clip_info)
    program_at = sequence_at + len(sequence)
    cpi_at = program_at + len(program)
    head = b"HDMV0200" + _u32(sequence_at) + _u32(program_at) + _u32(cpi_at) + _u32(0) + _u32(0)
    return head + b"\0" * (40 - len(head)) + clip_info + sequence + program + cpi


def mpls(clip: str, streams, duration: int) -> bytes:
    app_info = _u8(0) + _u8(1) + _u16(0) + b"\0" * 8 + _u16(0)
    app_info = _u32(len(app_info)) + app_info

    def entry(pid, coding, fmt, language):
        stream = _u8(1) + _u16(pid)
        attributes = _attributes(coding, fmt, language)
        return _u8(9) + stream + b"\0" * (9 - len(stream)) + _u8(5) + attributes + b"\0" * (5 - len(attributes))

    video = [s for s in streams if s[1] in VIDEO_CODINGS]
    subtitles = [s for s in streams if s[1] in SUBTITLE_CODINGS]
    audio = [s for s in streams if s not in video and s not in subtitles]
    stn = _u16(0) + _u8(len(video)) + _u8(len(audio)) + _u8(len(subtitles)) + b"\0" * 9
    stn += b"".join(entry(*s) for s in video + audio + subtitles)
    stn = _u16(len(stn)) + stn
    item = (clip.encode() + b"M2TS" + _u16(1) + _u8(0) + _u32(START) + _u32(START + duration) + b"\0" * 8
            + _u8(0) + _u8(0) + _u16(0) + stn)
    play_list = _u16(0) + _u16(1) + _u16(0) + _u16(len(item)) + item
    play_list = _u32(len(play_list)) + play_list
    marks = _u16(1) + _u8(0) + _u8(1) + _u16(0) + _u32(START) + _u16(0xFFFF) + _u32(0)
    marks = _u32(len(marks)) + marks
    list_at = 40 + len(app_info)
    head = b"MPLS0200" + _u32(list_at) + _u32(list_at + len(play_list)) + _u32(0) + b"\0" * 20
    return head + app_info + play_list + marks


def make_disc(root: Path, ffmpeg_args: list[str], streams, seconds: int = 2, clip: str = "00800",
              playlist: int = 800) -> Path:
    """A disc folder at `root` whose main title is playlist `playlist`, plus a short one (00001) on the same clip.
    Returns its stream."""
    for folder in ("BDMV/STREAM", "BDMV/PLAYLIST", "BDMV/CLIPINF", "CERTIFICATE"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    stream = root / "BDMV" / "STREAM" / f"{clip}.m2ts"
    command = ["ffmpeg", "-y", "-v", "error", *ffmpeg_args, "-t", str(seconds), "-f", "mpegts",
               "-mpegts_m2ts_mode", "1", "-mpegts_pmt_start_pid", "0x100"]
    for index, (pid, *_rest) in enumerate(streams):
        command += ["-streamid", f"{index}:{pid}"]
    subprocess.run([*command, str(stream)], check=True, timeout=120)
    duration = seconds * 45000
    (root / "BDMV" / "CLIPINF" / f"{clip}.clpi").write_bytes(clpi(streams, os.path.getsize(stream) // 192, duration))
    (root / "BDMV" / "PLAYLIST" / f"{playlist:05d}.mpls").write_bytes(mpls(clip, streams, duration))
    (root / "BDMV" / "PLAYLIST" / "00001.mpls").write_bytes(mpls(clip, streams[:2], duration // 4))
    return stream
