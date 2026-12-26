"""Track notices read from a MediaInfo report: things in the file worth a look before uploading, never a block.

- Forced subtitles marked wrong. The forced mark decides which subtitle a player turns on by itself
  (`mkv_remux._default_subtitle_id`), so a full track marked forced, or a forced one left unmarked, changes what the
  viewer gets. It only speaks when a language has two or more subtitle tracks with an element count (MediaInfo's
  `ElementCount`, from the MKV statistics tags) and a clear gap between a short one and a long one: a file without
  those counts says nothing.
- An audio track that doesn't last as long as the video. The usual case is a Spanish dub taken from a PAL DVD (25 fps)
  and muxed with a film-speed video (23.976 fps) without being stretched back: it is about 4 % shorter and drifts out
  of sync. Commentary and audio description tracks are left out.

Pure: it takes the parsed MediaInfo JSON and returns translated sentences.
"""
from __future__ import annotations

import math
from typing import Any, Optional

from ..i18n import t
from . import media_probe

# A subtitle track this short next to the longest of its language is a forced one; this long, a full one.
FORCED_MAX_RATIO = 0.25
FULL_MIN_RATIO = 0.5

# An audio track whose length differs from the video's by this much (both) gets a notice.
DURATION_MIN_RATIO = 0.03
DURATION_MIN_SECONDS = 20.0
# Below this the video is too short for a percentage to mean anything (a sample, a test file).
DURATION_MIN_VIDEO_SECONDS = 60.0
# A PAL speed-up (25 / 23.976) makes the dub 4.1 % shorter: this band of shorter audio names it as the likely cause.
PAL_BAND = (0.035, 0.05)


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _clock(seconds: float) -> str:
    whole = int(round(seconds))
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def forced_subtitle_notices(info: dict) -> list[str]:
    """One sentence per subtitle track whose forced mark doesn't fit its length next to the others of its language."""
    from .media_info_service import track_language
    from .mkv_remux import _is_forced
    from .spam_signatures import is_advert

    by_language: dict[str, list[tuple[int, int, bool | None]]] = {}
    texts = [tr for tr in media_probe.media_tracks(info) if tr.get("@type") == "Text"]
    for position, track in enumerate(texts, 1):
        count = _number(track.get("ElementCount"))
        language = track_language(track)
        # An advert track is flagged by its own check; it is no forced/full candidate.
        if not count or language == "UND" or is_advert(track):
            continue
        flag = str(track.get("Forced") or "").strip().lower()
        if _is_forced({"forced_track": flag == "yes", "track_name": track.get("Title")}):
            forced = True
        else:
            forced = False if flag == "no" else None
        by_language.setdefault(language, []).append((position, int(count), forced))

    notices: list[str] = []
    for language, tracks in by_language.items():
        if len(tracks) < 2:
            continue
        longest = max(count for _, count, _ in tracks)
        # Without a clearly short track there is no forced/full split to judge (two full ones, two forced ones).
        if not any(count <= longest * FORCED_MAX_RATIO for _, count, _ in tracks):
            continue
        for position, count, forced in tracks:
            if forced and count >= longest * FULL_MIN_RATIO:
                notices.append(t("El subtítulo {n} ({language}) está marcado como forzado, pero parece completo: "
                                 "tiene {count} líneas y el forzado de ese idioma muchas menos. Un reproductor lo "
                                 "activaría solo en lugar del forzado.", n=position, language=language, count=count))
            elif forced is False and count <= longest * FORCED_MAX_RATIO:
                notices.append(t("El subtítulo {n} ({language}) parece forzado ({count} líneas frente a {longest} del "
                                 "completo), pero no está marcado como forzado ni lo dice su nombre.",
                                 n=position, language=language, count=count, longest=longest))
    return notices


def audio_duration_notices(info: dict) -> list[str]:
    """One sentence per main audio track that is 3 % (and 20 s) longer or shorter than the video."""
    from .media_info_service import es_secundaria, track_language

    tracks = media_probe.media_tracks(info)
    video = _number(media_probe.first_track(info, "Video").get("Duration")) or _number(
        media_probe.first_track(info, "General").get("Duration"))
    if not video or video < DURATION_MIN_VIDEO_SECONDS:
        return []
    audio = [tr for tr in tracks if tr.get("@type") == "Audio"]
    notices: list[str] = []
    for position, track in enumerate(audio, 1):
        length = _number(track.get("Duration"))
        # Commentary and audio description are left out even when they are all the audio there is.
        if es_secundaria(track) or not length:
            continue
        gap = length - video
        ratio = abs(gap) / video
        if ratio < DURATION_MIN_RATIO or abs(gap) < DURATION_MIN_SECONDS:
            continue
        values = {"n": position, "language": track_language(track), "audio": _clock(length),
                  "video": _clock(video), "percent": round(ratio * 100)}
        sentence = (t("La pista de audio {n} ({language}) dura {audio} y el vídeo {video}: un {percent} % menos.",
                      **values) if gap < 0 else
                    t("La pista de audio {n} ({language}) dura {audio} y el vídeo {video}: un {percent} % más.",
                      **values))
        # A PAL dub on a film-speed video is shorter; longer audio is another story (a PAL video, a wrong cut).
        cause = (t("Suele ser un doblaje de una copia PAL (25 fps) sin ajustar, que se va desincronizando.")
                 if gap < 0 and PAL_BAND[0] <= ratio <= PAL_BAND[1] else
                 t("Puede estar desincronizada o faltarle un trozo."))
        notices.append(f"{sentence} {cause}")
    return notices


def track_notices(info: dict) -> dict[str, list[str]]:
    """Both kinds of notice, by kind; empty lists when there is nothing to say."""
    return {"forced_subtitles": forced_subtitle_notices(info), "audio_duration": audio_duration_notices(info)}
