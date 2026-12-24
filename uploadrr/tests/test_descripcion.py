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


@pytest.mark.parametrize(("categoria", "con_trailer"), [("MOVIE", True), ("TV", True), ("FANRES", False)])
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


@pytest.mark.parametrize("use_preview", [False, True])
def test_existing_manual_capture_is_preserved_and_counts_once(tmp_path, monkeypatch, use_preview):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    url = CAPTURA["img_url" if use_preview else "raw_url"]
    embed = f"[url={CAPTURA['web_url']}][IMG=320]{url}[/IMG][/url]"
    manual = f"Notes\n{embed}\n{embed}"

    output = _edit_desc(tmp_path, manual, validation={"min_screens": 2})

    assert manual in output
    assert f"[img=500]{CAPTURA['raw_url']}[/img]" not in output
    assert "[center][/center]" not in output
    assert len(warnings) == 1
    assert "Capturas en la descripción: 1, por debajo del mínimo de 2." in warnings[0]
    warnings.clear()
    _edit_desc(tmp_path, manual, validation={"min_screens": 1})
    assert not warnings


@pytest.mark.parametrize(
    "manual",
    [
        "{raw}",
        "[url={raw}]See screenshot[/url]",
        "[url]{raw}[/url]",
        "[code][img]{raw}[/img][/code]",
        "[pre][img]{raw}[/img][/pre]",
        "[noparse][img]{raw}[/img][/noparse]",
        "[img=wide]{raw}[/img]",
        "[img]{raw}?size=other[/img]",
    ],
)
def test_plain_links_and_literal_markup_do_not_hide_a_capture(tmp_path, manual):
    output = _edit_desc(tmp_path, manual.format(raw=CAPTURA["raw_url"]))

    assert f"[img=500]{CAPTURA['raw_url']}[/img]" in output


def test_a_link_to_the_capture_with_an_unrelated_embed_is_not_a_match(tmp_path):
    manual = f"[url={CAPTURA['raw_url']}][img]https://images.test/other.png[/img][/url]"

    output = _edit_desc(tmp_path, manual)

    assert manual in output
    assert f"[img=500]{CAPTURA['raw_url']}[/img]" in output


def test_one_manual_preview_does_not_count_as_two_different_captures(tmp_path):
    second = {**CAPTURA, "raw_url": "https://images.test/frame2.png"}
    manual = f"[img]{CAPTURA['img_url']}[/img]"

    output = _edit_desc(tmp_path, manual, image_list=[CAPTURA, second], screens=2)

    assert manual in output
    for image in (CAPTURA, second):
        assert f"[img=500]{image['raw_url']}[/img]" in output


def test_a_linked_shared_preview_identifies_its_own_capture(tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    second = {**CAPTURA, "raw_url": "https://images.test/frame2.png"}
    manual = f"[url={CAPTURA['raw_url']}][img]{CAPTURA['img_url']}[/img][/url]"

    output = _edit_desc(tmp_path, manual, tracker="TL", image_list=[CAPTURA, second], screens=2,
                        validation={"min_screens": 2, "max_screens": 2})

    assert output.count(manual) == 1
    assert f"[url={second['raw_url']}][img]{second['img_url']}[/img][/url]" in output
    assert not warnings


@pytest.mark.parametrize("extra_plain", [False, True])
def test_exact_linked_preview_does_not_also_count_as_another_full_image(tmp_path, monkeypatch, extra_plain):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    first = CAPTURA
    second = {**first, "raw_url": "https://images.test/frame2.png", "img_url": first["raw_url"]}
    linked = f"[url={second['raw_url']}][img]{second['img_url']}[/img][/url]"
    manual = linked + (f"\n[img]{first['raw_url']}[/img]" if extra_plain else "")

    output = _edit_desc(tmp_path, manual, tracker="TL", image_list=[first, second], screens=2,
                        validation={"min_screens": 2, "max_screens": 2})

    assert manual in output
    assert output.count(linked) == 1
    auto_first = f"[url={first['raw_url']}][img]{first['img_url']}[/img][/url]"
    assert (auto_first in output) is not extra_plain
    assert not warnings

def test_manual_and_automatic_pack_captures_share_the_same_count(tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    first = {**CAPTURA, "local_file": "ep1.png"}
    overlap = {**CAPTURA, "local_file": "ep2.png"}
    second = {**CAPTURA, "local_file": "ep3.png", "raw_url": "https://images.test/frame2.png",
              "img_url": "https://images.test/thumb2.png"}
    images = {"main": [first], "episodes": {"E01": [first], "E02": [overlap], "E03": [second, second]}}
    manual = f"[img]{CAPTURA['raw_url']}[/img]"

    output = _edit_desc(tmp_path, manual, tv_pack=True, image_list=images, validation={"min_screens": 2, "max_screens": 2})

    assert output.count(manual) == 1
    assert "[spoiler=E01]" not in output
    assert "[spoiler=E02]" not in output
    assert "[spoiler=E03]" in output
    assert output.count(f"[img=500]{second['raw_url']}[/img]") == 1
    assert not warnings

@pytest.mark.parametrize("tracker", ["EMU", "BLU"])
def test_complete_comparison_already_contains_the_automatic_capture(tmp_path, monkeypatch, tracker):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    manual = f"[comparison=A,B]{CAPTURA['raw_url']},https://images.test/other.png[/comparison]"

    output = _edit_desc(tmp_path, manual, tracker=tracker, validation={"min_screens": 3})

    assert output.count(CAPTURA["raw_url"]) == (2 if tracker == "EMU" else 1)
    assert "[img=500]" not in output
    assert warnings == [f"{tracker}: Capturas en la descripción: 2, por debajo del mínimo de 3."]


def test_a_full_image_and_its_preview_count_as_one_capture(tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    manual = f"[img]{CAPTURA['raw_url']}[/img][img]{CAPTURA['img_url']}[/img]"

    output = _edit_desc(tmp_path, manual, validation={"min_screens": 2})

    assert manual in output
    assert "[img=500]" not in output
    assert warnings == ["EMU: Capturas en la descripción: 1, por debajo del mínimo de 2."]


@pytest.mark.parametrize("tracker", ["EMU", "BLU"])
def test_unclosed_comparison_in_literal_does_not_consume_visible_images(tmp_path, monkeypatch, tracker):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    visible = f"[img]{CAPTURA['raw_url']}[/img]"
    literal = "[code][comparison=A,B][/code]"
    manual = f"{literal}\n{visible}\n[comparison=A,B]https://images.test/b.png,https://images.test/c.png[/comparison]"

    output = _edit_desc(tmp_path, manual, tracker=tracker, validation={"min_screens": 4})

    assert f"{literal}\n{visible}" in output
    assert "[img=500]" not in output
    assert warnings == [f"{tracker}: Capturas en la descripción: 3, por debajo del mínimo de 4."]


@pytest.mark.parametrize(("marker", "screens"), [("# USE: as-is\n", 1), ("# USE: signature-only\n", 1), ("", 0)])
def test_full_image_and_preview_count_once_with_automatic_screens_disabled(tmp_path, monkeypatch, marker, screens):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    manual = f"[img]{CAPTURA['raw_url']}[/img][img]{CAPTURA['img_url']}[/img]"

    output = _edit_desc(tmp_path, marker + manual, screens=screens, validation={"min_screens": 2})

    assert manual in output
    assert "[img=500]" not in output
    assert warnings == ["EMU: Capturas en la descripción: 1, por debajo del mínimo de 2."]


@pytest.mark.parametrize("tracker", ["EMU", "BLU"])
@pytest.mark.parametrize(
    "raw",
    [
        "https://images.test/frame.png?variant=sample.png&size=full#frame",
        "https://images.test/render?file=frame.png&size=full",
        "https://images.test/render?source=https://cdn.test/frame.jpg&size=full",
    ],
)
def test_comparison_keeps_query_and_fragment_when_matching_a_capture(tmp_path, monkeypatch, tracker, raw):
    warnings, events = [], []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    monkeypatch.setattr("src.utils.descgen.eventos.emitir", lambda ev, **fields: events.append({"ev": ev, **fields}))
    capture = {**CAPTURA, "raw_url": raw}
    manual = f"[comparison=A,B]{raw},https://images.test/other.jpg[/comparison]"

    output = _edit_desc(tmp_path, manual, tracker=tracker, image_list=[capture], validation={"min_screens": 3})

    if tracker == "EMU":
        assert f"[img=350]{raw}[/img]" in output
    else:
        assert manual in output
    assert "[img=500]" not in output
    assert warnings == [f"{tracker}: Capturas en la descripción: 2, por debajo del mínimo de 3."]
    assert events == [{"ev": "aviso", "codigo": "capturas_fuera_de_rango",
                       "datos": {"capturas": 2, "minimo": 3, "maximo": 0}}]


@pytest.mark.parametrize(("marker", "screens"), [("# USE: as-is\n", 1), ("# USE: signature-only\n", 1), ("", 0)])
@pytest.mark.parametrize("episode", [False, True])
def test_rehosted_full_image_and_preview_count_once_with_automatic_screens_disabled(
    tmp_path, monkeypatch, marker, screens, episode,
):
    warnings = []
    monkeypatch.setattr("src.utils.descgen.log.warning", lambda msg, *args: warnings.append(msg % args))
    manual = f"[img]{CAPTURA['raw_url']}[/img][img]{CAPTURA['img_url']}[/img]"
    rehosted = {"main": [], "episodes": {"E01": [CAPTURA]}} if episode else {"main": [CAPTURA], "episodes": {}}

    output = _edit_desc(tmp_path, marker + manual, screens=screens, image_list=[], rehost_list={"pixhost": rehosted},
                        validation={"min_screens": 2})

    assert manual in output
    assert "[img=500]" not in output
    assert warnings == ["EMU: Capturas en la descripción: 1, por debajo del mínimo de 2."]


@pytest.mark.parametrize("episode", [False, True])
def test_preview_stays_ambiguous_when_a_matching_capture_is_outside_the_limit(tmp_path, episode):
    second = {**CAPTURA, "raw_url": "https://images.test/second.png"}
    manual = f"[img]{CAPTURA['img_url']}[/img]"
    if episode:
        fillers = [
            {**CAPTURA, "raw_url": f"https://images.test/{number}.png",
             "img_url": f"https://images.test/{number}-thumb.png"}
            for number in range(2)
        ]
        images = {"main": [], "episodes": {"E01": [CAPTURA, *fillers, second]}}
    else:
        images = [CAPTURA, second]

    output = _edit_desc(tmp_path, manual, tv_pack=episode, image_list=images, screens=1)

    assert manual in output
    assert f"[img=500]{CAPTURA['raw_url']}[/img]" in output
    assert second["raw_url"] not in output


def test_as_is_suppresses_screens_independently_of_include_screens(tmp_path, monkeypatch):
    monkeypatch.setattr(DescControl, "from_markers", staticmethod(lambda _: DescControl(as_is=True)))
    second = {**CAPTURA, "raw_url": "https://images.test/second.png", "img_url": "https://images.test/thumb2.png"}
    manual = f"[img]{CAPTURA['raw_url']}[/img]"

    output = _edit_desc(tmp_path, f"# USE: as-is\n{manual}", screens=2, image_list=[CAPTURA, second])

    assert output == manual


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


def test_una_captura_con_la_imagen_en_otro_host_no_entra_aunque_su_miniatura_si(tmp_path):
    """The description embeds the full image (raw_url) and its preview (img_url): both must be on an allowed host."""
    mezclada = {"web_url": "https://ibb.co/abc", "raw_url": "https://img.pixhost.to/1.png",
                "img_url": "https://i.ibb.co/abc/1.png"}
    imgbb = {"web_url": "https://ibb.co/x", "raw_url": "https://i.ibb.co/x/1.png", "img_url": "https://i.ibb.co/x/1.png"}
    carpeta = tmp_path / "tmp" / "Peli"
    carpeta.mkdir(parents=True)
    (carpeta / "DESCRIPTION.txt").write_text("", encoding="utf-8")
    meta = {"base_dir": str(tmp_path), "uuid": "Peli", "category": "MOVIE", "screens": 1, "image_list": [mezclada],
            "rehost_list": {"imgbb": {"main": [imgbb], "episodes": {}}}}

    asyncio.run(DescGenerator(CONFIG, tmp_path).edit_desc(meta, "OE", whitelist=["imgbox", "imgbb"]))

    texto = (carpeta / "[OE]DESCRIPTION.txt").read_text(encoding="utf-8")
    assert "i.ibb.co/x/1.png" in texto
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
