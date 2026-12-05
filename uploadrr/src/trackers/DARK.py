from src.trackers.unit3d_tabla import Unit3dConTabla


class DARK(Unit3dConTabla):
    """DarkPeers. Ids from data/trackers/DARK.json (its upload form, docs/trackers-ids.md). The release name is
    Uploadrr's standard one; the app refuses banned groups (Tracker.banned_groups), so none is listed here."""

    tracker = "DARK"
    source_flag = "DarkPeers"
    domain = "https://darkpeers.org"
    allowed_imghosts = []
    banned_groups = [""]
