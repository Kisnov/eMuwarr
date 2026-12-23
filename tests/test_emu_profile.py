"""Tu cuenta de eMuwarez (/api/user): una llamada por hora como mucho, y el último perfil bueno si falla."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from emuwarez_uploadrr.database import connect, db_path, get_json_state, init_db, set_json_state
from emuwarez_uploadrr.integrations import emu
from emuwarez_uploadrr.integrations.base import IntegrationError
from emuwarez_uploadrr.services import emu_profile
from emuwarez_uploadrr.services.emu_profile import PROFILE_STATE_KEY, get_profile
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
    guardado = get_json_state(conn, PROFILE_STATE_KEY)
    guardado["intento_at"] = (datetime.now(timezone.utc) - plazo).isoformat()
    set_json_state(conn, PROFILE_STATE_KEY, guardado)
    conn.commit()


def test_emu_get_user_requests_api_user_with_the_key(monkeypatch):
    urls = []
    monkeypatch.setattr(emu, "request_json", lambda method, url, headers, **kw: urls.append((url, headers["Authorization"]))
                        or dict(USUARIO))
    assert emu.emu_get_user("k")["group"] == "Uploader"
    assert urls == [("https://emu-warez.com/api/user", "Bearer k")]


@pytest.mark.parametrize("estado", [401, 403, 429])
def test_emu_get_user_does_not_show_the_url(monkeypatch, estado):
    def falso(method, url, **kw):
        raise IntegrationError(f"HTTP {estado} en {url}", status=estado)

    monkeypatch.setattr(emu, "request_json", falso)
    with pytest.raises(IntegrationError) as exc:
        emu.emu_get_user("secreta")
    assert "secreta" not in str(exc.value) and exc.value.status == estado


def test_emu_get_user_of_other_tracker_names_it(monkeypatch):
    def falso(method, url, **kw):
        raise IntegrationError("HTTP 401", status=401)

    monkeypatch.setattr(emu, "request_json", falso)
    with pytest.raises(IntegrationError) as exc:
        emu.emu_get_user("k", "https://nobs.rawsmoke.net", tracker="NOBS", nombre="N.O.B.S")
    assert str(exc.value).startswith("N.O.B.S no acepta la API key")


def test_emu_get_user_rejects_response_without_user(monkeypatch):
    monkeypatch.setattr(emu, "request_json", lambda method, url, **kw: {"message": "Unauthenticated."})
    with pytest.raises(IntegrationError, match="formato"):
        emu.emu_get_user("k")


def test_without_key_no_call_and_links_use_the_settings_user(conn, llamadas):
    set_setting(conn, "emu.api_key", "")
    set_setting(conn, "emu.username", "Gabriel")
    perfil = get_profile(conn)
    assert llamadas == []
    assert (perfil["configured"], perfil["username"], perfil["ratio"]) == (False, "Gabriel", None)


def test_reads_profile_and_caches_it_for_an_hour(conn, llamadas):
    perfil = get_profile(conn)
    assert llamadas == ["clave"]
    assert perfil["configured"] and perfil["error"] is None and perfil["updated_at"]
    assert {c: perfil[c] for c in USUARIO} == {**USUARIO, "seedbonus": 12345.5}  # the bonus as the Panel reads it

    get_profile(conn)
    _intento_hace(conn, timedelta(minutes=59))
    get_profile(conn)
    assert llamadas == ["clave"]

    _intento_hace(conn, timedelta(hours=1))
    get_profile(conn)
    assert llamadas == ["clave", "clave"]


def test_refresh_waits_a_minute(conn, llamadas):
    get_profile(conn)
    get_profile(conn, refresh=True)
    assert len(llamadas) == 1
    _intento_hace(conn, timedelta(minutes=1))
    get_profile(conn, refresh=True)
    assert len(llamadas) == 2


def test_failure_keeps_last_profile_and_is_not_retried_until_the_hour(conn, llamadas, monkeypatch):
    get_profile(conn)
    _intento_hace(conn, timedelta(hours=2))
    fallos = []

    def falla(api_key, base_url=None, **kw):
        fallos.append(api_key)
        raise IntegrationError("eMuwarez ha rechazado la API key (¿ratio por debajo de 1?)", status=401)

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    perfil = get_profile(conn)
    assert perfil["error"].startswith("eMuwarez ha rechazado")
    assert perfil["ratio"] == "4.1"
    get_profile(conn)
    assert len(fallos) == 1


def test_a_key_rejected_in_another_call_is_read_once_so_the_error_shows(conn, llamadas, monkeypatch):
    """A sync gets the 401 minutes after a good profile: the Panel must not keep saying that all is well."""
    from emuwarez_uploadrr.integrations import emu
    get_profile(conn)
    key = llamadas[0]
    emu._anotar_rechazo(key, "EMU", True)
    _intento_hace(conn, timedelta(minutes=5))
    fallos = []

    def falla(api_key, base_url=None, **kw):
        fallos.append(api_key)
        raise IntegrationError("eMuwarez ha rechazado la API key", status=401)
    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    assert get_profile(conn)["error"] == "eMuwarez ha rechazado la API key"
    _intento_hace(conn, timedelta(hours=5))
    assert get_profile(conn)["error"] and len(fallos) == 1      # and not every hour


def test_a_rejected_key_is_not_read_every_minute_while_the_tracker_is_down(conn, llamadas, monkeypatch):
    from emuwarez_uploadrr.integrations import emu
    get_profile(conn)
    emu._anotar_rechazo(llamadas[0], "EMU", True)
    _intento_hace(conn, timedelta(minutes=5))
    reads = []

    def down(api_key, base_url=None, **kw):
        reads.append(api_key)
        raise IntegrationError("down", status=503)
    monkeypatch.setattr(emu_profile, "emu_get_user", down)
    for _ in range(3):
        get_profile(conn)
        _intento_hace(conn, timedelta(minutes=5))
    assert len(reads) == 1
    _intento_hace(conn, timedelta(hours=1))
    get_profile(conn)
    assert len(reads) == 2      # at the usual hour, until the tracker says whether the key is good


def test_fills_settings_user_only_if_empty(conn, llamadas):
    get_profile(conn)
    assert get_setting_canonical(conn, "emu.username") == "Kisnov"

    set_setting(conn, "emu.username", "OtroNombre")
    _intento_hace(conn, timedelta(hours=1))
    get_profile(conn)
    assert get_setting_canonical(conn, "emu.username") == "OtroNombre"


def test_with_another_accounts_key_settings_user_becomes_theirs(conn, monkeypatch):
    cuenta = {"username": "Kisnov"}
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: {**USUARIO, **cuenta})
    get_profile(conn)
    assert get_setting_canonical(conn, "emu.username") == "Kisnov"

    def falla(api_key, base_url=None, **kw):
        raise IntegrationError("eMuwarez no responde")

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    set_setting(conn, "emu.api_key", "de-otra-cuenta")
    conn.commit()
    get_profile(conn)  # the first read with the new key fails: the previous username no longer applies
    assert not get_setting_canonical(conn, "emu.username")

    cuenta["username"] = "OtraCuenta"
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda api_key, base_url=None, **kw: {**USUARIO, **cuenta})
    _intento_hace(conn, timedelta(hours=1))
    get_profile(conn)
    assert get_setting_canonical(conn, "emu.username") == "OtraCuenta"


def test_two_tabs_at_once_make_a_single_call(conn, monkeypatch):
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
            resultados[nombre] = get_profile(c)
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


def test_a_key_changed_during_the_read_does_not_bring_the_old_account_back(conn, monkeypatch):
    """The new key is read at once, without waiting for the old one's read, which then saves nothing."""
    dentro, seguir = threading.Event(), threading.Event()

    def lee(api_key, base_url=None, **kw):
        if api_key == "clave":
            dentro.set()
            assert seguir.wait(10)
            return {**USUARIO, "username": "CuentaVieja"}
        return {**USUARIO, "username": "CuentaNueva"}

    monkeypatch.setattr(emu_profile, "emu_get_user", lee)
    vieja = {}

    def pestana():
        c = connect(db_path())
        try:
            vieja.update(get_profile(c))
        finally:
            c.close()

    hilo = threading.Thread(target=pestana)
    hilo.start()
    try:
        assert dentro.wait(5)
        set_setting(conn, "emu.api_key", "nueva")
        conn.commit()
        assert get_profile(conn)["username"] == "CuentaNueva"
    finally:
        seguir.set()
        hilo.join(10)
    assert vieja["username"] == "CuentaNueva" and vieja["ratio"]  # the replaced key's profile isn't shown either
    assert get_setting_canonical(conn, "emu.username") == "CuentaNueva"
    assert get_profile(conn)["username"] == "CuentaNueva"


def test_other_key_does_not_show_the_previous_profile(conn, llamadas, monkeypatch):
    get_profile(conn)
    set_setting(conn, "emu.api_key", "nueva")
    conn.commit()
    get_profile(conn)
    assert llamadas == ["clave", "nueva"]  # sin esperar la hora

    def falla(api_key, base_url=None, **kw):
        raise IntegrationError("eMuwarez ha rechazado la API key (¿ratio por debajo de 1?)", status=401)

    monkeypatch.setattr(emu_profile, "emu_get_user", falla)
    set_setting(conn, "emu.api_key", "otra")
    conn.commit()
    perfil = get_profile(conn)
    assert perfil["error"] and perfil["ratio"] is None and perfil["updated_at"] is None


def test_endpoint(client, auth_headers, conn, llamadas):
    assert client.get("/api/dashboard/emu-perfil").status_code == 401
    resp = client.get("/api/dashboard/emu-perfil", headers=auth_headers)
    assert resp.status_code == 200
    assert (resp.json()["username"], resp.json()["seedbonus"]) == ("Kisnov", 12345.5)
    assert client.post("/api/dashboard/emu-perfil/actualizar", headers=auth_headers).status_code == 200
    assert len(llamadas) == 1


# ---- otros trackers ----

def test_with_only_emuwarez_there_are_no_others(conn, llamadas):
    perfil = emu_profile.profiles(conn)
    assert perfil["otros"] == [] and (perfil["tracker"], perfil["nombre"]) == ("emu", "eMuwarez")


def test_each_tracker_with_a_key_is_read_with_its_own_and_its_failure_is_its_own(conn, monkeypatch):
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
    perfil = emu_profile.profiles(conn)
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


def test_other_trackers_user_follows_its_key(conn, monkeypatch):
    """Con la clave de otra cuenta de N.O.B.S, «Tus subidas» pasa a contar por el usuario nuevo."""
    set_setting(conn, "nobs.api_key", "clave-nobs")
    set_setting(conn, "nobs.username", "CuentaVieja")
    conn.commit()
    monkeypatch.setattr(emu_profile, "emu_get_user", lambda *_a, **kw: {**USUARIO, "username": f"Kisnov-{kw['tracker']}"})
    emu_profile.profiles(conn)
    assert get_setting_canonical(conn, "nobs.username") == "Kisnov-NOBS"


def test_endpoint_returns_the_others(client, auth_headers, conn, llamadas):
    set_setting(conn, "nobs.api_key", "clave-nobs")
    conn.commit()
    cuerpo = client.get("/api/dashboard/emu-perfil", headers=auth_headers).json()
    assert cuerpo["tracker"] == "emu" and cuerpo["url"] == "https://emu-warez.com"
    assert [(o["tracker"], o["nombre"], o["username"]) for o in cuerpo["otros"]] == [("nobs", "N.O.B.S", "Kisnov")]
    assert llamadas == ["clave", "clave-nobs"]


def test_a_tracker_that_writes_its_profile_differently_does_not_break_the_panel(client, auth_headers, conn, monkeypatch):
    """A newer UNIT3D (or a fork) sends sizes as bytes, the ratio as a number and the bonus with thousands separators:
    the Panel used to answer 500 on every load. Each field comes out in the type the Panel reads."""
    set_setting(conn, "nobs.api_key", "clave-nobs")
    conn.commit()

    def perfiles(api_key, base_url=None, **kw):
        if api_key == "clave":
            return dict(USUARIO)
        return {"username": 12345, "group": {"name": "Núcleo"}, "uploaded": 1319413953331,
                "downloaded": 0, "ratio": 21511.57, "buffer": -1073741824, "seeding": "72", "leeching": None,
                "seedbonus": "1,299,366.75", "hit_and_runs": 0.0}

    monkeypatch.setattr(emu_profile, "emu_get_user", perfiles)
    resp = client.get("/api/dashboard/emu-perfil", headers=auth_headers)
    assert resp.status_code == 200
    otro = resp.json()["otros"][0]
    assert otro["username"] == "12345"
    assert {k: otro[k] for k in ("group", "uploaded", "downloaded", "ratio", "buffer", "seeding", "leeching",
                                 "seedbonus", "hit_and_runs")} == {
        "group": "Núcleo", "uploaded": "1.20 TiB", "downloaded": "0.00 B", "ratio": "21511.57",
        "buffer": "-1.00 GiB", "seeding": 72, "leeching": None, "seedbonus": 1299366.75, "hit_and_runs": 0}
    # A ratio just below 1 isn't rounded up: the Panel warns below 1.
    assert emu_profile._shown({"ratio": 0.999})["ratio"] == "0.999"
    assert emu_profile._shown({"ratio": json.loads("0.99999999999")})["ratio"] == "0.99999999999"
    # The group is stored by name too (history and account alerts read it).
    assert get_json_state(conn, "nobs.perfil")["perfil"]["group"] == "Núcleo"
    # eMuwarez's, written the usual way, is unchanged.
    assert (resp.json()["uploaded"], resp.json()["ratio"], resp.json()["seedbonus"]) == ("1.2 TiB", "4.1", 12345.5)


def test_a_group_cached_as_an_object_is_not_an_account_alert(conn, llamadas, monkeypatch):
    """A profile saved before the group was stored by name holds `{"name": …}`: the same group read again is no change."""
    avisos = []
    monkeypatch.setattr(emu_profile, "notify_changes", lambda c, antes, ahora: avisos.append((antes, ahora)))
    get_profile(conn)
    guardado = get_json_state(conn, PROFILE_STATE_KEY)
    guardado["perfil"]["group"] = {"name": "Uploader"}
    set_json_state(conn, PROFILE_STATE_KEY, guardado)
    conn.commit()
    _intento_hace(conn, timedelta(hours=2))
    get_profile(conn)
    antes, ahora = avisos[-1]
    assert antes["group"] == ahora["group"] == "Uploader"


def test_a_stuck_read_does_not_hold_another_tab_past_the_wait(conn, monkeypatch):
    """The Panel lock is not held across the tracker call: while one tab's read hangs (a resolver that never answers),
    another tab shows what is saved after ESPERA_A_OTRA instead of waiting for it, and makes no second call."""
    dentro, seguir = threading.Event(), threading.Event()
    hechas = []

    def colgada(api_key, base_url=None, **kw):
        hechas.append(api_key)
        dentro.set()
        seguir.wait(10)
        return dict(USUARIO)

    monkeypatch.setattr(emu_profile, "emu_get_user", colgada)
    monkeypatch.setattr(emu_profile, "ESPERA_A_OTRA", 0.2)

    def pestana():
        c = connect(db_path())
        try:
            get_profile(c)
        finally:
            c.close()

    primera = threading.Thread(target=pestana, daemon=True)
    primera.start()
    try:
        assert dentro.wait(5)
        inicio = time.monotonic()
        segunda = get_profile(conn)
        assert time.monotonic() - inicio < 3
        assert segunda["configured"] is True and segunda["ratio"] is None  # nothing saved yet
        assert hechas == ["clave"]
    finally:
        seguir.set()
        primera.join(5)


def test_several_stuck_reads_hold_the_panel_one_wait_in_all(conn, monkeypatch):
    """profiles() shares one ESPERA_A_OTRA among its trackers: with eMuwarez and N.O.B.S both stuck in other tabs, the
    Panel answers after one wait, not one per tracker."""
    set_setting(conn, "nobs.api_key", "clave-nobs")
    conn.commit()
    dentro = {"EMU": threading.Event(), "NOBS": threading.Event()}
    seguir = threading.Event()

    def colgada(api_key, base_url=None, **kw):
        dentro[kw["tracker"]].set()
        seguir.wait(10)
        return dict(USUARIO)

    monkeypatch.setattr(emu_profile, "emu_get_user", colgada)
    monkeypatch.setattr(emu_profile, "ESPERA_A_OTRA", 1.0)

    def pestana(tracker):
        c = connect(db_path())
        try:
            get_profile(c, tracker=tracker)
        finally:
            c.close()

    from emuwarez_uploadrr.services.trackers import EMU, obtener
    otras = [threading.Thread(target=pestana, args=(t,), daemon=True) for t in (EMU, obtener("nobs"))]
    for hilo in otras:
        hilo.start()
    try:
        assert dentro["EMU"].wait(5) and dentro["NOBS"].wait(5)
        inicio = time.monotonic()
        perfil = emu_profile.profiles(conn)
        assert time.monotonic() - inicio < 1.8  # two waits in turn would take 2 s
        assert perfil["ratio"] is None and perfil["otros"][0]["ratio"] is None  # nothing saved yet
    finally:
        seguir.set()
        for hilo in otras:
            hilo.join(5)
