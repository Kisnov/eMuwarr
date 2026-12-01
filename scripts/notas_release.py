#!/usr/bin/env python3
"""Notas de una versión: los PR fusionados desde la anterior, por apartados y con emoticonas.

Parte de la lista que genera GitHub (`generate-notes`) y la reescribe: agrupa por el
prefijo del título (feat, fix...), quita el prefijo y no pone «by @autor» salvo en los PR
de otra persona, porque el mantenedor es uno solo y se da por supuesto.

    python3 scripts/notas_release.py vX.Y.Z vANTERIOR [--repo dueño/nombre]
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys

APARTADOS = [
    ("feat", "🚀 Novedades"),
    ("fix", "🐛 Correcciones"),
    ("perf", "⚡ Rendimiento"),
    ("refactor", "♻️ Refactorización"),
    ("docs", "📚 Documentación"),
    ("test", "🧪 Tests"),
    ("ci", "👷 CI/CD"),
    ("deps", "📦 Dependencias"),
    ("chore", "🧹 Mantenimiento"),
    ("otros", "🔧 Otros cambios"),
]
_LINEA = re.compile(r"^\* (?P<titulo>.+) by @(?P<autor>\S+) in \S+/pull/(?P<n>\d+)\s*$")
_PREFIJO = re.compile(r"^(?P<tipo>[a-z]+)(?:\((?P<ambito>[^)]*)\))?!?:\s*(?P<resto>.+)$", re.I)


def _clasificar(titulo: str, autor: str) -> tuple[str, str]:
    m = _PREFIJO.match(titulo)
    if not m:
        return ("deps" if autor.endswith("[bot]") else "otros"), titulo
    tipo, ambito, resto = m["tipo"].lower(), (m["ambito"] or "").lower(), m["resto"]
    if tipo == "build" or ambito.startswith("deps"):
        tipo = "deps"
    elif tipo == "style":
        tipo = "chore"
    return (tipo if tipo in dict(APARTADOS) else "otros"), resto


def formatear(generado: str, propietario: str, enlace_cambios: str = "") -> str:
    """Reescribe el cuerpo de `generate-notes` (solo sus líneas de PR) en apartados."""
    grupos: dict[str, list[str]] = {}
    for linea in generado.splitlines():
        m = _LINEA.match(linea)
        if not m:
            continue
        tipo, texto = _clasificar(m["titulo"], m["autor"])
        texto = texto[0].upper() + texto[1:]
        linea_md = f"- {texto} (#{m['n']})"
        if m["autor"].lower() != propietario.lower() and not m["autor"].endswith("[bot]"):
            linea_md += f" por @{m['autor']}"
        grupos.setdefault(tipo, []).append(linea_md)
    partes = ["## Qué hay de nuevo"]
    for clave, titulo in APARTADOS:
        if clave in grupos:
            partes.append(f"### {titulo}\n" + "\n".join(grupos[clave]))
    if enlace_cambios:
        partes.append(f"**Cambios completos**: {enlace_cambios}")
    return "\n\n".join(partes) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("anterior")
    ap.add_argument("--repo", required=True)
    args = ap.parse_args(argv)
    generado = subprocess.run(
        ["gh", "api", f"repos/{args.repo}/releases/generate-notes",
         "-f", f"tag_name={args.version}", "-f", f"previous_tag_name={args.anterior}", "--jq", ".body"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    cambios = f"https://github.com/{args.repo}/compare/{args.anterior}...{args.version}"
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(formatear(generado, args.repo.split("/")[0], cambios))
    return 0


if __name__ == "__main__":
    sys.exit(main())
