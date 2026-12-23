"""Captures with no picture (almost black, flat) are retaken, and interlaced sources are deinterlaced (src/screenshots/generator.py)."""

import asyncio
import random

import pytest
from PIL import Image

from src.mediainfo import MediaInfoHandler
from src.screenshots import generator as gen

ANCHO, ALTO = 192, 108


@pytest.fixture
def generador(tmp_path, monkeypatch):
    monkeypatch.setattr(MediaInfoHandler, "_instance", None)
    g = gen.ScreenshotGenerator({"SCREENS": {}}, str(tmp_path))
    g.tmp_dir = tmp_path
    g.min_image_size = 0
    # Captures are written relative to the working directory, as generate_screenshots chdirs into tmp/<uuid>.
    monkeypatch.chdir(tmp_path)
    return g


def _imagen(ruta, pixel):
    """An RGB image whose pixel (x, y) is pixel(x, y, rnd), with a fixed seed so every run draws the same one."""
    rnd = random.Random(7)
    img = Image.new("RGB", (ANCHO, ALTO))
    img.putdata([pixel(x, y, rnd) for y in range(ALTO) for x in range(ANCHO)])
    img.save(ruta)
    return str(ruta)


def _gris(v):
    return (v, v, v)


def _negra_con_grano(x, y, rnd):
    return _gris(rnd.randint(0, 20))


def _escena(x, y, rnd):
    return _gris(x * 255 // ANCHO)


def _noche_con_luces(x, y, rnd):
    # A dark street with a lamp: about 0.6% of the picture is bright, the rest is near black.
    return _gris(230) if x < 4 and y < 30 else _gris(rnd.randint(0, 25))


def _gris_plano(x, y, rnd):
    return _gris(128 + rnd.randint(-2, 2))


@pytest.mark.parametrize(
    ("pixel", "sin_contenido"),
    [
        (_negra_con_grano, True),
        (_gris_plano, True),
        (lambda x, y, rnd: _gris(y * 30 // ALTO), True),  # fade to black: a faint gradient, all of it under 30
        (_escena, False),
        (_noche_con_luces, False),
    ],
)
def test_detecta_capturas_casi_negras_o_planas(generador, tmp_path, pixel, sin_contenido):
    ruta = _imagen(tmp_path / "c.png", pixel)
    assert generador.is_low_content(ruta) is sin_contenido


def test_negra_con_grano_pasa_el_filtro_monocromatico_antiguo(generador, tmp_path):
    # The reason for the new check: grain makes the random sample of is_monochromatic see different pixels.
    ruta = _imagen(tmp_path / "c.png", _negra_con_grano)
    assert not generador.is_monochromatic(ruta)
    assert generador.is_low_content(ruta)


def test_imagen_ilegible_no_cuenta_como_sin_contenido(generador, tmp_path):
    ruta = tmp_path / "rota.png"
    ruta.write_bytes(b"no es un png")
    assert generador.is_low_content(str(ruta)) is False


def _tomas_falsas(generador, tmp_path, monkeypatch, oscura_si):
    """_take_screenshot writes a dark capture when oscura_si(ss_time) and a normal one otherwise."""
    tomas = []

    async def tomar(file, output, ss_time, *args, **kwargs):
        tomas.append(ss_time)
        _imagen(output, _negra_con_grano if oscura_si(ss_time) else _escena)
        return (output, ss_time)

    monkeypatch.setattr(generador, "_take_screenshot", tomar)
    return tomas


def _primera_ronda(generador, tmp_path, tiempos, oscura_si):
    return [(_imagen(tmp_path / f"f-{i}.png", _negra_con_grano if oscura_si(t) else _escena), t) for i, t in enumerate(tiempos)]


def test_una_captura_casi_negra_se_repite_en_otro_momento(generador, tmp_path, monkeypatch):
    def oscura_si(t):
        return t == 600

    tomas = _tomas_falsas(generador, tmp_path, monkeypatch, oscura_si)
    primera = _primera_ronda(generador, tmp_path, [300, 600, 900], oscura_si)

    validas = asyncio.run(generador._validate_and_retry({}, primera, "v.mkv", "f", 1200, "none", 3))

    assert len(validas) == 3 and len(tomas) == 1 and tomas[0] != 600
    assert all(not generador.is_low_content(p) for p, _ in validas)
    assert not (tmp_path / "f-1.png").exists(), "the dark capture is removed so it is never uploaded"


def test_si_todo_sale_oscuro_se_usan_las_oscuras_antes_que_quedarse_corto(generador, tmp_path, monkeypatch):
    def oscura_si(_t):
        return True

    _tomas_falsas(generador, tmp_path, monkeypatch, oscura_si)
    primera = _primera_ronda(generador, tmp_path, [300, 600], oscura_si)

    validas = asyncio.run(generador._validate_and_retry({}, primera, "v.mkv", "f", 1200, "none", 2))

    assert [t for _, t in validas] == [300, 600], "the first-round dark captures are kept, in order"
    sobrantes = {p.name for p in tmp_path.glob("f-*.png")} - {gen.Path(p).name for p, _ in validas}
    assert not sobrantes, "the dark retakes that were not used are removed"


def test_las_buenas_de_la_repeticion_van_antes_que_las_oscuras(generador, tmp_path, monkeypatch):
    def oscura_si(t):
        return t in (300, 600)

    tomas = _tomas_falsas(generador, tmp_path, monkeypatch, oscura_si)
    primera = _primera_ronda(generador, tmp_path, [300, 600, 900], oscura_si)
    # Of the two retakes, the first lands on a dark time too.
    monkeypatch.setattr(generador, "_generate_valid_ss_times", lambda *a, **k: [300, 450])

    validas = asyncio.run(generador._validate_and_retry({}, primera, "v.mkv", "f", 1200, "none", 3))

    assert tomas == [300, 450]
    # The good ones (first round, then the good retake) and only then the first-round dark capture at 300.
    assert [(gen.Path(p).name, t) for p, t in validas] == [("f-2.png", 900), ("f-4.png", 450), ("f-0.png", 300)]
    assert generador.is_low_content(validas[-1][0])
    restantes = {p.name for p in tmp_path.glob("f-*.png")}
    assert restantes == {"f-0.png", "f-2.png", "f-4.png"}, "the unused dark first-round and retake captures are removed"


@pytest.mark.parametrize(
    ("resolucion", "entrelazado"),
    [("1080i", True), ("576i", True), ("480I", True), ("1080p", False), ("2160p", False), ("OTHER", False), ("", False), (None, False)],
)
def test_entrelazado_segun_la_resolucion(resolucion, entrelazado):
    assert gen.ScreenshotGenerator._es_entrelazado({"resolution": resolucion}) is entrelazado


@pytest.fixture
def filtro(generador, tmp_path, monkeypatch):
    llamadas = []

    class Proceso:
        returncode = 1

        async def communicate(self):
            return b"", b""

    async def ffmpeg_falso(*args, **_kwargs):
        llamadas.append(list(args))
        return Proceso()

    monkeypatch.setattr(gen.asyncio, "create_subprocess_exec", ffmpeg_falso)

    def vf(entrelazado, hdr=""):
        generador.entrelazado = entrelazado
        asyncio.run(generador._take_screenshot("v.mkv", str(tmp_path / "s.png"), 60, "", False, retries=1, hdr=hdr))
        args = llamadas[-1]
        return args[args.index("-vf") + 1]

    vf.llamadas = llamadas
    return vf


def test_un_fichero_entrelazado_se_desentrelaza_antes_de_todo(filtro):
    assert filtro(True).startswith("yadif,")
    assert filtro(True, hdr="HDR").startswith("yadif,zscale=")


def test_dolby_vision_entrelazado_sigue_iniciando_vulkan(filtro):
    assert filtro(True, hdr="DV").startswith("yadif,libplacebo=")
    assert filtro.llamadas[-1][1:3] == ["-init_hw_device", "vulkan"]


def test_un_fichero_progresivo_no_se_desentrelaza(filtro):
    assert "yadif" not in filtro(False)


def test_generate_screenshots_toma_el_entrelazado_de_la_resolucion(generador, tmp_path, monkeypatch):
    vistos = []

    async def fichero(*_args, **_kwargs):
        vistos.append(generador.entrelazado)
        return {"main": [], "episodes": {}}

    monkeypatch.setattr(generador, "_generate_file_screenshots", fichero)
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    generador.base_dir = tmp_path
    for resolucion in ("1080i", "1080p"):
        asyncio.run(generador.generate_screenshots({"resolution": resolucion}, "f", "u"))
    assert vistos == [True, False]
