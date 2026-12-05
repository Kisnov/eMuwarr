from typing import Any, Dict, Tuple

from src.trackers.unit3d_tabla import Unit3dConTabla
from src.utils.console import console


class RF(Unit3dConTabla):
    """ReelFliX. Ids of data/trackers/RF.json, read from its upload form (docs/trackers-ids.md). Films only: the app
    never queues a series for it (Tracker.movies_only). Uploadrr's own name goes up, with no `-mt`."""

    tracker = "RF"
    source_flag = "ReelFliX"
    domain = "https://reelflix.cc"
    allowed_imghosts = []
    banned_groups = [""]  # No ban list (confirmed with the staff 2025-08-30); retags are banned

    async def banned_content(self, meta: Dict[str, Any]) -> Tuple[bool, bool]:
        """ReelFliX bans porn and erotica, as its old class did (series never get here: Tracker.movies_only)."""
        adult = meta.get("adult", False)
        keywords = [k.strip() for k in str(meta.get("keywords", "")).lower().split(",")]
        porn = ("XXX" in str(meta.get("uuid", ""))
                or any(k in keywords for k in ("porn", "hentai", "erotic", "animation", "sex")))
        if meta.get("xxx") or (porn and adult):
            console.print("[bold red]ReelFlix strictly prohibits Porn/Hentai.")
            return True, True
        if adult:
            console.print("[bold red]Flagged as adult content. ReelFlix bans all porn/erotica.")
            return True, False
        return False, False
