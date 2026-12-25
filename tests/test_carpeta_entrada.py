"""Intake folder: a manual folder marked as one is watched by a task; a file that stopped changing is scanned, identified
and checked, and announced as ready to upload; with «Subir sola» (beta) it is queued only when nothing could be wrong.
TMDb, MediaInfo, the checks, the catalog and the queue are fakes."""
from __future__ import annotations

import json
import os
import time
from types import SimpleNamespace

import pytest

from emuwarez_uploadrr.database import connect, init_db
from emuwarez_uploadrr.integrations import tmdb
from emuwarez_uploadrr.services import (batches, emu_catalog, intake_folder, media_info_service, scheduler,
                                        source_assistant, upload_checks)
from emuwarez_uploadrr.services.instances import add_instance, get_instance, remove_instance
from emuwarez_uploadrr.services.library import carpeta
from emuwarez_uploadrr.services.notification_center import list_notifications
from emuwarez_uploadrr.services.settings import get_setting_raw, set_setting_canonical

pytestmark = pytest.mark.usefixtures("emu_key")

MEDIA = {"video_codec": "H.264", "audio_codec": "EAC3", "audio_languages": "ESP / ENG", "subtitle_languages": "ESP"}
CON_ID = "Oppenheimer (2023) {tmdb-872585}/Oppenheimer.2023.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv"
SIN_ID = "Oppenheimer.2023.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv"
VERDE = {"ready": True, "checks": [{"id": "x", "status": "ok"}], "avisos": []}
_REAL_CHECKS = upload_checks.run_upload_checks   # before any fixture fakes it
_REAL_BATCH = batches.enqueue_batch


@pytest.fixture(autouse=True)
def _limpio():
    intake_folder._OBSERVED.clear()
    yield
    intake_folder._OBSERVED.clear()


@pytest.fixture
def falsos(monkeypatch):
    """The fakes, and what they were asked: `checks`/`catalogo` decide the answers, `encolados` records the queue."""
    estado = {"checks": dict(VERDE), "entorno": dict(VERDE), "catalogo": {"available": True, "conclusion": None},
              "encolados": [], "campos": {"fields": {"tag": "GRUPO"}}, "reintento_de": None,
              "empieza_y_falla": False}
    monkeypatch.setattr(media_info_service, "read_media_info_summary", lambda ruta: dict(MEDIA))
    monkeypatch.setattr(carpeta, "PAUSA_ENTRE_TITULOS", 0)
    monkeypatch.setattr(tmdb, "search", lambda kind, q, **_: [
        {"id": 872585, "title": "Oppenheimer", "original_title": "Oppenheimer", "release_date": "2023-07-19"}])
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "title": "Oppenheimer", "original_title": "Oppenheimer", "release_date": "2023-07-19",
        "imdb_id": "tt15398776", "poster_path": "/p.jpg"})
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, *, scope="all", **_: dict(
        estado["entorno"] if scope == "environment" else estado["checks"]))
    monkeypatch.setattr(emu_catalog, "get_item_comparison", lambda conn, item_id, **_: dict(estado["catalogo"]))
    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields",
                        lambda item_id, conn=None, tag_override=None: {**estado["campos"], "tag_override": tag_override})

    def encolar(conn, entries, tracker_ids, **kw):
        estado["encolados"].append((entries, list(tracker_ids), kw))
        # The queue's own rows, as enqueue_batch writes them (linked to an earlier failed job of the item, if any).
        ids = [conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status, lote_id, "
                            "retry_of_job_id) VALUES (?, 'x', 'x', ?, 'queued', ?, ?)",
                            (entries[0]["item_id"], t, kw.get("batch_id"), estado["reintento_de"])
                            ).lastrowid for t in tracker_ids]
        if estado["empieza_y_falla"]:   # a worker took it and it failed before the notice
            conn.execute("UPDATE upload_jobs SET status = 'failed', started_at = CURRENT_TIMESTAMP")
        conn.commit()
        return {"lote_id": kw.get("batch_id") or "x", "encolados": len(tracker_ids), "saltados": 0,
                "resultados": [{"item_id": entries[0]["item_id"], "tracker": t, "status": "queued", "job_id": i,
                                "errors": []} for t, i in zip(tracker_ids, ids)]}

    monkeypatch.setattr(batches, "enqueue_batch", encolar)
    return estado


@pytest.fixture
def raiz(tmp_path):
    """The intake folder, mounted: it holds something that isn't a video (a fully empty one looks unmounted)."""
    r = tmp_path / "entrada"
    r.mkdir()
    (r / "leeme.txt").write_text("x")
    return r


@pytest.fixture
def conn(isolated_db, raiz):
    c = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(c)
    set_setting_canonical(c, "tmdb.api_key", "clave-tmdb")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def instancia(conn, raiz):
    return get_instance(conn, add_instance(conn, "carpeta", "Entrada", str(raiz), ""))


@pytest.fixture
def earlier_intake_clock(monkeypatch):
    # A filesystem can round ctime down to a tick before time.time(). Give the baseline
    # a distinct instant while keeping the real entry timestamps and comparison.
    before = time.time() - 60
    monkeypatch.setattr(intake_folder, "time", SimpleNamespace(time=lambda: before))


def _dejar(raiz, rel, n=10):
    f = raiz / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x" * n)
    return f


def _activar(conn, instancia, **reglas):
    """Turns it on and runs the first check, which records what the folder holds then (nothing, in most tests)."""
    guardadas = intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], **reglas})
    intake_folder.watch_intake_folders(conn)
    return guardadas


def _vigilar(conn):
    return intake_folder.watch_intake_folders(conn)


def _avisos(conn):
    return [n for n in list_notifications(conn, limit=50) if n["event_type"] == "intake_ready"]


def _intentar_tomar_las_reglas(esperas):
    """From another thread: whether the rules' lock was free. Released at once, so a failing test doesn't keep it."""
    got = intake_folder._RULES.acquire(timeout=0.2)
    esperas.append(got)
    if got:
        intake_folder._RULES.release()


def _marca(conn, rel_contiene):
    fila = next(r for r in conn.execute("SELECT * FROM library_items WHERE item_type = 'movie'")
                if rel_contiene in r["path"])
    return json.loads(fila["raw_json"]).get("entrada")


def test_un_fichero_se_toma_cuando_no_cambia_en_dos_vistazos(conn, raiz, instancia, falsos):
    _activar(conn, instancia)
    f = _dejar(raiz, CON_ID, 10)
    assert _vigilar(conn)[0] == "completed" and _avisos(conn) == []      # first look: only noted
    f.write_bytes(b"x" * 20)                                              # still being copied
    _vigilar(conn)
    assert _avisos(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 0   # not even scanned
    estado, resumen, _ = _vigilar(conn)                                   # same size and mtime twice: taken
    assert estado == "completed" and "1 nuevos (1 listos" in resumen
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "Listo para subir" and aviso["content_title"] == "Oppenheimer"
    assert aviso["link"].startswith("/subir/") and "eMuwarez" in aviso["body"]
    assert _marca(conn, "Oppenheimer")["estado"] == "listo"
    assert falsos["encolados"] == []   # «Subir sola» is off by default
    # Nothing new: no second notice, not after a scan either (the mark survives it).
    from emuwarez_uploadrr.services import library
    library.sync_instance(conn, get_instance(conn, instancia.id))
    _vigilar(conn)
    assert len(_avisos(conn)) == 1


def test_videos_retenidos_en_el_escaneo_no_paran_la_comprobacion(conn, raiz, instancia, falsos, monkeypatch):
    """A scan that holds back videos it can't see (library.RemovalsHeld, for the user to confirm in Instancias) did
    scan the rest: a new file is still announced."""
    from emuwarez_uploadrr.services import library
    real = library.sync_instance_con_candado

    def con_retenidos(c, instance_id, *a):
        real(c, instance_id, *a)
        raise library.RemovalsHeld("retenidos", 0, 1, 1)

    monkeypatch.setattr(library, "sync_instance_con_candado", con_retenidos)
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    estado, resumen, _ = _vigilar(conn)
    assert estado == "completed" and "1 nuevos (1 listos" in resumen
    assert len(_avisos(conn)) == 1


@pytest.mark.parametrize("todo_fuera", [True, False])
def test_lo_que_vuelve_tras_activarla_con_el_disco_fuera_no_es_nuevo(conn, raiz, instancia, falsos, tmp_path, todo_fuera):
    """Turned on while the storage of videos the library has is out (a pool: same root): they come back later and are
    not new, nor is one the library never saw. With none to be seen, what was there is still to be recorded."""
    from emuwarez_uploadrr.services import library
    dentro = "Pack/" + SIN_ID
    f = _dejar(raiz, dentro)
    if not todo_fuera:
        _dejar(raiz, "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv")
    library.sync_instance(conn, instancia)
    if todo_fuera:
        _dejar(raiz, "Pack/Arrival.2016.1080p.WEB-DL.H.264-GRUPO.mkv")
    conn.execute("UPDATE library_items SET raw_json = json_set(raw_json, '$.file_id[0]', 1) WHERE path = ?", (str(f),))
    conn.commit()
    os.rename(raiz / "Pack", tmp_path / "fuera")
    _activar(conn, instancia, auto_upload=True)
    _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is todo_fuera
    os.rename(tmp_path / "fuera", raiz / "Pack")
    for _ in range(4):
        _vigilar(conn)
    assert _avisos(conn) == [] and falsos["encolados"] == []
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False
    # What arrives from then on is announced.
    _dejar(raiz, CON_ID)
    for _ in range(3):
        _vigilar(conn)
    assert len(_avisos(conn)) == 1


def _con_el_disco_fuera(conn, raiz, instancia, tmp_path, todo_fuera):
    """A video the library holds (Faltante) because its storage is out; with `todo_fuera`, the only one it has."""
    from emuwarez_uploadrr.models import LocalStatus
    from emuwarez_uploadrr.services import library
    f = _dejar(raiz, "Pack/" + SIN_ID)
    if not todo_fuera:
        _dejar(raiz, "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv")
    library.sync_instance(conn, instancia)
    conn.execute("UPDATE library_items SET raw_json = json_set(raw_json, '$.file_id[0]', 1) WHERE path = ?", (str(f),))
    conn.commit()
    os.rename(raiz / "Pack", tmp_path / "fuera")
    with pytest.raises(library.RemovalsHeld):
        library.sync_instance(conn, instancia)
    assert conn.execute("SELECT local_status FROM library_items WHERE path = ?", (str(f),)
                        ).fetchone()[0] == LocalStatus.MISSING.value
    return f


@pytest.mark.parametrize("base_antigua", [False, True])
@pytest.mark.parametrize("sustituido", [False, True])
@pytest.mark.parametrize("movida", [False, True])
@pytest.mark.parametrize("todo_fuera", [True, False])
def test_el_disco_que_vuelve_antes_del_primer_vistazo_no_trae_nada_nuevo(
        conn, raiz, instancia, falsos, tmp_path, earlier_intake_clock, todo_fuera, movida, sustituido, base_antigua):
    """Turned on (or moved to a folder that holds the same paths) with a held video's storage out, and back before the
    first check, whose scan makes the video available again: it isn't new, but another file put at its path is. A base
    stored before the held videos were kept is still taken."""
    f = _con_el_disco_fuera(conn, raiz, instancia, tmp_path, todo_fuera)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    if movida:
        intake_folder.folder_moved(conn, instancia.id, intake_folder.snapshot(str(raiz)),
                                   intake_folder._device(str(raiz)))
        conn.commit()
    clave = intake_folder._base_key(instancia.id)
    base = json.loads(intake_folder.get_setting_raw(conn, clave))
    assert list(base["retenidos"]) == [str(f)]
    if base_antigua:
        del base["retenidos"]
        intake_folder.set_setting(conn, clave, json.dumps(base))
        conn.commit()
    os.rename(tmp_path / "fuera", raiz / "Pack")
    if sustituido:
        otro = _dejar(raiz, "otro.tmp", 25)
        os.replace(otro, f)
    for _ in range(4):
        _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False
    if base_antigua:
        return   # nothing to tell it by, as before: only that it is taken
    assert (_marca(conn, "Oppenheimer")["estado"] == "previo") is not sustituido
    assert len(_avisos(conn)) == int(sustituido)


@pytest.mark.parametrize("todo_fuera", [True, False, "sin lista"])
def test_lo_que_la_biblioteca_aun_daba_por_disponible_y_no_se_veia_al_activarla_no_es_nuevo(
        conn, raiz, instancia, falsos, tmp_path, earlier_intake_clock, todo_fuera):
    """Its storage went out with no sync since, so nothing was held, and it is back before the first check."""
    from emuwarez_uploadrr.services import library
    _dejar(raiz, "Pack/" + SIN_ID)
    (raiz / "leeme.txt").write_text("x")
    if not todo_fuera:
        _dejar(raiz, "Dune.2021.1080p.WEB-DL.H.264-GRUPO.mkv")
    library.sync_instance(conn, instancia)
    os.rename(raiz / "Pack", tmp_path / "fuera")
    if todo_fuera == "sin lista":
        (raiz / "leeme.txt").unlink()
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    os.rename(tmp_path / "fuera", raiz / "Pack")
    for _ in range(3):
        _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False
    assert _marca(conn, "Oppenheimer")["estado"] == "previo" and _avisos(conn) == []


@pytest.mark.parametrize("vacia", [False, True])
def test_lo_que_llega_tras_activarla_y_se_va_antes_del_primer_vistazo_es_nuevo_al_volver(
        conn, raiz, instancia, falsos, tmp_path, earlier_intake_clock, vacia):
    """An ordinary sync saw it arrive, and its storage was out at the first check: held by the library, but not there
    when the folder was turned on. An empty folder may have been an unmounted share: announced, never uploaded alone."""
    from emuwarez_uploadrr.services import library
    dune = "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv"
    if vacia:
        (raiz / "leeme.txt").unlink()
    else:
        _dejar(raiz, dune)
        library.sync_instance(conn, instancia)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": vacia})
    assert ("desde" in json.loads(intake_folder.get_setting_raw(conn, intake_folder._base_key(instancia.id)))) is vacia
    if vacia:
        _dejar(raiz, dune)
    f = _con_el_disco_fuera(conn, raiz, instancia, tmp_path, True)   # the only one of the two whose storage is out
    _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False
    os.rename(tmp_path / "fuera", raiz / "Pack")
    assert f.exists()
    for _ in range(4):
        _vigilar(conn)
    assert (_marca(conn, "Dune")["estado"] == "previo") is not vacia
    assert _marca(conn, "Oppenheimer")["estado"] != "previo"
    assert _avisos(conn) and falsos["encolados"] == []


def test_lo_que_seguia_fuera_al_volver_a_montar_la_raiz_no_es_nuevo_cuando_vuelve(
        conn, raiz, instancia, falsos, tmp_path, monkeypatch, earlier_intake_clock):
    """Turned on with part of its storage out; the root then gets another device (a reboot) with that part still out:
    what the first baseline recorded as already there still counts when it comes back."""
    _con_el_disco_fuera(conn, raiz, instancia, tmp_path, False)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    for _ in range(2):
        _vigilar(conn)
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: [real(root)[0] + 1, real(root)[1]])
    for _ in range(3):
        _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False
    os.rename(tmp_path / "fuera", raiz / "Pack")
    for _ in range(4):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "previo" and _avisos(conn) == []


def test_al_mover_la_carpeta_no_cuentan_los_retenidos_de_la_ruta_anterior(conn, raiz, instancia, falsos, tmp_path):
    from emuwarez_uploadrr.services.instances import update_instance
    _con_el_disco_fuera(conn, raiz, instancia, tmp_path, True)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    otra = tmp_path / "entrada2"
    (otra / "sub").mkdir(parents=True)
    update_instance(conn, instancia.id, url=str(otra))
    base = json.loads(intake_folder.get_setting_raw(conn, intake_folder._base_key(instancia.id)))
    assert base == {"ficheros": {}, "dispositivo": intake_folder._device(str(otra))}


def test_lo_que_ya_habia_al_activarla_no_se_anuncia(conn, raiz, instancia, falsos):
    from emuwarez_uploadrr.services import library
    _dejar(raiz, CON_ID)
    library.sync_instance(conn, instancia)
    _dejar(raiz, "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv")   # there, but the library hasn't seen it yet
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True
    _vigilar(conn)                                     # scans and records both, announces nothing
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False
    assert _marca(conn, "Oppenheimer")["estado"] == _marca(conn, "Dune")["estado"] == "previo"
    _vigilar(conn)
    _vigilar(conn)
    # Changed later (track edits, a new copy): still not announced, nor uploaded.
    f = raiz / CON_ID
    f.write_bytes(b"y" * 30)
    os.utime(f, (1_700_000_000, 1_700_000_000))
    _vigilar(conn)
    _vigilar(conn)
    assert _avisos(conn) == [] and falsos["encolados"] == []
    # What arrives afterwards is.
    _dejar(raiz, "Peli (2020) {tmdb-100}/Peli.2020.1080p.WEB-DL.mkv")
    _vigilar(conn)
    _vigilar(conn)
    assert [a["title"] for a in _avisos(conn)] == ["Subida encolada"]


def test_si_la_carpeta_apunta_a_otra_ruta_lo_que_hay_alli_no_es_nuevo(conn, raiz, tmp_path, instancia, falsos):
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    otra = tmp_path / "pelis"
    _dejar(otra, CON_ID)
    update_instance(conn, instancia.id, url=str(otra))
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True
    for _ in range(3):
        _vigilar(conn)
    assert _avisos(conn) == [] and falsos["encolados"] == []
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"


def test_un_fallo_a_media_comprobacion_no_se_traga_los_avisos(conn, raiz, instancia, falsos, monkeypatch):
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _dejar(raiz, "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv")
    real = intake_folder.evaluate
    vistos = []

    def evaluar(conn, row, rules):
        vistos.append(row["title"])
        if len(vistos) == 2:
            raise RuntimeError("boom")
        return real(conn, row, rules)

    monkeypatch.setattr(intake_folder, "evaluate", evaluar)
    _vigilar(conn)
    estado, resumen, _ = _vigilar(conn)   # the failure is the folder's: reported, and the other folders go on
    assert estado == "failed" and "boom" in resumen
    assert [a["title"] for a in _avisos(conn)] == ["Listo para subir"]   # the first one, already marked


def test_sin_identificar_avisa_y_vuelve_cuando_se_confirma(conn, raiz, instancia, falsos):
    _activar(conn, instancia)
    _dejar(raiz, SIN_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert [a["title"] for a in _avisos(conn)] == ["Falta identificarlo"]
    _vigilar(conn)
    assert len(_avisos(conn)) == 1
    peli = conn.execute("SELECT id FROM library_items WHERE item_type = 'movie'").fetchone()["id"]
    carpeta.identificar(conn, peli, "872585", "movie")
    _vigilar(conn)
    assert [a["title"] for a in _avisos(conn)] == ["Listo para subir", "Falta identificarlo"]


def test_bloqueado_dice_por_que(conn, raiz, instancia, falsos):
    falsos["checks"] = {"ready": False, "checks": [{"status": "fail", "label": "Audio sin idioma", "message": "pista 1"}]}
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "No se puede subir" and "Audio sin idioma: pista 1" in aviso["body"]


def test_sube_sola_solo_si_todo_esta_verde(conn, raiz, instancia, falsos):
    _activar(conn, instancia, auto_upload=True, tag="GRUPO", anonymous=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    ((entradas, trackers_, kw),) = falsos["encolados"]
    assert trackers_ == ["emu"] and kw["anonymous"] is True and kw["maximum"] == 1
    assert entradas[0]["campos"] == {"tag": "GRUPO", "provider": None} and entradas[0]["checks"]["ready"]
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "Subida encolada" and "(beta)" in aviso["body"]
    ((lote,),) = conn.execute("SELECT lote_id FROM upload_jobs").fetchall()
    assert _marca(conn, "Oppenheimer") | {"firma": None} == {"estado": "encolado", "firma": None, "encolado": ["emu"],
                                                             "trackers": {"emu": {"estado": "listo"}},
                                                             "generacion": 1, "lote": lote, "trabajos": [1]}


@pytest.mark.parametrize("fichero, source, provider", [
    ("Oppenheimer (2023) {tmdb-872585}/Oppenheimer.2023.1080p.WEB-DL.DDP5.1.H.264-GRUPO.mkv", "WEB-DL", None),
    ("AMZN/Oppenheimer (2023) {tmdb-872585}/Oppenheimer.2023.1080p.WEB-DL.DDP5.1.H.264-GRUPO.mkv", "WEB-DL", None),
    ("Oppenheimer (2023) {tmdb-872585}/Oppenheimer.2023.1080p.NF.WEB-DL.DDP5.1.H.264-GRUPO.mkv", "WEB-DL", "NF"),
    ("Oppenheimer (2023) {tmdb-872585}/Oppenheimer.2023.1080p.NF.BluRay.DDP5.1.H.264-GRUPO.mkv", "BluRay", None),
])
def test_subir_sola_no_pone_el_proveedor_que_solo_sugiere_tmdb(conn, raiz, instancia, falsos, fichero, source,
                                                               provider):
    """Nobody reads the name before it goes: TMDb's guess (AMZN here) stays out unless the file's name says it."""
    falsos["campos"] = {"fields": {"tag": "GRUPO", "source": source, "provider": "AMZN"}}
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, fichero)
    _vigilar(conn)
    _vigilar(conn)
    ((entradas, _, _),) = falsos["encolados"]
    assert entradas[0]["campos"] == {"tag": "GRUPO", "source": source, "provider": provider}


def test_anonima_sin_marcar_deja_decidir_a_las_marcas_del_grupo(conn, raiz, instancia, falsos):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    ((_, _, kw),) = falsos["encolados"]
    assert kw["anonymous"] is None


def test_con_varios_trackers_cada_uno_pasa_su_entorno(conn, raiz, instancia, falsos, monkeypatch):
    monkeypatch.setattr(intake_folder.trackers, "motivo_para_no_subir", lambda conn, t: None)
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, *, scope="all", tracker=None, **_: (
        {"ready": False, "checks": [{"status": "fail"}]} if scope == "environment" and tracker == "emu"
        else dict(VERDE | {"tracker": tracker})))
    _activar(conn, instancia, auto_upload=True, trackers=["nobs", "emu"])
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    ((entradas, trackers_, _),) = falsos["encolados"]
    assert trackers_ == ["nobs"] and entradas[0]["checks"]["tracker"] == "nobs"
    # Why eMuwarez was left out is in the notice, not lost behind the tracker that went.
    assert _avisos(conn)[0]["body"] == (
        "Nuevo en «Entrada»: se ha encolado solo para N.O.B.S (beta). No se ha subido solo a eMuwarez: falla una "
        "comprobación del entorno (qBittorrent, hosts de imágenes o el tracker).")


def test_el_aviso_dice_por_que_no_fue_a_un_tracker_bloqueado(conn, raiz, instancia, falsos, monkeypatch):
    """A tracker blocked when checked, while another one was queued: the notice names it with its own reason."""
    monkeypatch.setattr(intake_folder.trackers, "motivo_para_no_subir",
                        lambda conn, t: "falta su clave" if t == "emu" else None)
    _activar(conn, instancia, auto_upload=True, trackers=["nobs", "emu"])
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert _avisos(conn)[0]["body"] == (
        "Nuevo en «Entrada»: se ha encolado solo para N.O.B.S (beta). No se ha subido solo a eMuwarez: falta su clave.")


_AVISOS = "tiene avisos en las comprobaciones, falta leer el catálogo del tracker o ya hay algo de este título"


@pytest.mark.parametrize("targets", [["emu"], ["emu", "nobs"]])   # N.O.B.S has no key: it can't take it either
def test_what_was_blocked_by_a_pause_is_judged_again_once_resumed(conn, raiz, instancia, falsos, targets):
    from emuwarez_uploadrr.services import trackers
    from emuwarez_uploadrr.services.settings import set_paused, set_setting
    set_setting(conn, "emu.api_key", "clave")
    _activar(conn, instancia, auto_upload=True, trackers=targets)
    set_paused(conn, trackers.EMU, True)
    conn.commit()
    _dejar(raiz, CON_ID)
    for _ in range(3):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "bloqueado" and not falsos["encolados"]
    (aviso,) = _avisos(conn)   # once, not at every check
    assert "eMuwarez está en pausa" in aviso["body"]
    set_paused(conn, trackers.EMU, False)
    conn.commit()
    for _ in range(2):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "encolado" and len(falsos["encolados"]) == 1
    assert len(_avisos(conn)) == 2


def test_a_pause_that_comes_during_the_check_does_not_block_the_file_for_good(conn, raiz, instancia, falsos, monkeypatch):
    from emuwarez_uploadrr.services import intake_folder, trackers
    from emuwarez_uploadrr.services.settings import set_paused, set_setting
    set_setting(conn, "emu.api_key", "clave")
    _activar(conn, instancia, auto_upload=True, trackers=["emu"])
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    evaluate = intake_folder.evaluate

    def paused_meanwhile(c, row, rules):
        set_paused(c, trackers.EMU, True)
        c.commit()
        return evaluate(c, row, rules)

    monkeypatch.setattr(intake_folder, "evaluate", paused_meanwhile)
    _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "bloqueado"
    monkeypatch.setattr(intake_folder, "evaluate", evaluate)
    set_paused(conn, trackers.EMU, False)
    conn.commit()
    for _ in range(2):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "encolado"


def _listo_sin_subir(motivo: str) -> str:
    return f"Nuevo en «Entrada»: se puede subir a eMuwarez. No se ha subido solo: {motivo}."


@pytest.mark.parametrize("cambio, motivo", [
    ({"checks": {"ready": True, "checks": [{"status": "ok"}, {"status": "skip"}], "avisos": []}}, _AVISOS),
    ({"checks": {"ready": True, "checks": [{"status": "ok"}], "avisos": ["Fuente estimada"]}}, _AVISOS),
    ({"catalogo": {"available": False, "matches": []}}, _AVISOS),
    # Something of it is there, but not the same or better: a trump, a mixed one or one that couldn't be compared.
    ({"catalogo": {"available": True, "conclusion": {"nivel": "trump", "ya_lo_tiene": False}}}, _AVISOS),
    ({"catalogo": {"available": True, "conclusion": {"nivel": "sin-comparar", "ya_lo_tiene": False}}}, _AVISOS),
    ({"entorno": {"ready": False, "checks": [{"status": "fail"}]}},
     "falla una comprobación del entorno (qBittorrent, hosts de imágenes o el tracker)"),
    ({"entorno": {"ready": True, "checks": [
        {"id": "qbittorrent", "status": "skip", "label": "qBittorrent no ve la carpeta de subidas"}]}},
     "qBittorrent no ve la carpeta de subidas"),
    ({"campos": {"fields": {"tag": "GRUPO"}, "source_warning": "estimada"}},
     "el nombre tiene avisos (título, fuente o audio)"),
    ({"campos": {"blocked": True, "error": "MediaInfo no responde"}}, "no se pudo preparar el nombre"),
])
@pytest.mark.usefixtures("earlier_intake_clock")
def test_no_sube_sola_con_un_aviso(conn, raiz, instancia, falsos, cambio, motivo):
    falsos.update(cambio)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    (aviso,) = _avisos(conn)
    assert (aviso["title"], aviso["body"]) == ("Listo para subir", _listo_sin_subir(motivo))


def test_no_sube_sola_si_el_catalogo_ya_lo_tiene(conn, raiz, instancia, falsos):
    falsos["catalogo"] = {"available": True, "conclusion": {"ya_lo_tiene": True}}
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    (aviso,) = _avisos(conn)
    assert (aviso["title"], aviso["body"]) == (
        "No se puede subir", "Nuevo en «Entrada»: Ya hay uno igual o mejor en eMuwarez (catálogo local).")


def test_no_sube_sola_lo_identificado_por_una_propuesta(conn, raiz, instancia, falsos):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, SIN_ID)
    _vigilar(conn)
    _vigilar(conn)
    carpeta.identificar_sugeridas(conn, instancia.id)   # a guess by name, confirmed in bulk
    _vigilar(conn)
    assert falsos["encolados"] == []
    assert _avisos(conn)[0]["body"] == _listo_sin_subir(
        "se identificó con una propuesta de TMDb, no por su id: confírmala tú")


def test_muchos_de_golpe_van_en_un_aviso(conn, raiz, instancia, falsos):
    _activar(conn, instancia)
    for n in range(intake_folder.NOTICES_PER_FOLDER + 1):
        _dejar(raiz, f"Peli {n} (2020) {{tmdb-{100 + n}}}/Peli.{n}.2020.1080p.WEB-DL.mkv")
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "6 nuevos en «Entrada»" and aviso["link"] == "/library"


def test_reglas_validas_y_al_borrar_la_carpeta_se_van(conn, instancia):
    with pytest.raises(ValueError):
        intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": []})
    with pytest.raises(ValueError):
        intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "tag": "a/b"})
    with pytest.raises(ValueError):
        intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["nope"]})
    guardadas = _activar(conn, instancia, tag=" GRUPO ")
    assert time.time() - 60 < guardadas.pop("activada") <= time.time()
    assert guardadas == {"enabled": True, "trackers": ["emu"], "tag": "GRUPO", "anonymous": False,
                         "auto_upload": False, "base_pendiente": True, "generacion": 1, "dispositivo": None}
    tras_la_base = intake_folder.get_rules(conn, instancia.id)
    st = os.stat(instancia.url)
    assert tras_la_base.pop("dispositivo") == [st.st_dev, st.st_ino]   # the baseline records the folder's root
    assert tras_la_base | {"activada": 0} == {k: v for k, v in guardadas.items() if k != "dispositivo"} | {
        "base_pendiente": False, "activada": 0}
    remove_instance(conn, instancia.id)
    assert get_setting_raw(conn, f"carpeta_entrada.{instancia.id}") is None


def test_solo_en_una_carpeta_manual(conn):
    radarr = add_instance(conn, "radarr", "Radarr", "http://radarr:7878", "clave")
    with pytest.raises(LookupError):
        intake_folder.save_rules(conn, radarr, {"enabled": True, "trackers": ["emu"]})


def test_la_tarea_esta_registrada_y_sin_carpetas_no_hace_nada(conn):
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)
    assert (r["status"], r["summary"]) == ("completed", "No hay carpetas de entrada")
    # Called as the task itself (the scheduler skips it before this when no folder is set up: test_tareas_sin_trabajo).


def test_api_lee_y_guarda_las_reglas(client, auth_headers, raiz):
    creada = client.post("/api/instances", headers=auth_headers,
                         json={"type": "carpeta", "name": "Entrada", "url": str(raiz), "api_key": ""})
    assert creada.status_code == 201
    inst = next(i for i in client.get("/api/instances", headers=auth_headers).json() if i["type"] == "carpeta")
    leidas = client.get(f"/api/instances/{inst['id']}/entrada", headers=auth_headers).json()
    assert leidas["enabled"] is False and leidas["trackers"] == ["emu"]
    assert {"id": "emu", "name": "eMuwarez"} in leidas["available_trackers"]
    guardadas = client.put(f"/api/instances/{inst['id']}/entrada", headers=auth_headers,
                           json={"enabled": True, "trackers": ["emu"], "tag": "GRUPO", "anonymous": True,
                                 "auto_upload": True})
    assert guardadas.status_code == 200 and guardadas.json()["auto_upload"] is True
    mal = client.put(f"/api/instances/{inst['id']}/entrada", headers=auth_headers,
                     json={"enabled": True, "trackers": []})
    assert mal.status_code == 400
    assert client.get("/api/instances/9999/entrada", headers=auth_headers).status_code == 404


def test_la_migracion_activa_el_aviso_en_la_campana_de_quien_ya_guardo_sus_eventos(conn):
    from emuwarez_uploadrr.database import _migrate_ui_receives_intake_notice
    from emuwarez_uploadrr.services.settings import set_setting
    campana = lambda: [f["value"] for f in conn.execute("SELECT value FROM settings WHERE key = 'notify.ui.events'")]
    _migrate_ui_receives_intake_notice(conn)
    assert campana() == []                                       # not configured: it gets everything already
    set_setting(conn, "notify.ui.events", "upload_completed")
    _migrate_ui_receives_intake_notice(conn)
    _migrate_ui_receives_intake_notice(conn)                     # safe to run twice
    assert campana() == ["upload_completed,intake_ready"]


def test_un_capitulo_toma_la_identificacion_y_el_poster_de_su_serie(conn, raiz, instancia, falsos, monkeypatch):
    """An episode's parent is its season; the series (and its «identificacion» and poster) is the season's parent."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 01/Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _vigilar(conn)
    _vigilar(conn)
    capitulo = dict(conn.execute("SELECT * FROM library_items WHERE item_type = 'episode'").fetchone())
    assert intake_folder._identified_by(conn, capitulo) == "id"
    assert intake_folder._poster(conn, {**capitulo, "poster_url": None}).endswith("/serie.jpg")
    assert len(falsos["encolados"]) == 1


def test_lo_guardado_mientras_se_toma_la_base_no_se_pisa(conn, raiz, instancia, falsos, monkeypatch):
    from emuwarez_uploadrr.services import library
    real = library.sync_instance_con_candado
    _dejar(raiz, CON_ID)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})

    def apagar_en_medio(c, instance_id):
        r = real(c, instance_id)
        intake_folder.save_rules(conn, instancia.id, {"enabled": False, "trackers": ["emu"]})   # the user turns it off
        return r

    monkeypatch.setattr(library, "sync_instance_con_candado", apagar_en_medio)
    _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["enabled"] is False


def test_si_la_carpeta_se_mueve_mientras_se_toma_la_base_se_vuelve_a_tomar(conn, raiz, instancia, falsos, monkeypatch):
    from emuwarez_uploadrr.services import library
    real = library.sync_instance_con_candado
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})

    def mover_en_medio(c, instance_id):
        r = real(c, instance_id)
        intake_folder.folder_moved(conn, instancia.id)
        conn.commit()
        return r

    monkeypatch.setattr(library, "sync_instance_con_candado", mover_en_medio)
    _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True


def test_no_se_encola_si_cambia_el_archivo_al_comprobarlo(conn, raiz, instancia, falsos, monkeypatch):
    _activar(conn, instancia, auto_upload=True)
    f = _dejar(raiz, CON_ID)
    real = source_assistant.build_editable_nomenclature_fields

    def en_medio(item_id, conn=None, tag_override=None):
        f.write_bytes(b"z" * 99)   # the file is replaced between its check and the queue
        return real(item_id, conn=conn, tag_override=tag_override)

    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields", en_medio)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    (aviso,) = _avisos(conn)
    assert aviso["body"] == _listo_sin_subir("el archivo cambió mientras se comprobaba")


def test_si_cambian_las_reglas_antes_de_encolar_se_vuelve_a_juzgar_con_las_nuevas(conn, raiz, instancia, falsos,
                                                                                monkeypatch):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    real, veces = source_assistant.build_editable_nomenclature_fields, []

    def en_medio(item_id, conn=None, tag_override=None):
        if not veces:
            intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})   # «Subir sola» off
        veces.append(1)
        return real(item_id, conn=conn, tag_override=tag_override)

    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields", en_medio)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == [] and _avisos(conn) == [] and _marca(conn, "Oppenheimer") is None
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "Listo para subir" and "No se ha subido solo" not in aviso["body"]
    assert falsos["encolados"] == []


def test_al_volver_a_activarla_nada_de_lo_que_ya_estaba_es_nuevo(conn, raiz, instancia, falsos):
    _activar(conn, instancia)
    f = _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "listo"
    intake_folder.save_rules(conn, instancia.id, {"enabled": False, "trackers": ["emu"]})
    f.write_bytes(b"y" * 40)   # changed while it wasn't an intake folder
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    for _ in range(3):
        _vigilar(conn)
    assert len(_avisos(conn)) == 1 and _marca(conn, "Oppenheimer")["estado"] == "previo"


def test_con_las_comprobaciones_de_verdad_sube_sola(conn, raiz, instancia, falsos, monkeypatch):
    """A library file always gets «renameable» skipped (it keeps its name): that alone doesn't stop «Subir sola»."""
    monkeypatch.setattr(upload_checks, "run_upload_checks", lambda conn, item_id, *, scope="all", **kw: (
        dict(VERDE) if scope == "environment" else _REAL_CHECKS(conn, item_id, scope=scope, **kw)))
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    ((entradas, trackers_, _kw),) = falsos["encolados"]
    assert trackers_ == ["emu"]
    assert ("renameable", "skip") in [(c["id"], c["status"]) for c in entradas[0]["checks"]["checks"]]


def test_dos_vigilancias_a_la_vez_no_anuncian_dos_veces(conn):
    assert intake_folder._WATCHING.acquire(blocking=False)
    try:
        assert _vigilar(conn)[0] == "busy"
    finally:
        intake_folder._WATCHING.release()


def test_una_carpeta_desactivada_no_se_vigila(conn, raiz, instancia, falsos):
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia)
    update_instance(conn, instancia.id, enabled=False)
    _dejar(raiz, CON_ID)
    for _ in range(3):
        _vigilar(conn)
    assert _avisos(conn) == [] and conn.execute("SELECT COUNT(*) FROM library_items").fetchone()[0] == 0


def test_un_aviso_que_no_llego_a_guardarse_se_da_en_la_siguiente(conn, raiz, instancia, falsos, monkeypatch):
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    real = intake_folder._notify

    def se_corta(*a, **k):
        raise RuntimeError("cut before the notice")

    monkeypatch.setattr(intake_folder, "_notify", se_corta)
    _vigilar(conn)
    assert _vigilar(conn)[0] == "failed"
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer")["aviso_pendiente"] is True
    monkeypatch.setattr(intake_folder, "_notify", real)
    _vigilar(conn)
    assert [a["title"] for a in _avisos(conn)] == ["Listo para subir"]
    assert "aviso_pendiente" not in _marca(conn, "Oppenheimer")
    _vigilar(conn)
    assert len(_avisos(conn)) == 1


def test_el_aviso_de_la_carpeta_de_entrada_no_va_a_los_bots_por_defecto(conn):
    from emuwarez_uploadrr.services.notification_center import channel_events
    assert "intake_ready" in channel_events(conn, "ui")
    assert "intake_ready" not in channel_events(conn, "discord")


def test_si_encolar_falla_se_avisa_igual_y_sigue_con_los_demas(conn, raiz, instancia, falsos, monkeypatch):
    def revienta(*a, **k):
        raise KeyError("algo inesperado")

    monkeypatch.setattr(batches, "enqueue_batch", revienta)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _dejar(raiz, "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv")
    _vigilar(conn)
    estado, *_ = _vigilar(conn)
    assert estado == "completed"
    assert [a["body"] for a in _avisos(conn)] == [_listo_sin_subir("falló al encolarlo (mira el registro)")] * 2


def test_guardar_las_reglas_espera_a_que_la_base_acabe_de_escribirse(conn, raiz, instancia, falsos, monkeypatch):
    """A save can't land between the baseline's «do the rules still stand?» and its write: it waits for it."""
    import threading
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    real, esperas = intake_folder._still_stands, []

    def guardar_desde_otro_hilo(c, instance_id, rules):
        ok = real(c, instance_id, rules)
        hilo = threading.Thread(target=_intentar_tomar_las_reglas, args=(esperas,))
        hilo.start()
        hilo.join()
        return ok

    monkeypatch.setattr(intake_folder, "_still_stands", guardar_desde_otro_hilo)
    _vigilar(conn)
    assert esperas == [False]   # held by the baseline until its write
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is False


def test_mover_la_carpeta_retiene_las_reglas_hasta_guardar(conn, raiz, instancia, tmp_path, monkeypatch):
    """A rules save can't read them between the move rewriting them and its commit (it would undo the move)."""
    import threading
    from emuwarez_uploadrr.services import instances
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    real, esperas = intake_folder.folder_moved, []

    def mover_y_probar(c, instance_id, present=None, device=None):
        real(c, instance_id, present, device)
        hilo = threading.Thread(target=_intentar_tomar_las_reglas, args=(esperas,))
        hilo.start()
        hilo.join()

    monkeypatch.setattr(intake_folder, "folder_moved", mover_y_probar)
    otra = tmp_path / "otra"
    otra.mkdir()
    instances.update_instance(conn, instancia.id, url=str(otra))
    assert esperas == [False]   # still held until the commit
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True


def test_si_falla_un_aviso_los_ya_dados_no_se_repiten(conn, raiz, instancia, falsos, monkeypatch):
    """Each notice clears its file's pending flag in its own commit: a later one failing doesn't bring it back."""
    from emuwarez_uploadrr.services import notification_center
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _dejar(raiz, "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv")
    real, llamadas = notification_center.emit, []

    def falla_el_segundo(*a, **k):
        llamadas.append(a[2])
        if len(llamadas) == 2:
            raise RuntimeError("cut on the second notice")
        return real(*a, **k)

    monkeypatch.setattr(notification_center, "emit", falla_el_segundo)
    _vigilar(conn)
    assert _vigilar(conn)[0] == "failed"
    assert len(_avisos(conn)) == 1
    pendientes = [m for m in (_marca(conn, "Oppenheimer"), _marca(conn, "Dune")) if m.get("aviso_pendiente")]
    assert len(pendientes) == 1   # only the one whose notice failed
    monkeypatch.setattr(notification_center, "emit", real)
    _vigilar(conn)
    assert len(_avisos(conn)) == 2   # the missing one, once
    _vigilar(conn)
    assert len(_avisos(conn)) == 2


def test_lo_comprobado_con_reglas_que_cambiaron_se_vuelve_a_comprobar(conn, raiz, instancia, falsos, monkeypatch):
    """Rules saved while a file was judged: that verdict isn't kept, and the next check judges it by the new ones."""
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    real, vistas = intake_folder.evaluate, []

    def cambia_las_reglas(c, row, rules):
        vistas.append(list(rules["trackers"]))
        if len(vistas) == 1:
            intake_folder.save_rules(c, instancia.id, {"enabled": True, "trackers": ["emu"], "tag": "OTRO"})
        return real(c, row, rules)

    monkeypatch.setattr(intake_folder, "evaluate", cambia_las_reglas)
    _vigilar(conn)
    _vigilar(conn)
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer") is None
    _vigilar(conn)
    assert len(vistas) == 2 and [a["title"] for a in _avisos(conn)] == ["Listo para subir"]


def test_guardar_las_reglas_de_una_carpeta_que_se_borra_a_la_vez_no_las_resucita(conn, instancia, isolated_db, monkeypatch):
    real = intake_folder.validate_rules

    def la_borra_otro(rules):
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            remove_instance(otra, instancia.id)
        finally:
            otra.close()
        return real(rules)

    monkeypatch.setattr(intake_folder, "validate_rules", la_borra_otro)
    with pytest.raises(LookupError):
        intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    assert get_setting_raw(conn, intake_folder._key(instancia.id)) is None


def test_lo_que_llega_antes_del_primer_vistazo_es_nuevo(conn, raiz, instancia, falsos):
    """Only what was there when it was turned on counts as already there, not what arrives before the first check."""
    _dejar(raiz, "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv")
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    _dejar(raiz, CON_ID)
    for _ in range(3):
        _vigilar(conn)
    assert _marca(conn, "Dune")["estado"] == "previo"
    assert [a["content_title"] for a in _avisos(conn)] == ["Oppenheimer"]


def test_el_aviso_agrupado_cuenta_los_encolados_y_los_que_no_se_subieron_solos(conn):
    def fila(n):
        return {"id": n, "title": f"T{n}", "item_type": "movie", "poster_url": None}
    marcas = [{"estado": "listo"}, {"estado": "listo", "sin_subir_solo": "a"}, {"estado": "encolado"},
              {"estado": "encolado"}, {"estado": "encolado"}, {"estado": "bloqueado"}] + [
              {"estado": "listo", "sin_subir_solo": m} for m in "bbcde"]
    ((filas, titulo, cuerpo, extra),) = intake_folder._notices(conn, "Entrada", [(fila(n), m) for n, m in
                                                                                 enumerate(marcas)])
    assert len(filas) == 11 and titulo == "11 nuevos en «Entrada»"
    # Why, most common first: up to three reasons, and how many more there are.
    assert cuerpo == ("7 listos para subir y 3 encolados solos; el resto, por revisar. 6 no se han podido subir "
                      "solos: b; a; c (+2).")


def test_con_una_sincronizacion_en_marcha_el_aviso_espera_entero(conn, raiz, instancia, falsos, monkeypatch):
    """A notice whose pending flag can't be cleared isn't given: the next check gives it, once."""
    from emuwarez_uploadrr.services import library
    from emuwarez_uploadrr.services.library import SyncAlreadyRunning
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    real_notify, real_guard, avisando = intake_folder._notify, library._sin_sincronizar, []

    def notify(*a, **k):
        avisando.append(1)
        return real_notify(*a, **k)

    def ocupado():
        if avisando:
            raise SyncAlreadyRunning()
        return real_guard()

    monkeypatch.setattr(intake_folder, "_notify", notify)
    monkeypatch.setattr(library, "_sin_sincronizar", ocupado)
    _vigilar(conn)
    _, resumen, _ = _vigilar(conn)
    assert resumen.startswith("0 nuevos")
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer")["aviso_pendiente"] is True
    monkeypatch.setattr(library, "_sin_sincronizar", real_guard)
    _, resumen, _ = _vigilar(conn)
    assert resumen.startswith("1 nuevos")   # counted once, when it was given, not also when it was put off
    _vigilar(conn)
    assert len(_avisos(conn)) == 1 and "aviso_pendiente" not in _marca(conn, "Oppenheimer")


def _marcado_sin_avisar(conn, raiz, instancia, monkeypatch):
    """A file marked by a check whose notice hasn't been given: (what the check passed to _notify)."""
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    pasado = []
    real = intake_folder._notify
    monkeypatch.setattr(intake_folder, "_notify", lambda c, folder, done, *_: pasado.append(done) or [])
    _vigilar(conn)
    _vigilar(conn)
    monkeypatch.setattr(intake_folder, "_notify", real)
    (done,) = pasado
    return done


def test_el_aviso_se_ve_y_la_marca_se_limpia_antes_de_publicarlo(conn, raiz, instancia, falsos, monkeypatch,
                                                                 isolated_db):
    from emuwarez_uploadrr.services import notification_center
    done = _marcado_sin_avisar(conn, raiz, instancia, monkeypatch)
    vistos = []

    def publica(evento, datos):
        otra = connect(isolated_db / "emuwarez_uploadrr.db")   # what another reader sees when the bell is told
        try:
            fila = otra.execute("SELECT raw_json FROM library_items WHERE id = ?", (done[0][0]["id"],)).fetchone()
            vistos.append((len(_avisos(otra)), "aviso_pendiente" in json.loads(fila["raw_json"])["entrada"]))
        finally:
            otra.close()

    monkeypatch.setattr(notification_center, "publish", publica)
    assert len(intake_folder._notify(conn, "Entrada", done)) == 1
    assert vistos == [(1, False)]


def test_no_se_avisa_de_lo_que_se_borro_antes_del_aviso(conn, raiz, instancia, falsos, monkeypatch):
    done = _marcado_sin_avisar(conn, raiz, instancia, monkeypatch)
    conn.execute("DELETE FROM library_items WHERE id = ?", (done[0][0]["id"],))   # the folder was deleted meanwhile
    conn.commit()
    assert intake_folder._notify(conn, "Entrada", done) == [] and _avisos(conn) == []


def test_borrar_la_carpeta_mientras_se_encola_espera_sin_bloquearse(conn, raiz, instancia, falsos, monkeypatch,
                                                                    isolated_db):
    """Deleting the folder takes the library lock and then the rules'; queuing takes them in that same order, so the
    deletion waits for the queue instead of each waiting for the other."""
    import threading
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    real, hilos = intake_folder._catalog_clear, []

    def borra():
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            remove_instance(otra, instancia.id)
        finally:
            otra.close()

    def mientras(c, item_id, tracker_id):   # under the locks, right before queuing
        hilo = threading.Thread(target=borra)
        hilo.start()
        hilo.join(0.3)
        hilos.append((hilo, hilo.is_alive()))
        return real(c, item_id, tracker_id)

    monkeypatch.setattr(intake_folder, "_catalog_clear", mientras)
    _vigilar(conn)
    _vigilar(conn)
    ((hilo, esperaba),) = hilos
    hilo.join(5)
    assert esperaba and not hilo.is_alive() and len(falsos["encolados"]) == 1
    assert get_instance(conn, instancia.id) is None


def test_pausar_o_renombrar_la_carpeta_no_lee_el_disco(conn, raiz, instancia, monkeypatch):
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia)
    monkeypatch.setattr(intake_folder, "snapshot", lambda url: pytest.fail("walked the folder"))
    assert update_instance(conn, instancia.id, name="Otra", url=instancia.url, enabled=False)


def test_moverla_a_una_ruta_que_no_se_puede_leer_no_deja_lista_vacia(conn, raiz, instancia, tmp_path):
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia)
    assert intake_folder.snapshot(str(tmp_path / "no-existe")) is None
    update_instance(conn, instancia.id, url=str(tmp_path / "no-existe"))
    # No list: the first readable check goes by when each file appeared, instead of making everything new.
    assert set(json.loads(get_setting_raw(conn, intake_folder._base_key(instancia.id)))) == {"desde"}
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True


def test_la_lista_al_activar_no_depende_de_leer_el_tamano(raiz, monkeypatch):
    f = _dejar(raiz, CON_ID)
    monkeypatch.setattr(intake_folder, "_look", lambda raiz: {})   # a size that can't be read meanwhile
    assert list(intake_folder.snapshot(str(raiz))) == [str(f)]


def test_un_enlace_a_un_archivo_de_fuera_no_se_sube_solo(conn, raiz, instancia, falsos, tmp_path):
    fuera = _dejar(tmp_path / "biblioteca", "Oppenheimer.2023.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _activar(conn, instancia, auto_upload=True)
    os.utime(fuera)   # not older than the activation, even if a second passed in between
    destino = raiz / CON_ID
    destino.parent.mkdir(parents=True)
    os.symlink(fuera, destino)
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert falsos["encolados"] == []
    assert aviso["body"] == _listo_sin_subir("es un enlace a un archivo de fuera de la carpeta de entrada: súbelo tú")


def test_lo_que_ya_estaba_y_no_se_leyo_al_activar_no_es_nuevo_cuando_aparece(conn, raiz, instancia, falsos,
                                                                              monkeypatch):
    from emuwarez_uploadrr.services import library
    _dejar(raiz, CON_ID)   # there when it is turned on, in its list
    real, veces = library.sync_instance_con_candado, []

    def sin_verlo(c, instance_id):   # the first check's scan misses it (unreadable for a moment)
        veces.append(1)
        return None if len(veces) == 1 else real(c, instance_id)

    monkeypatch.setattr(library, "sync_instance_con_candado", sin_verlo)
    _activar(conn, instancia)
    for _ in range(3):
        _vigilar(conn)
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer")["estado"] == "previo"
    assert get_setting_raw(conn, intake_folder._absent_key(instancia.id)) is None   # nothing left to wait for


def test_una_carpeta_vacia_o_sin_montar_no_deja_lista(raiz):
    """An unmounted share looks like a fully empty folder: no list, rather than one that makes everything on it new.
    One that holds anything else is there: its list is empty."""
    assert intake_folder.snapshot(str(raiz)) == {}
    (raiz / "leeme.txt").unlink()
    assert intake_folder.snapshot(str(raiz)) is None


@pytest.mark.usefixtures("earlier_intake_clock")
def test_lo_que_llega_a_una_carpeta_vacia_antes_del_primer_vistazo_es_nuevo(conn, raiz, instancia, falsos):
    (raiz / "leeme.txt").unlink()   # fully empty: no list, it goes by when the file appeared
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})   # empty when turned on
    _dejar(raiz, CON_ID)        # dropped before the first check
    for _ in range(3):
        _vigilar(conn)
    assert len(_avisos(conn)) == 1 and _marca(conn, "Oppenheimer")["estado"] != "previo"


def test_lo_de_un_recurso_que_vuelve_a_montarse_no_es_nuevo(conn, raiz, instancia, falsos):
    (raiz / "leeme.txt").unlink()
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})   # an unmounted share
    _dejar(raiz, CON_ID)        # it comes back, with files whose entries are older than that moment
    set_setting_canonical(conn, intake_folder._base_key(instancia.id), json.dumps({"desde": time.time() + 3600}))
    conn.commit()
    for _ in range(3):
        _vigilar(conn)
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer")["estado"] == "previo"


def test_lo_que_aun_espera_su_busqueda_en_tmdb_no_se_anuncia_sin_identificar(conn, raiz, instancia, falsos,
                                                                              monkeypatch):
    from emuwarez_uploadrr.services.library import carpeta as carpeta_mod
    real, cortada = carpeta_mod.identificar_pendientes, [True]
    monkeypatch.setattr(carpeta_mod, "BUSQUEDAS_POR_ESCANEO", 0)   # the scan leaves its search to the passes
    monkeypatch.setattr(carpeta_mod, "identificar_pendientes",
                        lambda c, **kw: {"estado": "en_marcha"} if cortada[0] else real(c, **kw))
    _activar(conn, instancia)
    _dejar(raiz, SIN_ID)
    for _ in range(3):
        _vigilar(conn)
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer") is None   # its search hasn't run yet: not judged
    cortada[0] = False
    _vigilar(conn)   # the next check runs what the last pass left, then judges it, once
    _vigilar(conn)
    assert len(_avisos(conn)) == 1 and "candidatos" in json.loads(conn.execute(
        "SELECT raw_json FROM library_items WHERE item_type = 'movie'").fetchone()["raw_json"])


def test_la_campana_se_entera_despues_del_commit(conn, monkeypatch):
    from emuwarez_uploadrr.services import notification_center
    avisos = []
    monkeypatch.setattr(notification_center, "publish", lambda *a, **k: avisos.append(a))
    notification_center.emit(conn, "intake_ready", "T", "B", dispatch=False, commit=False, announce=False)
    assert avisos == []
    conn.commit()
    notification_center.forward(conn, "intake_ready", "T", "B", stored=True)
    notification_center.forward(conn, "intake_ready", "T", "B", stored=False)
    assert len(avisos) == 1


class _SeCae(BaseException):
    """The process dying: nothing after it runs."""


@pytest.mark.parametrize("llego_a_encolar", [True, False])
def test_si_se_cae_al_encolar_la_cola_dice_lo_que_paso(conn, raiz, instancia, falsos, monkeypatch, llego_a_encolar):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)

    def se_cae(c, entries, tracker_ids, **kw):
        # An earlier job of the same file and tracker (another attempt, or queued by hand) never counts as this one's.
        c.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, lote_id) VALUES (?, 'x', 'x', ?, "
                  "'otro')", (entries[0]["item_id"], tracker_ids[0]))
        if llego_a_encolar:
            c.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, lote_id) VALUES "
                      "(?, 'x', 'x', ?, ?)", (entries[0]["item_id"], tracker_ids[0], kw["batch_id"]))
        c.commit()
        raise _SeCae()

    monkeypatch.setattr(batches, "enqueue_batch", se_cae)
    _vigilar(conn)
    with pytest.raises(_SeCae):
        _vigilar(conn)
    assert _avisos(conn) == []
    monkeypatch.undo()
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    if llego_a_encolar:
        assert aviso["title"] == "Subida encolada" and _marca(conn, "Oppenheimer")["estado"] == "encolado"
    else:
        assert aviso["body"] == _listo_sin_subir("se cortó antes de encolarlo")
    assert "encolando" not in _marca(conn, "Oppenheimer")


@pytest.mark.parametrize("llego_a_encolar", [True, False])
def test_si_se_cae_al_encolar_y_cambian_las_reglas_solo_se_rejuzga_lo_no_encolado(conn, raiz, instancia, falsos,
                                                                                   monkeypatch, llego_a_encolar):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    encolar = batches.enqueue_batch

    def se_cae(c, entries, tracker_ids, **kw):
        # An earlier job of the same file and tracker (another attempt, or queued by hand) never counts as this one's.
        c.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, lote_id) VALUES (?, 'x', 'x', ?, "
                  "'otro')", (entries[0]["item_id"], tracker_ids[0]))
        if llego_a_encolar:
            c.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, lote_id) VALUES "
                      "(?, 'x', 'x', ?, ?)", (entries[0]["item_id"], tracker_ids[0], kw["batch_id"]))
        c.commit()
        raise _SeCae()

    monkeypatch.setattr(batches, "enqueue_batch", se_cae)
    _vigilar(conn)
    with pytest.raises(_SeCae):
        _vigilar(conn)
    monkeypatch.setattr(batches, "enqueue_batch", encolar)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})   # «Subir sola» off
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    if llego_a_encolar:   # it reached the queue: announced as such, never judged (or queued) again
        assert aviso["title"] == "Subida encolada" and _marca(conn, "Oppenheimer")["estado"] == "encolado"
    else:   # nothing queued and the rules changed: judged again by the new ones
        assert aviso["title"] == "Listo para subir" and "No se ha subido solo" not in aviso["body"]
    assert falsos["encolados"] == [] and "encolando" not in _marca(conn, "Oppenheimer")


def test_no_se_encola_si_el_catalogo_lo_tiene_desde_la_comprobacion(conn, raiz, instancia, falsos, monkeypatch):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    real = source_assistant.build_editable_nomenclature_fields

    def llega_al_catalogo(item_id, conn=None, tag_override=None):
        falsos["catalogo"] = {"available": True, "conclusion": {"nivel": "x"}}   # the daily read finds one
        return real(item_id, conn=conn, tag_override=tag_override)

    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields", llega_al_catalogo)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    (aviso,) = _avisos(conn)
    assert aviso["body"] == _listo_sin_subir("el catálogo del tracker tiene algo de este título desde que se comprobó")


def test_el_error_de_una_carpeta_no_se_esconde_tras_otra_aplazada(conn, raiz, instancia, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.library import SyncAlreadyRunning
    otra = tmp_path / "otra"
    otra.mkdir()
    segunda = get_instance(conn, add_instance(conn, "carpeta", "Otra", str(otra), ""))
    for i in (instancia, segunda):
        intake_folder.save_rules(conn, i.id, {"enabled": True, "trackers": ["emu"]})

    def revisa(c, instance, rules):
        if instance.id == instancia.id:
            raise OSError("no se puede leer")
        raise SyncAlreadyRunning()

    monkeypatch.setattr(intake_folder, "_check_folder", revisa)
    estado, resumen, _ = _vigilar(conn)
    assert estado == "completed" and "Entrada: no se puede leer" in resumen


def test_una_carpeta_aplazada_se_vuelve_a_mirar_al_minuto(conn, raiz, instancia, tmp_path, monkeypatch):
    """A folder a library sync put off is looked at again a minute later, not at the task's next turn."""
    import datetime as dt
    from emuwarez_uploadrr.services.library import SyncAlreadyRunning
    otra = tmp_path / "otra"
    otra.mkdir()
    segunda = get_instance(conn, add_instance(conn, "carpeta", "Otra", str(otra), ""))
    for i in (instancia, segunda):
        intake_folder.save_rules(conn, i.id, {"enabled": True, "trackers": ["emu"]})
    scheduler.set_task_interval(conn, scheduler.TASK_INTAKE, 60)
    aplazar = [True]

    def revisa(c, instance, rules):
        if instance.id == segunda.id and aplazar[0]:
            raise SyncAlreadyRunning()
        return {"nuevos": 1, "listos": 1, "encolados": 0}   # the other one had news: the run isn't just «busy»

    monkeypatch.setattr(intake_folder, "_check_folder", revisa)
    pronto = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=2)).isoformat()
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)
    assert r["status"] == "completed" and r["next_run_at"] <= pronto
    aplazar[0] = False
    r = scheduler.run_scheduled_task(conn, scheduler.TASK_INTAKE)
    assert r["status"] == "completed" and r["next_run_at"] > pronto   # back to its interval


def test_lo_juzgado_con_reglas_viejas_no_se_anuncia_aunque_no_se_pudiera_desmarcar(conn, raiz, instancia, falsos,
                                                                                  monkeypatch):
    """Rules saved while a file was being queued, and a library sync stops the unmarking: the next check judges it
    again with the new rules instead of announcing the old result."""
    from emuwarez_uploadrr.services import library
    from emuwarez_uploadrr.services.library import SyncAlreadyRunning
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    real_campos, real_guard, real_evaluate = (source_assistant.build_editable_nomenclature_fields,
                                              library._sin_sincronizar, intake_folder.evaluate)
    guardadas, juzgadas = [], []

    def en_medio(item_id, conn=None, tag_override=None):
        if not guardadas:
            guardadas.append(intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]}))
        return real_campos(item_id, conn=conn, tag_override=tag_override)

    def ocupado():
        if guardadas:
            raise SyncAlreadyRunning()
        return real_guard()

    def evaluate(c, row, rules):
        juzgadas.append(rules["generacion"])
        return real_evaluate(c, row, rules)

    monkeypatch.setattr(source_assistant, "build_editable_nomenclature_fields", en_medio)
    monkeypatch.setattr(library, "_sin_sincronizar", ocupado)
    monkeypatch.setattr(intake_folder, "evaluate", evaluate)
    _vigilar(conn)
    _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["aviso_pendiente"] is True and _avisos(conn) == []   # left marked
    monkeypatch.setattr(library, "_sin_sincronizar", real_guard)
    _vigilar(conn)
    nuevas = intake_folder.get_rules(conn, instancia.id)["generacion"]
    assert juzgadas == [nuevas - 1, nuevas] and _marca(conn, "Oppenheimer")["generacion"] == nuevas
    assert falsos["encolados"] == [] and len(_avisos(conn)) == 1


def test_el_catalogo_no_se_escribe_entre_su_lectura_y_la_cola(conn, raiz, instancia, falsos, monkeypatch,
                                                              isolated_db):
    """A catalog read that lands while a file is being queued waits until the job is in the queue."""
    import threading
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    real_encolar, escrito, esperaba = batches.enqueue_batch, threading.Event(), []

    def escribe():
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            emu_catalog._store_catalog(otra, [])   # an empty catalog read: only when it gets written matters here
            escrito.set()
        finally:
            otra.close()

    def encolar(c, entries, tracker_ids, **kw):
        hilo = threading.Thread(target=escribe)
        hilo.start()
        esperaba.append(not escrito.wait(0.3))
        return real_encolar(c, entries, tracker_ids, **kw)

    monkeypatch.setattr(batches, "enqueue_batch", encolar)
    _vigilar(conn)
    _vigilar(conn)
    assert esperaba == [True] and escrito.wait(5) and len(falsos["encolados"]) == 1


def test_la_identificacion_de_una_carpeta_de_entrada_no_toca_las_demas(conn, raiz, instancia, falsos):
    from emuwarez_uploadrr.services import library
    from emuwarez_uploadrr.services.library.carpeta import identificar_pendientes
    _dejar(raiz, SIN_ID)
    library.sync_instance(conn, instancia)
    conn.execute("UPDATE library_items SET tmdb_id = NULL, raw_json = '{}' WHERE item_type = 'movie'")   # still to do
    conn.commit()
    assert identificar_pendientes(conn, segundos=5, instance_id=instancia.id + 1000)["estado"] == "nada"
    assert identificar_pendientes(conn, segundos=5, instance_id=instancia.id)["estado"] == "hecha"


def test_apagar_la_carpeta_espera_a_la_comprobacion_que_va_a_encolar(conn, instancia, isolated_db):
    """Switching the folder off takes the rules' lock: a check holding it to queue finishes first."""
    import threading
    from emuwarez_uploadrr.services.instances import update_instance
    hecho = threading.Event()

    def apagar():
        otra = connect(isolated_db / "emuwarez_uploadrr.db")
        try:
            update_instance(otra, instancia.id, enabled=False)
        finally:
            otra.close()
            hecho.set()

    with intake_folder._RULES:
        hilo = threading.Thread(target=apagar)
        hilo.start()
        assert not hecho.wait(0.3)   # waits for the lock
    hilo.join(5)
    assert hecho.is_set() and get_instance(conn, instancia.id).enabled is False


def test_si_la_ruta_cambia_mientras_se_activa_lo_de_la_nueva_no_es_nuevo(conn, raiz, instancia, falsos, tmp_path,
                                                                         isolated_db, monkeypatch):
    from emuwarez_uploadrr.services.instances import update_instance
    nueva = tmp_path / "nueva"
    _dejar(nueva, CON_ID)   # already in the folder it moves to
    real, movida = intake_folder.snapshot, []

    def se_mueve_mientras(url):
        listed = real(url)
        if not movida:
            movida.append(1)
            otra = connect(isolated_db / "emuwarez_uploadrr.db")
            try:
                update_instance(otra, instancia.id, url=str(nueva))
            finally:
                otra.close()
        return listed

    monkeypatch.setattr(intake_folder, "snapshot", se_mueve_mientras)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    _dejar(nueva, "Llega (2024) {tmdb-1}/Llega.2024.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv")   # after turning it on
    for _ in range(3):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"   # the new path was read again, not left without a list
    assert _marca(conn, "Llega")["estado"] != "previo" and len(_avisos(conn)) == 1


def _cambiar_hora(f, segundos=10):
    st = os.stat(f)
    os.utime(f, (st.st_atime, st.st_mtime + segundos))


def test_lo_encolado_no_vuelve_a_ser_nuevo_cuando_la_subida_edita_el_fichero(conn, raiz, instancia, falsos):
    _activar(conn, instancia, auto_upload=True)
    f = _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    _cambiar_hora(f)   # the upload remuxes it / retitles its tracks in place
    for _ in range(3):
        _vigilar(conn)
    assert len(falsos["encolados"]) == 1 and len(_avisos(conn)) == 1
    assert _marca(conn, "Oppenheimer")["estado"] == "encolado"


def test_lo_subido_a_mano_no_se_anuncia_otra_vez_si_cambia(conn, raiz, instancia, falsos):
    falsos["checks"] = {"ready": False, "checks": [{"status": "fail"}]}
    _activar(conn, instancia, auto_upload=True)
    f = _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert len(_avisos(conn)) == 1 and falsos["encolados"] == []
    item = conn.execute("SELECT id FROM library_items WHERE item_type = 'movie'").fetchone()["id"]
    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) VALUES (?, 'x', 'x', 'emu', "
                 "'completed')", (item,))   # fixed and uploaded by hand
    conn.commit()
    falsos["checks"] = dict(VERDE)
    _cambiar_hora(f)
    for _ in range(3):
        _vigilar(conn)
    assert len(_avisos(conn)) == 1 and falsos["encolados"] == []


def test_no_se_encola_otra_vez_a_un_tracker_al_que_ya_se_subio(conn, raiz, instancia, falsos):
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    row = dict(conn.execute("SELECT * FROM library_items WHERE item_type = 'movie'").fetchone())
    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) VALUES (?, 'x', 'x', 'emu', "
                 "'completed')", (row["id"],))
    conn.commit()
    rules = intake_folder.get_rules(conn, instancia.id)
    assert intake_folder._queue_if_still_clear(conn, row, rules, {"emu": VERDE}, falsos["campos"], ["emu"],
                                               instancia.id) == ([], "ya se subió (o se está subiendo) a ese tracker")


def test_un_fichero_que_no_se_puede_juzgar_no_para_a_los_demas(conn, raiz, instancia, falsos, monkeypatch):
    real = intake_folder.evaluate

    def falla_con_uno(c, row, rules):
        if "Oppenheimer" in row["path"]:
            raise ValueError("inesperado")
        return real(c, row, rules)

    monkeypatch.setattr(intake_folder, "evaluate", falla_con_uno)
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _dejar(raiz, "Dune.Part.Two.2024.1080p.AMZN.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _vigilar(conn)
    estado, resumen, _ = _vigilar(conn)
    assert estado == "failed" and "inesperado" in resumen   # still reported
    assert len(_avisos(conn)) == 1 and _marca(conn, "Dune") and _marca(conn, "Oppenheimer") is None


@pytest.mark.usefixtures("earlier_intake_clock")
def test_lo_nuevo_solo_por_su_fecha_se_avisa_pero_no_se_sube_solo(conn, raiz, instancia, falsos):
    (raiz / "leeme.txt").unlink()   # fully empty: maybe an unmounted share
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    _dejar(raiz, CON_ID)   # empty when turned on: only its ctime says it is new
    for _ in range(3):
        _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert falsos["encolados"] == []
    assert aviso["body"] == _listo_sin_subir(
        "no hay forma de saber si ya estaba al activar la carpeta (vacía, ilegible o en otro disco): "
        "súbelo tú")


def test_lo_que_no_se_midio_al_activar_no_cuenta_como_que_ya_estaba(conn, raiz, instancia, falsos, monkeypatch):
    real, llamadas = intake_folder._files, []

    def sin_la_fila_la_primera_vez(c, instance_id):   # a sync adds the row between the measure and the marks
        llamadas.append(1)
        return [] if len(llamadas) == 1 else real(c, instance_id)

    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    _dejar(raiz, CON_ID)
    set_setting_canonical(conn, intake_folder._base_key(instancia.id), json.dumps({"desde": time.time() + 3600}))
    conn.commit()
    monkeypatch.setattr(intake_folder, "_files", sin_la_fila_la_primera_vez)
    for _ in range(3):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] != "previo" and len(_avisos(conn)) == 1


def test_la_lista_al_activar_incluye_lo_que_no_se_pudo_mirar(raiz, monkeypatch):
    f = _dejar(raiz, CON_ID)
    monkeypatch.setattr(carpeta.os.path, "isfile", lambda p: False)   # a stat that fails for a moment
    assert list(intake_folder.snapshot(str(raiz))) == [str(f)]


def test_no_se_sube_solo_si_la_subida_leeria_otro_fichero(conn, raiz, instancia, falsos, monkeypatch, tmp_path):
    from emuwarez_uploadrr.services import path_mapping
    fuera = tmp_path / "otra"
    monkeypatch.setattr(path_mapping, "get_path_mappings", lambda conn=None: [{"from": str(raiz), "to": str(fuera)}])
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert falsos["encolados"] == []
    assert aviso["body"] == _listo_sin_subir("es un enlace a un archivo de fuera de la carpeta de entrada: súbelo tú")


def test_no_se_avisa_de_lo_juzgado_con_reglas_que_ya_no_valen(conn, raiz, instancia, falsos, monkeypatch):
    done = _marcado_sin_avisar(conn, raiz, instancia, monkeypatch)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    assert intake_folder._notify(conn, "Entrada", done, instancia.id) == [] and _avisos(conn) == []


def test_si_la_cola_lo_tomo_aunque_diga_que_no_se_anuncia_encolado(conn, raiz, instancia, falsos, monkeypatch):
    def encola_y_falla_despues(c, entries, tracker_ids, **kw):   # the job is committed, then a later step fails
        c.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, lote_id) VALUES (?, 'x', 'x', ?, ?)",
                  (entries[0]["item_id"], tracker_ids[0], kw["batch_id"]))
        c.commit()
        return {"resultados": [{"item_id": entries[0]["item_id"], "tracker": tracker_ids[0], "status": "blocked",
                                "errors": ["boom"]}]}

    monkeypatch.setattr(batches, "enqueue_batch", encola_y_falla_despues)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "Subida encolada" and _marca(conn, "Oppenheimer")["estado"] == "encolado"


def test_mover_la_carpeta_cancela_lo_que_encolo_sola_y_no_empezo(conn, raiz, instancia, falsos, tmp_path):
    """Only its own attempt's jobs (by batch id) and only those still waiting, in the move's own commit. A job the user
    queued for the same file stays."""
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    item, auto = conn.execute("SELECT library_item_id, id FROM upload_jobs").fetchone()
    manual = conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) VALUES "
                          "(?, 'x', 'x', 'nobs', 'queued')", (item,)).lastrowid
    reintento = conn.execute(   # the user's retry of an earlier automatic job keeps its batch id
        "INSERT INTO upload_jobs (library_item_id, title, path, tracker, status, lote_id, retry_of_job_id) "
        "SELECT library_item_id, 'x', 'x', 'nobs', 'queued', lote_id, id FROM upload_jobs WHERE id = ?", (auto,)).lastrowid
    conn.commit()
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    estados = dict(conn.execute("SELECT id, status FROM upload_jobs").fetchall())
    assert estados == {auto: "cancelled", manual: "queued", reintento: "queued"}


def test_mover_la_carpeta_no_cancela_lo_que_ya_empezo(conn, raiz, instancia, falsos, tmp_path):
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    conn.execute("UPDATE upload_jobs SET status = 'preparing'")   # a worker took it: it read the old file already
    conn.commit()
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert [r[0] for r in conn.execute("SELECT status FROM upload_jobs")] == ["preparing"]


def test_lo_que_cambio_entre_la_medida_y_las_marcas_no_cuenta_como_que_ya_estaba(conn, raiz, instancia, falsos,
                                                                                    monkeypatch):
    real, llamadas = intake_folder._files, []

    def otra_firma_la_primera_vez(c, instance_id):   # measured as the old file; a sync then read a new one there
        llamadas.append(1)
        filas = real(c, instance_id)
        return [{**f, "size_bytes": (f["size_bytes"] or 0) + 1} for f in filas] if len(llamadas) == 1 else filas

    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    _dejar(raiz, CON_ID)
    set_setting_canonical(conn, intake_folder._base_key(instancia.id), json.dumps({"desde": time.time() + 3600}))
    conn.commit()
    monkeypatch.setattr(intake_folder, "_files", otra_firma_la_primera_vez)
    for _ in range(3):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] != "previo" and len(_avisos(conn)) == 1


def test_un_recurso_que_se_monta_despues_del_primer_vistazo_no_es_nuevo(conn, raiz, instancia, falsos):
    (raiz / "leeme.txt").unlink()
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    set_setting_canonical(conn, intake_folder._base_key(instancia.id), json.dumps({"desde": time.time() + 3600}))
    conn.commit()
    _vigilar(conn)   # still unmounted: nothing to go by, the baseline waits
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True
    _dejar(raiz, CON_ID)   # mounted now, with a file older than the moment intake started
    for _ in range(3):
        _vigilar(conn)
    assert _avisos(conn) == [] and falsos["encolados"] == [] and _marca(conn, "Oppenheimer")["estado"] == "previo"


def test_en_una_carpeta_montada_sin_videos_lo_que_llega_sube_solo(conn, raiz, instancia, falsos):
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    _dejar(raiz, CON_ID)   # before the first check, in a folder known to be there (it held a text file)
    for _ in range(3):
        _vigilar(conn)
    assert len(falsos["encolados"]) == 1


def test_no_se_sube_solo_si_la_subida_leeria_una_copia_preparada_de_fuera(conn, raiz, instancia, falsos, tmp_path,
                                                                          monkeypatch):
    preparada = _dejar(tmp_path / "subidas", "Oppenheimer.2023.1080p.mkv")
    real = intake_folder._files
    # A copy an earlier upload left, which the worker would read instead of the file in the folder.
    monkeypatch.setattr(intake_folder, "_files", lambda c, i: [{**f, "prepared_path": str(preparada)} for f in real(c, i)])
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert falsos["encolados"] == []
    assert aviso["body"] == _listo_sin_subir("es un enlace a un archivo de fuera de la carpeta de entrada: súbelo tú")


def test_si_no_se_puede_leer_la_cola_la_marca_espera_a_la_siguiente_vuelta(conn, raiz, instancia, falsos, monkeypatch):
    import sqlite3

    def encola_y_falla_despues(c, entries, tracker_ids, **kw):
        c.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, lote_id) VALUES (?, 'x', 'x', ?, ?)",
                  (entries[0]["item_id"], tracker_ids[0], kw["batch_id"]))
        c.commit()
        return {"resultados": [{"item_id": entries[0]["item_id"], "tracker": tracker_ids[0], "status": "blocked",
                                "errors": ["boom"]}]}

    real_settle = intake_folder._settle
    rota = [True]

    def settle(c, row, mark):
        if rota[0] and mark.get("encolando"):
            raise sqlite3.OperationalError("database is locked")
        return real_settle(c, row, mark)

    monkeypatch.setattr(batches, "enqueue_batch", encola_y_falla_despues)
    monkeypatch.setattr(intake_folder, "_settle", settle)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert _avisos(conn) == [] and _marca(conn, "Oppenheimer")["encolando_lote"]   # kept for the next check
    rota[0] = False
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert aviso["title"] == "Subida encolada" and len(conn.execute("SELECT id FROM upload_jobs").fetchall()) == 1


def test_la_lista_al_activar_no_entra_donde_la_biblioteca_no_entra(raiz, monkeypatch):
    f = _dejar(raiz, CON_ID)
    (raiz / "Sample").mkdir()
    monkeypatch.setattr(os, "walk", _walk_que_falla_en(raiz / "Sample", os.walk))
    assert list(intake_folder.snapshot(str(raiz))) == [str(f)]


def _walk_que_falla_en(carpeta, real):
    def walk(top, onerror=None, **kw):
        for folder, subfolders, files in real(top, onerror=onerror, **kw):
            if os.path.realpath(folder) == os.path.realpath(carpeta) and onerror:
                onerror(PermissionError(13, "denegado", folder))
            yield folder, subfolders, files
    return walk


def test_las_filas_que_se_juzgan_traen_la_copia_preparada(conn, raiz, instancia, falsos):
    _activar(conn, instancia)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (fila,) = intake_folder._files(conn, instancia.id)
    assert "prepared_path" in fila   # what the worker would read: _inside_folder needs it


def test_un_fichero_de_antes_de_activar_no_se_sube_solo_aunque_parezca_nuevo(conn, raiz, instancia, falsos):
    """A share that only shows up after the baseline (its mountpoint held a stray file then): old videos on it look new,
    but they were written long before the folder was turned on."""
    _activar(conn, instancia, auto_upload=True)
    f = _dejar(raiz, CON_ID)
    viejo = time.time() - 86400
    os.utime(f, (viejo, viejo))
    for _ in range(3):
        _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert falsos["encolados"] == []
    assert aviso["body"] == _listo_sin_subir("es de antes de activar la carpeta de entrada: súbelo tú")


def test_un_fichero_cambiado_por_otro_antes_del_primer_vistazo_es_nuevo(conn, raiz, instancia, falsos):
    """The list taken when it was turned on keeps what each file was: another one put at that path before the first
    check (a new copy, moved over it) is new. One edited in place (its tracks tagged) is still the one that was there."""
    f = _dejar(raiz, CON_ID)
    editado = _dejar(raiz, "Dune (2021) {tmdb-438631}/Dune.2021.1080p.WEB-DL.mkv")
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    copia = raiz / "copia.tmp"
    copia.write_bytes(b"z" * 20)
    os.replace(copia, f)
    with open(editado, "ab") as fh:   # same inode, another size and time
        fh.write(b"tags")
    for _ in range(3):
        _vigilar(conn)
    assert _marca(conn, "Dune")["estado"] == "previo"
    assert _marca(conn, "Oppenheimer")["estado"] != "previo" and len(_avisos(conn)) == 1


def test_una_carpeta_montada_de_nuevo_no_cambia_lo_que_ya_estaba():
    """A share mounted again can renumber inodes: same size and time is the same file."""
    assert intake_folder._same_file([1, 10, 5], [2, 10, 5])
    assert intake_folder._same_file([1, 10, 5], [1, 30, 9])   # edited in place
    assert not intake_folder._same_file([1, 10, 5], [2, 20, 5])
    assert intake_folder._same_file(None, [2, 20, 5]) and intake_folder._same_file([1, 10, 5], None)


@pytest.mark.usefixtures("earlier_intake_clock")
def test_lo_encolado_que_cancelo_un_traslado_no_se_anuncia(conn, raiz, instancia, falsos, monkeypatch):
    """Queued, then the folder moved and its job was cancelled before the notice: «Subida encolada» would be false,
    and a job the user queued afterwards for the same tracker doesn't make it true."""
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    pasado = []
    real = intake_folder._notify
    monkeypatch.setattr(intake_folder, "_notify", lambda c, folder, done, *_: pasado.append(done) or [])
    _vigilar(conn)
    _vigilar(conn)
    monkeypatch.setattr(intake_folder, "_notify", real)
    (done,) = pasado
    assert done[0][1].get("encolado") == ["emu"]
    item, job = conn.execute("SELECT library_item_id, id FROM upload_jobs").fetchone()
    conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE id = ?", (job,))
    conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) VALUES "
                 "(?, 'x', 'x', 'emu', 'queued')", (item,))   # queued by hand afterwards: not this attempt's
    conn.commit()
    intake_folder.folder_moved(conn, instancia.id, {})   # bumps the generation, like the move that cancelled it
    conn.commit()
    assert intake_folder._notify(conn, "Entrada", done, instancia.id) == [] and _avisos(conn) == []
    conn.execute("UPDATE upload_jobs SET status = 'queued' WHERE id = ?", (job,))   # its own job still waits: announced
    conn.commit()
    assert len(intake_folder._notify(conn, "Entrada", done, instancia.id)) == 1


def test_un_trabajo_que_no_pudo_arrancar_no_cuenta_como_encolado(conn, raiz, instancia, falsos, monkeypatch):
    """The queue wrote the job but its thread couldn't start (failed, never started): not «Subida encolada»."""
    encolar = batches.enqueue_batch

    def sin_hilo(conn_, entries, tracker_ids, **kw):
        respuesta = encolar(conn_, entries, tracker_ids, **kw)
        conn_.execute("UPDATE upload_jobs SET status = 'failed'")   # what _lanzar_trabajo leaves
        conn_.commit()
        for r in respuesta["resultados"]:
            r.update(status="blocked", errors=["No se pudo arrancar la subida"])
        return respuesta

    monkeypatch.setattr(batches, "enqueue_batch", sin_hilo)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    marca = _marca(conn, "Oppenheimer")
    assert marca["estado"] == "listo" and marca["sin_subir_solo"]
    assert [a["title"] for a in _avisos(conn)] == ["Listo para subir"]



def test_la_carpeta_no_cuenta_como_encolado_si_el_despachador_se_ha_cerrado(
        conn, raiz, instancia, falsos, subidas_reales, monkeypatch):
    from emuwarez_uploadrr.services import nomenclature, trackers, upload_queue

    monkeypatch.setattr(batches, "enqueue_batch", _REAL_BATCH)
    monkeypatch.setattr(trackers, "motivo_para_no_subir", lambda *a: None)
    monkeypatch.setattr(source_assistant, "update_nomenclature_fields_preview", lambda *a, **kw: {})
    monkeypatch.setattr(nomenclature, "save_manual_nomenclature_fields", lambda *a, **kw: None)
    monkeypatch.setattr(upload_queue, "_sin_tipo_en_su_tracker", lambda *a: False)
    monkeypatch.setattr(upload_queue, "_season_upload_preconditions", lambda *a: [])
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    upload_queue.stop_dispatching_uploads()
    try:
        outcome = _vigilar(conn)
    finally:
        upload_queue.start_dispatching_uploads()

    job = conn.execute("SELECT status, started_at, error_message FROM upload_jobs").fetchone()
    assert job is not None, outcome
    assert job["status"] == "failed" and job["started_at"] is None
    assert "apagando" in job["error_message"]
    marca = _marca(conn, "Oppenheimer")
    assert marca["estado"] == "listo" and not marca.get("encolado")
    assert "apagando" in marca["sin_subir_solo"]
    assert [a["title"] for a in _avisos(conn)] == ["Listo para subir"]


def test_la_lista_al_activar_conserva_un_video_que_no_se_puede_medir(raiz, monkeypatch):
    f = _dejar(raiz, CON_ID)
    monkeypatch.setattr(intake_folder, "_identity", lambda path: None)   # its stat fails right then
    assert intake_folder.snapshot(str(raiz)) == {str(f): None}


def test_la_lista_al_activar_no_entra_en_las_carpetas_de_un_disco(raiz, monkeypatch):
    from emuwarez_uploadrr.services.library import carpeta
    _dejar(raiz, "Peli (2020)/BDMV/BACKUP/STREAM/00001.m2ts")
    monkeypatch.setattr(carpeta, "_videos", lambda root: [])
    assert intake_folder._video_names(str(raiz)) == set()


def test_un_fichero_que_ya_estaba_en_un_recurso_montado_despues_no_se_sube_solo(conn, raiz, instancia, falsos,
                                                                                monkeypatch):
    """The list said the folder was empty (only a local placeholder: the share wasn't mounted). A file of the share whose
    time a tool moved forward still has the entry it had: announced, never uploaded alone."""
    f = _dejar(raiz, CON_ID)
    monkeypatch.setattr(intake_folder, "snapshot", lambda url: {})
    _activar(conn, instancia, auto_upload=True)
    monkeypatch.setattr(intake_folder, "_in_folder_before", lambda path, rules: True)   # its ctime: before turning on
    futuro = time.time() + 120
    os.utime(f, (futuro, futuro))
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    assert _marca(conn, "Oppenheimer")["sin_subir_solo"] == "es de antes de activar la carpeta de entrada: súbelo tú"


def test_la_entrada_de_un_fichero_se_mira_en_el_disco(tmp_path):
    f = tmp_path / "a.mkv"
    f.write_bytes(b"x")
    assert intake_folder._in_folder_before(str(f), {"activada": time.time() + 60})
    assert not intake_folder._in_folder_before(str(f), {"activada": time.time() - 60})
    assert intake_folder._in_folder_before(str(tmp_path / "no-existe"), {"activada": time.time() - 60})
    assert not intake_folder._in_folder_before(str(f), {"activada": 0})


def test_moverla_mientras_otro_la_mueve_toma_la_lista_de_su_destino(conn, raiz, instancia, isolated_db, tmp_path,
                                                                      monkeypatch):
    """The path was read before the lock; another edit moved the folder meanwhile. Going back to the first path still
    lists what is there, instead of leaving no list (everything there judged by date)."""
    from emuwarez_uploadrr.services import instances
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    _dejar(raiz, CON_ID)
    otra_ruta = tmp_path / "otra"
    otra_ruta.mkdir()
    real, llamadas = instances.get_instance, []

    def otro_la_mueve(c, instance_id):
        found = real(c, instance_id)
        llamadas.append(1)
        if len(llamadas) == 1:
            otra = connect(isolated_db / "emuwarez_uploadrr.db")
            otra.execute("UPDATE instances SET url = ? WHERE id = ?", (str(otra_ruta), instance_id))
            otra.commit()
            otra.close()
        return found

    monkeypatch.setattr(instances, "get_instance", otro_la_mueve)
    instances.update_instance(conn, instancia.id, url=str(raiz))
    base = json.loads(get_setting_raw(conn, intake_folder._base_key(instancia.id)))
    assert list(base["ficheros"]) == [str(raiz / CON_ID)] and base["dispositivo"] == intake_folder._device(str(raiz))


def test_si_el_lote_dice_encolado_solo_para_uno_cuenta_lo_que_de_verdad_tomo(conn, raiz, instancia, falsos,
                                                                              monkeypatch):
    """One tracker answered «queued», the other's job was written but its answer lost: both are queued."""
    monkeypatch.setattr(intake_folder.trackers, "motivo_para_no_subir", lambda conn, t: None)
    encolar = batches.enqueue_batch

    def pierde_la_segunda(conn_, entries, tracker_ids, **kw):
        respuesta = encolar(conn_, entries, tracker_ids, **kw)
        respuesta["resultados"][1].update(status="blocked", errors=["read after commit failed"])
        return respuesta

    monkeypatch.setattr(batches, "enqueue_batch", pierde_la_segunda)
    _activar(conn, instancia, auto_upload=True, trackers=["emu", "nobs"])
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert sorted(_marca(conn, "Oppenheimer")["encolado"]) == ["emu", "nobs"]


def test_cancelar_al_mover_cierra_el_aviso_del_lote(conn, raiz, instancia, falsos, tmp_path, monkeypatch):
    """«Una por lote»: the job the move cancels may be the batch's last live one, so its notice is asked for."""
    from emuwarez_uploadrr.services.instances import update_instance
    pedidos = []
    monkeypatch.setattr(batches, "notify_if_its_batch_finishes", lambda job_id: pedidos.append(job_id) or False)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (job,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs")]
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert pedidos == [job]


def test_el_lote_del_intento_en_curso_manda_sobre_uno_anterior():
    assert intake_folder._attempt_batch({"encolando": ["emu"], "encolando_lote": "nuevo", "lote": "viejo"}) == "nuevo"
    assert intake_folder._attempt_batch({"lote": "viejo"}) == "viejo"
    assert intake_folder._attempt_batch({}) is None


def test_un_recurso_montado_despues_de_la_base_no_trae_nada_nuevo(conn, raiz, instancia, falsos, monkeypatch):
    """The baseline was taken on the mount point's own disk (only a placeholder there); then the share is mounted on
    it: another device. Its files are taken as already there, not announced, let alone uploaded."""
    _activar(conn, instancia, auto_upload=True)
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: [real(root)[0] + 1, real(root)[1]])   # the share, now mounted
    monkeypatch.setattr(intake_folder, "_appeared_after", lambda path, since: False)   # its entries are old
    _dejar(raiz, CON_ID)
    for _ in range(4):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"
    assert _avisos(conn) == [] and falsos["encolados"] == []


@pytest.mark.usefixtures("earlier_intake_clock")
def test_lo_que_llega_mientras_cambia_el_recurso_se_avisa_sin_subirse_solo(conn, raiz, instancia, falsos, monkeypatch):
    _activar(conn, instancia, auto_upload=True)
    _vigilar(conn)
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: [real(root)[0] + 1, real(root)[1]])
    _dejar(raiz, CON_ID)   # its entry is newer than the last look at the folder
    for _ in range(4):
        _vigilar(conn)
    assert falsos["encolados"] == [] and [a["title"] for a in _avisos(conn)] == ["Listo para subir"]
    assert "súbelo tú" in _marca(conn, "Oppenheimer")["sin_subir_solo"]


def test_no_se_sube_solo_si_la_subida_leeria_otra_copia_dentro_de_la_carpeta(conn, raiz, instancia, falsos, monkeypatch):
    preparada = _dejar(raiz, "preparadas/Oppenheimer.2023.1080p.mkv")   # inside the folder, but another file
    real = intake_folder._files
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    monkeypatch.setattr(intake_folder, "_files", lambda c, i: [
        {**f, "prepared_path": str(preparada)} if "Oppenheimer (2023)" in f["path"] else f for f in real(c, i)])
    for _ in range(3):
        _vigilar(conn)
    assert falsos["encolados"] == []
    assert "la subida leería otro archivo" in _marca(conn, "Oppenheimer (2023)")["sin_subir_solo"]


def test_borrar_la_carpeta_cancela_lo_que_encolo_sola(conn, raiz, instancia, falsos):
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    item, auto = conn.execute("SELECT library_item_id, id FROM upload_jobs").fetchone()
    manual = conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) VALUES "
                          "(?, 'x', 'x', 'nobs', 'queued')", (item,)).lastrowid
    conn.commit()
    remove_instance(conn, instancia.id)
    estados = dict(conn.execute("SELECT id, status FROM upload_jobs").fetchall())
    assert estados == {auto: "cancelled", manual: "queued"}


def test_reactivarla_no_pierde_de_quien_es_lo_encolado(conn, raiz, instancia, falsos, tmp_path):
    """Switched off and on again: its files are «already there» now, but a job it queued earlier is still its own, so a
    move still cancels it."""
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    intake_folder.save_rules(conn, instancia.id, {"enabled": False, "trackers": ["emu"]})
    _activar(conn, instancia, auto_upload=True)
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert [r[0] for r in conn.execute("SELECT status FROM upload_jobs")] == ["cancelled"]


def test_si_falla_la_base_a_medias_no_se_pierde_la_lista(conn, raiz, instancia, falsos, monkeypatch):
    _dejar(raiz, CON_ID)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    lista = get_setting_raw(conn, intake_folder._base_key(instancia.id))
    real = intake_folder.set_setting

    def falla_al_guardar_las_reglas(c, key, value):   # after the list was deleted, the last write fails
        if key == intake_folder._key(instancia.id):
            raise RuntimeError("disk full")
        return real(c, key, value)

    monkeypatch.setattr(intake_folder, "set_setting", falla_al_guardar_las_reglas)
    _vigilar(conn)
    conn.commit()   # what the scheduler does after the task
    assert get_setting_raw(conn, intake_folder._base_key(instancia.id)) == lista
    monkeypatch.setattr(intake_folder, "set_setting", real)
    _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"


def test_el_aviso_no_nombra_el_tracker_cuya_subida_se_cancelo(conn, raiz, instancia, falsos, monkeypatch):
    monkeypatch.setattr(intake_folder.trackers, "motivo_para_no_subir", lambda conn, t: None)
    _activar(conn, instancia, auto_upload=True, trackers=["emu", "nobs"])
    _dejar(raiz, CON_ID)
    pasado = []
    real = intake_folder._notify
    monkeypatch.setattr(intake_folder, "_notify", lambda c, folder, done, *_: pasado.append(done) or [])
    _vigilar(conn)
    _vigilar(conn)
    monkeypatch.setattr(intake_folder, "_notify", real)
    (done,) = pasado
    conn.execute("UPDATE upload_jobs SET status = 'cancelled' WHERE tracker = 'nobs'")
    conn.commit()
    intake_folder._notify(conn, "Entrada", done, instancia.id)
    (aviso,) = _avisos(conn)
    assert "eMuwarez" in aviso["body"] and "N.O.B.S" not in aviso["body"]


def test_lo_que_queda_por_identificar_es_de_esa_carpeta(conn, raiz, instancia, falsos, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import library
    from emuwarez_uploadrr.services.library import carpeta as carpeta_mod
    _dejar(raiz, SIN_ID)
    library.sync_instance(conn, instancia)
    conn.execute("UPDATE library_items SET tmdb_id = NULL, raw_json = '{}' WHERE item_type = 'movie'")   # still to do
    conn.commit()
    llamadas = []
    monkeypatch.setattr(carpeta_mod, "contar_pendientes", lambda c, instance_id=None: llamadas.append(instance_id) or 0)
    carpeta_mod.identificar_pendientes(conn, segundos=1, instance_id=instancia.id)
    assert llamadas and set(llamadas) == {instancia.id}


def test_un_reinicio_que_cambia_el_dispositivo_no_vuelve_a_anunciar_nada(conn, raiz, instancia, falsos, monkeypatch):
    """A NAS reboot can renumber the share's device (btrfs, ZFS, FUSE), and the app restarts with it: what was already
    announced or queued keeps its mark, is not announced again, and keeps its batch id."""
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    antes = _marca(conn, "Oppenheimer")
    assert antes["estado"] == "encolado" and len(_avisos(conn)) == 1
    intake_folder._SEEN_AT.clear()   # the restart
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: [real(root)[0] + 1, real(root)[1]])
    for _ in range(4):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer") == antes and len(_avisos(conn)) == 1 and len(falsos["encolados"]) == 1


def test_no_sube_sola_la_copia_que_tomo_la_ficha_de_otra(conn, raiz, instancia, falsos):
    """A copy matched to the identified one only by title and year inherits its record, not its «id» origin: it
    waits for the user instead of uploading alone."""
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Oppenheimer.2023.2160p.AMZN.WEB-DL.DDP5.1.H.265-GRUPO.mkv")   # no id of its own
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    filas = {r["path"].rsplit("/", 1)[-1]: dict(r) for r in conn.execute(
        "SELECT * FROM library_items WHERE item_type = 'movie'").fetchall()}
    copia = filas["Oppenheimer.2023.2160p.AMZN.WEB-DL.DDP5.1.H.265-GRUPO.mkv"]
    propia = next(f for nombre, f in filas.items() if "1080p" in nombre)
    assert copia["tmdb_id"] == propia["tmdb_id"] == "872585"
    assert intake_folder._identified_by(conn, copia) == "copia"
    assert intake_folder._identified_by(conn, propia) == "id"
    assert len(falsos["encolados"]) == 1
    assert _listo_sin_subir("tomó la ficha de otra copia con el mismo título y año: confírmala tú") in [
        a["body"] for a in _avisos(conn)]


def test_un_montaje_bind_del_mismo_disco_tambien_cuenta_como_recurso_montado(conn, raiz, instancia, falsos,
                                                                            monkeypatch):
    """A bind mount of the same filesystem keeps the device but puts another directory at the root: its files are
    taken as already there too."""
    _activar(conn, instancia, auto_upload=True)
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: [real(root)[0], real(root)[1] + 1])
    monkeypatch.setattr(intake_folder, "_appeared_after", lambda path, since: False)   # its entries are old
    _dejar(raiz, CON_ID)
    for _ in range(4):
        _vigilar(conn)
    assert _marca(conn, "Oppenheimer")["estado"] == "previo"
    assert _avisos(conn) == [] and falsos["encolados"] == []


@pytest.mark.usefixtures("earlier_intake_clock")
def test_un_recurso_montado_antes_de_la_primera_comprobacion_no_se_sube_solo(conn, raiz, instancia, falsos,
                                                                              monkeypatch):
    """Turned on over the mount point's own disk (a placeholder: an empty list), the share is mounted before the
    first check. That list is another disk's: the check goes by when each entry appeared, and nothing goes up alone."""
    _dejar(raiz, ".keep")
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: [real(root)[0] + 1, real(root)[1]])   # mounted
    _dejar(raiz, CON_ID)   # on the share; a tool left its times after the activation
    for _ in range(4):
        _vigilar(conn)
    assert falsos["encolados"] == [] and [a["title"] for a in _avisos(conn)] == ["Listo para subir"]


@pytest.mark.usefixtures("earlier_intake_clock")
def test_sin_poder_leer_la_identidad_al_activar_la_lista_no_basta_para_subir_solo(conn, raiz, instancia, falsos,
                                                                                  monkeypatch):
    """The root's identity couldn't be read when it was listed: the list can't be told from the mount point's own
    disk, so the first check goes by date."""
    _dejar(raiz, ".keep")
    real = intake_folder._device
    monkeypatch.setattr(intake_folder, "_device", lambda root: None)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"], "auto_upload": True})
    monkeypatch.setattr(intake_folder, "_device", real)
    _dejar(raiz, CON_ID)
    for _ in range(4):
        _vigilar(conn)
    assert falsos["encolados"] == [] and [a["title"] for a in _avisos(conn)] == ["Listo para subir"]


def test_la_base_espera_a_poder_leer_la_identidad_de_la_carpeta(conn, raiz, instancia, falsos, monkeypatch):
    """At the check the root can't be read (a share dropping): the baseline waits instead of being taken without the
    identity that later tells a mount apart."""
    real = intake_folder._device
    _dejar(raiz, CON_ID)   # already there: listed
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    monkeypatch.setattr(intake_folder, "_device", lambda root: None)
    _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True
    monkeypatch.setattr(intake_folder, "_device", real)
    _vigilar(conn)
    reglas = intake_folder.get_rules(conn, instancia.id)
    assert reglas["base_pendiente"] is False and reglas["dispositivo"] == real(str(raiz))
    assert _marca(conn, "Oppenheimer")["estado"] == "previo" and _avisos(conn) == []


def test_mover_la_carpeta_cancela_lo_que_encolo_sola_aunque_la_cola_lo_enlace_a_un_fallo_anterior(
        conn, raiz, instancia, falsos, tmp_path):
    """The queue links a new job to an earlier failed one of the same item (`retry_of_job_id`): it is still the
    attempt's own, and a move cancels it."""
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    from emuwarez_uploadrr.services import library
    _dejar(raiz, CON_ID)
    library.sync_instance(conn, instancia)
    item = conn.execute("SELECT id FROM library_items WHERE item_type = 'movie'").fetchone()[0]
    falsos["reintento_de"] = conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) "
                                          "VALUES (?, 'x', 'x', 'emu', 'failed')", (item,)).lastrowid
    conn.commit()
    _vigilar(conn)
    _vigilar(conn)
    (auto,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs WHERE status = 'queued'").fetchall()]
    assert _marca(conn, "Oppenheimer")["trabajos"] == [auto]
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (auto,)).fetchone()[0] == "cancelled"


def test_si_el_registro_falla_la_cancelacion_se_anuncia_igual(conn, raiz, instancia, falsos, tmp_path, monkeypatch):
    from emuwarez_uploadrr.services import events, upload_execution
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (auto,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs").fetchall()]
    publicados = []

    def falla(*a, **k):
        raise OSError("disco lleno")
    monkeypatch.setattr(upload_execution, "append_upload_log", falla)
    monkeypatch.setattr(events, "publish", lambda evento, datos=None, **_: publicados.append((evento, datos)))
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert (events.EVENT_UPLOAD_STATUS, {"job_id": auto, "status": "cancelled", "stage": "cancelled"}) in publicados


def test_otro_fichero_puesto_donde_estaba_uno_que_no_se_leyo_al_activar_es_nuevo(conn, raiz, instancia, falsos,
                                                                                 monkeypatch):
    """The list kept the missed file's identity: another file at that path when it shows up is new."""
    from emuwarez_uploadrr.services import library
    f = _dejar(raiz, CON_ID)
    real, veces = library.sync_instance_con_candado, []

    def sin_verlo(c, instance_id):
        veces.append(1)
        return None if len(veces) == 1 else real(c, instance_id)

    monkeypatch.setattr(library, "sync_instance_con_candado", sin_verlo)
    _activar(conn, instancia)   # its first check lists it as absent
    assert list(intake_folder._absent(conn, instancia.id)) == [str(f)]
    otro = _dejar(raiz, "otro.tmp", n=20)
    os.replace(otro, f)   # replaced before the library sees it: another inode and size
    for _ in range(5):
        _vigilar(conn)
    assert [a["title"] for a in _avisos(conn)] == ["Listo para subir"]
    assert get_setting_raw(conn, intake_folder._absent_key(instancia.id)) is None


def test_si_todo_lo_que_encolo_ya_fallo_el_aviso_no_dice_encolado(conn, raiz, instancia, falsos):
    falsos["empieza_y_falla"] = True
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (aviso,) = _avisos(conn)
    assert (aviso["title"], aviso["body"]) == (
        "Ya no está en cola",
        "Nuevo en «Entrada»: se encoló solo, pero esa subida ya no sigue en cola (se canceló o falló).")


def test_lo_de_un_disco_montado_en_una_subcarpeta_no_se_sube_solo(conn, raiz, instancia, falsos, monkeypatch):
    """A share mounted on a subfolder leaves the root's identity as it was: its files are told apart by their own
    device, and none goes up alone."""
    _activar(conn, instancia, auto_upload=True)
    f = _dejar(raiz, CON_ID)
    real_stat = os.stat

    class Otro:
        def __init__(self, st):
            self._st = st

        def __getattr__(self, name):
            return self._st.st_dev + 1 if name == "st_dev" else getattr(self._st, name)

    monkeypatch.setattr(intake_folder.os, "stat",
                        lambda p, *a, **k: Otro(real_stat(p, *a, **k)) if str(p) == str(f) else real_stat(p, *a, **k))
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    assert _avisos(conn)[0]["body"] == _listo_sin_subir(
        "está en otro disco montado dentro de la carpeta de entrada: súbelo tú")


def test_un_montaje_durante_el_escaneo_de_la_base_la_deja_pendiente(conn, raiz, instancia, falsos, monkeypatch):
    real, lecturas = intake_folder._device, []

    def cambia_a_media(root):
        lecturas.append(1)
        return real(root) if len(lecturas) == 1 else [real(root)[0] + 1, real(root)[1]]   # mounted mid-scan
    _dejar(raiz, CON_ID)
    intake_folder.save_rules(conn, instancia.id, {"enabled": True, "trackers": ["emu"]})
    monkeypatch.setattr(intake_folder, "_device", cambia_a_media)
    _vigilar(conn)
    assert intake_folder.get_rules(conn, instancia.id)["base_pendiente"] is True


def test_mover_la_carpeta_antes_de_apuntar_el_intento_cancela_lo_suyo(conn, raiz, instancia, falsos, tmp_path,
                                                                       monkeypatch):
    """A move right after the queue took the job, before the check stored what it took: the job, linked by the queue
    to an earlier failure of the item, is still cancelled (its id went into the mark under the locks)."""
    from emuwarez_uploadrr.services import library
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    library.sync_instance(conn, instancia)
    item = conn.execute("SELECT id FROM library_items WHERE item_type = 'movie'").fetchone()[0]
    falsos["reintento_de"] = conn.execute("INSERT INTO upload_jobs (library_item_id, title, path, tracker, status) "
                                          "VALUES (?, 'x', 'x', 'emu', 'failed')", (item,)).lastrowid
    conn.commit()
    (tmp_path / "nueva").mkdir()

    def se_mueve_antes(c, row):
        # Its id is already in the mark, stored under the locks: the move doesn't depend on the batch rule.
        assert _marca(c, "Oppenheimer")["trabajos"] == [r[0] for r in c.execute(
            "SELECT id FROM upload_jobs WHERE lote_id IS NOT NULL").fetchall()]
        update_instance(c, instancia.id, url=str(tmp_path / "nueva"))
        return None   # the check can't tell now
    monkeypatch.setattr(intake_folder, "_queued_by_attempt", se_mueve_antes)
    _vigilar(conn)
    _vigilar(conn)
    (auto,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs WHERE lote_id IS NOT NULL").fetchall()]
    assert conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (auto,)).fetchone()[0] == "cancelled"


def test_un_reintento_del_usuario_en_el_mismo_lote_no_es_del_intento(conn, raiz, instancia, falsos, tmp_path):
    """A mark that only names its batch: a retry the user made of the attempt's job keeps that batch, and a move
    doesn't cancel it; the attempt's own job, even one linked to an earlier failure, is cancelled."""
    from emuwarez_uploadrr.services import library
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    library.sync_instance(conn, instancia)
    item = conn.execute("SELECT id FROM library_items WHERE item_type = 'movie'").fetchone()[0]
    nuevo = "INSERT INTO upload_jobs (library_item_id, title, path, tracker, status, lote_id, retry_of_job_id) " \
            "VALUES (?, 'x', 'x', ?, ?, ?, ?)"
    antes = conn.execute(nuevo, (item, "emu", "failed", None, None)).lastrowid
    propio = conn.execute(nuevo, (item, "nobs", "queued", "lote1", antes)).lastrowid
    fallido = conn.execute(nuevo, (item, "emu", "failed", "lote1", None)).lastrowid
    del_usuario = conn.execute(nuevo, (item, "emu", "queued", "lote1", fallido)).lastrowid
    fila = conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (item,)).fetchone()
    raw = json.loads(fila[0])
    raw["entrada"] = {"estado": "encolado", "encolado": ["emu", "nobs"], "lote": "lote1", "firma": "x"}
    conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps(raw), item))
    conn.commit()
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    estado = dict(conn.execute("SELECT id, status FROM upload_jobs").fetchall())
    assert estado[propio] == "cancelled"
    assert estado[del_usuario] == "queued"


def test_el_lote_guardado_por_la_carpeta_no_cancela_un_reintento_del_usuario(conn, raiz, instancia, falsos, tmp_path):
    """By the batch ids the folder stored, with no row left: its own job is cancelled, the user's retry isn't, and the
    key goes with the move."""
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    nuevo = "INSERT INTO upload_jobs (library_item_id, title, path, tracker, status, lote_id, retry_of_job_id) " \
            "VALUES (NULL, 'x', 'x', ?, ?, ?, ?)"
    propio = conn.execute(nuevo, ("nobs", "queued", "lote1", None)).lastrowid
    fallido = conn.execute(nuevo, ("emu", "failed", "lote1", None)).lastrowid
    del_usuario = conn.execute(nuevo, ("emu", "queued", "lote1", fallido)).lastrowid
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)",
                 (intake_folder._batches_key(instancia.id), json.dumps(["lote1"])))
    conn.commit()
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    estado = dict(conn.execute("SELECT id, status FROM upload_jobs").fetchall())
    assert estado[propio] == "cancelled"
    assert estado[del_usuario] == "queued"
    assert intake_folder._stored_batches(conn, instancia.id) == []


def test_un_montaje_del_mismo_disco_en_una_subcarpeta_no_se_sube_solo(conn, raiz, instancia, falsos, monkeypatch,
                                                                        tmp_path):
    """A bind mount of the same disk keeps the device number: the mount table tells it apart (spaces come escaped)."""
    tabla = tmp_path / "mountinfo"
    montada = raiz / "otra cosa"
    tabla.write_text("22 1 8:1 / / rw - ext4 /dev/sda1 rw\n"
                     f"40 22 8:1 /x {str(montada).replace(' ', chr(92) + '040')} rw - ext4 /dev/sda1 rw\n")
    monkeypatch.setattr(intake_folder, "MOUNTINFO", str(tabla))
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "otra cosa/" + CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    assert _avisos(conn)[0]["body"] == _listo_sin_subir(
        "está en otro disco montado dentro de la carpeta de entrada: súbelo tú")


def test_sin_tabla_de_montajes_no_se_sube_solo(conn, raiz, instancia, falsos, monkeypatch, tmp_path):
    """Without the mount table a bind mount of the same disk can't be ruled out: announced, not uploaded alone."""
    monkeypatch.setattr(intake_folder, "MOUNTINFO", str(tmp_path / "no-existe"))
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert falsos["encolados"] == []
    assert _avisos(conn)[0]["body"] == _listo_sin_subir(
        "no se pudo leer la tabla de montajes para descartar un disco montado dentro: súbelo tú")


def test_otra_pelicula_en_la_misma_ruta_no_hereda_la_identificacion(conn, raiz, instancia, falsos, monkeypatch):
    """The record was put on one file; another put at the same path later (another inode) doesn't go up alone on it."""
    real = carpeta.identificar
    _activar(conn, instancia, auto_upload=True)
    f = _dejar(raiz, CON_ID)

    def y_lo_cambian(*a, **k):
        r = real(*a, **k)
        st = os.stat(f)
        nuevo = raiz / "otro.tmp"
        nuevo.write_bytes(b"y" * (st.st_size + 2))
        os.utime(nuevo, (st.st_atime, st.st_mtime + 5))
        os.replace(nuevo, f)
        return r
    monkeypatch.setattr(carpeta, "identificar", y_lo_cambian)
    for _ in range(3):
        _vigilar(conn)
    assert falsos["encolados"] == []
    assert _avisos(conn)[0]["body"] == _listo_sin_subir(
        "el archivo no es el que se identificó (otro ocupa su ruta): confirma su ficha tú")


def test_otra_pelicula_puesta_mientras_responde_tmdb_no_hereda_la_identificacion(conn, raiz, instancia, falsos,
                                                                                monkeypatch):
    """The file is read before TMDb answers: one put at its path during that call is not the one identified."""
    from emuwarez_uploadrr.services.library.carpeta import huella_de_fichero, otro_fichero
    _activar(conn, instancia)
    f = _dejar(raiz, SIN_ID)
    for _ in range(2):
        _vigilar(conn)
    (pelicula,) = [r[0] for r in conn.execute("SELECT id FROM library_items WHERE item_type = 'movie'").fetchall()]
    real = tmdb.get_details

    def y_lo_cambian(*a, **k):
        st = os.stat(f)
        nuevo = raiz / "otro.tmp"
        nuevo.write_bytes(b"y" * (st.st_size + 2))
        os.replace(nuevo, f)
        return real(*a, **k)
    monkeypatch.setattr(tmdb, "get_details", y_lo_cambian)
    carpeta.identificar(conn, pelicula, "872585", origen="usuario")
    raw = json.loads(conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (pelicula,)).fetchone()[0])
    assert otro_fichero(raw["fichero_identificado"], huella_de_fichero(str(f)))


def test_un_capitulo_con_el_id_de_otro_titulo_no_se_sube_solo(conn, raiz, instancia, falsos, monkeypatch):
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 01/Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _vigilar(conn)
    _vigilar(conn)
    assert len(falsos["encolados"]) == 1
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 01 {tvdb-1}/"
                 "Shogun.2024.S01E02.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _vigilar(conn)
    _vigilar(conn)
    assert len(falsos["encolados"]) == 1
    capitulo = dict(conn.execute("SELECT * FROM library_items WHERE item_type = 'episode' AND path LIKE '%E02%'")
                    .fetchone())
    assert intake_folder._identified_by(conn, capitulo) == "otro_titulo"


def test_el_resumen_no_cuenta_como_encolado_lo_que_ya_no_sigue_en_cola(conn, raiz, instancia, falsos):
    falsos["empieza_y_falla"] = True   # queued, then failed before the notice
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    resultado = intake_folder._check_folder(conn, instancia, intake_folder.get_rules(conn, instancia.id))
    assert _avisos(conn)[0]["title"] == "Ya no está en cola"
    assert resultado["encolados"] == 0


def test_mover_cancela_lo_encolado_aunque_la_biblioteca_haya_quitado_su_fila(conn, raiz, instancia, falsos, tmp_path):
    from emuwarez_uploadrr.services.instances import update_instance
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (auto,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs").fetchall()]
    conn.execute("UPDATE upload_jobs SET library_item_id = NULL")   # the sync dropped the file's row
    conn.execute("DELETE FROM library_items WHERE item_type = 'movie'")
    conn.commit()
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (auto,)).fetchone()[0] == "cancelled"


def test_mover_cancela_lo_encolado_aunque_no_se_apuntara_al_encolarlo(conn, raiz, instancia, falsos, tmp_path,
                                                                       monkeypatch):
    """The ids couldn't be stored right after the queue took them (a failed write): settling the attempt stores them,
    so a move after the library dropped the row still cancels them."""
    from emuwarez_uploadrr.services.instances import update_instance
    monkeypatch.setattr(intake_folder, "_note_jobs", lambda *a, **k: None)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (auto,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs").fetchall()]
    conn.execute("UPDATE upload_jobs SET library_item_id = NULL")   # the sync dropped the file's row
    conn.execute("DELETE FROM library_items WHERE item_type = 'movie'")
    conn.commit()
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (auto,)).fetchone()[0] == "cancelled"


def test_mover_cancela_lo_encolado_aunque_la_fila_se_fuera_antes_de_apuntarlo(conn, raiz, instancia, falsos,
                                                                              tmp_path, monkeypatch):
    """Its ids weren't stored and the library dropped the row before the attempt was settled: the batch id the folder
    kept before queuing still finds the job."""
    from emuwarez_uploadrr.services.instances import update_instance

    def se_va_la_fila(conn_, row, *a, **k):
        conn_.execute("UPDATE upload_jobs SET library_item_id = NULL")
        conn_.execute("DELETE FROM library_items WHERE id = ?", (row["id"],))
        conn_.commit()
    monkeypatch.setattr(intake_folder, "_note_jobs", se_va_la_fila)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (auto,) = [r[0] for r in conn.execute("SELECT id FROM upload_jobs").fetchall()]
    (tmp_path / "nueva").mkdir()
    update_instance(conn, instancia.id, url=str(tmp_path / "nueva"))
    assert conn.execute("SELECT status FROM upload_jobs WHERE id = ?", (auto,)).fetchone()[0] == "cancelled"


def test_un_nombre_con_dos_ids_distintos_no_cuenta_como_identificado(tmp_path):
    from emuwarez_uploadrr.services.library import carpeta as c
    assert c._ids(["Film [tmdb-100]/Film [tmdb-200].mkv"], [], "movie", str(tmp_path)) == {}


def test_la_tabla_de_montajes_solo_se_corta_por_saltos_de_linea(monkeypatch, tmp_path):
    tabla = tmp_path / "mountinfo"
    tabla.write_text("40 22 8:1 /x /entrada/otra\u2028cosa rw - ext4 /dev/sda1 rw\n", encoding="utf-8")
    monkeypatch.setattr(intake_folder, "MOUNTINFO", str(tabla))
    assert intake_folder._mount_points() == ["/entrada/otra\u2028cosa"]


def test_un_inodo_nuevo_con_el_mismo_tamano_y_hora_es_el_mismo_fichero():
    """Some shares give the same file a new inode (CIFS without server inodes, FUSE after a restart): only a new inode
    with another size or time is another file; a record from before this was kept trusts the file."""
    from emuwarez_uploadrr.services.library import carpeta as c
    assert not c.otro_fichero({"ino": 1, "firma": "10:5"}, {"ino": 2, "firma": "10:5"})
    assert not c.otro_fichero({"ino": 1, "firma": "10:5"}, {"ino": 1, "firma": "12:6"})   # written while identified
    assert c.otro_fichero({"ino": 1, "firma": "10:5"}, {"ino": 2, "firma": "12:6"})
    assert c.otro_fichero({"ino": 1, "firma": "10:5"}, None)
    assert not c.otro_fichero(None, {"ino": 2, "firma": "12:6"})
    # Records from before nanoseconds were kept have whole seconds.
    assert not c.otro_fichero({"ino": 1, "firma": "10:5"}, {"ino": 2, "firma": "10:5000000007"})
    assert c.otro_fichero({"ino": 1, "firma": "10:5"}, {"ino": 2, "firma": "10:6000000007"})


def test_si_la_raiz_cambia_de_recurso_antes_de_encolar_no_se_sube_sola(conn, raiz, instancia, falsos, monkeypatch):
    """A share or bind mount over the folder itself between the check and the queue: not queued."""
    real = intake_folder._device
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    otra = [real(str(raiz))[0], real(str(raiz))[1] + 1]
    real_qc = intake_folder._queue_if_still_clear

    def montan_encima(*a, **k):
        monkeypatch.setattr(intake_folder, "_device", lambda root: otra)
        return real_qc(*a, **k)
    monkeypatch.setattr(intake_folder, "_queue_if_still_clear", montan_encima)
    _vigilar(conn)
    assert falsos["encolados"] == []
    assert _avisos(conn)[0]["body"] == _listo_sin_subir(
        "la carpeta de entrada cambió de recurso mientras se comprobaba: súbelo tú")


def test_un_capitulo_con_un_id_que_su_serie_no_tiene_no_se_sube_solo(conn, raiz, instancia, falsos, monkeypatch):
    """The series has no TVDb id: an episode naming one can't be checked against it, so it waits for the user."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316"}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 01/Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _vigilar(conn)
    _vigilar(conn)
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 01 {tvdb-1}/"
                 "Shogun.2024.S01E02.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    _vigilar(conn)
    _vigilar(conn)
    assert len(falsos["encolados"]) == 1


def test_una_pelicula_ilegible_al_identificarla_no_se_sube_sola(conn, raiz, instancia, falsos, monkeypatch):
    """The file couldn't be read when it got its record: that is written down, and it doesn't go up alone."""
    monkeypatch.setattr(carpeta, "huella_de_fichero", lambda ruta: None)
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, CON_ID)
    for _ in range(3):
        _vigilar(conn)
    fila = conn.execute("SELECT raw_json FROM library_items WHERE item_type = 'movie'").fetchone()
    assert json.loads(fila[0])["fichero_identificado"] == {"ilegible": True}
    assert falsos["encolados"] == []


def test_un_id_contrario_en_la_unica_carpeta_de_temporada_tambien_cuenta(conn, raiz, instancia, falsos, monkeypatch):
    """Every episode in one season folder carrying another title's id: that folder still counts."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 01 {tvdb-1}/"
                 "Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    assert falsos["encolados"] == []


def test_una_serie_confirmada_por_el_usuario_no_mira_el_id_de_su_carpeta(conn, raiz, instancia, falsos, monkeypatch):
    """The user chose another record than the one its folder names: that folder's id doesn't block new episodes, at
    whatever depth the series sits."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    carpeta_serie = "Series/Shogun (2024) {tmdb-999}/Season 01/"   # deeper than the folder's first level
    _dejar(raiz, carpeta_serie + "Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    serie = conn.execute("SELECT id FROM library_items WHERE item_type = 'series'").fetchone()[0]
    carpeta.identificar(conn, serie, "126308", origen="usuario")
    antes = len(falsos["encolados"])
    _dejar(raiz, carpeta_serie + "Shogun.2024.S01E02.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    assert len(falsos["encolados"]) == antes + 1


def test_una_temporada_que_llega_despues_de_confirmar_la_serie_cuenta_su_id(conn, raiz, instancia, falsos,
                                                                            monkeypatch):
    """The user confirmed the series knowing its folders; a season folder that came later with another title's id
    isn't covered by that and doesn't go up alone."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"},
                    {"season_number": 2, "episode_count": 10, "air_date": "2026-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Shogun (2024) {tmdb-999}/Season 01/Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    serie = conn.execute("SELECT id FROM library_items WHERE item_type = 'series'").fetchone()[0]
    carpeta.identificar(conn, serie, "126308", origen="usuario")
    antes = len(falsos["encolados"])
    _dejar(raiz, "Shogun (2024) {tmdb-999}/Season 02 {tvdb-1}/"
                 "Shogun.2024.S02E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    assert len(falsos["encolados"]) == antes
    capitulo = dict(conn.execute("SELECT * FROM library_items WHERE item_type = 'episode' AND path LIKE '%S02E01%'")
                    .fetchone())
    assert intake_folder._identified_by(conn, capitulo) == "otro_titulo"


def test_una_serie_confirmada_antes_de_guardar_su_carpeta_cuenta_todos_los_ids(conn, raiz, instancia, falsos,
                                                                              monkeypatch):
    """A record confirmed before the folder the user saw was kept: no folder is skipped."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 2, "episode_count": 10, "air_date": "2026-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    _dejar(raiz, "Shogun (2024) {tmdb-126308}/Season 02 {tvdb-1}/Shogun.2024.S02E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    serie = conn.execute("SELECT id FROM library_items WHERE item_type = 'series'").fetchone()[0]
    carpeta.identificar(conn, serie, "126308", origen="usuario")
    raw = json.loads(conn.execute("SELECT raw_json FROM library_items WHERE id = ?", (serie,)).fetchone()[0])
    raw.pop("carpeta_confirmada")
    conn.execute("UPDATE library_items SET raw_json = ? WHERE id = ?", (json.dumps(raw), serie))
    conn.commit()
    capitulo = dict(conn.execute("SELECT * FROM library_items WHERE item_type = 'episode'").fetchone())
    assert intake_folder._identified_by(conn, capitulo) == "otro_titulo"


def test_una_temporada_que_llega_cuando_ya_no_queda_la_confirmada_cuenta_su_id(conn, raiz, instancia, falsos,
                                                                               monkeypatch):
    """The folder the user saw is kept with the record: once its episodes are gone (uploaded and cleared), the series'
    current folder is the new season's, and that season's id still counts."""
    monkeypatch.setattr(tmdb, "get_details", lambda kind, i, **_: {
        "id": int(i), "name": "Shōgun", "original_name": "Shōgun", "first_air_date": "2024-02-27",
        "external_ids": {"imdb_id": "tt2788316", "tvdb_id": 392573}, "poster_path": "/serie.jpg",
        "seasons": [{"season_number": 1, "episode_count": 10, "air_date": "2024-02-27"},
                    {"season_number": 2, "episode_count": 10, "air_date": "2026-02-27"}]})
    _activar(conn, instancia, auto_upload=True)
    primero = _dejar(raiz, "Shogun (2024) {tmdb-999}/Season 01/"
                           "Shogun.2024.S01E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    serie = conn.execute("SELECT id FROM library_items WHERE item_type = 'series'").fetchone()[0]
    carpeta.identificar(conn, serie, "126308", origen="usuario")
    antes = len(falsos["encolados"])
    os.remove(primero)
    _dejar(raiz, "Shogun (2024) {tmdb-999}/Season 02 {tvdb-1}/"
                 "Shogun.2024.S02E01.1080p.DSNP.WEB-DL.DDP5.1.H.264-GRUPO.mkv")
    for _ in range(3):
        _vigilar(conn)
    assert len(falsos["encolados"]) == antes


@pytest.mark.parametrize("case", ["approved", "mtime", "inode", "outside", "root", "rules", "missing",
                                  "legacy", "plan", "before_start", "mount", "resync", "at_launch",
                                  "solo_renombrar", "solo_reordenar", "reordenar_y_renombrar",
                                  "no_clone", "disabled_clone", "title_error", "copy_changed", "mode_changed", "before_edit", "unreadable", "copy_rejected", "cancelled"])
def test_intake_api_to_worker(case, client, auth_headers, conn, raiz, instancia, falsos, monkeypatch, caplog):
    """The UI's save, scheduled observations, batch, persisted queue and worker. Only local test media."""
    from emuwarez_uploadrr import database
    from emuwarez_uploadrr.services import (mkv_remux, nomenclature, trackers, upload_execution, upload_folder,
                                            upload_queue as queue, uploadrr_contract)

    from pathlib import Path
    from emuwarez_uploadrr.services import mkv_title

    edits = []
    edit_cases = {"solo_renombrar", "solo_reordenar", "reordenar_y_renombrar"}
    failures = {"no_clone", "disabled_clone", "title_error", "copy_changed", "mode_changed",
                "unreadable", "copy_rejected"}
    mode = case if case in edit_cases else "solo_renombrar" if case in failures else "ninguno"
    set_setting_canonical(conn, "remux.track_mode", mode)
    set_setting_canonical(conn, "remux.no_reflink_copies", "true" if case == "disabled_clone" else "false")
    conn.commit()
    pending, starts, links, notices = [], [], [], []
    monkeypatch.setattr(queue, "_lanzar_trabajo", pending.append)
    monkeypatch.setattr(upload_execution, "_notify_upload_failed", lambda job_id, message: notices.append(message))
    monkeypatch.setattr(upload_execution.ejecucion, "_notify_upload_failed", lambda job_id, message: notices.append(message))
    monkeypatch.setattr(batches, "enqueue_batch", _REAL_BATCH)
    monkeypatch.setattr(trackers, "motivo_para_no_subir", lambda *a: None)
    monkeypatch.setattr(queue, "_season_upload_preconditions", lambda *a: [])
    monkeypatch.setattr(source_assistant, "update_nomenclature_fields_preview", lambda *a, **kw: {})
    monkeypatch.setattr(nomenclature, "save_manual_nomenclature_fields", lambda *a, **kw: None)
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(raiz.parent)])
    monkeypatch.setattr(mkv_remux, "check_mkvmerge_available", lambda: {"available": False})
    monkeypatch.setattr(queue, "_check_generic_upload_preconditions", lambda *a, **kw: True)
    monkeypatch.setattr(queue, "_sin_tipo_en_su_tracker", lambda *a: False)
    url = f"/api/instances/{instancia.id}/entrada"
    rules = {"enabled": True, "trackers": ["emu"], "auto_upload": True}
    assert client.put(url, headers=auth_headers, json=rules).json()["auto_upload"]
    _vigilar(conn)
    file = _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    (job_id,) = pending
    job = upload_execution.get_upload_job(job_id)
    approval = json.loads(job["intake_approval"])
    assert approval["file"] == [file.stat().st_dev, file.stat().st_ino, file.stat().st_size, file.stat().st_mtime_ns]
    outside = _dejar(raiz.parent, "other.mkv")
    if case in ("mtime", "inode"):
        approval["file"][3 if case == "mtime" else 1] += 1
        conn.execute("UPDATE upload_jobs SET intake_approval = ?", (json.dumps(approval),))
    elif case == "before_edit":
        set_setting_canonical(conn, "remux.track_mode", "solo_renombrar")
    elif case == "outside":
        conn.execute("UPDATE library_items SET prepared_path = ?", (str(outside),))
    elif case == "mount":
        monkeypatch.setattr(intake_folder, "_mount_points", lambda: [str(file.parent)])
    elif case == "resync":
        conn.execute("UPDATE library_items SET path = ?", (str(outside),))
    elif case == "root":
        monkeypatch.setattr(intake_folder, "_root", lambda *a: str(raiz.parent))
    elif case == "rules":
        assert client.put(url, headers=auth_headers, json={**rules, "auto_upload": False}).status_code == 200
    elif case == "missing":
        conn.execute("UPDATE upload_jobs SET intake_approval = '{}'")
    elif case == "legacy":
        conn.execute("UPDATE upload_jobs SET intake_approval = 'manual'")
        for _ in range(2):
            database._migrate_intake_approval(conn, 72)
    conn.commit()
    monkeypatch.setattr(nomenclature, "build_nomenclature_apply_plan", lambda *a, **kw: {
        "status": "ready", "source_path": str(outside if case == "plan" else file), "nombre": "Test.mkv"})
    real_link = upload_folder.plain_link

    import fcntl
    real_ioctl = fcntl.ioctl

    def clone(target, command, source=0, *args):
        if command != upload_folder._FICLONE:
            return real_ioctl(target, command, source, *args)
        assert case != "disabled_clone" and intake_folder._fingerprint(os.fstat(source)) == approval["file"]
        if case == "no_clone":
            raise OSError("simulated unsupported reflink")
        os.write(target, os.read(source, 1024))
        return 0

    def edit(path, step):
        assert not os.path.samefile(path, file)
        edits.append(step)
        with open(path, "ab") as output:
            output.write(step.encode())
        return {"status": "applied", "ordered_tracks": []}

    def remux(*a, ruta, reordenar, **kw):
        assert reordenar and mkv_remux.modo_pistas(conn) == mode
        return edit(ruta, "tracks")

    def title(*a, ruta, **kw):
        return {"status": "blocked"} if case == "title_error" else edit(ruta, "title")

    monkeypatch.setattr(fcntl, "ioctl", clone)
    monkeypatch.setattr(mkv_remux, "build_remux_plan", lambda *a, **kw: (
        {"status": "blocked", "errors": ["synthetic read failure"]} if case == "unreadable" else {"status": "ready"}))
    if case == "copy_rejected":
        real_private_identity = queue._private_identity

        def check_copy(path, approved):
            if edits == ["tracks", "title"]:
                raise queue.IntakeEditFailed
            return real_private_identity(path, approved)

        monkeypatch.setattr(queue, "_private_identity", check_copy)
    monkeypatch.setattr(mkv_remux, "apply_remux", remux)
    monkeypatch.setattr(mkv_title, "preview_internal_title_update", lambda *a, **kw: {"internal_mkv_title": "Test"})
    monkeypatch.setattr(mkv_title, "titulo_actual", lambda path: "Old")
    monkeypatch.setattr(mkv_title, "apply_internal_title_update", title)

    def link(source, target, **kw):
        links.append(target)
        return real_link(source, target, **kw)

    def ready(*a, **kw):
        if case == "copy_changed":
            saved = json.loads(upload_execution.get_upload_job(job_id)["remux_snapshot_json"])
            saved["intake_copy"][3] += 1
            conn.execute("UPDATE upload_jobs SET remux_snapshot_json=?", (json.dumps(saved),))
            conn.commit()
        if case == "mode_changed":
            set_setting_canonical(conn, "remux.track_mode", "ninguno")
            conn.commit()
        if case == "cancelled":
            conn.execute("UPDATE upload_jobs SET status='cancelled', error_message=NULL")
            conn.commit()
        if case in ("before_start", "cancelled"):
            intake_folder.save_rules(conn, instancia.id, {**rules, "auto_upload": False})
        # The real preflight commits ready/preflight before the last intake recheck.
        if case != "cancelled":
            queue.escribir_estado(job_id, desde=("preparing",), status="ready", stage="preflight", conn=conn)
        return True

    def start(job_id, **kw):
        starts.append(job_id)
        upload_execution._upload_concurrency_gate.release()
        return {}

    monkeypatch.setattr(upload_folder, "plain_link", link)
    monkeypatch.setattr(queue, "_populate_ready", ready)
    monkeypatch.setattr(upload_execution, "start_upload_job", start)
    queue._run_queued_job(job_id)
    result = upload_execution.get_upload_job(job_id)
    assert file.read_bytes() == b"x" * 10
    assert intake_folder._fingerprint(file.stat()) == json.loads(job["intake_approval"])["file"]
    if case in edit_cases:
        from emuwarez_uploadrr.services.upload_execution import ejecucion
        assert starts == [job_id] and not links and not notices, result["error_message"]
        assert edits == ["tracks", "title"]
        assert Path(result["prepared_path"]).read_bytes() == file.read_bytes() + b"trackstitle"
        assert ejecucion._intake_ready(result, {"source_path": result["prepared_path"]})
        return
    if case in failures:
        assert result["status"] == "failed" and not starts and not links
        assert notices == [result["error_message"]]
        if case in {"copy_changed", "mode_changed"}:
            assert result["error_message"] == intake_folder.approval_error()
        elif case == "unreadable":
            assert result["error_message"] == "no se leyeron las pistas"
            assert not edits
        else:
            assert result["error_message"] == intake_folder.edit_error()
        if case in {"title_error", "copy_rejected"}:
            assert not os.path.lexists(result["prepared_path"])
        return
    assert not edits
    if case == "cancelled":
        from emuwarez_uploadrr.services.upload_execution import ejecucion
        assert not ejecucion._intake_ready(result, {"source_path": result["prepared_path"]})
        assert upload_execution.get_upload_job(job_id)["status"] == "cancelled" and not starts and not notices
        return
    if case == "at_launch":
        from emuwarez_uploadrr.services.upload_execution import ejecucion
        assert starts == [job_id]
        advance = ejecucion._avanzar_job

        def change_during_start(*args, **kwargs):
            intake_folder.save_rules(conn, instancia.id, {**rules, "tag": "OTHER"})
            return advance(*args, **kwargs)

        monkeypatch.setattr(ejecucion, "_avanzar_job", change_during_start)
        monkeypatch.setattr(ejecucion, "_lanzar_uploadrr", lambda *a: pytest.fail("unexpected launch"))
        ejecucion._run_uploadrr_subprocess_body(job_id, {"executable": "fake", "args": [],
                                                        "source_path": result["prepared_path"]}, [])
        assert intake_folder.get_rules(conn, instancia.id)["tag"] == "OTHER"
        assert upload_execution.get_upload_job(job_id)["error_message"] == intake_folder.approval_error()
        assert notices == [intake_folder.approval_error()]
        assert any("[upload] [fail]" in r.getMessage() for r in caplog.records)
        return
    assert starts == ([job_id] if case == "approved" else []), result["error_message"]
    assert len(links) == int(case in ("approved", "before_start"))
    if case == "approved":
        from emuwarez_uploadrr.services.upload_execution import ejecucion
        assert not notices
        assert os.path.samefile(file, links[0])
        assert ejecucion._intake_ready(result, {"source_path": links[0]})
    else:
        assert result["status"] == "failed" and result["error_message"] == intake_folder.approval_error()
        assert notices == [intake_folder.approval_error()]
        retry = queue.queue_retry_for_job(job_id, conn=conn, desde_el_principio=True)
        assert retry["job"]["intake_approval"] == result["intake_approval"]


def test_un_escaneo_tras_actualizar_no_relee_lo_que_no_cambio():
    from emuwarez_uploadrr.services.library import carpeta as c
    row = {"path": "/x.mkv", "size_bytes": 10, "raw_json": json.dumps({"mtime": 5})}
    assert c._sin_cambios(row, "/x.mkv", 5_000_000_007, 10)
    assert not c._sin_cambios(row, "/x.mkv", 6_000_000_007, 10)
    row["raw_json"] = json.dumps({"mtime": 5, "mtime_ns": 5_000_000_007})
    assert not c._sin_cambios(row, "/x.mkv", 5_000_000_008, 10)


def test_intake_upgrades_second_precision_without_replaying_notices(conn, raiz, instancia, falsos):
    from emuwarez_uploadrr.services import library
    _activar(conn, instancia)
    file = _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    row = conn.execute("SELECT id, raw_json FROM library_items WHERE item_type='movie'").fetchone()
    raw = json.loads(row["raw_json"])
    assert raw.pop("mtime_ns") == file.stat().st_mtime_ns
    raw.pop("file_id")
    raw["entrada"]["firma"] = f"{file.stat().st_size}:{raw['mtime']}"
    conn.execute("UPDATE library_items SET raw_json=? WHERE id=?", (json.dumps(raw), row["id"]))
    conn.commit()
    library.sync_instance(conn, instancia)
    _vigilar(conn)
    assert len(_avisos(conn)) == 1
    assert _marca(conn, "Oppenheimer")["firma"] == f"{file.stat().st_size}:{file.stat().st_mtime_ns}"


@pytest.mark.usefixtures("earlier_intake_clock")
def test_intake_missing_device_takes_fresh_baseline(conn, raiz, instancia, falsos):
    from emuwarez_uploadrr.services.settings import set_setting
    _activar(conn, instancia, auto_upload=True)
    original_rules = intake_folder.get_rules(conn, instancia.id)
    set_setting(conn, intake_folder._key(instancia.id), json.dumps({**original_rules, "dispositivo": None}))
    conn.commit()
    _dejar(raiz, "already-there.mkv")
    _vigilar(conn)
    recovering = intake_folder.get_rules(conn, instancia.id)
    assert recovering["base_pendiente"] and recovering["generacion"] > original_rules["generacion"]
    _vigilar(conn)
    recovered = intake_folder.get_rules(conn, instancia.id)
    assert not recovered["base_pendiente"] and recovered["dispositivo"] == intake_folder._device(str(raiz))
    assert not falsos["encolados"]
    _dejar(raiz, CON_ID)
    _vigilar(conn)
    _vigilar(conn)
    assert len(falsos["encolados"]) == 1
