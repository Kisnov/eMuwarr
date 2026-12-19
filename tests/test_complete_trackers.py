"""Every tracker has all it needs, so adding one is its file, a class and a logo:

- its tracker file, `uploadrr/data/trackers/<X>.json`, which the app's tracker list comes from
  (tests/test_tracker_definition.py checks the files themselves), with ids valid for `ids_tracker`;
- its Uploadrr class, `uploadrr/src/trackers/<X>.py`: a `Unit3dConTabla` with the same `tracker`, `domain` and
  `allowed_imghosts` as the file, and no question asked on the console (Uploadrr runs with stdin closed);
- its logo in the frontend, `frontend/src/assets/trackers/<id>.png` (LogoTracker).
"""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import pytest

from emuwarez_uploadrr.services.trackers import TRACKERS

ROOT = Path(__file__).resolve().parents[1]
UPLOADRR = ROOT / "uploadrr"
# What Uploadrr's other trackers use to ask; under the app it would hang or fail the upload.
PROMPTS = re.compile(r"Confirm\.ask|Prompt\.ask|console\.input|\binput\(")


def _id_tables():
    spec = importlib.util.spec_from_file_location("_ids_tracker", UPLOADRR / "src" / "utils" / "ids_tracker.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _class_node(source: str, name: str) -> ast.ClassDef:
    node = next((n for n in ast.parse(source).body if isinstance(n, ast.ClassDef) and n.name == name), None)
    assert node, f"no class {name}"
    return node


def _attributes(node: ast.ClassDef) -> dict:
    return {t.id: ast.literal_eval(n.value) for n in node.body if isinstance(n, ast.Assign)
            for t in n.targets if isinstance(t, ast.Name) and t.id in ("tracker", "domain", "allowed_imghosts")}


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_uploadrr_class_matches_the_row_and_asks_nothing(tracker):
    source = (UPLOADRR / "src" / "trackers" / f"{tracker.uploadrr}.py").read_text(encoding="utf-8")
    node = _class_node(source, tracker.uploadrr)
    assert [b.id for b in node.bases if isinstance(b, ast.Name)] == ["Unit3dConTabla"]
    attrs = _attributes(node)
    assert attrs["tracker"] == tracker.uploadrr
    assert attrs["domain"].rstrip("/") == tracker.url.rstrip("/")
    assert tuple(h for h in attrs.get("allowed_imghosts", ()) if h) == tracker.hosts_imagen
    assert not PROMPTS.search(source), f"{tracker.uploadrr}.py asks on the console"


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_id_table_loads(tracker):
    table = _id_tables().cargar_ids(tracker.uploadrr)
    assert table["tracker"] == tracker.uploadrr
    # Films and series always have somewhere to go (series only where it takes them).
    tokens = {t for e in table["categories"] for t in e["tokens"]}
    assert "movie" in tokens and ("tv" in tokens) != tracker.movies_only


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_frontend_has_its_logo(tracker):
    logo = ROOT / "frontend" / "src" / "assets" / "trackers" / f"{tracker.id}.png"
    assert logo.read_bytes()[:8] == bytes.fromhex("89504e470d0a1a0a"), f"{logo.name} is not a PNG"


def test_the_base_classes_ask_nothing_either():
    for name in ("UNIT3D.py", "unit3d_tabla.py"):
        assert not PROMPTS.search((UPLOADRR / "src" / "trackers" / name).read_text(encoding="utf-8")), name
