"""What a tracker refuses besides the language (`Tracker.banned_groups`, `movies_only`, `min_resolution`), checked by
tracker_rules.rules_for_upload before its language rules."""
from __future__ import annotations

import dataclasses

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.tracker_rules import rules_for_upload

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
    assert rules_for_upload(conn, _movie(release_group="FLUX"), "strict").permitido


@pytest.mark.parametrize("item, motivo", [
    (_movie(release_group="yify"), "Estricto no admite releases del grupo yify."),
    (_movie(resolution="720p"), "Estricto solo admite 1080p o más, y esta copia es 720p."),
    ({**_movie(), "item_type": "episode"}, "Estricto solo admite películas."),
    ({**_movie(), "item_type": "season"}, "Estricto solo admite películas."),
])
def test_refused(conn, item, motivo):
    assert rules_for_upload(conn, item, "strict") == (False, motivo, None)


@pytest.mark.parametrize("resolution", ["1080i", "2160p", None, "Unknown"])
def test_a_high_or_unknown_resolution_is_no_reason(conn, resolution):
    assert rules_for_upload(conn, _movie(resolution=resolution), "strict").permitido


def test_the_other_trackers_refuse_none_of_it(conn):
    assert rules_for_upload(conn, _movie(release_group="YIFY", resolution="480p"), "nobs").permitido


def test_a_pack_is_refused_for_an_episode_the_tracker_refuses(conn, monkeypatch):
    from emuwarez_uploadrr.services import season_pack
    loose = dataclasses.replace(STRICT, id="loose", movies_only=False)
    monkeypatch.setitem(trackers.TRACKERS, loose.id, loose)
    episodios = [{"episode_number": n, "local_status": "Disponible", "release_group": grupo, "resolution": res}
                 for n, grupo, res in ((1, "FLUX", "1080p"), (2, "RARBG", "1080p"), (3, "FLUX", "720p"))]
    monkeypatch.setattr(season_pack, "_get_season_episodes", lambda *_a, **_k: episodios)
    # Without a chosen tag the pack goes out with its main group (FLUX): episode 2's own RARBG is not what goes out.
    reglas = rules_for_upload(conn, {"id": 1, "item_type": "season"}, "loose")
    assert reglas == (False, "Capítulo 3: Estricto solo admite 1080p o más, y esta copia es 720p.", None)
    # A main group the tracker refuses refuses the whole pack.
    for e in episodios[:2]:
        e["release_group"] = "RARBG"
    reglas = rules_for_upload(conn, {"id": 1, "item_type": "season"}, "loose")
    assert reglas.motivo.startswith("Capítulos 1-3: Estricto no admite releases del grupo RARBG.")
    # The tag chosen for the pack (season_overrides), whichever group its episodes have.
    reglas = rules_for_upload(conn, {"id": 1, "item_type": "season"}, "loose", tag="FLUX")
    assert reglas == (False, "Capítulo 3: Estricto solo admite 1080p o más, y esta copia es 720p.", None)
    reglas = rules_for_upload(conn, {"id": 1, "item_type": "season"}, "loose", tag="RARBG")
    assert reglas == (False, "Capítulos 1-3: Estricto no admite releases del grupo RARBG.", None)


def test_an_image_host_id_matches_its_domain():
    from emuwarez_uploadrr.services.upload_execution.capturas_alojadas import admite_host
    oe = trackers.obtener("oe")
    assert admite_host(oe, "https://lensdump.com/i/abc.png") and admite_host(oe, "https://images2.imgbox.com/x.png")
    assert not admite_host(oe, "https://img1.pixhost.to/images/x.png")
    assert admite_host(oe, "https://i.ibb.co/x.png") and not admite_host(oe, "https://lensdump.example.net/x.png")


def test_the_image_host_domains_are_uploadrrs():
    import ast
    from pathlib import Path
    from emuwarez_uploadrr.services.upload_execution.capturas_alojadas import IMGHOST_DOMAINS
    fuente = Path(__file__).resolve().parents[1] / "uploadrr" / "src" / "screenshots" / "rehoster.py"
    asignacion = next(n for n in ast.parse(fuente.read_text(encoding="utf-8")).body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "IMGHOST_DOMAINS")
    assert ast.literal_eval(asignacion.value) == IMGHOST_DOMAINS


@pytest.mark.parametrize("tag, permitido", [("MIOS", True), ("RARBG", False), ("", True), (None, False)])
def test_the_group_is_the_one_the_upload_goes_out_with(conn, monkeypatch, tag, permitido):
    """The wizard may change the tag: the proposal's counts; without a proposal tag, the file's group."""
    from emuwarez_uploadrr.services import nomenclature
    monkeypatch.setattr(nomenclature, "get_latest_nomenclature_proposal", lambda *_a, **_k: {"release_tag": tag})
    reglas = rules_for_upload(conn, _movie(id=7, release_group="RARBG"), "strict")
    assert reglas.permitido is permitido


@pytest.mark.parametrize("reciente, fijada, pendiente, permitido", [
    ("FLUX", {"release_tag": "RARBG"}, None, False), ("RARBG", {"release_tag": "FLUX"}, None, True),
    ("FLUX", None, "RARBG", False), ("FLUX", {"release_tag": "RARBG"}, "MIOS", True), ("RARBG", None, None, False)])
def test_the_group_is_the_proposal_the_job_applies(conn, monkeypatch, reciente, fijada, pendiente, permitido):
    """A retry's pinned proposal, not the latest; a batch's pending tag over both."""
    from emuwarez_uploadrr.services import nomenclature
    monkeypatch.setattr(nomenclature, "get_latest_nomenclature_proposal", lambda *_a, **_k: {"release_tag": reciente})
    reglas = rules_for_upload(conn, _movie(id=7), "strict", proposal=fijada, tag=pendiente)
    assert reglas.permitido is permitido


@pytest.mark.parametrize("en_biblioteca, en_el_fichero, permitido", [
    ("720p", "1080p", True), ("1080p", "720p", False), ("720p", None, False)])
def test_the_resolution_is_the_one_read_from_the_file(conn, monkeypatch, en_biblioteca, en_el_fichero, permitido):
    """The proposal's resolution is what MediaInfo read; without one, the library's."""
    from emuwarez_uploadrr.services import nomenclature
    monkeypatch.setattr(nomenclature, "get_latest_nomenclature_proposal",
                        lambda *_a, **_k: {"release_tag": None, "resolution": en_el_fichero})
    reglas = rules_for_upload(conn, _movie(id=7, resolution=en_biblioteca), "strict")
    assert reglas.permitido is permitido


@pytest.mark.parametrize("en_biblioteca, en_el_fichero, permitido", [
    ("720p", "1080p", True), ("1080p", "720p", False), ("720p", None, False)])
def test_a_pack_is_queued_by_each_episodes_file_resolution(conn, monkeypatch, en_biblioteca, en_el_fichero, permitido):
    """The pack's rollup says nothing: each episode's own proposal (what MediaInfo read), else the library's."""
    from emuwarez_uploadrr.services import nomenclature, season_pack
    loose = dataclasses.replace(STRICT, id="loose", movies_only=False)
    monkeypatch.setitem(trackers.TRACKERS, loose.id, loose)
    episodios = [{"id": n, "episode_number": n, "item_type": "episode", "local_status": "Disponible",
                  "release_group": "FLUX", "resolution": "1080p" if n == 1 else en_biblioteca} for n in (1, 2)]
    monkeypatch.setattr(season_pack, "_get_season_episodes", lambda *_a, **_k: episodios)
    monkeypatch.setattr(season_pack, "reglas_del_pack", lambda *_a, **_k: (True, "ok", None))
    monkeypatch.setattr(nomenclature, "get_latest_nomenclature_proposal", lambda item_id, **_k: (
        {"resolution": en_el_fichero} if item_id == 2 else None))
    reglas = rules_for_upload(conn, {"id": 9, "item_type": "season", "resolution": en_biblioteca}, "loose")
    assert reglas[0] is permitido


def _capitulo(n, grupo, en_biblioteca, en_el_fichero):
    return {"episode": {"episode_number": n, "release_group": grupo, "resolution": en_biblioteca},
            "proposal": {"resolution": en_el_fichero}}


def test_a_pack_episode_is_judged_by_the_resolution_read_from_its_file(conn, monkeypatch):
    from emuwarez_uploadrr.services.season_pack import _limites_del_tracker
    loose = dataclasses.replace(STRICT, id="loose", movies_only=False)
    monkeypatch.setitem(trackers.TRACKERS, loose.id, loose)
    capitulos = [_capitulo(1, "FLUX", "1080p", "720p"), _capitulo(2, "FLUX", "720p", "1080p")]
    assert _limites_del_tracker(capitulos, "loose", None) == [
        "Capítulo 1: Estricto solo admite 1080p o más, y esta copia es 720p."]


@pytest.mark.parametrize("tag, errores", [
    (None, ["Capítulo 2: Estricto no admite releases del grupo RARBG."]),   # each episode's own group
    ("", []),                                                               # «Sin tag»: the pack goes out without one
    ("YIFY", ["Capítulos 1, 2: Estricto no admite releases del grupo YIFY."]),
])
def test_a_pack_episode_is_judged_by_the_chosen_tag_or_its_own_group(conn, monkeypatch, tag, errores):
    from emuwarez_uploadrr.services.season_pack import _limites_del_tracker
    loose = dataclasses.replace(STRICT, id="loose", movies_only=False)
    monkeypatch.setitem(trackers.TRACKERS, loose.id, loose)
    capitulos = [_capitulo(1, "FLUX", "1080p", "1080p"), _capitulo(2, "RARBG", "1080p", "1080p")]
    assert _limites_del_tracker(capitulos, "loose", tag) == errores
