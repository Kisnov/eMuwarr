from typing import Any, Dict

from src.trackers.unit3d_tabla import Unit3dConTabla


class OE(Unit3dConTabla):
    """OnlyEncodes+. Ids from data/trackers/OE.json (its upload form, docs/trackers-ids.md). It has no WEBRip or HDTV
    type (the app refuses those copies) and three encode types, chosen by the video codec. The app refuses its banned
    groups (Tracker.banned_groups), so none is listed here."""

    tracker = "OE"
    source_flag = "OE"
    domain = "https://onlyencodes.cc"
    # Its guide forbids Imgur, Postimg and PixHost.
    allowed_imghosts = ["imgbox", "fastpic", "imgbb", "lensdump", "ptscreens", "onlyimage", "imghost"]
    banned_groups = [""]

    async def get_type_id(self, meta: Dict[str, Any]) -> str:
        """An ENCODE goes to x265 (10) for HEVC, x264 (15) for AVC, AV1 (14) for AV1 and Other/Unknown (16) for any
        other codec; the rest by its token."""
        if meta["type"] != "ENCODE":
            return await super().get_type_id(meta)
        codec = str(meta.get("video_codec") or "").upper().replace(".", "").replace("-", "")
        if codec in ("AVC", "H264", "X264"):
            return "15"
        if codec == "AV1":
            return "14"
        if codec in ("HEVC", "H265", "X265"):
            return self.type_ids["ENCODE"]
        return "16"  # Other/Unknown: never an x265 type for another codec
