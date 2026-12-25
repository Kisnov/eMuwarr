"""El registro del servidor desde la terminal."""
from __future__ import annotations

from collections import deque
from pathlib import Path

from ..constants import APP_LOG_NAME
from ..web.runtime import get_config_dir


def _tail(paths: list[Path], count: int) -> list[str]:
    """The last `count` lines of a log given newest file first: just rotated, the rest are in the one before."""
    lines: list[str] = []
    for path in paths:
        if len(lines) >= count:
            break
        if path.is_file():
            with path.open(encoding="utf-8", errors="replace") as log:
                lines = [line.rstrip("\n") for line in deque(log, maxlen=count - len(lines))] + lines
    return lines


def cmd_logs(args) -> int:
    # The same folder as web/logging_setup.py, CONFIG_DIR (/config in Docker) included.
    log_file = Path(get_config_dir()) / "logs" / APP_LOG_NAME
    if not log_file.exists():
        print(f"No existe todavía: {log_file} (lo escribe el servidor web al arrancar)")
        return 1
    for line in _tail([log_file, log_file.with_name(f"{APP_LOG_NAME}.1")], max(args.tail, 0)):
        print(line)
    return 0
