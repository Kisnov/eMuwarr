"""Catalan texts, one module per area mirroring en/ (each defines one dict), keyed by the Spanish text. Picked up automatically."""
from __future__ import annotations

import importlib
import pkgutil

CA_PARTS: dict[str, dict[str, str]] = {}
for _info in pkgutil.iter_modules(__path__):
    _module = importlib.import_module(f"{__name__}.{_info.name}")
    CA_PARTS[_info.name] = next(v for k, v in vars(_module).items() if not k.startswith("_") and isinstance(v, dict))

CA: dict[str, str] = {k: v for part in CA_PARTS.values() for k, v in part.items()}
