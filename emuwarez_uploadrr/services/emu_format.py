"""eMuwarez naming spec formatters.

Normalizes MediaInfo *and* Radarr/Sonarr raw values (which come in a different
shape) to the official eMuwarez naming spec: resolution + suffix, video codec
(AVC/HEVC/…), HDR/DV tokens, audio codec (DD+/DD/…), languages (ESP/ENG/DUAL/
MULTI…), channels (5.1/7.1…) and SUBS.

All functions are pure and never raise.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Optional


# --- Language codes (ISO/name → eMuwarez) ------------------------------------
LANG_MAP: dict[str, str] = {
    "es": "ESP", "spa": "ESP", "spanish": "ESP", "castellano": "ESP", "castilian": "ESP", "es-es": "ESP",
    "es-419": "LAT", "latino": "LAT", "latam": "LAT", "latin american spanish": "LAT", "spa-lat": "LAT",
    "en": "ENG", "eng": "ENG", "english": "ENG",
    # Los códigos que usaba la app antes: una lista ya guardada en la biblioteca los puede traer.
    "ing": "ENG", "jap": "JPN", "cor": "KOR", "ale": "GER",
    "fr": "FRA", "fra": "FRA", "fre": "FRA", "french": "FRA",
    "de": "GER", "deu": "GER", "ger": "GER", "german": "GER",
    "ja": "JPN", "jpn": "JPN", "japanese": "JPN",
    "ko": "KOR", "kor": "KOR", "korean": "KOR",
    "it": "ITA", "ita": "ITA", "italian": "ITA",
    "pt": "POR", "por": "POR", "portuguese": "POR",
    "ca": "CAT", "cat": "CAT", "catalan": "CAT",
    # Los demás: un token de tres letras (ISO 639-2/B; euskera EUS y gallego GAL) para sus códigos y su nombre en inglés.
    "ru": "RUS", "rus": "RUS", "russian": "RUS",
    "zh": "CHI", "chi": "CHI", "zho": "CHI", "chinese": "CHI",
    "nl": "DUT", "dut": "DUT", "nld": "DUT", "dutch": "DUT",
    "sv": "SWE", "swe": "SWE", "swedish": "SWE",
    "no": "NOR", "nor": "NOR", "nb": "NOR", "nob": "NOR", "nn": "NOR", "nno": "NOR", "norwegian": "NOR",
    "da": "DAN", "dan": "DAN", "danish": "DAN",
    "fi": "FIN", "fin": "FIN", "finnish": "FIN",
    "pl": "POL", "pol": "POL", "polish": "POL",
    "cs": "CZE", "cze": "CZE", "ces": "CZE", "czech": "CZE",
    "hu": "HUN", "hun": "HUN", "hungarian": "HUN",
    "ro": "RUM", "rum": "RUM", "ron": "RUM", "romanian": "RUM",
    "el": "GRE", "gre": "GRE", "ell": "GRE", "greek": "GRE",
    "tr": "TUR", "tur": "TUR", "turkish": "TUR",
    "ar": "ARA", "ara": "ARA", "arabic": "ARA",
    "he": "HEB", "heb": "HEB", "hebrew": "HEB",
    "hi": "HIN", "hin": "HIN", "hindi": "HIN",
    "th": "THA", "tha": "THA", "thai": "THA",
    "vi": "VIE", "vie": "VIE", "vietnamese": "VIE",
    "id": "IND", "ind": "IND", "indonesian": "IND",
    "uk": "UKR", "ukr": "UKR", "ukrainian": "UKR",
    "bg": "BUL", "bul": "BUL", "bulgarian": "BUL",
    "hr": "HRV", "hrv": "HRV", "croatian": "HRV",
    "sr": "SRP", "srp": "SRP", "serbian": "SRP",
    "sk": "SLO", "slo": "SLO", "slk": "SLO", "slovak": "SLO",
    "sl": "SLV", "slv": "SLV", "slovenian": "SLV", "slovene": "SLV",
    "is": "ICE", "ice": "ICE", "isl": "ICE", "icelandic": "ICE",
    "eu": "EUS", "baq": "EUS", "eus": "EUS", "basque": "EUS",
    "gl": "GAL", "glg": "GAL", "galician": "GAL",
    "lv": "LAV", "lav": "LAV", "latvian": "LAV",
    "lt": "LIT", "lit": "LIT", "lithuanian": "LIT",
    "et": "EST", "est": "EST", "estonian": "EST",
    "fa": "PER", "per": "PER", "fas": "PER", "persian": "PER",
    "ms": "MAY", "may": "MAY", "msa": "MAY", "malay": "MAY",
    "tl": "TGL", "tgl": "TGL", "tagalog": "TGL", "fil": "FIL", "filipino": "FIL",
    "ta": "TAM", "tam": "TAM", "tamil": "TAM",
    "te": "TEL", "tel": "TEL", "telugu": "TEL",
    "bn": "BEN", "ben": "BEN", "bengali": "BEN",
    "ur": "URD", "urd": "URD", "urdu": "URD",
    "mk": "MAC", "mac": "MAC", "mkd": "MAC", "macedonian": "MAC",
    "bs": "BOS", "bos": "BOS", "bosnian": "BOS",
    "sq": "ALB", "alb": "ALB", "sqi": "ALB", "albanian": "ALB",
    "ka": "GEO", "geo": "GEO", "kat": "GEO", "georgian": "GEO",
    "hy": "ARM", "arm": "ARM", "hye": "ARM", "armenian": "ARM",
    "ga": "GLE", "gle": "GLE", "irish": "GLE",
    "cy": "WEL", "wel": "WEL", "cym": "WEL", "welsh": "WEL",
    # El valenciano va aparte del catalán. MediaInfo lo da como
    # "cat-valencia" o "ca-valencia" (BCP-47), que es la única forma de
    # distinguirlo: el código ISO a secas ("cat") es el mismo para los dos.
    "val": "VAL", "valencian": "VAL", "valenciano": "VAL", "valencia": "VAL",
    "ca-valencia": "VAL", "cat-valencia": "VAL", "ca-valencia-es": "VAL",
    # zxx (ISO 639-2): etiquetada a propósito como sin diálogo (Flow, 2024). Es un dato válido; no va al nombre.
    "zxx": "ZXX",
}

# El código de una pista sin diálogo (zxx). Nunca se junta con UND: zxx es un dato, UND es que falta.
SIN_DIALOGO = "ZXX"

_CHANNELS_MAP = {1: "Mono", 2: "2.0", 3: "3.0", 4: "3.1", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1"}


# La resolución tal como la escribe eMuwarez.
#
# Las dos de arriba llevan el "4K"/"8K" además de la sigla, que es como se
# nombran en la práctica. Las de abajo NO llevan "SD": la resolución ya lo dice
# todo, y el token sobraba.
_RESOLUCIONES = (
    (("4320", "8k", "fuhd"), "4320p 8K FUHD"),
    (("2160", "4k", "uhd"), "2160p 4K UHD"),
    (("1080",), "1080p"),
    (("720",), "720p"),
    (("576",), "576p"),
    (("540",), "540p"),
    (("480",), "480p"),
)


def format_resolution(res: Optional[str]) -> Optional[str]:
    if not res:
        return None
    r = str(res).lower()
    for marcas, token in _RESOLUCIONES:
        if any(m in r for m in marcas):
            return token
    return str(res).strip() or None


def resolution_code_of(res: Optional[str]) -> Optional[str]:
    """The resolution code ("2160p", "1080i") in a value that may already be the name's token ("2160p 4K UHD")."""
    m = re.match(r"\s*(\d{3,4}[pi])\b", str(res or ""), re.I)
    return m.group(1).lower() if m else (str(res).strip() or None if res else None)


def format_video_codec(codec: Optional[str], hint: str = "") -> Optional[str]:
    text = f"{codec or ''} {hint or ''}".lower()
    if "x264" in text:
        return "x264"
    if "x265" in text:
        return "x265"
    if "av1" in text:
        return "AV1"
    if "vp9" in text:
        return "VP9"
    if "vp8" in text:
        return "VP8"
    if "vvc" in text or "h266" in text or "h.266" in text:
        return "VVC"
    if "hevc" in text or "h265" in text or "h.265" in text:
        return "HEVC"
    if "avc" in text or "h264" in text or "h.264" in text:
        return "AVC"
    if "vc-1" in text or "vc1" in text:
        return "VC-1"
    if "mpeg" in text:
        return "MPEG"
    return (codec or "").strip() or None


def format_hdr(dynamic_range: Optional[str]) -> Optional[str]:
    """Dolby Vision / HDR token that goes BEFORE the video codec."""
    if not dynamic_range:
        return None
    t = str(dynamic_range).lower()
    dv = "dolby vision" in t or re.search(r"\bdv\b", t) is not None
    hdr = "hdr" in t or "hlg" in t or "pq" in t or "st 2086" in t or "st2086" in t
    if dv and hdr:
        return "DV HDR"
    if dv:
        return "DV"
    if hdr:
        return "HDR"
    return None


def format_audio_codec(codec: Optional[str], fallback: Optional[str] = None) -> Optional[str]:
    """El token de audio del tracker para un texto de códec, de Radarr/Sonarr
    ("EAC3") o de MediaInfo (formato + nombre comercial + extras, ver
    media_probe.audio_codec). `fallback`: lo que se devuelve si no se reconoce
    (por defecto, el texto tal cual)."""
    if not codec:
        return None
    t = str(codec).lower()
    atmos = "atmos" in t
    if "truehd" in t:
        base = "TrueHD"
    elif "mlp" in t:
        base = "MLP"
    # DTS:X antes que MA: va sobre un DTS-HD MA y MediaInfo lo dice con los
    # extras "XLL X" (XLL solo es MA, XBR es HRA y XCH es DTS-ES).
    elif "dts:x" in t or "dts-x" in t or "xll x" in t:
        base = "DTS:X"
    elif "dts-hd ma" in t or "dts-hd master" in t:
        base = "DTS-HD MA"
    elif "dts-hd hra" in t or "dts-hd high" in t:
        base = "DTS-HD HRA"
    elif "dts" in t:
        base = "DTS"
    elif "eac3" in t or "e-ac-3" in t or "e-ac3" in t or "ddp" in t or "dd+" in t or "digital plus" in t:
        base = "DD+"
    elif "ac3" in t or "ac-3" in t or ("dolby digital" in t and "plus" not in t):
        base = "DD"
    elif "aac" in t:
        # HE-AAC is LC plus SBR (and PS in v2): MediaInfo says "AAC" with the extras "LC SBR".
        base = "AAC HE" if "sbr" in t or "he-aac" in t else "AAC LC" if " lc" in t or "low complexity" in t else "AAC LD" if " ld" in t or "low delay" in t else "AAC HE" if " he" in t or "high efficiency" in t else "AAC"
    elif "opus" in t:
        base = "OPUS"
    elif "flac" in t:
        base = "FLAC"
    elif "alac" in t:
        base = "ALAC"
    elif "mp3" in t or ("mpeg audio" in t and "layer 3" in t):
        base = "MP3"
    elif "mp2" in t or ("mpeg audio" in t and "layer 2" in t):
        base = "MP2"
    elif "pcm" in t:
        base = "PCM"
    else:
        base = fallback or str(codec).strip()
    if atmos and "atmos" not in base.lower():
        base = f"{base} Atmos"
    return base


def format_channels(channels) -> Optional[str]:
    """Los canales como los escribe el tracker ("5.1"). None si no se sabe
    cuántos son: mejor no decirlo que poner un "2.0" inventado. Lo usan el
    nombre del release y el nombre de las pistas del remux."""
    if channels in (None, ""):
        return None
    s = str(channels).strip()
    # Already a layout like "5.1" / "7.1" (Radarr often reports it this way).
    if re.fullmatch(r"\d+\.\d+", s):
        return s
    if s.lower() == "mono":
        return "Mono"
    m = re.search(r"\d+", s)
    if not m:
        return None
    return _CHANNELS_MAP.get(int(m.group()))


# und o vacía (y mis/mul, que tampoco dicen cuál): falta el dato, la pista está mal etiquetada y bloquea (UND).
_SIN_IDIOMA = {"", "und", "mis", "mul"}

# Palabras del nombre de la pista que dicen el idioma cuando la etiqueta no.
_IDIOMA_POR_TITULO = (
    (("latino", "latin america", "latinoameric"), "LAT"),
    (("valenci",), "VAL"),
    (("castellano", "español", "espanol", "castilian"), "ESP"),
    (("catal",), "CAT"),
    (("english", "inglés", "ingles"), "ENG"),
)


# Lo que dice una pista además de su idioma, por la bandera de mkvmerge o por
# su nombre. Renombrar no puede perderlo: dos castellanos (normal y
# comentarios, completo y SDH) quedaban con el mismo nombre.
_CUALIFICADORES = (
    # «Sin comentarios», «No commentary»: el nombre dice lo contrario.
    ("flag_commentary", re.compile(r"(?<!\bsin\s)(?<!\bno\s)(?<!\bwithout\s)(?:coment|comment)", re.I), "Comentarios"),
    ("flag_visual_impaired", re.compile(r"(?i:audio\s*descri|descriptive)|\bAD\b"), "Audiodescripción"),
    ("flag_hearing_impaired", re.compile(r"\bsdh\b|\bcc\b|hearing|sordos", re.I), "SDH"),
)

# Audio que nunca es el principal ni un idioma del release.
SECUNDARIAS = {"Comentarios", "Audiodescripción"}


def cualificadores(nombre: Optional[str], banderas: Optional[dict] = None) -> list[str]:
    """Comentarios, Audiodescripción o SDH de una pista, por su bandera o por su nombre."""
    return [etiqueta for bandera, patron, etiqueta in _CUALIFICADORES
            if (banderas or {}).get(bandera) or patron.search(nombre or "")]


def _codigo(texto: str) -> str:
    """El código de una etiqueta ISO o BCP-47 ("spa", "es-MX", "ca-valencia")."""
    key = texto.strip().lower().replace("_", "-")
    if "valencia" in key:
        return "VAL"
    if key in LANG_MAP:
        return LANG_MAP[key]
    partes = key.split("-")
    base = LANG_MAP.get(partes[0])
    if base == "ESP":
        # El español solo es castellano sin región, con ES, o con una
        # subetiqueta privada (es-x-01, que pone MAX también al castellano).
        for sub in partes[1:]:
            if sub == "x":
                break
            if (len(sub) == 2 and sub.isalpha()) or (len(sub) == 3 and sub.isdigit()):
                return "ESP" if sub == "es" else "LAT"
        return "ESP"
    # Un BCP-47 desconocido ("pt-br", "zh-hans"): vale su idioma base, que es
    # más cierto que inventarse un código con media región dentro.
    return base or partes[0].upper()[:3] or "UND"


def resolve_language(lang: Optional[str], lang_ietf: Optional[str] = None,
                     title: Optional[str] = None) -> str:
    """El código de eMuwarez de UNA pista. Lo usan el nombre del release, las
    columnas Español/Idioma de la biblioteca y los nombres de pista del remux.

    `lang_ietf` es el BCP-47 de mkvmerge ("es-MX") y gana al ISO ("spa"), que
    no distingue el latino del castellano ni el valenciano del catalán. El
    nombre de la pista ("Latino") completa lo que la etiqueta no dice.
    "UND" si nada dice qué idioma es."""
    codigo = None
    for texto in (lang_ietf, lang):
        if texto and str(texto).strip().lower() not in _SIN_IDIOMA:
            codigo = _codigo(str(texto))
            break
    nombre = (title or "").strip().lower()
    for palabras, por_titulo in _IDIOMA_POR_TITULO:
        if not any(p in nombre for p in palabras):
            continue
        # El título solo matiza la variante (ESP→LAT, CAT→VAL) o pone el idioma
        # que falta; nunca contradice una etiqueta de otro idioma.
        if codigo is None or (codigo, por_titulo) in (("ESP", "LAT"), ("CAT", "VAL")):
            codigo = por_titulo
        break
    return codigo or "UND"


# The only words (without accents) an audio track's name can hold to give the track its language: these…
_NAME_LANGUAGES = {
    "castellano": "ESP", "castilian": "ESP", "espanol": "ESP", "espana": "ESP", "spain": "ESP", "spanish": "ESP",
    "latino": "LAT", "latinoamericano": "LAT", "latinoamerica": "LAT",
    "catala": "CAT", "catalan": "CAT", "valencia": "VAL", "valenciano": "VAL", "valencian": "VAL",
    "english": "ENG", "ingles": "ENG",
}
# …and these, that say nothing about it, with or without digits stuck to them («ddp5», «640kbps», «v2»).
_NAME_NEUTRAL = frozenset(
    "audio track pista idioma language doblaje doblado dubbed dub original vo in "
    "dolby digital plus atmos truehd true dts hd ma hra master high resolution x e ac eac dd ddp aac lc v flac opus "
    "pcm lpcm mp stereo estereo surround mono ch channels canales kbps kb k s khz bit bits cbr vbr".split())
# A country says nothing more only next to its own language.
_NAME_REGIONS = {"ENG": frozenset(("us", "usa", "uk"))}
# A bare code never gives the language by itself, but «English / ES» states two: it has to agree with the name.
_NAME_CODES = {"es": ("ESP", "LAT"), "en": ("ENG",)}
# Where «es», «he», «de» and «en» aren't codes: DTS-ES, HE-AAC, «pista 1 de audio», «español de España», «en castellano».
_NAME_NOT_CODES = re.compile(
    r"(?<![^\W_])(?:dts[\s._-]?es(?![a-z])|he[\s._-]?aac|aac[\s._-]he(?![a-z])"
    rf"|(?<![/+&|,;])(?<![/+&|,;] )(?:de|en) (?=(?:audio|idioma|doblaje|usa|us|uk|{'|'.join(_NAME_LANGUAGES)})(?![a-z])))")


def _language_in_name(name: Optional[str]) -> Optional[str]:
    """The one language an audio track's name states beyond doubt, or None. Its tag gets written in the file for good,
    so any word not known here («Japanese (English subs)», «Non-English», «Comentarios…») leaves it to the user."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", (name or "").lower()) if not unicodedata.combining(c))
    plain = re.sub(r"\blatin america(n)?\b|\b419\b", "latinoamerica", plain)  # es-419
    # «V.O.», but not «V.O.S.», which is about subtitles.
    plain = re.sub(r"\bv\.\s?o\b(?!\.?\s?s\b)", "vo", re.sub(r"\bdd\+", "dd ", plain))
    plain = _NAME_NOT_CODES.sub(" ", plain)
    # Without the digits at either end: what is left of «English2» or «Commentary1» still counts.
    words = {w.strip("0123456789") for w in re.findall(r"[^\W_]+", plain)} - {""}
    codes = {_NAME_LANGUAGES[w] for w in words if w in _NAME_LANGUAGES}
    regions = _NAME_REGIONS.get(next(iter(codes)), frozenset()) if len(codes) == 1 else frozenset()
    if words - _NAME_NEUTRAL - _NAME_LANGUAGES.keys() - _NAME_CODES.keys() - regions:
        return None
    if len(codes) == 2 and not re.search(r"[/+&|,;]", plain):
        # «Español (Latinoamérica)», «Català (valencià)»: one language and its variant, not two.
        if codes == {"ESP", "LAT"} and not words & {"castellano", "castilian", "espana", "spain"}:
            codes = {"LAT"}
        elif codes == {"CAT", "VAL"}:
            codes = {"VAL"}
    code = codes.pop() if len(codes) == 1 else None
    return code if all(code in _NAME_CODES[w] for w in words & _NAME_CODES.keys()) else None


def has_language_tag(lang: Optional[str], lang_ietf: Optional[str] = None) -> bool:
    """Whether a track's own tag says its language: und, mis, mul or empty don't; `zxx` (no dialogue) does."""
    return resolve_language(lang, lang_ietf) != "UND"


def resolve_audio_language(lang: Optional[str], lang_ietf: Optional[str] = None,
                           title: Optional[str] = None) -> str:
    """resolve_language for an audio track, whose language ends up written in the file: without a tag, its name only
    counts when it states one language beyond doubt, and never over `mul`, which says there are several."""
    if has_language_tag(lang, lang_ietf):
        return resolve_language(lang, lang_ietf, title)
    if "mul" in (str(lang_ietf or "").strip().lower(), str(lang or "").strip().lower()):
        return "UND"
    return _language_in_name(title) or "UND"


def format_language(lang: Optional[str]) -> Optional[str]:
    """El código de eMuwarez para un idioma. None si no viene nada.

    Lo que no está en LANG_MAP sale en mayúsculas y recortado a tres letras,
    que es la longitud de todos los códigos del tracker. Ese recorte se hace
    sobre la PARTE PRINCIPAL y no sobre la cadena entera: con un BCP-47 como
    "ca-valencia" cortar a ciegas daba "CA-", un token con un guion suelto que
    llegaba tal cual al nombre del torrent (visto en un pack real).
    """
    if not lang or not str(lang).strip():
        return None
    return resolve_language(lang)


def _split_languages(raw: Optional[str]) -> list[str]:
    """Radarr/Sonarr give languages as one string, e.g. 'spa / eng' or
    'jpn/spa/spa'. Return a de-duplicated, ESP-first list of eMuwarez codes."""
    # Ni UND ni ZXX son idiomas del tracker: no entran en ningún nombre.
    langs = [c for c in _codigos(raw) if c not in ("UND", SIN_DIALOGO)]
    langs.sort(key=lambda c: (0 if c == "ESP" else 1))
    return langs


def _codigos(raw: Optional[str]) -> list[str]:
    """Los códigos de una lista de idiomas, sin repetir y en su orden, con UND y ZXX."""
    return list(_language_codes(str(raw or "")))


_LANGUAGE_SEPARATOR = re.compile(r"[\s/,;]+")


@lru_cache(maxsize=2048)
def _language_codes(raw: str) -> tuple[str, ...]:
    """The few distinct language lists of a library, parsed once: a list of uploads asks for each several times per
    tracker."""
    return tuple(dict.fromkeys(code for p in _LANGUAGE_SEPARATOR.split(raw) if (code := format_language(p))))


@lru_cache(maxsize=2048)
def has_catalan_tag(raw: Optional[str]) -> bool:
    """Match imported Catalan labels without turning unknown prefixes into CAT."""
    tokens = _LANGUAGE_SEPARATOR.split((raw or "").lower().replace("_", "-"))
    return any(LANG_MAP.get(token.split("-", 1)[0]) == "CAT" and _codigo(token) == "CAT" for token in tokens)


def audio_sin_idioma(languages: Optional[str]) -> bool:
    """Si una lista de idiomas de audio trae alguna pista sin idioma (UND)."""
    return "UND" in _codigos(languages)


def solo_sin_dialogo(languages: Optional[str]) -> bool:
    """Si todo el audio es sin diálogo (zxx): no hay nada que doblar."""
    return _codigos(languages) == [SIN_DIALOGO]


def has_castellano(languages: Optional[str]) -> Optional[int]:
    """1 = Castilian Spanish is present in this language list, 0 = it is not,
    None = unknown (no MediaInfo read yet, so the field is empty).

    Takes either an audio_languages or a subtitle_languages string: both come
    from the same *arr mediaInfo shape ("spa / eng"), and both are asked the
    same question, so the Español column and the season pack's subtitle rule
    can't drift apart.

    Deliberately strict about which Spanish counts: es/spa/castellano/es-ES
    are ESP, but any other region (es-419, es-MX, es-US…) or "latino" is LAT,
    so a Latin-American-only track answers 0, not 1. Radarr/Sonarr rarely tag
    the region at all (a Latin-only rip usually arrives as plain "spa"); the
    MediaInfo read (media_info_service) also looks at the track name.

    Shares _split_languages with build_audio_string on purpose: the column can
    never disagree with the ESP/DUAL/MULTI token the nomenclature builds.
    """
    if not languages or not str(languages).strip():
        return None
    return 1 if "ESP" in _split_languages(languages) else 0


def has_spanish_subtitles(languages: Optional[str]) -> Optional[int]:
    """Like has_castellano, for subtitles: eMuwarez takes Latin American ones too (Gabriel, 2026-12-18: written, the
    difference barely shows). Only the audio has to be Castilian."""
    if not languages or not str(languages).strip():
        return None
    return 1 if {"ESP", "LAT"} & set(_split_languages(languages)) else 0


# Calidad de los códecs de audio, de mejor a peor.
#
# La guía de eMuwarez los lista pero no los ordena, así que el orden es este: primero los que no pierden nada
# (PCM sin comprimir, luego los lossless), después los de alta resolución con
# pérdida, y al final los comprimidos corrientes.
#
# Sirve para una sola cosa: cuando un idioma aparece en dos pistas con códecs
# distintos, el nombre del release se queda solo con la mejor. "JPN TrueHD 5.1
# JPN DD 5.1" pasa a "JPN TrueHD 5.1", porque el nombre describe la calidad
# que ofrece el release, no un inventario de pistas.
_AUDIO_CODEC_QUALITY = (
    "PCM",          # sin comprimir
    "MLP",          # sin pérdida (la base de TrueHD)
    "TrueHD",       # sin pérdida
    "DTS-HD MA",    # sin pérdida
    "FLAC",         # sin pérdida
    "ALAC",         # sin pérdida
    "DTS:X",        # objetos, sobre núcleo DTS
    "DTS-HD HRA",   # alta resolución, con pérdida
    "DD+",          # E-AC3
    "DTS",
    "DD",           # AC3
    "AAC LC",
    "AAC HE",
    "AAC LD",
    "AAC",
    "OPUS",
    "MP3",
)


def audio_codec_quality(codec: Optional[str]) -> tuple[int, int]:
    """Posición del códec en el ranking de calidad. Menor es mejor.

    Devuelve (códec base, Atmos), para que entre dos pistas del MISMO códec
    gane la que trae Atmos: es una capa por encima de TrueHD o DD+, no un
    códec aparte, y audio_codec() lo pega al nombre ("TrueHD Atmos").

    Un códec que no esté en la lista se va al final: preferir lo conocido es
    más seguro que colar algo sin clasificar por delante.
    """
    text = (codec or "").strip()
    atmos = 0 if "atmos" in text.lower() else 1
    base = re.sub(r"\s*atmos\s*", " ", text, flags=re.I).strip()
    try:
        rank = _AUDIO_CODEC_QUALITY.index(base)
    except ValueError:
        rank = len(_AUDIO_CODEC_QUALITY)
    return (rank, atmos)


def audio_track_quality(codec: Optional[str], channels: Optional[str]) -> tuple:
    """Calidad de una pista entera: códec primero, canales para desempatar.

    Con el mismo códec, más canales es mejor: entre "ESP DD 5.1" y
    "ESP DD 2.0" el release ofrece 5.1. Sin esto el desempate lo decidía el
    orden en que mkvmerge listara las pistas, que no significa nada.
    """
    n = re.search(r"\d+", str(channels or ""))
    count = int(n.group()) if n else 0
    return audio_codec_quality(codec) + (-count,)


def build_audio_string(
    audio_codec: Optional[str],
    audio_languages: Optional[str],
    channels=None,
) -> Optional[str]:
    """Build the audio segment per the eMuwarez spec, in the order
    '{idioma} {códec} {canales}'. Applies the DUAL/MULTI rules:
      - 2 langs including ESP+ENG (same codec) → 'DUAL {codec} {channels}'
      - 4+ langs → 'MULTI {codec} {channels}'
      - 2-3 langs → 'ESP-ENG {codec} {channels}'
      - 1 lang → '{lang} {codec} {channels}'
    We only have aggregate codec/channels (not per-track) from Radarr/Sonarr,
    so per-track V.O./VOSE/comment distinctions are approximated.
    """
    codec = format_audio_codec(audio_codec)
    ch = format_channels(channels)
    langs = _split_languages(audio_languages)

    if not langs:
        lang_token = None
    elif len(langs) >= 4:
        lang_token = "MULTI"
    elif len(langs) == 2 and "ESP" in langs and "ENG" in langs:
        lang_token = "DUAL"
    else:
        lang_token = "-".join(langs)

    parts = [p for p in (lang_token, codec, ch) if p]
    return " ".join(parts) or None
