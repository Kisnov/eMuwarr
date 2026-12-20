# eMuwarr

Self-hosted web app: FastAPI + SQLite backend (`emuwarez_uploadrr/`) and React + Vite + TypeScript frontend
(`frontend/`, served as static files). It syncs Radarr/Sonarr, cross-checks eMuwarez (UNIT3D tracker,
https://emu-warez.com) requests, renames to eMuwarez nomenclature, links files into an uploads folder and runs
the upload with Uploadrr (`uploadrr/`, copied into the image at `/opt/Uploadrr` and run as a subprocess). It
came in from `Kisnov/Uploadrr-EMU` with `git subtree add`, history kept; that repo is no longer where it changes.
`uploadrr/CLAUDE.md` has its own rules (only the trackers with a file in `uploadrr/data/trackers/` are maintained).

## Workflow

- Sole maintainer: Kisnov. Main repo `Kisnov/eMuwarr`. All work goes to `dev` (the default branch); `main` is
  always the last published version and only moves when `publicar.yml` (or `desplegar.sh`) fast-forwards it to the
  version commit: never commit or open a PR to `main`. It started as a private fork of
  Rovaal-code's project (abandoned; Alvaro gave permission to publish it under the GPL); the history was moved here
  without the fork link and with his commit e-mail replaced. The image moved with it to `ghcr.io/kisnov/emuwarr` (the old `emuwarez-uploadrr` package is retired).
- Docs-only changes and very simple fixes go straight to `dev` as a commit, no PR. Everything else: branch and
  PR. Group related changes: no PR per one-line fix. Open PRs as non-draft so CodeRabbit reviews them; its standing
  rules per path live in `.coderabbit.yaml`. Qodo (free tier) reviews each
  PR when it opens; it reads this file and `.pr_agent.toml`, which points it at `.coderabbit.yaml`. Its settings live in
  `.pr_agent.toml` and its dashboard; reply to its threads like CodeRabbit's. The same open-source engine also runs as
  `pr-agent.yml` on Gemini's free API tier (secret `GEMINI_API_KEY`; a non-Claude model on purpose): it reviews a PR
  to `dev` when it opens, not on each push, and Kisnov re-runs it with a `/review`, `/improve` or `/ask …` comment.
- The UI is Spanish by default (the users come from Spanish trackers) with an English translation, chosen per install
  in Ajustes (`ui_language`). A new UI string goes through `t()`/`tj()` (`frontend/src/i18n/`) with its English entry
  in `i18n/en/<area>.ts`, keyed by the Spanish text; `i18n.test.tsx` fails on a missing or unused entry. Text the
  backend sends to the UI does the same with `t()` from `emuwarez_uploadrr/i18n/` (a fixed catalog marked with `N_()`,
  entries in `i18n/en/<area>.py`, checked by `tests/test_i18n.py`); it is translated when written, so stored text
  keeps its language. Code that reads a message's text back (the batch brake's markers in `services/batches.py`,
  `registro._marca_torrent_subido`) must match it in English too. Server log lines and the CLI stay Spanish. The README
  and user docs are Spanish-first, and PR titles stay Spanish: `scripts/notas_release.py` turns them into the release
  notes. Everything else is moving to English (decided
  2026-12-03): new code, identifiers, comments, commit messages, PR bodies and internal docs are written in English.
  Existing Spanish names are renamed area by area, each in its own PR that changes no behaviour, never as a side change.
  Names that are stored or sent (tables and columns, settings keys, API routes, event names, the Uploadrr contract)
  keep their name unless a migration covers it. Conventional Commits with a one-line summary of the user-visible
  outcome (`fix: upload uses the uploads-folder link`).
- Merge PRs with squash (enabled 2026-12-18): the commit takes the PR title (Spanish, the one exception to English
  commit messages) with the PR's commits in its body, so `dev` has one commit per PR and `publicar.yml` counts its
  `feat:`/`fix:` prefix whatever the branch is called. Merging `multitracker` (or a `release/vX.Y.Z` branch) into `dev`
  stays a merge commit, so its history and the next merge of `dev` into it keep working.
- «What's new» pop-up (`services/novedades.py`, shown once after an update): at release add the new version's few highlights to its `CATALOGO` with their English entries in `i18n/en/novedades.py`; a version without entries shows nothing.
- Don't bump the version in a PR: `scripts/desplegar.sh --version` does it at release.
- Commit identity is whatever the environment sets up; AI attribution in commits or comments is fine.

## Saving review and CI budget

- Run the full backend suite locally only when code changed or a merge conflict was resolved. A clean merge of
  `dev` into a PR branch is left to CI.
- CodeRabbit's free OSS tier allows only a few reviews per hour (more as the repo gains stars), and every push to an
  open PR costs one. Fix real Major/Critical findings
  right away. A Minor, nitpick or trivial finding gets a reply on its thread (fix it or say why not), and its fix
  rides on the next push that is happening anyway, not on a push of its own.
- Don't fight CodeRabbit's auto-pause on busy branches: post `@coderabbitai review` (alone in the comment) only
  once the PR is otherwise ready (CI green, every thread answered).

## Verify

- One command: `scripts/verificar.sh --rapid` (~20 s: ruff `E9,F` on the app and Uploadrr, the i18n tests and the
  architecture guards below, `tsc` and the frontend i18n test) before every push; `--complet` runs everything CI runs
  (the suites below). `--rapid` skips a part whose tools aren't installed, `--complet` fails. Opt-in pre-push hook that
  runs `--rapid`: `git config core.hooksPath .githooks` (skip once with `git push --no-verify`). A new guard test goes
  into its `guardas` list.
- Backend: run the tests in Linux (hardlinks, mediainfo, mkvtoolnix), e.g. `python:3.15-slim` with
  `pip install -c constraints.txt -e ".[web,dev]"`, then `python -m pytest tests -q -p no:cacheprovider` (~5200 tests, ~7 min).
  On Windows, copy the tree into the container (`cp -r /src/. /w/`) rather than running on the bind mount.
- Uploadrr: from `uploadrr/`, `pip install -r requirements.txt pytest pytest-cov`, then
  `python -m pytest tests -q -p no:cacheprovider` (~720 tests; its `conftest.py` blocks network and subprocesses).
  The root `pytest` only collects `tests/` (`testpaths`), and the root ruff skips `uploadrr/`: its CI job checks
  `E9,F` on `src/` and `upload.py`, and only `E9,F63,F7,F82` on its tests (fixtures as arguments trip `F811`).
- Frontend: `cd frontend && npm ci && npx tsc --noEmit && npm run lint && npx vitest run && npx vite build`.
- Architecture guards: `test_una_sola_puerta_a_settings.py` (settings only through `services/settings.py`
  or `database.py`; `services/` never imports from `web/`), `test_web_no_habla_sql.py`,
  `test_copias_frontend.py` (frontend copies of backend constants must match), `test_dependencia_legacy.py`
  (`legacy.py` stays deleted).
- `test_media_info_congelado.py` compares the mediainfo report against
  `tests/fixtures/mediainfo_informe_esperado.json`. For an intended change, regenerate it with
  `python -m tests.test_media_info_congelado --regenerar` and review the JSON diff.
- CI (`.github/workflows/ci.yml`) runs pytest, ruff (`--select E9,F`: syntax errors and pyflakes, so no unused imports or variables),
  the Uploadrr suite (job `uploadrr`) and the frontend checks on every PR, and from
  `publicar.yml` before a release; it uploads coverage, test results and the frontend bundle size to Codecov
  (`codecov.yml`: the changed `emuwarez_uploadrr/` lines of a PR need 70 % coverage or `codecov/patch` fails; for
  `uploadrr/` it is informational, but its job fails below 55 % total, without the inherited code its `pyproject.toml` omits; the frontend is not measured; the total is informational;
  needs the `CODECOV_TOKEN` secret). On pushes to `dev` CI runs the backend only; `bundle.yml`
  builds the frontend on every push to `dev` (~40 s), even one that doesn't touch `frontend/`: Codecov compares a PR with
  dev's tip when it was opened, and without a size there it reports a +100% bundle.
- `imagen-pr.yml` builds `ghcr.io/kisnov/emuwarr:pr-<n>` (amd64) only for PRs from this repo's branches that carry the `imagen` label (add it when a change must be tried on the NAS before merging, e.g. a migration that rewrites data; everything else is tried on `:dev`), and deletes it when the PR closes or loses the label; `limpieza-ghcr.yml` (daily) deletes untagged versions after 2 days and leftover `:pr-<n>` after 14; `etiquetas.yml` labels
  each PR by its title's Conventional Commits prefix, or its branch prefix when the title has none (on `pull_request`: GitHub blocks `pull_request_target` on public repos) and `scripts/notas_release.py` writes the release notes: sections with emojis by PR-title prefix (`feat:`, `fix:`…), no `by @author` unless the PR is from someone else; `.github/release.yml` only excludes labels.
- `descargas.yml` (daily) writes the README's downloads badge, `descargas.json`, to the orphan branch `insignias` (never
  merge or delete it): `scripts/descargas_imagen.py` adds up the downloads of every published version (`X.Y.Z`
  tag) from the package's versions page, since GHCR counts per version and has no API for it; the package's own total
  also counts `:dev`/`:pr-<n>` and can drop when `limpieza-ghcr.yml` deletes them.
- `herramientas.yml` (weekly) runs `scripts/actualizar_herramientas.py`: mkbrr, go-bdinfo and oxipng are `ARG`s in the Dockerfile that Dependabot doesn't see, so it opens a PR to `dev` (branch `chore/herramientas-imagen`) when a version has been out 7 days (oxipng's sha256 come from the release's asset digests). With `github.token` that PR doesn't start CI or the `:pr-<n>` image: close and reopen it. ffmpeg, mediainfo and mkvtoolnix come from Debian's apt, unpinned.
- `zizmor.yml` audits the workflows and `dependabot.yml` when `.github/` changes; run `zizmor --gh-token "$(gh auth token)" .` locally (without a token it skips online audits) before pushing a workflow edit.

## Not obvious

- Audio languages: `und`/empty (and `mis`/`mul`) is missing data. In an MKV it blocks the upload until the real language
  is set in «Ver pistas» (`upload_checks` «idioma_audio», and the prepared file in `upload_queue._populate_ready`); in
  another container the app can't tag it, so an MP4/AVI/TS… only warns to convert it to MKV and an ISO passes. `zxx` is a
  deliberate «no dialogue» tag, valid on every tracker and left out of the release name. Never group the two
  (`emu_format._SIN_IDIOMA` vs `SIN_DIALOGO`).
- Push events: call `events.publish` from the one place that writes the data, not from its callers; it
  must never raise. The server stays a single process (no extra uvicorn workers): the event bus is in memory.
  A new `setInterval` in the frontend fails `test_no_han_aparecido_sondeos_nuevos` unless it is listed in
  `SONDEOS_ESPERADOS` or `RELOJES`: push from the server instead of polling. It only sees `setInterval(`, so a
  poll built from chained `setTimeout` calls has to be listed by hand too.
- CI on a PR that only touches `frontend/`, `docs/` or `.md` runs just the test files that contain the word
  `frontend` (`grep -l frontend tests/test_*.py`). A test that reads frontend files must name `frontend` in its own file.

- Migrations: bump `SCHEMA_VERSION` in `database.py` and add a `_migrate_*` call at the end of the cascade in
  `init_db`; new columns go through `_anadir_columna`, which only stays quiet when the column is already there. The
  cascade is not one transaction and the version is stored at the end, so a pass that fails halfway runs again from the
  top: every migration must be safe to run twice, and one that rewrites data runs only when `desde` crosses its schema.
  `preparar_base()` runs it once at startup (lifespan and `web serve`): it copies the DB to
  `backups/pre-migracion-*.db` first (not started without room for it; the bell then says the update had no copy) and
  refuses a DB left by a newer version (`BaseMasNuevaError`); after that
  `init_db` returns at once for that file. A restore migrates the restored DB itself, and a lock keeps the cascade to
  one thread at a time. Where nobody called
  `preparar_base` (tests, scripts) `init_db` still checks the stored version. Open the DB with `db()` (commits,
  rolls back, closes) or the `get_db` dependency; a DB failure in a request is a 503, never a 401.
- SQLite settings live in `connect()`: WAL, `synchronous = NORMAL`, a 64 MB `journal_size_limit` and `secure_delete = FAST`
  (the image's Debian `libsqlite3` is built with `SECURE_DELETE`, which zero-fills every freed page into the WAL). Never
  hold a write transaction across a network call: commit first (`tmdb_titles._resolve_title` does).
- Upload pipeline: `upload_queue._run_queued_job` → `upload_folder` links the files into
  `UPLOADRR_UPLOADS_DIR` (default `/config/Uploadrr/uploads`) → `upload_execution.start_upload_job` →
  Uploadrr subprocess. Uploadrr hands that same folder to qBittorrent as the save path, so qBittorrent
  must see it at the same path. `_enlazar` hardlinks and falls back to a symlink across filesystems; keep the
  folder on the media's filesystem (e.g. under `/data`): a symlink only seeds if qBittorrent resolves its target.
- Contract with Uploadrr, change both sides in the same PR: argv in `services/uploadrr_contract.py` (`--variante` only for a non-plain category of
  `services/tracker_rules.py`, never for eMuwarez; below 720p it
  adds `-avbc`, and Uploadrr puts its `AVISO_BAJA_CALIDAD` notice at the top of the description; a job's own
  description (`upload_jobs.descripcion`, typed in the Resumen) goes as `-df config_uploadrr/<job>-descripcion.txt`,
  written before launch and deleted with the job's config; a trailer pasted there (`upload_jobs.trailer`, the YouTube id) goes as `--youtube=<id>` (with `=`: an id
  can start with `-`) and wins over TMDb's; an anime TMDb has none for takes AniList's (`AniListHandler.trailer`, by MAL id); «Subir igualmente» (a retry of a job that failed as `duplicado`,
  whose `candidatos` are kept in `upload_jobs.duplicados_json`) sets `subir_igualmente` and launches with `-sdc`;
  `test_contrato_uploadrr_real.py` parses the app's argv with the real `uploadrr/src/args.py`);
  `config.yaml` keys set by `upload_execution/config.py` with `uploadrr_config.py` / `uploadrr_yaml.py` (among them the stock signature image, replaced by the current one, `AUTO.keep_quiet`, `SCREENS.use_oxipng`/`oxipng_level`, `DEFAULT.always_anon`
  and `TRACKERS.<X>.anon`, all `false`: only the `-a` flag makes an upload anonymous; NOBS/MNV also get `api_key`), on top of the user's
  `config.yaml`, go into the job's own file,
  `config_uploadrr/<job>.yaml` next to the DB (`<job>-reenvio.yaml` for «Reenviar a qBittorrent»; dir 0700, file 0600 via `O_EXCL`,
  deleted after the process, swept at startup, never in a backup), passed as `--config <absolute path>` (global, like `--eventos`),
  and the user's files are never written (`test_config_uploadrr_por_subida.py` has the golden files). The checkout must have
  `"config": true` in its `contrato_eventos.json`; an older `uploadrr.path` fails the job with a clear error (`sin_config_por_subida`),
  and so does one that doesn't say it reads tracker files the way this app expects (`"tracker_files"` in that contract equal to
  `uploadrr_events.TRACKER_FILES_READER`, raised on both sides whenever Uploadrr does something else with a file). Each launch also
  gets every tracker file as the app read it at start, in a folder of its own beside the config (`config_uploadrr/<job>-trackers/`,
  0700, deleted and swept with it; `prepare_tracker_files`), passed as `--tracker-files <absolute folder>` (global): Uploadrr then
  reads no tracker file from its own `data/trackers`.
  At startup `migrar_config_bak` turns the `config.yaml.bak` older versions left into `config.yaml` once (it was the real
  config) and moves it aside as `config.yaml.migrado`;
  progress and result parsing in `uploadrr_progress.py` / `upload_result_parser.py` match its output lines
  verbatim, but they are now the fallback (one version, then they go): when the checkout has `contrato_eventos.json` (version 1) the
  app launches with `--eventos <absolute path>` (a global flag, after the media path; the file is `eventos_uploadrr/<job>.jsonl`
  next to the DB, emptied before launch and deleted at the end) and `services/uploadrr_events.py` follows that JSON Lines file.
  Once an `inicio` event is read, events decide phases, steps, `torrent_subido`, the result and the qBittorrent outcome, and stdout
  is only logged; the exit code must agree (no `resultado`, `ok:false`, or exit ≠ 0 with `ok:true` are all failed jobs;
  `subido`, when present, is kept and authoritative). `fase` `envio` (`empieza` right before the upload POST, `hecha` once the
  tracker answered) sets and clears `upload_jobs.post_iniciado_at`: a job that ends with it and no `torrent_subido` has an
  uncertain result (`comun.resultado_incierto`), its retry and a new queued upload of that item to that tracker
  (`queue_upload_for_item` answers `status` "incierta"; a batch skips it) need `confirmar_incierta`, and Cancelar waits `ESPERA_ENVIO` s
  for the answer first. Without `inicio` (old Uploadrr, unwritable path) the text path runs
  unchanged. The schema copy is `tests/fixtures/contrato_eventos.json`, with the golden `.jsonl` beside the `.txt` ones;
  `test_transcripcion_dorada_uploadrr.py` compares both with the originals in `uploadrr/` (those rule). Uploadrr exits 0 only if something was uploaded (any other code is a failed job), and after
  a successful upload prints `Torrent URL: …`. Resuming: Uploadrr prints `Step done: screenshots` / `Step done: torrent` (plain `print`) and
  the app stores them (`upload_jobs.pasos_uploadrr_json`, with `Torrent URL:` as `tracker`); a retry that reuses the
  previous job's prepared files, when that job itself launched Uploadrr, sets `reanuda_uploadrr` and launches with `--resume` (`upload_steps.py`). Without
  `--resume`, Uploadrr wipes its `tmp/<name>` first, so a re-prepared file never meets a stale `BASE.torrent`.
  One job per tracker: `-tk` comes from `upload_jobs.tracker` (its file's `tracker`, the `uploadrr` field of `services/trackers.py`; `-avbc` only for EMU).
  A tracker with Uploadrr's naming gets the name's group as `-g <tag>` or `-g0` (`tracker_rules.uploadrr_group`: the stock
  `EMUWAREZ` tag on a file that doesn't carry it goes without one), stored as `tag` when the job gets ready.
  `-a`/`-pr` come from the group's marks in that tracker (`tracker_options.py`: eMuwarez's are `upload.tags_*`, another
  tracker's `<prefijo>.tags_*`, which follow eMuwarez's until saved). A
  job for the same item waits for an earlier live one of any tracker (`upload_queue._esperar_a_la_anterior`: they share the
  uploads-folder file and `tmp/<name>`), then reuses a completed other-tracker job's preparation and launches with `--resume`.
  The nightly maintenance deletes a `tmp/<name>` nobody touched for `mantenimiento.dias_tmp` days (7) unless its job is
  running; `--resume` and `--solo-cliente` then start from nothing and regenerate it, except that a job reusing another
  tracker's preparation whose `BASE.torrent` is gone or not reusable (no `torrent` step in its meta.json) launches with `--base-desde` (`consultas.base_desde_para`): one `QBIT:<hash>` per torrent qBittorrent seeds whole
  with that file (`seeding_qbit.content_infohashes`), then `<TK>:<id>` for every completed upload of it to another tracker;
  Uploadrr builds it from the first that works (same pieces; `base_no_coincide` / `base_sin_torrent` otherwise), so a tracker that is down doesn't block it.
  The screenshots survive that too: at the end of every job the app stores the hosted URLs of its `image_list` and the
  file's fingerprint as `upload_artifacts` (`captura`, `huella_capturas`; `upload_execution/capturas_alojadas.py`), and
  such a job whose `tmp/<name>` is gone gets them back in a fresh `meta.json` before launch (Uploadrr skips entries
  that already have a URL), only for the same fingerprint and hosts in the target's `Tracker.hosts_imagen` (a copy of
  its `allowed_imghosts`, empty = any); otherwise Uploadrr makes them again.
  «Subir también a…» (`services/also_upload.py`) creates those jobs for a completed upload to any tracker, to any other
  with a key, never its own (`copia_de_job_id`: same file and name or fail, no fingerprints needed for old uploads; a copy
  to eMuwarez gets its language rule at enqueue, since it skips the wizard) after checking qBittorrent has that torrent
  at 100 % with the uploads-folder file as `content_path` (`seeding_qbit.completo_en_qbit`). An upload made outside eMuwarr
  enters it from the «Subidas hechas fuera» report (`external_uploads.also_upload`) as a completed row with
  `adoptada_qbit_hash` whose `prepared_path` is qBittorrent's content wherever it is (inside `allowed_roots`), used in place, with the library's
  fingerprints (`upload_queue.library_fingerprints`; a movie seeded as a folder of its own isn't offered yet); its copies take their
  base only from that torrent (`QBIT:<adoptada_qbit_hash>`) or the tracker .torrent of an upload of that file, and keep the report's duplicate checks
  (`external_uploads.already_yours_on`); a copy of it (or of a copy of it) to
  eMuwarez takes eMuwarez's nomenclature instead of its name (`_titulo_de_la_copia`).
  «Reenviar a qBittorrent» (`upload_execution/reenvio_qbit.py`) launches the same argv plus `--resume --solo-cliente <id>`:
  Uploadrr only re-adds that torrent of the `-tk` tracker to qBittorrent, exits 0 only if it was added and never prints `Torrent URL:`.
  After a normal upload, a `cliente` event with reason `faltan_ficheros`/`error_ficheros` (qBittorrent took it but can't read
  the files; `ruta` says where it looks) fails the `qbittorrent_add` phase with `comun.mensaje_qbit_fallo`; the upload itself stays completed.
  eMuwarez hides every new upload until a moderator approves it (up to a day): `/api/torrents/<id>` is a 404 and the
  `uploader=` search leaves it out, so `my_torrents.pending_moderation` flags a completed, non-anonymous upload
  missing from a later «Tus subidas» read, without asking the tracker anything else.
  The 30-calls-a-minute eMuwarez budget is shared by the server, the CLI and every Uploadrr: `_lanzar_uploadrr` sets
  `LIMITADOR_DIR` (`CONFIG_DIR/limitador`), and `integrations/limitador_compartido.py` and `uploadrr/src/utils/limitador.py`
  must stay byte-identical (`test_limitador_compartido.py`); without `fcntl` or a usable directory each process counts alone
  in memory (Uploadrr with at most `CAPACIDAD_SIN_FICHERO` a minute, both within the tracker's reported limit), and that
  goes into the file once it works again.
  Each tracker counts in its own file (`tracker` = its Uploadrr name: `emu.cliente(..., tracker="NOBS")`). UNIT3D counts
  per user, not per key, and Prowlarr, autobrr or a second eMuwarr spend the same budget: every answer's
  `X-RateLimit-Limit`/`-Remaining` goes to `limitador_compartido.sincronizar` (`apuntar_cuota` in `cliente_unit3d`), which
  adds marks until the file counts what the tracker counts and lowers the capacity to the tracker's limit minus `MARGEN`.
  Long walks stay at 15 a minute (`RESERVA`), and a 429 pause is always waited out, even past `ESPERA_MAXIMA_SUBIDA`.
- Adding a UNIT3D tracker: its file `uploadrr/data/trackers/<X>.json` (version 2, checked whole by
  `services/tracker_definition.py`, which refuses a key it doesn't know): `site` (id, name, url, `order`, `ids_checked`),
  `rules` (`language` emu/spanish/english/latin plus `accepts_catalan`/`latino_category`, read by
  `services/tracker_rules.py`; `banned_groups`, `movies_only` and `min_resolution`, checked first by `rules_for_upload`;
  `prefers_1080`/`prefers_1080_series`, read by the duplicate rule),
  `naming` (`emu`: eMuwarez's name as `-mt`; `uploadrr`: no `-mt`, so Uploadrr names it, the way `format`/`replace` say),
  `image_hosts`, `upload` (`torrent_comment`), `type_by_codec` and its ids
  (read from its `/torrents/create` form, never guessed; a row in `docs/trackers-ids.md`). `services/trackers.py` builds
  `TRACKERS` from those files at import (a bad file stops the app with the reason), and Uploadrr its class
  (`src/trackers/unit3d_tabla.py`, one generic class; `uploadrr/src/utils/tracker_definition.py` is a byte-identical copy
  of the app's module), so a tracker has no code of its own on either side. The app reads the `uploadrr/data/trackers`
  next to its package (the image carries that copy too) and no other folder, and doesn't start without it: the address a
  tracker's key is sent to comes from these files. Uploadrr works from those same bytes: every launch hands it a copy of
  all the files the app read when it started (`--tracker-files`, `prepare_tracker_files`; `trackers.files_as_read`: a
  `--base-desde` source is another tracker), whatever its checkout has, and Uploadrr itself uploads to no tracker whose file
  says `ids_checked` false (`loads.load_trackers`; a .torrent already there can still be taken). It still needs its logo in
  `frontend/src/assets/trackers/<id>.png` (`tests/test_complete_trackers.py`). Everything else follows: its key in Settings (`ajustes_registro` generates it; GET `/settings` lists
  `other_trackers`, PUT takes `tracker_api_keys`), its id labels (`emu._etiquetas_de`), its series categories (labels whose
  tokens are all `tv*`) and its rate limit (`rules.requests_per_minute`, otherwise `limitador_compartido.DEFAULT_CAPACITY`). The
  English rule needs `library_items.original_language` (from Radarr/Sonarr; NULL, so blocked, until the next sync).
- The catalog sync (`services/emu_catalog.py`, button, daily «only new» task that also rereads `INCREMENTAL_EXTRA_PAGES` pages for late-approved uploads, monthly full task; a new task in `WAIT_FIRST_INTERVAL` waits its interval for its first run) reads eMuwarez and then, one after
  another, every other tracker with a key into `emu_catalog` under its `tracker`, each with its own key and API budget.
  One 1/hour and 1/day throttle covers the whole run; another tracker's failure goes to `error_otros` and doesn't undo
  eMuwarez's. `library_items.emu_in_catalog`/`emu_aportes` stay eMuwarez's; «is it on X» is
  `filas_del_catalogo(..., tracker)` / `get_item_comparison(..., tracker)` (`?tracker=` on
  `/library/{id}/emu-comparison`; `/library/emu-comparisons?ids=…` for several, with one conclusion for all), used by
  the wizard's «En <tracker> ya hay» panels, the batch Resumen (a tracker that already has it is skipped for that
  one: `omitir`), «Subir también a…» and the library detail card. The duplicate/trump rule lives only in
  `emu_catalog.conclusion_duplicados` (each available comparison carries its `conclusion`: level, class, sentence,
  `ya_lo_tiene`); the frontend only shows it. It counts quality (`veredicto`) and audio (`aporta_audio`: Spanish no
  torrent has is an improvement even at equal or worse quality), and only against torrents of your resolution: another
  resolution lives beside yours (`otra_resolucion`, 1080i counting as 1080p; level `otra-resolucion` when there is nothing else), except one of
  1080 (not 2160p) against your copy below 1080 where the tracker takes that only without a 1080p (`Tracker.prefers_1080`,
  Milnueve; `prefers_1080_series` for seasons and episodes only, N.O.B.S).
  `emu_aportes` comes from it too (`_aportes`, at each catalog or library sync): non-empty only when the conclusion is a
  trump, a higher resolution or Spanish among other resolutions (or, for a season eMuwarez only has as loose
  episodes, when you have them all: the pack), so «Aportas», the Panel and requests agree with the card.
- One UNIT3D client: every eMuwarez request, the app's (`emu.cliente`) and Uploadrr's (`Unit3d._cliente`), goes through
  `integrations/cliente_unit3d.py`. It builds URL and headers (`User-Agent: emuwarr/<version>`; `_lanzar_uploadrr` passes the
  version as `EMUWARR_VERSION`), sends the key only to the tracker's own origin and takes a slot in the limiter first. The key goes
  as `Authorization: Bearer` (the next UNIT3D only takes that); a 401/403 is retried once, with another slot, as `?api_token=`,
  unless it is a proxy's anti-bot challenge page (`tipo_de_respuesta`): the key can't get past it, and `emu.mensaje_de_rechazo`
  says so instead of blaming the key (401 key, 403 JSON permission or ratio, 403 HTML network block). A key rejected
  both ways (JSON 401) is remembered in memory (`emu.clave_rechazada`): long walks (catalog, requests, «Tus subidas»)
  fail without asking and the hourly profile read skips it, until a call with it works (the connection test,
  «Actualizar»), the key changes or the app restarts. A full walk whose first `meta` already says it has more than
  `max_pages` pages stops there; a requests sync that hit a 429 keeps its hour, and «Forzar» still waits 15 min.
  `uploadrr/src/utils/cliente_unit3d.py` is a byte-identical copy (`test_cliente_unit3d.py`; stdlib only, Python 3.9).
- TMDb keys travel in the URL query, and so do eMuwarez's on that retry. Never log or return a raw URL: use
  `integrations.base.url_sin_claves`.
- Image: `ghcr.io/kisnov/emuwarr`, built only when a version is published. `publicar.yml` ("Publicar
  versión": only by hand, never on a schedule) runs
  the full CI on dev's tip, bumps `__version__` (`auto`: minor if any `feat/` PR, else patch), pushes that commit to `dev`, fast-forwards
  `main` to it and pushes `vX.Y.Z` (all atomic), builds `:X.Y.Z`, `:<sha>`, `:latest` and `:dev`, publishes the manifest
  and creates the GitHub release with the PRs merged since the previous tag; after a failure, "Re-run failed jobs" (or a new run on the already tagged version commit) completes that same version. Release when Gabriel asks: `gh workflow run publicar.yml -f notas="…"`, with a
  neutral public note. Every push to `dev` (except docs/`.md`-only) and `solo_prueba=true` build `:dev` from dev's tip only (no tests). The long-lived branch `multitracker` (Gabriel's multi-tracker work, `docs/PLAN.md`; its PRs target it, `dev` is merged into it, never rebased) builds `:multitracker` the same way and can never publish a version; `auto` only sees the one merge of it into `dev`, not its PRs, so publish that merge with `escala=minor`. `ref=<commit|branch|tag>` publishes that commit's version instead (no tests; the version commit and tag go to `release/vX.Y.Z`, to merge into dev afterwards; neither `main` nor `:dev` moves). `scripts/desplegar.sh` is
  the local fallback (no Actions minutes, no tests, amd64 only: a version published with it leaves `:latest` without
  arm64, so prefer `publicar.yml`, which builds amd64 and arm64 via QEMU) and pushes in the same order; `--solo-prueba` pushes only
  `:dev`. It refuses a commit that is not in GitHub's `dev` (`--fuera-de-dev` to do it on purpose). The image copies `uploadrr/` from the same commit (`.dockerignore` keeps out its tests and any local
  `config.yaml` or cookies), so a feat/fix PR there counts towards a release like any other.
- Version manifest: the Diagnóstico card compares the image's `APP_COMMIT` with `latest.json` in this repo's
  orphan branch `version` (never merge or delete it; until 1.4.0 it lived in `Kisnov/uploadrr-version`, now deleted, so those
  installs no longer see the notice); to test against another
  manifest, set `UPLOADRR_VERSION_MANIFEST_URL`. The app reads one
  static JSON with no token, instead of asking GHCR's registry API (anonymous tokens weren't issued).
  `desplegar.sh` publishes it after `docker push` via `scripts/publicar_version.py --repo`; don't edit it by
  hand, run that script. The file is public: keep `--notas` neutral.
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

## Scale to expect

- Libraries hold thousands of films and episodes. A batch can be 31 seasons with hundreds of files, and an anime
  pack can have 1,000+ episodes. Nothing may work only for small libraries: no unbounded queries returned whole to
  the frontend, no N+1 reads, and long lists are virtualised (`RejillaVirtual`).
- Media sits on a home NAS, often on spinning disks and a small CPU. Reading a file (MediaInfo, ffprobe, hashing) is
  the slow part: read it once and cache it, never on a page load, and bound concurrency (`A_LA_VEZ` in
  `useComprobaciones.ts` is 3).
- Every tracker allows 30 API calls a minute per user, shared with Prowlarr, autobrr and the like. A feature that would
  call once per item must use the catalog (`emu_catalog`) or batch.
- Long jobs (syncs, batches, uploads) show progress, log start/end/failure, and are safe to resume or run twice.

## Done means

Before calling a change done:

- Every field the frontend sends exists in the backend's request model, and the response has the exact shape and
  names the frontend reads. Check both sides; don't assume.
- New UI text goes through `t()`/`tj()` with its English entry, and new backend text through `t()`/`N_()` with its own.
- Data written in one place publishes its push event from that place (no new polling).
- Settings go only through `services/settings.py`.
- New behaviour has a test that would fail if it broke, and the smallest relevant checks from Verify ran. Say in the PR
  which were skipped and why.
- A UI change was looked at at 390, 1440 and 2460 px wide (a table that looked fine at 1440 came out empty at 2460).
- A `docs/PLAN.md` point it closes is deleted in the same change.

## Mistakes agents keep making here

- An i18n key without its English entry, or an English entry left unused (`test_i18n.py`, `i18n.test.tsx`). Two
  i18n PRs merged in a row can collide on one key: merge `dev` and rerun those tests before merging the second.
- Treating `zxx` like `und`, or translating text the code later reads back (the batch brake's markers).
- Two branches bumping `SCHEMA_VERSION` to the same number: git shows no conflict on that line, only in the
  cascade. A migration that isn't safe to run twice.
- Holding an SQLite write transaction across a network call; logging or returning a raw URL with a key in it
  (`url_sin_claves`).
- Changing one side of the Uploadrr contract, or one of the byte-identical copies (`limitador_compartido.py`,
  `cliente_unit3d.py`, `tracker_definition.py`), but not the other.
- A new `setInterval` instead of a push event; raw `vh`/`dvh` in CSS (use `calc(var(--vh100) * …)`).
- `services/` importing from `web/`, SQL in `web/`, a setting read outside `services/settings.py`.
- A tracker's rule or id written in code instead of its tracker file (`uploadrr/data/trackers/<X>.json`).
- A real upload group or release name from the maintainer in tests, fixtures, docs or PRs: use `GRUPO`.
- Resolving a CodeRabbit thread yourself, or pushing a nit fix on its own (it costs a review).

## Plan

What is still pending (to decide, to test on the NAS) lives in `docs/PLAN.md`; what is done lives in the commit
history and the PRs, so delete an item from the plan when it is finished. Read it before starting plan work and
update it in the same PR that closes a point. The older detailed review notes are in `tmp/analisi/` (gitignored, on
Gabriel's PC only).
