"""Las normas de idioma y categoría de cada tracker (services/tracker_rules.py)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from emuwarez_uploadrr.services import upload_checks as uc
from emuwarez_uploadrr.services.tracker_rules import VARIANTS, Rules, is_anime, rules_for
from emuwarez_uploadrr.services.uploadrr_contract import argv_variante, build_uploadrr_emu_command

TABLAS = Path(__file__).resolve().parents[1] / "uploadrr" / "data" / "trackers"


def _item(audio, subs=None):
    return {"audio_languages": audio, "subtitle_languages": subs}


# (audio, subtítulos, anime) → por tracker: None si se bloquea, o la variante que le toca ("" = la normal)
MATRIZ = [
    ("spa / eng", None, False, {"emu": "", "nobs": "", "mnv": ""}),
    ("spa / jpn", None, True, {"emu": "", "nobs": "anime", "mnv": "anime"}),
    ("eng", "spa", False, {"emu": "", "nobs": "", "mnv": ""}),
    ("jpn", "spa / eng", True, {"emu": "", "nobs": "anime", "mnv": "anime"}),
    ("es-419 / eng", None, False, {"emu": None, "nobs": "", "mnv": "latino"}),
    ("es-419 / jpn", None, True, {"emu": None, "nobs": "anime", "mnv": "latino"}),
    ("eng", "es-419", False, {"emu": "", "nobs": "", "mnv": ""}),  # Latin subtitles count on eMuwarez too
    ("cat", None, False, {"emu": None, "nobs": None, "mnv": None}),  # Catalan alone: anime only
    ("cat / jpn", None, True, {"emu": None, "nobs": None, "mnv": "anime_catalan"}),
    ("ca-valencia", None, False, {"emu": None, "nobs": None, "mnv": None}),
    ("cat / es-419", None, True, {"emu": None, "nobs": "anime", "mnv": "anime_catalan"}),
    ("spa / cat / jpn", None, True, {"emu": "", "nobs": "anime", "mnv": "anime"}),
    ("cat", "spa", False, {"emu": "", "nobs": "", "mnv": ""}),
    ("eng", "eng", False, {"emu": None, "nobs": None, "mnv": None}),
    (None, None, False, {"emu": None, "nobs": None, "mnv": None}),
]


@pytest.mark.parametrize("audio, subs, anime, variante", [
    ("cat / jpn", None, True, None),         # solo catalán: no se sube
    ("cat", None, False, None),
    ("cat / es-419", None, True, "latino"),  # con latino va a su categoría, no a «Anime en Catalan»
    ("cat / jpn", "spa", True, "anime"),     # VOSE: como cualquier anime
    ("spa / cat", None, True, "anime"),
])
def test_in_milnueve_catalan_does_not_count_for_a_movie(audio, subs, anime, variante):
    """«Anime en Catalan» es una categoría de series: una película enviada allí la rechaza el tracker."""
    reglas = rules_for("mnv", {**_item(audio, subs), "item_type": "movie"}, anime=anime)
    if variante is None:
        assert reglas.permitido is False and "series de anime" in reglas.motivo
    else:
        assert reglas.permitido is True and reglas.variante == variante
    # Una temporada con el mismo audio sigue como antes.
    assert rules_for("mnv", {**_item("cat / jpn"), "item_type": "season"}, anime=True).variante == "anime_catalan"


@pytest.mark.parametrize("audio, subs, anime, esperado", MATRIZ)
@pytest.mark.parametrize("tracker", ["emu", "nobs", "mnv"])
def test_language_matrix_per_tracker(tracker, audio, subs, anime, esperado):
    reglas = rules_for(tracker, _item(audio, subs), anime=anime)
    if esperado[tracker] is None:
        assert reglas.permitido is False and reglas.variante is None
    else:
        assert reglas.permitido is True and (reglas.variante or "") == esperado[tracker]
    assert reglas.motivo


# Variante → id de categoría con la tabla de Uploadrr (token <categoría>_<variante>; la normal, `movie`/`tv`)
def _id_categoria(tracker: str, categoria: str, variante: str | None) -> int:
    tabla = json.loads((TABLAS / f"{tracker}.json").read_text(encoding="utf-8"))
    ids = {t: e["id"] for e in tabla["categories"] for t in e["tokens"]}
    return ids.get(f"{categoria}_{variante}", ids[categoria])


@pytest.mark.parametrize("tracker, audio, anime, pelicula, serie", [
    ("NOBS", "spa", False, 1, 2),
    ("NOBS", "spa / jpn", True, 4, 5),
    ("MNV", "spa", False, 1, 2),
    ("MNV", "spa / jpn", True, 3, 4),
    ("MNV", "es-419", False, 10, 14),
    ("MNV", "cat / jpn", True, 8, 8),
    ("EMU", "spa / jpn", True, 1, 2),
])
def test_variant_gives_each_trackers_category(tracker, audio, anime, pelicula, serie):
    variante = rules_for(tracker.lower(), _item(audio), anime=anime).variante
    assert (_id_categoria(tracker, "movie", variante), _id_categoria(tracker, "tv", variante)) == (pelicula, serie)


def test_emu_never_has_variant_and_says_the_usual():
    assert rules_for("emu", _item("spa"), anime=True) == Rules(
        True, "Audio en castellano. No son obligatorios subtítulos en castellano.", None)
    assert rules_for("emu", _item("eng", "spa")).motivo == "Sin audio en castellano (eng), pero subtítulos en español."
    assert rules_for("emu", _item("eng", "eng")).motivo == "Ni el audio (eng) ni los subtítulos (eng) están en castellano."


def test_block_names_the_tracker_and_what_there_is():
    motivo = rules_for("nobs", _item("cat / eng", "eng")).motivo
    assert motivo.startswith("N.O.B.S no lo admite") and "cat, eng" in motivo and "ni latino" in motivo
    assert "catalán" in rules_for("mnv", _item("eng")).motivo


@pytest.mark.parametrize("audio", ["cat", "ca-valencia", "cat / eng"])
def test_in_milnueve_catalan_alone_is_only_for_anime_series(audio):
    """Its staff does not take a non-anime series with only Catalan audio; an anime season goes to «Anime en Catalan»."""
    serie = {**_item(audio), "item_type": "season"}
    reglas = rules_for("mnv", serie, anime=False)
    assert reglas.permitido is False and reglas.motivo == (
        "Milnueve solo admite el catalán sin castellano en series de anime (su categoría «Anime en Catalan»).")
    assert rules_for("mnv", serie, anime=True) == Rules(True, "Audio en catalán, sin castellano.", "anime_catalan")
    assert rules_for("mnv", {**serie, "audio_languages": f"spa / {audio}"}, anime=False).permitido is True


def test_unknown_tracker_is_an_error():
    with pytest.raises(ValueError):
        rules_for("xyz", _item("spa"))


def test_variants_are_in_some_table():
    tokens = {t for tr in ("NOBS", "MNV")
              for e in json.loads((TABLAS / f"{tr}.json").read_text(encoding="utf-8"))["categories"] for t in e["tokens"]}
    assert all(f"movie_{v}" in tokens and f"tv_{v}" in tokens for v in VARIANTS)


# --variante en el argv: solo cuando no es la categoría normal

def test_argv_has_variant_only_if_there_is_one():
    base = dict(python_path="py", uploadrr_script_path="upload.py", prepared_path="/data/x.mkv",
                torrent_name="X", category="movie")
    assert "--variante" not in build_uploadrr_emu_command(**base)
    assert "--variante" not in build_uploadrr_emu_command(**base, variante=None)
    cmd = build_uploadrr_emu_command(**base, variante="anime")
    assert cmd[cmd.index("--variante") + 1] == "anime"
    assert argv_variante(None) == [] and argv_variante("latino") == ["--variante", "latino"]


# Si es anime: la instancia marcada de anime, o un id de MyAnimeList

@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _instancia(conn, nombre, anime):
    conn.execute("INSERT INTO instances (type, name, url, api_key, enabled, is_anime) VALUES ('sonarr', ?, 'http://x', 'k', 1, ?)",
                 (nombre, int(anime)))
    return conn.execute("SELECT id FROM instances WHERE name = ?", (nombre,)).fetchone()[0]


def test_is_anime_by_instance_or_mal_id(db_conn):
    anime = _instancia(db_conn, "Anime", True)
    normal = _instancia(db_conn, "Series", False)
    assert is_anime(db_conn, {"instance_id": anime}) is True
    assert is_anime(db_conn, {"instance_id": normal}) is False
    assert is_anime(db_conn, {"instance_id": normal, "mal_id": "5114"}) is True
    assert is_anime(db_conn, {"instance_id": None}) is False


# La comprobación «spanish» de la subida sigue las normas del tracker

@pytest.fixture(autouse=True)
def _carpeta_de_subidas_aislada(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))


def _pelicula(conn, ruta, audio, subs=None):
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
            path, size_bytes, audio_languages, subtitle_languages, source, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, ?, ?, 'WEB-DL', CURRENT_TIMESTAMP)""",
        (ruta, audio, subs),
    )
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def _comprobacion(conn, iid, **kw):
    return next(c for c in uc.run_upload_checks(conn, iid, scope="content", **kw)["checks"] if c["id"] == "spanish")


def test_sd_copy_is_accepted_in_trackers_without_that_type(db_conn, tmp_path):
    """N.O.B.S y Milnueve no tienen «SD», pero un DVDRip va allí como «Encode»: no es motivo para no subirlo."""
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    iid = _pelicula(db_conn, str(tmp_path / "peli.mkv"), "spa")
    db_conn.execute("UPDATE library_items SET source = 'SD' WHERE id = ?", (iid,))
    item = dict(db_conn.execute("SELECT * FROM library_items WHERE id = ?", (iid,)).fetchone())
    for tracker in ("emu", "nobs", "mnv"):
        assert rules_for_upload(db_conn, item, tracker).permitido, tracker


def test_tracker_without_copy_type_or_substitute_does_not_accept_it(db_conn, tmp_path, monkeypatch):
    """Va con sus normas: es lo que miran el asistente, los lotes, «Subir también» y la cola antes de crear la subida."""
    from emuwarez_uploadrr.integrations import emu
    from emuwarez_uploadrr.services.tracker_rules import rules_for_upload
    iid = _pelicula(db_conn, str(tmp_path / "peli.mkv"), "spa")
    db_conn.execute("UPDATE library_items SET source = 'HDTV' WHERE id = ?", (iid,))
    item = dict(db_conn.execute("SELECT * FROM library_items WHERE id = ?", (iid,)).fetchone())
    monkeypatch.setattr(emu, "tiene_tipo", lambda tracker, tipo: tracker == "EMU" or tipo != "hdtv")
    assert rules_for_upload(db_conn, item, "emu").permitido
    for tracker, nombre in (("nobs", "N.O.B.S"), ("mnv", "Milnueve")):
        assert rules_for_upload(db_conn, item, tracker) == Rules(
            False, f"{nombre} no tiene el tipo «HDTV»: esta copia no se puede subir ahí", None)
    # Con otro Source en su propuesta de nomenclatura, sí.
    db_conn.execute("INSERT INTO nomenclature_proposals (library_item_id, status, source) VALUES (?, 'draft', 'WEB-DL')",
                    (iid,))
    assert rules_for_upload(db_conn, item, "nobs").permitido


def test_language_check_is_the_trackers_own(db_conn, tmp_path):
    f = tmp_path / "peli.mkv"
    f.write_bytes(b"x")
    iid = _pelicula(db_conn, str(f), "cat")
    assert _comprobacion(db_conn, iid)["label"] == "No tiene castellano"
    assert _comprobacion(db_conn, iid, tracker="nobs") | {"message": ""} == {
        "id": "spanish", "label": "Idiomas no admitidos en N.O.B.S", "status": "fail", "message": ""}
    assert _comprobacion(db_conn, iid, tracker="mnv") == {
        "id": "spanish", "label": "Idiomas no admitidos en Milnueve", "status": "fail",
        "message": "Milnueve solo admite el catalán sin castellano en series de anime (su categoría «Anime en Catalan»)."}


def test_emuwarez_takes_latin_american_subtitles_but_not_latin_american_audio():
    assert rules_for("emu", _item("eng", "es-419 / eng")).permitido
    assert not rules_for("emu", _item("es-419", None)).permitido
    assert not rules_for("emu", _item("es-419 / eng", "eng")).permitido
