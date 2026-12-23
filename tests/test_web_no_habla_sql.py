"""La capa web no habla SQL.

Hallazgo 6.2 de la auditoría: había 54 consultas dentro de web/api/, veinte
solo en library.py. El ejemplo redondo era el guardado de nomenclatura: un
INSERT de dieciséis columnas escrito en el controlador HTTP, con seis líneas
de comentario explicando en qué columna escribir y por qué la de al lado era
huérfana. Eso es conocimiento de dominio y estaba en la puerta de entrada.

Un endpoint traduce HTTP a una llamada de servicio y de vuelta. Si además
decide qué se consulta, la misma pregunta acaba contestándose distinto según
si entras por la web o por otro sitio, que es el patrón que motivó toda la
auditoría.
"""
from __future__ import annotations

import io
import pathlib
import re
import tokenize

# All of web/, not just the endpoints: a web service is the same front door. web/services/auth_service.py is the one
# exception on purpose: the `users` table belongs to the web layer (sessions and login), not to the media domain.
WEB = pathlib.Path(__file__).resolve().parents[1] / "emuwarez_uploadrr" / "web"
ALLOWED = {"web/services/auth_service.py"}

_SQL = re.compile(r"\b(SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b", re.I)


def _cadenas(src: str) -> list[str]:
    try:
        return [t.string for t in tokenize.generate_tokens(io.StringIO(src).readline)
                if t.type in (tokenize.STRING, tokenize.FSTRING_MIDDLE)]
    except tokenize.TokenError:
        return [src]


def _ejecuta_sql(src: str) -> bool:
    return ".execute" in src and any(_SQL.search(c) for c in _cadenas(src))


def test_la_guarda_ve_fstrings_y_executemany():
    assert _ejecuta_sql('conn.execute("UPDATE jobs SET a = 1")')
    assert _ejecuta_sql('conn.execute(f"SELECT * FROM {tabla} WHERE id = ?", (i,))')
    assert _ejecuta_sql('conn.executemany("INSERT INTO jobs VALUES (?)", filas)')
    assert not _ejecuta_sql('mensaje = "No se pudo actualizar"')


def test_ningun_endpoint_ejecuta_sql():
    culpables = []
    for f in sorted(WEB.rglob("*.py")):
        rel = f.relative_to(WEB.parent).as_posix()
        if rel not in ALLOWED and _ejecuta_sql(f.read_text()):
            culpables.append(rel)
    assert not culpables, (
        "\nSQL dentro de la capa web:\n  " + "\n  ".join(culpables)
        + "\n\nMueve la consulta a services/ con un nombre que diga qué pregunta,"
          "\ny que el endpoint la llame."
    )
