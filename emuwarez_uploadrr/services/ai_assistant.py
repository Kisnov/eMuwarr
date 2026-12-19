"""Configuración → «Asistente de IA»: one language-model connection, off by default, and what it is used for: a guess
at the title of a manual-folder file that its ids, its name and a TMDb search couldn't identify.

Any provider that speaks one of `integrations.ai_chat.API_TYPES` works: a local model (Ollama, LM Studio, llama.cpp)
or a cloud one (Claude, OpenRouter, Gemini, OpenAI…). Only the file's path relative to its folder is sent, never an
absolute path or anything else from the install. The guess is only a proposal: eMuwarr searches TMDb with it and the
user confirms the result, like any other suggestion.
"""
from __future__ import annotations

import json
import logging
import posixpath
import re
import sqlite3
from typing import Any, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError, field_validator

from .. import i18n
from ..integrations import ai_chat
from ..integrations.base import IntegrationError, texto_de_error
from .settings import mask_secret, read_settings, set_setting

logger = logging.getLogger("emuwarez.ia")

ENABLED_SETTING = "ai.enabled"
API_TYPE_SETTING = "ai.api_type"
BASE_URL_SETTING = "ai.base_url"
MODEL_SETTING = "ai.model"
API_KEY_SETTING = "ai.api_key"  # a secret: services/settings.py lists it

MODEL_MAX = 200
URL_MAX = 500
KEY_MAX = 500

SYSTEM_PROMPT = (
    "You identify films and TV series from the names of video files. You get one path, relative to a media folder. "
    "Answer with one JSON object and nothing else, with these keys: "
    '"title" (the title of the film or series, without release tags such as resolution, codec, source, languages '
    'or group), "original_title" (the title in its original language, or null), "year" (the year of first release, '
    'as a number, or null), "type" ("movie" or "series"), "season" (a number, or null), "episodes" (a list of '
    'numbers, empty for a film), "confidence" (from 0 to 1). '
    'If you cannot tell what it is, answer {"title": null, "confidence": 0}.'
)
# What «Probar conexión» sends: a name any model should read the same way.
TEST_PATH = "Peliculas/The.Good.the.Bad.and.the.Ugly.1966.1080p.BluRay.x264-GRUPO.mkv"


class NameGuess(BaseModel):
    title: str
    original_title: Optional[str] = None
    year: Optional[int] = None
    type: str = "movie"
    season: Optional[int] = None
    episodes: list[int] = []
    confidence: float = 0.0

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        v = (v or "").strip()
        if not v or len(v) > 300:
            raise ValueError("title")
        return v

    @field_validator("original_title", mode="before")
    @classmethod
    def _original(cls, v: Any) -> Optional[str]:
        return str(v).strip()[:300] or None if v else None

    @field_validator("year", "season", mode="before")
    @classmethod
    def _number(cls, v: Any) -> Optional[int]:
        try:
            return int(str(v).strip()[:4]) if v not in (None, "") else None
        except (TypeError, ValueError):
            return None

    @field_validator("year")
    @classmethod
    def _year(cls, v: Optional[int]) -> Optional[int]:
        return v if v is None or 1870 <= v <= 2100 else None

    @field_validator("type", mode="before")
    @classmethod
    def _type(cls, v: Any) -> str:
        return "series" if str(v or "").strip().lower() in ("series", "serie", "tv", "show", "tv series") else "movie"

    @field_validator("episodes", mode="before")
    @classmethod
    def _episodes(cls, v: Any) -> list[int]:
        items = v if isinstance(v, list) else [v] if v not in (None, "") else []
        out = []
        for x in items[:100]:
            try:
                out.append(int(x))
            except (TypeError, ValueError, OverflowError):  # 1e999 decodes as infinity
                continue
        return out

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence(cls, v: Any) -> float:
        try:
            return min(1.0, max(0.0, float(v)))
        except (TypeError, ValueError):
            return 0.0


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

_KEYS = [ENABLED_SETTING, API_TYPE_SETTING, BASE_URL_SETTING, MODEL_SETTING, API_KEY_SETTING]


def _snapshot(conn: sqlite3.Connection) -> dict:
    """All the assistant's settings from one read: an endpoint never pairs with the key saved for another one."""
    raw = {k: (v or "").strip() for k, v in read_settings(conn, _KEYS).items()}
    api_type = raw[API_TYPE_SETTING]
    return {
        "enabled": raw[ENABLED_SETTING].lower() in ("1", "true", "yes", "on"),
        "api_type": api_type if api_type in ai_chat.API_TYPES else ai_chat.OPENAI_CHAT,
        "base_url": raw[BASE_URL_SETTING],
        "model": raw[MODEL_SETTING],
        "api_key": raw[API_KEY_SETTING],
    }


def is_enabled(conn: sqlite3.Connection) -> bool:
    return _snapshot(conn)["enabled"]


def status(conn: sqlite3.Connection) -> dict:
    """What the card shows: never the key itself, only whether it is set and masked."""
    snap = _snapshot(conn)
    key = snap["api_key"]
    return {
        "enabled": snap["enabled"],
        "api_type": snap["api_type"],
        "base_url": snap["base_url"],
        "model": snap["model"],
        "api_key_configured": bool(key),
        "api_key_masked": mask_secret(key) if key else None,
        "api_types": list(ai_chat.API_TYPES),
    }


def url_error(url: str) -> Optional[str]:
    """Why a base URL can't be saved, or None. http(s) with a host, and no user:password (the URL is shown back)."""
    text = (url or "").strip()
    if not text:
        return None
    try:
        parts = urlsplit(text)
        parts.port  # raises ValueError for a port that isn't a number
    except ValueError:
        parts = None
    if (parts is None or parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc
            or any(c.isspace() for c in text) or len(text) > URL_MAX):
        return i18n.t("La URL del proveedor de IA debe empezar por http:// o https://, incluir un host válido y no "
                      "llevar usuario ni contraseña")
    return None


def save(conn: sqlite3.Connection, *, enabled: Optional[bool] = None, api_type: Optional[str] = None,
         base_url: Optional[str] = None, model: Optional[str] = None, api_key: Optional[str] = None,
         clear_key: bool = False) -> None:
    """Validates everything first, then writes and commits. ValueError (already translated) when a value is wrong.
    What it checks against is read inside the same write transaction, so a save running at the same time can't slip
    a key in between («is there a key to forget?» and the write)."""
    if api_type is not None and api_type not in ai_chat.API_TYPES:
        raise ValueError(i18n.t("Tipo de API de IA desconocido: {tipo}", tipo=api_type))
    if base_url is not None and (error := url_error(base_url)):
        raise ValueError(error)
    if model is not None and len(model.strip()) > MODEL_MAX:
        raise ValueError(i18n.t("El nombre del modelo es demasiado largo"))
    if api_key is not None and (len(api_key.strip()) > KEY_MAX or any(c.isspace() for c in api_key.strip())):
        raise ValueError(i18n.t("La clave del proveedor de IA no es válida"))
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        _save_locked(conn, enabled=enabled, api_type=api_type, base_url=base_url, model=model, api_key=api_key,
                     clear_key=clear_key)
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def _save_locked(conn: sqlite3.Connection, *, enabled, api_type, base_url, model, api_key, clear_key) -> None:
    current = _snapshot(conn)
    # What will be saved must still work if the assistant stays on: an update that leaves `enabled` out counts too.
    if enabled if enabled is not None else current["enabled"]:
        final_type = api_type if api_type is not None else current["api_type"]
        final_model = model if model is not None else current["model"]
        final_url = base_url if base_url is not None else current["base_url"]
        if not final_model.strip() or (final_type == ai_chat.OPENAI_CHAT and not final_url.strip()):
            raise ValueError(i18n.t("Para activarlo, indica la URL y el modelo del proveedor"))
    stored_key = current["api_key"]
    moved = ((base_url is not None and base_url.strip() != current["base_url"])
             or (api_type is not None and api_type != current["api_type"]))
    if moved and stored_key and not (api_key or "").strip():
        # A saved key only goes to the server it was typed for: pointing the connection elsewhere forgets it, so
        # «Probar conexión» can't hand it to a new host. The new server's key is typed again.
        clear_key = True
    if api_type is not None:
        set_setting(conn, API_TYPE_SETTING, api_type)
    if base_url is not None:
        set_setting(conn, BASE_URL_SETTING, base_url.strip())
    if model is not None:
        set_setting(conn, MODEL_SETTING, model.strip())
    if clear_key:
        set_setting(conn, API_KEY_SETTING, "")
    if api_key is not None and api_key.strip():
        set_setting(conn, API_KEY_SETTING, api_key.strip())
    if enabled is not None:
        set_setting(conn, ENABLED_SETTING, "true" if enabled else "false")


def _provider(conn: sqlite3.Connection) -> ai_chat.Provider:
    snap = _snapshot(conn)
    return ai_chat.Provider(api_type=snap["api_type"], base_url=snap["base_url"], model=snap["model"],
                            api_key=snap["api_key"] or None)


def provider(conn: sqlite3.Connection) -> Optional[ai_chat.Provider]:
    """The configured provider, or None while the assistant is off or incomplete."""
    snap = _snapshot(conn)
    if not snap["enabled"]:
        return None
    p = ai_chat.Provider(api_type=snap["api_type"], base_url=snap["base_url"], model=snap["model"],
                         api_key=snap["api_key"] or None)
    if not p.model or (p.api_type == ai_chat.OPENAI_CHAT and not p.base_url):
        return None
    return p


# ---------------------------------------------------------------------------
# Asking for a name
# ---------------------------------------------------------------------------

_THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL | re.IGNORECASE)


def parse_answer(text: str) -> Optional[NameGuess]:
    """The guess in a model's answer, or None when it holds no JSON object with a title. Takes the object even inside
    a code fence or with words around it, which small models add; a reasoning model's <think> block is left out, and
    of several objects the last one with a title wins (the answer comes after any example)."""
    if not text:
        return None
    text = _THINK.sub("", text)
    decoder = json.JSONDecoder()
    found: Optional[dict] = None
    pos = text.find("{")
    while pos >= 0:
        try:
            data, end = decoder.raw_decode(text, pos)
        except ValueError:
            pos = text.find("{", pos + 1)
            continue
        if isinstance(data, dict) and data.get("title"):
            found = data
        pos = text.find("{", end)
    if found is None:
        return None
    try:
        return NameGuess.model_validate(found)
    except ValidationError:
        return None


_DRIVE = re.compile(r"^[A-Za-z]:")


def safe_relative_path(path: str) -> str:
    """The path as it is sent: relative, with `/`, no `..`. ValueError for anything else, so nothing that would
    reveal where the media lives can leave the machine."""
    p = (path or "").replace("\\", "/").strip()
    if not p or p.startswith("/") or _DRIVE.match(p) or ".." in p.split("/"):
        raise ValueError("not a relative path")
    return posixpath.normpath(p)


def guess_name(p: ai_chat.Provider, relative_path: str, *, timeout: int = ai_chat.TIMEOUT_SECONDS,
               retry: bool = True, budget: Optional[float] = None) -> Optional[NameGuess]:
    """What the model thinks the file is, or None when its answer can't be used (no JSON, or no text at all).
    IntegrationError when the provider fails (unreachable, key refused, quota): the caller tries again later."""
    try:
        answer = ai_chat.complete(p, SYSTEM_PROMPT, f"Path: {safe_relative_path(relative_path)}", timeout=timeout,
                                  retry=retry, budget=budget)
    except ai_chat.NoAnswer:
        logger.info("IA: el modelo no ha devuelto texto para esta ruta; se ignora")
        return None
    guess = parse_answer(answer)
    if guess is None:
        logger.info("IA: la respuesta del modelo no es el JSON pedido; se ignora")
    return guess


def test_connection(conn: sqlite3.Connection) -> dict:
    """«Probar conexión» with what is saved (on or off): one short question with a sample name."""
    p = _provider(conn)
    if not p.model or (p.api_type == ai_chat.OPENAI_CHAT and not p.base_url):
        return {"ok": False, "message": i18n.t("Indica la URL y el modelo del proveedor y guárdalos antes de probar")}
    try:
        guess = guess_name(p, TEST_PATH)
    except IntegrationError as exc:
        return {"ok": False, "message": texto_de_error(exc, p.api_key)}
    if guess is None:
        return {"ok": False, "message": i18n.t(
            "El modelo responde, pero no con el JSON pedido. Prueba con otro modelo (mejor uno que siga instrucciones).")}
    return {"ok": True, "message": i18n.t("El modelo responde: «{title}» ({year}).", title=guess.title,
                                          year=guess.year or "?")}
