"""Anónimo y Personal release (services/tracker_options.py): por grupo en Configuración, cambiables por subida en el
Resumen, y hasta Uploadrr como -a / -pr."""
from __future__ import annotations

import json

import pytest

from emuwarez_uploadrr.services import tracker_options as ot
from emuwarez_uploadrr.services import upload_queue as uq
from emuwarez_uploadrr.services.uploadrr_contract import build_uploadrr_emu_command

pytestmark = pytest.mark.usefixtures("emu_key")


@pytest.fixture
def db_conn(isolated_db):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    return conn


def _movie(conn, path: str) -> int:
    conn.execute(
        """INSERT INTO library_items (item_type, title, local_status, request_status, nomenclature_status, path,
                                      size_bytes, audio_languages, updated_at)
           VALUES ('movie', 'X', 'Disponible', 'Sin petición', 'N/A', ?, 100, 'spa', CURRENT_TIMESTAMP)""",
        (path,),
    )
    conn.commit()
    return conn.execute("SELECT id FROM library_items ORDER BY id DESC LIMIT 1").fetchone()["id"]


def _cmd(**kw):
    return build_uploadrr_emu_command(
        python_path="/usr/bin/python3", uploadrr_script_path="/opt/Uploadrr/upload.py",
        prepared_path="/data/x.mkv", torrent_name="X", category="movie", **kw,
    )


# --- La regla por grupo -------------------------------------------------------------------------------------------

def test_without_flagged_groups_nothing_is_ticked(db_conn):
    assert ot.upload_options(db_conn, "EMUWAREZ") == {"anon": False, "personal_release": False}


def test_flagged_group_decides_case_insensitively(db_conn):
    ot.save_groups(db_conn, personal_release=["MiGrupo"], anon_groups=["Oculto"])
    assert ot.upload_options(db_conn, "migrupo") == {"anon": False, "personal_release": True}
    assert ot.upload_options(db_conn, "OCULTO") == {"anon": True, "personal_release": False}
    assert ot.upload_options(db_conn, None) == {"anon": False, "personal_release": False}


def test_manual_choice_wins_over_group(db_conn):
    ot.save_groups(db_conn, personal_release=["MiGrupo"], anon_groups=["MiGrupo"])
    assert ot.upload_options(db_conn, "MiGrupo", anonimo=False, personal_release=False) == {
        "anon": False, "personal_release": False}
    assert ot.upload_options(db_conn, "Otro", anonimo=True) == {"anon": True, "personal_release": False}


def test_saving_cleans_blanks_and_duplicates(db_conn):
    ot.save_groups(db_conn, personal_release=[" A ", "", "a", "B"])
    assert ot.personal_release_groups(db_conn) == ["A", "B"]
    ot.save_groups(db_conn, anon_groups=["C"])          # the other list is left alone
    assert ot.personal_release_groups(db_conn) == ["A", "B"]
    assert ot.anonymous_groups(db_conn) == ["C"]


def test_other_tracker_follows_emuwarez_tags_until_it_has_its_own(db_conn):
    ot.save_groups(db_conn, personal_release=["MiGrupo"], anon_groups=["MiGrupo"])
    assert ot.own_tags(db_conn, "nobs") is None
    assert ot.upload_options(db_conn, "MiGrupo", tracker="nobs") == {"anon": True, "personal_release": True}

    ot.save_own_tags(db_conn, "nobs", {"personal_release": ["MiGrupo"], "anonimos": []})
    assert ot.own_tags(db_conn, "nobs") == {"personal_release": ["MiGrupo"], "anonimos": []}
    assert ot.upload_options(db_conn, "MiGrupo", tracker="nobs") == {"anon": False, "personal_release": True}
    assert ot.upload_options(db_conn, "MiGrupo") == {"anon": True, "personal_release": True}  # eMuwarez, unchanged
    assert ot.upload_options(db_conn, "MiGrupo", tracker="mnv")["anon"] is True  # Milnueve follows eMuwarez

    ot.save_own_tags(db_conn, "nobs", None)
    assert ot.own_tags(db_conn, "nobs") is None
    assert ot.upload_options(db_conn, "MiGrupo", tracker="nobs")["anon"] is True


# --- El comando de Uploadrr -----------------------------------------------------------------------------------

def test_command_has_a_and_pr_only_when_applicable():
    assert "-a" not in _cmd() and "-pr" not in _cmd()
    assert "-a" in _cmd(anonimo=True) and "-pr" not in _cmd(anonimo=True)
    assert "-pr" in _cmd(personal_release=True) and "-a" not in _cmd(personal_release=True)


def test_execution_reads_the_jobs_tags(db_conn, tmp_path):
    from emuwarez_uploadrr.services.upload_execution.consultas import build_uploadrr_execution_command
    job = {"prepared_path": str(tmp_path / "x.mkv"),
           "uploadrr_command_json": json.dumps({"category": "movie", "anon": True, "personal_release": True})}
    args = build_uploadrr_execution_command(job, conn=db_conn)["args"]
    assert "-a" in args and "-pr" in args


# --- La cola: lo elegido se guarda en el trabajo y _marcar_lista lo resuelve ------------------------------------

def test_enqueue_stores_choice_and_none_stays_null(db_conn, tmp_path):
    f = tmp_path / "m.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie(db_conn, str(f))
    job_id = uq.queue_upload_for_item(iid, anonimo=True, conn=db_conn)["job"]["id"]
    fila = db_conn.execute("SELECT anonimo, personal_release FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()
    assert fila["anonimo"] == 1 and fila["personal_release"] is None


def test_tagging_list_applies_the_rule_and_the_choice(db_conn, tmp_path):
    ot.save_groups(db_conn, personal_release=["MiGrupo"])
    iid = _movie(db_conn, str(tmp_path / "m.mkv"))
    cur = db_conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, anonimo, created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', '', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""", (iid,))
    db_conn.commit()
    job_id = cur.lastrowid
    preview = {"runtime_type": "uploadrr_emu", "command_args": ["python", "upload.py", "/data/x.mkv"]}
    assert uq._marcar_lista(job_id, preview, db_conn, grupo="MiGrupo")
    guardado = json.loads(db_conn.execute(
        "SELECT uploadrr_command_json FROM upload_jobs WHERE id = ?", (job_id,)).fetchone()[0])
    assert guardado["anon"] is True and guardado["personal_release"] is True
    assert guardado["command_args"][-2:] == ["-a", "-pr"]


def test_tagging_list_uses_the_job_trackers_tags(db_conn, tmp_path):
    ot.save_groups(db_conn, anon_groups=["MiGrupo"])
    ot.save_own_tags(db_conn, "nobs", {"personal_release": [], "anonimos": []})
    iid = _movie(db_conn, str(tmp_path / "m.mkv"))
    cur = db_conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, tracker, created_at, updated_at)
           VALUES (?, 'queued', 'queued', 'X', '', 'nobs', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""", (iid,))
    db_conn.commit()
    preview = {"runtime_type": "uploadrr_emu", "command_args": ["python", "upload.py", "/data/x.mkv"]}
    assert uq._marcar_lista(cur.lastrowid, preview, db_conn, grupo="MiGrupo", tracker="nobs")
    guardado = json.loads(db_conn.execute(
        "SELECT uploadrr_command_json FROM upload_jobs WHERE id = ?", (cur.lastrowid,)).fetchone()[0])
    assert guardado["anon"] is False and "-a" not in guardado["command_args"]


def test_retry_keeps_the_choice(db_conn, tmp_path):
    f = tmp_path / "m.mkv"
    f.write_bytes(b"x" * 100)
    iid = _movie(db_conn, str(f))
    cur = db_conn.execute(
        """INSERT INTO upload_jobs (library_item_id, status, stage, title, path, source_path, personal_release,
                                    created_at, updated_at)
           VALUES (?, 'failed', 'failed', 'X', '', '', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""", (iid,))
    db_conn.commit()
    nuevo = uq.queue_retry_for_job(cur.lastrowid, conn=db_conn)["job"]
    assert nuevo["personal_release"] == 0 and nuevo["anonimo"] is None


# --- Configuración ------------------------------------------------------------------------------------------------

def test_settings_round_trip(client, auth_headers):
    r = client.put("/api/settings", json={
        "upload_tags": ["EMUWAREZ", "MiGrupo"],
        "upload_tags_personal_release": ["MiGrupo"],
        "upload_tags_anonimos": ["EMUWAREZ", "MiGrupo"],
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    s = client.get("/api/settings", headers=auth_headers).json()
    assert s["upload_tags_personal_release"] == ["MiGrupo"]
    assert s["upload_tags_anonimos"] == ["EMUWAREZ", "MiGrupo"]


def test_other_trackers_settings(client, auth_headers):
    from emuwarez_uploadrr.services.trackers import EMU, TRACKERS
    otros = {t: None for t in TRACKERS if t != EMU.id}
    s = client.get("/api/settings", headers=auth_headers).json()
    assert s["marcas_por_tracker"] == otros

    r = client.put("/api/settings", json={
        "marcas_por_tracker": {"nobs": {"personal_release": [], "anonimos": ["A"]}},
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["marcas_por_tracker"] == {**otros, "nobs": {"personal_release": [], "anonimos": ["A"]}}

    r = client.put("/api/settings", json={"marcas_por_tracker": {"nobs": None}}, headers=auth_headers)
    assert r.json()["marcas_por_tracker"]["nobs"] is None


@pytest.mark.parametrize("cuerpo", [
    {"marcas_por_tracker": {"emu": None}}, {"marcas_por_tracker": {"otro": None}},
    {"marcas_por_tracker": {"nobs": {"anonimos": ["A"]}}},
])
def test_other_trackers_invalid_settings(client, auth_headers, cuerpo):
    assert client.put("/api/settings", json=cuerpo, headers=auth_headers).status_code == 422


def test_queue_accepts_the_checkboxes(client, auth_headers, isolated_db, tmp_path):
    from emuwarez_uploadrr.database import connect, init_db
    f = tmp_path / "m.mkv"
    f.write_bytes(b"x" * 100)
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    iid = _movie(conn, str(f))
    conn.close()
    r = client.post(f"/api/library/{iid}/upload/queue", json={"personal_release": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    fila = conn.execute("SELECT anonimo, personal_release FROM upload_jobs").fetchone()
    conn.close()
    assert fila["anonimo"] is None and fila["personal_release"] == 1
