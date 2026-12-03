from src.trackers.unit3d_tabla import Unit3dConTabla


class RF(Unit3dConTabla):
    """ReelFliX. Ids of data/trackers/RF.json, read from its upload form (docs/trackers-ids.md). Films only: the app
    never queues a series for it (Tracker.movies_only). Uploadrr's own name goes up, with no `-mt`."""

    tracker = "RF"
    source_flag = "ReelFliX"
    domain = "https://reelflix.cc"
    allowed_imghosts = []
    banned_groups = [""]  # No ban list (confirmed with the staff 2025-08-30); retags are banned
