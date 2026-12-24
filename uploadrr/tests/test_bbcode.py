"""Transformaciones de BBCode (src/utils/bbcode.py)."""
from __future__ import annotations

import pytest

from src.utils.bbcode import BBCODE

bb = BBCODE()


@pytest.mark.parametrize("metodo, entrada, salida", [
    ("convert_pre_to_code", "[pre]x[/pre]", "[code]x[/code]"),
    ("convert_hide_to_spoiler", "[hide=A]x[/hide]", "[spoiler=A]x[/spoiler]"),
])
def test_conversiones_simples(metodo, entrada, salida):
    assert getattr(bb, metodo)(entrada) == salida


def test_comparacion_a_desplegable():
    desc = "[comparison=Source, Encode]https://i.x/1.png https://i.x/2.png[/comparison]"
    out = bb.convert_comparison_to_collapse(desc, 1000)
    assert out.startswith("[spoiler=Source vs Encode][center]Source | Encode[/center]\n")
    assert "[url=https://i.x/1.png][img=350]https://i.x/1.png[/img][/url][url=https://i.x/2.png]" in out
