"""Compatibility engine for matching EMU requests to local library items.

Priority order for ranking:
  1. Compatible + Disponible + Nomenclatura correcta
  2. Compatible + Disponible + Nomenclatura no adaptada
  3. Compatible + not available
  4. Parcial (one mismatch)
  5. No compatible (multiple mismatches)
  6. Sin coincidencia / Llena
"""
from __future__ import annotations

import functools
import json
import re
import unicodedata
from typing import Optional

from ..i18n import t
from ..integrations import emu
from .trackers import EMU, TRACKERS

# Pixel height ranks — higher is better
_RESOLUTION_RANK: dict[str, int] = {
    "480p": 480, "480i": 480, "480": 480,
    "540p": 540, "540": 540,
    "576p": 576, "576i": 576, "576": 576,
    "720p": 720, "720i": 720, "720": 720,
    "1080p": 1080, "1080i": 1080, "1080": 1080,
    "1440p": 1440, "1440": 1440,
    "2160p": 2160, "4k": 2160, "uhd": 2160, "2160": 2160,
    "8k": 4320, "4320p": 4320,
}

# Source quality ranks — higher is better
_SOURCE_CANONICAL: dict[str, str] = {
    "bluray": "bluray", "blu-ray": "bluray", "blu ray": "bluray",
    "bdrip": "bdrip", "bd rip": "bdrip",
    # MicroHD: a small Blu-ray encode, ranked with BDRip.
    "mhd": "mhd", "microhd": "mhd",
    "bdremux": "bdremux", "bd remux": "bdremux",
    "webdl": "webdl", "web-dl": "webdl", "web dl": "webdl",
    "webrip": "webrip", "web rip": "webrip", "web-rip": "webrip",
    "web": "web",
    "hdtv": "hdtv", "hd tv": "hdtv",
    "dvdrip": "dvdrip", "dvd rip": "dvdrip", "dvd": "dvd",
    "cam": "cam", "ts": "ts", "tc": "tc",
    "hdcam": "hdcam",
    # Tipos de las peticiones de eMuwarez y fuentes de la nomenclatura (source_assistant.EMU_SOURCES).
    "remux": "bdremux", "encode": "bluray",
    "fulldisc": "fulldisc", "fullbluray": "fulldisc",
    "fdvd": "dvd", "sd": "dvd",
}

_SOURCE_RANK: dict[str, int] = {
    "fulldisc": 105,
    "bdremux": 100,
    "bluray": 95,
    "bdrip": 85,
    "mhd": 85,
    "webdl": 80,
    "web": 75,
    "webrip": 70,
    "hdtv": 60,
    "dvdrip": 50,
    "dvd": 45,
    "hdcam": 20,
    "cam": 10,
    "ts": 12,
    "tc": 11,
}


def normalize_title(value: str | None) -> str:
    """Strip accents, casefold, keep only alphanumeric tokens, collapse whitespace."""
    if not value:
        return ""
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def compact_title(value: str | None) -> str:
    """Remove articles and all whitespace — for fuzzy identity checks."""
    t = normalize_title(value)
    for art in ("the ", "a ", "an ", "el ", "la ", "los ", "las ", "un ", "una "):
        if t.startswith(art):
            t = t[len(art):]
            break
    return re.sub(r"\s+", "", t)


def parse_resolution(value: str | None) -> Optional[int]:
    """Return pixel height or None if unrecognised."""
    if not value:
        return None
    key = value.strip().lower().replace(" ", "")
    return _RESOLUTION_RANK.get(key)


def parse_source(value: str | None) -> Optional[str]:
    """Return canonical source key or None."""
    if not value:
        return None
    key = value.strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    return _SOURCE_CANONICAL.get(key)


def _no_restriction(value: str | None) -> bool:
    return not value or value.strip().lower() in (
        "any", "cualquiera", "todos", "all", "none", ""
    )


def compare_resolution(requested: str | None, local: str | None) -> Optional[bool]:
    """
    None  = no restriction (request is 'any')
    True  = local satisfies request (>= requested)
    False = local does NOT satisfy request
    """
    if _no_restriction(requested):
        return None
    req_rank = parse_resolution(requested)
    if req_rank is None:
        return None
    loc_rank = parse_resolution(local)
    if loc_rank is None:
        return False
    return loc_rank >= req_rank


def compare_source(requested: str | None, local: str | None) -> Optional[bool]:
    """
    None  = no restriction
    True  = local meets or exceeds requested source quality
    False = local does not meet quality requirement
    """
    if _no_restriction(requested):
        return None
    req_can = parse_source(requested)
    if req_can is None:
        return None
    loc_can = parse_source(local)
    if loc_can is None:
        return False
    req_rank = _SOURCE_RANK.get(req_can, 0)
    loc_rank = _SOURCE_RANK.get(loc_can, 0)
    return loc_rank >= req_rank


def _peor(valores, rango) -> Optional[str]:
    valores = list(valores)
    if not valores or any(rango(v) is None for v in valores):
        return None
    return min(valores, key=rango)


def peor_resolucion(valores) -> Optional[str]:
    """La resolución más baja: si esa cumple lo pedido, cumplen todas. None si no hay valores o alguno no se reconoce."""
    return _peor(valores, parse_resolution)


def peor_source(valores) -> Optional[str]:
    """Lo mismo que peor_resolucion con la fuente (remux > bluray > web-dl > ...)."""
    return _peor(valores, lambda v: _SOURCE_RANK.get(parse_source(v)))


def _word_overlap(w1: frozenset[str], w2: frozenset[str]) -> float:
    if not w1 or not w2:
        return 0.0
    return len(w1 & w2) / max(len(w1), len(w2))


@functools.lru_cache(maxsize=65536)
def _titulos(value: str | None) -> tuple[str, str, frozenset[str]]:
    """Título normalizado, compacto y sus palabras; en caché porque cada petición recorre toda la biblioteca."""
    norm = normalize_title(value)
    return norm, compact_title(value), frozenset(norm.split())


# Las temporadas y los capítulos son de su serie.
TIPO_DE_FILA: dict[str, str] = {"movie": "movie", "series": "series", "season": "series", "episode": "series"}


def tipo_de_peticion(category: str | None, tracker: str = EMU.id, scope: str | None = None) -> Optional[str]:
    """Prefer the tracker's own categories. Older requests can carry labels missing from its current file."""
    if scope in ("season", "episode"):
        return "series"
    site = TRACKERS.get(tracker)
    if site and category:
        if category in emu.categorias_de_serie([site.uploadrr]):
            return "series"
        if category in emu.categorias_de_pelicula([site.uploadrr]):
            return "movie"
    c = (category or "").lower()
    if "serie" in c or "tv" in c or "show" in c:
        return "series"
    if "docu" in c:
        return None
    if "pel" in c or "movie" in c or "film" in c:
        return "movie"
    return None


@functools.lru_cache(maxsize=4096)
def _titulo_unicode(value: str | None) -> str:
    """The title as written (NFKC, casefolded), keeping only letters, marks and digits of any script."""
    if not value:
        return ""
    return "".join(ch for ch in unicodedata.normalize("NFKC", value).casefold()
                   if unicodedata.category(ch)[0] in "LMN")


@functools.lru_cache(maxsize=4096)
def _pierde_letras(value: str | None) -> bool:
    """Whether normalize_title drops any of the title's letters: one outside a-z once accents are stripped (Cyrillic,
    kana, ø…). «Amélie» keeps them all (é is e plus an accent)."""
    if not value:
        return False
    sin_acentos = "".join(ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch))
    return any(ch.isalpha() and not ("a" <= ch <= "z") for ch in sin_acentos.casefold())


def _comparar_titulos(req_title: str | None, req_norm: str, req_compact: str, req_words: frozenset,
                      item: dict) -> tuple[bool, float]:
    """(¿mismo título?, parecido por palabras) entre el de la petición y el de una fila de la biblioteca."""
    norm, compact, words = _titulos(item.get("title"))
    if (not req_norm and not norm) or _pierde_letras(req_title) or _pierde_letras(item.get("title")):
        # Normalising keeps only a-z and 0-9, so a title in another script (Japanese, Russian…) keeps only its digits
        # or nothing: «Брат 2» and «Сестры 2» would both be «2». Compare them as written instead, whole titles only
        # (no word overlap), and two empty ones are not the same title.
        req_unicode = _titulo_unicode(req_title)
        return bool(req_unicode and req_unicode == _titulo_unicode(item.get("title"))), 0.0
    same = bool((req_compact and req_compact == compact) or (req_norm and req_norm == norm))
    return same, _word_overlap(req_words, words)


def match_request_to_library(
    req: dict,
    library: list[dict],
) -> list[dict]:
    """
    Find library items that could satisfy this request.

    Returns list of dicts sorted by confidence desc:
      {item, id_match, title_match, confidence}
    """
    results: list[dict] = []
    req_tmdb = str(req.get("tmdb_id") or "").strip()
    req_imdb = str(req.get("imdb_id") or "").strip()
    req_tvdb = str(req.get("tvdb_id") or "").strip()
    # Una petición de temporada o capítulo es de serie aunque la categoría no lo diga (documentales).
    req_tipo = tipo_de_peticion(req.get("category"), req.get("tracker") or EMU.id, req.get("req_scope"))
    req_title = req.get("title")
    req_title_norm, req_title_compact, req_words = _titulos(req_title)

    for item in library:
        # A los capítulos se llega desde su serie y una temporada solo vale si es la pedida (todas llevan el tmdb
        # de la serie). Y TMDb numera aparte películas y series: un mismo id no hace que una película atienda una
        # petición de serie.
        tipo = item.get("item_type")
        if tipo == "episode" or (tipo == "season" and item.get("season_number") != req.get("req_season")):
            continue
        if req_tipo and tipo and TIPO_DE_FILA.get(tipo) != req_tipo:
            continue

        id_match = False
        title_match = False
        confidence = 0.0

        itm_tmdb = str(item.get("tmdb_id") or "").strip()
        itm_imdb = str(item.get("imdb_id") or "").strip()
        itm_tvdb = str(item.get("tvdb_id") or "").strip()

        if (req_tmdb and itm_tmdb and req_tmdb != itm_tmdb) or (req_imdb and itm_imdb and req_imdb != itm_imdb):
            # Con un id distinto es otro contenido aunque el otro id o el título coincidan (Dune de 1984 y la de 2021).
            continue
        if req_tmdb and itm_tmdb:
            # TMDb numera aparte películas y series. Una petición de documental no dice de cuál habla, y su
            # tmdb solo vale si el IMDb o el título lo confirman: el id 1399 es una película y es una serie.
            if req_tipo is None and not (req_imdb and itm_imdb):
                same_title, sim = _comparar_titulos(req_title, req_title_norm, req_title_compact, req_words, item)
                if not (same_title or sim >= 0.75):
                    continue
            id_match = True
            confidence = 1.0
        elif req_imdb and itm_imdb:
            id_match = True
            confidence = 0.95
        elif req_tvdb and itm_tvdb and req_tvdb == itm_tvdb:
            id_match = True
            confidence = 0.95
        elif not (req_tvdb and itm_tvdb):
            # Con dos tvdb distintos son otras series aunque se llamen igual (Shameless UK y US): no hay cruce por título.
            same_title, sim = _comparar_titulos(req_title, req_title_norm, req_title_compact, req_words, item)
            if same_title:
                title_match = True
                confidence = 0.90
            elif sim >= 0.75:
                title_match = True
                confidence = 0.55 + sim * 0.35

        if confidence > 0:
            results.append({
                "item": item,
                "id_match": id_match,
                "title_match": title_match,
                "confidence": confidence,
            })

    # A igual confianza, la serie antes que su temporada: desde la serie se llega a lo pedido.
    results.sort(key=lambda x: (-x["confidence"], x["item"].get("item_type") == "season"))
    return results


# Local statuses that mean the file is actually present (can fulfil a request).
_AVAILABLE_LOCAL_STATUS = {"Disponible", "Subido", "Subiendo", "Parcial"}


def _item_available(item: dict) -> bool:
    return (item.get("local_status") or "") in _AVAILABLE_LOCAL_STATUS


def emu_override_status(emu_status: str | None) -> Optional[str]:
    """eMuwarez request states that override any library-compatibility verdict
    (Reclamado/Pendiente/Llena) — these describe the request's own fulfillment
    state on the tracker and hold regardless of whether your library has a
    matching item at all, so this is checked independently of any (request,
    library_item) pairing, not just inside classify_request_match()."""
    status_text = str(emu_status or "").lower()
    if "reclam" in status_text or "claim" in status_text:
        return "Reclamado"
    if "pend" in status_text or "pending" in status_text:
        return "Pendiente"
    if "sin llen" in status_text or "unfilled" in status_text or "open" in status_text or "abiert" in status_text:
        # "Sin llenar" = petición abierta. Se comprueba ANTES de "Llena" porque
        # "llenar" contiene la subcadena "llena" y daría un falso positivo.
        return None
    if "lleno" in status_text or "llena" in status_text or "filled" in status_text or status_text == "1":
        return "Llena"
    return None


def reclamante(req: dict) -> Optional[str]:
    """Quién tiene reclamada la petición según eMuwarez (`claimed_by` del raw_json), en minúsculas. None si no se
    sabe: la fila no lo trae (falta cuando es nulo) o es un id numérico, que no se puede comparar con un usuario."""
    try:
        raw = json.loads(req.get("raw_json") or "{}")
    except (TypeError, ValueError):
        return None
    quien = raw.get("claimed_by") if isinstance(raw, dict) else None
    if isinstance(quien, dict):
        quien = quien.get("username") or quien.get("name")
    return quien.strip().lower() if isinstance(quien, str) and quien.strip() else None


def usuario_en(mi_usuario: "dict[str, str] | str | None", req: dict) -> str:
    """Tu usuario en el tracker de la petición, en minúsculas; vacío si no se sabe. `mi_usuario`: el de cada tracker
    por su id (requests.mis_usuarios); un texto suelto es el de eMuwarez, que no dice quién eres en otro tracker."""
    tracker = req.get("tracker") or EMU.id
    if isinstance(mi_usuario, dict):
        mi_usuario = mi_usuario.get(tracker)
    elif tracker != EMU.id:
        mi_usuario = None
    return (mi_usuario or "").strip().lower()


def reclamada_por(req: dict, mi_usuario: "dict[str, str] | str | None") -> Optional[str]:
    """«ti», «otro» o «desconocido» si la petición está reclamada en su tracker; None si no lo está. Sin saber quién
    la reclamó (o sin saber quién eres allí) cuenta como desconocida. `mi_usuario`: ver usuario_en."""
    if emu_override_status(req.get("emu_status")) != "Reclamado":
        return None
    quien, yo = reclamante(req), usuario_en(mi_usuario, req)
    if quien is None or not yo:
        return "desconocido"
    return "ti" if quien == yo else "otro"


def estado_emu_de(req: dict, mi_usuario: "dict[str, str] | str | None") -> Optional[str]:
    """emu_override_status de esta petición para ti: la que has reclamado tú no te impide subirla."""
    return None if reclamada_por(req, mi_usuario) == "ti" else emu_override_status(req.get("emu_status"))


def classify_request_match(
    req: dict,
    item: dict,
    *,
    id_match: bool = False,
    title_match: bool = False,
    base_confidence: float = 0.90,
    mi_usuario: "dict[str, str] | str | None" = None,
) -> dict:
    """
    Given a matched (request, library_item) pair, classify compatibility.

    Returns dict:
      status: Compatible | Parcial | No compatible | Llena
      confidence: float
      resolution_match: bool|None
      source_match: bool|None
      id_match: bool
      title_match: bool
      reasons: list[str]
    """
    req_res = req.get("requested_resolution")
    req_src = req.get("requested_source")
    local_res = item.get("resolution")
    local_src = item.get("source")

    res_match = compare_resolution(req_res, local_res)
    src_match = compare_source(req_src, local_src)

    reasons: list[str] = []
    if id_match:
        reasons.append(t("Coincidencia por ID (TMDb/IMDb)"))
    elif title_match:
        reasons.append(t("Coincidencia por título"))

    if res_match is None:
        reasons.append(t("Sin restricción de resolución"))
    elif res_match:
        reasons.append(t("Resolución satisface: local={local} ≥ pedido={pedido}", local=local_res or t("N/D"), pedido=req_res or t("N/D")))
    else:
        reasons.append(t("Resolución no satisface: local={local} < pedido={pedido}", local=local_res or t("N/D"), pedido=req_res or t("N/D")))

    if src_match is None:
        reasons.append(t("Sin restricción de source"))
    elif src_match:
        reasons.append(t("Source satisface: local={local} ≥ pedido={pedido}", local=local_src or t("N/D"), pedido=req_src or t("N/D")))
    else:
        reasons.append(t("Source no satisface: local={local} < pedido={pedido}", local=local_src or t("N/D"), pedido=req_src or t("N/D")))

    # eMuwarez request states that override the library-compatibility verdict:
    # if the request is claimed/pending/filled on the tracker, that status wins
    # (you can't act on it regardless of what your library holds).
    emu_state = estado_emu_de(req, mi_usuario)
    if emu_state:
        return {
            "status": emu_state,
            "confidence": base_confidence,
            "resolution_match": None if res_match is None else bool(res_match),
            "source_match": None if src_match is None else bool(src_match),
            "id_match": id_match,
            "title_match": title_match,
            "reasons": reasons,
        }

    res_fails = res_match is False
    src_fails = src_match is False

    if not res_fails and not src_fails:
        status = "Compatible"
        confidence = base_confidence
    elif res_fails and src_fails:
        status = "No compatible"
        confidence = base_confidence * 0.30
    else:
        status = "Parcial"
        confidence = base_confidence * 0.60

    # A spec-compatible match whose file isn't actually on disk (Faltante, en
    # cola, error…) can't fulfil the request — surface it as "No disponible" so
    # it doesn't pollute the "Compatible" filter, while still telling you the
    # library has an entry for it (worth re-downloading).
    if status == "Compatible" and not _item_available(item):
        status = "No disponible"

    return {
        "status": status,
        "confidence": confidence,
        "resolution_match": None if res_match is None else bool(res_match),
        "source_match": None if src_match is None else bool(src_match),
        "id_match": id_match,
        "title_match": title_match,
        "reasons": reasons,
    }


def rank_request_matches(matches: list[dict]) -> list[dict]:
    """
    Sort enriched request dicts by compatibility priority.

    Each dict must have: compatibility_status, library_item (optional).
    """
    _STATUS = {"Compatible": 0, "No disponible": 1, "Parcial": 2, "No compatible": 3,
               "Pendiente": 4, "Reclamado": 5, "Llena": 6}
    # "Parcial" here is a series/season rollup local_status (some but not
    # all children available) — explicit entry documenting it ranks at the
    # same default as everything else not fully available/uploaded, rather
    # than leaving it an unexplained gap.
    _LOCAL = {"Disponible": 0, "Subido": 1, "Parcial": 2}
    _NOMEN = {"Correcta": 0, "No adaptada": 1, "N/A": 2}

    def _key(m: dict) -> tuple:
        s = _STATUS.get(m.get("compatibility_status", ""), 5)
        lib = m.get("library_item") or {}
        l = _LOCAL.get(lib.get("local_status", ""), 2)
        n = _NOMEN.get(lib.get("nomenclature_status", ""), 2)
        c = -(m.get("compatibility_confidence") or 0.0)
        return (s, l, n, c)

    return sorted(matches, key=_key)


__all__ = [
    "normalize_title", "compact_title",
    "parse_resolution", "parse_source",
    "compare_resolution", "compare_source",
    "match_request_to_library", "classify_request_match",
    "rank_request_matches", "tipo_de_peticion", "TIPO_DE_FILA", "peor_resolucion", "peor_source",
    "reclamante", "reclamada_por", "estado_emu_de",
]
