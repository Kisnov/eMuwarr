"""Carpeta manual: una instancia `carpeta` escanea vídeos del disco que no vienen de Radarr/Sonarr, guessit lee el nombre
y la ficha de TMDb la confirma el usuario antes de subir. TMDb y MediaInfo van de mentira."""
from __future__ import annotations

import json
import os

import pytest

from emuwarr.database import connect, init_db
from emuwarr.integrations import tmdb
from emuwarr.integrations.base import IntegrationError
from emuwarr.services import library, media_info_service
from emuwarr.services.instances import add_instance, get_instance, list_instances
from emuwarr.services.library import carpeta
from emuwarr.services.settings import set_setting_canonical
from tests.segundo_plano import lanzar

PELI = "Oppenheimer.2023.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv"
PACK = "Shogun.2024.S01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO"
CAPITULOS = [f"{PACK}/Shogun.2024.S01E0{n}.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv" for n in (1, 2)]
MEDIA = {"video_codec": "H.264", "audio_codec": "EAC3", "audio_languages": "ESP / ENG", "subtitle_languages": "ESP"}


@pytest.fixture
def carpeta_dir(tmp_path):
    raiz = tmp_path / "manual"
    for rel in (PELI, *CAPITULOS, f"{PACK}/Sample/sample.mkv", "notas.txt"):
        fichero = raiz / rel
        fichero.parent.mkdir(parents=True, exist_ok=True)
        fichero.write_bytes(b"x" * 10)
    return raiz


@pytest.fixture
def lecturas(monkeypatch):
    leidas = []
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda ruta: leidas.append(ruta) or dict(MEDIA))
    return leidas


@pytest.fixture
def busquedas(monkeypatch):
    hechas = []

    def buscar(kind, query, *, year=None, conn=None, **_):
        hechas.append((kind, query, year))
        if kind == "movie":
            return [{"id": 872585, "title": "Oppenheimer", "original_title": "Oppenheimer",
                     "release_date": "2023-07-19", "poster_path": "/oppi.jpg", "overview": "Física."}]
        return [{"id": 126308, "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27"},
                {"id": 1, "name": "Shogun", "original_name": "Shogun", "first_air_date": "1980-09-15"}]

    monkeypatch.setattr(tmdb, "search", buscar)
    return hechas


@pytest.fixture
def fichas(monkeypatch):
    def detalles(kind, tmdb_id, **_):
        if kind == "movie":
            return {"id": int(tmdb_id), "title": "Oppenheimer", "original_title": "Oppenheimer",
                    "release_date": "2023-07-19", "imdb_id": "tt15398776", "poster_path": "/oppi.jpg"}
        return {"id": int(tmdb_id), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
                "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573},
                "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]}

    monkeypatch.setattr(tmdb, "get_details", detalles)


@pytest.fixture
def conn(isolated_db, carpeta_dir):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    set_setting_canonical(c, "library.additional_roots", json.dumps([str(isolated_db)]))
    set_setting_canonical(c, "tmdb.api_key", "clave-tmdb")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def instancia(conn, carpeta_dir):
    return get_instance(conn, add_instance(conn, "carpeta", "Manual", str(carpeta_dir), ""))


def _escanear(conn, instancia):
    return library.sync_instance(conn, get_instance(conn, instancia.id))


def _confirmar(conn, instancia, mostrado):
    """What «Quitar N vídeos» sends: the count and the set of the held removals it showed (a RemovalsHeld)."""
    return library.sync_instance(conn, get_instance(conn, instancia.id), accepted_removals=mostrado.held,
                                 accepted_set=mostrado.held_set)


def _filas(conn, instancia):
    return {r["external_id"]: dict(r) for r in conn.execute(
        "SELECT * FROM library_items WHERE instance_id = ?", (instancia.id,))}


def test_guessit_da_la_fuente_la_resolucion_y_el_grupo():
    peli = carpeta.analizar_nombre(PELI)
    assert peli == {"tipo": "movie", "titulo": "Oppenheimer", "anio": 2023, "temporada": None, "episodios": [],
                         "resolucion": "1080p", "fuente": "WEB-DL", "grupo": "GRUPO"}
    rip = carpeta.analizar_nombre("Arcane.S02E03.2160p.NF.WEBRip.x265-GRUPO.mkv")
    assert (rip["tipo"], rip["temporada"], rip["episodios"], rip["fuente"]) == ("episode", 2, [3], "WEBRip")
    doble = carpeta.analizar_nombre("Breaking.Bad.S01E01-E02.720p.BluRay.x264-GRUPO.mkv")
    assert (doble["episodios"], doble["fuente"], doble["resolucion"]) == ([1, 2], "BluRay", "720p")
    # Sin temporada en el nombre: la de la carpeta.
    assert carpeta.analizar_nombre("Frieren/Season 1/Frieren - S01E05 - 1080p WEB-DL.mkv")["temporada"] == 1


def test_el_escaneo_crea_la_pelicula_y_la_serie_por_identificar(conn, instancia, lecturas, busquedas):
    importados, faltantes = _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert (importados, faltantes) == (3, 0)   # la muestra y el .txt no cuentan
    peli = filas[f"peli:{PELI}"]
    assert peli["item_type"] == "movie" and peli["tmdb_id"] is None and peli["title"] == "Oppenheimer"
    assert (peli["source"], peli["resolution"], peli["release_group"], peli["local_status"]) == (
        "WEB-DL", "1080p", "GRUPO", "Disponible")
    assert (peli["video_codec"], peli["audio_languages"]) == ("H.264", "ESP / ENG")
    assert json.loads(peli["raw_json"])["sugerencia"]["tmdb_id"] == "872585"
    serie = filas["serie:shogun:2024:1080p"]
    temporada = filas["season:shogun:2024:1080p:1"]
    capitulos = [filas[f"episode:{c}"] for c in CAPITULOS]
    assert temporada["parent_id"] == serie["id"] and {c["parent_id"] for c in capitulos} == {temporada["id"]}
    assert [c["title"] for c in capitulos] == ["Shogun S01E01", "Shogun S01E02"]
    assert temporada["video_codec"] == "H.264" and temporada["size_bytes"] == 20   # el resumen de la temporada
    # Dos «Shogun» en TMDb, y el del año del nombre es uno: esa es la sugerencia.
    assert json.loads(serie["raw_json"])["sugerencia"]["tmdb_id"] == "126308"
    assert carpeta.contar_por_identificar(conn, instancia.id) == 2


def test_volver_a_escanear_no_relee_ni_vuelve_a_buscar(conn, instancia, lecturas, busquedas):
    _escanear(conn, instancia)
    leidas, buscadas = len(lecturas), len(busquedas)
    _escanear(conn, instancia)
    assert (len(lecturas), len(busquedas)) == (leidas, buscadas)


def test_identificar_la_pelicula_sobrevive_al_escaneo(conn, instancia, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    peli = _filas(conn, instancia)[f"peli:{PELI}"]
    assert carpeta.identificar(conn, peli["id"], "872585", "movie") == peli["id"]
    _escanear(conn, instancia)
    peli = _filas(conn, instancia)[f"peli:{PELI}"]
    assert (peli["tmdb_id"], peli["imdb_id"], peli["year"]) == ("872585", "tt15398776", 2023)
    assert peli["poster_url"] == "https://image.tmdb.org/t/p/original/oppi.jpg"
    assert "sugerencia" not in json.loads(peli["raw_json"])
    with pytest.raises(ValueError):
        carpeta.identificar(conn, peli["id"], "126308", "tv")


def test_identificar_la_serie_llega_a_sus_capitulos(conn, instancia, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    capitulo = _filas(conn, instancia)[f"episode:{CAPITULOS[0]}"]
    serie_id = carpeta.identificar(conn, capitulo["id"], "126308")   # desde un capítulo, la serie
    _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert filas["serie:shogun:2024:1080p"]["id"] == serie_id
    capitulo = filas[f"episode:{CAPITULOS[0]}"]
    assert (capitulo["tmdb_id"], capitulo["tvdb_id"], capitulo["title"]) == ("126308", "392573", "Shōgun S01E01")
    assert json.loads(capitulo["raw_json"])["episode"]["airDate"] == "2024-02-27"
    assert filas["season:shogun:2024:1080p:1"]["title"] == "Shōgun - Temporada 1"


def test_el_pack_de_carpeta_pide_la_ficha_y_la_temporada_entera(conn, instancia, lecturas, busquedas, fichas):
    from emuwarr.services.season_pack import _get_season_episodes
    _escanear(conn, instancia)
    temporada = _filas(conn, instancia)["season:shogun:2024:1080p:1"]
    serie = _filas(conn, instancia)["serie:shogun:2024:1080p"]
    capitulos = _get_season_episodes(temporada["id"], conn)
    assert "Identifica la serie" in carpeta.errores_de_temporada(temporada, serie, capitulos)[0]
    carpeta.identificar(conn, serie["id"], "126308")
    serie = _filas(conn, instancia)["serie:shogun:2024:1080p"]
    errores = carpeta.errores_de_temporada(temporada, serie, capitulos)
    assert errores == ["Temporada incompleta: hay 2 de 10 capítulos según TMDb (faltan 3, 4, 5, 6, 7, 8, 9, 10)."]
    # Una temporada de Sonarr no pasa por aquí.
    assert carpeta.errores_de_temporada({**temporada, "instance_type": "sonarr"}, serie, capitulos) == []
    # Lo que faltan son los capítulos de TMDb; sin la serie, o de otra instancia, no se sabe.
    assert carpeta.missing_episodes(temporada, serie, capitulos)[:2] == (2, 10)
    assert carpeta.missing_episodes(temporada, None, capitulos) is None
    assert carpeta.missing_episodes({**temporada, "instance_type": "sonarr"}, serie, capitulos) is None


def test_sin_identificar_no_se_sube(conn, instancia, lecturas, busquedas):
    from emuwarr.services.upload_preflight import validate_upload_preconditions
    _escanear(conn, instancia)
    peli = _filas(conn, instancia)[f"peli:{PELI}"]
    errores = validate_upload_preconditions(peli, conn=conn)["errors"]
    assert any("Identifica la ficha en TMDb" in e for e in errores)


def _en_otro_disco(conn, instancia, prefijo=""):
    """As if the stored files under `prefijo` were on another filesystem (a disk mounted there): their device differs
    from the folder's."""
    for fila in conn.execute("SELECT id, external_id, raw_json FROM library_items WHERE instance_id = ? AND "
                             "item_type IN ('movie', 'episode')", (instancia.id,)).fetchall():
        if fila["external_id"].split(":", 1)[1].startswith(prefijo):
            raw = json.loads(fila["raw_json"])
            raw["file_id"] = [raw["file_id"][0] + 1, raw["file_id"][1]]
            conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps(raw), fila["id"]))
    conn.commit()


def _estado(conn, instancia, external_id):
    return _filas(conn, instancia)[external_id]["local_status"]


def test_lo_que_sale_de_la_carpeta_se_quita_y_vaciarla_pide_confirmacion(
        conn, instancia, carpeta_dir, lecturas, busquedas):
    from emuwarr.services.instances import last_syncs
    _escanear(conn, instancia)
    (carpeta_dir / CAPITULOS[1]).unlink()
    _escanear(conn, instancia)
    assert f"episode:{CAPITULOS[1]}" not in _filas(conn, instancia)
    # Emptied, on the same disk: a share or pool whose storage went (NFS, SMB, mergerfs, shfs keep their device) looks
    # just the same, so nothing is removed until the user confirms it, and meanwhile nothing is uploaded from it.
    for rel in (PELI, CAPITULOS[0]):
        (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld, match="no se ha borrado nada") as retenidas:
        library.sync_instance_con_candado(conn, instancia.id)
    assert retenidas.value.held == 2 and "quita la instancia" not in str(retenidas.value)
    assert last_syncs(conn)[instancia.id]["held"] == 2
    assert _estado(conn, instancia, f"peli:{PELI}") == "Faltante"
    assert _estado(conn, instancia, f"episode:{CAPITULOS[0]}") == "Faltante"
    # The confirmation from Instancias (the count and the set it showed) removes them.
    assert last_syncs(conn)[instancia.id]["held_set"] == retenidas.value.held_set
    assert _confirmar(conn, instancia, retenidas.value) == (0, 0)
    assert _filas(conn, instancia) == {}


def test_un_fichero_que_vuelve_queda_disponible(conn, instancia, carpeta_dir, lecturas, busquedas):
    _escanear(conn, instancia)
    guardados = {rel: (carpeta_dir / rel).read_bytes() for rel in (PELI, *CAPITULOS)}
    for rel in guardados:
        (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld):
        _escanear(conn, instancia)
    for rel, contenido in guardados.items():
        (carpeta_dir / rel).write_bytes(contenido)
    assert _escanear(conn, instancia) == (3, 0)
    assert {f["local_status"] for f in _filas(conn, instancia).values()} == {"Disponible"}


def test_una_carpeta_vacia_cuyo_disco_no_esta_montado_no_borra_nada(
        conn, instancia, carpeta_dir, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    peli = _filas(conn, instancia)[f"peli:{PELI}"]
    carpeta.identificar(conn, peli["id"], "872585", "movie")
    antes = set(_filas(conn, instancia))
    _en_otro_disco(conn, instancia)
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()   # what an unmounted disk leaves: its empty mount point
    with pytest.raises(library.RemovalsHeld, match="no se ha borrado nada") as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 3
    assert set(_filas(conn, instancia)) == antes
    assert _filas(conn, instancia)[f"peli:{PELI}"]["tmdb_id"] == "872585"


def test_una_carpeta_vacia_con_filas_sin_dispositivo_tampoco_borra_nada(
        conn, instancia, carpeta_dir, lecturas, busquedas):
    _escanear(conn, instancia)
    conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id') WHERE instance_id = ?",
                 (instancia.id,))
    conn.commit()
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 3
    assert f"peli:{PELI}" in _filas(conn, instancia)


@pytest.mark.parametrize("sin_punto_de_montaje", [False, True])
def test_un_disco_montado_dentro_que_no_esta_no_se_poda(
        conn, instancia, carpeta_dir, lecturas, busquedas, fichas, sin_punto_de_montaje):
    import shutil

    from emuwarr.services.season_pack import build_season_pack_plan
    _escanear(conn, instancia)
    serie = _filas(conn, instancia)["serie:shogun:2024:1080p"]
    carpeta.identificar(conn, serie["id"], "126308")
    _en_otro_disco(conn, instancia, PACK)
    # The disk mounted at the pack's folder is gone: its mount point is empty, or not there at all.
    shutil.rmtree(carpeta_dir / PACK)
    if not sin_punto_de_montaje:
        (carpeta_dir / PACK).mkdir()
    (carpeta_dir / "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv").write_bytes(b"x")
    with pytest.raises(library.RemovalsHeld, match="no se ha borrado ninguno") as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 2 and retenidas.value.imported == 2
    filas = _filas(conn, instancia)
    assert {f"episode:{c}" for c in CAPITULOS} <= filas.keys()
    assert filas["serie:shogun:2024:1080p"]["tmdb_id"] == "126308"
    assert "peli:Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv" in filas
    # Kept, but not as available: neither an upload nor a season pack takes a file that isn't there.
    assert {filas[f"episode:{c}"]["local_status"] for c in CAPITULOS} == {"Faltante"}
    temporada = filas["season:shogun:2024:1080p:1"]
    assert temporada["local_status"] == "Faltante"
    assert filas["serie:shogun:2024:1080p"]["local_status"] == "Faltante"
    plan = build_season_pack_plan(temporada["id"], conn=conn)
    assert plan["status"] == "blocked" and plan["episodes"] == []
    # What was on the folder's own disk is still removed when it goes.
    (carpeta_dir / PELI).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert f"peli:{PELI}" not in _filas(conn, instancia)
    assert f"episode:{CAPITULOS[0]}" in _filas(conn, instancia)
    # Confirmed in Instancias: the held episodes go, and their season and series with them.
    _confirmar(conn, instancia, retenidas.value)
    assert not {k for k in _filas(conn, instancia) if "shogun" in k}


def test_confirmar_menos_de_los_que_hay_retenidos_no_quita_ninguno(conn, instancia, carpeta_dir, lecturas, busquedas):
    _escanear(conn, instancia)
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld) as mostrado:
        _escanear(conn, instancia)
    for pocos, conjunto in ((2, mostrado.value.held_set), (3, None), (3, "otro")):
        with pytest.raises(library.RemovalsHeld, match="ya no son los que confirmaste quitar") as retenidas:
            library.sync_instance(conn, get_instance(conn, instancia.id), accepted_removals=pocos, accepted_set=conjunto)
        assert retenidas.value.held == 3
        assert len([k for k in _filas(conn, instancia) if not k.startswith(("serie:", "season:"))]) == 3


def _retenidos(conn, instancia):
    from emuwarr.database import get_json_state
    return (get_json_state(conn, carpeta.RETENIDOS.format(instancia.id)) or {}).get("ids")


def _sin_series(conn, instancia):
    return {k: f for k, f in _filas(conn, instancia).items() if not k.startswith(("serie:", "season:"))}


def test_lo_retenido_sigue_retenido_aunque_vuelva_un_video(conn, instancia, carpeta_dir, lecturas, busquedas):
    """A share or pool that is still out when one video is back: the rest stay held, even on the folder's own device."""
    from emuwarr.services.instances import remove_instance
    _escanear(conn, instancia)
    peli = (carpeta_dir / PELI).read_bytes()
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld):
        _escanear(conn, instancia)
    (carpeta_dir / PELI).write_bytes(peli)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 2 and retenidas.value.imported == 1
    assert {k: f["local_status"] for k, f in _sin_series(conn, instancia).items()} == {
        f"peli:{PELI}": "Disponible", **{f"episode:{c}": "Faltante" for c in CAPITULOS}}
    # What was held goes with the instance.
    remove_instance(conn, instancia.id)
    assert _retenidos(conn, instancia) is None


def test_perder_de_golpe_la_mayor_parte_de_la_carpeta_se_retiene(conn, instancia, carpeta_dir, lecturas, busquedas):
    """Like Radarr/Sonarr's held removals: a pool that lost one of its disks keeps the folder's device and the folders
    around the files, so losing most of the folder at once waits for the user's confirmation."""
    extras = [f"Lote/Pelicula.{n}.20{10 + n}.1080p.WEB-DL.H.264-GRUPO.mkv" for n in range(12)]
    for rel in extras:
        (carpeta_dir / rel).parent.mkdir(exist_ok=True)
        (carpeta_dir / rel).write_bytes(b"x" * 10)
    _escanear(conn, instancia)
    assert len(_sin_series(conn, instancia)) == 15
    for rel in extras[:10]:
        (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 10
    filas = _sin_series(conn, instancia)
    assert len(filas) == 15 and sum(f["local_status"] == "Faltante" for f in filas.values()) == 10
    _confirmar(conn, instancia, retenidas.value)
    assert len(_sin_series(conn, instancia)) == 5 and _retenidos(conn, instancia) is None


@pytest.mark.parametrize("otro_escaneo", [False, True])
def test_confirmar_quita_solo_lo_que_se_retuvo(conn, instancia, carpeta_dir, lecturas, busquedas, otro_escaneo):
    """The confirmation is for the videos Instancias showed, not for a count: others of the same number that stopped
    being seen since are held again."""
    uno, dos = "Uno/Arrival.2016.1080p.WEB-DL.H.264-GRUPO.mkv", "Dos/Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv"
    for rel in (uno, dos):
        (carpeta_dir / rel).parent.mkdir()
        (carpeta_dir / rel).write_bytes(b"x")
    _escanear(conn, instancia)
    _en_otro_disco(conn, instancia, "Uno/")
    (carpeta_dir / uno).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 1
    assert _retenidos(conn, instancia) == [_filas(conn, instancia)[f"peli:{uno}"]["id"]]
    mostrado = retenidas.value
    # Arrival is back and Dune is the one not seen now when the user confirms removing «1 video».
    (carpeta_dir / uno).write_bytes(b"x")
    _en_otro_disco(conn, instancia, "Dos/")
    (carpeta_dir / dos).unlink()
    if otro_escaneo:
        # A scan between the dialog and its confirmation already held Dune instead.
        with pytest.raises(library.RemovalsHeld):
            _escanear(conn, instancia)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _confirmar(conn, instancia, mostrado)
    assert retenidas.value.held == 1 and retenidas.value.held_set != mostrado.held_set
    assert ("ya no son los que confirmaste quitar" in str(retenidas.value)) is otro_escaneo
    assert _estado(conn, instancia, f"peli:{dos}") == "Faltante"
    assert _estado(conn, instancia, f"peli:{uno}") == "Disponible"
    # Confirming what is shown now removes it.
    _confirmar(conn, instancia, retenidas.value)
    assert f"peli:{dos}" not in _filas(conn, instancia) and _retenidos(conn, instancia) is None


def _retener_arrival(conn, instancia, carpeta_dir):
    """Arrival is held (its disk is out) and shown in Instancias: (its path in the folder, the RemovalsHeld)."""
    rel = "Uno/Arrival.2016.1080p.WEB-DL.H.264-GRUPO.mkv"
    (carpeta_dir / rel).parent.mkdir()
    (carpeta_dir / rel).write_bytes(b"x")
    _escanear(conn, instancia)
    _en_otro_disco(conn, instancia, "Uno/")
    (carpeta_dir / rel).unlink()
    with pytest.raises(library.RemovalsHeld) as mostrado:
        _escanear(conn, instancia)
    assert mostrado.value.held == 1
    return rel, mostrado.value


def test_al_confirmar_se_retiene_lo_que_acaba_de_irse_de_un_disco_montado(
        conn, instancia, carpeta_dir, lecturas, busquedas):
    """An episode that went from a disk still mounted before the confirmation of Arrival was not in what the user was
    shown: that run holds it (an ordinary scan removes it), and says that the confirmed one was removed."""
    uno, mostrado = _retener_arrival(conn, instancia, carpeta_dir)
    (carpeta_dir / CAPITULOS[1]).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _confirmar(conn, instancia, mostrado)
    assert str(retenidas.value) == (
        "Se han quitado los vídeos que confirmaste (1). Hay otros 1 de la carpeta «Manual» que tampoco se ven, quizá "
        "porque su disco no está montado o ha cambiado: esos no se han borrado y no se suben mientras. Si ya no están, "
        "quítalos desde Instancias.")
    assert retenidas.value.held == 1
    assert f"peli:{uno}" not in _filas(conn, instancia)
    assert _estado(conn, instancia, f"episode:{CAPITULOS[1]}") == "Faltante"
    _confirmar(conn, instancia, retenidas.value)
    assert f"episode:{CAPITULOS[1]}" not in _filas(conn, instancia)


@pytest.mark.parametrize("escaneo_cortado", [False, True])
def test_una_confirmacion_antigua_no_vale_para_un_video_que_volvio_y_se_retuvo_otra_vez(
        conn, instancia, carpeta_dir, lecturas, busquedas, monkeypatch, escaneo_cortado):
    uno, mostrado = _retener_arrival(conn, instancia, carpeta_dir)
    with pytest.raises(library.RemovalsHeld) as igual:
        _escanear(conn, instancia)
    assert igual.value.held_set == mostrado.held_set   # the same hold, scanned again
    # Another file is there now, and its disk goes too: the row is the same one, held anew.
    (carpeta_dir / uno).write_bytes(b"another file")
    if escaneo_cortado:
        # The scan that found it failed before its end: it wrote the row, not what is held.
        with monkeypatch.context() as m:
            m.setattr(carpeta, "_seguir_reteniendo", lambda *a, **k: (_ for _ in ()).throw(OSError("cortado")))
            with pytest.raises(OSError):
                _escanear(conn, instancia)
    else:
        assert _escanear(conn, instancia) == (4, 0)
    _en_otro_disco(conn, instancia, "Uno/")
    (carpeta_dir / uno).unlink()
    if not escaneo_cortado:
        with pytest.raises(library.RemovalsHeld):
            _escanear(conn, instancia)
    with pytest.raises(library.RemovalsHeld, match="ya no son los que confirmaste quitar") as retenidas:
        _confirmar(conn, instancia, mostrado)
    assert retenidas.value.held == 1 and _estado(conn, instancia, f"peli:{uno}") == "Faltante"
    _confirmar(conn, instancia, retenidas.value)
    assert f"peli:{uno}" not in _filas(conn, instancia)


def test_la_poda_no_quita_lo_que_otra_sincronizacion_escribio_mientras_tanto(
        conn, instancia, isolated_db, carpeta_dir, lecturas, busquedas, monkeypatch):
    """The CLI's `sync` runs in another process, out of the server's lock: an episode it added while the server
    scanned (its season's mark still the old one) and a film it saw meanwhile are not the server scan's to remove."""
    _escanear(conn, instancia)
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()
    otra_peli = "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv"
    (carpeta_dir / otra_peli).write_bytes(b"x")
    real = carpeta._sin_montar

    def mientras(c, *args):
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        otra.execute(
            "INSERT INTO library_items (item_type, title, instance_id, external_id, parent_id, path, local_status, "
            "last_seen_at) SELECT 'episode', 'x', instance_id, 'episode:nuevo.mkv', id, '/nuevo.mkv', 'Disponible', "
            "'cli' FROM library_items WHERE item_type = 'season'")
        otra.execute("UPDATE library_items SET last_seen_at = 'cli' WHERE external_id = ?", (f"peli:{PELI}",))
        otra.commit()
        otra.close()
        return real(c, *args)

    monkeypatch.setattr(carpeta, "_sin_montar", mientras)
    assert _escanear(conn, instancia) == (1, 0)
    assert set(_filas(conn, instancia)) == {
        f"peli:{PELI}", f"peli:{otra_peli}", "episode:nuevo.mkv", "serie:shogun:2024:1080p", "season:shogun:2024:1080p:1"}


def _mientras_escanea(monkeypatch, hacer):
    """Runs `hacer` once while the scan is under way: it has listed the folder, and still has to write its rows."""
    real, hecho = carpeta._Busquedas, []

    def busquedas_del_escaneo(c):
        if not hecho:
            hecho.append(True)
            hacer()
        return real(c)

    monkeypatch.setattr(carpeta, "_Busquedas", busquedas_del_escaneo)


@pytest.mark.parametrize("vacia", [True, False])
def test_mover_la_carpeta_mientras_se_confirma_no_quita_nada(
        conn, instancia, isolated_db, carpeta_dir, lecturas, busquedas, tmp_path, monkeypatch, vacia):
    """The confirmation was for what the old path didn't show; the new one may hold those very files."""
    _escanear(conn, instancia)
    for rel in (PELI, *CAPITULOS) if vacia else CAPITULOS:
        (carpeta_dir / rel).unlink()
    if not vacia:
        _en_otro_disco(conn, instancia, PACK)
    with pytest.raises(library.RemovalsHeld) as mostrado:
        _escanear(conn, instancia)
    antes = _filas(conn, instancia)

    def mover():
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        _mover(otra, instancia, tmp_path)
        otra.close()

    _mientras_escanea(monkeypatch, mover)
    with pytest.raises(IntegrationError, match="ha cambiado de ruta mientras se sincronizaba"):
        _confirmar(conn, instancia, mostrado.value)
    assert not conn.in_transaction
    assert set(_filas(conn, instancia)) == set(antes)


def test_un_video_que_otra_sincronizacion_ve_volver_no_se_retiene(
        conn, instancia, isolated_db, carpeta_dir, lecturas, busquedas, monkeypatch):
    """The server listed the folder empty; the storage came back and the CLI's `sync` found a video meanwhile."""
    _escanear(conn, instancia)
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()

    def lo_ve_el_cli():
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        otra.execute("UPDATE library_items SET last_seen_at = 'cli' WHERE external_id = ?", (f"peli:{PELI}",))
        otra.commit()
        otra.close()

    _mientras_escanea(monkeypatch, lo_ve_el_cli)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 2
    assert {k: f["local_status"] for k, f in _sin_series(conn, instancia).items()} == {
        f"peli:{PELI}": "Disponible", **{f"episode:{c}": "Faltante" for c in CAPITULOS}}


@pytest.mark.parametrize("estado", ["Disponible", "Faltante"])
def test_al_confirmar_solo_cuenta_como_quitado_lo_que_se_quita(
        conn, instancia, isolated_db, carpeta_dir, lecturas, busquedas, monkeypatch, estado):
    """One of the confirmed videos was written by another sync while this one scanned (found, or held again): it stays,
    and the notice doesn't count it as removed."""
    _escanear(conn, instancia)
    for rel in (PELI, *CAPITULOS):
        (carpeta_dir / rel).unlink()
    otra_peli = "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv"
    with pytest.raises(library.RemovalsHeld) as mostrado:
        _escanear(conn, instancia)
    (carpeta_dir / otra_peli).write_bytes(b"x")

    def otra_sincronizacion():
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        otra.execute("UPDATE library_items SET last_seen_at = 'cli', local_status = ? WHERE external_id = ?",
                     (estado, f"peli:{PELI}"))
        otra.commit()
        otra.close()

    _mientras_escanea(monkeypatch, otra_sincronizacion)
    if estado == "Faltante":
        with pytest.raises(library.RemovalsHeld, match=r"los vídeos que confirmaste \(2\)") as quedan:
            _confirmar(conn, instancia, mostrado.value)
        assert quedan.value.held == 1
    else:
        assert _confirmar(conn, instancia, mostrado.value) == (1, 0)
    assert _estado(conn, instancia, f"peli:{PELI}") == estado
    assert not [k for k in _filas(conn, instancia) if k.startswith(("episode:", "serie:"))]


def test_una_pelicula_movida_y_renombrada_no_deja_retenida_la_fila_de_antes(
        conn, instancia, carpeta_dir, lecturas, busquedas, tmp_path):
    """The new folder was scanned empty first, so the old rows are held; then the film turns up there renamed: its new
    row takes over what the user confirmed and the old one goes, with nothing to confirm. The episodes stay held."""
    _escanear(conn, instancia)
    conn.execute(
        "UPDATE library_items SET tmdb_id = '872585', title = 'Confirmada', raw_json = json_set(raw_json, "
        "'$.identificacion', 'usuario') WHERE instance_id = ? AND external_id = ?", (instancia.id, f"peli:{PELI}"))
    conn.commit()
    otra = tmp_path / "otra"
    otra.mkdir()
    _mover(conn, instancia, otra)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 3
    nueva = "Oppenheimer.2023.REPACK.1080p.WEB-DL-GRUPO.mkv"
    os.rename(carpeta_dir / PELI, otra / nueva)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 2
    filas = _sin_series(conn, instancia)
    assert f"peli:{PELI}" not in filas and filas[f"peli:{nueva}"]["title"] == "Confirmada"
    assert {f["local_status"] for k, f in filas.items() if k.startswith("episode:")} == {"Faltante"}


def test_un_video_sin_dispositivo_guardado_se_retiene_aunque_haya_otros(
        conn, instancia, carpeta_dir, lecturas, busquedas):
    """A row from before the device was kept says nothing about its disk being here: held, as in an empty folder."""
    _escanear(conn, instancia)
    conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id') WHERE instance_id = ?",
                 (instancia.id,))
    conn.commit()
    (carpeta_dir / PELI).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 1
    assert _estado(conn, instancia, f"peli:{PELI}") == "Faltante"


@pytest.mark.parametrize("dispositivo", ["sin guardar", "otro"])
def test_un_disco_cuyo_stream_principal_cambia_no_se_retiene(
        conn, instancia, carpeta_dir, lecturas, busquedas, dispositivo):
    """A full disc is named by its folder: when another stream becomes the largest, the scan finds the same film again,
    so a row from before the device was kept, or whose disk is now another device, is not held as missing just because
    its old stream path is gone."""
    stream = carpeta_dir / "Dune.2021.1080p.BluRay-GRUPO" / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    (stream / "00000.m2ts").write_bytes(b"x" * 20)
    _escanear(conn, instancia)
    clave = "peli:Dune.2021.1080p.BluRay-GRUPO"
    assert _filas(conn, instancia)[clave]["path"] == str(stream / "00000.m2ts")
    if dispositivo == "otro":
        _en_otro_disco(conn, instancia)
    else:
        conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id') WHERE instance_id = ?",
                     (instancia.id,))
        conn.commit()
    (stream / "00000.m2ts").unlink()
    (stream / "00001.m2ts").write_bytes(b"x" * 30)
    assert _escanear(conn, instancia) == (4, 0)
    fila = _filas(conn, instancia)[clave]
    assert fila["path"] == str(stream / "00001.m2ts") and fila["local_status"] == "Disponible"
    assert fila["missing_since"] is None and _retenidos(conn, instancia) is None


def test_un_fichero_o_capitulo_con_otra_ruta_guardada_que_el_escaneo_encuentra_no_se_retiene(
        conn, instancia, carpeta_dir, lecturas, busquedas):
    """Any row held before the scan for its stored path (a film or an episode) that the scan writes again is not held."""
    _escanear(conn, instancia)
    conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id'), path = ? || path "
                 "WHERE instance_id = ? AND item_type IN ('movie', 'episode')", (str(carpeta_dir / "antes") + "/",
                                                                                  instancia.id))
    conn.commit()
    assert _escanear(conn, instancia) == (3, 0)
    assert {f["local_status"] for f in _filas(conn, instancia).values()} == {"Disponible"}
    assert _retenidos(conn, instancia) is None


def _mover(conn, instancia, ruta):
    from emuwarr.services.instances import update_instance
    update_instance(conn, instancia.id, url=str(ruta))


def test_al_cambiar_de_carpeta_lo_retenido_de_la_anterior_se_va_como_el_resto(
        conn, instancia, carpeta_dir, lecturas, busquedas, tmp_path):
    """With the instance on another folder, what it had in the old one goes: the videos already held too, which were
    held again on every scan. Back on the first folder before any scan, they are still held."""
    _escanear(conn, instancia)
    _en_otro_disco(conn, instancia, PACK)
    import shutil
    shutil.rmtree(carpeta_dir / PACK)
    with pytest.raises(library.RemovalsHeld):
        _escanear(conn, instancia)
    otra = tmp_path / "otra"
    otra.mkdir()
    (otra / "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv").write_bytes(b"x")
    _mover(conn, instancia, otra)
    _mover(conn, instancia, carpeta_dir)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 2
    _mover(conn, instancia, otra)
    assert _escanear(conn, instancia) == (1, 0)
    assert set(_filas(conn, instancia)) == {"peli:Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv"}
    assert _retenidos(conn, instancia) is None


def test_lo_retenido_al_encontrar_vacia_la_carpeta_nueva_sigue_retenido_cuando_vuelve_un_video(
        conn, instancia, carpeta_dir, lecturas, busquedas, tmp_path):
    """The new folder's disk was not there and its scan held everything, still with the paths of the old folder: one
    video coming back doesn't remove the others without the confirmation they were promised."""
    _escanear(conn, instancia)
    otra = tmp_path / "otra"
    otra.mkdir()
    _mover(conn, instancia, otra)
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 3
    (otra / PELI).parent.mkdir(parents=True, exist_ok=True)
    (otra / PELI).write_bytes(b"x" * 10)
    for _ in range(2):
        with pytest.raises(library.RemovalsHeld) as retenidas:
            _escanear(conn, instancia)
        assert retenidas.value.held == 2 and retenidas.value.imported == 1
    assert {k: f["local_status"] for k, f in _sin_series(conn, instancia).items()} == {
        f"peli:{PELI}": "Disponible", **{f"episode:{c}": "Faltante" for c in CAPITULOS}}
    _confirmar(conn, instancia, retenidas.value)
    assert set(_filas(conn, instancia)) == {f"peli:{PELI}"}


def test_con_la_carpeta_un_nivel_mas_arriba_no_se_retiene_lo_que_se_encuentra(
        conn, instancia, carpeta_dir, lecturas, busquedas, tmp_path):
    """One folder up, every video has another name (its path in the folder) and another row: the old ones, held or many
    at once, are not missing videos."""
    for n in range(12):
        (carpeta_dir / f"Pelicula.{n}.20{10 + n}.1080p.WEB-DL.H.264-GRUPO.mkv").write_bytes(b"x" * 10)
    _escanear(conn, instancia)
    conn.execute("UPDATE library_items SET local_status = 'Faltante', tmdb_id = 872585, title = 'Confirmada' "
                 "WHERE instance_id = ? AND external_id = ?", (instancia.id, f"peli:{PELI}"))
    conn.commit()
    _mover(conn, instancia, tmp_path)
    assert _escanear(conn, instancia) == (15, 0)
    filas = _sin_series(conn, instancia)
    # The film's new row keeps what the user confirmed on TMDb.
    assert [(f["title"], f["path"]) for f in filas.values() if f["tmdb_id"] == "872585"] == [
        ("Confirmada", str(carpeta_dir / PELI))]
    assert len(filas) == 15 and {f["local_status"] for f in filas.values()} == {"Disponible"}


def test_la_temporada_de_lo_retenido_no_cuenta_el_capitulo_que_se_quita(
        conn, instancia, carpeta_dir, lecturas, busquedas, monkeypatch):
    """One episode held (its disk is gone) and another removed (its disk is there) in the same scan: what stays of the
    season is Faltante, not the «Parcial» it was with the removed one."""
    aparte = "Aparte/Shogun.2024.S01E03.1080p.WEB-DL.H.264-GRUPO.mkv"
    (carpeta_dir / aparte).parent.mkdir()
    (carpeta_dir / aparte).write_bytes(b"x")
    _escanear(conn, instancia)
    _en_otro_disco(conn, instancia, PACK)
    import shutil
    shutil.rmtree(carpeta_dir / PACK)
    (carpeta_dir / aparte).unlink()
    with pytest.raises(library.RemovalsHeld) as retenidas:
        _escanear(conn, instancia)
    assert retenidas.value.held == 2
    filas = _filas(conn, instancia)
    assert f"episode:{aparte}" not in filas
    assert filas["season:shogun:2024:1080p:1"]["local_status"] == "Faltante"
    assert filas["serie:shogun:2024:1080p"]["local_status"] == "Faltante"


def test_la_api_quita_solo_el_conjunto_retenido_que_se_mostro(
        conn, instancia, carpeta_dir, lecturas, busquedas, client, auth_headers):
    """The confirmed set crosses the background sync: request, worker and the note the list gives back."""
    ruta = f"/api/instances/{instancia.id}/sync"

    def escanear(**peticion):
        run = lanzar(client, auth_headers, ruta, **peticion)
        assert run["error"] is None
        return run["result"]

    def mostrado():
        lista = client.get("/api/instances", headers=auth_headers).json()
        nota = next(i for i in lista if i["id"] == instancia.id)["last_sync"]
        return {"accepted_removals": nota["held"], "accepted_set": nota["held_set"]}

    assert escanear()["imported"] == 3
    assert mostrado() == {"accepted_removals": 0, "accepted_set": None}
    conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id') WHERE instance_id = ?",
                 (instancia.id,))
    conn.commit()
    capitulo = carpeta_dir / CAPITULOS[0]
    capitulo.unlink()
    escanear()
    abierto = mostrado()
    # While the dialog is open a scan finds the episode again and holds the film instead: as many videos, others.
    capitulo.write_bytes(b"x" * 10)
    conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id') WHERE instance_id = ?",
                 (instancia.id,))
    conn.commit()
    (carpeta_dir / PELI).unlink()
    escanear()
    ahora = mostrado()
    assert ahora["accepted_removals"] == abierto["accepted_removals"] == 1
    for params in (abierto, {"accepted_removals": 1}):
        negado = escanear(params=params)
        assert negado["errors"] == [
            "Los vídeos retenidos ya no son los que confirmaste quitar: no se ha quitado ninguno de ellos; vuelve a "
            "confirmarlo en Instancias. 1 vídeo(s) de la carpeta «Manual» no se ven, quizá porque su disco no está montado o ha "
            "cambiado: no se ha borrado ninguno y no se suben mientras. Si ya no están, quítalos desde Instancias."]
        assert set(_sin_series(conn, instancia)) == {f"peli:{PELI}", *(f"episode:{c}" for c in CAPITULOS)}
    assert not escanear(params=ahora)["errors"]
    assert mostrado() == {"accepted_removals": 0, "accepted_set": None}
    assert set(_sin_series(conn, instancia)) == {f"episode:{c}" for c in CAPITULOS}


def test_lo_retenido_al_sincronizar_todo_se_puede_quitar_despues(
        conn, instancia, carpeta_dir, lecturas, busquedas, client, auth_headers):
    """«Sincronizar todo» notes which videos it held, so the button of that instance can confirm them."""
    _escanear(conn, instancia)
    conn.execute("UPDATE library_items SET raw_json = json_remove(raw_json, '$.file_id') WHERE instance_id = ?",
                 (instancia.id,))
    conn.commit()
    (carpeta_dir / PELI).unlink()
    library.sync_all(conn)
    lista = client.get("/api/instances", headers=auth_headers).json()
    nota = next(i for i in lista if i["id"] == instancia.id)["last_sync"]
    assert nota["held"] == 1 and nota["held_set"]
    run = lanzar(client, auth_headers, f"/api/instances/{instancia.id}/sync",
                 params={"accepted_removals": nota["held"], "accepted_set": nota["held_set"]})
    assert run["error"] is None and not run["result"]["errors"]
    assert f"peli:{PELI}" not in _filas(conn, instancia)


def test_sin_clave_de_tmdb_escanea_sin_buscar(conn, instancia, lecturas, busquedas):
    set_setting_canonical(conn, "tmdb.api_key", "")
    conn.commit()
    _escanear(conn, instancia)
    assert busquedas == []
    assert carpeta.contar_por_identificar(conn, instancia.id) == 2


def test_las_sugeridas_se_confirman_de_una_vez(conn, instancia, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    assert carpeta.identificar_sugeridas(conn, instancia.id) == 2
    assert carpeta.contar_por_identificar(conn, instancia.id) == 0


def test_la_misma_serie_en_otra_resolucion_se_identifica_a_la_vez(
        conn, instancia, carpeta_dir, lecturas, busquedas, fichas):
    otro = carpeta_dir / "Shogun.2024.S01E01.2160p.DSNP.WEB-DL.DDP5.1.H.265-GRUPO.mkv"
    otro.write_bytes(b"x")
    _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert {"serie:shogun:2024:1080p", "serie:shogun:2024:2160p"} <= filas.keys()   # un pack nunca mezcla resoluciones
    carpeta.identificar(conn, filas["serie:shogun:2024:1080p"]["id"], "126308")
    assert _filas(conn, instancia)["serie:shogun:2024:2160p"]["tmdb_id"] == "126308"


def test_dos_series_con_el_mismo_titulo_y_otro_anio_no_se_juntan(
        conn, instancia, carpeta_dir, lecturas, busquedas, fichas):
    (carpeta_dir / "Shogun.1980.S01E01.1080p.WEB-DL.H.264-GRUPO.mkv").write_bytes(b"x")
    _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert {"serie:shogun:2024:1080p", "serie:shogun:1980:1080p"} <= filas.keys()
    carpeta.identificar(conn, filas["serie:shogun:2024:1080p"]["id"], "126308")
    assert _filas(conn, instancia)["serie:shogun:1980:1080p"]["tmdb_id"] is None


def test_una_subcarpeta_que_no_se_puede_leer_para_el_escaneo_sin_borrar_nada(
        conn, instancia, monkeypatch, lecturas, busquedas):
    _escanear(conn, instancia)
    antes = set(_filas(conn, instancia))
    paseo = carpeta.os.walk

    def a_medias(raiz, onerror=None):
        yield from paseo(raiz)
        onerror(PermissionError(13, "Permission denied", str(raiz) + "/privada"))
    monkeypatch.setattr(carpeta.os, "walk", a_medias)
    with pytest.raises(IntegrationError, match="No se puede leer .*/privada"):
        _escanear(conn, instancia)
    assert set(_filas(conn, instancia)) == antes


def test_no_se_confirma_con_una_sincronizacion_en_marcha(conn, instancia, monkeypatch, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    peli = _filas(conn, instancia)[f"peli:{PELI}"]
    monkeypatch.setattr(library.sync, "_LIB_SYNC_PROGRESS", {**library.sync._LIB_SYNC_PROGRESS, "active": True})
    with pytest.raises(library.SyncAlreadyRunning):
        carpeta.identificar(conn, peli["id"], "872585")
    assert _filas(conn, instancia)[f"peli:{PELI}"]["tmdb_id"] is None


def test_un_fichero_con_varios_capitulos_no_se_sube_todavia(
        conn, instancia, carpeta_dir, lecturas, busquedas, fichas):
    from emuwarr.services.season_pack import _get_season_episodes
    from emuwarr.services.upload_preflight import validate_upload_preconditions
    doble = f"{PACK}/Shogun.2024.S01E03-E04.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv"
    (carpeta_dir / doble).write_bytes(b"x")
    _escanear(conn, instancia)
    serie = _filas(conn, instancia)["serie:shogun:2024:1080p"]
    carpeta.identificar(conn, serie["id"], "126308")
    filas = _filas(conn, instancia)
    errores = validate_upload_preconditions(filas[f"episode:{doble}"], conn=conn)["errors"]
    assert any("varios capítulos" in e for e in errores)
    temporada = filas["season:shogun:2024:1080p:1"]
    errores = carpeta.errores_de_temporada(temporada, filas["serie:shogun:2024:1080p"],
                                           _get_season_episodes(temporada["id"], conn))
    assert len(errores) == 1 and "S01E03-E04" in errores[0]


def test_las_sugeridas_recalculan_la_biblioteca_una_vez(conn, instancia, monkeypatch, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    veces = []
    monkeypatch.setattr(carpeta, "recompute_after_sync", lambda c: veces.append(1))
    assert carpeta.identificar_sugeridas(conn) == 2
    assert veces == [1]


def test_las_sugeridas_no_repiten_la_copia_en_otra_resolucion(
        conn, instancia, carpeta_dir, monkeypatch, lecturas, busquedas, fichas):
    (carpeta_dir / PELI.replace("1080p", "2160p")).write_bytes(b"x")
    _escanear(conn, instancia)
    pedidas, detalles = [], tmdb.get_details
    monkeypatch.setattr(tmdb, "get_details", lambda kind, tmdb_id, **kw: pedidas.append(tmdb_id) or detalles(kind, tmdb_id, **kw))
    assert carpeta.identificar_sugeridas(conn, instancia.id) == 2
    assert sorted(pedidas) == ["126308", "872585"]
    assert carpeta.contar_por_identificar(conn, instancia.id) == 0


def test_las_sugeridas_paran_si_empieza_una_sincronizacion(conn, instancia, monkeypatch, lecturas, busquedas, fichas):
    _escanear(conn, instancia)
    real, hechas, recalculos = carpeta.identificar, [], []

    def a_la_segunda(*args, **kw):
        if hechas:
            raise library.SyncAlreadyRunning()
        hechas.append(1)
        return real(*args, **kw)
    monkeypatch.setattr(carpeta, "identificar", a_la_segunda)
    monkeypatch.setattr(carpeta, "recompute_after_sync", lambda c: recalculos.append(1))
    assert carpeta.identificar_sugeridas(conn) == 1
    assert recalculos == []   # ya recalcula la sincronización en marcha al acabar
    with pytest.raises(library.SyncAlreadyRunning):   # sin confirmar ninguna, el 429 de siempre
        carpeta.identificar_sugeridas(conn)


def test_candidatos_sin_texto_usan_lo_que_leyo_guessit(conn, instancia, lecturas, busquedas):
    _escanear(conn, instancia)
    serie = _filas(conn, instancia)["serie:shogun:2024:1080p"]
    respuesta = carpeta.candidatos(conn, serie["id"])
    assert (respuesta["tipo"], respuesta["consulta"], respuesta["anio"]) == ("tv", "Shogun", 2024)
    assert respuesta["candidatos"][0] == {"tmdb_id": "126308", "titulo": "Shōgun", "titulo_original": "Shōgun",
                                          "anio": 2024, "poster_url": None, "resumen": ""}
    assert carpeta.candidatos(conn, serie["id"], consulta="Shogun 1980")["anio"] is None
    with pytest.raises(LookupError):
        carpeta.candidatos(conn, 999999)


def test_las_comprobaciones_de_radarr_y_sonarr_no_ven_la_carpeta(conn, instancia):
    conn.execute("INSERT INTO instances (type, name, url, api_key) VALUES ('radarr', 'Radarr', 'http://r', 'k')")
    conn.commit()
    assert {i.type for i in list_instances(conn, enabled_only=True)} == {"radarr", "carpeta"}
    assert {i.type for i in list_instances(conn, enabled_only=True, solo_arr=True)} == {"radarr"}


def test_revoking_the_folder_stops_the_scan_without_pruning(conn, instancia, lecturas, busquedas):
    _escanear(conn, instancia)
    before = set(_filas(conn, instancia))
    assert before
    set_setting_canonical(conn, "library.additional_roots", "[]")
    conn.commit()
    with pytest.raises(ValueError) as error:
        _escanear(conn, instancia)
    assert str(error.value) == "Autoriza esta carpeta en Configuración → Acceso a la biblioteca."
    assert set(_filas(conn, instancia)) == before


def test_manual_folder_checks_follow_library_permission_changes(conn, carpeta_dir):
    set_setting_canonical(conn, "library.additional_roots", "[]")
    assert not carpeta.probar_carpeta(str(carpeta_dir), conn)["ok"]
    set_setting_canonical(conn, "uploadrr.allowed_roots", json.dumps([str(carpeta_dir)]))
    assert carpeta.probar_carpeta(str(carpeta_dir), conn)["ok"]
    set_setting_canonical(conn, "uploadrr.allowed_roots", "[]")
    set_setting_canonical(conn, "library.additional_roots", json.dumps([str(carpeta_dir)]))
    assert carpeta.probar_carpeta(str(carpeta_dir), conn)["warning"] == (
        "La carpeta está fuera de las rutas permitidas para subir (Ajustes)")
    set_setting_canonical(conn, "library.additional_roots", "[]")
    assert not carpeta.probar_carpeta(str(carpeta_dir), conn)["ok"]


def test_probar_carpeta(conn, carpeta_dir, tmp_path):
    assert carpeta.probar_carpeta(str(tmp_path / "no-existe"))["ok"] is False
    assert carpeta.probar_carpeta("relativa/x") == {
        "ok": False, "error": "La ruta de la carpeta debe ser absoluta (empieza por /)"}
    resultado = carpeta.probar_carpeta(str(carpeta_dir), conn)
    assert resultado["ok"] is True
    assert resultado["message"] == "3 vídeos en la carpeta"
    assert "está fuera de las rutas permitidas" in resultado["warning"]   # tmp_path no cuelga de /data


def test_probar_carpeta_con_una_subcarpeta_que_no_se_puede_leer(conn, carpeta_dir, monkeypatch):
    def a_medias(raiz, onerror=None):
        onerror(PermissionError(13, "Permission denied", str(raiz) + "/privada"))
        yield from ()
    monkeypatch.setattr(carpeta.os, "walk", a_medias)
    resultado = carpeta.probar_carpeta(str(carpeta_dir), conn)
    assert resultado["ok"] is False and "/privada" in resultado["error"]


def test_el_escaneo_no_ve_enlaces_rotos_ficheros_de_mac_ni_la_carpeta_de_subidas(
        conn, instancia, carpeta_dir, monkeypatch, lecturas, busquedas):
    from emuwarr.services import upload_folder
    (carpeta_dir / f"._{PELI}").write_bytes(b"x")
    (carpeta_dir / "Roto.2020.1080p.WEB-DL.H.264-GRUPO.mkv").symlink_to(carpeta_dir / "no-existe.mkv")
    subidas = carpeta_dir / "subidas"
    subidas.mkdir()
    (subidas / "Oppenheimer.2023.1080p.WEB-DL.H.264-GRUPO.mkv").write_bytes(b"x")
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(subidas))
    _escanear(conn, instancia)
    assert set(_filas(conn, instancia)) == {f"peli:{PELI}", "serie:shogun:2024:1080p", "season:shogun:2024:1080p:1",
                                            *(f"episode:{c}" for c in CAPITULOS)}
    assert carpeta.probar_carpeta(str(carpeta_dir))["message"] == "3 vídeos en la carpeta"


def test_la_carpeta_de_subidas_no_vale_como_carpeta_manual_pero_una_de_dentro_si(conn, tmp_path, monkeypatch):
    """Sus enlaces saldrían como elementos y renombrar uno se lo quitaba al torrent que lo siembra."""
    from emuwarr.services import upload_folder
    subidas = tmp_path / "uploads"
    (subidas / "Up").mkdir(parents=True)
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(subidas))
    for ruta in (str(subidas), str(subidas) + "/", str(subidas / "Up" / "..")):
        resultado = carpeta.probar_carpeta(ruta, conn)
        assert resultado["ok"] is False and "carpeta de subidas" in resultado["error"]
        with pytest.raises(ValueError):
            carpeta.ruta_de_carpeta(ruta)
    assert carpeta.probar_carpeta(str(subidas / "Up"), conn)["ok"] is True


def test_capitulos_sin_resolucion_en_el_nombre_se_separan_por_la_del_fichero(
        conn, instancia, carpeta_dir, monkeypatch, lecturas, busquedas):
    medidas = []
    monkeypatch.setattr(media_info_service, "read_resolution",
                        lambda ruta: medidas.append(ruta) or ("2160p" if "E02" in ruta else "1080p"))
    for n in (1, 2):
        (carpeta_dir / f"Pluribus.2025.S01E0{n}.WEB-DL.DDP5.1.H.264-GRUPO.mkv").write_bytes(b"x")
    _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert {"serie:pluribus:2025:1080p", "serie:pluribus:2025:2160p"} <= filas.keys()
    assert filas["episode:Pluribus.2025.S01E02.WEB-DL.DDP5.1.H.264-GRUPO.mkv"]["resolution"] == "2160p"
    _escanear(conn, instancia)
    assert len(medidas) == 2   # el segundo escaneo usa la guardada


def test_otra_carpeta_con_el_mismo_nombre_no_hereda_la_ficha(
        conn, instancia, carpeta_dir, tmp_path, lecturas, busquedas, fichas):
    import shutil
    from emuwarr.services.instances import update_instance
    _escanear(conn, instancia)
    carpeta.identificar(conn, _filas(conn, instancia)[f"peli:{PELI}"]["id"], "872585")
    movida = tmp_path / "movida"
    shutil.copytree(carpeta_dir, movida)
    update_instance(conn, instancia.id, url=str(movida))
    _escanear(conn, instancia)
    assert _filas(conn, instancia)[f"peli:{PELI}"]["tmdb_id"] == "872585"   # el mismo disco montado en otro sitio
    otra = tmp_path / "otra"
    otra.mkdir()
    (otra / PELI).write_bytes(b"y" * 20)
    update_instance(conn, instancia.id, url=str(otra))
    _escanear(conn, instancia)
    assert _filas(conn, instancia)[f"peli:{PELI}"]["tmdb_id"] is None


@pytest.mark.parametrize("otro_fichero", [False, True])
def test_mover_la_carpeta_y_renombrar_la_pelicula_conserva_la_ficha_del_mismo_fichero(
        conn, instancia, carpeta_dir, tmp_path, lecturas, busquedas, fichas, otro_fichero):
    _escanear(conn, instancia)
    carpeta.identificar(conn, _filas(conn, instancia)[f"peli:{PELI}"]["id"], "872585")
    movida, nuevo = tmp_path / "movida", "Oppen.2023.1080p.WEB-DL.H.264-GRUPO.mkv"
    os.rename(carpeta_dir, movida)
    os.rename(movida / PELI, movida / nuevo)
    if otro_fichero:   # as big as the one identified
        (movida / nuevo).unlink()
        (movida / nuevo).write_bytes(b"y" * 10)
    _mover(conn, instancia, movida)
    _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert f"peli:{PELI}" not in filas
    assert filas[f"peli:{nuevo}"]["tmdb_id"] == (None if otro_fichero else "872585")


def test_titulos_en_otro_alfabeto_no_se_identifican_a_la_vez(conn, instancia, carpeta_dir, lecturas, busquedas, fichas):
    for titulo in ("山", "海"):
        (carpeta_dir / f"{titulo}.2020.1080p.WEB-DL.H.264-GRUPO.mkv").write_bytes(b"x")
    _escanear(conn, instancia)
    carpeta.identificar(conn, _filas(conn, instancia)["peli:山.2020.1080p.WEB-DL.H.264-GRUPO.mkv"]["id"], "872585")
    assert _filas(conn, instancia)["peli:海.2020.1080p.WEB-DL.H.264-GRUPO.mkv"]["tmdb_id"] is None


def test_el_pack_pide_cada_capitulo_no_cuantos_hay():
    temporada = {"instance_type": "carpeta", "season_number": 1}
    serie = {"tmdb_id": "1", "raw_json": json.dumps({"temporadas": {"1": {"capitulos": 2}}})}
    capitulos = [{"raw_json": json.dumps({"episodios": [e]}), "episode_number": e} for e in (1, 3)]
    assert carpeta.errores_de_temporada(temporada, serie, capitulos) == [
        "Temporada incompleta: hay 1 de 2 capítulos según TMDb (faltan 2)."]


def test_reconstruir_instancias_no_reutiliza_el_id_de_una_borrada(isolated_db):
    from emuwarr import database
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    for nombre in ("a", "b"):
        c.execute("INSERT INTO instances (type, name, url, api_key) VALUES ('radarr', ?, 'http://r', 'k')", (nombre,))
    c.execute("DELETE FROM instances WHERE name = 'b'")
    database._rebuild_instances_table(c, "'radarr','sonarr','carpeta'", unique_clause="UNIQUE(name)")
    nueva = c.execute("INSERT INTO instances (type, name, url, api_key) VALUES ('radarr', 'c', 'http://r', 'k')")
    assert nueva.lastrowid == 3
    c.close()


def test_sin_anio_el_mismo_titulo_no_se_identifica_a_la_vez(conn, instancia, carpeta_dir, lecturas, busquedas, fichas):
    for res in ("1080p", "2160p"):
        (carpeta_dir / f"Dune.{res}.WEB-DL.DDP5.1.H.264-GRUPO.mkv").write_bytes(b"x")
    _escanear(conn, instancia)
    carpeta.identificar(conn, _filas(conn, instancia)["peli:Dune.1080p.WEB-DL.DDP5.1.H.264-GRUPO.mkv"]["id"], "438631")
    assert _filas(conn, instancia)["peli:Dune.2160p.WEB-DL.DDP5.1.H.264-GRUPO.mkv"]["tmdb_id"] is None


def test_la_migracion_admite_carpeta(isolated_db):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    init_db(c)
    sql = c.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'instances'").fetchone()["sql"]
    assert "'carpeta'" in sql and "UNIQUE(name)" in sql
    c.close()


# --- API ---

@pytest.fixture
def clave_tmdb(isolated_db):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    set_setting_canonical(c, "library.additional_roots", json.dumps([str(isolated_db)]))
    set_setting_canonical(c, "tmdb.api_key", "clave-tmdb")
    c.commit()
    c.close()


def _crear(client, auth_headers, carpeta_dir, **extra):
    return client.post("/api/instances", headers=auth_headers,
                       json={"type": "carpeta", "name": "Manual", "url": str(carpeta_dir), "api_key": "", **extra})


def test_api_crea_y_escanea_la_carpeta(clave_tmdb, client, auth_headers, carpeta_dir, lecturas, busquedas,
                                       fichas):
    assert _crear(client, auth_headers, carpeta_dir).status_code == 201
    instancia = next(i for i in client.get("/api/instances", headers=auth_headers).json() if i["type"] == "carpeta")
    assert instancia["url"] == str(carpeta_dir) and instancia["api_key_masked"] == ""
    escaneo = lanzar(client, auth_headers, f"/api/instances/{instancia['id']}/sync")["result"]
    assert escaneo["message"] == "Carpeta 'Manual' escaneada: 3 vídeos, 2 por identificar en TMDb"

    lista = client.get("/api/library?por_identificar=true&limit=50", headers=auth_headers).json()
    assert {it["item_type"] for it in lista["items"]} == {"movie", "series"}
    peli = next(it for it in lista["items"] if it["item_type"] == "movie")
    assert peli["por_identificar"] is True and peli["sugerencia_tmdb"]["tmdb_id"] == "872585"

    candidatos = client.get(f"/api/library/{peli['id']}/tmdb-candidatos?q=Oppenheimer&anio=2023",
                            headers=auth_headers)
    assert candidatos.status_code == 200 and candidatos.json()["candidatos"][0]["tmdb_id"] == "872585"
    hecho = client.post(f"/api/library/{peli['id']}/identificar", headers=auth_headers,
                        json={"tmdb_id": 872585, "tipo": "movie"})
    assert hecho.status_code == 200 and hecho.json()["item_id"] == peli["id"]
    assert client.get(f"/api/library/{peli['id']}", headers=auth_headers).json()["por_identificar"] is False

    sugeridas = client.post("/api/library/identificar-sugeridas", headers=auth_headers, json={})
    assert sugeridas.json()["confirmadas"] == 1
    assert client.get("/api/library?por_identificar=true", headers=auth_headers).json()["items"] == []


def test_api_valida_la_ruta_y_la_url_segun_el_tipo(client, auth_headers, carpeta_dir):
    assert _crear(client, auth_headers, carpeta_dir, url="http://nas/manual").status_code == 422
    radarr_con_ruta = client.post("/api/instances", headers=auth_headers,
                                  json={"type": "radarr", "name": "R", "url": "/data", "api_key": "k"})
    assert radarr_con_ruta.status_code == 422
    sin_clave = client.post("/api/instances", headers=auth_headers,
                            json={"type": "radarr", "name": "R", "url": "http://r", "api_key": ""})
    assert sin_clave.status_code == 422


def test_api_identificar_errores(client, auth_headers, carpeta_dir, lecturas, busquedas, conn):
    assert client.post("/api/library/999/identificar", headers=auth_headers,
                       json={"tmdb_id": "1"}).status_code == 404
    _crear(client, auth_headers, carpeta_dir)
    instancia = next(i for i in client.get("/api/instances", headers=auth_headers).json() if i["type"] == "carpeta")
    lanzar(client, auth_headers, f"/api/instances/{instancia['id']}/sync")
    peli = next(it for it in client.get("/api/library?por_identificar=true", headers=auth_headers).json()["items"]
                if it["item_type"] == "movie")
    malo = client.post(f"/api/library/{peli['id']}/identificar", headers=auth_headers, json={"tmdb_id": "abc"})
    assert malo.status_code == 400 and malo.json()["detail"] == "El id de TMDb es un número"


def test_nombres_que_dan_ids_distintos_no_cuentan_como_identificados(tmp_path):
    """Two episodes of one series naming different TMDb ids: that id is left out (the title is searched by name and
    the user confirms it); a source they agree on stays."""
    ids = carpeta._ids(["Serie {tmdb-1} {imdb-tt1}/S01E01.mkv", "Serie {tmdb-2} {imdb-tt1}/S01E02.mkv"], [], "tv",
                       str(tmp_path))
    assert ids == {"imdb": "tt1"}
    assert carpeta._ids(["Serie {tmdb-1}/S01E01.mkv", "Serie {tmdb-1}/S01E02.mkv"], [], "tv",
                        str(tmp_path)) == {"tmdb": "1"}


def test_un_nombre_que_no_es_utf8_se_salta_y_el_resto_se_escanea(
        conn, instancia, carpeta_dir, lecturas, busquedas, caplog):
    raiz = os.fsencode(str(carpeta_dir))
    os.mkdir(raiz + b"/Pel\xedcula.2020.1080p.WEB-DL.H.264-GRUPO")
    (open(raiz + b"/Pel\xedcula.2020.1080p.WEB-DL.H.264-GRUPO/pelicula.mkv", "wb")).close()
    (open(raiz + b"/Otra.Pel\xedcula.2021.1080p.WEB-DL.H.264-GRUPO.mkv", "wb")).close()
    with caplog.at_level("WARNING"):
        _escanear(conn, instancia)
    assert f"peli:{PELI}" in _filas(conn, instancia)
    assert not any(k.startswith("peli:") and k != f"peli:{PELI}" for k in _filas(conn, instancia))
    avisos = [r.getMessage() for r in caplog.records if "UTF-8" in r.getMessage()]
    assert len(avisos) == 2 and all("\\xed" in a for a in avisos)


@pytest.mark.parametrize("es_la_raiz", [False, True])
def test_un_disco_cuyo_stream_no_es_utf8_se_salta(conn, instancia, carpeta_dir, lecturas, busquedas, caplog, es_la_raiz):
    disco = carpeta_dir / "Dune.2021.1080p.BluRay-GRUPO"
    (disco / "BDMV" / "STREAM").mkdir(parents=True)
    open(os.fsencode(str(disco / "BDMV" / "STREAM")) + b"/0000\xed.m2ts", "wb").close()
    if es_la_raiz:
        assert carpeta._videos(str(disco / "BDMV")) == []
        return
    with caplog.at_level("WARNING"):
        assert _escanear(conn, instancia) == (3, 0)
    assert set(_sin_series(conn, instancia)) == {f"peli:{PELI}", *(f"episode:{c}" for c in CAPITULOS)}
    assert len([r for r in caplog.records if "UTF-8" in r.getMessage()]) == 1


def _montado_en(monkeypatch, carpeta_dir, carpetas, desplazamiento=1):
    """As if a disk were mounted at each of `carpetas` (relative to the folder): what's under them is on another device."""
    real = carpeta._dispositivo
    raices = [str(carpeta_dir / c) for c in carpetas]

    def dispositivo(ruta):
        dev = real(ruta)
        return dev + desplazamiento if any(ruta == r or ruta.startswith(r + os.sep) for r in raices) else dev

    monkeypatch.setattr(carpeta, "_dispositivo", dispositivo)


def test_un_capitulo_borrado_de_un_disco_montado_dentro_si_se_poda(
        conn, instancia, carpeta_dir, lecturas, busquedas, monkeypatch):
    _escanear(conn, instancia)
    _en_otro_disco(conn, instancia, PACK)
    _montado_en(monkeypatch, carpeta_dir, [PACK])
    # That disk is there (the pack's folder is on it): the episode that went was removed.
    (carpeta_dir / CAPITULOS[1]).unlink()
    _escanear(conn, instancia)
    filas = _filas(conn, instancia)
    assert f"episode:{CAPITULOS[1]}" not in filas and f"episode:{CAPITULOS[0]}" in filas


@pytest.mark.parametrize("sigue_en_su_disco", [True, False])
def test_un_fichero_encontrado_solo_avala_su_disco_si_sigue_en_el(
        conn, instancia, carpeta_dir, lecturas, busquedas, monkeypatch, sigue_en_su_disco):
    """A file the scan found vouches for the disk it was stored on (so a file of that disk that went is removed) only
    when it is still on that device now; one whose device changed says nothing about it."""
    for rel in ("Uno/Arrival.2016.1080p.WEB-DL.H.264-GRUPO.mkv", "Dos/Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv"):
        (carpeta_dir / rel).parent.mkdir()
        (carpeta_dir / rel).write_bytes(b"x")
    _escanear(conn, instancia)
    _en_otro_disco(conn, instancia, "Uno/")
    _en_otro_disco(conn, instancia, "Dos/")
    if sigue_en_su_disco:
        _montado_en(monkeypatch, carpeta_dir, ["Uno"])
    import shutil
    shutil.rmtree(carpeta_dir / "Dos")
    if sigue_en_su_disco:
        _escanear(conn, instancia)
        assert "peli:Dos/Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv" not in _filas(conn, instancia)
    else:
        with pytest.raises(library.RemovalsHeld) as retenidas:
            _escanear(conn, instancia)
        assert retenidas.value.held == 1
        assert _estado(conn, instancia, "peli:Dos/Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv") == "Faltante"


def test_reescanear_con_videos_retenidos_cuenta_como_escaneada(monkeypatch):
    """After a prepared file, the folder is scanned again: videos it holds back don't make that rescan a failure."""
    from emuwarr.services.library import resync, sync

    def con_retenidos(conn, instance_id):
        raise library.RemovalsHeld("retenidos", 0, 1, 1)

    monkeypatch.setattr(sync, "sync_instance_con_candado", con_retenidos)
    logs = []
    assert resync._reescanear_carpeta(None, 1, lambda *a, **k: logs.append(a))["ok"] is True
