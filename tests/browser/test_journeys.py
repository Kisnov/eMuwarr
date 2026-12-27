"""What a person does every day, from the browser down to the Uploadrr process and back."""
from __future__ import annotations

import pytest

from emuwarr.services.upload_execution import _PROCESOS
from tests.browser.conftest import PASSWORD, USER
from tests.browser.world import OTHER_TRACKER, RADARR, TITLE, TMDB_ID

expect = pytest.importorskip("playwright.sync_api", reason="Playwright isn't installed (extra: browser)").expect

TORRENT_PAGE = "https://fake-emu.invalid.test/torrents/999999"


def phase(key: str, state: str) -> dict:
    return {"evento": {"ev": "fase", "clave": key, "estado": state}}


# What the fake Uploadrr does in each run (tests/fixtures/fake_uploadrr_emu.py).
START = {"evento": {"ev": "inicio", "uuid": "x", "modo": "subida", "reanuda": False}}
POSTING = [START, phase("subida", "empieza"), {"out": "Uploading to EMU"}, phase("envio", "empieza")]
REJECTED = [*POSTING, phase("envio", "hecha"), phase("subida", "fallida"),
            {"evento": {"ev": "resultado", "ok": False, "codigo": "rechazado", "detalle": "EMU Rejected Upload"}}, {"exit": 1}]
UPLOADED = [*POSTING, {"out": f"Torrent URL: {TORRENT_PAGE}"}, {"evento": {"ev": "subido", "torrent_id": 999999, "url": TORRENT_PAGE}},
            {"evento": {"ev": "resultado", "ok": True, "codigo": "subido"}}]


def section(page, name: str) -> None:
    menu = page.get_by_role("button", name="Menú", exact=True)
    if menu.is_visible():  # on a phone the sections are in a drawer
        menu.click()
    page.get_by_role("navigation").get_by_role("button", name=name).click()


def upload_the_movie(page, look=lambda page: None, tracker: str = "eMuwarez") -> None:
    """`look` checks each page on the way, once it has what the next step needs."""
    section(page, "Biblioteca")
    for step in (page.locator("#contenido").get_by_text(TITLE).first,
                 page.get_by_role("button", name="Subir", exact=True),
                 page.get_by_role("button", name="Continuar"),
                 page.get_by_role("button", name=f"Subir a {tracker}", exact=True)):
        expect(step).to_be_visible()
        look(page)
        step.click()


def fits_the_screen(page) -> None:
    # The page itself never scrolls sideways (globals.css clips it): what doesn't fit makes one of these wider inside.
    wide = page.evaluate("""[...document.querySelectorAll('header, main, [role=dialog]')]
        .filter(e => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > innerWidth + 1)
        .map(e => `${e.tagName} ${e.className}: ${e.scrollWidth} px`)""")
    assert not wide, f"wider than the screen at {page.url}: {wide}"


def upload_row(page):
    return page.locator("#contenido").get_by_role("row").filter(has_text=TITLE)


def test_from_an_empty_install_to_the_library(live):
    page, world = live.page, live.world
    page.goto(live.url)
    page.get_by_role("button", name="Empezar").click()
    page.get_by_label("Usuario").fill(USER)
    page.get_by_label("Contraseña", exact=True).fill(PASSWORD)
    page.get_by_label("Confirmar contraseña").fill(PASSWORD)
    page.get_by_role("button", name="Crear admin").click()

    # The tracker's key: a rejected one doesn't let you go on.
    world.rejected_keys.add("clave-mala")
    key = page.get_by_label("API key de eMuwarez")
    key.fill("clave-mala")
    page.get_by_label("Mi usuario de eMuwarez").fill("usuario")
    page.get_by_role("button", name="Probar conexión").click()
    expect(page.get_by_text("La key no ha pasado la prueba")).to_be_visible()
    expect(page.get_by_role("button", name="Continuar")).to_be_disabled()
    key.fill("clave-buena")
    page.get_by_role("button", name="Probar conexión").click()
    page.get_by_role("button", name="Continuar").click()

    page.get_by_label("Nombre").fill("Radarr de prueba")
    page.get_by_label("URL").fill(RADARR)
    page.get_by_label("API key").fill("clave-radarr")
    page.get_by_role("button", name="+ Añadir instancia").click()
    expect(page.get_by_role("button", name="Quitar Radarr de prueba")).to_be_visible()
    page.get_by_role("button", name="Continuar").click()

    page.get_by_label("API key TMDb").fill("clave-tmdb")
    page.get_by_role("button", name="Probar conexión").click()
    page.get_by_role("button", name="Continuar").click()
    page.get_by_role("button", name="Omitir").click()  # qBittorrent
    expect(page.get_by_role("heading", name="Proveedores de vídeo")).to_be_visible()
    page.get_by_role("button", name="Continuar").click()
    expect(page.get_by_role("heading", name="Imágenes")).to_be_visible()
    page.get_by_role("button", name="Continuar").click()
    page.get_by_role("button", name="Completar setup").click()

    # The first sync starts by itself.
    section(page, "Biblioteca")
    expect(page.locator("#contenido").get_by_text(TITLE).first).to_be_visible()


def test_signing_in_and_out(installed):
    page = installed.page
    page.reload()
    expect(page.get_by_role("heading", name="Panel")).to_be_visible()  # the session outlives a reload
    page.get_by_role("button", name="Cerrar sesión").click()
    installed.sign_in("no-es-esta")
    expect(page.get_by_role("alert")).to_contain_text("Credenciales incorrectas")
    installed.sign_in()
    expect(page.get_by_role("heading", name="Panel")).to_be_visible()


def test_uploading_a_movie(installed):
    page = installed.page
    upload_the_movie(page)
    expect(upload_row(page)).to_contain_text("Completado")
    upload_row(page).get_by_text(TITLE).click()
    expect(page.get_by_role("link", name="Ver en eMuwarez")).to_have_attribute("href", TORRENT_PAGE)
    expect(page.get_by_test_id("stats-tracker")).to_contain_text("12 veces")


def test_an_upload_the_tracker_rejects_is_retried(installed, guion_uploadrr):
    page = installed.page
    guion_uploadrr(REJECTED)
    upload_the_movie(page)
    expect(upload_row(page)).to_contain_text("Fallido")
    guion_uploadrr(UPLOADED)
    upload_row(page).get_by_role("button", name="Reintentar").click()
    expect(page.get_by_role("region", name="Resultado de la subida")).to_contain_text("Subido a eMuwarez")
    expect(page.get_by_role("link", name="Ver en eMuwarez")).to_have_attribute("href", TORRENT_PAGE)


def test_cancelling_a_running_upload(installed, guion_uploadrr):
    page = installed.page
    guion_uploadrr([START, phase("capturas", "empieza"), {"hang": True}])
    upload_the_movie(page)
    # The row already says "Subiendo" while the upload is being prepared: wait for Uploadrr itself.
    expect(upload_row(page)).to_contain_text("subiendo capturas")
    uploadrr = _PROCESOS[1]  # the first job of a new database
    upload_row(page).get_by_role("button", name="Cancelar").click()
    page.get_by_role("dialog").get_by_role("button", name="Cancelar la subida").click()
    expect(upload_row(page)).to_contain_text("Cancelado")
    assert uploadrr.wait(timeout=15) != 0  # the row alone doesn't say that nothing goes on uploading


def test_an_upload_that_may_be_on_the_tracker_asks_before_retrying(installed, guion_uploadrr):
    page = installed.page
    guion_uploadrr([*POSTING, {"kill": 9}])
    upload_the_movie(page)
    expect(upload_row(page)).to_contain_text("Fallido")
    guion_uploadrr(UPLOADED)
    upload_row(page).get_by_role("button", name="Reintentar").click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("puede haberse subido aunque no llegara la respuesta")
    dialog.get_by_role("button", name="No reintentar").click()
    expect(upload_row(page)).to_contain_text("Fallido")
    upload_row(page).get_by_role("button", name="Reintentar").click()
    dialog.get_by_role("button", name="Ya lo he comprobado: reintentar").click()
    expect(page.get_by_role("region", name="Resultado de la subida")).to_contain_text("Subido a eMuwarez")


def test_a_request_you_can_fill_goes_from_the_tracker_to_an_upload(installed):
    page = installed.page
    installed.world.requests.append({
        "id": 77, "name": TITLE, "category_id": 1, "type_id": 4, "resolution_id": 3, "tmdb": TMDB_ID, "bounty": 500,
        "status": "open", "user": "otra", "created": "2024-01-02 00:00:00"})
    section(page, "Peticiones")
    page.get_by_role("button", name="Sincronizar peticiones").first.click()
    expect(page.locator("#contenido").get_by_role("row").filter(has_text=TITLE)).to_contain_text("Lista")

    section(page, "Panel")  # told by the server: nobody reloads the page
    ready = page.get_by_role("region", name="Listo para subir")
    expect(ready).to_contain_text("Recompensa: 500")
    ready.get_by_role("button", name="Subir", exact=True).click()
    page.get_by_role("button", name="Continuar").click()
    page.get_by_role("button", name="Subir a eMuwarez").click()
    expect(upload_row(page)).to_contain_text("Completado")


def test_a_setting_is_still_there_after_a_reload(installed):
    page = installed.page
    section(page, "Configuración")
    page.get_by_role("link", name="TMDb").click()
    page.get_by_role("combobox", name="Región").select_option("MX")
    page.get_by_role("button", name="Guardar").click()
    expect(page.get_by_text("✓ Configuración guardada", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("combobox", name="Región")).to_have_value("MX")


def test_another_main_tracker_is_where_uploads_start(installed):
    page = installed.page
    section(page, "Configuración")
    page.get_by_role("link", name="Trackers", exact=True).click()
    page.get_by_role("button", name=OTHER_TRACKER.nombre).click()
    page.get_by_label(f"API key de {OTHER_TRACKER.nombre}").fill("clave-del-otro")
    page.get_by_role("button", name="Guardar").click()
    page.get_by_role("combobox", name="Tracker principal").select_option(OTHER_TRACKER.nombre)
    page.get_by_role("button", name="Guardar").click()
    expect(page.get_by_text("✓ Configuración guardada", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name=f"Mensajes en {OTHER_TRACKER.nombre}")).to_have_attribute(
        "href", f"{OTHER_TRACKER.url}/users/usuario/conversations")
    upload_the_movie(page, tracker=OTHER_TRACKER.nombre)
    expect(upload_row(page)).to_contain_text(OTHER_TRACKER.nombre)


def test_uploading_a_movie_from_a_phone(installed):
    page = installed.page
    page.set_viewport_size({"width": 390, "height": 844})
    upload_the_movie(page, look=fits_the_screen)
    expect(upload_row(page)).to_contain_text("Completado")
    fits_the_screen(page)
    upload_row(page).get_by_text(TITLE).click()
    expect(page.get_by_test_id("stats-tracker")).to_contain_text("12 veces")
    fits_the_screen(page)
