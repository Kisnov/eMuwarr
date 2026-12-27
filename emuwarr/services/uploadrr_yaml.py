"""Editor por líneas del `data/config.yaml` de Uploadrr.

Estas funciones NO tocan el disco: reciben y devuelven `lines: list[str]`, la
lista de líneas ya leída. Quien lee y escribe el fichero es quien las llama
(`services/uploadrr_config.py` y `upload_execution/config.py`, que escribe el config
de cada subida).

Por qué por líneas y no con un analizador de YAML: el `config.yaml` de la
herramienta lleva comentarios y un orden que hay que respetar, y volver a
volcarlo con un serializador los perdería.

Vivían en `legacy.py` y se movieron aquí el 2026-08-01, invirtiendo la
dependencia: ahora es `legacy` quien las importa de aquí. El servicio que las
usaba ya documentaba que eran puras, que es justo lo que hizo el traslado
seguro.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from ..i18n import t


def _key_pattern(key: str) -> str:
    """The key as YAML allows it, quoted too: a missed one would be written twice, and the last one wins."""
    literal = re.escape(key)
    return rf"""(?:{literal}|'{literal}'|"{literal}")"""


def find_top_block(lines: list[str], key: str) -> tuple[int, int]:
    header = re.compile(rf"^{_key_pattern(key)}\s*:\s*(?:#.*)?$")
    start = -1
    for i, line in enumerate(lines):
        if header.match(line):
            start = i
            break
    if start < 0:
        return -1, -1
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j] and not lines[j].startswith((" ", "\t", "#")) and re.match(r"^[^:#]+\s*:", lines[j]):
            end = j
            break
    return start, end


def get_block_key(lines: list[str], block: str, key: str, indent: int = 2) -> Optional[str]:
    start, end = find_top_block(lines, block)
    if start < 0:
        return None
    pattern = re.compile(rf"^\s{{{indent}}}{_key_pattern(key)}\s*:\s*(.*?)\s*(?:#.*)?$")
    for line in lines[start + 1 : end]:
        m = pattern.match(line)
        if m:
            return m.group(1).strip().strip("\"'")
    return None


def set_block_key(lines: list[str], block: str, key: str, value: str, indent: int = 2) -> str:
    start, end = find_top_block(lines, block)
    entry = " " * indent + f"{key}: {value}"
    if start < 0:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([f"{block}:", entry])
        return f"{block}.{key} creado"

    pattern = re.compile(rf"^\s{{{indent}}}{_key_pattern(key)}\s*:")
    for i in range(start + 1, end):
        if pattern.match(lines[i]):
            lines[i] = entry
            return f"{block}.{key} actualizado"

    lines.insert(start + 1, entry)
    return f"{block}.{key} creado"


def _needs_escapes(value: str) -> bool:
    """YAML folds line breaks in single quotes. Among C0 controls only a tab can stay literal."""
    return any((ord(char) < 32 and char != "\t") or 127 <= ord(char) <= 159 or char in "\u2028\u2029"
               for char in value)


def yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)  # un número que ya lo era no pasa a cadena al reescribirlo
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(yaml_scalar(v) for v in value) + "]"
    value = str(value)
    if _needs_escapes(value):
        # Entre dobles y con escapes; los controles C1 y los separadores Unicode
        # (que json deja tal cual) también, o YAML los leería como salto de línea.
        doble = json.dumps(value, ensure_ascii=False)
        return re.sub("[\x7f-\x9f\u2028\u2029]", lambda m: f"\\u{ord(m.group()):04x}", doble)
    return "'" + value.replace("'", "''") + "'"


def render_inline_mapping(mapping: dict[str, Any]) -> str:
    # Escalares YAML: repr() de Python escapa con `\`, que en una cadena entre
    # comillas simples de YAML es literal (una contraseña con `\` se leía mal).
    return "{" + ", ".join(f"{yaml_scalar(k)}: {yaml_scalar(v)}" for k, v in mapping.items()) + "}"


_SIMPLES = r"'(?:[^']|'')*'"
_DOBLES = r'"(?:[^"\\]|\\.)*"'
_LISTA = r"\[(?:" + _SIMPLES + "|" + _DOBLES + r"|[^\]'\"])*\]"
_CLAVE = _SIMPLES + "|" + _DOBLES + r"|[^,{}:'\"]+"
_VALOR = _SIMPLES + "|" + _DOBLES + "|" + _LISTA + r"|[^,{}]*?"
_PAR = re.compile(r"\s*(" + _CLAVE + r")\s*:\s*(" + _VALOR + r")\s*(?:,|$)")
_ITEM = re.compile(r"\s*(" + _SIMPLES + "|" + _DOBLES + r"|[^,'\"]+?)\s*(?:,|$)")


# Los escapes de las comillas dobles de YAML, que no son los de Python (`\/`, `\_`, `\N`…).
_ESCAPES_YAML = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
    "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}
_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", re.S)


def _decodificar_escapes(cuerpo: str) -> str:
    def uno(m: re.Match) -> str:
        escape = m.group(1)
        if len(escape) > 1:
            try:
                return chr(int(escape[1:], 16))
            except ValueError:
                return m.group(0)
        return _ESCAPES_YAML.get(escape, m.group(0))
    return _ESCAPE.sub(uno, cuerpo)


def _sin_comillas(texto: str) -> Optional[str]:
    """El contenido de un escalar entre comillas; None si no lo está."""
    if len(texto) >= 2 and texto[0] == texto[-1] == "'":
        return texto[1:-1].replace("''", "'")
    if len(texto) >= 2 and texto[0] == texto[-1] == '"':
        return _decodificar_escapes(texto[1:-1])
    return None


def _leer_escalar(texto: str) -> Any:
    texto = texto.strip()
    entrecomillado = _sin_comillas(texto)
    if entrecomillado is not None:
        return entrecomillado
    if texto[:1] == "[" and texto[-1:] == "]":
        lista = _leer_lista(texto[1:-1])
        return texto if lista is None else lista
    # Las palabras que PyYAML (YAML 1.1) lee como booleano: solo en valores.
    if re.fullmatch(r"yes|Yes|YES|true|True|TRUE|on|On|ON", texto):
        return True
    if re.fullmatch(r"no|No|NO|false|False|FALSE|off|Off|OFF", texto):
        return False
    # `none` no: PyYAML lo lee como cadena, y a null Uploadrr podía fallar (`None.strip()`).
    if texto in {"", "~", "null", "Null", "NULL"}:
        return None
    # Solo las formas que PyYAML resuelve como entero: `08` es una cadena, y `0` o `5` no.
    if re.fullmatch(r"[-+]?(?:0|[1-9]\d*)", texto):
        return int(texto)
    if re.fullmatch(r"-?\d+\.\d+", texto):
        return float(texto)
    return texto


def _leer_lista(cuerpo: str) -> Optional[list[Any]]:
    """Los elementos de `[a, b]` (sin anidar), p. ej. automatic_management_paths."""
    cuerpo = cuerpo.strip()
    elementos: list[Any] = []
    pos = 0
    while pos < len(cuerpo):
        elemento = _ITEM.match(cuerpo, pos)
        if not elemento:
            return None
        elementos.append(_leer_escalar(elemento.group(1)))
        pos = elemento.end()
    return elementos


def _leer_mapa_en_linea(cuerpo: str) -> Optional[dict[str, Any]]:
    """Lee `k: v, k: v` con escalares YAML (comillas simples o dobles, o sin
    comillas) y listas de ellos, que es lo que escribe render_inline_mapping y
    lo que trae el config de ejemplo del fork. None si algo no encaja."""
    cuerpo = cuerpo.strip()
    resultado: dict[str, Any] = {}
    pos = 0
    while pos < len(cuerpo):
        par = _PAR.match(cuerpo, pos)
        if not par:
            return None
        clave = par.group(1).strip()
        entrecomillada = _sin_comillas(clave)
        resultado[clave if entrecomillada is None else entrecomillada] = _leer_escalar(par.group(2))
        pos = par.end()
    return resultado


def find_child_block(lines: list[str], top_block: str, child: str, indent: int = 2) -> tuple[int, int]:
    start, end = find_top_block(lines, top_block)
    if start < 0:
        return -1, -1
    pattern = re.compile(rf"^\s{{{indent}}}{_key_pattern(child)}\s*:")
    child_start = -1
    for i in range(start + 1, end):
        if pattern.match(lines[i]):
            child_start = i
            break
    if child_start < 0:
        return -1, -1
    child_end = end
    next_child = re.compile(rf"^\s{{{indent}}}[^\s#][^:]*\s*:")  # un comentario no acaba el bloque
    for j in range(child_start + 1, end):
        if next_child.match(lines[j]):
            child_end = j
            break
    # Los comentarios tras su última clave van con lo que sigue, no con este bloque.
    ultima = max(i for i in range(child_start, child_end) if lines[i].strip() and not lines[i].lstrip().startswith("#"))
    child_end = next((i for i in range(ultima + 1, child_end) if lines[i].lstrip().startswith("#")), child_end)
    return child_start, child_end


_BLOCK_KEY = re.compile(r"\s+(" + _SIMPLES + "|" + _DOBLES + r"|[^\s'\"#:-][^:]*?)\s*:(?:\s+(.*))?$")
_COMMENT_AFTER = re.compile(r"^(" + _SIMPLES + "|" + _DOBLES + "|" + _LISTA + r"|[^'\"\[#].*?|)(?:(?:^|\s+)#.*)?$")


def _block_value(text: str) -> Any:
    m = _COMMENT_AFTER.match(text.strip())
    return _leer_escalar(m.group(1) if m else text)


def _read_block_mapping(lines: list[str]) -> Optional[dict[str, Any]]:
    """A child written with one key per line, lists too. None if anything else is in it, such as a nested mapping."""
    result: dict[str, Any] = {}
    key, indent = "", None
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.match(r"\s+-\s", line)
        if item:
            if not key or not (result[key] is None or isinstance(result[key], list)):
                return None
            result[key] = [*(result[key] or []), _block_value(line[item.end():])]
            continue
        pair, spaces = _BLOCK_KEY.match(line), len(line) - len(line.lstrip())
        if not pair or spaces != (indent or spaces):
            return None
        indent, key = spaces, pair.group(1)
        quoted = _sin_comillas(key)
        key = key if quoted is None else quoted
        result[key] = _block_value(pair.group(2) or "")
    # An empty option takes Uploadrr's default: some of them fail there with a null.
    return {k: v for k, v in result.items() if v is not None}


def get_child_inline_mapping(lines: list[str], top_block: str, child: str, indent: int = 2) -> dict[str, Any]:
    """The options of an existing child, written inline (`child: {...}`) or one per line; {} if there are none or they
    can't be read. Whoever only changes some of them reads it first and gives the merged dict to
    set_child_inline_mapping(), which writes the child whole."""
    start, end = find_child_block(lines, top_block, child, indent=indent)
    if start < 0:
        return {}
    text = " ".join(lines[start:end])
    m = re.match(rf"^\s*{_key_pattern(child)}\s*:\s*(\{{.*\}})\s*(?:#.*)?$", text)
    if m:
        return _leer_mapa_en_linea(m.group(1)[1:-1]) or {}
    if re.match(rf"^\s*{_key_pattern(child)}\s*:\s*(?:#.*)?$", lines[start]):
        return _read_block_mapping(lines[start + 1:end]) or {}
    return {}


def set_child_inline_mapping(lines: list[str], top_block: str, child: str, mapping: dict[str, Any], indent: int = 2) -> str:
    top_start, top_end = find_top_block(lines, top_block)
    entry = " " * indent + f"{child}: {render_inline_mapping(mapping)}"
    if top_start < 0:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend([f"{top_block}:", entry])
        return f"{top_block}.{child} creado"

    child_start, child_end = find_child_block(lines, top_block, child, indent=indent)
    if child_start < 0:
        lines.insert(top_start + 1, entry)
        return f"{top_block}.{child} creado"

    lines[child_start:child_end] = [entry]
    return f"{top_block}.{child} actualizado"


def set_emu_config(lines: list[str], api_key: Optional[str] = None, anon: Optional[bool] = None) -> str:
    return set_tracker_config(lines, "EMU", api_key=api_key, anon=anon)


def set_tracker_config(
    lines: list[str], tracker: str, api_key: Optional[str] = None, anon: Optional[bool] = None
) -> str:
    """TRACKERS.<tracker>.api_key / anon (tracker como lo nombra Uploadrr: EMU, NOBS…).

    ValueError si el bloque tiene otra forma (en una línea, otra sangría): escribir ahí dejaría un YAML que dice otra
    cosa, p. ej. un `anon` repetido del que Uploadrr lee el último."""
    no_se_entiende = ValueError(t(
        "No se entiende la forma de TRACKERS.{tracker} del config.yaml: tiene que ir como en el de ejemplo, "
        "«{tracker}:» con dos espacios delante y sus claves debajo, con cuatro", tracker=tracker))
    if any(re.match(r"^TRACKERS\s*:\s*[^\s#]", line) for line in lines):
        raise no_se_entiende
    trackers_start, trackers_end = find_top_block(lines, "TRACKERS")
    if trackers_start < 0:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("TRACKERS:")
        trackers_start = len(lines) - 1

    emu_start, emu_end = find_child_block(lines, "TRACKERS", tracker, indent=2)
    if emu_start >= 0 and re.match(rf"^\s{{2}}{_key_pattern(tracker)}\s*:\s*[^\s#]", lines[emu_start]):
        raise no_se_entiende
    if emu_start < 0 and any(re.match(rf"^\s+{_key_pattern(tracker)}\s*:", line)
                             for line in lines[trackers_start + 1:trackers_end]):
        raise no_se_entiende  # con otra sangría: insertar otro bloque lo dejaría repetido
    if emu_start >= 0:
        claves = [line for line in lines[emu_start + 1:emu_end] if line.strip() and not line.lstrip().startswith("#")]
        if claves and len(claves[0]) - len(claves[0].lstrip()) != 4:
            raise no_se_entiende
    if emu_start < 0:
        insert_at = trackers_start + 1
        block = [f"  {tracker}:"]
        if api_key is not None:
            block.append(f"    api_key: {yaml_scalar(api_key)}")
        block.append(f"    anon: {yaml_scalar(False if anon is None else anon)}")
        lines[insert_at:insert_at] = block
        return f"TRACKERS.{tracker} creado"

    changed = False
    if api_key is not None:
        rendered = f"    api_key: {yaml_scalar(api_key)}"
        for i in range(emu_start + 1, emu_end):
            if re.match(r"""^\s{4}["']?api_key["']?\s*:""", lines[i]):
                lines[i] = rendered
                changed = True
                break
        if not changed:
            lines.insert(emu_start + 1, rendered)
            emu_end += 1
            changed = True

    if anon is not None:
        rendered = f"    anon: {yaml_scalar(anon)}"
        replaced = False
        for i in range(emu_start + 1, emu_end):
            if re.match(r"""^\s{4}["']?anon["']?\s*:""", lines[i]):
                lines[i] = rendered
                replaced = True
                break
        if not replaced:
            lines.insert(emu_start + 1, rendered)
        changed = True

    return f"TRACKERS.{tracker} actualizado" if changed else f"TRACKERS.{tracker} sin cambios"
