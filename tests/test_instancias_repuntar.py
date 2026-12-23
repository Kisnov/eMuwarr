"""Renombrar y repuntar una instancia de Radarr/Sonarr."""
from __future__ import annotations

import pytest

from emuwarez_uploadrr.services.instances import (
    AVISO_SIN_RESPUESTA, aviso_si_cambia_el_destino, get_instance, update_instance,
)

from tests import arr_falso
from tests.arr_falso import RADARR, _peli, _sincroniza

# Las fixtures de arr_falso (la autouse, solo para que actúe) se ven desde este módulo.
arr, conn, _progreso_aparte = arr_falso.arr, arr_falso.conn, arr_falso._progreso_aparte


# --- BIB-12: renombrar y repuntar una instancia -----------------------------------------------------------------

def test_renombrar_una_instancia_renombra_sus_fichas(conn, arr):
    arr["peliculas"] = [_peli(1, "Matrix")]
    _sincroniza(conn, RADARR)

    update_instance(conn, RADARR, name="Radarr 4K")

    assert conn.execute("SELECT DISTINCT instance_name FROM library_items").fetchall()[0][0] == "Radarr 4K"


def _prueba_de_conexion(monkeypatch, resultado):
    """Sustituye la prueba de conexión; devuelve las veces que se llamó."""
    from emuwarez_uploadrr.services import instances
    llamadas = []
    monkeypatch.setattr(instances, "test_connection_params", lambda *a, **kw: llamadas.append(a) or resultado)
    return llamadas


def test_cambiar_la_url_de_una_instancia_que_no_responde_se_guarda_con_aviso(conn, client, auth_headers, monkeypatch):
    """Hay instancias apagadas días: no se puede comprobar, así que se guarda y se avisa."""
    _prueba_de_conexion(monkeypatch, {"ok": False, "error": "timeout"})

    resp = client.put(f"/api/instances/{RADARR}", json={"url": "http://otra:7878", "api_key": "otra"},
                      headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json()["warning"] == AVISO_SIN_RESPUESTA and "no responde" in resp.json()["warning"]
    assert get_instance(conn, RADARR).url == "http://otra:7878"


def test_cambiar_la_clave_de_una_instancia_que_responde_se_guarda_sin_aviso(conn, client, auth_headers, monkeypatch):
    llamadas = _prueba_de_conexion(monkeypatch, {"ok": True})

    resp = client.put(f"/api/instances/{RADARR}", json={"api_key": "nueva"}, headers=auth_headers)

    assert resp.status_code == 200 and resp.json()["warning"] is None
    assert len(llamadas) == 1 and get_instance(conn, RADARR).api_key == "nueva"


def test_lo_que_no_cambia_el_destino_no_se_prueba_ni_avisa(conn, client, auth_headers, monkeypatch):
    llamadas = _prueba_de_conexion(monkeypatch, {"ok": False, "error": "timeout"})

    resp = client.put(f"/api/instances/{RADARR}", json={"url": "http://radarr", "name": "Radarr 2", "enabled": False},
                      headers=auth_headers)

    assert resp.status_code == 200 and resp.json()["warning"] is None
    assert llamadas == []


def test_el_aviso_al_cambiar_el_destino_solo_sale_si_no_responde(conn, monkeypatch):
    instancia = get_instance(conn, RADARR)

    _prueba_de_conexion(monkeypatch, {"ok": True})
    assert aviso_si_cambia_el_destino(instancia, url="http://otra:7878", api_key=None) is None

    _prueba_de_conexion(monkeypatch, {"ok": False, "error": "Connection refused"})
    assert aviso_si_cambia_el_destino(instancia, url="http://otra:7878", api_key=None) == AVISO_SIN_RESPUESTA
    assert aviso_si_cambia_el_destino(instancia, url=None, api_key="otra") == AVISO_SIN_RESPUESTA
    assert aviso_si_cambia_el_destino(instancia, url="http://radarr/", api_key="clave") is None


# --- user:password@ in an instance URL -----------------------------------------------------------------------------

def test_una_url_nueva_con_usuario_y_clave_no_se_guarda(conn, client, auth_headers, monkeypatch):
    """The URL is stored and listed verbatim: a `user:password@` in it would come back with it."""
    llamadas = _prueba_de_conexion(monkeypatch, {"ok": True})

    resp = client.put(f"/api/instances/{RADARR}", json={"url": "http://admin:SECRETO@otra:7878", "api_key": "otra"},
                      headers=auth_headers)

    assert resp.status_code == 400 and "SECRETO" not in resp.text
    assert resp.json()["detail"] == _CON_CREDENCIALES
    assert get_instance(conn, RADARR).url == "http://radarr" and llamadas == []
    resp = client.post("/api/instances", json={"type": "sonarr", "name": "Sonarr B", "url": "https://u:p@sonarr",
                                                "api_key": "k"}, headers=auth_headers)
    assert resp.status_code == 400 and resp.json()["detail"] == _CON_CREDENCIALES
    assert llamadas == []


_CON_CREDENCIALES = "La URL no puede llevar usuario ni contraseña (usuario:clave@)"
_NO_VALIDA = "La URL debe empezar por http:// o https:// e incluir un host válido"


@pytest.mark.parametrize("mala, detalle", [
    ("http://admin:SECRETO@[::1", _CON_CREDENCIALES),
    ("http://admin:SECRETO@otra]", _CON_CREDENCIALES),
    ("http://admin:SECRETO@otra:puerto", _CON_CREDENCIALES),
    ("http://[::1", _NO_VALIDA),
    ("http://otra:puerto", _NO_VALIDA),
    ("http://otra:99999", _NO_VALIDA),
])
def test_una_url_nueva_que_no_se_puede_leer_no_se_guarda(conn, client, auth_headers, monkeypatch, mala, detalle):
    """One whose host part can't be parsed can't be checked for a `user:password@` either: refused on create and edit."""
    llamadas = _prueba_de_conexion(monkeypatch, {"ok": True})

    resp = client.put(f"/api/instances/{RADARR}", json={"url": mala, "api_key": "otra"}, headers=auth_headers)

    assert resp.status_code == 400 and "SECRETO" not in resp.text
    assert resp.json()["detail"] == detalle
    assert get_instance(conn, RADARR).url == "http://radarr"
    resp = client.post("/api/instances", json={"type": "sonarr", "name": "Sonarr B", "url": mala, "api_key": "k"},
                       headers=auth_headers)
    assert resp.status_code == 400 and "SECRETO" not in resp.text
    assert resp.json()["detail"] == detalle
    assert llamadas == []
    assert conn.execute("SELECT COUNT(*) FROM instances WHERE name = 'Sonarr B'").fetchone()[0] == 0


@pytest.mark.parametrize("mala, detalle", [
    ("ftp://admin:SECRETO@otra", _CON_CREDENCIALES),
    ("ftp://otra:puerto", _NO_VALIDA),
    ("admin:SECRETO@otra:7878", _CON_CREDENCIALES),
])
def test_una_url_con_otro_esquema_se_mira_tal_cual_se_escribio(conn, monkeypatch, mala, detalle):
    """The CLI reaches the service without the API's http(s) check, and normalize_base_url turns `ftp://u:p@host`
    into `http://ftp://u:p@host` (host part `ftp:`): the URL as typed is checked too, on create and edit."""
    from emuwarez_uploadrr.services.instances import add_instance
    llamadas = _prueba_de_conexion(monkeypatch, {"ok": True})

    with pytest.raises(ValueError) as info:
        add_instance(conn, "sonarr", "Sonarr B", mala, "k", test_connection=False)
    assert str(info.value) == detalle
    with pytest.raises(ValueError) as info:
        update_instance(conn, RADARR, url=mala)
    assert str(info.value) == detalle

    assert get_instance(conn, RADARR).url == "http://radarr" and llamadas == []
    assert conn.execute("SELECT COUNT(*) FROM instances WHERE name = 'Sonarr B'").fetchone()[0] == 0


def test_una_url_sin_esquema_sigue_valiendo_en_el_servicio(conn, monkeypatch):
    from emuwarez_uploadrr.services.instances import add_instance
    _prueba_de_conexion(monkeypatch, {"ok": True})

    iid = add_instance(conn, "sonarr", "Sonarr B", "otra:8989", "k", test_connection=False)
    update_instance(conn, RADARR, url="192.168.1.5:7878")

    assert get_instance(conn, iid).url == "http://otra:8989"
    assert get_instance(conn, RADARR).url == "http://192.168.1.5:7878"


def test_una_url_con_usuario_y_clave_ya_guardada_se_puede_volver_a_guardar(conn, client, auth_headers, monkeypatch):
    """Saved by an earlier version: the edit form always sends the URL back, and renaming must still work."""
    _prueba_de_conexion(monkeypatch, {"ok": True})
    conn.execute("UPDATE instances SET url = 'http://admin:clave@radarr' WHERE id = ?", (RADARR,))
    conn.commit()

    resp = client.put(f"/api/instances/{RADARR}", json={"url": "http://admin:clave@radarr", "name": "Radarr 2"},
                      headers=auth_headers)

    assert resp.status_code == 200, resp.text
    assert get_instance(conn, RADARR).name == "Radarr 2"


@pytest.mark.parametrize("old", ["http://admin:SECRETO@radarr:7878", "http://otro-radarr:7878"])
def test_an_old_url_kept_unchanged_does_not_come_back_over_another_edit(conn, monkeypatch, old):
    """Two forms open on an instance: one replaces the URL while the other, which sends the old one back unchanged, is
    being saved."""
    from emuwarez_uploadrr.database import connect, db_path
    from emuwarez_uploadrr.services import instances
    conn.execute("UPDATE instances SET url = ? WHERE id = ?", (old, RADARR))
    conn.commit()
    real = instances.get_instance

    def replaced_after_the_read(c, instance_id):
        read = real(c, instance_id)
        with connect(db_path()) as other:
            other.execute("UPDATE instances SET url = 'http://radarr:7878' WHERE id = ?", (instance_id,))
        return read

    with monkeypatch.context() as during, pytest.raises(ValueError) as refused:
        during.setattr(instances, "get_instance", replaced_after_the_read)
        instances.update_instance(conn, RADARR, url=old, name="Otro")
    assert "ha guardado otra URL mientras tanto" in str(refused.value) and not conn.in_transaction
    assert get_instance(conn, RADARR).url == "http://radarr:7878"


@pytest.mark.parametrize("edit", [{"url": "http://radarr", "name": "Otro"}, {"api_key": "de-la-vieja"}])
def test_an_edit_checked_against_a_url_that_another_edit_replaced_is_refused(
        conn, client, auth_headers, monkeypatch, edit):
    """Through the API: the stored key is let through because the URL has not changed, and then it has."""
    from emuwarez_uploadrr.database import connect, db_path
    from emuwarez_uploadrr.services import instances
    real = instances.clave_para_el_destino

    def replaced_after_the_check(instance, **kw):
        real(instance, **kw)
        with connect(db_path()) as other:
            other.execute("UPDATE instances SET url = 'http://nueva:7878', api_key = 'nueva' WHERE id = ?", (RADARR,))

    with monkeypatch.context() as during:
        during.setattr(instances, "clave_para_el_destino", replaced_after_the_check)
        resp = client.put(f"/api/instances/{RADARR}", json=edit, headers=auth_headers)
    assert resp.status_code == 400 and "ha guardado otra URL mientras tanto" in resp.json()["detail"]
    now = get_instance(conn, RADARR)
    assert (now.url, now.api_key) == ("http://nueva:7878", "nueva") and now.name != "Otro"
