"""Starts work through the API and waits for its run (services/background_runs.py) to finish, as the interface does."""
from __future__ import annotations

import time


def _run_actual(client, headers, url: str) -> dict | None:
    if url.startswith("/api/tasks/scheduled/"):
        clave = url.split("/")[4]
        lista = client.get("/api/tasks/scheduled", headers=headers).json()
        return next(x for x in lista if x["task_key"] == clave)["manual_run"]
    if url.startswith("/api/instances/"):
        lista = client.get("/api/instances", headers=headers).json()
        return next(x for x in lista if x["id"] == int(url.split("/")[3]))["sync_run"]
    operacion = {"backup": "backup", "integrity-check": "integrity_check", "vacuum": "vacuum"}[url.rsplit("/", 1)[1]]
    return client.get("/api/maintenance/operations", headers=headers).json()[operacion]


def esperar_run(client, headers, url: str, run_id: str, limite: float = 20) -> dict:
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        run = _run_actual(client, headers, url)
        assert run and run["id"] == run_id, run
        if not run["running"]:
            return run
        time.sleep(0.01)
    raise AssertionError(f"{url} no terminó")


def lanzar(client, headers, url: str, **peticion) -> dict:
    """The finished run of a POST to `url`: {id, running, result, error}."""
    resp = client.post(url, headers=headers, **peticion)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "started", resp.text
    return esperar_run(client, headers, url.split("?")[0], resp.json()["run"]["id"])
