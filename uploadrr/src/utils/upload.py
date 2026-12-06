from typing import Dict, List, Optional, Tuple

from src.clients import Clients
from src.progress import ProgressManager
from src.utils import eventos
from src.utils.console import console, log, redactor

from .meta import get_missing
from .ui import build_db_info

import inspect

async def upload_to_trackers(
    meta: Dict,
    trackers: List[str],
    tracker_registry: Dict,
    successful_uploads: int,
    skipped_files: int,
    skipped_details: List[Tuple],
    path: str,
    pm: ProgressManager,
    client: Clients,
    config: Dict,
) -> Tuple[bool, int]:
    """Upload to trackers using finalized meta."""
    debug = meta.get("debug", False)
    log.debug("inside upload_to_trackers")
    success = False
    for tracker in trackers:
        tracker_instance = tracker_registry[tracker]["class"](config=config)
        log.debug("about to upload_to_tracker")
        tracker_success, skipped_files = await upload_to_tracker(
            tracker_instance, tracker, meta, config, client, skipped_files, skipped_details, path, debug
        )
        if tracker_success:
            success = True

    return success, skipped_files


async def upload_to_tracker(
    tracker_instance,
    tracker_name: str,
    meta: Dict,
    config: Dict,
    client: Clients,
    skipped_files: int,
    skipped_details: List[Tuple],
    path: str,
    debug: bool,
) -> Tuple[bool, int]:
    """Generic tracker upload method after pre-checks."""
    console.print(f"Uploading to {tracker_name} {'[dim red](DEBUG)' if debug else ''}")

    eventos.fase("subida", "empieza")
    result = await tracker_instance.upload(meta)
    eventos.fase("subida", "hecha" if result is True else "fallida")
    if result is True:
        if client:
            # El torrent ya está en el tracker: si falla el cliente no es una
            # subida fallida, y reintentarla la duplicaría.
            await anadir_al_cliente(client, meta, tracker_name)
        return True, skipped_files
    else:
        if client and result == "DEBUG":
            await client.add_to_client(meta, tracker_name)
        skipped_files += 1
        skipped_details.append((path, f"{tracker_name} {result if isinstance(result, str) else 'Rejected Upload'}"))
        return False, skipped_files


async def anadir_al_cliente(client: Clients, meta: Dict, tracker_name: str) -> bool:
    """add_to_client sin dejar escapar errores: True solo si el torrent quedó añadido."""
    eventos.fase("cliente", "empieza")
    try:
        anadido = await client.add_to_client(meta, tracker_name)
        info = getattr(client, "cliente_info", None) or {}
        motivo = None if anadido else info.get("motivo") or "no_confirmado"
        eventos.fase("cliente", "hecha" if anadido else "fallida")
        eventos.cliente(bool(anadido), info.get("cliente", "ninguno"), ruta=info.get("ruta"), motivo=motivo,
                        ya_estaba=bool(info.get("ya_estaba")))
        return anadido
    except Exception as e:
        eventos.fase("cliente", "fallida")
        eventos.cliente(False, (getattr(client, "cliente_info", None) or {}).get("cliente", "ninguno"), motivo="error")
        # Línea fija, en una sola línea: eMuwarr la lee para no dar el cliente por bueno.
        # Va por print, así que hay que taparla a mano: el error de conexión lleva la clave de qui.
        motivo = redactor.redact(" ".join(str(e).split()))
        print(f"Torrent client add failed: {motivo or type(e).__name__}", flush=True)
        return False


async def get_confirmation(meta: Dict, trackers: Optional[List[str]], tracker_registry: Optional[Dict], config: Dict) -> bool:
    """Confirm upload details with the user."""
    console.print(f"Prep material saved to Uploadrr/tmp/{meta['uuid']}")

    db_info = build_db_info(meta)
    from rich.panel import Panel

    console.print(Panel("\n".join(db_info), title="Database Info", border_style="bold yellow"))

    tag = f" / {meta['tag'][1:]}" if meta.get("tag", "") else ""
    res = meta["source"] if meta.get("is_disc") == "DVD" else meta["resolution"]
    from rich.text import Text

    console.print(Text(f" {res} / {meta['type']}{tag}", style="bold"))
    if meta.get("personalrelease", False):
        console.print("[bright_magenta]Personal Release!")

    display_names = []
    if trackers and tracker_registry:
        for tracker in trackers:
            tracker_class = tracker_registry.get(tracker, {}).get("class")
            if not tracker_class:
                continue
            tracker_obj = tracker_class(config=config)
            if hasattr(tracker_obj, "edit_name"):
                result = tracker_obj.edit_name(meta)
                if inspect.isawaitable(result):
                    name = await result
                else:
                    name = result
                if name:
                    display_names.append(f"[bold green1]{tracker}[/bold green1]: {name}")
                else:
                    display_names.append(f"[bold green1]{tracker}[/bold green1]: {meta['name']}")
            else:
                display_names.append(f"[bold green1]{tracker}[/bold green1]: {meta['name']}")

    if display_names:
        if len(display_names) == 1:
            console.print(f"{display_names[0]}", force=True)
        else:
            console.print("[bold]NAME[/bold]:", force=True)
            for name in display_names:
                console.print(f" • {name}", force=True)
    else:
        console.print(f"[bold]Name[/bold]: {meta['name']}", force=True)

    if not meta.get("unattended", False):
        if not meta.get("is_sports"):
            get_missing(meta)
        bell = "\a" if config.get("DEFAULT", {}).get("sfx_on_prompt", True) else ""
        debug = "([bright_red]DEBUG[/bright_red])" if meta["debug"] else ""
        console.print(f"[bold yellow]Is this correct? {debug}{bell}", force=True)
        from rich.prompt import Confirm

        return Confirm.ask(" Correct?", console=console)
    return True
