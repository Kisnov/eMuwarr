"""One uploads folder per disk (UPLOADRR_EXTRA_UPLOADS_DIRS).

A hard link can't leave its filesystem, so with movies on one disk and series on another a single uploads folder
gives one of them symlinks. Each extra folder lives on another disk, and a file goes to the first folder where it gets
a hard link. Here two "disks" are two folders under tmp_path, and `os.link` fails with EXDEV between them, as the
kernel does. Without extra folders nothing changes: one folder and no probing.
"""
from __future__ import annotations

import errno
import os
import shutil

import pytest

from emuwarez_uploadrr.services import upload_folder


@pytest.fixture
def disks(tmp_path, monkeypatch):
    """Disk A holds the main uploads folder, disk B an extra one. A link between them fails with EXDEV."""
    a, b = tmp_path / "disk_a", tmp_path / "disk_b"
    (a / "movies").mkdir(parents=True)
    (b / "series").mkdir(parents=True)
    uploads_a, uploads_b = a / "uploads", b / "uploads"
    uploads_b.mkdir()  # an extra folder has to exist: the app never creates one (its disk may be unmounted)
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(uploads_a))
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(uploads_b)])
    real_link = os.link

    def disk(path) -> str:
        return "b" if os.path.abspath(path).startswith(str(b) + os.sep) else "a"

    def link(source, target, *args, **kwargs):
        if disk(source) != disk(target):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_link(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "link", link)
    movie = a / "movies" / "Movie (2024).mkv"
    movie.write_bytes(b"m" * 1024)
    episode = b / "series" / "Show S01E01.mkv"
    episode.write_bytes(b"e" * 1024)
    return {"a": a, "b": b, "uploads_a": uploads_a, "uploads_b": uploads_b, "movie": movie, "episode": episode}


# --- configuration -------------------------------------------------------------------------------------------------

def test_the_variable_takes_absolute_paths_separated_like_path():
    assert upload_folder._parse_roots("/data/b/uploads/emu:relative/x: /data/c/up/ :~/up") == (
        ["/data/b/uploads/emu", "/data/c/up"], ["relative/x", "~/up"])
    assert upload_folder._parse_roots("") == ([], [])


def test_without_extra_folders_there_is_one_folder_and_no_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(upload_folder, "UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [])
    probes = []
    monkeypatch.setattr(upload_folder, "check_link", lambda *a, **k: probes.append(a) or {"ok": True})
    f = tmp_path / "x.mkv"
    f.write_bytes(b"x")

    assert upload_folder.uploads_roots() == [str(tmp_path / "uploads")]
    assert upload_folder.root_for(str(f)) == str(tmp_path / "uploads")
    assert probes == []


def test_an_extra_folder_that_is_a_mount_point_is_not_used(disks, monkeypatch):
    """The disk itself (`/data/disco_b`) as an uploads folder would make its library look like upload links."""
    real_ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: str(p) == str(disks["uploads_b"]) or real_ismount(p))

    assert upload_folder.uploads_roots() == [str(disks["uploads_a"])]
    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])) == (
        "es un punto de montaje (el disco entero): usa una carpeta propia dentro, p. ej. "
        f"{disks['uploads_b'] / 'uploads' / 'emu'}")
    assert upload_folder.root_for(str(disks["episode"])) == str(disks["uploads_a"])


def test_a_missing_extra_folder_is_not_used_nor_created(disks):
    """Its disk may not be mounted: creating it would put uploads on the disk below, hidden once it mounts again."""
    disks["uploads_b"].rmdir()

    assert upload_folder.uploads_roots() == [str(disks["uploads_a"])]
    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])) == "no existe: créala en el disco que le toca"
    assert upload_folder.root_for(str(disks["episode"])) == str(disks["uploads_a"])
    upload_folder.ensure_root()
    assert not disks["uploads_b"].exists()


def test_an_extra_folder_holding_the_library_is_not_used(disks, isolated_db):
    """`/data/disco_b/series` (Sonarr's folder) or `/data` as an extra folder: its files would count as upload links,
    renamed and deleted as such. Also through a path mapping."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.settings import set_setting
    conn = connect()
    init_db(conn)
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "path, updated_at) VALUES ('episode', 'E1', 'Disponible', 'Sin petición', 'N/A', "
                 "'/tv/Show S01E01.mkv', CURRENT_TIMESTAMP)")
    set_setting(conn, "library.path_mappings", f'[{{"from": "/tv", "to": "{disks["uploads_b"]}"}}]')
    conn.commit()
    conn.close()

    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])) == (
        "contiene la biblioteca (/tv/Show S01E01.mkv): usa una carpeta propia, fuera de las de Radarr y Sonarr")
    assert upload_folder.uploads_roots() == [str(disks["uploads_a"])]
    assert not upload_folder.in_uploads_folder(str(disks["uploads_b"] / "Show S01E01.mkv"))


def test_a_folder_beside_the_library_is_used(disks, isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "path, updated_at) VALUES ('episode', 'E1', 'Disponible', 'Sin petición', 'N/A', ?, CURRENT_TIMESTAMP)", (str(disks["episode"]),))
    # A sibling whose name starts the same is not inside.
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "path, updated_at) VALUES ('episode', 'E2', 'Disponible', 'Sin petición', 'N/A', ?, CURRENT_TIMESTAMP)", (str(disks["uploads_b"]) + "-old/x.mkv",))
    conn.commit()
    conn.close()
    assert upload_folder.uploads_roots() == [str(disks["uploads_a"]), str(disks["uploads_b"])]


def test_the_innermost_folder_owns_a_path(disks, monkeypatch):
    nested = disks["uploads_a"] / "disk_c"
    nested.mkdir(parents=True)
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(nested)])
    assert upload_folder.root_of(str(nested / "x.mkv")) == str(nested)
    assert upload_folder.root_of(str(disks["uploads_a"] / "x.mkv")) == str(disks["uploads_a"])


def test_the_same_folder_twice_counts_once(disks, monkeypatch):
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(disks["uploads_b"]), str(disks["uploads_a"]),
                                                               str(disks["uploads_b"]) + "/"])
    assert upload_folder.uploads_roots() == [str(disks["uploads_a"]), str(disks["uploads_b"])]


# --- which folder a file goes to -----------------------------------------------------------------------------------

def test_each_file_goes_to_the_folder_on_its_disk(disks):
    assert upload_folder.root_for(str(disks["movie"])) == str(disks["uploads_a"])
    assert upload_folder.root_for(str(disks["episode"])) == str(disks["uploads_b"])


def test_with_no_hard_link_anywhere_it_falls_back_to_the_main_folder(disks, monkeypatch):
    """A CIFS share, say: no folder gets a hard link, so it goes to the main one with a symlink, as before."""
    def never(source, target, *a, **k):
        raise OSError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(os, "link", never)
    assert upload_folder.root_for(str(disks["episode"])) == str(disks["uploads_a"])
    assert upload_folder.check_link(str(disks["episode"]))["tipo"] == "simbólico"


def test_check_link_without_root_probes_the_files_own_folder(disks):
    probe = upload_folder.check_link(str(disks["episode"]))
    assert probe == {"ok": True, "tipo": "duro", "error": None, "root": str(disks["uploads_b"])}
    assert upload_folder.check_link(str(disks["movie"]))["root"] == str(disks["uploads_a"])
    # No probe link is left behind in either folder.
    assert os.listdir(disks["uploads_a"]) == [] and os.listdir(disks["uploads_b"]) == []


def test_a_disc_folder_is_placed_by_one_of_its_files(disks):
    disc = disks["b"] / "movies" / "Disc (2020)"
    (disc / "BDMV" / "STREAM").mkdir(parents=True)
    (disc / "BDMV" / "STREAM" / "00000.m2ts").write_bytes(b"d")
    assert upload_folder.root_for(str(disc)) == str(disks["uploads_b"])

    r = upload_folder.prepare_disc_folder("Disc 2020 FBD", str(disc))
    assert r["status"] == "ready" and r["carpeta"] == str(disks["uploads_b"] / "Disc 2020 FBD")
    assert r["metodos"] == ["enlace duro"]


def test_a_file_on_its_disk_is_prepared_with_a_hard_link(disks):
    r = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")

    assert r["status"] == "ready" and r["ruta"] == str(disks["uploads_b"] / "Show.S01E01.mkv")
    assert r["metodos"] == ["enlace duro"]
    assert os.stat(r["ruta"]).st_ino == disks["episode"].stat().st_ino


def test_a_pack_goes_whole_to_the_folder_of_its_first_episode(disks):
    second = disks["b"] / "series" / "Show S01E02.mkv"
    second.write_bytes(b"f")
    r = upload_folder.prepare_pack_folder("Show S01", [(str(disks["episode"]), "Show.S01E01.mkv"),
                                                       (str(second), "Show.S01E02.mkv")])

    assert r["status"] == "ready" and r["carpeta"] == str(disks["uploads_b"] / "Show S01")
    assert r["metodos"] == ["enlace duro"]


def test_an_explicit_root_still_wins(disks):
    r = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv", root=str(disks["uploads_a"]))
    assert r["ruta"] == str(disks["uploads_a"] / "Show.S01E01.mkv")
    assert r["metodos"] == ["enlace simbólico"]


# --- "is it in the uploads folder?" --------------------------------------------------------------------------------

def test_every_folder_counts_as_the_uploads_folder(disks):
    for root in (disks["uploads_a"], disks["uploads_b"]):
        root.mkdir(exist_ok=True)
        assert upload_folder.in_uploads_folder(str(root / "x.mkv"))
        assert upload_folder.root_of(str(root / "pack" / "x.mkv")) == str(root)
        assert not upload_folder.in_uploads_folder(str(root))
    assert not upload_folder.in_uploads_folder(str(disks["episode"]))
    assert upload_folder.root_of(str(disks["episode"])) is None
    # An explicit root still means only that one.
    assert not upload_folder.in_uploads_folder(str(disks["uploads_b"] / "x.mkv"), root=str(disks["uploads_a"]))


def test_links_are_deleted_from_any_folder_and_never_the_library(disks):
    single = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")["ruta"]
    pack = upload_folder.prepare_pack_folder("Show S01", [(str(disks["episode"]), "E01.mkv")])["carpeta"]

    assert upload_folder.delete_from_uploads(single)
    assert upload_folder.delete_from_uploads(pack)
    assert not upload_folder.delete_from_uploads(str(disks["episode"]))
    assert disks["episode"].exists() and os.listdir(disks["uploads_b"]) == [upload_folder.DISK_MARKER]


def test_an_extra_folder_that_holds_the_library_is_flagged(disks):
    """Same guard as the main folder: an extra folder that is (or holds) an allowed root makes the library look like
    upload links."""
    assert upload_folder.covers_library([str(disks["a"] / "movies")]) is None
    reason = upload_folder.covers_library([str(disks["uploads_b"] / "media")])
    assert reason and str(disks["uploads_b"]) in reason


def test_ensure_root_creates_the_main_folder(disks):
    assert upload_folder.ensure_root()
    assert disks["uploads_a"].is_dir() and disks["uploads_b"].is_dir()


# --- the other modules that ask -------------------------------------------------------------------------------------

def test_qbittorrent_matches_a_torrent_saved_in_an_extra_folder(disks):
    from emuwarez_uploadrr.services import seeding_qbit as sq
    link = str(disks["uploads_b"] / "Show.S01E01.mkv")

    def indices(save_path):
        return sq._indices([sq._resumir({"hash": "h" * 40, "name": "Show.S01E01.mkv", "save_path": save_path})])

    found, how = sq.casar(link, indices(str(disks["uploads_b"] / "old")), "")
    assert found["hash"] == "h" * 40 and how == "nombre"
    # Saved anywhere else, the same name is somebody else's download.
    assert sq.casar(link, indices(str(disks["b"] / "downloads")), "") == (None, "")


def test_a_manual_library_folder_cannot_be_an_uploads_folder(disks):
    from emuwarez_uploadrr.services.library.carpeta import _videos, ruta_de_carpeta
    with pytest.raises(ValueError):
        ruta_de_carpeta(str(disks["uploads_b"]))
    upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")
    # A scan of disk B sees the episode, not its link in the uploads folder.
    assert _videos(str(disks["b"])) == [str(disks["episode"])]


def test_diagnostics_lists_the_folders_and_why_one_is_ignored(disks, monkeypatch):
    from emuwarez_uploadrr.services.runtime_diagnostics import check_uploads_dirs
    upload_folder.ensure_root()
    ok = check_uploads_dirs()
    assert ok["status"] == "ok" and ok["details"]["roots"] == [str(disks["uploads_a"]), str(disks["uploads_b"])]

    real_ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: str(p) == str(disks["uploads_b"]) or real_ismount(p))
    warning = check_uploads_dirs()
    assert warning["status"] == "warning" and str(disks["uploads_b"]) in warning["message"]
    assert warning["details"]["ignored"] == [str(disks["uploads_b"])]


def test_diagnostics_reports_every_problem_at_once(disks, monkeypatch):
    """A bad entry, a missing main folder and a missing extra one, all in the same row."""
    from emuwarez_uploadrr.services.runtime_diagnostics import check_uploads_dirs
    disks["uploads_b"].rmdir()
    monkeypatch.setattr(upload_folder, "INVALID_EXTRA_UPLOADS_ROOTS", ["~/up"])
    r = check_uploads_dirs()
    assert r["status"] == "warning"
    assert r["message"] == "; ".join([
        "«~/up» no es una ruta absoluta",
        f"No existe la carpeta de subidas: {disks['uploads_a']}",
        f"{disks['uploads_b']} no se usa como carpeta de subidas: no existe: créala en el disco que le toca"])
    assert r["details"]["invalid"] == ["~/up"] and r["details"]["ignored"] == [str(disks["uploads_b"])]


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    yield conn
    conn.close()


# --- editing the original in place ---------------------------------------------------------------------------------

def test_an_old_symlink_in_the_main_folder_still_stops_an_edit(disks, db_conn):
    """Before disk B had its own folder, its episode went out as a symlink in the main one. That upload's row may be
    gone, and now the episode gets a hard link in B's folder: the old symlink is still found."""
    disks["uploads_a"].mkdir()
    os.symlink(disks["episode"], disks["uploads_a"] / "Show.S01E01.mkv")

    assert "enlace simbólico" in upload_folder.reason_not_to_edit(str(disks["episode"]), db_conn)
    # Inside a pack folder too.
    os.unlink(disks["uploads_a"] / "Show.S01E01.mkv")
    (disks["uploads_a"] / "Show S01").mkdir()
    os.symlink(disks["episode"], disks["uploads_a"] / "Show S01" / "E01.mkv")
    assert "enlace simbólico" in upload_folder.reason_not_to_edit(str(disks["episode"]), db_conn)


def test_without_a_symlink_a_file_on_its_disk_can_be_edited(disks, db_conn):
    upload_folder.ensure_root()
    assert upload_folder.reason_not_to_edit(str(disks["episode"]), db_conn) is None


# --- forgetting seeded links ----------------------------------------------------------------------------------------

def test_a_seeded_link_in_a_folder_no_longer_configured_is_not_forgotten(disks, db_conn, monkeypatch):
    """A link in B's folder that another upload still pointed at is remembered after its row goes. With the variable
    gone (or the disk not mounted) nothing says the link is gone, so it stays remembered; with the folder back and the
    link gone, it is dropped."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    link = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")["ruta"]
    assert link.startswith(str(disks["uploads_b"]))

    def delete(status):
        _job(db_conn, "failed", link)
        job = _job(db_conn, status, link)
        db_conn.commit()
        assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=db_conn)["ok"]

    delete("completed")
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [link]

    os.unlink(link)
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [])
    delete("completed")
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [link]

    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(disks["uploads_b"])])
    delete("completed")
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == []


# --- second review round -------------------------------------------------------------------------------------------

def _library_item(path):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "path, updated_at) VALUES ('episode', 'E', 'Disponible', 'Sin petición', 'N/A', ?, CURRENT_TIMESTAMP)",
                 (path,))
    conn.commit()
    return conn


def test_a_library_item_synced_later_is_seen_at_once(disks, isolated_db):
    """No stale «no library here»: the next write to the database (a sync) makes it look again."""
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    conn.close()
    assert upload_folder.uploads_roots() == [str(disks["uploads_a"]), str(disks["uploads_b"])]

    _library_item(str(disks["uploads_b"] / "Show" / "E01.mkv")).close()

    assert upload_folder.uploads_roots() == [str(disks["uploads_a"])]


def test_a_mapping_that_lands_inside_the_extra_folder_counts(disks, isolated_db):
    """Extra folder /data/disk_b and Sonarr's /tv mapped to /data/disk_b/series: /tv/... is inside it."""
    from emuwarez_uploadrr.services.settings import set_setting
    (disks["uploads_b"] / "series").mkdir()
    conn = _library_item("/tv/Show/E01.mkv")
    set_setting(conn, "library.path_mappings", f'[{{"from": "/tv", "to": "{disks["uploads_b"] / "series"}"}}]')
    conn.commit()
    conn.close()

    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])) == (
        "contiene la biblioteca (/tv/Show/E01.mkv): usa una carpeta propia, fuera de las de Radarr y Sonarr")


def test_a_mapping_beside_the_extra_folder_does_not_count(disks, isolated_db):
    from emuwarez_uploadrr.services.settings import set_setting
    conn = _library_item("/tv/Show/E01.mkv")
    set_setting(conn, "library.path_mappings", f'[{{"from": "/tv", "to": "{disks["b"] / "series"}"}}]')
    conn.commit()
    conn.close()
    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])) is None


def test_an_alias_of_the_extra_folder_counts(disks, isolated_db):
    """A symlink to the extra folder is the same folder: library items reported through it are inside."""
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    _library_item(str(disks["uploads_b"] / "E01.mkv")).close()
    assert upload_folder.ignored_extra_root(str(alias)).startswith("contiene la biblioteca")


def test_diagnostics_names_the_library_path_for_the_shared_report(disks, isolated_db):
    from emuwarez_uploadrr.services.runtime_diagnostics import check_uploads_dirs
    disks["uploads_a"].mkdir()
    library = str(disks["uploads_b"] / "My Library" / "Movie (2024).mkv")
    _library_item(library).close()
    assert check_uploads_dirs()["details"]["library"] == [library]


def test_the_shared_report_hides_a_mapped_library_path_with_spaces(disks, isolated_db):
    """Sonarr reports /remote/My Private Library/..., mapped onto the extra folder: the warning names it, and the
    hidden report masks it whole (not just up to the first space)."""
    from emuwarez_uploadrr.services import failure_report
    from emuwarez_uploadrr.services.settings import set_setting
    disks["uploads_a"].mkdir()
    library = "/remote/My Private Library/Movie (2024).mkv"
    conn = _library_item(library)
    set_setting(conn, "library.path_mappings", f'[{{"from": "/remote", "to": "{disks["uploads_b"]}"}}]')
    conn.commit()

    shown = failure_report.diagnostics(conn, hide=False)
    hidden = failure_report.diagnostics(conn, hide=True)
    conn.close()

    assert library in shown
    assert "Private Library" not in hidden and "Movie (2024)" not in hidden


def _job(conn, status, prepared_path):
    return conn.execute(
        "INSERT INTO upload_jobs (title, path, status, stage, prepared_path, created_at, updated_at)"
        " VALUES ('X', '', ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (status, status, prepared_path)).lastrowid


def _remember_seeded(conn, link):
    """A completed upload of `link` deleted while a failed one still points at it: its link is remembered."""
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    _job(conn, "failed", link)
    job = _job(conn, "completed", link)
    conn.commit()
    assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]


def _delete_another(conn):
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    job = _job(conn, "completed", None)
    conn.commit()
    assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=conn)["ok"]


def test_a_nested_extra_folder_that_goes_away_keeps_its_seeded_links(disks, db_conn, monkeypatch):
    """Main /uploads and extra /uploads/disk_c: unmounting disk_c leaves /uploads there, but the link was disk_c's."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    nested = disks["uploads_a"] / "disk_c"
    nested.mkdir(parents=True)
    monkeypatch.setattr(upload_folder, "EXTRA_UPLOADS_ROOTS", [str(nested)])
    link = nested / "Movie.mkv"
    link.write_bytes(b"x")
    _remember_seeded(db_conn, str(link))
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [str(link)]

    hidden = disks["a"] / "disk_c-unmounted"
    nested.rename(hidden)
    _delete_another(db_conn)
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [str(link)]

    hidden.rename(nested)
    link.unlink()
    (nested / upload_folder.DISK_MARKER).write_text("")   # mounted again (its disk's marker): really gone
    _delete_another(db_conn)
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == []


def test_a_folder_without_its_disk_marker_proves_nothing_even_with_files(disks, db_conn):
    """Unmounted, the path may show a directory of the disk underneath that has files of its own: without the marker
    the first upload left on the real disk, a seeded link missing there is not taken as deleted."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    link = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")["ruta"]
    assert (disks["uploads_b"] / upload_folder.DISK_MARKER).is_file()
    _remember_seeded(db_conn, link)

    real = disks["b"] / "real-disk"
    disks["uploads_b"].rename(real)              # the disk goes; underneath, a stub directory with something in it
    disks["uploads_b"].mkdir()
    (disks["uploads_b"] / "leftover.txt").write_text("x")
    _delete_another(db_conn)
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [link]

    shutil.rmtree(disks["uploads_b"])
    real.rename(disks["uploads_b"])               # back, and the link really deleted: now it is forgotten
    os.unlink(link)
    _delete_another(db_conn)
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == []


def test_an_empty_extra_folder_proves_nothing(disks, db_conn):
    """The bare directory of an unmounted disk is empty: a seeded link missing there is not taken as deleted, and
    an edit it might protect is refused."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    link = disks["uploads_b"] / "Show.S01E01.mkv"
    os.symlink(disks["episode"], link)
    _remember_seeded(db_conn, str(link))
    link.unlink()                               # the disk goes; its mount point stays, empty

    _delete_another(db_conn)
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [str(link)]
    # Refused either way: nothing new goes to that folder now, so the episode would only get a symlink.
    assert upload_folder.reason_not_to_edit(str(disks["episode"]), db_conn)
    assert upload_folder._seeded_through_symlink(str(disks["episode"]), db_conn) == (
        f"no se puede mirar {link}: su carpeta de subidas no está disponible ahora")


# --- third review round --------------------------------------------------------------------------------------------

def test_a_mapping_from_the_filesystem_root_counts(disks, isolated_db):
    """Radarr's "/" mapped to the extra folder: every reported path lands inside it. A sibling folder stays usable."""
    from emuwarez_uploadrr.services.settings import set_setting
    conn = _library_item("/Show/E01.mkv")
    set_setting(conn, "library.path_mappings", f'[{{"from": "/", "to": "{disks["uploads_b"]}"}}]')
    conn.commit()
    conn.close()
    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])).startswith("contiene la biblioteca (/Show/E01.mkv)")
    sibling = disks["b"] / "uploads_sibling"
    sibling.mkdir()
    assert upload_folder.ignored_extra_root(str(sibling)) is None


def test_a_used_folder_without_its_marker_is_not_marked_again(disks, db_conn):
    """A folder an earlier upload used, now without the marker (maybe the directory under an unmounted disk), is not
    marked by the next upload: its remembered links stay remembered, and Diagnóstico asks for the marker by hand."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.runtime_diagnostics import check_uploads_dirs
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    disks["uploads_a"].mkdir()
    first = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")["ruta"]
    _remember_seeded(db_conn, first)
    marker = disks["uploads_b"] / upload_folder.DISK_MARKER
    assert marker.is_file() and check_uploads_dirs()["status"] == "ok"

    os.unlink(first)
    marker.unlink()
    upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E02.mkv")
    assert not marker.exists()
    _delete_another(db_conn)
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [first]
    check = check_uploads_dirs()
    assert check["status"] == "warning" and f"Falta {upload_folder.DISK_MARKER} en {disks['uploads_b']}" in check["message"]


def test_a_seeded_pack_on_an_extra_disk_is_remembered_when_its_only_job_goes(disks, db_conn):
    """Its only upload deleted, a pack on disk B that links an episode of the main disk is still remembered: with
    disk B gone, that episode is not edited, since nothing else would say qBittorrent seeds it."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    pack = disks["uploads_b"] / "Show S01"
    pack.mkdir()
    (disks["uploads_b"] / upload_folder.DISK_MARKER).write_text("")
    main_episode = disks["a"] / "E02.mkv"
    main_episode.write_bytes(b"x")
    os.symlink(main_episode, pack / "E02.mkv")
    job = _job(db_conn, "completed", str(pack))
    db_conn.commit()
    assert delete_upload_job(job, confirmation=DELETE_CONFIRMATION_TOKEN, conn=db_conn)["ok"]
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [str(pack)]

    shutil.rmtree(disks["uploads_b"])               # disk B unmounted: its bare directory stays
    disks["uploads_b"].mkdir()
    assert upload_folder.reason_not_to_edit(str(main_episode), db_conn)


def test_a_new_upload_under_a_remembered_name_does_not_mark_the_folder(disks, db_conn):
    """The same release name as a remembered seeded link: still an earlier use, so no marker is left."""
    from emuwarez_uploadrr.database import get_json_state
    from emuwarez_uploadrr.services.upload_execution.ciclo_de_vida import ENLACES_SEMBRADOS_SIN_FILA
    disks["uploads_a"].mkdir()
    first = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")["ruta"]
    _remember_seeded(db_conn, first)
    db_conn.execute("DELETE FROM upload_jobs")      # only the remembered link is left
    db_conn.commit()
    marker = disks["uploads_b"] / upload_folder.DISK_MARKER
    os.unlink(first)
    marker.unlink()

    # Forced into that folder (the queue reuses an existing name's folder, here as if the old one were still visible).
    upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv", root=str(disks["uploads_b"]))
    assert not marker.exists()
    assert get_json_state(db_conn, ENLACES_SEMBRADOS_SIN_FILA) == [first]


def test_a_retry_in_a_new_folder_still_marks_it(disks, db_conn):
    """A failed first try at the same name is the same upload: the new folder gets its marker."""
    disks["uploads_a"].mkdir()
    target = str(disks["uploads_b"] / "Show.S01E01.mkv")
    _job(db_conn, "failed", target)
    db_conn.commit()
    upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")
    assert (disks["uploads_b"] / upload_folder.DISK_MARKER).is_file()


def test_a_used_folder_without_its_marker_gets_nothing_new(disks, db_conn):
    """Used before and now without the marker (maybe the bare directory under its unmounted disk): a new upload that
    could hard-link there goes to the main folder instead, where remounting can't hide it."""
    disks["uploads_a"].mkdir()
    first = upload_folder.prepare_single_file(str(disks["episode"]), "Show.S01E01.mkv")["ruta"]
    _remember_seeded(db_conn, first)
    (disks["uploads_b"] / upload_folder.DISK_MARKER).unlink()
    assert upload_folder.root_for(str(disks["episode"])) == upload_folder.UPLOADS_ROOT


def test_earlier_use_is_seen_through_another_spelling_of_the_folder(disks, db_conn):
    """A record written through a symlinked alias of the extra folder still counts as an earlier use."""
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    _job(db_conn, "completed", str(disks["uploads_b"] / "Old.mkv"))
    db_conn.commit()
    assert upload_folder._used_before(str(alias))


def test_earlier_use_through_an_alias_counts_for_the_real_folder(disks, db_conn):
    """The other way round: the record went through an alias and the setting names the real folder."""
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    _job(db_conn, "completed", str(alias / "Old.mkv"))
    db_conn.commit()
    assert upload_folder._used_before(str(disks["uploads_b"]))


def test_a_recorded_symlink_through_an_alias_counts_for_the_real_folder(disks, db_conn, tmp_path):
    """A loose file that is itself a symlink to media elsewhere: only its folder is resolved, not the link."""
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    media = tmp_path / "elsewhere.mkv"
    media.write_bytes(b"x")
    os.symlink(media, disks["uploads_b"] / "Old.mkv")
    _job(db_conn, "completed", str(alias / "Old.mkv"))
    db_conn.commit()
    assert upload_folder._used_before(str(disks["uploads_b"]))


def test_the_edit_check_probes_the_folder_the_file_is_staged_in(disks, db_conn):
    """A retry may reuse the main folder, where the episode of disk B only gets a symlink: then it is not edited,
    even if a fresh probe would give it a hard link in B's folder."""
    upload_folder.ensure_root()
    assert upload_folder.reason_not_to_edit(str(disks["episode"]), db_conn) is None
    assert "enlace simbólico" in upload_folder.reason_not_to_edit(
        str(disks["episode"]), db_conn, root=str(disks["uploads_a"]))


def test_deleting_a_failed_try_spares_the_link_a_completed_upload_recorded_through_an_alias(disks, db_conn):
    from emuwarez_uploadrr.services.upload_execution import DELETE_CONFIRMATION_TOKEN, delete_upload_job
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    (disks["uploads_b"] / upload_folder.DISK_MARKER).write_text("")
    link = disks["uploads_b"] / "Show.S01E01.mkv"
    os.link(disks["episode"], link)
    failed = _job(db_conn, "failed", str(link))
    _job(db_conn, "completed", str(alias / "Show.S01E01.mkv"))
    db_conn.commit()
    assert upload_folder.same_place(str(alias / "Show.S01E01.mkv")) == upload_folder.same_place(str(link))

    assert delete_upload_job(failed, confirmation=DELETE_CONFIRMATION_TOKEN, conn=db_conn)["ok"]
    assert link.exists()


def test_a_pack_seeded_through_an_alias_is_not_rebuilt_through_the_real_folder(disks, db_conn):
    from emuwarez_uploadrr.services.upload_queue import _subida_que_lo_usa
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    (disks["uploads_b"] / "Show S01").mkdir()
    owner = _job(db_conn, "completed", str(alias / "Show S01"))
    retry = _job(db_conn, "failed", str(disks["uploads_b"] / "Show S01"))
    db_conn.commit()
    assert _subida_que_lo_usa(db_conn, str(disks["uploads_b"] / "Show S01"), retry) == owner
    assert _subida_que_lo_usa(db_conn, str(disks["uploads_b"] / "Show S01" / "E01.mkv"), retry) == owner


def test_a_preparation_recorded_through_an_alias_is_the_same_place(disks):
    from emuwarez_uploadrr.services.upload_queue import _motivo_preparacion_cambiada
    alias = disks["b"] / "alias"
    os.symlink(disks["uploads_b"], alias)
    reason = _motivo_preparacion_cambiada({"prepared_path": str(alias / "Show.mkv")},
                                          str(disks["uploads_b"] / "Show.mkv"), [], False)
    assert reason != "el nombre o el sitio en la carpeta de subidas ha cambiado"


def test_the_place_fallback_only_resolves_rows_named_like_the_entry(disks, db_conn, monkeypatch):
    from emuwarez_uploadrr.services import upload_queue
    for n in range(50):
        _job(db_conn, "completed", str(disks["uploads_a"] / f"Other {n}.mkv"))
    db_conn.commit()
    resolved = []
    real = upload_folder.same_place
    monkeypatch.setattr(upload_folder, "same_place", lambda p: resolved.append(p) or real(p))
    assert upload_queue._subida_que_lo_usa(db_conn, str(disks["uploads_b"] / "Show S01" / "E01.mkv"), 0) is None
    assert resolved == []


# --- a Windows Radarr/Sonarr -------------------------------------------------------------------------------------

@pytest.mark.parametrize("stored", ["D:\\Media\\Show\\E01.mkv", "d:\\Media\\Show\\E01.mkv", "D:/Media/Show/E01.mkv"])
def test_a_windows_mapping_that_lands_inside_the_extra_folder_counts(disks, isolated_db, stored):
    """Sonarr on Windows reports D:\\Media\\…, mapped onto the extra folder: as resolve_local_path reads it."""
    import json
    from emuwarez_uploadrr.services.settings import set_setting
    conn = _library_item(stored)
    set_setting(conn, "library.path_mappings", json.dumps([{"from": "D:\\Media", "to": str(disks["uploads_b"])}]))
    conn.commit()
    conn.close()
    assert upload_folder.why_extra_root_is_ignored(str(disks["uploads_b"])) == (
        f"contiene la biblioteca ({stored}): usa una carpeta propia, fuera de las de Radarr y Sonarr", stored)


def test_a_windows_mapping_the_extra_folder_sits_inside_counts_only_its_part(disks, isolated_db):
    import json
    from emuwarez_uploadrr.services.settings import set_setting
    conn = _library_item("D:\\Media\\uploads\\E01.mkv")
    conn.execute("INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, "
                 "path) VALUES ('episode', 'E', 'Disponible', 'Sin petición', 'N/A', 'D:\\Media\\uploadsX\\E.mkv')")
    set_setting(conn, "library.path_mappings", json.dumps([{"from": "D:\\Media\\", "to": str(disks["b"])}]))
    conn.commit()
    conn.close()
    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])).startswith(
        "contiene la biblioteca (D:\\Media\\uploads\\E01.mkv)")
    sibling = disks["b"] / "uploadsX"
    sibling.mkdir()
    assert upload_folder.ignored_extra_root(str(sibling)).startswith("contiene la biblioteca (D:\\Media\\uploadsX\\")
    other = disks["b"] / "other"
    other.mkdir()
    assert upload_folder.ignored_extra_root(str(other)) is None


def test_a_windows_mapping_elsewhere_does_not_count(disks, isolated_db):
    import json
    from emuwarez_uploadrr.services.settings import set_setting
    conn = _library_item("D:\\Media\\Show\\E01.mkv")
    set_setting(conn, "library.path_mappings", json.dumps([{"from": "D:\\Media", "to": str(disks["b"] / "series")}]))
    conn.commit()
    conn.close()
    assert upload_folder.ignored_extra_root(str(disks["uploads_b"])) is None


def test_the_shared_report_hides_a_windows_library_path_with_spaces(disks, isolated_db):
    import json
    from emuwarez_uploadrr.services import failure_report
    from emuwarez_uploadrr.services.settings import set_setting
    disks["uploads_a"].mkdir()
    library = "D:\\My Private Library\\Movie (2024).mkv"
    conn = _library_item(library)
    set_setting(conn, "library.path_mappings", json.dumps([{"from": "D:\\", "to": str(disks["uploads_b"])}]))
    conn.commit()
    shown = failure_report.diagnostics(conn, hide=False)
    hidden = failure_report.diagnostics(conn, hide=True)
    conn.close()
    assert library in shown
    assert "Private Library" not in hidden and "Movie (2024)" not in hidden
