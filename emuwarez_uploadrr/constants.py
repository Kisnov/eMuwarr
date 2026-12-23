"""Constantes de la aplicación.

No importa nada de la aplicación a propósito: es la hoja del árbol de
dependencias, y cualquier import que se le añada puede crear un ciclo.
"""
from __future__ import annotations

import os
import re
from pathlib import Path


APP_NAME = "emuwarez-renamer"
CONFIG_DIR = Path.home() / ".config" / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.json"
CONFIG_ENC_FILE = CONFIG_DIR / "config.enc.json"
LOG_DIR = CONFIG_DIR / "logs"
# The server's log (web/logging_setup.py): rotated to app.log.1, .2, .3.
APP_LOG_NAME = "app.log"

EMU_BASE_URL = "https://emu-warez.com"

# Uploadrr en la imagen; el ajuste uploadrr.path lo cambia para subir (services/uploadrr_contract.py).
DEFAULT_UPLOADRR_PATH = os.environ.get("UPLOADRR_PATH", "/opt/Uploadrr")

# La tabla de idiomas vive en services/emu_format.py (resolve_language): era
# la segunda copia, y la que contaba un es-MX como castellano.
SOURCE_PATTERNS = [
    # Cualquier "remux" que no sea de DVD: también "Bluray-1080p Remux" (Sonarr)
    # y "Remux-2160p" (Radarr), que antes se leían como BluRay o como nada.
    # Tras "remux" vale también el guion bajo ("BluRay_Remux_2160p"), que \b no ve.
    # Un "DVD" en cualquier punto anterior lo descarta ("DVD.576p.Remux" es SD).
    (re.compile(r"^(?!.*\bdvd.*remux).*?\b(?:(?:bd|blu[ ._-]?ray)[ ._-]?)?remux(?![a-z0-9])", re.I), "BDRemux"),
    # "Full BluRay" y no "FBD": es el código que usa la aplicación
    # (source_assistant.EMU_SOURCES). El motor de Source sí habla en FBD, pero
    # traduce al salir (source_engine/integration.ENGINE_TO_APP_SOURCE); esta
    # detección por nombre no traducía nada, así que un fichero con "bd50" en
    # el nombre acababa con un source que el tracker no acepta.
    # "Full.BluRay" es como lo escribe la propia app al renombrar.
    (re.compile(r"\b(?:full[ ._-]?bd|full[ ._-]?blu[ ._-]?ray|bd50|bd25)\b", re.I), "Full BluRay"),
    (re.compile(r"\b(?:full[ ._-]?dvd|dvd9|dvd5)\b", re.I), "FDVD"),
    (re.compile(r"\b(?:web[ ._-]?dl|webdl)\b", re.I), "WEB-DL"),
    (re.compile(r"\b(?:web[ ._-]?rip|webrip)\b", re.I), "WEBRip"),
    (re.compile(r"\b(?:hdtv)\b", re.I), "HDTV"),
    (re.compile(r"\b(?:micro[ ._-]?hd|mhd)\b", re.I), "MHD"),
    (re.compile(r"\b(?:blu[ ._-]?ray|bdrip|brrip|bdr)\b", re.I), "BluRay"),
    (re.compile(r"\b(?:dvd[ ._-]?rip|dvdrip|dvd)\b", re.I), "SD"),
]
