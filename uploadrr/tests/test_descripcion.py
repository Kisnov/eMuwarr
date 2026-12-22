"""Descripción de la subida (src/utils/descgen.py): gen_desc arma DESCRIPTION.txt en la
preparación y edit_desc la convierte en [EMU]DESCRIPTION.txt al subir."""
from __future__ import annotations

import asyncio

import pytest

from contrato_eventos import validar
from src.utils.descgen import DescControl, DescGenerator

CONFIG = {
    "AUTO": {"always_aid": False},
    "DEFAULT": {"add_trailer": True, "add_logo": True, "logo_size": 300, "img_size": 500},
    "SCREENS": {"per_episode": 3},
    "SIGNATURES": {"use_global_sigs": "default", "signature": "[FIRMA]"},
    "TRACKERS": {"EMU": {}},
}
CAPTURA = {"web_url": "https://pixhost.to/show/1", "raw_url": "https://img.pixhost.to/1.png", "img_url": "https://t.pixhost.to/1.png"}


def _gen_desc(tmp_path, config=None, **meta):
    meta = {"uuid": "Peli", "desc": None, "nfo": False, **meta}
    meta = asyncio.run(DescGenerator({**CONFIG, **(config or {})}, tmp_path).gen_desc(meta))
    return meta, (tmp_path / "tmp" / "Peli" / "DESCRIPTION.txt").read_text(encoding="utf-8")


def _edit_desc(tmp_path, base, tracker="EMU", desc_header="", validation=None, **meta):
    carpeta = tmp_path / "tmp" / "Peli"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "DESCRIPTION.txt").write_text(base, encoding="utf-8")
    meta = {"base_dir": str(tmp_path), "uuid": "Peli", "category": "MOVIE", "youtube": "abc", "logo": "https://logo.png",
            "screens": 1, "image_list": [CAPTURA], **meta}
    asyncio.run(DescGenerator(CONFIG, tmp_path).edit_desc(meta, tracker, desc_header=desc_header, validation=validation))
    return (carpeta / f"[{tracker}]DESCRIPTION.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("marcador", "esperado"),
    [
        ("Sin marcador", DescControl()),
        ("# USE: full", DescControl()),
        ("# USE: as-is", DescControl(as_is=True, include_screens=False, include_logo=False, include_trailer=False,
                                     include_signature=False, include_disc_info=False)),
        ("# USE: signature-only", DescControl(include_screens=False, include_logo=False, include_trailer=False,
                                              include_disc_info=False)),
        ("# USE: screens+sig", DescControl(include_logo=False, include_trailer=False, include_disc_info=False)),
        ("# USE: full+no-imgsize", DescControl(modify_img_size=False)),
    ],
)
def test_el_marcador_decide_que_lleva_la_descripcion(marcador, esperado):
    assert DescControl.from_markers(marcador) == esperado


def test_sin_descripcion_propia_queda_vacia(tmp_path):
    meta, texto = _gen_desc(tmp_path)
    assert texto == ""
    assert "description" not in meta


def test_screens_without_imgsize_keeps_the_image(tmp_path):
    description = _edit_desc(tmp_path, "# USE: screens+no-imgsize")
    assert f"[img]{CAPTURA['raw_url']}[/img]" in description


def test_auto_desc_usa_el_txt_junto_al_video(tmp_path):
    video = tmp_path / "Peli.mkv"
    video.write_bytes(b"")
    video.with_suffix(".txt").write_text("Notas del encode", encoding="utf-8")

    meta, texto = _gen_desc(tmp_path, path=str(video), auto_desc=True)

    assert texto == "\n# USE: full\nNotas del encode\n"
    assert meta["description"] == "CUSTOM"


def test_auto_desc_respeta_el_marcador_del_txt(tmp_path):
    carpeta = tmp_path / "Serie"
    carpeta.mkdir()
    (carpeta / "description.txt").write_text("# USE: as-is\nTal cual", encoding="utf-8")

    _, texto = _gen_desc(tmp_path, path=str(carpeta), auto_desc=True)

    assert texto == "\n# USE: as-is\nTal cual\n"


def test_la_carpeta_de_descripciones_gana_al_txt_del_video(tmp_path):
    video = tmp_path / "Peli.mkv"
    video.write_bytes(b"")
    video.with_suffix(".txt").write_text("Junto al vídeo", encoding="utf-8")
    descripciones = tmp_path / "descripciones"
    descripciones.mkdir()
    (descripciones / "Peli.txt").write_text("De la carpeta", encoding="utf-8")

    _, texto = _gen_desc(tmp_path, {"AUTO": {"always_aid": True, "description_folder": str(descripciones)}}, path=str(video))

    assert "De la carpeta" in texto and "Junto al vídeo" not in texto


def test_la_descripcion_de_la_app_va_entre_el_trailer_y_las_capturas(tmp_path):
    # La app pasa la descripción propia de la subida con -df: va con todo lo que se genera, no en su lugar.
    fichero = tmp_path / "7-descripcion.txt"
    fichero.write_text("[b]Notas del encode[/b]", encoding="utf-8")

    meta, base = _gen_desc(tmp_path, descfile=str(fichero))
    texto = _edit_desc(tmp_path, base)

    assert meta["description"] == "CUSTOM"
    assert texto.index("[youtube]") < texto.index("[b]Notas del encode[/b]") < texto.index(CAPTURA["raw_url"])
    assert texto.endswith("\n[FIRMA]")


def test_el_nfo_va_en_un_bloque_de_codigo(tmp_path):
    nfo = tmp_path / "Peli.nfo"
    nfo.write_text("ASCII ART", encoding="utf-8")

    meta, texto = _gen_desc(tmp_path, nfo=True, nfo_file=str(nfo))

    assert texto == "\n[code]ASCII ART[/code]\n"
    assert meta["description"] == "CUSTOM"


def test_la_descripcion_de_emu_lleva_trailer_logo_texto_capturas_y_firma(tmp_path):
    texto = _edit_desc(tmp_path, "Notas [pre]log[/pre] [hide]oculto[/hide]")

    assert texto == (
        "[center][youtube]abc[/youtube][/center]"
        "[center][img=300]https://logo.png[/img][/center]"
        "Notas [code]log[/code] [spoiler]oculto[/spoiler]"
        f"\n[center][url={CAPTURA['raw_url']}][img=500]{CAPTURA['raw_url']}[/img][/url] [/center]"
        "\n[FIRMA]"
    )


def test_tal_cual_solo_lleva_el_texto(tmp_path):
    assert _edit_desc(tmp_path, "# USE: as-is\n[pre]sin tocar[/pre]") == "[pre]sin tocar[/pre]"


def test_solo_firma_quita_trailer_logo_y_capturas(tmp_path):
    assert _edit_desc(tmp_path, "# USE: signature-only\nNotas") == "Notas\n[FIRMA]"


@pytest.mark.parametrize(("categoria", "con_trailer"), [("MOVIE", True), ("TV", True), ("MUSIC", False)])
def test_el_trailer_solo_va_en_pelis_y_series(tmp_path, categoria, con_trailer):
    assert ("[youtube]" in _edit_desc(tmp_path, "", category=categoria)) is con_trailer


def test_sin_capturas_no_hay_bloque_de_imagenes(tmp_path):
    assert "[url=" not in _edit_desc(tmp_path, "", screens=0)


@pytest.mark.parametrize(
    ("base", "minimum", "expected"),
    [
        ("", 2, 1),
        ("", 1, None),
        ("[img=400]https://manual.test/captura.png[/img]", 2, None),
        ("# USE: as-is\n[IMG]https://manual.test/1.png[/IMG][img width=9]https://manual.test/2.png[/img]", 2, None),
        ("# USE: as-is\n[img]https://manual.test/1.png[/img] [img]https://manual.test/1.png[/img] [img][/img]", 2, 1),
        ("[comparison=A,B]\nhttps://manual.test/1.png https://manual.test/2.png\n[/comparison]", 3, None),
        ("[comparison=A,B]https://manual.test/1.png,https://manual.test/2.png,https://manual.test/3.png[/comparison]", 4, 3),
        ("https://manual.test/1.png https://manual.test/2.png", 3, 1),
    ],
)
def test_el_minimo_cuenta_las_capturas_automaticas_y_las_del_texto(tmp_path, monkeypatch, base, minimum, expected):
    warnings, events = [], []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    monkeypatch.setattr("src.utils.descgen.eventos.emitir", lambda ev, **fields: events.append({"ev": ev, **fields}))

    _edit_desc(tmp_path, base, validation={"min_screens": minimum})

    if expected is None:
        assert not warnings and not events
        return
    assert warnings == [f"EMU: Capturas en la descripción: {expected}, por debajo del mínimo de {minimum}."]
    (event,) = events
    validar({"v": 1, "ts": "", **event})
    assert event["datos"] == {"capturas": expected, "minimo": minimum, "maximo": 0}


def test_avisa_del_maximo_con_las_capturas_distintas_del_pack(tmp_path, monkeypatch):
    warnings, events = [], []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    monkeypatch.setattr("src.utils.descgen.eventos.emitir", lambda ev, **fields: events.append(fields))
    first = {**CAPTURA, "local_file": "ep1.png"}
    second = {**CAPTURA, "local_file": "ep2.png", "raw_url": "https://img.pixhost.to/2.png"}
    images = {"main": [first], "episodes": {"E01": [first], "E02": [second, second, {}]}}

    output = _edit_desc(tmp_path, "", tv_pack=True, image_list=images, validation={"max_screens": 1})

    assert "[spoiler=E01]" not in output
    assert "[spoiler=E02]" in output
    assert warnings == ["EMU: El número de capturas añadidas por Uploadrr (2) supera el máximo de 1."]
    assert events == [{"codigo": "capturas_fuera_de_rango", "datos": {"capturas": 2, "minimo": 0, "maximo": 1}}]


def test_las_imagenes_del_texto_no_cuentan_para_el_maximo(tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    _edit_desc(tmp_path, "[img]https://manual.test/logo.png[/img]", validation={"max_screens": 1})
    assert not warnings


def test_la_info_de_los_discos_va_en_spoilers(tmp_path):
    discos = [{"type": "BDMV", "summary": "principal"}, {"type": "BDMV", "name": "Disco 2", "summary": "BDINFO 2"}]

    texto = _edit_desc(tmp_path, "", discs=discos)

    assert "[spoiler=Disco 2][code]BDINFO 2[/code][/spoiler]" in texto
    assert "principal" not in texto


def test_el_vob_de_un_dvd_va_en_un_spoiler(tmp_path):
    assert "[spoiler=VOB MediaInfo][code]MI[/code][/spoiler]" in _edit_desc(tmp_path, "", discs=[{"type": "DVD", "vob_mi": "MI"}])


@pytest.mark.parametrize("base", ["Notas", "# USE: as-is\nTal cual"])
def test_el_aviso_de_baja_calidad_va_arriba_siempre(tmp_path, base):
    from src.utils.descgen import AVISO_BAJA_CALIDAD

    texto = _edit_desc(tmp_path, base, desc_header="[CABECERA]", aviso_baja_calidad=True)

    assert texto.startswith(AVISO_BAJA_CALIDAD + "[CABECERA]")
    assert texto.count("[b]⚠ AVISO ⚠[/b]") == 1
    assert base.removeprefix("# USE: as-is\n") in texto


def test_sin_la_bandera_no_hay_aviso(tmp_path):
    assert "AVISO" not in _edit_desc(tmp_path, "Notas")


def test_el_aviso_solo_es_para_emu(tmp_path):
    assert "AVISO" not in _edit_desc(tmp_path, "Notas", tracker="BLU", aviso_baja_calidad=True)


def test_con_hosts_del_tracker_van_las_capturas_realojadas_y_no_las_de_otro_host(tmp_path):
    """OE takes no pixhost: with a shared tmp whose screenshots are on pixhost, the description carries the ones the
    rehoster put on an allowed host (imgbb serves them from ibb.co), never the pixhost links."""
    imgbb = {"web_url": "https://ibb.co/abc", "raw_url": "https://i.ibb.co/abc/1.png", "img_url": "https://i.ibb.co/abc/1.png"}
    carpeta = tmp_path / "tmp" / "Peli"
    carpeta.mkdir(parents=True)
    (carpeta / "DESCRIPTION.txt").write_text("", encoding="utf-8")
    meta = {"base_dir": str(tmp_path), "uuid": "Peli", "category": "MOVIE", "screens": 1, "image_list": [CAPTURA],
            "rehost_list": {"imgbb": {"main": [imgbb], "episodes": {}}}}

    asyncio.run(DescGenerator(CONFIG, tmp_path).edit_desc(meta, "OE", whitelist=["imgbox", "imgbb"]))

    texto = (carpeta / "[OE]DESCRIPTION.txt").read_text(encoding="utf-8")
    assert "i.ibb.co/abc/1.png" in texto
    assert "pixhost" not in texto


def test_un_capitulo_sin_ninguna_captura_valida_toma_las_realojadas(tmp_path):
    """A pack whose main screenshots already match the whitelist still fills an episode whose own images are all on
    a disallowed host from the rehost list: an episode with none of its images valid counts as short too."""
    def imgbb(n):
        return {"web_url": f"https://ibb.co/{n}", "raw_url": f"https://i.ibb.co/{n}/1.png",
                "img_url": f"https://i.ibb.co/{n}/1.png"}
    pix = [{**CAPTURA, "img_url": f"https://t.pixhost.to/e{i}.png", "raw_url": f"https://img.pixhost.to/e{i}.png"}
           for i in range(3)]
    carpeta = tmp_path / "tmp" / "Peli"
    carpeta.mkdir(parents=True)
    (carpeta / "DESCRIPTION.txt").write_text("", encoding="utf-8")
    meta = {"base_dir": str(tmp_path), "uuid": "Peli", "category": "TV", "tv_pack": 1, "screens": 1,
            "image_list": {"main": [imgbb("m")], "episodes": {"S01E02": pix}},
            "rehost_list": {"imgbb": {"main": [], "episodes": {"S01E02": [imgbb("a"), imgbb("b"), imgbb("c")]}}}}

    asyncio.run(DescGenerator(CONFIG, tmp_path).edit_desc(meta, "OE", whitelist=["imgbox", "imgbb"]))

    texto = (carpeta / "[OE]DESCRIPTION.txt").read_text(encoding="utf-8")
    assert "[spoiler=S01E02]" in texto and "i.ibb.co/c/1.png" in texto
    assert "pixhost" not in texto
