---
name: emuwarr-uploadrr-contract
description: Change the contract between eMuwarr's app and uploadrr/ (argv flag, config.yaml key, event or parsed output line) and check it down to the tracker payload.
---
# Contract change: app <-> `uploadrr/`

Why: once, a new `-t` flag reached Uploadrr fine but stayed lowercase, so eMuwarez got `type_id 0` and every upload
broke. Checking only the argv would not have caught it.

Read `docs/upload-jobs.md` and `docs/uploadrr.md` alongside root `AGENTS.md` ("Contract with Uploadrr") and
`uploadrr/AGENTS.md` ("Contract with the app").

## 1. Build the real argv with the app's code
`build_uploadrr_emu_command(...)` in `emuwarez_uploadrr/services/uploadrr_contract.py`, for a movie and for a series
episode or pack (and another tracker if the change reaches it). Never write the argv by hand.
- A value that can start with `-` goes as `--flag=value`.
- `--variante` only for a non-plain category of `tracker_rules.py`, never for eMuwarez; `-avbc` only for EMU.
- `--config` and `--eventos` are global flags with absolute paths.

## 2. Feed it through Uploadrr's real parser
`uploadrr/src/args.py` (`build_parser` -> `normalize_args` -> `apply_special_logic`). Assert the resulting `meta`
values, including case and type.

## 3. Follow them to the payload
Run the prep step that consumes them (`src/prep.py`, `src/videoprocessor.py`) with mediainfo mocked, then each tracker
the change reaches (`src/trackers/unit3d_tabla.py`: `class_for("EMU")`, `class_for("NOBS")`…) up to the data it would
POST: `get_cat_id`, `get_type_id`, `get_res_id`, name. Compare ids with `uploadrr/data/trackers/` and
`docs/trackers-ids.md`. A 0 or a missing id is a failure. `uploadrr/tests/test_unit3d.py` has a fake UNIT3D tracker on
localhost to point the upload at.

## 4. The other halves of the contract
- `config.yaml` keys: set in `upload_execution/config.py` via `uploadrr_config.py`/`uploadrr_yaml.py`; update the golden
  files of `test_config_uploadrr_por_subida.py`. Never write the user's own `config.yaml`.
- Tracker files: each launch brings Uploadrr the files the app read at start (`--tracker-files`,
  `upload_execution/config.prepare_tracker_files`). When Uploadrr reads something else from a file or acts on it another
  way, raise `"tracker_files"` in the contract and `uploadrr_events.TRACKER_FILES_READER` together.
- Events: `uploadrr/contrato_eventos.json` and its copy `tests/fixtures/contrato_eventos.json`, with the golden
  `.jsonl`/`.txt` transcripts (the ones in `uploadrr/` rule).
- Output lines (the fallback path): run the `uploadrr_progress.py` / `upload_result_parser.py` tests against the exact
  new text.
- Byte-identical copies stay identical: `integrations/limitador_compartido.py` = `uploadrr/src/utils/limitador.py`,
  `integrations/cliente_unit3d.py` = `uploadrr/src/utils/cliente_unit3d.py` (stdlib only, Python 3.9).

## 5. Verify and ship
- `test_contrato_uploadrr_real.py`, `test_transcripcion_dorada_uploadrr.py`, `test_config_uploadrr_por_subida.py`,
  `test_limitador_compartido.py`, `test_cliente_unit3d.py`, then the rest with `emuwarr-verify`.
- Both sides in one PR (`emuwarr-pr-cycle`, `/code-review high`). The image copies `uploadrr/`, so `:dev` carries both
  sides. A real upload happens only on a real install: say in the PR what to try.
