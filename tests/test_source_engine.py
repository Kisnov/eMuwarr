"""Unit tests for services/source_engine — pure functions, hand-built profile
dicts, no subprocess calls. Fast and hermetic by design; real-tool/pipeline
coverage lives in test_source_engine_realfiles.py.
"""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.services.source_engine import profile
from emuwarez_uploadrr.services.source_engine.constants import CANDIDATES, certainty_label
from emuwarez_uploadrr.services.source_engine import evidence as ev
from emuwarez_uploadrr.services.source_engine import names, scoring, transcode


# ---------------------------------------------------------------------------
# profile.py
# ---------------------------------------------------------------------------

def test_build_video_prefers_mediainfo_over_ffprobe():
    mi = {"media": {"track": [
        {"@type": "Video", "Format": "AVC", "Width": "1920", "Height": "1080",
         "FrameRate": "23.976", "BitDepth": "8", "Encoded_Library": "x264 - core 165",
         "Encoded_Library_Settings": "crf=18.0 / keyint=250"},
    ]}}
    ff = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720}]}
    video = profile.build_video(mi, ff)
    assert video["codec"] == "AVC"
    assert video["width"] == 1920 and video["height"] == 1080
    assert video["encoder_settings"] == "crf=18.0 / keyint=250"


def test_build_video_falls_back_to_ffprobe_when_no_mediainfo():
    ff = {"streams": [{"codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160,
                        "avg_frame_rate": "24000/1001"}]}
    video = profile.build_video(None, ff)
    assert video["codec"] == "hevc"
    assert video["width"] == 3840
    assert abs(video["fps"] - 23.976) < 0.01


def test_lossless_audio_detected_via_compression_mode():
    mi = {"media": {"track": [
        {"@type": "Audio", "Format": "FLAC", "Compression_Mode": "Lossless"},
        {"@type": "Audio", "Format": "AC-3", "Compression_Mode": "Lossy"},
    ]}}
    tracks = profile.build_audio_tracks(mi, None, None)
    assert tracks[0]["lossless"] is True
    assert tracks[1]["lossless"] is False


def test_subtitle_kind_classification():
    mi = {"media": {"track": [
        {"@type": "Text", "Format": "PGS"},
        {"@type": "Text", "Format": "UTF-8"},
    ]}}
    subs = profile.build_subtitle_tracks(mi, None, None)
    assert subs[0]["kind"] == "bitmap"
    assert subs[1]["kind"] == "text"  # un SRT, que MediaInfo llama "UTF-8"


def test_los_capitulos_de_mkvmerge_se_cuentan_por_num_entries():
    container = profile.build_container(None, None, {"chapters": [{"num_entries": 8}]}, extension="mkv")
    assert container["chapter_count"] == 8
    # Con varias ediciones, la más larga: no se suman.
    dos = profile.build_container(None, None, {"chapters": [{"num_entries": 4}, {"num_entries": 5}]}, extension="mkv")
    assert dos["chapter_count"] == 5


@pytest.mark.parametrize("ancho, alto, esperado", [
    (1280, 534, []),                    # 720p en cinemascope: no es SD
    (720, 576, ["resolution_sd"]),
    (3840, 1600, ["resolution_uhd"]),   # UHD en cinemascope
    (1920, 1080, []),
])
def test_la_resolucion_mira_tambien_la_anchura(ancho, alto, esperado):
    senales = ev.resolution_signal({"video": {"width": ancho, "height": alto}})
    assert [e.feature for e in senales] == esperado


def test_el_muestreo_pide_segundos_repartidos_por_la_duracion(monkeypatch):
    from emuwarez_uploadrr.services.source_engine import proc, sampling
    from emuwarez_uploadrr.services.source_engine.budget import Budget
    intervalos = []

    def falso(tool, args, *, timeout):
        intervalos.append(args[args.index("-read_intervals") + 1])
        return proc.ToolResult(tool=tool, ok=True, returncode=0, duration_s=0.0, stdout='{"packets": []}')

    monkeypatch.setattr(proc, "run", falso)
    sampling.sample_bitstream("x.mkv", duration_s=6000.0, budget=Budget(10))
    assert sorted(intervalos, key=lambda i: float(i.split("%")[0])) == [
        "120.00%+#180", "1500.00%+#180", "3000.00%+#180", "4500.00%+#180", "5700.00%+#180"]


def test_sin_duracion_no_se_muestrea():
    from emuwarez_uploadrr.services.source_engine import sampling
    from emuwarez_uploadrr.services.source_engine.budget import Budget
    resultado = sampling.sample_bitstream("x.mkv", duration_s=None, budget=Budget(10))
    assert resultado.coverage == 0.0 and resultado.skipped_reason == "duración desconocida"


def test_file_info_bitrate_calculation():
    info = profile.build_file_info(size_bytes=100_000_000, duration_s=100.0)
    assert info["total_bitrate_calculated_bps"] == 100_000_000 * 8 / 100.0


def test_file_info_handles_missing_duration():
    info = profile.build_file_info(size_bytes=100, duration_s=None)
    assert info["total_bitrate_calculated_bps"] is None


def test_normalization_bpppf_formula():
    video = {"width": 1920, "height": 1080, "fps": 24.0, "reported_bitrate_bps": 1920 * 1080 * 24 * 0.1}
    file_info = {"total_bitrate_calculated_bps": video["reported_bitrate_bps"]}
    norm = profile.build_normalization(video, file_info, audio_tracks=[])
    assert abs(norm["bits_per_pixel_per_frame"] - 0.1) < 1e-6


def test_normalization_none_when_missing_dimensions():
    norm = profile.build_normalization({"width": None, "height": None, "fps": None}, {}, [])
    assert norm["bits_per_pixel_per_frame"] is None


# ---------------------------------------------------------------------------
# names.py
# ---------------------------------------------------------------------------

def test_track_name_tags_commentary_multilanguage():
    assert names.tag_track_name("Director's Commentary")["commentary"] is True
    assert names.tag_track_name("Comentario del director")["commentary"] is True
    assert names.tag_track_name("Commentaire du réalisateur")["commentary"] is True
    assert names.tag_track_name("Español 5.1")["commentary"] is False


def test_track_name_tags_forced_and_sdh():
    assert names.tag_track_name("Forced")["forced"] is True
    assert names.tag_track_name("Forzados")["forced"] is True
    assert names.tag_track_name("English SDH")["hearing_impaired"] is True


def test_track_name_none_is_all_false():
    tags = names.tag_track_name(None)
    assert all(v is False for v in tags.values())


# ---------------------------------------------------------------------------
# transcode.py
# ---------------------------------------------------------------------------

def test_transcode_signals_detect_x264_fingerprint():
    video = {"encoder": "x264 - core 165", "encoder_settings": "crf=18.0 / pass=2 / keyint=250"}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.has_encoder_fingerprint is True
    assert sig.crf == 18.0
    assert sig.two_pass is True
    assert sig.keyint == 250
    # Deliberately NOT > 0.8: a confirmed genuine Netflix WEB-DL reporting
    # rc=2pass proved two-pass isn't a reliable re-encode tell either (see
    # transcode.py's docstring) — it gets the same modest weight as a plain
    # single-pass fingerprint now, not extra confidence.
    assert 0.3 < sig.video_transcode_probability < 0.6


def test_transcode_signals_detect_real_x264_twopass_format():
    """x264 reports its own rate-control mode as "rc=2pass"/"rc=1pass" — NOT
    "pass=2". The original regex only matched the latter (never seen in a
    real x264 dump) and so never actually detected two-pass at all."""
    video = {"encoder": "x264 - core 164", "encoder_settings": "rc=2pass / bitrate=8000 / keyint=96"}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.two_pass is True

    video_1pass = {"encoder": "x264", "encoder_settings": "rc=1pass / crf=18.0"}
    sig_1pass = transcode.analyze_transcode_signals(video_1pass)
    assert sig_1pass.two_pass is False


def test_transcode_signals_no_fingerprint_favors_untouched():
    video = {"encoder": "", "encoder_settings": ""}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.has_encoder_fingerprint is False
    assert sig.video_transcode_probability < 0.3
    assert sig.video_stream_untouched_probability > 0.6


def test_transcode_never_reaches_100_percent_certainty():
    video = {"encoder": "x264", "encoder_settings": "crf=16.0"}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.video_stream_untouched_probability >= 0.05
    video2 = {}
    sig2 = transcode.analyze_transcode_signals(video2)
    assert sig2.video_transcode_probability > 0.0


def test_resize_evidence_ignores_standard_macroblock_padding():
    video = {"coded_width": 1920, "coded_height": 1088, "width": 1920, "height": 1080}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.resize_evidence is False


def test_resize_evidence_flags_real_resize():
    video = {"coded_width": 1920, "coded_height": 1080, "width": 1280, "height": 720}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.resize_evidence is True


# ---------------------------------------------------------------------------
# evidence.py
# ---------------------------------------------------------------------------

def _base_profile(**overrides) -> dict:
    base = {
        "container": {"format": "Matroska", "is_fragmented": False, "chapter_count": 0, "attachment_count": 0},
        "video": {"width": 1920, "height": 1080, "fps": 24.0, "scan_type": "Progressive",
                   "hdr": False, "dolby_vision": False, "codec": "AVC",
                   "encoder_settings": None, "coded_width": 1920, "coded_height": 1080},
        "audio_tracks": [],
        "subtitle_tracks": [],
        "topology": {"chapter_count": 0, "pgs_count": 0, "vobsub_count": 0, "text_subtitle_count": 0},
        "normalization": {"bits_per_pixel_per_frame": None, "video_share_of_file": None},
    }
    base.update(overrides)
    return base


def test_structural_single_file_always_penalizes_fbd_fdvd():
    result = ev.structural_single_file(_base_profile())
    assert len(result) == 1
    contrib = result[0].contributions
    assert contrib["FBD"] < -50 and contrib["FDVD"] < -50
    for other in CANDIDATES:
        if other not in ("FBD", "FDVD"):
            assert contrib[other] == 0.0


def test_bitrate_normalization_favors_bdremux_at_high_bpppf():
    profile_dict = _base_profile(normalization={"bits_per_pixel_per_frame": 0.30, "video_share_of_file": 0.9})
    result = ev.bitrate_normalization_signal(profile_dict)
    contrib = result[0].contributions
    assert contrib["BDRemux"] > contrib["SD"]
    assert contrib["BDRemux"] > contrib["HDTV"]


def test_bitrate_normalization_favors_webrip_over_bdremux_at_low_bpppf():
    profile_dict = _base_profile(normalization={"bits_per_pixel_per_frame": 0.06, "video_share_of_file": 0.8})
    result = ev.bitrate_normalization_signal(profile_dict)
    contrib = result[0].contributions
    assert contrib["WEBRIP"] > contrib["BDRemux"]


def test_bitrate_normalization_never_favors_sd():
    """SD is deliberately absent from _BPPF_RANGES — MPEG-2 (DVD-era codec)
    is inefficient enough that a genuine DVD rip commonly lands at a
    moderate-to-high bpppf despite its low absolute Mbps once normalized for
    resolution/fps, so a low-bpppf reading is NOT evidence of SD. SD
    detection is left to resolution_signal/video_codec_signal instead."""
    for bpppf in (0.02, 0.1, 0.3, 0.5):
        profile_dict = _base_profile(normalization={"bits_per_pixel_per_frame": bpppf, "video_share_of_file": 0.8})
        result = ev.bitrate_normalization_signal(profile_dict)
        assert result[0].contributions["SD"] == 0.0


def test_no_evidence_when_bpppf_missing():
    assert ev.bitrate_normalization_signal(_base_profile()) == []


def test_resolution_signal_penalizes_disc_tiers_at_sd():
    result = ev.resolution_signal(_base_profile(video={"width": 720, "height": 480}))
    contrib = result[0].contributions
    assert contrib["SD"] > 0
    assert contrib["BDRemux"] < 0
    assert contrib["MHD"] < 0


def test_pgs_alone_does_not_dominate_bdremux():
    """Spec section 27: PGS alone must not decide BDRemux — its contribution
    has to be small enough that other evidence can easily outweigh it."""
    profile_dict = _base_profile(
        subtitle_tracks=[{"kind": "bitmap", "codec": "PGS"}],
        topology={"chapter_count": 0, "pgs_count": 1, "vobsub_count": 0, "text_subtitle_count": 0},
    )
    result = ev.subtitle_profile_signal(profile_dict)
    contrib = result[0].contributions["BDRemux"]
    # A single medium-strength, moderate-reliability signal should stay well
    # under the weight of a strong/very_strong one (e.g. structural, ~90+).
    assert 0 < contrib < 15


def test_pgs_subtitles_does_not_heavily_favor_bluray_over_mhd():
    """Regression: PGS presence used to give BluRay more than double MHD's
    credit (7 vs 3) with no technical justification — an MHD re-encode
    keeps the disc's original PGS track just as readily as a "regular"
    BluRay re-encode (subs are tiny, re-encoders rarely re-author them
    regardless of how hard they compress the video). This alone explained
    a real misclassification (Chappie, 2026-07-28) where PGS was the ONLY
    signal separating the two candidates by any meaningful margin."""
    profile_dict = _base_profile(
        subtitle_tracks=[{"kind": "bitmap", "codec": "PGS"}, {"kind": "bitmap", "codec": "PGS"}],
        topology={"chapter_count": 0, "pgs_count": 2, "vobsub_count": 0, "text_subtitle_count": 0},
    )
    contrib = ev.subtitle_profile_signal(profile_dict)[0].contributions
    assert contrib["BluRay"] > contrib["MHD"] > 0
    assert contrib["BluRay"] - contrib["MHD"] <= 1


def test_transcode_fingerprint_weighs_bluray_and_mhd_equally():
    """Regression: the weak/ambiguous encoder-fingerprint signal gave BluRay
    4x weight vs MHD's 3x with no justification — both are re-encodes by
    definition, so a bare fingerprint can't discriminate between re-encode
    tiers, only "re-encoded at all" vs "genuinely untouched"."""
    video = {"encoder": "x264 - core 165", "encoder_settings": "crf=18.0 / keyint=250"}
    sig = transcode.analyze_transcode_signals(video)
    contrib = ev.transcode_signal(_base_profile(), sig)[0].contributions
    assert contrib["BluRay"] == contrib["MHD"]


def test_video_codec_mpeg2_favors_sd_hdtv():
    result = ev.video_codec_signal(_base_profile(video={"codec": "MPEG-2 Video"}))
    contrib = result[0].contributions
    assert contrib["SD"] > 0 and contrib["HDTV"] > 0
    assert contrib["BDRemux"] < 0


def test_transcode_signal_adds_strong_dedicated_bdremux_penalty_when_fingerprint_present():
    """A hand-encoder fingerprint is only ambiguous for WEB-DL (see
    transcode.py's docstring) — for BDRemux/FBD it's near-decisive, since a
    genuine disc remux/full-disc copy should never carry one at all. Must be
    its OWN strong/high-reliability entry, not just a bump to the existing
    weak WEB-DL-shared one (that would also loosen the deliberately weak
    WEB-DL calibration)."""
    video = {"encoder": "x264 - core 165", "encoder_settings": "crf=18.0 / keyint=250"}
    signals = transcode.analyze_transcode_signals(video)
    assert signals.has_encoder_fingerprint is True

    result = ev.transcode_signal(_base_profile(), signals)
    assert len(result) == 2
    fingerprint_entry = result[1]
    assert fingerprint_entry.strength == "strong"
    assert fingerprint_entry.contributions["BDRemux"] <= -25
    assert fingerprint_entry.contributions["FBD"] <= -15


def test_encoder_fingerprint_can_flip_winner_away_from_bdremux():
    """Regression: in production, a file literally named "...BDRemux x264..."
    (a re-encode, per its own encoder fingerprint) kept winning BDRemux
    because a realistic in-range bitrate reading easily outweighed the old,
    very weak fingerprint penalty. The new dedicated strong penalty must be
    able to overrule that on its own."""
    video = {"encoder": "x264 - core 165", "encoder_settings": "crf=18.0 / keyint=250"}
    signals = transcode.analyze_transcode_signals(video)
    transcode_evidence = ev.transcode_signal(_base_profile(), signals)

    # A realistic "perfectly in BDRemux's range" bitrate-normalization
    # reading (peak=14, same as bitrate_normalization_signal's own peak).
    bitrate_evidence = ev.Evidence(
        feature="bits_per_pixel_per_frame", value=0.3,
        contributions=ev._c(BDRemux=14, BluRay=6),
        strength="medium", reliability=0.5, explanation="test bitrate signal",
    )
    result = scoring.score_candidates([*transcode_evidence, bitrate_evidence])
    assert result.winner.label != "BDRemux"


def test_transcode_signals_detect_fast_effort_preset():
    """x264's veryfast-or-faster preset tier (ref<=1, subme<=2 — verified
    against x264's own published preset defaults). Real case (Los Tudor
    S02, 2026-07-30): tied WEB-DL with WEBRIP before this existed."""
    video = {"encoder": "x264 core 120", "encoder_settings": (
        "cabac=1 / ref=1 / deblock=1:0:0 / analyse=0x1:0x111 / me=hex / subme=2 / "
        "trellis=0 / 8x8dct=0 / mixed_ref=0 / weightp=1 / rc=2pass / mbtree=1 / bitrate=3500"
    )}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.fast_effort_preset_signature is True
    assert sig.video_transcode_probability >= 0.8


def test_transcode_signals_slow_preset_not_flagged_as_fast():
    """A confirmed genuine "NF WEB-DL" release (Sirens S01) uses a slow/
    high-quality preset (ref=3-4, subme=10) even on its own 2-pass-with-
    bitrate episodes — must NOT be flagged as a fast/low-effort re-encode
    (CRF-vs-two-pass alone was already checked and found unreliable)."""
    video = {"encoder": "x264 core 148", "encoder_settings": (
        "cabac=1 / ref=3 / deblock=1:0:0 / analyse=0x1:0x111 / me=umh / subme=10 / "
        "trellis=2 / 8x8dct=0 / mixed_ref=1 / weightp=2 / rc=2pass / mbtree=1 / bitrate=5000"
    )}
    sig = transcode.analyze_transcode_signals(video)
    assert sig.fast_effort_preset_signature is False


def test_transcode_signal_adds_strong_dedicated_webdl_penalty_for_fast_preset():
    video = {"encoder": "x264 core 120", "encoder_settings": (
        "cabac=1 / ref=1 / subme=2 / trellis=0 / 8x8dct=0 / me=hex / rc=2pass / bitrate=3500"
    )}
    signals = transcode.analyze_transcode_signals(video)
    assert signals.fast_effort_preset_signature is True

    result = ev.transcode_signal(_base_profile(), signals)
    assert len(result) == 3
    fast_preset_entry = result[2]
    assert fast_preset_entry.strength == "strong"
    assert fast_preset_entry.contributions["WEB-DL"] <= -25


def test_fast_effort_preset_flips_winner_away_from_webdl():
    """Real case (Los Tudor S02, 2026-07-30): a fast/low-effort encoder
    preset (x264 "veryfast" tier) tied WEB-DL with WEBRIP even though a
    genuine WEB-DL structurally can't be encoded that way — the new
    dedicated strong penalty must be able to overrule an otherwise-similar
    bitrate reading on its own."""
    video = {"encoder": "x264 core 120", "encoder_settings": (
        "cabac=1 / ref=1 / subme=2 / trellis=0 / 8x8dct=0 / me=hex / rc=2pass / bitrate=3500"
    )}
    signals = transcode.analyze_transcode_signals(video)
    transcode_evidence = ev.transcode_signal(_base_profile(), signals)

    bitrate_evidence = ev.Evidence(
        feature="bits_per_pixel_per_frame", value=0.3,
        contributions=ev._c(**{"WEB-DL": 14, "WEBRIP": 12}),
        strength="medium", reliability=0.5, explanation="test bitrate signal",
    )
    result = scoring.score_candidates([*transcode_evidence, bitrate_evidence])
    assert result.winner.label != "WEB-DL"


def test_bluray_compat_flag_detected():
    profile_dict = _base_profile(video={"encoder_settings": "cabac=1 / bluray_compat=1 / crf=18.0"})
    result = ev.bluray_compat_flag(profile_dict)
    assert len(result) == 1
    assert result[0].contributions["BluRay"] > 0


def test_bluray_compat_flag_absent_when_zero():
    profile_dict = _base_profile(video={"encoder_settings": "cabac=1 / bluray_compat=0"})
    assert ev.bluray_compat_flag(profile_dict) == []


# ---------------------------------------------------------------------------
# scoring.py — the mandatory invariants (spec sections 17-19)
# ---------------------------------------------------------------------------

def _mk_evidence(**per_candidate: float) -> ev.Evidence:
    contrib = {c: 0.0 for c in CANDIDATES}
    contrib.update(per_candidate)
    return ev.Evidence(feature="test", value=None, contributions=contrib,
                        strength="strong", reliability=1.0, explanation="test evidence")


def test_scoring_always_returns_all_nine_candidates():
    result = scoring.score_candidates([_mk_evidence(BluRay=10)])
    assert len(result.ranking) == len(CANDIDATES)
    assert {c.label for c in result.ranking} == set(CANDIDATES)


def test_scoring_normalized_scores_sum_to_one():
    result = scoring.score_candidates([_mk_evidence(BluRay=10, HDTV=-5)])
    total = sum(c.normalized_score for c in result.ranking)
    assert abs(total - 1.0) < 1e-6


def test_scoring_never_returns_unknown_even_with_no_evidence():
    result = scoring.score_candidates([])
    assert result.winner.label in CANDIDATES
    assert result.winner.label != "unknown"


def test_scoring_winner_has_highest_raw_score():
    result = scoring.score_candidates([_mk_evidence(BDRemux=50, SD=-10)])
    assert result.winner.label == "BDRemux"
    assert result.winner.raw_score == max(c.raw_score for c in result.ranking)


def test_scoring_margin_shrinks_as_scores_converge():
    close = scoring.score_candidates([_mk_evidence(BluRay=10.1, MHD=10.0)])
    far = scoring.score_candidates([_mk_evidence(BluRay=50.0, MHD=-10.0)])
    assert close.margin_pp < far.margin_pp


def test_certainty_label_thresholds():
    assert certainty_label(10) == "alto"
    assert certainty_label(5) == "medio"
    assert certainty_label(2) == "bajo"


def test_scoring_deterministic():
    evidence_list = [_mk_evidence(BluRay=12, HDTV=-3), _mk_evidence(MHD=4)]
    r1 = scoring.score_candidates(evidence_list)
    r2 = scoring.score_candidates(evidence_list)
    assert [c.raw_score for c in r1.ranking] == [c.raw_score for c in r2.ranking]
    assert [c.label for c in r1.ranking] == [c.label for c in r2.ranking]


def test_explanation_mentions_winner_and_runner_up():
    result = scoring.score_candidates([_mk_evidence(WEBRIP=20, HDTV=15)])
    explanation = scoring.build_explanation([_mk_evidence(WEBRIP=20, HDTV=15)], result)
    assert result.winner.label in explanation["winner"]
    assert "winner_vs_runner_up" in explanation


def test_evidence_strength_within_bounds():
    result = scoring.score_candidates([_mk_evidence(BluRay=5) for _ in range(20)])
    assert 0.0 <= result.evidence_strength <= 1.0


def test_un_analisis_a_medias_no_se_guarda(tmp_path, monkeypatch):
    """Con el disco despertando, MediaInfo o el muestreo no llegan a tiempo:
    eso no puede quedarse en la caché para siempre."""
    from emuwarez_uploadrr import database
    from emuwarez_uploadrr.services.source_engine import cache, engine
    from emuwarez_uploadrr.services.source_engine.proc import ToolResult

    f = tmp_path / "peli.mkv"
    f.write_bytes(b"\0" * 1000)
    falla = ToolResult(tool="mediainfo", ok=False, returncode=None, duration_s=5.0, error="timeout")
    bien = ToolResult(tool="x", ok=True, returncode=0, duration_s=0.1)
    monkeypatch.setattr(engine.tools, "mediainfo_full", lambda *a, **k: (None, falla))
    monkeypatch.setattr(engine.tools, "ffprobe_format_streams", lambda *a, **k: ({"streams": [], "format": {}}, bien))
    monkeypatch.setattr(engine.tools, "mkvmerge_identify", lambda *a, **k: ({"tracks": []}, bien))
    monkeypatch.setattr(engine, "sample_bitstream", lambda *a, **k: None)
    guardados = []
    monkeypatch.setattr(cache, "put", lambda *a, **k: guardados.append(a))

    conn = database.connect(tmp_path / "c.db")
    database.init_db(conn)
    result = engine.analyze(str(f), conn=conn)
    assert result["partial"] == "MediaInfo, muestreo al 0 %"
    assert guardados == []


def _ventana(monkeypatch, flags: str):
    """La ventana que sale de unos paquetes: "K" keyframe, "_" el resto."""
    from emuwarez_uploadrr.services.source_engine import proc, sampling
    paquetes = [{"flags": "K__" if f == "K" else "___"} for f in flags]
    monkeypatch.setattr(proc, "run", lambda tool, args, *, timeout: proc.ToolResult(
        tool=tool, ok=True, returncode=0, duration_s=0.0, stdout=json.dumps({"packets": paquetes})))
    return sampling._one_window("x.mkv", 50.0, 100.0, 3.0)


def test_el_gop_cuenta_su_keyframe_y_descarta_el_resto_corto(monkeypatch):
    ventana = _ventana(monkeypatch, "K" + "_" * 23 + "K" + "_" * 23 + "K" + "_" * 5)
    assert ventana.gop_lengths == [24, 24] and ventana.keyframe_count == 3


def test_un_gop_que_no_cabe_en_la_ventana_cuenta_como_minimo(monkeypatch):
    assert _ventana(monkeypatch, "K" + "_" * 179).gop_lengths == [180]
    assert _ventana(monkeypatch, "_" * 180).gop_lengths == [180]
    # Al final del archivo la ventana viene corta y su resto no cuenta.
    assert _ventana(monkeypatch, "K" + "_" * 5).gop_lengths == []


def _senal_gop(gop: int) -> dict:
    from emuwarez_uploadrr.services.source_engine.sampling import FrameWindow, SampleResult
    muestra = SampleResult(windows=[FrameWindow(position_pct=50.0, ok=True, gop_lengths=[gop])],
                           positions_requested=1, positions_completed=1, coverage=1.0, duration_s=0.0)
    return next(e for e in ev.sampling_signal(muestra) if e.feature == "sampled_gop_length").contributions


def test_el_gop_corto_es_de_disco_y_el_largo_de_reencode():
    assert _senal_gop(24)["BDRemux"] > 0
    largo = _senal_gop(160)
    assert largo["BDRemux"] < 0 < largo["BluRay"]
    assert not ev.sampling_signal(None)


def test_sin_huella_de_encoder_tambien_suma_para_bdremux():
    senales = transcode.analyze_transcode_signals({"encoder": None, "encoder_settings": None})
    contribuciones = ev.transcode_signal({}, senales)[0].contributions
    assert contribuciones["BDRemux"] > 0 and contribuciones["WEB-DL"] > 0


def test_un_mp4_no_es_fragmentado_si_ffprobe_no_contesto():
    assert profile.build_container(None, None, None, extension="mp4")["is_fragmented"] is False
    assert profile.build_container(None, {"format": {"format_name": "mov"}}, None, extension="mp4")["is_fragmented"] is True


def test_mediainfo_indica_solo_con_certeza_alta_del_motor():
    from emuwarez_uploadrr.services.source_assistant import _mediainfo_confirmado
    motor = lambda certeza: {"from_mediainfo_bitrate": "BluRay", "mediainfo_reencoded": False,
                             "engine": {"prediction": {"label": "BluRay", "certainty": certeza}}}
    assert _mediainfo_confirmado(motor("alto")) is True
    assert _mediainfo_confirmado(motor("bajo")) is False
    # Sin el motor sigue la regla de la estimación simple.
    assert _mediainfo_confirmado({"from_mediainfo_bitrate": "WEB-DL", "mediainfo_reencoded": False}) is True


def test_el_relleno_de_anchura_de_hevc_no_es_un_redimensionado():
    sig = transcode.analyze_transcode_signals(
        {"width": 1916, "height": 1076, "coded_width": 1920, "coded_height": 1080})
    assert sig.resize_evidence is False


def test_un_titulo_de_pista_mal_codificado_no_rompe_el_analisis():
    """MediaInfo lo da como objeto; names.tag_track_name esperaba texto."""
    raro = {"@dt": "binary.base64", "#value": "QXVkaW8="}
    mi = {"media": {"track": [{"@type": "Audio", "Format": "AC-3", "Title": raro, "Language": raro},
                              {"@type": "Text", "Format": "UTF-8", "Title": raro}]}}
    audio = profile.build_audio_tracks(mi, None, None)
    subs = profile.build_subtitle_tracks(mi, None, None)
    assert audio[0]["title"] is None and audio[0]["language"] is None and subs[0]["title"] is None
    assert names.tag_all_tracks(audio) == {0: names.tag_track_name(None)}


def test_el_bitrate_se_compara_en_equivalente_avc():
    """Un WEB-DL en HEVC va a la mitad de bitrate que uno en AVC: con los
    rangos de AVC salía por debajo de todos."""
    norm = {"bits_per_pixel_per_frame": 0.033, "video_share_of_file": 0.9}
    hevc = _base_profile(video={"width": 1920, "height": 1080, "codec": "HEVC"}, normalization=norm)
    avc = _base_profile(video={"width": 1920, "height": 1080, "codec": "AVC"}, normalization=norm)
    pico = ev.STRENGTH_WEIGHT["medium"] * 0.5 * 14.0
    assert ev.bitrate_normalization_signal(hevc)[0].effective()["WEB-DL"] == pytest.approx(pico)
    assert ev.bitrate_normalization_signal(avc)[0].effective()["WEB-DL"] < pico


def test_en_sd_el_bitrate_no_puntua():
    sd = _base_profile(video={"width": 640, "height": 480, "codec": "AVC"},
                       normalization={"bits_per_pixel_per_frame": 0.15, "video_share_of_file": 0.9})
    assert ev.bitrate_normalization_signal(sd) == []


def test_contenedor_de_ffmpeg_y_fps_enteros_apuntan_a_webrip():
    lavf = ev.ffmpeg_muxer_signal(_base_profile(container={"format": "Matroska", "muxing_application": "Lavf61.7.100"}))
    assert lavf[0].contributions["WEBRIP"] > 0 > lavf[0].contributions["BluRay"]
    assert ev.ffmpeg_muxer_signal(_base_profile(container={"format": "Matroska", "muxing_application": "libebml v1.4.5"})) == []
    assert ev.integer_frame_rate_signal(_base_profile(video={"fps": 30.0}))[0].contributions["WEBRIP"] > 0
    for fps in (23.976, 25.0, 29.97, None):
        assert ev.integer_frame_rate_signal(_base_profile(video={"fps": fps})) == []


def test_el_muestreo_solo_aporta_el_gop():
    from emuwarez_uploadrr.services.source_engine.sampling import FrameWindow, SampleResult
    muestra = SampleResult(windows=[FrameWindow(position_pct=50.0, ok=True, gop_lengths=[60])],
                           positions_requested=1, positions_completed=1, coverage=1.0, duration_s=0.0)
    assert ev.sampling_signal(muestra) == []  # un GOP medio no dice nada, y ya no hay otra señal de muestreo


def test_el_muxer_sale_de_ffprobe_si_mediainfo_no_lo_dice():
    ff = {"format": {"duration": "10", "tags": {"encoder": "Lavf61.7.100"}}}
    assert profile.build_container(None, ff, None, extension="mp4")["muxing_application"] == "Lavf61.7.100"
    mi = {"media": {"track": [{"@type": "General", "Encoded_Application": "mkvmerge v80"}]}}
    assert profile.build_container(mi, ff, None, extension="mkv")["muxing_application"] == "mkvmerge v80"
