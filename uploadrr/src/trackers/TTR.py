from src.trackers.unit3d_tabla import Unit3dConTabla


class TTR(Unit3dConTabla):
    """Torrenteros. Ids de data/trackers/TTR.json, los de su formulario de subida (docs/trackers-ids.md); the
    app always sends eMuwarez's name with `-mt`."""

    tracker = "TTR"
    source_flag = "TTR"
    domain = "https://torrenteros.org"
    comentario_torrent = "Torrent descargado de Torrenteros."
    allowed_imghosts = []
    banned_groups = [""]
