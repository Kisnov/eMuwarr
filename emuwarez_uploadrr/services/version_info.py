"""Qué versión estoy ejecutando, y si hay una más nueva publicada.

La aplicación no le pregunta al registro de imágenes si hay algo nuevo (el
token anónimo de GHCR no se emitía y el manifest devolvía 403). Lee un
**manifiesto público** aparte: un único JSON con el commit, la fecha, el digest
y una nota del cambio. Es lo único que hace falta saber ("qué versión es la
última") y se lee sin clave ni cuenta.

Lo propio se sella en la imagen al construirla, en build_info.json (ver Dockerfile).
No se lee del entorno: al recrear un contenedor, algunos gestores le copian las
variables del anterior y la imagen nueva diría ser la vieja. Sin sellar -por ejemplo ejecutando desde el código fuente-
la comparación se desactiva sola y lo dice, en vez de inventarse un estado.

Nada de esto puede tumbar la pestaña de Diagnóstico: si el manifiesto no se
puede leer, se devuelve el motivo y ya.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from .. import __version__
from ..i18n import language, t
from ..integrations import http_cliente
from ..integrations.base import texto_de_error

# Dónde vive el manifiesto. Se puede apuntar a otro sitio con una variable de
# entorno, para probar sin tocar el publicado.
URL_MANIFIESTO = os.environ.get(
    "UPLOADRR_VERSION_MANIFEST_URL",
    "https://raw.githubusercontent.com/Kisnov/eMuwarr/version/latest.json",
)

# Written by the Dockerfile at the repo root of the image; absent when running from source.
BUILD_INFO_FILE = Path(__file__).resolve().parents[2] / "build_info.json"

# Una consulta por hora basta: publicar una versión no es algo que pase cada
# minuto, y el usuario puede forzarla desde el botón de la tarjeta.
_SEGUNDOS_CACHE = 3600
_TIEMPO_ESPERA = 6

_cache: dict[str, Any] = {"cuando": 0.0, "datos": None, "error": None, "idioma": None}
_candado = threading.Lock()


def version_local() -> dict[str, Optional[str]]:
    """Lo que sé de mí mismo: versión, commit y fecha de construcción."""
    try:
        sello = json.loads(BUILD_INFO_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sello = None
    if not isinstance(sello, dict):
        sello = {}

    def _limpio(nombre: str) -> Optional[str]:
        valor = str(sello.get(nombre) or "").strip()
        # El Dockerfile pone "unknown" cuando se construye sin el build-arg.
        return valor if valor and valor != "unknown" else None

    return {
        "version": __version__,
        "commit": _limpio("commit"),
        "commit_corto": (_limpio("commit") or "")[:7] or None,
        "construida": _limpio("build_date"),
    }


def _descargar_manifiesto() -> tuple[Optional[dict], Optional[str]]:
    try:
        r = http_cliente.pedir("GET", URL_MANIFIESTO, cabeceras={"User-Agent": "emuwarr"},
                               timeout=_TIEMPO_ESPERA)
        return json.loads(r.content.decode("utf-8")), None
    except http_cliente.ErrorHTTP as e:
        if e.status == 404:
            return None, t("El manifiesto de versiones no existe todavía.")
        return None, t("El manifiesto respondió {status}.", status=e.status)
    except http_cliente.ErrorConexion as e:
        return None, t("No se pudo consultar el manifiesto: {motivo}", motivo=e.motivo)
    except Exception as e:                      # JSON roto, timeout, lo que sea
        return None, t("No se pudo leer el manifiesto: {error}", error=texto_de_error(e))


def manifiesto(*, forzar: bool = False) -> tuple[Optional[dict], Optional[str]]:
    """El manifiesto publicado, cacheado una hora. (datos, error)."""
    with _candado:
        # El error queda en el idioma en que se leyó: con otro idioma se vuelve a leer.
        fresco = (time.time() - _cache["cuando"]) < _SEGUNDOS_CACHE and _cache["idioma"] == language()
        if not forzar and fresco and (_cache["datos"] or _cache["error"]):
            return _cache["datos"], _cache["error"]
        datos, error = _descargar_manifiesto()
        _cache.update({"cuando": time.time(), "datos": datos, "error": error, "idioma": language()})
        return datos, error


def _novedades_en_mi_idioma(novedades: Any) -> list[dict[str, str]]:
    """The manifest's highlights, `{"es": [...], "en": [...]}`, in the UI language (Spanish if that one is missing)."""
    if not isinstance(novedades, dict):
        return []
    lista = novedades.get(language()) or novedades.get("es") or []
    if not isinstance(lista, list):
        return []
    return [{"titulo": str(e["titulo"]), "detalle": str(e.get("detalle", ""))}
            for e in lista if isinstance(e, dict) and e.get("titulo")]


def _numeros_de_version(valor: Any) -> Optional[tuple[int, ...]]:
    """«2.11.0» (or «v2.11.0») as (2, 11); None when it doesn't start with a version number.

    Trailing zeros are dropped so that «2.11» and «2.11.0» are the same version and compare by commit."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", str(valor or "").strip())
    if not m:
        return None
    numeros = [int(n) for n in m.group(1).split(".")]
    while len(numeros) > 1 and numeros[-1] == 0:
        numeros.pop()
    return tuple(numeros)


def estado_de_version(*, forzar: bool = False) -> dict[str, Any]:
    """Lo que enseña la tarjeta de Diagnóstico.

    `estado` es uno de:
      al_dia        — el commit sellado coincide con el publicado, o esta versión es más nueva que la publicada
                      (una build propia o de dev)
      hay_novedad   — la publicada es más nueva o, con el mismo número de versión, el commit no coincide
      desconocido   — no se puede comparar, y `motivo` dice por qué
    """
    local = version_local()
    datos, error = manifiesto(forzar=forzar)

    remoto = {
        "commit": (datos or {}).get("commit"),
        "commit_corto": ((datos or {}).get("commit") or "")[:7] or None,
        "digest": (datos or {}).get("digest"),
        "publicada": (datos or {}).get("fecha"),
        "notas": (datos or {}).get("notas"),
        "version": (datos or {}).get("version"),
        "novedades": _novedades_en_mi_idioma((datos or {}).get("novedades")),
    }

    if error:
        estado, motivo = "desconocido", error
    elif not local["commit"]:
        estado, motivo = "desconocido", t(
            "Esta build no lleva sellado el commit, así que no hay con qué comparar "
            "(pasa al ejecutar desde el código fuente en vez de desde la imagen).")
    elif not remoto["commit"]:
        estado, motivo = "desconocido", t("El manifiesto no dice qué commit es el último.")
    elif local["commit"] == remoto["commit"]:
        estado, motivo = "al_dia", None
    elif (mia := _numeros_de_version(local["version"])) and (publicada := _numeros_de_version(remoto["version"])) \
            and mia > publicada:
        # Built after the published one: there is nothing newer to pull.
        estado, motivo = "al_dia", None
    else:
        estado, motivo = "hay_novedad", None

    # El digest solo es TUYO si tu commit es el publicado: el manifiesto publica el de la
    # última imagen, y decir que es el tuyo cuando vas por detrás (o por delante) sería mentir.
    return {
        **local,
        "digest": remoto["digest"] if local["commit"] and local["commit"] == remoto["commit"] else None,
        "estado": estado,
        "motivo": motivo,
        "ultima": remoto,
    }
