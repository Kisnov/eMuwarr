"""Tracker rule reasons in English: Lat-Team's language rules and each tracker's own limits."""
from __future__ import annotations

import dataclasses

from emuwarez_uploadrr.i18n import set_language
from emuwarez_uploadrr.services import trackers
from emuwarez_uploadrr.services.tracker_rules import rules_for, tracker_reason


def _item(audio, subs=None, original="English"):
    return {"audio_languages": audio, "subtitle_languages": subs, "original_language": original}


def test_lat_team_reasons_in_english():
    set_language("en")
    assert rules_for("lt", _item("eng / lat")).motivo == "Original audio and Latin American Spanish dub."
    assert rules_for("lt", _item("eng", subs="spa")).motivo == (
        "Original audio without a Latin American Spanish dub, with Spanish subtitles: it goes with [SUBS].")
    assert "[CAST]" in rules_for("lt", _item("eng / spa")).motivo
    refused = rules_for("lt", _item("eng", subs="fre"))
    assert not refused.permitido
    assert refused.motivo.startswith("Lat-Team requires the Latin American Spanish dub or, failing that,")
    assert rules_for("lt", _item("eng", original="Japanese")).motivo == (
        "Lat-Team requires the original audio (Japanese), and the audio (eng) does not have it.")


def test_tracker_limits_in_english():
    set_language("en")
    tracker = dataclasses.replace(trackers.obtener("dark"), movies_only=True, min_resolution=1080)
    assert tracker_reason(tracker, {"item_type": "series"}) == f"{tracker.nombre} only accepts movies."
    assert tracker_reason(tracker, {"item_type": "movie", "resolution": "720p"}) == (
        f"{tracker.nombre} only accepts 1080p or higher, and this copy is 720p.")
    banned = tracker.banned_groups[0]
    assert tracker_reason(tracker, {"item_type": "movie", "release_group": banned}) == (
        f"{tracker.nombre} does not accept releases from the {banned} group.")


def test_a_season_pack_limit_in_english():
    from emuwarez_uploadrr.services.season_pack import _limites_del_tracker

    set_language("en")
    entries = [{"episode": {"episode_number": n, "resolution": "720p"}, "proposal": {}} for n in (1, 2)]
    lines = _limites_del_tracker(entries, "ihd", None)
    assert lines and all(line.startswith("Episodes 1, 2: ") for line in lines)
