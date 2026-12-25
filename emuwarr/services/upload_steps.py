"""Los pasos con nombre de una subida, y desde cuál se puede reanudar un reintento.

Una subida pasa por cuatro pasos. Cada uno corresponde a una o varias fases
(`upload_jobs.stage`) que ya escribe el pipeline; este módulo solo les pone
nombre y decide en cuál estaba una subida y cuál toca rehacer.

    nomenclatura   comprobar el fichero y los requisitos, y poner el nombre de eMuwarez
    preparacion    pistas, título interno y enlace en la carpeta de subidas (lo caro)
    verificacion   comprobar de nuevo ya con el fichero final, y lanzar Uploadrr
    subida         Uploadrr: capturas, torrent, qBittorrent y el tracker

Un reintento crea siempre un trabajo nuevo. Si el anterior se paró cuando ya
había terminado la preparación de los ficheros, el nuevo puede reutilizarla
(upload_queue._motivo_no_reutilizable decide si sigue valiendo en disco) y lanza
Uploadrr con `--resume`, que reutiliza las capturas y el torrent que dejó
hechos. Si se paró antes, o se pide empezar de cero, rehace todo como siempre.

Dentro del paso `subida`, Uploadrr dice qué va terminando con una línea fija
por paso (`Step done: screenshots`, `Step done: torrent`) y la ficha del torrent
(`Torrent URL:`) cierra la subida al tracker. Es el contrato con Uploadrr:
se cambia en los dos repositorios a la vez.

Del paquete solo importa i18n: lo usan la cola y la API.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from ..i18n import N_, t

NOMENCLATURE = "nomenclatura"
PREPARATION = "preparacion"
VERIFICATION = "verificacion"
UPLOAD = "subida"

# (clave, nombre que ve el usuario, fases del pipeline que cubre), en orden.
STEPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (NOMENCLATURE, N_("Comprobar y poner el nombre"), ("nomenclature",)),
    (PREPARATION, N_("Preparar los ficheros"), ("remux",)),
    (VERIFICATION, N_("Verificar antes de subir"), ("verificacion_presubida", "preflight")),
    (UPLOAD, N_("Subir con Uploadrr"), ("config_staging", "running", "finalizing")),
)

# Lo que Uploadrr va dando por hecho dentro del paso `subida`, en orden: (clave, nombre que ve el usuario).
# `screenshots` y `torrent` los dice él con `Step done: <clave>`; `tracker` es su línea `Torrent URL:`. El nombre de
# `tracker` es el de eMuwarez; el de una subida a otro tracker lo pone upload_substeps.
SUBSTEPS: tuple[tuple[str, str], ...] = (
    ("screenshots", N_("Capturas")),
    ("torrent", N_("Torrent")),
    ("tracker", N_("Subida a eMuwarez")),
)
SUBSTEP_NAMES = dict(SUBSTEPS)
# Los que un reintento puede reutilizar: el tracker no (volver a subir sería un duplicado).
REUSABLE_SUBSTEPS = ("screenshots", "torrent")

_STEP_DONE_LINE = re.compile(r"^Step done: (screenshots|torrent)\s*$")
_TORRENT_URL_LINE = re.compile(r"^Torrent URL: \S+\s*$")

KEYS = tuple(key for key, _n, _f in STEPS)
NAMES = {key: name for key, name, _f in STEPS}

# Estados de cada paso que enseña la interfaz.
DONE, IN_PROGRESS, FAILED, CANCELLED, PENDING = "hecho", "en_curso", "fallido", "cancelado", "pendiente"


def phase_index(phase: Optional[str]) -> Optional[int]:
    """El paso (su posición en PASOS) al que pertenece una fase del pipeline, o None."""
    for i, (_c, _n, phases) in enumerate(STEPS):
        if phase in phases:
            return i
    return None


def substep_from_line(line: str) -> Optional[str]:
    """El subpaso (SUBPASOS) que una línea de la salida de Uploadrr da por terminado, o None."""
    line = (line or "").strip()
    m = _STEP_DONE_LINE.match(line)
    if m:
        return m.group(1)
    return "tracker" if _TORRENT_URL_LINE.match(line) else None


def read_substeps(raw: Optional[str]) -> list[str]:
    """Los subpasos hechos que guarda `upload_jobs.pasos_uploadrr_json`, en el orden de SUBPASOS; [] si no hay o está roto."""
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    if not isinstance(value, list):
        return []
    return [key for key, _n in SUBSTEPS if key in value]


def upload_substeps(status: Optional[str], raw: Optional[str], tracker: str = "eMuwarez") -> list[dict]:
    """Los subpasos de «Subir con Uploadrr» con su estado, o [] si no hay nada que enseñar. `tracker`: el nombre del
    tracker de la subida («Subida a N.O.B.S»).

    Una subida completada los tiene todos hechos (exit 0 solo si se subió algo). Las demás,
    los que Uploadrr dijo que terminó; sin ninguno apuntado (subidas de antes, o que
    no llegaron a lanzarlo) no se enseña nada."""
    done_steps = [c for c, _n in SUBSTEPS] if status == "completed" else read_substeps(raw)
    if not done_steps:
        return []
    return [{"clave": c, "nombre": t("Subida a {tracker}", tracker=tracker) if c == "tracker" else t(n),
             "hecho": c in done_steps}
            for c, n in SUBSTEPS]


def substeps_it_would_reuse(status: Optional[str], stopped_stage: Optional[str], raw: Optional[str]) -> list[str]:
    """Los nombres de lo que un reintento de esta subida no repetiría dentro de Uploadrr (capturas, torrent),
    o [] si el reintento no puede reanudar o no había nada hecho."""
    if resume_from(status, stopped_stage) is None:
        return []
    done_steps = read_substeps(raw)
    # Con la ficha ya en eMuwarez no se reanuda nada: reintentar chocaría con el duplicado.
    if "tracker" in done_steps:
        return []
    return [t(SUBSTEP_NAMES[c]) for c in REUSABLE_SUBSTEPS if c in done_steps]


def uploadrr_can_resume(status: Optional[str], stopped_stage: Optional[str], raw: Optional[str]) -> bool:
    """Si el reintento de esta subida puede lanzar Uploadrr con `--resume`.

    El `tmp/<nombre>` de Uploadrr es del último trabajo que lo lanzó. Solo vale para unos ficheros preparados
    si fue el propio trabajo anterior quien lo lanzó (se paró dentro del paso `subida`): uno que falló antes, en la
    verificación, no lo tocó, y lo que haya ahí es de una preparación más vieja que quizá ya no es esta. Y con la
    ficha ya en eMuwarez no se reanuda nada: chocaría con el duplicado."""
    if resume_from(status, stopped_stage) is None:
        return False
    if phase_index(stopped_stage) != KEYS.index(UPLOAD):
        return False
    return "tracker" not in read_substeps(raw)


def steps_for_upload(status: Optional[str], stage: Optional[str], stopped_stage: Optional[str],
                     uploadrr_steps: Optional[str] = None, tracker: str = "eMuwarez") -> list[dict]:
    """La lista de pasos con su estado, para enseñar en el detalle de una subida.

    - completada: todos hechos.
    - fallida o cancelada: los anteriores al paso donde se paró, hechos; ese, fallido o
      cancelado; el resto, pendientes. Si no se sabe dónde (subidas de antes de que se
      apuntara, o paradas antes de empezar) todos quedan pendientes.
    - en marcha: según la fase actual.
    """
    if status == "completed":
        position, current_state = len(STEPS), None
    elif status in ("failed", "cancelled"):
        i = phase_index(stopped_stage)
        position, current_state = (i if i is not None else -1), (FAILED if status == "failed" else CANCELLED)
    # `ready` es el trabajo en la verificación previa: _populate_ready lo deja así justo antes de lanzar Uploadrr.
    elif status in ("ready", "staging", "preparing", "running"):
        i = phase_index(stage)
        position, current_state = (i if i is not None else -1), IN_PROGRESS
    else:
        position, current_state = -1, None

    steps = []
    for i, (key, name, _f) in enumerate(STEPS):
        if i < position:
            state = DONE
        elif i == position and current_state:
            state = current_state
        else:
            state = PENDING
        step = {"clave": key, "nombre": t(name), "estado": state}
        if key == UPLOAD:
            step["subpasos"] = upload_substeps(status, uploadrr_steps, tracker)
        steps.append(step)
    return steps


def resume_from(status: Optional[str], stopped_stage: Optional[str]) -> Optional[str]:
    """Desde qué paso reintentaría una subida fallida o cancelada, o None si no se puede
    reanudar (volvería a empezar por el principio).

    Solo se reanuda si la preparación de los ficheros ya estaba hecha: la cosa cara que
    no merece repetirse. Desde ahí, el reintento arranca en la verificación previa.
    """
    if status not in ("failed", "cancelled"):
        return None
    i = phase_index(stopped_stage)
    if i is not None and i > KEYS.index(PREPARATION):
        return VERIFICATION
    return None


__all__ = [
    "STEPS", "KEYS", "NAMES", "NOMENCLATURE", "PREPARATION", "VERIFICATION", "UPLOAD",
    "DONE", "IN_PROGRESS", "FAILED", "CANCELLED", "PENDING",
    "SUBSTEPS", "SUBSTEP_NAMES", "REUSABLE_SUBSTEPS",
    "phase_index", "steps_for_upload", "resume_from",
    "uploadrr_can_resume", "substep_from_line", "read_substeps", "upload_substeps", "substeps_it_would_reuse",
]
