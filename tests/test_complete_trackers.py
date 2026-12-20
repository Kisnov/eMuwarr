"""Every tracker has all it needs, so adding one is its file and a logo:

- its tracker file, `uploadrr/data/trackers/<X>.json`, which the app's tracker list and Uploadrr's class both come
  from (tests/test_tracker_definition.py checks the files themselves);
- no class of its own in Uploadrr: `src/trackers/` holds no file per tracker, only the generic `unit3d_tabla.py`,
  which asks nothing on the console (Uploadrr runs with stdin closed);
- its logo in the frontend, `frontend/src/assets/trackers/<id>.png` (LogoTracker).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from emuwarez_uploadrr.services import tracker_definition
from emuwarez_uploadrr.services.trackers import TRACKERS, definitions_dir

ROOT = Path(__file__).resolve().parents[1]
UPLOADRR = ROOT / "uploadrr"
# What Uploadrr's other trackers use to ask; under the app it would hang or fail the upload.
PROMPTS = re.compile(r"Confirm\.ask|Prompt\.ask|console\.input|\binput\(")


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_uploadrr_has_no_code_for_it(tracker):
    """A class file with the tracker's name would be loaded by nobody, and would look like the place to change it."""
    assert not (UPLOADRR / "src" / "trackers" / f"{tracker.uploadrr}.py").exists()


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_films_and_series_have_somewhere_to_go(tracker):
    definition = tracker_definition.load(definitions_dir() / f"{tracker.uploadrr}.json")
    tokens = {t for e in definition["categories"] for t in e["tokens"]}
    # Series only where it takes them.
    assert "movie" in tokens and ("tv" in tokens) != tracker.movies_only


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_frontend_has_its_logo(tracker):
    logo = ROOT / "frontend" / "src" / "assets" / "trackers" / f"{tracker.id}.png"
    assert logo.read_bytes()[:8] == bytes.fromhex("89504e470d0a1a0a"), f"{logo.name} is not a PNG"


def test_the_classes_ask_nothing():
    for name in ("UNIT3D.py", "unit3d_tabla.py"):
        assert not PROMPTS.search((UPLOADRR / "src" / "trackers" / name).read_text(encoding="utf-8")), name
