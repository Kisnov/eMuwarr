# Verification and delivery

Paths are relative to the repository root. App module paths start in `emuwarr/`.

## Local checks

- One command: `scripts/verificar.sh --rapid` (~20 s: ruff `E9,F` on the app and Uploadrr, the i18n tests and the
  architecture guards below, `tsc` and the frontend i18n test) before every push; `--complet` runs everything CI runs
  (the suites below). `--rapid` skips a part whose tools aren't installed, `--complet` fails. Opt-in pre-push hook that
  runs `--rapid`: `git config core.hooksPath .githooks` (skip once with `git push --no-verify`). A new guard test goes
  into its `guardas` list.
- Backend: run the tests in Linux (hardlinks, mediainfo, mkvtoolnix), e.g. `python:3.15-slim` with
  `pip install -c constraints.txt -e ".[web,dev]"`, then `python -m pytest tests -q -n logical -p no:cacheprovider`
  (~8,400 tests, ~4 min on 4 cores). Tests share the machine: wait for a condition, never for a fixed sleep.
  On Windows, copy the tree into the container (`cp -r /src/. /w/`) rather than running on the bind mount.
- Uploadrr: from `uploadrr/`, `pip install -r requirements.txt pytest pytest-cov pytest-xdist`, then
  `python -m pytest tests -q -n logical -p no:cacheprovider` (~1,100 tests, ~1 min; its `conftest.py` blocks network and subprocesses).
  The root `pytest` only collects `tests/` (`testpaths`), and the root ruff skips `uploadrr/`: its CI job checks
  `E9,F` on `src/` and `upload.py`, and only `E9,F63,F7,F82` on its tests (fixtures as arguments trip `F811`).
- Frontend: `cd frontend && npm ci && npx tsc --noEmit && npm run lint && npx vitest run && npx vite build`.
- Browser journeys (`tests/browser`): the real app in a real browser, with Radarr, TMDb, the tracker and Uploadrr faked:
  install, sign in, sync, upload, retry, cancel, fill a request. `pip install -c constraints.txt -e ".[web,dev,browser]"`,
  build the frontend, then `python -m pytest tests/browser -q -n logical -p no:cacheprovider` (~30 s; needs Chrome, ffmpeg,
  mediainfo and mkvtoolnix). A change to one of those journeys updates its test; a new one an owner would notice broken
  gets its own. `tests/browser/world.py` answers what the app asks outside, and a request nobody answers fails the test.
- Architecture guards: `test_una_sola_puerta_a_settings.py` (settings only through `services/settings.py`
  or `database.py`; `services/` never imports from `web/`), `test_web_no_habla_sql.py`,
  `test_copias_frontend.py` (frontend copies of backend constants must match), `test_dependencia_legacy.py`
  (`legacy.py` stays deleted).
- `test_media_info_congelado.py` compares the mediainfo report against
  `tests/fixtures/mediainfo_informe_esperado.json`. For an intended change, regenerate it with
  `python -m tests.test_media_info_congelado --regenerar` and review the JSON diff.

- CI on a PR that only touches `frontend/`, `docs/` or `.md` runs just the test files that contain the word
  `frontend` (`grep -l frontend tests/test_*.py`). A test that reads frontend files must name `frontend` in its own file.

## CI and review images

- CI (`.github/workflows/ci.yml`) runs pytest, ruff (`--select E9,F`: syntax errors and pyflakes, so no unused imports or variables),
  the Uploadrr suite (job `uploadrr`), the browser journeys (job `browser`) and the frontend checks on every PR, and from
  `publicar.yml` before a release (an older `ref` is published without the journeys: they ran on its PR, if that came after #402); it uploads coverage, test results and the frontend bundle size to Codecov
  (`.github/codecov.yml`: the changed `emuwarr/` lines of a PR need 70 % coverage or `codecov/patch` fails; for
  `uploadrr/` it is informational, but its job fails below 55 % total, without the inherited code its `pyproject.toml` omits; the frontend is not measured; the total is informational;
  needs the `CODECOV_TOKEN` secret). On pushes to `dev` CI runs the backend only, on every commit and without
  cancelling earlier runs (the README's CI badge shows a cancelled run as failing, and Codecov's says unknown when the tip has no coverage); `bundle.yml`
  builds the frontend on every push to `dev` (~40 s), even one that doesn't touch `frontend/`: Codecov compares a PR with
  dev's tip when it was opened, and without a size there it reports a +100% bundle.
- `imagen-pr.yml` builds `ghcr.io/kisnov/emuwarr:pr-<n>` (amd64) only for PRs from this repo's branches that carry the `imagen` label (add it when a change must be tried on the NAS before merging, e.g. a migration that rewrites data; everything else is tried on `:dev`), and deletes it when the PR closes or loses the label; `limpieza-ghcr.yml` (daily) deletes untagged versions after 2 days and leftover `:pr-<n>` after 14; `etiquetas.yml` labels
  each PR by its title's Conventional Commits prefix, or its branch prefix when the title has none (on `pull_request`: GitHub blocks `pull_request_target` on public repos) and `scripts/notas_release.py` writes the release notes: sections with emojis by PR-title prefix (`feat:`, `fix:`…), no `by @author` unless the PR is from someone else; `.github/release.yml` only excludes labels.
- `descargas.yml` (daily) writes the README's downloads badge, `descargas.json`, to the orphan branch `insignias` (never
  merge or delete it): `scripts/descargas_imagen.py` adds up the downloads of every published version (`X.Y.Z`
  tag) from the package's versions page, since GHCR counts per version and has no API for it; the package's own total
  also counts `:dev`/`:pr-<n>` and can drop when `limpieza-ghcr.yml` deletes them.
- `herramientas.yml` (weekly) runs `scripts/actualizar_herramientas.py`: mkbrr, go-bdinfo and oxipng are `ARG`s in the Dockerfile that Dependabot doesn't see, so it opens a PR to `dev` (branch `chore/herramientas-imagen`) when a version has been out 7 days (oxipng's sha256 come from the release's asset digests). With `github.token` that PR doesn't start CI or the `:pr-<n>` image: close and reopen it. ffmpeg, mediainfo and mkvtoolnix come from Debian's apt, unpinned.
- `web.yml` publishes the project site (`sitio/` plus `docs/capturas/`) to GitHub Pages on pushes to `dev` that touch
  `sitio/`, `docs/capturas/`, the frontend favicons or the workflow itself, or by hand.
- `trivy.yml` (daily, or by hand) scans the published `:latest` and `:dev` images with Trivy's official image pinned by
  digest (CRITICAL/HIGH vulnerabilities that already have a fix) and uploads the SARIF to Code scanning, next to CodeQL.
- `diagnostico-fallos.yml` checks each open `bug` issue on open, edit and reopen: when its «Diagnóstico» field is
  empty, a placeholder or under 40 characters, it adds the `falta-diagnostico` label and asks once in a comment; an edit
  with a real diagnostic removes the label.
- `fusionar-dependabot.yml` runs after CI completes on a Dependabot PR to `dev` (never `dependabot/docker/…`): when
  every update in its commit is a patch, or a minor outside 0.x, it waits for the rest of the checks and merges it with
  a merge commit (`gh pr merge --merge`); majors, 0.x minors and base-image updates wait for a manual review. It never
  checks out the PR. The merge (with `github.token`) doesn't trigger the push workflows, so after a successful merge it
  dispatches `publicar.yml` on `dev` with `solo_prueba=true` (needs `actions: write`), which builds and promotes
  `:dev` from dev's new tip; nothing is dispatched when it doesn't merge.
- `zizmor.yml` audits the workflows and `dependabot.yml` when `.github/` changes; run `zizmor --gh-token "$(gh auth token)" .` locally (without a token it skips online audits) before pushing a workflow edit.

## Releases and manifests

- Image: `ghcr.io/kisnov/emuwarr`, built only when a version is published. `publicar.yml` ("Publicar
  versión": only by hand, never on a schedule) runs
  the full CI and the Docker smoke test on the commit to publish, bumps `__version__` (`auto`: minor if any `feat/` PR, else patch), pushes that commit to `dev`, fast-forwards
  `main` to it and pushes `vX.Y.Z` (all atomic), builds `:X.Y.Z`, `:<sha>`, `:latest` and `:dev`, publishes the manifest
  and creates the GitHub release with the PRs merged since the previous tag. After a failure, "Re-run failed jobs"
  (or a new run on the already tagged version commit) completes that same version. Release builds use a temporary
  tag: version, commit SHA, and other deployable tags move only after both platforms pass Trivy. A retry can reuse the
  checked index for that release commit and version from the workflow's internal `checked-*` tag; a public alias alone
  does not count as scan evidence. Release and `:dev` indexes are then signed by digest with keyless cosign in their own job, `firmar`
  after the image and its tags are
  public: if `firmar` fails, the run fails and the image stays unsigned until "Re-run failed jobs" signs that digest (users check it as in [DEPLOYMENT_DOCKER](DEPLOYMENT_DOCKER.md#comprobar-la-firma-de-la-imagen)); the daily
  ghcr cleanup keeps a signature with its image. `desplegar.sh` doesn't sign. Release when Gabriel asks: `gh workflow run publicar.yml -f notas="…"`, with a
  neutral public note. Runs of `publicar.yml` and `limpieza-ghcr.yml` share one concurrency group with `queue: max`, so a pending release waits instead of being replaced; a queued push build that finds its branch already moved on (beyond docs/`.md`) builds nothing and leaves it to the newer run, and a `:dev` build whose branch moved on that way while it was building keeps only its candidate image and leaves moving `:dev` to that run (docs/`.md`-only commits start no run, so `:dev` still moves; a Dependabot merge dispatches its own run). Both checks fetch with a forced refspec, so a rewritten `dev` is still compared, and a failed fetch builds and promotes anyway. Every push to `dev` (except docs/`.md`-only) and `solo_prueba=true` build `:dev` from dev's tip only (no tests). The long-lived branch `multitracker` (Gabriel's multi-tracker work, [the plan](PLAN.md); its PRs target it, `dev` is merged into it, never rebased) builds `:multitracker` the same way and can never publish a version; `auto` only sees the one merge of it into `dev`, not its PRs, so publish that merge with `escala=minor`. `ref=<commit|branch|tag>` publishes that commit's version instead (it must be in `dev`, or be the version commit of a `release/vX.Y.Z` being resumed; the version commit and tag go to `release/vX.Y.Z`, to merge into dev afterwards; neither `main` nor `:dev` moves). `scripts/desplegar.sh` is
  the local fallback (no Actions minutes, no tests, amd64 only: a version published with it leaves `:latest` without
  arm64, so prefer `publicar.yml`, which builds amd64 and arm64 via QEMU) and pushes in the same order; `--solo-prueba` pushes only
  `:dev`. It refuses a commit that is not in GitHub's `dev` (`--fuera-de-dev` to do it on purpose), and stops after `:<sha>` when `dev` has moved past the commit, since it can't tag it. The image copies `uploadrr/` from the same commit (`.dockerignore` keeps out its tests and any local
  `config.yaml` or cookies), so a feat/fix PR there counts towards a release like any other.
- Version manifest: the Diagnóstico card compares the commit in the image's `/app/build_info.json` (build arg `APP_COMMIT`; not an env variable, since
  recreating a container can copy the old ones) with `latest.json` in this repo's
  orphan branch `version` (never merge or delete it; until 1.4.0 it lived in `Kisnov/uploadrr-version`, now deleted, so those
  installs no longer see the notice); to test against another
  manifest, set `UPLOADRR_VERSION_MANIFEST_URL`. The app reads one
  static JSON with no token, instead of asking GHCR's registry API (anonymous tokens weren't issued).
  `desplegar.sh` publishes it after `docker push` via `scripts/publicar_version.py --repo`; don't edit it by
  hand, run that script. The file is public: keep `--notas` neutral.

## Image builds

- Image Python deps: `constraints.txt` pins the `web` extra and what it pulls (Uploadrr pins its own in its
  `requirements.txt`); the Dockerfile and CI install with `-c constraints.txt`. Raising a minimum in the `web` extra
  means updating the pin too (`test_imagen_docker.py` checks they agree); the header of `constraints.txt` says how.
- Uploadrr's state in the image: `/opt/Uploadrr/data` is real and refreshes with each image; only `config.yaml`,
  `cookies/` and `tmp` are symlinks, baked at build into `/config/Uploadrr`. The entrypoint just
  creates the targets, and seeds `config.yaml` from the image's example the first time. Nothing under
  `/opt/Uploadrr` is writable except `data/` (1777), so don't make the entrypoint create links there.
- Building on Windows: `.gitattributes` keeps text files LF, so a new checkout builds with `docker build .`. A checkout
  made before it is still CRLF, and a CRLF `docker-entrypoint.sh` fails with "no such file or directory": build
  from `git -c core.autocrlf=false archive HEAD`.
