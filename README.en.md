<div align="center">

<img src="frontend/public/favicon.svg" width="88" alt="">

# eMuwarr

**Upload what you already have in Radarr and Sonarr to your trackers, without preparing each upload by hand.**

**English** · [Español](README.md)

[Install](#install) · [Guide](docs/guide.en.md) · [Videos](https://kisnov.github.io/eMuwarr/#videos) and [website](https://kisnov.github.io/eMuwarr/) (in Spanish)

<img src="docs/readme/en/demo.webp" width="100%" alt="Demo: a request ready to upload, the name and tracks, the chosen trackers, what each one already has and the live upload until it completes">

[![CI](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Kisnov/eMuwarr/actions/workflows/github-code-scanning/codeql/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/security/code-scanning)
[![Coverage](https://codecov.io/gh/Kisnov/eMuwarr/branch/dev/graph/badge.svg)](https://app.codecov.io/gh/Kisnov/eMuwarr/tree/dev)
[![Security](https://sonarcloud.io/api/project_badges/measure?project=Kisnov_eMuwarr&metric=security_rating&branch=dev)](https://sonarcloud.io/summary/overall?id=Kisnov_eMuwarr&branch=dev)
[![Reliability](https://sonarcloud.io/api/project_badges/measure?project=Kisnov_eMuwarr&metric=reliability_rating&branch=dev)](https://sonarcloud.io/summary/overall?id=Kisnov_eMuwarr&branch=dev)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18880/badge)](https://www.bestpractices.dev/projects/18880)
[![Image](https://img.shields.io/github/v/release/Kisnov/eMuwarr?label=image&logo=docker&logoColor=white&color=2496ED)](https://github.com/users/Kisnov/packages/container/package/emuwarr)
[![Downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Finsignias%2Fdescargas.json)](https://github.com/Kisnov/eMuwarr/pkgs/container/emuwarr/versions?filters%5Bversion_type%5D=tagged)

</div>

eMuwarr is a self-hosted web app for UNIT3D trackers. It checks your library against each tracker's catalogue and requests, and tells you what you can upload today. You choose and review. eMuwarr prepares the name, the screenshots and the torrent, uploads it and leaves it seeding in qBittorrent.

## What it does for you

- **Finds what to upload.** It sorts the requests you can already fill by reward, and points out what you have that the tracker is missing.
- **Gets the name right.** It builds it from each tracker's rules, and can rename the audio and subtitle tracks.
- **Warns you before uploading.** It checks languages, format and duplicates, and compares your copy with the ones already there.
- **Uploads to several trackers.** Every upload uses the same file, and a finished one can go to another tracker later.
- **Works in batches.** Pick movies, series or seasons, queue them and follow the progress live.
- **Respects your library.** Files keep their names, and with hardlinks an upload doesn't take double the space.

It also uploads full Blu-rays and DVDs (beta), notifies you on Discord and Telegram, and can answer questions from an [AI assistant](docs/mcp.md). It works with manual folders if you don't use Radarr or Sonarr. The interface is available in English, Spanish and Catalan.

## Screens

<table>
<tr>
<td width="50%" valign="top"><a href="docs/readme/en/library.webp"><img src="docs/readme/en/library.webp" alt="Movie library with quality, languages and tracker status"></a><br><strong>Library</strong>. What you have, its quality and whether the tracker has it.</td>
<td width="50%" valign="top"><a href="docs/readme/en/request.webp"><img src="docs/readme/en/request.webp" alt="A request ready to upload, compared with the copy in the library"></a><br><strong>Requests</strong>. What they ask for against your copy.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/readme/en/summary.webp"><img src="docs/readme/en/summary.webp" alt="Upload summary with the chosen trackers and the copies each one already has"></a><br><strong>Summary</strong>. What gets uploaded, where, and what is already there.</td>
<td width="50%" valign="top"><a href="docs/readme/en/uploads.webp"><img src="docs/readme/en/uploads.webp" alt="Upload history grouped by content"></a><br><strong>Uploads</strong>. The status of each one, grouped by content.</td>
</tr>
</table>

<sub>Demo data and sped-up timings. Photographs by NASA ([Earth](https://svs.gsfc.nasa.gov/30613/) and [Earthrise](https://science.nasa.gov/resource/image-earthrise/)), NASA/JPL ([Io](https://science.nasa.gov/photojournal/highest-resolution-picture-of-io/)), NASA/JPL-Caltech/STScI ([Orion](https://www.jpl.nasa.gov/images/pia01322-chaos-at-the-heart-of-orion/)), NASA/JPL/University of Arizona ([Jupiter](https://science.nasa.gov/photojournal/jupiter-great-red-spot-mosaic/)) and NASA/JPL-Caltech/Space Science Institute ([Saturn](https://science.nasa.gov/svs/true-saturn/)).</sub>

## Trackers

| Tracker | Uploads |
|---|---|
| eMuwarez, N.O.B.S, Milnueve, Torrenteros | Enabled |
| DarkPeers, OnlyEncodes+, ReelFliX, InfinityHD | Enabled, still to be validated with real uploads |
| Lat-Team | Not yet: catalogue and profile only, until its upload form is verified |

Is yours missing? If it runs UNIT3D, [open an issue](https://github.com/Kisnov/eMuwarr/issues/new/choose) or [add it yourself](docs/trackers.md#adding-a-unit3d-tracker). Issues in English are welcome.

## Install

You need Docker 24+ with Compose v2 on Linux (amd64 or arm64), an account on one of those trackers with its API key, and a free TMDb key. qBittorrent is optional.

1. Download the [docker-compose.yml](docker-compose.yml):

   ```bash
   mkdir emuwarr && cd emuwarr
   curl -fsSLO https://raw.githubusercontent.com/Kisnov/eMuwarr/main/docker-compose.yml
   ```

2. Change its `/srv/...` paths to yours and set `PUID` and `PGID` to the owner of your library. Create the config and uploads folders first, with that same owner.
3. Start it and open `http://127.0.0.1:9494` on the server. The wizard asks for your keys:

   ```bash
   docker compose up -d
   ```

> [!TIP]
> The app starts in Spanish. After the wizard, pick English in Configuración → Interfaz → Idioma and save.

> [!IMPORTANT]
> Keep the uploads folder on the same filesystem as your library, so hardlinks work, and let qBittorrent see it at the same path as eMuwarr.

To open it from another device, set `EMUWARR_BIND_IP` in a `.env` file to the server's private LAN or VPN address, and don't forward the port from your router. The guide covers [paths](docs/guide.en.md#paths-the-only-tricky-part), [versions and rolling back](docs/guide.en.md#versions-and-rolling-back) and [running without Docker](docs/guide.en.md#without-docker).

## Privacy and files

The database, settings and backups stay on your server, in the `/config` volume. The app connects to your integrations, the trackers, TMDb and the image host you set up. Enter the keys in the web interface and keep your backups private.

The release name goes on the link in the uploads folder, not on your library file. Depending on the track editing mode, the app can change the metadata of an MKV that no torrent shares. See [what it touches in your library](docs/guide.en.md#what-it-touches-in-your-library).

## Documentation

- In English: [guide](docs/guide.en.md), [architecture](docs/development.md), [adding a tracker](docs/trackers.md#adding-a-unit3d-tracker) and [local checks](docs/verification.md#local-checks)
- In Spanish: [Docker deployment and troubleshooting](docs/DEPLOYMENT_DOCKER.md), [Unraid and Synology](docs/INSTALAR_NAS.md), [tracker categories and rules](docs/trackers-ids.md), [CLI](docs/cli.md), [MCP](docs/mcp.md) and [AI assistant](docs/ia.md)

## Get involved

If eMuwarr saves you work, **[give it a star](https://github.com/Kisnov/eMuwarr)**: it helps more people find it.

Open an [issue](https://github.com/Kisnov/eMuwarr/issues/new/choose) for bugs and suggestions, with the version and the steps to reproduce. Before attaching the log, remove API keys, passkeys, tokens and personal data. Report security problems through a [private advisory](.github/SECURITY.md). To contribute code, start with the [contributing guide](.github/CONTRIBUTING.md).

## License

Free software under the [GNU General Public License v3.0](LICENSE) or later (GPL-3.0-or-later). You can use, study,
modify and redistribute it; if you distribute a modified version, it has to stay GPL with its source available. It
comes with no warranty of any kind.

## Thanks

eMuwarr grew out of eMuwarez Uploadrr, the original project by Alvaro (Rovaal-code), who created the app everything
else was built on and gave permission to publish it as free software. Thanks for your work, Alvaro.

The upload program (`uploadrr/`, [GPL-3.0](uploadrr/LICENSE)) builds on L4G's
[Upload-Assistant](https://github.com/L4GSP1KE/Upload-Assistant), CvT's
[Uploadrr](https://codeberg.org/CvT/Uploadrr) and ccx94's
[Uploadrr-EMU](https://codeberg.org/ccx94/Uploadrr-EMU).
