class BDInfoExtractionError(Exception):
    """Raised when BDInfo fails to extract information from a disc."""
    def __init__(self, *args, **kwargs):
        default_message = "Failed to extract BDInfo. Possibly due to corrupted or incomplete BDMV structure."
        if args:
            super().__init__(*args, **kwargs)
        else:
            super().__init__(default_message, **kwargs)


class StaleTorrentError(Exception):
    """Raised when an old, unmarked BASE.torrent cannot be removed: uploading it could publish a torrent of other files."""
