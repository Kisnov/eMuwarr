"""Tests for nomenclature service (Phase 6A)."""
from __future__ import annotations

import json
import pytest
from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.services.nomenclature import (
    build_nomenclature_proposal,
    validate_nomenclature_preconditions,
    get_latest_nomenclature_proposal,
    mark_nomenclature_status,
    _infer_provider_from_item,
    _normalize_title_for_emu,
)


@pytest.fixture
def db_conn(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    # These items point at files that don't exist. With the mediainfo binary installed (CI) such a proposal is one
    # built without MediaInfo and is rebuilt on every call (test_nomenclature_sin_mediainfo.py); here it runs as
    # without the binary, as on a dev machine, so a saved proposal is reused.
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "mediainfo_available", lambda: False)
    db_file = tmp_path / "test.db"
    conn = connect(db_file)
    init_db(conn)
    yield conn
    conn.close()


def _insert_item(conn, *, title="Test Movie", local_status="Disponible", path="/fake/path/movie.mkv", item_type="movie"):
    cursor = conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path)
           VALUES (?, ?, ?, 'Sin petición', ?)""",
        (item_type, title, local_status, path),
    )
    conn.commit()
    return cursor.lastrowid


def test_validate_preconditions_empty_item():
    result = validate_nomenclature_preconditions({})
    assert not result["ok"]
    assert result["errors"]


def test_validate_preconditions_faltante():
    item = {"title": "Test", "local_status": "Faltante", "path": "/some/path"}
    result = validate_nomenclature_preconditions(item)
    assert not result["ok"]
    assert any("faltante" in e.lower() or "disponible" in e.lower() for e in result["errors"])


def test_validate_preconditions_no_path():
    item = {"title": "Test", "local_status": "Disponible", "path": None}
    result = validate_nomenclature_preconditions(item)
    assert not result["ok"]
    assert any("ruta" in e.lower() for e in result["errors"])


def test_validate_preconditions_path_not_exists():
    item = {"title": "Test", "local_status": "Disponible", "path": "/nonexistent/path/movie.mkv"}
    result = validate_nomenclature_preconditions(item)
    assert result["ok"]  # warning, not error
    assert result["warnings"]


def test_build_proposal_item_not_found(db_conn):
    result = build_nomenclature_proposal(99999, conn=db_conn)
    assert result["status"] == "blocked"
    errors = json.loads(result.get("errors_json", "[]"))
    assert errors


def test_build_proposal_faltante(db_conn):
    item_id = _insert_item(db_conn, local_status="Faltante")
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result["status"] == "blocked"


def test_build_proposal_available(db_conn):
    item_id = _insert_item(db_conn, local_status="Disponible", path="/fake/movie.mkv")
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result["status"] in ("valid", "warning", "blocked")
    assert result.get("proposed_title") or result.get("errors_json")


def test_build_proposal_uses_resolution_from_item(db_conn):
    cursor = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path, resolution)
           VALUES ('movie', 'Test', 'Disponible', 'Sin petición', '/fake/movie.mkv', '1080p')""",
    )
    db_conn.commit()
    item_id = cursor.lastrowid
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result.get("resolution") == "1080p"


def test_build_proposal_uses_source_from_quality(db_conn):
    cursor = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path, quality)
           VALUES ('movie', 'Test', 'Disponible', 'Sin petición', '/fake/movie.mkv', 'WEB-DL 1080p')""",
    )
    db_conn.commit()
    item_id = cursor.lastrowid
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result.get("source") is not None


def test_build_proposal_no_mediainfo_warning(db_conn):
    item_id = _insert_item(db_conn, local_status="Disponible")
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    warnings = json.loads(result.get("warnings_json", "[]"))
    assert any("mediainfo" in w.lower() or "codec" in w.lower() for w in warnings)


def test_infer_provider_prefers_hmax_over_max_substring():
    item = {"path": "/movies/Show.2020.1080p.HMAX.WEB-DL.mkv"}
    assert _infer_provider_from_item(item, "WEB-DL") == "HMAX"


def test_infer_provider_none_without_provider_carrying_source():
    item = {"path": "/movies/Show.2020.1080p.AMZN.WEB-DL.mkv"}
    assert _infer_provider_from_item(item, "BluRay") is None
    assert _infer_provider_from_item(item, None) is None


def test_infer_provider_none_without_match():
    item = {"path": "/movies/Show.2020.1080p.WEB-DL.mkv"}
    assert _infer_provider_from_item(item, "WEB-DL") is None


def test_build_proposal_detects_provider_in_web_dl_filename(db_conn):
    """Phase 6E — a provider code already present in the current filename
    (AMZN, in this case) must survive into the proposal and the filename,
    but only when the source is a provider-carrying one (WEB-DL)."""
    cursor = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path, quality)
           VALUES ('movie', 'Ad Astra', 'Disponible', 'Sin petición',
                   '/movies/Ad Astra/Ad Astra.2019.1080p.AMZN.WEB-DL.mkv', 'WEBDL-1080p')""",
    )
    db_conn.commit()
    item_id = cursor.lastrowid
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result.get("provider_final") == "AMZN"
    assert "AMZN" in result.get("proposed_filename", "")


def test_build_proposal_ignores_provider_like_tokens_on_non_streaming_source(db_conn):
    """A BluRay/HDTV/DVD release was never provider-tagged — even if a
    provider-looking token appears somewhere in the path, it must not be
    reported as a detected provider (avoids false positives from short,
    generic codes like IT/HS/SL)."""
    cursor = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path, quality)
           VALUES ('movie', 'IT', 'Disponible', 'Sin petición', '/movies/IT.2017.1080p.BluRay.mkv', 'Bluray-1080p')""",
    )
    db_conn.commit()
    item_id = cursor.lastrowid
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result.get("provider_final") is None


def test_build_proposal_uses_real_media_info_columns(db_conn):
    """Phase 6A — video_codec/audio_codec/audio_languages parsed at sync
    time from Radarr/Sonarr's own mediaInfo must be used, not re-guessed
    from the quality profile name, and must silence the 'codec not detected'
    warning. Sin MediaInfo van con los tokens del tracker: antes llegaban tal
    cual al nombre ("EAC3 eng / spa eng / spa")."""
    cursor = db_conn.execute(
        """INSERT INTO library_items
           (item_type, title, local_status, request_status, path, quality,
            video_codec, audio_codec, audio_languages, subtitle_languages)
           VALUES ('movie', 'Ad Astra', 'Disponible', 'Sin petición', '/fake/Ad Astra.mkv',
                   'WEBDL-1080p', 'x265', 'EAC3', 'eng / spa', 'eng / spa')""",
    )
    db_conn.commit()
    item_id = cursor.lastrowid
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result.get("video_codec") == "x265"
    assert result.get("audio_summary") == "DUAL DD+"
    assert result.get("subtitle_summary") == "SUBS"
    assert "/" not in result["proposed_torrent_name"]
    warnings = json.loads(result.get("warnings_json", "[]"))
    assert not any("codec" in w.lower() for w in warnings)



def test_el_ingles_va_como_eng_en_el_nombre(db_conn):
    """Los grupos de eMuwarez escriben el inglés ENG, no ING (caso real)."""
    cursor = db_conn.execute(
        """INSERT INTO library_items
           (item_type, title, year, local_status, request_status, path, quality, resolution, source,
            video_codec, audio_codec, audio_languages, audio_channels, release_group)
           VALUES ('movie', 'Asesinato en el Orient Express', 1974, 'Disponible', 'Sin petición',
                   '/movies/Murder.on.the.Orient.Express.1974.720p.AMZN.WEB-DL.mkv', 'WEBDL-720p', '720p',
                   'WEB-DL', 'h264', 'EAC3', 'cat / eng', '2.0', 'GRUPO')""",
    )
    db_conn.commit()
    result = build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)
    assert result["proposed_filename"] == "Asesinato.en.el.Orient.Express.1974.720p.AMZN.WEB-DL.AVC.CAT-ENG.DD+.2.0-GRUPO"


def test_un_ing_guardado_de_antes_sigue_dando_dual(db_conn):
    """audio_languages guardado por una lectura de MediaInfo anterior al cambio, con ING."""
    cursor = db_conn.execute(
        """INSERT INTO library_items
           (item_type, title, local_status, request_status, path, quality,
            video_codec, audio_codec, audio_languages, audio_channels)
           VALUES ('movie', 'Ad Astra', 'Disponible', 'Sin petición', '/fake/Ad Astra.mkv',
                   'WEBDL-1080p', 'x265', 'EAC3', 'ING / ESP', '5.1')""",
    )
    db_conn.commit()
    assert build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)["audio_summary"] == "DUAL DD+ 5.1"


def test_japones_coreano_y_aleman_van_como_jpn_kor_y_ger_en_el_nombre(db_conn):
    cursor = db_conn.execute(
        """INSERT INTO library_items
           (item_type, title, year, local_status, request_status, path, quality, resolution, source,
            video_codec, audio_codec, audio_languages, audio_channels, release_group)
           VALUES ('movie', 'Pelicula', 2024, 'Disponible', 'Sin petición', '/movies/Pelicula.2024.1080p.WEB-DL.mkv',
                   'WEBDL-1080p', '1080p', 'WEB-DL', 'h264', 'EAC3', 'jpn / kor / ger', '5.1', 'GRP')""",
    )
    db_conn.commit()
    result = build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)
    assert result["proposed_filename"] == "Pelicula.2024.1080p.WEB-DL.AVC.JPN-KOR-GER.DD+.5.1-GRP"


def test_get_latest_proposal(db_conn):
    item_id = _insert_item(db_conn, local_status="Disponible")
    build_nomenclature_proposal(item_id, conn=db_conn)
    result = get_latest_nomenclature_proposal(item_id, conn=db_conn)
    assert result is not None
    assert result["library_item_id"] == item_id


def test_force_refresh_creates_new_proposal(db_conn):
    item_id = _insert_item(db_conn, local_status="Disponible")
    p1 = build_nomenclature_proposal(item_id, conn=db_conn)
    p2 = build_nomenclature_proposal(item_id, force_refresh=True, conn=db_conn)
    assert p2.get("id") != p1.get("id")


def test_la_propuesta_guardada_caduca_si_radarr_cambia_el_fichero(db_conn):
    """Radarr sustituye el fichero por uno 2160p/HEVC: la propuesta 1080p
    guardada no puede seguir usándose para el nombre ni para el pack."""
    item_id = _insert_item(db_conn, path="/fake/Peli.2020.1080p.WEB-DL.mkv")
    db_conn.execute("UPDATE library_items SET resolution='1080p', size_bytes=1000 WHERE id=?", (item_id,))
    p1 = build_nomenclature_proposal(item_id, conn=db_conn)
    assert build_nomenclature_proposal(item_id, conn=db_conn)["id"] == p1["id"]

    db_conn.execute(
        "UPDATE library_items SET path='/fake/Peli.2020.2160p.WEB-DL.mkv', resolution='2160p', "
        "size_bytes=9000 WHERE id=?", (item_id,))
    p2 = build_nomenclature_proposal(item_id, conn=db_conn)
    assert p2["id"] != p1["id"]
    assert "2160p" in p2["proposed_torrent_name"]


def test_renombrar_no_caduca_la_propuesta(db_conn):
    """La app renombra y apunta `path` al nombre nuevo: el fichero es el mismo."""
    item_id = _insert_item(db_conn, path="/fake/viejo.mkv")
    db_conn.execute("UPDATE library_items SET size_bytes=1000 WHERE id=?", (item_id,))
    p1 = build_nomenclature_proposal(item_id, conn=db_conn)
    db_conn.execute("UPDATE library_items SET path='/fake/nuevo.mkv' WHERE id=?", (item_id,))
    assert build_nomenclature_proposal(item_id, conn=db_conn)["id"] == p1["id"]


def test_mark_nomenclature_status(db_conn):
    item_id = _insert_item(db_conn, local_status="Disponible")
    build_nomenclature_proposal(item_id, conn=db_conn)
    mark_nomenclature_status(item_id, "expired", conn=db_conn)
    result = get_latest_nomenclature_proposal(item_id, conn=db_conn)
    assert result is None or result.get("status") != "expired"


def test_no_filesystem_modification(tmp_path, monkeypatch):
    """Ensure build_nomenclature_proposal never calls os.rename or os.remove."""
    import os
    calls: list = []

    def fake_rename(*args, **kwargs):
        calls.append(("rename", args))
        raise AssertionError(f"os.rename called: {args}")

    def fake_remove(*args, **kwargs):
        calls.append(("remove", args))
        raise AssertionError(f"os.remove called: {args}")

    monkeypatch.setattr(os, "rename", fake_rename)
    monkeypatch.setattr(os, "remove", fake_remove)
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))

    db_file = tmp_path / "safe.db"
    conn = connect(db_file)
    init_db(conn)
    cursor = conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path)
           VALUES ('movie', 'Safe Test', 'Disponible', 'Sin petición', '/fake/safe.mkv')""",
    )
    conn.commit()
    item_id = cursor.lastrowid
    build_nomenclature_proposal(item_id, conn=conn)
    conn.close()
    assert len(calls) == 0, f"Filesystem was modified: {calls}"


def test_build_nomenclature_proposal_source_override_wins(db_conn):
    """source_override (set by the automated-upload disparity gate once the
    user picks by hand) must win over the usual name -> Radarr/Sonarr ->
    loose-text inference, and must force a fresh build even if a cached
    proposal already exists for the item."""
    item_id = _insert_item(db_conn, path="/fake/path/movie.mkv")  # no source hint anywhere
    cached = build_nomenclature_proposal(item_id, conn=db_conn)
    assert cached.get("source") is None

    fresh = build_nomenclature_proposal(item_id, conn=db_conn, source_override="WEB-DL", provider_override="AMZN")
    assert fresh["source"] == "WEB-DL"
    assert fresh["provider_final"] == "AMZN"

    # Without force_refresh and without an override, a THIRD call would
    # normally reuse the cached (first) proposal — confirm the override
    # really persisted as the new latest, not just returned once.
    again = build_nomenclature_proposal(item_id, conn=db_conn)
    assert again["source"] == "WEB-DL"


def test_titulo_del_aporte_con_espacios_y_archivo_con_puntos(db_conn):
    """El título que va a eMuwarez lleva espacios y conserva «:» y «?», como en las normas
    («Anacleto: Agente secreto»); solo el nombre de archivo va con puntos y sin ellos."""
    item_id = _insert_item(
        db_conn, title="Anacleto: Agente secreto",
        path="/movies/Anacleto/Anacleto.Agente.secreto.2015.1080p.WEB-DL.mkv",
    )
    result = build_nomenclature_proposal(item_id, conn=db_conn)

    assert result["proposed_torrent_name"].startswith("Anacleto: Agente secreto ")
    assert result["proposed_filename"].startswith("Anacleto.Agente.secreto.")
    assert ":" not in result["proposed_filename"]
    guardada = get_latest_nomenclature_proposal(item_id, conn=db_conn)
    assert guardada["proposed_torrent_name"] == result["proposed_torrent_name"]


def test_el_titulo_conserva_la_interrogacion():
    assert _normalize_title_for_emu("Ali G: Kién es yo?") == "Ali G: Kién es yo?"
    # La barra separa palabras («Fate/Zero» → «Fate Zero»), no las pega.
    assert _normalize_title_for_emu('Uno/Dos "tres"') == "Uno Dos tres"


def test_un_nombre_de_mas_de_255_bytes_bloquea_la_propuesta(db_conn):
    """Antes el plan salía "listo" y el renombrado fallaba con Errno 36."""
    titulo = "Una película con un título larguísimo de verdad " * 6
    item_id = _insert_item(db_conn, title=titulo, path="/fake/peli.mkv")
    result = build_nomenclature_proposal(item_id, conn=db_conn)
    assert result["status"] == "blocked"
    assert any("255" in e for e in json.loads(result["errors_json"]))


def test_una_pista_sin_idioma_avisa_y_no_bloquea(db_conn, tmp_path):
    from unittest.mock import patch
    f = tmp_path / "peli.mkv"
    f.write_bytes(b"x")
    item_id = _insert_item(db_conn, path=str(f))
    informe = {"available": True, "rows": [], "audio_summary": "ESP DD 5.1", "pistas_sin_idioma": [2, 3]}
    with patch("emuwarez_uploadrr.services.media_info_service.build_mediainfo_report", return_value=informe):
        prop = build_nomenclature_proposal(item_id, conn=db_conn, guardar=False)
    assert prop["status"] != "blocked"
    assert "Las pistas de audio 2, 3 no tienen idioma" in prop["warnings_json"]
    assert "UND" not in prop["proposed_torrent_name"]


def test_si_ninguna_pista_tiene_idioma_no_se_cuela_el_de_radarr(db_conn, tmp_path):
    """El aviso dice que el nombre omite la pista: no puede salir ESP de Radarr."""
    from unittest.mock import patch
    f = tmp_path / "peli.mkv"
    f.write_bytes(b"x")
    item_id = _insert_item(db_conn, path=str(f))
    db_conn.execute("UPDATE library_items SET audio_codec='AC3', audio_languages='spa' WHERE id=?", (item_id,))
    informe = {"available": True, "rows": [], "audio_summary": None, "pistas_sin_idioma": [1]}
    with patch("emuwarez_uploadrr.services.media_info_service.build_mediainfo_report", return_value=informe):
        prop = build_nomenclature_proposal(item_id, conn=db_conn, guardar=False)
    assert prop["audio_summary"] is None and "ESP" not in prop["proposed_torrent_name"]


def test_un_proveedor_solo_en_una_carpeta_es_debil_y_no_se_aplica():
    from emuwarez_uploadrr.services.nomenclature import detectar_proveedor
    item = {"path": "/series/Serie FLMN/Season 1/Serie.S01E01.1080p.WEB-DL.mkv"}
    assert detectar_proveedor(item, "WEB-DL") == ("FLMN", "carpeta")
    assert _infer_provider_from_item(item, "WEB-DL") is None


def test_el_proveedor_del_nombre_gana_al_de_la_carpeta():
    from emuwarez_uploadrr.services.nomenclature import detectar_proveedor
    item = {"path": "/mnt/NF/Serie/Serie.S01E01.1080p.FLMN.WEB-DL.mkv"}
    assert detectar_proveedor(item, "WEB-DL") == ("FLMN", "nombre")


def test_la_propuesta_avisa_del_proveedor_que_solo_esta_en_la_carpeta(db_conn):
    cursor = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path, quality)
           VALUES ('movie', 'Ad Astra', 'Disponible', 'Sin petición',
                   '/movies/AMZN/Ad Astra.2019.1080p.WEB-DL.mkv', 'WEBDL-1080p')""",
    )
    db_conn.commit()
    result = build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)
    assert result.get("provider_final") is None
    assert "AMZN" not in result.get("proposed_filename", "")
    assert any("AMZN solo aparece en una carpeta" in w for w in json.loads(result["warnings_json"]))


def test_una_propuesta_guardada_con_reglas_viejas_se_rehace(db_conn):
    from emuwarez_uploadrr.services import nomenclature as nom
    cursor = db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, path, quality)
           VALUES ('movie', 'Ad Astra', 'Disponible', 'Sin petición',
                   '/movies/Ad Astra.2019.1080p.WEB-DL.mkv', 'WEBDL-1080p')""",
    )
    db_conn.commit()
    primera = build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)
    assert build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)["id"] == primera["id"]
    original = nom._VERSION_REGLAS
    try:
        nom._VERSION_REGLAS = original + 1
        assert build_nomenclature_proposal(cursor.lastrowid, conn=db_conn)["id"] != primera["id"]
    finally:
        nom._VERSION_REGLAS = original


def _save_by_hand(conn, item_id, **campos):
    from emuwarez_uploadrr.services.nomenclature import save_manual_nomenclature_fields
    fields = {"title": "Peli", "year": 2020, "resolution": "1080p", "source": "WEB-DL", "dynamic_range": "HDR",
              "video_codec": "HEVC", "audio_summary": "ESP DD+ 5.1", "subs": "SUBS", "tag": "GRUPO", **campos}
    save_manual_nomenclature_fields(item_id, fields, {"torrent_name": "Peli a mano", "internal_mkv_title": "Peli.a.mano"},
                                    conn=conn)


def test_hand_edited_proposal_expires_when_the_file_is_replaced(db_conn):
    """What was picked by hand was for that file: with another one (an upgrade to 2160p) the proposal is rebuilt."""
    item_id = _insert_item(db_conn, path="/fake/Peli.2020.1080p.WEB-DL.mkv")
    db_conn.execute("UPDATE library_items SET resolution='1080p', size_bytes=1000 WHERE id=?", (item_id,))
    _save_by_hand(db_conn, item_id)
    assert build_nomenclature_proposal(item_id, conn=db_conn)["proposed_torrent_name"] == "Peli a mano"

    db_conn.execute("UPDATE library_items SET resolution='2160p', size_bytes=9000 WHERE id=?", (item_id,))
    nueva = build_nomenclature_proposal(item_id, conn=db_conn)
    assert not nueva.get("fields_json")
    assert "2160p" in nueva["proposed_torrent_name"]


def test_hand_edited_proposal_keeps_its_hdr_and_fingerprint(db_conn):
    item_id = _insert_item(db_conn)
    _save_by_hand(db_conn, item_id, dynamic_range="DV HDR")
    raw = json.loads(get_latest_nomenclature_proposal(item_id, conn=db_conn)["raw_json"])
    assert raw["dynamic_range"] == "DV HDR"
    assert raw["huella"]


def test_older_hand_edited_proposal_without_fingerprint_stays(db_conn):
    item_id = _insert_item(db_conn)
    _save_by_hand(db_conn, item_id)
    db_conn.execute("UPDATE nomenclature_proposals SET raw_json = NULL WHERE library_item_id = ?", (item_id,))
    db_conn.execute("UPDATE library_items SET size_bytes=9000 WHERE id=?", (item_id,))
    assert build_nomenclature_proposal(item_id, conn=db_conn)["proposed_torrent_name"] == "Peli a mano"


def test_read_only_library_folder_does_not_block_the_name(db_conn, tmp_path, monkeypatch):
    """A library file is never renamed (its link carries the name), so a read-only library mount is fine."""
    import os
    f = tmp_path / "media" / "Peli.2020.1080p.WEB-DL.mkv"
    f.parent.mkdir()
    f.write_bytes(b"x")
    item_id = _insert_item(db_conn, path=str(f))
    real = os.access
    monkeypatch.setattr(os, "access", lambda p, m, **kw: False if m == os.W_OK else real(p, m, **kw))
    item = db_conn.execute("SELECT * FROM library_items WHERE id = ?", (item_id,)).fetchone()
    assert validate_nomenclature_preconditions(dict(item), conn=db_conn)["errors"] == []
