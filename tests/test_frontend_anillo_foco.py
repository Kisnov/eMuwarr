"""The frontend CSS never takes the focus ring away from keyboard users.

Titles, panels and lists that receive the focus from code (`tabIndex={-1}`) may hide the ring for a mouse or a script
(`:focus:not(:focus-visible)`), but a bare `:focus { outline: none }` also hides it when the keyboard brought the focus
there, and then nobody can see where the next Tab starts. `globals.css` draws the app's one ring on `:focus-visible`.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ESTILOS = Path(__file__).resolve().parents[1] / "frontend" / "src" / "styles"
HOJAS = sorted(ESTILOS.glob("*.css"))

# Rules that already hid the ring on a bare `:focus` before this guard existed; a new one must not join them.
YA_EXISTIAN = {
    ".hud-app .aj-area:focus",
    ".asist-paso:focus",
    ".dsub-h1:focus",
    ".detcard-h1.pet-detail-title:focus",
}


def _reglas(texto: str):
    sin_comentarios = re.sub(r"/\*.*?\*/", "", texto, flags=re.DOTALL)
    for selectores, cuerpo in re.findall(r"([^{}]+)\{([^{}]*)\}", sin_comentarios):
        yield [s.strip() for s in selectores.split(",")], cuerpo


def _quita_anillo(cuerpo: str) -> bool:
    return re.search(r"(?:^|;)\s*outline\s*:\s*(?:none|0)\b", cuerpo) is not None


def test_hay_hojas_que_mirar():
    assert any(p.name == "globals.css" for p in HOJAS)


@pytest.mark.parametrize("hoja", HOJAS, ids=lambda p: p.name)
def test_ningun_foco_de_teclado_queda_sin_anillo(hoja):
    culpables = [
        selector
        for selectores, cuerpo in _reglas(hoja.read_text(encoding="utf-8"))
        if _quita_anillo(cuerpo)
        for selector in selectores
        if re.search(r":focus(?![-\w(])(?!:not\(:focus-visible\))", selector) and selector not in YA_EXISTIAN
    ]
    assert not culpables, f"{hoja.name}: usa :focus:not(:focus-visible) para no quitar el anillo al teclado: {culpables}"


@pytest.mark.parametrize(
    ("hoja", "selector"),
    [
        ("biblioteca.css", ".detcard-h1.bibdet-h1"),
        ("componentes.css", ".hijos-nombre"),
        ("dashboard.css", ".provider-card__body"),
        ("peticiones.css", ".pet-cand-cuerpo"),
        ("setup.css", ".setup-titulo-paso"),
    ],
)
def test_destinos_del_foco_programado_conservan_el_anillo_del_teclado(hoja, selector):
    texto = (ESTILOS / hoja).read_text(encoding="utf-8")
    assert f"{selector}:focus:not(:focus-visible)" in texto
