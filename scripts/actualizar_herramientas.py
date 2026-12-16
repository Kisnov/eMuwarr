#!/usr/bin/env python3
"""Sube en el Dockerfile las herramientas que la imagen fija a mano: mkbrr, go-bdinfo y oxipng.

Dependabot solo ve las imágenes base (`FROM`), no estos `ARG`. Este script mira la última versión estable de cada una
(Go module proxy para las de Go, la API de releases de GitHub para oxipng, con el sha256 de cada binario) y, si lleva
al menos --espera días publicada (como el `cooldown` de dependabot.yml), reescribe el Dockerfile. Sin cambios no toca
nada. Ffmpeg, mediainfo y mkvtoolnix salen de apt de Debian y no se fijan aquí.

    python3 scripts/actualizar_herramientas.py            # reescribe el Dockerfile y cuenta lo que cambió
    python3 scripts/actualizar_herramientas.py --solo-ver # solo informa
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import sys
import urllib.request

DOCKERFILE = pathlib.Path(__file__).resolve().parent.parent / "Dockerfile"
MODULOS_GO = {"MKBRR_VERSION": "autobrr/mkbrr", "GO_BDINFO_VERSION": "autobrr/go-bdinfo"}
ARQUITECTURAS = {"amd64": "x86_64", "arm64": "aarch64"}


def _json(url: str) -> dict:
    peticion = urllib.request.Request(url, headers={"User-Agent": "emuwarr-herramientas"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        peticion.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(peticion, timeout=30) as respuesta:
        return json.load(respuesta)


def _dias(marca: str) -> float:
    fecha = dt.datetime.fromisoformat(marca.replace("Z", "+00:00"))
    return (dt.datetime.now(dt.timezone.utc) - fecha).total_seconds() / 86400


def ultima_go(repo: str) -> tuple[str, float]:
    datos = _json(f"https://proxy.golang.org/github.com/{repo}/@latest")
    return datos["Version"].lstrip("v"), _dias(datos["Time"])


def ultima_oxipng() -> tuple[str, float, dict[str, str]]:
    datos = _json("https://api.github.com/repos/oxipng/oxipng/releases/latest")
    version = datos["tag_name"].lstrip("v")
    sumas = {}
    for arch, nombre in ARQUITECTURAS.items():
        archivo = f"oxipng-{version}-{nombre}-unknown-linux-gnu.tar.gz"
        activo = next((a for a in datos["assets"] if a["name"] == archivo), None)
        digest = (activo or {}).get("digest") or ""
        if not digest.startswith("sha256:"):
            raise SystemExit(f"oxipng {version}: {archivo} no trae sha256 en la release")
        sumas[arch] = digest.removeprefix("sha256:")
    return version, _dias(datos["published_at"]), sumas


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--espera", type=float, default=7, help="días que una versión debe llevar publicada")
    ap.add_argument("--solo-ver", action="store_true")
    args = ap.parse_args()
    texto = DOCKERFILE.read_text(encoding="utf-8")
    cambios: list[str] = []

    def poner(arg: str, nuevo: str, edad: float) -> None:
        nonlocal texto
        actual = re.search(rf"^ARG {arg}=(\S+)$", texto, re.M)
        if not actual:
            raise SystemExit(f"Dockerfile sin ARG {arg}")
        if actual.group(1) == nuevo:
            print(f"{arg}: {nuevo} al día")
        elif edad < args.espera:
            print(f"{arg}: {nuevo} es nueva ({edad:.1f} días); espera")
        else:
            texto = texto.replace(actual.group(0), f"ARG {arg}={nuevo}")
            cambios.append(f"{arg.removesuffix('_VERSION').lower()} {actual.group(1)} -> {nuevo}")

    for arg, repo in MODULOS_GO.items():
        version, edad = ultima_go(repo)
        poner(arg, version, edad)
    version, edad, sumas = ultima_oxipng()
    antes = len(cambios)
    poner("OXIPNG_VERSION", version, edad)
    if len(cambios) > antes:
        for arch, nombre in ARQUITECTURAS.items():
            texto, n = re.subn(rf"({arch}\) arch={nombre}; sum=)[0-9a-f]{{64}}", rf"\g<1>{sumas[arch]}", texto)
            if n != 1:
                raise SystemExit(f"Dockerfile: no encuentro el sha256 de oxipng para {arch}")
    if cambios and not args.solo_ver:
        DOCKERFILE.write_text(texto, encoding="utf-8")
    print("CAMBIOS: " + "; ".join(cambios) if cambios else "CAMBIOS: ninguno")
    return 0


if __name__ == "__main__":
    sys.exit(main())
