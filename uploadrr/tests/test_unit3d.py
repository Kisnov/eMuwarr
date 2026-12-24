"""Búsqueda de duplicados y subida de UNIT3D contra un tracker falso en local."""

import asyncio
import io
import json
import re
import socket
import subprocess
import time
from pathlib import Path

import httpx
import pytest
import torf

import src.trackers.UNIT3D as unit3d
import upload
from contrato_eventos import validar
from src.trackers.unit3d_tabla import class_for
from src.trackers.UNIT3D import DupeSearchError
from src.utils import limitador
from tracker_falso import FakeTracker

EMU = class_for("EMU")
MNV = class_for("MNV")
NOBS = class_for("NOBS")

TOKEN = "clave-de-prueba"
BEARER = f"Bearer {TOKEN}"
SEARCH = "/api/torrents/filter"
UPLOAD = "/api/torrents/upload"
NAME = "Peli 2020 1080p WEB-DL DUAL-GRP"
SIZE = 1000  # bytes del contenido del torrent de prueba
_connect = socket.socket.connect


def _solo_local(sock, address):
    if address[0] not in ("127.0.0.1", "::1"):
        raise RuntimeError(f"los tests solo pueden conectar con el tracker falso, no con {address[0]}")
    return _connect(sock, address)


def _sin_procesos(*_args, **_kwargs):
    raise RuntimeError("los tests no pueden lanzar procesos")


@pytest.fixture(autouse=True)
def sin_red_ni_procesos(monkeypatch):
    """Sustituye al de conftest: aquí el tracker falso escucha en localhost y es lo único a lo que se conecta."""
    monkeypatch.setattr(socket.socket, "connect", _solo_local)
    monkeypatch.setattr(subprocess, "Popen", _sin_procesos)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _sin_procesos)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", _sin_procesos)


def item(name, size=1, **extra):
    return {"id": 1, "attributes": {"name": name, "size": size, **extra}}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def tracker():
    fake = FakeTracker()
    yield fake
    fake.server.shutdown()


@pytest.fixture
def emu(tracker, monkeypatch):
    monkeypatch.setattr(unit3d, "UPLOAD_RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(unit3d, "DOWNLOAD_RETRY_DELAYS", (0, 0, 0))
    instance = EMU(config={"TRACKERS": {"EMU": {"api_key": TOKEN}}, "DEFAULT": {}})
    instance.domain = tracker.url
    return instance


@pytest.fixture
def meta():
    return {"tmdb": 1, "category": "MOVIE", "type": "WEBDL", "resolution": "1080p", "edition": "Extended", "debug": False}


# Búsqueda de duplicados


def test_search_follows_next_links(tracker, emu, meta):
    def search(query):
        if "cursor" not in query:
            return 200, {"data": [item("A", 10)], "links": {"next": f"{tracker.url}{SEARCH}?cursor=2&tmdbId=1"}}
        return 200, {"data": [item("B", 20)], "links": {"next": None}}

    tracker.routes[("GET", SEARCH)] = search
    assert run(emu.search_existing(meta)) == {"A": 10, "B": 20}

    first, second = tracker.calls("GET", SEARCH)
    assert first["resolutions[]"] == ["3", "4"]
    assert first["perPage"] == ["100"]
    assert first["name"] == [""]  # la edición ya no filtra por nombre
    assert second["cursor"] == ["2"] and "api_token" not in second
    assert tracker.autorizaciones == [BEARER, BEARER]


def test_search_next_link_goes_with_our_key_only(tracker, emu, meta):
    """La clave del enlace de la página siguiente se quita y va la nuestra (src/utils/cliente_unit3d.py)."""
    def search(query):
        if "page" not in query:
            return 200, {"data": [], "links": {"next": f"{tracker.url}{SEARCH}?page=2&api_token=otra"}}
        return 200, {"data": [], "links": {"next": None}}

    tracker.routes[("GET", SEARCH)] = search
    run(emu.search_existing(meta))
    assert "api_token" not in tracker.calls("GET", SEARCH)[1] and tracker.autorizaciones[1] == BEARER


def test_a_key_rejected_as_bearer_goes_once_more_in_the_url(tracker, emu, meta):
    """Un UNIT3D que aún no lee Bearer: la misma petición, una vez, con ?api_token=."""
    tracker.routes[("GET", SEARCH)] = lambda q: (
        (200, {"data": [item("A", 10)], "links": {"next": None}}) if q.get("api_token") == [TOKEN] else (401, b""))
    assert run(emu.search_existing(meta)) == {"A": 10}
    assert tracker.autorizaciones == [BEARER, None]
    assert [q.get("api_token") for q in tracker.calls("GET", SEARCH)] == [None, [TOKEN]]


@pytest.mark.parametrize("cls, categoria, variante, enviadas", [
    (EMU, "MOVIE", None, ["1", "4"]), (EMU, "TV", None, ["2", "4"]),
    (NOBS, "MOVIE", None, ["1", "4"]), (NOBS, "TV", "anime", ["2", "5"]),
    (MNV, "MOVIE", None, ["1", "3", "8", "9", "10"]), (MNV, "MOVIE", "latino", ["1", "3", "8", "9", "10"]),
    (MNV, "TV", "anime_catalan", ["2", "4", "8", "9", "14"]),
], ids=["EMU-pelicula", "EMU-serie", "NOBS-pelicula", "NOBS-serie-anime", "MNV-pelicula", "MNV-pelicula-latino",
        "MNV-serie-catalan"])
def test_search_mira_todas_las_categorias_del_contenido(tracker, monkeypatch, meta, cls, categoria, variante, enviadas):
    """Una película en «Películas Anime», «Peliculas Latino» o Documentales es duplicado de la que se sube a «Películas», y
    al revés."""
    instancia = _instancia(cls, tracker, monkeypatch)
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [item("Anime", 10)], "links": {"next": None}})
    assert run(instancia.search_existing({**meta, "category": categoria, "variante": variante})) == {"Anime": 10}
    assert tracker.calls("GET", SEARCH)[0]["categories[]"] == enviadas


def test_search_other_resolutions_alone(tracker, emu, meta):
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": None}})
    run(emu.search_existing({**meta, "resolution": "720p"}))
    assert tracker.calls("GET", SEARCH)[0]["resolutions[]"] == ["5"]


@pytest.mark.parametrize(
    "second_page",
    [
        (500, b"error"),
        (200, b"<html>login</html>"),
        (200, {"links": {"next": None}}),
        (200, {"data": "abc", "links": {"next": None}}),
        (200, {"data": [{"id": 2}], "links": {"next": None}}),
        (200, {"data": [{"attributes": {"name": "B"}}], "links": {"next": None}}),
        (200, {"data": [{"attributes": {"name": "B", "size": "mucho"}}], "links": {"next": None}}),
        (200, {"data": [], "links": {"next": 5}}),
        (200, {"data": [], "links": {"next": 0}}),
        (200, {"data": [], "links": {"next": False}}),
        (200, {"data": [], "links": {"next": []}}),
        (200, {"data": [], "links": {"next": "http://[::1"}}),
        (200, {"data": [], "links": False}),
        (200, {"data": [], "links": []}),
    ],
    ids=[
        "http-500",
        "no-json",
        "sin-data",
        "data-texto",
        "sin-attributes",
        "sin-size",
        "size-texto",
        "next-numero",
        "next-cero",
        "next-false",
        "next-lista",
        "next-invalido",
        "links-false",
        "links-lista",
    ],
)
def test_search_failed_page_raises(tracker, emu, meta, second_page):
    def search(query):
        if "page" not in query:
            return 200, {"data": [item("A")], "links": {"next": f"{tracker.url}{SEARCH}?page=2"}}
        return second_page

    tracker.routes[("GET", SEARCH)] = search
    with pytest.raises(DupeSearchError):
        run(emu.search_existing(meta))


def test_search_never_follows_other_host(tracker, emu, meta):
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": "http://otro.invalid/api?page=2"}})
    with pytest.raises(DupeSearchError):
        run(emu.search_existing(meta))
    assert len(tracker.requests) == 1


def test_search_page_limit(tracker, emu, meta, monkeypatch):
    monkeypatch.setattr(unit3d, "MAX_SEARCH_PAGES", 3)
    paginas = iter(range(2, 10))
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200, {"data": [], "links": {"next": f"{tracker.url}{SEARCH}?page={next(paginas)}"}})
    with pytest.raises(DupeSearchError, match="más de 3 páginas"):
        run(emu.search_existing(meta))
    assert len(tracker.requests) == 3


def test_search_that_repeats_its_next_link_stops_at_once(tracker, emu, meta):
    """A tracker that keeps giving the same next link doesn't advance: the search fails closed at the second page
    instead of reading it again up to MAX_SEARCH_PAGES, and the error carries no URL."""
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [item("A")],
                                                        "links": {"next": f"{tracker.url}{SEARCH}?page=2"}})
    with pytest.raises(DupeSearchError, match="no avanza") as error:
        run(emu.search_existing(meta))
    assert len(tracker.requests) == 2
    assert "http" not in str(error.value) and TOKEN not in str(error.value)


def test_search_timeout_raises(tracker, emu, meta):
    emu.timeout = httpx.Timeout(0.2)

    def search(query):
        time.sleep(0.4)
        return 200, {"data": [], "links": {"next": None}}

    tracker.routes[("GET", SEARCH)] = search
    with pytest.raises(DupeSearchError):
        run(emu.search_existing(meta))


def test_search_connection_refused_raises(emu, meta):
    with socket.socket() as libre:
        libre.bind(("127.0.0.1", 0))
        puerto = libre.getsockname()[1]
    emu.domain = f"http://localhost:{puerto}"  # nadie escucha ahí
    with pytest.raises(DupeSearchError) as error:
        run(emu.search_existing(meta))
    assert TOKEN not in str(error.value)


@pytest.fixture
def sleeps(monkeypatch):
    """Las esperas que se piden, sin esperar."""
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(unit3d.asyncio, "sleep", sleep)
    return waits


def test_search_repeats_the_page_that_hits_the_rate_limit(tracker, emu, meta, sleeps):
    answers = iter([
        (429, b"", ("Retry-After", "7")),
        (200, {"data": [item("A", 10)], "links": {"next": f"{tracker.url}{SEARCH}?cursor=2&tmdbId=1"}}),
        (429, b""),
        (200, {"data": [item("B", 20)], "links": {"next": None}}),
    ])
    tracker.routes[("GET", SEARCH)] = lambda q: next(answers)
    assert run(emu.search_existing(meta)) == {"A": 10, "B": 20}

    assert sleeps == [8, 60]  # Retry-After y un segundo, o un minuto si no viene
    first, first_again, second, second_again = tracker.calls("GET", SEARCH)
    assert first == first_again and second == second_again and second["cursor"] == ["2"]


def test_search_rate_limit_that_persists_raises(tracker, emu, meta, sleeps):
    tracker.routes[("GET", SEARCH)] = lambda q: (429, b"", ("Retry-After", "Wed, 21 Oct 2015 07:28:00 GMT"))
    with pytest.raises(DupeSearchError, match="HTTP 429"):
        run(emu.search_existing(meta))
    assert len(tracker.requests) == 4 and sleeps == [60, 60, 60]  # un Retry-After con fecha no se interpreta


def test_search_behind_an_anti_bot_challenge_says_so_and_is_not_retried(tracker, emu, meta, sleeps):
    tracker.routes[("GET", SEARCH)] = lambda q: (403, b"<title>Just a moment...</title>", ("Content-Type", "text/html"))
    with pytest.raises(DupeSearchError, match="HTTP 403; pide una comprobación anti-bot desde esta IP"):
        run(emu.search_existing(meta))
    assert len(tracker.requests) == 1 and sleeps == []


def test_search_other_errors_are_not_retried(tracker, emu, meta, sleeps):
    tracker.routes[("GET", SEARCH)] = lambda q: (500, b"error")
    with pytest.raises(DupeSearchError, match="HTTP 500"):
        run(emu.search_existing(meta))
    assert len(tracker.requests) == 1 and sleeps == []


# Subida


class FakeDesc:
    def __init__(self, config, base_dir):
        pass

    async def edit_desc(self, meta, tracker, whitelist=None, *, validation=None):
        meta["desc_validation"] = validation
        meta["desc_whitelist"] = whitelist


@pytest.fixture
def upload_meta(tmp_path, monkeypatch, meta, tracker, signed_torrent):
    monkeypatch.setattr(unit3d, "DescGenerator", FakeDesc)
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": None}})
    work = tmp_path / "tmp" / "u"
    work.mkdir(parents=True)
    (work / "MEDIAINFO.txt").write_text("mediainfo")
    (work / "[EMU]DESCRIPTION.txt").write_text("descripción")
    (work / "BASE.torrent").write_bytes(signed_torrent)
    return {
        **meta,
        "base_dir": str(tmp_path),
        "uuid": "u",
        "manual_name": NAME,
        "clean_name": "Peli",
        "keywords": "",
        "imdb_info": {},
        "stream": 0,
        "sd": 0,
    }


@pytest.fixture
def signed_torrent(tmp_path):
    content = tmp_path / "x.bin"
    content.write_bytes(b"x" * SIZE)
    torrent = torf.Torrent(path=content, private=True)
    torrent.generate()
    return torrent.dump()


def resigned(torrent_bytes):
    """Como lo devuelve el tracker: mismo contenido, otro infohash."""
    torrent = torf.Torrent.read_stream(io.BytesIO(torrent_bytes), validate=False)
    torrent.source = "eMuwarez"
    return torrent.dump(validate=False)


def download_url(tracker):
    return f"{tracker.url}/torrent/download/42.rsskey"


def serve_download(tracker, signed_torrent, failures=0):
    calls = []

    def download(query):
        calls.append(query)
        if tracker.autorizaciones[-1] != BEARER:
            return 403, b"forbidden"
        if len(calls) <= failures:
            return 404, b"not yet"
        return 200, signed_torrent

    tracker.routes[("GET", "/torrent/download/42.rsskey")] = download


def saved_torrent(upload_meta):
    return Path(upload_meta["base_dir"]) / "tmp" / "u" / "[EMU]Peli.torrent"


def test_upload_ok_downloads_signed_torrent(tracker, emu, upload_meta, signed_torrent, capsys):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent, failures=2)

    assert run(emu.upload(upload_meta)) is True
    assert torf.Torrent.read(saved_torrent(upload_meta)).comment == f"Torrent descargado de la comunidad eMuwarez.\n{emu.domain}/torrents/42"
    out = capsys.readouterr().out
    assert f"Torrent URL: {emu.domain}/torrents/42" in out
    assert "Torrent uploaded successfully" in out
    assert len(tracker.calls("POST", UPLOAD)) == 1


def test_without_a_manual_name_the_tracker_class_names_the_upload(tracker, emu, upload_meta, signed_torrent):
    """The app sends no -mt to a tracker that keeps Uploadrr's naming: the name is its class's `edit_name`."""
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    meta = {**upload_meta, "manual_name": None, "name": "Heat 1995 1080p BluRay DTS x264-GRP", "title": "Heat",
            "original_language": "en", "resolution": "1080p", "type": "ENCODE"}

    assert run(emu.upload(meta)) is True

    (fields, _files), = tracker.bodies
    assert fields["name"] == emu.edit_name(meta) == "Heat 1995 1080p BluRay DTS x264-GRP"


@pytest.mark.parametrize(("built_name", "manual_name", "title", "missing_year"), [
    ("Film 2024 1080p WEB-DL-GRUPO", None, "Film", True),
    ("Film 2024 2023 1080p WEB-DL-GRUPO", None, "Film", False),
    ("Film 1080p WEB-DL-GRUPO", "Film (2024) Other WEB-DL-GRUPO", "Film", False),
    ("Film 2024 1080p WEB-DL-GRUPO", "1923 S01E01 1080p WEB-DL-GRUPO", "Film", True),
    ("Blade Runner 2049 1080p WEB-DL-GRUPO", None, "Blade Runner 2049", True),
    ("Blade Runner 2049 2017 1080p WEB-DL-GRUPO", None, "Blade Runner 2049", False),
    ("Film", "Blade.Runner.2049.1080p.WEB-DL-GRUPO", "Blade Runner 2049", True),
    ("Film", "Blade_Runner_2049_2017_1080p_WEB-DL-GRUPO", "Blade Runner 2049", False),
])
def test_lat_team_checks_year_in_the_name_sent(tracker, upload_meta, signed_torrent, monkeypatch, capsys,
                                              built_name, manual_name, title, missing_year):
    lt = _instancia(class_for("LT"), tracker, monkeypatch)
    work = Path(upload_meta["base_dir"]) / "tmp" / "u"
    (work / "[LT]DESCRIPTION.txt").write_text("descripción")
    # Lat-Team removes the AKA from the generated name before sending it.
    meta = {**upload_meta, "name": built_name, "manual_name": manual_name, "title": title, "aka": "2024"}
    expected_name = manual_name or built_name.replace("2024 ", "")
    output_before_post = []

    def accept_upload(_query):
        output_before_post.append(capsys.readouterr().out)
        return 200, {"success": True, "data": download_url(tracker)}

    tracker.routes[("POST", UPLOAD)] = accept_upload
    serve_download(tracker, signed_torrent)
    assert run(lt.upload(meta)) is True
    (fields, _files), = tracker.bodies
    assert fields["name"] == expected_name
    output, = output_before_post
    assert ("nombre final: año." in output) is missing_year
    assert expected_name not in output


def test_alternate_title_does_not_supply_the_year(emu, monkeypatch, capsys):
    monkeypatch.setitem(emu.definition, "validation", {"name_fields": ("year",)})
    meta = {"title": "Film", "original_title": "Blade Runner 2049"}
    emu.warn_about_name(meta, "Film AKA Blade Runner 2049 1080p")
    assert "nombre final: año." in capsys.readouterr().out
    emu.warn_about_name(meta, "Film AKA Blade Runner 2049 2017 1080p")
    assert not capsys.readouterr().out


@pytest.mark.parametrize(("name", "category", "tv_pack", "missing"), [
    ("Film (2024) Other WEB-DL-GRUPO", "MOVIE", 0, ""),
    ("The Other Guys 2010 WEB-DL-GRUPO", "MOVIE", 0, "resolución"),
    ("Series S01 Other", "TV", 1, ""),
    ("Series S01 720p", "TV", 0, "capítulo (S01E01)"),
    ("Series S01E01 720p", "TV", 0, ""),
    ("Series S01E01 720p", "TV", 1, "temporada (S01)"),
    ("Film_2021_1080p", "MOVIE", 0, ""),
    ("Series S01E01E02 720p", "TV", 0, ""),
])
def test_advisory_name_fields(emu, monkeypatch, capsys, name, category, tv_pack, missing):
    events = []
    monkeypatch.setattr("src.trackers.unit3d_tabla.eventos.emitir", lambda ev, **fields: events.append({"ev": ev, **fields}))
    monkeypatch.setitem(emu.definition, "validation", {"name_fields": ("resolution", "season")})
    emu.warn_about_name({"category": category, "tv_pack": tv_pack}, name)
    output = capsys.readouterr().out
    if missing:
        assert f"nombre final: {missing}." in output
        (event,) = events
        validar({"v": 1, "ts": "", **event})
        assert event["codigo"] == "nombre_incompleto" and len(event["datos"]["faltan"]) == 1
    else:
        assert not output and not events


def test_the_description_is_checked_with_the_trackers_own_rules(tracker, emu, upload_meta, signed_torrent, monkeypatch):
    rules = {**emu.definition["validation"], "min_screens": 3}
    monkeypatch.setitem(emu.definition, "validation", rules)
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    meta = {**upload_meta}
    assert run(emu.upload(meta)) is True
    assert meta["desc_validation"] == rules


@pytest.mark.parametrize("hosts", [[], ["imgbox", "imgbb"]])
def test_the_description_only_takes_the_trackers_image_hosts(tracker, emu, upload_meta, signed_torrent, monkeypatch,
                                                              hosts):
    monkeypatch.setattr(emu, "allowed_imghosts", hosts)
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    meta = {**upload_meta}
    assert run(emu.upload(meta)) is True
    assert meta["desc_whitelist"] == hosts


def test_upload_sends_the_form_fields_of_a_movie(tracker, emu, upload_meta, signed_torrent):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)

    assert run(emu.upload({**upload_meta, "resolution": "720p", "type": "REMUX"})) is True

    (fields, files), = tracker.bodies
    assert (fields["name"], fields["category_id"], fields["type_id"], fields["resolution_id"]) == (NAME, "1", "2", "5")
    assert fields["tmdb"] == "1" and "season_number" not in fields and "episode_number" not in fields
    assert files["torrent"] == signed_torrent


def test_a_full_disc_sends_its_bdinfo_without_the_title_line(tracker, emu, upload_meta, signed_torrent, tmp_path):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    (tmp_path / "tmp" / "u" / "BD_SUMMARY_00.txt").write_text("Title: Prueba\nDisc Label: PRUEBA_BD\nPlaylist: 00800.MPLS")

    assert run(emu.upload({**upload_meta, "type": "DISC", "bdinfo": {"video": [{}]}})) is True

    (fields, _), = tracker.bodies
    assert (fields["type_id"], fields["bdinfo"]) == ("1", "Disc Label: PRUEBA_BD\nPlaylist: 00800.MPLS")
    assert not fields.get("mediainfo")


def test_upload_sends_season_and_episode_of_an_episode(tracker, emu, upload_meta, signed_torrent):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)

    assert run(emu.upload({**upload_meta, "category": "TV", "season_int": 2, "episode_int": 7})) is True

    (fields, _), = tracker.bodies
    assert (fields["category_id"], fields["type_id"], fields["resolution_id"]) == ("2", "4", "3")
    assert (fields["season_number"], fields["episode_number"]) == ("2", "7")


def test_every_request_goes_with_the_emuwarr_user_agent(tracker, emu, upload_meta, signed_torrent):
    """La subida, su descarga y la búsqueda de antes (src/utils/cliente_unit3d.py), con la versión que pasa la app."""
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    assert run(emu.upload(upload_meta)) is True
    assert len(tracker.agentes) == 3 and set(tracker.agentes) == {unit3d.USER_AGENT}
    assert unit3d.USER_AGENT.startswith("emuwarr/")


def test_upload_retries_server_errors(tracker, emu, upload_meta, signed_torrent):
    answers = iter([(502, b"bad gateway"), (520, b"cloudflare"), (200, {"success": True, "data": download_url(tracker)})])
    tracker.routes[("POST", UPLOAD)] = lambda q: next(answers)
    serve_download(tracker, signed_torrent)

    assert run(emu.upload(upload_meta)) is True
    assert len(tracker.calls("POST", UPLOAD)) == 3


def test_upload_retries_rate_limit_respecting_retry_after(tracker, emu, upload_meta, signed_torrent, sleeps):
    answers = iter([(429, b"", ("Retry-After", "7")), (429, b"", ("Retry-After", "9999")), (200, {"success": True, "data": download_url(tracker)})])
    tracker.routes[("POST", UPLOAD)] = lambda q: next(answers)
    serve_download(tracker, signed_torrent)

    assert run(emu.upload(upload_meta)) is True
    assert len(tracker.calls("POST", UPLOAD)) == 3
    assert sleeps == [8, unit3d.UPLOAD_429_MAX_WAIT]  # Retry-After y un segundo; y el tope si pide demasiado


def test_upload_rate_limit_that_persists_gives_up(tracker, emu, upload_meta, sleeps):
    tracker.routes[("POST", UPLOAD)] = lambda q: (429, b"", ("Retry-After", "3"))

    assert run(emu.upload(upload_meta)) is False
    assert len(tracker.calls("POST", UPLOAD)) == 3 and sleeps == [4, 4]


def test_upload_other_4xx_is_not_repeated(tracker, emu, upload_meta, sleeps):
    tracker.routes[("POST", UPLOAD)] = lambda q: (422, {"success": False, "message": "mal"})

    assert run(emu.upload(upload_meta)) is False
    assert len(tracker.calls("POST", UPLOAD)) == 1 and sleeps == []


def test_upload_timeout_that_landed_is_recovered_behind_a_rate_limit(tracker, emu, upload_meta, signed_torrent, capsys, sleeps):
    emu.timeout = httpx.Timeout(0.5)
    landed = []

    def upload(query):
        if not landed:
            landed.append(NAME)
            time.sleep(1)  # entra, pero contesta tarde
            return 200, {"success": True, "data": download_url(tracker)}
        return 429, b"", ("Retry-After", "1")

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed if n == q["name"][0]], "links": {"next": None}},
    )
    serve_download(tracker, resigned(signed_torrent))

    assert run(emu.upload(upload_meta)) is True  # el 429 final no tapa el intento que sí entró
    assert f"Torrent URL: {emu.domain}/torrents/42" in capsys.readouterr().out


def test_upload_timeout_that_landed_is_recovered(tracker, emu, upload_meta, signed_torrent, capsys):
    emu.timeout = httpx.Timeout(0.5)
    landed = []

    def upload(query):
        if not landed:
            landed.append(NAME)
            time.sleep(1)  # entra, pero contesta tarde
            return 200, {"success": True, "data": download_url(tracker)}
        return 404, {"success": False, "message": "Validation Error.", "data": {"name": ["The name has already been taken."]}}

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed if n == q["name"][0]], "links": {"next": None}},
    )
    serve_download(tracker, resigned(signed_torrent))

    assert run(emu.upload(upload_meta)) is True
    assert saved_torrent(upload_meta).exists()
    assert "Torrent uploaded successfully" in capsys.readouterr().out


@pytest.mark.parametrize("errores", [
    {"name": ["El nombre ya ha sido registrado."]},
    {"info_hash": ["El valor del campo info hash ya está en uso."]},
], ids=["nombre", "info_hash"])
def test_upload_timeout_that_landed_is_recovered_in_another_language(tracker, emu, upload_meta, signed_torrent, errores, sleeps):
    emu.timeout = httpx.Timeout(0.5)
    landed = []

    def upload(query):
        if not landed:
            landed.append(NAME)
            time.sleep(1)  # entra, pero contesta tarde
            return 200, {"success": True, "data": download_url(tracker)}
        return 404, {"success": False, "message": "Error de validación.", "data": errores}

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed if n == q["name"][0]], "links": {"next": None}},
    )
    serve_download(tracker, resigned(signed_torrent))

    assert run(emu.upload(upload_meta)) is True
    assert saved_torrent(upload_meta).exists()
    assert len(tracker.calls("POST", UPLOAD)) == 2


def test_upload_timeout_then_another_validation_error_is_not_recovered(tracker, emu, upload_meta, sleeps):
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        if len(tracker.calls("POST", UPLOAD)) == 1:
            time.sleep(0.5)  # no contesta a tiempo
            return 500, b""
        return 404, {"success": False, "message": "Error de validación.", "data": {"category_id": ["No válido."]}}

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": None}})

    assert run(emu.upload(upload_meta)) is False
    assert len(tracker.calls("POST", UPLOAD)) == 2
    assert len(tracker.calls("GET", SEARCH)) == 1  # solo la foto de antes de subir


def test_upload_never_recovers_same_name_and_size_with_other_pieces(tracker, emu, upload_meta, tmp_path):
    emu.timeout = httpx.Timeout(0.2)
    landed = []
    other = tmp_path / "otro" / "x.bin"
    other.parent.mkdir()
    other.write_bytes(b"y" * SIZE)
    other_torrent = torf.Torrent(path=other, private=True)
    other_torrent.generate()

    def upload(query):
        landed.append(NAME)
        time.sleep(0.5)
        return 500, b""

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed[:1]], "links": {"next": None}},
    )
    serve_download(tracker, other_torrent.dump())

    assert run(emu.upload(upload_meta)) == "no ha respondido"
    assert not saved_torrent(upload_meta).exists()


def test_upload_timeout_that_landed_then_5xx_is_recovered(tracker, emu, upload_meta, signed_torrent):
    emu.timeout = httpx.Timeout(0.5)
    landed = []

    def upload(query):
        if not landed:
            landed.append(NAME)
            time.sleep(1)
            return 200, {"success": True, "data": download_url(tracker)}
        return 502, b"bad gateway"

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed], "links": {"next": None}},
    )
    serve_download(tracker, signed_torrent)

    assert run(emu.upload(upload_meta)) is True
    assert saved_torrent(upload_meta).exists()
    assert len(tracker.calls("POST", UPLOAD)) == 3


def test_upload_without_answer_and_not_on_tracker_fails(tracker, emu, upload_meta):
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        time.sleep(0.5)
        return 500, b""

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": None}})

    assert run(emu.upload(upload_meta)) == "no ha respondido"
    assert len(tracker.calls("POST", UPLOAD)) == 3


def test_upload_rejected_name_on_first_try_is_a_failure(tracker, emu, upload_meta):
    tracker.routes[("POST", UPLOAD)] = lambda q: (404, {"success": False, "data": {"name": ["The name has already been taken."]}})
    assert run(emu.upload(upload_meta)) is False
    assert len(tracker.calls("GET", SEARCH)) == 1  # solo la foto de antes de subir


def test_upload_never_recovers_an_older_torrent_with_the_same_name(tracker, emu, upload_meta):
    emu.timeout = httpx.Timeout(0.2)
    old = item(NAME, download_link=f"{tracker.url}/torrent/download/7.rsskey")

    def upload(query):
        time.sleep(0.5)  # no entra, y además no contesta
        return 500, b""

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [old], "links": {"next": None}})

    assert run(emu.upload(upload_meta)) == "no ha respondido"
    assert tracker.calls("GET", "/torrent/download/7.rsskey") == []


def test_upload_without_previous_snapshot_is_not_recovered(tracker, emu, upload_meta):
    emu.timeout = httpx.Timeout(0.5)
    landed = []

    def upload(query):
        landed.append(NAME)
        time.sleep(1)
        return 200, {"success": True, "data": download_url(tracker)}

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        (500, b"") if not landed else (200, {"data": [item(NAME, SIZE, download_link=download_url(tracker))], "links": {"next": None}})
    )

    assert run(emu.upload(upload_meta)) == "no ha respondido"


def test_upload_never_recovers_a_new_torrent_of_another_size(tracker, emu, upload_meta):
    emu.timeout = httpx.Timeout(0.2)
    landed = []

    def upload(query):
        landed.append(NAME)  # otro sube un torrent con el mismo nombre mientras el nuestro no contesta
        time.sleep(0.5)
        return 500, b""

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE + 1, download_link=download_url(tracker)) for n in landed[:1]], "links": {"next": None}},
    )

    assert run(emu.upload(upload_meta)) == "no ha respondido"


def test_upload_ok_with_invalid_link_counts_as_uploaded(tracker, emu, upload_meta, capsys):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": "http://[::1"})
    assert run(emu.upload(upload_meta)) is True
    assert "Torrent upload succeeded, but failed to download the torrent file" in capsys.readouterr().out


@pytest.mark.parametrize(
    "link",
    [
        lambda port: f"http://otro.invalid:{port}/torrent/download/42.rsskey",
        lambda port: f"https://localhost:{port}/torrent/download/42.rsskey",
        lambda port: f"http://localhost:{port + 1}/torrent/download/42.rsskey",
    ],
    ids=["otro-host", "otro-esquema", "otro-puerto"],
)
def test_upload_never_sends_the_key_to_another_origin(tracker, emu, upload_meta, capsys, monkeypatch, link):
    requested = []
    real_request = httpx.AsyncClient.request

    async def spy(self, method, url, *args, **kwargs):
        requested.append(str(url))
        return await real_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "request", spy)
    url = link(tracker.server.server_address[1])
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": url})

    assert run(emu.upload(upload_meta)) is True
    assert "Torrent upload succeeded, but failed to download the torrent file" in capsys.readouterr().out
    assert not [r for r in requested if "/torrent/download/" in r]


@pytest.mark.parametrize("body", [b"<html></html>", b"[1, 2]"], ids=["html", "json-lista"])
def test_upload_unexpected_body_fails(tracker, emu, upload_meta, body):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, body)
    assert run(emu.upload(upload_meta)) is False


@pytest.mark.parametrize("data", [123, "", None], ids=["numero", "vacio", "null"])
def test_upload_ok_without_link_counts_as_uploaded(tracker, emu, upload_meta, data, capsys):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": data})
    assert run(emu.upload(upload_meta)) is True
    assert "Torrent upload succeeded, but failed to download the torrent file" in capsys.readouterr().out


def test_upload_forbidden_is_only_retried_with_the_key_in_the_url(tracker, emu, upload_meta):
    tracker.routes[("POST", UPLOAD)] = lambda q: (403, b"forbidden")
    assert run(emu.upload(upload_meta)) is False
    assert [q.get("api_token") for q in tracker.calls("POST", UPLOAD)] == [None, [TOKEN]]


@pytest.mark.parametrize("cuerpo, cabeceras, mensaje", [
    ('<!DOCTYPE html><html><head><title>Just a moment...</title></head><body></body></html>', [("Content-Type", "text/html")], "pide una comprobación anti-bot"),
    (b"<html></html>", [("Content-Type", "text/html"), ("cf-mitigated", "challenge")], "comprobación anti-bot"),
])
def test_an_anti_bot_challenge_is_not_retried_with_the_key(tracker, emu, upload_meta, capsys, cuerpo, cabeceras, mensaje):
    tracker.routes[("POST", UPLOAD)] = lambda q: (403, cuerpo.encode() if isinstance(cuerpo, str) else cuerpo, *cabeceras)
    assert run(emu.upload(upload_meta)) is False
    assert len(tracker.calls("POST", UPLOAD)) == 1
    assert mensaje in capsys.readouterr().out


@pytest.mark.parametrize("status, cuerpo, cabeceras, mensaje", [
    (401, {"message": "Unauthenticated."}, [("Content-Type", "application/json")], "Unauthorized (401): la API key no es válida"),
    (403, {"message": "Forbidden"}, [("Content-Type", "application/json")], "Forbidden (403): la cuenta no tiene permiso de subida"),
    (403, b"<h1>403 Forbidden</h1>", [("Content-Type", "text/html")], "Forbidden (403) sin respuesta de la API"),
])
def test_a_rejected_upload_says_why(tracker, emu, upload_meta, capsys, status, cuerpo, cabeceras, mensaje):
    tracker.routes[("POST", UPLOAD)] = lambda q: (status, cuerpo, *cabeceras)
    assert run(emu.upload(upload_meta)) is False
    assert len(tracker.calls("POST", UPLOAD)) == 2  # la API: se prueba una vez con la clave en la URL
    assert mensaje in capsys.readouterr().out


def test_an_upload_repeated_with_the_key_in_the_url_sends_the_files_again(tracker, emu, upload_meta, signed_torrent):
    tracker.routes[("POST", UPLOAD)] = lambda q: (
        (200, {"success": True, "data": download_url(tracker)}) if q.get("api_token") == [TOKEN] else (401, b""))
    serve_download(tracker, signed_torrent)
    assert run(emu.upload(upload_meta)) is True
    (_, primero), (campos, segundo) = tracker.bodies
    assert primero["torrent"] == segundo["torrent"] == signed_torrent and campos["name"] == NAME


def test_upload_ok_but_torrent_never_downloads(tracker, emu, upload_meta, capsys):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    tracker.routes[("GET", "/torrent/download/42.rsskey")] = lambda q: (200, b"<html>login</html>")

    assert run(emu.upload(upload_meta)) is True
    assert not saved_torrent(upload_meta).exists()
    assert "Torrent upload succeeded, but failed to download the torrent file" in capsys.readouterr().out
    assert len(tracker.calls("GET", "/torrent/download/42.rsskey")) == 4


def test_upload_ok_but_download_times_out_counts_as_uploaded(tracker, emu, upload_meta, capsys):
    emu.timeout = httpx.Timeout(0.2)
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})

    def download(query):
        time.sleep(0.4)
        return 200, b"d4:infode"

    tracker.routes[("GET", "/torrent/download/42.rsskey")] = download

    assert run(emu.upload(upload_meta)) is True  # ya está en el tracker: reintentarlo lo duplicaría
    assert not saved_torrent(upload_meta).exists()
    out = capsys.readouterr().out
    assert "Torrent upload succeeded, but failed to download the torrent file: ReadTimeout" in out
    assert TOKEN not in out


# --solo-cliente: el torrent ya está subido y solo se vuelve a añadir al cliente

API_TORRENT = "/api/torrents/42"


class ClienteFalso:
    def __init__(self, resultado=True):
        self.resultado = resultado
        self.anadidos = []

    async def add_to_client(self, meta, tracker):
        if isinstance(self.resultado, Exception):
            raise self.resultado
        torrent = Path(meta["base_dir"]) / "tmp" / meta["uuid"] / f"[{tracker}]{meta['clean_name']}.torrent"
        self.anadidos.append((tracker, torrent.exists()))
        return self.resultado


@pytest.fixture
def solo_cliente(tracker, emu, upload_meta):
    """Lanza Uploadrr._solo_cliente con el EMU del tracker falso y el cliente que se le pase."""
    emu.domain = tracker.url

    def lanzar(cliente, registro=None, ruta=None):
        app = upload.Uploadrr.__new__(upload.Uploadrr)
        app.config, app.client = emu.config, cliente
        registro = {"EMU": {"class": lambda config: emu}} if registro is None else registro
        ruta = ruta or Path(upload_meta["base_dir"]) / "x.bin"  # el contenido de signed_torrent
        return run(app._solo_cliente({**upload_meta, "solo_cliente": 42, "path": str(ruta)}, registro))

    return lanzar


@pytest.mark.parametrize("envoltorio", [True, False], ids=["con-data", "sin-data"])
def test_solo_cliente_baja_el_torrent_firmado_y_lo_anade(tracker, upload_meta, signed_torrent, solo_cliente, capsys, envoltorio):
    recurso = {"type": "torrent", "id": "42", "attributes": {"name": NAME, "download_link": download_url(tracker)}}
    tracker.routes[("GET", API_TORRENT)] = lambda q: (200, {"data": recurso} if envoltorio else recurso)
    serve_download(tracker, signed_torrent)
    cliente = ClienteFalso()

    assert solo_cliente(cliente) is None
    assert cliente.anadidos == [("EMU", True)]
    assert torf.Torrent.read(saved_torrent(upload_meta)).comment == f"Torrent descargado de la comunidad eMuwarez.\n{tracker.url}/torrents/42"
    assert "api_token" not in tracker.calls("GET", API_TORRENT)[0] and tracker.autorizaciones[0] == BEARER
    assert tracker.calls("POST", UPLOAD) == [] and tracker.calls("GET", SEARCH) == []  # ni subida ni duplicados
    out = capsys.readouterr().out
    assert "Torrent URL:" not in out and "Torrent upload succeeded" not in out


@pytest.mark.parametrize(
    "respuesta",
    [
        (404, {"message": "No query results"}),
        (500, b"error"),
        (200, b"<html>login</html>"),
        (200, {"data": []}),
        (200, {"data": {"attributes": {}}}),
        (200, {"data": {"attributes": {"download_link": None}}}),
        (200, {"data": {"attributes": {"download_link": ""}}}),
    ],
    ids=["http-404", "http-500", "no-json", "data-lista", "sin-enlace", "enlace-null", "enlace-vacio"],
)
def test_solo_cliente_sin_enlace_no_toca_el_cliente(tracker, upload_meta, solo_cliente, capsys, respuesta):
    tracker.routes[("GET", API_TORRENT)] = lambda q: respuesta
    cliente = ClienteFalso()

    assert solo_cliente(cliente) is not None
    assert cliente.anadidos == [] and not saved_torrent(upload_meta).exists()
    assert TOKEN not in capsys.readouterr().out


def test_solo_cliente_si_el_torrent_no_baja_no_toca_el_cliente(tracker, upload_meta, solo_cliente, capsys):
    tracker.routes[("GET", API_TORRENT)] = lambda q: (200, {"data": {"attributes": {"download_link": download_url(tracker)}}})
    tracker.routes[("GET", "/torrent/download/42.rsskey")] = lambda q: (200, b"<html>login</html>")
    cliente = ClienteFalso()

    assert solo_cliente(cliente) is not None
    assert cliente.anadidos == [] and not saved_torrent(upload_meta).exists()
    assert len(tracker.calls("GET", "/torrent/download/42.rsskey")) == 4
    assert TOKEN not in capsys.readouterr().out


@pytest.mark.parametrize("resultado", [False, None, RuntimeError("Failed to connect to qBittorrent.")], ids=["false", "none", "error"])
def test_solo_cliente_falla_si_el_cliente_no_lo_anade(tracker, signed_torrent, solo_cliente, capsys, resultado):
    tracker.routes[("GET", API_TORRENT)] = lambda q: (200, {"data": {"attributes": {"download_link": download_url(tracker)}}})
    serve_download(tracker, signed_torrent)

    assert solo_cliente(ClienteFalso(resultado)) is not None
    out = capsys.readouterr().out
    assert "el torrent no se ha añadido al cliente" in out
    assert ("Torrent client add failed: Failed to connect to qBittorrent." in out) == isinstance(resultado, Exception)


@pytest.fixture
def carpeta(tmp_path, tracker):
    """Una subida de carpeta con subcarpeta; el tracker sirve su .torrent."""
    raiz = tmp_path / "Serie"
    (raiz / "sub").mkdir(parents=True)
    (raiz / "a.mkv").write_bytes(b"a" * SIZE)
    (raiz / "sub" / "b.mkv").write_bytes(b"b" * SIZE)
    torrent = torf.Torrent(path=raiz, private=True)
    torrent.generate()
    tracker.routes[("GET", API_TORRENT)] = lambda q: (200, {"data": {"attributes": {"download_link": download_url(tracker)}}})
    serve_download(tracker, torrent.dump())
    return raiz


def test_solo_cliente_carpeta_que_coincide_se_anade(carpeta, solo_cliente):
    (carpeta / "extra.nfo").write_text("no está en el torrent")  # lo que torf excluye no molesta
    cliente = ClienteFalso()
    assert solo_cliente(cliente, ruta=carpeta) is None
    assert cliente.anadidos == [("EMU", True)]


@pytest.mark.parametrize(
    ("cambio", "fichero"),
    [
        (lambda raiz: (raiz / "sub" / "b.mkv").write_bytes(b"b" * (SIZE - 1)), "sub/b.mkv"),
        (lambda raiz: (raiz / "sub" / "b.mkv").unlink(), "sub/b.mkv"),
        (lambda raiz: (raiz / "a.mkv").unlink(), "a.mkv"),
    ],
    ids=["otro-tamano", "falta", "falta-el-primero"],
)
def test_solo_cliente_carpeta_distinta_no_se_anade(carpeta, upload_meta, solo_cliente, capsys, cambio, fichero):
    cambio(carpeta)
    cliente = ClienteFalso()

    assert solo_cliente(cliente, ruta=carpeta) is not None
    assert cliente.anadidos == [] and not saved_torrent(upload_meta).exists()  # el .torrent no se queda para reusarlo
    out = capsys.readouterr().out
    assert f"el torrent no coincide con la subida en {fichero}" in out and str(carpeta) not in out


@pytest.mark.parametrize(
    "preparar",
    [lambda base: (base / "x.bin").write_bytes(b"x" * (SIZE + 1)), lambda base: (base / "x.bin").rename(base / "y.bin")],
    ids=["otro-tamano", "otro-nombre"],
)
def test_solo_cliente_fichero_distinto_no_se_anade(tracker, upload_meta, signed_torrent, solo_cliente, capsys, preparar):
    tracker.routes[("GET", API_TORRENT)] = lambda q: (200, {"data": {"attributes": {"download_link": download_url(tracker)}}})
    serve_download(tracker, signed_torrent)
    base = Path(upload_meta["base_dir"])
    preparar(base)
    ruta = base / "x.bin" if (base / "x.bin").exists() else base / "y.bin"
    cliente = ClienteFalso()

    assert solo_cliente(cliente, ruta=ruta) is not None
    assert cliente.anadidos == [] and not saved_torrent(upload_meta).exists()
    assert "el torrent no coincide con la subida en x.bin" in capsys.readouterr().out


def test_solo_cliente_carpeta_con_otra_raiz_no_se_anade(carpeta, solo_cliente):
    otra = carpeta.rename(carpeta.parent / "OtraSerie")  # mismos ficheros, otra carpeta: qBittorrent iría a otra ruta
    cliente = ClienteFalso()
    assert solo_cliente(cliente, ruta=otra) == f"El torrent no coincide con la subida en {carpeta.name}"
    assert cliente.anadidos == []


def test_solo_cliente_solo_vale_para_emu(tracker, solo_cliente):
    assert solo_cliente(ClienteFalso(), registro={}) is not None
    assert tracker.requests == []


@pytest.mark.parametrize(
    ("resolucion", "res_id"),
    [
        ("4320p", "1"),
        ("2160p", "2"),
        ("1080p", "3"),
        ("1080i", "4"),
        ("720p", "5"),
        ("576p", "6"),
        ("576i", "6"),
        ("540p", "7"),
        ("480p", "8"),
        ("480i", "8"),
        ("8640p", "10"),
        ("OTHER", "10"),
    ],
)
def test_ids_de_resolucion_del_formulario_de_emu(emu, meta, resolucion, res_id):
    assert run(emu.get_res_id({**meta, "resolution": resolucion})) == res_id


@pytest.mark.parametrize(
    ("tipo", "type_id"),
    [("DISC", "1"), ("REMUX", "2"), ("ENCODE", "3"), ("WEBDL", "4"), ("WEBRIP", "5"), ("HDTV", "6"), ("SD", "7"), ("FLAC", "0")],
)
def test_ids_de_tipo_del_formulario_de_emu(emu, meta, tipo, type_id):
    assert run(emu.get_type_id({**meta, "type": tipo})) == type_id


# Todos los ids que llegan hoy a eMuwarez, para cada valor que puede traer meta: la tabla de data/trackers/EMU.json
# no puede cambiar ninguno.
CATEGORIAS_ENVIADAS = {"MOVIE": "1", "TV": "2", "MUSIC": "3", "FANRES": "0", "SPORTS": "0", "DOC": "0", "": "0"}
TIPOS_ENVIADOS = {
    "DISC": "1", "REMUX": "2", "ENCODE": "3", "WEBDL": "4", "WEBRIP": "5", "HDTV": "6", "SD": "7",
    "FLAC": "0", "STEAMRIP": "0", "DVDRIP": "0", "": "0",
}
RESOLUCIONES_ENVIADAS = {
    "8640p": "10", "4320p": "1", "2160p": "2", "1440p": "3", "1080p": "3", "1080i": "4", "720p": "5", "576p": "6",
    "576i": "6", "540p": "7", "480p": "8", "480i": "8", "other": "10", "OTHER": "10", "": "10",
}


def test_ids_enviados_a_emu(emu, meta):
    assert {c: run(emu.get_cat_id({**meta, "category": c})) for c in CATEGORIAS_ENVIADAS} == CATEGORIAS_ENVIADAS
    assert {t: run(emu.get_type_id({**meta, "type": t})) for t in TIPOS_ENVIADOS} == TIPOS_ENVIADOS
    assert {r: run(emu.get_res_id({**meta, "resolution": r})) for r in RESOLUCIONES_ENVIADAS} == RESOLUCIONES_ENVIADAS


def test_resoluciones_de_la_busqueda_de_duplicados(tracker, emu, meta):
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": None}})
    for resolucion in RESOLUCIONES_ENVIADAS:
        run(emu.search_existing({**meta, "resolution": resolucion}))
    enviadas = {r: q["resolutions[]"] for r, q in zip(RESOLUCIONES_ENVIADAS, tracker.calls("GET", SEARCH))}
    assert enviadas == {
        r: ["3", "4"] if res_id in ("3", "4") else [res_id] for r, res_id in RESOLUCIONES_ENVIADAS.items()
    }


# Eventos: la subida recuperada tras perder la respuesta se anuncia una sola vez


def test_upload_recuperada_emite_subido_una_vez_y_lo_guarda_en_meta(tracker, emu, upload_meta, signed_torrent, tmp_path):
    from src.utils import eventos

    emu.timeout = httpx.Timeout(0.5)
    landed = []

    def upload(query):
        if not landed:
            landed.append(NAME)
            time.sleep(1)  # entra, pero contesta tarde
            return 200, {"success": True, "data": download_url(tracker)}
        return 404, {"success": False, "message": "Validation Error.", "data": {"name": ["The name has already been taken."]}}

    tracker.routes[("POST", UPLOAD)] = upload
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed if n == q["name"][0]], "links": {"next": None}},
    )
    serve_download(tracker, resigned(signed_torrent))
    fichero = tmp_path / "eventos.jsonl"
    eventos.configurar(str(fichero))
    try:
        assert run(emu.upload(upload_meta)) is True
    finally:
        eventos.configurar(None)

    lineas = [json.loads(x) for x in fichero.read_text(encoding="utf-8").splitlines()]
    assert [(e["torrent_id"], e["url"]) for e in lineas if e["ev"] == "subido"] == [(42, f"{emu.domain}/torrents/42")]
    guardado = json.loads((tmp_path / "tmp" / "u" / "meta.json").read_text(encoding="utf-8"))
    assert guardado["subido"] == {"id": 42, "url": f"{emu.domain}/torrents/42"}


def _envio(emu, upload_meta, tmp_path):
    """Sube con --eventos y devuelve (resultado, los estados de la fase `envio`, los nombres de evento en orden)."""
    from src.utils import eventos
    fichero = tmp_path / "envio.jsonl"
    eventos.configurar(str(fichero))
    try:
        ok = run(emu.upload(upload_meta))
    finally:
        eventos.configurar(None)
    lineas = [json.loads(x) for x in fichero.read_text(encoding="utf-8").splitlines()]
    return ok, [e["estado"] for e in lineas if e.get("clave") == "envio"], [e.get("clave", e["ev"]) for e in lineas]


def test_el_envio_se_cierra_cuando_el_tracker_contesta_que_si(tracker, emu, upload_meta, signed_torrent, tmp_path):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)

    ok, envio, orden = _envio(emu, upload_meta, tmp_path)
    assert ok is True and envio == ["empieza", "hecha"]
    # Con un sí se cierra después de `subido`: Cancelar no da por limpia una subida que ya entró.
    assert orden.index("envio") < orden.index("subido") < len(orden) - 1 - orden[::-1].index("envio")


def test_el_envio_se_cierra_cuando_el_tracker_contesta_que_no(tracker, emu, upload_meta, tmp_path):
    tracker.routes[("POST", UPLOAD)] = lambda q: (404, {"success": False, "data": {"name": ["The name has already been taken."]}})
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza", "hecha"])


def test_sin_respuesta_del_tracker_el_envio_queda_abierto(tracker, emu, upload_meta, tmp_path):
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        time.sleep(0.5)
        return 500, b""

    tracker.routes[("POST", UPLOAD)] = upload
    assert _envio(emu, upload_meta, tmp_path)[:2] == ("no ha respondido", ["empieza"])


def test_sin_conectar_con_el_tracker_el_envio_se_cierra(tracker, emu, upload_meta, tmp_path, monkeypatch):
    """Sin conexión la petición no sale: no pudo entrar y no hay nada que comprobar antes de reintentar."""
    async def sin_conexion(self, request):
        raise httpx.ConnectTimeout("", request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", sin_conexion)
    assert _envio(emu, upload_meta, tmp_path)[:2] == ("no ha respondido", ["empieza", "hecha"])


@pytest.mark.parametrize(
    ("estados", "resultado"),
    [
        ((503, 503, 503), "no ha respondido"),
        ((525, 525, 525), "no ha respondido"),
        ((500, 500, 500), False),
        ((500, 503, 503), False),  # el 500 del primer intento cuenta aunque el último sea un 503
    ],
)
def test_un_tracker_caido_no_rechaza_la_subida(tracker, emu, upload_meta, tmp_path, estados, resultado):
    """Solo 503/52x en todos los intentos es un tracker caído; un 500 puede ser de esta subida y sigue siendo un fallo suyo."""
    tracker.routes[("POST", UPLOAD)] = lambda q: (estados[len(tracker.calls("POST", UPLOAD)) - 1], b"error")
    assert _envio(emu, upload_meta, tmp_path)[:2] == (resultado, ["empieza"])


def test_un_500_y_luego_sin_respuesta_es_un_fallo_de_la_subida(tracker, emu, upload_meta, tmp_path):
    """Sin respuesta al último intento tras un 500: ni tracker caído ni un error al leer la respuesta que no hay."""
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        if len(tracker.calls("POST", UPLOAD)) > 1:
            time.sleep(0.5)
        return 500, b"error"

    tracker.routes[("POST", UPLOAD)] = upload
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza"])


def test_un_rechazo_tras_un_intento_sin_respuesta_deja_el_envio_abierto(tracker, emu, upload_meta, tmp_path):
    """El 403 no dice nada del primer POST, que pudo entrar."""
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        if len(tracker.calls("POST", UPLOAD)) == 1:
            time.sleep(0.5)
            return 200, {"success": True, "data": download_url(tracker)}
        return 403, {"success": False, "message": "Forbidden"}

    tracker.routes[("POST", UPLOAD)] = upload
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza"])


def test_un_duplicado_con_200_tras_un_intento_sin_respuesta_deja_el_envio_abierto(tracker, emu, upload_meta, tmp_path):
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        if len(tracker.calls("POST", UPLOAD)) == 1:
            time.sleep(0.5)
            return 200, {"success": True, "data": download_url(tracker)}
        return 200, {"success": False, "message": "Validation Error.", "data": {"name": ["The name has already been taken."]}}

    tracker.routes[("POST", UPLOAD)] = upload
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza"])


@pytest.mark.parametrize("cuerpo, resultado", [({}, False), ({"success": True}, True)], ids=["sin-success", "si-sin-enlace"])
def test_un_200_sin_ficha_no_cierra_el_envio(tracker, emu, upload_meta, tmp_path, capsys, cuerpo, resultado):
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, cuerpo)
    assert _envio(emu, upload_meta, tmp_path)[:2] == (resultado, ["empieza"])


def test_un_si_con_un_enlace_sin_id_deja_el_envio_abierto(tracker, emu, upload_meta, signed_torrent, tmp_path, capsys):
    """Closed without `subido`, a run cancelled right after would pass for one that never got in: the app would send it
    again without asking. A run that ends well is completed by its `resultado` anyway."""
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": f"{tracker.url}/torrent/download/x.rsskey"})
    tracker.routes[("GET", "/torrent/download/x.rsskey")] = lambda q: (200, signed_torrent)

    ok, envio, orden = _envio(emu, upload_meta, tmp_path)
    assert ok is True and envio == ["empieza"]
    assert "subido" not in orden
    assert "Torrent URL:" not in capsys.readouterr().out


def test_un_429_no_deja_duda_porque_el_tracker_no_lo_proceso(tracker, emu, upload_meta, sleeps, tmp_path):
    answers = iter([(429, b"", ("Retry-After", "1")), (422, {"success": False, "message": "mal"})])
    tracker.routes[("POST", UPLOAD)] = lambda q: next(answers)
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza", "hecha"])


def test_el_envio_empieza_con_el_turno_ya_conseguido_y_una_sola_vez(tracker, emu, upload_meta, tmp_path, monkeypatch):
    """Cancelar mientras espera hueco en el límite compartido no deja en duda una subida que no se envió."""
    fichero, vistos, turno = tmp_path / "envio.jsonl", [], emu._turno

    async def espia(prioridad="subida"):
        await turno(prioridad)
        vistos.append(fichero.read_text(encoding="utf-8").count('"envio"') if fichero.exists() else 0)

    monkeypatch.setattr(emu, "_turno", espia)
    answers = iter([(502, b""), (502, b""), (422, {"success": False, "message": "mal"})])
    tracker.routes[("POST", UPLOAD)] = lambda q: next(answers)

    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza"])  # los 5xx de antes dejan la duda
    assert vistos == [0, 0, 1, 1]  # la búsqueda previa y el primer POST, sin marca; los dos POST siguientes, sin otra


def test_ya_existe_tras_un_intento_sin_respuesta_deja_el_envio_abierto(tracker, emu, upload_meta, sleeps, tmp_path):
    """Entró, pero pendiente de moderación no sale en la búsqueda: no se puede recuperar y queda en duda."""
    emu.timeout = httpx.Timeout(0.2)

    def upload(query):
        if len(tracker.calls("POST", UPLOAD)) == 1:
            time.sleep(0.5)
            return 200, {"success": True, "data": download_url(tracker)}
        return 404, {"success": False, "message": "Validation Error.", "data": {"name": ["The name has already been taken."]}}

    tracker.routes[("POST", UPLOAD)] = upload
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza"])


# Límite de peticiones por minuto compartido con la app (src/utils/limitador.py)


@pytest.fixture
def turnos(tmp_path, monkeypatch, tracker):
    """Con LIMITADOR_DIR: por cada turno pedido, cuántas peticiones había recibido ya el tracker."""
    monkeypatch.setenv("LIMITADOR_DIR", str(tmp_path / "limitador"))
    vistos = []
    reservar = limitador._reservar

    def espia(*args, **kwargs):
        vistos.append(len(tracker.requests))
        return reservar(*args, **kwargs)

    monkeypatch.setattr(limitador, "_reservar", espia)
    return vistos


def fichero_limitador(tmp_path):
    return json.loads(limitador.ruta(tmp_path / "limitador", "EMU", TOKEN).read_text())


def test_cada_peticion_de_una_subida_pide_turno_antes(tracker, emu, upload_meta, signed_torrent, turnos, tmp_path):
    answers = iter([(502, b"bad gateway"), (200, {"success": True, "data": download_url(tracker)})])
    tracker.routes[("POST", UPLOAD)] = lambda q: next(answers)
    serve_download(tracker, signed_torrent, failures=1)

    assert run(emu.search_existing(upload_meta)) == {}
    assert run(emu.upload(upload_meta)) is True
    # duplicados, nombre, dos POST y dos descargas: un turno justo antes de cada una
    assert len(tracker.requests) == 6 and turnos == list(range(6))
    assert len(fichero_limitador(tmp_path)["marcas"]) == 6


def test_solo_cliente_pide_turno_antes_de_cada_peticion(tracker, upload_meta, signed_torrent, solo_cliente, turnos):
    recurso = {"attributes": {"name": NAME, "download_link": download_url(tracker)}}
    tracker.routes[("GET", API_TORRENT)] = lambda q: (200, {"data": recurso})
    serve_download(tracker, signed_torrent)

    assert solo_cliente(ClienteFalso()) is None
    assert len(tracker.requests) == 2 and turnos == [0, 1]


def test_un_429_pausa_a_los_demas_procesos(tracker, emu, meta, turnos, tmp_path):
    answers = iter([(429, b"", ("Retry-After", "0")), (200, {"data": [], "links": {"next": None}})])
    tracker.routes[("GET", SEARCH)] = lambda q: next(answers)
    antes = time.time()

    assert run(emu.search_existing(meta)) == {}
    estado = fichero_limitador(tmp_path)
    assert antes + 1 <= estado["penalizado_hasta"] <= time.time() + 1  # Retry-After y un segundo, para todos
    assert turnos[0] == 0 and set(turnos) == {0, 1}  # el reintento puede mirar más de una vez si queda pausa


def test_con_el_limite_lleno_la_subida_espera_y_luego_pide(tracker, emu, meta, turnos, tmp_path, monkeypatch, capsys):
    for _ in range(limitador.DEFAULT_CAPACITY):  # otros procesos llenaron la ventana (un 429 se espera entero)
        limitador.reservar(tmp_path / "limitador", "EMU", TOKEN)
    monkeypatch.setattr(limitador, "ESPERA_MAXIMA_SUBIDA", 0.3)
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [], "links": {"next": None}})

    inicio = time.monotonic()
    assert run(emu.search_existing(meta)) == {}
    assert time.monotonic() - inicio >= 0.3 and len(tracker.requests) == 1
    out = capsys.readouterr().out
    # The window is 60 s from the first slot taken, and taking them all can last seconds on a busy machine.
    assert re.search(r"espera de (60|5\d) s", out) and "se pide igualmente" in out and TOKEN not in out


@pytest.mark.parametrize("respuesta, motivo", [
    ((404, {"message": "No query results"}), "no_visible"),
    ((500, b"error"), "sin_torrent"),
    ((200, {"data": {"attributes": {}}}), "sin_torrent"),
], ids=["404-pendiente", "http-500", "sin-enlace"])
def test_solo_cliente_dice_por_que_no_bajo_el_torrent(tracker, upload_meta, emu, capsys, respuesta, motivo):
    """Un 404 es que la API aún no lo da (en eMuwarez, pendiente de moderación): el evento lo dice aparte."""
    tracker.routes[("GET", API_TORRENT)] = lambda q: respuesta
    emu.domain = tracker.url
    assert run(emu.descargar_subido(upload_meta, 42)) == (None, motivo)
    if motivo == "no_visible":
        assert "pendiente de moderación" in capsys.readouterr().out


# NOBS y Milnueve: los mismos ids de vídeo de UNIT3D de serie, con 576i y 480i propios y sin 540p ni SD

def _instancia(cls, tracker, monkeypatch):
    monkeypatch.setattr(unit3d, "UPLOAD_RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(unit3d, "DOWNLOAD_RETRY_DELAYS", (0, 0, 0))
    instance = cls(config={"TRACKERS": {cls.__name__: {"api_key": TOKEN}}, "DEFAULT": {}})
    instance.domain = tracker.url
    return instance


@pytest.fixture(params=[NOBS, MNV], ids=["NOBS", "MNV"])
def otro(request, tracker, monkeypatch):
    return _instancia(request.param, tracker, monkeypatch)


RESOLUCIONES_UNIT3D = {
    "8640p": "10", "4320p": "1", "2160p": "2", "1440p": "3", "1080p": "3", "1080i": "4", "720p": "5", "576p": "6",
    "576i": "7", "540p": "10", "480p": "8", "480i": "9", "other": "10", "OTHER": "10", "": "10",
}
TIPOS_UNIT3D = {**TIPOS_ENVIADOS, "SD": "0"}
CATEGORIAS_UNIT3D = {**CATEGORIAS_ENVIADAS, "MUSIC": "0"}


def test_ids_enviados_a_nobs_y_milnueve(otro, meta):
    assert {c: run(otro.get_cat_id({**meta, "category": c})) for c in CATEGORIAS_UNIT3D} == CATEGORIAS_UNIT3D
    assert {t: run(otro.get_type_id({**meta, "type": t})) for t in TIPOS_UNIT3D} == TIPOS_UNIT3D
    assert {r: run(otro.get_res_id({**meta, "resolution": r})) for r in RESOLUCIONES_UNIT3D} == RESOLUCIONES_UNIT3D


# --variante (la elige la app con services/tracker_rules.py): token <CATEGORÍA>_<VARIANTE> de cada tabla
VARIANTES_ENVIADAS = {
    "EMU": {(c, v): {"MOVIE": "1", "TV": "2"}[c] for c in ("MOVIE", "TV") for v in ("anime", "latino", "anime_catalan")},
    "NOBS": {("MOVIE", "anime"): "4", ("TV", "anime"): "5",
             ("MOVIE", "latino"): "1", ("TV", "latino"): "2", ("MOVIE", "anime_catalan"): "1", ("TV", "anime_catalan"): "2"},
    "MNV": {("MOVIE", "anime"): "3", ("TV", "anime"): "4", ("MOVIE", "latino"): "10", ("TV", "latino"): "14",
            ("MOVIE", "anime_catalan"): "8", ("TV", "anime_catalan"): "8"},
}


@pytest.mark.parametrize("cls", [EMU, NOBS, MNV], ids=["EMU", "NOBS", "MNV"])
def test_ids_de_categoria_de_cada_variante(cls, tracker, monkeypatch, meta):
    """Una variante sin token en la tabla (eMuwarez no tiene anime; N.O.B.S, latino) va a la categoría normal."""
    instancia = _instancia(cls, tracker, monkeypatch)
    enviados = {(c, v): run(instancia.get_cat_id({**meta, "category": c, "variante": v}))
                for c, v in VARIANTES_ENVIADAS[cls.__name__]}
    assert enviados == VARIANTES_ENVIADAS[cls.__name__]
    # Sin variante, la de siempre.
    assert [run(instancia.get_cat_id({**meta, "category": c, "variante": None})) for c in ("MOVIE", "TV")] == ["1", "2"]


@pytest.mark.parametrize("cls, variante, categoria, cat_id", [
    (NOBS, "anime", "TV", "5"), (MNV, "latino", "MOVIE", "10"), (MNV, "anime_catalan", "TV", "8"),
], ids=["NOBS-serie-anime", "MNV-pelicula-latino", "MNV-anime-catalan"])
def test_la_variante_llega_al_formulario_de_subida(tracker, monkeypatch, upload_meta, signed_torrent,
                                                   cls, variante, categoria, cat_id):
    instancia = _instancia(cls, tracker, monkeypatch)
    (Path(upload_meta["base_dir"]) / "tmp" / "u" / f"[{cls.__name__}]DESCRIPTION.txt").write_text("descripción")
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)

    extra = {"season_int": 1, "episode_int": 1} if categoria == "TV" else {}
    assert run(instancia.upload({**upload_meta, "category": categoria, "variante": variante, **extra})) is True

    (fields, _files), = tracker.bodies
    assert fields["category_id"] == cat_id


def test_las_tablas_no_se_mezclan(tracker, emu, monkeypatch, meta):
    """Cargar NOBS no cambia los ids de EMU: cada clase guarda los suyos."""
    nobs = _instancia(NOBS, tracker, monkeypatch)
    assert run(nobs.get_res_id({**meta, "resolution": "576i"})) == "7"
    assert run(emu.get_res_id({**meta, "resolution": "576i"})) == "6"


def test_subida_a_nobs_y_milnueve(tracker, otro, upload_meta, signed_torrent, capsys):
    nombre = type(otro).__name__
    (Path(upload_meta["base_dir"]) / "tmp" / "u" / f"[{nombre}]DESCRIPTION.txt").write_text("descripción")
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)

    assert run(otro.upload({**upload_meta, "resolution": "576i", "type": "ENCODE"})) is True

    (fields, files), = tracker.bodies
    assert (fields["name"], fields["category_id"], fields["type_id"], fields["resolution_id"]) == (NAME, "1", "3", "7")
    assert files["torrent"] == signed_torrent
    guardado = Path(upload_meta["base_dir"]) / "tmp" / "u" / f"[{nombre}]Peli.torrent"
    assert torf.Torrent.read(guardado).comment == f"{otro.comentario_torrent}\n{tracker.url}/torrents/42"
    assert "eMuwarez" not in otro.comentario_torrent
    assert f"Torrent URL: {tracker.url}/torrents/42" in capsys.readouterr().out


# El nombre: el de eMuwarez en los tres trackers (Unit3dConTabla.edit_name)

@pytest.mark.parametrize("cls", [EMU, NOBS, MNV], ids=["EMU", "NOBS", "MNV"])
def test_el_nombre_es_el_de_emuwarez_en_los_tres(cls):
    instancia = cls(config={"TRACKERS": {cls.__name__: {"api_key": TOKEN}}, "DEFAULT": {}})
    espanola = {"name": "The Sea Inside AKA Mar adentro 2004 1080p", "title": "The Sea Inside", "aka": "AKA Mar adentro",
                "original_title": "Mar adentro", "original_language": "es"}
    assert instancia.edit_name(espanola) == "Mar adentro 2004 1080p"
    assert instancia.edit_name({"name": NAME, "title": "Peli", "original_language": "en"}) == NAME


def test_el_nombre_largo_pierde_aka_resolucion_y_tipo_hasta_caber():
    largo = "T" * 240
    meta = {"name": f"{largo} AKA Otro 2160p REMUX", "title": largo, "aka": "AKA Otro", "resolution": "2160p",
            "type": "REMUX", "original_language": "en"}
    nombre = EMU(config={"TRACKERS": {"EMU": {"api_key": TOKEN}}, "DEFAULT": {}}).edit_name(meta)
    assert len(nombre) <= 255 and "AKA Otro" not in nombre
    muy_largo = {**meta, "name": "X" * 300, "title": "X"}
    assert len(EMU(config={"TRACKERS": {"EMU": {"api_key": TOKEN}}, "DEFAULT": {}}).edit_name(muy_largo)) == 255


@pytest.mark.parametrize("anon, expected", [(0, "Movie\nUploaded with eMuwarr"), (1, "Movie")])
def test_destination_signature_in_upload_form(tracker, upload_meta, signed_torrent, monkeypatch, anon, expected):
    from src.utils.descgen import DescGenerator

    monkeypatch.setattr(unit3d, "DescGenerator", DescGenerator)
    config = {
        "TRACKERS": {"NOBS": {"api_key": TOKEN}},
        "DEFAULT": {},
        "SIGNATURES": {"use_global_sigs": None, "_job_signature": {"tracker": "NOBS", "value": "Uploaded with eMuwarr"}},
    }
    instance = NOBS(config=config)
    instance.domain = tracker.url
    folder = Path(upload_meta["base_dir"]) / "tmp" / upload_meta["uuid"]
    (folder / "DESCRIPTION.txt").write_text("# USE: signature-only\nMovie", encoding="utf-8")
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    assert run(instance.upload({**upload_meta, "anon": anon, "youtube": "test"})) is True
    fields, _ = tracker.bodies[0]
    assert fields["description"] == expected
    assert fields["anonymous"] == str(anon)


@pytest.mark.parametrize("status, body", [
    (200, b"<html>" + b"x" * 30_000),
    (200, {"success": False, "message": "m" * 30_000, "data": {"name": ["d" * 30_000]}}),
    (404, b"<h1 class='error__heading'>" + b"h" * 30_000 + b"</h1>"),
    (404, b"x" * 30_000),
    (422, b"x" * 30_000)])
def test_a_huge_answer_to_the_upload_is_cut_in_the_log(tracker, emu, upload_meta, capsys, status, body):
    tracker.routes[("POST", UPLOAD)] = lambda q: (status, body)
    assert run(emu.upload(upload_meta)) is False
    out = capsys.readouterr().out
    assert "caracteres)" in " ".join(out.split()) and len(out) < 15_000


def test_a_key_where_an_answer_is_cut_is_not_printed_in_part(monkeypatch):
    key = "s3cretKEYabcdefghijklmnopqrstuvwxyz0123"
    monkeypatch.setattr(unit3d.redactor, "redact", lambda text: text.replace(key, "***"))
    assert "s3cret" not in unit3d._recortado("x" * 1990 + key + "y" * 5000)
