"""Tests for the pre-upload checks (services/upload_checks)."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services import upload_checks as uc


@pytest.fixture(autouse=True)
def _carpeta_de_subidas_aislada(tmp_path, monkeypatch):
    """La comprobación "carpeta_subida" enlaza de verdad en /config/Uploadrr/
    uploads, que solo existe dentro del contenedor. Se apunta a un temporal
    para que los tests no dependan de eso — y sigan probando lo que importa,
    que es que el enlace se pueda hacer."""
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


# Defaults to Castilian audio: the checks now require Castilian one way or the
# other (upload_checks' "spanish" check), so a film without it isn't a normal
# uploadable film any more. The Castilian tests pass their own values.
# Y con el Source de Radarr, que da el tipo de la copia (la comprobación "tipo").
def _movie_with_path(conn, path: str, *, audio_languages: str | None = "spa",
                     subtitle_languages: str | None = None, source: str | None = "WEB-DL") -> int:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
            path, size_bytes, audio_languages, subtitle_languages, source, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, ?, ?, ?, CURRENT_TIMESTAMP)""",
        (path, audio_languages, subtitle_languages, source),
    )
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def test_stops_at_unrenameable_when_path_missing(db_conn):
    # Accessibility/integrity are no longer checked here — they're checked for
    # real once the upload is queued (upload_queue.py's "integrity" stage).
    # Una ruta que no existe falla ya en "accesible", que va la primera: el
    # asistente calcula la nomenclatura leyendo el fichero, así que sin poder
    # abrirlo el nombre propuesto sale de las columnas de Radarr/Sonarr.
    # Antes esto llegaba a "renameable", que solo mira la carpeta padre.
    # directory doesn't exist either, so it's not writable.
    iid = _movie_with_path(db_conn, "/nope/does/not/exist.mkv")
    r = uc.run_upload_checks(db_conn, iid)
    assert r["ready"] is False
    assert len(r["checks"]) == 1
    assert r["checks"][0]["id"] == "accesible" and r["checks"][0]["status"] == "fail"
    # El nombre del torrent solo lo dan los packs (ver test_season_pack.py).
    assert r["nombre"] is None


def test_output_check_falls_back_to_bundled_uploadrr_path(db_conn, tmp_path, monkeypatch):
    """Regression: the bundled runtime (RUNTIME_EMU, the default) needs no
    configuration at all — DEFAULT_UPLOADRR_PATH (/opt/Uploadrr, or
    UPLOADRR_PATH) must be used when `uploadrr.path` was never set by hand,
    the same way uploadrr_contract.py::get_runtime_settings() already does
    for the actual upload command. Previously this check read the setting
    directly with no fallback, so it failed with "no configurado" even
    though the runtime it validates for doesn't require configuring it."""
    from emuwarez_uploadrr.services import uploadrr_contract as ctr
    monkeypatch.setattr(ctr, "DEFAULT_UPLOADRR_PATH", str(tmp_path))
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})
    (tmp_path / "tmp").mkdir()  # Uploadrr stages output under <path>/tmp, not the root

    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f))
    r = uc.run_upload_checks(db_conn, iid)
    output_check = next(c for c in r["checks"] if c["id"] == "output")
    assert output_check["status"] == "ok"


def test_all_green_when_everything_passes(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.settings import set_setting
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    (tmp_path / "tmp").mkdir()  # Uploadrr stages output under <path>/tmp, not the root
    set_setting(db_conn, "qbit.url", "http://localhost:8080")     # so qBittorrent runs
    set_setting(db_conn, "uploadrr.path", str(tmp_path))           # writable output dir

    # Network checks all OK.
    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(it, "test_qbit_connection", lambda **k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(it, "test_emuwarez_connection", lambda **k: {"ok": True, "message": "ok"})
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})

    iid = _movie_with_path(db_conn, str(f))
    r = uc.run_upload_checks(db_conn, iid)
    ids = [c["id"] for c in r["checks"]]
    assert ids == ["accesible", "carpeta_subida", "renameable", "idioma_audio", "formato", "subible", "spanish", "tipo",
                   "output", "qbittorrent", "imghosts", "emuwarez"]
    # Un archivo de la biblioteca no se renombra: esa no bloquea.
    assert {c["id"]: c["status"] for c in r["checks"]}["renameable"] == "skip"
    assert all(c["status"] == "ok" for c in r["checks"] if c["id"] != "renameable")
    assert r["ready"] is True


def test_uploads_folder_qbittorrent_does_not_see_warns_without_blocking(db_conn, tmp_path, monkeypatch):
    import emuwarez_uploadrr.services.integration_tests as it
    iid = _entorno_listo(db_conn, tmp_path, monkeypatch, lambda **k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(it, "test_qbit_connection",
                        lambda **k: {"ok": True, "status": it.UPLOADS_FOLDER_NOT_SEEN, "message": "no la encuentra"})
    r = uc.run_upload_checks(db_conn, iid)
    c = next(c for c in r["checks"] if c["id"] == "qbittorrent")
    assert (c["status"], c["label"], c["message"]) == (
        "skip", "qBittorrent no ve la carpeta de subidas", "no la encuentra")
    assert r["ready"] is True

    # A single file linked with a symlink is seeded from the library: nothing to warn about.
    from emuwarez_uploadrr.services import upload_folder
    monkeypatch.setattr(upload_folder, "check_link",
                        lambda file, **k: {"ok": True, "tipo": "simbólico", "error": None, "root": "/subidas"})
    r = uc.run_upload_checks(db_conn, iid)
    assert next(c for c in r["checks"] if c["id"] == "qbittorrent")["status"] == "ok"


def _entorno_listo(db_conn, tmp_path, monkeypatch, probar):
    """A file and an environment where everything before the trackers passes; `probar` answers each tracker's probe."""
    from emuwarez_uploadrr.services.settings import set_setting
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    (tmp_path / "tmp").mkdir()
    set_setting(db_conn, "qbit.url", "http://localhost:8080")
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(it, "test_qbit_connection", lambda **k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(it, "test_emuwarez_connection", probar)
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})
    return _movie_with_path(db_conn, str(f))


def test_una_subida_a_otro_tracker_comprueba_ese_tracker_y_no_emuwarez(db_conn, tmp_path, monkeypatch):
    """Solo N.O.B.S elegido: se prueba N.O.B.S (con su contador) y eMuwarez, caído o no, ni se pregunta."""
    probados = []

    def probar(**k):
        probados.append(k["tracker"])
        return {"ok": True, "message": "ok"}
    iid = _entorno_listo(db_conn, tmp_path, monkeypatch, probar)
    r = uc.run_upload_checks(db_conn, iid, tracker="nobs")
    por_id = {c["id"]: c for c in r["checks"]}
    assert probados == ["nobs"] and "emuwarez" not in por_id
    assert por_id["tracker_nobs"]["status"] == "ok" and "N.O.B.S" in por_id["tracker_nobs"]["label"]
    assert r["ready"] is True


def test_cada_destino_tiene_su_comprobacion_y_un_fallo_no_salta_las_demas(db_conn, tmp_path, monkeypatch):
    """eMuwarez first, like the queue; a wrong N.O.B.S key fails its own check with «Ir a…» and the next one is still asked."""
    probados = []

    def probar(**k):
        probados.append(k["tracker"])
        assert k["enforce_rate_limit"] is False
        if k["tracker"] == "nobs":
            return {"ok": False, "status": "invalid_key", "message": "N.O.B.S no acepta la API key"}
        return {"ok": True, "message": "ok"}
    iid = _entorno_listo(db_conn, tmp_path, monkeypatch, probar)
    r = uc.run_upload_checks(db_conn, iid, destinos=["nobs", "mnv", "emu", "nobs", "desconocido"])
    assert probados == ["emu", "nobs", "mnv"]
    ids = [c["id"] for c in r["checks"]]
    assert ids[-3:] == ["emuwarez", "tracker_nobs", "tracker_mnv"]
    nobs = {c["id"]: c for c in r["checks"]}["tracker_nobs"]
    assert nobs["status"] == "fail" and nobs["fix"] == "api_key" and "N.O.B.S" in nobs["label"]
    assert r["ready"] is False


def test_un_limite_de_llamadas_no_es_una_clave_mala(db_conn, tmp_path, monkeypatch):
    """rate_limited: the tracker is busy and the upload waits its turn, so it warns (yellow) without blocking or
    offering to change the key."""
    iid = _entorno_listo(db_conn, tmp_path, monkeypatch,
                         lambda **k: {"ok": False, "status": "rate_limited", "message": "Espera 40 s."})
    r = uc.run_upload_checks(db_conn, iid, destinos=["emu"])
    emu = {c["id"]: c for c in r["checks"]}["emuwarez"]
    assert emu["status"] == "skip" and "fix" not in emu and emu["message"] == (
        "Espera 40 s. La subida esperará su turno; la API key no se ha podido probar.")
    assert r["ready"] is True


def test_emuwarez_check_does_not_enforce_rate_limit(db_conn, tmp_path, monkeypatch):
    """Regression: two uploads (manual or automático) queued within the same
    minute must not make the second one's "eMuwarez disponible" check fail
    with the 1/minute "Probar conexión" throttle — that throttle exists for
    the user-facing Settings button, not for this automated precondition."""
    from emuwarez_uploadrr.services.settings import set_setting
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    (tmp_path / "tmp").mkdir()
    set_setting(db_conn, "qbit.url", "http://localhost:8080")
    set_setting(db_conn, "uploadrr.path", str(tmp_path))

    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(it, "test_qbit_connection", lambda **k: {"ok": True, "message": "ok"})
    calls = []

    def _spy(**kwargs):
        calls.append(kwargs)
        return {"ok": True, "message": "ok"}
    monkeypatch.setattr(it, "test_emuwarez_connection", _spy)
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})

    iid = _movie_with_path(db_conn, str(f))
    uc.run_upload_checks(db_conn, iid)
    assert len(calls) == 1
    assert calls[0].get("enforce_rate_limit") is False


def test_skips_unconfigured_qbit(db_conn, tmp_path, monkeypatch):
    """qBittorrent not configured → yellow 'skip', non-blocking: the upload
    is still ready."""
    from emuwarez_uploadrr.services.settings import set_setting
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x" * 2048)
    (tmp_path / "tmp").mkdir()  # Uploadrr stages output under <path>/tmp, not the root
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    # qbit.url intentionally not set → qbittorrent skip
    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(it, "test_emuwarez_connection", lambda **k: {"ok": True, "message": "ok"})
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})

    iid = _movie_with_path(db_conn, str(f))
    r = uc.run_upload_checks(db_conn, iid)
    by_id = {c["id"]: c for c in r["checks"]}
    assert by_id["qbittorrent"]["status"] == "skip"
    assert r["ready"] is True  # skips don't block


def test_stops_at_qbit_before_emuwarez(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.settings import set_setting
    f = tmp_path / "m.mkv"; f.write_bytes(b"x" * 2048)
    (tmp_path / "tmp").mkdir()  # Uploadrr stages output under <path>/tmp, not the root
    set_setting(db_conn, "qbit.url", "http://localhost:8080")   # configured → qbit runs
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(it, "test_qbit_connection", lambda **k: {"ok": False, "message": "caído"})
    # eMuwarez must NOT be reached — make it explode if called.
    monkeypatch.setattr(it, "test_emuwarez_connection", lambda **k: (_ for _ in ()).throw(AssertionError("no debe llamarse")))

    iid = _movie_with_path(db_conn, str(f))
    r = uc.run_upload_checks(db_conn, iid)
    ids = [c["id"] for c in r["checks"]]
    assert ids[-1] == "qbittorrent" and r["checks"][-1]["status"] == "fail"
    assert "emuwarez" not in ids
    assert r["ready"] is False


# ---------------------------------------------------------------------------
# Castilian: present in the audio OR in the subtitles
# ---------------------------------------------------------------------------

def _spanish_check(conn, item_id):
    return next(c for c in uc.run_upload_checks(conn, item_id)["checks"] if c["id"] == "spanish")


def test_castilian_audio_needs_no_subtitles(db_conn, tmp_path):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages="spa", subtitle_languages=None)
    assert _spanish_check(db_conn, iid)["status"] == "ok"


def test_castilian_subtitles_are_enough_without_castilian_audio(db_conn, tmp_path):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages="eng", subtitle_languages="spa / eng")
    assert _spanish_check(db_conn, iid)["status"] == "ok"


def test_blocked_when_neither_audio_nor_subtitles_are_castilian(db_conn, tmp_path):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages="eng", subtitle_languages="eng")
    r = uc.run_upload_checks(db_conn, iid)
    assert r["ready"] is False
    check = next(c for c in r["checks"] if c["id"] == "spanish")
    assert check["status"] == "fail"
    # Says what it actually found, so it's obvious what to fix.
    assert "eng" in check["message"]


def test_latin_only_audio_without_spanish_subtitles_is_blocked(db_conn, tmp_path):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages="es-419", subtitle_languages="eng")
    assert _spanish_check(db_conn, iid)["status"] == "fail"


def test_latin_subtitles_are_enough_without_castilian_audio(db_conn, tmp_path):
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages="es-419", subtitle_languages="es-419")
    assert _spanish_check(db_conn, iid)["status"] == "ok"


def test_latin_audio_the_library_has_as_spa_is_read_from_the_file(db_conn, tmp_path, monkeypatch):
    """Radarr reports an es-419 track as "spa": the file's own read tells it is Latin American. Latin American audio
    is not Castilian; Latin American subtitles still count for eMuwarez."""
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "LAT / ENG", "subtitle_languages": "ENG"})
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages="spa / eng", subtitle_languages="eng")
    check = _spanish_check(db_conn, iid)
    assert check["status"] == "fail" and "LAT" in check["message"]
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "ENG", "subtitle_languages": "LAT / ENG"})
    media_info_service.forget_summaries()
    assert _spanish_check(db_conn, iid)["status"] == "ok"


def test_an_iso_without_stored_languages_reads_its_main_title(db_conn, tmp_path, monkeypatch):
    """Radarr can't see an ISO's tracks: the check reads them with libbluray and keeps them in memory."""
    from emuwarez_uploadrr.services import media_info_service
    monkeypatch.setattr(media_info_service, "read_media_info_summary",
                        lambda p: {"audio_languages": "ESP / ENG", "subtitle_languages": None})
    f = tmp_path / "peli.iso"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages=None, subtitle_languages=None, source="Full BluRay")
    assert _spanish_check(db_conn, iid)["status"] == "ok"
    assert db_conn.execute("SELECT audio_languages FROM library_items WHERE id = ?", (iid,)).fetchone()[0] is None


def test_unknown_languages_block_instead_of_passing(db_conn, tmp_path):
    """"We never read this file" is not evidence that it meets the rule."""
    f = tmp_path / "peli.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), audio_languages=None, subtitle_languages=None)
    assert _spanish_check(db_conn, iid)["status"] == "fail"


def test_the_rule_is_the_same_for_a_single_episode(db_conn, tmp_path):
    f = tmp_path / "cap.mkv"; f.write_bytes(b"x")
    db_conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status,
            nomenclature_status, path, size_bytes, audio_languages, subtitle_languages, updated_at)
           VALUES ('episode', 'Serie S01E01', 'Disponible', 'Sin petición', 'N/A', ?, 100,
                   'spa', NULL, CURRENT_TIMESTAMP)""",
        (str(f),),
    )
    db_conn.commit()
    iid = db_conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]
    assert _spanish_check(db_conn, iid)["status"] == "ok"


# ---------------------------------------------------------------------------
# Reparto en dos grupos: lo del elemento va una vez por elemento, lo del
# entorno una sola vez para toda la tanda
# ---------------------------------------------------------------------------

def test_content_scope_only_runs_the_per_item_checks(db_conn, tmp_path):
    """Con 30 capítulos elegidos, estas sí van 30 veces: dependen del fichero."""
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f))
    r = uc.run_upload_checks(db_conn, iid, scope="content")
    ids = {c["id"] for c in r["checks"]}
    assert ids <= set(uc.CONTENT_CHECK_IDS), ids
    assert not (ids & set(uc.ENVIRONMENT_CHECK_IDS))


def test_environment_scope_never_touches_the_item(db_conn, tmp_path):
    """Y estas van una sola vez: preguntarle a eMuwarez 30 veces si está vivo
    no aporta nada y multiplica por 30 la espera. Con un item_id que no existe
    tienen que salir igual, porque no dependen de él."""
    r = uc.run_upload_checks(db_conn, 999999, scope="environment")
    ids = {c["id"] for c in r["checks"]}
    assert ids <= set(uc.ENVIRONMENT_CHECK_IDS), ids
    assert not (ids & set(uc.CONTENT_CHECK_IDS))
    # Y no se cuela el "Elemento no encontrado" del camino normal.
    assert not any(c.get("message") == "Elemento no encontrado" for c in r["checks"])


def test_the_two_scopes_together_cover_exactly_the_full_run(db_conn, tmp_path, monkeypatch):
    """Partir no puede perder ni duplicar comprobaciones: contenido + entorno
    tiene que dar lo mismo que la pasada completa de siempre."""
    from emuwarez_uploadrr.services import uploadrr_contract as ctr
    monkeypatch.setattr(ctr, "DEFAULT_UPLOADRR_PATH", str(tmp_path))
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})
    (tmp_path / "tmp").mkdir()
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f))

    full = [c["id"] for c in uc.run_upload_checks(db_conn, iid)["checks"]]
    content = [c["id"] for c in uc.run_upload_checks(db_conn, iid, scope="content")["checks"]]
    env = [c["id"] for c in uc.run_upload_checks(db_conn, iid, scope="environment")["checks"]]
    assert content + env == full


def test_a_failed_content_check_is_not_ready(db_conn, tmp_path):
    """Lo que hace que al pulsar Subir se avise de qué elemento no puede ir."""
    iid = _movie_with_path(db_conn, str(tmp_path / "no-existe" / "movie.mkv"))
    r = uc.run_upload_checks(db_conn, iid, scope="content")
    assert r["ready"] is False
    assert any(c["status"] == "fail" for c in r["checks"])


def test_qui_alone_counts_as_configured_qbit(db_conn, tmp_path, monkeypatch):
    """Con solo el proxy de qui, qBittorrent se comprueba en vez de omitirse."""
    from emuwarez_uploadrr.services.settings import set_setting
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x" * 2048)
    (tmp_path / "tmp").mkdir()
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    set_setting(db_conn, "qbit.qui_proxy_url", "http://qui:7476/proxy/clave")
    import emuwarez_uploadrr.services.integration_tests as it
    monkeypatch.setattr(it, "test_qbit_connection", lambda **k: {"ok": True, "message": "ok"})
    monkeypatch.setattr(it, "test_emuwarez_connection", lambda **k: {"ok": True, "message": "ok"})
    import emuwarez_uploadrr.services.image_hosts as ih
    monkeypatch.setattr(ih, "test_image_host", lambda hid, key=None, **k: {"ok": True})

    r = uc.run_upload_checks(db_conn, _movie_with_path(db_conn, str(f)))
    assert {c["id"]: c for c in r["checks"]}["qbittorrent"]["status"] != "skip"


# ---------------------------------------------------------------------------
# El tipo de la copia: sin un `-t` que eMuwarez conozca no se sube (iría con el tipo 0)
# ---------------------------------------------------------------------------

def _tipo(r):
    return next(c for c in r["checks"] if c["id"] == "tipo")


def _propuesta(conn, item_id, source):
    conn.execute("INSERT INTO nomenclature_proposals (library_item_id, status, source) VALUES (?, 'draft', ?)",
                 (item_id, source))
    conn.commit()


@pytest.mark.parametrize("source, cual", [(None, "sin Source"), ("DVD", "Source «DVD»")])
def test_sin_tipo_conocido_bloquea_y_dice_donde_elegirlo(db_conn, tmp_path, source, cual):
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source=source)
    r = uc.run_upload_checks(db_conn, iid)
    assert r["ready"] is False and r["checks"][-1]["id"] == "tipo"  # se para aquí: ni qBittorrent ni eMuwarez
    assert _tipo(r) == {"id": "tipo", "label": "No se sabe el tipo de la copia", "status": "fail",
                        "message": f"No se sabe el tipo de esta copia ({cual}): elígelo en el resumen"}
    contenido = uc.run_upload_checks(db_conn, iid, scope="content")
    assert _tipo(contenido)["message"].endswith(": elige su Source en el asistente de subida")


def test_el_tipo_sale_del_source_de_la_propuesta_guardada(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source=None)
    _propuesta(db_conn, iid, "BDRemux")
    assert _tipo(uc.run_upload_checks(db_conn, iid, scope="content"))["status"] == "ok"


def test_sin_propuesta_vale_el_source_que_se_deducira_del_nombre(db_conn, tmp_path):
    f = tmp_path / "Peli.2020.1080p.WEB-DL.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source=None)
    assert _tipo(uc.run_upload_checks(db_conn, iid, scope="content"))["status"] == "ok"


def test_el_source_elegido_en_el_asistente_desbloquea(db_conn, tmp_path):
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source=None)
    r = uc.run_upload_checks(db_conn, iid, scope="content", ajustes={"source": "BluRay"})
    assert (_tipo(r)["status"], _tipo(r)["message"], r["ready"]) == ("ok", "BluRay", True)


def test_an_empty_source_in_the_wizard_is_not_replaced_by_a_deduced_one(db_conn, tmp_path):
    """The release name goes without a Source: vouching for the type of the file or of a saved proposal would lie."""
    f = tmp_path / "Peli.2020.1080p.BDRemux.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source="BDRemux")
    _propuesta(db_conn, iid, "BDRemux")
    assert _tipo(uc.run_upload_checks(db_conn, iid, scope="content"))["status"] == "ok"
    r = uc.run_upload_checks(db_conn, iid, ajustes={"source": ""})
    assert r["ready"] is False
    assert _tipo(r)["message"] == "No se sabe el tipo de esta copia (sin Source): elígelo en el resumen"


@pytest.mark.parametrize("tracker, nombre", [("nobs", "N.O.B.S"), ("mnv", "Milnueve")])
def test_una_copia_sd_pasa_en_un_tracker_sin_ese_tipo_y_dice_como_va(db_conn, tmp_path, tracker, nombre):
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source="SD")
    assert _tipo(uc.run_upload_checks(db_conn, iid, scope="content"))["message"] == "SD"  # eMuwarez sí lo tiene
    tipo = _tipo(uc.run_upload_checks(db_conn, iid, scope="content", tracker=tracker))
    assert (tipo["status"], tipo["message"]) == ("ok", f"SD (en {nombre} va como «Encode»)")


@pytest.mark.parametrize("tracker, nombre", [("nobs", "N.O.B.S"), ("mnv", "Milnueve")])
def test_un_tipo_que_el_tracker_no_tiene_ni_sustituye_bloquea(db_conn, tmp_path, tracker, nombre, monkeypatch):
    from emuwarez_uploadrr.integrations import emu
    monkeypatch.setattr(emu, "tiene_tipo", lambda t, tipo: t == "EMU" or tipo != "hdtv")
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source="HDTV")
    assert _tipo(uc.run_upload_checks(db_conn, iid, scope="content"))["status"] == "ok"  # eMuwarez sí lo tiene
    r = uc.run_upload_checks(db_conn, iid, scope="content", tracker=tracker)
    assert r["ready"] is False
    assert _tipo(r) == {"id": "tipo", "label": f"{nombre} no tiene este tipo", "status": "fail",
                        "message": f"{nombre} no tiene el tipo «HDTV»: esta copia no se puede subir ahí"}
    assert _tipo(uc.run_upload_checks(db_conn, iid, scope="content", tracker=tracker,
                                      ajustes={"source": "WEB-DL"}))["status"] == "ok"


@pytest.mark.parametrize("source", ["", None, "WEB-DL", "BluRay", "DVD", "Full BluRay"])
def test_la_comprobacion_y_el_comando_dicen_lo_mismo(db_conn, tmp_path, source):
    """Pasa si y solo si el comando lleva `-t`: los dos leen el formato de la misma propuesta."""
    from emuwarez_uploadrr.services.nomenclature import get_latest_nomenclature_proposal
    from emuwarez_uploadrr.services.upload_preflight import build_uploadrr_command_preview
    f = tmp_path / "movie.mkv"; f.write_bytes(b"x")
    iid = _movie_with_path(db_conn, str(f), source=None)
    _propuesta(db_conn, iid, source)
    item = dict(db_conn.execute("SELECT * FROM library_items WHERE id = ?", (iid,)).fetchone())
    comando = build_uploadrr_command_preview(item, get_latest_nomenclature_proposal(iid, conn=db_conn), conn=db_conn)
    pasa = _tipo(uc.run_upload_checks(db_conn, iid, scope="content"))["status"] == "ok"
    assert pasa == ("-t" in comando["command_args"])


@pytest.mark.parametrize("plan_source, ajustes, estado", [
    (None, None, "fail"), ("WEB-DL", None, "ok"), ("BluRay", {"source": "BluRay"}, "ok")])
def test_un_pack_toma_el_tipo_de_su_plan(db_conn, tmp_path, monkeypatch, plan_source, ajustes, estado):
    from emuwarez_uploadrr.services import season_pack
    cap = tmp_path / "S01E01.mkv"; cap.write_bytes(b"x")
    vistos = []

    def plan(item_id, **kw):
        vistos.append(kw.get("source_override"))
        return {"status": "valid", "errors": [], "episodes": [{"source_path": str(cap), "episode_number": 1}],
                "pack_folder": str(tmp_path), "source": plan_source}

    monkeypatch.setattr(season_pack, "build_season_pack_plan", plan)
    db_conn.execute("""INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
                       season_number, updated_at)
                       VALUES ('season', 'Serie - Temporada 1', 'Disponible', '', 'N/A', 1, CURRENT_TIMESTAMP)""")
    db_conn.commit()
    iid = db_conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]
    r = uc.run_upload_checks(db_conn, iid, scope="content", **({"ajustes": ajustes} if ajustes else {}))
    assert _tipo(r)["status"] == estado
    assert vistos == [(ajustes or {}).get("source")]  # el Source elegido llega al plan, del que sale el `-t`


@pytest.mark.parametrize("nombre, estado", [("movie.avi", "fail"), ("movie.iso", "ok"), ("movie.m2ts", "fail"),
                                            ("movie.mkv", "ok"), ("movie.mp4", "ok"), ("movie.ts", "ok")])
def test_solo_se_sube_lo_que_sube_uploadrr(db_conn, tmp_path, nombre, estado):
    f = tmp_path / nombre
    f.write_bytes(b"x" * 2048)
    r = uc.run_upload_checks(db_conn, _movie_with_path(db_conn, str(f)), scope="content")
    formato = next(c for c in r["checks"] if c["id"] == "formato")
    assert formato["status"] == estado and r["ready"] is (estado == "ok")
    if estado == "fail":
        assert formato["message"].startswith(f"Es un {f.suffix[1:].upper()}: Uploadrr solo sube MKV, MP4 y TS.")


def test_un_pack_con_un_capitulo_en_otro_formato_no_se_sube(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import season_pack
    caps = [tmp_path / "S01E01.mkv", tmp_path / "S01E02.avi"]
    for cap in caps:
        cap.write_bytes(b"x")
    monkeypatch.setattr(season_pack, "build_season_pack_plan", lambda item_id, **kw: {
        "status": "valid", "errors": [], "pack_folder": str(tmp_path), "source": "WEB-DL",
        "episodes": [{"source_path": str(c), "episode_number": n} for n, c in enumerate(caps, 1)]})
    db_conn.execute("""INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
                       season_number, updated_at)
                       VALUES ('season', 'Serie - Temporada 1', 'Disponible', '', 'N/A', 1, CURRENT_TIMESTAMP)""")
    db_conn.commit()
    iid = db_conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]
    r = uc.run_upload_checks(db_conn, iid, scope="content")
    formato = next(c for c in r["checks"] if c["id"] == "formato")
    assert formato["status"] == "fail" and r["ready"] is False
    assert formato["message"].startswith("Capítulo 2: Es un AVI: Uploadrr solo sube MKV, MP4 y TS.")


def test_an_iso_is_not_uploaded_inside_a_pack(db_conn, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import season_pack
    caps = [tmp_path / "S01E01.mkv", tmp_path / "S01E02.iso"]
    for cap in caps:
        cap.write_bytes(b"x")
    monkeypatch.setattr(season_pack, "build_season_pack_plan", lambda item_id, **kw: {
        "status": "valid", "errors": [], "pack_folder": str(tmp_path), "source": "WEB-DL",
        "episodes": [{"source_path": str(c), "episode_number": n} for n, c in enumerate(caps, 1)]})
    db_conn.execute("""INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status,
                       season_number, updated_at)
                       VALUES ('season', 'Serie - Temporada 1', 'Disponible', '', 'N/A', 1, CURRENT_TIMESTAMP)""")
    db_conn.commit()
    iid = db_conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]
    formato = next(c for c in uc.run_upload_checks(db_conn, iid, scope="content")["checks"] if c["id"] == "formato")
    assert formato["status"] == "fail"
    assert formato["message"] == "Capítulo 2: Es un ISO: una imagen de disco se sube sola, no dentro de un pack."


def test_un_enlace_simbolico_en_la_carpeta_de_subidas_avisa_sin_bloquear(db_conn, tmp_path, monkeypatch):
    """Carpeta de subidas en otro disco: el enlace sale simbólico y Uploadrr lo resuelve (nombre de la biblioteca)."""
    import os
    from emuwarez_uploadrr.services import upload_folder

    def simbolico(origen, destino):
        os.symlink(origen, destino)
        return "simbólico"
    monkeypatch.setattr(upload_folder, "_link", simbolico)
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f))

    r = uc.run_upload_checks(db_conn, iid, scope="content")

    check = next(c for c in r["checks"] if c["id"] == "carpeta_subida")
    assert check["status"] == "skip"
    assert "(enlace simbólico)" in check["message"] and "otro disco" in check["message"]
    assert check["link"] == "symbolic"
    assert "nombre de la biblioteca" in check["message"] and "UPLOADRR_UPLOADS_DIR" in check["message"]
    assert [c["id"] for c in r["checks"]][-1] == "tipo"           # sigue con las demás


def test_la_carpeta_de_subidas_que_abarca_la_biblioteca_bloquea(db_conn, tmp_path, monkeypatch):
    """Con UPLOADRR_UPLOADS_DIR igual a la ruta permitida, el original se tomaría por un enlace y se renombraría."""
    from emuwarez_uploadrr.services import upload_folder, uploadrr_contract
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path))
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    (tmp_path / "media").mkdir()
    f = tmp_path / "media" / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f))

    r = uc.run_upload_checks(db_conn, iid, scope="content")

    assert r["checks"][-1]["id"] == "carpeta_subida" and r["checks"][-1]["status"] == "fail"
    assert "UPLOADRR_UPLOADS_DIR" in r["checks"][-1]["message"]


def test_image_hosts_check_only_counts_the_ones_the_tracker_allows(db_conn, tmp_path, monkeypatch):
    """OnlyEncodes+ refuses PixHost: Uploadrr rehosts to an allowed one (yours, then imgbox), so that one must answer."""
    from emuwarez_uploadrr.services.settings import set_setting
    import emuwarez_uploadrr.services.image_hosts as ih
    (tmp_path / "tmp").mkdir()
    set_setting(db_conn, "uploadrr.path", str(tmp_path))
    ih.set_config(db_conn, ["pixhost"])
    probados = []

    def responde(hid, key=None, **k):
        probados.append(hid)
        return {"ok": hid in ok}

    monkeypatch.setattr(ih, "test_image_host", responde)
    ok = {"pixhost"}
    r = uc.run_upload_checks(db_conn, 1, scope="environment", tracker="oe")
    hosts = {c["id"]: c for c in r["checks"]}["imghosts"]
    assert hosts["status"] == "fail" and probados == ["imgbox"]
    ok = {"imgbox"}
    r = uc.run_upload_checks(db_conn, 1, scope="environment", tracker="oe")
    assert {c["id"]: c for c in r["checks"]}["imghosts"]["status"] == "ok"
    # Another tracker takes any host: PixHost answering is enough.
    ok = {"pixhost"}
    r = uc.run_upload_checks(db_conn, 1, scope="environment", tracker="nobs")
    assert {c["id"]: c for c in r["checks"]}["imghosts"]["status"] == "ok"


def test_la_comprobacion_dice_la_carpeta_de_subidas_del_disco_del_archivo(db_conn, tmp_path, monkeypatch):
    """With an extra uploads folder on the file's disk (UPLOADRR_EXTRA_UPLOADS_DIRS), the check names that folder
    and its hard link, not the main folder's symlink."""
    import errno
    import os
    from emuwarez_uploadrr.services import upload_folder, uploadrr_contract
    disk_b = tmp_path / "disk_b"
    (disk_b / "movies").mkdir(parents=True)
    (disk_b / "uploads").mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "disk_a" / "uploads"))
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(disk_b / "uploads")])
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])
    real_link = os.link

    def link(source, target, *a, **k):
        if str(source).startswith(str(disk_b)) != str(target).startswith(str(disk_b)):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_link(source, target, *a, **k)
    monkeypatch.setattr(os, "link", link)
    f = disk_b / "movies" / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f))

    r = uc.run_upload_checks(db_conn, iid, scope="content")

    check = next(c for c in r["checks"] if c["id"] == "carpeta_subida")
    assert check["status"] == "ok" and check["link"] == "hard"
    assert check["message"] == f"{disk_b / 'uploads'} (enlace duro)"


def test_un_bdremux_con_parametros_de_x264_avisa_con_ir_a_source_sin_bloquear(db_conn, tmp_path, monkeypatch):
    """Concrete Source notice in the checks: the reason and a «source» fix, as a yellow check. Another Source doesn't
    even read MediaInfo for it."""
    from emuwarez_uploadrr.services import media_info_service
    leidos = []

    def lee(path):
        leidos.append(path)
        return "x264"
    monkeypatch.setattr(media_info_service, "read_encoder", lee)
    f = tmp_path / "movie.mkv"
    f.write_bytes(b"x" * 2048)
    iid = _movie_with_path(db_conn, str(f), source="BDRemux")
    r = uc.run_upload_checks(db_conn, iid, scope="content")
    source = {c["id"]: c for c in r["checks"]}["source"]
    assert source["status"] == "skip" and source["fix"] == "source"
    assert "BDRemux" in source["message"] and "x264" in source["message"]
    assert r["ready"] is True
    otra = _movie_with_path(db_conn, str(f), source="BluRay")
    leidos.clear()
    assert "source" not in {c["id"] for c in uc.run_upload_checks(db_conn, otra, scope="content")["checks"]}
    assert leidos == []
