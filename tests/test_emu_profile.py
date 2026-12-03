"""Tu cuenta de eMuwarez (/api/user): una llamada por hora como mucho, y el último perfil bueno si falla."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_json_state, init_db, set_json_state
from emuwarez_uploadrr.integrations import emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import emu_profile
from emuwarez_uploadrr.services.emu_profile import PERFIL_STATE_KEY, perfil_emu
from emuwarez_uploadrr.services.settings import get_setting_canonical, set_setting

# Lo que devuelve UNIT3D (app/Http/Resources/UserResource.php).
USUARIO = {
    "username": "Kisnov", "group": "Uploader", "uploaded": "1.2 TiB", "downloaded": "300 GiB",
    "ratio": "4.1", "buffer": "900 GiB", "seeding": 120, "leeching": 0, "seedbonus": "12345.50",
    "hit_and_runs": 0,
}


@pytest.fixture
def conn():
    c = connect(db_path())
    init_db(c)
    set_setting(c, "emu.api_key", "clave")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def llamadas(monkeypatch):
    hechas: list[str] = []

    def falso(api_key, base_url=None, **kw):
        hechas.append(api_key)
        return dict(USUARIO)

    monkeypatch.setattr(emu_profile, "emu_get_user", falso)
    return hechas


def _intento_hace(conn, plazo: timedelta) -> None:
    guardado = get_json_state(conn, PERFIL_STATE_KEY)
    guardado["intento_at"] = (datetime.now(timezone.utc) - plazo).isoformat()
    set_json_state(conn, PERFIL_STATE_KEY, guardado)
    conn.commit()


def test_emu_get_user_pide_api_user_con_la_clave(monkeypatch):
    urls = []
    monkeypatch.setattr(emu, "request_json", lambda method, url, headers: urls.append((url, headers["Authorization"]))
                        or dict(USUARIO))
    assert emu.emu_get_user("k")["group"] == "Uploader"
    assert urls == [("https://emu-warez.com/api/user", "Bearer k")]


@pytest.mark.parametrize("estado", [401, 403, 429])
def test_emu_get_user_no_ensena_la_url(monkeypatch, estado):
    def falso(method, url, **kw):
        raise IntegrationError(f"HTTP {estado} en {url}", status=estado)

    monkeypatch.setattr(emu, "request_json", falso)
    with pytest.raises(IntegrationError) as exc:
        emu.emu_get_user("secreta")
    assert "secreta" not in str(exc.value) and exc.value.status == estado


def test_emu_get_user_de_otro_tracker_dice_su_nombre(monkeypatch):
    def falso(method, url, **kw):
        raise IntegrationError("HTTP 401", status=401)

    monkeypatch.setattr(emu, "request_json", falso)
    with pytest.raises(IntegrationError) as exc:
        emu.emu_get_user("k", "https://nobs.rawsmoke.net", tracker="NOBS", nombre="N.O.B.S")
    assert str(exc.value).startswith("N.O.B.S no acepta la API key")


def test_emu_get_user_rechaza_una_respuesta_sin_usuario(monkeypatch):
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"message": "Unauthenticated."})
    with pytest.raises(IntegrationError, match="formato"):
        emu.emu_get_user("k")


def test_sin_clave_no_llama_y_los_enlaces_usan_el_usuario_de_ajustes(conn, llamadas):
    set_setting(conn, "emu.api_key", "")
    set_setting(conn, "emu.username", "Gabriel")
    perfil = perfil_emu(conn)
    assert llamadas == []
    assert (perfil["configured"], perfil["username"], perfil["ratio"]) == (False, "Gabriel", None)


def test_lee_el_perfil_y_lo_guarda_una_hora(conn, llamadas):
    perfil = perfil_emu(conn)
    assert llamadas == ["clave"]
    assert perfil["configured"] and perfil["error"] is None and perfil["updated_at"]
    assert {c: perfil[c] for c in USUARIO} == USUARIO

    perfil_emu(conn)
    _intento_hace(conn, timedelta(minutes=59))
    perfil_emu(conn)
    assert llamadas == ["clave"]

    _intento_hace(conn, timedelta(hours=1))
    perfil_emu(conn)
    assert llamadas == ["clave", "clave"]


def test_actualizar_espera_un_minuto(conn, llamadas):
    perfil_emu(conn)
    perfil_emu(conn, actualizar=True)
    assert len(llamadas) == 1
    _intento_hace(conn, timedelta(minutes=1))
    perfil_emu(conn, actualizar=True)
    assert len(llamadas) == 2


def test_un_fallo_deja_el_ultimo_perfil_y_no_se_reintenta_hasta_la_hora(conn, llamadas, monkeypatch):
    perfil_emu(conn)
    _intento_hace(conn, timedelta(hours=2))
    fallos = []

    def falla(api_key, base_url=None, **kw):
        fallos.append(api_key)
        raise IntegrationError("eMuwarez ha rechazado la API key (¿ratio por debajo de 1?)", status=401)

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    perfil = perfil_emu(conn)
    assert perfil["error"].startswith("eMuwarez ha rechazado")
    assert perfil["ratio"] == "4.1"
    perfil_emu(conn)
    assert len(fallos) == 1


def test_rellena_el_usuario_de_ajustes_solo_si_esta_vacio(conn, llamadas):
    perfil_emu(conn)
    assert get_setting_canonical(conn, "emu.username") == "Kisnov"

    set_setting(conn, "emu.username", "OtroNombre")
    _intento_hace(conn, timedelta(hours=1))
    perfil_emu(conn)
    assert get_setting_canonical(conn, "emu.username") == "OtroNombre"


def test_con_la_clave_de_otra_cuenta_el_usuario_de_ajustes_pasa_a_ser_el_suyo(conn, monkeypatch):
    cuenta = {"username": "Kisnov"}
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: {**USUARIO, **cuenta})
    perfil_emu(conn)
    assert get_setting_canonical(conn, "emu.username") == "Kisnov"

    def falla(api_key, base_url=None, **kw):
        raise IntegrationError("eMuwarez no responde")

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    set_setting(conn, "emu.api_key", "de-otra-cuenta")
    conn.commit()
    perfil_emu(conn)  # la primera lectura con la clave nueva falla: el nombre de la anterior ya no vale
    assert not get_setting_canonical(conn, "emu.username")

    cuenta["username"] = "OtraCuenta"
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: {**USUARIO, **cuenta})
    _intento_hace(conn, timedelta(hours=1))
    perfil_emu(conn)
    assert get_setting_canonical(conn, "emu.username") == "OtraCuenta"


def test_dos_pestanas_a_la_vez_hacen_una_sola_llamada(conn, monkeypatch):
    dentro, seguir = threading.Event(), threading.Event()
    hechas = []

    def lenta(api_key, base_url=None, **kw):
        hechas.append(api_key)
        dentro.set()
        seguir.wait(5)
        return dict(USUARIO)

    monkeypatch.setattr(emu_profile, "emu_get_user", lenta)
    resultados = {}

    def pestana(nombre):
        c = connect(db_path())
        try:
            resultados[nombre] = perfil_emu(c)
        finally:
            c.close()

    primera = threading.Thread(target=pestana, args=("primera",))
    primera.start()
    assert dentro.wait(5)
    segunda = threading.Thread(target=pestana, args=("segunda",))
    segunda.start()
    time.sleep(0.2)  # que la segunda llegue a esperar a la primera
    seguir.set()
    primera.join(5)
    segunda.join(5)
    assert hechas == ["clave"]
    assert resultados["primera"]["ratio"] == resultados["segunda"]["ratio"] == "4.1"


def test_otra_clave_no_ensena_el_perfil_de_la_anterior(conn, llamadas, monkeypatch):
    perfil_emu(conn)
    set_setting(conn, "emu.api_key", "nueva")
    conn.commit()
    perfil_emu(conn)
    assert llamadas == ["clave", "nueva"]  # sin esperar la hora

    def falla(api_key, base_url=None, **kw):
        raise IntegrationError("eMuwarez ha rechazado la API key (¿ratio por debajo de 1?)", status=401)

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    set_setting(conn, "emu.api_key", "otra")
    conn.commit()
    perfil = perfil_emu(conn)
    assert perfil["error"] and perfil["ratio"] is None and perfil["updated_at"] is None


def test_endpoint(client, auth_headers, conn, llamadas):
    assert client.get("/api/dashboard/emu-perfil").status_code == 401
    resp = client.get("/api/dashboard/emu-perfil", headers=auth_headers)
    assert resp.status_code == 200
    assert (resp.json()["username"], resp.json()["seedbonus"]) == ("Kisnov", 12345.5)
    assert client.post("/api/dashboard/emu-perfil/actualizar", headers=auth_headers).status_code == 200
    assert len(llamadas) == 1


# ---- otros trackers ----

def test_solo_con_emuwarez_no_hay_otros(conn, llamadas):
    perfil = emu_profile.perfiles(conn)
    assert perfil["otros"] == [] and (perfil["tracker"], perfil["nombre"]) == ("emu", "eMuwarez")


def test_cada_tracker_con_clave_se_lee_con_lo_suyo_y_su_fallo_es_suyo(conn, monkeypatch):
    set_setting(conn, "nobs.api_key", "clave-nobs")
    set_setting(conn, "mnv.api_key", "clave-mnv")
    conn.commit()
    pedidos = []

    def falso(api_key, base_url=None, **kw):
        pedidos.append((api_key, base_url, kw["tracker"]))
        if kw["tracker"] == "MNV":
            raise IntegrationError("Milnueve no responde")
        return {**USUARIO, "username": f"Kisnov-{kw['tracker']}"}

    monkeypatch.setattr(emu_profile, "emu_get_user", falso)
    perfil = emu_profile.perfiles(conn)
    assert pedidos == [("clave", "https://emu-warez.com", "EMU"), ("clave-nobs", "https://nobs.rawsmoke.net", "NOBS"),
                       ("clave-mnv", "https://tracker.milnueve.cc", "MNV")]
    nobs, mnv = perfil["otros"]
    assert perfil["username"] == "Kisnov-EMU" and perfil["error"] is None
    assert (nobs["nombre"], nobs["username"], nobs["url"]) == ("N.O.B.S", "Kisnov-NOBS", "https://nobs.rawsmoke.net")
    assert mnv["error"] == "Milnueve no responde" and mnv["ratio"] is None
    # El usuario de cada uno queda en sus ajustes, para leer allí «Tus subidas».
    assert get_setting_canonical(conn, "nobs.username") == "Kisnov-NOBS"
    assert get_setting_canonical(conn, "emu.username") == "Kisnov-EMU"
    assert [tuple(f) for f in conn.execute("SELECT tracker, usuario FROM perfil_historial ORDER BY tracker")] == [
        ("emu", "Kisnov-EMU"), ("nobs", "Kisnov-NOBS")]


def test_el_usuario_de_otro_tracker_sigue_a_su_clave(conn, monkeypatch):
    """Con la clave de otra cuenta de N.O.B.S, «Tus subidas» pasa a contar por el usuario nuevo."""
    set_setting(conn, "nobs.api_key", "clave-nobs")
    set_setting(conn, "nobs.username", "CuentaVieja")
    conn.commit()
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda *_a, **kw: {**USUARIO, "username": f"Kisnov-{kw['tracker']}"})
    emu_profile.perfiles(conn)
    assert get_setting_canonical(conn, "nobs.username") == "Kisnov-NOBS"


def test_el_endpoint_trae_los_otros(client, auth_headers, conn, llamadas):
    set_setting(conn, "nobs.api_key", "clave-nobs")
    conn.commit()
    cuerpo = client.get("/api/dashboard/emu-perfil", headers=auth_headers).json()
    assert cuerpo["tracker"] == "emu" and cuerpo["url"] == "https://emu-warez.com"
    assert [(o["tracker"], o["nombre"], o["username"]) for o in cuerpo["otros"]] == [("nobs", "N.O.B.S", "Kisnov")]
    assert llamadas == ["clave", "clave-nobs"]
