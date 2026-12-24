"""Transmission y rTorrent contra unos dobles que responden como ellos (src/clients.py), y sin MediaInfo."""

import asyncio
import base64
import http.client
import json
import ssl
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import torf

from src import clients
from src.mediainfo import MediaInfoHandler

URL = "http://nas.test:9091"


@pytest.fixture
def transmission(monkeypatch):
    """Como Transmission: 409 con el id de sesión hasta que la petición lo lleva. `final` cambia la respuesta de después."""
    doble = SimpleNamespace(peticiones=[], final=lambda: httpx.Response(200, json={"result": "success", "arguments": {}}))

    def responder(peticion):
        doble.peticiones.append(peticion)
        if peticion.headers.get("X-Transmission-Session-Id") != "sesion":
            return httpx.Response(409, headers={"X-Transmission-Session-Id": "sesion"})
        return doble.final()

    real = httpx.AsyncClient
    monkeypatch.setattr(clients.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(responder), **kw))
    return doble


@pytest.fixture
def subida(tmp_path):
    """Un .torrent de verdad con su fichero, y cómo añadirlo a un cliente llamado «mio»."""
    contenido = tmp_path / "x.mkv"
    contenido.write_bytes(b"x" * 100)
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    ruta = tmp_path / "tmp" / "u" / "[EMU]Una.Peli.2020.torrent"
    torrent = torf.Torrent(path=contenido, private=True)
    torrent.generate()
    torrent.write(ruta)
    meta = {"base_dir": str(tmp_path), "uuid": "u", "clean_name": "Una.Peli.2020", "path": str(contenido),
            "filelist": [str(contenido)]}

    def anadir(**cliente):
        c = clients.Clients(config={"TRACKERS": {}, "DEFAULT": {"default_torrent_client": "mio"},
                                    "TORRENT_CLIENTS": {"mio": cliente}})
        return asyncio.run(c.add_to_client(meta, "EMU"))

    anadir.torrent, anadir.meta, anadir.infohash = ruta, meta, torrent.infohash
    return anadir


@pytest.mark.parametrize(("credenciales", "cabecera"), [
    ({"transmission_user": "ana", "transmission_pass": "clave"}, "Basic " + base64.b64encode(b"ana:clave").decode()),
    ({}, None),
], ids=["con-usuario", "sin-usuario"])
def test_transmission_recibe_el_torrent_tras_pedir_la_sesion(transmission, subida, capsys, credenciales, cabecera):
    subida(torrent_client="transmission", transmission_url=URL, **credenciales)
    assert [(str(p.url), p.headers.get("Authorization")) for p in transmission.peticiones] == [
        (f"{URL}/transmission/rpc", cabecera)] * 2
    enviado = json.loads(transmission.peticiones[-1].content)
    assert enviado["method"] == "torrent-add"
    assert base64.b64decode(enviado["arguments"]["metainfo"]) == subida.torrent.read_bytes()
    assert "Torrent added to Transmission" in capsys.readouterr().out


@pytest.mark.parametrize(("final", "aviso"), [
    (lambda: httpx.Response(401), "HTTP 401"),
    (lambda: httpx.Response(200, text="<html>login</html>"), "did not answer properly"),
    (lambda: httpx.Response(200, json={"ok": True}), "did not answer properly"),
    (lambda: httpx.Response(200, json=[]), "did not answer properly"),
])
def test_transmission_que_no_acepta_no_se_da_por_anadido(transmission, subida, capsys, final, aviso):
    transmission.final = final
    assert subida(torrent_client="transmission", transmission_url=URL) is False
    salida = capsys.readouterr().out
    assert aviso in salida and "Torrent added" not in salida


def test_sin_transmission_se_sigue_sin_reutilizar_torrent(transmission, tmp_path, subida, capsys):
    def caido():
        raise httpx.ConnectError("sin conexión")

    transmission.final = caido
    cliente = {"torrent_client": "transmission", "transmission_url": URL, "torrent_storage_dir": str(tmp_path)}
    c = clients.Clients(config={"TORRENT_CLIENTS": {}})
    assert asyncio.run(c.search_transmission_for_torrent(subida.meta, cliente)) is None
    assert "ConnectError" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [None, {"torrents": None}, {"torrents": "x"}, {"torrents": ["x", None]}])
def test_transmission_sin_datos_no_encuentra_nada(transmission, tmp_path, subida, arguments):
    transmission.final = lambda: httpx.Response(200, json={"result": "error", "arguments": arguments})
    cliente = {"torrent_client": "transmission", "transmission_url": f"{URL}/prefijo", "torrent_storage_dir": str(tmp_path)}
    c = clients.Clients(config={"DEFAULT": {"default_torrent_client": "mio"}, "TORRENT_CLIENTS": {"mio": cliente}})
    c.index_dir = tmp_path
    assert asyncio.run(c.search_transmission_for_torrent(subida.meta, cliente)) is None
    assert str(transmission.peticiones[-1].url) == f"{URL}/prefijo/transmission/rpc"


@pytest.mark.parametrize("remota", [None, "/datos"], ids=["misma_ruta", "otra_ruta"])
@pytest.mark.parametrize("carpeta", [False, True], ids=["fichero", "carpeta"])
def test_transmission_encuentra_el_torrent_que_ya_tiene(transmission, tmp_path, monkeypatch, carpeta, remota):
    contenido = tmp_path / "descargas" / ("Pack" if carpeta else "x.mkv")
    fichero = contenido / "a.mkv" if carpeta else contenido
    fichero.parent.mkdir(parents=True)
    ficheros = [fichero, contenido / "b.mkv"] if carpeta else [fichero]  # con uno solo bastaría el nombre
    for f in ficheros:
        f.write_bytes(b"x" * 100)
    torrent = torf.Torrent(path=contenido, private=True)
    torrent.generate()
    torrent.write(tmp_path / f"{torrent.infohash.lower()}.torrent")
    monkeypatch.setattr(clients.Clients, "_validate_torrent_properties", lambda *_a: (True, ""))
    transmission.final = lambda: httpx.Response(200, json={"result": "success", "arguments": {"torrents": [
        {"id": 1, "name": contenido.name, "hashString": torrent.infohash, "downloadDir": f"{remota or tmp_path}/descargas"}]}})
    cliente = {"torrent_client": "transmission", "transmission_url": URL, "torrent_storage_dir": str(tmp_path)}
    if remota:
        cliente |= {"local_path": str(tmp_path), "remote_path": remota}
    c = clients.Clients(config={"DEFAULT": {"default_torrent_client": "mio"}, "TORRENT_CLIENTS": {"mio": cliente}})
    c.index_dir = tmp_path
    meta = {"path": str(contenido), "filelist": [str(f) for f in ficheros]}
    assert asyncio.run(c.search_transmission_for_torrent(meta, cliente)) == torrent.infohash


@pytest.mark.parametrize(("path", "expected"), [
    ("/datos/pelis/x.mkv", "/mnt/nas/pelis/x.mkv"),
    ("/Datos/pelis/x.mkv", "/mnt/nas/pelis/x.mkv"),
    ("/datos2/pelis/x.mkv", "/datos2/pelis/x.mkv"),
    ("/otra/datos/x.mkv", "/otra/datos/x.mkv"),
])
def test_only_what_is_under_the_remote_folder_is_mapped(path, expected):
    c = clients.Clients(config={"TORRENT_CLIENTS": {}})
    assert c._normalize_torrent_path({"content_path": path}, "/mnt/nas", "/datos").as_posix() == expected


def test_transmission_pone_la_carpeta_del_torrent_en_la_de_encima(transmission, subida, tmp_path):
    carpeta = tmp_path / "Una Peli"
    carpeta.mkdir()
    (carpeta / "a.mkv").write_bytes(b"x" * 100)
    (carpeta / "a.srt").write_bytes(b"y" * 10)
    torrent = torf.Torrent(path=carpeta, private=True)
    torrent.generate()
    torrent.write(subida.torrent, overwrite=True)
    subida.meta.update(path=str(carpeta), category="MOVIE", video_files=["a.mkv"], filelist=[str(carpeta / "a.mkv")])
    subida(torrent_client="transmission", transmission_url=URL)
    assert json.loads(transmission.peticiones[-1].content)["arguments"]["download-dir"] == str(tmp_path)


def test_transmission_con_una_muestra_al_lado_busca_el_video_en_su_carpeta(transmission, subida, tmp_path):
    carpeta = tmp_path / "Una Peli"
    carpeta.mkdir()
    for nombre in ("a.mkv", "sample.mkv"):
        (carpeta / nombre).write_bytes(b"x" * 100)
    torrent = torf.Torrent(path=carpeta / "a.mkv", private=True)
    torrent.generate()
    torrent.write(subida.torrent, overwrite=True)
    subida.meta.update(path=str(carpeta), category="MOVIE", video_files=["a.mkv", "sample.mkv"])
    subida(torrent_client="transmission", transmission_url=URL)
    assert json.loads(transmission.peticiones[-1].content)["arguments"]["download-dir"] == str(carpeta)


def test_rtorrent_que_rechaza_no_deja_la_clave_en_el_error(subida, monkeypatch):
    def rechaza(*_a):
        raise clients.xmlrpc.client.ProtocolError("ana:SECRETO@ejemplo.test/RPC", 401, "Unauthorized", {})

    monkeypatch.setattr(clients.xmlrpc.client, "Server",
                        lambda _url: SimpleNamespace(load=SimpleNamespace(start_verbose=rechaza)))
    with pytest.raises(RuntimeError, match="^rTorrent: HTTP 401$"):
        subida(torrent_client="rtorrent", rtorrent_url="https://ana:SECRETO@ejemplo.test/RPC")


def test_rtorrent_recibe_el_torrent_con_sus_datos_de_reanudacion(subida, monkeypatch):
    async def sin_espera(_segundos):
        pass

    llamadas = []
    monkeypatch.setattr(clients.asyncio, "sleep", sin_espera)
    monkeypatch.setattr(clients.xmlrpc.client, "Server", lambda _url: SimpleNamespace(
        load=SimpleNamespace(start_verbose=lambda *a: llamadas.append(a)),
        d=SimpleNamespace(custom1=SimpleNamespace(set=lambda *a: llamadas.append(a)))))
    subida(torrent_client="rtorrent", rtorrent_url="https://ejemplo.test", rtorrent_label="pelis",
           local_path=str(Path(subida.meta["path"]).parent), remote_path="/datos")
    (_, fichero, carpeta), etiqueta = llamadas
    assert Path(fichero).name == "[EMU]Una.Peli.2020-resume.torrent"
    assert clients.bencode.bread(Path(fichero))["libtorrent_resume"]["bitfield"] == 1
    assert carpeta == "d.directory_base.set=/datos"
    assert etiqueta == (subida.infohash, "pelis")


def test_rtorrent_comprueba_siempre_el_certificado(subida, monkeypatch):
    class Parada(Exception):
        pass

    def conecta(conexion):
        raise Parada(conexion._context.verify_mode, conexion._context.check_hostname)

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", conecta)
    with pytest.raises(Parada) as parada:
        subida(torrent_client="rtorrent", rtorrent_url="https://ejemplo.test")
    assert parada.value.args == (ssl.CERT_REQUIRED, True)


def test_sin_mediainfo_se_para_diciendo_que_falta(tmp_path, monkeypatch):
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)
    handler = MediaInfoHandler(config={}, base_dir=str(tmp_path))
    with pytest.raises(ValueError, match="No MediaInfo for falta.*audio"):
        handler.get_audio("falta", {})
    with pytest.raises(ValueError, match="No MediaInfo for falta.*codec"):
        handler.get_video_encode("falta", "ENCODE")
