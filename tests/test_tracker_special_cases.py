"""Every tracker is treated alike: the app names eMuwarez apart in as few places as it can, and never in more."""
from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "emuwarez_uploadrr"

# How many times the app's code names eMuwarez, or the default tracker, on its own. It never goes up: when a change
# removes some, lower it. To add one, first see whether the tracker's file (uploadrr/data/trackers) can say it instead.
MAX_SPECIAL_CASES = 206


def _count(source: str) -> int:
    total = 0
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            total += node.id in ("EMU", "POR_DEFECTO")
        elif isinstance(node, ast.Attribute):
            total += node.attr in ("EMU", "POR_DEFECTO")
        elif isinstance(node, ast.Constant):
            total += node.value in ("emu", "EMU")
    return total


def _by_file() -> dict[str, int]:
    counts = {str(path.relative_to(APP)): _count(path.read_text("utf-8")) for path in sorted(APP.rglob("*.py"))}
    return {name: count for name, count in counts.items() if count}


def test_no_new_special_cases_for_emuwarez() -> None:
    counts = _by_file()
    detail = "\n".join(f"{count:4} {name}" for name, count in sorted(counts.items(), key=lambda x: -x[1]))
    total = sum(counts.values())
    assert total <= MAX_SPECIAL_CASES, f"{total} special cases, the limit is {MAX_SPECIAL_CASES}:\n{detail}"


def test_counts_names_attributes_and_texts() -> None:
    assert _count('a = trackers.EMU\nif t == "emu":\n    b = POR_DEFECTO\n# "emu"\nc = "emu_api_key"') == 3
