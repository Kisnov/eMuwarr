"""El límite de peticiones por minuto que Uploadrr comparte con la app (src/utils/limitador.py).

El módulo es una copia exacta del de la app (emuwarez_uploadrr/integrations/limitador_compartido.py, cuyos tests
cubren los procesos); aquí, el formato del fichero, el modo sin directorio y el fallo abierto."""

import ast
import asyncio
import hashlib
import json
import re
from pathlib import Path

import pytest

from src.utils import limitador

DORADO = Path(__file__).parent / "golden" / "limitador.json"
con_fcntl = pytest.mark.skipif(limitador.fcntl is None, reason="sin fcntl no hay límite entre procesos")


def run(coro):
    return asyncio.run(coro)


def test_es_python_3_9():
    ast.parse(Path(limitador.__file__).read_text(encoding="utf-8"), feature_version=(3, 9))


def test_el_fichero_dorado_se_lee_igual():
    # Lo mismo comprueba la app con su copia (tests/test_limitador_compartido.py).
    marcas, penalizado_hasta = limitador.leer(DORADO.read_bytes(), 1060.0)
    assert marcas == [1010.5, 1059.0] and penalizado_hasta == 1100.0


@con_fcntl
def test_formato_y_nombre_del_fichero(tmp_path):
    limitador.reservar(tmp_path, "EMU", " clave-de-prueba \n", reloj=lambda: 1000.0)
    fichero = tmp_path / f"EMU-{hashlib.sha256(b'clave-de-prueba').hexdigest()[:16]}.json"
    assert json.loads(fichero.read_text()) == {"marcas": [1000.0], "penalizado_hasta": 0.0}


def test_sin_directorio_no_hace_nada(monkeypatch):
    def nunca(*a, **k):
        raise AssertionError("sin LIMITADOR_DIR ni CONFIG_DIR no se toca ningún fichero")

    monkeypatch.setattr(limitador, "reservar", nunca)
    monkeypatch.setattr(limitador, "penalizar", nunca)
    assert run(limitador.esperar("EMU", "k")) == 0
    limitador.apuntar_429("EMU", "k", "5")


def test_config_dir_basta(monkeypatch, tmp_path):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    assert limitador.directorio_por_entorno() == tmp_path / "limitador"
    monkeypatch.setenv("LIMITADOR_DIR", str(tmp_path / "otro"))
    assert limitador.directorio_por_entorno() == tmp_path / "otro"


def test_directorio_inservible_cuenta_en_memoria_y_avisa_una_vez(monkeypatch, tmp_path):
    fichero = tmp_path / "no-es-un-directorio"
    fichero.write_text("x")
    monkeypatch.setenv("LIMITADOR_DIR", str(fichero))
    monkeypatch.setattr(limitador, "_avisado", False)
    monkeypatch.setattr(limitador, "_locales", {})
    avisos = []
    assert run(limitador.esperar("EMU", "k", avisar=avisos.append)) < 1
    limitador.apuntar_429("EMU", "k", "5", avisar=avisos.append)
    # The 429 still pauses this process: the next request would wait, it doesn't go out at once.
    assert limitador.reservar_local("EMU", "k") > 4
    assert len(avisos) == 1 and "no está disponible" in avisos[0] and "cuenta solo" in avisos[0]


def test_sin_fichero_cada_proceso_se_queda_en_diez_por_minuto(monkeypatch):
    monkeypatch.setattr(limitador, "_locales", {})
    reloj = lambda: 1000.0  # noqa: E731
    concedidas = [limitador.reservar_local("EMU", "k", reloj=reloj) for _ in range(limitador.CAPACIDAD_SIN_FICHERO)]
    assert concedidas == [0.0] * limitador.CAPACIDAD_SIN_FICHERO
    assert limitador.reservar_local("EMU", "k", reloj=reloj) == pytest.approx(60.0)
    assert limitador.reservar_local("EMU", "k", reloj=lambda: 1060.5) == 0.0


def test_una_pausa_del_tracker_nunca_se_corta():
    # Past the longest pause the file can hold plus a window, nothing the tracker asked for is still pending.
    assert limitador.ESPERA_MAXIMA_SUBIDA >= limitador.PENALIZACION_MAXIMA + limitador.VENTANA


@con_fcntl
def test_las_cabeceras_de_la_respuesta_cuentan_lo_que_gastan_otras_apps(monkeypatch, tmp_path):
    monkeypatch.setenv("LIMITADOR_DIR", str(tmp_path))
    limitador.apuntar_cuota("EMU", "k", {"X-RateLimit-Limit": "30", "X-RateLimit-Remaining": "4"})
    datos = json.loads(next(tmp_path.glob("EMU-*.json")).read_text())
    assert len(datos["marcas"]) == 26 and datos["limite_servidor"] == 30
    limitador.apuntar_cuota("EMU", "k", {"server": "x"})  # without them nothing changes, and nothing raises
    assert len(json.loads(next(tmp_path.glob("EMU-*.json")).read_text())["marcas"]) == 26


@con_fcntl
def test_una_subida_espera_acotado_y_luego_pide(monkeypatch, tmp_path):
    monkeypatch.setenv("LIMITADOR_DIR", str(tmp_path))
    for _ in range(limitador.DEFAULT_CAPACITY):  # a full window, no pause
        limitador.reservar(tmp_path, "EMU", "k")
    avisos = []
    esperado = run(limitador.esperar("EMU", "k", espera_maxima=0.3, avisar=avisos.append))
    assert 0.3 <= esperado < 2
    # The window is 60 s from the first slot taken, and taking them all can last seconds on a busy machine.
    assert re.search(r"espera de (60|5\d) s", avisos[0]) and "se pide igualmente" in avisos[1]


@con_fcntl
def test_una_pausa_del_tracker_se_espera_entera_aunque_pase_la_espera_maxima(monkeypatch, tmp_path):
    monkeypatch.setenv("LIMITADOR_DIR", str(tmp_path))
    limitador.penalizar(tmp_path, "EMU", "k", 1.5)
    avisos = []
    esperado = run(limitador.esperar("EMU", "k", espera_maxima=0.1, avisar=avisos.append))
    assert 0.5 <= esperado < 3 and not any("se pide igualmente" in aviso for aviso in avisos)


def test_sin_fichero_tambien_vale_el_limite_que_dice_el_tracker(monkeypatch):
    monkeypatch.setattr(limitador, "_locales", {})
    reloj = lambda: 1000.0  # noqa: E731
    limitador.sincronizar_local("NOBS", "k", 6, 6, reloj=reloj)
    concedidas = [limitador.reservar_local("NOBS", "k", reloj=reloj) for _ in range(6)]
    assert concedidas.count(0.0) == 4  # 6 minus the margin of 2, below the 10 a process gets alone


@con_fcntl
def test_lo_contado_en_memoria_pasa_al_fichero_cuando_vuelve_a_servir(monkeypatch, tmp_path):
    monkeypatch.setattr(limitador, "_locales", {})
    reloj = lambda: 1000.0  # noqa: E731
    limitador.reservar_local("EMU", "k", reloj=reloj)
    limitador.reservar_local("EMU", "k", reloj=reloj)
    limitador.penalizar_local("EMU", "k", 30, reloj=reloj)
    limitador.sincronizar_local("EMU", "k", 20, 18, reloj=reloj)
    assert limitador.reservar(tmp_path, "EMU", "k", reloj=lambda: 1001.0) == pytest.approx(29.0)
    datos = json.loads(next(tmp_path.glob("EMU-*.json")).read_text())
    assert datos == {"marcas": [1000.0, 1000.0], "penalizado_hasta": 1030.0, "limite_servidor": 20}
    # The marks and the limit left the memory (merged once); the pause stays there until it ends.
    assert list(limitador._locales.values()) == [{"marcas": [], "penalizado_hasta": 1030.0, "limite_servidor": None}]
    assert len(json.loads(next(tmp_path.glob("EMU-*.json")).read_text())["marcas"]) == 2  # not added twice
    limitador.reservar(tmp_path, "EMU", "k", reloj=lambda: 1031.0)
    assert limitador._locales == {}


@con_fcntl
def test_una_pausa_sigue_valiendo_si_el_fichero_falla_otra_vez(monkeypatch, tmp_path):
    monkeypatch.setattr(limitador, "_locales", {})
    limitador.penalizar_local("EMU", "k", 30, reloj=lambda: 1000.0)
    assert limitador.reservar(tmp_path, "EMU", "k", reloj=lambda: 1001.0) == pytest.approx(29.0)  # file works
    assert limitador.reservar_local("EMU", "k", reloj=lambda: 1002.0) == pytest.approx(28.0)  # fails again


@con_fcntl
def test_al_volver_el_fichero_vale_el_limite_mas_bajo(monkeypatch, tmp_path):
    monkeypatch.setattr(limitador, "_locales", {})
    reloj = lambda: 1000.0  # noqa: E731
    limitador.sincronizar(tmp_path, "NOBS", "k", 30, 30, reloj=reloj)
    limitador.sincronizar_local("NOBS", "k", 6, 6, reloj=reloj)  # learned while the file failed
    concedidas = [limitador.reservar(tmp_path, "NOBS", "k", reloj=reloj) for _ in range(6)]
    assert concedidas.count(0.0) == 4  # 6 minus the margin, not 28


@con_fcntl
def test_si_la_escritura_falla_lo_contado_sigue_en_memoria(monkeypatch, tmp_path):
    monkeypatch.setattr(limitador, "_locales", {})
    limitador.reservar_local("EMU", "k", reloj=lambda: 1000.0)

    def falla(*a, **k):
        raise OSError("disco lleno")

    monkeypatch.setattr(limitador, "_escribir_fd", falla)
    with pytest.raises(limitador.NoDisponible):
        limitador.reservar(tmp_path, "EMU", "k", reloj=lambda: 1001.0)
    assert list(limitador._locales.values())[0]["marcas"] == [1000.0]


@con_fcntl
def test_una_pausa_corta_se_espera_con_asyncio(monkeypatch, tmp_path):
    monkeypatch.setenv("LIMITADOR_DIR", str(tmp_path))
    limitador.penalizar(tmp_path, "EMU", "k", 0.3)
    dormidas = []
    dormir = asyncio.sleep

    async def espia(segundos):
        dormidas.append(segundos)
        await dormir(segundos)

    monkeypatch.setattr(limitador.asyncio, "sleep", espia)
    assert 0.2 < run(limitador.esperar("EMU", "k")) < 2
    assert dormidas and max(dormidas) <= 0.3
