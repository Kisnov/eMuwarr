"""Los eventos JSON Lines de Uploadrr (`--eventos RUTA`): detectar si los admite, seguir el fichero y traducirlos.

Con eventos, ellos deciden fases, pasos y resultado de la subida; el texto de stdout solo se registra. El esquema es
`contrato_eventos.json` (la copia de la app en `tests/fixtures/`; la de verdad vive en Uploadrr).

No escribe en la base: `EventState.apply` devuelve lo que hay que escribir y `upload_execution` lo escribe.
Nada de aquí lanza hacia el trabajo: lo que no se entiende (línea rota, evento o código de una versión más nueva)
se ignora y se avisa una sola vez en el log.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Callable, Optional

from ..database import db_path
from ..i18n import N_, t
from ..integrations.base import url_sin_claves
from .trackers import EMU
from .upload_result_parser import texto_aviso_capturas, texto_aviso_nombre, texto_aviso_pack

logger = logging.getLogger("emuwarez.upload")

CONTRACT_NAME = "contrato_eventos.json"
KNOWN_VERSIONS = (1,)
# What Uploadrr does with a tracker file (`<X>.json`), as its contract's `tracker_files` says it. 1: every tracker's
# class is built from its file alone, checked by the shared validator (src/utils/tracker_definition.py). 2: and with
# `--tracker-files DIR` every file is read from that folder, none from its own `data/trackers`
# (upload_execution/config.py writes there, for each upload, the files the app read when it started).
# 3: group exceptions by upload type and a per-tracker request budget.
# Raised on both sides, in the same change, whenever Uploadrr reads something else from a file or acts on it another way.
# 4: accepts the optional validation rules shown in the upload summary.
# 5: the description keeps only screenshots on the file's `image_hosts` (rehosted ones included).
# 6: a file that leaves out `site.ids_checked` uploads nothing (it used to mean true).
# 7: accepts the language rule keys (`accepts_nordic`, `english_subtitles`, `original_audio`); an older validator
# refuses a file that has them.
# 8: accepts the description keys (`upload.logo`, `episode_screens` and `thumbnail_width`), which the app applies.
# 9: names an upload with `naming.format` `english` (`dub`, `language`).
# 10: `site.status` `closed` loads no class for that tracker, not even to take a .torrent; accepts `site.old_domains`.
TRACKER_FILES_READER = 10


def _contract(uploadrr_dir: str | os.PathLike | None) -> dict:
    """El `contrato_eventos.json` del checkout de Uploadrr si su versión es una que la app conoce; si no, {}."""
    if not uploadrr_dir:
        return {}
    try:
        with open(Path(uploadrr_dir) / CONTRACT_NAME, encoding="utf-8") as f:
            contract = json.load(f)
        return contract if contract.get("version") in KNOWN_VERSIONS else {}
    except (OSError, ValueError, AttributeError, RecursionError):
        return {}


def supports_events(uploadrr_dir: str | os.PathLike | None) -> bool:
    """Si el checkout de Uploadrr trae `contrato_eventos.json` con una versión que la app conoce."""
    return bool(_contract(uploadrr_dir))


def supports_config(uploadrr_dir: str | os.PathLike | None) -> bool:
    """Si además admite `--config RUTA` (`"config": true`): cada subida lleva su propio config (upload_execution/config.py)."""
    return _contract(uploadrr_dir).get("config") is True


def supports_several_base_sources(uploadrr_dir: str | os.PathLike | None) -> bool:
    """Whether `--base-desde` can be repeated and take `QBIT:<info-hash>` (`"base_desde_varias": true`): the torrent
    comes from qBittorrent first, then from each tracker that has the same file. An older checkout takes one TRACKER:ID."""
    return _contract(uploadrr_dir).get("base_desde_varias") is True


def reads_tracker_files(uploadrr_dir: str | os.PathLike | None) -> bool:
    """Whether the checkout does with a tracker file what this app expects (`"tracker_files"` equal to
    TRACKER_FILES_READER), `--tracker-files` included: the files the app hands it mean nothing to an Uploadrr that
    reads them another way (an older one took only the id tables from them and kept each tracker's rules in a class of
    its own, or read its own folder whatever it was told)."""
    reader = _contract(uploadrr_dir).get("tracker_files")
    return type(reader) is int and reader == TRACKER_FILES_READER


def events_path(launch: int | str) -> Path:
    """El fichero de eventos de este trabajo, junto a la base (el proceso de Uploadrr lo escribe con el mismo usuario).
    Un trabajo nuevo por intento; el reenvío a qBittorrent repite el mismo, por eso lleva su propio nombre."""
    return db_path().parent / "eventos_uploadrr" / f"{launch}.jsonl"


def prepare_file(path: str | os.PathLike) -> bool:
    """Lo deja vacío y creado: los eventos de un intento anterior nunca se leen. False si no se puede escribir.
    Private like the per-upload config: the folder 0700 and a new file 0600 (O_EXCL: never one that was there, nor
    whatever a link left in its place points at)."""
    try:
        path = Path(path)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.parent.is_symlink():
            # chmod would restrict whatever folder the link points at; its events would land there too.
            logger.warning("La carpeta de eventos de Uploadrr es un enlace: no se usa")
            return False
        try:
            os.chmod(path.parent, 0o700)  # mkdir leaves the mode of one that was there
        except OSError as exc:
            # A folder left by another user (PUID changed on a NAS): the file itself is still created 0600 below.
            logger.warning("No se pudo restringir la carpeta de eventos de Uploadrr: %s", type(exc).__name__)
        path.unlink(missing_ok=True)
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        return True
    except OSError as exc:
        logger.warning("No se puede preparar el fichero de eventos de Uploadrr: %s", type(exc).__name__)
        return False


def without_events(args: list[str]) -> list[str]:
    """`args` without `--eventos <ruta>`: when prepare_file refused the path, Uploadrr must not write there either (it
    would create the file with its own umask, outside the private folder)."""
    out, i = [], 0
    while i < len(args):
        if args[i] == "--eventos":
            i += 2
            continue
        if str(args[i]).startswith("--eventos="):
            i += 1
            continue
        out.append(args[i])
        i += 1
    return out


def delete_file(path: str | os.PathLike | None) -> None:
    if path:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            logger.warning("No se pudo borrar el fichero de eventos de Uploadrr")


def sweep_event_files() -> int:
    """Al arrancar no hay ninguna subida viva: los ficheros de eventos que quedan son de una que murió con la aplicación."""
    deleted = 0
    try:
        files = [f for f in (db_path().parent / "eventos_uploadrr").iterdir() if f.is_file() or f.is_symlink()]
    except OSError:
        return 0
    for file in files:
        try:
            file.unlink()
            deleted += 1
        except OSError:
            logger.warning("No se pudo borrar un fichero de eventos de una subida interrumpida")
    return deleted


def _once(warned: set[str], key: str, text: str) -> None:
    """Avisa en el log una sola vez por clave: un Uploadrr más nuevo repetiría el aviso en cada línea."""
    if key not in warned:
        warned.add(key)
        logger.warning("Eventos de Uploadrr: %s", text)


# (fase, estado) de un evento `fase` -> (clave cruda de uploadrr_progress, pct) que ya entiende advance_running_phase.
_PHASES: dict[tuple[str, str], tuple[str, int]] = {
    ("analisis", "empieza"): ("queue_processing", 100),
    ("analisis", "hecha"): ("video_metadata", 100),
    ("duplicados", "empieza"): ("duplicates", 50),
    ("duplicados", "hecha"): ("duplicates", 100),
    ("capturas", "empieza"): ("screenshots_generate", 0),
    ("capturas", "hecha"): ("screenshots_upload", 100),
    ("subida_capturas", "empieza"): ("screenshots_upload", 0),
    ("subida_capturas", "hecha"): ("screenshots_upload", 100),
    ("torrent", "empieza"): ("hashing", 0),
    ("torrent", "hecha"): ("torrent_create", 100),
    ("subida", "empieza"): ("uploading_emu", 0),
    ("subida", "hecha"): ("uploading_emu", 100),
    ("cliente", "empieza"): ("qbittorrent_add", 0),
    ("cliente", "hecha"): ("qbittorrent_add", 100),
}
# `avance` con pct: solo estas dos fases lo emiten (el hash del torrent y las capturas subidas).
_PROGRESS_STAGES = {"subida_capturas": "screenshots_upload", "torrent": "hashing"}
_STEPS = ("screenshots", "torrent")
# The `aviso` codes about the tracker's own rules, with the function that writes each one's text from its `datos`.
_TRACKER_NOTICES = {"nombre_incompleto": texto_aviso_nombre, "capturas_fuera_de_rango": texto_aviso_capturas}

# Por qué no entró en qBittorrent (`cliente ok:false motivo:`), en una frase para el usuario.
CLIENT_REASONS: dict[str, str] = {
    "login": N_("credenciales incorrectas"),
    "ya_estaba": N_("el torrent ya estaba en qBittorrent"),
    "no_aceptado": N_("qBittorrent no aceptó el torrent"),
    "no_parado": N_("no se pudo dejar el torrent parado"),
    "no_arrancado": N_("no se pudo arrancar el torrent"),
    "no_confirmado": N_("Uploadrr no pudo confirmar que se añadiera"),
    "no_seed": N_("no hay nada que sembrar"),
    "sin_torrent": N_("no se pudo descargar el .torrent firmado desde eMuwarez"),
    "no_visible": N_("eMuwarez no enseña el torrent: estará pendiente de moderación (o lo han retirado)"),
    "sin_cliente": N_("Uploadrr no tiene cliente de torrents configurado"),
    "solo_cliente_no_qbit": N_("el cliente de Uploadrr no es qBittorrent"),
    "cliente_no_soportado": N_("el cliente de torrents no está soportado"),
    "sin_emu": N_("Uploadrr no tiene ese tracker configurado"),
    "no_coincide": N_("el .torrent de eMuwarez no coincide con los ficheros"),
    "error": N_("error al hablar con qBittorrent"),
    "faltan_ficheros": N_("qBittorrent no encuentra los ficheros"),
    "error_ficheros": N_("qBittorrent da error al leer los ficheros"),
}

# Qué dice la app de cada `resultado.codigo` de un fallo. Los fragmentos en inglés son los que ya buscan los frenos del
# lote (`batches.PER_ITEM_FAILURE_MARKERS`): un duplicado o un grupo vetado siguen siendo fallo de ese ítem.
RESULT_MESSAGES: dict[str, str] = {
    "duplicado": N_("Ya hay un torrent igual en eMuwarez (Potential duplicate on EMU)"),
    "busqueda_caida": N_("No se pudo buscar duplicados en eMuwarez (Dupe search failed on EMU)"),
    "rechazado": N_("eMuwarez rechazó la subida"),
    "sin_respuesta": N_("eMuwarez no ha respondido: estará caído o inaccesible, prueba más tarde"),
    "tmdb": N_("No se encontró en TMDb (TMDb ID not found)"),
    "sin_video": N_("No hay ningún vídeo en la ruta preparada"),
    "cliente_fallido": N_("No se pudo añadir el torrent a qBittorrent"),
    "excepcion": N_("Error inesperado de Uploadrr"),
    "grupo_prohibido": N_("Grupo vetado en eMuwarez (Banned group on EMU)"),
    "contenido_prohibido": N_("Contenido vetado en eMuwarez (Banned content on EMU)"),
    "tracker_invalido": N_("Uploadrr no reconoce el tracker"),
    "checks_fallidos": N_("Uploadrr no pasó las comprobaciones previas"),
    "cancelado": N_("Uploadrr canceló la subida"),
    "torrent_viejo": N_("El .torrent que había en el tmp de Uploadrr es de otra versión del fichero"),
    "tmp_sucio": N_("Uploadrr no pudo limpiar su carpeta tmp"),
    "error_prep": N_("Falló la preparación de la subida en Uploadrr"),
    "args_invalidos": N_("Uploadrr rechazó los argumentos de la subida"),
    "salida_inesperada": N_("Uploadrr salió con error sin explicar por qué"),
    "sin_rutas": N_("Uploadrr no recibió ninguna ruta que subir"),
    "sin_trackers": N_("Uploadrr no tiene ningún tracker válido"),
    "sin_config": N_("Uploadrr no encuentra su config.yaml"),
    "config_invalida": N_("El config.yaml de Uploadrr no es válido"),
    "interrumpido": N_("Uploadrr fue interrumpido"),
    "tipo_desconocido": N_("eMuwarez no tiene el tipo de esta copia (Unknown type on EMU)"),
    "base_sin_torrent": N_("No se pudo conseguir el torrent de la otra subida (ni de qBittorrent ni de los otros "
                           "trackers) para hacer el de esta con las mismas piezas"),
    "base_no_coincide": N_("El torrent del otro tracker no coincide con el fichero de la carpeta de subidas: no se sube "
                           "para no crear un torrent que no se pueda sembrar junto al otro"),
}


class EventState:
    """Lo que dicen los eventos de una ejecución, acumulado. Se usa desde un solo hilo (el del seguidor)."""

    def __init__(self) -> None:
        self.start: Optional[dict] = None
        self.steps: list[str] = []
        self.url: Optional[str] = None
        self.torrent_id: Optional[str] = None
        self.client: Optional[dict] = None
        self.pack_notice: Optional[str] = None
        self.tracker_notices: dict[str, str] = {}  # by code: what the tracker's own rules miss in the name or description
        self.result: Optional[dict] = None
        self.sending = False  # between `envio empieza` and its `hecha`: the torrent may be on the tracker without us knowing
        self._warned: set[str] = set()

    def apply(self, ev: dict) -> list[tuple]:
        """Registra un evento y devuelve lo que la app tiene que hacer con él, en orden:
        ("fase", clave_cruda, pct) · ("paso", clave) · ("qbit_ok", ya_estaba) · ("qbit_fallo", motivo, ruta) ·
        ("envio", enviando)."""
        name = ev.get("ev")
        if name == "inicio":
            self.start = ev
            return []
        if name == "fase":
            key, state, pct = ev.get("clave"), ev.get("estado"), ev.get("pct")
            if state == "avance" and key in _PROGRESS_STAGES:
                return [("fase", _PROGRESS_STAGES[key], max(0, min(100, pct)))] if isinstance(pct, int) else []
            if key == "envio" and state in ("empieza", "hecha"):
                self.sending = state == "empieza"
                return [("envio", self.sending)]
            if (key, state) in _PHASES:
                return [("fase", *_PHASES[(key, state)])]
            if state != "fallida":  # a failed phase is reported by the result, not as progress
                _once(self._warned, f"fase:{key}:{state}", f"fase desconocida {key!r}/{state!r}, se ignora")
            return []
        if name == "paso_hecho":
            step = ev.get("paso")
            if step not in _STEPS:
                _once(self._warned, f"paso:{step}", f"paso desconocido {step!r}, se ignora")
                return []
            return [("paso", step)]
        if name == "subido":
            url, torrent_id = ev.get("url"), ev.get("torrent_id")
            if not isinstance(url, str) or not isinstance(torrent_id, int) or isinstance(torrent_id, bool):
                _once(self._warned, "subido", "evento «subido» sin url o torrent_id válidos, se ignora")
                return []
            self.url, self.torrent_id = url, str(torrent_id)
            return [("paso", "tracker")]
        if name == "cliente":
            if not isinstance(ev.get("ok"), bool):
                _once(self._warned, "cliente", "evento «cliente» sin ok, se ignora")
                return []
            self.client = ev
            if ev["ok"]:
                return [("qbit_ok", ev.get("ya_estaba") is True)]
            reason, path = ev.get("motivo"), ev.get("ruta")
            # Sin cliente configurado Uploadrr no intentó nada: como con el texto, no cuenta como fallo de qBittorrent.
            return [] if reason == "sin_cliente" else [("qbit_fallo", reason, path if isinstance(path, str) else None)]
        if name == "aviso":
            if ev.get("codigo") == "pack_incompleto" and isinstance(ev.get("datos"), dict):
                data = ev["datos"]
                missing = [str(n) for n in data.get("faltan") or [] if isinstance(n, int)]
                season = data.get("temporada")
                self.pack_notice = texto_aviso_pack("?" if season is None else season, missing)
            elif ev.get("codigo") in _TRACKER_NOTICES:
                if text := _TRACKER_NOTICES[ev["codigo"]](ev.get("datos")):
                    self.tracker_notices[ev["codigo"]] = text
                else:
                    _once(self._warned, f"aviso:{ev['codigo']}", f"aviso «{ev['codigo']}» sin datos válidos, se ignora")
            else:
                _once(self._warned, f"aviso:{ev.get('codigo')}", f"aviso desconocido {ev.get('codigo')!r}, se ignora")
            return []
        if name == "resultado":
            if not isinstance(ev.get("ok"), bool):
                _once(self._warned, "resultado", "evento «resultado» sin ok, se ignora")
                return []
            self.result = ev
            return []
        _once(self._warned, f"ev:{name}", f"evento desconocido {name!r}, se ignora")
        return []


def state_record(state: EventState) -> dict:
    """Lo que guarda una subida que falla después de subir el torrent (como `registro._ficha_del_torrent`, pero de `subido`)."""
    if not state.url:
        return {}
    return {"result_url": state.url, "result_torrent_id": state.torrent_id, "torrent_subido": 1}


def for_tracker(text: str, name: str = EMU.nombre, tk: str = "") -> str:
    """Los textos de este módulo y los de qBittorrent hablan de eMuwarez: en la subida a otro tracker, con su nombre
    (`nombre`) y, en el fragmento en inglés que buscan los frenos del lote, con su `-tk` (`tk`)."""
    if name != EMU.nombre:
        text = text.replace(EMU.nombre, name)
    return text.replace(f" on {EMU.uploadrr})", f" on {tk})") if tk else text


def failure_message(result: dict, name: str = EMU.nombre, tk: str = "") -> str:
    """El texto de un `resultado` con ok:false: el de su código y, si Uploadrr dio `detalle`, ese detalle.
    `nombre` y `tk`: los del tracker de la subida (for_tracker)."""
    code = result.get("codigo")
    text = for_tracker(t(RESULT_MESSAGES[code]) if code in RESULT_MESSAGES
                       else t("Uploadrr terminó con el resultado «{code}»", code=code), name, tk)
    detail = result.get("detalle")
    if isinstance(detail, str) and detail.strip() and detail.strip() not in text:
        text += f": {detail.strip()}"
    return text


def duplicate_candidates(result: dict | None) -> list[dict] | None:
    """Los torrents del tracker con los que chocó un `resultado` `duplicado` (`candidatos`), sin lo que no se entiende;
    vacía si no los trae (es opcional). None si no es un duplicado."""
    if not result or result.get("codigo") != "duplicado":
        return None
    valid = []
    for c in (result.get("candidatos") if isinstance(result.get("candidatos"), list) else [])[:5]:
        if not isinstance(c, dict) or not isinstance(c.get("nombre"), str) or type(c.get("tamaño")) is not int:
            continue
        link = c.get("enlace")
        # Solo una ficha http(s), y sin claves aunque el tracker las pusiera en la URL; una URL rota se queda sin enlace.
        try:
            link = url_sin_claves(link) if isinstance(link, str) and link.startswith(("https://", "http://")) else None
        except ValueError:
            link = None
        valid.append({"nombre": c["nombre"], "tamaño": c["tamaño"], "enlace": link})
    return valid


def classify_with_events(state: EventState, returncode: int | None, name: str = EMU.nombre,
                         tk: str = "") -> dict:
    """El veredicto de una ejecución con eventos, con las claves de `classify_upload_result` más `torrent_subido` y
    `duplicados` (duplicate_candidates).

    `resultado.ok` y el código de salida tienen que estar de acuerdo para que sea una subida buena; en cualquier
    otro caso es fallida y el mensaje dice cuál es el desacuerdo. `subido`, si llegó, se conserva siempre."""
    r = state.result
    output = f"exit code {returncode}"
    if r is None:
        # El proceso murió a mitad (o no pudo decir cómo acabó): sin resultado no se sabe si se subió.
        error = (t("Uploadrr terminó con {output} sin dar un resultado: no se sabe si la subida llegó a hacerse.",
                   output=output)
                 if returncode == 0 else
                 t("Uploadrr murió a mitad de la subida ({output}) sin dar un resultado.", output=output))
    elif r["ok"] and returncode == 0:
        error = None
    elif r["ok"]:
        error = t("Uploadrr dijo que la subida fue bien, pero salió con {output}: se da por fallida.", output=output)
    else:
        error = failure_message(r, name, tk)
        if returncode != 0:
            error += f"\nExit code: {returncode}"
    if error and state.url:
        error += t(" El torrent sí llegó a subirse a {name}.", name=name)
    return {
        "status": "failed" if error else "completed",
        "result_url": state.url,
        "torrent_id": state.torrent_id,
        "error_summary": error,
        "exit_code": returncode,
        "season_pack_warning": state.pack_notice,
        "tracker_warnings": list(state.tracker_notices.values()),
        "duplicados": duplicate_candidates(r),
    }


_READ_BYTES = 1024 ** 2
_MAX_LINE_BYTES = 4 * 1024 ** 2  # far above any event


class EventFollower:
    """Lee el fichero de eventos según crece y pasa cada evento válido a `al_evento`. Nunca lanza.

    Tolera una última línea a medias (espera a su salto de línea), líneas que no son JSON o demasiado largas, y eventos
    de otra versión."""

    def __init__(self, path: str | os.PathLike, on_event: Callable[[dict], None]) -> None:
        self._path = Path(path)
        self._on_event = on_event
        self._pos = 0
        self._rest = b""
        self._skipping = False  # inside a line that is too long
        self._warned: set[str] = set()
        self._lock = threading.Lock()  # read by the follower thread and, before `start`, by each pipe's thread

    def read(self) -> None:
        """Procesa las líneas completas que haya desde la última lectura."""
        with self._lock:
            try:
                with open(self._path, "rb") as f:
                    f.seek(self._pos)
                    while data := f.read(_READ_BYTES):
                        self._pos += len(data)
                        self._feed(data)
            except OSError:
                return

    def _feed(self, data: bytes) -> None:
        *lines, self._rest = (self._rest + data).split(b"\n")
        if self._skipping and lines:
            lines.pop(0)
            self._skipping = False
        for line in lines:
            self._line(line)
        if self._skipping or len(self._rest) > _MAX_LINE_BYTES:
            _once(self._warned, "larga", "una línea es demasiado larga, se ignora")
            self._rest, self._skipping = b"", True

    def follow(self, stop: threading.Event, each: float = 0.1) -> None:
        while not stop.is_set():
            self.read()
            stop.wait(each)

    def finish(self) -> None:
        """Última lectura con el proceso ya muerto: una línea final sin salto de línea también cuenta si es JSON entero."""
        self.read()
        with self._lock:
            rest, self._rest = self._rest, b""
            self._line(rest)

    def _line(self, raw: bytes) -> None:
        raw = raw.strip()
        if not raw:
            return
        try:
            ev = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            _once(self._warned, "json", "una línea no es JSON, se ignora")
            return
        if not isinstance(ev, dict) or not isinstance(ev.get("ev"), str):
            _once(self._warned, "forma", "una línea no es un evento, se ignora")
            return
        if ev.get("v") not in KNOWN_VERSIONS:
            _once(self._warned, f"v:{ev.get('v')}", f"versión {ev.get('v')!r} del evento desconocida, se ignora")
            return
        try:
            self._on_event(ev)
        except Exception:
            logger.exception("Eventos de Uploadrr: no se pudo aplicar el evento %r", ev.get("ev"))


__all__ = [
    "supports_events", "reads_tracker_files", "TRACKER_FILES_READER", "events_path", "prepare_file", "without_events", "delete_file", "EventState", "EventFollower",
    "classify_with_events", "state_record", "failure_message", "for_tracker", "CLIENT_REASONS", "RESULT_MESSAGES",
]
