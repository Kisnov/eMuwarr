"""Season pack: one single upload release for a whole Temporada row.

Ports (does not rewrite) legacy.py::build_plan()'s `season_pack` branch to
the modern service layer: each available episode gets its own individually
correct nomenclature-adapted filename (reusing
nomenclature.py::build_nomenclature_proposal() as-is — already computes
real codec/audio/provider per Phases 6A/6E), and the pack gets ONE overall
title (using the first available episode's own metadata as representative,
same as legacy). services/uploadrr_contract.py::build_uploadrr_emu_command()
already supports this exact shape (season set, episode=None -> only
`-season Sxx`, never `-episode`) — nothing there needs to change.

A pack requires every available episode to already live in the same
directory (the common Sonarr/Radarr convention: one folder per season). Nada
se renombra ahí: upload_queue enlaza cada capítulo, con su nombre de eMuwarez,
en una carpeta con el título del pack dentro de la de subidas.

The whole season is required to be consistent (same video codec and HDR
across every available episode) and complete (every episode of the season
must be Disponible) — both are hard blocks, not warnings, since a mismatched
or partial pack would be a broken release. A mixed resolution or source only
warns: the pack name takes the one most episodes have. Subtitles are the one exception: they may differ between episodes,
and aren't required at all when the audio is already in Castilian (see
_spanish_errors).

SAFETY CONTRACT: this module never writes to the filesystem: it only plans.
"""
from __future__ import annotations

import os
import re
import threading
from typing import Any, Optional

from ..database import connect, row_to_dict
from ..models import LocalStatus
from .mkv_remux import opciones_de_idioma
from .mkv_title import to_filesystem_name
from .nomenclature import (
    _build_proposed_filename,
    anio_de_temporada,
    build_nomenclature_proposal,
    tag_por_defecto,
)

# Progress reporting while build_season_pack_plan() churns through episodes
# (each one calls build_nomenclature_proposal, real work) — same in-memory
# dict+lock pattern as upload_checks.py's _CHECKS_PROGRESS, keyed by
# season_id so the wizard can poll "Comprobando N de M capítulos…" while a
# single slow request is in flight.
_PLAN_LOCK = threading.Lock()
_PLAN_PROGRESS: dict[int, dict] = {}

from .eventos import EVENTO_PLAN_TEMPORADA, publicar
# Seasons whose in-flight plan the user asked to abandon (they closed the
# wizard). Building a plan runs build_nomenclature_proposal once per episode,
# which is real work — without this the server kept churning through a 24
# episode season nobody was waiting for any more.
_PLAN_CANCELLED: set[int] = set()


class SeasonPlanCancelled(Exception):
    """Raised out of the per-episode loop when the user closed the wizard."""


def get_season_plan_progress(season_id: int) -> dict:
    with _PLAN_LOCK:
        return dict(_PLAN_PROGRESS.get(season_id, {"done": 0, "total": 0, "current_title": None}))


def request_season_plan_cancel(season_id: int) -> None:
    """Ask an in-flight build_season_pack_plan for this season to stop at its
    next episode boundary. A no-op if none is running: the flag is cleared when
    a plan starts, so it can't leak into the next one the user opens."""
    with _PLAN_LOCK:
        _PLAN_CANCELLED.add(season_id)


def _raise_if_cancelled(season_id: int) -> None:
    with _PLAN_LOCK:
        cancelled = season_id in _PLAN_CANCELLED
    if cancelled:
        raise SeasonPlanCancelled()


def _clear_season_plan_cancel(season_id: int) -> None:
    with _PLAN_LOCK:
        _PLAN_CANCELLED.discard(season_id)


def _set_season_plan_progress(season_id: int, *, done: int, total: int, current_title: Optional[str] = None) -> None:
    with _PLAN_LOCK:
        _PLAN_PROGRESS[season_id] = {"done": done, "total": total, "current_title": current_title}
    # Un aviso por capítulo. No se agrupa a propósito: el asistente enseña
    # "3/12 capítulos" con el título del que va, y agrupar se saltaría nombres.
    # Cada capítulo cuesta bastante (se le lee la pista de audio), así que la
    # frecuencia la marca el trabajo real, no un bucle.
    publicar(EVENTO_PLAN_TEMPORADA,
             {"season_id": season_id, "done": done, "total": total})


def _get_season_row(season_id: int, conn) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM library_items WHERE id = ? AND item_type = 'season'", (season_id,)
    ).fetchone()
    return row_to_dict(row)


def _get_series_row(series_id: int, conn) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM library_items WHERE id = ? AND item_type = 'series'", (series_id,)
    ).fetchone()
    return row_to_dict(row)


def _get_season_episodes(season_id: int, conn) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM library_items WHERE parent_id = ? AND item_type = 'episode' "
        "ORDER BY episode_number",
        (season_id,),
    ).fetchall()
    return [row_to_dict(r) for r in rows]


def _build_season_pack_title(
    *,
    title: str,
    year: Optional[int],
    season_number: Optional[int],
    resolution: Optional[str],
    source: Optional[str],
    video_codec: Optional[str],
    audio_summary: Optional[str],
    subtitle_summary: Optional[str],
    release_tag: Optional[str],
    provider: Optional[str] = None,
    custom: bool = False,
    dynamic_range: Optional[str] = None,
) -> str:
    """El título del pack: el mismo constructor que el de cada capítulo
    (4K UHD, DV/HDR, proveedor), con la temporada y sin número de capítulo."""
    return _build_proposed_filename(
        title=title, year=year, resolution=resolution, source=source,
        video_codec=video_codec, audio_summary=audio_summary,
        subtitle_summary=subtitle_summary, release_tag=release_tag,
        media_type="season", season=season_number, provider=provider,
        dynamic_range=dynamic_range, custom=custom,
    )


def preview_season_pack_title(fields: dict) -> dict:
    """Recompute just the season pack title string from already-known field
    values — no disk/DB I/O, no re-running build_nomenclature_proposal per
    episode. Mirrors source_assistant.update_nomenclature_fields_preview()'s
    role for a single item: backs the wizard's live preview while editing
    Source/Proveedor/Tag, called on every debounced keystroke, so it must
    stay cheap. `fields` carries the season's own already-loaded base values
    (title/year/season_number/resolution/video_codec/audio_summary/
    subtitle_summary) plus whatever the user is currently editing
    (source/provider/tag)."""
    title = _build_season_pack_title(
        title=fields.get("title") or "",
        year=fields.get("year"),
        season_number=fields.get("season_number"),
        resolution=fields.get("resolution"),
        source=fields.get("source"),
        provider=fields.get("provider"),
        video_codec=fields.get("video_codec"),
        audio_summary=fields.get("audio_summary"),
        subtitle_summary=fields.get("subtitle_summary"),
        release_tag=fields.get("tag"),
        custom=bool(fields.get("custom")),
        dynamic_range=fields.get("dynamic_range"),
    )
    return {"torrent_name": title}


# The 5 properties every available episode of a season pack must share.
# Compared on the RAW library_items columns (not the nomenclature
# proposal's already-combined display strings like audio_summary) for
# video_codec/audio_codec/audio_languages, and on the proposal's own resolved
# values for resolution/source (each episode's proposal already ran
# _infer_resolution_from_item/_infer_source_from_item).
#
# subtitle_languages is deliberately NOT in this list: eMuwarez accepts a
# season pack whose episodes carry different subtitle tracks as long as every
# one of them has Castilian, so requiring them to be identical blocked packs
# the tracker would have taken. That looser rule is _spanish_errors() below,
# which also exempts subtitles entirely when the audio is already Castilian.
#
# audio_languages, by contrast, MUST stay here: the pack has a single release
# name stating one audio for the whole thing, so episodes that disagree on it
# would make that name lie about half the pack.
# Lo ÚNICO que tiene que coincidir en todos los capítulos para que la
# temporada pueda subirse como pack. Antes eran cinco campos: la resolución,
# el códec de vídeo, el de audio, los idiomas y el source. Eso rechazaba packs
# perfectamente válidos (una temporada donde un capítulo trae una pista de
# audio extra, o viene de otra fuente, sigue siendo la misma temporada).
#
# La resolución tampoco bloquea ya: un DVD con capítulos a 480p y a 540p es la
# misma temporada, y el usuario decide si la sube. Avisa y el nombre lleva la
# de más capítulos, igual que el source (_resolucion_del_pack).
#
# Los demás campos ya no bloquean: se resumen en el nombre del pack, ver
# _aggregate_pack_fields.
_CONSISTENCY_FIELDS: list[tuple[str, str, Any]] = [
    ("video_codec", "códec de vídeo", lambda ep, prop: prop.get("video_codec")),
]

# Campos que el NOMBRE del pack dice una sola vez y que por eso también tienen
# que coincidir: un pack no es HDR y SDR a la vez. No van en la regla del
# rollup porque la biblioteca no los guarda por temporada. El source y la
# resolución no están: si difieren solo avisan (_fuente_del_pack,
# _resolucion_del_pack).
_PACK_NAME_FIELDS: list[tuple[str, str, Any, str]] = [
    ("dynamic_range", "HDR/DV", lambda ep, prop: _hdr_de(prop), "sin HDR"),
]

# Los mismos campos, para quien solo tiene la fila de rollup de la temporada y
# no va a recorrer los capítulos.
_PACK_ROLLUP_FIELDS = tuple(key for key, _label, _getter in _CONSISTENCY_FIELDS)


def pack_rollup_sql(alias: str = "") -> str:
    """El equivalente en SQL de la parte de can_pack_from_rollup que mira los
    campos técnicos, para quien filtra en la base y no puede llamar a Python.

    Se GENERA desde _PACK_ROLLUP_FIELDS en vez de escribirse a mano en cada
    consulta: esa expresión estaba copiada en tres sitios de library.py (la
    tarjeta Contenido único, la cuenta de episodios y Recomendaciones) con
    alias distintos, y cuando la regla cambió hubo que acertar en las tres.
    Ahora cambia sola con la definición.

    No incluye el castellano (has_spanish_ok): las tres consultas lo aplican a
    todos los tipos de contenido, no solo a las temporadas, así que cada una
    lo pone en su sitio.
    """
    prefix = f"{alias}." if alias else ""
    return " AND ".join(f"{prefix}{field} IS NOT NULL" for field in _PACK_ROLLUP_FIELDS)


def can_pack_from_rollup(row: dict) -> bool:
    """Si esta temporada podría subirse como pack, mirando solo su fila.

    Es una versión barata de la regla de build_season_pack_plan, no la misma:
    las columnas de rollup solo se rellenan cuando todos los capítulos
    coinciden en ese campo (library._update_season_rollup), así que un NULL
    significa "no coinciden"; pero el rollup no guarda el HDR/DV, y una
    temporada con capítulos HDR y SDR pasa aquí y el plan la bloquea.

    Existe para que Biblioteca, el Panel, Recomendaciones y Peticiones no
    tengan que reimplementar cada uno la condición: esa expresión copiada en
    cinco sitios ya se quedó desincronizada tres veces (ver docs/auditoria.md,
    hallazgo 2.1). Sirve para PINTAR, CONTAR y FILTRAR; quien decide de verdad
    si la subida sale sigue siendo build_season_pack_plan.
    """
    return (
        all(row.get(field) for field in _PACK_ROLLUP_FIELDS)
        and row.get("has_spanish_ok") == 1
    )


def _consistency_errors(episode_entries: list[dict]) -> list[str]:
    """One message per (episode, field) that doesn't match the first
    available episode's value — names the differing episode so the user
    knows exactly what to fix."""
    if len(episode_entries) < 2:
        return []
    baseline_ep, baseline_prop = episode_entries[0]["episode"], episode_entries[0]["proposal"]
    errors: list[str] = []
    campos = [(*c, "desconocido") for c in _CONSISTENCY_FIELDS] + _PACK_NAME_FIELDS
    for _key, label, getter, vacio in campos:
        baseline = getter(baseline_ep, baseline_prop)
        for entry in episode_entries[1:]:
            ep, prop = entry["episode"], entry["proposal"]
            value = getter(ep, prop)
            if value != baseline:
                errors.append(
                    f"El capítulo {ep.get('episode_number')} tiene {label} distinto "
                    f"({value or vacio}) al del capítulo {baseline_ep.get('episode_number')} "
                    f"({baseline or vacio})."
                )
    return errors


def _mayoritario(episode_entries: list[dict], getter, sin: str) -> tuple[Optional[str], dict[str, list]]:
    """(valor de más capítulos, {valor: capítulos}). Si empatan, el del primer
    capítulo: el orden es el de los capítulos. Los que no tienen valor van con
    la etiqueta `sin` y nunca se eligen."""
    por_valor: dict[str, list] = {}
    for e in episode_entries:
        por_valor.setdefault(getter(e) or sin, []).append(e["episode"].get("episode_number"))
    conocidos = {v: caps for v, caps in por_valor.items() if v != sin}
    if not conocidos:
        return None, por_valor
    # max() se queda con el primero en caso de empate.
    return max(conocidos, key=lambda v: len(conocidos[v])), por_valor


def _detalle_y_motivo(elegido: str, por_valor: dict[str, list], sin: str) -> tuple[str, str]:
    detalle = ", ".join(f"{v} ({', '.join(str(c) for c in caps)})" for v, caps in por_valor.items())
    conocidos = [caps for v, caps in por_valor.items() if v != sin]
    empate = sum(1 for caps in conocidos if len(caps) == len(por_valor[elegido])) > 1
    return detalle, ("la primera de las que empatan" if empate else "la de más capítulos")


def _fuente_del_pack(episode_entries: list[dict]) -> tuple[Optional[str], Optional[str]]:
    """(source del pack, aviso). Con capítulos de fuentes distintas el pack se
    sube igual y avisa: el título lleva la de más capítulos (si empatan, la
    del primero), y lo que se deje en Source del asistente manda sobre ella."""
    sin = "sin fuente"
    elegida, por_fuente = _mayoritario(episode_entries, lambda e: e["proposal"].get("source"), sin)
    if elegida is None or len(por_fuente) == 1:
        return elegida, None
    detalle, motivo = _detalle_y_motivo(elegida, por_fuente, sin)
    # El aviso se calcula con la fuente automática y la vista previa del asistente
    # no lo recalcula al elegir otra en Source: por eso dice «propone», no «usa».
    return elegida, (f"Los capítulos no vienen todos de la misma fuente: {detalle}. Se propone "
                     f"{elegida}, {motivo}; si no es esa, cámbiala en Source.")


def _resolucion_del_pack(episode_entries: list[dict]) -> tuple[Optional[str], Optional[str]]:
    """(resolución del pack, aviso). Con capítulos de resoluciones distintas
    (un DVD con unos a 480p y otros a 540p) el pack se sube igual y avisa: el
    título lleva la de más capítulos (si empatan, la del primero)."""
    sin = "desconocida"
    elegida, por_res = _mayoritario(episode_entries, lambda e: e["proposal"].get("resolution"), sin)
    if elegida is None or len(por_res) == 1:
        return elegida, None
    detalle, motivo = _detalle_y_motivo(elegida, por_res, sin)
    return elegida, (f"Los capítulos no tienen todos la misma resolución: {detalle}. El nombre del "
                     f"pack lleva {elegida}, {motivo}.")


def _hdr_de(proposal: dict) -> Optional[str]:
    """El token DV/HDR de un capítulo, sacado de su propuesta."""
    import json
    from .emu_format import format_hdr
    try:
        crudo = json.loads(proposal.get("raw_json") or "{}").get("dynamic_range")
    except (TypeError, ValueError, AttributeError):
        crudo = None
    return format_hdr(crudo)


def _aggregate_pack_fields(episode_entries: list[dict], conn=None,
                           idiomas_audio: dict[int, str] | None = None) -> dict:
    """Los valores que describen al PACK, sacados de sus capítulos.

    Códec de vídeo y HDR/DV tienen que coincidir (lo garantiza
    _consistency_errors). La resolución y el source pueden no hacerlo: se
    toma el de más capítulos y el plan avisa. Con el resto:

    - Los idiomas de audio se SUMAN. El pack CONTIENE todos, así que
      anunciarlos todos es exacto: un capítulo con "ESP" y otro con "ESP-ENG"
      dan un pack "ESP-ENG".
    - Lo que aun así difiera se deja VACÍO. Un nombre que dijera "x264 x265"
      anunciaría dos códecs para un solo release y no describiría nada; mejor
      no decir nada que decir algo falso.
    - El audio conserva su códec y canales solo si TODOS los capítulos traen
      exactamente el mismo resumen; si no, se queda en los idiomas a secas.

    Cada capítulo mantiene aparte su propia nomenclatura completa, con lo que
    de verdad tiene dentro (get_season_episode_names).
    """
    def comun(getter):
        """El valor si TODOS coinciden; None si difieren o falta alguno."""
        valores = {getter(e) for e in episode_entries}
        if len(valores) == 1:
            unico = valores.pop()
            return unico or None
        return None

    audio, custom = _aggregate_pack_audio(episode_entries, conn, idiomas_audio)

    return {
        "resolution": _resolucion_del_pack(episode_entries)[0],
        "source": _fuente_del_pack(episode_entries)[0],
        "video_codec": comun(lambda e: e["proposal"].get("video_codec")),
        "dynamic_range": comun(lambda e: _hdr_de(e["proposal"])),
        "audio_summary": audio,
        "subtitle_summary": comun(lambda e: e["proposal"].get("subtitle_summary")),
        "custom": custom,
    }


def _episode_audio_by_language(ep: dict, conn, idiomas_audio: dict[int, str] | None = None) -> dict:
    """La mejor pista de cada idioma de UN capítulo: {"ESP": "DD+ 5.1", ...}.

    Sale del informe de MediaInfo, que ya está cacheado por fichero desde que
    lo leyó la nomenclatura de este mismo capítulo. `idiomas_audio`: el idioma
    elegido para las pistas sin idioma, por posición (solo cuenta en esas)."""
    from .media_info_service import build_mediainfo_report
    from .path_mapping import resolve_local_path
    from .emu_format import _split_languages
    path = ep.get("path")
    if path:
        report = build_mediainfo_report(resolve_local_path(path, conn=conn) or path,
                                        idiomas_audio=idiomas_audio)
        por_idioma = report.get("audio_by_language") or {}
        if por_idioma:
            return {lang: f"{v['codec']} {v['channels']}".strip()
                    for lang, v in por_idioma.items()}

    # Sin MediaInfo (fichero no accesible, o Radarr/Sonarr como única fuente)
    # se cae a las columnas de la biblioteca. Ahí solo hay un códec para todo
    # el capítulo, así que todos sus idiomas comparten pista: se pierde el
    # detalle por idioma, pero seguir sabiendo QUÉ idiomas trae cada capítulo
    # basta para no anunciar uno que falte en la mitad del pack.
    codec = ep.get("audio_codec") or ""
    return {lang: codec for lang in _split_languages(ep.get("audio_languages"))}


def _aggregate_pack_audio(episode_entries: list[dict], conn=None,
                          idiomas_audio: dict[int, str] | None = None) -> tuple[Optional[str], bool]:
    """El audio del pack y si hay que marcarlo CUSTOM.

    La regla es "no mentir": una pista solo puede nombrarse si TODOS los
    capítulos la tienen.

    - Un idioma que en todos los capítulos trae la misma pista se nombra tal
      cual. Si dentro de cada capítulo ese idioma viene además en una pista
      peor, nombrar la mejor no miente: todos la tienen (eso ya lo resuelve
      media_info_service antes de llegar aquí).
    - Un idioma cuya pista CAMBIA de un capítulo a otro no se puede resumir en
      una: decir la mejor mentiría sobre los capítulos que solo tienen la peor.
      Se nombran todas sus variantes y el pack se marca CUSTOM.
    - Un idioma que solo está en algunos capítulos es el mismo caso: falta en
      los demás, así que también marca CUSTOM.

    Devuelve (cadena de audio, custom).
    """
    from .emu_format import (SIN_DIALOGO, build_audio_string, audio_track_quality,
                             format_audio_codec, format_channels)

    por_capitulo = [_episode_audio_by_language(e["episode"], conn, idiomas_audio) for e in episode_entries]
    por_capitulo = [d for d in por_capitulo if d]
    if not por_capitulo:
        return None, False

    idiomas: list[str] = []
    for d in por_capitulo:
        for lang in d:
            if lang not in idiomas:
                idiomas.append(lang)

    custom = False
    # idioma -> pistas que hay que nombrar, en orden de calidad
    a_nombrar: list[tuple[str, str]] = []
    for lang in idiomas:
        variantes = [d.get(lang) for d in por_capitulo]
        distintas = {v for v in variantes if v}
        if len(distintas) == 1 and all(variantes):
            a_nombrar.append((lang, distintas.pop()))     # todos igual: no miente
        else:
            # Difieren, o falta en algún capítulo: se nombran todas y CUSTOM.
            custom = True
            # audio_track_quality ordena "menor es mejor".
            for v in sorted(distintas, key=lambda x: audio_track_quality(*_partir(x))):
                a_nombrar.append((lang, v))

    # Se agrupa por pista, como dentro de un capítulo: los idiomas que
    # comparten códec y canales van juntos ("ESP-CAT TrueHD 5.1").
    grupos: dict[str, list[str]] = {}
    for lang, pista in a_nombrar:
        grupos.setdefault(pista, [])
        if lang not in grupos[pista]:
            grupos[pista].append(lang)

    # De mejor a peor, igual que se ordenan las pistas dentro de un capítulo.
    orden = sorted(grupos.items(), key=lambda kv: audio_track_quality(*_partir(kv[0])))

    partes = []
    for pista, langs in orden:
        codec, canales = _partir(pista)
        if custom and len(langs) > 1:
            # En un pack CUSTOM un idioma puede salir en dos grupos, así que
            # no se colapsa a DUAL/MULTI: esos tokens dicen "este release trae
            # castellano e inglés" y aquí taparían de qué pista habla cada uno.
            partes.append(" ".join(x for x in ("-".join(c for c in langs if c != SIN_DIALOGO),
                                               format_audio_codec(codec),
                                               format_channels(canales)) if x))
        else:
            partes.append(build_audio_string(codec, "/".join(langs), canales))
    return (" ".join(p for p in partes if p) or None), custom


def _partir(pista: str) -> tuple[str, str]:
    """"DD+ Atmos 5.1" -> ("DD+ Atmos", "5.1"). El último trozo son los canales."""
    trozos = (pista or "").rsplit(" ", 1)
    return (trozos[0], trozos[1]) if len(trozos) == 2 else (pista, "")


def _season_title_options(series: dict | None, season: dict, conn) -> list[dict]:
    """Título dropdown choices for a pack: the series' Spanish name and its
    original one.

    El original sale de la biblioteca cuando está guardado: desde el
    2026-08-01 la sincronización guarda el título que manda Sonarr (el que ves
    en Sonarr, normalmente en inglés) antes de pisarlo con el español. Antes se
    perdía ahí mismo, porque el mapeador buscaba un campo `originalTitle` que
    Sonarr no tiene, y había que pedírselo a TMDb.

    Se sigue preguntando a TMDb cuando no hay nada guardado, que es el caso de
    las bibliotecas sincronizadas antes de ese cambio. Una consulta por plan,
    cacheada, no una por capítulo."""
    from .source_assistant import build_title_options
    from .tmdb_titles import resolve_english_title
    spanish = (series or {}).get("title") or season.get("title")
    original = (series or {}).get("english_title") or season.get("english_title")
    tmdb_id = (series or {}).get("tmdb_id") or season.get("tmdb_id")
    if not (original or "").strip():
        # Solo las bibliotecas sincronizadas antes del esquema 37 llegan aquí.
        original = resolve_english_title(
            conn, "tv", tmdb_id,
            (series or {}).get("original_title") or season.get("original_title"),
        )
    return build_title_options(spanish, original)


def _capitulos_con_audio_sin_idioma(episode_entries: list[dict], conn,
                                    idiomas_audio: dict[int, str] | None = None) -> list:
    """Los capítulos MKV con alguna pista de audio sin idioma, contando ya con los
    idiomas elegidos (el informe ya está en caché). Los que no son MKV, aparte:
    _avisos_no_mkv."""
    return [e["episode"].get("episode_number") for e in _sin_idioma_en(episode_entries, idiomas_audio)
            if e["episode"]["path"].lower().endswith(".mkv")]


def _avisos_no_mkv(episode_entries: list[dict]) -> list[str]:
    """Los avisos de los capítulos que no son MKV con alguna pista de audio sin idioma: no bloquean, porque la app no
    puede etiquetarlas (reglas_tracker.aviso_no_mkv)."""
    from .reglas_tracker import aviso_no_mkv
    por_aviso: dict[str, list] = {}
    for e in _sin_idioma_en(episode_entries, None):
        aviso = aviso_no_mkv(e["episode"]["path"])
        if aviso:
            por_aviso.setdefault(aviso, []).append(e["episode"].get("episode_number"))
    return [f"Capítulo(s) {_numeros(capitulos)}: {aviso}" for aviso, capitulos in por_aviso.items()]


def _sin_idioma_en(episode_entries: list[dict], idiomas_audio: dict[int, str] | None) -> list[dict]:
    """Los capítulos con alguna pista de audio sin idioma según MediaInfo."""
    from .media_info_service import build_mediainfo_report
    # build_mediainfo_report ya aplica los mappings: se le pasa la ruta guardada,
    # sin mapear, para no aplicarlos dos veces.
    return [e for e in episode_entries if e["episode"].get("path")
            and build_mediainfo_report(e["episode"]["path"], idiomas_audio=idiomas_audio).get("pistas_sin_idioma")]


def aviso_audio_sin_idioma_del_pack(capitulos: list) -> Optional[str]:
    """El aviso del plan para los capítulos que aún tienen una pista de audio sin idioma."""
    if not capitulos:
        return None
    return (f"Capítulo(s) {_numeros(capitulos)}: una pista de audio no tiene idioma (und) y "
            "el nombre del pack no la incluye. Elige su idioma junto al campo Audio: sin él no se puede subir.")


def _pistas_sin_idioma_del_pack(episode_entries: list[dict], idiomas_audio: dict[int, str] | None) -> list[dict]:
    """Las posiciones de audio que vienen sin idioma en algún capítulo, para el
    selector del asistente: [{posicion, pista, capitulos, idioma}]. Se mira sin
    los idiomas elegidos (si no, la pista ya elegida desaparecería y no se
    podría cambiar) y `idioma` dice lo elegido para ella. Una elección por
    posición vale para todos los capítulos en los que esa pista no trae idioma."""
    from .media_info_service import build_mediainfo_report
    por_posicion: dict[int, dict] = {}
    for e in episode_entries:
        path = e["episode"].get("path")
        # Solo un MKV se etiqueta: en otro, elegirlo cambiaría el nombre y no el fichero.
        if not path or not path.lower().endswith(".mkv"):
            continue
        informe = build_mediainfo_report(path)
        filas = {r.get("field"): r for r in informe.get("rows") or []}
        for posicion in informe.get("pistas_sin_idioma") or []:
            entrada = por_posicion.setdefault(posicion, {
                "posicion": posicion,
                # "UND DD 5.1" -> "DD 5.1": lo que la distingue en el selector.
                "pista": re.sub(r"^UND\s*", "", (filas.get(f"Audio {posicion}") or {}).get("emu") or "") or None,
                "capitulos": [],
                "idioma": (idiomas_audio or {}).get(posicion),
            })
            entrada["capitulos"].append(e["episode"].get("episode_number"))
    return [por_posicion[p] for p in sorted(por_posicion)]


def _idiomas_del_pack(idiomas_audio: dict | None) -> dict[int, str] | None:
    """Los idiomas elegidos, limpios (claves en número, solo opciones válidas)."""
    from .mkv_remux import idiomas_por_posicion
    return idiomas_por_posicion(idiomas_audio) or None


def recalcular_audio_del_pack(season_id: int, idiomas_audio: dict | None = None, conn=None) -> dict:
    """Solo el audio del pack con los idiomas elegidos, sin rehacer el plan
    entero (sin propuestas por capítulo ni TMDb): respalda el selector de idioma
    del asistente. Es el MISMO cálculo que build_season_pack_plan, así que lo
    que se enseña es lo que se sube."""
    own = conn is None
    conn = conn or connect()
    try:
        idiomas = _idiomas_del_pack(idiomas_audio)
        entries = [{"episode": e} for e in _get_season_episodes(season_id, conn=conn)
                   if e.get("local_status") == LocalStatus.AVAILABLE.value]
        audio, custom = _aggregate_pack_audio(entries, conn, idiomas)
        return {
            "audio_summary": audio,
            "custom": custom,
            "audio_warning": aviso_audio_sin_idioma_del_pack(
                _capitulos_con_audio_sin_idioma(entries, conn, idiomas)),
            "pistas_sin_idioma": _pistas_sin_idioma_del_pack(entries, idiomas),
            "idiomas_audio": idiomas or {},
        }
    finally:
        if own:
            conn.close()


def _spanish_errors(episode_entries: list[dict], tracker: str = "emu", *, anime: bool = False) -> list[str]:
    """Every episode has to carry Castilian one way or the other: dubbed
    (audio) or at least subtitled. Reports the episodes that carry neither,
    naming what they actually have so it's obvious what to fix.

    Castilian AUDIO exempts an episode from needing subtitles at all — a dubbed
    pack with no subtitle tracks whatsoever is perfectly valid. Subtitles are
    only the fallback for when the audio isn't in Castilian, and then they don't
    have to match across episodes, they just each have to include it.

    The audio is the same across every episode of a pack anyway (audio_languages
    is in _CONSISTENCY_FIELDS — it has to be, since the pack's single release
    name states one audio for the whole thing), so in practice this either
    exempts the entire season or none of it.

    An episode with no info at all fails: "we never read it" is not evidence
    that it meets the rule.

    `tracker` (services/trackers.py): otro que eMuwarez aplica su regla a cada capítulo
    (services/reglas_tracker.py::reglas_de) y el mensaje es el suyo. eMuwarez, la de siempre."""
    from .emu_format import has_castellano, solo_sin_dialogo

    # Un motivo por línea con sus capítulos: un pack de 28 capítulos iguales no da 28 líneas.
    por_motivo: dict[str, list] = {}
    if tracker != "emu":
        from .reglas_tracker import reglas_de
        for entry in episode_entries:
            ep = entry["episode"]
            reglas = reglas_de(tracker, ep, anime=anime)
            if not reglas.permitido:
                por_motivo.setdefault(reglas.motivo, []).append(ep.get("episode_number"))
        return [f"{'Capítulo' if len(n) == 1 else 'Capítulos'} {_numeros(n)}: {motivo}" for motivo, n in por_motivo.items()]
    for entry in episode_entries:
        ep = entry["episode"]
        if has_castellano(ep.get("audio_languages")) == 1 or solo_sin_dialogo(ep.get("audio_languages")):
            continue
        if has_castellano(ep.get("subtitle_languages")) == 1:
            continue
        motivo = (f"castellano ni en el audio ({ep.get('audio_languages') or 'sin audio detectado'}) ni en los "
                  f"subtítulos ({ep.get('subtitle_languages') or 'sin subtítulos detectados'}).")
        por_motivo.setdefault(motivo, []).append(ep.get("episode_number"))
    return [f"El capítulo {_numeros(n)} no tiene {motivo}" if len(n) == 1
            else f"Los capítulos {_numeros(n)} no tienen {motivo}" for motivo, n in por_motivo.items()]


def _numeros(capitulos: list) -> str:
    """Los números de capítulo con las tiradas de tres o más seguidos juntas: «1-28», «2, 4, 6-9»."""
    partes: list[str] = []
    i = 0
    while i < len(capitulos):
        j = i
        while j + 1 < len(capitulos) and None not in capitulos[j:j + 2] and capitulos[j + 1] == capitulos[j] + 1:
            j += 1
        partes.extend([f"{capitulos[i]}-{capitulos[j]}"] if j - i >= 2 else [str(c) for c in capitulos[i:j + 1]])
        i = j + 1
    return ", ".join(partes)


def es_anime_el_pack(season: dict, conn) -> bool:
    """Si la temporada es anime: ella misma o su serie (que es la que suele llevar el id de MyAnimeList)."""
    from .reglas_tracker import es_anime
    if es_anime(conn, season):
        return True
    serie = _get_series_row(season["parent_id"], conn=conn) if season.get("parent_id") else None
    return bool(serie and es_anime(conn, serie))


def variante_del_pack(episode_entries: list[dict], tracker: str, *, anime: bool = False) -> Optional[str]:
    """La variante de categoría (`--variante`) del pack en `tracker`: la de sus capítulos juntos, con los idiomas de
    todos (un capítulo con castellano basta para que el pack no vaya a Latino). eMuwarez nunca lleva."""
    if tracker == "emu" or not episode_entries:
        return None
    from .reglas_tracker import reglas_de

    def union(campo: str) -> str:
        vistos: list[str] = []
        for entry in episode_entries:
            for parte in str(entry["episode"].get(campo) or "").split("/"):
                parte = parte.strip()
                if parte and parte not in vistos:
                    vistos.append(parte)
        return "/".join(vistos)

    juntos = {"audio_languages": union("audio_languages"), "subtitle_languages": union("subtitle_languages")}
    return reglas_de(tracker, juntos, anime=anime).variante


def _con_idiomas(episode_entries: list[dict], idiomas_audio: dict | None) -> list[dict]:
    """Los capítulos con el audio que tendrán con los idiomas elegidos por posición: lo que miran las normas."""
    from .reglas_tracker import con_idiomas_elegidos
    return [{**e, "episode": con_idiomas_elegidos(e["episode"], idiomas=idiomas_audio)} for e in episode_entries]


def reglas_del_pack(season: dict, tracker: str, conn, idiomas: dict | None = None):
    """La regla de idioma de `tracker` en cada capítulo disponible de la temporada y la variante del pack, sin construir
    el plan entero (sin propuestas ni TMDb): lo que se mira al encolar y en el Resumen (reglas_tracker.reglas_para_subir).
    `idiomas`: los elegidos para las pistas sin idioma, por posición."""
    from .reglas_tracker import Reglas
    entries = _con_idiomas([{"episode": e} for e in _get_season_episodes(season["id"], conn=conn)
                            if e.get("local_status") == LocalStatus.AVAILABLE.value], idiomas)
    anime = tracker != "emu" and es_anime_el_pack(season, conn)
    errores = _spanish_errors(entries, tracker, anime=anime)
    if errores:
        return Reglas(False, " ".join(errores), None)
    return Reglas(True, "Todos los capítulos tienen idiomas admitidos.", variante_del_pack(entries, tracker, anime=anime))


def _decidir_proveedor_pack(
    episodios: list[dict], source_override: str | None, provider_override: str | None, conn,
) -> dict:
    """El proveedor del pack, decidido UNA vez para la carpeta y todos los
    capítulos, y de dónde sale. Por orden:

    1. El elegido a mano en Proveedor.
    2. El que trae el NOMBRE del archivo de algún capítulo (el primero que lo
       trae; si dos capítulos traen proveedores distintos, el pack se bloquea).
       Se aplica a todos, también a los que no lo traen.
    3. Con source WEB-DL y ningún nombre que lo diga, una sola consulta a TMDb
       para toda la temporada.

    Un código que solo aparece en una CARPETA de la ruta no cuenta (coincidencia
    débil, ver nomenclature.detectar_proveedor): solo se avisa.

    `por_capitulo` dice el proveedor que trae el nombre de cada capítulo, para
    no rehacer la propuesta de los que ya lo llevan."""
    from .nomenclature import ORIGEN_CARPETA, ORIGEN_NOMBRE, _infer_source_from_item, detectar_proveedor

    decision: dict[str, Any] = {"provider": None, "source": None, "detail": None, "conflicto": [],
                                "warnings": [], "errors": [], "por_capitulo": {}}
    # "" (SIN_PROVEEDOR) es "Sin proveedor" elegido a mano: también es una
    # decisión manual, no un "detecta tú".
    if provider_override is not None:
        decision.update(provider=provider_override or None, source="manual",
                        detail="elegido a mano" if provider_override else "sin proveedor, elegido a mano")
        return decision

    sources: dict[int, Optional[str]] = {}
    # Código visto solo en una carpeta -> capítulos donde pasa.
    debiles: dict[str, list] = {}
    primero: Optional[dict] = None
    for ep in episodios:
        sources[ep["id"]] = source_override or _infer_source_from_item(ep)
        codigo, origen = detectar_proveedor(ep, sources[ep["id"]])
        if origen == ORIGEN_NOMBRE:
            decision["por_capitulo"][ep["id"]] = codigo
            primero = primero or ep
        elif origen == ORIGEN_CARPETA:
            debiles.setdefault(codigo, []).append(ep.get("episode_number"))

    # Los avisos van antes de cualquier return y dicen QUÉ capítulos solo lo
    # encuentran en una carpeta: esa coincidencia no cuenta, pero no niega la
    # que otro capítulo trae en el nombre.
    del_pack = decision["por_capitulo"][primero["id"]] if primero is not None else None
    for codigo, numeros in debiles.items():
        capitulos = (f"el capítulo {numeros[0]}" if len(numeros) == 1
                     else f"los capítulos {', '.join(str(n) for n in numeros)}")
        aviso = (f"En {capitulos}, el proveedor {codigo} solo aparece en una carpeta de la ruta, no en "
                 "el nombre del archivo: esa coincidencia no cuenta.")
        if del_pack is None:
            aviso += " Elígelo en Proveedor si es correcto."
        elif codigo == del_pack and len(set(decision["por_capitulo"].values())) == 1:
            # Con proveedores distintos el pack no lleva ninguno hasta que se elige.
            aviso += f" El pack lleva {codigo} igualmente porque otro capítulo lo trae en el nombre."
        decision["warnings"].append(aviso)

    distintos = sorted(set(decision["por_capitulo"].values()))
    if len(distintos) > 1:
        # El asistente enseña el selector de Proveedor con este error; elegir
        # uno rehace el plan con provider_override, que ya no pasa por aquí.
        decision["conflicto"] = distintos
        decision["errors"].append(f"Los capítulos vienen de proveedores distintos ({', '.join(distintos)}): "
                                  "elige uno en Proveedor.")
    if primero is not None:
        con = len(decision["por_capitulo"])
        detalle = f"detectado en el nombre del archivo del capítulo {primero.get('episode_number')}"
        if con < len(episodios):
            detalle += f"; lo traen {con} de {len(episodios)} capítulos y se aplica a todos"
        decision.update(provider=decision["por_capitulo"][primero["id"]], source="file", detail=detalle)
        return decision

    if (sources.get(episodios[0]["id"]) or "").upper() == "WEB-DL":
        from .source_assistant import suggest_provider_for_item
        sugerencia = suggest_provider_for_item(episodios[0]["id"], conn=conn)
        if sugerencia.get("suggested"):
            decision.update(provider=sugerencia["suggested"], source="tmdb",
                            detail="sugerido por TMDb (plataformas donde se emite la serie)")
    return decision


def build_season_pack_plan(
    season_id: int, conn=None,
    source_override: str | None = None, provider_override: str | None = None,
    tag_override: str | None = None, title_override: str | None = None,
    idiomas_audio: dict | None = None,
    tracker: str = "emu",
) -> dict[str, Any]:
    """Build a dry-run plan for a season-pack upload. Never modifies the
    filesystem. Blocks (status="blocked") on: season not found, no episode
    available, episodes not all in the same folder, incomplete season, or
    an episode-vs-episode consistency mismatch — a season pack has no
    "warning, upload anyway" state, unlike a single file.

    `source_override`/`provider_override`/`tag_override` (set either by the
    automated-upload source-disparity gate, or by hand in the manual
    wizard's now-editable Source/Proveedor/Tag fields) are applied to every
    episode's own proposal — a pack requires every episode to share the same
    source anyway, so the override applies uniformly.

    `title_override` is the Título dropdown's pick (Spanish by default, or the
    original). A season has no nomenclature proposal row of its own to save it
    into, unlike a movie/episode, so it travels with the other overrides.

    `idiomas_audio` ({posición de audio: código}): el idioma elegido en el
    asistente para las pistas sin idioma. Una elección por posición vale para
    todos los capítulos: entra en el nombre del pack, en el de cada capítulo y,
    al subir, en el remux de cada uno (upload_queue, mismas posiciones).

    `tracker`: el de la subida (services/trackers.py). Su regla de idioma se aplica a cada capítulo y el plan lleva
    la `variante` de categoría que le toca al pack allí (None en eMuwarez, que es la de por defecto)."""
    idiomas_audio = _idiomas_del_pack(idiomas_audio)
    own = conn is None
    conn = conn or connect()
    try:
        empty = {
            "status": "blocked", "errors": [], "warnings": [],
            "season_pack_title": None, "pack_folder": None, "episodes": [],
        }

        season = _get_season_row(season_id, conn=conn)
        if not season:
            empty["errors"] = ["Temporada no encontrada."]
            return empty

        series = _get_series_row(season["parent_id"], conn=conn) if season.get("parent_id") else None
        series_title = (
            (title_override or "").strip()
            or (series or {}).get("title") or season.get("title") or "Serie"
        )
        # El año en que empezó ESTA temporada, como pide eMuwarez; sin fechas de emisión, el de la serie.
        year = anio_de_temporada(season, conn) or (series or {}).get("year") or season.get("year")

        all_episodes = _get_season_episodes(season_id, conn=conn)
        available_ids = {
            e["id"] for e in all_episodes if e.get("local_status") == LocalStatus.AVAILABLE.value
        }
        available_episodes = [e for e in all_episodes if e["id"] in available_ids]

        errors: list[str] = []

        if not available_episodes:
            errors.append("La temporada no tiene ningún episodio disponible.")
            empty["errors"] = errors
            return empty

        # Blocking (not just warning): an incomplete pack would silently
        # upload a partial season as if it were the whole thing.
        if len(available_episodes) < len(all_episodes):
            missing = sorted(
                e.get("episode_number") for e in all_episodes
                if e["id"] not in available_ids and e.get("episode_number") is not None
            )
            errors.append(
                f"Temporada incompleta: faltan {len(all_episodes) - len(available_episodes)} "
                f"episodio(s) por estar Disponible(s)"
                + (f" (capítulo(s) {', '.join(str(m) for m in missing)})" if missing else "") + "."
            )
            empty["errors"] = errors
            return empty

        from .library.carpeta import errores_de_temporada
        errors += errores_de_temporada(season, series, all_episodes)
        if errors:
            empty["errors"] = errors
            return empty

        # Every available episode must already live in the same directory
        # (the common Sonarr/Radarr convention: one folder per season).
        # Radarr/Sonarr-reported paths (raw convention, e.g. /data/media/…)
        # need mapping to where this app actually reaches the file (e.g. an
        # SSHFS/NFS mount) for every real filesystem check/operation — same
        # convention nomenclature.py::build_nomenclature_apply_plan follows
        # for a single file. Resolved once per episode, reused below.
        from .path_mapping import resolve_local_path
        local_paths: dict[int, Optional[str]] = {
            e["id"]: (resolve_local_path(e.get("path"), conn=conn) or e.get("path"))
            for e in available_episodes
        }

        dirs = {os.path.dirname(p or "") for p in local_paths.values()}
        dirs.discard("")
        if len(dirs) != 1:
            errors.append(
                "Los episodios de esta temporada no están todos en la misma carpeta, así que no "
                "se puede unificar el pack. Muévelos a una carpeta común."
            )
            empty["errors"] = errors
            return empty
        common_dir = next(iter(dirs))

        # Per-episode proposals — reused as-is, already compute real
        # codec/audio/provider (Phases 6A/6E), not recomputed here. Progress
        # published as each one completes so the wizard can show "Comprobando
        # N de M capítulos…" while this (possibly slow) request is in flight.
        grupos = [e.get("release_group") for e in available_episodes]
        release_tag = tag_override or tag_por_defecto(grupos, conn=conn)
        total = len(available_episodes)
        _clear_season_plan_cancel(season_id)
        _set_season_plan_progress(season_id, done=0, total=total)

        # Una sola decisión de proveedor para el pack y TODOS sus capítulos
        # (ver _decidir_proveedor_pack). Antes cada capítulo decidía el suyo y
        # el pack otro: la carpeta salía con "FLMN" y los capítulos sin él.
        decision = _decidir_proveedor_pack(available_episodes, source_override, provider_override, conn)
        provider = decision["provider"]
        warnings: list[str] = list(decision["warnings"])
        errors.extend(decision["errors"])

        episode_entries = []
        for i, ep in enumerate(available_episodes):
            # Checked BEFORE each episode, so closing the wizard stops the work
            # at the next boundary instead of at the end of the whole season.
            _raise_if_cancelled(season_id)
            # El progreso se publica ANTES de trabajar, con el capítulo que se
            # va a mirar. Publicándolo después, el asistente se quedaba en
            # "0 de N" y sin ningún nombre durante todo el primer capítulo —
            # que es justo el más lento, porque es el que paga la consulta del
            # título a TMDb — y a partir de ahí enseñaba el nombre del capítulo
            # YA TERMINADO mientras trabajaba en el siguiente.
            _set_season_plan_progress(season_id, done=i, total=total,
                                      current_title=ep.get("title"))
            # Al capítulo cuyo nombre ya trae el proveedor del pack no se le
            # fuerza nada (su propuesta guardada sigue valiendo); a los demás,
            # el del pack sin guardarla: es una decisión del pack, no suya.
            impuesto = provider if provider and decision["por_capitulo"].get(ep["id"]) != provider else None
            proposal = build_nomenclature_proposal(
                ep["id"], conn=conn,
                source_override=source_override, provider_override=impuesto or provider_override,
                tag_override=tag_override, title_override=title_override,
                # Lo que impone el pack (detectado o elegido a mano, también «Sin proveedor») no se
                # guarda como propuesta del capítulo: no es suya, y la caducaría. Los idiomas, igual.
                guardar=impuesto is None and provider_override is None and not idiomas_audio,
                idiomas_audio=idiomas_audio,
            )
            if ((provider or provider_override is not None)
                    and (proposal.get("provider_final") or None) != provider):
                # Una propuesta guardada editada a mano con otro proveedor: manda el del pack.
                proposal = build_nomenclature_proposal(
                    ep["id"], conn=conn, source_override=source_override,
                    provider_override=provider or "",
                    tag_override=tag_override, title_override=title_override, guardar=False,
                    idiomas_audio=idiomas_audio,
                )
            episode_entries.append({"episode": ep, "proposal": proposal})
        _set_season_plan_progress(season_id, done=total, total=total, current_title=None)

        errors.extend(_consistency_errors(episode_entries))
        anime = tracker != "emu" and es_anime_el_pack(season, conn)
        con_idiomas = _con_idiomas(episode_entries, idiomas_audio)
        errors.extend(_spanish_errors(con_idiomas, tracker, anime=anime))
        # Se suman a los avisos de la decisión del proveedor, no los sustituyen.
        for aviso in (_resolucion_del_pack(episode_entries)[1], _fuente_del_pack(episode_entries)[1]):
            if aviso:
                warnings.append(aviso)
        # Va aparte de `warnings`: el asistente lo enseña junto al selector de
        # idioma y lo quita en cuanto se elige, sin rehacer el plan.
        audio_warning = aviso_audio_sin_idioma_del_pack(
            _capitulos_con_audio_sin_idioma(episode_entries, conn, idiomas_audio))
        warnings.extend(_avisos_no_mkv(episode_entries))

        # Internal Source Tool comparison (name vs Radarr/Sonarr vs
        # MediaInfo-bitrate), computed once from the first available episode
        # — every episode already has to agree on source for the pack to be
        # valid at all, so this is representative of the whole season. Lets
        # the wizard show the same "blinking" alert + comparison link a
        # movie/episode gets right next to the season's own Source field.
        from .source_assistant import build_editable_nomenclature_fields
        campos_primero = build_editable_nomenclature_fields(available_episodes[0]["id"], conn=conn)
        source_comparison = campos_primero.get("source_comparison")
        aviso_source = campos_primero.get("source_mismatch_warning")
        if aviso_source:
            aviso_source = f"Capítulo {available_episodes[0].get('episode_number')}: {aviso_source}"

        # Del conjunto de capítulos, no del primero: ya no tienen por qué
        # coincidir en todo (ver _aggregate_pack_fields).
        pack_fields = _aggregate_pack_fields(episode_entries, conn, idiomas_audio)
        season_pack_title = _build_season_pack_title(
            title=series_title,
            year=year,
            season_number=season.get("season_number"),
            release_tag=release_tag,
            provider=provider,
            **pack_fields,
        )

        # La carpeta de Sonarr: la del pack se crea aparte, en la de subidas.
        pack_folder = common_dir

        episodes_out = []
        for entry in episode_entries:
            ep = entry["episode"]
            proposal = entry["proposal"]
            raw_source_path = ep.get("path")
            source_path = local_paths.get(ep["id"]) or raw_source_path
            proposed_filename = proposal.get("proposed_filename") or ep.get("title") or f"episode-{ep['id']}"
            # Cada capítulo lleva el Tag del pack, aunque su propuesta guardada
            # traiga otro (grupos mezclados): reconstruirla la sobrescribiría.
            # El nombre de archivo lleva "-tag" ya pasado por to_filesystem_name.
            viejo = to_filesystem_name(f"-{proposal.get('release_tag')}") if proposal.get("release_tag") else ""
            nuevo = to_filesystem_name(f"-{release_tag}") if release_tag else ""
            if viejo and viejo != nuevo and proposed_filename.endswith(viejo):
                proposed_filename = f"{proposed_filename[:-len(viejo)]}{nuevo}"
            elif not viejo and nuevo and proposal.get("proposed_filename") and not proposed_filename.endswith(nuevo):
                # Propuesta guardada sin tag (con «Subir sin grupo» activo): el capítulo lleva el del pack.
                proposed_filename = f"{proposed_filename}{nuevo}"
            ext = ""
            if source_path and os.path.isfile(source_path):
                ext = os.path.splitext(source_path)[1]
            episodes_out.append({
                "episode_id": ep["id"],
                "title": ep.get("title"),
                "episode_number": ep.get("episode_number"),
                "source_path": source_path,
                "raw_source_path": raw_source_path,
                # Cómo se llama dentro de la carpeta del pack, en la de subidas.
                "nombre": proposed_filename + ext,
                "proposed_filename": proposed_filename,
            })

        # Un nombre de más de 255 bytes no se puede crear: que se vea ahora, no
        # a mitad de la subida con la mitad de los capítulos renombrados.
        from .nomenclature import error_de_longitud
        for nombre in [e["nombre"] for e in episodes_out] + [
                _sanitize_pack_folder_name(season_pack_title)]:
            largo = error_de_longitud(nombre)
            if largo:
                errors.append(largo)

        status = "blocked" if errors else "valid"

        return {
            "status": status,
            "errors": errors,
            "warnings": warnings,
            "season_pack_title": season_pack_title,
            "pack_folder": pack_folder,
            "episodes": episodes_out,
            # Used internally to build the upload_jobs row's Uploadrr command
            # once queued for real (upload_queue.py's season branch), AND
            # part of the public schema now — the wizard's live title-preview
            # call needs it (a season opened from its series' own ficha has
            # no season_number on the wizard's `item` prop, only the plan has it).
            "season_number": season.get("season_number"),
            # Del conjunto, no del primer capítulo: es lo que se usó para
            # construir el título y lo que la vista previa del asistente
            # reutiliza al editar Source/Proveedor/Tag.
            "resolution": pack_fields.get("resolution"),
            "source": pack_fields.get("source"),
            "tmdb_id": (series or {}).get("tmdb_id"),
            "provider": provider,
            # De dónde sale el proveedor, para que el asistente lo diga.
            "provider_source": decision["source"],
            "provider_source_detail": decision["detail"],
            # Proveedores distintos en los nombres: el asistente deja elegir uno.
            "provider_conflict": decision["conflicto"],
            # Rest of the field breakdown used to build season_pack_title,
            # kept on the return dict so a caller (upload_queue.py) can
            # snapshot the full nomenclature breakdown for the job detail
            # page, not just the pieces build_season_pack_plan itself needs.
            "video_codec": pack_fields.get("video_codec"),
            "dynamic_range": pack_fields.get("dynamic_range"),
            "audio_summary": pack_fields.get("audio_summary"),
            "subtitle_summary": pack_fields.get("subtitle_summary"),
            "custom": pack_fields.get("custom", False),
            "release_tag": release_tag,
            "series_title": series_title,
            "title_options": _season_title_options(series, season, conn),
            "year": year,
            "source_comparison": source_comparison,
            # MediaInfo apunta a otro source que el nombre o Radarr/Sonarr (no bloquea).
            "source_mismatch_warning": aviso_source,
            # Pistas de audio sin idioma, para el selector del asistente, y lo elegido.
            "audio_warning": audio_warning,
            "pistas_sin_idioma": _pistas_sin_idioma_del_pack(episode_entries, idiomas_audio),
            "idiomas_audio": idiomas_audio or {},
            "idiomas_elegibles": opciones_de_idioma(),
            # La categoría del pack en el tracker de la subida (`--variante`); None, la de siempre.
            "variante": variante_del_pack(con_idiomas, tracker, anime=anime),
        }
    except SeasonPlanCancelled:
        # Not an error: the user closed the wizard, so there is nothing to
        # report and nothing was written (this function never touches disk).
        # The endpoint turns this into a 499-style "cancelled" answer.
        return {
            "status": "cancelled", "errors": [], "warnings": [],
            "season_pack_title": None, "pack_folder": None, "episodes": [],
        }
    finally:
        _clear_season_plan_cancel(season_id)
        if own:
            conn.close()


def _sanitize_pack_folder_name(name: str) -> str:
    """A season_pack_title is built from free-text metadata (title, tag...)
    and is safe to use as a torrent/release name, but not blindly as a
    filesystem folder name — strip path separators and the characters a
    Windows/SMB folder name rejects, and trim the whitespace/dots some
    filesystems reject at the edges of a name."""
    limpio = re.sub(r'[/\\<>:"|?*]', " ", name)
    return re.sub(r"\s+", " ", limpio).strip(" .")


def _episode_display_title(conn, ep: dict) -> str:
    """"Serie (Año) - SxxEyy - Título del capítulo" — the exact same
    canonical format Biblioteca/Subidas/Peticiones already use
    (library.py's content_display_title), plus the episode's own title
    (episode_own_name). Backs the wizard's per-episode "Ver MediaInfo"/
    "Ver Pistas" accordion headers, which previously showed the raw stored
    title verbatim ("Serie SxxEyy - Título"), inconsistent with this format
    used everywhere else."""
    from .library import content_display_title, episode_own_name
    base = content_display_title(conn, ep, scope="episode")
    own_name = episode_own_name(ep)
    return f"{base} - {own_name}" if own_name else base


def get_season_episode_names(
    season_id: int, conn=None,
    source_override: str | None = None, provider_override: str | None = None,
    tag_override: str | None = None, idiomas_audio: dict | None = None,
) -> dict:
    """Per-episode final torrent name + internal MKV title — backs the
    wizard's "Ver nombre de todos los capítulos" button (a season pack has
    no single "título del archivo interno", each episode file has its own).

    `source_override`/`provider_override`/`tag_override` — the season's own
    Source/Proveedor/Tag fields, if the user edited them by hand — applied
    uniformly to every episode, same as build_season_pack_plan(). Without
    this, each episode kept showing its own auto-detected values even after
    overriding the season pack's title, so they visibly disagreed. Lo mismo con
    `idiomas_audio`, los idiomas elegidos para las pistas sin idioma."""
    idiomas_audio = _idiomas_del_pack(idiomas_audio)
    own = conn is None
    conn = conn or connect()
    try:
        from .source_assistant import build_editable_nomenclature_fields

        all_episodes = _get_season_episodes(season_id, conn=conn)
        available = [e for e in all_episodes if e.get("local_status") == LocalStatus.AVAILABLE.value]
        out = []
        for ep in available:
            fields = build_editable_nomenclature_fields(
                ep["id"], conn=conn,
                source_override=source_override, provider_override=provider_override,
                tag_override=tag_override, idiomas_audio=idiomas_audio,
            )
            blocked = bool(fields.get("blocked"))
            out.append({
                "episode_id": ep["id"],
                "episode_number": ep.get("episode_number"),
                "title": ep.get("title"),
                # Mismo título que las cabeceras de "Ver MediaInfo"/"Ver
                # Remux": "Serie (Año) - SxxEyy - Título del capítulo".
                "display_title": _episode_display_title(conn, ep),
                "torrent_name": None if blocked else fields.get("torrent_name"),
                "internal_mkv_title": None if blocked else fields.get("internal_mkv_title"),
                "error": fields.get("error") if blocked else None,
            })
        return {"episodes": out}
    finally:
        if own:
            conn.close()


def get_season_episode_mediainfo(season_id: int, conn=None) -> dict:
    """Per-episode MediaInfo report — backs the wizard's "Ver MediaInfo"
    dropdown for a season target."""
    own = conn is None
    conn = conn or connect()
    try:
        from .media_info_service import build_mediainfo_report
        from .path_mapping import resolve_local_path, ruta_de_lectura
        from .source_assistant import build_editable_nomenclature_fields

        all_episodes = _get_season_episodes(season_id, conn=conn)
        available = [e for e in all_episodes if e.get("local_status") == LocalStatus.AVAILABLE.value]
        out = []
        # Name vs Radarr/Sonarr vs MediaInfo-bitrate cross-check (the
        # "Internal Source Tool" blinking link movies get) — computed ONCE,
        # from the first available episode, and reused for every episode
        # below. A season pack can only ever reach this screen when every
        # episode already agrees on source (build_season_pack_plan's
        # consistency check blocks the upload otherwise), so recomputing
        # this per episode would be redundant and re-run the engine's
        # (potentially slow) analysis needlessly.
        source_comparison = None
        if available:
            source_comparison = build_editable_nomenclature_fields(
                available[0]["id"], conn=conn,
            ).get("source_comparison")
        for ep in available:
            # Cuál de las dos rutas se lee: path_mapping.py::ruta_de_lectura.
            # Aquí importa que salga la del reintento y no la de antes de
            # renombrar: leyendo la vieja, la columna Source enseñaba un valor
            # ("WEBRIP", del nombre original) que no cuadraba con el nombre ya
            # aplicado ("BluRay") que se veía en todos los demás sitios.
            candidate_path = ruta_de_lectura(ep, conn=conn)
            local_path = resolve_local_path(candidate_path, conn=conn) or candidate_path
            # radarr_source: without it, the Source row's "eMuwarez" column
            # skips straight from "nombre del archivo" to the bitrate tool's
            # own estimate, silently disagreeing with the actually-applied
            # nomenclature (nomenclature.py::_infer_source_from_item, which
            # DOES fall back to Radarr/Sonarr before the bitrate tool) —
            # confirmed with real data (Los Tudor S02, 2026-07-30): showed
            # "WEBRip" here while the real season title said "BluRay".
            report = build_mediainfo_report(local_path or "", radarr_source=ep.get("source"))
            out.append({
                "episode_id": ep["id"],
                "episode_number": ep.get("episode_number"),
                "title": ep.get("title"),
                "display_title": _episode_display_title(conn, ep),
                "report": report,
                "source_comparison": source_comparison,
            })
        return {"episodes": out}
    finally:
        if own:
            conn.close()


def get_season_episode_remux_previews(season_id: int, conn=None, idiomas_audio: dict | None = None) -> dict:
    """Per-episode track remux plan — backs the wizard's "Ver Pistas"
    dropdown for a season target. Read-only preview only: manual per-track
    overrides aren't offered for season packs (each episode gets its own
    auto-computed plan applied as-is during the queued upload), salvo el
    idioma de las pistas sin idioma (`idiomas_audio`, por posición), que se
    elige una vez para todo el pack."""
    idiomas_audio = _idiomas_del_pack(idiomas_audio)
    own = conn is None
    conn = conn or connect()
    try:
        from .mkv_remux import build_remux_plan

        all_episodes = _get_season_episodes(season_id, conn=conn)
        available = [e for e in all_episodes if e.get("local_status") == LocalStatus.AVAILABLE.value]
        out = []
        for ep in available:
            plan = build_remux_plan(ep["id"], conn=conn,
                                    idiomas=idiomas_de_fichero(_ruta_del_remux(ep["id"], conn), idiomas_audio))
            out.append({
                "episode_id": ep["id"],
                "episode_number": ep.get("episode_number"),
                "title": ep.get("title"),
                "display_title": _episode_display_title(conn, ep),
                "plan": plan,
            })
        return {"episodes": out}
    finally:
        if own:
            conn.close()


def _ruta_del_remux(item_id: int, conn) -> Optional[str]:
    """El fichero que mira build_remux_plan para este capítulo."""
    from .mkv_remux import _get_target_path
    return _get_target_path(item_id, conn)[0]


def idiomas_de_fichero(ruta: Optional[str], idiomas_audio: dict | None) -> dict[int, str]:
    """Los idiomas elegidos para el pack ({posición de audio: código}) pasados a
    los ids de pista de UN fichero ({id de pista: código}), como los quiere el
    remux. Vacío si no hay nada elegido o el fichero no se puede leer."""
    from .mkv_remux import idiomas_elegidos, overrides_de_idiomas, read_tracks_json
    if not idiomas_audio or not ruta or not ruta.lower().endswith(".mkv") or not os.path.isfile(ruta):
        return {}
    leido = read_tracks_json(ruta)
    if not leido.get("ok"):
        return {}
    return idiomas_elegidos(overrides_de_idiomas(leido["data"], idiomas_audio))
