"""InfinityHD's name: Uploadrr's, with its language tag spelled Dual-Audio / Multi."""
from __future__ import annotations

import pytest

from src.trackers.unit3d_tabla import class_for
IHD = class_for("IHD")


@pytest.mark.parametrize("name, esperado", [
    ("Dune 2021 1080p BluRay DUAL DTS-HD MA 5.1 x264-GRP", "Dune 2021 1080p BluRay Dual-Audio DTS-HD MA 5.1 x264-GRP"),
    ("Dune 2021 1080p BluRay MULTI DTS-HD MA 5.1 x264-GRP", "Dune 2021 1080p BluRay Multi DTS-HD MA 5.1 x264-GRP"),
    ("Dune 2021 1080p BluRay DTS-HD MA 5.1 x264-GRP", "Dune 2021 1080p BluRay DTS-HD MA 5.1 x264-GRP"),
    ("Dualism 2021 1080p WEB-DL DD+ 5.1 H.264", "Dualism 2021 1080p WEB-DL DD+ 5.1 H.264"),
])
def test_language_tag(name, esperado):
    assert IHD(config={}).edit_name({"name": name, "original_language": "en"}) == esperado


def test_the_name_fits_255_characters():
    assert len(IHD(config={}).edit_name({"name": "A" * 300, "original_language": "en"})) == 255
