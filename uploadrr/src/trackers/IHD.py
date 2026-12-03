import re

from src.trackers.unit3d_tabla import Unit3dConTabla


class IHD(Unit3dConTabla):
    """InfinityHD. Ids of data/trackers/IHD.json, read from its upload form (docs/trackers-ids.md). The app refuses
    below 1080 (Tracker.min_resolution) and `--variante anime` picks its anime categories from the table."""

    tracker = "IHD"
    source_flag = "InfinityHD"
    domain = "https://infinityhd.net"
    allowed_imghosts = []
    banned_groups = [""]

    def edit_name(self, meta):
        """Uploadrr's name with the language tag spelled the way InfinityHD does: DUAL -> Dual-Audio, MULTI -> Multi."""
        name = re.sub(r"\bDUAL\b", "Dual-Audio", super().edit_name(meta))
        return re.sub(r"\bMULTI\b", "Multi", name)[:255]
