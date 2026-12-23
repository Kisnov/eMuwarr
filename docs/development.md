# Developing eMuwarr

Paths are relative to the repository root. App module paths start in `emuwarez_uploadrr/`.

Self-hosted web app: FastAPI + SQLite backend (`emuwarez_uploadrr/`) and React + Vite + TypeScript frontend
(`frontend/`, served as static files). It syncs Radarr/Sonarr, cross-checks eMuwarez (UNIT3D tracker,
https://emu-warez.com) requests, renames to eMuwarez nomenclature, links files into an uploads folder and runs
the upload with Uploadrr (`uploadrr/`, copied into the image at `/opt/Uploadrr` and run as a subprocess). It
came in from `Kisnov/Uploadrr-EMU` with `git subtree add`, history kept; that repo is no longer where it changes.

## Repository and reviews

- Sole maintainer: Kisnov. Main repo `Kisnov/eMuwarr`. All work goes to `dev` (the default branch); `main` is
  always the last published version and only moves when `publicar.yml` (or `desplegar.sh`) fast-forwards it to the
  version commit: never commit or open a PR to `main`. It started as a private fork of
  Rovaal-code's project (abandoned; Alvaro gave permission to publish it under the GPL); the history was moved here
  without the fork link and with his commit e-mail replaced. The image moved with it to `ghcr.io/kisnov/emuwarr` (the old `emuwarez-uploadrr` package is retired).
- Docs-only changes and very simple fixes go straight to `dev` as a commit, no PR. Everything else: branch and
  PR. Group related changes: no PR per one-line fix. Open PRs as non-draft so CodeRabbit reviews them; its standing
  rules per path live in `.coderabbit.yaml`. Qodo (free tier) reviews each
  PR when it opens; it reads the repository instructions and `.pr_agent.toml`, which points it at `.coderabbit.yaml`. Its settings live in
  `.pr_agent.toml` and its dashboard; reply to its threads like CodeRabbit's. The same open-source engine also runs as
  `pr-agent.yml` on Gemini's free API tier (secret `GEMINI_API_KEY`; a non-Claude model on purpose): it reviews a PR
  to `dev` when it opens, not on each push, and Kisnov re-runs it with a `/review`, `/improve` or `/ask …` comment.

- Merge PRs with squash (enabled 2026-12-18): the commit takes the PR title (Spanish, the one exception to English
  commit messages) with the PR's commits in its body, so `dev` has one commit per PR and `publicar.yml` counts its
  `feat:`/`fix:` prefix whatever the branch is called. Merging `multitracker` (or a `release/vX.Y.Z` branch) into `dev`
  stays a merge commit, so its history and the next merge of `dev` into it keep working.
- «What's new» pop-up (`services/novedades.py`, shown once after an update): at release add the new version's few highlights to its `CATALOGO` with their English and Catalan entries in `i18n/en/novedades.py` and `i18n/ca/novedades.py`; a version without entries shows nothing.
- Don't bump the version in a PR: `scripts/desplegar.sh --version` does it at release.
- Commit identity is whatever the environment sets up; AI attribution in commits or comments is fine.

- CodeRabbit's free OSS tier allows only a few reviews per hour (more as the repo gains stars), and every push to an
  open PR costs one. Fix real Major/Critical findings
  right away. A Minor, nitpick or trivial finding gets a reply on its thread (fix it or say why not), and its fix
  rides on the next push that is happening anyway, not on a push of its own.
- Don't fight CodeRabbit's auto-pause on busy branches: post `@coderabbitai review` (alone in the comment) only
  once the PR is otherwise ready (CI green, every thread answered).

## Languages and translations

- The UI is Spanish by default (the users come from Spanish trackers) with English and Catalan translations, chosen
  per install in Ajustes (`ui_language`: `es`, `en`, `ca`). A new UI string goes through `t()`/`tj()`
  (`frontend/src/i18n/`) with its English entry in `i18n/en/<area>.ts` and its Catalan one in `i18n/ca/<area>.ts`,
  both keyed by the Spanish text; `i18n.test.tsx` fails on a missing or unused entry, and on a `ca/` area whose keys
  differ from `en/`. Text the backend sends to the UI does the same with `t()` from `emuwarez_uploadrr/i18n/` (a fixed
  catalog marked with `N_()`, entries in `i18n/en/<area>.py` and `i18n/ca/<area>.py`, checked by `tests/test_i18n.py`);
  it is translated when written, so stored text keeps its language. Code that reads a message's text back (the batch
  brake's markers in `services/batches.py`, `registro._marca_torrent_subido`) must match it in English and Catalan too.
  Catalan follows Softcatalà's criteria: tu form, imperative buttons («Desa», «Cancel·la»), and the project's glossary
  (Subida → Pujada, Panel → Tauler, Petición → Petició, Lote → Lot, Cola → Cua, Archivo → Fitxer, Capítulo → Capítol). Server log lines and the CLI stay Spanish. The README
  and user docs are Spanish-first, and PR titles stay Spanish: `scripts/notas_release.py` turns them into the release
  notes. Everything else is moving to English (decided
  2026-12-03): new code, identifiers, comments, commit messages, PR bodies and internal docs are written in English.
  Existing Spanish names are renamed area by area, each in its own PR that changes no behaviour, never as a side change.
  Names that are stored or sent (tables and columns, settings keys, API routes, event names, the Uploadrr contract)
  keep their name unless a migration covers it. Conventional Commits with a one-line summary of the user-visible
  outcome (`fix: upload uses the uploads-folder link`).

## Audio and push events

- Audio languages: `und`/empty (and `mis`/`mul`) is missing data. In an MKV it blocks the upload until the real language
  is set in «Ver pistas» (`upload_checks` «idioma_audio», and the prepared file in `upload_queue._populate_ready`). When
  the track's name states one language beyond doubt («Castellano 5.1»), preparing the upload writes that tag
  (`mkv_remux.build_track_plan`). Any other word in the name leaves it to the user (`emu_format.resolve_audio_language`),
  whose choice always wins on a single file. In a pack it is made once per position, so it only reaches the episodes where
  neither the tag nor the name of that track says a language (`season_pack._idiomas_del_capitulo`). What the prepared file carries is what counts: with the tracks in «Ninguno», or a file that
  can't be edited (`upload_queue.why_tags_stay_unwritten`), it blocks before queueing. In
  another container the app can't tag it, so an MP4/AVI/TS… only warns to convert it to MKV and an ISO passes. `zxx` is a
  deliberate «no dialogue» tag, valid on every tracker and left out of the release name. Never group the two
  (`emu_format._SIN_IDIOMA` vs `SIN_DIALOGO`).
- Push events: call `events.publish` from the one place that writes the data, not from its callers; it
  must never raise. The server stays a single process (no extra uvicorn workers): the event bus is in memory.
  A new `setInterval` in the frontend fails `test_no_han_aparecido_sondeos_nuevos` unless it is listed in
  `SONDEOS_ESPERADOS` or `RELOJES`: push from the server instead of polling. It only sees `setInterval(`, so a
  poll built from chained `setTimeout` calls has to be listed by hand too.
- Work that can outlast a reverse proxy's cut (about 60 s) doesn't run inside its request: the endpoint starts it with
  `services/background_runs.py` and answers with the run, the resource it belongs to carries its last run (`manual_run`,
  `sync_run`, `GET /maintenance/operations`), and the page reads that again on the event. Call `finish` before publishing,
  so whoever reads on the event finds the result. Runs live in memory: a page following one that is gone says the server
  restarted.

## SQLite migrations

- Migrations: bump `SCHEMA_VERSION` in `database.py` and add a `_migrate_*` call at the end of the cascade in
  `init_db`; new columns go through `_anadir_columna`, which only stays quiet when the column is already there. The
  cascade is not one transaction and the version is stored at the end, so a pass that fails halfway runs again from the
  top: every migration must be safe to run twice, and one that rewrites data runs only when `desde` crosses its schema.
  `preparar_base()` runs it once at startup (lifespan and `web serve`): it copies the DB to
  `backups/pre-migracion-*.db` first (migration stops with `MigrationBackupError` unless a verified snapshot
  can be saved) and refuses a DB left by a newer version (`BaseMasNuevaError`); after that
  `init_db` returns at once for that file. A restore migrates the staged DB before updating the live installation.
  The staged migration snapshot is temporary; the input and pre-restore archives remain the recovery copies.
  A lock keeps the cascade to one thread at a time. Where nobody called
  `preparar_base` (tests, scripts) `init_db` still checks the stored version. Open the DB with `db()` (commits,
  rolls back, closes) or the `get_db` dependency; a DB failure in a request is a 503, never a 401.
- SQLite settings live in `connect()`: WAL, `synchronous = NORMAL`, a 64 MB `journal_size_limit` and `secure_delete = FAST`
  (the image's Debian `libsqlite3` is built with `SECURE_DELETE`, which zero-fills every freed page into the WAL). Never
  hold a write transaction across a network call: commit first (`tmdb_titles._resolve_title` does).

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

## Plan

What is still pending (to decide, to test on the NAS) lives in [the plan](PLAN.md); what is done lives in the commit
history and the PRs, so delete an item from the plan when it is finished. Read it before starting plan work and
update it in the same PR that closes a point. The older detailed review notes are in `tmp/analisi/` (gitignored, on
Gabriel's PC only).
