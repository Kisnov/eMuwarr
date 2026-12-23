---
name: emuwarr-verify
description: Run eMuwarr's checks (verificar.sh, ruff, backend pytest, frontend, uploadrr/ suite) picked by the changed paths, on Linux or Windows with Docker. Use before pushing or when asked to verify or test.
---
# Verify eMuwarr

Run against the checkout you changed (on a shared clone, a worktree, never a branch switch). AGENTS.md's "Verify"
section is the source; this is the order to run it in.

## 0. Quick check before every push
`scripts/verificar.sh --rapid` (under a minute): ruff `E9,F` on the app and Uploadrr, the i18n tests, the architecture
guards, `tsc` and the frontend i18n test. It skips a part whose tools aren't installed. `scripts/verificar.sh --complet`
runs everything CI runs and fails on a missing tool. Opt-in pre-push hook: `git config core.hooksPath .githooks`.
A new guard test goes into the script's `guardas` list.

## 1. Pick the suites from the diff
`git diff --name-only origin/dev...HEAD`:
- `emuwarez_uploadrr/`, `tests/`, `pyproject.toml`, `constraints.txt` -> full backend suite.
- `frontend/` only -> frontend checks + `grep -l frontend tests/test_*.py` (what CI runs for such a PR).
- A page, the wizard, the queue or what they call -> also the browser journeys (`tests/browser`, ~30 s).
- `uploadrr/` -> Uploadrr suite, plus the backend tests that read it (`test_contrato_uploadrr_real.py`,
  `test_transcripcion_dorada_uploadrr.py`, `test_limitador_compartido.py`, `test_cliente_unit3d.py`).
- `.github/` -> `zizmor --gh-token "$(gh auth token)" .` (without a token it skips online audits).
- docs/`.md` only -> nothing.
- A clean merge of `dev` into the branch -> nothing, leave it to CI. While fixing failures, rerun only the failing tests.

## 2. Commands
**Ruff** (in `--rapid`; CI pins `ruff==0.17.3`): `python -m ruff check --select E9,F .` (all of `F`: a loop variable `t`
shadowing `t()` is F402). For `uploadrr/`, from that folder: `ruff check --select E9,F src upload.py` and
`ruff check --select E9,F63,F7,F82 tests`.

**Backend** (~4 min on 4 cores, run it in the background). Needs Linux with mediainfo, ffmpeg and mkvtoolnix:
`pip install -c constraints.txt -e ".[web,dev]" && python -m pytest tests -q -n logical -p no:cacheprovider`.
- Some containers have `httpx2` (pulled by other tools), which CI lacks; Starlette's TestClient prefers it, so a
  failure only seen there may be that.
- On Windows, in Docker (`python:3.15-slim` + those apt packages), with `MSYS_NO_PATHCONV=1` in Git Bash:
  `docker run --rm -v "<checkout>:/src:ro" <image> bash -c 'cp -r /src/. /w/ && cd /w && find . -name "*.sh" -not -path "./frontend/node_modules/*" -exec sed -i "s/\r$//" {} + && pip install -q -c constraints.txt -e ".[web,dev]" && python -m pytest tests -q -n logical -p no:cacheprovider'`.
  Copy the tree, never run on the bind mount (hardlink tests fail there). The `sed` strips CRLF from `*.sh`, else
  `test_desplegar.py` fails only locally.

**Frontend**: `cd frontend && npm ci && npx tsc --noEmit && npm run lint && npx vitest run && npx vite build`
(on Windows the same inside `node:26-alpine`, with the copy trick). If `npm ci` says the lock is out of sync:
`npm install`, then `git checkout frontend/package-lock.json`.

**Uploadrr**: from `uploadrr/`, `pip install -r requirements.txt pytest pytest-cov pytest-xdist && python -m pytest tests -q -n logical -p no:cacheprovider`
(~1 min). Its `conftest.py` blocks network and subprocesses: mock `asyncio.create_subprocess_exec`.

**Browser journeys** (needs Chrome): `pip install -c constraints.txt -e ".[web,dev,browser]"`, build the frontend, then
`python -m pytest tests/browser -q -n logical -p no:cacheprovider`. A failure prints what was on the page. CI runs them
on every PR (job `browser`).

Keep local images on CI's versions: Python 3.15, Node 26.

## 3. Known special cases
- `test_media_info_congelado.py` after an intended change: `python -m tests.test_media_info_congelado --regenerar`,
  then review the JSON diff.
- Coverage: CI's backend job fails below 78 % total (`--cov-fail-under=78`); `codecov/patch` fails below 70 % on changed
  `emuwarez_uploadrr/` lines; the `uploadrr` job fails below 55 %. A new module needs its own tests.
- Known flaky: `SettingsPage.test.tsx` narrow-screen focus test. In CI, re-run failed jobs once before digging.
- A UI change is also looked at at 390, 1440 and 2460 px wide.

## 4. Report
Each command and its last lines (passed/failed counts), and which checks were skipped and why (the PR says so too).
