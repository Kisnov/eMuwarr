import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.trackers import unit3d_tabla
from src.utils.console import log


def load_json(filepath: Path) -> Dict:
    """Reusable JSON loader with error handling. Efficient: Called in properties."""
    try:
        with filepath.open("r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise FileNotFoundError(f"Could not find JSON file: {filepath}")
    except json.JSONDecodeError:
        raise ValueError(f"Invalid JSON format in file: {filepath}")


def load_trackers(tracker_names: List[str], config: Dict, for_upload: bool = True) -> Dict:
    """The class of each tracker asked for, built from its tracker file (`data/trackers/<TRACKER>.json`,
    src/trackers/unit3d_tabla.py). One without a file, or with a mistake in it, is not loaded. Nor, to upload to it
    (`for_upload`), is one whose file says its ids were never checked against the tracker's upload form
    (`site.ids_checked` false): a file is enough to have a tracker here, so the file also says when nothing may be
    uploaded there yet, as it does in the app. Taking a .torrent that is already there (`--solo-cliente`, a
    `--base-desde` source) sends none of those ids, so it is loaded for that. A closed tracker (`site.status`) is loaded
    for nothing: its address may belong to someone else now."""
    tracker_registry = {}
    for tracker in set(t.strip().upper() for t in tracker_names if t.strip()):
        if not unit3d_tabla.definition_path(tracker).is_file():
            log.error(f"[bold]Tracker not found: {tracker}[/bold]")
            continue
        try:
            tracker_class = unit3d_tabla.class_for(tracker)
            if tracker_class.definition["site"]["status"] == "closed":
                log.error(f"[bold]{tracker}: the tracker has closed; nothing is requested from it or uploaded to it[/bold]")
                continue
            if for_upload and not tracker_class.definition["site"]["ids_checked"]:
                log.error(f"[bold]{tracker}: sus ids aún no están comprobados con el formulario de subida del tracker "
                          f"(site.ids_checked en {unit3d_tabla.definition_path(tracker).name}); no se sube nada "
                          "allí[/bold]")
                continue
            instance = tracker_class(config=config)
            tracker_registry[instance.tracker] = {"class": tracker_class, "type": getattr(instance, "type", "other")}
        except Exception as e:
            log.error(f"Failed to load {tracker}: {e}")
    return tracker_registry


# === DISTRIBUTION MAPPER ===

_distributors: Dict[str, int] = None


def _load_distributors() -> dict:
    """Load distributors with UNIt3D ID mappings from JSON and caches them."""
    global _distributors
    if _distributors is None:
        json_path = Path(__file__).parent.parent / "data" / "distributors.json"
        try:
            with json_path.open("r", encoding="utf-8") as f:
                _distributors = json.load(f)
        except FileNotFoundError:
            log.error(f"[bold red]Distributors file not found:[/bold red] {json_path}")
            _distributors = {}
        except json.JSONDecodeError as e:
            log.error(f"[bold red]Invalid JSON in distributors.json:[/bold red] {e}")
            _distributors = {}
    return _distributors


def get_distributor(distributor: Optional[str]) -> Tuple[str, int]:
    """Validates distributor name, returning its name and ID."""
    if not distributor or distributor.strip() in ["", "None", "none"]:
        return ("", 0)
    distributor_upper = distributor.strip().upper()
    distributors = _load_distributors()
    distributor_id = distributors.get(distributor_upper, 0)
    return (distributor_upper, distributor_id)


# === REGION MAPPER ===

_regions: Dict[str, int] = None


def _load_regions() -> dict:
    """Load regions with UNIt3D ID mappings from JSON and caches them."""
    global _regions
    if _regions is None:
        json_path = Path(__file__).parent.parent / "data" / "regions.json"
        try:
            with json_path.open("r", encoding="utf-8") as f:
                _regions = json.load(f)
        except FileNotFoundError:
            log.error(f"[bold red]Distributors file not found:[/bold red] {json_path}")
            _regions = {}
        except json.JSONDecodeError as e:
            log.error(f"[bold red]Invalid JSON in distributors.json:[/bold red] {e}")
            _regions = {}
    return _regions


def get_region(region: Optional[str]) -> Tuple[str, int]:
    """Validates region name, returning its name and ID."""
    if not region or region.strip() in ["", "None", "none"]:
        return ("", 0)
    region_upper = region.strip().upper()
    regions = _load_regions()
    region_id = regions.get(region_upper, 0)
    return (region_upper, region_id)
