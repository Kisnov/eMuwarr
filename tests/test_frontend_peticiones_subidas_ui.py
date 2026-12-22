"""Peticiones y Subidas (frontend/src/styles): detalles de forma que DESIGN.md fija y la app había dejado distintos.

jsdom no calcula estilos, así que se lee la hoja tal cual.
"""
from __future__ import annotations

import re
from pathlib import Path

ESTILOS = Path(__file__).resolve().parents[1] / "frontend" / "src" / "styles"


def _regla(archivo: str, selector: str) -> str:
    css = (ESTILOS / archivo).read_text(encoding="utf-8")
    m = re.search(r"^" + re.escape(selector) + r"\s*\{([^}]*)\}", css, re.MULTILINE)
    assert m, f"Falta la regla {selector!r} en {archivo}"
    return m.group(1)


def test_los_chips_de_grupo_de_peticiones_son_de_6_px_no_pildora():
    # DESIGN.md, Chips: chapa de 6 px (`--radius-badge`).
    radio = re.search(r"border-radius:\s*([^;]+);", _regla("peticiones.css", ".pet-resumen-chip"))
    assert radio and radio.group(1).strip() == "var(--radius-badge)"


def test_the_uploads_table_shows_group_and_request_only_when_the_title_keeps_its_room():
    # At 1600 px of window both columns came in at once and left the title 204 px: every title was cut.
    css = (ESTILOS / "subidas.css").read_text(encoding="utf-8")

    def widths(query: str) -> dict[str, str]:
        block = css.split(f"@container ({query}) {{", 1)[1].split("\n}", 1)[0]
        return dict(re.findall(r"th\.(sub-[\w-]+) \{ width: ([^;]+); \}", block))

    hidden = re.search(r"@container \(max-width: (\d+)px\) \{\s*\.sub-scroll \.col-prioridad-baja \{\s*display: none;", css)
    assert hidden, "the breakpoint must look at the section, which the sidebar and the interface size narrow"
    first = int(hidden[1]) + 1
    base = {**widths("min-width: 870px"), **widths("min-width: 1300px")}
    wide = {**base, **widths("min-width: 1700px")}

    def title(section: int) -> float:
        columns = wide if section >= 1700 else base
        status = re.fullmatch(r"min\((\d+)cqi, (\d+)cqi - (\d+)px\)", columns["sub-th-estado"])
        taken = [float(w[:-2]) for c, w in columns.items() if w.endswith("px") and c != "sub-th-titulo"]
        if status:
            share, slope, less = map(int, status.groups())
            taken.append(min(section * share / 100, section * slope / 100 - less))
        assert len(taken) == 6, columns
        return section - sum(taken)

    assert min(title(section) for section in range(first, 3000)) >= 440
