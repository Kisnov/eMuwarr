"""What each tracker sends, frozen: its ids for every category, type and resolution, the name it gives an upload, what
it refuses as adult content and the fixed values of its uploads (torrent comment, image hosts, duplicate search
groups). `tests/golden/trackers.json` was written from the nine hand-written classes before they became one
class that reads `data/trackers/<X>.json`: a tracker file change that moves any of this shows up here as a diff.

For an intended change: `python -m tests.test_trackers_dorado --regenerar` from `uploadrr/`, and review the JSON diff.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

from src.trackers.unit3d_tabla import class_for

GOLDEN = Path(__file__).resolve().parent / "golden" / "trackers.json"
TRACKERS = sorted(p.stem for p in (Path(__file__).resolve().parents[1] / "data" / "trackers").glob("*.json"))

CATEGORIES = ("MOVIE", "TV", "MUSIC", "OTHER")
VARIANTS = (None, "anime", "latino", "anime_catalan", "unknown")
TYPES = ("DISC", "REMUX", "ENCODE", "WEBDL", "WEBRIP", "HDTV", "SD", "FLAC", "OTHER")
NO_CODEC = "<no video_codec>"  # meta without the key at all
CODECS = (NO_CODEC, None, "", "AVC", "H.264", "h264", "x264", "HEVC", "H.265", "x265", "X265", "AV1", "VP9", "MPEG-2",
          "VC-1")
RESOLUTIONS = ("8640p", "4320p", "2160p", "1440p", "1080p", "1080i", "720p", "576p", "576i", "540p", "480p", "480i",
               "OTHER", "")


def _mi(audio=(), text=()) -> Dict[str, Any]:
    tracks: List[Dict[str, Any]] = [{"@type": "General"}]
    tracks += [{"@type": "Audio", **t} for t in audio]
    tracks += [{"@type": "Text", **t} for t in text]
    return {"media": {"track": tracks}}


_LONG = "Una Pelicula Con Un Titulo Muy Largo " * 6
NAMES: Dict[str, Dict[str, Any]] = {
    "english": {"name": "Movie 2024 1080p BluRay DUAL DD+ 5.1 x264-GRUPO", "title": "Movie", "aka": "",
                "original_title": "Movie", "original_language": "en", "tag": "-GRUPO", "resolution": "1080p",
                "type": "ENCODE"},
    "multi_and_dual_words": {"name": "DUALITY 2024 2160p WEB-DL MULTI DUAL DD+ 5.1 H.265-GRUPO", "title": "DUALITY",
                             "aka": "", "original_title": "DUALITY", "original_language": "en", "tag": "-GRUPO"},
    "spanish_original": {"name": "The Title AKA El Titulo 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "The Title",
                         "aka": "AKA El Titulo", "original_title": "El Titulo", "original_language": "es",
                         "tmdb_original_language": "es", "tag": "-GRUPO"},
    # The app gives -tmdb and no -imdb, so there is no AKA: the original title takes the English one's place.
    "spanish_original_without_aka": {"name": "The Title 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "The Title",
                                     "aka": "", "original_title": "El Titulo", "original_language": "es",
                                     "tmdb_original_language": "es", "tag": "-GRUPO"},
    # `--no-aka` drops it from the name only: the metadata still has it.
    "spanish_original_no_aka_flag": {"name": "The Title 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "The Title",
                                     "aka": "AKA El Titulo", "no_aka": True, "original_title": "El Titulo",
                                     "original_language": "es", "tmdb_original_language": "es", "tag": "-GRUPO"},
    "aka": {"name": "Movie AKA Otra 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "Movie", "aka": "AKA Otra",
            "original_title": "Otra", "original_language": "fr", "tag": "-GRUPO"},
    "no_group": {"name": "Movie 2024 1080p WEB-DL DD+ 5.1 H.264", "title": "Movie", "aka": "", "original_title": "Movie",
                 "original_language": "en", "tag": "", "no_tag": True},
    "long_with_aka": {"name": f"{_LONG}AKA {_LONG}2024 1080p WEBDL DD+ 5.1 H.264-GRUPO", "title": _LONG.strip(),
                      "aka": f"AKA {_LONG}".strip(), "original_title": _LONG.strip(), "original_language": "en",
                      "tag": "-GRUPO", "resolution": "1080p", "type": "WEBDL"},
    "too_long_anyway": {"name": f"{_LONG * 2}2024 1080p WEBDL DD+ 5.1 H.264-GRUPO", "title": (_LONG * 2).strip(),
                        "aka": "", "original_title": (_LONG * 2).strip(), "original_language": "en", "tag": "-GRUPO",
                        "resolution": "1080p", "type": "WEBDL"},
    "latino_dub": {"name": "Movie 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "Movie", "aka": "", "tag": "-GRUPO",
                   "original_title": "Movie", "original_language": "en",
                   "mediainfo": _mi([{"Language": "en"}, {"Language": "es-419"}])},
    "castilian_dub": {"name": "Movie 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "Movie", "aka": "",
                      "tag": "-GRUPO", "original_title": "Movie", "original_language": "en",
                      "mediainfo": _mi([{"Language": "en"}, {"Language": "es-ES"}])},
    "spanish_subtitles": {"name": "Movie 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "Movie", "aka": "",
                          "tag": "-GRUPO", "original_title": "Movie", "original_language": "en",
                          "mediainfo": _mi([{"Language": "en"}], [{"Language": "es"}])},
    "castilian_dub_no_group": {"name": "Movie 2024 1080p WEB-DL DD+ 5.1 H.264", "title": "Movie", "aka": "", "tag": "",
                               "no_tag": True, "original_title": "Movie", "original_language": "en",
                               "mediainfo": _mi([{"Language": "en"}, {"Language": "es", "Title": "Castellano"}])},
    "castilian_dub_long": {"name": f"{_LONG * 2}2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": (_LONG * 2).strip(),
                           "aka": "", "tag": "-GRUPO", "original_title": (_LONG * 2).strip(), "original_language": "en",
                           "mediainfo": _mi([{"Language": "en"}, {"Language": "es-ES"}])},
}
_DUB = {"name": "Movie 2024 1080p WEB-DL DD+ 5.1 H.264-GRUPO", "title": "Movie", "aka": "", "tag": "-GRUPO",
        "original_title": "Movie", "original_language": "en"}
NAMES.update({
    # A Castilian track that is only the commentary doesn't make it a Castilian dub.
    "castilian_commentary_only": {**_DUB, "mediainfo": _mi([{"Language": "en"},
                                                              {"Language": "es-ES", "Title": "Comentario del director"}])},
    "latino_by_track_title": {**_DUB, "mediainfo": _mi([{"Language": "en"}, {"Language": "es", "Title": "Latino 5.1"}])},
    "spanish_by_language_name": {**_DUB, "mediainfo": _mi([{"Language": "en"}, {"Language_String2": "Spanish"}])},
    "english_us_is_not_latino": {**_DUB, "mediainfo": _mi([{"Language": "en-US"}], [{"Language": "es"}])},
    "tracks_by_stream_kind": {**_DUB, "mediainfo": {"media": {"track": [
        {"StreamKind_String": "Audio", "Language": "en"}, {"StreamKind_String": "Audio", "Language": "es-ES"}]}}},
    "spanish_original_by_tmdb_code": {**_DUB, "original_language": "Spanish", "tmdb_original_language": "es",
                                      "mediainfo": _mi([{"Language": "es-ES"}])},
    "spanish_original_by_language_name": {**_DUB, "original_language": "Spanish",
                                          "mediainfo": _mi([{"Language": "es-ES"}])},
    "no_tag_with_a_tag": {**_DUB, "no_tag": True, "mediainfo": _mi([{"Language": "en"}, {"Language": "es-ES"}])},
    # 250 characters that only pass 255 once DUAL is written the long way.
    "long_only_after_replacing": {"name": f"{'A' * 207} 2024 1080p WEB-DL DUAL DD+ 5.1 H.264-GRUPO", "title": "A" * 207,
                                  "aka": "", "original_title": "A" * 207, "original_language": "en", "tag": "-GRUPO"},
})
# meta with every slot of the templates, as videoprocessor leaves it: the English trackers build their own name from it.
_SLOTS = {"category": "MOVIE", "type": "WEBDL", "title": "Movie", "aka": "AKA Eiga", "year": "2024", "resolution": "1080p",
          "service": "NF", "source": "WEB", "audio": "DDP 5.1", "video_encode": "H.264", "video_codec": "AVC",
          "lang": "DUAL", "edition": "Remastered", "tag": "-GRUPO", "original_title": "Eiga", "original_language": "ja",
          "name": "Movie AKA Eiga 2024 Remastered 1080p NF WEB-DL DUAL DDP 5.1 H.264-GRUPO",
          **dict.fromkeys(("cut", "ratio", "repack", "region", "uhd", "hdr", "season", "episode", "episode_title", "part",
                           "3D", "dvd_size", "is_disc"), "")}
NAMES.update({
    "full_original_and_english": {**_SLOTS, "mediainfo": _mi([{"Language": "ja"}, {"Language": "en"}])},
    "full_original_only": {**_SLOTS, "mediainfo": _mi([{"Language": "ja"}])},
    "full_english_and_spanish": {**_SLOTS, "aka": "", "original_language": "en",
                                 "mediainfo": _mi([{"Language": "en"}, {"Language": "es-ES"}])},
    "full_series": {**_SLOTS, "category": "TV", "season": "S01", "series_name_shared": False,
                    "name": "Movie 2024 AKA Eiga S01 Remastered 1080p NF WEB-DL DUAL DDP 5.1 H.264-GRUPO",
                    "mediainfo": _mi([{"Language": "ja"}, {"Language": "de"}])},
})
ADULT: Dict[str, Dict[str, Any]] = {
    "nothing": {},
    "drama": {"keywords": "drama, war"},
    "xxx_flag": {"xxx": True},
    "adult": {"adult": True},
    "adult_erotic": {"adult": True, "keywords": "erotic, drama"},
    "erotic_not_adult": {"keywords": "erotic"},
    "xxx_name_adult": {"adult": True, "uuid": "Something.XXX.1080p"},
    "xxx_name_not_adult": {"uuid": "Something.XXX.1080p"},
    "adult_porn": {"adult": True, "keywords": "porn"},
    "adult_hentai": {"adult": True, "keywords": "anime, hentai"},
    "adult_sex": {"adult": True, "keywords": "sex"},
    "adult_animation": {"adult": True, "keywords": "animation"},
    "animation_not_adult": {"keywords": "animation, sex"},
    "adult_keyword_inside_another": {"adult": True, "keywords": "sexuality, pornography"},
}
CONFIG = {"TRACKERS": {t: {"api_key": "x"} for t in TRACKERS}, "DEFAULT": {}}


def snapshot(tracker: str) -> Dict[str, Any]:
    """Everything `tracker`'s class decides, as plain JSON."""
    cls = class_for(tracker)  # not load_trackers: to upload, it leaves out a tracker whose ids are unchecked
    obj = cls(config=CONFIG)
    run = asyncio.run
    return {
        "fixed": {
            "tracker": obj.tracker, "type": obj.type, "domain": obj.domain,
            "upload_url": obj.upload_url, "search_url": obj.search_url,
            "allowed_imghosts": list(obj.allowed_imghosts), "banned_groups": list(obj.banned_groups),
            "comentario_torrent": obj.comentario_torrent, "defaults": dict(obj.defaults),
            "resolution_groups": obj.resolution_groups, "category_groups": obj.category_groups,
        },
        "category": {f"{c}|{v}": run(obj.get_cat_id({"category": c, "variante": v}))
                     for c in CATEGORIES for v in VARIANTS},
        "type": {f"{t}|{c}": run(obj.get_type_id({"type": t} if c == NO_CODEC else {"type": t, "video_codec": c}))
                 for t in TYPES for c in CODECS},
        "resolution": {r: run(obj.get_res_id({"resolution": r})) for r in RESOLUTIONS},
        "name": {key: obj.edit_name(dict(meta)) for key, meta in NAMES.items()},
        "adult": {key: list(run(obj.banned_content(dict(meta)))) for key, meta in ADULT.items()},
    }


def test_every_tracker_file_is_in_the_golden_file():
    assert sorted(json.loads(GOLDEN.read_text(encoding="utf-8"))) == TRACKERS


@pytest.mark.parametrize("tracker", TRACKERS)
def test_the_tracker_sends_what_it_always_sent(tracker):
    assert snapshot(tracker) == json.loads(GOLDEN.read_text(encoding="utf-8"))[tracker]


if __name__ == "__main__":
    if "--regenerar" not in sys.argv:
        sys.exit("python -m tests.test_trackers_dorado --regenerar")
    GOLDEN.write_text(json.dumps({t: snapshot(t) for t in TRACKERS}, ensure_ascii=False, indent=1) + "\n",
                      encoding="utf-8")
    print(f"{GOLDEN} written")
