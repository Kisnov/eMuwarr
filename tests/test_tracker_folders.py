"""One folder per tracker inside the uploads folder: the same content hard linked in each, and what already seeds from the
uploads folder itself left where it is."""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path

import pytest

from emuwarr.services import path_mapping, seeding_qbit, upload_folder
from emuwarr.services import upload_queue as uq
from emuwarr.services.upload_execution import capturas_alojadas as ca
from emuwarr.services.upload_execution import get_upload_job
from emuwarr.services.upload_execution.consultas import (
    base_desde_para, paths_with_same_content, tmp_es_del_fichero, uploads_with_same_file,
)
from tests.test_subida_por_tracker import _fila, _logs, _peli, _subida_a_emu_hecha, _trabajo


@pytest.fixture(autouse=True)
def _allowed(tmp_path, monkeypatch):
    from emuwarr.services import uploadrr_contract
    monkeypatch.setattr(uploadrr_contract, "DEFAULT_ALLOWED_ROOTS", [str(tmp_path)])


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(root))
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [])
    return root


def _uploadrr_same_content():
    """Uploadrr's own copy of same_content: its modules can't be imported beside the app's."""
    import ast
    source = Path(__file__).parents[1] / "uploadrr" / "src" / "utils" / "meta.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("_falla", "_ficheros", "mismo_contenido")]
    space: dict = {"os": os}
    exec(compile(tree, str(source), "exec"), space)
    return space["mismo_contenido"]


def _file(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _link(source: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    os.link(source, target)
    return target


# --- The uploads folder ---------------------------------------------------------------------------------------------------

def test_both_sides_agree_on_what_the_same_content_is(tmp_path):
    a = _file(tmp_path / "EMU" / "Movie.mkv")
    linked = _link(a, tmp_path / "NOBS" / "Movie.mkv")
    renamed = _link(a, tmp_path / "NOBS" / "Other.mkv")
    copied = _file(tmp_path / "DARK" / "Movie.mkv")
    pack = _file(tmp_path / "EMU" / "Pack" / "E01.mkv").parent
    _file(pack / "E02.mkv")
    same = _link(pack / "E01.mkv", tmp_path / "NOBS" / "Pack" / "E01.mkv").parent
    _link(pack / "E02.mkv", same / "E02.mkv")
    short = _link(pack / "E01.mkv", tmp_path / "DARK" / "Pack" / "E01.mkv").parent
    # Folders that are symlinks: to one disc, or to two different ones next to a file they do share.
    for disc in ("disc1", "disc2"):
        _file(tmp_path / disc / "00001.m2ts")
    discs = {}
    for tracker, disc in (("EMU", "disc1"), ("NOBS", "disc1"), ("DARK", "disc2")):
        discs[tracker] = tmp_path / tracker / "Disc"
        _link(a, discs[tracker] / "README")
        os.symlink(tmp_path / disc, discs[tracker] / "BDMV")
    pairs = [(discs["EMU"], discs["NOBS"], True), (discs["EMU"], discs["DARK"], False), (a, linked, True), (a, a, True), (a, renamed, False), (a, copied, False), (pack, same, True),
             (pack, short, False), (short, pack, False), (a, tmp_path / "gone" / "Movie.mkv", False), (a, pack, False)]
    theirs = _uploadrr_same_content()
    for one, other, expected in pairs:
        assert upload_folder.same_content(str(one), str(other)) is expected, (one, other)
        assert theirs(str(one), str(other)) is expected, (one, other)
    assert upload_folder.same_content(None, str(a)) is False and upload_folder.same_content("a\0", str(a)) is False


def test_a_file_a_pack_and_a_symlink_are_linked_in_another_trackers_folder(uploads, tmp_path):
    original = _file(tmp_path / "library" / "Original.mkv")
    disc = uploads / "EMU" / "Disc"
    _file(disc / "BDMV" / "STREAM" / "00001.m2ts")
    os.symlink(original, disc / "extra.mkv")
    target = uploads / "NOBS" / "Disc"
    assert upload_folder.link_tree(str(disc), str(target))
    assert os.path.samefile(disc / "BDMV" / "STREAM" / "00001.m2ts", target / "BDMV" / "STREAM" / "00001.m2ts")
    assert os.readlink(target / "extra.mkv") == str(original)
    # Again: what is there is the same, so nothing is touched; and what is not is redone.
    inode = os.stat(target).st_ino
    assert upload_folder.link_tree(str(disc), str(target)) and os.stat(target).st_ino == inode
    os.unlink(target / "extra.mkv")
    assert upload_folder.link_tree(str(disc), str(target)) and (target / "extra.mkv").is_symlink()


def test_nothing_is_left_when_it_cannot_be_linked(uploads, monkeypatch):
    pack = _file(uploads / "EMU" / "Pack" / "E01.mkv").parent
    _file(pack / "E02.mkv")
    real, calls = os.link, []

    def link(source, target, **kw):
        calls.append(target)
        if len(calls) > 1:
            raise OSError(errno.EMLINK, "too many")
        real(source, target, **kw)
    monkeypatch.setattr(os, "link", link)
    assert upload_folder.link_tree(str(pack), str(uploads / "NOBS" / "Pack")) is False
    assert not (uploads / "NOBS" / "Pack").exists() and len(list(pack.iterdir())) == 2


def test_upload_target_takes_one_entry_in_the_selected_folder(uploads):
    folder = str(uploads / "DARK")
    assert uq.upload_target(folder, "Movie (2026).mkv") == str(uploads / "DARK" / "Movie (2026).mkv")
    with pytest.raises(ValueError):
        uq.upload_target(folder, "Season 1/Episode.mkv")
    with pytest.raises(ValueError):
        uq.upload_target(folder, "Movie\x00.mkv")


def test_upload_target_keeps_the_folder_alias_and_the_seeded_link(uploads, tmp_path, monkeypatch):
    movie = tmp_path / "Original.mkv"
    movie.write_bytes(b"movie")
    alias = tmp_path / "alias"
    alias.symlink_to(uploads, target_is_directory=True)
    name = "Pel·lícula (2026) - GRUPO.mkv"
    (uploads / name).symlink_to(movie)
    monkeypatch.chdir(tmp_path)
    assert uq.upload_target("./alias/", name) == f"./alias/{name}"
    assert uq.upload_target(str(alias), name) == str(alias / name)


def test_only_the_uploads_folder_and_its_trackers_folders_count(uploads, tmp_path):
    root = str(uploads)
    assert upload_folder.folder_of(f"{root}/Movie.mkv") == (root, root)
    assert upload_folder.folder_of(f"{root}/DARK/Movie.mkv") == (root, f"{root}/DARK")
    for elsewhere in (f"{root}/Movie/Movie.mkv", f"{root}/DARK/Pack/E01.mkv", str(tmp_path / "Movie.mkv")):
        assert upload_folder.folder_of(elsewhere) is None


def test_a_symlink_inside_a_trackers_pack_is_seen_before_editing(uploads, tmp_path, monkeypatch):
    extra = tmp_path / "uploads_b"
    extra.mkdir()
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(extra)])
    monkeypatch.setattr(upload_folder, "ignored_extra_root", lambda _r: None)
    original = _file(tmp_path / "library" / "E01.mkv")
    (uploads / "EMU" / "Pack").mkdir(parents=True)
    assert upload_folder._symlinked_from_another_folder(str(original)) is None
    os.symlink(original, uploads / "EMU" / "Pack" / "E01.mkv")
    assert upload_folder._symlinked_from_another_folder(str(original))


# --- The queue ------------------------------------------------------------------------------------------------------------

def _run(conn, iid, tracker, **extra):
    job = _trabajo(conn, iid, tracker=tracker, **extra)
    uq._run_queued_job(job)
    return _fila(conn, job)


def _completed(conn, row):
    conn.execute("UPDATE upload_jobs SET status = 'completed', stage = 'completed', torrent_subido = 1, "
                 "result_torrent_id = '7' WHERE id = ?", (row["id"],))
    conn.commit()


def test_what_seeds_from_the_uploads_folder_itself_is_left_there(db_conn, pipeline):
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    before = os.stat(pipeline.destino)

    row = _run(db_conn, iid, "nobs")

    mine = pipeline.destino.parent / "NOBS" / pipeline.destino.name
    assert row["status"] != "failed", _logs(db_conn, row["id"])
    assert row["prepared_path"] == str(mine) and os.path.samefile(mine, pipeline.destino)
    assert os.stat(pipeline.destino).st_mtime_ns == before.st_mtime_ns and pipeline.preparados == []


@pytest.mark.parametrize("copy", [True, False])
def test_the_same_tracker_does_not_get_it_twice_through_its_new_folder(db_conn, pipeline, copy):
    """N.O.B.S already has it, from the uploads folder itself, and eMuwarez's copy could be linked in NOBS/."""
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    theirs = _link(pipeline.destino, pipeline.destino.parent / "EMU" / pipeline.destino.name)
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE id = ?", (str(theirs), emu))
    done = _trabajo(db_conn, iid, tracker="nobs", status="completed", stage="completed", torrent_subido=1,
                    prepared_path=str(pipeline.destino))
    db_conn.commit()

    row = _run(db_conn, iid, "nobs", **({"copia_de_job_id": emu} if copy else {}))

    assert row["status"] == "failed" and f"subida #{done}" in row["error_message"]
    assert not (pipeline.destino.parent / "NOBS").exists()


@pytest.mark.parametrize("orphan", [True, False])
@pytest.mark.parametrize("copy", [True, False])
def test_the_same_tracker_does_not_get_it_twice_after_sharing_anothers_path(db_conn, pipeline, orphan, copy):
    """N.O.B.S seeds from eMuwarez's path and Milnueve has a link of its own: that one isn't a way in."""
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    nobs = _file(pipeline.destino.parent / "NOBS" / pipeline.destino.name, b"seeding")
    shared = _run(db_conn, iid, "nobs")
    _completed(db_conn, shared)
    mnv = _run(db_conn, iid, "mnv")
    _completed(db_conn, mnv)
    if not orphan:
        os.unlink(nobs)

    row = _run(db_conn, iid, "nobs", **({"copia_de_job_id": mnv["id"]} if copy else {}))

    assert row["status"] == "failed" and f"subida #{shared['id']}" in row["error_message"], _logs(db_conn, row["id"])


def test_a_library_file_in_the_trackers_folder_is_never_replaced(db_conn, pipeline):
    """A manual library inside the uploads folder: a failed attempt that went up in place points at the original."""
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    original = _file(pipeline.destino.parent / "NOBS" / pipeline.destino.name, b"original")
    db_conn.execute("UPDATE library_items SET path = ? WHERE id = ?", (str(original), iid))
    _trabajo(db_conn, iid, tracker="nobs", status="failed", stage="failed", prepared_path=str(original))
    job = _trabajo(db_conn, iid, tracker="nobs")
    for files in ([(iid, str(original), original.name)], []):  # as this upload's source, and as any library item
        t = uq._Trabajo(job, db_conn, get_upload_job(job, conn=db_conn), {}, iid, False, None, {}, ficheros=files,
                        destino_uploadrr=str(pipeline.destino))
        assert uq._enlazar_en_su_carpeta(t) is None
        assert original.read_bytes() == b"original" and t.destino_uploadrr == str(pipeline.destino)


def test_a_retry_keeps_its_own_file_over_another_trackers(db_conn, pipeline):
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    mine = _file(pipeline.destino.parent / "NOBS" / "Own.mkv", b"edited")
    before = _trabajo(db_conn, iid, tracker="nobs", status="failed", stage="failed", etapa_parada="preflight",
                      prepared_path=str(mine), remux_snapshot_json="{}",
                      huellas_preparacion_json=json.dumps({"Own.mkv": uq._huella_de(str(pipeline.origen))}))

    row = _run(db_conn, iid, "nobs", retry_of_job_id=before, reutiliza_preparacion=1)

    assert row["prepared_path"] == str(mine) and mine.read_bytes() == b"edited", _logs(db_conn, row["id"])
    assert pipeline.preparados == []


@pytest.mark.parametrize("marked", [True, False])
def test_another_trackers_file_is_not_shared_from_a_disk_that_may_be_unmounted(
        db_conn, pipeline, tmp_path, monkeypatch, marked):
    """Its own failed attempt links to the same content: that one is not taken from there either."""
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    extra = tmp_path / "uploads_b"
    there = _link(pipeline.destino, extra / "EMU" / pipeline.destino.name)
    mine = _link(pipeline.destino, pipeline.destino.parent / "NOBS" / pipeline.destino.name)
    db_conn.execute("UPDATE upload_jobs SET prepared_path = ? WHERE tracker = 'emu'", (str(there),))
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(extra)])
    monkeypatch.setattr(upload_folder, "ignored_extra_root", lambda _r: None)
    monkeypatch.setattr(upload_folder, "_used_before", lambda _r: True)
    if marked:
        (extra / upload_folder.DISK_MARKER).touch()
    print_of = json.dumps({mine.name: uq._huella_de(str(pipeline.origen))})
    before = _trabajo(db_conn, iid, tracker="nobs", status="failed", stage="failed", prepared_path=str(mine),
                      remux_snapshot_json="{}", huellas_preparacion_json=print_of)
    job = _trabajo(db_conn, iid, tracker="nobs", retry_of_job_id=before)
    t = uq._Trabajo(job, db_conn, get_upload_job(job, conn=db_conn), {}, iid, False, None, {})

    path, donor, _files = uq._names_in_use(t, [(iid, str(pipeline.origen), mine.name)])

    assert (path, donor and donor["tracker"]) == ((str(there), "emu") if marked else (str(mine), None))


def test_a_failed_link_shares_the_other_uploads_file(db_conn, pipeline, monkeypatch):
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    monkeypatch.setattr(upload_folder, "link_tree", lambda _s, _t: False)

    row = _run(db_conn, iid, "nobs")

    assert row["status"] != "failed" and row["prepared_path"] == str(pipeline.destino)
    assert (f"No se pudo enlazar «{pipeline.destino.name}» en la carpeta de N.O.B.S: se siembra desde la de la "
            "otra subida.") in _logs(db_conn, row["id"])


@pytest.mark.parametrize("others", [True, False])
def test_only_the_links_of_a_failed_pack_are_removed(db_conn, uploads, tmp_path, others):
    """Whatever else its folder holds may be the only copy."""
    originals = [_file(tmp_path / "media" / f"E0{n}.mkv") for n in (1, 2)]
    pack = uploads / "EMU" / "Pack"
    for original in originals:
        _link(original, pack / original.name)
    kept = [_file(pack / "Extra.mkv", b"only copy")] if others else []
    db_conn.execute("""INSERT INTO upload_jobs (tracker, status, stage, title, path, source_path, prepared_path,
                                                created_at, updated_at)
                       VALUES ('emu', 'failed', 'x', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                    (str(pack),))
    uq._clear_other_folders(db_conn, str(uploads / "NOBS" / "Pack"), [str(f) for f in originals])
    assert (sorted(pack.iterdir()) if pack.exists() else []) == kept
    assert (uploads / "EMU").is_dir() and all(f.exists() for f in originals)


@pytest.mark.parametrize("name", ["DARK", "Store", "Store/dark"])
def test_a_pack_from_before_named_like_a_tracker_is_not_deleted_once_it_holds_uploads(
        db_conn, uploads, name):
    """Its deletion was left pending; since then that folder is the one of that tracker's uploads."""
    from emuwarr.database import get_json_state, set_json_state
    from emuwarr.services.upload_execution import ciclo_de_vida
    pack, free = uploads / name.split("/")[0], uploads / "Free"
    seeded = _file(uploads / name / "Movie.mkv")
    if name != "DARK":  # where DARK's folder leads
        (uploads / "DARK").symlink_to(uploads / name)
    _file(free / "E01.mkv")
    # Whether or not the upload that seeds in it is still on the list.
    set_json_state(db_conn, ciclo_de_vida.ENLACES_POR_QUITAR, {"quitar": [str(pack), str(free)], "siembra": []})
    ciclo_de_vida.quitar_enlaces_pendientes(db_conn)
    assert seeded.exists() and not free.exists()
    assert get_json_state(db_conn, ciclo_de_vida.ENLACES_POR_QUITAR) is None


@pytest.mark.parametrize("where", ["alias", "alias with another name", "symlink", "deeper", "mapped", "mapped by name", "windows"])
def test_deleting_an_upload_leaves_the_librarys_files_however_they_are_written(
        db_conn, uploads, tmp_path, monkeypatch, where):
    from emuwarr.database import set_json_state
    from emuwarr.services.upload_execution import ciclo_de_vida
    (tmp_path / "alias").symlink_to(uploads)
    if where == "alias":
        prepared = original = _file(uploads / "Movie.mkv")
        _peli(db_conn, str(tmp_path / "alias" / "Movie.mkv"))
    elif where == "alias with another name":  # a folder that leads into the pack
        prepared = uploads / "EMU" / "Pack"
        original = _file(prepared / "E01.mkv")
        (tmp_path / "series").symlink_to(prepared)
        _peli(db_conn, str(tmp_path / "series" / "E01.mkv"))
    elif where == "symlink":  # the library's file is one, to the upload's
        prepared = original = _file(uploads / "EMU" / "Movie.mkv")
        (tmp_path / "Film.mkv").symlink_to(prepared)
        _peli(db_conn, str(tmp_path / "Film.mkv"))
    elif where != "deeper":  # as Radarr or Sonarr sees it
        prepared = original = _file(uploads / "Movie.mkv")
        source, target, seen = {
            "mapped": ("/data/up", uploads, "/data/up/Movie.mkv"), "windows": ("D:\\up", uploads, "D:\\up\\Movie.mkv"),
            "mapped by name": ("/data/one.mkv", prepared, "/data/one.mkv")}[where]
        monkeypatch.setattr(path_mapping, "get_path_mappings", lambda _c=None: [{"from": source, "to": str(target)}])
        _peli(db_conn, seen)
    else:
        prepared = uploads / "Disc"
        original = _file(prepared / "BDMV" / "00001.m2ts")
        _peli(db_conn, str(original))
    set_json_state(db_conn, ciclo_de_vida.ENLACES_POR_QUITAR, {"quitar": [str(prepared)], "siembra": []})
    ciclo_de_vida.quitar_enlaces_pendientes(db_conn, frozenset({str(prepared)}))
    assert original.exists()


@pytest.mark.parametrize("sent", [True, False])
def test_deleting_a_failed_upload_leaves_the_file_of_one_that_may_be_on_its_tracker(db_conn, uploads, sent):
    from emuwarr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    shared = _file(uploads / "Movie.mkv")
    item = _peli(db_conn, "/elsewhere/Movie.mkv")
    failed = _trabajo(db_conn, item, status="failed", prepared_path=str(shared))
    _trabajo(db_conn, item, tracker="nobs", status="failed", prepared_path=str(shared),
             post_iniciado_at="2026-01-01 00:00:00" if sent else None)
    assert delete_upload_job(failed, confirmation=DELETE_CONFIRMATION_TOKEN, conn=db_conn)["ok"]
    assert shared.exists() is sent


@pytest.mark.parametrize("cut_one", ["its own", "another item's", "to another tracker", "removed"])
def test_preparing_an_upload_never_redoes_another_that_may_be_on_the_tracker(
        db_conn, pipeline, cut_one):
    same_item, own = cut_one not in ("another item's", "removed"), cut_one in ("its own", "removed")
    item = _peli(db_conn, str(pipeline.origen))
    other = item if same_item else _peli(db_conn, "/elsewhere/Other.mkv")
    there = _file(pipeline.destino.parent / "EMU" / pipeline.destino.name, b"already sent")
    cut = _trabajo(db_conn, other, tracker="nobs" if cut_one == "to another tracker" else "emu", status="failed",
                   prepared_path=str(there), post_iniciado_at="2026-01-01 00:00:00")
    if cut_one == "removed":
        there.unlink()
    row = _run(db_conn, item, "emu")
    logs = _logs(db_conn, row["id"])
    assert (row["status"] == "failed", pipeline.preparados == []) == (not own, not own), logs
    assert any(f"«{there.name}» es de la subida #{cut}" in m for m in logs) is not own


def test_an_item_that_is_in_the_uploads_folder_goes_to_another_tracker_after_a_cut_one(
        db_conn, pipeline, monkeypatch):
    """Its file is the same for every tracker, and nothing replaces it."""
    from emuwarr.services import nomenclature
    pipeline.destino.write_bytes(b"the library's")
    monkeypatch.setattr(nomenclature, "build_nomenclature_apply_plan", lambda *a, **k: {
        "status": "ready", "source_path": str(pipeline.destino), "nombre": pipeline.destino.name, "proposal": None,
        "raw_destination_path": None})
    monkeypatch.setattr(uq, "_preparar_fichero", lambda *a, **k: {
        "metodo": "original", "original_editado": False, "pistas": None, "omitida": "Ninguno"})
    item = _peli(db_conn, str(pipeline.destino))
    _trabajo(db_conn, item, status="failed", prepared_path=str(pipeline.destino), post_iniciado_at="2026-01-01 00:00:00")
    row = _run(db_conn, item, "nobs")
    assert row["status"] != "failed" and row["prepared_path"] == str(pipeline.destino), _logs(db_conn, row["id"])
    assert pipeline.destino.read_bytes() == b"the library's"


@pytest.mark.parametrize("folder", ["DARK", "EMU/DARK", "Store", "Extra"])
def test_a_pack_named_like_a_shared_folder_leaves_its_uploads_alone(
        db_conn, uploads, tmp_path, monkeypatch, folder):
    pack = uploads / folder
    if folder == "EMU/DARK":  # EMU's folder is the uploads folder itself
        (uploads / "EMU").symlink_to(uploads)
    elif folder == "Store":  # where DARK's folder leads
        pack.mkdir()
        (uploads / "DARK").symlink_to(pack)
    elif folder == "Extra":  # another uploads folder, inside the first
        monkeypatch.setattr(upload_folder, "uploads_roots", lambda: [str(uploads), str(pack)])
    original = _file(tmp_path / "media" / "E01.mkv")
    link = _link(original, uploads / "DARK" / "E01.mkv" if "DARK" in folder else pack / "E01.mkv")
    db_conn.execute("""INSERT INTO upload_jobs (tracker, status, stage, title, path, source_path, prepared_path,
                                                created_at, updated_at)
                       VALUES ('emu', 'failed', 'x', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                    (str(pack),))
    uq._clear_other_folders(db_conn, str(uploads / "NOBS" / pack.name), [str(original)])
    assert link.exists()


def test_a_link_seen_through_two_folders_that_are_one_counts_once(db_conn, uploads, tmp_path):
    original = _file(tmp_path / "media" / "Movie.mkv")
    _link(original, uploads / "EMU" / "Movie.mkv")
    (uploads / "DARK").symlink_to(uploads / "EMU")
    for folder in ("EMU", "DARK"):
        db_conn.execute("""INSERT INTO upload_jobs (tracker, status, stage, title, path, source_path, prepared_path,
                                                    created_at, updated_at)
                           VALUES (?, 'failed', 'x', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                        (folder.lower(), str(uploads / folder / "Movie.mkv")))
    assert uq._links_to_replace(str(original), db_conn, str(uploads / "NOBS" / "Movie.mkv")) == 1


def test_a_folder_that_cannot_be_listed_is_not_the_same_content(tmp_path, monkeypatch):
    one, other = (tmp_path / d / "Disc" for d in ("EMU", "NOBS"))
    readme = _file(one / "README")
    _link(readme, other / "README")
    for disc in (one, other):
        _file(disc / "BDMV" / "00001.m2ts")
    real = os.scandir

    def scandir(path="."):
        if str(path).endswith("BDMV"):
            raise PermissionError(errno.EACCES, "denied", str(path))
        return real(path)
    monkeypatch.setattr(os, "scandir", scandir)
    assert upload_folder.same_content(str(one), str(other)) is False
    with pytest.raises(PermissionError):  # tmp_de_otro_fichero takes it as another content
        _uploadrr_same_content()(str(one), str(other))


def test_a_link_that_vanishes_while_looking_does_not_stop_the_rest(uploads, tmp_path, monkeypatch):
    original = _file(tmp_path / "media" / "E01.mkv")
    link = _link(original, uploads / "EMU" / "Pack" / "E01.mkv")
    real = os.listdir
    monkeypatch.setattr(uq.os, "listdir", lambda folder: ["Gone.mkv", *real(folder)])
    assert uq._links_in(str(link.parent), str(original)) == [str(link)]


def test_nothing_is_linked_through_a_trackers_folder_that_leads_elsewhere(uploads, tmp_path):
    source = _file(uploads / "EMU" / "Movie.mkv")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (uploads / "DARK").symlink_to(elsewhere)
    assert not upload_folder.link_tree(str(source), str(uploads / "DARK" / "Movie.mkv"))
    _link(source, elsewhere / "Movie.mkv")  # not even what is already there
    assert not upload_folder.link_tree(str(source), str(uploads / "DARK" / "Movie.mkv"))


def test_a_first_upload_does_not_go_to_a_trackers_folder_that_leads_elsewhere(uploads, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (uploads / "DARK").symlink_to(tmp_path / "elsewhere")
    folders = {tracker: uq._own_folder(uq._Trabajo(1, None, {"tracker": tracker}, {}, 1, False, None, {}), str(uploads), [])
               for tracker in ("dark", "nobs")}
    assert folders == {"dark": str(uploads), "nobs": str(uploads / "NOBS")}


@pytest.mark.parametrize("alias", ["the library", "a tracker's folder"])
def test_clearing_a_failed_pack_through_an_alias_never_deletes_an_original(db_conn, uploads, tmp_path, alias):
    pack = uploads / "EMU" / "Pack"
    if alias == "the library":  # the originals are what the failed row points at
        originals = [_file(pack / "E01.mkv")]
        (tmp_path / "library").symlink_to(uploads / "EMU")
        sources = [str(tmp_path / "library" / "Pack" / "E01.mkv")]
    else:  # two folders that are one: the second pass finds nothing
        originals = [_file(tmp_path / "media" / "E01.mkv")]
        _link(originals[0], pack / "E01.mkv")
        (uploads / "DARK").symlink_to(uploads / "EMU")
        sources = [str(originals[0])]
    for tracker in ("EMU", "DARK"):
        db_conn.execute("""INSERT INTO upload_jobs (tracker, status, stage, title, path, source_path, prepared_path,
                                                    created_at, updated_at)
                           VALUES (?, 'failed', 'x', 'X', '', '', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                        (tracker.lower(), str(uploads / tracker / "Pack")))
    uq._clear_other_folders(db_conn, str(uploads / "NOBS" / "Pack"), sources)
    assert originals[0].exists() and pack.exists() is (alias == "the library")


@pytest.mark.parametrize("held_by, taken", [
    ("uncertain", False), ("uncertain, by an alias", False), ("failed", True), ("library", False),
    ("library, by an alias", False), ("everyone", False)])
def test_the_link_never_replaces_what_may_be_on_the_tracker_or_is_the_librarys(
        db_conn, pipeline, tmp_path, held_by, taken):
    """Another item's failed attempt left another content by the same name in the tracker's folder."""
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    there = _file(pipeline.destino.parent / "NOBS" / pipeline.destino.name, b"other content")
    alias = tmp_path / "alias"
    alias.symlink_to(pipeline.destino.parent)
    if held_by.startswith("library"):  # a disc whose folder holds an original of the library, deeper
        there.unlink()
        there = _file(there / "BDMV" / "00001.m2ts", b"other content")
    if held_by == "everyone":  # another tracker's folder leads to it
        there.unlink()
        (pipeline.destino.parent / "DARK").symlink_to(there)
        there = _file(there / "Movie.mkv", b"other content")
    spelled = alias if held_by.endswith("alias") else pipeline.destino.parent
    other = _peli(db_conn, str(spelled / there.relative_to(pipeline.destino.parent)))
    _trabajo(db_conn, other, tracker="nobs", status="failed", stage="failed",
             prepared_path=str(pipeline.destino.parent / "NOBS" / pipeline.destino.name),
             post_iniciado_at="2026-01-01 00:00:00" if held_by == "uncertain" else None)
    if held_by == "uncertain, by an alias":  # next to a plain failure that recorded the usual path
        _trabajo(db_conn, other, tracker="nobs", status="failed", stage="failed",
                 prepared_path=str(alias / "NOBS" / pipeline.destino.name), post_iniciado_at="2026-01-01 00:00:00")
    if not held_by.startswith("library"):
        db_conn.execute("UPDATE library_items SET path = '/elsewhere/Other.mkv' WHERE id = ?", (other,))

    row = _run(db_conn, iid, "nobs")

    mine = pipeline.destino.parent / "NOBS" / pipeline.destino.name
    assert row["prepared_path"] == str(mine if taken else pipeline.destino), _logs(db_conn, row["id"])
    assert taken or there.read_bytes() == b"other content"


def test_what_a_deleted_upload_may_seed_in_the_trackers_folder_is_not_taken(db_conn, pipeline):
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    orphan = _file(pipeline.destino.parent / "NOBS" / pipeline.destino.name, b"seeding")

    row = _run(db_conn, iid, "nobs")

    assert row["status"] != "failed" and row["prepared_path"] == str(pipeline.destino)
    assert orphan.read_bytes() == b"seeding"


def test_deleting_one_upload_leaves_the_other_trackers_file(db_conn, pipeline):
    from emuwarr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    row = _run(db_conn, iid, "nobs")
    db_conn.execute("UPDATE upload_jobs SET status = 'failed' WHERE id = ?", (row["id"],))
    db_conn.commit()

    assert delete_upload_job(row["id"], confirmation=DELETE_CONFIRMATION_TOKEN, conn=db_conn)["ok"]

    assert not os.path.lexists(row["prepared_path"]) and pipeline.destino.exists()
    assert _fila(db_conn, emu)["prepared_path"] == str(pipeline.destino)


def test_a_retry_links_it_again_instead_of_preparing_another(db_conn, pipeline):
    iid, _emu = _subida_a_emu_hecha(db_conn, pipeline)
    first = _run(db_conn, iid, "nobs")
    db_conn.execute("UPDATE upload_jobs SET status = 'failed', etapa_parada = 'preflight' WHERE id = ?", (first["id"],))
    db_conn.commit()
    os.unlink(first["prepared_path"])

    row = _run(db_conn, iid, "nobs", retry_of_job_id=first["id"])

    assert row["status"] != "failed", _logs(db_conn, row["id"])
    assert row["prepared_path"] == first["prepared_path"] and pipeline.preparados == []
    assert os.path.samefile(row["prepared_path"], pipeline.destino)


def test_a_copy_of_a_copy_goes_to_its_own_folder(db_conn, pipeline):
    iid, emu = _subida_a_emu_hecha(db_conn, pipeline)
    nobs = _run(db_conn, iid, "nobs", copia_de_job_id=emu)
    _completed(db_conn, nobs)

    row = _run(db_conn, iid, "mnv", copia_de_job_id=nobs["id"])

    assert row["prepared_path"] == str(pipeline.destino.parent / "MNV" / pipeline.destino.name), _logs(db_conn, row["id"])
    assert os.stat(pipeline.destino).st_nlink >= 3


# --- What the other tracker's upload left: BASE.torrent, screenshots, pieces ----------------------------------------------

@pytest.fixture
def linked(db_conn, tmp_path):
    """An upload to eMuwarez and one to N.O.B.S that resumes it, each with its own link; and a third file of that name."""
    theirs = _file(tmp_path / "EMU" / "Movie.mkv")
    mine = _link(theirs, tmp_path / "NOBS" / "Movie.mkv")
    other = _file(tmp_path / "MNV" / "Movie.mkv")
    iid = _peli(db_conn, str(tmp_path / "library.mkv"))
    done = {"status": "completed", "stage": "completed", "torrent_subido": 1}
    emu = _trabajo(db_conn, iid, prepared_path=str(theirs), result_torrent_id="42", **done)
    _trabajo(db_conn, iid, tracker="mnv", prepared_path=str(other), result_torrent_id="43", **done)
    nobs = _trabajo(db_conn, iid, tracker="nobs", prepared_path=str(mine), copia_de_job_id=emu, reanuda_uploadrr=1)
    return {"emu": emu, "job": get_upload_job(nobs, conn=db_conn), "theirs": theirs, "mine": mine, "tmp": tmp_path}


def test_the_pieces_come_from_the_other_links_of_the_same_content(db_conn, linked, monkeypatch):
    asked = []

    def hashes(_conn, paths):
        asked.extend(paths)
        return {str(linked["theirs"]): ["a" * 40]}
    monkeypatch.setattr(seeding_qbit, "content_infohashes_by_path", hashes)
    assert [u["id"] for u in uploads_with_same_file(linked["job"], db_conn)] == [linked["emu"]]
    assert base_desde_para(linked["job"], db_conn, str(Path(__file__).parents[1] / "uploadrr"))[-2:] == [
        "QBIT:" + "a" * 40, "EMU:42"]
    assert asked == [str(linked["mine"]), str(linked["theirs"])]


def test_the_source_still_counts_once_its_own_link_is_gone(db_conn, linked):
    os.unlink(linked["theirs"])
    assert paths_with_same_content(linked["job"], db_conn) == [str(linked["mine"]), str(linked["theirs"])]


def test_the_temporary_folder_of_the_other_link_is_reused(linked):
    assert tmp_es_del_fichero({"path": str(linked["theirs"])}, str(linked["mine"]))
    assert not tmp_es_del_fichero({"path": str(linked["tmp"] / "MNV" / "Movie.mkv")}, str(linked["mine"]))


def test_hosted_screenshots_pass_to_the_other_link(db_conn, linked):
    uploadrr = linked["tmp"] / "uploadrr"
    meta = _file(uploadrr / "tmp" / "Movie.mkv" / "meta.json")
    image = {"img_url": "https://i.ibb.co/a/1.png", "raw_url": "https://i.ibb.co/a/1.png", "web_url": "https://ibb.co/a",
             "local_file": "1.png"}
    meta.write_text(json.dumps({"path": str(linked["theirs"]), "image_list": {"main": [image], "episodes": {}},
                                "pasos_hechos": ["screenshots", "torrent"]}), encoding="utf-8")
    assert ca.guardar(linked["emu"], str(uploadrr), str(linked["theirs"]), ca.huellas(str(linked["theirs"]))) == 1
    os.unlink(meta)
    meta.parent.rmdir()

    assert ca.sembrar(linked["job"], str(uploadrr))
    seeded = json.loads(meta.read_text(encoding="utf-8"))
    assert seeded["path"] == str(linked["mine"]) and len(seeded["image_list"]["main"]) == 1
