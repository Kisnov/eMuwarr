"""Lossless PNG optimization of the screenshots with the oxipng binary (src/screenshots/generator.py)."""

import asyncio

from src.mediainfo import MediaInfoHandler
from src.screenshots import generator as gen


def _generator(monkeypatch, tmp_path, binary, screens):
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)
    monkeypatch.setattr(gen, "OXIPNG", binary)
    return gen.ScreenshotGenerator({"SCREENS": screens}, str(tmp_path))


def _fake_oxipng(monkeypatch, returncode, stderr=b""):
    calls = []

    class Process:
        async def communicate(self):
            return b"", stderr

    async def fake_exec(*args, **_kwargs):
        calls.append(list(args))
        process = Process()
        process.returncode = returncode
        return process

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", fake_exec)
    return calls


def test_replaces_the_png_once_oxipng_has_finished(monkeypatch, tmp_path):
    generator = _generator(monkeypatch, tmp_path, "/usr/local/bin/oxipng", {"use_oxipng": True, "oxipng_level": 2})
    png = tmp_path / "s.png"
    png.write_bytes(b"original")
    calls = []

    class Process:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def fake_exec(*args, **_kwargs):
        calls.append(list(args))
        (tmp_path / "s.png.oxipng").write_bytes(b"optimized")
        return Process()

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", fake_exec)
    asyncio.run(generator._optimize_image(png))
    assert calls == [["/usr/local/bin/oxipng", "-o", "2", "--out", f"{png}.oxipng", "--", str(png)]]
    assert png.read_bytes() == b"optimized"
    assert not (tmp_path / "s.png.oxipng").exists()


def test_a_failure_only_warns(monkeypatch, tmp_path):
    generator = _generator(monkeypatch, tmp_path, "/usr/local/bin/oxipng", {"use_oxipng": True})
    _fake_oxipng(monkeypatch, 1, b"Invalid PNG header")
    warnings = []
    monkeypatch.setattr(gen.log, "warning", warnings.append)
    asyncio.run(generator._optimize_image(tmp_path / "s.png"))
    assert len(warnings) == 1 and "Invalid PNG header" in warnings[0]


def test_without_the_binary_it_is_off(monkeypatch, tmp_path):
    assert not _generator(monkeypatch, tmp_path, None, {"use_oxipng": True}).use_oxipng
    assert _generator(monkeypatch, tmp_path, "/usr/local/bin/oxipng", {"use_oxipng": True}).use_oxipng


def test_a_cancelled_upload_kills_oxipng(monkeypatch, tmp_path):
    generator = _generator(monkeypatch, tmp_path, "/usr/local/bin/oxipng", {"use_oxipng": True})
    killed = []

    class Process:
        returncode = None

        async def communicate(self):
            await asyncio.Event().wait()

        def kill(self):
            killed.append(True)

        async def wait(self):
            self.returncode = -9

    async def fake_exec(*_args, **_kwargs):
        return Process()

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", fake_exec)

    async def run_and_cancel():
        task = asyncio.create_task(generator._optimize_image(tmp_path / "s.png"))
        await asyncio.sleep(0.01)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return True
        return False

    png = tmp_path / "s.png"
    png.write_bytes(b"original")
    (tmp_path / "s.png.oxipng").write_bytes(b"half")
    assert asyncio.run(run_and_cancel())
    assert killed == [True]
    assert png.read_bytes() == b"original"
    assert not (tmp_path / "s.png.oxipng").exists()


def test_a_pack_optimizes_every_episode_once(monkeypatch, tmp_path):
    generator = _generator(monkeypatch, tmp_path, "/usr/local/bin/oxipng", {"use_oxipng": True})
    generator.base_dir = tmp_path
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    result = {
        "main": [{"local_file": "e1-0.png"}, {"local_file": "e1-1.png"}],
        "episodes": {"E01": [{"local_file": "e1-0.png"}], "E02": [{"local_file": "e2-0.png"}]},
    }

    async def pack(*_args):
        return result

    optimized = []

    async def optimize(path):
        optimized.append(path.name)

    monkeypatch.setattr(generator, "_generate_tv_pack_screenshots", pack)
    monkeypatch.setattr(generator, "_optimize_image", optimize)
    asyncio.run(generator.generate_screenshots({"tv_pack": 1}, "f", "u"))
    assert optimized == ["e1-0.png", "e1-1.png", "e2-0.png"]


def test_a_hung_ffmpeg_screenshot_is_killed_and_retried(monkeypatch, tmp_path):
    """Like ffprobe and oxipng, a screenshot's ffmpeg has a time limit: one that hangs is killed, not waited forever."""
    generator = _generator(monkeypatch, tmp_path, None, {})
    monkeypatch.setattr(gen, "FFMPEG_TIMEOUT", 0.01)
    killed = []

    class Process:
        returncode = None

        async def communicate(self):
            if len(killed) < calls[0]:
                await asyncio.Event().wait()
            return b"", b""

        def kill(self):
            killed.append(True)

        async def wait(self):
            self.returncode = -9

    calls = [0]

    async def fake_exec(*_args, **_kwargs):
        calls[0] += 1
        return Process()

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", fake_exec)
    output = tmp_path / "s.png"
    result = asyncio.run(asyncio.wait_for(generator._take_screenshot("v.mkv", str(output), 10, "nokey", False, retries=2), 5))
    assert result is None
    assert killed == [True, True]


def test_a_killed_ffmpeg_with_a_full_stderr_pipe_is_drained_not_left_waiting(monkeypatch, tmp_path):
    """After the kill, wait() alone can block on a full stderr pipe: the pipes are drained so the retry goes on."""
    generator = _generator(monkeypatch, tmp_path, None, {})
    monkeypatch.setattr(gen, "FFMPEG_TIMEOUT", 0.01)

    class Process:
        returncode = None
        killed = False

        async def communicate(self):
            if not self.killed:
                await asyncio.Event().wait()
            self.returncode = -9
            return b"", b"x" * 100_000

        def kill(self):
            self.killed = True

        async def wait(self):  # blocked while the pipe isn't read
            await asyncio.Event().wait()

    async def fake_exec(*_args, **_kwargs):
        return Process()

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", fake_exec)
    output = tmp_path / "s.png"
    result = asyncio.run(asyncio.wait_for(generator._take_screenshot("v.mkv", str(output), 10, "nokey", False, retries=2), 5))
    assert result is None
