"""Tests for upload Phase 6D API endpoints: filters, dashboard counts."""
from __future__ import annotations

from emuwarez_uploadrr.database import connect, init_db


def _insert_job_db(conn, *, status="ready", source_path="/fake/movie.mkv"):
    cursor = conn.execute(
        """INSERT INTO upload_jobs
           (library_item_id, title, path, status, stage, source_path, created_at, updated_at)
           VALUES (NULL, 'API Test Movie', ?, ?, 'preflight', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
        (source_path, status, source_path),
    )
    conn.commit()
    return cursor.lastrowid


# ---------------------------------------------------------------------------
# Upload list with filters
# ---------------------------------------------------------------------------

def test_upload_list_requires_auth(client):
    resp = client.get("/api/uploads")
    assert resp.status_code == 401


def test_upload_list_filter_by_status(client, auth_headers, isolated_db):
    from emuwarez_uploadrr.database import db_path
    conn = connect(db_path())
    init_db(conn)
    _insert_job_db(conn, status="ready")
    _insert_job_db(conn, status="failed")
    _insert_job_db(conn, status="failed")
    conn.close()

    resp = client.get("/api/uploads?status=failed", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert all(j["status"] == "failed" for j in data)


def test_upload_list_filter_by_limit(client, auth_headers, isolated_db):
    from emuwarez_uploadrr.database import db_path
    conn = connect(db_path())
    init_db(conn)
    for _ in range(5):
        _insert_job_db(conn)
    conn.close()

    resp = client.get("/api/uploads?limit=2", headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()) <= 2


def test_upload_list_all_statuses(client, auth_headers, isolated_db):
    from emuwarez_uploadrr.database import db_path
    conn = connect(db_path())
    init_db(conn)
    _insert_job_db(conn, status="ready")
    _insert_job_db(conn, status="completed")
    conn.close()

    resp = client.get("/api/uploads", headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 2


# ---------------------------------------------------------------------------
# Dashboard upload counts
# ---------------------------------------------------------------------------

def test_dashboard_summary_has_upload_counts(client, auth_headers, isolated_db):
    from emuwarez_uploadrr.database import db_path
    conn = connect(db_path())
    init_db(conn)
    _insert_job_db(conn, status="ready")
    _insert_job_db(conn, status="running")
    _insert_job_db(conn, status="completed")
    _insert_job_db(conn, status="failed")
    conn.close()

    resp = client.get("/api/dashboard/summary", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["uploads_ready"] == 1
    assert data["uploads_running"] == 1
    assert data["uploads_completed"] == 1
    assert data["uploads_failed"] == 1


def test_dashboard_summary_zero_when_no_jobs(client, auth_headers):
    resp = client.get("/api/dashboard/summary", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["uploads_ready"] == 0
    assert data["uploads_completed"] == 0
