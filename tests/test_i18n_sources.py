"""The source assistant's warnings, and TMDb's, in English."""
from __future__ import annotations

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services.source_assistant import aviso_source_encode

_ENCODE = {"from_name": "BDRemux", "from_radarr": "BluRay", "encoder": "x264"}


def test_spanish_stays_the_default():
    assert aviso_source_encode(_ENCODE, "BDRemux") == (
        "El nombre del archivo dice BDRemux, pero el vídeo lleva los parámetros de x264: es un encode, no una copia "
        "sin tocar. Cámbialo en Source (BluRay, o MHD si es un MicroHD). No bloquea la subida.")


def test_the_source_assistant_warnings_in_english(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.tmdb_titles import resolve_localized_title

    set_language("en")
    assert aviso_source_encode(_ENCODE, "BDRemux") == (
        "The file name says BDRemux, but the video carries x264's parameters: it is an encode, not an untouched copy. "
        "Change it in Source (BluRay, or MHD if it is a MicroHD). It does not block the upload.")
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    assert resolve_localized_title(conn, "movie", 1, "Heat")[1].startswith("TMDb is not configured")
