"""Lo que decide si se sube: ``pre_upload_checks`` -> ``dupe_check`` -> ``upload_to_trackers`` reales, contra el tracker falso.

Sin sustituir ninguna de esas funciones (``tests/test_resume.py`` sí las sustituye): un duplicado o una búsqueda que no
puede hacerse impide subir, y una subida que entró sin respuesta se reconoce con el nombre que llega por argv."""

import asyncio
import time

import httpx
import pytest

from src.args import build_parser, normalize_args
from src.clients import Clients
from src.progress import ProgressManager
from src.trackers.unit3d_tabla import class_for
from src.utils.checks import pre_upload_checks
from src.utils.console import console
from src.utils.upload import upload_to_trackers

# Los fixtures del tracker falso y de una subida preparada: son los de test_unit3d.
from test_unit3d import (  # noqa: F401
    NAME,
    SEARCH,
    SIZE,
    TOKEN,
    UPLOAD,
    download_url,
    emu,
    item,
    meta,
    resigned,
    serve_download,
    signed_torrent,
    sin_red_ni_procesos,
    tracker,
    upload_meta,
)

EMU = class_for("EMU")


class EMUConTimeoutCorto(EMU):
    def __init__(self, config):
        super().__init__(config)
        self.timeout = httpx.Timeout(0.5)


@pytest.fixture
def entorno(tracker, emu, upload_meta, monkeypatch):  # noqa: F811
    """El registro de trackers, la configuración y el gestor de progreso como los deja upload.py."""
    monkeypatch.setattr(EMU, "domain", tracker.url)
    monkeypatch.setattr(ProgressManager, "_instance", None)
    progress = ProgressManager(console, quiet=True, unattended=True)
    config = {"TRACKERS": {"EMU": {"api_key": TOKEN}}, "DEFAULT": {}}
    upload_meta.update(unattended=True, content_size=SIZE, clean_name="Peli", tag="-GRP")
    registro = {"EMU": {"class": EMUConTimeoutCorto, "type": "unit3d"}}
    return upload_meta, registro, config, progress


def _comprobar(entorno):
    meta, registro, config, _ = entorno
    skipped = []
    ok = asyncio.run(pre_upload_checks(meta, ["EMU"], registro, skipped, meta["base_dir"], config))
    return ok, skipped


def _subir(entorno):
    meta, registro, config, progress = entorno
    return asyncio.run(upload_to_trackers(meta, ["EMU"], registro, 0, 0, [], meta["base_dir"], progress, Clients(config), config))


def test_un_duplicado_encontrado_no_se_sube(tracker, entorno, capsys):
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [item(NAME, SIZE)], "links": {"next": None}})

    ok, skipped = _comprobar(entorno)

    assert ok == {"EMU": False}
    assert skipped[-1][1] == "Potential duplicate on EMU"
    assert "Exact size match" in capsys.readouterr().out
    assert tracker.calls("POST", UPLOAD) == []


def test_un_duplicado_deja_los_candidatos_con_su_ficha_y_sin_clave(tracker, entorno):
    # Siete que cuentan como duplicado (mismo tamaño ± 30 %) y uno que no (otro tamaño): van cinco, el más parecido primero.
    parecidos = [item(f"Peli {'x' * n} 1080p WEB-DL", SIZE, download_link=download_url(tracker)) for n in range(1, 8)]
    for n, entrada in enumerate(parecidos, 10):
        entrada["id"] = n
    lejos = {"id": 99, "attributes": {"name": "Peli 1080p WEB-DL", "size": SIZE * 3}}
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [*reversed(parecidos), lejos], "links": {"next": None}})

    ok, _ = _comprobar(entorno)

    assert ok == {"EMU": False}
    candidatos = entorno[0]["candidatos_duplicado"]
    assert [c["nombre"] for c in candidatos] == [f"Peli {'x' * n} 1080p WEB-DL" for n in range(1, 6)]
    assert candidatos[0] == {"nombre": "Peli x 1080p WEB-DL", "tamaño": SIZE, "enlace": f"{tracker.url}/torrents/10"}
    assert not any("rsskey" in c["enlace"] or TOKEN in c["enlace"] for c in candidatos)


def test_sin_comprobar_duplicados_no_se_busca_y_se_puede_subir(tracker, entorno, capsys):
    tracker.routes[("GET", SEARCH)] = lambda q: (200, {"data": [item(NAME, SIZE)], "links": {"next": None}})
    entorno[0]["skip_dupe_check"] = True  # -sdc: «Subir igualmente» en eMuwarr

    ok, skipped = _comprobar(entorno)

    assert ok == {"EMU": True} and skipped == []
    assert tracker.calls("GET", SEARCH) == []
    assert "Skipping dupe check" in capsys.readouterr().out
    assert "candidatos_duplicado" not in entorno[0]


def test_una_busqueda_que_falla_no_se_toma_por_sin_duplicados(tracker, entorno, capsys):
    tracker.routes[("GET", SEARCH)] = lambda q: (500, b"error")

    ok, skipped = _comprobar(entorno)

    assert ok == {"EMU": False}
    assert skipped[-1][1] == "Dupe search failed on EMU"
    out = capsys.readouterr().out
    assert "No dupes found" not in out and "HTTP 500" in out
    assert tracker.calls("POST", UPLOAD) == []


def test_un_tipo_que_emu_no_tiene_no_se_sube_ni_se_busca(tracker, entorno):
    entorno[0]["type"] = "FLAC"  # sin id en data/trackers/EMU.json: iría como type_id 0

    ok, skipped = _comprobar(entorno)

    assert ok == {"EMU": False}
    assert skipped[-1][1] == "Unknown type on EMU: FLAC"
    assert tracker.calls("GET", SEARCH) == [] and tracker.calls("POST", UPLOAD) == []


def test_sin_duplicados_se_comprueba_y_se_sube(tracker, entorno, signed_torrent, capsys):  # noqa: F811
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)

    ok, skipped = _comprobar(entorno)
    assert ok == {"EMU": True} and skipped == []
    exito, _ = _subir(entorno)

    assert exito is True
    assert "No dupes found" in capsys.readouterr().out
    assert len(tracker.calls("POST", UPLOAD)) == 1


def test_una_subida_sin_respuesta_se_recupera_con_el_nombre_de_argv(tracker, entorno, signed_torrent):  # noqa: F811
    # -mt llega como lista de palabras y normalize_args la junta: sin juntarla, el nombre buscado no coincidía.
    argv = ["-mt", *NAME.split(" ")]
    meta = entorno[0]
    meta["manual_name"] = normalize_args(build_parser({}).parse_args(argv))["manual_name"]
    assert meta["manual_name"] == NAME
    landed = []

    def subir(query):
        if not landed:
            landed.append(NAME)
            time.sleep(1)  # entra, pero contesta tarde
            return 200, {"success": True, "data": download_url(tracker)}
        return 404, {"success": False, "message": "Validation Error.", "data": {"name": ["The name has already been taken."]}}

    tracker.routes[("POST", UPLOAD)] = subir
    tracker.routes[("GET", SEARCH)] = lambda q: (
        200,
        {"data": [item(n, SIZE, download_link=download_url(tracker)) for n in landed if n == q["name"][0]], "links": {"next": None}},
    )
    serve_download(tracker, resigned(signed_torrent))

    exito, _ = _subir(entorno)

    assert exito is True
