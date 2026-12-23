"""El config de Uploadrr de cada subida: un fichero propio (`--config`) hecho a partir del config.yaml del usuario,
que no se toca. And, beside it, each upload's copy of the tracker files the app read when it started
(`--tracker-files`)."""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from ...database import db_path, get_setting_canonical
from ...i18n import t
from ...integrations.base import texto_de_error
from ...integrations.qbittorrent import qbit_configurado
from ..settings import leer_ajuste
from ..image_hosts import fallback_order, get_host_key
from ..uploadrr_config import (
    SCREENS_API_KEY_HOSTS,
    stage_anon_off,
    default_uploadrr_config_path,
    read_config_lines,
    stage_add_logo,
    stage_emu_config,
    stage_image_hosts,
    stage_job_signature,
    stage_keep_quiet_off,
    stage_oxipng_on,
    stage_per_episode_screens,
    stage_thumbnail_width,
    stage_qbittorrent_config,
    stage_tmdb_key,
    stage_tracker_config,
    staged_config_text,
)
from ..trackers import EMU, TRACKERS, files_as_read, motivo_para_no_subir
from ..uploadrr_contract import get_runtime_settings
from ..uploadrr_events import reads_tracker_files
from .comun import _get_db_conn, logger
from .registro import append_upload_log
from ..settings import ajuste_de_tracker, key_withheld


class ConfigNoPreparada(RuntimeError):
    """El config.yaml de Uploadrr no se pudo preparar: lanzarlo así lo haría fallar con las claves sin poner."""


def _lineas_preparadas(job_id: int, cwd: str, *, solo_cliente: bool = False) -> list[str] | None:
    """El config de verdad con DEFAULT.tmdb / TRACKERS.EMU.api_key / SCREENS / TORRENT_CLIENTS.qbit de Ajustes.

    None si no hay nada que preparar (config.yaml missing, or no secrets configured). Si preparar el config falla lanza
    ConfigNoPreparada: el job termina fallido sin lanzar Uploadrr.
    """
    config_path = default_uploadrr_config_path(cwd)
    if not config_path.exists():
        append_upload_log(
            job_id, "warning",
            t("config.yaml no encontrado en {path}; no se prepara el config de la subida.", path=config_path),
            stream="system",
        )
        return None

    conn = _get_db_conn()
    try:
        tmdb_key = get_setting_canonical(conn, "tmdb.api_key")
        emu_key = ajuste_de_tracker(conn, "api_key")
        # Los otros trackers (fase B) con clave puesta: su bloque TRACKERS.<X> va en el config de la subida.
        claves_otros = {
            t.uploadrr: clave for t in TRACKERS.values() if t is not EMU
            if (clave := (ajuste_de_tracker(conn, "api_key", t.id) or "").strip())
        }
        img_hosts = fallback_order(conn)
        img_api_keys = {
            host_id: key for host_id in SCREENS_API_KEY_HOSTS
            if (key := get_host_key(conn, host_id))
        }
        qbit_url = get_setting_canonical(conn, "qbit.url")
        qbit_tag = get_setting_canonical(conn, "qbit.tag")
        # El logo va en la descripción salvo que se haya apagado a mano.
        add_logo = leer_ajuste(conn, "emu_add_logo")
        # Las capturas de un pack, solo del primer capítulo salvo que se pidan todas.
        per_episode_screens = leer_ajuste(conn, "emu_per_episode_screens")
        qbit_username = get_setting_canonical(conn, "qbit.username")
        qbit_password = get_setting_canonical(conn, "qbit.password")
        qbit_qui = get_setting_canonical(conn, "qbit.qui_proxy_url")
        fila = conn.execute("SELECT tracker, personal_signature FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        destination = TRACKERS.get(fila[0]) if fila and fila[0] else EMU
        # Paused, or its key removed, while the upload waited for its turn: config.yaml may still have an old one.
        refused = destination and key_withheld(conn, destination) and motivo_para_no_subir(conn, destination.id)
        withheld = [t.uploadrr for t in TRACKERS.values() if key_withheld(conn, t)]
    finally:
        conn.close()

    if refused:
        raise ConfigNoPreparada(refused)
    if not img_hosts:
        # La comprobación previa ya lo para, pero la lista puede cambiar entre ella y el lanzamiento: sin esto,
        # Uploadrr tiraría de los proveedores de su config.yaml, que el usuario quitó.
        raise ConfigNoPreparada(
            t("No hay ningún proveedor de imágenes en Configuración. No se lanza la subida: añade uno y reinténtala.")
        )

    try:
        lines = read_config_lines(config_path)
        changed = False
        if tmdb_key:
            lines, _msg = stage_tmdb_key(lines, tmdb_key)
            changed = True
        if emu_key:
            lines, _msg = stage_emu_config(lines, api_key=emu_key)
            changed = True
        for tracker, clave in claves_otros.items():
            lines, _msg = stage_tracker_config(lines, tracker, api_key=clave)
        for tracker in withheld:  # nor with a key of its own in config.yaml
            try:
                lines, _msg = stage_tracker_config(lines, tracker, api_key="")
            except ValueError:   # a block written some other way: this upload neither goes there nor reads from it
                logger.warning("Subida %s: no se pudo quitar la clave de %s del config", job_id, tracker)
        # A tracker's own rules win over the user's settings.
        lines, _msg = stage_add_logo(lines, add_logo and (destination is None or destination.logo))
        lines, _msg = stage_per_episode_screens(
            lines, per_episode_screens and (destination is None or destination.episode_screens))
        if destination and destination.thumbnail_width:
            lines, _msg = stage_thumbnail_width(lines, destination.thumbnail_width)
        lines, _msg = stage_keep_quiet_off(lines)
        lines, _msg = stage_oxipng_on(lines)
        lines, _msg = stage_anon_off(lines)
        if not solo_cliente:
            # Uploadrr's explicit --solo-cliente path does not render a description.
            lines = stage_job_signature(lines, destination.uploadrr if destination else "",
                                        personal=bool(fila and fila[1]))
        changed = True
        # Siempre hay al menos uno (ver arriba): esto es lo que hace que la
        # preferencia del usuario (p. ej. Pixhost) llegue de verdad a Uploadrr
        # en vez de que use el orden de img_hosts de su propio config.yaml.
        lines, _msg = stage_image_hosts(lines, img_hosts=img_hosts, api_keys=img_api_keys)
        changed = True
        if qbit_configurado(qbit_url, qbit_qui):
            # Without this, Uploadrr falls back to whatever
            # DEFAULT.default_torrent_client its own config.yaml ships with
            # (confirmed: "watch", not "qbit") — the job finishes
            # "successfully" but silently never touches qBittorrent's API.
            lines, _msg = stage_qbittorrent_config(
                lines, url=qbit_url or "", username=qbit_username or "", password=qbit_password or "", tag=qbit_tag,
                base_dir=cwd, qui_proxy_url=qbit_qui,
            )
            changed = True
        if not changed:
            append_upload_log(
                job_id, "warning",
                t("Sin tmdb.api_key/emu.api_key configuradas; config.yaml no se modifica."),
                stream="system",
            )
            return None
        return lines
    except Exception as exc:
        raise _no_preparada(exc) from exc


def _no_preparada(exc: Exception) -> ConfigNoPreparada:
    return ConfigNoPreparada(
        t("No se pudo preparar el config.yaml de Uploadrr ({error}). No se lanza la subida: con el config sin preparar "
          "fallaría.", error=texto_de_error(exc))
    )


CARPETA_CONFIGS = "config_uploadrr"


def ruta_config(launch: int | str) -> Path:
    """El config de Uploadrr de este trabajo, junto a la base; el reenvío a qBittorrent repite el trabajo con otro nombre."""
    return db_path().parent / CARPETA_CONFIGS / f"{launch}.yaml"


def ruta_descripcion(job_id: int) -> Path:
    """La descripción propia de este trabajo (`-df`), junto a su config: se borra igual al acabar y al arrancar."""
    return db_path().parent / CARPETA_CONFIGS / f"{job_id}-descripcion.txt"


def preparar_descripcion_de_la_subida(ruta: str | os.PathLike, texto: str) -> None:
    """Escribe la descripción propia en `ruta`, como el config (0600, O_EXCL). Si no se puede, la subida no se lanza:
    saldría sin ella."""
    ruta = Path(ruta)
    try:
        ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(ruta.parent, 0o700)  # mkdir leaves the mode of one that was there
        ruta.unlink(missing_ok=True)  # la de un intento que no se borró
        with os.fdopen(os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as destino:
            destino.write(texto.encode("utf-8"))
    except OSError as exc:
        raise ConfigNoPreparada(
            t("No se pudo preparar la descripción de la subida ({error}). No se lanza: saldría sin ella.",
              error=texto_de_error(exc))
        ) from exc


def sin_config_por_subida(cwd: str) -> ConfigNoPreparada:
    """Un Uploadrr que no anuncia `--config` (otro `uploadrr.path`, más viejo): ya no se escribe en su config.yaml."""
    return ConfigNoPreparada(
        t("El Uploadrr de {path} es anterior a esta versión de eMuwarr: no admite el config por subida (--config). "
          "No se lanza: actualízalo o deja la ruta de Uploadrr que trae la imagen.", path=cwd)
    )


def tracker_files_path(launch: int | str) -> Path:
    """This job's copy of the tracker files (`--tracker-files`), next to its config: deleted with it at the end and
    at startup."""
    return db_path().parent / CARPETA_CONFIGS / f"{launch}-trackers"


def prepare_tracker_files(cwd: str, folder: str | os.PathLike | None) -> None:
    """Write in `folder` every tracker file as the app read it when it started. Uploadrr takes them from there
    (`--tracker-files`) and none from its own `data/trackers`: its ids and what it sends come from the same bytes as
    the app's rules, names and checks, whatever the checkout has (another `uploadrr.path`, a file changed while the
    app runs or between this and the launch). Every file, not only the one of the upload's tracker: a `--base-desde`
    source is another tracker, and its file says where that tracker's key goes. Without `folder` the checkout doesn't
    take one (`reads_tracker_files`: older, or it does something else with the files) and it is not launched: it would
    upload with its own. Asked again here: the command was built before the wait for a turn, and the checkout can have
    changed since. The folder is 0700 and each file is born 0600 in a folder just made (never one that was there).
    """
    if not folder or not reads_tracker_files(cwd):
        raise ConfigNoPreparada(
            t("El Uploadrr de {path} no es de esta versión de eMuwarr: no trata los ficheros de tracker (data/trackers) "
              "como ella. No se lanza: actualízalo o deja la ruta de Uploadrr que trae la imagen.", path=cwd)
        )
    folder = Path(folder)
    try:
        folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(folder.parent, 0o700)  # mkdir leaves the mode of one that was there
        delete_tracker_files(folder)  # the one of an attempt that wasn't deleted
        folder.mkdir(mode=0o700)
        for name, content in files_as_read().items():
            with os.fdopen(os.open(folder / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as target:
                target.write(content)
    except OSError as exc:
        delete_tracker_files(folder)
        raise ConfigNoPreparada(
            t("No se pudieron preparar los ficheros de tracker de la subida ({error}). No se lanza: Uploadrr no tendría "
              "los que leyó eMuwarr.", error=texto_de_error(exc))
        ) from exc


def delete_tracker_files(folder: str | os.PathLike | None) -> None:
    if folder:
        _delete(Path(folder), "No se pudieron borrar los ficheros de tracker de una subida")


def _delete(path: Path, warning: str) -> bool:
    """Delete a file, a link or a whole folder of the per-upload configs. False (and a log line) if something stays."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
        return True
    except OSError:
        logger.warning(warning)
        return False


def preparar_config_de_la_subida(job_id: int, cwd: str, ruta: str | os.PathLike, *,
                                  solo_cliente: bool = False) -> None:
    """Escribe en `ruta` el config.yaml del usuario con lo de Ajustes; el config.yaml no se toca.

    Lleva claves: la carpeta es 0700 y el fichero nace 0600 (O_EXCL: nunca se abre uno que ya estaba). Sin config.yaml
    no se escribe nada y Uploadrr sale con `sin_config`, como sin `--config`.
    """
    lines = _lineas_preparadas(job_id, cwd, solo_cliente=solo_cliente)
    if lines is None:
        return
    ruta = Path(ruta)
    try:
        ruta.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(ruta.parent, 0o700)  # mkdir no lo cambia si ya existía
        ruta.unlink(missing_ok=True)  # el de un intento que no se borró
        with os.fdopen(os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as destino:
            destino.write(staged_config_text(lines).encode("utf-8"))
    except Exception as exc:
        borrar_config_de_la_subida(ruta)
        raise _no_preparada(exc) from exc
    append_upload_log(
        job_id, "info",
        t("Config de Uploadrr preparado para esta subida (DEFAULT.tmdb / TRACKERS.{tracker}.api_key / "
          "SCREENS.img_hosts / TORRENT_CLIENTS.qbit).", tracker=_uploadrr_del_trabajo(job_id)),
        stream="system",
    )


def _uploadrr_del_trabajo(job_id: int) -> str:
    """El bloque TRACKERS.<X> de la subida (`upload_jobs.tracker`); eMuwarez si no se sabe (solo es para el registro)."""
    try:
        conn = _get_db_conn()
        try:
            fila = conn.execute("SELECT tracker FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — el registro no para la subida
        fila = None
    tracker = TRACKERS.get(fila[0] if fila and fila[0] else "") or EMU
    return tracker.uploadrr


def borrar_config_de_la_subida(ruta: str | os.PathLike | None) -> None:
    if ruta:
        try:
            Path(ruta).unlink(missing_ok=True)
        except OSError:
            logger.warning("No se pudo borrar el config de Uploadrr de una subida")


def barrer_configs_de_subidas() -> int:
    """Al arrancar no hay ninguna subida viva: los config que quedan (y las carpetas con los ficheros de tracker de
    cada una) son de una que murió con la aplicación."""
    carpeta = db_path().parent / CARPETA_CONFIGS
    try:
        restos = list(carpeta.iterdir())
    except OSError:
        return 0
    return sum(_delete(resto, "No se pudo borrar un config de Uploadrr de una subida interrumpida") for resto in restos)


def migrar_config_bak() -> bool:
    """Una vez, al arrancar: las versiones anteriores dejaban junto a config.yaml un config.yaml.bak, el config de verdad
    (el que se editaba a mano), y escribían las claves en config.yaml. Si el .bak difiere, pasa a ser config.yaml; luego
    se aparta como config.yaml.migrado. True si había .bak.

    En la imagen config.yaml es un enlace a /config/Uploadrr/data y la imagen ya no trae el del .bak: se busca junto al
    destino del enlace."""
    conn = _get_db_conn()
    try:
        uploadrr_path = get_runtime_settings(conn)["uploadrr_path"]
    finally:
        conn.close()
    if not uploadrr_path:
        return False
    config = default_uploadrr_config_path(uploadrr_path).resolve()
    bak = config.with_name("config.yaml.bak")
    if not bak.is_file():
        return False
    contenido = bak.read_bytes()
    if not config.is_file() or config.read_bytes() != contenido:
        # Aparte y renombrado: un fallo a medias (disco lleno) no deja config.yaml cortado. Toma el modo del que
        # sustituye (o el del .bak), que os.replace no conserva; el temporal nace privado.
        modo = stat.S_IMODE((config if config.is_file() else bak).stat().st_mode)
        temporal = config.with_name("config.yaml.migrando")
        temporal.unlink(missing_ok=True)
        try:
            with os.fdopen(os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as destino:
                destino.write(contenido)
            os.chmod(temporal, modo)
            os.replace(temporal, config)
        except OSError:
            temporal.unlink(missing_ok=True)
            raise
    bak.replace(config.with_name("config.yaml.migrado"))
    return True
