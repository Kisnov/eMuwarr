"""La carpeta de enlaces que se le entrega a Uploadrr para un pack.

Existe porque `torf` toma el nombre del torrent del nombre de la carpeta, y esa
es la carpeta que recibe quien se descargue el release. Antes se resolvía
renombrando la carpeta de Sonarr; ahora se enlaza aparte y la biblioteca no se
toca.

Lo que más importa aquí es lo que NO hace: no copiar datos, no tocar los
ficheros originales, y no borrar nada que no haya creado.
"""
from __future__ import annotations

import builtins
import errno
import functools
import os

import pytest

from emuwarez_uploadrr.services import uploadrr_contract
from emuwarez_uploadrr.services.upload_folder import (CouldNotPrepare, ensure_root, delete_from_uploads, clone,
                                                       check_link, plain_link, prepare_disc_folder,
                                                       prepare_pack_folder, prepare_single_file)


def _pares(ficheros):
    """(ruta, nombre en la carpeta del pack); aquí el nombre de siempre."""
    return [(f, os.path.basename(f)) for f in ficheros]


@pytest.fixture
def biblioteca(tmp_path):
    """Una temporada con dos capítulos y una carpeta de subidas al lado."""
    temporada = tmp_path / "Serie" / "Season 1"
    temporada.mkdir(parents=True)
    ficheros = []
    for n in (1, 2):
        f = temporada / f"Serie S01E0{n}.mkv"
        f.write_bytes(b"video" * 100)
        ficheros.append(str(f))
    return {"temporada": temporada, "ficheros": ficheros,
            "uploads": str(tmp_path / "uploads")}


def test_prepares_folder_named_after_release(biblioteca):
    r = prepare_pack_folder("Serie S01 2020 1080p WEB-DL x264",
                            _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    assert r["status"] == "ready"
    assert os.path.basename(r["carpeta"]) == "Serie S01 2020 1080p WEB-DL x264"
    assert r["cuantos"] == 2


def test_leaves_original_folder_untouched(biblioteca):
    """Lo que motivó todo el cambio."""
    antes = sorted(p.name for p in biblioteca["temporada"].iterdir())
    prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    assert biblioteca["temporada"].is_dir()
    assert biblioteca["temporada"].name == "Season 1"
    assert sorted(p.name for p in biblioteca["temporada"].iterdir()) == antes


def test_does_not_duplicate_data(biblioteca):
    """Un enlace duro es otro nombre para los mismos datos: mismo inodo."""
    r = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    for original in biblioteca["ficheros"]:
        enlace = os.path.join(r["carpeta"], os.path.basename(original))
        assert os.stat(enlace).st_ino == os.stat(original).st_ino


def test_episode_names_are_kept(biblioteca):
    r = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    assert sorted(os.listdir(r["carpeta"])) == sorted(
        os.path.basename(f) for f in biblioteca["ficheros"])


def test_rebuilding_drops_old_episodes(biblioteca, tmp_path):
    """Un reintento tiene que dejarla como si fuera nueva."""
    prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    sobra = tmp_path / "Serie" / "Season 1" / "Serie S01E99.mkv"
    sobra.write_bytes(b"viejo")
    r = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"] + [str(sobra)]),
                            root=biblioteca["uploads"])
    assert len(os.listdir(r["carpeta"])) == 3
    r2 = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    assert len(os.listdir(r2["carpeta"])) == 2


def test_missing_episode_blocks_it(biblioteca):
    r = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"] + ["/no/existe.mkv"]),
                            root=biblioteca["uploads"])
    assert r["status"] == "blocked"
    assert any("/no/existe.mkv" in e for e in r["errors"])


def test_no_episodes_blocks_it(biblioteca):
    assert prepare_pack_folder("Serie S01", _pares([]), root=biblioteca["uploads"])["status"] == "blocked"


# --- Borrado -----------------------------------------------------------------

def test_deleting_leaves_real_files_alone(biblioteca):
    """La razón de ser de los enlaces: borrar la carpeta de subida deja los
    capítulos exactamente donde estaban."""
    r = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    assert delete_from_uploads(r["carpeta"], root=biblioteca["uploads"]) is True
    assert not os.path.exists(r["carpeta"])
    for f in biblioteca["ficheros"]:
        assert os.path.isfile(f)
        assert os.path.getsize(f) > 0


def test_never_deletes_outside_uploads_folder(biblioteca):
    """Salvaguarda: `prepared_path` puede apuntar a la biblioteca (una
    película suelta), y borrar una subida no puede llevarse el fichero."""
    assert delete_from_uploads(str(biblioteca["temporada"]),
                               root=biblioteca["uploads"]) is False
    assert biblioteca["temporada"].is_dir()


def test_deleting_missing_does_not_raise(biblioteca):
    assert delete_from_uploads("/no/existe", root=biblioteca["uploads"]) is False
    assert delete_from_uploads(None, root=biblioteca["uploads"]) is False


# --- La comprobación del asistente -------------------------------------------

def test_check_reports_yes_and_which_kind(biblioteca):
    r = check_link(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    assert r["ok"] is True
    assert r["tipo"] in ("duro", "simbólico")


def test_check_leaves_no_trace(biblioteca):
    check_link(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    assert os.listdir(biblioteca["uploads"]) == []


def test_check_creates_folder_if_missing(biblioteca):
    assert not os.path.exists(biblioteca["uploads"])
    check_link(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    assert os.path.isdir(biblioteca["uploads"])


def test_check_fails_without_file(biblioteca):
    r = check_link("/no/existe.mkv", root=biblioteca["uploads"])
    assert r["ok"] is False and r["error"]


def test_ensure_root_is_idempotent(biblioteca):
    assert ensure_root(biblioteca["uploads"]) is True
    assert ensure_root(biblioteca["uploads"]) is True


# --- Un fichero suelto (película o capítulo) ---------------------------------

def test_single_file_goes_in_root(biblioteca):
    """Y NO dentro de una carpeta propia: metido en una, torf haría un torrent
    de varios ficheros con esa carpeta dentro, y el release dejaría de ser un
    fichero suelto (comprobado: singlefile vs multifile)."""
    r = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    assert r["status"] == "ready"
    assert os.path.dirname(r["ruta"]) == biblioteca["uploads"]


def test_keeps_file_name(biblioteca):
    """Es lo que torf usa para nombrar el torrent, y la nomenclatura ya lo dejó
    como debe: tocarlo aquí cambiaría el nombre del release."""
    origen = biblioteca["ficheros"][0]
    r = prepare_single_file(origen, root=biblioteca["uploads"])
    assert os.path.basename(r["ruta"]) == os.path.basename(origen)


def test_single_file_is_not_duplicated_either(biblioteca):
    r = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    assert os.stat(r["ruta"]).st_ino == os.stat(biblioteca["ficheros"][0]).st_ino


def test_relinking_same_file_does_not_fail(biblioteca):
    """Un reintento, o volver a subir lo mismo."""
    for _ in range(2):
        r = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])
        assert r["status"] == "ready"
    assert len(os.listdir(biblioteca["uploads"])) == 1


def test_missing_file_blocks_it(biblioteca):
    r = prepare_single_file("/no/existe.mkv", root=biblioteca["uploads"])
    assert r["status"] == "blocked"


def test_delete_works_for_both_shapes(biblioteca):
    """El borrado es uno solo: un pack es una carpeta y una película un
    fichero, y al borrar la subida no se sabe cuál era."""
    pack = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
    suelto = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    assert delete_from_uploads(pack["carpeta"], root=biblioteca["uploads"]) is True
    assert delete_from_uploads(suelto["ruta"], root=biblioteca["uploads"]) is True
    assert os.listdir(biblioteca["uploads"]) == []
    for f in biblioteca["ficheros"]:
        assert os.path.isfile(f)


def test_deleting_symlink_does_not_follow_to_original(biblioteca, tmp_path):
    """La salvaguarda mira el PADRE y no la ruta resuelta: un enlace simbólico
    apunta a la biblioteca, y resolverlo lo dejaría "fuera" de la raíz — o
    peor, borraría el fichero de verdad."""
    import os as _os
    up = str(tmp_path / "otro-fs")
    _os.makedirs(up)
    enlace = _os.path.join(up, "peli.mkv")
    _os.symlink(biblioteca["ficheros"][0], enlace)
    assert delete_from_uploads(enlace, root=up) is True
    assert not _os.path.lexists(enlace)
    assert _os.path.isfile(biblioteca["ficheros"][0]), "el original NO se toca"


def _subida(conn, status, prepared_path, retry_of=None):
    return conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, prepared_path, retry_of_job_id, created_at, updated_at)"
        " VALUES ('X', '', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
        (status, status, prepared_path, retry_of),
    ).lastrowid


def test_deleting_completed_upload_keeps_what_qbittorrent_seeds(biblioteca, monkeypatch, isolated_db):
    """El enlace de una subida completada es de donde siembra qBittorrent. El
    intento fallido de antes apunta al mismo enlace y tampoco puede llevárselo."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    fallido = _subida(conn, "failed", enlace)
    _subida(conn, "completed", enlace, retry_of=fallido)
    conn.commit()

    assert delete_upload_job(fallido, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert os.path.lexists(enlace)


def test_deleting_failed_upload_removes_its_link(biblioteca, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    fallido = _subida(conn, "failed", enlace)
    conn.commit()

    assert delete_upload_job(fallido, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert not os.path.lexists(enlace)
    assert os.path.exists(biblioteca["ficheros"][0])


def test_deleting_a_chain_with_a_hidden_preparatory_retry_removes_their_link(biblioteca, monkeypatch, isolated_db):
    """The hidden 'ready' retry being deleted with the chain counted as an upload still using the link: the folder
    stayed on disk with no row left to explain it."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    fallido = _subida(conn, "failed", enlace)
    oculta = _subida(conn, "ready", enlace, retry_of=fallido)
    conn.commit()

    result = delete_upload_job(fallido, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)

    assert result["ok"] and sorted(result["deleted_job_ids"]) == sorted([fallido, oculta])
    assert not os.path.lexists(enlace)
    assert os.path.exists(biblioteca["ficheros"][0])


@pytest.mark.parametrize("estado, mensaje", [
    # A live retry: the usual refusal.
    ("queued", "Solo se pueden borrar subidas terminadas: completadas, canceladas o fallidas (status=queued)."),
    # Nothing live, but the chain is not the one checked (and confirmed) any more.
    ("failed", "La subida ha cambiado mientras se borraba; vuelve a intentarlo."),
])
def test_a_deletion_refused_under_the_write_lock_keeps_the_link(biblioteca, monkeypatch, isolated_db, estado, mensaje):
    """A retry committed between the first check and the write lock: the link folder was removed before the
    re-check refused, leaving the rows (and the new retry) pointing at a removed link."""
    from emuwarez_uploadrr import database
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    fallido = _subida(conn, "failed", enlace)
    conn.commit()
    nueva = []
    real = database.get_json_state

    def con_un_reintento_entre_medias(c, key):
        if not nueva:
            otra = connect()
            try:
                # Not prepared yet: only the rows being deleted explain the link.
                nueva.append(_subida(otra, estado, None, retry_of=fallido))
                otra.commit()
            finally:
                otra.close()
        return real(c, key)

    monkeypatch.setattr(database, "get_json_state", con_un_reintento_entre_medias)
    result = delete_upload_job(fallido, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)

    assert (result["ok"], result["error"]) == (False, "invalid_status")
    assert result["message"] == mensaje
    assert conn.execute("SELECT COUNT(*) FROM upload_jobs WHERE id IN (?, ?)", (fallido, nueva[0])).fetchone()[0] == 2
    assert os.path.lexists(enlace)


def test_deleting_cancelled_upload_with_torrent_in_qbittorrent_keeps_link(biblioteca, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import (
        DELETE_CONFIRMATION_TOKEN, QBIT_AÑADIDO, append_upload_log, delete_upload_job)

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    cancelado = _subida(conn, "cancelled", enlace)
    otro = _subida(conn, "failed", enlace)
    conn.commit()
    append_upload_log(cancelado, "info", QBIT_AÑADIDO, stream="system", conn=conn)
    conn.commit()

    assert delete_upload_job(otro, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert os.path.lexists(enlace)


def test_symlink_outside_uploads_folder_is_not_valid_for_upload(biblioteca, monkeypatch, isolated_db, tmp_path):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import validate_upload_job_start

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    fuera = tmp_path / "otro.mkv"
    os.symlink(biblioteca["ficheros"][0], fuera)
    conn = connect()
    init_db(conn)
    job = _subida(conn, "ready", str(fuera))
    conn.commit()

    errores = validate_upload_job_start(job, conn=conn)["errors"]
    assert any("symlink" in e for e in errores)


def test_sibling_folder_does_not_count_as_uploads_folder(tmp_path):
    from emuwarez_uploadrr.services.upload_folder import in_uploads_folder
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads-old").mkdir()
    assert in_uploads_folder(str(tmp_path / "uploads" / "x.mkv"), root=str(tmp_path / "uploads"))
    assert not in_uploads_folder(str(tmp_path / "uploads-old" / "x.mkv"), root=str(tmp_path / "uploads"))


def test_deleting_keeps_link_seeded_by_another_upload(biblioteca, monkeypatch, isolated_db):
    """Otra cadena completada que apunta al mismo enlace tampoco puede perderlo."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    _subida(conn, "completed", enlace)
    fallida = _subida(conn, "failed", enlace)
    conn.commit()

    assert delete_upload_job(fallida, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert os.path.lexists(enlace)


def test_deleting_completed_then_failed_from_other_tracker_keeps_link(biblioteca, monkeypatch, isolated_db):
    """El orden de «Borrar lote»: la completada (id menor) y después la fallida que reutilizó su fichero."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    completada = _subida(conn, "completed", enlace)
    fallida = _subida(conn, "failed", enlace)
    conn.commit()

    assert delete_upload_job(completada, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    # La fallida conserva su ruta: un reintento reutiliza el fichero en vez de rehacer el que se siembra.
    assert conn.execute("SELECT prepared_path FROM upload_jobs WHERE id = ?", (fallida,)).fetchone()[0] == enlace
    reintento = _subida(conn, "failed", enlace, retry_of=fallida)
    conn.commit()
    assert delete_upload_job(reintento, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert os.path.lexists(enlace)


def test_los_enlaces_de_una_subida_borrada_al_pararse_la_app_se_quitan_al_arrancar(biblioteca, monkeypatch,
                                                                                   isolated_db):
    """The rows go first: if the app stops before the links do, the next start removes them, but not the one the
    deleted upload seeded nor one another upload points at by then, a failed one included (it can still be retried from it)."""
    from emuwarez_uploadrr.database import connect, get_json_state, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, ciclo_de_vida, delete_upload_job
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    tercero = biblioteca["temporada"] / "Serie S01E03.mkv"
    tercero.write_bytes(b"x")
    cuarto = biblioteca["temporada"] / "Serie S01E04.mkv"
    cuarto.write_bytes(b"x")
    suelto, sembrado, reusado, repetido = (prepare_single_file(f, root=biblioteca["uploads"])["ruta"]
                                 for f in (*biblioteca["ficheros"], str(tercero), str(cuarto)))
    conn = connect()
    init_db(conn)
    trabajos = [_subida(conn, "failed", suelto), _subida(conn, "completed", sembrado),
                _subida(conn, "failed", reusado), _subida(conn, "failed", repetido)]
    conn.commit()
    with monkeypatch.context() as m:
        m.setattr(ciclo_de_vida, "quitar_enlaces_pendientes", lambda *_a: (_ for _ in ()).throw(RuntimeError("boom")))
        for job in trabajos:
            assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert all(os.path.lexists(r) for r in (suelto, sembrado, reusado, repetido))
    _subida(conn, "completed", reusado)
    _subida(conn, "running", repetido)  # the restart below marks it as failed first
    conn.commit()

    reconcile_interrupted_jobs(conn)

    assert [os.path.lexists(r) for r in (suelto, sembrado, reusado, repetido)] == [False, True, True, True]
    assert get_json_state(conn, ciclo_de_vida.ENLACES_POR_QUITAR) is None


def test_un_enlace_que_no_se_pudo_quitar_se_intenta_otra_vez(biblioteca, monkeypatch, isolated_db):
    """A disk error is not «removed»: the link stays on record, at a start that fails too, until one try works."""
    from emuwarez_uploadrr.database import connect, get_json_state, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, ciclo_de_vida, delete_upload_job
    from emuwarez_uploadrr.services.upload_queue import reconcile_interrupted_jobs

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    atascado, ya_borrado = (prepare_single_file(f, root=biblioteca["uploads"])["ruta"] for f in biblioteca["ficheros"])
    conn = connect()
    init_db(conn)
    trabajos = [_subida(conn, "failed", atascado), _subida(conn, "completed", ya_borrado)]
    conn.commit()
    os.unlink(ya_borrado)
    quitar = os.unlink

    def sin_permiso(ruta, *args, **kwargs):
        if str(ruta) == atascado:
            raise PermissionError(13, "Permission denied")
        return quitar(ruta, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(upload_folder.os, "unlink", sin_permiso)
        for job in trabajos:
            assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
        reconcile_interrupted_jobs(conn)
        assert get_json_state(conn, ciclo_de_vida.ENLACES_POR_QUITAR) == {"quitar": [atascado], "siembra": []}

    reconcile_interrupted_jobs(conn)

    assert not os.path.lexists(atascado)
    assert get_json_state(conn, ciclo_de_vida.ENLACES_POR_QUITAR) is None


def test_seeded_link_no_longer_on_disk_is_dropped(biblioteca, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import connect, get_json_state, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    completada = _subida(conn, "completed", enlace)
    fallida = _subida(conn, "failed", enlace)
    otro = prepare_single_file(biblioteca["ficheros"][1], root=biblioteca["uploads"])["ruta"]
    sola = _subida(conn, "completed", otro)  # nadie más apunta a su enlace: no se guarda
    conn.commit()

    for job in (completada, sola):
        assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) == [enlace]
    # Con la carpeta de subidas fuera de alcance (un montaje caído) no se da por borrado.
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"] + "-caida")
    otra = _subida(conn, "completed", enlace)
    _subida(conn, "failed", enlace)
    conn.commit()
    assert delete_upload_job(otra, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) == [enlace]
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    # Tampoco si la carpeta está pero no deja mirar dentro (permisos).
    from emuwarez_uploadrr.services.upload_execution import ciclo_de_vida

    def sin_permiso(ruta):
        raise PermissionError(13, "Permission denied", ruta)
    otra = _subida(conn, "completed", enlace)
    conn.commit()
    with monkeypatch.context() as m:
        m.setattr(ciclo_de_vida.os, "lstat", sin_permiso)
        assert delete_upload_job(otra, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) == [enlace]
    os.unlink(enlace)  # el torrent se borró de qBittorrent con sus datos
    assert delete_upload_job(fallida, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert get_json_state(conn, ENLACES_SEMBRADOS_SIN_FILA) == []


def test_deleting_keeps_link_of_running_upload(biblioteca, monkeypatch, isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import upload_folder
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job

    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", biblioteca["uploads"])
    enlace = prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])["ruta"]
    conn = connect()
    init_db(conn)
    _subida(conn, "running", enlace)
    fallida = _subida(conn, "failed", enlace)
    conn.commit()

    assert delete_upload_job(fallida, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]
    assert os.path.lexists(enlace)


# --- Nombres de eMuwarez, salvaguardas y reflink -----------------------------

def test_each_episode_gets_its_emuwarez_name(biblioteca):
    """El de la biblioteca no cambia: el de eMuwarez lo lleva el enlace."""
    pares = [(f, f"Serie.S01E0{i}.1080p.WEB-DL.mkv") for i, f in enumerate(biblioteca["ficheros"], 1)]
    r = prepare_pack_folder("Serie S01 1080p WEB-DL", pares, root=biblioteca["uploads"])
    assert sorted(os.listdir(r["carpeta"])) == ["Serie.S01E01.1080p.WEB-DL.mkv", "Serie.S01E02.1080p.WEB-DL.mkv"]
    assert sorted(p.name for p in biblioteca["temporada"].iterdir()) == ["Serie S01E01.mkv", "Serie S01E02.mkv"]
    assert r["metodos"] == ["enlace duro"]


def test_single_file_gets_the_given_name(biblioteca):
    r = prepare_single_file(biblioteca["ficheros"][0], "Serie.S01E01.1080p.mkv", root=biblioteca["uploads"])
    assert r["ruta"] == os.path.join(biblioteca["uploads"], "Serie.S01E01.1080p.mkv")
    assert os.path.isfile(biblioteca["ficheros"][0])


def test_empty_pack_title_does_not_delete_uploads_folder(biblioteca):
    """Con un título vacío el destino era la propia raíz, y se rehacía entera."""
    prepare_single_file(biblioteca["ficheros"][0], root=biblioteca["uploads"])
    for nombre in ("", " . ", ".."):
        r = prepare_pack_folder(nombre, _pares(biblioteca["ficheros"]), root=biblioteca["uploads"])
        assert r["status"] == "blocked"
    assert os.listdir(biblioteca["uploads"]) == ["Serie S01E01.mkv"]


def test_deleting_leaves_sibling_folder_with_same_prefix(tmp_path):
    """Con startswith, /x/uploads-old pasaba por /x/uploads (F14)."""
    hermana = tmp_path / "uploads-old" / "Serie S01"
    hermana.mkdir(parents=True)
    (hermana / "cap.mkv").write_bytes(b"x")
    (tmp_path / "uploads").mkdir()
    assert delete_from_uploads(str(hermana), root=str(tmp_path / "uploads")) is False
    assert (hermana / "cap.mkv").exists()


def test_failure_preparing_episode_leaves_no_half_built_folder(biblioteca):
    from emuwarez_uploadrr.services.upload_folder import CouldNotPrepare, plain_link
    llamadas = []

    def preparar(origen, destino):
        llamadas.append(destino)
        if len(llamadas) == 2:
            raise CouldNotPrepare("«cap 2»: falló mkvpropedit")
        return plain_link(origen, destino)

    r = prepare_pack_folder("Serie S01", _pares(biblioteca["ficheros"]),
                            root=biblioteca["uploads"], prepare=preparar)
    assert r["status"] == "blocked" and r["errors"] == ["«cap 2»: falló mkvpropedit"]
    assert not os.path.exists(os.path.join(biblioteca["uploads"], "Serie S01"))


def test_file_already_in_place_is_not_deleted(biblioteca):
    """Un archivo de la carpeta de subidas con su nombre final: quitar "lo de un
    intento anterior" sería borrar el propio archivo."""
    os.makedirs(biblioteca["uploads"])
    propio = os.path.join(biblioteca["uploads"], "Peli.2020.mkv")
    with open(propio, "wb") as fh:
        fh.write(b"datos")
    r = prepare_single_file(propio, "Peli.2020.mkv", root=biblioteca["uploads"],
                            prepare=lambda o, d: "sin enlace")
    assert r["status"] == "ready"
    with open(propio, "rb") as fh:
        assert fh.read() == b"datos"


def test_clone_gives_own_inode_or_fails_leaving_nothing(biblioteca):
    """En btrfs/XFS es un reflink; en tmpfs, ext4 u overlay lanza OSError y
    nunca cae a una copia entera."""
    os.makedirs(biblioteca["uploads"])
    origen = biblioteca["ficheros"][0]
    destino = os.path.join(biblioteca["uploads"], "copia.mkv")
    try:
        clone(origen, destino)
    except OSError:
        assert not os.path.lexists(destino)
        return
    assert os.stat(destino).st_ino != os.stat(origen).st_ino
    with open(destino, "rb") as a, open(origen, "rb") as b:
        assert a.read() == b.read()


def test_clone_does_not_overwrite_existing(biblioteca):
    os.makedirs(biblioteca["uploads"])
    destino = os.path.join(biblioteca["uploads"], "copia.mkv")
    with open(destino, "wb") as fh:
        fh.write(b"de otro")
    with pytest.raises(OSError):
        clone(biblioteca["ficheros"][0], destino)
    with open(destino, "rb") as fh:
        assert fh.read() == b"de otro"


@pytest.mark.parametrize("nombre", ["../fuera.mkv", "sub/cap.mkv", ".."])
def test_name_with_folders_stays_inside_uploads_folder(biblioteca, tmp_path, nombre):
    """Con "/" o "..", el enlace (y el borrado del de un intento anterior) caía fuera."""
    victima = tmp_path / "fuera.mkv"
    victima.write_bytes(b"no tocar")
    r = prepare_single_file(biblioteca["ficheros"][0], nombre, root=biblioteca["uploads"])
    assert r["status"] == "blocked"
    r = prepare_pack_folder("Serie S01", [(biblioteca["ficheros"][0], nombre)], root=biblioteca["uploads"])
    assert r["status"] == "blocked"
    assert victima.read_bytes() == b"no tocar"


def test_absolute_name_deletes_nothing_outside(biblioteca, tmp_path):
    victima = tmp_path / "victima.mkv"
    victima.write_bytes(b"no tocar")
    r = prepare_single_file(biblioteca["ficheros"][0], str(victima), root=biblioteca["uploads"])
    assert r["status"] == "blocked"
    assert victima.read_bytes() == b"no tocar"


@pytest.mark.parametrize("sufijo", ["/", "/.", "/x/..", "/x/../"])
def test_uploads_folder_itself_is_not_inside_and_is_not_deleted(biblioteca, sufijo):
    """Con barra final, «/.» o «x/..» el padre era la raíz y delete_from_uploads hacía rmtree de todo."""
    from emuwarez_uploadrr.services.upload_folder import in_uploads_folder
    raiz = biblioteca["uploads"]
    prepare_single_file(biblioteca["ficheros"][0], root=raiz)
    assert not in_uploads_folder(raiz + sufijo, root=raiz)
    assert delete_from_uploads(raiz + sufijo, root=raiz) is False
    assert os.listdir(raiz) == ["Serie S01E01.mkv"]
    assert in_uploads_folder(os.path.join(raiz, "Serie S01E01.mkv"), root=raiz)


@pytest.fixture
def swapped(tmp_path):
    """A library folder that is now a symlink to one outside the allowed roots, with a file of the same name."""
    library, outside = tmp_path / "library", tmp_path / "private"
    library.mkdir()
    outside.mkdir()
    (outside / "Movie.mkv").write_bytes(b"not for upload")
    (library / "Movie (2024)").symlink_to(outside)
    return {"roots": [str(library)], "file": str(library / "Movie (2024)" / "Movie.mkv"), "target": tmp_path / "up.mkv"}


@pytest.mark.parametrize("put", [plain_link, clone])
def test_what_is_put_in_the_uploads_folder_has_to_be_inside_the_allowed_roots(swapped, put):
    with pytest.raises(CouldNotPrepare, match="allowed_roots"):
        put(swapped["file"], str(swapped["target"]), roots=swapped["roots"])
    assert not os.path.lexists(swapped["target"])


def test_a_folder_swapped_after_the_check_links_the_checked_file(tmp_path, monkeypatch):
    library, outside = tmp_path / "library", tmp_path / "private"
    folder, target = library / "Movie (2024)", tmp_path / "up.mkv"
    folder.mkdir(parents=True)
    outside.mkdir()
    (folder / "Movie.mkv").write_bytes(b"movie")
    (outside / "Movie.mkv").write_bytes(b"not for upload")
    real = uploadrr_contract.path_within_allowed_roots

    def check_then_swap(path, roots):
        answer = real(path, roots)
        folder.rename(library / "old")
        folder.symlink_to(outside)
        return answer

    monkeypatch.setattr(uploadrr_contract, "path_within_allowed_roots", check_then_swap)
    plain_link(str(folder / "Movie.mkv"), str(target), roots=[str(library)])

    assert target.read_bytes() == b"movie" and not target.is_symlink()
    assert target.stat().st_ino == (library / "old" / "Movie.mkv").stat().st_ino


def test_a_folder_swapped_after_the_check_gets_no_symlink_on_another_disk(tmp_path, monkeypatch):
    library, outside = tmp_path / "library", tmp_path / "private"
    folder, target = library / "Movie (2024)", tmp_path / "up.mkv"
    folder.mkdir(parents=True)
    outside.mkdir()
    (folder / "Movie.mkv").write_bytes(b"movie")
    (outside / "Movie.mkv").write_bytes(b"not for upload")

    def swap_then_fail(*_a, **_kw):
        folder.rename(library / "old")
        folder.symlink_to(outside)
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(os, "link", swap_then_fail)
    with pytest.raises(CouldNotPrepare, match="allowed_roots"):
        plain_link(str(folder / "Movie.mkv"), str(target), roots=[str(library)])
    assert not os.path.lexists(target)


def test_with_roots_a_link_to_a_file_inside_them_gives_a_hard_link_to_the_file(biblioteca, tmp_path):
    alias, target = tmp_path / "alias.mkv", tmp_path / "up.mkv"
    alias.symlink_to(biblioteca["ficheros"][0])
    plain_link(str(alias), str(target), roots=[str(tmp_path)])
    assert not target.is_symlink() and target.stat().st_ino == os.stat(biblioteca["ficheros"][0]).st_ino


def test_with_roots_another_disk_still_gets_a_symlink(biblioteca, tmp_path, monkeypatch):
    def other_disk(*_a, **_kw):
        raise OSError(errno.EXDEV, "Invalid cross-device link")
    monkeypatch.setattr(os, "link", other_disk)
    target = tmp_path / "up.mkv"
    plain_link(biblioteca["ficheros"][0], str(target), roots=[str(tmp_path)])
    assert os.readlink(target) == biblioteca["ficheros"][0]


def test_a_disc_folder_swapped_after_the_check_is_not_prepared(swapped, tmp_path):
    (tmp_path / "private" / "BDMV" / "STREAM").mkdir(parents=True)
    (tmp_path / "private" / "BDMV" / "index.bdmv").write_bytes(b"INDX")
    result = prepare_disc_folder("Disc.2024", os.path.dirname(swapped["file"]), root=str(tmp_path / "uploads"),
                                 link=functools.partial(plain_link, roots=swapped["roots"]))
    assert result["status"] == "blocked" and "allowed_roots" in result["errors"][0]
    assert not (tmp_path / "uploads" / "Disc.2024").exists()


@pytest.mark.parametrize("put, patched", [(plain_link, (os, "link")), (clone, (builtins, "open"))])
def test_an_error_names_the_library_file(biblioteca, tmp_path, monkeypatch, put, patched):
    def fails(path, *_a, **_kw):
        raise OSError(errno.ENOSPC, "No space left on device", path)
    source = biblioteca["ficheros"][0]
    monkeypatch.setattr(*patched, fails)
    with pytest.raises(OSError) as error:
        put(source, str(tmp_path / "up.mkv"), roots=[str(tmp_path)])
    assert error.value.filename == source
