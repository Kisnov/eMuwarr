"""Capturas que solo traen su URL (las que eMuwarr escribe en un meta.json cuando ya no está tmp/<nombre>): con
--resume se dan por hechas sin generar ni subir nada; si falta alguna, se rehacen como siempre."""

import asyncio
import json

import pytest

from src.mediainfo import MediaInfoHandler
from src.screenshots.manager import ScreenshotManager
from src.utils.meta import load_existing_meta


@pytest.fixture(autouse=True)
def sin_mediainfo(monkeypatch):
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)


def _img(nombre):
    return {"img_url": f"https://i.ibb.co/t/{nombre}", "raw_url": f"https://i.ibb.co/{nombre}",
            "web_url": f"https://ibb.co/{nombre}", "local_file": nombre}


def _capturas(tmp_path, monkeypatch, image_list, **meta):
    """Lo que hace upload.py con --resume: carga el meta.json sembrado y pasa por las capturas."""
    (tmp_path / "tmp" / "Peli.mkv").mkdir(parents=True)
    (tmp_path / "tmp" / "Peli.mkv" / "meta.json").write_text(json.dumps({"image_list": image_list}), "utf-8")
    gestor = ScreenshotManager({"DEFAULT": {"screens": 4}, "SCREENS": {"per_episode": 2}}, tmp_path)
    llamadas = []

    async def generar(meta, filename, uuid):
        llamadas.append("generar")
        return {"main": [], "episodes": {}}

    async def subir(meta, lista, *a):
        llamadas.append("subir")
        return lista

    monkeypatch.setattr(gestor.generator, "generate_screenshots", generar)
    monkeypatch.setattr(gestor.uploader, "upload_screenshots", subir)
    nuevo = {"path": "/subidas/Peli.mkv", "resume": True, "filename": "Peli", "screens": 4, **meta}
    cargado = asyncio.run(load_existing_meta(tmp_path, "/subidas/Peli.mkv", nuevo))
    resultado = asyncio.run(gestor._handle_video_content(cargado, {}))
    return gestor, resultado, llamadas


def test_las_capturas_con_url_no_se_generan_ni_se_suben(tmp_path, monkeypatch):
    lista = {"main": [_img(f"Peli-{n}.png") for n in range(4)], "episodes": {}}

    gestor, meta, llamadas = _capturas(tmp_path, monkeypatch, lista)

    assert llamadas == []
    assert meta["image_list"]["main"] == lista["main"]
    assert not gestor.faltan_capturas(meta)  # upload.py marca el paso `screenshots`


def test_un_pack_con_todos_sus_capitulos_tampoco(tmp_path, monkeypatch):
    principales = [_img(f"Serie-S01E01-{n}.png") for n in range(4)]
    lista = {"main": principales, "episodes": {"S01E01": principales, "S01E02": [_img("Serie-S01E02-0.png")] * 2}}
    filelist = ["/subidas/Serie.S01E01.mkv", "/subidas/Serie.S01E02.mkv"]

    _gestor, meta, llamadas = _capturas(tmp_path, monkeypatch, lista, tv_pack=1, filelist=filelist)

    assert llamadas == [] and meta["image_list"] == lista


def test_un_capitulo_sin_capturas_las_rehace(tmp_path, monkeypatch):
    principales = [_img(f"Serie-S01E01-{n}.png") for n in range(4)]
    filelist = ["/subidas/Serie.S01E01.mkv", "/subidas/Serie.S01E02.mkv"]

    _gestor, _meta, llamadas = _capturas(tmp_path, monkeypatch, {"main": principales, "episodes": {"S01E01": principales}},
                                         tv_pack=1, filelist=filelist)

    assert llamadas == ["generar", "subir"]


def test_is_sufficient_acepta_entradas_solo_con_url(tmp_path):
    gestor = ScreenshotManager({"DEFAULT": {}, "SCREENS": {}}, tmp_path)
    lista = {"main": [_img(f"Peli-{n}.png") for n in range(3)], "episodes": {}}
    assert gestor.generator._is_sufficient(lista, {"uuid": "Peli.mkv"}, 3)
