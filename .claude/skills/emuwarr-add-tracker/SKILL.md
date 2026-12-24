---
name: emuwarr-add-tracker
description: Add a new UNIT3D tracker to eMuwarr (or fix one's ids, rules or limits) end to end, app and Uploadrr side.
---
# Add a UNIT3D tracker

Past follow-ups came from offering a tracker before its ids were checked and from missing banned groups. Do every
step; `tests/test_complete_trackers.py` fails when a piece is missing.

## 1. Gather facts first (never guess)
- The tracker staff's OK to upload with an automated tool, if its rules ask for it.
- Category, type and resolution ids from its `/torrents/create` form (the HTML or a screenshot). If they can't be read
  yet, add the tracker with `"ids_checked": false`: nothing is uploaded there until they are (the app doesn't offer it and
  Uploadrr doesn't upload to it).
- Its rules page: language rules, banned groups, movies only, minimum resolution, Catalan/Latino acceptance, required
  release group, naming scheme, allowed image hosts, rate limit if stated.

## 2. Its tracker file
`uploadrr/data/trackers/<X>.json`, version 2 (`<X>` is its Uploadrr name, used as `-tk`; copy the closest existing
file). `emuwarez_uploadrr/services/tracker_definition.py` says what each key is and refuses one it doesn't know; the
app builds its tracker list from these files, so there is no row to add in `services/trackers.py`. A key left out is
the default.
- `site`: `id` (stored forever, short, also the prefix of its settings), `name`, `url` (its https origin, nothing
  else), `platform` (`unit3d`), `order` (where it goes in every list), `ids_checked` (`true` only once its ids are read
  from the form; left out, it is false), `requests_api` (false if `/api/requests/filter` answers 404).
  A tracker that closes gets `status: closed` and keeps its file; one that moves keeps its old host in `old_domains`.
- `rules` (every key `_RULES` knows): `requests_per_minute` (its rate limit; left out, `DEFAULT_CAPACITY`),
  `language` (emu/spanish/english/latin), `accepts_catalan`, `latino_category`, `accepts_vose`, `prefers_1080` /
  `prefers_1080_series` (read by the duplicate rule), `movies_only`, `min_resolution`, `banned_groups`,
  `group_only_types` (a banned group allowed only for the listed types), `group_required_types`, `bans_adult`, and
  `notes` (where and when each rule was read, and what is left out).
- `naming.style` (`uploadrr` unless it uses eMuwarez's name) and `image_hosts` (empty: any).
- `categories`, `types`, `resolutions`, `defaults`, `search`: the ids from step 1; its categories carry `movie`, and
  `tv` unless `movies_only`.

## 3. App side
- Rate limit: `rules.requests_per_minute` in its file, only if it differs from `DEFAULT_CAPACITY`. Never an entry in
  `CAPACIDAD` (`integrations/limitador_compartido.py`): the app fills it from the files (`integrations/emu_limitador.py`)
  and so does Uploadrr (`unit3d_tabla.py`), and both copies of the limiter stay byte-identical.
- Logo: `frontend/src/assets/trackers/<id>.png` (a real PNG).
- Default group tag: no tag or NOGRP per its rules, never EMUWAREZ.
- Settings key, id labels and series categories follow from the file (`docs/trackers.md`, "Adding a UNIT3D tracker").

## 4. Uploadrr side
- No code: `load_trackers` builds the tracker's class from its file (`unit3d_tabla.class_for`). What it does differently
  when uploading is data in the same file: `upload` (`torrent_comment`, `logo`, `episode_screens`, `thumbnail_width`), `naming.format` / `dub` / `language` / `replace`,
  `type_by_codec`, `rules.bans_adult`. Something no key covers is a new key in `tracker_definition.py` (both copies) read
  by the generic class, never a class of its own.
- After adding or changing a file, regenerate the frozen payloads and read the diff: from `uploadrr/`,
  `python -m tests.test_trackers_dorado --regenerar`.
- A row in `docs/trackers-ids.md`.

## 5. Verify and ship
- First `tests/test_tracker_definition.py`, `tests/test_complete_trackers.py` and `tests/test_i18n_trackers.py`, then `emuwarr-verify` (backend and
  `uploadrr/` suites).
- Drop the item from `docs/PLAN.md` if it was pending there.
- `emuwarr-pr-cycle`, title `feat: soporte para <tracker>`. List what to try on `:dev`: the key in Ajustes, a catalog
  sync, one test upload.
