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
    # The reason for the new check: grain gives is_monochromatic different pixels.
    path = _image(tmp_path / "c.png", _grainy_black)
    assert not generator.is_monochromatic(path)
    assert generator.is_low_content(path)


def test_the_frame_stats_text_does_not_count_as_picture(generator, tmp_path):
    img = Image.new("RGB", (720, 480))
    img.paste((255, 255, 255), (10, 10, 160, 94))  # where the text goes
    img.save(tmp_path / "blank.png")
    img.paste((200, 180, 90), (300, 200, 600, 400))
    img.save(tmp_path / "scene.png")
    blank, scene = str(tmp_path / "blank.png"), str(tmp_path / "scene.png")

    assert not generator.is_monochromatic(blank)
    generator.screens = {"frame_stats": True}
    assert generator.is_monochromatic(blank) and generator.is_low_content(blank)
    assert not generator.is_monochromatic(scene) and not generator.is_low_content(scene)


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


def _film(generator, monkeypatch, frame_at):
    """_take_screenshot writes the picture frame_at(second) gives, or fails when it gives None. Returns the seconds."""
    takes = []

    async def take(file, output, ss_time, *args, **kwargs):
        takes.append(ss_time)
        pixel = frame_at(ss_time)
        return pixel and (_image(output, pixel), ss_time)

    monkeypatch.setattr(generator, "_take_screenshot", take)
    return takes


def _black(x, y, rnd):
    return _gray(0)


def _frames(*pixels):
    """The picture of each take in turn; the last one from then on."""
    left = list(pixels)
    return lambda _t: left.pop(0) if len(left) > 1 else left[0]


def test_blank_captures_are_retaken_until_there_are_enough(generator, tmp_path, monkeypatch):
    takes = _film(generator, monkeypatch, _frames(_black, _black, _scene, _black, _scene))
    first = [(_image(tmp_path / f"f-{i}.png", _black), t) for i, t in enumerate([100, 200])]

    valid = asyncio.run(generator._validate_and_retry({}, first, "v.mkv", "f", 1200, "none", 2))

    assert len(takes) == 5, "two retakes blank, then one of two, then the one left"
    assert [t for _, t in valid] == [takes[2], takes[4]]
    assert {p.name for p in tmp_path.glob("f-*.png")} == {gen.Path(p).name for p, _ in valid}, "blank ones are deleted"


@pytest.mark.parametrize(("frames", "takes", "kept"), [
    ((_black,), 2 * gen.MAX_RETAKES, 0),
    ((_grainy_black,), 2, 2),  # a dark capture is better than none: only one round looks for a better one
    ((None,), 2, 0),  # ffmpeg fails: _take_screenshot has already tried three times
    ((None, _black), 2 + gen.MAX_RETAKES - 1, 0),  # the failed one isn't retaken along with the blank one
])
def test_the_rounds_of_retakes_are_bounded(generator, tmp_path, monkeypatch, frames, takes, kept):
    seconds = _film(generator, monkeypatch, _frames(*frames))

    valid = asyncio.run(generator._validate_and_retry({}, [None, None], "v.mkv", "f", 1200, "none", 2))

    assert (len(seconds), len(valid)) == (takes, kept)
    assert len(list(tmp_path.glob("f-*.png"))) == kept


def test_a_dark_capture_counts_when_only_blank_ones_are_retaken(generator, tmp_path, monkeypatch):
    seconds = _film(generator, monkeypatch, _frames(_grainy_black, _black))
    first = [(_image(tmp_path / f"f-{i}.png", pixel), t) for i, (pixel, t) in enumerate([(_grainy_black, 100), (_black, 200)])]

    assert len(asyncio.run(generator._validate_and_retry({}, first, "v.mkv", "f", 1200, "none", 2))) == 2
    assert len(seconds) == 2


def test_a_retake_looks_anywhere_and_never_writes_over_a_capture(generator, tmp_path, monkeypatch):
    monkeypatch.setattr(random, "uniform", lambda a, b: b)
    seconds = _film(generator, monkeypatch, _frames(_scene))
    first = [(_image(tmp_path / "f [1]-0.png", _scene), 100), None]

    valid = asyncio.run(generator._validate_and_retry({}, first, "v.mkv", "f [1]", 1000, "none", 2))

    assert seconds == [900]
    assert [gen.Path(p).name for p, _ in valid] == ["f [1]-0.png", "f [1]-1.png"]


def test_a_single_retake_looks_anywhere_in_the_film(generator, monkeypatch):
    # From 10% to 90%: it used to stay in the first 30%, so a dark beginning spoiled every retake.
    monkeypatch.setattr(random, "uniform", lambda a, b: b)
    assert generator._generate_valid_ss_times(1000, 1, spread=True) == [900]
    assert generator._generate_valid_ss_times(1000, 1) == [300]


@pytest.mark.parametrize(("frame", "min_size", "returncode", "runs", "file"), [
    (_scene, 0, 0, 1, True),
    (_black, 0, 0, 1, False),
    (lambda x, y, rnd: _gray(2 if x == 5 else 0), 0, 0, 1, False),  # x264's black: a few pixels are not quite 0
    (lambda x, y, rnd: _gray(255 if x == y == 0 else 0), 0, 0, 1, True),  # one lit pixel: dark, but a picture
    (lambda x, y, rnd: _gray(6 if x == 5 else 0), 0, 0, 1, True),  # a faint title: more than compression leaves
    (_scene, 10**6, 0, 1, False),  # too small
    (None, 0, 0, 1, False),  # no frame at that second: ffmpeg writes nothing and says nothing
    (_scene, 0, 1, 3, False),  # it failed: tried again, and what it left is deleted
])
def test_a_second_with_no_picture_is_taken_once(generator, tmp_path, monkeypatch, frame, min_size, returncode, runs, file):
    commands = []

    class Ffmpeg:
        async def communicate(self):
            return b"", b""

    async def run(*args, **_kwargs):
        commands.append(args)
        if frame:
            _image(args[-1], frame)
        Ffmpeg.returncode = returncode
        return Ffmpeg()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", run)
    generator.min_image_size = min_size
    output = str(tmp_path / "f-0.png")

    taken = asyncio.run(generator._take_screenshot("v.mkv", output, 60, "none", False))
    assert taken == (None if returncode else (output, 60))
    assert (len(commands), gen.Path(output).exists()) == (runs, file)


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
