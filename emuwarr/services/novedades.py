"""What's new after an update: the highlights of each release, shown once in a pop-up.

The catalog is written by hand at release time (a few lines per version, not the PR list) and baked into the image, so it
matches the version that is running and needs no network. Texts go through `N_()` and are translated with `t()` when
sent, so they follow the UI language. The last version the user has seen is stored in app_state
(`novedades_vista`); the pop-up lists every catalog version after it, newest first.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from .. import __version__
from ..database import get_state, set_state
from ..i18n import CA, EN, N_, t

CLAVE = "novedades_vista"
# More than this many versions at once (an install left a long time) would be a wall of text.
MAX_VERSIONES = 4

# Newest first. Each entry: (version, [(title, one-line detail), ...]).
CATALOGO: list[tuple[str, list[tuple[str, str]]]] = [
    ("2.13.0", [
        (N_("Tracker principal"),
         N_("Elígelo en Configuración → Subida. Todos los trackers están además en una sola lista.")),
        (N_("Tres temas nuevos"),
         N_("Lavanda, Café y Claro (beta), para elegir en Configuración.")),
        (N_("Cómo va cada subida"),
         N_("El detalle enseña seeders, leechers y descargas en su tracker, también en las subidas que ya tenías.")),
        (N_("Carpetas manuales"),
         N_("Las que están fuera de las rutas permitidas (por defecto /data) ya no se escanean hasta que las añadas en Configuración → Acceso a la biblioteca. No se pierde ningún título.")),
        (N_("Si un tracker desaparece"),
         N_("Figura como cerrado: no se le vuelve a llamar y lo que tenías allí se conserva.")),
        (N_("Más seguridad"),
         N_("Las imágenes de Docker van firmadas, para comprobar su origen, con mejoras de seguridad y arreglos.")),
    ]),
    ("2.12.0", [
        (N_("Pausar un tracker"),
         N_("En Configuración, un tracker en pausa no se lee ni recibe subidas, y no hay que quitarlo ni volver a configurarlo.")),
        (N_("Ningún tracker es obligatorio"),
         N_("La aplicación funciona con cualquiera de ellos, también al instalarla.")),
        (N_("Trackers en inglés"),
         N_("Cada uno recibe el nombre y la descripción que pide su guía, y sigue su propia norma de idioma.")),
        (N_("Una carpeta por tracker"),
         N_("En la carpeta de subidas cada tracker tiene la suya, con enlaces duros que no ocupan más disco.")),
        (N_("Menos fallos"),
         N_("Mejores capturas en vídeo entrelazado u oscuro, la Biblioteca filtra mejor y una subida completada ya no se da por fallida.")),
    ]),
    ("2.11.0", [
        (N_("Interfaz en catalán"),
         N_("Elige el idioma en Ajustes: castellano, inglés o catalán.")),
        (N_("Subir también a otros trackers"),
         N_("En Subidas, la vista «Subidas hechas fuera» lleva cada subida a otros trackers con el mismo fichero.")),
        (N_("Avisos de tus subidas"),
         N_("Te avisa cuando el tracker aprueba una subida o la quita, y si qBittorrent no ve la carpeta de subidas.")),
        (N_("Resumen más claro"),
         N_("Antes de subir ves qué incumple cada tracker y puedes revisar el nombre y la descripción de cada uno.")),
        (N_("Menos fallos"),
         N_("Nombres rehechos sin MediaInfo, capturas de archivos enlazados y una subida ya publicada no se reintenta.")),
    ]),
    ("2.10.0", [
        (N_("Carpeta de entrada"),
         N_("Prepara lo nuevo y avisa cuando está listo para subir.")),
        (N_("Novedades al actualizar"),
         N_("Esta ventana: la primera vez que abres la web tras actualizar, te cuenta qué ha cambiado.")),
        (N_("Subir a otros trackers lo subido fuera"),
         N_("En «Subidas hechas fuera» marcas las que quieras y se suben a otros trackers con el mismo fichero, en un lote.")),
        (N_("Aviso de capturas que ya no cargan"),
         N_("Una tarea semanal te avisa de las capturas de subidas antiguas que han dejado de funcionar.")),
        (N_("Menos fallos"),
         N_("Las tareas sin nada que hacer ya no se ejecutan, el Panel no falla con el perfil de algunos trackers e Ideas muestra el grupo de release de las temporadas.")),
    ]),
    ("2.9.0", [
        (N_("Asistente de IA opcional"),
         N_("Sugiere el título de los ficheros difíciles de las carpetas manuales.")),
        (N_("Avisos de peticiones con enlace para subir"),
         N_("En Discord y Telegram, y también en un resumen diario.")),
        (N_("Servidor MCP"),
         N_("Pregúntale a una IA por tu biblioteca, tus peticiones y tus subidas.")),
    ]),
]


def _clave_de_version(v: str) -> tuple[int, ...]:
    """«2.9.0» -> (2, 9, 0); a suffix such as «rc1» is ignored (leading digits of each part)."""
    partes = []
    for p in v.split("."):
        digitos = re.match(r"\d+", p)
        partes.append(int(digitos[0]) if digitos else 0)
    return tuple(partes)


def marcar_vista(conn: sqlite3.Connection, version: str | None = None) -> None:
    set_state(conn, CLAVE, version or __version__)


def estado(conn: sqlite3.Connection) -> dict[str, Any]:
    """`pendiente` is true when the user has not seen the entries of the running version yet."""
    vista = get_state(conn, CLAVE)
    actual = _clave_de_version(__version__)
    versiones = [
        _version_traducida(v, entradas)
        for v, entradas in CATALOGO
        if _clave_de_version(v) <= actual and (vista is None or _clave_de_version(v) > _clave_de_version(vista))
    ][:MAX_VERSIONES]
    return {"version": __version__, "pendiente": bool(versiones), "versiones": versiones}


def historial() -> list[dict[str, Any]]:
    """Every catalog version up to the running one (newest first), in the UI language: the permanent view."""
    actual = _clave_de_version(__version__)
    return [_version_traducida(v, entradas) for v, entradas in CATALOGO if _clave_de_version(v) <= actual]


def _version_traducida(v: str, entradas: list[tuple[str, str]]) -> dict[str, Any]:
    return {"version": v, "entradas": [{"titulo": t(titulo), "detalle": t(detalle)} for titulo, detalle in entradas]}


def para_manifiesto(version: str) -> dict[str, list[dict[str, str]]]:
    """The highlights of one version in every language, for the public version manifest (empty: no entry).

    A running install only knows its own catalog, so it reads a newer version's highlights from there."""
    for v, entradas in CATALOGO:
        if v == version:
            return {
                "es": [{"titulo": titulo, "detalle": detalle} for titulo, detalle in entradas],
                **{lang: [{"titulo": d.get(titulo, titulo), "detalle": d.get(detalle, detalle)} for titulo, detalle in entradas]
                   for lang, d in (("en", EN), ("ca", CA))},
            }
    return {}
