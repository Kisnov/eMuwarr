# UNIT3D trackers and catalog

Paths are relative to the repository root. App module paths start in `emuwarr/`.

## Adding a UNIT3D tracker

- Define the tracker in `uploadrr/data/trackers/<X>.json` (version 2, checked whole by
  `services/tracker_definition.py`, which refuses a key it doesn't know): `site` (id, name, url, `order`, `ids_checked`:
  true only once the ids were read from the upload form, left out it is false; `status`, `old_domains`),
  `rules` (`language` emu/spanish/english/latin plus `accepts_catalan`/`latino_category`, and for `english`
  `accepts_nordic`/`english_subtitles`/`original_audio`, read by `services/tracker_rules.py`; `banned_groups`,
  `movies_only` and `min_resolution`, checked first by `rules_for_upload`;
  `prefers_1080`/`prefers_1080_series`, read by the duplicate rule),
  `naming` (`emu`: eMuwarez's name as `-mt`; `uploadrr`: no `-mt`, so Uploadrr names it, the way `format`, `dub`, `language` and `replace` say),
  `validation` (advisory: what the Resumen and Uploadrr say about the name, screenshots, trailer and description),
  `image_hosts`, `upload` (`torrent_comment`, `logo`, `episode_screens`, `thumbnail_width`), `type_by_codec` and its ids
  (read from its `/torrents/create` form, never guessed; a row in [the tracker ID table](trackers-ids.md)). `services/trackers.py` builds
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
  English rules read `library_items.original_language` (from Radarr/Sonarr) to know whether content is in English; where
  a rule needs it and it is NULL (until the next sync), it blocks.
- No tracker is required, eMuwarez included: a tracker is offered as a destination when it has its key and its ids were
  checked (`trackers.para_subir`), and an upload asks for its own tracker's key (`trackers.motivo_para_no_subir`).
  The order of those lists says which one is first: `trackers.in_order` puts the principal tracker (setting
  `trackers.principal`, empty until someone chooses) before the rest, and `trackers.principal` is the first that can be
  uploaded to now. The user chooses it in Configuración → Trackers; the browser takes the first of `/upload/trackers` as
  the principal (`utils/elegibilidad.ts`), and the top bar links to its account (`utils/cuentaEmu.ts`). Never sort by
  eMuwarez. `trackers.POR_DEFECTO` is only the tracker of rows saved before there were
  several. The browser always names the tracker of checks, plans and uploads; a request without it is eMuwarez's only while no
  other principal is chosen, and a 422 otherwise (a tab from before an update: `uploads.named_tracker`).
  Removing a key goes through `settings.clear_setting`, which empties the old-name row too: otherwise it would come back.
  «Pausar» (`settings.is_paused`, `<prefix>.paused`) makes `settings.ajuste_de_tracker(..., "api_key")` read as missing,
  so a paused tracker is neither read nor offered anywhere; its key and data stay. Read a tracker's key only through that
  function (`saved_tracker_key` only says whether there is one), and say why with `trackers.hold_reason`.
- When a tracker closes, set `site.status` to `closed` in its file and never delete the file: old uploads need its name. Its key
  then reads as missing too, `emu.cliente` refuses to build a client for it and Uploadrr loads it for nothing, since its
  address may belong to someone else by then. Its uploads, statistics and history stay (`profile_history.trackers_with_figures`);
  its requests are deleted at startup (`requests.forget_closed_trackers`). When one changes domain, put the new one in `site.url`
  and the old host in `site.old_domains`: its old torrents are recognised by it (`seeding_qbit._dominios`).
  `tests/test_tracker_special_cases.py` counts the places that name eMuwarez apart: that number never goes up.

## Client and rate limits

- One UNIT3D client: every eMuwarez request, the app's (`emu.cliente`) and Uploadrr's (`Unit3d._cliente`), goes through
  `integrations/cliente_unit3d.py`. It builds URL and headers (`User-Agent: emuwarr/<version>`; `_lanzar_uploadrr` passes the
  version as `EMUWARR_VERSION`), sends the key only to the tracker's own origin and takes a slot in the limiter first. The key goes
  as `Authorization: Bearer` (the next UNIT3D only takes that); a 401/403 is retried once, with another slot, as `?api_token=`,
  unless it is a proxy's anti-bot challenge page (`tipo_de_respuesta`): the key can't get past it, and `emu.mensaje_de_rechazo`
  says so instead of blaming the key (401 key, 403 JSON permission or ratio, 403 HTML network block). A key rejected
  both ways (JSON 401) is remembered in memory (`emu.clave_rechazada`): long walks (catalog, requests, «Tus subidas»)
  fail without asking and the hourly profile read skips it, until a call with it works (the connection test,
  «Actualizar»), the key changes or the app restarts. A full walk whose first `meta` already says it has more than
  `max_pages` pages stops there, and so does a walk whose tracker gives back a page it already gave (`emu._comprobar_avance`;
Uploadrr's duplicate search, a next link it already followed): an error for that run, not a slot per page up to the
limit. A requests sync that hit a 429 keeps its hour, and «Forzar» still waits 15 min. The connection test («Probar
conexión», the wizard, the checks before an upload) has a wall-clock limit for its network part, DNS included
(`integration_tests.PLAZO_PRUEBA`).
  `uploadrr/src/utils/cliente_unit3d.py` is a byte-identical copy (`test_cliente_unit3d.py`; stdlib only, Python 3.9).
- TMDb keys travel in the URL query, and so do eMuwarez's on that retry. Never log or return a raw URL: use
  `integrations.base.url_sin_claves`.

The 30-calls-a-minute eMuwarez budget is shared by the server and every Uploadrr: `_lanzar_uploadrr` sets
`LIMITADOR_DIR` (`CONFIG_DIR/limitador`), and `integrations/limitador_compartido.py` and `uploadrr/src/utils/limitador.py`
must stay byte-identical (`test_limitador_compartido.py`); without `fcntl` or a usable directory each process counts alone
in memory (Uploadrr with at most `CAPACIDAD_SIN_FICHERO` a minute, both within the tracker's reported limit), and that
goes into the file once it works again.
Each tracker counts in its own file (`tracker` = its Uploadrr name: `emu.cliente(..., tracker="NOBS")`). UNIT3D counts
per user, not per key, and Prowlarr, autobrr or a second eMuwarr spend the same budget: every answer's
`X-RateLimit-Limit`/`-Remaining` goes to `limitador_compartido.sincronizar` (`apuntar_cuota` in `cliente_unit3d`), which
adds marks until the file counts what the tracker counts and lowers the capacity to the tracker's limit minus `MARGEN`.
Long walks stay at 15 a minute (`RESERVA`), and a 429 pause is always waited out, even past `ESPERA_MAXIMA_SUBIDA`.

## Catalog and duplicates

- The catalog sync (`services/emu_catalog.py`, button, daily «only new» task that also rereads `INCREMENTAL_EXTRA_PAGES` pages for late-approved uploads, monthly full task; a new task in `WAIT_FIRST_INTERVAL` waits its interval for its first run) reads every tracker with a
  key, in order and one after another, into `emu_catalog` under its `tracker`, each with its own key and API budget.
  eMuwarez is one more: without its key the others are read all the same. One 1/hour and 1/day throttle covers the whole
  run; a tracker's failure goes to `error_otros` and doesn't undo the others', and the run fails (and gives the throttle
  back, except after a 429) only when none could be read. The requests sync follows the same rules
  (`requests.trackers_to_read`: a key and a requests API). `library_items.emu_in_catalog`/`emu_aportes` stay eMuwarez's; «is it on X» is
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
