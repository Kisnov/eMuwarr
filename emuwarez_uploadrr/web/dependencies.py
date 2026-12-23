"""FastAPI dependency injection for authentication."""
from __future__ import annotations

import logging
import sqlite3
from contextlib import ExitStack, contextmanager
from typing import Annotated, Iterator, Optional

from fastapi import Depends, Header, HTTPException, status

from emuwarez_uploadrr.database import BaseMasNuevaError, db
from ..i18n import t
from .runtime import _db_path

logger = logging.getLogger(__name__)

# Lo que significa «la base no responde». Un fallo de código (KeyError, ImportError...) no
# lo es: tiene que llegar como 500, no disfrazarse de una caída pasajera.
DB_ERRORS = (sqlite3.Error, OSError, BaseMasNuevaError)


def db_unavailable(where: str) -> HTTPException:
    """503 para un fallo de la base, que no se confunde con una sesión inválida.
    Se llama dentro del `except`: deja la traza en el registro."""
    logger.exception("%s: la base de datos falló", where)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=t("La base de datos no responde. Inténtalo de nuevo en unos segundos."),
        headers={"Retry-After": "5"},
    )


def get_db() -> Iterator[sqlite3.Connection]:
    """Una conexión por petición: se confirma al terminar bien, se deshace si
    falla y se cierra siempre. Si no se puede abrir, responde 503."""
    with ExitStack() as stack:
        try:
            conn = stack.enter_context(db(_db_path(), entre_hilos=True))
        except DB_ERRORS:
            raise db_unavailable("get_db")
        yield conn


@contextmanager
def open_db(where: str = "open_db") -> Iterator[sqlite3.Connection]:
    """get_db for an endpoint that only needs the database for part of its work (to let it go before a network call,
    say): commits when the block ends, before the response, rolls back if it fails and always closes. If the database
    can't be opened, 503."""
    with ExitStack() as stack:
        try:
            conn = stack.enter_context(db(_db_path()))
        except DB_ERRORS:
            raise db_unavailable(where)
        yield conn


def _resolve_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def require_auth(
    authorization: Annotated[Optional[str], Header()] = None,
) -> dict:
    """401 si no hay un token válido; 503 si la base no deja comprobarlo."""
    token = _resolve_token(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=t("Autenticación requerida. Incluye el token en Authorization: Bearer <token>"),
            headers={"WWW-Authenticate": "Bearer"},
        )
    from .services.auth_service import get_user_by_token
    try:
        with db(_db_path()) as conn:
            user = get_user_by_token(conn, token)
    except DB_ERRORS:
        # Un fallo de la base no es un token inválido: con 401 el cliente
        # borraba la sesión por un bloqueo pasajero.
        raise db_unavailable("require_auth")
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=t("Token inválido o expirado"),
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_widget_key(
    x_api_key: Annotated[Optional[str], Header()] = None,
    authorization: Annotated[Optional[str], Header()] = None,
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    """La clave del widget de Homepage, en `X-Api-Key` o en `Authorization: Bearer`. Solo abre /api/widget: no es
    un token de sesión y `require_auth` no la acepta. 404 si el widget no está activado; 401 si falta o no vale;
    503 si la base no responde."""
    from ..services.widget import clave_configurada, clave_valida
    try:
        if not clave_configurada(conn):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=t("El widget no está activado. Genera su clave en Configuración."),
            )
        valid = clave_valida(conn, (x_api_key or "").strip() or _resolve_token(authorization))
    except DB_ERRORS:
        raise db_unavailable("widget")
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=t("Clave del widget ausente o no válida. Envíala en X-Api-Key o en Authorization: Bearer."),
            headers={"WWW-Authenticate": "Bearer"},
        )
