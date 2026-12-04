"""Interface language for the text the backend sends: the Python twin of frontend/src/i18n.

The Spanish text is the key: `t("Guardar")` returns it as is in Spanish (the default), and English looks it up in
`en/` and falls back to the Spanish text. Build variable parts with `{name}` placeholders:
`t("Hace {n} min", n=5)`. Text is translated when it is written, in the language set at that moment, so what is
already stored (upload logs, notifications, task runs) keeps its language.

A fixed catalog (task names, check labels) keeps Spanish where it is defined, marked with `N_()`, and goes through
`t()` when it is sent. tests/test_i18n.py checks that every `t("…")`/`N_("…")` key has its English entry and every
entry is still used.
"""
from __future__ import annotations

import re

from .en import EN

LANGUAGES = ("es", "en")

_current = "es"

# A key may end in `|context` when one Spanish word needs two English ones (`t("Subida|estado")`); Spanish drops it.
_CONTEXT = re.compile(r"\|[a-z]+$")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def language() -> str:
    return _current


def set_language(value: object) -> None:
    """Called at startup and whenever `ui.language` is written; anything unknown means Spanish."""
    global _current
    _current = value if value in LANGUAGES else "es"


def t(es: str, **values: object) -> str:
    text = (_current == "en" and EN.get(es)) or _CONTEXT.sub("", es)
    if not values:
        return text
    return _PLACEHOLDER.sub(lambda m: str(values[m[1]]) if m[1] in values else m[0], text)


def N_(es: str) -> str:
    """Marks a catalog text for translation without translating it: `t()` translates it when it is sent."""
    return es
