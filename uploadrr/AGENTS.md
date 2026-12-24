# Uploadrr

Apply the [root rules](../AGENTS.md) too. This subtree ships in eMuwarr's image at `/opt/Uploadrr`.
Only import Codeberg changes deliberately, by hand, with credit in the commit. The app runs
`upload.py` unattended with stdin closed and sometimes `HOME=/`.

## Contract with the app

- Read [app jobs](../docs/upload-jobs.md) and the [subprocess reference](../docs/uploadrr.md)
  before changing flags, YAML keys, events or parsed output. Update both sides in the same PR.
- Read global `--config` before building the parser (missing file means `sin_config`, exit 1).
  Read global `--tracker-files` first and exclusively from that directory when supplied.
  Keep per-item flags in `overwrite_keys`. Only `-a` makes an upload anonymous.
- For [tracker changes](../docs/trackers.md#adding-a-unit3d-tracker) use one JSON file and a logo,
  never revive inherited classes. Use generic `Unit3dConTabla`. Refuse unchecked IDs even by hand
  (existing torrents may be retrieved) and load nothing for a closed tracker. Raise `tracker_files` and app `TRACKER_FILES_READER` together
  for any reader behavior change. Keep the three shared modules byte-identical with the app.
- A failed duplicate search raises `DupeSearchError`. Exit 0 only for an actual upload, except in
  client-only mode. Failures, duplicates, missing media, TMDb misses and exceptions exit 1.
- Preserve [exact output lines](../docs/uploadrr.md#exit-and-output-lines). Use plain flushed print
  for machine lines including `Torrent URL:` on success and `Step done:` after saving completed steps.
  Rich wraps piped output. Keep text fallback alongside events for at least one version.
- [Events](../docs/uploadrr.md#events) go to global `--eventos` as flushed UTF-8 JSONL v1. Log write
  failure once and continue. Emit `inicio`, save `subido` before emitting it and end each item with
  exactly one `resultado`. Mark `envio` started just before POST. Close only on a definitive answer
  or no connection, leaving ambiguous outcomes uncertain. Update schema, app copy and goldens together.

## Files and client safety

- Before reuse or client work read [recovery rules](../docs/uploadrr.md#recovery-and-client-safety).
  Without explicit `--resume`, wipe only the item's real directory within `tmp/`, never follow symlinks.
  Reuse BASE.torrent only with a saved torrent step, valid decoding and matching PATH files and sizes.
  For `--base-desde` try sources in order, preserving pieces. Fail if none match. Still check duplicates.
- Verify root name, files and sizes against PATH before adding any torrent. Never download into library
  hardlinks. With `--solo-cliente ID`, resume without uploading, refuse other clients and existing hashes,
  add stopped to qBittorrent with checking enabled and start only after recheck at 100%. Exit 0 only on
  confirmed addition. Never print upload markers. For normal uploads report client failures separately.
- For [media processing](../docs/uploadrr.md#media-tools) use BDInfo for full discs. Fall back to torf
  when mkbrr is unavailable or selects different files.

## Secrets and auth

- All UNIT3D requests use `src/utils/cliente_unit3d.py`, including signed torrent downloads with the
  same key and User-Agent as upload. Own origin only. Reserve a shared slot per attempt and respect
  Retry-After across processes. Use Bearer first and follow the [root rules](../AGENTS.md#trackers-and-secrets) for the single permitted retry.
- Never print headers, params, full request URLs or `http_err.request.url`. Plain print and logging
  bypass the Rich redactor. Keep secrets out of events and machine lines. Duplicate candidates use
  torrent pages, never `download_link` (rsskey). Keep `data/config.yaml`, backups and cookies private.
  Defaults belong in `data/backup/example_config.yaml`. Tracked `data/tags.json` takes placeholders only.

## Verify

- From here follow [dependency and CI checks](../docs/uploadrr.md#verify). Only Dependabot PRs bump
  direct and special imdbinfo pins. Match shared app constraints and keep other transitives free.
- In Linux Docker install `pip install -r requirements.txt pytest pytest-cov pytest-xdist`, run
  `python -m pytest tests -q -n logical -p no:cacheprovider`, compileall and ruff (E9,F on src and upload.py,
  E9,F63,F7,F82 on tests). Root discovery skips this suite. Maintain at least 55% total coverage.
  Use the fake UNIT3D tracker. Keep network, DNS and subprocess guards. Report real-install checks left.
- For intended tracker payload changes run `python -m tests.test_trackers_dorado --regenerar` and inspect
  the diff. Run app contract, transcript, config, limiter and client tests from the root as applicable.
