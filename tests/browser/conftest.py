"""The real app and a real browser, for the journeys in this folder.

`live` starts the app (server, database, upload queue; no scheduled tasks) in this process, with everything outside
faked: Radarr, TMDb and the tracker answer from `World`, and uploads run the fake Uploadrr as a real subprocess. Nothing
leaves the machine: tests/conftest.py fails a test whose app tries, and the browser only reaches the app.

Without Playwright (the `browser` extra) they are skipped; with it, a missing piece fails and says which.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from emuwarez_uploadrr.database import db
from emuwarez_uploadrr.services import instances
from tests.browser.world import RADARR, World

DIST = Path(__file__).parents[2] / "frontend" / "dist" / "index.html"

_REAL_CONNECTION_TEST = instances.test_connection_params  # tests/conftest.py replaces it in every test
USER, PASSWORD = "admin", "Clave-de-prueba-1"
# The cloud container's Chromium; elsewhere, the machine's own Chrome (GitHub's runners bring one).
CONTAINER_CHROMIUM = Path("/opt/pw-browsers/chromium")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """A failed journey says what was on the page."""
    report = yield
    live = getattr(item, "live_app", None)  # kept by the `live` fixture: `installed` can fail before the test has it
    if report.failed and live:
        report.sections.append(("Page", live.last_seen or live.look()))  # by the teardown's report the page is closed
    return report


@pytest.fixture(scope="package")  # Playwright keeps an event loop running here: the tests after these need it gone
def browser():
    from playwright.sync_api import expect, sync_playwright

    expect.set_options(timeout=15_000)  # a busy machine, not a slow page
    assert DIST.is_file(), "build the frontend first: cd frontend && npm ci && npx vite build"
    with sync_playwright() as p:
        where = {"executable_path": str(CONTAINER_CHROMIUM)} if CONTAINER_CHROMIUM.exists() else {"channel": "chrome"}
        browser = p.chromium.launch(**where)
        yield browser
        browser.close()


@pytest.fixture(scope="session")
def movie_file(tmp_path_factory):
    """A real MKV of a few seconds with Spanish audio, so that MediaInfo and the file checks have something to read."""
    assert shutil.which("ffmpeg"), "install ffmpeg, mediainfo and mkvtoolnix"
    path = tmp_path_factory.mktemp("media") / "movie.mkv"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=24:duration=3",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-preset", "ultrafast",
         "-c:a", "ac3", "-metadata:s:a:0", "language=spa", str(path)], check=True, timeout=60)
    return path


class Live:
    def __init__(self, url: str, world: World, page, tmp_path: Path):
        self.url, self.world, self.page, self.tmp_path = url, world, page, tmp_path
        self.last_seen = ""

    def look(self) -> str:
        try:
            return f"{self.page.url}\n{self.page.locator('body').aria_snapshot()}"
        except Exception as exc:  # a closed or broken page must not hide the failure itself
            return f"unreadable: {exc}"

    def sign_in(self, password: str = PASSWORD) -> None:
        self.page.goto(self.url)
        self.page.get_by_label("Usuario").fill(USER)
        self.page.get_by_label("Contraseña").fill(password)
        self.page.get_by_role("button", name="Iniciar sesión").click()


@pytest.fixture
def live(request, tmp_path, monkeypatch, http_falso, browser, fake_uploadrr_emu_dir, movie_file, subidas_reales):
    import uvicorn
    from emuwarez_uploadrr.web.app import create_app

    monkeypatch.setenv("EMUWAREZ_DISABLE_SCHEDULER", "1")
    monkeypatch.setattr(instances, "test_connection_params", _REAL_CONNECTION_TEST)
    folder = tmp_path / "media" / "movies" / "Pelicula de Prueba (2024)"
    folder.mkdir(parents=True)
    film = folder / "Pelicula de Prueba (2024) WEBDL-1080p.mkv"
    shutil.copy(movie_file, film)  # not a hard link: preparing an upload edits the file's tracks
    world = World(film)
    http_falso.responde(world.answer)

    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="warning",
                                           timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)

    def stop():
        server.should_exit = True
        thread.join(20)
        preparing = [t for t in threading.enumerate() if t.name.startswith("subida-")]
        for upload in preparing:  # one that outlives its journey would ask Radarr during the next test
            upload.join(20)
        assert not any(t.is_alive() for t in [thread, *preparing]), "the app did not stop"
        assert not world.unknown, f"requests nobody answers for in tests/browser/world.py: {sorted(set(world.unknown))}"

    thread.start()
    request.addfinalizer(stop)  # runs last, and also when the browser fails before the `yield`
    limit = time.monotonic() + 30
    while not server.started:
        assert thread.is_alive() and time.monotonic() < limit, "the app did not start"
        time.sleep(0.02)
    url = "http://127.0.0.1:%d" % server.servers[0].sockets[0].getsockname()[1]

    context = browser.new_context(locale="es-ES", viewport={"width": 1440, "height": 900})
    request.addfinalizer(context.close)
    context.add_init_script("localStorage.setItem('emuwarez_uploadrr_tour_seen', '1')")  # the guided tour covers the page
    context.route(lambda address: not address.startswith(url), lambda route: route.abort())
    page = context.new_page()
    page.set_default_timeout(15_000)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # The app catches what a component throws while it draws, and only says so in the console (LimiteDeErrores.tsx).
    page.on("console", lambda m: errors.append(m.text) if m.text.startswith("Error de render:") else None)
    request.node.live_app = Live(url, world, page, tmp_path)
    yield request.node.live_app
    request.node.live_app.last_seen = request.node.live_app.look()  # also lets Playwright deliver the last errors
    assert not errors, f"the page threw: {errors}"


@pytest.fixture
def installed(live, fake_uploadrr_emu_dir, fake_uploadrr_python_path):
    """`live` past its setup, signed in, with the library of its Radarr already read."""
    from playwright.sync_api import expect
    from emuwarez_uploadrr.services.library import sync_all
    from emuwarez_uploadrr.services.settings import set_setting
    from emuwarez_uploadrr.web.services import setup_service as setup

    (fake_uploadrr_emu_dir / "tmp").mkdir()  # the wizard checks that it can be written
    with db() as conn:
        setup.setup_admin(conn, USER, PASSWORD)
        setup.setup_emu(conn, "clave-emu")
        setup.setup_tmdb(conn, "clave-tmdb")
        setup.setup_add_instance(conn, "radarr", "Radarr", RADARR, "clave-radarr")
        setup.setup_imghosts(conn)
        for key, value in {"uploadrr.path": str(fake_uploadrr_emu_dir), "uploadrr.python_path": fake_uploadrr_python_path,
                           "uploadrr.allowed_roots": json.dumps([str(live.tmp_path)]), "emu.username": "usuario",
                           "default_release_tag": "GRUPO"}.items():
            set_setting(conn, key, value)
        setup.setup_complete(conn)
        conn.commit()
        sync_all(conn)
    live.sign_in()
    expect(live.page.get_by_role("button", name="Cerrar sesión")).to_be_visible()
    return live
