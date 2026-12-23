"""Notification providers (Discord webhook / Telegram bot) — Phase 11A.

Safety rules:
- Only sends an explicit test message when the user clicks "Probar" — never
  triggered automatically by settings changes.
- Never logs or returns the full webhook URL / bot token (same masking
  convention as services/settings.py::mask_secret).
- Read-only with respect to the app's own data — this module only makes an
  outbound HTTP call to Discord/Telegram, it never reads library/upload data.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Optional

from ..i18n import N_, t
from ..integrations import http_cliente
from ..integrations.base import tapar_claves
from ..integrations.error_messages import connection_failure_message, http_error_message, one_line

logger = logging.getLogger(__name__)

_TIMEOUT = 10  # seconds — short timeout, matches services/integration_tests.py
_CABECERAS_JSON = {"Content-Type": "application/json", "User-Agent": "emuwarr/3"}
# A 429 from Discord/Telegram (a burst of events, e.g. one per new missing movie in a sync) is retried once after the
# wait it asks for, only when that wait is this short: longer, and the message is dropped (and logged) as before.
_MAX_ESPERA_429 = 10.0

_TEST_MESSAGE = N_("eMuwarr — notificación de prueba. Si ves esto, la configuración es correcta.")

# Poster URLs are TMDb CDN links (or Radarr/Sonarr's own remoteUrl) shaped
# like ".../t/p/w500/xxxx.jpg" — swap the size segment for a normal/large one
# instead of whatever small thumbnail size the caller happened to store.
# No-ops (returns the URL unchanged) for anything that isn't shaped like that.
_POSTER_SIZE_RE = re.compile(r"/t/p/(?:original|w\d+)/")


def _poster_url_large(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return _POSTER_SIZE_RE.sub("/t/p/w500/", url)


def _ok(service: str) -> dict:
    return {"ok": True, "service": service, "status": "sent", "message": t("Notificación enviada correctamente"), "details": {}}


def _fail(service: str, status: str, message: str) -> dict:
    return {"ok": False, "service": service, "status": status, "message": message, "details": {}}


def _espera_429(exc: http_cliente.ErrorHTTP) -> Optional[float]:
    """Seconds a 429 asks to wait (the Retry-After header, else Discord's `retry_after` or Telegram's
    `parameters.retry_after` in the body), or None when it is not a 429, says nothing usable or asks too long."""
    if exc.status != 429:
        return None
    segundos: Optional[float] = None
    try:
        segundos = float(exc.retry_after) if exc.retry_after else None
    except ValueError:
        segundos = None
    if segundos is None:
        try:
            datos = json.loads(exc.texto())
            valor = datos.get("retry_after")
            if valor is None:
                valor = (datos.get("parameters") or {}).get("retry_after")
            segundos = float(valor) if valor is not None else None
        except (ValueError, TypeError, AttributeError):
            segundos = None
    if segundos is None or not 0 <= segundos <= _MAX_ESPERA_429:
        return None
    return segundos


def _post(service: str, url: str, payload: bytes):
    """POST `payload`, retrying once after a short 429 wait. Raises what `http_cliente.pedir` raises."""
    try:
        # The token is in the URL: a redirect is only followed over https to the same server.
        return http_cliente.pedir("POST", url, cabeceras=_CABECERAS_JSON, contenido=payload, timeout=_TIMEOUT,
                                  solo_seguras=True)
    except http_cliente.ErrorHTTP as exc:
        espera = _espera_429(exc)
        if espera is None:
            raise
        logger.info("%s: demasiados mensajes seguidos, se reintenta en %.1f s", service, espera)
        time.sleep(espera)
        return http_cliente.pedir("POST", url, cabeceras=_CABECERAS_JSON, contenido=payload, timeout=_TIMEOUT,
                                  solo_seguras=True)


def send_discord(webhook_url: Optional[str], message: str, *, poster_url: Optional[str] = None) -> dict:
    """Send an arbitrary message to a Discord webhook. Read-only w.r.t. app
    data — the caller supplies the already-formatted text. `poster_url`, if
    given, is attached as a full-size embed image below the message."""
    if not webhook_url or not webhook_url.strip():
        return _fail("discord", "not_configured", t("Webhook de Discord no configurado"))

    url = webhook_url.strip()
    if not url.startswith(("http://", "https://")):
        return _fail("discord", "invalid_url", t("URL de webhook de Discord inválida"))

    # Discord refuses a message over 2000 characters: cut it rather than lose it.
    body: dict = {"content": message if len(message) <= 2000 else message[:1999] + "…",
                  # Titles and file names come from users and trackers: an «@everyone» in one must not ping anybody.
                  "allowed_mentions": {"parse": []}}
    large_poster = _poster_url_large(poster_url)
    if large_poster:
        body["embeds"] = [{"image": {"url": large_poster}}]
    payload = json.dumps(body).encode("utf-8")
    # The webhook's token, masked in the log even when an answer repeats it without its URL.
    webhook_token = url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    try:
        resp = _post("Discord", url, payload)
        if resp.status_code in (200, 204):
            return _ok("discord")
        return _fail("discord", "connection_error", t("Discord respondió HTTP {status}", status=resp.status_code))
    except http_cliente.ErrorHTTP as exc:
        if exc.status in (401, 403, 404):
            return _fail("discord", "invalid_key", t("Webhook de Discord inválido o eliminado"))
        logger.warning("Discord: HTTP %s: %s", exc.status, one_line(tapar_claves(exc.texto(), webhook_token))[:300])
        return _fail("discord", "connection_error", http_error_message(exc.status, "Discord"))
    except http_cliente.ErrorConexion as exc:
        logger.warning("Discord: sin respuesta: %s", one_line(tapar_claves(exc.motivo, webhook_token)))
        return _fail("discord", "timeout" if exc.tiempo_agotado else "connection_error",
                     connection_failure_message("Discord", exc, public=True))
    except Exception as exc:
        return _fail("discord", "unexpected_error", t("Error inesperado: {tipo}", tipo=type(exc).__name__))


def send_telegram(bot_token: Optional[str], chat_id: Optional[str], message: str, *, poster_url: Optional[str] = None) -> dict:
    """Send an arbitrary message via a Telegram bot. Read-only w.r.t. app data.
    `poster_url`, if given, switches this to sendPhoto (full-size image +
    caption) instead of a plain sendMessage."""
    if not bot_token or not bot_token.strip():
        return _fail("telegram", "not_configured", t("Bot token de Telegram no configurado"))
    if not chat_id or not chat_id.strip():
        return _fail("telegram", "not_configured", t("Chat ID de Telegram no configurado"))

    token = bot_token.strip()
    large_poster = _poster_url_large(poster_url)
    if large_poster:
        url = f"https://api.telegram.org/bot{token}/sendPhoto"
        payload = json.dumps({"chat_id": chat_id.strip(), "photo": large_poster, "caption": message[:1024]}).encode("utf-8")
    else:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = json.dumps({"chat_id": chat_id.strip(), "text": message}).encode("utf-8")
    try:
        resp = _post("Telegram", url, payload)
        body = json.loads(resp.content.decode("utf-8"))
        if body.get("ok"):
            return _ok("telegram")
        return _fail("telegram", "connection_error", body.get("description", t("Error desconocido de Telegram")))
    except http_cliente.ErrorHTTP as exc:
        if exc.status in (401, 403):
            return _fail("telegram", "invalid_key", t("Bot token de Telegram inválido"))
        if exc.status == 400:
            return _fail("telegram", "invalid_chat_id", t("Chat ID de Telegram inválido o el bot no tiene acceso"))
        logger.warning("Telegram: HTTP %s: %s", exc.status, one_line(tapar_claves(exc.texto(), token))[:300])
        return _fail("telegram", "connection_error", http_error_message(exc.status, "Telegram"))
    except http_cliente.ErrorConexion as exc:
        logger.warning("Telegram: sin respuesta: %s", one_line(tapar_claves(exc.motivo, token)))
        return _fail("telegram", "timeout" if exc.tiempo_agotado else "connection_error",
                     connection_failure_message("Telegram", exc, public=True))
    except Exception as exc:
        return _fail("telegram", "unexpected_error", t("Error inesperado: {tipo}", tipo=type(exc).__name__))


def send_discord_test(webhook_url: Optional[str]) -> dict:
    """Send the fixed test message to a Discord webhook (Ajustes → Probar)."""
    return send_discord(webhook_url, t(_TEST_MESSAGE))


def send_telegram_test(bot_token: Optional[str], chat_id: Optional[str]) -> dict:
    """Send the fixed test message via a Telegram bot (Ajustes → Probar)."""
    return send_telegram(bot_token, chat_id, t(_TEST_MESSAGE))


__all__ = [
    "send_discord", "send_telegram",
    "send_discord_test", "send_telegram_test",
]
