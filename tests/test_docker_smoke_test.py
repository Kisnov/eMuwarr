"""docker-smoke-test.sh as root: which user the container runs as, with docker, id and chown simulated."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]

# docker run fails on purpose: the test only needs the --user it was given.
_DOCKER = r"""#!/bin/sh
case "$1" in
  build) exit 0 ;;
  run) while [ $# -gt 0 ]; do [ "$1" = --user ] && echo "$2" > "$FALSO/user"; shift; done; exit 1 ;;
esac
"""
_ID = "#!/bin/sh\necho 0\n"
_CHOWN = '#!/bin/sh\n[ "$1" = -R ] && shift; echo "$1" > "$FALSO/chown"\n'


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize(("smoke_uid", "esperado"), [
    (None, "1000:1000"), ("1001", "1001:1001"), ("1000:2000", "1000:2000"),
])
def test_smoke_uid_acepta_uid_o_uid_gid(tmp_path, smoke_uid, esperado):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for nombre, codigo in (("docker", _DOCKER), ("id", _ID), ("chown", _CHOWN)):
        (bin_ / nombre).write_text(codigo)
        (bin_ / nombre).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "FALSO": str(tmp_path),
           "TMPDIR": str(tmp_path)}
    env.pop("SMOKE_UID", None)
    if smoke_uid is not None:
        env["SMOKE_UID"] = smoke_uid

    r = subprocess.run(["bash", str(RAIZ / "scripts" / "docker-smoke-test.sh")], cwd=tmp_path, env=env,
                       capture_output=True, text=True, check=False)

    assert r.returncode != 0
    assert (tmp_path / "chown").read_text().strip() == esperado, r.stderr
    assert (tmp_path / "user").read_text().strip() == esperado, r.stderr
