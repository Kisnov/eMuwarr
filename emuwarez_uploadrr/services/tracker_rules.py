"""Las normas de idioma y de categoría de cada tracker (fase B del plan multitracker, `docs/PLAN.md`).

`rules_for(tracker, item, anime=...)` dice si un elemento de la biblioteca se puede subir a ese tracker por sus idiomas,
por qué, y la variante de categoría que le toca. La variante va a Uploadrr como `--variante` y allí la tabla
`data/trackers/<TRACKER>.json` la convierte en el id (token `MOVIE_ANIME`, `TV_LATINO`…); None es la categoría de
siempre, Películas o Series.

The rules are data of each tracker (`Tracker.language_rules` and its flags in services/trackers.py):

- eMuwarez (`emu`): la regla de siempre, castellano en el audio o, si no, en los subtítulos. Nunca lleva variante.
- Spanish-speaking (`spanish`, N.O.B.S): castellano o latino en el audio, o subtítulos en español (VOSE). El anime va a
  sus categorías de anime.
- With `accepts_catalan` (Milnueve): además el catalán (o valenciano) en el audio, sin exigir el castellano. Sin audio
  en castellano, el anime con catalán va a «Anime en Catalan» y, with `latino_category`, lo que tiene latino a sus
  categorías Latino. VHS/Retro y Documentales no se eligen solas. The Catalan-only audio counts only for an anime
  series: «Anime en Catalan» is a series category (it needs season and episode), and the staff does not take other
  series or films with only Catalan audio.
- English-speaking (`english`): English audio or English subtitles, whatever the original language; each tracker adds
  its own from its file (`english_subtitles`, `original_audio`, `accepts_nordic`, see _english_rules).
- Latin (`latin`, Lat-Team): the original-language audio plus the Latino dub. Without a Latino dub, Spanish subtitles
  (the name gets [SUBS]) or, only when no Latino dub exists, a Castilian dub ([CAST]); the app cannot know that, so it
  warns in the reason. A Spanish-language original passes on its own.

El castellano se pide en las dos guías cuando existe el doblaje, pero la app no puede saber si existe: no bloquea por
eso. Lo que no tiene diálogo (todo el audio en `zxx`, como Flow) no tiene nada que doblar y pasa en todos. Pura: no lee
la base de datos; si es anime lo dice quien llama, con `is_anime`.
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import NamedTuple, Optional

from .. import i18n
from ..i18n import N_
from .emu_format import (_split_languages, format_language, has_castellano, has_spanish_subtitles,
                         solo_sin_dialogo)
from .full_disc import bdmv_root, dvd_root
from ..models import LocalStatus
from .trackers import EMU, EMU_RULES, ENGLISH_RULES, LATIN_RULES, obtener

# Las que entiende `--variante` de Uploadrr (uploadrr/src/args.py).
VARIANTS = ("anime", "latino", "anime_catalan")


class Rules(NamedTuple):
    permitido: bool
    motivo: str
    variante: Optional[str]  # None: la categoría normal (Películas / Series)


def _short_langs(value: Optional[str], limit: int = 3) -> str:
    """Los primeros idiomas de una lista "spa/eng/fre/…" y cuántos quedan.

    Se repiten los duplicados que trae el fichero (dos pistas en inglés
    llegan como "eng/eng"), así que se colapsan: nombrar "eng, eng, ara" no
    dice nada que "eng, ara" no diga ya.
    """
    seen: list[str] = []
    for part in str(value or "").split("/"):
        part = part.strip()
        if part and part not in seen:
            seen.append(part)
    if not seen:
        return i18n.t("sin detectar")
    if len(seen) <= limit:
        return ", ".join(seen)
    return i18n.t("{langs} y {n} más", langs=", ".join(seen[:limit]), n=len(seen) - limit)


def _emu_rules(item: dict) -> Rules:
    # eMuwarez wants Castilian present, dubbed or at least subtitled. The audio alone is enough: a film in Castilian
    # needs no subtitles. Without Castilian audio, Spanish subtitles are what makes it acceptable: Castilian or Latin
    # American, since written the difference barely shows; Latin American audio never counts. Same rule a season
    # pack applies per episode (services/season_pack.py::_spanish_errors), which is why it reuses the same predicate.
    #
    # Unknown blocks: an item whose MediaInfo was never read can't be confirmed either way, and "we didn't look" is
    # not evidence that the rule is met.
    audio_langs = item.get("audio_languages")
    sub_langs = item.get("subtitle_languages")
    has_audio_es = has_castellano(audio_langs) == 1
    has_subs_es = has_spanish_subtitles(sub_langs) == 1
    if has_audio_es:
        reason = i18n.t("Audio en castellano. No son obligatorios subtítulos en castellano.")
    elif has_subs_es:
        # Sin la lista de subtítulos: un release puede traer 37 pistas y volcarlas aquí no dice nada que el mensaje no
        # diga ya. El audio sí se nombra, porque ahí lo que importa es en qué idioma está.
        reason = i18n.t("Sin audio en castellano ({audio}), pero subtítulos en español.",
                        audio=audio_langs or i18n.t("desconocido"))
    else:
        # Aquí la comprobación FALLA y bloquea la subida, así que saber qué idiomas hay ayuda a decidir qué hacer. Pero
        # un release puede traer 37 pistas de subtítulos y volcarlas enteras convierte el aviso en un muro: se nombran
        # las primeras y se cuenta el resto.
        reason = i18n.t("Ni el audio ({audio}) ni los subtítulos ({subs}) están en castellano.",
                        audio=_short_langs(audio_langs), subs=_short_langs(sub_langs))
    return Rules(has_audio_es or has_subs_es, reason, None)


def _other_rules(tracker, item: dict, anime: bool) -> Rules:
    audio_langs = item.get("audio_languages")
    sub_langs = item.get("subtitle_languages")
    audio = _split_languages(audio_langs)
    subs = _split_languages(sub_langs)
    accepts_catalan = tracker.accepts_catalan
    castilian = "ESP" in audio
    latin = "LAT" in audio
    in_catalan = accepts_catalan and ("CAT" in audio or "VAL" in audio)
    # Catalan alone only counts for an anime series: Milnueve's only Catalan category is «Anime en Catalan», a series
    # category, and its staff does not take other series with only Catalan audio (asked on 2026-12-09).
    catalan = in_catalan and anime and item.get("item_type") != "movie"
    vose = tracker.accepts_vose and ("ESP" in subs or "LAT" in subs)

    if in_catalan and not (castilian or latin or catalan or vose):
        return Rules(False, i18n.t(
            "{tracker} solo admite el catalán sin castellano en series de anime (su categoría «Anime en Catalan»).",
            tracker=tracker.nombre), None)
    if not (castilian or latin or catalan or vose):
        languages = (i18n.t("castellano, latino ni catalán") if accepts_catalan
                     else i18n.t("castellano ni latino"))
        if not tracker.accepts_vose:
            return Rules(False, i18n.t("{tracker} no lo admite: el audio ({audio}) no está en {idiomas}.",
                                       tracker=tracker.nombre, audio=_short_langs(audio_langs), idiomas=languages), None)
        return Rules(False, i18n.t(
            "{tracker} no lo admite: el audio ({audio}) no está en {idiomas}, y los subtítulos ({subs}) no están en "
            "español.", tracker=tracker.nombre, audio=_short_langs(audio_langs), idiomas=languages,
            subs=_short_langs(sub_langs)), None)

    if castilian:
        reason = i18n.t("Audio en castellano.")
    elif latin:
        reason = i18n.t("Audio en latino, sin castellano.")
    elif catalan:
        reason = i18n.t("Audio en catalán, sin castellano.")
    else:
        reason = i18n.t("Sin audio en español ({audio}), pero subtítulos en español (VOSE).",
                        audio=_short_langs(audio_langs))

    variant = "anime" if anime else None
    if not castilian:
        # Categories by language win over the anime ones: there Latino goes apart in anime too.
        if anime and catalan:
            variant = "anime_catalan"
        elif latin and tracker.latino_category:
            variant = "latino"
    return Rules(True, reason, variant)


# Nordic languages a tracker with `accepts_nordic` counts as English (DarkPeers' «English/NORDiC»).
_NORDIC = frozenset({"SWE", "NOR", "DAN", "FIN", "ICE"})


def _english_rules(tracker, item: dict, anime: bool) -> Rules:
    """The English-speaking trackers (rules of 23/12/2026, docs/trackers-ids.md). None asks for an English original:
    what they ask is that an English speaker can follow it, with English audio or English subtitles, and each one adds
    its own (`english_subtitles`, `original_audio`, `accepts_nordic` in its file). A rule a tracker only recommends
    is a notice in the reason, not a block."""
    english = {"ENG"} | (_NORDIC if tracker.accepts_nordic else set())
    audio_langs, sub_langs = item.get("audio_languages"), item.get("subtitle_languages")
    variant = "anime" if anime else None
    if solo_sin_dialogo(audio_langs):
        return Rules(True, i18n.t("Sin diálogo (zxx): no hacen falta audio ni subtítulos en inglés."), variant)
    audio = {_language(c) for c in _split_languages(audio_langs)}
    english_audio = bool(audio & english)
    english_subs = bool(set(_split_languages(sub_langs)) & english)
    code = _language(format_language(item.get("original_language") or ""))
    known = code not in (None, "UNK")
    in_english = known and code in english
    notices: list[str] = []
    # How the reasons name the languages that count: «inglés», or «inglés o nórdico» where Nordic counts too.
    lang = i18n.t("inglés o nórdico") if tracker.accepts_nordic else i18n.t("inglés")

    if not (english_audio or english_subs):
        if tracker.english_subtitles != "advisory":
            return Rules(False, i18n.t(
                "{tracker} pide audio o subtítulos en {lengua}: ni el audio ({audio}) ni los subtítulos ({subs}) lo "
                "están.", tracker=tracker.nombre, lengua=lang, audio=_short_langs(audio_langs),
                subs=_short_langs(sub_langs)), None)
    if tracker.english_subtitles == "advisory" and not english_subs and known and not in_english:
        notices.append(i18n.t("Sin subtítulos en inglés: en {tracker} se puede sustituir por una copia que los "
                              "lleve.", tracker=tracker.nombre))
    if tracker.english_subtitles == "required" and not english_subs and not in_english:
        if not known:
            return Rules(False, i18n.t(
                "{tracker} pide subtítulos en inglés en lo que no está en inglés, y no se sabe el idioma original de "
                "esta ficha (lo da Radarr/Sonarr al sincronizar la biblioteca).", tracker=tracker.nombre), None)
        return Rules(False, i18n.t(
            "{tracker} pide subtítulos en inglés en lo que no está en inglés (el original es {original}), y los "
            "subtítulos ({subs}) no los llevan.", tracker=tracker.nombre, original=code,
            subs=_short_langs(sub_langs)), None)

    # A Spanish original is either Spanish (_latin_rules says the same).
    original_audio = known and bool(audio & ({"ESP", "LAT"} if code in ("ESP", "LAT") else {code}))
    if tracker.original_audio == "required" and not english_audio and not original_audio:
        if not known:
            return Rules(False, i18n.t(
                "{tracker} pide el audio original si no hay audio en {lengua}, y no se sabe el idioma original de esta "
                "ficha (lo da Radarr/Sonarr al sincronizar la biblioteca).", tracker=tracker.nombre, lengua=lang), None)
        return Rules(False, i18n.t(
            "{tracker} pide el audio original ({original}) si no hay audio en {lengua}, y el audio ({audio}) no lo "
            "lleva.", tracker=tracker.nombre, original=code, lengua=lang, audio=_short_langs(audio_langs)), None)
    if tracker.original_audio == "advisory" and known and not original_audio:
        notices.append(i18n.t("{tracker} recomienda el audio original ({original}), y este no lo lleva.",
                              tracker=tracker.nombre, original=code))

    if english_audio:
        reason = i18n.t("Audio en {lengua}.", lengua=lang)
    elif english_subs:
        reason = i18n.t("Subtítulos en {lengua}, sin audio en {lengua} ({audio}).", lengua=lang,
                        audio=_short_langs(audio_langs))
    else:
        reason = i18n.t("Sin audio ni subtítulos en inglés, y {tracker} no lo prohíbe.", tracker=tracker.nombre)
    return Rules(True, " ".join([reason, *notices]), variant)


# Codes that name one spoken language two ways: Radarr/Sonarr's original language («Spanish (Latino)», «Flemish»,
# «Cantonese», «Mandarin») against a track's tag (es-419, nld, yue, cmn/chi).
_SAME_LANGUAGE = {"SPA": "LAT", "FLE": "DUT", "CAN": "YUE", "MAN": "CHI", "CMN": "CHI"}


def _language(code: Optional[str]) -> Optional[str]:
    return _SAME_LANGUAGE.get(code, code)


def _latin_rules(tracker, item: dict, anime: bool) -> Rules:
    audio_langs = item.get("audio_languages")
    sub_langs = item.get("subtitle_languages")
    original = item.get("original_language")
    variant = "anime" if anime else None
    code = _language(format_language(original or ""))
    if code in (None, "UNK"):
        # Unknown blocks, as with the audio. Radarr/Sonarr give it at each library sync; a folder instance never does.
        return Rules(False, i18n.t(
            "{tracker} pide el audio original y no se sabe el idioma original de esta ficha "
            "(lo da Radarr/Sonarr al sincronizar la biblioteca).", tracker=tracker.nombre), None)
    audio = {_language(c) for c in _split_languages(audio_langs)}
    if code in ("ESP", "LAT"):
        # Its original audio is Spanish: without it, a dub alone doesn't pass.
        if "ESP" in audio or "LAT" in audio:
            return Rules(True, i18n.t("Producción en español."), variant)
        return Rules(False, i18n.t(
            "{tracker} pide el audio original (en español), y el audio ({audio}) no lo lleva.",
            tracker=tracker.nombre, audio=_short_langs(audio_langs)), None)
    if code not in audio:
        return Rules(False, i18n.t(
            "{tracker} pide el audio original ({original}), y el audio ({audio}) no lo lleva.",
            tracker=tracker.nombre, original=code, audio=_short_langs(audio_langs)), None)
    if "LAT" in audio:
        return Rules(True, i18n.t("Audio original y doblaje latino."), variant)
    # A Castilian dub is [CAST] even with Spanish subtitles: [SUBS] means no Spanish dub at all.
    if "ESP" in audio:
        return Rules(True, i18n.t(
            "Audio original con doblaje en castellano y sin latino: va con [CAST], y Lat-Team solo lo acepta si no "
            "existe el doblaje latino (la app no puede saberlo)."), variant)
    subs = _split_languages(sub_langs)
    if "ESP" in subs or "LAT" in subs:
        return Rules(True, i18n.t("Audio original sin doblaje latino, con subtítulos en español: va con [SUBS]."), variant)
    return Rules(False, i18n.t(
        "{tracker} pide el doblaje latino o, si no, subtítulos en español: el audio ({audio}) no lo lleva y los "
        "subtítulos ({subs}) no están en español.",
        tracker=tracker.nombre, audio=_short_langs(audio_langs), subs=_short_langs(sub_langs)), None)


def rules_for(tracker_id: str, item: dict, *, anime: bool = False) -> Rules:
    """Si `item` (una fila de library_items, con sus `audio_languages` / `subtitle_languages`) se puede subir a ese
    tracker, por qué, y su variante de categoría. Un tracker desconocido es un ValueError (trackers.obtener)."""
    tracker = obtener(tracker_id)
    # An English-speaking tracker says it its own way (_english_rules).
    if solo_sin_dialogo(item.get("audio_languages")) and tracker.language_rules != ENGLISH_RULES:
        return Rules(True, i18n.t("Sin diálogo (zxx): no hay nada que doblar."), "anime" if anime else None)
    if tracker.language_rules == EMU_RULES:
        return _emu_rules(item)
    if tracker.language_rules == ENGLISH_RULES:
        return _english_rules(tracker, item, anime)
    if tracker.language_rules == LATIN_RULES:
        return _latin_rules(tracker, item, anime)
    return _other_rules(tracker, item, anime)


def untagged_audio_reason(positions: list[int]) -> str:
    """Por qué no se sube con una pista de audio sin idioma (`posiciones`, desde 1; vacío si no se sabe cuál)."""
    if positions:
        return i18n.t("La pista de audio {tracks} no tiene idioma (und): falta el dato, ponlo en el asistente de subida "
                      "(«Ver pistas»; en un pack, junto al campo Audio), o «Sin diálogo (zxx)» si de verdad no tiene "
                      "diálogo.", tracks=", ".join(str(p) for p in positions))
    return i18n.t("La pista de audio no tiene idioma (und): falta el dato, ponlo en el asistente de subida («Ver "
                  "pistas»; en un pack, junto al campo Audio), o «Sin diálogo (zxx)» si de verdad no tiene diálogo.")


def non_mkv_notice(path: str | None) -> Optional[str]:
    """El aviso de una pista sin idioma en un fichero que no es MKV, que no bloquea: la app solo etiqueta pistas de un
    MKV. None en un MKV."""
    ext = os.path.splitext(path or "")[1].lower()
    if ext == ".mkv":
        return None
    if ext == ".iso":
        return i18n.t("Es una imagen de disco: la app no puede ponerles idioma a sus pistas. Comprueba en el BDInfo de la "
                      "subida que todas lo tienen.")
    if bdmv_root(path):
        return i18n.t("Es un Blu-ray completo: la app no puede ponerles idioma a sus pistas. Comprueba en el BDInfo de la "
                      "subida que todas lo tienen.")
    if dvd_root(path):
        return i18n.t("Es un DVD completo: la app no puede ponerles idioma a sus pistas. Comprueba en el MediaInfo de la "
                      "subida que todas lo tienen.")
    return i18n.t("Es un {format}: la mayoría de trackers piden MKV. Conviértelo a MKV (mkvmerge lo hace sin "
                  "recodificar) y podrás ponerles el idioma a las pistas en el asistente.",
                  format=ext.lstrip(".").upper() or i18n.t("archivo sin extensión"))


_CAM = N_("una grabación de cine (CAM)")
_TS = N_("una grabación de cine con el audio directo (telesync, TS)")
_TC = N_("un telecine (TC)")
_SCR = N_("un screener (SCR), una copia promocional")
_WP = N_("un workprint, un montaje sin terminar")
# Los tipos de copia que ningún tracker acepta, por su marca (palabra entera, en minúsculas).
_NOT_UPLOADABLE = {
    **dict.fromkeys(("cam", "hdcam", "camrip", "hqcam"), _CAM),
    **dict.fromkeys(("ts", "hdts", "telesync", "tsrip"), _TS),
    **dict.fromkeys(("tc", "hdtc", "telecine"), _TC),
    **dict.fromkeys(("scr", "screener", "dvdscr", "bdscr", "dvdscreener"), _SCR),
    "workprint": _WP,
}
# Lo que avisa en el nombre del archivo, además de esas mismas marcas: el reescalado y los subtítulos incrustados.
_NOTICES = {
    **dict.fromkeys(("upscale", "upscaled", "upscl"), N_("si es un reescalado, ningún tracker acepta reescalados")),
    **dict.fromkeys(("hardsub", "hardsubs", "hardcoded", "hc"),
                    N_("si lleva los subtítulos incrustados en la imagen, no se pueden quitar: compruébalo antes de "
                       "subirlo")),
}
_SEPARATORS = re.compile(r"[\s._\-\[\]()]+")
_YEAR = re.compile(r"(?:19|20)\d{2}")
_EPISODE = re.compile(r"s\d{1,2}(?:e\d{1,3})+|\d{1,2}x\d{2,3}", re.I)
# Donde empieza la parte técnica: la resolución y, sin ella, la fuente («Web» también puede ser del título).
_RESOLUTION = re.compile(r"\d{3,4}[pi]|4k|uhd", re.I)
_SOURCE = re.compile(r"bluray|bdrip|brrip|bdremux|remux|web|webdl|webrip|hdtv|sdtv|pdtv|dvd|dvdrip|hdrip", re.I)


def _technical_part(path: str | None) -> list[str]:
    """Las palabras del nombre del archivo tras el año, la resolución o la fuente, sin extensión ni grupo de release:
    lo de antes es el título («Cam», «The TS Files»). Con capítulo, tras la primera resolución o fuente que lo siga:
    lo de en medio es el título del capítulo («Body Cam»)."""
    name = os.path.splitext(os.path.basename(path or ""))[0]
    words = [p for p in _SEPARATORS.split(re.sub(r"-[^\s.\-\[\]()]+$", "", name)) if p]
    episode = next((i for i, p in enumerate(words) if _EPISODE.fullmatch(p)), None)
    since = 0 if episode is None else episode + 1

    def first(pattern: re.Pattern) -> Optional[int]:
        return next((i for i, p in enumerate(words) if i >= max(since, 1) and pattern.fullmatch(p)), None)

    resolution = first(_RESOLUTION)
    years = [] if episode is not None else [i for i, p in enumerate(words[:resolution]) if i and _YEAR.fullmatch(p)]
    if years:
        return words[years[-1] + 1:]
    anchor = resolution if resolution is not None else first(_SOURCE)
    return words[anchor + 1:] if anchor is not None else []


def unuploadable_copy(quality: str | None, path: str | None) -> tuple[Optional[str], Optional[str]]:
    """(motivo que bloquea, aviso que no); None en cada uno si no hay nada. Bloquea solo la calidad de Radarr/Sonarr:
    una marca en el nombre puede ser una edición o una captura legítima, así que solo avisa. Ningún tracker acepta
    CAM/TS/TC, screeners ni reescalados (docs/trackers-ids.md)."""
    for p in _SEPARATORS.split(quality or ""):
        if kind := _NOT_UPLOADABLE.get(p.lower()):
            return i18n.t("Radarr/Sonarr lo tienen como {tipo} («{mark}»): ningún tracker acepta ese tipo de copia.",
                          tipo=i18n.t(kind), mark=p), None
    for p in _technical_part(path):
        if kind := _NOT_UPLOADABLE.get(p.lower()):
            sentence = i18n.t("si es {tipo}, ningún tracker acepta ese tipo de copia", tipo=i18n.t(kind))
        elif _NOTICES.get(p.lower()):
            sentence = i18n.t(_NOTICES[p.lower()])
        else:
            continue
        return None, i18n.t("El nombre del archivo dice «{mark}»: {phrase}.", mark=p, phrase=sentence)
    return None, None


def with_chosen_languages(item: dict, *, overrides: dict | None = None, languages: dict | None = None) -> dict:
    """`item` con el audio que tendrá su fichero con los idiomas elegidos en «Ver pistas» (`overrides` por id de pista
    o `idiomas` por posición), que es lo que miran las normas. Sin nada elegido, o sin leer sus pistas, tal cual."""
    from .mkv_remux import idiomas_de_las_pistas, idiomas_elegidos, idiomas_por_posicion
    if not (idiomas_elegidos(overrides) or idiomas_por_posicion(languages)):
        return item
    from .path_mapping import resolve_local_path, ruta_de_lectura
    # El mismo fichero que lee «Ver pistas».
    path = ruta_de_lectura(item)
    tracks = idiomas_de_las_pistas(resolve_local_path(path) or path, overrides=overrides, idiomas=languages,
                                   solo_principales=True)
    return {**item, "audio_languages": " / ".join(dict.fromkeys(tracks))} if tracks else item


def is_anime(conn: sqlite3.Connection, item: dict) -> bool:
    """Si el elemento es anime: su instancia de Radarr/Sonarr está marcada como de anime (`instances.is_anime`), o
    tiene id de MyAnimeList, que solo se le pone si está en la tabla de anime de Fribb/anime-lists (anime_lists.py)."""
    if item.get("mal_id"):
        return True
    row = conn.execute("SELECT is_anime FROM instances WHERE id = ?", (item.get("instance_id"),)).fetchone()
    return bool(row and row[0])


def season_entries(conn: sqlite3.Connection, season: dict) -> list[dict]:
    """A season's available episodes, each with its saved proposal: what rules_for_upload judges a pack by. Read once
    by a caller that asks about several trackers (`entries`)."""
    from .season_pack import _get_season_episodes
    return [{"episode": ep, "proposal": _proposal(conn, ep)}
            for ep in _get_season_episodes(season["id"], conn=conn)
            if ep.get("local_status") == LocalStatus.AVAILABLE.value]


def rules_for_upload(conn: sqlite3.Connection, item: dict, tracker_id: str, *, overrides: dict | None = None,
                     languages: dict | None = None, tag: str | None = None, source_override: str | None = None,
                     proposal: dict | None = None, read_file: bool = True, entries: list[dict] | None = None) -> Rules:
    """`rules_for` para una subida de verdad: dice si es anime, y una temporada se mira capítulo a capítulo
    (season_pack.reglas_del_pack), con la variante del pack entero. Con los idiomas elegidos en «Ver pistas»
    (with_chosen_languages; un pack, por posición en `languages`). `proposal`: the one the job will apply (a retry's pinned
    proposal), instead of the latest. `tag`: one chosen but not saved yet (a pack's in the wizard or a batch, a file's
    pending `campos` in a batch). `source_override`: the pending Source, with a pinned Source taking precedence.
    `read_file=False`: `item` already carries the languages to judge (the prepared file's,
    right before launch), so the library file is not read again over them; a season's episodes go with Sonarr's.
    `entries`: a season's `season_entries`, already read by a caller that asks about several trackers."""
    pinned = proposal is not None
    proposal = proposal if pinned else _proposal(conn, item)
    if tag is not None:
        proposal = {**proposal, "release_tag": tag}
    if item.get("item_type") == "season":
        if reason := tracker_reason(obtener(tracker_id), {"item_type": "season"}):  # films only
            return Rules(False, reason, None)
        from .season_pack import _fuente_del_pack, _limites_del_tracker, _tag_del_pack, reglas_del_pack
        # The pack plan's own check: each available episode with its saved proposal (the resolution read from its
        # file) and the pack's tag when one is chosen (the whole pack goes out with it), every episode it refuses.
        episodes = entries if entries is not None else season_entries(conn, item)
        # Like build_season_pack_plan: the chosen tag and Source (`tag`, a retry's pinned proposal), else the
        # episodes' main group and Source. A season proposal saved by a plain preview is not a choice.
        chosen = proposal if (pinned or tag is not None) else {}
        tag = chosen.get("release_tag")
        if tag is None:
            tag = _tag_del_pack([e["episode"].get("release_group") for e in episodes])
        source = (chosen.get("source") if pinned else None) or source_override
        if not source:
            # An episode without a saved proposal counts with the Source its proposal would start from.
            from .nomenclature import _infer_source_from_item
            source = _fuente_del_pack([{"episode": e["episode"], "proposal": {
                "source": e["proposal"].get("source") or _infer_source_from_item(e["episode"])}} for e in episodes])[0]
        if errors := _limites_del_tracker(episodes, tracker_id, tag):
            return Rules(False, " ".join(errors), None)
        if reason := _upload_group_reason(conn, item, tracker_id, tag, source):
            return Rules(False, reason, None)
        return reglas_del_pack(item, tracker_id, conn, idiomas=languages, read_file=read_file,
                               episodes=[e["episode"] for e in episodes])
    if source_override and not (pinned and proposal.get("source")):
        proposal = {**proposal, "source": source_override}
    if reason := tracker_reason(obtener(tracker_id), _as_uploaded(item, proposal)):
        return Rules(False, reason, None)
    from .media_info_service import with_file_languages
    item = with_chosen_languages(with_file_languages(item) if read_file else item, overrides=overrides,
                                 languages=languages)
    rules = rules_for(tracker_id, item, anime=obtener(tracker_id).id != EMU.id and is_anime(conn, item))
    no_type = _no_type_reason(conn, item, tracker_id, proposal) if rules.permitido else None
    return Rules(False, no_type, None) if no_type else rules


def _upload_group_reason(conn: sqlite3.Connection, item: dict, tracker_id: str, tag: Optional[str],
                         source: Optional[str]) -> Optional[str]:
    """Check the Source and group the file or pack goes out with on that tracker."""
    tracker = obtener(tracker_id)
    if not tracker.group_required_types and not tracker.group_only_types:
        return None
    from .trackers import NAMING_UPLOADRR
    from .uploadrr_contract import tipo_de_subida
    group = uploadrr_group(conn, item, tag) if tracker.naming == NAMING_UPLOADRR else tag
    return group_reason(tracker, tipo_de_subida(source, tracker.uploadrr), group)


def _proposal(conn: sqlite3.Connection, item: dict) -> dict:
    if not item.get("id"):
        return {}
    from .nomenclature import get_latest_nomenclature_proposal
    return get_latest_nomenclature_proposal(item["id"], conn=conn) or {}


def _as_uploaded(item: dict, proposal: dict) -> dict:
    """`item` as its upload goes out: the proposal's tag as its group when there is one (the wizard may change it; ""
    is «Sin tag»), else the file's own `release_group`; the resolution the proposal read from the file, else the
    library's."""
    changes = {"release_group": proposal.get("release_tag"), "resolution": proposal.get("resolution") or None}
    return {**item, **{k: v for k, v in changes.items() if v is not None}}


def as_uploaded(conn: sqlite3.Connection, item: dict) -> dict:
    """`_as_uploaded` with the item's latest nomenclature proposal."""
    return _as_uploaded(item, _proposal(conn, item))


_HEIGHT = re.compile(r"(\d{3,4})[pi]", re.I)


def tracker_reason(tracker, item: dict) -> Optional[str]:
    """Why `tracker` refuses this item whatever its languages (its group, a series where it only takes films, a
    resolution below its minimum); None if it doesn't. An unknown group or resolution is not a reason."""
    if tracker.movies_only and item.get("item_type") != "movie":
        return i18n.t("{tracker} solo admite películas.", tracker=tracker.nombre)
    group = (item.get("release_group") or "").strip()
    if group and group.upper() in {g.upper() for g in tracker.banned_groups}:
        return i18n.t("{tracker} no admite releases del grupo {group}.", tracker=tracker.nombre, group=group)
    height = _HEIGHT.search(str(item.get("resolution") or ""))
    if tracker.min_resolution and height and int(height.group(1)) < tracker.min_resolution:
        return i18n.t("{tracker} solo admite {min}p o más, y esta copia es {resolution}.", tracker=tracker.nombre,
                      min=tracker.min_resolution, resolution=item["resolution"])
    return None


# The app's stock «Tag por defecto»: eMuwarez's community tag. A tracker that names the upload itself
# (trackers.NAMING_UPLOADRR) would publish someone else's group-less release under it, a retag those trackers ban.
STOCK_TAG = "EMUWAREZ"


def _own_groups(conn: sqlite3.Connection, item: dict) -> set[str]:
    """The release groups the item's own files carry (a season: its available episodes', the ones the pack takes),
    casefolded."""
    groups = {item.get("release_group")}
    if item.get("item_type") == "season" and item.get("id"):
        groups |= {g for (g,) in conn.execute(
            "SELECT release_group FROM library_items WHERE parent_id = ? AND item_type = 'episode' AND local_status = ?",
            (item["id"], LocalStatus.AVAILABLE.value))}
    return {(g or "").strip().casefold() for g in groups if (g or "").strip()}


def uploadrr_group(conn: sqlite3.Connection, item: dict, group: Optional[str]) -> str:
    """The group Uploadrr puts in the name on a tracker that names the upload itself: `group` (the tag of the applied
    name), or "" (sent as `-g0`, no group) when there is none or it is the stock tag and the file itself doesn't carry
    it. Without either flag Uploadrr guesses the group from the file name, and a group-less eMuwarez name gives
    words like «CAT» or «BDRemux»."""
    tag = (group or "").strip()
    if tag.casefold() == STOCK_TAG.casefold() and tag.casefold() not in _own_groups(conn, item):
        return ""
    return tag


def group_reason(tracker, upload_type: Optional[str], group: Optional[str]) -> Optional[str]:
    """Why the release group (or lack of one) is refused for this upload type."""
    group = (group or "").strip()
    for name, allowed in tracker.group_only_types:
        if group.casefold() == name.casefold() and upload_type not in allowed:
            return i18n.t("{tracker} solo admite releases del grupo {group} de estos tipos: {types}.",
                          tracker=tracker.nombre, group=group, types=", ".join(allowed))
    if upload_type in tracker.group_required_types and not group:
        return i18n.t("{tracker} pide el grupo de release en este tipo de copia ({type}), y esta subida va sin grupo.",
                      tracker=tracker.nombre, type=upload_type)
    return None


def _no_type_reason(conn: sqlite3.Connection, item: dict, tracker_id: str,
                    applied: dict) -> Optional[str]:
    """Si el tracker no tiene el tipo de la copia ni otro que lo sustituya, por qué no se sube ahí. El
    formato, el mismo de la comprobación «tipo»: el de su propuesta de nomenclatura o, sin ella, el que se le deducirá.
    El de un pack sale de su plan: ese se mira al correr el trabajo (upload_queue._paso_nombre). `applied`: the
    proposal the upload goes out with (rules_for_upload's, with a chosen tag), where the group comes from."""
    from .nomenclature import _infer_source_from_item
    from .uploadrr_contract import motivo_sin_tipo
    from .upload_preflight import formato_de_subida
    release_format = formato_de_subida(item, applied) if applied else None
    release_format = release_format or _infer_source_from_item(item)
    if reason := motivo_sin_tipo(tracker_id, release_format):
        return reason
    group = _as_uploaded(item, applied).get("release_group")
    return _upload_group_reason(conn, item, tracker_id, group, release_format)


def eligibility(conn: sqlite3.Connection, item: dict) -> dict:
    """Qué trackers de los que se puede subir (trackers.para_subir) admiten `item` por sus normas, y, de una temporada,
    cada capítulo por separado: el paso «Contenido» del asistente decide con esto si deja elegir el pack entero o
    capítulos sueltos, y el Resumen qué trackers marca de entrada. Las mismas reglas que se miran al encolar
    (rules_for_upload), sin red.

    {"trackers": [{tracker, nombre, permitido, motivo, variante}], "capitulos": [{item_id, trackers: [...]}]}"""
    from .trackers import para_subir
    targets = para_subir(conn)

    def for_item(row: dict) -> list[dict]:
        return [{"tracker": t.id, "nombre": t.nombre, **rules_for_upload(conn, row, t.id)._asdict()}
                for t in targets]

    episodes: list[dict] = []
    if item.get("item_type") == "season":
        from .season_pack import _get_season_episodes
        episodes = [{"item_id": ep["id"], "trackers": for_item(ep)} for ep in _get_season_episodes(item["id"], conn=conn)]
    return {"trackers": for_item(item), "capitulos": episodes}


__all__ = ["VARIANTS", "Rules", "rules_for", "untagged_audio_reason", "non_mkv_notice", "with_chosen_languages",
           "is_anime",
           "rules_for_upload", "eligibility", "STOCK_TAG", "uploadrr_group", "group_reason"]
