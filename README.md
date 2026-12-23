# eMuwarr

**Español** · [English](README.en.md)

[![CI](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Kisnov/eMuwarr/actions/workflows/github-code-scanning/codeql/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/security/code-scanning)
[![Cobertura](https://codecov.io/gh/Kisnov/eMuwarr/branch/dev/graph/badge.svg)](https://app.codecov.io/gh/Kisnov/eMuwarr/tree/dev)
[![Revisión: CodeRabbit](https://img.shields.io/coderabbit/prs/github/Kisnov/eMuwarr?label=CodeRabbit&labelColor=171717&color=FF570A)](.coderabbit.yaml)
[![Último commit](https://img.shields.io/github/last-commit/Kisnov/eMuwarr/dev?label=%C3%BAltimo%20commit)](https://github.com/Kisnov/eMuwarr/commits/dev)
[![Imagen](https://img.shields.io/github/v/release/Kisnov/eMuwarr?label=imagen&logo=docker&logoColor=white&color=2496ED)](https://github.com/users/Kisnov/packages/container/package/emuwarr)
[![Descargas](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Finsignias%2Fdescargas.json)](https://github.com/Kisnov/eMuwarr/pkgs/container/emuwarr/versions?filters%5Bversion_type%5D=tagged)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Fdev%2Fpyproject.toml&logo=python&logoColor=white&color=3776AB)](pyproject.toml)
[![Node 26](https://img.shields.io/badge/node-26-5FA04E?logo=nodedotjs&logoColor=white)](frontend/package.json)

eMuwarr es una aplicación web autoalojada que cruza tu biblioteca de Radarr, Sonarr o carpetas manuales con los catálogos y las peticiones de tus trackers. Prepara la subida según las normas de cada destino y puede dejar el torrent sembrando en qBittorrent.

**[Visitar la web de eMuwarr](https://kisnov.github.io/eMuwarr/)** · [Instalar con Docker](#arranque-rápido-docker-compose)

## Trackers

- **Subidas habilitadas** — eMuwarez, N.O.B.S, Milnueve, Torrenteros, DarkPeers, OnlyEncodes+, ReelFliX e InfinityHD.
- **Pendientes de validar con subidas reales** — DarkPeers, OnlyEncodes+, ReelFliX e InfinityHD.
- **Integración parcial** — Lat-Team permite consultar el catálogo y el perfil. Las subidas se habilitarán cuando se verifiquen las categorías, tipos y resoluciones de su formulario.

Añade las claves en **Configuración**. eMuwarez tiene su propio apartado y los demás están en **Otros trackers**. El asistente revisa el nombre, las pistas y los duplicados antes de enviar a los destinos elegidos. La subida de Blu-ray y DVD completos está en beta.

## Arranque rápido (Docker Compose)

Necesitas Docker 24+ con Compose v2 en un host Linux (amd64 o arm64), una cuenta de eMuwarez con su clave API y una clave de TMDb. Para la biblioteca puedes usar Radarr, Sonarr o carpetas manuales. qBittorrent es opcional.

1. Descarga [docker-compose.yml](docker-compose.yml) y guarda el archivo con ese nombre. Usa la [imagen publicada de eMuwarr](https://github.com/Kisnov/eMuwarr/pkgs/container/emuwarr).
2. Ajusta las rutas del host y el usuario del contenedor (`PUID` y `PGID`, según el dueño de la biblioteca). Crea las carpetas de configuración y subidas con ese dueño. Para usar enlaces duros, pon la carpeta de subidas en el mismo sistema de archivos que la biblioteca. Si usas qBittorrent, la carpeta de subidas debe ser accesible desde ambos servicios en la misma ruta.
3. Ejecuta `docker compose up -d` y abre `http://127.0.0.1:9494` desde el servidor. Introduce las claves en el asistente web. Para entrar desde otro equipo de la LAN o VPN, consulta [Acceso web](docs/DEPLOYMENT_DOCKER.md#acceso-web).

[Guía de despliegue, rutas y permisos](docs/DEPLOYMENT_DOCKER.md) · [Unraid y Synology](docs/INSTALAR_NAS.md)

### Versiones y volver atrás

`latest` sigue la última [versión publicada](https://github.com/Kisnov/eMuwarr/releases). Actualiza con `docker compose pull && docker compose up -d`. En el Compose del repositorio puedes fijar `EMUWARR_TAG` a una versión (`X.Y.Z`) o a su SHA, o usar `dev` para probar cambios en desarrollo.

Si una actualización migra la base de datos, volver a la imagen anterior requiere restaurar también la copia previa a la migración. Consulta [Copias y restauración](docs/DEPLOYMENT_DOCKER.md#8-backup).

## Pantallas

<details open>
<summary><strong>Panel</strong> · Peticiones listas para subir y actividad</summary>

![Panel con las peticiones listas para subir, la actividad reciente y los contadores](docs/capturas/panel-animado.webp)

</details>

<details>
<summary><strong>Biblioteca</strong> · Filtros, lotes y ficha de cada título</summary>

![Biblioteca de películas y series con filtros](docs/capturas/biblioteca.webp)

![Ficha de una película con los datos técnicos y los idiomas de las pistas](docs/capturas/ficha.webp)

</details>

<details>
<summary><strong>Peticiones</strong> · Lo que pide el tracker y la copia disponible</summary>

![Ficha de una petición con el resultado de la comparación](docs/capturas/peticion.webp)

</details>

<details>
<summary><strong>Asistente de subida</strong> · Revisión de pistas y preparación</summary>

![Paso de revisión de pistas del asistente de subida](docs/capturas/pistas.webp)

</details>

<details>
<summary><strong>Subidas</strong> · Historial y resultado de las subidas</summary>

![Historial de subidas agrupadas por contenido](docs/capturas/subidas.webp)

![Detalle de una subida completada con el resultado y el apartado de qBittorrent](docs/capturas/subida.webp)

</details>

<details>
<summary><strong>Asistente de configuración y ajustes</strong> · Primer arranque e integraciones</summary>

<p align="center"><img src="docs/capturas/asistente.png" width="460" alt="Bienvenida del asistente de configuración"></p>

![Configuración de las integraciones y de la aplicación](docs/capturas/configuracion.webp)

</details>

Las capturas usan datos de demostración. Fotografías de NASA ([Tierra](https://svs.gsfc.nasa.gov/30613/) y [Earthrise](https://science.nasa.gov/resource/image-earthrise/)), NASA/JPL ([Ío](https://science.nasa.gov/photojournal/highest-resolution-picture-of-io/)), NASA/JPL-Caltech/STScI ([Orión](https://www.jpl.nasa.gov/images/pia01322-chaos-at-the-heart-of-orion/)), NASA/JPL/University of Arizona ([Júpiter](https://science.nasa.gov/photojournal/jupiter-great-red-spot-mosaic/)) y NASA/JPL-Caltech/Space Science Institute ([Saturno](https://science.nasa.gov/svs/true-saturn/)).

## Privacidad y archivos

La base de datos, los ajustes y las copias se guardan en el volumen local `/config`. La aplicación se conecta a tus integraciones, a los trackers, a TMDb y al proveedor de imágenes configurado. Introduce las claves en la interfaz web y guarda las copias en privado. Para el acceso fuera del servidor, sigue la [guía de acceso web](docs/DEPLOYMENT_DOCKER.md#acceso-web).

Los archivos conservan su nombre en la biblioteca. El nombre del release se aplica al enlace de la carpeta de subidas. Según el modo de edición de pistas, la aplicación puede modificar los metadatos de un MKV que no comparta ningún torrent. Consulta [qué pasa al subir](docs/DEPLOYMENT_DOCKER.md#qué-pasa-al-subir).

## Guías

- [Instalación, mantenimiento y diagnóstico con Docker](docs/DEPLOYMENT_DOCKER.md) y [plantillas para NAS](docs/INSTALAR_NAS.md)
- [Referencia de la CLI](docs/cli.md), [integración MCP](docs/mcp.md) y [asistente de IA opcional](docs/ia.md)
- [Nomenclatura y detección de fuente](docs/source_engine.md), [categorías y normas por tracker](docs/trackers-ids.md) y [guía para añadir un tracker](docs/trackers.md#adding-a-unit3d-tracker)
- [Firma por destino](docs/DEPLOYMENT_DOCKER.md#firma-por-destino)

## Desarrollo

Lee la [guía de contribución](.github/CONTRIBUTING.md), la [arquitectura](docs/development.md) y las [comprobaciones locales](docs/verification.md#local-checks). Para compilar y arrancar desde el código, sigue la [guía de construcción con Docker](docs/DEPLOYMENT_DOCKER.md#construir-la-imagen-tú-mismo).

<details>
<summary>Arrancar desde el código sin Docker</summary>

Necesitas Python 3.12+, Node 26, MediaInfo, FFmpeg y MKVToolNix. Desde el repositorio instala las dependencias con `python -m pip install -e ".[web]" -r uploadrr/requirements.txt`. En `frontend/`, ejecuta `npm ci` y `npm run build`. Vuelve a la raíz y ejecuta `python emuwarez_uploader.py web serve --host 127.0.0.1 --port 9494`.

Para subir, copia `uploadrr/data/backup/example_config.yaml` a `uploadrr/data/config.yaml`. En Configuración, apunta la ruta de Uploadrr a la carpeta `uploadrr/` del repositorio.

</details>

Abre una [incidencia](https://github.com/Kisnov/eMuwarr/issues/new/choose) para errores y sugerencias. Indica la versión y los pasos para reproducir el problema. Elimina las claves API, las passkeys, los tokens y los datos personales del registro antes de adjuntarlo. Para un fallo de seguridad usa el [aviso privado](.github/SECURITY.md).

## Licencia y agradecimientos

[GNU General Public License v3.0 o posterior](LICENSE). Gracias a Álvaro (Rovaal-code), autor de la aplicación original eMuwarez Uploadrr.
