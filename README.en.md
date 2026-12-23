# eMuwarr

**English** · [Español](README.md)

[![CI](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Kisnov/eMuwarr/actions/workflows/github-code-scanning/codeql/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/security/code-scanning)
[![Coverage](https://codecov.io/gh/Kisnov/eMuwarr/branch/dev/graph/badge.svg)](https://app.codecov.io/gh/Kisnov/eMuwarr/tree/dev)
[![Review: CodeRabbit](https://img.shields.io/coderabbit/prs/github/Kisnov/eMuwarr?label=CodeRabbit&labelColor=171717&color=FF570A)](.coderabbit.yaml)
[![Last commit](https://img.shields.io/github/last-commit/Kisnov/eMuwarr/dev?label=last%20commit)](https://github.com/Kisnov/eMuwarr/commits/dev)
[![Image](https://img.shields.io/github/v/release/Kisnov/eMuwarr?label=image&logo=docker&logoColor=white&color=2496ED)](https://github.com/users/Kisnov/packages/container/package/emuwarr)
[![Downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Finsignias%2Fdescargas.json)](https://github.com/Kisnov/eMuwarr/pkgs/container/emuwarr/versions?filters%5Bversion_type%5D=tagged)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Fdev%2Fpyproject.toml&logo=python&logoColor=white&color=3776AB)](pyproject.toml)
[![Node 26](https://img.shields.io/badge/node-26-5FA04E?logo=nodedotjs&logoColor=white)](frontend/package.json)

A self-hosted web app to upload to **eMuwarez** and other UNIT3D trackers what you already have in **Radarr** and
**Sonarr** or in a folder. It tells you what you can upload, builds the name the tracker asks for,
uploads the torrent and leaves it seeding in qBittorrent. All from the browser.

The interface is in Spanish by default, since its users come from Spanish trackers. To use it in English or Catalan,
pick **English** or **Català** in Configuración → Interfaz → Idioma (Settings → Interface → Language) and save. The screenshots below show the
Spanish interface.

![Dashboard with sample data](docs/capturas/panel-animado.webp)

**On this page:** [How it works](#how-it-works) · [Trackers](#trackers) ·
[Your library](#what-it-touches-in-your-library) · [What you need](#what-you-need) ·
[Screens](#screens) · [Quick start](#quick-start-docker-compose) ·
[Paths](#paths-the-only-tricky-part) · [Versions](#versions-and-rolling-back) · [Without Docker](#without-docker) ·
[Development](#development)

## How it works

1. **Syncs** your Radarr and Sonarr library, plus the catalogue and open requests of every tracker you have a key for.
2. **Cross-checks** the three: what you have that the tracker doesn't, and which requests you can fill (and their bounty).
3. **Prepares** the upload: builds the name with eMuwarez's naming rules, checks the tracks and links the files into
   an uploads folder, without touching the names in your library.
4. **Uploads** with [Uploadrr](uploadrr/), which ships inside the image: screenshots, torrent, upload to each chosen
   tracker and adding it to qBittorrent, with live progress.

MKV, MP4 and TS files can be uploaded, and full Blu-rays, as an ISO or a folder (`BDMV`): the upload carries its BDInfo
report and the screenshots come from the disc itself. Full DVDs go as a folder (`VIDEO_TS`). Full disc uploads are in
beta. A disc inside a pack can't: the format check says so before preparing anything.

**Without Radarr or Sonarr:** in Instances, add a **manual folder** (for example `/data/torrents/manual`) and put the
videos there. When it scans the folder, the app reads each file name for the title, year, season and episode, source
and group, and looks up the TMDb entry. You confirm it in the Library (or confirm all the suggested ones at once) and
from then on it uploads like everything else. The folder has to be on the same disk as the uploads folder and inside
the allowed paths.

## Trackers

- **Uploads enabled**: eMuwarez, N.O.B.S, Milnueve, Torrenteros, DarkPeers, OnlyEncodes+, ReelFliX and InfinityHD.
- **Still to be validated with real uploads**: DarkPeers, OnlyEncodes+, ReelFliX and InfinityHD.
- **Partial integration**: Lat-Team lets you browse its catalogue and profile. Uploads will be enabled once the
  categories, types and resolutions of its upload form are verified.

eMuwarez is the main tracker and has its own section in Settings. The others are turned on by entering their API key
in Settings → Other trackers; that is also where each group's marks go (Personal release, anonymous), which start as
eMuwarez's. Full Blu-ray and DVD uploads are in beta.

- **One upload per tracker.** In the upload wizard's Summary and in "Batch upload" you tick which trackers it goes to.
  They all use the same file in the uploads folder, the same name and the same pieces: the file is hashed once and the
  torrents work for cross-seeding.
- **Each tracker's rules.** eMuwarez requires Spanish (Spain) audio or subtitles; N.O.B.S accepts Spanish, Latin
  American Spanish or original-language with Spanish subtitles, and Milnueve also Catalan. Anime goes to the anime
  categories and, on Milnueve, what only has Catalan or Latin American Spanish goes to its own. N.O.B.S and Milnueve
  have no SD type: an SD copy (a DVD) goes there as an Encode. The other trackers' rules are in
  [`docs/trackers-ids.md`](docs/trackers-ids.md). Nothing is uploaded to a tracker that doesn't accept it, and the
  Summary says why.
- **What's already there.** The Summary shows what each chosen tracker already has of the same title and whether yours
  is better. In a batch, a tracker that already has it as good or better is skipped for that upload.
- **"Also upload to…".** An upload completed with eMuwarr can be uploaded to another tracker you have a key for, from
  its detail page or by picking several in Uploads, without preparing or hashing anything again. It first checks that
  qBittorrent has the whole torrent. The dialog ticks them all at once or by series; it says which tracker doesn't
  accept each one and why, and one that doesn't clearly improve on what that tracker already has is ticked by hand.
- **Each tracker on its own.** The catalogue, requests, "Your uploads" and the profile are read from each tracker with
  its own key and API limit. In Uploads and Requests, rows from another tracker carry its logo.

The app talks to each tracker through an adapter, so others can be added.

## What it touches in your library

- **A library file's name is never changed.** The release name is carried by its link in the uploads folder, which
  is where qBittorrent seeds from.
- **The link is a hardlink**: it takes no disk space. If the uploads folder is on another disk (or another of the
  cases in [Paths](#paths-the-only-tricky-part)), it becomes a symlink, and the upload's check says so.
- **The tracks and internal title** of an MKV (depending on the "Rename/Sort tracks" mode) are edited in place only
  if the file has a single link, that is, if no torrent shares it. If it is shared, a reflink copy in the uploads
  folder is edited instead, which only takes the space of what changes. If the disk doesn't support reflinks, or with
  "Never make reflink copies" (Settings → Upload), those edits are skipped with a notice and the file is uploaded as is.
  Reordering the tracks of a shared file is always skipped.
- **What already seeds isn't redone**: uploading to another tracker reuses the same file, and deleting an upload or a
  batch doesn't remove a link another one uses.

## What you need

- A machine with **Docker** (24+ with Compose v2). The image brings everything else.
- **Radarr** and/or **Sonarr** with your library, or a **manual folder** with what you want to upload without them.
- An **eMuwarez** account with its API key, and a **TMDb** API key (free). To also upload to another tracker, an
  account there with its API key, which goes in Settings → Other trackers.
- **qBittorrent**, seeing the uploads folder at the same path as this container.
- The media and the uploads folder on the **same filesystem**, so the upload is a hardlink and doesn't take double
  the space.

The keys are entered in the web setup wizard the first time you open it; they don't go in any file.

## Screens

### Dashboard

What you can upload today. At the top, your account on each tracker you have a key for (ratio, uploaded, buffer,
BON), one card with its logo per tracker if you have more than one. "Ready to upload" lists the requests you can
already fill, sorted by bounty; "In progress", the running uploads and the latest finished ones. It's the screenshot
above.

### Library

Your movies and series, with their status, whether they have Spanish, the release group and whether they are already
on eMuwarez. The filters are in the header, and a combination is saved as a **view**. "Select" ticks several and
uploads them as a batch.

![Library](docs/capturas/biblioteca.webp)

Each title's details page gathers its status, the technical data (resolution, source, codecs, languages) and its
identifiers, with "Upload" one click away.

![A movie's details in the Library](docs/capturas/ficha.webp)

### Requests

The open requests of every tracker you have a key for, cross-checked with what you have and grouped into "Ready to
upload", "Partial", "You don't have it" and "Closed", highest bounty first. The details page compares what they ask
for with your copy, and its "Upload to" opens the wizard for the request's tracker.

![A request ready to upload](docs/capturas/peticion.webp)

### Upload

A three-step wizard (content, name and tracks, summary) checks the content, proposes the name (season packs too) and
shows what each chosen tracker already has of the same title before you press "Upload".

![The upload wizard reviewing the tracks](docs/capturas/pistas.webp)

### Uploads

All your uploads, with their group, request, status and how seeding is going in qBittorrent. Uploads of the same
content to several trackers are grouped, each with its tracker's logo.

![Uploads](docs/capturas/subidas.webp)

An upload's detail page opens on the result: the eMuwarez link, the seeding status and where the time went. If it
fails, it is retried from the step that failed; if the torrent reached eMuwarez but not qBittorrent, "Resend to
qBittorrent" adds it again without uploading anything.

![A completed upload's detail page](docs/capturas/subida.webp)

### And also

- **Stats**: your ratio, uploaded, downloaded and bonus, day by day.
- **Guide**: every field of eMuwarez's naming rules, with examples.
- **Tasks**: periodic sync, instance watching, automatic backups and new-version notices.
- **Instances**: your Radarr and Sonarr, and your manual folders.
- **Logs**: the app's logs and each upload's, with secrets masked.
- **Settings**: keys (the other trackers' in Other trackers), qBittorrent, image providers, notifications
  (Discord, Telegram, webhook), a widget for [Homepage](https://gethomepage.dev), the interface language, diagnostics
  and backups.
- **Ctrl+K** opens a palette to jump to a section or a title. On narrow screens the menu is a drawer.

<details>
<summary><strong>Everything it does, in detail</strong></summary>

- **Dashboard**: what you can upload today. At the top, your profile on each tracker you have a key for (ratio,
  uploaded, downloaded, buffer, BON…), one card per tracker when there are several, and a single "Sync all" (library,
  catalogue and requests, one after another). "Ready to upload" lists the requests you can already fill, by bounty,
  with each copy's release group and languages; "Upload" opens the wizard on the request. "In progress" shows the
  running uploads and the latest finished ones. A "Needs attention" band warns when eMuwarez or TMDb return errors
  (an expired key, for example), about instances that are down, failed uploads and a new version. Each figure in the
  strip at the bottom leads to its section.
- **Library**: Radarr/Sonarr movies and series with their status (Available, Missing, Uploading, Uploaded, Error) and
  whether they have Spanish (Both, Audio, Subs, No). Under the title, each row has a line with the type, resolution,
  source, provider, codec and languages, and the **release group** on the right. The filters are in the header, with
  several options at once, and a combination of filters and sort order is saved as a **view** to come back to with one
  click. Each item's details page has MediaInfo, tracks, seasons and episodes, the release group and the request it
  fills.
- **Requests**: the open requests of every tracker you have a key for, cross-checked with what you already have (with
  that tracker's language rules), grouped by what you can do: "Ready to upload", "Partial", "You don't have it" and
  "Closed" (claimed, filled or already uploaded), highest bounty first. The Author column is hidden unless you turn it
  on. They sync once a day, and "Fill request" opens the request with the torrent URL already copied when an upload
  finishes.
- **Uploads**: a step-by-step wizard (content, name and tracks, **summary**) checks the content, builds the name (season
  packs too) and launches Uploadrr. The summary shows what gets uploaded (name, files, category, request, tracks and
  copy type), the trackers it goes to (one upload per tracker) and what each one already has of the same content,
  with whether yours is better, equal or worse, before you press "Upload". Several seasons or episodes picked in the
  wizard are uploaded in a run, with "Upload all". Optionally it renames and reorders the tracks (four modes; "Rename
  only" by default). A finished upload's detail page opens on the result (eMuwarez link, seeding status in qBittorrent
  and where the time went); if it fails, it is retried from the step that failed, and if the torrent reached eMuwarez
  but not qBittorrent, "Resend to qBittorrent" adds it again without uploading anything. Live progress, a limit on
  parallel uploads and several saved upload groups for the tag; each group can be marked as Personal release or
  anonymous, and the upload's Summary lets you change that for that upload. "Select" in the Library ticks several
  movies, series or seasons and "Batch upload" queues them at once (a series opens into its seasons and only the ready
  ones go in as packs; the rest are listed with their reason), with their name, their checks and what each chosen
  tracker already has of each; on the Dashboard, "Select" in "Ready to upload" does the same with the requests (each
  upload linked to its request) and the other ideas, and in Requests, with the requests that can already be uploaded.
  From the Library, each upload is linked to the open request it fills if there is exactly one. In Uploads a batch is
  followed, cancelled, retried or deleted as a whole (the ones still queued or uploading aren't deleted). If five in
  a row to one tracker fail for the same reason (a key that no longer works, for example), the rest queued for that
  tracker aren't launched, and the batch says why. "Also upload to…" in Uploads uploads several completed uploads to
  another tracker, as a batch. In Settings → Notifications you choose whether a batch notifies once per upload or once
  when it finishes, with the summary.
- **Stats**: your ratio, uploaded, downloaded and bonus in charts, day by day (with several trackers, you choose
  which), next to the library and requests figures, and "Your uploads" on each tracker.
- **Guide**: every field of eMuwarez's naming rules, with examples and where the app takes it from.
- **Tasks**: periodic library and requests sync, instance watching (it syncs a Radarr or Sonarr when it answers
  again), nightly maintenance with automatic backups and a new-version notice in the bell.
- **Instances**: your Radarr and Sonarr, and your manual folders.
- **Logs**: the app's logs and each upload's, with secrets redacted.
- **Settings**: a section index with search and a save bar that counts the changed fields. TMDb, eMuwarez and image
  host keys (checked against the provider), the other trackers' with each group's marks (Other trackers),
  qBittorrent, path mapping, notifications (Discord, Telegram, webhook), a widget for
  [Homepage](https://gethomepage.dev) with its own read-only key, the interface language (Spanish, English or Catalan),
  diagnostics, backup and maintenance. Restoring a backup is refused while uploads are running, and it first saves
  what was there: restoring that copy undoes the restore.

</details>

## Quick start (Docker Compose)

Requires Docker 24+ with Compose v2, on amd64 or arm64. No need to clone the repo: copy this into a
`docker-compose.yml` and change the volume paths.

```yaml
services:
  emuwarr:
    image: ghcr.io/kisnov/emuwarr:latest
    container_name: emuwarr
    restart: unless-stopped
    init: true
    user: "1000:1000"   # the owner of your media (PUID:PGID)
    ports:
      - target: 9494
        published: "9494"
        host_ip: "${EMUWARR_BIND_IP:-127.0.0.1}"
    environment:
      TZ: Europe/Madrid
      UPLOADRR_UPLOADS_DIR: /data/uploads/emu   # uploads folder, on the media's disk
    volumes:
      - /srv/emuwarr/config:/config   # database and settings
      - /srv/data:/data               # Radarr/Sonarr media and the uploads folder
```

Each running upload can take one core and about 0.8 GB of RAM: if you limit the container (`cpus`, `mem_limit`),
also adjust "Maximum parallel uploads" in Settings → Upload. On ARM, preferably 2 GB or more and one upload at a time.

Start it:

```bash
docker compose up -d
```

On the machine running Docker, open `http://127.0.0.1:9494`: the setup wizard opens on its own.
To connect from another device, set `EMUWARR_BIND_IP` in `.env` to the server's private LAN or VPN address.
Do not forward the port from your router. See [Web access](docs/DEPLOYMENT_DOCKER.md#acceso-web).

<p align="center"><img src="docs/capturas/asistente.png" width="460" alt="The setup wizard's welcome screen"></p>

> The API keys (TMDb, eMuwarez, Radarr/Sonarr…) are set in the web wizard or in Settings, never in the compose file.

### Paths: the only tricky part

- **The uploads folder** (`UPLOADRR_UPLOADS_DIR`) has to be on the same filesystem as the media. When a hardlink
  can't be created (another filesystem, a CIFS or NFS mount that doesn't support them, or the file's link limit), the
  app creates a symlink, and it only seeds if qBittorrent can resolve where it points. Without the variable, the
  folder is `/config/Uploadrr/uploads`, usually on another disk.
  With media on several disks, the other disks' folders go in `UPLOADRR_EXTRA_UPLOADS_DIRS` (see
  [docs/DEPLOYMENT_DOCKER.md](docs/DEPLOYMENT_DOCKER.md)).
- **Create it before starting**, owned by the same user as `user:`: if `/srv/data` belongs to root, the container
  can't create it and uploads are left unprepared.

  ```bash
  mkdir -p /srv/data/uploads/emu
  chown 1000:1000 /srv/data/uploads/emu   # the one in `user:`
  ```
- **qBittorrent** has to see the uploads folder at the same path as this container. If you want "Open in
  qBittorrent" on a completed upload's detail page, set the *Public WebUI URL* in Settings → qBittorrent (the one your
  browser uses, without username or password; optional).
- **If Radarr/Sonarr see the media at another path** than this container, add a rule in Settings → Diagnostics →
  *Path mapping (remote library)*.
- **Allowed paths** (Settings → *Library access*) is `/data` by default. If you mount the data root at another path,
  put it there.

![Settings: eMuwarez, TMDb, qBittorrent, providers and other settings](docs/capturas/configuracion.webp)

### Versions and rolling back

The image is published with several tags; the one in `image:` is the one the compose file uses:

| Tag | What it is | What for |
|---|---|---|
| `latest` (default) | The latest published version | Normal use. Update with `docker compose pull && docker compose up -d` |
| `1.0.0` | A specific version (the ones tagged `v1.0.0` in the repo) | Staying on it, or going back if the new one fails |
| the commit sha | The same image of that version, by its commit | Pinning exactly one commit |
| `dev` | The tip of the `dev` branch: built on every change, and with every published version too | Trying a fix before it ships; never behind `latest` |

Versions are published by the *Publicar versión* workflow (by hand, or only on odd days of the month when there are
enough changes, always after the tests pass) or by `scripts/desplegar.sh` from your machine.

```yaml
    image: ghcr.io/kisnov/emuwarr:1.0.0
```

If the new version changed the database schema, the old version won't start and says so in the log: the database is
no longer its own. Before migrating, the app leaves a copy in `/config/backups/pre-migracion-*.db` (the last three).
To go back, stop the container, copy that file over `/config/emuwarez_uploadrr.db`, delete any
`emuwarez_uploadrr.db-wal` and `-shm` next to it and start the old version; whatever was done since the update is
lost.

### Building the image yourself

```bash
git clone https://github.com/Kisnov/eMuwarr.git
cd eMuwarr
cp .env.example .env
docker compose -f docker-compose.example.yml build
docker compose -f docker-compose.example.yml up -d
```

> Uploadrr is packaged inside the image: there is nothing to mount or configure separately for it. Its `config.yaml`
> and temporary files persist under the `/config` volume.

Without CI minutes, or to try a commit, build the image on your machine, save it and load it on the server, without
going through the registry:

```bash
git -c core.autocrlf=false archive HEAD | docker build -t ghcr.io/kisnov/emuwarr:dev   --build-arg APP_COMMIT=$(git rev-parse HEAD) -
docker save ghcr.io/kisnov/emuwarr:dev | gzip > emuwarr-dev.tar.gz
# On the server, with `:dev` in `image:`: load the image and recreate the container without pulling anything
docker load -i emuwarr-dev.tar.gz && docker compose up -d --pull never
```

## Without Docker

Needs Python 3.12+, Node 26, `mediainfo`, `ffmpeg`, `mkvtoolnix` and Uploadrr's dependencies
(`pip install -r uploadrr/requirements.txt`). Its path goes in the `uploadrr.path` setting, `/opt/Uploadrr` by
default: point it at the `uploadrr/` folder. Also copy `uploadrr/data/backup/example_config.yaml` to
`uploadrr/data/config.yaml`: without it, the first upload fails.

```bash
pip install -e ".[web]"
(cd frontend && npm ci && npm run build)
python3 emuwarez_uploader.py web serve --host 0.0.0.0 --port 9494
```

The CLI also has a command for each action of the web app (sync, list library and requests, build the name,
upload…): see [`README_CLI_READY.md`](README_CLI_READY.md) (in Spanish).

## Development

```bash
# Backend, on Linux (hardlinks, mediainfo, mkvtoolnix): ~5200 tests
pip install -e ".[web,dev]"
python -m pytest tests -q -p no:cacheprovider

# Uploadrr, from its folder (its conftest blocks network and subprocesses)
(cd uploadrr && pip install -r requirements.txt pytest pytest-cov && python -m pytest tests -q -p no:cacheprovider)

# Frontend
cd frontend && npm ci && npx tsc --noEmit && npm run lint && npx vitest run && npx vite build
```

On every PR, CI runs `ruff`'s serious rules, the backend tests with a minimum coverage of 78 %, Uploadrr's tests and
the frontend's `tsc`, `eslint`, `vitest` and `vite build`. It uploads coverage, test results and the bundle size to
[Codecov](https://app.codecov.io/gh/Kisnov/eMuwarr): new or changed lines in `emuwarez_uploadrr/` need 70 % coverage.
The *Bundle* workflow uploads the bundle size of each push to `dev` that touches `frontend/`, so PRs have something
to compare with. A PR that only touches `frontend/`, `docs/` or `.md` files limits the backend tests to the ones that
mention the frontend, with no coverage minimum. If it touches `.github/`, [zizmor](https://docs.zizmor.sh) checks the
workflows and `dependabot.yml`. The *Claude* workflow answers when the maintainer posts a new comment with `@claude`
on an issue, a PR or a PR's code (mentioning it in the description is not enough).

Interface text is written in Spanish and wrapped in `t()` (`frontend/src/i18n/`), with its English in
`frontend/src/i18n/en/<area>.ts` and its Catalan in `frontend/src/i18n/ca/<area>.ts`; a test fails when an entry is
missing or no longer used.

Dependabot proposes new versions every week for pip (the app and `uploadrr/`), npm, the `Dockerfile` base image and
GitHub Actions, once they have been out for 7 days: minors and patches together in one PR per ecosystem, and each
major version in its own. Security updates don't wait those 7 days: they arrive as soon as an advisory has a fixed
version. *Fusionar Dependabot* merges only patch and minor PRs (except for 0.x packages) when all their checks pass;
majors and base-image updates wait for a manual review.

[`AGENTS.md`](AGENTS.md) holds the architecture rules and the contract with Uploadrr (arguments, `config.yaml` keys and the output
lines that are parsed): if you change one side, change the other in the same PR.

## Documentation

These are in Spanish:

- [`docs/DEPLOYMENT_DOCKER.md`](docs/DEPLOYMENT_DOCKER.md): step-by-step Docker deployment and troubleshooting.
- [`docs/source_engine.md`](docs/source_engine.md): the source detection engine and naming.
- [`docs/trackers-ids.md`](docs/trackers-ids.md): each UNIT3D tracker's category, type and resolution ids, and its
  rules.
- [`README_CLI_READY.md`](README_CLI_READY.md): the CLI reference, generated with `scripts/referencia_cli.py`.

## Stack

- Backend: Python (FastAPI) + SQLite.
- Frontend: React + Vite + TypeScript, served as static files by the backend.
- Integrations: Radarr, Sonarr, TMDb, eMuwarez and other UNIT3D trackers, Uploadrr, qBittorrent.

## Reporting something

Open an [issue](https://github.com/Kisnov/eMuwarr/issues/new/choose) with the bug or suggestion template. For a bug,
include the version (Settings → Diagnostics → *Version*), what you did, what you expected and what happened, and the
log from the **Logs** page (with a screenshot if it's something visual). Don't paste API keys, passkeys or tokens. A
security issue goes through a private advisory, not an issue: see [`SECURITY.md`](SECURITY.md).

## License

Free software under the [GNU General Public License v3.0](LICENSE) or later (GPL-3.0-or-later). You can use, study,
modify and redistribute it; if you distribute a modified version, it has to stay GPL with its source available. It
comes with no warranty of any kind.

## Thanks

eMuwarr grew out of eMuwarez Uploadrr, the original project by Alvaro (Rovaal-code). He created the app everything
else was built on and gave permission to publish it as free software. Thanks for your work, Alvaro.
