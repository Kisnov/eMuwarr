<div align="center">

<img src="frontend/public/favicon.svg" width="88" alt="">

# eMuwarr

**Sube a tus trackers lo que ya tienes en Radarr y Sonarr, sin preparar cada subida a mano.**

**Español** · [English](README.en.md)

[Instalar](#instalar) · [Vídeos](https://kisnov.github.io/eMuwarr/#videos) · [Web](https://kisnov.github.io/eMuwarr/) · [Guías](#guías)

<img src="docs/readme/es/demo.webp" width="100%" alt="Demostración: una petición lista para subir, el nombre y las pistas, los trackers elegidos, lo que ya hay en cada uno y la subida en directo hasta completarse">

[![CI](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Kisnov/eMuwarr/actions/workflows/github-code-scanning/codeql/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/security/code-scanning)
[![Cobertura](https://codecov.io/gh/Kisnov/eMuwarr/branch/dev/graph/badge.svg)](https://app.codecov.io/gh/Kisnov/eMuwarr/tree/dev)
[![Seguridad](https://sonarcloud.io/api/project_badges/measure?project=Kisnov_eMuwarr&metric=security_rating&branch=dev)](https://sonarcloud.io/summary/overall?id=Kisnov_eMuwarr&branch=dev)
[![Fiabilidad](https://sonarcloud.io/api/project_badges/measure?project=Kisnov_eMuwarr&metric=reliability_rating&branch=dev)](https://sonarcloud.io/summary/overall?id=Kisnov_eMuwarr&branch=dev)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18880/badge)](https://www.bestpractices.dev/projects/18880)
[![Imagen](https://img.shields.io/github/v/release/Kisnov/eMuwarr?label=imagen&logo=docker&logoColor=white&color=2496ED)](https://github.com/users/Kisnov/packages/container/package/emuwarr)
[![Descargas](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Finsignias%2Fdescargas.json)](https://github.com/Kisnov/eMuwarr/pkgs/container/emuwarr/versions?filters%5Bversion_type%5D=tagged)

</div>

eMuwarr es una aplicación web autoalojada para trackers UNIT3D. Cruza tu biblioteca con el catálogo y las peticiones de cada tracker y te dice qué puedes subir hoy. Tú eliges y revisas. eMuwarr prepara el nombre, las capturas y el torrent, lo sube y lo deja sembrando en qBittorrent.

## Qué hace por ti

- **Encuentra qué subir.** Ordena por recompensa las peticiones que ya puedes cubrir y señala lo que tienes y falta en el tracker.
- **Pone el nombre correcto.** Lo genera según las normas de cada tracker y puede renombrar las pistas de audio y subtítulos.
- **Avisa antes de subir.** Comprueba idiomas, formato y duplicados, y compara tu copia con las que ya hay.
- **Sube a varios trackers.** Todas las subidas usan el mismo archivo, y una ya hecha se puede llevar después a otro tracker.
- **Trabaja por lotes.** Marca películas, series o temporadas, ponlas en cola y sigue el progreso en directo.
- **Respeta tu biblioteca.** Los archivos conservan su nombre, y con enlaces duros la subida no ocupa el doble.

También sube Blu-ray y DVD completos (beta), avisa por Discord y Telegram y se puede consultar desde un [asistente de IA](docs/mcp.md). Funciona con carpetas manuales si no usas Radarr ni Sonarr. La interfaz está en castellano, catalán e inglés.

## Pantallas

<table>
<tr>
<td width="50%" valign="top"><a href="docs/readme/es/library.webp"><img src="docs/readme/es/library.webp" alt="Biblioteca de películas con su calidad, idiomas y estado en el tracker"></a><br><strong>Biblioteca</strong>. Lo que tienes, su calidad y si ya está en el tracker.</td>
<td width="50%" valign="top"><a href="docs/readme/es/request.webp"><img src="docs/readme/es/request.webp" alt="Petición lista para subir, comparada con la copia de la biblioteca"></a><br><strong>Peticiones</strong>. Lo que piden frente a tu copia.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/readme/es/summary.webp"><img src="docs/readme/es/summary.webp" alt="Resumen de la subida con los trackers elegidos y las copias que ya tiene cada uno"></a><br><strong>Resumen</strong>. Qué se sube, a dónde y qué hay ya allí.</td>
<td width="50%" valign="top"><a href="docs/readme/es/uploads.webp"><img src="docs/readme/es/uploads.webp" alt="Historial de subidas agrupadas por contenido"></a><br><strong>Subidas</strong>. El estado de cada una, agrupadas por contenido.</td>
</tr>
</table>

<sub>Datos de demostración y tiempos acelerados. Fotografías de NASA ([Tierra](https://svs.gsfc.nasa.gov/30613/) y [Earthrise](https://science.nasa.gov/resource/image-earthrise/)), NASA/JPL ([Ío](https://science.nasa.gov/photojournal/highest-resolution-picture-of-io/)), NASA/JPL-Caltech/STScI ([Orión](https://www.jpl.nasa.gov/images/pia01322-chaos-at-the-heart-of-orion/)), NASA/JPL/University of Arizona ([Júpiter](https://science.nasa.gov/photojournal/jupiter-great-red-spot-mosaic/)) y NASA/JPL-Caltech/Space Science Institute ([Saturno](https://science.nasa.gov/svs/true-saturn/)).</sub>

## Trackers

| Tracker | Subidas |
|---|---|
| eMuwarez, N.O.B.S, Milnueve, Torrenteros | Habilitadas |
| DarkPeers, OnlyEncodes+, ReelFliX, InfinityHD | Habilitadas, pendientes de validar con subidas reales |
| Lat-Team | Todavía no: solo catálogo y perfil, hasta verificar su formulario de subida |

¿Falta el tuyo? Si usa UNIT3D, [abre una incidencia](https://github.com/Kisnov/eMuwarr/issues/new/choose) o [añádelo tú mismo](docs/trackers.md#adding-a-unit3d-tracker). Las normas de cada uno están en [Categorías y normas por tracker](docs/trackers-ids.md).

## Instalar

Necesitas Docker 24+ con Compose v2 en Linux (amd64 o arm64), una cuenta en uno de esos trackers con su clave API y una clave gratuita de TMDb. qBittorrent es opcional.

1. Descarga el [docker-compose.yml](docker-compose.yml):

   ```bash
   mkdir emuwarr && cd emuwarr
   curl -fsSLO https://raw.githubusercontent.com/Kisnov/eMuwarr/main/docker-compose.yml
   ```

2. Cambia en él las rutas `/srv/...` por las tuyas y pon en `PUID` y `PGID` el dueño de tu biblioteca. Crea antes las carpetas de configuración y de subidas con ese mismo dueño.
3. Arranca y abre `http://127.0.0.1:9494` en el servidor. El asistente te pide las claves:

   ```bash
   docker compose up -d
   ```

> [!IMPORTANT]
> Pon la carpeta de subidas en el mismo sistema de archivos que la biblioteca, para que los enlaces duros funcionen, y haz que qBittorrent la vea en la misma ruta que eMuwarr.

Para entrar desde otro equipo de la LAN o la VPN, mira [Acceso web](docs/DEPLOYMENT_DOCKER.md#acceso-web). Hay plantillas para [Unraid y Synology](docs/INSTALAR_NAS.md) y una [guía completa de rutas y permisos](docs/DEPLOYMENT_DOCKER.md).

### Versiones y volver atrás

`latest` sigue la última [versión publicada](https://github.com/Kisnov/eMuwarr/releases). Actualiza con `docker compose pull && docker compose up -d`. En el Compose del repositorio puedes fijar `EMUWARR_TAG` a una versión (`X.Y.Z`) o a su SHA, o usar `dev` para probar cambios en desarrollo.

Si una actualización migra la base de datos, volver a la imagen anterior requiere restaurar también la copia previa a la migración. Consulta [Copias y restauración](docs/DEPLOYMENT_DOCKER.md#8-backup).

## Privacidad y archivos

La base de datos, los ajustes y las copias se quedan en tu servidor, en el volumen `/config`. La aplicación se conecta a tus integraciones, a los trackers, a TMDb y al proveedor de imágenes configurado. Introduce las claves en la interfaz web y guarda las copias en privado.

El nombre del release se aplica al enlace de la carpeta de subidas, no al archivo de tu biblioteca. Según el modo de edición de pistas, la aplicación puede modificar los metadatos de un MKV que no comparta ningún torrent. Consulta [qué pasa al subir](docs/DEPLOYMENT_DOCKER.md#qué-pasa-al-subir).

## Guías

- [Instalación, mantenimiento y diagnóstico con Docker](docs/DEPLOYMENT_DOCKER.md) y [plantillas para NAS](docs/INSTALAR_NAS.md)
- [Referencia de la CLI](docs/cli.md), [integración MCP](docs/mcp.md) y [asistente de IA opcional](docs/ia.md)
- [Categorías y normas por tracker](docs/trackers-ids.md) y [guía para añadir un tracker](docs/trackers.md#adding-a-unit3d-tracker)
- [Firma por destino](docs/DEPLOYMENT_DOCKER.md#firma-por-destino)

## Participar

Si eMuwarr te ahorra trabajo, **[déjale una estrella](https://github.com/Kisnov/eMuwarr)**: ayuda a que lo encuentre más gente.

Abre una [incidencia](https://github.com/Kisnov/eMuwarr/issues/new/choose) para errores y sugerencias, con la versión y los pasos para reproducir el problema. Antes de adjuntar el registro, quita las claves API, las passkeys, los tokens y los datos personales. Para un fallo de seguridad usa el [aviso privado](.github/SECURITY.md).

Para programar, lee la [guía de contribución](.github/CONTRIBUTING.md), la [arquitectura](docs/development.md) y las [comprobaciones locales](docs/verification.md#local-checks). También puedes [construir la imagen tú mismo](docs/DEPLOYMENT_DOCKER.md#construir-la-imagen-tú-mismo).

<details>
<summary>Arrancar desde el código sin Docker</summary>

Necesitas Python 3.12+, Node 26, MediaInfo, FFmpeg y MKVToolNix. Desde el repositorio instala las dependencias con `python -m pip install -e ".[web]" -r uploadrr/requirements.txt`. En `frontend/`, ejecuta `npm ci` y `npm run build`. Vuelve a la raíz y ejecuta `emuwarr web serve --host 127.0.0.1 --port 9494`. Después de cada actualización del código, repite la instalación y el `npm run build`.

Para subir, copia `uploadrr/data/backup/example_config.yaml` a `uploadrr/data/config.yaml`. En Configuración, apunta la ruta de Uploadrr a la carpeta `uploadrr/` del repositorio.

</details>

## Licencia y agradecimientos

[GNU General Public License v3.0 o posterior](LICENSE). Gracias a Álvaro (Rovaal-code), autor de la aplicación original eMuwarez Uploadrr. El programa de subida (`uploadrr/`, [GPL-3.0](uploadrr/LICENSE)) parte de [Upload-Assistant](https://github.com/L4GSP1KE/Upload-Assistant) de L4G, [Uploadrr](https://codeberg.org/CvT/Uploadrr) de CvT y [Uploadrr-EMU](https://codeberg.org/ccx94/Uploadrr-EMU) de ccx94.
