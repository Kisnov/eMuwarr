# Upload jobs in eMuwarr

Paths are relative to the repository root. App module paths start in `emuwarez_uploadrr/`. For subprocess behavior see the [Uploadrr reference](uploadrr.md).

## Launch and configuration

- Upload pipeline: `upload_queue._run_queued_job` → `upload_folder` links the files into
  `UPLOADRR_UPLOADS_DIR` (default `/config/Uploadrr/uploads`) → `upload_execution.start_upload_job` →
  Uploadrr subprocess. Uploadrr hands that same folder to qBittorrent as the save path, so qBittorrent
  must see it at the same path. `_enlazar` hardlinks and falls back to a symlink across filesystems; keep the
  folder on the media's filesystem (e.g. under `/data`): a symlink only seeds if qBittorrent resolves its target.

- Build argv in `services/uploadrr_contract.py` (`--variante` only for a non-plain category of
  `services/tracker_rules.py`, never for eMuwarez; below 720p EMU
  adds `-avbc`, and Uploadrr puts its `AVISO_BAJA_CALIDAD` notice at the top of the description; a job's own
  description (`upload_jobs.descripcion`, typed in the Resumen) goes as `-df config_uploadrr/<job>-descripcion.txt`,
  written before launch and deleted with the job's config; a trailer pasted there (`upload_jobs.trailer`, the YouTube id) goes as `--youtube=<id>` (with `=`: an id
  can start with `-`) and wins over TMDb's; an anime TMDb has none for takes AniList's (`AniListHandler.trailer`, by MAL id); «Subir igualmente» (a retry of a job that failed as `duplicado`,
  whose `candidatos` are kept in `upload_jobs.duplicados_json`) sets `subir_igualmente` and launches with `-sdc`;
  `test_contrato_uploadrr_real.py` parses the app's argv with the real `uploadrr/src/args.py`).

- The `config.yaml` keys set by `upload_execution/config.py` with `uploadrr_config.py` / `uploadrr_yaml.py` (among them the stock signature image, replaced by the current one, `AUTO.keep_quiet`, `SCREENS.use_oxipng`/`oxipng_level`, `DEFAULT.always_anon`
  and `TRACKERS.<X>.anon`, with quiet mode and anonymity flags set to `false`: only the `-a` flag makes an upload anonymous; NOBS/MNV also get `api_key`), on top of the user's
  `config.yaml`, go into the job's own file,
  `config_uploadrr/<job>.yaml` next to the DB (`<job>-reenvio-<random>.yaml` for «Reenviar a qBittorrent»; dir 0700, file 0600 via `O_EXCL`,
  deleted after the process, swept at startup, never in a backup), passed as `--config <absolute path>` (global, like `--eventos`),
  and the user's files are never written (`test_config_uploadrr_por_subida.py` has the golden files). The selected destination mode
  (`SIGNATURES.mode_<X>`) and the job's `personal_signature` determine the credit staged as `SIGNATURES._job_signature`.
  An empty or null inline/aliased section does not need rewriting for other destinations: it cannot
  supply global attribution, and existing tracker-specific footers remain available. A client-only
  resend skips only signature staging because it never renders a description.
  The checkout must have
  `"config": true` in its `contrato_eventos.json`; an older Uploadrr at `UPLOADRR_PATH` fails the job with a clear error (`sin_config_por_subida`),
  and so does one that doesn't say it reads tracker files the way this app expects (`"tracker_files"` in that contract equal to
  `uploadrr_events.TRACKER_FILES_READER`, raised on both sides whenever Uploadrr does something else with a file). Each launch also
  gets every tracker file as the app read it at start, in a folder of its own beside the config (`config_uploadrr/<job>-trackers/`,
  0700, deleted and swept with it; `prepare_tracker_files`), passed as `--tracker-files <absolute folder>` (global): Uploadrr then
  reads no tracker file from its own `data/trackers`.

At startup `migrar_config_bak` turns the `config.yaml.bak` older versions left into `config.yaml` once (it was the real
config) and moves it aside as `config.yaml.migrado`.

## Progress and results

Progress and result parsing in `uploadrr_progress.py` / `upload_result_parser.py` match its output lines
verbatim, but they are now the fallback (one version, then they go): when the checkout has `contrato_eventos.json` (version 1) the
app launches with `--eventos <absolute path>` (a global flag, after the media path; the file is `eventos_uploadrr/<job>.jsonl`
next to the DB, emptied before launch and deleted at the end) and `services/uploadrr_events.py` follows that JSON Lines file.
Once an `inicio` event is read, events decide phases, steps, `torrent_subido`, the result and the qBittorrent outcome, and stdout
is only logged; the exit code must agree (no `resultado`, `ok:false`, or exit ≠ 0 with `ok:true` are all failed jobs;
`subido`, when present, is kept and authoritative). `fase` `envio` (`empieza` right before the upload POST, `hecha` once the
tracker answered) sets and clears `upload_jobs.post_iniciado_at`: a job that ends with it and no `torrent_subido` has an
uncertain result (`comun.resultado_incierto`), its retry and a new queued upload of that item to that tracker
(`queue_upload_for_item` answers `status` "incierta" with its `incierta_job_id`; a batch skips it) need `confirmar_incierta`
(for a new upload, with that attempt as `confirmado_job_id`: a newer latest attempt is warned about again), and Cancelar waits `ESPERA_ENVIO` s
for the answer first. Without `inicio` (old Uploadrr, unwritable path) the text path runs
unchanged. The schema copy is `tests/fixtures/contrato_eventos.json`, with the golden `.jsonl` beside the `.txt` ones;
`test_transcripcion_dorada_uploadrr.py` compares both with the originals in `uploadrr/` (those rule). Uploadrr exits 0 only if something was uploaded (any other code is a failed job), and after
a successful upload prints `Torrent URL: …`.

## Resume and cross-tracker reuse

Resuming: Uploadrr prints `Step done: screenshots` / `Step done: torrent` (plain `print`) and
the app stores them (`upload_jobs.pasos_uploadrr_json`, with `Torrent URL:` as `tracker`); a retry that reuses the
previous job's prepared files, when that job itself launched Uploadrr, sets `reanuda_uploadrr` and launches with `--resume` (`upload_steps.py`). Without
`--resume`, Uploadrr wipes its `tmp/<name>` first, so a re-prepared file never meets a stale `BASE.torrent`. With it,
it also wipes a `tmp/<name>` whose `meta.json` records another file's `path`, and the app trusts that directory's
`BASE.torrent` and screenshots only when that `path` is the file's (a symlink's target; `tmp_es_del_fichero`).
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
with that content (`seeding_qbit.content_infohashes_by_path`), then `<TK>:<id>` for every completed upload of it to another tracker;
Uploadrr builds it from the first that works (same pieces; `base_no_coincide` / `base_sin_torrent` otherwise), so a tracker that is down doesn't block it.
The screenshots survive that too: at the end of every job the app stores the hosted URLs of its `image_list` and the
file's fingerprint as `upload_artifacts` (`captura`, `huella_capturas`; `upload_execution/capturas_alojadas.py`), and
such a job whose `tmp/<name>` is gone gets them back in a fresh `meta.json` before launch (Uploadrr skips entries
that already have a URL), only for the same fingerprint and hosts in the target's `Tracker.hosts_imagen` (a copy of
its `allowed_imghosts`, empty = any); otherwise Uploadrr makes them again.

Each upload lives in its tracker's folder, `<uploads folder>/<TRACKER>/<name>` (`upload_folder.tracker_folder`; the folder is
the Uploadrr code). Content another tracker already seeds is hard linked there, not prepared again
(`upload_queue._enlazar_en_su_carpeta`, `upload_folder.link_tree`), so each upload is deleted on its own. The paths differ but the
content is one: `upload_folder.same_content` (same name and same inodes) decides whose `tmp/<name>`, screenshots and pieces
it is, and Uploadrr's `mismo_contenido` (`uploadrr/src/utils/meta.py`) must agree. Both uploads share one path, as before, when it can't
be linked, when the target name in that folder has no owner, and in the copies of an upload made outside eMuwarr. What a failed
try to another tracker left under the same name is removed before preparing (`_left_in_other_folders`), so it doesn't count as
sharing the original; not if that upload may be on its tracker. Uploads
from before this seed from the uploads folder itself and are never moved; one to the same tracker still counts as taken there.

«Subir también a…» (`services/also_upload.py`) creates those jobs for a completed upload to any tracker, to any other
with a key, never its own (`copia_de_job_id`: same content and name or fail, no fingerprints needed for old uploads; a copy
to eMuwarez gets its language rule at enqueue, since it skips the wizard) after checking qBittorrent has that torrent
at 100 % with the uploads-folder file as `content_path` (`seeding_qbit.completo_en_qbit`). An upload made outside eMuwarr
enters it from the «Subidas hechas fuera» view (`external_uploads.also_upload`) as a completed row with
`adoptada_qbit_hash` whose `prepared_path` is qBittorrent's content wherever it is (inside `allowed_roots`), used in place, with the library's
fingerprints (`upload_queue.library_fingerprints`; a movie seeded as a folder of its own isn't offered yet); its copies take their
base only from that torrent (`QBIT:<adoptada_qbit_hash>`) or the tracker .torrent of an upload of that file, and keep the report's duplicate checks
(`external_uploads.already_yours_on`). The view keeps the last reading of a tracker that is paused or has no key now (`not_read_now`). A folder torrent matched only by size and name is «to review» unless the library's
files are hardlinks of the ones in it (then it counts as the library's own). Opening the view takes the last check's
answer and starts another in the background (`subidas-externas` tells the view when one changed); sending looks at the
files then. Each upload is sent with its trackers, the doubts shown for each (`doubts`) and what it was matched to (`match`): one
matched to something else since, or with a doubt it didn't show, is skipped and has to be ticked again. A copy of an adopted upload (or of its copies) to
eMuwarez takes eMuwarez's nomenclature instead of its name (`_titulo_de_la_copia`).

## qBittorrent and moderation

«Reenviar a qBittorrent» (`upload_execution/reenvio_qbit.py`) launches the same argv plus `--resume --solo-cliente <id>`:
Uploadrr only re-adds that torrent of the `-tk` tracker to qBittorrent, exits 0 only if it was added and never prints `Torrent URL:`.
After a normal upload, a `cliente` event with reason `faltan_ficheros`/`error_ficheros` (qBittorrent took it but can't read
the files; `ruta` says where it looks) fails the `qbittorrent_add` phase with `comun.mensaje_qbit_fallo`; the upload itself stays completed.
eMuwarez hides every new upload until a moderator approves it (up to a day): `/api/torrents/<id>` is a 404 and the
`uploader=` search leaves it out, so `my_torrents.pending_moderation` flags a completed, non-anonymous upload
missing from a later «Tus subidas» read. `upload_followup.py` compares each read with the previous one: it notices when a
pending upload gets listed, and when one is gone (listed before, missing from two reads in a row) or still unlisted after
3 days, both confirmed by a 404 of `/api/torrents/<id>` (at most 5 of those per tracker and read). The API gives no
moderation status or reason, so rejected and removed look the same. The first read marks old missing uploads silently.
`seeding_watch.py` (hourly task, qBittorrent only) gives one grouped notice for uploads with missing files or an error in
two reads at least 10 minutes apart. What its first read finds broken is marked silently, except uploads of the last day.
