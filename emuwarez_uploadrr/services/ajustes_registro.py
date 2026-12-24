"""El registro de ajustes: qué es cada ajuste que expone Configuración.

Antes cada ajuste estaba escrito en cuatro o cinco sitios: la clave en
`services/settings.py`, el valor por defecto y la conversión desde texto a mano
en el GET de `web/api/settings.py`, la validación y la escritura en su PUT, y si
era un secreto, otra vez en `es_secreto`. Añadir `remux.no_reflink_copies` tocó
todos. Aquí se declara una vez: el nombre que tiene en el API, la clave en la
tabla, el tipo, el valor por defecto, los valores que admite y si es un secreto.

De aquí salen los valores por defecto, la conversión (texto guardado → valor
del API y al revés), la validación de lo que llega en un PUT y qué claves son
secretos. Leer y escribir sigue siendo cosa de `services/settings.py`, la única
puerta a la tabla: este módulo no la toca y no importa nada que la toque.

Lo que no cabe en un tipo simple se queda fuera y lo trata su propio código:
las listas y estructuras guardadas como JSON (grupos de subida, prioridad de
proveedores, raíces permitidas, rutas remotas, hosts de imágenes, eventos de
cada canal). `web/api/settings.py::OUTSIDE_REGISTRY` las enumera.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

from .. import i18n
from ..i18n import N_
from .mkv_remux import MODO_PISTAS_POR_DEFECTO, MODOS_PISTAS
from .trackers import EMU, TRACKERS
from .uploadrr_contract import DEFAULT_TIMEOUT_SECONDS, RUNTIME_EMU, RUNTIME_GENERIC

BOOL = "bool"
INT = "int"
CHOICE = "choice"
STR = "str"
SECRET = "secret"
TIPOS = (BOOL, INT, CHOICE, STR, SECRET)


@dataclass(frozen=True)
class Ajuste:
    # Cómo se llama en el API (SettingsResponse / SettingsUpdateRequest).
    campo: str
    # La clave en la tabla settings.
    clave: str
    tipo: str
    # Lo que vale si nunca se guardó (o se guardó vacío, que para
    # get_setting_canonical es lo mismo). None: sin valor.
    defecto: Any = None
    # Los únicos valores que admite (INT o CHOICE). Vacío: cualquiera.
    opciones: tuple = ()
    # El mínimo que admite un INT en un PUT.
    minimo: Optional[int] = None
    # Si un valor guardado fuera de `opciones` se lee como `defecto`. Lo apaga
    # quien ya se leía tal cual en el resto del código, para que Configuración
    # enseñe lo mismo que se usa.
    filtra_al_leer: bool = True
    # Solo SECRET: el prefijo de `<x>_configured` / `<x>_masked` en el GET (no
    # se llaman igual que el campo del PUT), si el GET devuelve el valor
    # enmascarado o solo si está puesto, y si un PUT puede quitarlo con `clear`.
    campo_estado: str = ""
    enmascara: bool = True
    borrable: bool = False
    # The API key of another tracker (its id): the API lists them in `other_trackers` / `tracker_api_keys` instead of
    # a field each.
    tracker: str = ""
    # Texto del error cuando un PUT trae un valor que no vale, marcado con N_(). {valor} y
    # {opciones} se sustituyen. Vacío: el genérico de `error_de`.
    mensaje: str = ""


# Valores que admite upload_max_concurrent. Viven aquí y upload_execution los
# toma de aquí (el registro no puede importar upload_execution: se cerraría un
# ciclo a través de services/settings.py).
UPLOAD_MAX_CONCURRENT_SETTING_KEY = "uploads.max_concurrent"
UPLOAD_MAX_CONCURRENT_CHOICES = tuple(range(0, 11))  # 0, 1, 2, … 10
UPLOAD_MAX_CONCURRENT_DEFAULT = 1

RECENT_ACTIVITY_CHOICES = (0, 50, 100, 150, 200, 250, 300)  # 0 = sin límite

# Cómo avisan las subidas de un lote (Ajustes → Notificaciones): una notificación por subida, como una suelta, o
# una sola con el resumen cuando termina el lote entero (services/lotes.py::avisar_si_lote_terminado). Copia
# vigilada en frontend/src/utils/lote.ts (test_copias_frontend.py).
AVISO_LOTE_POR_SUBIDA = "por_subida"
AVISO_LOTE_POR_LOTE = "por_lote"
MODOS_AVISO_LOTE = (AVISO_LOTE_POR_SUBIDA, AVISO_LOTE_POR_LOTE)
# Request notices on Discord/Telegram: each as it happens, or one daily digest (services/request_digest.py).
AVISO_PETICIONES_AL_MOMENTO = "al_momento"
AVISO_PETICIONES_RESUMEN = "resumen"
MODOS_AVISO_PETICIONES = (AVISO_PETICIONES_AL_MOMENTO, AVISO_PETICIONES_RESUMEN)

# Interface languages; Spanish is the default. Copy in frontend/src/i18n/index.ts.
UI_LANGUAGES = ("es", "en", "ca")


_REGISTRO: tuple[Ajuste, ...] = (
    # Subida
    Ajuste("default_release_tag", "default_release_tag", STR, "EMUWAREZ"),
    Ajuste("upload_sin_grupo", "upload.sin_grupo", BOOL, False),
    # Requests: a copy from one of these release groups is never "ready to upload" (other trackers' groups that forbid
    # re-uploading their releases). Comma-separated, case-insensitive.
    Ajuste("requests_exclude_groups", "requests.exclude_groups", BOOL, True),
    Ajuste("requests_excluded_groups", "requests.excluded_groups", STR, "HDZ, TLD, TMD, HDTEAM, GSA"),
    Ajuste("tmdb_watch_region", "tmdb_watch_region", STR, "ES"),
    Ajuste("tmdb_localize_series_titles", "tmdb.localize_series_titles", BOOL, True),
    Ajuste("emu_username", "emu.username", STR),
    Ajuste("emu_add_logo", "emu.add_logo", BOOL, True),
    Ajuste("emu_per_episode_screens", "emu.per_episode_screens", BOOL, False),
    Ajuste("template_personal_signature", "subida.template_personal_signature", BOOL, False),
    Ajuste("descripcion_plantilla", "subida.descripcion_plantilla", STR),
    Ajuste("upload_max_concurrent", UPLOAD_MAX_CONCURRENT_SETTING_KEY, INT, UPLOAD_MAX_CONCURRENT_DEFAULT,
           opciones=UPLOAD_MAX_CONCURRENT_CHOICES),
    # Los PUT de estas dos validan la clave contra el servicio antes de guardar, y eso lo sigue haciendo el endpoint.
    # La de TMDb es obligatoria; la de eMuwarez se puede quitar, como la de cualquier tracker.
    Ajuste("tmdb_api_key", "tmdb.api_key", SECRET, campo_estado="tmdb_api_key"),
    Ajuste("emu_api_key", "emu.api_key", SECRET, campo_estado="emu_api_key", borrable=True),
    # Otros trackers (fase B): opcionales, se pueden quitar y no se validan al guardar. One per tracker in
    # services/trackers.py.
    *(Ajuste(f"{t.id}_api_key", t.clave("api_key"), SECRET, campo_estado=f"{t.id}_api_key", borrable=True,
             tracker=t.id) for t in TRACKERS.values() if t is not EMU),
    # qBittorrent
    Ajuste("qbit_url", "qbit.url", STR),
    Ajuste("qbit_tag", "qbit.tag", STR),
    # La dirección con la que TÚ abres la WebUI desde el navegador (la de `qbit_url` puede ser un nombre de
    # contenedor). Opcional; solo sirve para el enlace «Abrir en qBittorrent». Ver `error_de_url_publica`.
    Ajuste("qbit_public_url", "qbit.public_url", STR),
    Ajuste("qbit_username", "qbit.username", STR),
    Ajuste("qbit_password", "qbit.password", SECRET, campo_estado="qbit_password",
           enmascara=False, borrable=True),
    # El proxy de qui lleva su clave dentro: ni enmascarada se devuelve. Se
    # quita con qbit_qui_proxy_clear, no con `clear`.
    Ajuste("qbit_qui_proxy_url", "qbit.qui_proxy_url", SECRET, campo_estado="qbit_qui", enmascara=False),
    # Uploadrr
    Ajuste("uploadrr_path", "uploadrr.path", STR),
    Ajuste("uploadrr_runtime_type", "uploadrr.runtime_type", CHOICE, RUNTIME_EMU,
           opciones=(RUNTIME_EMU, RUNTIME_GENERIC),
           # uploadrr_contract y upload_preflight lo leen tal cual.
           filtra_al_leer=False,
           mensaje=N_("uploadrr_runtime_type inválido: '{valor}'. Debe ser uno de: {opciones}")),
    Ajuste("uploadrr_python_path", "uploadrr.python_path", STR),
    # uploadrr_contract lo lee sin mirar el mínimo; el mínimo es para el PUT.
    Ajuste("uploadrr_timeout", "uploadrr.timeout", INT, DEFAULT_TIMEOUT_SECONDS, minimo=1),
    # Notificaciones
    Ajuste("notify_ui_enabled", "notify.ui.enabled", BOOL, True),
    Ajuste("notify_discord_enabled", "notify.discord.enabled", BOOL, False),
    Ajuste("notify_discord_webhook_url", "notify.discord.webhook_url", SECRET,
           campo_estado="notify_discord_webhook", borrable=True),
    Ajuste("notify_telegram_enabled", "notify.telegram.enabled", BOOL, False),
    Ajuste("notify_telegram_bot_token", "notify.telegram.bot_token", SECRET,
           campo_estado="notify_telegram_bot_token", borrable=True),
    Ajuste("notify_telegram_chat_id", "notify.telegram.chat_id", STR),
    Ajuste("notify_lote_modo", "notify.lote.modo", CHOICE, AVISO_LOTE_POR_SUBIDA, opciones=MODOS_AVISO_LOTE),
    Ajuste("notify_peticiones_modo", "notify.peticiones.modo", CHOICE, AVISO_PETICIONES_AL_MOMENTO,
           opciones=MODOS_AVISO_PETICIONES),
    # eMuwarr's own address as you open it from your phone: with it, a request notice on Discord/Telegram carries a
    # «Subir» link that opens the upload wizard. Same rules as `qbit_public_url` (`error_de_url_publica`).
    Ajuste("notify_app_url", "notify.app_url", STR),
    # Otros
    Ajuste("series_ignore_specials", "series.ignore_specials", BOOL, True),
    Ajuste("sincronizar_al_volver_instancia", "biblioteca.sincronizar_al_volver", BOOL, True),
    Ajuste("source_engine_enabled", "source_engine.enabled", BOOL, False),
    # Se lee con mkv_remux.modo_pistas(), que traduce el ajuste viejo de sí/no,
    # y el PUT escribe también ese ajuste viejo (ver web/api/settings.py).
    Ajuste("remux_track_mode", "remux.track_mode", CHOICE, MODO_PISTAS_POR_DEFECTO, opciones=MODOS_PISTAS),
    Ajuste("remux_no_reflink_copies", "remux.no_reflink_copies", BOOL, False),
    Ajuste("recent_activity_limit", "dashboard.recent_activity_limit", INT, 100, opciones=RECENT_ACTIVITY_CHOICES),
    Ajuste("ui_language", "ui.language", CHOICE, "es", opciones=UI_LANGUAGES),
)

AJUSTES: dict[str, Ajuste] = {a.campo: a for a in _REGISTRO}
POR_CLAVE: dict[str, Ajuste] = {a.clave: a for a in _REGISTRO}

assert len(AJUSTES) == len(POR_CLAVE) == len(_REGISTRO), "campo o clave repetidos en el registro de ajustes"
assert all(a.tipo in TIPOS for a in _REGISTRO)

CLAVES_SECRETAS: frozenset[str] = frozenset(a.clave for a in _REGISTRO if a.tipo == SECRET)


ERROR_URL_PUBLICA_QBIT = N_(
    "La URL pública de qBittorrent debe empezar por http:// o https://, incluir un host válido y no llevar "
    "usuario ni contraseña"
)


# qBittorrent's username and password have fields of their own; in the URL they would come back verbatim with it.
ERROR_URL_QBIT_CON_CREDENCIALES = N_(
    "La URL de qBittorrent no puede llevar usuario ni contraseña: escríbelos en sus campos"
)


ERROR_URL_APP = N_(
    "La dirección de eMuwarr debe empezar por http:// o https://, incluir un host válido y no llevar "
    "usuario, contraseña, «?» ni «#»"
)


def error_de_url_publica(valor: Optional[str], mensaje: str = ERROR_URL_PUBLICA_QBIT) -> Optional[str]:
    """Por qué no vale como URL pública de qBittorrent, o None si vale (o está vacía: sin URL pública).

    Solo http/https con host y SIN credenciales (`usuario:clave@host`): la URL se devuelve tal cual en la
    configuración y en la lista de seeding y acaba en un enlace, así que no puede llevar una clave."""
    texto = (valor or "").strip()
    if not texto:
        return None
    try:
        partes = urlsplit(texto)
        partes.port  # leerlo lanza ValueError si el puerto no es un número
    except ValueError:
        return i18n.t(mensaje)
    if partes.scheme not in ("http", "https") or not partes.hostname or any(c.isspace() for c in texto):
        return i18n.t(mensaje)
    if partes.username is not None or partes.password is not None or "@" in partes.netloc:
        return i18n.t(mensaje)
    return None


def error_de_url_app(valor: Optional[str]) -> Optional[str]:
    """Why it can't be eMuwarr's own address, or None. Like `error_de_url_publica`, and also no query or fragment:
    page paths are appended to it (`notification_center.app_link`), and after a «?» or «#» they would not be a path."""
    error = error_de_url_publica(valor, ERROR_URL_APP)
    if error or not (valor or "").strip():
        return error
    partes = urlsplit(valor.strip())
    return i18n.t(ERROR_URL_APP) if partes.query or partes.fragment or "?" in valor or "#" in valor else None


def desde_texto(ajuste: Ajuste, crudo: Optional[str]) -> Any:
    """El valor del API para lo que hay guardado. `crudo` es lo que devuelve
    get_setting_canonical: None si no está o está vacío.

    BOOL: solo el contrario escrito tal cual lo cambia ("false" apaga uno que
    viene encendido, "true" enciende uno que viene apagado); cualquier otra
    cosa es el valor por defecto, como hacía cada lectura a mano."""
    if ajuste.tipo == BOOL:
        if ajuste.defecto:
            return crudo != "false"
        return crudo == "true"
    if crudo is None:
        return ajuste.defecto
    if ajuste.tipo == INT:
        try:
            valor: Any = int(crudo)
        except (TypeError, ValueError):
            return ajuste.defecto
    else:
        valor = crudo
    if ajuste.opciones and ajuste.filtra_al_leer and valor not in ajuste.opciones:
        return ajuste.defecto
    return valor


def a_texto(ajuste: Ajuste, valor: Any) -> str:
    """Lo que se guarda para un valor que llega en un PUT (ya validado)."""
    if ajuste.tipo == BOOL:
        return "true" if valor else "false"
    if ajuste.tipo == INT:
        return str(valor)
    if ajuste.tipo == CHOICE:
        return valor
    return str(valor).strip()


def error_de(ajuste: Ajuste, valor: Any) -> Optional[str]:
    """Por qué no vale `valor` para este ajuste, o None si vale."""
    fuera = bool(ajuste.opciones) and valor not in ajuste.opciones
    bajo = ajuste.minimo is not None and valor < ajuste.minimo
    if not (fuera or bajo):
        return None
    if ajuste.mensaje:
        opciones = ", ".join(sorted(str(o) for o in ajuste.opciones))
        return i18n.t(ajuste.mensaje, valor=valor, opciones=opciones)
    if bajo:
        if ajuste.minimo == 1:
            return i18n.t("{campo} debe ser un entero positivo", campo=ajuste.campo)
        return i18n.t("{campo} debe ser un entero mayor o igual que {minimo}", campo=ajuste.campo,
                      minimo=ajuste.minimo)
    opciones = ajuste.opciones if ajuste.tipo == INT else list(ajuste.opciones)
    return i18n.t("{campo} debe ser uno de {opciones}", campo=ajuste.campo, opciones=opciones)
