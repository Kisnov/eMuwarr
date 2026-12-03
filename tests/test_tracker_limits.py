"""What a tracker refuses besides the language (`Tracker.banned_groups`, `movies_only`, `min_resolution`), checked by
reglas_tracker.reglas_para_subir before its language rules."""
from __future__ import annotations

import dataclasses

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.reglas_tracker import reglas_para_subir

STRICT = dataclasses.replace(trackers.NOBS, id="strict", nombre="Estricto", prefijo_ajustes="strict",
                             banned_groups=("YIFY", "RARBG"), movies_only=True, min_resolution=1080)


@pytest.fixture
def conn(isolated_db, monkeypatch):
    monkeypatch.setitem(trackers.TRACKERS, STRICT.id, STRICT)
    with connect(str(isolated_db / "e.db")) as c:
        init_db(c)
        yield c


def _movie(**extra):
    return {"item_type": "movie", "audio_languages": "spa / eng", "resolution": "1080p", **extra}


def test_a_film_that_meets_everything_passes(conn):
    assert reglas_para_subir(conn, _movie(release_group="FLUX"), "strict").permitido


@pytest.mark.parametrize("item, motivo", [
    (_movie(release_group="yify"), "Estricto no admite releases del grupo yify."),
    (_movie(resolution="720p"), "Estricto solo admite 1080p o más, y esta copia es 720p."),
    ({**_movie(), "item_type": "episode"}, "Estricto solo admite películas."),
    ({**_movie(), "item_type": "season"}, "Estricto solo admite películas."),
])
def test_refused(conn, item, motivo):
    assert reglas_para_subir(conn, item, "strict") == (False, motivo, None)


@pytest.mark.parametrize("resolution", ["1080i", "2160p", None, "Unknown"])
def test_a_high_or_unknown_resolution_is_no_reason(conn, resolution):
    assert reglas_para_subir(conn, _movie(resolution=resolution), "strict").permitido


def test_the_other_trackers_refuse_none_of_it(conn):
    assert reglas_para_subir(conn, _movie(release_group="YIFY", resolution="480p"), "nobs").permitido
