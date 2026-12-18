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
  yet, add the tracker with `ids_checked=False`: nothing is uploaded there until they are.
- Its rules page: language rules, banned groups, movies only, minimum resolution, Catalan/Latino acceptance, required
  release group, naming scheme, allowed image hosts, rate limit if stated.

## 2. App side
- A `Tracker` row in `emuwarez_uploadrr/services/trackers.py`, added to the `TRACKERS` dict:
  - identity: `id` (stored forever, short), `nombre`, `url` (its origin), `plataforma="unit3d"`, `prefijo_ajustes`,
    `uploadrr` (its Uploadrr name, used as `-tk`);
  - rules: `language_rules` (emu/spanish/english/latin), `accepts_catalan`, `latino_category`, `accepts_vose`,
    `banned_groups`, `movies_only`, `min_resolution`, `group_required_types`;
  - `naming` (`uploadrr` unless it uses eMuwarez's name), `hosts_imagen`, `ids_checked`, `has_requests_api`
    (False if `/api/requests/filter` answers 404).
- Rate limit: an entry in `CAPACIDAD` (`integrations/limitador_compartido.py`) only if it differs from
  `DEFAULT_CAPACITY`, copied byte for byte to `uploadrr/src/utils/limitador.py`.
- Logo: `frontend/src/assets/trackers/<id>.png` (a real PNG).
- Default group tag: no tag or NOGRP per its rules, never EMUWAREZ.
- Settings key, id labels and series categories follow from the row (CLAUDE.md, "Adding a UNIT3D tracker").

## 3. Uploadrr side
- `uploadrr/data/trackers/<X>.json` with the ids from step 1; its labels carry `movie`, and `tv` unless `movies_only`.
- A `Unit3dConTabla` subclass in `uploadrr/src/trackers/<X>.py` with no console questions. Its `tracker` equals the
  row's `uploadrr`, its `domain` the row's `url`, and its `allowed_imghosts` the row's `hosts_imagen`.
- A row in `docs/trackers-ids.md`.

## 4. Verify and ship
- First `tests/test_complete_trackers.py` and `tests/test_i18n_trackers.py`, then `emuwarr-verify` (backend and
  `uploadrr/` suites).
- Drop the item from `docs/PLAN.md` if it was pending there.
- `emuwarr-pr-cycle`, title `feat: soporte para <tracker>`. List what to try on `:dev`: the key in Ajustes, a catalog
  sync, one test upload.
