"""Run the publication workflow's shell steps with a local registry double."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import types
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


DECIDE = next(s for s in PUBLISH["jobs"]["decidir"]["steps"] if s.get("id") == "d")


@pytest.fixture
def decide(tmp_path):
    """Run the `decidir` step on a checkout of a local repo whose origin has `dev`."""
    if not shutil.which("bash") or not shutil.which("git"):
        pytest.skip("workflow simulation needs bash and git")
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    repo = tmp_path / "repo"

    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(message, version=None, extra=None):
        if version:
            (repo / "emuwarr" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        if extra:
            (repo / extra).write_text(message)
        git("add", ".")
        git("commit", "-qm", message)
        return git("rev-parse", "HEAD")

    (repo / "scripts").mkdir(parents=True)
    (repo / "emuwarr").mkdir()
    # The step only greps it for the manifest branch and runs its preflight, which here does nothing.
    (repo / "scripts" / "publicar_version.py").write_text('RAMA = "version"\n')
    (repo / "scripts" / "paquetes-ci.sh").touch()
    git("init", "-q", "-b", "dev")
    commit("chore: versión 1.0.0", version="1.0.0")
    git("init", "-q", "--bare", str(tmp_path / "origin.git"))
    git("remote", "add", "origin", str(tmp_path / "origin.git"))

    def run(ref, push=False):
        git("checkout", "-q", "--detach", ref)
        output = tmp_path / "output"
        output.write_text("")
        event = {"EVENTO": "push", "REF": "", "GITHUB_SHA": git("rev-parse", "HEAD")} if push else {
            "EVENTO": "workflow_dispatch", "REF": ref}
        result = subprocess.run(
            ["bash", "-e", "-c", DECIDE["run"]], cwd=repo, capture_output=True, text=True, check=False,
            env={**env, "GITHUB_OUTPUT": str(output), "RAMA": "dev", "ESCALA": "auto", "PRUEBA": "false",
                 "NOTAS": "Fixture", **event},
        )
        return result, output.read_text()

    return types.SimpleNamespace(git=git, commit=commit, run=run, repo=repo, env=env, tmp=tmp_path)


def test_a_ref_outside_dev_never_publishes(decide):
    in_dev = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")
    decide.git("checkout", "-q", "-b", "multitracker")
    elsewhere = decide.commit("feat: otra rama", extra="b.txt")

    result, output = decide.run(in_dev)
    assert result.returncode == 0, result.stderr
    assert "accion=publicar" in output

    result, output = decide.run(elsewhere)
    assert result.returncode == 1
    assert "no está en dev" in result.stdout
    assert "accion" not in output


def test_a_ref_older_than_a_script_the_ci_runs_stops_before_it(decide):
    decide.git("rm", "-q", "scripts/paquetes-ci.sh")
    old = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")

    result, output = decide.run(old)
    assert result.returncode == 1
    assert "no tiene el scripts/paquetes-ci.sh" in result.stdout
    assert "accion" not in output


def test_the_package_rename_neither_counts_as_a_version_nor_publishes_older_commits(decide):
    decide.git("mv", "emuwarr", "emuwarez_uploadrr")
    (decide.repo / "emuwarez_uploadrr" / "__init__.py").write_text('__version__ = "1.1.0"\n')
    before = decide.commit("chore: versión 1.1.0")
    decide.commit("feat: novedad", extra="a.txt")
    decide.git("mv", "emuwarez_uploadrr", "emuwarr")
    renamed = decide.commit("refactor: el paquete pasa a llamarse emuwarr")
    decide.git("push", "-q", "origin", "dev")

    result, output = decide.run(renamed)
    assert result.returncode == 0, result.stderr
    assert f"1 PR feat/fix desde {before[:7]}" in result.stdout and "escala=minor" in output

    result, output = decide.run(before)
    assert result.returncode == 1
    assert "su paquete aún se llama emuwarez_uploadrr" in result.stdout and "accion" not in output


def test_resuming_a_ref_release_accepts_only_its_version_commit(decide):
    base = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")
    decide.git("checkout", "-q", "-b", "release/v1.0.1")
    resume = decide.commit("chore: versión 1.0.1", version="1.0.1")

    result, output = decide.run(resume)
    assert result.returncode == 0, result.stderr
    assert "accion=publicar" in output

    # A commit that only looks like a version commit but carries other changes is not one.
    decide.git("checkout", "-q", "--detach", base)
    disguised = decide.commit("chore: versión 1.0.1", version="1.0.1", extra="c.txt")
    result, _ = decide.run(disguised)
    assert result.returncode == 1
    assert "no está en dev" in result.stdout

    # Nor is one that changes another line of __init__.py besides __version__.
    decide.git("checkout", "-q", "--detach", base)
    init = decide.commit("chore: versión 1.0.1", version="1.0.1")
    path = Path(decide.git("rev-parse", "--show-toplevel")) / "emuwarr" / "__init__.py"
    path.write_text(path.read_text() + "import os\n")
    decide.git("commit", "-q", "--amend", "-a", "--no-edit")
    assert decide.git("diff", "--name-only", "HEAD^", "HEAD") == "emuwarr/__init__.py"
    assert init != decide.git("rev-parse", "HEAD")
    result, _ = decide.run(decide.git("rev-parse", "HEAD"))
    assert result.returncode == 1
    assert "no está en dev" in result.stdout


def test_resuming_a_ref_release_rejects_code_hidden_on_the_version_line(decide):
    base = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")
    init = decide.repo / "emuwarr" / "__init__.py"
    for line in ('__version__ = "1.0.1"; import os', '__version__ = "1.0.1" if True else 0',
                 '__version__ = "1.0.1"\n__version__ = "1.0.2"'):
        decide.git("checkout", "-q", "--detach", base)
        init.write_text(line + "\n")
        decide.git("commit", "-qam", "chore: versión 1.0.1")
        assert decide.git("diff", "--name-only", "HEAD^", "HEAD") == "emuwarr/__init__.py"
        result, output = decide.run(decide.git("rev-parse", "HEAD"))
        assert result.returncode == 1, line
        assert "::error::El commit de ref no está en dev: solo se publican versiones de commits de dev." in (
            result.stdout.splitlines())
        assert "accion" not in output


PROMOTE = _step("promover")


def _promote(decide, sha):
    """Run the :dev promotion step for a build of `sha`, with docker recorded instead of called."""
    calls = decide.tmp / "promote-calls"
    calls.write_text("")
    mock = 'docker() { printf \'%s\\n\' "$*" >> "$CALLS"; }\n'
    # The step compares the commit sello says was built; GITHUB_SHA is deliberately unusable here.
    assert PROMOTE["env"]["COMMIT"] == "${{ steps.sello.outputs.commit }}"
    result = subprocess.run(
        ["bash", "-e", "-c", mock + PROMOTE["run"]], cwd=decide.repo, capture_output=True, text=True, check=False,
        env={**decide.env, "CALLS": str(calls), "COMMIT": sha, "GITHUB_SHA": "0" * 40, "INDEX_DIGEST": INDEX},
    )
    return result, calls.read_text().splitlines()


def test_dev_promotion_skips_only_when_a_newer_code_push_will_promote_instead(decide):
    built = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")
    move = [f"buildx imagetools create --tag {IMAGE}:dev {IMAGE}@{INDEX}"]
    assert PROMOTE["if"] == "env.ACCION == 'prueba' && github.ref_name == 'dev'"

    result, calls = _promote(decide, built)
    assert result.returncode == 0, result.stderr
    assert calls == move

    # Docs-only commits during the build queue no replacement run: this image is still dev's newest code.
    (decide.repo / "docs").mkdir()
    decide.commit("docs: guía", extra="docs/guia.txt")
    decide.commit("docs: notas", extra="NOTAS.md")
    decide.git("push", "-q", "origin", "dev")
    result, calls = _promote(decide, built)
    assert result.returncode == 0, result.stderr
    assert calls == move

    # A code push during the build queued a run that builds and promotes the newer tip: :dev stays put.
    decide.commit("fix: otro", extra="b.txt")
    decide.git("push", "-q", "origin", "dev")
    result, calls = _promote(decide, built)
    assert result.returncode == 0, result.stderr
    assert calls == []
    assert result.stdout.splitlines() == [
        "::notice::dev ha avanzado durante la construcción: :dev lo moverá la ejecución que espera en la cola."]

    # Both checks share one docs-only filter, the one push.paths-ignore expresses.
    assert PUBLISH[True]["push"]["paths-ignore"] == ["docs/**", "**.md"]
    docs_only = "grep -vE '^docs/|\\.md$'"
    assert docs_only in DECIDE["run"] and docs_only in PROMOTE["run"]


def _force_dev_to_a_sibling(decide, base):
    """Rewrite origin's dev to a code commit beside the local origin/dev, so a plain fetch would be rejected."""
    decide.git("checkout", "-q", "--detach", base)
    sibling = decide.commit("fix: reescrito", extra="c.txt")
    decide.git("push", "-q", "origin", f"{sibling}:refs/heads/otra")
    decide.git("--git-dir", str(decide.tmp / "origin.git"), "update-ref", "refs/heads/dev", sibling)
    return sibling


def test_dev_promotion_still_promotes_when_the_fetch_fails_and_follows_a_force_pushed_dev(decide):
    base = decide.git("rev-parse", "HEAD")
    built = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")
    move = [f"buildx imagetools create --tag {IMAGE}:dev {IMAGE}@{INDEX}"]

    # dev was rewritten with other code during the build: the forced refspec still sees it and :dev stays put.
    _force_dev_to_a_sibling(decide, base)
    result, calls = _promote(decide, built)
    assert result.returncode == 0, result.stderr
    assert calls == []

    # The local origin/dev now shows dev moved on, but a fetch that fails decides nothing: :dev moves.
    decide.git("remote", "set-url", "origin", str(decide.tmp / "missing.git"))
    result, calls = _promote(decide, built)
    assert result.returncode == 0, result.stderr
    assert calls == move


def test_a_push_build_follows_a_force_pushed_branch(decide):
    base = decide.git("rev-parse", "HEAD")
    first = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")
    _force_dev_to_a_sibling(decide, base)

    result, output = decide.run(first, push=True)
    assert result.returncode == 0, result.stderr
    assert "accion=ninguna" in output and "accion=prueba" not in output


def test_a_push_build_skips_when_the_branch_already_moved_on(decide):
    first = decide.commit("fix: arreglo", extra="a.txt")
    decide.git("push", "-q", "origin", "dev")

    result, output = decide.run(first, push=True)
    assert result.returncode == 0, result.stderr
    assert "accion=prueba" in output

    # A later docs-only push starts no run of its own, so this one still builds. The step's grep mirrors this list.
    assert PUBLISH[True]["push"]["paths-ignore"] == ["docs/**", "**.md"]
    decide.git("checkout", "-q", "dev")
    (Path(decide.git("rev-parse", "--show-toplevel")) / "docs").mkdir()
    decide.commit("docs: guía", extra="docs/guia.txt")
    decide.commit("docs: notas", extra="NOTAS.md")
    decide.git("push", "-q", "origin", "dev")
    result, output = decide.run(first, push=True)
    assert result.returncode == 0, result.stderr
    assert "accion=prueba" in output

    # A newer push with code is queued behind this run: it builds the tip, this one builds nothing.
    decide.git("checkout", "-q", "dev")
    decide.commit("fix: otro", extra="b.txt")
    decide.git("push", "-q", "origin", "dev")
    result, output = decide.run(first, push=True)
    assert result.returncode == 0, result.stderr
    assert "accion=ninguna" in output and "accion=prueba" not in output
    # Every later job runs only for publicar or prueba, so ninguna skips them all.
    for job in ("tests", "smoke", "imagen"):
        assert set(re.findall(r"accion == '(\w+)'", PUBLISH["jobs"][job]["if"])) <= {"publicar", "prueba"}


def test_publication_runs_queue_instead_of_replacing_a_pending_release():
    for name in ("publicar.yml", "limpieza-ghcr.yml"):
        workflow = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
        assert workflow["concurrency"] == {"group": "publicar", "queue": "max", "cancel-in-progress": False}, name


DEPENDABOT = yaml.safe_load((WORKFLOWS / "fusionar-dependabot.yml").read_text(encoding="utf-8"))["jobs"]["fusionar"]
GH_MOCK = r"""
gh() {
    printf '%s\n' "$*" >> "$CALLS"
    case "$1 $2" in
      'api '*/pulls) printf '%s\n' "$PR";;
      'api '*) printf '%s\n' "$MESSAGE";;
      'pr checks') return "$CHECKS";;
      'pr merge') return "$MERGE";;
      'workflow run') ;;
      *) return 2;;
    esac
}
"""


def _dependabot(tmp_path, pr="7", update="semver-patch", version="1.2.3", checks=0, merge=0):
    """Run the Dependabot merge step with `gh` recorded instead of called."""
    if not shutil.which("bash"):
        pytest.skip("workflow simulation needs bash")
    calls = tmp_path / "gh-calls"
    calls.write_text("")
    message = (f"chore(deps): bump x\n\n---\nupdated-dependencies:\n- dependency-name: x\n"
               f"  dependency-version: {version}\n  dependency-type: direct:production\n"
               f"  update-type: version-update:{update}\n...\n")
    sha = "f" * 40
    result = subprocess.run(
        ["bash", "-e", "-c", GH_MOCK + DEPENDABOT["steps"][-1]["run"]], capture_output=True, text=True, check=False,
        env={**os.environ, "CALLS": str(calls), "GH_REPO": "o/r", "SHA": sha, "PR": pr, "MESSAGE": message,
             "CHECKS": str(checks), "MERGE": str(merge)},
    )
    return result, calls.read_text().splitlines()


def test_dependabot_merge_dispatches_a_dev_build_only_after_merging(tmp_path, decide):
    """github.token merges start no push run, so the workflow itself queues the :dev build of the new tip."""
    dispatch = "workflow run publicar.yml --ref dev -f solo_prueba=true"
    assert DEPENDABOT["permissions"]["actions"] == "write"

    result, calls = _dependabot(tmp_path)
    assert result.returncode == 0, result.stderr
    assert calls[-2:] == [f"pr merge 7 --merge --match-head-commit {'f' * 40}", dispatch]
    assert result.stdout.splitlines()[-1] == "::notice::#7 fusionado: se construye :dev con la punta de dev."

    # Nothing merged, nothing dispatched: no open Dependabot PR, a major or 0.x minor, failing checks, a failed merge.
    for kwargs, code in (({"pr": ""}, 0), ({"update": "semver-major"}, 0),
                         ({"update": "semver-minor", "version": "0.4.0"}, 0), ({"checks": 1}, 0), ({"merge": 1}, 1)):
        result, calls = _dependabot(tmp_path, **kwargs)
        assert result.returncode == code, kwargs
        assert dispatch not in calls, kwargs
        assert any(c.startswith("pr merge") for c in calls) == ("merge" in kwargs), kwargs

    # The dispatched inputs make decidir build :dev from dev's tip and never publish a version.
    assert PUBLISH[True]["workflow_dispatch"]["inputs"]["solo_prueba"]["type"] == "boolean"
    decide.git("checkout", "-q", "--detach", "dev")
    output = decide.tmp / "output"
    output.write_text("")
    run = subprocess.run(
        ["bash", "-e", "-c", DECIDE["run"]], cwd=decide.repo, capture_output=True, text=True, check=False,
        env={**decide.env, "GITHUB_OUTPUT": str(output), "EVENTO": "workflow_dispatch", "RAMA": "dev", "REF": "",
             "ESCALA": "auto", "PRUEBA": "true", "NOTAS": "Fixture"},
    )
    assert run.returncode == 0, run.stderr
    assert output.read_text() == "accion=prueba\n"
    assert PROMOTE["if"] == "env.ACCION == 'prueba' && github.ref_name == 'dev'"


def test_the_validated_digest_is_signed_by_the_only_job_with_an_oidc_token():
    jobs = PUBLISH["jobs"]
    assert jobs["imagen"]["outputs"] == {
        "digest": "${{ steps.validada.outputs.digest || steps.publicada.outputs.digest }}",
    }
    sign = jobs["firmar"]
    assert sign["needs"] == "imagen" and "needs.imagen.outputs.digest != ''" in sign["if"]
    # Without a status function, the tests a :dev build skips would skip the signer too, with a green run.
    assert "!cancelled()" in sign["if"] and "needs.imagen.result == 'success'" in sign["if"]
    assert [name for name, job in jobs.items() if "id-token" in job.get("permissions", {})] == ["firmar"]
    assert "contents" not in sign["permissions"]
    step = sign["steps"][-1]
    assert step["env"] == {"INDEX_DIGEST": "${{ needs.imagen.outputs.digest }}"}
    assert step["run"] == f'cosign sign --yes "{IMAGE}@$INDEX_DIGEST"'


def test_a_rerun_of_a_published_release_still_hands_its_digest_to_the_signer(run_step):
    assert _step("publicada")["if"] == "steps.version.outputs.hecha == 'true'"
    result, output, calls = run_step("publicada", CHECKED=INDEX)
    assert result.returncode == 0, result.stderr
    assert output == {"digest": INDEX}
    assert calls == [f"buildx imagetools inspect --format {{{{.Manifest.Digest}}}} {IMAGE}:checked-{COMMIT}-{VERSION}"]
    result, output, _ = run_step("publicada")
    assert result.returncode == 0 and output == {} and "::warning::" in result.stdout
    for env in ({"CHECKED_ERROR": "unauthorized"}, {"CHECKED": "not-a-digest"}):
        result, output, _ = run_step("publicada", **env)
        assert result.returncode != 0 and output == {}
