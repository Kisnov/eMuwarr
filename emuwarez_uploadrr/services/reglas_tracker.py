"""Las normas de idioma y de categoría de cada tracker (fase B del plan multitracker, `docs/PLAN.md`).

`reglas_de(tracker, item, anime=...)` dice si un elemento de la biblioteca se puede subir a ese tracker por sus idiomas,
por qué, y la variante de categoría que le toca. La variante va a Uploadrr como `--variante` y allí la tabla
`data/trackers/<TRACKER>.json` la convierte en el id (token `MOVIE_ANIME`, `TV_LATINO`…); None es la categoría de
siempre, Películas o Series.

The rules are data of each tracker (`Tracker.language_rules` and its flags in services/trackers.py):

- eMuwarez (`emu`): la regla de siempre, castellano en el audio o, si no, en los subtítulos. Nunca lleva variante.
- Spanish-speaking (`spanish`, N.O.B.S): castellano o latino en el audio, o subtítulos en español (VOSE). El anime va a
  sus categorías de anime.
- With `accepts_catalan` (Milnueve): además el catalán (o valenciano) en el audio, sin exigir el castellano. Sin audio
  en castellano, el anime con catalán va a «Anime en Catalan» y, with `latino_category`, lo que tiene latino a sus
  categorías Latino. VHS/Retro y Documentales no se eligen solas. En una película el catalán no cuenta: «Anime en
  Catalan» es una categoría de series (pide temporada y capítulo) y por ahora las películas solo en catalán no se suben.
- English-speaking (`english`): the original language is English and the file keeps that English audio (a dub into
  English is not enough). Castilian or any other track may come along.
- Latin (`latin`, Lat-Team): the original-language audio plus the Latino dub. Without a Latino dub, Spanish subtitles
  (the name gets [SUBS]) or, only when no Latino dub exists, a Castilian dub ([CAST]); the app cannot know that, so it
  warns in the reason. A Spanish-language original passes on its own.

El castellano se pide en las dos guías cuando existe el doblaje, pero la app no puede saber si existe: no bloquea por
eso. Lo que no tiene diálogo (todo el audio en `zxx`, como Flow) no tiene nada que doblar y pasa en todos. Pura: no lee
la base de datos; si es anime lo dice quien llama, con `es_anime`.
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import NamedTuple, Optional

from .. import i18n
from ..i18n import N_
from .emu_format import _split_languages, format_language, has_castellano, solo_sin_dialogo
from ..models import LocalStatus
from .trackers import EMU, EMU_RULES, ENGLISH_RULES, LATIN_RULES, obtener

# Las que entiende `--variante` de Uploadrr (uploadrr/src/args.py).
VARIANTES = ("anime", "latino", "anime_catalan")


class Reglas(NamedTuple):
    permitido: bool
    motivo: str
    variante: Optional[str]  # None: la categoría normal (Películas / Series)


def _short_langs(value: Optional[str], limit: int = 3) -> str:
    """Los primeros idiomas de una lista "spa/eng/fre/…" y cuántos quedan.

    Se repiten los duplicados que trae el fichero (dos pistas en inglés
    llegan como "eng/eng"), así que se colapsan: nombrar "eng, eng, ara" no
    dice nada que "eng, ara" no diga ya.
    """
    vistos: list[str] = []
    for part in str(value or "").split("/"):
        part = part.strip()
        if part and part not in vistos:
            vistos.append(part)
    if not vistos:
        return i18n.t("sin detectar")
    if len(vistos) <= limit:
        return ", ".join(vistos)
    return i18n.t("{langs} y {n} más", langs=", ".join(vistos[:limit]), n=len(vistos) - limit)


def _reglas_emu(item: dict) -> Reglas:
    # eMuwarez wants Castilian present, dubbed or at least subtitled. The audio alone is enough: a film in Castilian
    # needs no subtitles. Without Castilian audio, Castilian subtitles are what makes it acceptable. Same rule a season
    # pack applies per episode (services/season_pack.py::_spanish_errors), which is why it reuses the same predicate.
    #
    # Unknown blocks: an item whose MediaInfo was never read can't be confirmed either way, and "we didn't look" is
    # not evidence that the rule is met.
    audio_langs = item.get("audio_languages")
    sub_langs = item.get("subtitle_languages")
    has_audio_es = has_castellano(audio_langs) == 1
    has_subs_es = has_castellano(sub_langs) == 1
    if has_audio_es:
        motivo = i18n.t("Audio en castellano. No son obligatorios subtítulos en castellano.")
    elif has_subs_es:
        # Sin la lista de subtítulos: un release puede traer 37 pistas y volcarlas aquí no dice nada que el mensaje no
        # diga ya. El audio sí se nombra, porque ahí lo que importa es en qué idioma está.
        motivo = i18n.t("Sin audio en castellano ({audio}), pero subtítulos en castellano.",
                        audio=audio_langs or i18n.t("desconocido"))
    else:
        # Aquí la comprobación FALLA y bloquea la subida, así que saber qué idiomas hay ayuda a decidir qué hacer. Pero
        # un release puede traer 37 pistas de subtítulos y volcarlas enteras convierte el aviso en un muro: se nombran
        # las primeras y se cuenta el resto.
        motivo = i18n.t("Ni el audio ({audio}) ni los subtítulos ({subs}) están en castellano.",
                        audio=_short_langs(audio_langs), subs=_short_langs(sub_langs))
    return Reglas(has_audio_es or has_subs_es, motivo, None)


def _reglas_otro(tracker, item: dict, anime: bool) -> Reglas:
    audio_langs = item.get("audio_languages")
    sub_langs = item.get("subtitle_languages")
    audio = _split_languages(audio_langs)
    subs = _split_languages(sub_langs)
    acepta_catalan = tracker.accepts_catalan
    castellano = "ESP" in audio
    latino = "LAT" in audio
    en_catalan = acepta_catalan and ("CAT" in audio or "VAL" in audio)
    # En una película el catalán no cuenta (ver arriba).
    catalan = en_catalan and item.get("item_type") != "movie"
    vose = tracker.accepts_vose and ("ESP" in subs or "LAT" in subs)

    if en_catalan and not (castellano or latino or catalan or vose):
        return Reglas(False, i18n.t(
            "{tracker} no admite por ahora películas solo en catalán: su categoría «Anime en Catalan» es de series.",
            tracker=tracker.nombre), None)
    if not (castellano or latino or catalan or vose):
        idiomas = (i18n.t("castellano, latino ni catalán") if acepta_catalan
                   else i18n.t("castellano ni latino"))
        if not tracker.accepts_vose:
            return Reglas(False, i18n.t("{tracker} no lo admite: el audio ({audio}) no está en {idiomas}.",
                                        tracker=tracker.nombre, audio=_short_langs(audio_langs), idiomas=idiomas), None)
        return Reglas(False, i18n.t(
            "{tracker} no lo admite: el audio ({audio}) no está en {idiomas}, y los subtítulos ({subs}) no están en "
            "español.", tracker=tracker.nombre, audio=_short_langs(audio_langs), idiomas=idiomas,
            subs=_short_langs(sub_langs)), None)

    if castellano:
        motivo = i18n.t("Audio en castellano.")
    elif latino:
        motivo = i18n.t("Audio en latino, sin castellano.")
    elif catalan:
        motivo = i18n.t("Audio en catalán, sin castellano.")
    else:
        motivo = i18n.t("Sin audio en español ({audio}), pero subtítulos en español (VOSE).",
                        audio=_short_langs(audio_langs))

    variante = "anime" if anime else None
    if not castellano:
        # Categories by language win over the anime ones: there Latino goes apart in anime too.
        if anime and catalan:
            variante = "anime_catalan"
        elif latino and tracker.latino_category:
            variante = "latino"
    return Reglas(True, motivo, variante)


def _english_rules(tracker, item: dict, anime: bool) -> Reglas:
    audio_langs = item.get("audio_languages")
    original = item.get("original_language")
    if format_language(original or "") in (None, "UNK"):
        # Unknown blocks, as with the audio. Radarr/Sonarr give it at each library sync; a folder instance never does.
        return Reglas(False, i18n.t(
            "{tracker} pide el audio original en inglés y no se sabe el idioma original de esta ficha (lo da "
            "Radarr/Sonarr al sincronizar la biblioteca).", tracker=tracker.nombre), None)
    if format_language(original) != "ENG":
        return Reglas(False, i18n.t(
            "{tracker} solo admite contenido con el audio original en inglés, y el idioma original es {original}.",
            tracker=tracker.nombre, original=original), None)
    if solo_sin_dialogo(audio_langs):
        return Reglas(True, i18n.t("Sin diálogo (zxx), y el idioma original es el inglés."), "anime" if anime else None)
    if "ENG" not in _split_languages(audio_langs):
        return Reglas(False, i18n.t(
            "{tracker} pide el audio original en inglés, y el audio ({audio}) no lo lleva.",
            tracker=tracker.nombre, audio=_short_langs(audio_langs)), None)
    return Reglas(True, i18n.t("Audio original en inglés."), "anime" if anime else None)


def _latin_rules(tracker, item: dict, anime: bool) -> Reglas:
    audio_langs = item.get("audio_languages")
    sub_langs = item.get("subtitle_languages")
    original = item.get("original_language")
    variante = "anime" if anime else None
    code = format_language(original or "")
    if code in (None, "UNK"):
        # Unknown blocks, as with the audio. Radarr/Sonarr give it at each library sync; a folder instance never does.
        return Reglas(False, (
            f"{tracker.nombre} pide el audio original y no se sabe el idioma original de esta ficha "
            "(lo da Radarr/Sonarr al sincronizar la biblioteca)."), None)
    audio = _split_languages(audio_langs)
    if code in ("ESP", "LAT"):
        # Its original audio is Spanish: without it, a dub alone doesn't pass.
        if "ESP" in audio or "LAT" in audio:
            return Reglas(True, "Producción en español.", variante)
        return Reglas(False, (
            f"{tracker.nombre} pide el audio original (en español), y el audio ({_short_langs(audio_langs)}) no lo "
            "lleva."), None)
    if code not in audio:
        return Reglas(False, (
            f"{tracker.nombre} pide el audio original ({original}), y el audio ({_short_langs(audio_langs)}) no lo "
            "lleva."), None)
    if "LAT" in audio:
        return Reglas(True, "Audio original y doblaje latino.", variante)
    # A Castilian dub is [CAST] even with Spanish subtitles: [SUBS] means no Spanish dub at all.
    if "ESP" in audio:
        return Reglas(True, (
            "Audio original con doblaje en castellano y sin latino: va con [CAST], y Lat-Team solo lo acepta si no "
            "existe el doblaje latino (la app no puede saberlo)."), variante)
    subs = _split_languages(sub_langs)
    if "ESP" in subs or "LAT" in subs:
        return Reglas(True, "Audio original sin doblaje latino, con subtítulos en español: va con [SUBS].", variante)
    return Reglas(False, (
        f"{tracker.nombre} pide el doblaje latino o, si no, subtítulos en español: el audio "
        f"({_short_langs(audio_langs)}) no lo lleva y los subtítulos ({_short_langs(sub_langs)}) no están en español."
    ), None)


def reglas_de(tracker_id: str, item: dict, *, anime: bool = False) -> Reglas:
    """Si `item` (una fila de library_items, con sus `audio_languages` / `subtitle_languages`) se puede subir a ese
    tracker, por qué, y su variante de categoría. Un tracker desconocido es un ValueError (trackers.obtener)."""
    tracker = obtener(tracker_id)
    # An English-speaking tracker still asks for an English original (_english_rules).
    if solo_sin_dialogo(item.get("audio_languages")) and tracker.language_rules != ENGLISH_RULES:
        return Reglas(True, i18n.t("Sin diálogo (zxx): no hay nada que doblar."), "anime" if anime else None)
    if tracker.language_rules == EMU_RULES:
        return _reglas_emu(item)
    if tracker.language_rules == ENGLISH_RULES:
        return _english_rules(tracker, item, anime)
    if tracker.language_rules == LATIN_RULES:
        return _latin_rules(tracker, item, anime)
    return _reglas_otro(tracker, item, anime)


def motivo_audio_sin_idioma(posiciones: list[int]) -> str:
    """Por qué no se sube con una pista de audio sin idioma (`posiciones`, desde 1; vacío si no se sabe cuál)."""
    if posiciones:
        return i18n.t("La pista de audio {tracks} no tiene idioma (und): falta el dato, ponlo en el asistente de subida "
                      "(«Ver pistas»; en un pack, junto al campo Audio), o «Sin diálogo (zxx)» si de verdad no tiene "
                      "diálogo.", tracks=", ".join(str(p) for p in posiciones))
    return i18n.t("La pista de audio no tiene idioma (und): falta el dato, ponlo en el asistente de subida («Ver "
                  "pistas»; en un pack, junto al campo Audio), o «Sin diálogo (zxx)» si de verdad no tiene diálogo.")


def aviso_no_mkv(ruta: str | None) -> Optional[str]:
    """El aviso de una pista sin idioma en un fichero que no es MKV, que no bloquea: la app solo etiqueta pistas de un
    MKV. None en un MKV."""
    ext = os.path.splitext(ruta or "")[1].lower()
    if ext == ".mkv":
        return None
    if ext == ".iso":
        return i18n.t("Es una imagen de disco: la app no puede ponerles idioma a sus pistas. Comprueba en el BDInfo de la "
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
_NO_SUBIBLES = {
    **dict.fromkeys(("cam", "hdcam", "camrip", "hqcam"), _CAM),
    **dict.fromkeys(("ts", "hdts", "telesync", "tsrip"), _TS),
    **dict.fromkeys(("tc", "hdtc", "telecine"), _TC),
    **dict.fromkeys(("scr", "screener", "dvdscr", "bdscr", "dvdscreener"), _SCR),
    "workprint": _WP,
}
# Lo que avisa en el nombre del archivo, además de esas mismas marcas: el reescalado y los subtítulos incrustados.
_AVISOS = {
    **dict.fromkeys(("upscale", "upscaled", "upscl"), N_("si es un reescalado, ningún tracker acepta reescalados")),
    **dict.fromkeys(("hardsub", "hardsubs", "hardcoded", "hc"),
                    N_("si lleva los subtítulos incrustados en la imagen, no se pueden quitar: compruébalo antes de "
                       "subirlo")),
}
_SEPARADORES = re.compile(r"[\s._\-\[\]()]+")
_ANIO = re.compile(r"(?:19|20)\d{2}")
_CAPITULO = re.compile(r"s\d{1,2}(?:e\d{1,3})+|\d{1,2}x\d{2,3}", re.I)
# Donde empieza la parte técnica: la resolución y, sin ella, la fuente («Web» también puede ser del título).
_RESOLUCION = re.compile(r"\d{3,4}[pi]|4k|uhd", re.I)
_FUENTE = re.compile(r"bluray|bdrip|brrip|bdremux|remux|web|webdl|webrip|hdtv|sdtv|pdtv|dvd|dvdrip|hdrip", re.I)


def _parte_tecnica(ruta: str | None) -> list[str]:
    """Las palabras del nombre del archivo tras el año, la resolución o la fuente, sin extensión ni grupo de release:
    lo de antes es el título («Cam», «The TS Files»). Con capítulo, tras la primera resolución o fuente que lo siga:
    lo de en medio es el título del capítulo («Body Cam»)."""
    nombre = os.path.splitext(os.path.basename(ruta or ""))[0]
    palabras = [p for p in _SEPARADORES.split(re.sub(r"-[^\s.\-\[\]()]+$", "", nombre)) if p]
    capitulo = next((i for i, p in enumerate(palabras) if _CAPITULO.fullmatch(p)), None)
    desde = 0 if capitulo is None else capitulo + 1

    def primera(patron: re.Pattern) -> Optional[int]:
        return next((i for i, p in enumerate(palabras) if i >= max(desde, 1) and patron.fullmatch(p)), None)

    resolucion = primera(_RESOLUCION)
    anios = [] if capitulo is not None else [i for i, p in enumerate(palabras[:resolucion]) if i and _ANIO.fullmatch(p)]
    if anios:
        return palabras[anios[-1] + 1:]
    ancla = resolucion if resolucion is not None else primera(_FUENTE)
    return palabras[ancla + 1:] if ancla is not None else []


def copia_no_subible(calidad: str | None, ruta: str | None) -> tuple[Optional[str], Optional[str]]:
    """(motivo que bloquea, aviso que no); None en cada uno si no hay nada. Bloquea solo la calidad de Radarr/Sonarr:
    una marca en el nombre puede ser una edición o una captura legítima, así que solo avisa. Ningún tracker acepta
    CAM/TS/TC, screeners ni reescalados (docs/trackers-ids.md)."""
    for p in _SEPARADORES.split(calidad or ""):
        if tipo := _NO_SUBIBLES.get(p.lower()):
            return i18n.t("Radarr/Sonarr lo tienen como {tipo} («{mark}»): ningún tracker acepta ese tipo de copia.",
                          tipo=i18n.t(tipo), mark=p), None
    for p in _parte_tecnica(ruta):
        if tipo := _NO_SUBIBLES.get(p.lower()):
            frase = i18n.t("si es {tipo}, ningún tracker acepta ese tipo de copia", tipo=i18n.t(tipo))
        elif _AVISOS.get(p.lower()):
            frase = i18n.t(_AVISOS[p.lower()])
        else:
            continue
        return None, i18n.t("El nombre del archivo dice «{mark}»: {phrase}.", mark=p, phrase=frase)
    return None, None


def con_idiomas_elegidos(item: dict, *, overrides: dict | None = None, idiomas: dict | None = None) -> dict:
    """`item` con el audio que tendrá su fichero con los idiomas elegidos en «Ver pistas» (`overrides` por id de pista
    o `idiomas` por posición), que es lo que miran las normas. Sin nada elegido, o sin leer sus pistas, tal cual."""
    from .mkv_remux import idiomas_de_las_pistas, idiomas_elegidos, idiomas_por_posicion
    if not (idiomas_elegidos(overrides) or idiomas_por_posicion(idiomas)):
        return item
    from .path_mapping import resolve_local_path, ruta_de_lectura
    # El mismo fichero que lee «Ver pistas».
    ruta = ruta_de_lectura(item)
    pistas = idiomas_de_las_pistas(resolve_local_path(ruta) or ruta, overrides=overrides, idiomas=idiomas,
                                   solo_principales=True)
    return {**item, "audio_languages": " / ".join(dict.fromkeys(pistas))} if pistas else item


def es_anime(conn: sqlite3.Connection, item: dict) -> bool:
    """Si el elemento es anime: su instancia de Radarr/Sonarr está marcada como de anime (`instances.is_anime`), o
    tiene id de MyAnimeList, que solo se le pone si está en la tabla de anime de Fribb/anime-lists (anime_lists.py)."""
    if item.get("mal_id"):
        return True
    fila = conn.execute("SELECT is_anime FROM instances WHERE id = ?", (item.get("instance_id"),)).fetchone()
    return bool(fila and fila[0])


def reglas_para_subir(conn: sqlite3.Connection, item: dict, tracker_id: str, *, overrides: dict | None = None,
                      idiomas: dict | None = None, tag: str | None = None,
                      propuesta: dict | None = None) -> Reglas:
    """`reglas_de` para una subida de verdad: dice si es anime, y una temporada se mira capítulo a capítulo
    (season_pack.reglas_del_pack), con la variante del pack entero. Con los idiomas elegidos en «Ver pistas»
    (con_idiomas_elegidos; un pack, por posición en `idiomas`). `propuesta`: the one the job will apply (a retry's pinned
    proposal), instead of the latest. `tag`: one chosen but not saved yet (a pack's in the wizard or a batch, a file's
    pending `campos` in a batch)."""
    propuesta = propuesta if propuesta is not None else _propuesta(conn, item)
    if tag is not None:
        propuesta = {**propuesta, "release_tag": tag}
    if item.get("item_type") == "season":
        if motivo := motivo_del_tracker(obtener(tracker_id), {"item_type": "season"}):  # films only
            return Reglas(False, motivo, None)
        from .season_pack import _get_season_episodes, _limites_del_tracker, reglas_del_pack
        # The pack plan's own check: each available episode with its saved proposal (the resolution read from its
        # file) and the pack's tag when one is chosen (the whole pack goes out with it), every episode it refuses.
        capitulos = [{"episode": ep, "proposal": _propuesta(conn, ep)}
                     for ep in _get_season_episodes(item["id"], conn=conn)
                     if ep.get("local_status") == LocalStatus.AVAILABLE.value]
        if errores := _limites_del_tracker(capitulos, tracker_id, propuesta.get("release_tag")):
            return Reglas(False, " ".join(errores), None)
        return reglas_del_pack(item, tracker_id, conn, idiomas=idiomas)
    if motivo := motivo_del_tracker(obtener(tracker_id), _como_sale(item, propuesta)):
        return Reglas(False, motivo, None)
    from .media_info_service import with_iso_languages
    item = con_idiomas_elegidos(with_iso_languages(item, conn), overrides=overrides, idiomas=idiomas)
    reglas = reglas_de(tracker_id, item, anime=obtener(tracker_id).id != EMU.id and es_anime(conn, item))
    sin_tipo = _motivo_sin_tipo(conn, item, tracker_id) if reglas.permitido else None
    return Reglas(False, sin_tipo, None) if sin_tipo else reglas


def _propuesta(conn: sqlite3.Connection, item: dict) -> dict:
    if not item.get("id"):
        return {}
    from .nomenclature import get_latest_nomenclature_proposal
    return get_latest_nomenclature_proposal(item["id"], conn=conn) or {}


def _como_sale(item: dict, propuesta: dict) -> dict:
    """`item` as its upload goes out: the proposal's tag as its group when there is one (the wizard may change it; ""
    is «Sin tag»), else the file's own `release_group`; the resolution the proposal read from the file, else the
    library's."""
    cambios = {"release_group": propuesta.get("release_tag"), "resolution": propuesta.get("resolution") or None}
    return {**item, **{k: v for k, v in cambios.items() if v is not None}}


def como_se_sube(conn: sqlite3.Connection, item: dict) -> dict:
    """`_como_sale` with the item's latest nomenclature proposal."""
    return _como_sale(item, _propuesta(conn, item))


_ALTURA = re.compile(r"(\d{3,4})[pi]", re.I)


def motivo_del_tracker(tracker, item: dict) -> Optional[str]:
    """Why `tracker` refuses this item whatever its languages (its group, a series where it only takes films, a
    resolution below its minimum); None if it doesn't. An unknown group or resolution is not a reason."""
    if tracker.movies_only and item.get("item_type") != "movie":
        return f"{tracker.nombre} solo admite películas."
    grupo = (item.get("release_group") or "").strip()
    if grupo and grupo.upper() in {g.upper() for g in tracker.banned_groups}:
        return f"{tracker.nombre} no admite releases del grupo {grupo}."
    altura = _ALTURA.search(str(item.get("resolution") or ""))
    if tracker.min_resolution and altura and int(altura.group(1)) < tracker.min_resolution:
        return f"{tracker.nombre} solo admite {tracker.min_resolution}p o más, y esta copia es {item['resolution']}."
    return None


def _motivo_sin_tipo(conn: sqlite3.Connection, item: dict, tracker_id: str) -> Optional[str]:
    """Si el tracker no tiene el tipo de la copia ni otro que lo sustituya, por qué no se sube ahí. El
    formato, el mismo de la comprobación «tipo»: el de su propuesta de nomenclatura o, sin ella, el que se le deducirá.
    El de un pack sale de su plan: ese se mira al correr el trabajo (upload_queue._paso_nombre)."""
    from .nomenclature import _infer_source_from_item, get_latest_nomenclature_proposal
    from .upload_preflight import formato_de_subida
    from .uploadrr_contract import motivo_sin_tipo
    propuesta = get_latest_nomenclature_proposal(item["id"], conn=conn) if item.get("id") else None
    return motivo_sin_tipo(tracker_id, formato_de_subida(item, propuesta) if propuesta else _infer_source_from_item(item))


def elegibilidad(conn: sqlite3.Connection, item: dict) -> dict:
    """Qué trackers de los que se puede subir (trackers.para_subir) admiten `item` por sus normas, y, de una temporada,
    cada capítulo por separado: el paso «Contenido» del asistente decide con esto si deja elegir el pack entero o
    capítulos sueltos, y el Resumen qué trackers marca de entrada. Las mismas reglas que se miran al encolar
    (reglas_para_subir), sin red.

    {"trackers": [{tracker, nombre, permitido, motivo, variante}], "capitulos": [{item_id, trackers: [...]}]}"""
    from .trackers import para_subir
    destinos = para_subir(conn)

    def de(fila: dict) -> list[dict]:
        return [{"tracker": t.id, "nombre": t.nombre, **reglas_para_subir(conn, fila, t.id)._asdict()}
                for t in destinos]

    capitulos: list[dict] = []
    if item.get("item_type") == "season":
        from .season_pack import _get_season_episodes
        capitulos = [{"item_id": ep["id"], "trackers": de(ep)} for ep in _get_season_episodes(item["id"], conn=conn)]
    return {"trackers": de(item), "capitulos": capitulos}


__all__ = ["VARIANTES", "Reglas", "reglas_de", "motivo_audio_sin_idioma", "aviso_no_mkv", "con_idiomas_elegidos",
           "es_anime",
           "reglas_para_subir", "elegibilidad"]
