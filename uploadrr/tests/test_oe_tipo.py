"""OE's type id: an encode goes to x265, x264 or AV1 by its video codec; the other types by their token."""
import asyncio

import pytest

from src.trackers.unit3d_tabla import class_for
OE = class_for("OE")


def _type_id(type_, codec=None):
    oe = OE(config={"TRACKERS": {"OE": {"api_key": "x"}}, "DEFAULT": {}})
    return asyncio.run(oe.get_type_id({"type": type_, "video_codec": codec}))


@pytest.mark.parametrize("codec, type_id", [("HEVC", "10"), ("x265", "10"), ("H.265", "10"), ("AVC", "15"),
                                            ("x264", "15"), ("H.264", "15"), ("AV1", "14"), (None, "16"), ("VP9", "16")])
def test_an_encode_goes_by_its_codec(codec, type_id):
    assert _type_id("ENCODE", codec) == type_id


@pytest.mark.parametrize("type_, type_id", [("DISC", "19"), ("REMUX", "20"), ("WEBDL", "21")])
def test_the_other_types_go_by_their_token(type_, type_id):
    assert _type_id(type_, "AVC") == type_id
