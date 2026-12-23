"""Every endpoint opens the database through get_db or open_db: a database that can't be opened is a 503 (not a bare
500), the connection is always closed, and a writer commits before its response goes out."""
from __future__ import annotations

import ast
import pathlib
import sqlite3

import pytest
from fastapi.testclient import TestClient

API = pathlib.Path(__file__).resolve().parents[1] / "emuwarez_uploadrr" / "web" / "api"
# auth.py wraps db() itself to answer 503; health.py reports a database that doesn't answer in its body.
OWN_CONNECTION = {"auth.py", "health.py"}


def _opens_its_own(src: str) -> list[int]:
    lines = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == "_get_conn":
            lines.append(node.lineno)
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if name in ("connect", "db"):
                lines.append(node.lineno)
    return lines


def test_the_guard_sees_every_form():
    for src in ("def _get_conn():\n    pass\n", "conn = connect(_db_path())\n", "with db(_db_path()) as c:\n    pass\n",
                "c = sqlite3.connect('x')\n", "from x import database\ndatabase.db()\n"):
        assert _opens_its_own(src), src
    for src in ("with open_db() as conn:\n    pass\n", "def f(conn=Depends(get_db)):\n    pass\n"):
        assert not _opens_its_own(src), src


def test_no_endpoint_opens_its_own_connection():
    culprits = [f"{f.name}:{line}" for f in sorted(API.glob("*.py")) if f.name not in OWN_CONNECTION
                for line in _opens_its_own(f.read_text())]
    assert not culprits, (
        "\nweb/api opening the database by hand (no 503, the connection may stay open):\n  " + "\n  ".join(culprits)
        + "\n\nUse Depends(get_db) or `with open_db() as conn:` (web/dependencies.py).")


@pytest.mark.parametrize("method, path, body", [
    ("GET", "/api/dashboard/summary", None),
    ("GET", "/api/arr/health", None),
    ("GET", "/api/instances", None),
    ("POST", "/api/integrations/test/tmdb", {}),
    ("GET", "/api/library/filter-options", None),
    ("GET", "/api/library/1/nomenclature/fields", None),
    ("GET", "/api/notifications", None),
    ("GET", "/api/requests/readiness", None),
    ("GET", "/api/requests", None),
    ("GET", "/api/tasks/scheduled", None),
    ("GET", "/api/library/season/1/pack-audio", None),
    ("GET", "/api/settings", None),
    ("POST", "/api/setup/providers", None),
    ("GET", "/api/upload/trackers", None),
    ("GET", "/api/system/stats", None),
    ("GET", "/api/runtime/diagnostics/informe", None),
    ("GET", "/api/uploads/seeding", None),
    ("GET", "/api/uploads/1/tracker-stats", None),
])
def test_a_database_that_cannot_be_opened_is_503(isolated_db, monkeypatch, method, path, body):
    """Only «database is locked» was a 503: any other failure to open the database (a full disk, a file that isn't
    there) was the generic 500, which the client does not retry."""
    from emuwarez_uploadrr.web.app import create_app
    from emuwarez_uploadrr.web.dependencies import require_auth

    app = create_app()
    app.dependency_overrides[require_auth] = lambda: {"id": 1, "username": "admin"}
    client = TestClient(app, raise_server_exceptions=False)

    def _cannot_open(*_a, **_k):
        raise sqlite3.OperationalError("unable to open database file")

    monkeypatch.setattr(sqlite3, "connect", _cannot_open)
    resp = client.request(method, path, json=body)

    assert resp.status_code == 503, resp.text
    assert resp.headers["retry-after"]


def test_open_db_closes_the_connection(isolated_db):
    from emuwarez_uploadrr.web.dependencies import open_db

    with open_db() as conn:
        conn.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


# ---------------------------------------------------------------------------
# A writer commits before its response
# ---------------------------------------------------------------------------

_WRITERS = ("post", "put", "patch", "delete")


def _late_commits(src: str) -> list[str]:
    """Writer endpoints whose get_db commits after the response (FastAPI's default `scope="request"`)."""
    culprits = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        writer = any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in _WRITERS
                     for d in node.decorator_list)
        if not writer:
            continue
        for default in [*node.args.defaults, *node.args.kw_defaults]:
            if (isinstance(default, ast.Call) and getattr(default.func, "id", None) == "Depends"
                    and default.args and getattr(default.args[0], "id", None) == "get_db"
                    and not any(k.arg == "scope" and getattr(k.value, "value", None) == "function"
                                for k in default.keywords)):
                culprits.append(f"{node.name}:{node.lineno}")
    return culprits


def test_the_writer_guard_sees_a_late_commit():
    late = '@router.post("/x")\ndef f(conn=Depends(get_db)):\n    pass\n'
    on_time = '@router.post("/x")\ndef f(conn=Depends(get_db, scope="function")):\n    pass\n'
    reader = '@router.get("/x")\ndef f(conn=Depends(get_db)):\n    pass\n'
    assert _late_commits(late) and not _late_commits(on_time) and not _late_commits(reader)


def test_every_writer_commits_before_its_response():
    culprits = [f"{f.name}:{c}" for f in sorted(API.glob("*.py")) for c in _late_commits(f.read_text())]
    assert not culprits, (
        "\nWriter endpoints that commit after the response was sent (a failed commit is lost):\n  "
        + "\n  ".join(culprits) + '\n\nUse Depends(get_db, scope="function").')


def test_a_commit_that_fails_is_not_answered_with_success(isolated_db, monkeypatch):
    """With the default scope the commit ran after the 200 had gone out: the pop-up was marked as seen, the write was
    lost and it came back on the next load."""
    from emuwarez_uploadrr import database
    from emuwarez_uploadrr.web.app import create_app
    from emuwarez_uploadrr.web.dependencies import require_auth

    with database.db():
        pass  # the schema is checked once per process: no commit of init_db inside the request
    app = create_app()
    app.dependency_overrides[require_auth] = lambda: {"id": 1, "username": "admin"}
    client = TestClient(app, raise_server_exceptions=False)

    def _locked(self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(database._Conexion, "commit", _locked)
    resp = client.post("/api/runtime/novedades/vistas")

    assert resp.status_code == 503, resp.text
