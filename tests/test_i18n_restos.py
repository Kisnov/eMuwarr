"""The last backend texts in English: the requests comparison name and the unexpected-error reason."""
from __future__ import annotations

import logging

from emuwarez_uploadrr.i18n import set_language


def _name(season=2, scope="season", episode=None):
    from emuwarez_uploadrr.services.requests import _comparison_content_name

    lib = {"item_type": "series", "title": "Shogun", "year": 2024}
    req = {"req_scope": scope, "req_season": season, "req_episode": episode}
    return _comparison_content_name(None, lib, req)


def test_the_comparison_name_follows_the_language():
    assert _name() == "Shogun (2024) - Temporada 2"
    set_language("en")
    assert _name() == "Shogun (2024) - Season 2"
    assert _name(scope="episode", episode=5) == "Shogun (2024) - Season 2 - S02E05"


def test_the_unexpected_error_reason_in_english_and_the_log_in_spanish(caplog):
    from emuwarez_uploadrr.integrations.base import error_inesperado

    set_language("en")
    with caplog.at_level(logging.ERROR):
        text = error_inesperado(RuntimeError("boom"), "No se pudo compactar la base")
    assert text == "Could not compact the database: unexpected error (the details are in the logs)"
    assert "No se pudo compactar la base" in caplog.text
    # A reason with no English entry stays as it was.
    assert error_inesperado(RuntimeError("boom"), "algo raro") == "algo raro: unexpected error (the details are in the logs)"


def test_reading_your_uploads_logs_the_reason_in_spanish(caplog, monkeypatch):
    from emuwarez_uploadrr.services import my_torrents

    def falla(*_args):
        raise RuntimeError("boom")

    monkeypatch.setattr(my_torrents, "_sync", falla)
    set_language("en")

    class Conn:
        def rollback(self):
            pass

    with caplog.at_level(logging.ERROR):
        state, text = my_torrents._read(Conn(), None, None)
    assert (state, text) == ("failed", "Could not read your uploads: unexpected error (the details are in the logs)")
    assert "No se pudieron leer tus subidas" in caplog.text
