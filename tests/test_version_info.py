"""La comprobación de versión nueva.

El repositorio y el paquete son privados, así que la aplicación no puede
preguntarle al registro. Compara el commit sellado en la imagen con el de un
manifiesto público. Lo que se prueba aquí es que NO MIENTE en ninguno de los
casos raros: sin sellar, sin manifiesto, con la red caída o con un JSON roto.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from emuwarez_uploadrr.services import version_info as vi
from tests.http_falso import falla_conexion, respuesta


@pytest.fixture(autouse=True)
def _sin_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(vi, "BUILD_INFO_FILE", tmp_path / "build_info.json")
    vi._cache.update({"cuando": 0.0, "datos": None, "error": None})
    yield
    vi._cache.update({"cuando": 0.0, "datos": None, "error": None})


def _sellar(monkeypatch, commit=None, fecha=None):
    vi.BUILD_INFO_FILE.write_text(json.dumps({"commit": commit or "unknown", "build_date": fecha or "unknown"}),
                                  encoding="utf-8")


def _manifiesto(monkeypatch, datos=None, error=None):
    monkeypatch.setattr(vi, "_descargar_manifiesto", lambda: (datos, error))


def test_al_dia_cuando_el_commit_coincide(monkeypatch):
    _sellar(monkeypatch, "abc123def456")
    _manifiesto(monkeypatch, {"commit": "abc123def456", "digest": "sha256:xyz",
                              "fecha": "2026-08-02", "notas": "algo"})
    r = vi.estado_de_version()
    assert r["estado"] == "al_dia"
    assert r["digest"] == "sha256:xyz"       # al día, el digest publicado es el tuyo
    assert r["commit_corto"] == "abc123d"


def test_avisa_cuando_hay_una_mas_nueva(monkeypatch):
    _sellar(monkeypatch, "viejo000")
    _manifiesto(monkeypatch, {"commit": "nuevo111", "digest": "sha256:nuevo",
                              "fecha": "2026-08-02", "notas": "el arreglo del 480p"})
    r = vi.estado_de_version()
    assert r["estado"] == "hay_novedad"
    assert r["ultima"]["notas"] == "el arreglo del 480p"
    # Y NO se enseña el digest publicado como si fuera el tuyo.
    assert r["digest"] is None
    assert r["ultima"]["digest"] == "sha256:nuevo"


def test_una_build_mas_nueva_que_la_publicada_no_avisa(monkeypatch):
    """A local or dev build after the release: its commit differs, but there is nothing newer to pull."""
    monkeypatch.setattr(vi, "__version__", "2.12.0")
    _sellar(monkeypatch, "propio000")
    _manifiesto(monkeypatch, {"commit": "publicado111", "version": "2.11.0", "digest": "sha256:viejo"})
    r = vi.estado_de_version()
    assert r["estado"] == "al_dia"
    assert r["digest"] is None   # the published digest is not this build's


def test_una_version_publicada_mas_nueva_avisa(monkeypatch):
    monkeypatch.setattr(vi, "__version__", "2.9.3")
    _sellar(monkeypatch, "viejo000")
    _manifiesto(monkeypatch, {"commit": "nuevo111", "version": "v2.10.0"})
    assert vi.estado_de_version()["estado"] == "hay_novedad"


def test_con_el_mismo_numero_de_version_compara_el_commit(monkeypatch):
    monkeypatch.setattr(vi, "__version__", "2.11.0")
    _sellar(monkeypatch, "otro000")
    _manifiesto(monkeypatch, {"commit": "publicado111", "version": "2.11.0"})
    assert vi.estado_de_version()["estado"] == "hay_novedad"


def test_una_version_publicada_sin_el_cero_final_es_la_misma(monkeypatch):
    """«2.11» and «2.11.0» are the same version: a different commit is something new to pull, not an older release."""
    monkeypatch.setattr(vi, "__version__", "2.11.0")
    _sellar(monkeypatch, "otro000")
    _manifiesto(monkeypatch, {"commit": "publicado111", "version": "v2.11"})
    assert vi.estado_de_version()["estado"] == "hay_novedad"
    assert vi._numeros_de_version("2.11.0") == vi._numeros_de_version("v2.11") == (2, 11)
    assert vi._numeros_de_version("2.10") == (2, 10)
    assert vi._numeros_de_version("0.0") == (0,)


def test_sin_sellar_no_se_inventa_un_estado(monkeypatch):
    """Ejecutando desde el código fuente en vez de desde la imagen."""
    _sellar(monkeypatch, None)
    _manifiesto(monkeypatch, {"commit": "loquesea"})
    r = vi.estado_de_version()
    assert r["estado"] == "desconocido"
    assert "no lleva sellado el commit" in r["motivo"]


def test_sin_manifiesto_lo_dice(monkeypatch):
    _sellar(monkeypatch, "abc123")
    _manifiesto(monkeypatch, None, "El manifiesto de versiones no existe todavía.")
    r = vi.estado_de_version()
    assert r["estado"] == "desconocido"
    assert "no existe todavía" in r["motivo"]


def test_la_red_caida_no_rompe_nada(monkeypatch):
    _sellar(monkeypatch, "abc123")
    _manifiesto(monkeypatch, None, "No se pudo consultar el manifiesto: timeout")
    r = vi.estado_de_version()
    assert r["estado"] == "desconocido"
    assert r["version"]                       # lo propio se sigue enseñando
    assert r["commit_corto"] == "abc123"


def test_un_manifiesto_sin_commit_no_cuenta(monkeypatch):
    _sellar(monkeypatch, "abc123")
    _manifiesto(monkeypatch, {"digest": "sha256:x"})
    assert vi.estado_de_version()["estado"] == "desconocido"


def test_la_cache_evita_consultar_en_cada_carga(monkeypatch):
    _sellar(monkeypatch, "abc123")
    llamadas = []

    def falso():
        llamadas.append(1)
        return {"commit": "abc123"}, None

    monkeypatch.setattr(vi, "_descargar_manifiesto", falso)
    vi.estado_de_version()
    vi.estado_de_version()
    assert len(llamadas) == 1, "consulta en cada carga de la pestaña"
    vi.estado_de_version(forzar=True)          # el botón "Comprobar ahora"
    assert len(llamadas) == 2


def test_un_json_roto_se_trata_como_error(http_falso):
    http_falso.responde(respuesta(200, cuerpo=b"{ esto no es json"))
    datos, error = vi._descargar_manifiesto()
    assert datos is None and "No se pudo leer" in error


@pytest.mark.parametrize("fallo, esperado", [
    (respuesta(404), "El manifiesto de versiones no existe todavía."),
    (respuesta(503), "El manifiesto respondió 503."),
    (falla_conexion("[Errno 111] Connection refused"),
     "No se pudo consultar el manifiesto: [Errno 111] Connection refused"),
])
def test_los_fallos_del_manifiesto_se_cuentan(http_falso, fallo, esperado):
    http_falso.responde(fallo)
    assert vi._descargar_manifiesto() == (None, esperado)


def test_el_manifiesto_se_lee(http_falso):
    http_falso.responde(respuesta(200, json={"commit": "abc"}))
    assert vi._descargar_manifiesto() == ({"commit": "abc"}, None)
    assert http_falso.ultima.headers["User-Agent"] == "emuwarr"
    assert http_falso.ultima.extensions["timeout"]["read"] == vi._TIEMPO_ESPERA


def test_la_novedad_publicada_trae_sus_novedades_en_el_idioma(monkeypatch):
    from emuwarez_uploadrr import i18n
    _sellar(monkeypatch, "viejo000")
    nov = {"es": [{"titulo": "Hola", "detalle": "uno"}], "en": [{"titulo": "Hello", "detalle": "one"}]}
    _manifiesto(monkeypatch, {"commit": "nuevo111", "version": "3.0.0", "novedades": nov})
    assert vi.estado_de_version()["ultima"]["novedades"] == [{"titulo": "Hola", "detalle": "uno"}]
    i18n.set_language("en")
    vi._cache.update({"cuando": 0.0})
    assert vi.estado_de_version()["ultima"]["novedades"] == [{"titulo": "Hello", "detalle": "one"}]


def test_un_manifiesto_sin_novedades_o_roto_da_lista_vacia(monkeypatch):
    _sellar(monkeypatch, "viejo000")
    for malo in (None, "texto", {"es": "x"}, {"es": 5}, {"es": [{"detalle": "sin titulo"}]}):
        vi._cache.update({"cuando": 0.0})
        _manifiesto(monkeypatch, {"commit": "nuevo111", "novedades": malo})
        assert vi.estado_de_version()["ultima"]["novedades"] == []


def test_the_environment_of_the_old_container_is_ignored(monkeypatch):
    """Recreating a container can copy the old one's variables: the image's own file is what counts."""
    monkeypatch.setenv("APP_COMMIT", "viejo000")
    monkeypatch.setenv("APP_BUILD_DATE", "2026-01-01T00:00:00Z")
    _sellar(monkeypatch, "nuevo1112222", "2026-02-02T00:00:00Z")
    local = vi.version_local()
    assert (local["commit"], local["commit_corto"]) == ("nuevo1112222", "nuevo11")
    assert local["construida"] == "2026-02-02T00:00:00Z"


@pytest.mark.parametrize("contenido", [None, "", "{roto", "[]", '{"commit": "unknown"}'])
def test_a_missing_or_broken_stamp_counts_as_unstamped(monkeypatch, contenido):
    monkeypatch.setenv("APP_COMMIT", "viejo000")
    if contenido is not None:
        vi.BUILD_INFO_FILE.write_text(contenido, encoding="utf-8")
    local = vi.version_local()
    assert local["commit"] is None and local["construida"] is None


def test_the_dockerfile_writes_the_stamp_the_app_reads(monkeypatch, tmp_path):
    """Runs the Dockerfile's own line, so the file name and keys can't drift apart."""
    raiz = Path(__file__).resolve().parents[1]
    dockerfile = (raiz / "Dockerfile").read_text(encoding="utf-8")
    orden = re.search(r"^RUN (printf .*) > /app/build_info\.json$", dockerfile, re.M)
    assert orden, "the Dockerfile must write /app/build_info.json"
    assert not re.search(r"^ENV APP_(COMMIT|BUILD_DATE)", dockerfile, re.M)
    if not shutil.which("sh"):
        pytest.skip("needs sh")
    salida = subprocess.run(["sh", "-c", orden[1]], capture_output=True, check=True,
                            env={"PATH": "/usr/bin:/bin", "APP_COMMIT": "abc123def456",
                                 "APP_BUILD_DATE": "2026-02-02T00:00:00Z"}).stdout
    vi.BUILD_INFO_FILE.write_bytes(salida)
    local = vi.version_local()
    assert local["commit"] == "abc123def456" and local["construida"] == "2026-02-02T00:00:00Z"
