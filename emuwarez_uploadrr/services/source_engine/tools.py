"""Thin JSON-producing wrappers around the three tools this engine uses.

Each function returns `(data, ToolResult)` — `data` is the parsed JSON (or
None on any failure), `ToolResult` carries timing/error/availability detail
for the output's `tools` section. Callers never need to catch exceptions.
"""
from __future__ import annotations

from typing import Any, Optional

from . import proc
from .constants import TOOL_TIMEOUT_S


def mediainfo_full(path: str, *, timeout: float = TOOL_TIMEOUT_S) -> tuple[Optional[dict], proc.ToolResult]:
    result = proc.run("mediainfo", ["--Output=JSON", "--Full", path], timeout=timeout)
    return result.json(), result


def ffprobe_format_streams(path: str, *, timeout: float = TOOL_TIMEOUT_S) -> tuple[Optional[dict], proc.ToolResult]:
    result = proc.run(
        "ffprobe",
        [
            "-v", "quiet", "-print_format", "json",
            "-show_format", "-show_streams", "-show_chapters",
            path,
        ],
        timeout=timeout,
    )
    return result.json(), result


def ffprobe_packets_window(
    path: str, *, start_s: float, stream_index: int = 0, packet_count: int,
    timeout: float,
) -> tuple[Optional[dict], proc.ToolResult]:
    """Size and keyframe flag of `packet_count` video packets from second
    `start_s`. Packets, not frames: nothing is decoded, and decoding 4K HEVC
    did not fit in the timeout. In `-read_intervals` the "%" separates start
    from end, it is not a percentage: "1350.00%+#96" is 96 packets from
    second 1350."""
    interval = f"{start_s:.2f}%+#{packet_count}"
    result = proc.run(
        "ffprobe",
        [
            "-v", "quiet", "-print_format", "json",
            "-select_streams", f"v:{stream_index}",
            "-read_intervals", interval,
            "-show_entries", "packet=size,flags",
            path,
        ],
        timeout=timeout,
    )
    return result.json(), result


def mkvmerge_identify(path: str, *, timeout: float = TOOL_TIMEOUT_S) -> tuple[Optional[dict], proc.ToolResult]:
    result = proc.run("mkvmerge", ["-J", path], timeout=timeout)
    return result.json(), result


def tool_versions() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for tool, args in (
        ("mediainfo", ("--Version",)),
        ("ffprobe", ("-version",)),
        ("mkvmerge", ("--version",)),
    ):
        avail = proc.availability(tool, args)
        out[tool] = {"available": avail.available, "version": avail.version}
    return out
