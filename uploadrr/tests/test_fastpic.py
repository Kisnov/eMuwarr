"""FastPic's error answer (src/screenshots/imghosts/fastpic.py)."""

import asyncio

import pytest

from src.screenshots.imghosts.fastpic import FASTPIC


class _Response:
    status_code = 200
    text = "<response><status>error</status><error>File too big</error></response>"


class _Client:
    async def post(self, *args, **kwargs):
        return _Response()


def test_an_error_answer_raises_value_error(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"png")
    host = FASTPIC({"SCREENS": {}})
    with pytest.raises(ValueError, match="Fastpic upload failed"):
        asyncio.run(host.upload(_Client(), str(image)))
