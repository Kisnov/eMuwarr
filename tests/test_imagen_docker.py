"""La imagen Docker: dependencias fijadas, nada escribible en /opt/Uploadrr y el entrypoint sobre /config."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

RAIZ = Path(__file__).resolve().parent.parent
DOCKERFILE = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
WORKFLOWS = RAIZ / ".github" / "workflows"


def _pins() -> dict[str, Version]:
    pins = {}
    for linea in (RAIZ / "constraints.txt").read_text(encoding="utf-8").splitlines():
        if linea.strip() and not linea.startswith("#"):
            req = Requirement(linea)
            espec = list(req.specifier)
            assert len(espec) == 1 and espec[0].operator == "==", f"{linea}: tiene que ser una versión exacta"
            pins[canonicalize_name(req.name)] = Version(espec[0].version)
    return pins


def test_constraints_fija_las_dependencias_web():
    """Cada dependencia del extra `web` tiene pin, y el pin cumple lo que pide pyproject."""
    web = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]["web"]
    pins = _pins()
    for texto in web:
        req = Requirement(texto)
        nombre = canonicalize_name(req.name)
        assert nombre in pins, f"{req.name} no está en constraints.txt"
        assert req.specifier.contains(pins[nombre]), f"{req.name}=={pins[nombre]} no cumple {req.specifier}"


def test_uploadrr_and_the_app_pin_the_same_version_of_what_they_share():
    """The image installs both into one environment, Uploadrr's after the app's and without constraints.txt: a package
    pinned in both files (httpx, psutil…) with two versions would end up at Uploadrr's, one the app's CI never ran."""
    pins = _pins()
    for linea in (RAIZ / "uploadrr" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if not linea.strip() or linea.startswith("#"):
            continue
        req = Requirement(linea)
        nombre = canonicalize_name(req.name)
        if nombre in pins:
            espec = list(req.specifier)
            assert len(espec) == 1 and espec[0].operator == "==" and Version(espec[0].version) == pins[nombre], (
                f"{req.name}: constraints.txt fixes {pins[nombre]} and uploadrr/requirements.txt {req.specifier}"
            )


def test_las_dependencias_van_antes_que_el_codigo_en_el_dockerfile():
    deps = DOCKERFILE.index("pip install --no-cache-dir -c constraints.txt")
    assert deps < DOCKERFILE.index("COPY emuwarr/")
    assert "pip install --no-cache-dir --no-deps -e ." in DOCKERFILE


def test_dockerfile_npm_ci_sin_alternativa_y_nada_de_uploadrr_escribible():
    assert "|| npm install" not in DOCKERFILE
    assert "a+rwX" not in DOCKERFILE
    assert "chmod 1777 /opt/Uploadrr/data" in DOCKERFILE


def test_uploadrr_emu_sale_de_este_repo_y_no_de_un_clon():
    """La imagen lleva el uploadrr/ del mismo commit: nada de clonarlo ni de pasarle su commit."""
    assert "COPY uploadrr/ /opt/Uploadrr/" in DOCKERFILE
    assert "git clone" not in DOCKERFILE
    for fichero in [*WORKFLOWS.glob("*.yml"), RAIZ / "scripts" / "desplegar.sh"]:
        texto = fichero.read_text(encoding="utf-8")
        assert "UPLOADRR_COMMIT" not in texto and "Uploadrr-EMU.git" not in texto, fichero.name
    # Ni la configuración local de quien construye (claves, cookies) ni los tests entran en la imagen.
    ignorado = (RAIZ / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for patron in ("uploadrr/data/config.yaml*", "uploadrr/data/cookies/*", "uploadrr/tests/"):
        assert patron in ignorado


def test_la_tabla_de_ids_llega_a_la_imagen():
    """Sin data/trackers/EMU.json, EMU no se carga y la app enseña ids en vez de nombres: ni el .dockerignore la
    deja fuera ni un enlace a /config la tapa."""
    from fnmatch import fnmatch

    ignorado = (RAIZ / ".dockerignore").read_text(encoding="utf-8").splitlines()
    tabla = "uploadrr/data/trackers/EMU.json"
    assert not [p for p in ignorado if p and not p.startswith(("#", "!")) and fnmatch(tabla, p.rstrip("/") + "*")]
    assert "/opt/Uploadrr/data/trackers" not in DOCKERFILE


def test_the_app_carries_its_own_copy_of_the_tracker_files():
    """The tracker list comes from `./uploadrr/data/trackers`, next to the app's code: an old compose that mounts its
    own /opt/Uploadrr/data (without that folder) doesn't keep the app from starting; only its uploads aren't launched."""
    from emuwarr.services import trackers

    assert "COPY uploadrr/data/trackers/ ./uploadrr/data/trackers/" in DOCKERFILE
    # No start without the tracker files next to the package: both under /app (`-e`), kept in by .dockerignore.
    steps = ["WORKDIR /app", "COPY emuwarr/ ./emuwarr/",
             "COPY uploadrr/data/trackers/ ./uploadrr/data/trackers/", "RUN pip install --no-cache-dir --no-deps -e ."]
    lines = [line.removesuffix("\\").rstrip() for line in DOCKERFILE.splitlines()]
    at = [lines.index(step) for step in steps]
    assert at == sorted(at) and not any(line.startswith("WORKDIR ") for line in lines[at[0] + 1:])
    ignored = [line.strip() for line in (RAIZ / ".dockerignore").read_text(encoding="utf-8").splitlines()]
    assert not [line for line in ignored if line.rstrip("/*") in ("uploadrr", "uploadrr/data", "uploadrr/data/trackers",
                                                                   "**/data", "*.json", "**/*.json")]
    # The path the app reads: the `uploadrr/` folder next to its package.
    assert trackers.definitions_dir() == Path(trackers.__file__).resolve().parents[2] / "uploadrr" / "data" / "trackers"


def test_runtime_pip_is_removed_after_all_dependency_installs():
    installs = (
        "pip install --no-cache-dir -c constraints.txt -r /tmp/web.txt",
        "pip install --no-cache-dir -r /tmp/uploadrr-requirements.txt",
        "pip install --no-cache-dir --no-deps -e .",
    )
    uninstall = DOCKERFILE.index("python -m pip uninstall -y pip")
    assert all(DOCKERFILE.index(command) < uninstall for command in installs)
    assert ')/ensurepip"' in DOCKERFILE[uninstall:]


def test_node_26_en_la_imagen_y_en_los_workflows():
    assert "FROM --platform=$BUILDPLATFORM node:26-alpine AS frontend-builder" in DOCKERFILE
    for nombre in ("ci.yml", "bundle.yml"):
        assert 'node-version: "26"' in (WORKFLOWS / nombre).read_text(encoding="utf-8")


def test_todos_los_jobs_tienen_limite_de_tiempo():
    """Sin él, un job colgado gasta hasta 6 h. Los que llaman a otro workflow (`uses:`) no admiten la clave."""
    for flujo in WORKFLOWS.glob("*.yml"):
        for nombre, job in yaml.safe_load(flujo.read_text(encoding="utf-8"))["jobs"].items():
            if "uses" not in job:
                assert "timeout-minutes" in job, f"{flujo.name}: el job {nombre} no tiene timeout-minutes"


def test_gitattributes_fuerza_lf():
    assert "* text=auto eol=lf" in (RAIZ / ".gitattributes").read_text(encoding="utf-8")


# ── docker-entrypoint.sh ─────────────────────────────────────────────────────

solo_sh = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("sh") is None, reason="el entrypoint es un script sh"
)


def _imagen(tmp_path: Path) -> tuple[Path, Path]:
    """/opt/Uploadrr como lo deja el Dockerfile: data/ real y los enlaces hacia /config/Uploadrr."""
    uploadrr, estado = tmp_path / "opt" / "Uploadrr", tmp_path / "config" / "Uploadrr"
    (uploadrr / "data" / "backup").mkdir(parents=True)
    (uploadrr / "data" / "backup" / "example_config.yaml").write_text("DEFAULT:\n  tmdb: ''\n", encoding="utf-8")
    (uploadrr / "data" / "services.json").write_text('{"de": "la imagen nueva"}', encoding="utf-8")
    for nombre in ("config.yaml", "cookies"):
        os.symlink(estado / "data" / nombre, uploadrr / "data" / nombre)
    os.symlink(estado / "tmp", uploadrr / "tmp")
    return uploadrr, estado


def _foto(raiz: Path) -> list[tuple[str, str]]:
    """Qué hay bajo `raiz`: ruta y destino del enlace, para ver si algo cambió."""
    return sorted(
        (str(p.relative_to(raiz)), os.readlink(p) if p.is_symlink() else "")
        for p in raiz.rglob("*")
    )


def _arrancar(tmp_path: Path, uploadrr: Path, estado: Path, *orden: str) -> subprocess.CompletedProcess:
    script = (RAIZ / "docker-entrypoint.sh").read_text(encoding="utf-8")
    script = script.replace('"/opt/Uploadrr"', f'"{uploadrr}"').replace('"/config/Uploadrr"', f'"{estado}"')
    assert str(uploadrr) in script and str(estado) in script
    fichero = tmp_path / "entrypoint.sh"
    fichero.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run(["sh", str(fichero), *orden], capture_output=True, text=True, timeout=30)


@solo_sh
def test_primer_arranque_crea_el_estado_y_siembra_el_config(tmp_path):
    uploadrr, estado = _imagen(tmp_path)
    res = _arrancar(tmp_path, uploadrr, estado, "echo", "hola")
    assert (res.returncode, res.stdout.strip()) == (0, "hola"), res.stderr
    for carpeta in ("data/cookies", "tmp", "uploads"):
        assert (estado / carpeta).is_dir()
    assert (estado / "data" / "config.yaml").read_text(encoding="utf-8") == "DEFAULT:\n  tmdb: ''\n"
    # Lo que está en data/ lo ve Uploadrr a través de los enlaces; lo demás sigue siendo de la imagen.
    assert (uploadrr / "data" / "config.yaml").read_text(encoding="utf-8") == "DEFAULT:\n  tmdb: ''\n"
    assert not (estado / "data" / "services.json").exists()


@solo_sh
def test_una_instalacion_anterior_conserva_su_estado_y_recibe_los_datos_nuevos(tmp_path):
    """/config de una imagen antigua: copia completa de data/. Su config.yaml manda; lo demás ya viene de la imagen."""
    uploadrr, estado = _imagen(tmp_path)
    (estado / "data" / "cookies").mkdir(parents=True)
    (estado / "data" / "cookies" / "EMU.pkl").write_bytes(b"sesion")
    (estado / "data" / "config.yaml").write_text("DEFAULT:\n  tmdb: mi-clave\n", encoding="utf-8")
    (estado / "data" / "config.yaml.bak").write_text("DEFAULT:\n  tmdb: mi-clave\n", encoding="utf-8")
    (estado / "data" / "services.json").write_text('{"de": "la imagen vieja"}', encoding="utf-8")

    assert _arrancar(tmp_path, uploadrr, estado, "true").returncode == 0

    assert (uploadrr / "data" / "config.yaml").read_text(encoding="utf-8") == "DEFAULT:\n  tmdb: mi-clave\n"
    # El .bak de las versiones anteriores sigue donde estaba: lo migra la app al arrancar (migrar_config_bak).
    assert (estado / "data" / "config.yaml.bak").exists() and not (uploadrr / "data" / "config.yaml.bak").exists()
    assert (uploadrr / "data" / "cookies" / "EMU.pkl").read_bytes() == b"sesion"
    assert "imagen nueva" in (uploadrr / "data" / "services.json").read_text(encoding="utf-8")
    # La copia vieja no se borra, solo deja de usarse.
    assert "imagen vieja" in (estado / "data" / "services.json").read_text(encoding="utf-8")


@solo_sh
def test_arrancar_otra_vez_no_toca_el_config_editado(tmp_path):
    uploadrr, estado = _imagen(tmp_path)
    _arrancar(tmp_path, uploadrr, estado, "true")
    (estado / "data" / "config.yaml").write_text("editado a mano\n", encoding="utf-8")
    _arrancar(tmp_path, uploadrr, estado, "true")
    assert (estado / "data" / "config.yaml").read_text(encoding="utf-8") == "editado a mano\n"


@solo_sh
def test_no_escribe_en_uploadrr(tmp_path):
    """Con `user: 1000:10` solo data/ admite escritura, así que el entrypoint no puede crear ni borrar nada ahí."""
    uploadrr, estado = _imagen(tmp_path)
    antes = _foto(uploadrr)
    assert _arrancar(tmp_path, uploadrr, estado, "true").returncode == 0
    assert _foto(uploadrr) == antes


@solo_sh
def test_un_data_montado_a_mano_se_deja_como_esta(tmp_path):
    """Un compose antiguo que monta data/ y tmp/: el entrypoint no los toca ni siembra un config.yaml que no se usaría."""
    uploadrr, estado = tmp_path / "opt" / "Uploadrr", tmp_path / "config" / "Uploadrr"
    (uploadrr / "data").mkdir(parents=True)
    (uploadrr / "tmp").mkdir()
    (uploadrr / "data" / "config.yaml").write_text("el del usuario\n", encoding="utf-8")
    antes = _foto(uploadrr)
    res = _arrancar(tmp_path, uploadrr, estado, "true")
    assert res.returncode == 0, res.stderr
    assert _foto(uploadrr) == antes
    assert (uploadrr / "data" / "config.yaml").read_text(encoding="utf-8") == "el del usuario\n"
    assert not (estado / "data" / "config.yaml").exists()


def test_the_old_start_command_still_works_in_the_image():
    """A container recreated with its previous command (some NAS managers copy it) asks for emuwarez_uploader.py."""
    assert 'CMD ["emuwarr", "web", "serve", "--host", "0.0.0.0", "--port", "9494"]' in DOCKERFILE
    assert 'pip install --no-cache-dir --no-deps -e . \\\n    && ln -s "$(command -v emuwarr)" emuwarez_uploader.py' in DOCKERFILE


def test_the_database_and_the_browser_keys_keep_their_old_name():
    """Renaming the file would start every install empty; renaming the keys signs people out and drops saved views."""
    from emuwarr import database

    assert database.DB_FILE.name == "emuwarez_uploadrr.db"
    keys = {"api/client.ts": "token", "components/AppShell.tsx": "tour_seen", "components/Sidebar.tsx": "sidebar_collapsed",
            "context/PerfilEmuContext.tsx": "hide_username", "pages/LibraryPage.tsx": "library_view",
            "utils/vistasBiblioteca.ts": "library_views"}
    for file, key in keys.items():
        assert f"'emuwarez_uploadrr_{key}'" in (RAIZ / "frontend" / "src" / file).read_text(encoding="utf-8"), file
