"""La conclusión de «En <tracker> ya hay» (emu_catalog.conclusion_duplicados): la única regla de duplicados y trumps.
El asistente, el lote y «Subir también a…» enseñan lo que dice; el navegador no la aplica."""
from __future__ import annotations

from emuwarez_uploadrr.services.emu_catalog import conclusion_duplicados, get_items_comparison
from emuwarez_uploadrr.services.trackers import obtener
from tests.test_catalogo_por_tracker import _pelicula, db_conn  # noqa: F401 (fixture)

_FIXTURES_COMPARTIDAS = (db_conn,)


def _con(*veredictos, aporta_audio=False):
    return [{"name": "T", "veredicto": v, "aporta_audio": aporta_audio} for v in veredictos]


def test_sin_torrents_no_hay_conclusion():
    assert conclusion_duplicados([]) is None


def test_una_copia_peor_dice_que_tracker_la_rechazaria():
    assert conclusion_duplicados(_con("peor"))["texto"].endswith(": eMuwarez probablemente la rechace.")
    assert conclusion_duplicados(_con("peor"), obtener("mnv"))["texto"].endswith(": Milnueve probablemente la rechace.")


def test_una_calidad_igual_a_alguna_es_un_duplicado_aunque_otras_sean_peores():
    assert conclusion_duplicados(_con("peor", "igual")) == {
        "nivel": "duplicado", "clase": "igual", "ya_lo_tiene": True,
        "texto": "Ya hay 1 torrent con tu misma calidad: la subida sería un duplicado."}
    assert conclusion_duplicados(_con("igual", "igual"))["texto"].startswith("Ya hay 2 torrents con tu misma calidad")


def test_mejor_que_todo_es_un_posible_trump_y_manda_revisar_las_reglas():
    assert conclusion_duplicados(_con("mejor", "mejor")) == {
        "nivel": "trump", "clase": "mejor", "ya_lo_tiene": False,
        "texto": "Tu copia mejora los 2 torrents que hay: puede ser un trump. Revisa las reglas de trumps antes de subir."}
    assert conclusion_duplicados(_con("mejor"))["texto"].startswith("Tu copia mejora el torrent que hay:")


def test_mejor_que_unos_y_peor_que_otros_no_es_un_trump_claro():
    assert conclusion_duplicados(_con("mejor", "peor")) == {
        "nivel": "mixto", "clase": "igual", "ya_lo_tiene": False,
        "texto": "Tu copia mejora 1 y empeora 1 de lo que hay: no es un trump claro."}


def test_peor_que_todo_se_dice_como_rechazo_probable():
    assert conclusion_duplicados(_con("peor")) == {
        "nivel": "peor", "clase": "peor", "ya_lo_tiene": True,
        "texto": "Tu copia es peor que todo lo que ya hay: eMuwarez probablemente la rechace."}


def test_si_falta_alguna_comparacion_la_conclusion_es_parcial_y_no_afirma_peor_que_todo():
    peor = conclusion_duplicados(_con("peor", None))
    assert peor["nivel"] == "peor"
    assert peor["texto"] == ("Tu copia es peor que todo lo comparado: eMuwarez probablemente la rechace. "
                             "Alguna comparación falta: la conclusión es parcial.")
    assert "parcial" in conclusion_duplicados(_con("mejor", None))["texto"]
    assert "parcial" not in conclusion_duplicados(_con("peor"))["texto"]


def test_sin_nada_comparable_no_afirma_nada():
    assert conclusion_duplicados(_con(None)) == {
        "nivel": "sin-comparar", "clase": None, "ya_lo_tiene": False,
        "texto": "No se pudo comparar la calidad con lo que ya hay: revisa a mano si sería un duplicado."}


def test_a_season_with_only_loose_episodes_says_so_instead_of_a_failed_comparison():
    sueltos = [{**m, "suelto": True} for m in _con(None, None)]
    conclusion = conclusion_duplicados(sueltos)
    assert conclusion["nivel"] == "sin-comparar" and conclusion["ya_lo_tiene"] is False
    assert conclusion["texto"] == ("Solo hay capítulos sueltos de la temporada, no el pack. Revisa las reglas del "
                                   "tracker antes de subirlo.")
    # With something else that couldn't be compared, the general text stays.
    general = "No se pudo comparar la calidad con lo que ya hay: revisa a mano si sería un duplicado."
    assert conclusion_duplicados(sueltos + _con(None))["texto"] == general
    # So it does with the pack there in another resolution, which lives beside yours.
    aparte = [{**_con("peor")[0], "otra_resolucion": "menor", "resolution": "2160p", "suelto": False}]
    assert conclusion_duplicados(sueltos + aparte)["texto"] == general


def test_misma_calidad_con_audio_esp_que_no_tiene_ninguno_es_una_mejora():
    assert conclusion_duplicados(_con("igual", aporta_audio=True)) == {
        "nivel": "trump", "clase": "mejor", "ya_lo_tiene": False,
        "texto": "Aportas audio ESP que no tiene ninguno: puede ser un trump. Revisa las reglas de trumps antes de subir."}


def test_misma_calidad_y_el_mismo_audio_sigue_siendo_un_duplicado():
    # Con uno que ya lo tiene en castellano (o sin saberlo), el audio no aporta: manda la calidad.
    sin_es, con_es = _con("igual", aporta_audio=True), _con("igual")
    assert conclusion_duplicados(sin_es + con_es)["nivel"] == "duplicado"
    assert conclusion_duplicados(con_es)["nivel"] == "duplicado"


def test_una_copia_peor_que_aporta_audio_es_una_mejora_y_lo_dice():
    """Decidido así: si ningún torrent tiene castellano, tu versión en castellano es nueva aunque su calidad sea
    peor. No se salta ni se desmarca; la frase avisa de la calidad y manda a las reglas de trumps."""
    assert conclusion_duplicados(_con("peor", aporta_audio=True)) == {
        "nivel": "trump", "clase": "mejor", "ya_lo_tiene": False,
        "texto": "Aportas audio ESP que no tiene ninguno, aunque tu copia empeora 1 de lo que hay: puede ser un trump. "
                 "Revisa las reglas de trumps antes de subir."}


def test_el_audio_de_la_comparacion_sale_del_catalogo(db_conn):
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.emu_catalog import SYNC_COMPLETED_STATE_KEY, get_item_comparison
    peli = _pelicula(db_conn, "1")
    db_conn.execute("UPDATE library_items SET audio_languages = 'spa' WHERE id = ?", (peli,))
    db_conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, has_spanish, name) "
                    "VALUES ('emu', 'Películas', '1', '1080p', 'WEB-DL', 0, 'Peli 1080p WEB-DL VOSE')")
    set_state(db_conn, SYNC_COMPLETED_STATE_KEY, "2026-11-24T00:00:00")
    db_conn.commit()

    c = get_item_comparison(db_conn, peli)

    assert c["matches"][0]["aporta_audio"] is True
    assert c["conclusion"]["nivel"] == "trump" and c["conclusion"]["texto"].startswith("Aportas audio ESP")
    assert c["aportes"] == [{"dim": "idioma", "detail": "ESP"}]


def test_varios_elementos_juntan_sus_torrents_en_una_conclusion(db_conn):
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.emu_catalog import SYNC_COMPLETED_STATE_KEY
    a, b = _pelicula(db_conn, "1"), _pelicula(db_conn, "2")
    for tmdb, res in (("1", "1080p"), ("2", "720p")):
        db_conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                        "VALUES ('emu', 'Películas', ?, ?, 'WEB-DL', ?)", (tmdb, res, f"Peli {res} WEB-DL"))
    set_state(db_conn, SYNC_COMPLETED_STATE_KEY, "2026-11-24T00:00:00")
    db_conn.commit()

    r = get_items_comparison(db_conn, [a, b])

    assert [c["conclusion"]["nivel"] for c in r["comparaciones"]] == ["duplicado", "otra-resolucion"]
    assert r["conclusion"]["texto"] == "Ya hay 1 torrent con tu misma calidad: la subida sería un duplicado."


def test_la_ruta_de_varias_comparaciones(client, auth_headers):
    r = client.get("/api/library/emu-comparisons?ids=999&tracker=nobs", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"comparaciones": [{"available": False, "message": "Elemento no encontrado", "matches": []}],
                        "conclusion": None}
    assert client.get("/api/library/emu-comparisons?ids=1&tracker=x", headers=auth_headers).status_code == 422


def _res(veredicto, otra, resolucion="720p", aporta_audio=False):
    return {"name": "T", "veredicto": veredicto, "aporta_audio": aporta_audio, "otra_resolucion": otra,
            "resolution": resolucion}


def test_a_higher_resolution_than_everything_is_not_a_trump_but_lives_beside_it():
    """A 1080p doesn't replace a 720p: trackers look for duplicates per resolution, and Milnueve used to warn of a
    possible trump."""
    for tracker in ("emu", "mnv", "nobs"):
        assert conclusion_duplicados([_res("mejor", "mayor")], obtener(tracker)) == {
            "nivel": "otra-resolucion", "clase": "mejor", "ya_lo_tiene": False,
            "texto": "Solo hay otras resoluciones (720p): la tuya convive con ellas, así que no es un trump ni un "
                     "duplicado."}


def test_only_your_resolution_counts():
    # A 720p improved upon aside, your 1080p has an equal one: duplicate; a worse one: trump.
    assert conclusion_duplicados([_res("mejor", "mayor"), _res("igual", None, "1080p")])["nivel"] == "duplicado"
    trump = conclusion_duplicados([_res("mejor", "mayor"), _res("mejor", None, "1080p")])
    assert trump["texto"] == "Tu copia mejora el torrent que hay: puede ser un trump. Revisa las reglas de trumps antes de subir."
    # Spanish audio only counts against those of your resolution.
    assert conclusion_duplicados([_res("mejor", "mayor"), _res("igual", None, "1080p", aporta_audio=True)])[
        "nivel"] == "trump"


def test_a_lower_resolution_coexists_except_where_taken_only_without_a_1080p():
    menor = [_res("peor", "menor", "2160p"), _res("peor", "menor-hd", "1080p")]
    emu = conclusion_duplicados(menor)
    assert emu["nivel"] == "otra-resolucion" and emu["clase"] is None and not emu["ya_lo_tiene"]
    assert emu["texto"] == ("Solo hay otras resoluciones (2160p, 1080p): la tuya convive con ellas, así que no es un "
                            "trump ni un duplicado.")
    # Milnueve: 720p only without a 1080p; a 1080p next to a 2160p does coexist.
    assert conclusion_duplicados(menor, obtener("mnv"))["nivel"] == "peor"
    assert conclusion_duplicados([_res("peor", "menor", "2160p")], obtener("mnv"))["nivel"] == "otra-resolucion"
    # Nor does a lone 2160p block a 720p there: the rule only speaks of a 1080p.
    assert conclusion_duplicados([menor[0]], obtener("mnv"))["nivel"] == "otra-resolucion"


def test_the_season_pack_makes_an_episode_of_another_resolution_a_duplicate():
    pack = {**_res("mejor", "mayor"), "pack": True}
    assert conclusion_duplicados([pack])["texto"] == "Ya está el pack de la temporada: un capítulo suelto no se puede subir."
    assert conclusion_duplicados([pack])["ya_lo_tiene"] is True


def test_which_other_resolution():
    from emuwarez_uploadrr.services.emu_catalog import _other_resolution
    otra = lambda mia, suya: _other_resolution({"resolution": mia}, {"resolution": suya})  # noqa: E731
    assert [otra("1080p", "720p"), otra("1080p", "2160p"), otra("720p", "1080p"), otra("576p", "720p"),
            otra("1080p", "1080p"), otra(None, "720p"), otra("720p", "2160p"), otra("720p", "1080i")] == [
        "mayor", "menor", "menor-hd", "menor", None, None, "menor", "menor-hd"]
    # 1080i and 1080p are the same resolution (1080 lines): they compete, and a 1080i counts as 1080 against a 720p.
    assert [otra("1080i", "1080p"), otra("1080p", "1080i"), otra("720p", "1080i"), otra("1080i", "720p")] == [
        None, None, "menor-hd", "mayor"]


def test_a_1080i_against_an_existing_1080p_is_still_compared(db_conn):
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.emu_catalog import SYNC_COMPLETED_STATE_KEY, get_item_comparison
    peli = _pelicula(db_conn, "1")
    db_conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                    "VALUES ('emu', 'Películas', '1', '1080p', 'WEB-DL', 'Peli 1080p WEB-DL')")
    set_state(db_conn, SYNC_COMPLETED_STATE_KEY, "2026-11-24T00:00:00")
    db_conn.commit()

    c = get_item_comparison(db_conn, peli, resolution="1080i")

    assert c["matches"][0]["otra_resolucion"] is None
    assert c["conclusion"]["nivel"] != "otra-resolucion" and c["conclusion"]["ya_lo_tiene"] is True


def test_a_higher_resolution_is_what_you_contribute(db_conn):
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.emu_catalog import SYNC_COMPLETED_STATE_KEY, get_item_comparison
    peli = _pelicula(db_conn, "1")
    db_conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                    "VALUES ('emu', 'Películas', '1', '720p', 'WEB-DL', 'Peli 720p WEB-DL')")
    set_state(db_conn, SYNC_COMPLETED_STATE_KEY, "2026-11-24T00:00:00")
    db_conn.commit()

    c = get_item_comparison(db_conn, peli)

    assert c["matches"][0]["otra_resolucion"] == "mayor"
    assert c["conclusion"]["nivel"] == "otra-resolucion"
    assert c["aportes"] == [{"dim": "resolucion", "detail": "1080p"}]
    # What would go in the name rules: a 720p is the same one, and there it does compare.
    assert get_item_comparison(db_conn, peli, resolution="720p")["conclusion"]["nivel"] == "duplicado"


def test_un_pack_va_en_castellano_si_lo_van_todos_sus_capitulos():
    from emuwarez_uploadrr.services.emu_catalog import _temporada_en_castellano
    cap = lambda audio, size=1: {"audio_languages": audio, "size_bytes": size}  # noqa: E731
    assert _temporada_en_castellano([cap("spa"), cap("spa"), cap(None, size=None)]) is True  # el que falta no cuenta
    assert _temporada_en_castellano([cap("spa"), cap("jpn")]) is False
    assert _temporada_en_castellano([cap(None, size=None)]) is False


def test_nobs_compares_a_series_below_1080_with_its_1080p_but_not_a_film():
    """N.O.B.S asks for 720p series only when there is no 1080p; films have no such rule."""
    serie = {**_res("peor", "menor-hd", "1080p"), "serie": True}
    pelicula = {**_res("peor", "menor-hd", "1080p"), "serie": False}
    assert conclusion_duplicados([serie], obtener("nobs"))["nivel"] == "peor"
    assert conclusion_duplicados([pelicula], obtener("nobs"))["nivel"] == "otra-resolucion"
    assert conclusion_duplicados([serie])["nivel"] == "otra-resolucion"


def test_contributions_follow_the_requested_trackers_rule(db_conn):
    """On Milnueve a 1080p still competes with a 720p copy: a BluRay better than the 720p WEB-DL but worse than the
    1080p is mixed there, and contributes nothing, as the conclusion says."""
    from emuwarez_uploadrr.database import set_state
    from emuwarez_uploadrr.services.emu_catalog import SYNC_COMPLETED_STATE_KEY, get_item_comparison
    peli = _pelicula(db_conn, "1")
    for res in ("720p", "1080p"):
        db_conn.execute("INSERT INTO emu_catalog (tracker, category, tmdb_id, resolution, source, name) "
                        "VALUES ('mnv', 'Películas', '1', ?, 'WEB-DL', ?)", (res, f"Peli {res} WEB-DL"))
    set_state(db_conn, f"{SYNC_COMPLETED_STATE_KEY}.mnv", "2026-11-24T00:00:00")
    db_conn.commit()

    c = get_item_comparison(db_conn, peli, resolution="720p", source="BluRay", tracker=obtener("mnv"))

    assert c["conclusion"]["nivel"] not in ("trump", "otra-resolucion")
    assert c["aportes"] == []
