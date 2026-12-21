# eMuwarr

[English](README.en.md) · **Español**

[![CI](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/actions/workflows/ci.yml)
[![CodeQL](https://github.com/Kisnov/eMuwarr/actions/workflows/github-code-scanning/codeql/badge.svg?branch=dev)](https://github.com/Kisnov/eMuwarr/security/code-scanning)
[![Cobertura](https://codecov.io/gh/Kisnov/eMuwarr/branch/dev/graph/badge.svg)](https://app.codecov.io/gh/Kisnov/eMuwarr/tree/dev)
[![Revisión: CodeRabbit](https://img.shields.io/coderabbit/prs/github/Kisnov/eMuwarr?label=CodeRabbit&labelColor=171717&color=FF570A)](.coderabbit.yaml)
[![Último commit](https://img.shields.io/github/last-commit/Kisnov/eMuwarr/dev?label=%C3%BAltimo%20commit)](https://github.com/Kisnov/eMuwarr/commits/dev)
[![Imagen](https://img.shields.io/github/v/release/Kisnov/eMuwarr?label=imagen&logo=docker&logoColor=white&color=2496ED)](https://github.com/users/Kisnov/packages/container/package/emuwarr)
[![Descargas](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Finsignias%2Fdescargas.json)](https://github.com/Kisnov/eMuwarr/pkgs/container/emuwarr/versions?filters%5Bversion_type%5D=tagged)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FKisnov%2FeMuwarr%2Fdev%2Fpyproject.toml&logo=python&logoColor=white&color=3776AB)](pyproject.toml)
[![Node 26](https://img.shields.io/badge/node-26-5FA04E?logo=nodedotjs&logoColor=white)](frontend/package.json)

Aplicación web autoalojada para subir a **eMuwarez**, y también a **N.O.B.S** y
**Milnueve**, lo que ya tienes en **Radarr** y **Sonarr** o en una carpeta. Te dice qué puedes subir, pone el nombre
que pide el tracker, sube el torrent y lo deja sembrando en qBittorrent. Todo desde el navegador, en castellano o en
inglés (Configuración → Otros → Idioma).

![Panel](docs/capturas/panel.webp)

**En esta página:** [Cómo funciona](#cómo-funciona) · [Trackers](#trackers) ·
[Tu biblioteca](#qué-se-toca-de-tu-biblioteca) · [Qué necesitas](#qué-necesitas) ·
[Pantallas](#pantallas) · [Arranque rápido](#arranque-rápido-docker-compose) ·
[Rutas](#rutas-lo-único-delicado) · [Versiones](#versiones-y-volver-atrás) · [Sin Docker](#uso-sin-docker) ·
[Desarrollo](#desarrollo)

## Cómo funciona

1. **Sincroniza** tu biblioteca de Radarr y Sonarr, y el catálogo y las peticiones abiertas de cada tracker con clave.
2. **Cruza** las tres cosas: qué tienes que no está en el tracker, y qué peticiones puedes cubrir (con su recompensa).
3. **Prepara** la subida: genera el nombre con la nomenclatura de eMuwarez, revisa las pistas y enlaza los ficheros
   en una carpeta de subidas, sin tocar los nombres de tu biblioteca.
4. **Sube** con [Uploadrr](uploadrr/), que va dentro de la imagen: capturas,
   torrent, subida a cada tracker elegido y alta en qBittorrent, con el progreso en directo.

Se suben ficheros MKV, MP4 y TS, Blu-ray completos, en ISO o en carpeta (`BDMV`), y DVD completos en carpeta
(`VIDEO_TS`; un DVD en ISO no). La subida de un Blu-ray lleva su informe BDInfo, las capturas salen del propio disco y
el nombre (resolución, códecs e idiomas) sale de su título principal. Un disco dentro de un pack no: la comprobación de
formato lo dice antes de preparar nada.

**Sin Radarr ni Sonarr:** en Instancias añade una **carpeta manual** (por ejemplo `/data/torrents/manual`) y deja ahí
los vídeos. Al escanearla, la aplicación lee del nombre de cada fichero el título, el año, la temporada y el capítulo,
la fuente y el grupo, y busca la ficha en TMDb. Tú la confirmas en Biblioteca (o confirmas de una vez las que sugiere)
y a partir de ahí se sube como lo demás. La carpeta tiene que estar en el mismo disco que la de subidas y dentro de las
rutas permitidas.

## Trackers

eMuwarez es el tracker principal. **N.O.B.S** y **Milnueve**, dos UNIT3D, se activan poniendo su API key en
Configuración → Otros trackers; ahí también van las marcas de cada grupo (Personal release, anónimo), que de entrada
son las de eMuwarez.

- **Una subida por tracker.** En el Resumen del asistente y en el de «Subir por lotes» marcas a qué trackers va. Todas
  usan el mismo fichero de la carpeta de subidas, el mismo nombre y las mismas piezas: el fichero se hashea una vez y
  los torrents valen para cross-seed.
- **Las normas de cada uno.** eMuwarez pide castellano en el audio o en los subtítulos; N.O.B.S admite castellano,
  latino o VOSE, y Milnueve, además, catalán. El anime va a sus categorías de anime y, en Milnueve, lo que solo tiene
  catalán o latino, a las suyas. N.O.B.S y Milnueve no tienen el tipo SD: una copia SD (un DVD) va allí como Encode. Lo que un
  tracker no admite no se le sube, y el Resumen dice por qué.
- **Lo que ya hay.** El Resumen enseña lo que ya tiene cada tracker elegido del mismo título y si lo tuyo lo mejora.
  En un lote, el tracker que ya lo tiene igual o mejor se salta para esa subida.
- **«Subir también a…».** Una subida completada con eMuwarr se sube a otro tracker con clave, desde su detalle o
  eligiendo varias en Subidas, sin preparar ni hashear nada otra vez. Antes comprueba que qBittorrent tiene ese torrent
  entero. En la ventana se marcan todas de una vez o por serie; dice qué tracker no admite cada una y por qué, y la
  que no mejora con claridad lo que ese tracker ya tiene se marca a mano.
- **Cada tracker, lo suyo.** El catálogo, las peticiones, «Tus subidas» y el perfil se leen de cada tracker con su
  clave y su límite de la API. En Subidas y Peticiones, las filas de otro tracker llevan su logo.

La aplicación habla con cada tracker a través de un adaptador, así que se pueden añadir otros.

## Qué se toca de tu biblioteca

- **El nombre de un fichero de la biblioteca no se cambia nunca.** El nombre del release lo lleva su enlace en la
  carpeta de subidas, que es de donde siembra qBittorrent.
- **El enlace es duro**: no ocupa disco. Si la carpeta de subidas está en otro disco (u otro caso de los de
  [Rutas](#rutas-lo-único-delicado)), sale simbólico, y la comprobación de la subida lo dice.
- **Las pistas y el título interno** de un MKV (según el modo de «Renombrar/Ordenar pistas») se editan en su sitio
  solo si el fichero tiene un único enlace, es decir, si no lo comparte ningún torrent. Si lo comparte, se edita una
  copia por reflink en la carpeta de subidas, que solo ocupa lo que cambia. Si el disco no admite reflink, o con «No
  hacer nunca copias reflink» (Configuración → Otros), esas ediciones se omiten con un aviso y se sube tal cual.
  Reordenar las pistas de un fichero compartido se omite siempre.
- **Lo que ya siembra no se rehace**: subir a otro tracker reutiliza el mismo fichero, y borrar una subida o un lote no
  quita un enlace que usa otra.

## Qué necesitas

- Un equipo con **Docker** (24+ con Compose v2). La imagen lleva todo lo demás.
- **Radarr** y/o **Sonarr** con tu biblioteca, o una **carpeta manual** con lo que quieras subir sin pasar por ellos.
- Una cuenta de **eMuwarez** con su API key, y una API key de **TMDb** (gratuita). Para subir también a **N.O.B.S** o
  **Milnueve**, una cuenta allí con su API key, que va en Configuración → Otros trackers.
- **qBittorrent**, que vea la carpeta de subidas en la misma ruta que este contenedor.
- La media y la carpeta de subidas en el **mismo sistema de ficheros**, para que la subida sea un enlace duro y no
  ocupe el doble.

Las claves se ponen en el asistente web la primera vez que entras; no van en ningún fichero.

## Pantallas

### Panel

Lo que puedes subir hoy. Arriba, tu cuenta en cada tracker con clave (ratio, subido, buffer, BON), una tarjeta con su
logo por tracker si tienes más de uno. «Listo para subir» son las peticiones que ya puedes cubrir, ordenadas por
recompensa; «En curso», las subidas en marcha y las últimas terminadas. Es la captura de arriba.

### Biblioteca

Tus películas y series, con su estado, si llevan castellano, el grupo de release y si ya están en eMuwarez. Los
filtros están en la cabecera y una combinación se guarda como **vista**. «Seleccionar» marca varias y las sube
por lotes. La pestaña **Ideas** reúne lo que podrías subir o pedir aunque nadie lo haya pedido: contenido único,
mejoras sobre lo que ya hay en eMuwarez y faltantes, con filtro por tipo y búsqueda.

![Biblioteca](docs/capturas/biblioteca.webp)

La ficha de cada título reúne su estado, los datos técnicos (resolución, source, códecs, idiomas) y sus
identificadores, con «Subir» a un clic.

![Ficha de una película en Biblioteca](docs/capturas/ficha.webp)

### Peticiones

Las peticiones abiertas de cada tracker con clave cruzadas con lo que tienes, agrupadas en «Lista para subir»,
«Parcial», «No la tienes» y «Cerradas», con la mayor recompensa primero. La ficha compara lo que piden con tu copia, y
su «Subir a» abre el asistente para el tracker de la petición.

![Ficha de una petición lista para subir](docs/capturas/peticion.webp)

### Subir

Un asistente de tres pasos (contenido, nombre y pistas, resumen) comprueba el contenido, propone el nombre (también
para packs de temporada) y enseña lo que ya hay del mismo título en cada tracker elegido antes de pulsar «Subir».

![Asistente de subida con la revisión de pistas](docs/capturas/pistas.webp)

### Subidas

Todas tus subidas, con su grupo, su petición, su estado y cómo va la siembra en qBittorrent. Las subidas del mismo
contenido a varios trackers van juntas, cada una con el logo de su tracker.

![Subidas](docs/capturas/subidas.webp)

El detalle de una subida abre por el resultado: el enlace a eMuwarez, el estado de siembra y dónde se fue el
tiempo. Si falla, se reintenta desde el paso que falló; si el torrent ya estaba en eMuwarez pero no llegó a
qBittorrent, «Reenviar a qBittorrent» lo vuelve a añadir sin subir nada.

![Detalle de una subida completada](docs/capturas/subida.webp)

### Y además

- **Estadísticas**: tu ratio, lo subido, lo bajado y el bonus, día a día.
- **Guía**: cada campo de la nomenclatura de eMuwarez, con ejemplos.
- **Tareas**: sincronización periódica, vigilancia de instancias, copias automáticas y aviso de versión nueva.
- **Instancias**: tus Radarr y Sonarr, y tus carpetas manuales.
- **Logs**: registros de la aplicación y de cada subida, con los secretos tapados.
- **Configuración**: claves (las de N.O.B.S y Milnueve, en Otros trackers), qBittorrent, proveedores de imágenes, notificaciones (Discord, Telegram, webhook), un
  widget para [Homepage](https://gethomepage.dev), el idioma de la interfaz, diagnóstico y copias de seguridad.
- **Integración MCP**: pregúntale a Claude o a un modelo local (LM Studio, Open WebUI) qué puedes subir, qué
  peticiones puedes atender o por qué falló una subida; solo lee ([guía](docs/mcp.md)).
- **Ctrl+K** abre una paleta para saltar a una sección o a un título. En pantallas estrechas el menú es un cajón.

<details>
<summary><strong>Todo lo que hace, con detalle</strong></summary>

- **Panel**: lo que puedes subir hoy. Arriba, tu perfil en cada tracker con clave (ratio, subido, bajado, buffer,
  BON…), en una tarjeta por tracker cuando hay más de uno, y un solo «Sincronizar todo» (biblioteca, catálogo y
  peticiones, una tras otra). «Listo para subir» son las peticiones que ya
  puedes cubrir, por recompensa, con el grupo de release y los idiomas de cada copia; «Subir» abre el asistente sobre
  la petición; al pie, un enlace con cuántas otras ideas hay lleva a la pestaña Ideas de Biblioteca. «En curso»
  enseña las subidas en marcha y las últimas terminadas. Una banda «Necesita atención» avisa
  si eMuwarez o TMDb dan error (una clave caducada, por ejemplo), de instancias caídas, subidas fallidas y versión
  nueva. Cada cifra de la franja de abajo lleva a su sección.
- **Biblioteca**: películas y series de Radarr/Sonarr con su estado (Disponible, Faltante, Subiendo, Subido, Error) y
  si llevan castellano (Ambos, Audio, Subs, No). Cada fila lleva bajo el título una línea con el tipo, la resolución,
  el source, el proveedor, el códec y los idiomas, y el **grupo de release** a la derecha. Los filtros están en la
  cabecera, con varias opciones a la vez, y una combinación de filtros y orden se guarda como **vista** para volver
  a ella con un clic. En la ficha de cada ítem: MediaInfo, pistas, temporadas y capítulos, el grupo de release y la
  petición que cubre.
- **Peticiones**: las peticiones abiertas de cada tracker con clave cruzadas con lo que ya tienes (con las normas de
  idioma de ese tracker), agrupadas por lo que puedes hacer: «Lista para subir», «Parcial», «No la tienes» y «Cerradas» (reclamadas, llenas o ya subidas), con la mayor
  recompensa primero. La columna Autor está oculta salvo que la actives. Se sincronizan una vez al día, y «Rellenar
  petición» abre la petición con la URL del torrent ya copiada al acabar una subida.
- **Subidas**: un asistente con pasos (contenido, nombre y pistas, **resumen**) comprueba el contenido, genera el nombre
  (también para packs de temporada) y lanza Uploadrr. El resumen enseña lo que se sube (nombre, ficheros,
  categoría, petición, pistas y tipo de copia), los trackers a los que va (una subida por tracker) y lo que ya hay
  en cada uno del mismo contenido, con si lo tuyo es mejor, igual o peor, antes de pulsar «Subir». Varias temporadas
  o varios capítulos elegidos en el asistente se suben en tanda, con «Subir todas» o «Subir todos». Opcionalmente renombra y reordena las pistas (cuatro modos; por defecto
  «Solo renombrar»). El detalle de una subida terminada abre por el resultado (enlace a eMuwarez, estado de siembra en
  qBittorrent y dónde se fue el tiempo); si falla, se reintenta desde el paso que falló, y si el torrent ya estaba
  en eMuwarez pero no llegó a qBittorrent, «Reenviar a qBittorrent» lo vuelve a añadir sin subir nada. Progreso en
  directo, límite de subidas en paralelo y varios grupos de subida guardados para el tag; cada grupo se puede marcar
  como Personal release o anónimo, y el Resumen de la subida deja cambiarlo para esa subida. «Seleccionar» en
  Biblioteca marca varias películas, series o temporadas y «Subir por lotes» las encola de una vez (una serie se
  abre en sus temporadas y solo entran como pack las que están listas; las demás se listan con su motivo), con su
  nombre, sus comprobaciones y lo que ya hay de cada una en cada tracker elegido; en el Panel, «Seleccionar» en «Listo para
  subir» hace lo mismo con las peticiones (cada subida, enlazada a su petición), en la pestaña Ideas con el contenido
  único y las mejoras, y en Peticiones,
  con las peticiones que ya se pueden subir. Desde Biblioteca, cada subida se enlaza a la petición abierta que la
  cubre si hay una sola. En Subidas el lote se sigue, se cancela, se reintenta o se borra junto (las que siguen en
  cola o subiendo no se borran). Si cinco seguidas de un tracker fallan por lo mismo (una clave que ya no vale, por
  ejemplo), las que quedan en cola para ese tracker no se lanzan, y el lote dice por qué. «Subir también a…» en
  Subidas sube varias subidas completadas a otro tracker, en un lote. En Ajustes → Notificaciones se elige si un lote avisa una vez por subida o una sola
  vez al terminar, con el resumen.
- **Estadísticas**: tu ratio, lo subido, lo bajado y el bonus en gráficos, día a día (con varios trackers, eliges de
  cuál), junto a las cifras de la biblioteca y de las peticiones, y «Tus subidas» en cada tracker.
- **Guía**: cada campo de la nomenclatura de eMuwarez, con ejemplos y de dónde lo saca la aplicación.
- **Tareas**: sincronización periódica de biblioteca y peticiones, vigilancia de instancias (sincroniza una Radarr o
  Sonarr cuando vuelve a responder), mantenimiento nocturno con copias automáticas y aviso de versión nueva en la campana.
- **Instancias**: tus Radarr y Sonarr, y tus carpetas manuales.
- **Logs**: registros de la aplicación y de cada subida, con los secretos redactados.
- **Configuración**: un índice de secciones con buscador y una barra de guardado que cuenta los campos cambiados.
  Claves de TMDb, eMuwarez y hosts de imágenes (se comprueban contra el proveedor), las de N.O.B.S y Milnueve con las
  marcas de cada grupo (Otros trackers), qBittorrent, mapeo de rutas, notificaciones (Discord, Telegram, webhook), un
  widget para [Homepage](https://gethomepage.dev) con su propia clave de solo lectura, diagnóstico, backup y
  mantenimiento. Restaurar una copia se niega mientras haya subidas en marcha, y antes guarda lo que había: restaurar
  esa copia deshace la restauración.

</details>

## Arranque rápido (Docker Compose)

Requiere Docker 24+ con Compose v2, en amd64 o arm64. No hace falta clonar el repo: copia esto en un
`docker-compose.yml` y cambia las rutas de los volúmenes.

```yaml
services:
  emuwarr:
    image: ghcr.io/kisnov/emuwarr:latest
    container_name: emuwarr
    restart: unless-stopped
    init: true
    user: "1000:1000"   # el dueño de tu media (PUID:PGID)
    ports:
      - "9494:9494"
    environment:
      TZ: Europe/Madrid
      UPLOADRR_UPLOADS_DIR: /data/uploads/emu   # carpeta de subidas, en el disco de la media
    volumes:
      - /srv/emuwarr/config:/config   # base de datos y ajustes
      - /srv/data:/data               # media de Radarr/Sonarr y carpeta de subidas
```

Cada subida en marcha puede ocupar un núcleo y unos 0,8 GB de RAM: si limitas el contenedor (`cpus`, `mem_limit`),
ajusta también «Subidas en paralelo» en Configuración. En ARM, mejor con 2 GB o más y una subida a la vez.

Levántalo:

```bash
docker compose up -d
```

Abre `http://localhost:9494`: el asistente de configuración inicial se abre solo.

<p align="center"><img src="docs/capturas/asistente.png" width="460" alt="Pantalla de bienvenida del asistente de configuración"></p>

> Las API keys (TMDb, eMuwarez, Radarr/Sonarr…) se configuran desde el asistente web o desde Configuración, nunca
> en el compose.

### Rutas: lo único delicado

- **La carpeta de subidas** (`UPLOADRR_UPLOADS_DIR`) tiene que estar en el mismo sistema de ficheros que la media.
  Cuando no se puede crear un enlace duro (otro sistema de ficheros, un montaje CIFS o NFS que no los admite, o el
  límite de enlaces del fichero), la aplicación crea uno simbólico, y solo se siembra si qBittorrent puede resolver
  a dónde apunta. Sin la variable, la carpeta es `/config/Uploadrr/uploads`, normalmente en otro disco.
  Con la media en varios discos, la carpeta de los demás va en `UPLOADRR_EXTRA_UPLOADS_DIRS` (ver
  [docs/DEPLOYMENT_DOCKER.md](docs/DEPLOYMENT_DOCKER.md)).
- **Créala antes de arrancar**, con el mismo dueño que `user:`: si `/srv/data` es de root, el contenedor no
  puede crearla y las subidas se quedan sin preparar.

  ```bash
  mkdir -p /srv/data/uploads/emu
  chown 1000:1000 /srv/data/uploads/emu   # el de `user:`
  ```
- **qBittorrent** tiene que ver la carpeta de subidas en la misma ruta que este contenedor. Si quieres «Abrir en
  qBittorrent» en el detalle de una subida completada, pon en Configuración → qBittorrent la *URL pública del WebUI*
  (la de tu navegador, sin usuario ni contraseña; opcional).
- **Si Radarr/Sonarr ven la media en otra ruta** que este contenedor, añade una regla en Configuración →
  Diagnóstico → *Mapeo de rutas (biblioteca remota)*.
- **Rutas permitidas** (Configuración → *Acceso a la biblioteca*) es `/data` por defecto. Si montas la raíz de
  datos en otra ruta, ponla ahí.

![Configuración: eMuwarez, TMDb, qBittorrent, proveedores y otros ajustes](docs/capturas/configuracion.webp)

### Versiones y volver atrás

La imagen se publica con varias etiquetas; la que pongas en `image:` es la que usa el compose:

| Etiqueta | Qué es | Para qué |
|---|---|---|
| `latest` (por defecto) | La última versión publicada | Uso normal. Se actualiza con `docker compose pull && docker compose up -d` |
| `1.0.0` | Una versión concreta (las que tienen etiqueta `v1.0.0` en el repo) | Quedarte en ella, o volver atrás si la nueva falla |
| el sha del commit | La misma imagen de esa versión, por su commit | Fijar exactamente un commit |
| `dev` | La punta de la rama `dev`: se construye en cada cambio, y también con cada versión publicada | Probar un arreglo antes de que salga; nunca queda por detrás de `latest` |

Las versiones las publica el workflow *Publicar versión* (solo a mano, siempre después de pasar los tests) o `scripts/desplegar.sh` desde tu equipo.

```yaml
    image: ghcr.io/kisnov/emuwarr:1.0.0
```

Si la versión nueva cambió el esquema de la base, la versión vieja no arranca y lo dice en el registro: la base ya
no es la suya. Antes de migrar, la app deja una copia en `/config/backups/pre-migracion-*.db` (las tres últimas).
Para volver atrás, para el contenedor, copia esa copia sobre `/config/emuwarez_uploadrr.db`, borra los
`emuwarez_uploadrr.db-wal` y `-shm` que haya al lado y arranca la versión vieja; lo que se hizo desde la
actualización se pierde.

### Construir la imagen tú mismo

```bash
git clone https://github.com/Kisnov/eMuwarr.git
cd eMuwarr
cp .env.example .env
docker compose -f docker-compose.example.yml build
docker compose -f docker-compose.example.yml up -d
```

> Uploadrr va empaquetado dentro de la imagen: no hay que montar ni configurar nada aparte para él. Su
> `config.yaml` y sus temporales persisten bajo el volumen `/config`.

**Firma por destino.** En el bloque `SIGNATURES` de `/config/Uploadrr/data/config.yaml`, añade una línea
por destino con dos espacios de sangría, por ejemplo `  mode_NOBS: none`. Usa el código exacto de Uploadrr.
Solo activa una firma si las normas de ese tracker la permiten. Una prohibición tiene prioridad.

- `none` desactiva la firma. Es el valor predeterminado fuera de eMuwarez.
- `text` añade «Uploaded with eMuwarr» sin enlaces ni imágenes.
- `banner` selecciona el nuevo WebP animado. Si falta la imagen aprobada, no se inserta un banner. Comprueba también que se permite el crédito de texto cuando ya hayas firmado.

Sin `mode_EMU`, eMuwarez conserva sus firmas habituales. Los modos no se comparten entre destinos.
En subidas anónimas no se añade texto ni banner. La firma anónima habitual de eMuwarez sigue disponible.
El ajuste global `use_global_sigs: null` desactiva todas las firmas automáticas.

Si ya has firmado el BBCode, marca **Incluye mi firma personal** bajo la plantilla de Configuración o bajo
la descripción del Resumen. Puedes cambiarlo por destino. Las portadas, capturas y comparaciones no cuentan
como firma. Se conserva tu texto y se sustituye solo el banner de eMuwarr por el crédito corto cuando está
permitido. Lo mismo ocurre si Uploadrr ya ha seleccionado una firma personalizada. Con `none` no se añade
crédito. En una subida anónima, revisa el BBCode que escribiste, ya que se envía tal cual.

Sin minutos de CI, o para probar un commit, construye la imagen en tu equipo, guárdala y cárgala en el servidor, sin
pasar por el registro:

```bash
git -c core.autocrlf=false archive HEAD | docker build -t ghcr.io/kisnov/emuwarr:dev   --build-arg APP_COMMIT=$(git rev-parse HEAD) -
docker save ghcr.io/kisnov/emuwarr:dev | gzip > emuwarr-dev.tar.gz
# En el servidor, con `:dev` en `image:`: carga la imagen y recrea el contenedor sin descargar nada
docker load -i emuwarr-dev.tar.gz && docker compose up -d --pull never
```

## Uso sin Docker

Necesita Python 3.12+, Node 26, `mediainfo`, `ffmpeg`, `mkvtoolnix` y las dependencias de Uploadrr
(`pip install -r uploadrr/requirements.txt`). Su ruta va en el ajuste `uploadrr.path`, por defecto `/opt/Uploadrr`:
apúntalo a la carpeta `uploadrr/`. Copia también `uploadrr/data/backup/example_config.yaml` a
`uploadrr/data/config.yaml`: sin él, la primera subida falla. Instala eMuwarr desde el repositorio, como abajo
(`-e`): la app lee su lista de trackers de la carpeta `uploadrr/data/trackers` que tiene al lado y no arranca sin ella.

```bash
pip install -e ".[web]"
(cd frontend && npm ci && npm run build)
python3 emuwarez_uploader.py web serve --host 0.0.0.0 --port 9494
```

La CLI también tiene un comando para cada acción de la web (sincronizar, listar biblioteca y peticiones, generar
la nomenclatura, subir…): ver [`README_CLI_READY.md`](README_CLI_READY.md).

## Desarrollo

```bash
# Backend, en Linux (hardlinks, mediainfo, mkvtoolnix): ~5200 tests
pip install -e ".[web,dev]"
python -m pytest tests -q -p no:cacheprovider

# Uploadrr, desde su carpeta (su conftest corta la red y los subprocesos)
(cd uploadrr && pip install -r requirements.txt pytest pytest-cov && python -m pytest tests -q -p no:cacheprovider)

# Frontend
cd frontend && npm ci && npx tsc --noEmit && npm run lint && npx vitest run && npx vite build
```

En cada PR, el CI pasa las reglas graves de `ruff`, los tests del backend con una cobertura mínima del 78 %, los de
Uploadrr y `tsc`, `eslint`, `vitest` y `vite build` del frontend. Sube a [Codecov](https://app.codecov.io/gh/Kisnov/eMuwarr) la
cobertura, los resultados de los tests y el tamaño del bundle: las líneas nuevas o cambiadas de `emuwarez_uploadrr/`
necesitan un 70 % de cobertura. El workflow *Bundle* sube el tamaño del bundle de cada push a `dev` que toca
`frontend/`, para que los PR tengan con qué compararse. Un PR que solo toca `frontend/`, `docs/` o ficheros `.md`
limita los tests del backend a los que mencionan el frontend, sin mínimo de cobertura. Si toca `.github/`,
[zizmor](https://docs.zizmor.sh) revisa los workflows y `dependabot.yml`. El workflow *Claude* responde cuando el
mantenedor publica un comentario nuevo con `@claude` en un issue, en un PR o en el código de un PR (no basta con
mencionarlo en la descripción).

Los textos de la interfaz se escriben en castellano dentro de `t()` (`frontend/src/i18n/`), con su versión en inglés en
`frontend/src/i18n/en/<área>.ts`; un test falla si falta una o si sobra.

Dependabot propone cada semana las versiones nuevas de pip (la app y `uploadrr/`), npm, la imagen base del `Dockerfile` y las GitHub
Actions, cuando llevan 7 días publicadas: las menores y los parches juntos en un PR por ecosistema, y cada versión
mayor en el suyo. Las de seguridad no esperan esos 7 días: llegan en cuanto un aviso tiene versión corregida.
*Fusionar Dependabot* fusiona solo los PR de parches y menores (salvo las de paquetes 0.x) cuando pasan todos sus
checks; los mayores y los de la imagen base esperan a una revisión a mano.

`CLAUDE.md` recoge las reglas de arquitectura y el
contrato con Uploadrr (argumentos, claves de `config.yaml` y líneas de salida que se leen): si cambias uno de
los dos lados, cambia el otro en el mismo PR.

## Documentación

- [`docs/DEPLOYMENT_DOCKER.md`](docs/DEPLOYMENT_DOCKER.md): despliegue Docker paso a paso y troubleshooting.
- [`docs/INSTALAR_NAS.md`](docs/INSTALAR_NAS.md): plantillas para Unraid y Synology (Container Manager).
- [`docs/mcp.md`](docs/mcp.md): el servidor MCP para asistentes de IA (Claude, LM Studio, Open WebUI).
- [`docs/ia.md`](docs/ia.md): el asistente de IA opcional que sugiere el título de los ficheros difíciles de las carpetas manuales.
- [`docs/source_engine.md`](docs/source_engine.md): motor de detección de source y nomenclatura.
- [`docs/trackers-ids.md`](docs/trackers-ids.md): ids de categoría, tipo y resolución de N.O.B.S y Milnueve, y sus
  normas.
- [`README_CLI_READY.md`](README_CLI_READY.md): referencia de la CLI, generada con `scripts/referencia_cli.py`.

## Stack

- Backend: Python (FastAPI) + SQLite.
- Frontend: React + Vite + TypeScript, servido como estáticos por el backend.
- Integraciones: Radarr, Sonarr, TMDb, eMuwarez, N.O.B.S y Milnueve (UNIT3D), Uploadrr, qBittorrent.

## Reportar algo

Abre un [issue](https://github.com/Kisnov/eMuwarr/issues/new/choose) con la plantilla de fallo o de sugerencia. Para
un fallo, incluye la versión (Configuración → Diagnóstico → *Versión*), lo que hiciste, lo que esperabas y lo que
pasó, y el log de la página **Logs** (con una captura si es algo visual). No pegues API keys, passkeys ni tokens. Un
fallo de seguridad va por aviso privado, no en un issue: mira [`SECURITY.md`](SECURITY.md).

## Licencia

Software libre bajo la [GNU General Public License v3.0](LICENSE) o posterior (GPL-3.0-or-later). Puedes usarlo,
estudiarlo, modificarlo y redistribuirlo; si distribuyes una versión modificada, tiene que seguir siendo GPL y con el
código disponible. Va sin garantía de ningún tipo.

## Agradecimientos

eMuwarr parte de eMuwarez Uploadrr, el proyecto original de Alvaro (Rovaal-code). Él creó la aplicación sobre la que
se ha construido todo lo demás y dio permiso para publicarla como software libre. Gracias por tu trabajo, Alvaro.
