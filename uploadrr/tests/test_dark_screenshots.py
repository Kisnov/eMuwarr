"""Captures with no picture (almost black, flat) are retaken, and interlaced sources are deinterlaced (src/screenshots/generator.py)."""

import asyncio
import random

import pytest
from PIL import Image

from src.mediainfo import MediaInfoHandler
from src.screenshots import generator as gen

WIDTH, HEIGHT = 192, 108


@pytest.fixture
def generator(tmp_path, monkeypatch):
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)
    g = gen.ScreenshotGenerator({"SCREENS": {}}, str(tmp_path))
    g.tmp_dir = tmp_path
    g.min_image_size = 0
    # Captures are written relative to the working directory, as generate_screenshots chdirs into tmp/<uuid>.
    monkeypatch.chdir(tmp_path)
    return g


def _image(path, pixel):
    """An RGB image whose pixel (x, y) is pixel(x, y, rnd), with a fixed seed so every run draws the same one."""
    rnd = random.Random(7)
    img = Image.new("RGB", (WIDTH, HEIGHT))
    img.putdata([pixel(x, y, rnd) for y in range(HEIGHT) for x in range(WIDTH)])
    img.save(path)
    return str(path)


def _gray(v):
    return (v, v, v)


def _grainy_black(x, y, rnd):
    return _gray(rnd.randint(0, 20))


def _scene(x, y, rnd):
    return _gray(x * 255 // WIDTH)


def _night_with_lamp(x, y, rnd):
    # A dark street with a lamp: about 0.6% of the picture is bright, the rest is near black.
    return _gray(230) if x < 4 and y < 30 else _gray(rnd.randint(0, 25))


def _flat_gray(x, y, rnd):
    return _gray(128 + rnd.randint(-2, 2))


@pytest.mark.parametrize(
    ("pixel", "low_content"),
    [
        (_grainy_black, True),
        (_flat_gray, True),
        (lambda x, y, rnd: _gray(y * 30 // HEIGHT), True),  # fade to black: a faint gradient, all of it under 30
        (_scene, False),
        (_night_with_lamp, False),
    ],
)
def test_detects_near_black_or_flat_captures(generator, tmp_path, pixel, low_content):
    path = _image(tmp_path / "c.png", pixel)
    assert generator.is_low_content(path) is low_content


def test_grainy_black_passes_the_old_monochromatic_check(generator, tmp_path):
    # The reason for the new check: grain makes the random sample of is_monochromatic see different pixels.
    path = _image(tmp_path / "c.png", _grainy_black)
    assert not generator.is_monochromatic(path)
    assert generator.is_low_content(path)


def test_unreadable_image_is_not_low_content(generator, tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not a png")
    assert generator.is_low_content(str(path)) is False


def _fake_takes(generator, tmp_path, monkeypatch, is_dark_at):
    """_take_screenshot writes a dark capture when is_dark_at(ss_time) and a normal one otherwise."""
    takes = []

    async def take(file, output, ss_time, *args, **kwargs):
        takes.append(ss_time)
        _image(output, _grainy_black if is_dark_at(ss_time) else _scene)
        return (output, ss_time)

    monkeypatch.setattr(generator, "_take_screenshot", take)
    return takes


def _first_round(generator, tmp_path, times, is_dark_at):
    return [(_image(tmp_path / f"f-{i}.png", _grainy_black if is_dark_at(t) else _scene), t) for i, t in enumerate(times)]


def test_near_black_capture_is_retaken_at_another_time(generator, tmp_path, monkeypatch):
    def is_dark_at(t):
        return t == 600

    takes = _fake_takes(generator, tmp_path, monkeypatch, is_dark_at)
    first = _first_round(generator, tmp_path, [300, 600, 900], is_dark_at)

    valid = asyncio.run(generator._validate_and_retry({}, first, "v.mkv", "f", 1200, "none", 3))

    assert len(valid) == 3 and len(takes) == 1 and takes[0] != 600
    assert all(not generator.is_low_content(p) for p, _ in valid)
    assert not (tmp_path / "f-1.png").exists(), "the dark capture is removed so it is never uploaded"


def test_all_dark_uses_dark_captures_rather_than_fewer(generator, tmp_path, monkeypatch):
    def is_dark_at(_t):
        return True

    _fake_takes(generator, tmp_path, monkeypatch, is_dark_at)
    first = _first_round(generator, tmp_path, [300, 600], is_dark_at)

    valid = asyncio.run(generator._validate_and_retry({}, first, "v.mkv", "f", 1200, "none", 2))

    assert [t for _, t in valid] == [300, 600], "the first-round dark captures are kept, in order"
    leftovers = {p.name for p in tmp_path.glob("f-*.png")} - {gen.Path(p).name for p, _ in valid}
    assert not leftovers, "the dark retakes that were not used are removed"


def test_good_retakes_go_before_dark_captures(generator, tmp_path, monkeypatch):
    def is_dark_at(t):
        return t in (300, 600)

    takes = _fake_takes(generator, tmp_path, monkeypatch, is_dark_at)
    first = _first_round(generator, tmp_path, [300, 600, 900], is_dark_at)
    # Of the two retakes, the first lands on a dark time too.
    monkeypatch.setattr(generator, "_generate_valid_ss_times", lambda *a, **k: [300, 450])

    valid = asyncio.run(generator._validate_and_retry({}, first, "v.mkv", "f", 1200, "none", 3))

    assert takes == [300, 450]
    # The good ones (first round, then the good retake) and only then the first-round dark capture at 300.
    assert [(gen.Path(p).name, t) for p, t in valid] == [("f-2.png", 900), ("f-4.png", 450), ("f-0.png", 300)]
    assert generator.is_low_content(valid[-1][0])
    remaining = {p.name for p in tmp_path.glob("f-*.png")}
    assert remaining == {"f-0.png", "f-2.png", "f-4.png"}, "the unused dark first-round and retake captures are removed"


@pytest.mark.parametrize(
    ("resolution", "interlaced"),
    [("1080i", True), ("576i", True), ("480I", True), ("1080p", False), ("2160p", False), ("OTHER", False), ("", False), (None, False)],
)
def test_interlaced_follows_the_resolution(resolution, interlaced):
    assert gen.ScreenshotGenerator._is_interlaced({"resolution": resolution}) is interlaced


@pytest.fixture
def vf_for(generator, tmp_path, monkeypatch):
    calls = []

    class Process:
        returncode = 1

        async def communicate(self):
            return b"", b""

    async def fake_ffmpeg(*args, **_kwargs):
        calls.append(list(args))
        return Process()

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", fake_ffmpeg)

    def vf(interlaced, hdr=""):
        generator.interlaced = interlaced
        asyncio.run(generator._take_screenshot("v.mkv", str(tmp_path / "s.png"), 60, "", False, retries=1, hdr=hdr))
        args = calls[-1]
        return args[args.index("-vf") + 1]

    vf.calls = calls
    return vf


def test_interlaced_file_is_deinterlaced_first(vf_for):
    assert vf_for(True).startswith("yadif,")
    assert vf_for(True, hdr="HDR").startswith("yadif,zscale=")


def test_interlaced_dolby_vision_still_inits_vulkan(vf_for):
    assert vf_for(True, hdr="DV").startswith("yadif,libplacebo=")
    assert vf_for.calls[-1][1:3] == ["-init_hw_device", "vulkan"]


def test_progressive_file_is_not_deinterlaced(vf_for):
    assert "yadif" not in vf_for(False)


def test_generate_screenshots_sets_interlaced_from_the_resolution(generator, tmp_path, monkeypatch):
    seen = []

    async def fake_file_screenshots(*_args, **_kwargs):
        seen.append(generator.interlaced)
        return {"main": [], "episodes": {}}

    monkeypatch.setattr(generator, "_generate_file_screenshots", fake_file_screenshots)
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    generator.base_dir = tmp_path
    for resolution in ("1080i", "1080p"):
        asyncio.run(generator.generate_screenshots({"resolution": resolution}, "f", "u"))
    assert seen == [True, False]
