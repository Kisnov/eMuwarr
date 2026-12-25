"""Cabeceras de seguridad de todas las respuestas.

Un XSS en la interfaz se llevaría el token (vive en localStorage) y, con él, todas las claves de detrás: la CSP
limita de dónde se carga y adónde se conecta la página. La interfaz es de un solo origen: scripts, estilos, fuentes
(en /assets) y fetch, todos de 'self'; los pósters vienen de TMDb y TheTVDB por https y el favicon de Google.
"""
from __future__ import annotations

CSP = (
    "default-src 'self'; img-src 'self' https: data:; object-src 'none'; base-uri 'self'; "
    "form-action 'self'; frame-ancestors 'none'"
)

_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
)

# Swagger and ReDoc load their JS from a CDN and boot with an inline script: the CSP would break them. They are off
# unless EMUWARR_API_DOCS=1, and only then do these paths go without the CSP.
API_DOCS_PATHS = ("/api/docs", "/api/redoc")


class SecurityHeaders:
    """Middleware ASGI puro: un BaseHTTPMiddleware más pondría un envoltorio entre el canal de avisos
    (text/event-stream) y el navegador. Lo que una ruta ya haya puesto, se respeta."""

    def __init__(self, app, no_csp: tuple[str, ...] = ()):
        self.app = app
        self.no_csp = no_csp

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra = list(_HEADERS)
        if not scope["path"].startswith(self.no_csp):
            extra.append((b"content-security-policy", CSP.encode("ascii")))

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                message["headers"] = headers + [(n, v) for n, v in extra if n not in present]
            await send(message)

        await self.app(scope, receive, send_with_headers)
