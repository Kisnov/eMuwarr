import platform
import sys
from pathlib import Path

import yaml

from src.utils import eventos
from src.utils.console import console, log


def load_yaml_config(path: Path) -> dict:
    """Load YAML config from file."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            config_data = yaml.safe_load(f) or {}
        return config_data
    except Exception as e:
        log.error(f"[bold red]Error loading config.yaml: {e}[/bold red]")
        eventos.resultado(False, "config_invalida")
        sys.exit(1)


def check_python_version() -> None:
    """Ensure Python version compatibility."""
    pyver = platform.python_version_tuple()
    if int(pyver[0]) != 3 or int(pyver[1]) <= 8:
        console.print("[bold red]Legacy Python Detected. Please use Python 3.9+[/bold red]")
        sys.exit(1)
