"""desplegar.sh con docker, gh y curl simulados y remotos git locales.

Lo que se prueba es el orden, el mismo de publicar.yml: la imagen como :<sha>,
la etiqueta de git, :X.Y.Z y :latest, y el manifiesto lo último. Así, si algo
falla a medias, relanzar completa la versión.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import types

import pytest

from emuwarez_uploadrr import __version__

RAIZ = pathlib.Path(__file__).resolve().parents[1]

# Cada push apunta la etiqueta de imagen y las etiquetas de git que hay ya en GitHub.
_DOCKER = r"""#!/bin/sh
case "$1" in
  build) for a; do case "$a" in APP_COMMIT=*) echo "${a#*=}" > "$FALSO/sello" ;; esac; done
         cat > /dev/null; echo build >> "$FALSO/docker.log"
         # Una versión más nueva se publica mientras se construye.
         if [ -f "$FALSO/nueva" ]; then
           git clone -q "$FALSO/manifiesto.git" "$FALSO/m2"
           printf '{"version": "99.0.0", "commit": "x"}' > "$FALSO/m2/latest.json"
           git -C "$FALSO/m2" commit -qam nueva && git -C "$FALSO/m2" push -q
         fi ;;
  image) case "$*" in *RepoDigests*) echo "x@sha256:abc" ;; *) cat "$FALSO/sello" ;; esac ;;
  push)  [ "${2#*:}" != "$FALLA" ] || exit 1
         # dev advances on GitHub while this tag is being pushed.
         if [ -f "$FALSO/avanza" ] && [ "${2#*:}" = "$(cat "$FALSO/avanza")" ]; then
           git --git-dir="$FALSO/origen.git" update-ref refs/heads/dev refs/heads/siguiente
         fi
         echo "push ${2#*:} $(git --git-dir="$FALSO/origen.git" tag)" >> "$FALSO/docker.log" ;;
esac
"""
_GH = r"""#!/bin/sh
case "$1 $2" in
  "auth token") echo x ;;
  "api repos/Kisnov/eMuwarr/contents/latest.json?ref=version")
    git --git-dir="$FALSO/manifiesto.git" show HEAD:latest.json | base64 ;;
  "repo clone") destino="$4"; shift 5; git clone -q "$@" "file://$FALSO/manifiesto.git" "$destino" ;;
  *) echo "gh simulado no sabe: $*" >&2; exit 1 ;;
esac
"""
_CURL = "#!/bin/sh\ncat > /dev/null\n"


@pytest.fixture
def entorno(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for nombre, codigo in (("docker", _DOCKER), ("gh", _GH), ("curl", _CURL)):
        (bin_ / nombre).write_text(codigo)
        (bin_ / nombre).chmod(0o755)
    # The interpreter running the tests goes first: the machine's own `python3` may not have the app installed.
    ruta = os.pathsep.join([str(bin_), str(pathlib.Path(sys.executable).parent), os.environ["PATH"]])
    env = {**os.environ, "PATH": ruta, "FALSO": str(tmp_path),
           "TMPDIR": str(tmp_path), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}

    def git(*args, cwd=tmp_path):
        return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    repo = tmp_path / "repo"
    for fichero in ("scripts/desplegar.sh", "scripts/publicar_version.py",
                    "scripts/subir_version.py", "emuwarez_uploadrr/__init__.py"):
        (repo / fichero).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(RAIZ / fichero, repo / fichero)
    git("init", "-q", "-b", "dev", cwd=repo)
    git("add", ".", cwd=repo)
    git("commit", "-qm", "inicio", cwd=repo)
    git("init", "-q", "--bare", "origen.git")
    git("remote", "add", "origin", str(tmp_path / "origen.git"), cwd=repo)
    git("push", "-q", "origin", "dev", cwd=repo)

    manifiesto = tmp_path / "m"
    git("init", "-q", "-b", "version", str(manifiesto))
    (manifiesto / "latest.json").write_text(json.dumps({"version": "0.0.1", "commit": "0" * 40}))
    git("add", ".", cwd=manifiesto)
    git("commit", "-qm", "0.0.1", cwd=manifiesto)
    git("clone", "-q", "--bare", str(manifiesto), "manifiesto.git")

    return types.SimpleNamespace(dir=tmp_path, repo=repo, env=env, git=git,
                                 commit=git("rev-parse", "HEAD", cwd=repo))


def _desplegar(entorno, *args, falla=""):
    return subprocess.run(["bash", "scripts/desplegar.sh", *args], cwd=entorno.repo,
                          env={**entorno.env, "FALLA": falla}, capture_output=True, text=True)


def _docker(entorno):
    log = entorno.dir / "docker.log"
    return [linea.split() for linea in log.read_text().splitlines()] if log.exists() else []


def _manifiesto(entorno):
    return json.loads(entorno.git("--git-dir=manifiesto.git", "show", "HEAD:latest.json"))


def test_publica_en_el_orden_del_workflow(entorno):
    r = _desplegar(entorno, "--notas", "Mejoras")
    assert r.returncode == 0, r.stderr

    v = __version__
    assert _docker(entorno) == [["build"], ["push", entorno.commit],
                                ["push", v, f"v{v}"], ["push", "dev", f"v{v}"],
                                ["push", "latest", f"v{v}"]]
    assert entorno.git("--git-dir=origen.git", "rev-parse", f"v{v}^{{commit}}") == entorno.commit
    assert entorno.git("--git-dir=origen.git", "rev-parse", "main") == entorno.commit
    # «novedades» (las de esa versión, si las tiene) tiene su propio test en test_novedades.py.
    assert {k: x for k, x in _manifiesto(entorno).items() if k != "novedades"} | {"fecha": None} == {
        "commit": entorno.commit, "version": v, "digest": "sha256:abc", "notas": "Mejoras", "fecha": None}


def test_relanzar_completa_una_version_a_medias(entorno):
    """Si :latest no se sube, el manifiesto sigue en la anterior: relanzar la completa."""
    assert _desplegar(entorno, "--notas", "Mejoras", falla="latest").returncode != 0
    assert _manifiesto(entorno)["version"] == "0.0.1"

    r = _desplegar(entorno, "--notas", "Mejoras")
    assert r.returncode == 0, r.stderr
    assert "La etiqueta" in r.stdout and "ya está en GitHub" in r.stdout
    assert _manifiesto(entorno)["commit"] == entorno.commit


def test_solo_prueba_sube_solo_dev(entorno):
    r = _desplegar(entorno, "--solo-prueba")
    assert r.returncode == 0, r.stderr

    assert _docker(entorno) == [["build"], ["push", "dev"]]
    assert entorno.git("--git-dir=origen.git", "tag") == ""
    assert _manifiesto(entorno)["version"] == "0.0.1"


def test_una_etiqueta_en_otro_commit_para_antes_de_construir(entorno):
    entorno.git("commit", "-q", "--allow-empty", "-m", "otro", cwd=entorno.repo)
    entorno.git("push", "-q", "origin", f"HEAD:refs/tags/v{__version__}", cwd=entorno.repo)
    entorno.git("reset", "-q", "--hard", "HEAD~1", cwd=entorno.repo)

    r = _desplegar(entorno, "--notas", "Mejoras")
    assert r.returncode == 1
    assert "ya está en GitHub" in r.stderr
    assert _docker(entorno) == []


def test_una_version_publicada_mientras_se_construye_no_mueve_las_etiquetas(entorno):
    (entorno.dir / "nueva").write_text("")

    r = _desplegar(entorno, "--notas", "Mejoras")

    assert r.returncode == 1
    assert "más nueva" in r.stderr
    assert _docker(entorno) == [["build"], ["push", entorno.commit]]
    assert entorno.git("--git-dir=origen.git", "tag") == ""
    assert _manifiesto(entorno)["version"] == "99.0.0"


@pytest.mark.parametrize("args", [["--solo-prueba"], ["--notas", "Mejoras"]])
def test_un_commit_que_no_esta_en_dev_no_se_construye(entorno, args):
    entorno.git("checkout", "-q", "-b", "multitracker", cwd=entorno.repo)
    entorno.git("commit", "-q", "--allow-empty", "-m", "otra rama", cwd=entorno.repo)

    r = _desplegar(entorno, *args)

    assert r.returncode == 1
    assert "no está en dev" in r.stderr
    assert _docker(entorno) == []


def test_fuera_de_dev_lo_permite_a_proposito(entorno):
    entorno.git("commit", "-q", "--allow-empty", "-m", "sin subir", cwd=entorno.repo)

    r = _desplegar(entorno, "--solo-prueba", "--fuera-de-dev")

    assert r.returncode == 0, r.stderr
    assert _docker(entorno) == [["build"], ["push", "dev"]]


def test_un_commit_que_ya_no_es_la_punta_de_dev_no_mueve_latest(entorno):
    """dev advanced after this commit: no tag, so neither :X.Y.Z, :dev, :latest nor the manifest move."""
    entorno.git("commit", "-q", "--allow-empty", "-m", "después", cwd=entorno.repo)
    entorno.git("push", "-q", "origin", "dev", cwd=entorno.repo)
    entorno.git("reset", "-q", "--hard", "HEAD~1", cwd=entorno.repo)

    r = _desplegar(entorno, "--notas", "Mejoras")

    assert r.returncode == 1
    assert r.stderr.splitlines()[-3:] == _no_es_la_punta(entorno)
    assert _docker(entorno) == [["build"], ["push", entorno.commit]]
    assert entorno.git("--git-dir=origen.git", "tag") == ""
    assert _manifiesto(entorno)["version"] == "0.0.1"


def _no_es_la_punta(entorno):
    v = __version__
    return [f"Este commit no es la punta de dev en GitHub, así que no creo v{v}.",
            f"No se sube :{v}, :dev, :latest ni el manifiesto: solo queda :{entorno.commit}.",
            "Actualiza a la punta de dev y vuelve a lanzar esto (o usa --fuera-de-dev si es a propósito)."]


def test_dev_que_avanza_mientras_se_sube_el_sha_no_mueve_latest(entorno):
    """dev is the tip when the script starts and moves on during the :<sha> push: same stop, only :<sha> stays."""
    entorno.git("commit", "-q", "--allow-empty", "-m", "después", cwd=entorno.repo)
    entorno.git("push", "-q", "origin", "HEAD:refs/heads/siguiente", cwd=entorno.repo)
    entorno.git("reset", "-q", "--hard", "HEAD~1", cwd=entorno.repo)
    assert entorno.git("--git-dir=origen.git", "rev-parse", "dev") == entorno.commit
    (entorno.dir / "avanza").write_text(entorno.commit)

    r = _desplegar(entorno, "--notas", "Mejoras")

    assert r.returncode == 1
    assert entorno.git("--git-dir=origen.git", "rev-parse", "dev") != entorno.commit
    assert r.stderr.splitlines()[-3:] == _no_es_la_punta(entorno)
    assert _docker(entorno) == [["build"], ["push", entorno.commit]]
    assert entorno.git("--git-dir=origen.git", "tag") == ""
    assert entorno.git("--git-dir=origen.git", "branch", "--list", "main") == ""
    assert _manifiesto(entorno)["version"] == "0.0.1"


def test_un_push_atomico_rechazado_no_publica_nada_mas(entorno):
    """main on GitHub cannot be fast-forwarded: the atomic push fails and only :<sha> stays."""
    entorno.git("checkout", "-q", "--orphan", "otra", cwd=entorno.repo)
    entorno.git("commit", "-q", "--allow-empty", "-m", "main divergente", cwd=entorno.repo)
    entorno.git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=entorno.repo)
    entorno.git("checkout", "-q", "-f", "dev", cwd=entorno.repo)

    r = _desplegar(entorno, "--notas", "Mejoras")

    assert r.returncode != 0
    assert _docker(entorno) == [["build"], ["push", entorno.commit]]
    assert entorno.git("--git-dir=origen.git", "tag") == ""
    assert _manifiesto(entorno)["version"] == "0.0.1"
