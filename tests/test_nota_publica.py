"""La nota de una versión es pública: publicar_version.py rechaza las palabras que dicen dónde mirar."""
from __future__ import annotations

import importlib.util
import pathlib

RUTA = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "publicar_version.py"
spec = importlib.util.spec_from_file_location("publicar_version", RUTA)
publicar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publicar)


def test_una_palabra_delicada_se_rechaza_tambien_como_prefijo():
    assert publicar.revisar_nota("Se arregla un RCE en la subida") == ["rce"]
    assert publicar.revisar_nota("La clave ya no sale sin enmascarar") == ["clave", "enmascar"]


def test_no_salta_por_letras_dentro_de_otra_palabra():
    nota = "La comparación de source acierta más y su certeza es más fiable."
    assert publicar.revisar_nota(nota) == []


def test_catalan_highlights_are_checked_too():
    """The manifest carries the highlights in Catalan as well."""
    assert publicar.revisar_nota("La contrasenya ja no surt a la sessió") == ["contrasenya", "sessió"]
