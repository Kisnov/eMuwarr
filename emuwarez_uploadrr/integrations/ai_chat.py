"""One chat completion from a language model, behind two small adapters and no vendor SDK.

- `openai-chat`: `POST <base>/chat/completions`, the API that Ollama, LM Studio, llama.cpp, OpenRouter, Gemini's
  OpenAI-compatible endpoint, OpenAI and many others speak. The base URL is the one that ends where the provider's
  docs put `/chat/completions` (Ollama: `http://host:11434/v1`).
- `anthropic-messages`: `POST <base>/v1/messages`, Claude's Messages API (base `https://api.anthropic.com`).

Both go through `base.request_json` (so `http_cliente.pedir`): its timeouts, the clock limit around DNS and its
error sentences, with the key masked in anything logged. A failure is an `IntegrationError`; only a server error
(5xx, Anthropic's 529 «overloaded») is tried once more, and an OpenAI-style 400 once without `temperature` and with
`max_completion_tokens` (what OpenAI's reasoning models take). Prompts and answers are logged at DEBUG only, never the key.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

from .base import IntegrationError, request_json
from ..i18n import t

logger = logging.getLogger("emuwarez.ia")

OPENAI_CHAT = "openai-chat"
ANTHROPIC_MESSAGES = "anthropic-messages"
API_TYPES = (OPENAI_CHAT, ANTHROPIC_MESSAGES)
ANTHROPIC_BASE_URL = "https://api.anthropic.com"
# The version pinned for the Messages API (the request sends no sampling parameters, which it rejects).
ANTHROPIC_VERSION = "2026-10-21"

# A local model on a NAS CPU can take a while for a short answer.
TIMEOUT_SECONDS = 90
# Room for a reasoning model's thinking before the short JSON answer.
MAX_TOKENS = 4096


class NoAnswer(IntegrationError):
    """The provider answered, but with no usable text for this question (empty, cut short or refused): a failure of
    this one question, not of the provider. Status 200."""


@dataclass(frozen=True)
class Provider:
    api_type: str
    base_url: str
    model: str
    api_key: Optional[str] = None


def endpoint(provider: Provider) -> str:
    """The full URL of the chat call for that base URL, whether or not it already ends in the API's path."""
    base = (provider.base_url or "").strip().rstrip("/")
    if provider.api_type == ANTHROPIC_MESSAGES:
        base = base or ANTHROPIC_BASE_URL
        if base.endswith("/v1/messages"):
            return base
        return base + ("/messages" if base.endswith("/v1") else "/v1/messages")
    if not base:
        raise IntegrationError(t("Falta la URL del proveedor de IA"))
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def _openai_request(provider: Provider, system: str, user: str, max_tokens: int) -> tuple[dict, dict]:
    headers = {"Authorization": f"Bearer {provider.api_key}"} if provider.api_key else {}
    body = {
        "model": provider.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    return headers, body


def _openai_reasoning_body(body: dict) -> dict:
    """The same request for OpenAI's reasoning models, which answer 400 to `temperature` and `max_tokens`: no
    temperature, and the limit as `max_completion_tokens`."""
    nuevo = {k: v for k, v in body.items() if k not in ("temperature", "max_tokens")}
    nuevo["max_completion_tokens"] = body["max_tokens"]
    return nuevo


def _truncated() -> IntegrationError:
    # The model's set-up, not this question: the pass stops and says so, and the title is asked again later (with
    # another model, or once the server lets it write more).
    return IntegrationError(t("El modelo se ha quedado sin tokens antes de contestar"))


def _openai_text(data: Any) -> Optional[str]:
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, list):  # some servers answer in parts
        content = "".join(p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str))
    if choices[0].get("finish_reason") == "length":
        raise _truncated()
    return content if isinstance(content, str) else None


def _anthropic_request(provider: Provider, system: str, user: str, max_tokens: int) -> tuple[dict, dict]:
    # The key goes as request_json's `api_key` (X-Api-Key), which also masks it in the log.
    headers = {"anthropic-version": ANTHROPIC_VERSION}
    body = {
        "model": provider.model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    return headers, body


def _anthropic_text(data: Any) -> Optional[str]:
    if not isinstance(data, dict) or data.get("stop_reason") == "refusal":
        return None
    if data.get("stop_reason") == "max_tokens":
        raise _truncated()
    blocks = data.get("content")
    parts = [b["text"] for b in (blocks if isinstance(blocks, list) else [])
             if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    return "".join(parts) if parts else None


# The shortest timeout worth a second request within a budget.
MIN_SECOND_TIMEOUT = 5

# (api type, endpoint, model) of the servers that took only the reasoning models' body (in memory; a restart asks
# again with one 400).
_NEEDS_REASONING_BODY: set[tuple[str, str, str]] = set()


def complete(provider: Provider, system: str, user: str, *, timeout: int = TIMEOUT_SECONDS,
             max_tokens: int = MAX_TOKENS, retry: bool = True, budget: Optional[float] = None) -> str:
    """The model's text answer. IntegrationError when the provider can't be reached or refuses the call; NoAnswer
    when it answers with no text. `retry=False` leaves out the second try after a server error (no time for it).
    `budget` (seconds) bounds the whole call: a second request starts only with time for it, and with what is left."""
    if provider.api_type not in API_TYPES:
        raise IntegrationError(t("Tipo de API de IA desconocido: {tipo}", tipo=provider.api_type))
    if not (provider.model or "").strip():
        raise IntegrationError(t("Falta el modelo del proveedor de IA"))
    anthropic = provider.api_type == ANTHROPIC_MESSAGES
    headers, body = (_anthropic_request if anthropic else _openai_request)(provider, system, user, max_tokens)
    url = endpoint(provider)
    reasoning_key = (provider.api_type, url, provider.model)
    standard = body
    reasoning_first = not anthropic and reasoning_key in _NEEDS_REASONING_BODY
    if reasoning_first:
        body = _openai_reasoning_body(standard)
    logger.debug("IA %s %s: %s", provider.api_type, provider.model, user)
    # Two separate allowances, at most three requests: one switch of body on a 400 (another request rather than a
    # retry, so `retry=False` doesn't skip it) and, with `retry`, one more try after a server error.
    switched = server_retried = False
    started = time.monotonic()

    def time_for_another() -> bool:
        nonlocal timeout
        if budget is None:
            return True
        left = budget - (time.monotonic() - started) - 5  # request_json's own margin
        if left < MIN_SECOND_TIMEOUT:
            return False
        timeout = int(min(timeout, left))
        return True

    while True:
        try:
            # No redirects: X-Api-Key and Authorization would follow one to wherever it points.
            data = request_json("POST", url, headers=headers, data=body, timeout=timeout,
                                api_key=provider.api_key if anthropic else None, sin_redirecciones=True)
            break
        except IntegrationError as exc:
            if exc.status is None:
                raise
            if exc.status == 400 and not anthropic and not switched and time_for_another():
                logger.info("IA: el proveedor rechaza la petición (HTTP 400); se prueba %s",
                            "la normal" if reasoning_first else "sin temperature ni max_tokens")
                body = standard if reasoning_first else _openai_reasoning_body(standard)
                switched = True
                continue
            if exc.status < 500 or not retry or server_retried or not time_for_another():
                raise
            server_retried = True
            logger.info("IA: el proveedor ha fallado (HTTP %s); se prueba una vez más", exc.status)
    if switched:  # remembered (or forgotten) once the other body worked, so the next calls go straight to it
        if reasoning_first:
            _NEEDS_REASONING_BODY.discard(reasoning_key)
        else:
            _NEEDS_REASONING_BODY.add(reasoning_key)
    if not isinstance(data, dict):
        raise NoAnswer(t("El proveedor de IA no ha devuelto texto"), status=200)
    text = (_anthropic_text if anthropic else _openai_text)(data)
    if not text or not text.strip():
        raise NoAnswer(t("El proveedor de IA no ha devuelto texto"), status=200)
    logger.debug("IA %s %s respondió: %s", provider.api_type, provider.model, text)
    return text
