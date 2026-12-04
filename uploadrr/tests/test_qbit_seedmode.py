"""qbittorrent-api sends `is_skip_checking` as both `skip_checking` and `seedMode` (renamed in qBittorrent 5.3, Web API 2.16).

The app relies on that: it never asks the Web API version itself. This pins it, so a bump of the dependency that
drops one of the two fields fails here and not on a real qBittorrent.
"""

import json

import pytest
import qbittorrentapi


def _datos_enviados(monkeypatch, version_api, **kwargs):
    cliente = qbittorrentapi.Client(host="http://qbit.invalido", port=1)
    enviados = {}

    def post(**llamada):
        enviados.update(llamada["data"])

        class Respuesta:
            text = "Ok."

            @staticmethod
            def json():
                raise json.JSONDecodeError("sin json", "", 0)

        return Respuesta()

    monkeypatch.setattr(cliente, "app_web_api_version", lambda: version_api)
    monkeypatch.setattr(cliente, "_post", post)
    cliente.torrents_add(torrent_files=b"d4:infod4:name1:xee", **kwargs)
    return enviados


@pytest.mark.parametrize("version_api", ["2.11.4", "2.15.0", "2.16.0"])
def test_skip_checking_va_con_los_dos_nombres(monkeypatch, version_api):
    datos = _datos_enviados(monkeypatch, version_api, is_skip_checking=True)

    assert datos["skip_checking"] == (None, True)
    assert datos["seedMode"] == (None, True)


@pytest.mark.parametrize("version_api", ["2.11.4", "2.16.0"])
def test_solo_cliente_no_se_salta_la_comprobacion(monkeypatch, version_api):
    datos = _datos_enviados(monkeypatch, version_api, is_skip_checking=False, is_stopped=True)

    assert datos["skip_checking"] == (None, False)
    assert datos["seedMode"] == (None, False)
    assert datos["stopped"] == (None, True)
