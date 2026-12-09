"""FastPic's error answer (src/screenshots/imghosts/fastpic.py)."""

import asyncio

import pytest

from src.screenshots.imghosts import fastpic
from src.screenshots.imghosts.fastpic import FASTPIC


def _client(error_text):
    class _Response:
        status_code = 200
        text = f"<response><status>error</status><error>{error_text}</error></response>"

    class _Client:
        async def post(self, *args, **kwargs):
            return _Response()

    return _Client()


def _image(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    return str(image)


def test_an_error_answer_is_logged_and_raises_value_error(tmp_path, monkeypatch):
    logged = []
    monkeypatch.setattr(fastpic.log, "error", lambda msg, *a, **k: logged.append(msg))
    with pytest.raises(ValueError, match="Fastpic upload failed"):
        asyncio.run(FASTPIC({"SCREENS": {}}).upload(_client("File too big"), _image(tmp_path)))
    assert any("File too big" in m for m in logged)


@pytest.mark.parametrize("error_text", ["File too big", "bad [/red] input", "[bold]x"])
def test_an_error_text_is_not_read_as_rich_markup(tmp_path, error_text):
    """The real logger renders Rich markup: a `[/red]` in FastPic's text must not raise MarkupError."""
    with pytest.raises(ValueError, match="Fastpic upload failed"):
        asyncio.run(FASTPIC({"SCREENS": {}}).upload(_client(error_text), _image(tmp_path)))
    results = asyncio.run(FASTPIC({"SCREENS": {}}).upload_batch(_client(error_text), [_image(tmp_path)]))
    assert results == [None]
