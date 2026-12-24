# Uploadrr subprocess reference

Paths start in [uploadrr/](../uploadrr/) unless marked as app or repository paths. See also [app job handling](upload-jobs.md).

Formerly Uploadrr-EMU. Derived from CvT's Uploadrr (via codeberg.org/ccx94/Uploadrr-EMU), originally used only to upload to eMuwarez, a
UNIT3D tracker (key `EMU`, https://emu-warez.com). It lives in `uploadrr/` of the eMuwarr repo (brought in from
`Kisnov/Uploadrr-EMU` with `git subtree add`, history kept). Its one caller is the app in the same repo, whose image
copies this folder to `/opt/Uploadrr` and runs it unattended as a subprocess:

`python upload.py PATH -tk EMU -mt NAME -tmdb ID -ua -c movie -res RES` (series: `-c tv`, plus `-season SXX -episode EXX`)

with stdin closed and `HOME=/` when the container has no user. A tracker the app sets to Uploadrr's naming gets no
`-mt`: the name is `Unit3dConTabla.edit_name`'s (`Unit3d.upload`: `manual_name` > `edit_name` > `meta["name"]`).

## Tracker definitions

Only the trackers the app uploads to live here, one file each: `data/trackers/<X>.json` (who it is, what it accepts,
its ids and what its upload does differently). The app's `services/trackers.py` builds its list from those files and
`src/trackers/unit3d_tabla.py` the tracker's class (`class_for("OE")`, which `load_trackers` asks for by the `-tk` name):
one generic `Unit3dConTabla`, no code per tracker. To upload to it, `load_trackers` leaves out a tracker whose file
says `ids_checked` false (ids never read from its upload form): nothing is uploaded there, by the app or by hand, though
`--solo-cliente` and a `--base-desde` source still take a .torrent that is already there. `"tracker_files"` in
`contrato_eventos.json` is the number of this reading of the files: raise it, and the app's
`uploadrr_events.TRACKER_FILES_READER` with it, when Uploadrr reads something else from a file or acts on it another
way (the app launches no checkout with another number). With `--tracker-files DIR` (global, read in `main()` before
anything else, like `--config`) every tracker's file comes from that folder and none from `data/trackers`
(`unit3d_tabla.read_from`): the app passes, for each run, a copy of the files it read when it started, so both work
from the same bytes whatever this checkout has. `src/utils/tracker_definition.py`, which checks a file whole, is a
byte-identical copy of the app's `services/tracker_definition.py`: change both together. `tests/golden/trackers.json`
freezes what each tracker sends (`python -m tests.test_trackers_dorado --regenerar` after an intended change, and read
the diff). The inherited trackers were removed in December 2026. A new tracker is added from scratch (its tracker
file and a logo), not revived from git history.

- Not in a GitHub fork network: nothing syncs from upstream. Pull a change from Codeberg only on purpose,
  by hand, and credit it in the commit.

## Exit and output lines

- Exit code: 0 only if something was uploaded. Duplicates, tracker rejections, TMDb misses and missing video
  exit 1. Any unhandled exception exits 1 too.
- Fail closed: a dupe search that cannot run raises `DupeSearchError`. Never turn a failed request into
  "nothing found".
- After a successful upload it prints `Torrent URL: https://emu-warez.com/torrents/<id>` with plain `print`.
  Rich wraps at 80 columns on a pipe, so machine-read lines must not go through `console.print`.
- The app parses output lines verbatim (`uploadrr_progress.py`, `upload_result_parser.py` in the app). Don't
  reword `Searching for existing torrents`, `No dupes found`, `Uploading to EMU`,
  `Torrent uploaded successfully`, `Adding and rechecking torrent`, `Added to:`,
  `INCORRECT QBIT LOGIN CREDENTIALS`, `Torrent upload succeeded, but failed to`, `Hashing with <tool>: X%`,
  `Uploading screenshots:`, `Incomplete season pack:`, `Step done:` without updating the app.

## Configuration

- `--config RUTA` (global, not in `meta`): read that YAML instead of `data/config.yaml`; missing, it is `sin_config` (exit 1)
  like a missing `data/config.yaml`. `main()` pre-reads it with `eventos.ruta_de_argv(argv, "--config")`, because `build_parser`
  needs the config. Without it nothing changes. `"config": true` in `contrato_eventos.json` says it is supported: only then does
  the app pass it, with the absolute path of a per-job file it creates before launching and deletes afterwards.
- `config.yaml` keys the app writes into that per-job file (it no longer launches a checkout without `--config`): `DEFAULT.tmdb`,
  `DEFAULT.add_logo` (`false` too where the tracker's file says `upload.logo` false), `DEFAULT.img_size` (only the file's
  `upload.thumbnail_width`), `DEFAULT.always_anon`, `TRACKERS.EMU.anon` and `AUTO.keep_quiet` (all three forced to `false`: only `-a` makes an upload
  anonymous, and the app needs the console output), `TRACKERS.EMU.api_key`, `TRACKERS.<NOBS|MNV>.api_key` / `anon` (`false`),
  `SCREENS.img_hosts`,
  `SCREENS.API_KEYS`, `SCREENS.per_episode` (`0`, only the first episode of a pack, unless the app is set to screenshot
  every episode and the tracker's file allows it, `upload.episode_screens`), `SCREENS.use_oxipng` (`true`) and `SCREENS.oxipng_level` (`2`; lossless PNG optimisation, falls back to ffmpeg when the `oxipng` binary is not in PATH; the image installs it), `TORRENT_CLIENTS.qbit.*`. When `torrent_storage_dir` doesn't exist (it resolves against this
  repo's cwd), the app drops it from `TORRENT_CLIENTS.qbit` and sets `enable_search: False`.

## Item options

- `--resume` (`-rs`, per item, `meta["resume"]`): without it, before each queue item `tmp/<uuid>` (`uuid` = name of
  the uploaded folder/file) is wiped entirely (`limpiar_tmp_item` in `src/utils/meta.py`; only a real directory
  inside `tmp`, never followed if it is a symlink; it is first renamed to `tmp/.borrando-<uuid>-<hex>` in one step, so a
  wipe cut halfway never leaves part of the old state under the item's name; a failure is logged and does not abort). With it, what is marked
  as done is reused, unless `tmp/<uuid>/meta.json` records another `path` (`tmp_de_otro_fichero`: two files of the
  same name, e.g. a symlinked library file): then it is wiped as without it. `resume` is in `overwrite_keys` of `load_existing_meta`, so a saved `resume: true` is not inherited.
- Two processes never work on the same `tmp/<uuid>` at once: each item takes an exclusive `flock` on
  `tmp/.cerrojos/<hash>.lock` (one of 4096 files picked by a hash of the name, `src/utils/cerrojo_tmp.py`) before it
  touches `tmp/<uuid>` and keeps it until its state is saved. Another upload of a different file with the same name waits,
  with a log line. Without `fcntl` (Windows) items run unlocked. The folder is left open to all users (sticky) and a
  lock file another user made is opened read-only. The app's seeding of hosted screenshots (`capturas_alojadas.sembrar`)
  skips while the lock is held (`consultas.tmp_libre`, which copies the lock path), writes nothing there then (if this file's own state
  has screenshots found dead the job stops for a retry, so they are dropped under the lock), and its tmp cleanup skips `.cerrojos`. An item named `.cerrojos` or `.borrando-*` is skipped
  (`tmp_sucio`).
- `--aviso-baja-calidad` (`-avbc`, per item, `meta["aviso_baja_calidad"]`, in `overwrite_keys`): the app passes it
  when the video is below 720p, and `edit_desc` puts `AVISO_BAJA_CALIDAD` (`src/utils/descgen.py`) at the top of
  `[EMU]DESCRIPTION.txt`, also with `# USE: as-is`. The app keeps the threshold; this repo keeps the text.
- `--variante anime|latino|anime_catalan` (per item, `meta["variante"]`, in `overwrite_keys`): the category variant the
  app picks with `services/tracker_rules.py` (only when it is not the plain one). `Unit3dConTabla.get_cat_id` looks up the
  token `<CATEGORY>_<VARIANTE>` (`MOVIE_ANIME`, `TV_LATINO`…) in `data/trackers/<TRACKER>.json` and falls back to the plain
  category when the table has none (EMU has no anime categories: its ids never change).
- `-df FILE` (`--descfile`, `meta["descfile"]`, in `overwrite_keys`): the upload's own BBCode description from the app.
  `gen_desc` adds it to `DESCRIPTION.txt` as is, so `edit_desc` keeps trailer, logo, screenshots and signature around it
  unless the text has a `# USE:` line of its own (then that marker rules). Prep runs on `--resume` too, so each tracker's
  job gets its own.

## Recovery and client safety

- `--solo-cliente ID` (`-sc`, `meta["solo_cliente"]`, an int, in `overwrite_keys`): the app adds it (plus `--resume`) to
  the usual argv when the torrent is already on the `-tk` tracker (EMU, NOBS, MNV: any one UNIT3D tracker; more than one, or one
  without `descargar_subido`, is the `cliente` reason `sin_emu`) but not in qBittorrent. After prep (and the TMDb check) the item
  skips screenshots, dupe search, confirmation, hashing and upload; it implies `resume` (no wipe). It reads
  `attributes.download_link` from `GET /api/torrents/ID` (with or without the `data` wrapper; a 404 there, which is what eMuwarez
  answers while the torrent waits for moderation, is the `cliente` reason `no_visible`, anything else `sin_torrent`), saves
  `[<TRACKER>]<clean_name>.torrent` like an upload, checks its root name, file names and sizes against `PATH` (hardlinks into
  the library: a mismatch deletes it and exits 1) and calls `add_to_client`. Only in this mode qBittorrent gets it
  stopped and unchecked-skip (`is_stopped=True`, `is_skip_checking=False`), it is rechecked, and it is started only at
  100 %; otherwise it stays stopped (starting it would download into the hardlinks). Other clients are refused, and so
  is a torrent already in qBittorrent (its 100 % would be an old one). Exit 0 only if `add_to_client`
  returned True (only qBittorrent reports it); any failure prints a reason, puts it in the summary and exits 1. `Torrent URL:` and `Torrent upload succeeded, but failed to` are never printed here.
- `--base-desde SOURCE` (`-bd`, repeatable, per item, `meta["base_desde"]`, a list in `overwrite_keys`): each SOURCE is
  `TRACKER:ID` (`"EMU:123"`, tracker upper-cased) or `QBIT:<info-hash>` (40 or 64 hex, lower-cased) of a torrent the
  client already has. The app adds them (plus `--resume`) to an upload to another tracker of something already uploaded
  when the shared `tmp/<uuid>/BASE.torrent` is gone: first the torrents qBittorrent seeds whole with that file, then each
  tracker that has it, so one tracker being down doesn't stop it (`"base_desde_varias": true` in `contrato_eventos.json`
  tells the app; an older checkout gets one TRACKER:ID). After prep (and the TMDb check), before screenshots, it tries the
  sources in order: `QBIT:` exports the .torrent from qBittorrent (`Clients.export_from_qbit`, `/torrents/export`,
  qBittorrent 4.5+), `TRACKER:` downloads it with that tracker's adapter (`descargar_subido`, which needs its key in the
  config). The first one that checks against `PATH` (`fichero_distinto`) writes `BASE.torrent` with
  `TorrentMaker.from_existing` (same `name`, `files`, `pieces`, `piece length`; `source` becomes `Uploadrr`, so the
  info-hash differs); the source file is deleted and `torrent` marked done, so it is never hashed again. Then the normal
  upload to `-tk` (dupe check included). When every source fails the item ends with `resultado` `base_no_coincide` if
  any gave other files or sizes (nothing is uploaded), else `base_sin_torrent` (no qBittorrent or torrent there, not a
  UNIT3D tracker, 404 or no link, BASE.torrent not written), with every source's reason in `detalle`; exit 1.
- Done steps: `meta["pasos_hechos"]` (list in `meta.json`) holds `screenshots` and `torrent`. Each is marked and
  saved first, then printed with plain `print(..., flush=True)` as `Step done: screenshots` / `Step done: torrent`
  (also when the step is reused in a `--resume`; nothing is printed for a step that did not run, e.g. a skipped item).
  `screenshots` is marked only if no main screenshot is left without a URL (or none were needed); `torrent` when
  `BASE.torrent` exists and decodes, or with `nohash`. `BASE.torrent` is reused only if `torrent` is marked, it
  decodes and its files and sizes are those of `PATH` (`fichero_distinto`); otherwise it is deleted and rebuilt. A torrent
  the client finds by name (`find_existing_torrent`) becomes `BASE.torrent` only if its files and sizes match and its
  first, middle and last pieces hash like `PATH` (`pieza_distinta`); otherwise a new one is made.
  `Torrent URL:` stays the only mark of "uploaded to the tracker".
- Adding after an upload (not `--solo-cliente`): `add_to_client` first checks the tracker's `.torrent` against `PATH`
  (`fichero_distinto`; a mismatch is the `cliente` reason `no_coincide` and nothing is added). In qBittorrent a hash that
  is already there is not added again (`cliente` `ya_estaba: true`); otherwise it goes in with `is_skip_checking`. Then
  its state is read for `ESPERA_ESTADO_TRAS_ANADIR` s (`src/clients.py`, not measured on a real install yet): `missingFiles`
  is the reason `faltan_ficheros` and `error` is `error_ficheros`, both with the `ruta` where qBittorrent looks
  (`content_path`). No other state counts as a failure. A good add waits that long and is then tagged.

## Events

- `--eventos RUTA` (global: after the path, like `-tk`; not in `meta`): appends one JSON object per line (UTF-8, flushed per
  line) to `RUTA`, next to the text lines, which stay unchanged for at least one version. Without it nothing is written. A
  write failure is logged once and never aborts. Every event has `v` (1), `ts` (ISO UTC) and `ev`, and never a secret.
  Events: `inicio`, `fase` (`clave`, `estado`, `pct`), `paso_hecho`, `subido` (`torrent_id`, `url`), `cliente`, `aviso`
  (`pack_incompleto`, and, against the tracker file's `validation`, `nombre_incompleto` and `capturas_fuera_de_rango`:
  they never stop the upload), `resultado`. Each item ends with exactly one `resultado` as its last line (`ok`, `codigo`, optional
  `detalle`; a `duplicado` adds `candidatos`, at most 5 `{nombre, tamaño, enlace}` that `dupe_check` counted, best name
  match first, `enlace` being the `/torrents/<id>` page: never `download_link`, which carries the rsskey); the exit code does not change. No `resultado` at the end means the process died mid-run (a signal, a kill), and
  an `ok: true` may come without a `subido` when the tracker gave no link: `subido`, when present, is authoritative. `subido` is also saved first as `meta["subido"] = {id, url}` (informative: a
  `--resume` inherits it, nothing in this repo acts on it). `fase` `envio` `empieza` goes right before the upload POST
  and `hecha` once the tracker answered for good, or when no attempt managed to connect; without that `hecha` (no answer
  after connecting, a 5xx, «already taken» on a later attempt, a yes with no torrent id, a kill) the torrent may be in the tracker, and the app marks
  the job as uncertain. A tracker that never answered, or only with 502-504/52x, ends in `resultado` `sin_respuesta`
  (no `detalle`), not `rechazado`. The schema is `contrato_eventos.json` (the app copies it and
  its presence means `--eventos` is supported); `src/utils/eventos.py` emits, `tests/golden/*.jsonl` and
  `tests/test_eventos.py` pin it. A new event, field or code goes into the schema, the goldens and the app together.

## API access

- Rate limit: before each eMuwarez request (`src/trackers/UNIT3D.py`) `src/utils/limitador.py` waits for a slot in the
  per-user, per-tracker budget the app shares, in `LIMITADOR_DIR` (set by the app) or `CONFIG_DIR/limitador`, and a 429 pauses every
  process for its `Retry-After`. Without either variable it does nothing. The module is a byte-identical copy of the app's
  `integrations/limitador_compartido.py` (stdlib only, Python 3.9): change both together.
- Tracker API client: every eMuwarez request (dupe search, upload POST, `.torrent` downloads, `--solo-cliente` lookup)
  goes through `src/utils/cliente_unit3d.py` (`Unit3d._cliente`), which builds URL and headers, sends the key only to the
  tracker's own origin and takes a limiter slot before each request. It is a byte-identical copy of the app's
  `integrations/cliente_unit3d.py`: change both together. Its `User-Agent` is `emuwarr/<EMUWARR_VERSION>`; the app sets
  that variable when it launches this (without it, `emuwarr/uploadrr`).

## Secrets and auth

- The tracker API key travels as `Authorization: Bearer`, and as the `api_token` query param when the tracker answers
  401/403 to that (one retry, `src/utils/cliente_unit3d.py`). Never print headers, `params`, full request URLs or
  `http_err.request.url`. Plain `print` and raw `logging` handlers skip the redactor: keep them for
  machine-read lines that hold no secrets.
- Re-downloading the signed `.torrent` after upload (`src/trackers/UNIT3D.py`) must send the same key and
  `User-Agent` as the upload POST, or eMuwarez answers 403 and `[EMU]<name>.torrent` is never written: both go through the client.
- `data/config.yaml` and `data/config.yaml.bak` are not tracked: this repo's defaults live in
  `data/backup/example_config.yaml`. `data/tags.json` is tracked although `.gitignore` lists it: placeholders only.

## Media tools

- A full Blu-ray (a folder with `BDMV`, or an `.iso`) gets its BDInfo report from go-bdinfo (`bdinfo` on `PATH`, pinned in
  the app image): `bdinfo <disc> --main -o tmp/<uuid>/BDINFO.txt`, the main playlist only. It is sent as `bdinfo` with
  `mediainfo` empty. An ISO has no MediaInfo; its screenshots come from `ffmpeg -i bluray:<iso>`.
- The `.torrent` is hashed with mkbrr when it is on `PATH` (the app image installs a pinned one), torf otherwise.
  The mkbrr result must list exactly the files torf would pick, or it is rebuilt with torf. When mkbrr warns of
  an incomplete season pack, `print` writes `Incomplete season pack: season N, missing episodes A, B`.
- Screenshots of an interlaced source (resolution `1080i`, `576i`, `480i`; 25 fps WEB/HDTV count as progressive) go
  through `SCREENS.deinterlace_method` (`yadif`), as DVDs always do. A capture that is almost black or flat (its
  brightest 0.5% at most luma 40, or luma spread under 4) is retaken once at another time; it is used only when the
  retake is no better, rather than uploading one capture fewer. One with no picture at all (no frame at that second, a
  single colour, or a file under the minimum size) is never used, and is retaken at other times up to 5 rounds.

## Verify

- `requirements.txt` pins exact versions of the direct dependencies, bumped only by Dependabot PRs. Transitive ones
  stay free on purpose: the app installs this file into the same environment as its own FastAPI stack. The exception
  is what `imdbinfo` pulls in (`imdbinfo-aws`, a compiled binary, `curl-cffi`, `niquests` and `urllib3-future`, which
  installs itself as `urllib3`): pinned at the end of the file so they only change through a Dependabot PR. A package
  pinned here and in the app's `constraints.txt` must have the same version (`test_imagen_docker.py`).
  `pip install -r requirements.txt` on `python:3.15-slim` needs nothing else; running `upload.py` also needs
  `ffmpeg` and `mediainfo` (the app's `Dockerfile` installs them).
- Tests: `pip install pytest pytest-cov pytest-xdist`, then `python -m pytest tests -q -n logical -p no:cacheprovider`
  (in Docker; ~1,100 tests, ~1 min).
  `tests/conftest.py` blocks network, DNS and subprocesses; known bugs are `xfail`. `tests/test_unit3d.py`
  runs the dupe search and the upload against a fake UNIT3D tracker on localhost. Anything else: focused scripts in
  Docker (`upload.py` on a test folder, exit code).
- The redactor rewrites config secrets in all Rich output.
- The `uploadrr` job of the root [CI workflow](../.github/workflows/ci.yml) runs ruff (`E9,F` on `src/` and `upload.py`, `E9,F63,F7,F82` on `tests/`), `compileall`
  and pytest with coverage on every PR (it fails below 55 %; raise `--cov-fail-under` as tests come in), and uploads it
  to Codecov (flag `uploadrr`, informational only, `.github/codecov.yml`). Code off the upload path (music) is left
  out by `[tool.coverage.run] omit` in
  `pyproject.toml`, not by `.github/codecov.yml`. Style is left to CodeRabbit on changed lines.
