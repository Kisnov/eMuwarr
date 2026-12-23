# What a reviewer of this repository should know

For whoever reviews a PR, person or bot. Put real bugs (behaviour, data loss, security) ahead of style, and don't ask for
long comments or guards for impossible cases. The rules per path are in `.coderabbit.yaml` (`reviews.path_instructions`).
Keep this page short and current: drop a line when the code it describes changes.

## Project facts

- One self-hosted user, one server process, no replicas (the event bus is in memory). Each upload runs Uploadrr in
  its own process; the app serializes jobs for the same item, so a `tmp/<name>` dir belongs to one run at a time.
- The frontend in this repo is the API's only client and ships in the same image: request/response fields may change
  without aliases. Names that are stored or sent (tables, columns, settings keys, API routes, event names, the
  Uploadrr argv contract) keep their name unless a migration covers it.
- Trust documented API shapes (Radarr, Sonarr, UNIT3D, qBittorrent); handle null/absent only where the API allows it.
  Library sync writes what the current payload says, never keeps a stale column (Sonarr v3 never sends
  `originalLanguage`).
- Tracker base URLs are fixed in each tracker's file (`site.url`, read only from the app's own
  `uploadrr/data/trackers`) so an API key never goes to another host: don't suggest making them configurable. Never log
  or return a URL that may hold a key (TMDb, UNIT3D `api_token`, qui's `/proxy/<key>` path, which can appear without the
  host).
- Only the trackers with a file in `uploadrr/data/trackers/` are maintained in uploadrr/: a tracker is that file, with
  no class of its own.
- Language: UI text goes through `t()`/`tj()` in Spanish, English and Catalan; backend `t()`/`N_()` imported without aliases.
  Text is translated when written (process-wide language), so stored text keeps its language. Error messages are
  translated where raised. Server log templates and the app CLI stay Spanish (mixed-language log lines are fine);
  Uploadrr's own messages, logs and `--help` stay English. New identifiers are English, but new test names may stay
  Spanish to match their file. `docs/PLAN.md`, README and `docs/trackers-ids.md` are Spanish.
- Audio: `und`/empty is missing data; `zxx` means no dialogue and passes every tracker's language rule. A bare `spa`
  counts as Castilian when no region tag exists (Blu-ray playlists carry only ISO 639-2). For discs, the playlist or
  IFO language wins over MediaInfo's. Uploadrr expects DVD VOB/IFO names in upper case.
- Rate limiting: the shared limiter's capacity comes from `limitador_compartido.capacity(tracker)`; Uploadrr's
  in-process limiter is only a fallback when `LIMITADOR_DIR` is set but unusable. Duplicate searches for an upload are
  `subida` priority, not `recorrido`.
- Packages pinned by the app and required by Uploadrr are pinned with `==` to the same version in
  `uploadrr/requirements.txt`.
- jsdom has no layout or container queries: tests check the classes, not computed visibility. React `style` props
  are allowed under the CSP.
- The duplicate/trump conclusion (`emu_catalog.conclusion_duplicados`) is advice, not a block: the user may force an
  upload. Its `Compatible` status describes the file, not whether the request is still open.

## Accepted trade-offs

Decided by the maintainer: don't raise them again without a new circumstance.

- No bencode decoder to detect a corrupt `BASE.torrent` after its `torrent` step; no fingerprints of every DVD/BDMV
  file to detect in-place edits; no extra IFO/playlist reads on each disc-info cache hit.
- Retries and «Subir también a…» of uploads from before November 2026 work without preparation fingerprints.
- A disc folder holding a symlink is refused, not skipped.
- Settings connection tests may show a pending answer when the fields go A → B → A.
- A restore doesn't lock the upload queue (single user).
- `podar_tmp_de_uploadrr` checks only direct children (Uploadrr writes flat into `tmp/<name>`).
