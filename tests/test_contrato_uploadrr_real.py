"""El argv que arma la app, contra el parser de verdad de Uploadrr (`uploadrr/src/args.py`).

Las dos suites se prueban por separado: si la app pasa una opción que Uploadrr no conoce (o un valor fuera de
sus `choices`), upload.py aborta antes de empezar y cada subida falla, sin que ningún test de las dos lo vea.
Aquí se carga su parser y se le pasan los comandos que de verdad sale de build_uploadrr_emu_command.

Uploadrr vive en `uploadrr/`, en este mismo repo: es lo que copia el Dockerfile.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import types
from pathlib import Path
from unittest import mock

import pytest

from emuwarez_uploadrr.services.uploadrr_contract import (
    EXTENSIONES_SUBIBLES,
    DISC_IMAGE,
    _UPLOADRR_RES_CHOICES,
    _UPLOADRR_TYPES,
    build_uploadrr_emu_command,
)

CARPETA_UPLOADRR = Path(__file__).resolve().parents[1] / "uploadrr"


@pytest.fixture(scope="module")
def args_uploadrr():
    """El módulo `src/args.py` real de Uploadrr."""
    # src/args.py solo trae de su paquete la consola de Rich, que aquí no está instalada: el parser no la usa.
    sustitutos = {
        "src": types.ModuleType("src"),
        "src.utils": types.ModuleType("src.utils"),
        "src.utils.console": types.ModuleType("src.utils.console"),
    }
    sustitutos["src.utils.console"].console = mock.MagicMock()
    with mock.patch.dict(sys.modules, sustitutos):
        spec = importlib.util.spec_from_file_location("_uploadrr_args_real", CARPETA_UPLOADRR / "src" / "args.py")
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def parser_uploadrr(args_uploadrr) -> argparse.ArgumentParser:
    return args_uploadrr.build_parser({})


def _parsear(parser: argparse.ArgumentParser, argv: list[str]) -> argparse.Namespace:
    try:
        return parser.parse_args(argv)
    except SystemExit:
        pytest.fail(f"Uploadrr rechaza este argv (mira el stderr capturado): {argv}")


def _cmd(**cambios) -> list[str]:
    datos = dict(
        python_path="/usr/bin/python3", uploadrr_script_path="/opt/Uploadrr/upload.py",
        prepared_path="/data/subidas/Peli.2024.1080p.WEB-DL.mkv", torrent_name="Peli.2024.1080p.WEB-DL",
        tmdb_id="603", category="movie", resolution="1080p", release_format="WEB-DL",
    )
    datos.update(cambios)
    return build_uploadrr_emu_command(**datos)[2:]  # sin el intérprete ni upload.py


@pytest.mark.parametrize(
    "cambios",
    [
        {},
        # Todas las banderas a la vez: un pack de temporada de baja calidad, anónimo, release propio y reanudado.
        dict(category="tv", resolution="480p", release_format="SD", season=1, anonimo=True, personal_release=True,
             reanudar=True),
        dict(category="tv", resolution="720p", season=0, episode=5, release_format="WEBRip"),
        dict(resolution="", tmdb_id=None, release_format=None),
    ],
    ids=["pelicula", "pack-todas-las-banderas", "capitulo", "minimo"],
)
def test_uploadrr_acepta_el_comando_de_la_app(parser_uploadrr, cambios):
    argv = _cmd(**cambios)
    ns = _parsear(parser_uploadrr, argv)
    assert ns.dummy_path == [argv[0]]


@pytest.mark.parametrize("tracker, tipo", [("EMU", "sd"), ("NOBS", "encode"), ("MNV", "encode")])
def test_una_copia_sd_va_con_el_tipo_que_tiene_cada_tracker(parser_uploadrr, tracker, tipo):
    """«SD» solo existe en eMuwarez: a N.O.B.S y Milnueve un DVDRip va como «Encode», que es un tipo que tienen."""
    from emuwarez_uploadrr.integrations.emu import tiene_tipo
    argv = _cmd(resolution="576p", release_format="SD", tracker=tracker)
    assert argv[argv.index("-t") + 1] == tipo
    assert tiene_tipo(tracker, tipo)
    assert _parsear(parser_uploadrr, argv).manual_type == tipo


def test_las_banderas_llegan_con_el_nombre_que_lee_uploadrr(parser_uploadrr):
    ns = _parsear(parser_uploadrr, _cmd(category="tv", resolution="480p", season=1, anonimo=True,
                                         personal_release=True, reanudar=True))
    assert (ns.anon, ns.personalrelease, ns.resume, ns.aviso_baja_calidad) == (True, True, True, True)
    ns = _parsear(parser_uploadrr, _cmd())
    assert (ns.anon, ns.personalrelease, ns.resume, ns.aviso_baja_calidad) == (False, False, False, False)


def test_reenviar_a_qbittorrent_llega_como_solo_cliente_con_resume(parser_uploadrr):
    ns = _parsear(parser_uploadrr, _cmd(solo_cliente="4242"))
    assert (ns.solo_cliente, ns.resume) == (4242, True)
    assert _parsear(parser_uploadrr, _cmd()).solo_cliente is None


def test_el_flag_de_eventos_llega_como_global_con_la_ruta_absoluta(parser_uploadrr, args_uploadrr, tmp_path):
    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")
    destino = str(tmp_path / "eventos" / "7.jsonl")
    for cambios in ({}, dict(solo_cliente="4242"), dict(category="tv", season=1, anonimo=True, reanudar=True)):
        argv = _cmd(prepared_path=str(archivo), eventos=destino, **cambios)
        items, globales = args_uploadrr.group_args_by_path(argv)
        # Va con las banderas globales, no con las del ítem: si no, Uploadrr la rechaza con args_invalidos.
        assert items == [([], str(archivo.resolve()))] and "--eventos" in globales
        ns = parser_uploadrr.parse_args(globales)
        args_uploadrr.enforce_global_only(ns, is_global=True, parser=parser_uploadrr)
        assert ns.eventos == destino
    assert _parsear(parser_uploadrr, _cmd()).eventos is None


def test_el_config_de_la_subida_llega_como_global_con_la_ruta_absoluta(parser_uploadrr, args_uploadrr, tmp_path):
    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")
    destino = tmp_path / "config_uploadrr" / "7.yaml"
    destino.parent.mkdir()
    destino.write_text("DEFAULT: {}\n", encoding="utf-8")  # la app lo crea antes de lanzar
    for cambios in ({}, dict(solo_cliente="4242", eventos=str(tmp_path / "7.jsonl")),
                    dict(category="tv", season=1, anonimo=True, reanudar=True)):
        argv = _cmd(prepared_path=str(archivo), config=str(destino), **cambios)
        items, globales = args_uploadrr.group_args_by_path(argv)
        assert items == [([], str(archivo.resolve()))] and "--config" in globales
        ns = parser_uploadrr.parse_args(globales)
        args_uploadrr.enforce_global_only(ns, is_global=True, parser=parser_uploadrr)
        assert ns.config == str(destino)
    assert _parsear(parser_uploadrr, _cmd()).config is None


def test_la_descripcion_propia_llega_como_descfile_y_no_como_otro_video(parser_uploadrr, args_uploadrr, tmp_path):
    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")
    descripcion = tmp_path / "config_uploadrr" / "7-descripcion.txt"
    descripcion.parent.mkdir()
    descripcion.write_text("[b]Notas[/b]", encoding="utf-8")  # existe: no debe contarse como otro ítem
    for cambios in ({}, dict(category="tv", season=1, reanudar=True, config=str(tmp_path / "7.yaml"))):
        argv = _cmd(prepared_path=str(archivo), descripcion=str(descripcion), **cambios)
        items, globales = args_uploadrr.group_args_by_path(argv)
        assert items == [([], str(archivo.resolve()))]
        ns = parser_uploadrr.parse_args(globales)
        args_uploadrr.enforce_global_only(ns, is_global=True, parser=parser_uploadrr)
        assert ns.descfile == str(descripcion)
    assert _parsear(parser_uploadrr, _cmd()).descfile is None


@pytest.mark.parametrize("trailer", ["dQw4w9WgXcQ", "-bc1_2-xyzA"])
def test_el_trailer_pegado_llega_como_youtube(parser_uploadrr, args_uploadrr, tmp_path, trailer):
    """Uploadrr reads the id as `youtube_manual`; one that starts with "-" must not look like another flag."""
    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")
    for cambios in ({}, dict(category="tv", season=1, reanudar=True, descripcion=str(tmp_path / "7-d.txt"))):
        argv = _cmd(prepared_path=str(archivo), trailer=trailer, **cambios)
        items, globales = args_uploadrr.group_args_by_path(argv)
        assert items == [([], str(archivo.resolve()))]
        ns = parser_uploadrr.parse_args(globales)
        args_uploadrr.enforce_global_only(ns, is_global=True, parser=parser_uploadrr)
        assert ns.youtube_manual == trailer
    assert _parsear(parser_uploadrr, _cmd()).youtube_manual is None


def test_subir_igualmente_llega_como_skip_dupe_check_global(parser_uploadrr, args_uploadrr, tmp_path):
    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")
    for cambios in ({}, dict(category="tv", season=1, reanudar=True, eventos=str(tmp_path / "7.jsonl"))):
        argv = _cmd(prepared_path=str(archivo), sin_buscar_duplicados=True, **cambios)
        items, globales = args_uploadrr.group_args_by_path(argv)
        # Es global en Uploadrr (GLOBAL_ARGS): por ítem, la rechaza con args_invalidos.
        assert items == [([], str(archivo.resolve()))]
        ns = parser_uploadrr.parse_args(globales)
        args_uploadrr.enforce_global_only(ns, is_global=True, parser=parser_uploadrr)
        assert ns.skip_dupe_check is True
    assert _parsear(parser_uploadrr, _cmd()).skip_dupe_check is False


def _choices(parser: argparse.ArgumentParser, opcion: str) -> set[str]:
    (accion,) = [a for a in parser._actions if opcion in a.option_strings]
    return set(accion.choices)


def test_cada_resolucion_y_tipo_que_puede_mandar_la_app_existe_en_uploadrr(parser_uploadrr):
    from emuwarez_uploadrr.services.tracker_rules import VARIANTS
    assert _UPLOADRR_RES_CHOICES <= _choices(parser_uploadrr, "-res")
    assert set(VARIANTS) == _choices(parser_uploadrr, "--variante")
    assert set(_UPLOADRR_TYPES.values()) <= _choices(parser_uploadrr, "-t")
    assert {"movie", "tv"} <= _choices(parser_uploadrr, "-c")


def _meta_como_upload_py(args, parser, argv: list[str]) -> dict:
    """Lo que upload.py hace con el argv: agrupa por ruta, lo parsea y lo pasa por normalize_args y apply_special_logic."""
    items, global_argv = args.group_args_by_path(argv)
    assert items == [([], str(Path(argv[0]).resolve()))], "la ruta tiene que ser el primer elemento y la única"
    ns = parser.parse_args(global_argv)
    args.enforce_global_only(ns, is_global=True, parser=parser)
    return args.apply_special_logic(args.normalize_args(ns))


# Cada campo con su valor Y su tipo: `manual_name` como lista rompería la comparación con el nombre del tracker.
_BASE = {"manual_name": "Peli.2024.1080p.WEB-DL", "trackers": ["EMU"], "unattended": True, "tmdb_manual": "603",
         "manual_type": "webdl", "torrent_creation": "mkbrr"}


@pytest.mark.parametrize(
    "cambios, esperado, ausentes",
    [
        ({}, {**_BASE, "category": "MOVIE", "resolution": "1080p"},
         ("anon", "resume", "aviso_baja_calidad", "solo_cliente", "base_desde", "variante")),
        (dict(category="tv", season=1, episode=5),
         {**_BASE, "category": "TV", "manual_season": "S01", "manual_episode": "E05"}, ("anon", "resume")),
        (dict(category="tv", season=2, resolution="480p", anonimo=True, reanudar=True),
         {**_BASE, "category": "TV", "resolution": "480p", "manual_season": "S02", "anon": True, "resume": True,
          "aviso_baja_calidad": True, "full_dir": True}, ("manual_episode", "solo_cliente")),
        (dict(solo_cliente="4242"), {**_BASE, "category": "MOVIE", "resume": True, "solo_cliente": 4242}, ("anon",)),
        # Otro tracker: su -tk, y sin el aviso de baja calidad, que es una norma de eMuwarez.
        (dict(tracker="NOBS", resolution="480p", reanudar=True),
         {**_BASE, "trackers": ["NOBS"], "category": "MOVIE", "resolution": "480p", "resume": True},
         ("aviso_baja_calidad", "solo_cliente")),
        (dict(tracker="MNV", solo_cliente="77"),
         {**_BASE, "trackers": ["MNV"], "category": "MOVIE", "resume": True, "solo_cliente": 77}, ("anon",)),
        # «Subir también a…» sin el BASE.torrent de entonces: Uploadrr lo hace con el torrent de eMuwarez.
        (dict(tracker="NOBS", reanudar=True, base_desde="EMU:4242"),
         {**_BASE, "trackers": ["NOBS"], "category": "MOVIE", "resume": True, "base_desde": ["EMU:4242"]},
         ("aviso_baja_calidad", "solo_cliente")),
        # Several sources, in order: the torrent qBittorrent already seeds, then each tracker that has the file.
        (dict(tracker="NOBS", reanudar=True, base_desde=["QBIT:" + "ab" * 20, "EMU:4242", "MNV:7"]),
         {**_BASE, "trackers": ["NOBS"], "category": "MOVIE", "resume": True,
          "base_desde": ["QBIT:" + "ab" * 20, "EMU:4242", "MNV:7"]},
         ("aviso_baja_calidad", "solo_cliente")),
        (dict(category="tv", season=1, variante="anime_catalan"),
         {**_BASE, "category": "TV", "manual_season": "S01", "variante": "anime_catalan"}, ("anon",)),
        # A tracker with Uploadrr's naming: no -mt, so its class names it.
        (dict(tracker="NOBS", torrent_name=None),
         {**{k: v for k, v in _BASE.items() if k != "manual_name"}, "trackers": ["NOBS"], "category": "MOVIE"},
         ("manual_name",)),
    ],
    ids=["pelicula", "capitulo", "pack-480p-anonimo-resume", "solo-cliente", "nobs-480p-resume", "mnv-solo-cliente",
         "nobs-base-desde", "nobs-base-desde-varias", "pack-variante", "sin-nombre-de-emu"],
)
def test_el_comando_de_la_app_llega_a_la_meta_con_el_tipo_y_valor_que_espera_uploadrr(
        args_uploadrr, parser_uploadrr, tmp_path, cambios, esperado, ausentes):
    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")

    meta = _meta_como_upload_py(args_uploadrr, parser_uploadrr, _cmd(prepared_path=str(archivo), **cambios))

    for clave, valor in esperado.items():
        assert meta[clave] == valor and type(meta[clave]) is type(valor), (clave, meta.get(clave))
    for clave in ausentes:
        assert not meta.get(clave), (clave, meta.get(clave))


# La subida a otro tracker de punta a punta: la variante la eligen las normas de la app (tracker_rules), llega a la
# meta por el parser real y la tabla del tracker en Uploadrr (`data/trackers/<TK>.json`, la que lee
# Unit3dConTabla.get_cat_id con el token <CATEGORÍA>_<VARIANTE>) la convierte en el id de categoría.
@pytest.mark.parametrize("tracker, audio, anime, categoria, cat_id", [
    ("nobs", "spa / jpn", True, "movie", 4),     # anime a N.O.B.S: Anime (películas)
    ("mnv", "es-419 / eng", False, "movie", 10),  # película solo en latino a Milnueve: Películas Latino
])
def test_el_trabajo_de_otro_tracker_llega_con_su_variante_hasta_la_categoria(
        args_uploadrr, parser_uploadrr, tmp_path, tracker, audio, anime, categoria, cat_id):
    import json

    from emuwarez_uploadrr.services import trackers
    from emuwarez_uploadrr.services.tracker_rules import rules_for

    archivo = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    archivo.write_bytes(b"x")
    reglas = rules_for(tracker, {"audio_languages": audio}, anime=anime)
    tk = trackers.obtener(tracker).uploadrr
    argv = _cmd(prepared_path=str(archivo), tracker=tk, variante=reglas.variante, category=categoria)
    assert argv[argv.index("-tk") + 1] == tk and argv[argv.index("--variante") + 1] == reglas.variante

    meta = _meta_como_upload_py(args_uploadrr, parser_uploadrr, argv)
    assert meta["trackers"] == [tk] and meta["variante"] == reglas.variante and meta["category"] == "MOVIE"
    assert not meta.get("aviso_baja_calidad")

    tabla = json.loads((CARPETA_UPLOADRR / "data" / "trackers" / f"{tk}.json").read_text(encoding="utf-8"))
    ids = {t.upper(): e["id"] for e in tabla["categories"] for t in e["tokens"]}
    assert ids[f"{meta['category']}_{meta['variante'].upper()}"] == cat_id


def test_la_app_solo_deja_subir_los_formatos_que_sube_uploadrr():
    import ast
    import re
    # get_video descarta lo demás y la subida acaba sin vídeo; torrentman tampoco lo mete en el torrent.
    for fichero, patron in (("videoprocessor.py", r"video_extensions = \{([^}]*)\}"),
                            ("utils/torrentman.py", r"_VIDEOS_DEL_TORRENT = \{([^}]*)\}")):
        fuente = (CARPETA_UPLOADRR / "src" / fichero).read_text(encoding="utf-8")
        suyas = ast.literal_eval("{" + re.search(patron, fuente).group(1) + "}")
        assert suyas == set(EXTENSIONES_SUBIBLES), fichero
    # And a single ISO is uploaded as a disc.
    assert f'iso.suffix.lower() == "{DISC_IMAGE}"' in (CARPETA_UPLOADRR / "src" / "videoprocessor.py").read_text(
        encoding="utf-8")


def test_the_group_of_an_uploadrr_named_tracker_reaches_uploadrr(parser_uploadrr):
    """`-g <tag>` sets the group of the name Uploadrr makes; `-g0` leaves it without one."""
    ns = _parsear(parser_uploadrr, _cmd(tracker="DARK", grupo="GRUPO"))
    assert ns.tag == "GRUPO" and not ns.no_tag
    ns = _parsear(parser_uploadrr, _cmd(tracker="DARK", grupo=""))
    assert ns.no_tag and ns.tag is None


def test_the_tracker_files_folder_arrives_as_a_global_with_its_absolute_path(parser_uploadrr, args_uploadrr, tmp_path):
    """A folder that exists, after the media path: Uploadrr must not take it for something else to upload."""
    media = tmp_path / "Peli.2024.1080p.WEB-DL.mkv"
    media.write_bytes(b"x")
    folder = tmp_path / "config_uploadrr" / "7-trackers"
    folder.mkdir(parents=True)  # the app makes it before the launch
    (folder / "EMU.json").write_bytes(b"{}")
    for changes in ({}, dict(solo_cliente="4242", eventos=str(tmp_path / "7.jsonl"), config=str(tmp_path / "7.yaml")),
                    dict(category="tv", season=1, anonimo=True, reanudar=True, base_desde=["QBIT:" + "a" * 40, "EMU:7"])):
        argv = _cmd(prepared_path=str(media), tracker_files=str(folder), **changes)
        assert argv[-2:] == ["--tracker-files", str(folder)]
        items, global_argv = args_uploadrr.group_args_by_path(argv)
        assert items == [([], str(media.resolve()))] and "--tracker-files" in global_argv
        ns = parser_uploadrr.parse_args(global_argv)
        args_uploadrr.enforce_global_only(ns, is_global=True, parser=parser_uploadrr)
        assert ns.tracker_files == str(folder)
    assert _parsear(parser_uploadrr, _cmd()).tracker_files is None
    assert "--tracker-files" not in _cmd(prepared_path=str(media))
