#!/usr/bin/env python
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

import src.utils.imports  # noqa: F401
from src.args import apply_special_logic, build_parser, enforce_global_only, group_args_by_path, normalize_args, supplied_args
from src.cleanrr import CleanupHandler
from src.clients import Clients
from src.exceptions import BDInfoExtractionError, StaleTorrentError
from src.prep import Prep
from src.progress import ProgressManager
from src.screenshots.manager import ScreenshotManager
from src.utils.checks import pre_upload_checks
from src.utils.config import check_python_version, load_yaml_config
from src.utils import eventos
from src.utils.cerrojo_tmp import CerrojoTmp
from src.utils.console import console, log, redactor, set_log_level
from src.trackers import unit3d_tabla
from src.utils.loads import load_trackers
from src.utils.meta import (edit_meta, limpiar_tmp_item, load_existing_meta, marcar_paso_hecho, nombre_reservado,
                             queda_estado_viejo, save_meta, tmp_de_otro_fichero)
from src.utils.queue import apply_delay, expand_auto_queue, normalize_trackers
from src.utils.torrentman import (TorrentMaker, _base_torrent_valido, fichero_distinto, handle_torrent_creation,
                                  pieza_distinta)
from src.utils.ui import print_banner, print_summary
from src.utils.upload import anadir_al_cliente, get_confirmation, upload_to_trackers

# Globals
# Código de resultado según el motivo con que pre_upload_checks saltó el ítem.
CODIGOS_CHECKS = (
    ("Potential duplicate", "duplicado"),
    ("Dupe search failed", "busqueda_caida"),
    ("Banned group", "grupo_prohibido"),
    ("Banned content", "contenido_prohibido"),
    ("No such tracker", "tracker_invalido"),
    ("Unknown type", "tipo_desconocido"),
)
python_cmd = sys.executable
base_dir = Path(__file__).resolve().parent
data_dir = base_dir / "data"
config_path = data_dir / "config.yaml"
legacy_config = data_dir / "config.py"
old_config_path = data_dir / "backup" / "old_config.py"


class Uploadrr:
    def __init__(self, config: Dict):
        self.config = config
        self.handler = CleanupHandler(name="Uploadrr")
        self.client = Clients(config=self.config)

    async def do_the_thing(self, base_dir: Path) -> None:
        print_banner()
        base_meta: Dict[str, Any] = {"base_dir": str(base_dir)}
        raw_argv = sys.argv[1:]

        # =====================================================================
        # 1. EARLY EXPANSION: --auto-queue → inject paths
        # =====================================================================
        expanded_argv = expand_auto_queue(raw_argv)

        # =====================================================================
        # 2. GROUP CLI: per-item blocks + global trailing args
        # =====================================================================
        items, global_argv = group_args_by_path(expanded_argv)

        if not items:
            console.print("[red]❌ No valid paths to process.[/red]")
            eventos.resultado(False, "sin_rutas")
            sys.exit(1)

        # =====================================================================
        # 3. BUILD PARSER
        # =====================================================================
        parser = build_parser(self.config)

        # =====================================================================
        # 4. PARSE GLOBAL ARGS
        # =====================================================================
        try:
            global_ns = parser.parse_args(global_argv)
            enforce_global_only(global_ns, is_global=True, parser=parser)
        except SystemExit:
            # argparse calls sys.exit(2) on error — catch and re-raise cleanly
            console.print("[red]❌ Error parsing global arguments.[/red]")
            eventos.resultado(False, "args_invalidos")
            sys.exit(1)
        except Exception as e:
            console.print(f"[red]❌ Global arg parsing failed: {e}[/red]")
            eventos.resultado(False, "args_invalidos")
            sys.exit(1)

        global_meta = normalize_args(global_ns)
        global_meta.pop("eventos", None)  # la ruta ya está en el emisor y no va a meta.json
        global_meta.pop("config", None)  # ya se leyó en main(); un --resume no tiene por qué traer la misma
        # This run's, so not for meta.json. main() already took it from argv, before anything read a tracker file: if
        # the parser sees another folder (the flag cut short, or given twice), the run would not be reading the one asked.
        tracker_files = global_meta.pop("tracker_files", None)
        if tracker_files is not None and Path(tracker_files).resolve() != unit3d_tabla.DIRECTORY:
            console.print("[red]❌ --tracker-files: escribe la opción entera y una sola vez.[/red]")
            eventos.resultado(False, "args_invalidos")
            sys.exit(1)
        global_meta = apply_special_logic({**base_meta, **global_meta})

        # =====================================================================
        # 5. PARSE & MERGE PER-ITEM ARGS
        # =====================================================================
        queue: List[Dict[str, Any]] = []
        for i, (arg_block, path) in enumerate(items, 1):
            item_updates: Dict[str, Any] = {}
            if arg_block:
                try:
                    ns = parser.parse_args(arg_block)
                    enforce_global_only(ns, is_global=False, parser=parser)
                    item_updates = supplied_args(arg_block, parser)
                except Exception as e:
                    console.print(f"[red]❌ Item {i} ({path}): {e}[/red]")
                    eventos.resultado(False, "args_invalidos")
                    sys.exit(1)

            item_meta = {**global_meta, **item_updates}
            item_meta = apply_special_logic(item_meta)
            item_meta["path"] = path
            queue.append(item_meta)
            console.print(f"[green]✔ Item {i}: {Path(path).name}[/green]")

        # =====================================================================
        # 6. SET LOG LEVEL (from final global meta)
        # =====================================================================
        set_log_level(
            debug=global_meta.get("debug", False), ddebug=global_meta.get("deep_debug", False), quiet=global_meta.get("quiet", False)
        )

        # =====================================================================
        # 7. SHOW QUEUE (if requested)
        # =====================================================================
        if global_meta.get("show_queue") or global_meta.get("debug"):
            console.print("\n[bold green]Queuing these files:[/bold green]")
            paths = [Path(item["path"]).name for item in queue]
            from rich.markdown import Markdown
            from rich.style import Style

            console.print(Markdown("\n- " + "\n- ".join(paths), style=Style(color="cyan")))
            console.print(f"\nUnique uploads queued: [bold cyan]{len(paths)}[/bold cyan]\n")

        # =====================================================================
        # 8. VALIDATE TRACKERS
        # =====================================================================
        trackers = normalize_trackers(global_meta)
        # An item with --solo-cliente (the flag can be its own) uploads nothing: it only takes the .torrent that is
        # already there, also from a tracker nothing may be uploaded to yet. So two lists, each loaded only if an item
        # needs it, and the run needs a tracker in the one its uploads use (in the other when every item is a resend).
        resends = [item.get("solo_cliente") is not None for item in queue]
        tracker_registry = load_trackers(trackers, self.config) if not all(resends) else {}
        resend_registry = load_trackers(trackers, self.config, for_upload=False) if any(resends) else {}
        if not any(t in (resend_registry if all(resends) else tracker_registry) for t in trackers):
            console.print(f"[bold red]❌ No valid trackers: {', '.join(trackers)}[/bold red]")
            eventos.resultado(False, "sin_trackers")
            sys.exit(1)

        # =====================================================================
        # 9. RUN QUEUE
        # =====================================================================
        try:
            await self._process_queue(queue, global_meta, trackers, tracker_registry, base_dir, resend_registry)
        except KeyboardInterrupt:
            console.print("\n[yellow]⚠️ Upload interrupted by user.[/yellow]")
            eventos.resultado(False, "interrumpido")
            sys.exit(1)

    async def _process_queue(
        self,
        queue: List[Dict[str, Any]],
        global_meta: Dict[str, Any],
        trackers: List[str],
        tracker_registry: Dict[str, Any],
        base_dir: Path,
        resend_registry: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Process the upload queue — one item at a time. `resend_registry`: the trackers of `-tk` a --solo-cliente
        item can take its .torrent from (the same ones when it isn't given)."""

        log.info("[yellow]Starting queue processing[/yellow]")
        total = len(queue)
        progress = ProgressManager(console, quiet=global_meta.get("quiet", False), unattended=global_meta.get("unattended", False))
        progress.start(total)

        screenshot_manager = ScreenshotManager(config=self.config, base_dir=base_dir)

        successful = skipped = 0
        skipped_details = []
        skipped_tmdb = []
        cerrojo = CerrojoTmp()

        try:
            for idx, item_meta in enumerate(queue, 1):
                path = item_meta["path"]
                item_name = Path(path).name
                progress.update(f"Processing {item_name} ({idx}/{total})")
                eventos.inicio(item_name, "solo_cliente" if item_meta.get("solo_cliente") is not None else "subida", item_meta.get("resume"))
                if nombre_reservado(path):
                    log.warning(f"[yellow]Se salta {item_name}: ese nombre lo usa Uploadrr en tmp/[/yellow]")
                    progress.update(f"Processing {item_name}: Skipped (reserved name)")
                    skipped += 1
                    skipped_details.append((path, "Reserved name in tmp/"))
                    eventos.resultado(False, "tmp_sucio")
                    del item_meta  # nothing of it is saved under tmp/
                    continue
                # Another upload of a different file with the same name uses the same tmp/<uuid>: wait for it.
                await cerrojo.tomar(base_dir, path, lambda: log.warning(
                    f"[yellow]{item_name}: otra subida usa tmp/ con el mismo nombre; esperando a que termine[/yellow]"))

                # Sin --resume cada ítem parte de cero: lo que dejó una ejecución anterior en tmp/<uuid> (BASE.torrent,
                # capturas, meta.json) puede no corresponder ya a los ficheros. Con --resume también, si ese estado
                # es de otro fichero con el mismo nombre.
                desde_cero = not item_meta.get("resume")
                if not desde_cero and tmp_de_otro_fichero(base_dir, path):
                    log.warning(f"[yellow]{item_name}: tmp/ guarda el estado de otro fichero con el mismo nombre; se empieza de cero[/yellow]")
                    desde_cero = True
                if desde_cero:
                    if not limpiar_tmp_item(base_dir, path) and queda_estado_viejo(base_dir, path):
                        # Si queda algo, las capturas viejas se contarían como de esta ejecución: mejor saltarlo.
                        log.warning(f"[yellow]Skipping {item_name}: its old temporary state could not be removed[/yellow]")
                        progress.update(f"Processing {item_name}: Skipped (temporary state could not be removed)")
                        skipped += 1
                        skipped_details.append((path, "Temporary state could not be removed"))
                        eventos.resultado(False, "tmp_sucio")
                        del item_meta  # el finally de abajo no guarda el meta a través de un enlace rechazado
                        continue
                item_meta = await load_existing_meta(base_dir, path, item_meta)
                if desde_cero:
                    item_meta["pasos_hechos"] = []  # por si el borrado falló y se cargó un meta.json viejo
                await apply_delay(item_meta, self.config)

                prep = Prep(config=self.config, base_dir=base_dir)
                eventos.fase("analisis", "empieza")
                try:
                    item_meta = await prep.gather_prep(meta=item_meta, mode="cli")
                except (BDInfoExtractionError, requests.RequestException) as e:  # RequestException: -pb that fails
                    log.warning(f"[yellow]Skipping due to prep error: {e}[/yellow]")
                    progress.update(f"Processing {item_name}: Skipped (Prep error)")
                    skipped += 1
                    skipped_details.append((path, "Prep error"))
                    eventos.fase("analisis", "fallida")
                    eventos.resultado(False, "error_prep")
                    continue

                await save_meta(item_meta, base_dir, item_meta["uuid"])

                if item_meta.get("tmdb_not_found"):
                    progress.update(f"Processing {item_name}: Skipped (TMDB not found)")
                    skipped += 1
                    skipped_details.append((path, "TMDB not found"))
                    skipped_tmdb.append(path)
                    eventos.fase("analisis", "fallida")
                    eventos.resultado(False, "tmdb")
                    continue
                eventos.fase("analisis", "hecha")

                if item_meta.get("solo_cliente") is not None:
                    # Ya está en el tracker: sin capturas, duplicados, torrent ni subida, solo el cliente.
                    fallo = await self._solo_cliente(
                        item_meta, tracker_registry if resend_registry is None else resend_registry, trackers)
                    successful += int(fallo is None)
                    skipped += int(fallo is not None)
                    if fallo is not None:
                        skipped_details.append((path, fallo))  # el motivo sale en el resumen también con --quiet
                    progress.update(f"Processing {item_name}: {'Skipped' if fallo else 'Re-added to client'}")
                    eventos.resultado(fallo is None, "cliente_ok" if fallo is None else "cliente_fallido", fallo)
                    continue

                if item_meta.get("base_desde"):
                    # El mismo contenido ya está en otro tracker: su torrent da el BASE.torrent (mismas piezas, sin hashear).
                    fallo = await self._base_desde(item_meta)
                    if fallo is not None:
                        codigo_fallo, motivo = fallo
                        log.warning(f"[yellow]Skipping {item_name}: {motivo}[/yellow]")
                        progress.update(f"Processing {item_name}: Skipped (--base-desde)")
                        skipped += 1
                        skipped_details.append((path, motivo))
                        eventos.fase("torrent", "fallida")
                        eventos.resultado(False, codigo_fallo, motivo)
                        continue

                screens_handled = False
                # Con generate_b4_confirm las capturas se hacen antes de saber los trackers viables: sin restricción de hosts.
                tracker_whitelists: Dict[str, List[str]] = {}

                async def handle_screens():
                    nonlocal item_meta
                    # Si se vuelven a generar y fallan, la marca de una ejecución anterior no puede seguir diciendo «hecho».
                    if isinstance(item_meta.get("pasos_hechos"), list):
                        item_meta["pasos_hechos"] = [p for p in item_meta["pasos_hechos"] if p != "screenshots"]
                    eventos.fase("capturas", "empieza")
                    item_meta = await screenshot_manager.handle_screenshots(item_meta, tracker_whitelists)
                    await save_meta(item_meta, base_dir, item_meta["uuid"])
                    # handle_screenshots se traga los errores genéricos y devuelve el meta sin imágenes: solo es
                    # un paso hecho si no queda ninguna captura principal sin URL.
                    if not screenshot_manager.faltan_capturas(item_meta):
                        await marcar_paso_hecho(item_meta, "screenshots", base_dir)
                        eventos.fase("capturas", "hecha")
                    else:
                        eventos.fase("capturas", "fallida")

                needs_screenshots = int(item_meta.get("screens", 0)) or item_meta.get("user_images")

                if self.config.get("SCREENS", {}).get("generate_b4_confirm", False) and needs_screenshots:
                    # Generation was put after to avoid needless generation if no valid upload found
                    # Some users however wanted it done beforehand to inspect screens -this is for them-
                    await handle_screens()
                    screens_handled = True

                tracker_upload_ok = await pre_upload_checks(item_meta, trackers, tracker_registry, skipped_details, path, self.config)
                candidatos = item_meta.pop("candidatos_duplicado", None)  # solo para el evento: no va a meta.json
                if not any(tracker_upload_ok.values()):
                    progress.update(f"Processing {item_name}: Skipped (pre-upload checks failed)")
                    skipped += 1
                    skipped_details.append((path, "Pre-upload checks failed"))
                    motivo = next((m for p, m in reversed(skipped_details[:-1]) if p == path), "")
                    codigo = next((c for t, c in CODIGOS_CHECKS if motivo.startswith(t)), "checks_fallidos")
                    eventos.resultado(False, codigo, motivo, candidatos if codigo == "duplicado" else None)
                    continue

                viable_trackers = [t for t, ok in tracker_upload_ok.items() if ok]
                if not item_meta.get("unattended"):
                    with progress.pause_for_interaction():
                        confirm = await get_confirmation(item_meta, viable_trackers, tracker_registry, self.config)
                        if not confirm:
                            item_meta = await edit_meta(prep, item_meta, viable_trackers, tracker_registry, self.config)
                        if not item_meta:
                            progress.update(f"Processing {item_name}: Skipped (user cancelled)")
                            skipped += 1
                            skipped_details.append((path, "User cancelled"))
                            eventos.resultado(False, "cancelado")
                            continue
                else:
                    console.print(f"[yellow]Unattended mode: Skipping confirmation for {path}[/yellow]")

                tracker_whitelists = {
                    t: getattr(tracker_registry[t]["class"](config=self.config), "allowed_imghosts", [])
                    for t in viable_trackers
                    if t in tracker_registry
                }

                if needs_screenshots and not screens_handled:
                    await handle_screens()
                elif not needs_screenshots:
                    await marcar_paso_hecho(item_meta, "screenshots", base_dir)  # nada pendiente

                eventos.fase("torrent", "empieza")
                try:
                    item_meta = await handle_torrent_creation(self.config, item_meta)
                    eventos.fase("torrent", "hecha")
                except StaleTorrentError as e:
                    log.warning(f"[yellow]Skipping {item_name}: {e}[/yellow]")
                    progress.update(f"Processing {item_name}: Skipped (old torrent could not be removed)")
                    skipped += 1
                    skipped_details.append((path, "Old torrent could not be removed"))
                    eventos.fase("torrent", "fallida")
                    eventos.resultado(False, "torrent_viejo")
                    continue

                success, _ = await upload_to_trackers(
                    item_meta,
                    viable_trackers,
                    tracker_registry,
                    successful,
                    skipped,
                    skipped_details,
                    path,
                    progress,
                    self.client,
                    self.config,
                )
                successful += int(success)
                skipped += int(not success)
                motivo = next((m for p, m in reversed(skipped_details) if p == path), "")
                if success:
                    eventos.resultado(True, "subido")
                elif motivo.endswith(eventos.SIN_RESPUESTA):
                    eventos.resultado(False, "sin_respuesta")
                else:
                    eventos.resultado(False, "rechazado", motivo)

                progress.update(f"Processing {item_name}: {'Uploaded' if success else 'Failed'}")

        except KeyboardInterrupt:
            progress.update("Cancelling...")
            raise
        finally:
            if "item_meta" in locals() and item_meta.get("uuid"):  # not an item stopped before its prep
                await save_meta(item_meta, base_dir, item_meta.get("uuid"))
            cerrojo.soltar()  # only once its state is saved
            progress.stop()

        print_summary(total, successful, skipped, skipped_details, skipped_tmdb)
        # Con un duplicado, un rechazo o sin TMDb se salía con 0, y quien lanza
        # esto (eMuwarr) lo daba por subido.
        if successful < total:
            sys.exit(1)

    async def _solo_cliente(self, meta: Dict[str, Any], tracker_registry: Dict[str, Any],
                            asked: Optional[List[str]] = None) -> Optional[str]:
        """--solo-cliente: baja del tracker de `-tk` (EMU, NOBS, MNV… cualquier UNIT3D) el .torrent firmado de un torrent
        ya subido y lo añade al cliente. Devuelve None si se añadió, o el motivo por el que no. `asked`: the names
        `-tk` gave, loaded or not."""
        # Un solo tracker: el id del torrent es de ese tracker y de ningún otro. Counted on what `-tk` names, not on what
        # loaded: a second name without a file (in the checkout or in --tracker-files) is dropped from the registry, and
        # the one left would pass for the id's owner.
        tracker = None
        if len(tracker_registry) == 1 and len({t for t in (tracker_registry if asked is None else asked) if t}) == 1:
            (nombre, datos), = tracker_registry.items()
            tracker = datos["class"](config=self.config)
        if not hasattr(tracker, "descargar_subido"):
            console.print("[red]--solo-cliente necesita un solo tracker UNIT3D en -tk")
            eventos.cliente_fallo("sin_emu")  # el código de siempre: el contrato no cambia
            return "--solo-cliente necesita un solo tracker UNIT3D en -tk"
        torrent, motivo = await tracker.descargar_subido(meta, meta["solo_cliente"])
        if torrent is None:
            eventos.cliente_fallo(motivo)
            if motivo == "no_visible":
                return f"{nombre} no da el torrent (¿pendiente de moderación o retirado?)"
            return f"No se pudo bajar el .torrent de {nombre}"
        # La subida son hardlinks a la biblioteca: con otros ficheros, qBittorrent descargaría encima de los originales.
        distinto = fichero_distinto(torrent, Path(meta["path"]), meta)
        if distinto:
            console.print(f"[red]--solo-cliente: el torrent no coincide con la subida en {distinto}")
            torrent.unlink(missing_ok=True)
            eventos.cliente_fallo("no_coincide")
            return f"El torrent no coincide con la subida en {distinto}"
        if not await anadir_al_cliente(self.client, meta, nombre):
            console.print("[red]--solo-cliente: el torrent no se ha añadido al cliente")
            return "El torrent no se ha añadido al cliente"
        return None

    async def _base_desde(self, meta: Dict[str, Any]) -> Optional[Tuple[str, str]]:
        """--base-desde FUENTE (una o varias, en orden): la primera que dé un .torrent del mismo contenido escribe con él
        BASE.torrent (mismo `name`, `files`, `pieces` y `piece length`: los dos torrents se siembran con el mismo fichero),
        y marca el paso `torrent`, que así no se vuelve a hashear. QBIT:<hash> lo saca de qBittorrent, sin ningún tracker;
        TRACKER:ID lo baja de ese tracker. Devuelve None si quedó hecho, o (código del resultado, motivos de cada fuente):
        `base_no_coincide` si alguna dio un torrent de otro fichero (la subida ya no es lo que se subió), si no
        `base_sin_torrent`."""
        fuentes = meta["base_desde"]
        fuentes = [fuentes] if isinstance(fuentes, str) else list(fuentes)
        fallos: List[Tuple[str, str]] = []
        for fuente in fuentes:
            fallo = await self._base_from_source(meta, fuente)
            if fallo is None:
                return None
            fallos.append(fallo)
            if len(fuentes) > 1:
                console.print(f"[yellow]--base-desde {fuente}: {fallo[1]}")
        codigo = "base_no_coincide" if any(c == "base_no_coincide" for c, _m in fallos) else "base_sin_torrent"
        return codigo, "; ".join(m for _c, m in fallos)

    async def _base_from_source(self, meta: Dict[str, Any], fuente: str) -> Optional[Tuple[str, str]]:
        """Una fuente de --base-desde: None si escribió BASE.torrent, o (código, motivo)."""
        tracker_id, _, torrent_id = fuente.partition(":")
        if tracker_id == "QBIT":
            de = f"el torrent {torrent_id[:8]}… de qBittorrent"
            torrent = Path(meta["base_dir"]) / "tmp" / meta["uuid"] / f"[QBIT]{torrent_id}.torrent"
            motivo = await self.client.export_from_qbit(meta, torrent_id, torrent)
            if motivo:
                torrent.unlink(missing_ok=True)
                return "base_sin_torrent", f"No se pudo sacar {de}: {motivo}"
        else:
            de = f"el torrent {torrent_id} de {tracker_id}"
            registro = load_trackers([tracker_id], self.config, for_upload=False)
            datos = registro.get(tracker_id)
            origen = datos["class"](config=self.config) if datos else None
            if not hasattr(origen, "descargar_subido"):
                return "base_sin_torrent", f"--base-desde: {tracker_id} no es un tracker UNIT3D"
            # Without its key the source can't be asked: skip it and try the next one instead of aborting the job.
            if not (self.config.get("TRACKERS", {}).get(tracker_id) or {}).get("api_key"):
                return "base_sin_torrent", f"--base-desde: {tracker_id} no tiene api_key en la configuración"
            torrent, motivo = await origen.descargar_subido(meta, int(torrent_id))
            if torrent is None:
                if motivo == "no_visible":
                    return "base_sin_torrent", f"{tracker_id} no da el torrent {torrent_id} (¿pendiente de moderación o retirado?)"
                return "base_sin_torrent", f"No se pudo bajar el .torrent {torrent_id} de {tracker_id}"
        try:
            # Con otros ficheros, el torrent nuevo no se podría sembrar desde la subida (y qBittorrent descargaría encima).
            # Same files and sizes is not yet the same pieces: three of them are checked against the file.
            distinto = (fichero_distinto(torrent, Path(meta["path"]), meta)
                        or pieza_distinta(torrent, Path(meta["path"])))
            if distinto:
                console.print(f"[red]--base-desde: {de} no coincide con la subida en {distinto}")
                return "base_no_coincide", f"{de[0].upper()}{de[1:]} no coincide con la subida en {distinto}"
            base = Path(meta["base_dir"]) / "tmp" / meta["uuid"] / "BASE.torrent"
            try:
                await TorrentMaker(self.config).from_existing(torrent, Path(meta["base_dir"]), meta["uuid"])
            except Exception as e:
                return "base_sin_torrent", f"No se pudo escribir BASE.torrent con {de}: {type(e).__name__}"
            if not _base_torrent_valido(base):
                return "base_sin_torrent", f"No se pudo escribir BASE.torrent con {de}"
        finally:
            torrent.unlink(missing_ok=True)  # el de origen no se añade a ningún cliente desde aquí
        await marcar_paso_hecho(meta, "torrent", Path(meta["base_dir"]))
        console.print(f"[green]BASE.torrent hecho con {de}: mismas piezas, sin hashear")
        return None

    async def shutdown(self) -> None:
        """Clean up resources on shutdown."""
        await self.handler.shutdown()


async def main() -> None:
    start_time = time.perf_counter()
    eventos.configurar(eventos.ruta_de_argv(sys.argv[1:]))
    check_python_version()
    # --tracker-files: the copy eMuwarr made, for this run, of the tracker files it read when it started. Set before
    # anything builds a tracker's class, and no tracker is then read from this checkout's data/trackers.
    tracker_files = eventos.ruta_de_argv(sys.argv[1:], "--tracker-files")
    if tracker_files is not None:
        if not tracker_files.strip():  # an empty path would be the working directory: a folder nobody asked for
            console.print("[red]❌ --tracker-files: falta la carpeta.[/red]")
            eventos.resultado(False, "args_invalidos")
            sys.exit(1)
        unit3d_tabla.read_from(tracker_files)
    # --config: el config que preparó la app para esta subida; el parser lo necesita antes de leer argv.
    ruta_config = Path(eventos.ruta_de_argv(sys.argv[1:], "--config") or config_path)
    if not ruta_config.exists():
        eventos.resultado(False, "sin_config")
        if legacy_config.exists():
            log.error("Legacy Config detected, please create a new yaml config, thank you!")
            sys.exit(1)
        else:
            log.error(f"No Config detected at {ruta_config}: copy data/backup/example_config.yaml to data/config.yaml and fill in your keys.")
            sys.exit(1)
    config = load_yaml_config(ruta_config)
    redactor.load_from_config(config)
    redactor.add_rule(str(base_dir), "Uploadrr")
    # Con HOME=/ (contenedor sin usuario) cada / de la salida acababa en <HOME>.
    if str(Path.home()) != "/":
        redactor.add_rule(str(Path.home()), "HOME")
    if sys.platform == "win32":
        winbase = str(base_dir.as_posix())
        winhome = str(Path.home().as_posix())
        redactor.add_rule(winbase, "Uploadrr")
        redactor.add_rule(winhome, "HOME")
    uploadrr = Uploadrr(config)
    try:
        await uploadrr.do_the_thing(base_dir)
    except KeyboardInterrupt:
        console.print("[bold red]Interrupted by user. Cleaning up...[/bold red]")
        eventos.resultado(False, "interrumpido")
        raise
    except Exception as e:
        eventos.resultado(False, "excepcion", type(e).__name__)  # solo el tipo: el mensaje podría llevar una clave
        raise
    except SystemExit as e:
        if e.code not in (0, None):
            eventos.resultado(False, "salida_inesperada")  # una salida con error que no dio su resultado antes
        raise

    finally:
        end_time = time.perf_counter()
        console.print("[magenta]see you soon ^.<", justify="center")
        log.debug(f"Uploadrr v2 took {end_time - start_time:.4f} seconds too long.")


if __name__ == "__main__":
    cleanrr = CleanupHandler(name="Uploadrr")
    try:
        if sys.platform == "win32":
            import functools
            from asyncio.proactor_events import _ProactorBasePipeTransport

            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

            def silence_event_loop_closed(func):
                @functools.wraps(func)
                def wrapper(self, *args, **kwargs):
                    try:
                        return func(self, *args, **kwargs)
                    except RuntimeError as e:
                        if str(e) != "Event loop is closed":
                            raise

                return wrapper

            _ProactorBasePipeTransport.__del__ = silence_event_loop_closed(_ProactorBasePipeTransport.__del__)
        asyncio.run(main())
    except KeyboardInterrupt:
        console.print("[bold red]Interrupted by user. Cleaning up...[/bold red]")
        asyncio.run(cleanrr.shutdown())
        sys.exit(1)
