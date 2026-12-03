"""Every tracker in services/trackers.py has all it needs, so adding one is a row, a JSON, a class and a test:

- its Uploadrr class, `uploadrr/src/trackers/<X>.py`: a `Unit3dConTabla` with the same `tracker`, `domain` and
  `allowed_imghosts` as the row, and no question asked on the console (Uploadrr runs with stdin closed);
- its id table, `uploadrr/data/trackers/<X>.json`, valid for `ids_tracker`;
- its logo in the frontend, `frontend/src/assets/trackers/<id>.png` (LogoTracker).
"""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

import pytest

from emuwarez_uploadrr.services.trackers import TRACKERS

RAIZ = Path(__file__).resolve().parents[1]
UPLOADRR = RAIZ / "uploadrr"
# What Uploadrr's other trackers use to ask; under the app it would hang or fail the upload.
PREGUNTAS = re.compile(r"Confirm\.ask|Prompt\.ask|console\.input|\binput\(")


def _ids_tracker():
    spec = importlib.util.spec_from_file_location("_ids_tracker", UPLOADRR / "src" / "utils" / "ids_tracker.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _clase(fuente: str, nombre: str) -> ast.ClassDef:
    clase = next((n for n in ast.parse(fuente).body if isinstance(n, ast.ClassDef) and n.name == nombre), None)
    assert clase, f"no class {nombre}"
    return clase


def _atributos(clase: ast.ClassDef) -> dict:
    return {t.id: ast.literal_eval(n.value) for n in clase.body if isinstance(n, ast.Assign)
            for t in n.targets if isinstance(t, ast.Name) and t.id in ("tracker", "domain", "allowed_imghosts")}


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_uploadrr_class_matches_the_row_and_asks_nothing(tracker):
    fuente = (UPLOADRR / "src" / "trackers" / f"{tracker.uploadrr}.py").read_text(encoding="utf-8")
    clase = _clase(fuente, tracker.uploadrr)
    assert [b.id for b in clase.bases if isinstance(b, ast.Name)] == ["Unit3dConTabla"]
    attrs = _atributos(clase)
    assert attrs["tracker"] == tracker.uploadrr
    assert attrs["domain"].rstrip("/") == tracker.url.rstrip("/")
    assert tuple(h for h in attrs.get("allowed_imghosts", ()) if h) == tracker.hosts_imagen
    assert not PREGUNTAS.search(fuente), f"{tracker.uploadrr}.py asks on the console"


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_id_table_loads(tracker):
    tabla = _ids_tracker().cargar_ids(tracker.uploadrr)
    assert tabla["tracker"] == tracker.uploadrr
    # Films and series always have somewhere to go.
    tokens = {t for e in tabla["categories"] for t in e["tokens"]}
    assert {"movie", "tv"} <= tokens


@pytest.mark.parametrize("tracker", TRACKERS.values(), ids=lambda t: t.id)
def test_the_frontend_has_its_logo(tracker):
    assert (RAIZ / "frontend" / "src" / "assets" / "trackers" / f"{tracker.id}.png").is_file()


def test_the_base_classes_ask_nothing_either():
    for nombre in ("UNIT3D.py", "unit3d_tabla.py"):
        assert not PREGUNTAS.search((UPLOADRR / "src" / "trackers" / nombre).read_text(encoding="utf-8")), nombre
