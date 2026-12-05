"""qbittorrent-api sends `is_skip_checking` as both `skip_checking` and `seedMode` (renamed in qBittorrent 5.3, Web API 2.16).

The app relies on that: it never asks the Web API version itself. This pins it, so a bump of the dependency that
drops one of the two fields fails here and not on a real qBittorrent.
"""

import json

import pytest
import qbittorrentapi


def _sent_data(monkeypatch, api_version, **kwargs):
    client = qbittorrentapi.Client(host="http://qbit.invalido", port=1)
    sent = {}

    def post(**call):
        sent.update(call["data"])

        class Response:
            text = "Ok."

            @staticmethod
            def json():
                raise json.JSONDecodeError("no json", "", 0)

        return Response()

    monkeypatch.setattr(client, "app_web_api_version", lambda: api_version)
    monkeypatch.setattr(client, "_post", post)
    client.torrents_add(torrent_files=b"d4:infod4:name1:xee", **kwargs)
    return sent


@pytest.mark.parametrize("api_version", ["2.11.4", "2.15.0", "2.16.0"])
def test_skip_checking_goes_under_both_names(monkeypatch, api_version):
    data = _sent_data(monkeypatch, api_version, is_skip_checking=True)

    assert data["skip_checking"] == (None, True)
    assert data["seedMode"] == (None, True)


@pytest.mark.parametrize("api_version", ["2.11.4", "2.16.0"])
def test_solo_cliente_does_not_skip_the_check(monkeypatch, api_version):
    data = _sent_data(monkeypatch, api_version, is_skip_checking=False, is_stopped=True)

    assert data["skip_checking"] == (None, False)
    assert data["seedMode"] == (None, False)
    assert data["stopped"] == (None, True)
