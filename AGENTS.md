# eMuwarr

FastAPI and SQLite (`emuwarez_uploadrr/`) sync Radarr/Sonarr, compare UNIT3D catalogs and run Uploadrr.
The React/Vite/TypeScript UI (`frontend/`) ships in the same image. For work in `uploadrr/` or across
the subprocess boundary, also read [Uploadrr instructions](uploadrr/AGENTS.md).

## Workflow and authority

- Work in `Kisnov/eMuwarr` from `dev`. Use a worktree on shared clones. Only the maintainer (Kisnov)
  commits docs or very simple fixes directly to dev. Otherwise group related work in a non-draft PR.
  For `multitracker` work target that branch and merge dev into it, never rebase it.
- Never commit or open PRs to `main`. Never merge or delete orphan branches `version` and `insignias`.
  No version bumps in PRs. Release only when Gabriel asks, manually, with neutral public notes.
  Read [release and image procedures](docs/verification.md#releases-and-manifests) first.
- Keep external actions within authorization. Only the maintainer merges. Squash except for
  `multitracker` or `release/*` into dev. Before PR work read the [review procedure](.claude/skills/emuwarr-pr-cycle/SKILL.md),
  and to review one the [review facts](docs/review-facts.md). Answer every review thread. Fix real
  Major/Critical issues immediately, batch minor fixes with the next push and never resolve CodeRabbit
  threads yourself. Request paused reviews only once ready.
- Use the environment's commit identity and one-line English Conventional Commits describing the outcome.
  Write new code, comments, internal docs and PR bodies in English. Use Spanish for PR titles (release
  notes and squash subjects), server logs and CLI. User docs are Spanish-first. Keep renames separate
  and behavior-neutral. Stored or transmitted names require migration before renaming.
- Keep code comments to three lines at most, saying why and not the history of the change.
  Shorten existing longer ones when you touch their file.
- Read [the plan](docs/PLAN.md) before plan work and remove completed points in the same PR.
  Never expose real maintainer groups or release names in code, fixtures, tests, docs or PRs. Use `GRUPO`.

## Architecture and data safety

- One server process, no extra uvicorn workers. The in-memory bus relies on it. Publish once with
  `events.publish` at the writer and never raise. No new polling, including chained timeouts.
- No SQL in `web/`, no imports from `web/` in `services/`. Access settings via `services/settings.py`
  (DB internals in `database.py`). Keep `legacy.py` deleted. Use `db()` or `get_db`. DB errors return 503.
  Commit writes before network calls. Before schema work read [SQLite migrations](docs/development.md#sqlite-migrations).
  Check for version collisions, bump `SCHEMA_VERSION`, append a repeatable migration and gate rewrites
  on crossing its version. Preserve pre-migration backups and refusal of newer databases.
- Bound queries and concurrency, avoid N+1 reads, virtualize lists and cache expensive media reads.
  Never scan files on page load. Long jobs need progress, start/end/failure logs and safe retries.
- For UI text or backend messages read [translations](docs/development.md#languages-and-translations).
  Spanish defaults need English and Catalan entries via `t()`/`tj()` or backend `t()`/`N_()`. Match stored
  messages in every language. Use `calc(var(--vh100) * …)` instead of raw vh/dvh.
- For [audio checks](docs/development.md#audio-and-push-events), missing language (empty, und, mis, mul)
  blocks MKV uploads, warns on other containers and passes ISO. `zxx` means no dialogue and stays valid.

## Trackers and secrets

- Before tracker, catalog or client changes read [tracker definitions and budgets](docs/trackers.md).
  Rules and IDs belong only in bundled `uploadrr/data/trackers/<X>.json` (v2). Validate strictly at startup.
  Verify IDs from the upload form, document them and add a logo. Never upload with `ids_checked` false.
  Keep duplicate conclusions in `emu_catalog.conclusion_duplicados`. Fail closed on failed dupe searches.
- Use `cliente_unit3d` for every UNIT3D request. Send credentials only to the tracker's own origin.
  Bearer first, one api_token retry on 401/403 except anti-bot pages. Never log or return raw URLs,
  headers or secrets. Use `integrations.base.url_sin_claves` even for TMDb.
- Take a slot per attempt. Share each tracker's per-user budget across server, CLI and subprocesses
  via `LIMITADOR_DIR` (EMU 30/min, long walks 15/min). Honor response limits and full 429 pauses.
  Batch or use the catalog. Keep app and Uploadrr copies of `cliente_unit3d.py`, `tracker_definition.py`
  and `limitador_compartido.py` (Uploadrr `limitador.py`) byte-identical.

## Contract with Uploadrr

- Before changing argv, config, events or output read [job handling](docs/upload-jobs.md) and
  [subprocess details](docs/uploadrr.md). Change both sides and their fixtures in one PR.
  Use the app's argv builder. Pass `--variante` only for non-plain categories outside EMU,
  `-avbc` only for EMU below 720p and `--youtube=<id>` with the equals sign. Reserve `-sdc`
  for explicit duplicate overrides. Preserve `Torrent URL:` and `Step done:` markers.
  One tracker per job. Serialize the same item across trackers. qBittorrent must see the same path.
- Require `config: true` and matching `tracker_files` in `contrato_eventos.json`. Bump the latter with
  `TRACKER_FILES_READER` for interpretation changes. Pass absolute `--config` and `--tracker-files`
  with startup snapshots. Never write user config. Use private job directories (0700), exclusive
  files (0600), clean up on completion and startup, exclude from backups. Only `-a` enables anonymity.
- After `inicio`, v1 `--eventos` JSONL governs. Require final successful `resultado` and exit 0.
  Preserve authoritative `subido` and verbatim text fallback without `inicio`. Client failure after
  upload does not undo tracker success. An open POST without upload evidence is uncertain. Wait
  `ESPERA_ENVIO` on cancellation, require `confirmar_incierta` for retry or requeue and skip in batches.
- For [cross-tracker reuse](docs/upload-jobs.md#resume-and-cross-tracker-reuse), require matching
  files and complete seeds. Keep adopted paths within `allowed_roots`. Reuse screenshots only with
  matching fingerprints and allowed hosts. Validate torrents against PATH before adding them.
  `--resume --solo-cliente` never uploads. Add stopped, recheck and start only at 100% to protect hardlinks.

## Verify

- Run the smallest relevant [checks](docs/verification.md#local-checks). Docs-only and clean dev
  merges need no local suites. Run full Linux backend tests for backend, tests, Python dependency changes or resolved
  conflicts. For frontend changes run typecheck, lint, Vitest, build and backend tests mentioning
  `frontend`. Include that word in tests reading UI files. For Uploadrr run its separate suite and
  [contract checks](.claude/skills/emuwarr-uploadrr-contract/SKILL.md) through the real parser to the payload.
- Before every push run `scripts/verificar.sh --rapid` (missing tools skip checks). `--complet` requires
  all tools. Add guards to `guardas`. Audit workflow edits with authenticated zizmor before pushing.
  Keep backend patch coverage ≥70% and Uploadrr total ≥55%. For image dependencies align web minima
  with `constraints.txt` and shared pins. Regenerate intended golden changes only and inspect diffs.
- When i18n changes overlap, merge dev and rerun both i18n suites before merging the second PR.
- Before changing release automation, image or manifest handling check [CI jobs](docs/verification.md#ci-and-review-images)
  and [build constraints](docs/verification.md#image-builds). Publish manifests via the script only.

## Done means

- Check request and response fields on both sides, mirrored constants, translations, push events and
  settings access. Test each new behavior with a regression test, and a changed daily journey in
  `tests/browser`. Inspect UI at 390, 1440 and 2460 px. Report skipped checks and reasons in the PR.
  Flag changes needing NAS testing before merge (`imagen`).
