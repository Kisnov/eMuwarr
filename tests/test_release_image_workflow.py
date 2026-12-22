"""Run the publication workflow's shell steps with a local registry double."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
PUBLISH = yaml.safe_load((WORKFLOWS / "publicar.yml").read_text(encoding="utf-8"))
STEPS = PUBLISH["jobs"]["imagen"]["steps"]
IMAGE = "ghcr.io/kisnov/emuwarr"
COMMIT = "a" * 40
VERSION = "2.3.4"
INDEX, AMD, ARM = ("sha256:" + letter * 64 for letter in "bcd")

MOCKS = r"""
docker() {
    printf '%s\n' "$*" >> "$CALLS"
    case "$1 $2 $3" in
      'buildx imagetools inspect')
        case "$4" in
          --raw) printf '%s\n' "$MANIFEST";;
          --format)
            case "$5" in
              '{{.Manifest.Digest}}')
                [[ "$6" = "$IMAGE:checked-$COMMIT-$VERSION" ]] || return 2
                if [ -z "$CHECKED" ]; then
                    printf 'ERROR: %s: %s\n' "$6" "$CHECKED_ERROR" >&2
                    return 1
                fi
                printf '%s\n' "$CHECKED"
                ;;
              '{{json .Image}}')
                revision="$COMMIT"
                if [ "$6" = "$IMAGE@$BAD_REVISION" ]; then revision="different"; fi
                printf '{"config":{"Labels":{"org.opencontainers.image.revision":"%s"}}}\n' "$revision"
                ;;
              *) return 2;;
            esac;;
          *) return 2;;
        esac;;
      'buildx imagetools create') ;;
      'run --rm '*) [[ "${!#}" != "$IMAGE@$FAIL_SCAN" ]];;
      *) return 2;;
    esac
}
sleep() { :; }
git() {
    [[ "$*" = "rev-parse HEAD" ]] || return 2
    printf '%s\n' "$COMMIT"
}
python3() {
    [[ "$1 $2" = "scripts/publicar_version.py --solo-comprobar" ]] || return 2
    printf '%s\n' "preflight" >> "$CALLS"
    [[ "$BLOCK_PROMOTION" != true ]]
}
"""


def _step(id_):
    return next(s for s in STEPS if s.get("id") == id_)


@pytest.fixture
def run_step(tmp_path):
    if not shutil.which("bash") or not shutil.which("jq"):
        pytest.skip("workflow simulation needs bash and jq")
    calls = tmp_path / "calls"
    output = tmp_path / "output"
    environment = {
        **os.environ,
        "CALLS": str(calls),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_RUN_ID": "10",
        "GITHUB_RUN_ATTEMPT": "3",
        "ACCION": "publicar",
        "RAMA": "dev",
        "REF": "",
        "NOTAS": "Fixture",
        "IMAGE": IMAGE,
        "COMMIT": COMMIT,
        "VERSION": VERSION,
        "INDEX_DIGEST": INDEX,
        "MANIFEST": json.dumps({"manifests": [
            {"platform": {"os": "linux", "architecture": arch}, "digest": digest}
            for arch, digest in [("amd64", AMD), ("arm64", ARM)]
        ]}),
        "RECOVERED": "false",
        "CHECKED": "",
        "CHECKED_ERROR": "not found",
        "BAD_REVISION": "",
        "FAIL_SCAN": "",
        "BLOCK_PROMOTION": "false",
    }

    def run(id_, **env):
        calls.write_text("", encoding="utf-8")
        output.write_text("", encoding="utf-8")
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", MOCKS + _step(id_)["run"]],
            env={**environment, **env}, capture_output=True, text=True, check=False,
        )
        return result, dict(line.split("=", 1) for line in output.read_text().splitlines()), calls.read_text().splitlines()

    return run


def test_workflow_builds_stable_candidates_and_promotes_only_checked_digest(run_step):
    result, output, _ = run_step("sello")
    assert result.returncode == 0, result.stderr
    assert output["tags"] == f"{IMAGE}:candidate-10-3"
    result, output, calls = run_step("validada")
    assert result.returncode == 0, result.stderr
    assert output == {"digest": INDEX}
    assert [call.split()[-1] for call in calls if call.startswith("run ")] == [f"{IMAGE}@{AMD}", f"{IMAGE}@{ARM}"]
    for digest in (AMD, ARM):
        result, output, _ = run_step("validada", FAIL_SCAN=digest)
        assert result.returncode != 0
        assert output == {}
        result, output, _ = run_step("validada", BAD_REVISION=digest)
        assert result.returncode != 0 and output == {}
    result, output, calls = run_step("etiquetas")
    assert result.returncode == 0, result.stderr
    assert output == {"digest": INDEX}
    assert calls == [
        f"buildx imagetools create --tag {IMAGE}:checked-{COMMIT}-{VERSION} {IMAGE}@{INDEX}",
        "preflight",
        f"buildx imagetools create --tag {IMAGE}:{COMMIT} --tag {IMAGE}:{VERSION}"
        f" --tag {IMAGE}:latest --tag {IMAGE}:dev {IMAGE}@{INDEX}",
    ]
    result, output, calls = run_step("etiquetas", BLOCK_PROMOTION="true")
    assert result.returncode != 0 and output == {}
    assert calls == [f"buildx imagetools create --tag {IMAGE}:checked-{COMMIT}-{VERSION} {IMAGE}@{INDEX}", "preflight"]
    assert _step("etiquetas")["env"]["INDEX_DIGEST"] == "${{ steps.validada.outputs.digest }}"


def test_workflow_resumes_only_saved_digest_and_checks_each_platform_revision(run_step):
    result, output, calls = run_step("recuperar", CHECKED=INDEX)
    assert result.returncode == 0, result.stderr
    assert output == {"digest": INDEX}
    assert calls == [f"buildx imagetools inspect --format {{{{.Manifest.Digest}}}} {IMAGE}:checked-{COMMIT}-{VERSION}"]
    for error in ("not found", "manifest unknown"):
        result, output, calls = run_step("recuperar", CHECKED_ERROR=error)
        assert result.returncode == 0 and output == {} and len(calls) == 3
    for error in ("unauthorized", "request timed out", "DNS record not found", "unexpected status 503"):
        result, output, calls = run_step("recuperar", CHECKED_ERROR=error)
        assert result.returncode != 0 and output == {} and len(calls) == 1
    result, output, _ = run_step("recuperar", CHECKED="not-a-digest")
    assert result.returncode != 0 and output == {}
    result, output, calls = run_step("validada", RECOVERED="true")
    assert result.returncode == 0, result.stderr
    assert output == {"digest": INDEX}
    assert not any(call.startswith("run ") for call in calls)
    for digest in (AMD, ARM):
        result, output, _ = run_step("validada", RECOVERED="true", BAD_REVISION=digest)
        assert result.returncode != 0 and output == {}
    result, output, _ = run_step("validada", RECOVERED="true", MANIFEST='{"manifests": []}')
    assert result.returncode != 0 and output == {}
    result, _, calls = run_step("etiquetas", RECOVERED="true", REF="release/v2.3.4")
    assert result.returncode == 0, result.stderr
    assert calls == [
        "preflight",
        f"buildx imagetools create --tag {IMAGE}:{COMMIT} --tag {IMAGE}:{VERSION} --tag {IMAGE}:latest {IMAGE}@{INDEX}",
    ]
    assert "steps.version.outputs.subida == 'true'" in _step("recuperar")["if"]
    assert "steps.recuperar.outputs.digest == ''" in _step("build")["if"]
    assert _step("validada")["env"]["INDEX_DIGEST"] == (
        "${{ steps.recuperar.outputs.digest || steps.build.outputs.digest }}"
    )


def test_cleanup_preserves_a_candidate_digest_if_it_was_checked_or_promoted():
    jobs = yaml.safe_load((WORKFLOWS / "limpieza-ghcr.yml").read_text(encoding="utf-8"))["jobs"]
    for step in jobs["limpiar"]["steps"]:
        settings = step["with"]
        assert settings["use-regex"]
        exclude = settings["exclude-tags"]
        for protected in ("dev", "latest", "multitracker", VERSION, COMMIT, f"checked-{COMMIT}-{VERSION}"):
            assert re.search(exclude, protected)
        assert not re.search(exclude, "candidate-10-3")
    delete = jobs["limpiar"]["steps"][-1]["with"]["delete-tags"]
    assert re.search(delete, "candidate-10-3")
    assert not re.search(delete, f"checked-{COMMIT}-{VERSION}")
