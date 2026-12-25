"""What is kept of a stream of Uploadrr's output: it can print whatever a tracker answers, however long."""
from __future__ import annotations

from collections import deque
from typing import Iterator, TextIO

from ..upload_result_parser import extract_torrent_url, season_pack_warning, tipo_de_motivo

MAX_LINEA = 8000  # characters
_LECTURA = 64 * 1024
PRIMERAS = 10_000
PRIMERAS_CARACTERES = 5_000_000
ULTIMAS = 500
_DE_RESULTADO = 50
_MOTIVOS = 50


def lineas(stream: TextIO) -> Iterator[tuple[str, bool]]:
    """(line, whether it was cut) for each line of `stream`, up to _LECTURA characters. The rest is read and dropped."""
    while linea := stream.readline(_LECTURA):
        resto, cortada = linea, False
        while resto and not resto.endswith("\n"):
            resto = stream.readline(_LECTURA)
            cortada = cortada or bool(resto.rstrip("\n"))
        yield linea.rstrip("\n"), cortada


class Salida:
    """The first lines, the last ones and, of those in between, the ones the result and the reason of a failure are
    read from."""

    def __init__(self) -> None:
        self._primeras: list[str] = []
        self._de_resultado: list[str] = []
        # Apart, as a verdict wins over any number of errors.
        self._motivos: dict[str, deque[str]] = {tipo: deque(maxlen=_MOTIVOS) for tipo in ("veredicto", "error")}
        self._ultimas: deque[str] = deque()
        self._caracteres = 0
        self._tras_las_primeras = 0

    def guardar(self, linea: str) -> bool:
        """Whether the line goes to the log now; if not, it does at the end, if it was not left out."""
        linea = linea[:MAX_LINEA]
        if not self._tras_las_primeras and len(self._primeras) < PRIMERAS and self._caracteres < PRIMERAS_CARACTERES:
            self._primeras.append(linea)
            self._caracteres += len(linea)
            return True
        if len(self._de_resultado) < _DE_RESULTADO and (extract_torrent_url(linea) or season_pack_warning(linea)):
            self._de_resultado.append(linea)
            return True
        self._tras_las_primeras += 1
        self._ultimas.append(linea)
        if len(self._ultimas) > ULTIMAS:
            omitida = self._ultimas.popleft()
            if tipo := tipo_de_motivo(omitida):
                self._motivos[tipo].append(omitida)
        return False

    def ultimas(self) -> tuple[int, list[str]]:
        """(how many lines were left out, the reasons and the last ones, not logged yet)."""
        ultimas = [*self._motivos["error"].copy(), *self._motivos["veredicto"].copy(), *self._ultimas.copy()]
        return self._tras_las_primeras - len(ultimas), ultimas

    def todas(self) -> list[str]:
        return [*self._primeras, *self._de_resultado, *self.ultimas()[1]]
