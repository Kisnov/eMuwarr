"""Lo que la app cambia en el config.yaml de Uploadrr para cada subida (upload_execution/config.py lo escribe en el
fichero de la subida; el config.yaml del usuario no se toca).

Son ediciones por líneas, en memoria, con las funciones puras de services/uploadrr_yaml.py: conservan los comentarios
y lo que la app no gestiona del config del usuario.
"""
from __future__ import annotations

import re
import os
import stat
from pathlib import Path
from typing import Optional

from .uploadrr_yaml import (
    find_child_block,
    find_top_block,
    get_block_key,
    get_child_inline_mapping,
    set_block_key,
    set_child_inline_mapping,
    set_emu_config,
    set_tracker_config,
    yaml_scalar,
)
from ..i18n import t
from ..integrations.qbittorrent import split_base_url
from .image_hosts import IMAGE_HOSTS

# The TORRENT_CLIENTS entry name we manage ourselves — matches the fork's own
# example config.yaml convention. Fixed (not read from the user's config) so
# DEFAULT.default_torrent_client always has a predictable target to point at.
QBIT_CLIENT_KEY = "qbit"

# Los hosts cuya API key hay que escribir en SCREENS.API_KEYS del config del
# fork. Se DERIVA de IMAGE_HOSTS en vez de mantenerse a mano.
#
# La lista escrita a mano dejaba fuera a imghost.dev suponiendo que su clave
# vivía en un bloque ADULT.API_KEYS aparte. Comprobado contra el fork: no. Es
# un CheveretoTemplate como los demás y lee SCREENS.API_KEYS, lanzando
# KeyError si no la encuentra. O sea que configurabas su clave en Ajustes, se
# guardaba, y la subida fallaba igual porque nunca llegaba allí.
SCREENS_API_KEY_HOSTS = tuple(h["id"] for h in IMAGE_HOSTS if h["needs_key"])


def default_uploadrr_config_path(uploadrr_dir: str) -> Path:
    """Return the conventional Uploadrr config.yaml path under uploadrr_dir/data.

    Pure path arithmetic — does not check existence or touch the filesystem.
    """
    return Path(uploadrr_dir) / "data" / "config.yaml"


def read_config_lines(config_path: Path) -> list[str]:
    """Read config.yaml lines from an explicit path. Returns [] if missing."""
    if not config_path.exists():
        return []
    return config_path.read_text(encoding="utf-8", errors="ignore").splitlines()


def automatic_screenshots(conn) -> tuple[Optional[int], bool]:
    """How many screenshots Uploadrr takes for a file (a pack's main ones), from the user's config.yaml (3 without the
    key, as in its args.py), None when that file can't be read; and whether a pack also gets some of every episode (the
    app's setting, unless that file asks for 0). The app never sends `-s` nor changes the first key."""
    from .settings import leer_ajuste
    from .uploadrr_contract import get_runtime_settings
    every_episode = bool(leer_ajuste(conn, "emu_per_episode_screens"))
    try:
        lines = read_config_lines(default_uploadrr_config_path(get_runtime_settings(conn)["uploadrr_path"]))
        every_episode = every_episode and get_block_key(lines, "SCREENS", "per_episode") != "0"
        value = get_block_key(lines, "SCREENS", "screen_count")
        if not lines or (value is None and any("screen_count" in line.partition("#")[0] for line in lines)):
            return None, every_episode  # no file, or written in a way the line reader doesn't follow
        return max(0, int(value or 3)), every_episode
    except (OSError, TypeError, ValueError):
        return None, every_episode


def staged_config_text(lines: list[str]) -> str:
    return "\n".join(lines).rstrip() + "\n"


def stage_tmdb_key(lines: list[str], api_key: str) -> tuple[list[str], str]:
    """Stage DEFAULT.tmdb = <api_key> in memory. Returns (new_lines, change_message)."""
    staged = list(lines)
    message = set_block_key(staged, "DEFAULT", "tmdb", yaml_scalar(api_key))
    return staged, message


def stage_add_logo(lines: list[str], enabled: bool) -> tuple[list[str], str]:
    """Stage DEFAULT.add_logo — si la descripción lleva el logo del contenido.

    El fork lo lee en src/utils/descgen.py e incrusta el logo de TMDb en la
    descripción. Se sube por defecto; esto solo existe para poder quitarlo sin
    tocar su config a mano."""
    staged = list(lines)
    message = set_block_key(staged, "DEFAULT", "add_logo", "true" if enabled else "false")
    return staged, message


def stage_per_episode_screens(lines: list[str], all_episodes: bool) -> tuple[list[str], str]:
    """Stage SCREENS.per_episode — las capturas de cada capítulo de un pack.

    A 0, el fork (src/screenshots/generator.py) solo captura el primer capítulo.
    Con todos los capítulos se deja el valor del config."""
    staged = list(lines)
    if all_episodes:
        return staged, "SCREENS.per_episode sin cambios"
    return staged, set_block_key(staged, "SCREENS", "per_episode", "0")


def stage_thumbnail_width(lines: list[str], width: int) -> tuple[list[str], str]:
    """Stage DEFAULT.img_size: the width in pixels of the description's screenshot thumbnails."""
    staged = list(lines)
    return staged, set_block_key(staged, "DEFAULT", "img_size", str(width))


def stage_oxipng_on(lines: list[str]) -> tuple[list[str], str]:
    """Stage SCREENS.use_oxipng a true y SCREENS.oxipng_level a 2: PNG sin pérdida, mucho más rápido que el 4 por casi el mismo tamaño."""
    staged = list(lines)
    set_block_key(staged, "SCREENS", "use_oxipng", "true")
    return staged, set_block_key(staged, "SCREENS", "oxipng_level", "2")


def stage_keep_quiet_off(lines: list[str]) -> tuple[list[str], str]:
    """Stage AUTO.keep_quiet a false: a true silencia el progreso, `Added to:` y los avisos de qBittorrent que la app lee."""
    staged = list(lines)
    return staged, set_block_key(staged, "AUTO", "keep_quiet", "false")


# Las imágenes de las firmas de serie de las descripciones (SIGNATURES en la config de ejemplo de Uploadrr). Viven en
# docs/firma/ y se enlazan fijadas al commit que las añadió: la descripción de un torrent ya subido no cambia nunca, así
# que su URL tiene que seguir viva aunque el fichero se mueva. Antes estaban en imgbb, que va detrás de Cloudflare, y en
# España los bloqueos de LaLiga lo tiran en días de partido.
_FIRMAS = "https://raw.githubusercontent.com/Kisnov/eMuwarr/59ea09279dad6e04523e1cd7c8de6fa03e681c22/docs/firma/"
FIRMA_ACTUAL = "https://raw.githubusercontent.com/Kisnov/eMuwarr/bd959fb9ef682778dfb0da3a3b595095077f0138/docs/firma/emuwarr-firma-4-destins.webp"
FIRMA_ANONIMA = _FIRMAS + "anonima.png"
# Cada imagen de serie anterior y la que la sustituye.
ENLACE_FIRMA = "https://github.com/Kisnov/eMuwarr"
FIRMAS_ANTERIORES = {
    _FIRMAS + "emuwarr-firma-animada.webp": FIRMA_ACTUAL,
    "https://i.ibb.co/5gt00Zv4/uploadrr-signature.webp": FIRMA_ACTUAL,
    "https://i.ibb.co/3yXzn45j/emuwarr-firma-animada.webp": FIRMA_ACTUAL,
}


_STOCK_LINE = re.compile(
    r"""(?P<key>signature|pr_signature|anon_signature|anon_pr_signature|movie|tv):[ \t]*"""
    r"""(?P<quote>["'])(?P<value>.*?)(?P=quote)\s*(?:#.*)?"""
)


def _stock_signatures() -> dict[tuple[str, str], str]:
    """Match complete stock values. Custom BBCode can reuse the same image or link."""
    replacements = {}
    release = r"\n[center][size=6][b]Personal Release[/b][/size][/center]"
    for old, current in {**FIRMAS_ANTERIORES, FIRMA_ACTUAL: FIRMA_ACTUAL}.items():
        image = f"[img=400]{old}[/img]"
        linked = f"[url={ENLACE_FIRMA}]{image}[/url]"
        updated = linked.replace(old, current)
        for key, prefix in (("signature", ""), ("pr_signature", release)):
            for logo in (image, linked):
                replacements[key, prefix + rf"\n[center]{logo}[/center]"] = prefix + rf"\n[center]{updated}[/center]"
        replacements["signature", image] = updated
        replacements["signature", f"[center]{image}[/center]"] = f"[center]{updated}[/center]"
        for key in ("movie", "tv"):
            replacements[key, f"[img]{old}[/img]"] = f"[img]{current}[/img]"

    # Preserve the existing migration of the upstream anonymous default.
    for key in ("anon_signature", "anon_pr_signature"):
        for old in ("https://i.ibb.co/n0jF73x/hacker.png", FIRMA_ANONIMA):
            value = rf"\n[center][url=https://codeberg.org/CvT/Uploadrr][img=40]{old}[/img][/url][/center]"
            replacements[key, value] = rf"\n[center][url={ENLACE_FIRMA}][img=40]{FIRMA_ANONIMA}[/img][/url][/center]"
    return replacements


_STOCK_SIGNATURES = _stock_signatures()


def _signature_indent(lines: list[str], start: int, end: int) -> int:
    if start < 0:
        return 2
    for line in lines[start + 1:end]:
        if line.strip() and not line.lstrip().startswith("#"):
            return len(line) - len(line.lstrip(" "))
    return 2


def stage_firma_actual(lines: list[str]) -> tuple[list[str], str]:
    """Migrate only known global defaults in the job's copy of the config."""
    staged = list(lines)
    start, end = find_top_block(lines, "SIGNATURES")
    indent = _signature_indent(lines, start, end)
    for index in range(start + 1, end):
        line = lines[index]
        match = _STOCK_LINE.fullmatch(line, indent) if line.startswith(" " * indent) else None
        if match:
            replacement = _STOCK_SIGNATURES.get((match["key"], match["value"]))
            if replacement is not None:
                left, right = match.span("value")
                staged[index] = lines[index][:left] + replacement + lines[index][right:]
    return staged, "firma actualizada" if staged != lines else "firma sin cambios"


# Set only when the approved four-output asset has an immutable URL.
# Never fall back to the old eMuwarez-branded image on another tracker.
APPROVED_BANNER_URL: str | None = FIRMA_ACTUAL
# Verified restrictions by Uploadrr code. No blanket permission follows from the platform.
PROHIBITED_SIGNATURE_MODES: dict[str, frozenset[str]] = {}


def _signature_settings(lines: list[str]) -> dict | None:
    # Use Uploadrr's YAML semantics without reserializing the per-job file.
    from yaml import YAMLError, safe_load

    try:
        config = safe_load(staged_config_text(lines))
    except YAMLError:
        # Parser errors can include the original config line, including credentials.
        raise ValueError(t("El config.yaml de Uploadrr no es válido")) from None
    if not isinstance(config, dict) or "SIGNATURES" not in config:
        return None
    signatures = config["SIGNATURES"]
    if signatures is None:
        return {}
    if not isinstance(signatures, dict):
        raise ValueError(t("El config.yaml de Uploadrr no es válido"))
    return signatures


def stage_job_signature(lines: list[str], tracker: str, *, personal: bool = False) -> list[str]:
    """Resolve one destination from persistent YAML, leaving custom signature fields intact."""
    staged, _ = stage_firma_actual(lines)
    # A copied job config must never carry its previous decision into another job.
    block_start, block_end = find_top_block(staged, "SIGNATURES")
    indent = _signature_indent(staged, block_start, block_end)
    # Normalize keys only in the per-job copy, so line edits find the original settings.
    quoted_key = re.compile(rf"""^ {{{indent}}}(['"])(use_global_sigs|_job_signature)\1(?=[ \t]*:)""")
    for index in range(block_start + 1, block_end):
        staged[index] = quoted_key.sub(" " * indent + r"\2", staged[index])
    start, end = find_child_block(staged, "SIGNATURES", "_job_signature", indent)
    if start >= 0:
        del staged[start:end]
    parsed = _signature_settings(staged)
    signatures = parsed or {}
    if signatures.get("_job_signature") is not None:
        # A stale decision in a layout the line editor cannot edit must not influence the new job.
        raise ValueError(t("El config.yaml de Uploadrr no es válido"))
    global_mode = signatures.get("use_global_sigs", "default")
    if global_mode is None:
        return staged
    mode_key = f"mode_{tracker}"
    mode = signatures.get(mode_key)
    if mode is None and mode_key in signatures:
        mode = "none"  # An explicitly empty mode was always off; only a missing key keeps the default.
    blocked = PROHIBITED_SIGNATURE_MODES.get(tracker, ())
    if tracker == "EMU" and mode is None and not personal and not blocked:
        return staged
    if parsed == {} and block_start < 0 and tracker != "EMU":
        # No signature needs staging on a default-off destination. In particular,
        # leave empty flow mappings and aliases intact rather than editing a shared anchor.
        return staged
    if parsed is not None and block_start < 0:
        raise ValueError(t("El bloque SIGNATURES de config.yaml debe estar en varias líneas "
                           "para aplicar la firma por destino"))

    # Older Uploadrr versions must not fall back to the global signature.
    if tracker != "EMU":
        set_block_key(staged, "SIGNATURES", "use_global_sigs", "null", indent)
    if not tracker:
        return staged

    if tracker == "EMU" and mode is None:
        mode = "banner"
    if mode not in ("text", "banner") or mode in blocked:
        if tracker != "EMU":
            return staged
        mode = "none"

    text = "Uploaded with eMuwarr" if mode != "none" and "text" not in blocked else ""
    value = ""
    if mode == "text" or personal:
        value = text
    elif mode == "banner" and APPROVED_BANNER_URL:
        value = f"[center][img=400]{APPROVED_BANNER_URL}[/img][/center]"
    # Uploadrr chooses the effective custom signature after resolving anon and personal release.
    selection = "true" if global_mode is True else "false" if global_mode is False else "default"
    job = {"tracker": tracker, "value": value, "fallback": text, "stock": FIRMA_ACTUAL,
           "legacy_stock": list(FIRMAS_ANTERIORES), "selection": selection}
    set_child_inline_mapping(staged, "SIGNATURES", "_job_signature", job, indent)
    return staged


def stage_anon_off(lines: list[str]) -> tuple[list[str], str]:
    """Stage TRACKERS.EMU.anon y DEFAULT.always_anon a false: Uploadrr los une con `-a` en un OR,
    así que solo el flag de la subida decide si es anónima."""
    staged = list(lines)
    set_emu_config(staged, anon=False)
    return staged, set_block_key(staged, "DEFAULT", "always_anon", "false")


def stage_image_hosts(
    lines: list[str], *, img_hosts: Optional[list[str]] = None, api_keys: Optional[dict[str, str]] = None,
) -> tuple[list[str], str]:
    """Stage SCREENS.img_hosts (the ordered fallback preference — same order
    Settings → Proveedores de imágenes already computes via
    image_hosts.fallback_order()) and SCREENS.API_KEYS (only the hosts that
    section actually supports, see SCREENS_API_KEY_HOSTS) in memory.

    Without this, Uploadrr only ever used whatever img_hosts order/keys
    already happened to be in its own config.yaml (its own default, imgbox
    first) — the app's own configured preference was never transmitted to
    the real upload subprocess, only used for the pre-flight reachability
    check. Returns (new_lines, change_message)."""
    staged = list(lines)
    messages = []
    if img_hosts:
        order_literal = "[" + ", ".join(img_hosts) + "]"
        messages.append(set_block_key(staged, "SCREENS", "img_hosts", order_literal))
    if api_keys:
        messages.append(set_child_inline_mapping(staged, "SCREENS", "API_KEYS", api_keys))
    return staged, "; ".join(messages) if messages else "SCREENS sin cambios"


def _es_carpeta(ruta: str) -> bool:
    """Como os.path.isdir, pero cualquier error al mirarla (sin permisos en
    una carpeta de la ruta, p. ej.) cuenta como que no está: Path.is_dir()
    deja pasar PermissionError, y eso tumbaría el staging entero."""
    try:
        return stat.S_ISDIR(os.stat(ruta).st_mode)
    except (OSError, ValueError):
        return False


def stage_qbittorrent_config(
    lines: list[str], *, url: str = "", username: str = "", password: str = "", tag: str | None = None,
    base_dir: str | None = None, qui_proxy_url: str | None = None,
) -> tuple[list[str], str]:
    """Stage TORRENT_CLIENTS.qbit (host/port/user/pass, merged into whatever
    that entry already had — torrent_storage_dir/content_layout/enable_search
    etc. are left untouched) and force DEFAULT.default_torrent_client to
    point at it.

    Without this, Uploadrr falls back to whatever default_torrent_client
    happens to ship in its own config.yaml — confirmed against the fork's
    bundled example config, that default is "watch" (a watch-folder client),
    NOT "qbit" — so a job could finish "successfully" while never touching
    qBittorrent's API at all, with no visible error (the skip is a debug-only
    log line in the fork, invisible in captured stdout). Settings' own
    qbit.url/username/password were, until now, only used for the
    pre-flight "¿conecta?" ping — never transmitted to the real subprocess."""
    staged = list(lines)
    existing = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    # La app guarda UNA url con el puerto dentro; Uploadrr quiere host y
    # puerto en dos claves (src/clients.py: host=qbit_url, port=qbit_port), así
    # que se separan aquí con la inversa de build_base_url.
    merged = {**existing, "torrent_client": "qbit"}
    if url:
        host, port = split_base_url(url)
        merged.update({"qbit_url": host, "qbit_port": port, "qbit_user": username, "qbit_pass": password})
    # Con el proxy de qui Uploadrr habla con qBittorrent por él y no usa lo de arriba.
    if (qui_proxy_url or "").strip():
        merged["qui_proxy_url"] = qui_proxy_url.strip()
    else:
        merged.pop("qui_proxy_url", None)
    # La etiqueta que qBittorrent le pone al torrent, para reconocer tus
    # subidas entre lo demás. Vacía significa "no etiquetes", así que se borra
    # la que hubiera: si no, quitarla en Ajustes no la quitaría de verdad.
    if (tag or "").strip():
        merged["qbit_tag"] = tag.strip()
    else:
        merged.pop("qbit_tag", None)
    # torrent_storage_dir es donde el fork busca un .torrent ya hecho para no
    # volver a calcular el hash. El config de ejemplo trae una ruta de macOS
    # (/Users/example/...) y cada subida acababa con "Invalid
    # torrent_storage_dir path" en rojo. Si la carpeta no existe aquí no hay
    # nada que reutilizar, y buscar en qBittorrent tampoco sirve: el hash que
    # encuentre se busca como fichero en esa misma carpeta. Una ruta relativa
    # el fork la resuelve contra su propia carpeta (base_dir), no contra la
    # nuestra.
    almacen = str(merged.get("torrent_storage_dir") or "").strip()
    if not almacen or not _es_carpeta(os.path.join(base_dir or ".", almacen)):
        merged.pop("torrent_storage_dir", None)
        merged["enable_search"] = False
    msg1 = set_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY, merged)
    msg2 = set_block_key(staged, "DEFAULT", "default_torrent_client", yaml_scalar(QBIT_CLIENT_KEY))
    return staged, f"{msg1}; {msg2}"


def qbit_remaps_path(config_path: Path, folder: str) -> bool:
    """Whether the user's config.yaml has Uploadrr give qBittorrent another path for `folder` (`local_path` →
    `remote_path`, kept by `stage_qbittorrent_config`). Same defaults and matching as src/clients.py: of several, only
    the first that matches counts (`remote_path_map`), and it changes nothing if both are the same (`_adjust_path`)."""
    client = get_child_inline_mapping(read_config_lines(config_path), "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    local, remote = client.get("local_path", "/LocalPath"), client.get("remote_path", "/RemotePath")
    pairs = zip(local, remote) if isinstance(local, list) else [(local, remote)]
    for here, there in pairs:
        here, there = Path(str(here or "")).as_posix(), Path(str(there or "")).as_posix()
        if here.lower() in folder.lower():
            return here != there and here in folder
    return False


def stage_emu_config(
    lines: list[str], *, api_key: Optional[str] = None, anon: Optional[bool] = None
) -> tuple[list[str], str]:
    """Stage TRACKERS.EMU.api_key / anon in memory. Returns (new_lines, change_message)."""
    staged = list(lines)
    message = set_emu_config(staged, api_key=api_key, anon=anon)
    return staged, message


def stage_tracker_config(lines: list[str], tracker: str, *, api_key: str) -> tuple[list[str], str]:
    """TRACKERS.<tracker> de otro tracker (NOBS, MNV) con su clave y `anon: false`: como en EMU, solo el flag `-a` de la
    subida la hace anónima."""
    staged = list(lines)
    message = set_tracker_config(staged, tracker, api_key=api_key, anon=False)
    return staged, message


__all__ = [
    "default_uploadrr_config_path",
    "read_config_lines",
    "automatic_screenshots",
    "staged_config_text",
    "stage_tmdb_key",
    "stage_emu_config",
    "stage_tracker_config",
    "stage_add_logo",
    "stage_anon_off",
    "stage_firma_actual",
    "stage_job_signature",
    "stage_keep_quiet_off",
    "stage_oxipng_on",
    "stage_per_episode_screens",
    "stage_thumbnail_width",
    "stage_image_hosts",
    "stage_qbittorrent_config",
    "QBIT_CLIENT_KEY",
    "SCREENS_API_KEY_HOSTS",
]
