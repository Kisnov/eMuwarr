# Upbrr ideas not ported yet

Ideas seen in the weekly watch of [autobrr/upbrr](https://github.com/autobrr/upbrr) (Go, GPL-2.0) that are worth a
deeper session. Rules: port behaviour or ideas only, write our own Python, never copy code; ignore upbrr's eMuwarez
module (`sites/emuw/`) and anything for other trackers. Only the EMU upload path in `uploadrr/` matters.

Already ported: tvEpisode IMDb rejection for films (PR 198, upbrr `2719063`) and the `seedMode` check
(`qbittorrent-api` already sends both `skip_checking` and `seedMode`; pinned by `tests/test_qbit_seedmode.py`, upbrr `4446590`).

## Worth a careful session (touches the fail-closed dupe check)

- **Partial season coverage in dupe check and naming** (upbrr [`ae2a840`](https://github.com/autobrr/upbrr/commit/ae2a840)).
  Parse S/E/Part, ranges like `E01-E05` and season contradictions so a partial pack is not a false duplicate (or a
  false non-duplicate). Effort M. Start in `uploadrr/src/trackers/UNIT3D.py` (`dupe_check`) and `src/name.py`; the dupe
  search must keep raising `DupeSearchError` and never turn a failure into "nothing found". Needs goldens/tests with
  real eMuwarez names (loose episodes vs pack) and a check against the app's `emu_catalog.conclusion_duplicados`, which
  already reasons about packs.

## Only if a real case shows up

- **Weak IMDb match corroboration for `-c tv`** (upbrr [`9343c9e`](https://github.com/autobrr/upbrr/commit/9343c9e)).
  EMU gets the TMDb id from the app (`-tmdb`), so IMDb resolution is rarely used. Revisit if IMDb/TVmaze mismatches
  on series are actually seen. Related, same low priority: provisional weak IMDb matches (`61a8340`, `042e697`) and
  an edition-conflict warning (`d223ad6`).
- **TMDb `spoken_languages` for original-audio rules** (upbrr [`9c56592`](https://github.com/autobrr/upbrr/commit/9c56592)).
  `uploadrr/src/mediainfo.py` only reads `original_language`. Worth it if wrong original-language cases are reported.
- **Client search by parent folder and a given infohash** (upbrr [`4d71130`](https://github.com/autobrr/upbrr/commit/4d71130),
  [`bdaecc8`](https://github.com/autobrr/upbrr/commit/bdaecc8)). `--solo-cliente` already gets the tracker id from the
  app and checks files and sizes against `PATH`, so the value is doubtful without a concrete use case.

## Known gaps left in PR 198 (low value for EMU, kept here on purpose)

- `drop_episode_id` clears `imdb_info` but not `title`, `aka`, `poster`, `overview`, `original_language` when they were
  copied from an episode by `imdb_other_meta`. That only happens when `tmdb == 0`, which EMU never uses (the app always
  passes `-tmdb`).
- `PTP.fill_upload_form` indexes `meta["imdb_info"]`; not EMU, left alone.
- `is_episode` costs one extra IMDb request per film; `imdbinfo` has no cache we rely on. Reuse its result for
  `get_imdb_info` if the request count ever matters.
