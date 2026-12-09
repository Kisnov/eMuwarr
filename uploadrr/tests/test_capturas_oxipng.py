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


def test_runs_the_binary_in_place_at_the_configured_level(monkeypatch, tmp_path):
    generator = _generator(monkeypatch, tmp_path, "/usr/local/bin/oxipng", {"use_oxipng": True, "oxipng_level": 2})
    calls = _fake_oxipng(monkeypatch, 0)
    asyncio.run(generator._optimize_image(tmp_path / "s.png"))
    assert calls == [["/usr/local/bin/oxipng", "-o", "2", "--", str(tmp_path / "s.png")]]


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
