"""Las notas de la versión: apartados con emoticonas y autor solo en los PR de otra persona."""
from __future__ import annotations

import importlib.util
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("notas_release", RAIZ / "scripts" / "notas_release.py")
notas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(notas)

URL = "https://github.com/Kisnov/eMuwarr/pull"
GENERADO = f"""## What's Changed
### Novedades
* feat: probar la clave de cada tracker by @Kisnov in {URL}/137
* fix(ui): el botón no responde by @Kisnov in {URL}/139
* docs: guía de instalación by @alguien in {URL}/140
* build(deps): bump the actions group by @dependabot[bot] in {URL}/149
* Sin prefijo by @Kisnov in {URL}/150

**Full Changelog**: https://github.com/Kisnov/eMuwarr/compare/v2.2.0...v2.3.0
"""


def test_agrupa_con_emoticonas_y_quita_el_prefijo():
    salida = notas.formatear(GENERADO, "Kisnov")
    assert "### 🚀 Novedades\n- Probar la clave de cada tracker (#137)" in salida
    assert "### 🐛 Correcciones\n- El botón no responde (#139)" in salida
    assert "### 📦 Dependencias\n- Bump the actions group (#149)" in salida
    assert "### 🔧 Otros cambios\n- Sin prefijo (#150)" in salida


def test_autor_solo_si_no_es_el_mantenedor_ni_un_bot():
    salida = notas.formatear(GENERADO, "kisnov")
    assert "(#140) por @alguien" in salida
    assert "@Kisnov" not in salida
    assert "dependabot" not in salida


def test_apartados_en_orden_fijo_y_enlace_final():
    salida = notas.formatear(GENERADO, "Kisnov", "https://x/compare/a...b")
    assert salida.index("🚀") < salida.index("🐛") < salida.index("📚") < salida.index("📦")
    assert salida.rstrip().endswith("**Cambios completos**: https://x/compare/a...b")
