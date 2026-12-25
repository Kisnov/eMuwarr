"""Runs the external tools the diagnosis page checks: no shell, a timeout, and a result instead of an exception."""
from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Optional

from ..integrations.base import texto_de_error

_MAX_OUTPUT = 32 * 1024 * 1024


@dataclass
class ToolResult:
    tool: str
    ok: bool
    returncode: Optional[int]
    duration_s: float
    stdout: str = ""
    stderr: str = ""
    error: Optional[str] = None


def which(tool: str) -> Optional[str]:
    return shutil.which(tool)


def run(tool: str, args: list[str], *, timeout: float) -> ToolResult:
    """Run `tool` with `args`. Never raises: a missing binary, a non-zero exit or a timeout is a ToolResult with
    `ok=False` and an `error`."""
    path = which(tool)
    if not path:
        return ToolResult(tool=tool, ok=False, returncode=None, duration_s=0.0,
                           error=f"{tool} no está instalado en este entorno")

    argv = [path, *args]
    started = time.monotonic()
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        duration = time.monotonic() - started
        return ToolResult(tool=tool, ok=False, returncode=None, duration_s=duration,
                           error=f"{tool} superó el timeout de {timeout:.0f}s")
    except OSError as exc:
        duration = time.monotonic() - started
        return ToolResult(tool=tool, ok=False, returncode=None, duration_s=duration,
                           error=f"{tool} falló al ejecutarse: {texto_de_error(exc)}")

    duration = time.monotonic() - started
    stdout = (proc.stdout or "")[:_MAX_OUTPUT]
    stderr = (proc.stderr or "")[:8192]
    if proc.returncode != 0:
        return ToolResult(tool=tool, ok=False, returncode=proc.returncode, duration_s=duration,
                           stdout=stdout, stderr=stderr,
                           error=(stderr.strip() or f"{tool} devolvió el código {proc.returncode}"))
    return ToolResult(tool=tool, ok=True, returncode=0, duration_s=duration,
                       stdout=stdout, stderr=stderr)
