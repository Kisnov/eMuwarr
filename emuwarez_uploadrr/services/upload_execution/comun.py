"""Piezas compartidas del servicio de subidas: constantes, fases de progreso, redacción de secretos y acceso a la base."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from ...database import connect, get_setting_canonical, init_db
from ..trackers import TRACKERS
from ...integrations.base import tapar_claves
from ..uploadrr_events import CLIENT_REASONS, for_tracker
from ...i18n import N_, t


logger = logging.getLogger("emuwarez.upload")
CONFIRMATION_TOKEN = "INICIAR_UPLOADRR"
DELETE_CONFIRMATION_TOKEN = "BORRAR_SUBIDA"
# Queda en los logs del job; al escribirla, append_upload_log marca `torrent_subido` para no borrar lo que siembra qBittorrent.
QBIT_AÑADIDO = N_("qBittorrent: torrent añadido correctamente.")
# Lo que se le dice al usuario cuando el torrent no entra en qBittorrent (lo dicen igual el texto y los eventos de Uploadrr).
QBIT_SIN_TORRENT_FIRMADO = N_(
    "qBittorrent: no se añadió ningún torrent porque no se pudo descargar el .torrent firmado "
    "desde eMuwarez justo después de subir (ver la línea \"Torrent upload succeeded, but failed to...\" más arriba). "
    "La subida a eMuwarez sí se completó."
)
QBIT_LOGIN_INCORRECTO = N_(
    "qBittorrent: no se pudo añadir el torrent (credenciales incorrectas). "
    "Revisa la configuración de qBittorrent en Ajustes."
)


QBIT_YA_ESTABA = N_("qBittorrent: el torrent ya estaba (de un intento anterior de esta subida); no se ha vuelto a añadir.")
# Añadido con skip_checking, qBittorrent no lo siembra: la carpeta de subidas no es la misma ruta para él.
QBIT_SIN_FICHEROS = N_("qBittorrent: el torrent está añadido, pero qBittorrent no encuentra los ficheros{en}. "
                        "qBittorrent tiene que ver la carpeta de subidas en la misma ruta que eMuwarr; cuando lo corrijas, "
                        "fuerza una comprobación del torrent en qBittorrent.")
QBIT_ERROR_FICHEROS = N_("qBittorrent: el torrent está añadido, pero qBittorrent da error al leer los ficheros{en} "
                          "(¿permisos?). Revísalo en qBittorrent y fuerza una comprobación del torrent.")


QBIT_NO_VISIBLE = N_(
    "qBittorrent: no se añadió el torrent porque eMuwarez no lo enseña: estará pendiente de moderación (o lo han "
    "retirado). Si está pendiente, vuelve a reenviarlo cuando lo aprueben."
)
# Resend (--solo-cliente): the torrent is added stopped and only starts at 100 %; otherwise Uploadrr leaves it stopped on
# purpose, and the next resend finds it there and leaves it alone. Unless told, the user resends again and again.
QBIT_REENVIO_YA_ESTABA = N_("qBittorrent ya tiene este torrent y no se ha tocado. Si se quedó parado en un reenvío "
                             "anterior, arráncalo en qBittorrent si está completo, o quítalo de qBittorrent (sin borrar "
                             "los ficheros) y vuelve a reenviar.")
QBIT_REENVIO_PARADO = N_("qBittorrent no ha arrancado el torrent: no estaba completo, la comprobación no terminó a "
                          "tiempo o desapareció de qBittorrent mientras se comprobaba. Si sigue en qBittorrent, está "
                          "parado para no descargar encima de los ficheros: revísalos y quítalo de qBittorrent (sin "
                          "borrar los ficheros) antes de volver a reenviar.")
QBIT_REENVIO_SIN_TORRENT = N_("qBittorrent: no se añadió el torrent porque no se pudo descargar de eMuwarez el .torrent "
                               "firmado o guardarlo.")


def mensaje_qbit_fallo(motivo: str | None, *, reenvio: bool = False, nombre: str = "eMuwarez",
                       ruta: str | None = None) -> str:
    """Lo que ve el usuario cuando Uploadrr dice (evento `cliente`, ok:false) por qué el torrent no entró en
    qBittorrent. En un reenvío (`reenvio`) no se ha subido nada: el .torrent se pide al tracker. `nombre`: el del
    tracker de la subida; `ruta`: donde qBittorrent busca los ficheros, si lo dice el evento."""
    if motivo in ("faltan_ficheros", "error_ficheros"):
        plantilla = QBIT_SIN_FICHEROS if motivo == "faltan_ficheros" else QBIT_ERROR_FICHEROS
        texto = t(plantilla, en=t(" en «{path}»", path=ruta) if ruta else "")
        return texto if reenvio else f"{texto} {subida_completada(nombre)}"
    if motivo == "login":
        return t(QBIT_LOGIN_INCORRECTO)
    if motivo == "no_visible":
        return for_tracker(t(QBIT_NO_VISIBLE), nombre)
    if motivo == "sin_torrent":
        return for_tracker(t(QBIT_REENVIO_SIN_TORRENT if reenvio else QBIT_SIN_TORRENT_FIRMADO), nombre)
    if reenvio and motivo == "ya_estaba":
        return t(QBIT_REENVIO_YA_ESTABA)
    if reenvio and motivo == "no_arrancado":
        return t(QBIT_REENVIO_PARADO)
    texto = for_tracker(t(CLIENT_REASONS[motivo]) if motivo in CLIENT_REASONS else t("motivo «{reason}»", reason=motivo),
                        nombre)
    if reenvio:
        # A resend uploads nothing: the final line already says the upload is unchanged («La subida a X sigue igual»).
        return t("qBittorrent: falló al añadir el torrent ({reason}). Revisa qBittorrent.", reason=texto)
    return t("qBittorrent: falló al añadir o etiquetar el torrent ({reason}). Revisa qBittorrent. {done}",
             reason=texto, done=subida_completada(nombre))


def subida_completada(nombre: str = "eMuwarez") -> str:
    """La coletilla de un fallo de qBittorrent tras subir: el torrent ya está en el tracker."""
    return t("La subida a {name} sí se completó.", name=nombre)


def resultado_incierto(job: dict) -> bool:
    """Si una subida terminada se cortó mientras se enviaba al tracker, sin saber si llegó a entrar."""
    return job.get("status") in ("failed", "cancelled") and bool(job.get("post_iniciado_at")) and not job.get("torrent_subido")


def mensaje_incierto(nombre: str = "eMuwarez", volver_a_subir: bool = False) -> str:
    if volver_a_subir:
        return t("Se cortó mientras se enviaba a {name}: puede haberse subido; compruébalo en {name} antes de volver a "
                 "subirlo (una subida pendiente de moderación no sale en la búsqueda).", name=nombre)
    return t("Se cortó mientras se enviaba a {name}: puede haberse subido; compruébalo en {name} antes de reintentar "
             "(una subida pendiente de moderación no sale en la búsqueda).", name=nombre)


def torrent_ya_subido(job: dict) -> bool:
    """Whether a finished (failed or cancelled) upload already got its torrent onto the tracker: retrying it would
    upload it again; «Reenviar a qBittorrent» seeds it instead."""
    return job.get("status") in ("failed", "cancelled") and bool(job.get("torrent_subido"))


def mensaje_ya_subido(job: dict, nombre: str = "eMuwarez", volver_a_subir: bool = False) -> str:
    """Why `job` (torrent_ya_subido) is not uploaded again. It points to «Reenviar a qBittorrent» only when that can
    work: without the torrent's id (a flag set by the qBittorrent line, an unparsed `Torrent URL:`, an old migrated
    job) or without its files, the resend is refused, so it asks to check the tracker instead."""
    from .reenvio_qbit import reenvio_posible
    if not reenvio_posible(job):
        if volver_a_subir:
            # Its row keeps owning the prepared file and qBittorrent may still hold it: both go before «Subir»
            # can prepare that file again (_subida_que_lo_usa, _destino_sin_dueno).
            return t("La última subida a {name} ya subió su torrent aunque no terminó. Comprueba en {name} que el "
                     "torrent está; si lo han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de "
                     "subidas, solo si ningún otro torrent los siembra) y borra esa subida de la lista"
                     " antes de volver a subirlo con «Subir».",
                     name=nombre)
        return t("El torrent de esta subida ya llegó a {name}: no se reintenta. Comprueba en {name} que el torrent "
                 "está; si lo han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de "
                 "subidas, solo si ningún otro torrent los siembra) y borra esta subida de la lista"
                 " antes de volver a subirlo con «Subir».", name=nombre)
    if volver_a_subir:
        return t("La última subida a {name} ya subió su torrent aunque no terminó: usa «Reenviar a qBittorrent» en "
                 "ella en vez de volver a subirlo.", name=nombre)
    return t("El torrent de esta subida ya está en {name}: no se reintenta. Usa «Reenviar a qBittorrent» para "
             "sembrarlo.", name=nombre)


# Phase 10F: approximate progress phases surfaced to the UI (string label
# only). Numeric per-phase percentages are tracked separately in
# upload_jobs.progress_json — see mark_phase_done/update_phase_progress below
# and uploadrr_progress.py's PHASES table.
PROGRESS_PHASES = (
    "staging", "queued", "verificacion_presubida", "nomenclature", "remux",
    "config_staging", "running", "finalizing", "succeeded", "failed",
    "cancelled", "timeout",
)
# Fase de un trabajo 'ready' lanzado directamente (CLI, reintento con
# confirmación) mientras espera plaza en "Subidas en paralelo".
ETAPA_ESPERANDO_TURNO = "queued"


def compute_progress_phase(status: str, stage: str | None) -> str:
    """Map (status, stage) to one of PROGRESS_PHASES for display purposes only."""
    stage = stage or ""
    if status == "cancelled":
        return "cancelled"
    if status == "failed" and stage == "timeout":
        return "timeout"
    if status == "failed":
        return "failed"
    if status == "completed":
        return "succeeded"
    if status == "staging":
        return "staging"
    if status == "preparing":
        # Server-side prep queued jobs go through before the real Uploadrr
        # subprocess: verificación presubida (integrity + generic preconditions)
        # -> nomenclature rename -> track remux -> final preflight, all
        # against the SAME job row the user is watching.
        if stage in ("verificacion_presubida", "nomenclature", "remux"):
            return stage
        return "verificacion_presubida"
    if status == "running":
        if stage == "config_staging":
            return "config_staging"
        if stage == "finalizing":
            return "finalizing"
        return "running"
    if status == "ready":
        return "queued" if stage == ETAPA_ESPERANDO_TURNO else "verificacion_presubida"
    if status in ("draft", "preflight"):
        return "verificacion_presubida"
    return "queued"


_SECRET_PATTERNS = [
    re.compile(r"(api[_-]?token\s*=\s*)\S+", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*=\s*)\S+", re.IGNORECASE),
    re.compile(r"(token\s*=\s*)\S+", re.IGNORECASE),
    re.compile(r"(key\s*=\s*)\S+", re.IGNORECASE),
]


def redact_secrets(value: str, secrets: list[str]) -> str:
    """Replace known secret values and common secret patterns with ***REDACTED***."""
    result = value
    for secret in secrets:
        if secret and len(secret) > 3:
            result = result.replace(secret, "***REDACTED***")
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub(r"\1***REDACTED***", result)
    return tapar_claves(result, *secrets)  # también citadas (%40…), usuario:clave@, cabeceras y tokens de bots


def _get_db_conn():
    conn = connect()
    init_db(conn)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_setting(conn, key: str, default=None):
    try:
        from ..settings import get_setting_canonical
        valor = get_setting_canonical(conn, key)
        if valor:
            return valor
    except Exception:
        pass
    try:
        from ...database import get_state
        return get_state(conn, key, default)
    except Exception:
        return default


def _collect_secrets(conn) -> list[str]:
    secrets = []
    # Los dos de qBittorrent también: un error de conexión de Uploadrr escribe la URL de qui, clave incluida.
    # Las de los otros trackers (fase B) también se stagean en el config.yaml del hijo.
    for key in (*(tr.clave("api_key") for tr in TRACKERS.values()), "tmdb.api_key", "qbit.password", "qbit.qui_proxy_url"):
        val = get_setting_canonical(conn, key)
        if val:
            secrets.append(val)
    # urllib3 escribe la ruta sin el host ("url: /proxy/<clave>/api/v2/..."): la clave de qui, sola.
    qui = (get_setting_canonical(conn, "qbit.qui_proxy_url") or "").strip().rstrip("/")
    if "/proxy/" in qui:
        secrets.append(qui.rsplit("/", 1)[-1])
    # Las de los hosts de imágenes también se stagean en el config.yaml del hijo.
    from ..settings import all_settings
    secrets += [v for k, v in all_settings(conn).items() if k.startswith("imghost.key.") and v]
    return secrets + _claves_del_config_de_uploadrr(conn)


# Una línea `clave: valor` del config.yaml de Uploadrr; el valor, escalar entre comillas, mapa en línea o sin comillas.
_LINEA = re.compile(r"""^(\s*)([\w-]+)\s*:\s*('(?:[^']|'')*'|"(?:[^"\\]|\\.)*"|\{.*\}|.*?)\s*(?:\s#.*)?$""")
_NOMBRE_DE_CLAVE = re.compile(r"api_?key|password|pass_?key|token|secret", re.IGNORECASE)
# Los ejemplos del config (`EMU_API_KEY`, `FL_Password`, `password`, «found under https://…») no son claves.
_EJEMPLO = re.compile(r"[A-Za-z]+(?:_[A-Za-z]+)+|password|passkey|username|changeme|.*(?:://|[<>]).*", re.IGNORECASE)


def _es_clave(nombre: str, valor, dentro_de_api_keys: bool) -> bool:
    if isinstance(valor, int) and not isinstance(valor, bool):
        valor = str(valor)  # `password: 12345678` es un entero para YAML
    return (isinstance(valor, str) and len(valor) >= 8 and not _EJEMPLO.fullmatch(valor)
            and (dentro_de_api_keys or bool(_NOMBRE_DE_CLAVE.search(nombre))))


def _claves_del_config_de_uploadrr(conn) -> list[str]:
    from ..uploadrr_config import default_uploadrr_config_path, read_config_lines
    from ..uploadrr_contract import get_runtime_settings
    from ..uploadrr_yaml import _leer_escalar, _leer_mapa_en_linea
    try:
        lineas = read_config_lines(default_uploadrr_config_path(get_runtime_settings(conn)["uploadrr_path"]))
    except OSError:
        return []
    claves, sangria_api_keys = [], None
    for linea in lineas:
        m = _LINEA.match(linea)
        if not m:
            continue
        sangria, nombre, texto = len(m.group(1)), m.group(2), m.group(3)
        if sangria_api_keys is not None and sangria <= sangria_api_keys:
            sangria_api_keys = None
        dentro = sangria_api_keys is not None
        if texto.startswith("{"):
            mapa = _leer_mapa_en_linea(texto[1:-1]) or {}
            claves += [str(v) for k, v in mapa.items() if _es_clave(k, v, dentro or nombre == "API_KEYS")]
        elif nombre == "API_KEYS" and not texto:
            sangria_api_keys = sangria
        elif _es_clave(nombre, valor := _leer_escalar(texto), dentro):
            claves.append(str(valor))
    return claves
