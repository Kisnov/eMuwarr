# Despliegue con Docker

Cómo desplegar eMuwarr con Docker Compose en un servidor o NAS, y qué mirar cuando algo falla. El
[README](../README.md) tiene el arranque rápido; aquí está el porqué de cada ruta y cada permiso.

## 1. Qué necesitas

- Docker 24+ con Compose v2 (`docker compose`).
- Un host Linux con la media de Radarr/Sonarr. El contenedor la lee y la enlaza, así que tiene que verla; si puede escribir
  en ella, también edita las pistas de un MKV que no comparte ningún torrent.
- qBittorrent para sembrar lo que subes. Es opcional: sin él, los torrents se añaden a mano.
- Las claves: la API key de al menos un tracker (con eMuwarez, también tu usuario), la de TMDb y las de Radarr/Sonarr.
  Se introducen en el asistente web o en Configuración, nunca en el compose ni en el `.env`. Las de más trackers
  van en Configuración → Trackers.

## 2. Las rutas

Es lo único delicado del despliegue. El contenedor trabaja con tres:

| En el contenedor | En el host (ejemplo) | Qué hay |
|---|---|---|
| `/config` | `/srv/emuwarr/config` | Base de datos SQLite, ajustes, backups (`/config/backups`) y el estado de Uploadrr (`/config/Uploadrr`). |
| `/data` | `/srv/data` | Raíz común: la media de Radarr/Sonarr (`/data/media`) y la carpeta de subidas. |
| `/data/uploads/emu` | `/srv/data/uploads/emu` | Carpeta de subidas, la que indica `UPLOADRR_UPLOADS_DIR`. |

### Qué pasa al subir

1. La app calcula el título del torrent para cada tracker. El fichero de la biblioteca conserva su nombre.
2. Lo enlaza en la carpeta de subidas, dentro de la del tracker: `EMU` para eMuwarez, `DARK` para DarkPeers… Una
   película o un capítulo suelto va directamente ahí; un pack de temporada, en una carpeta con el nombre del release y
   un enlace por capítulo, para que el torrent se llame como el release sin tocar la carpeta de Sonarr. El enlace lleva el nombre con el que se descargó el release, el que
   guardan Radarr y Sonarr. Si no lo saben, o el encode es de un grupo tuyo, la app genera uno en inglés, como
   `Movie.2024.1080p.WEB-DL.DDP5.1.H.264-GRUPO`. Todos los trackers siembran ese mismo contenido: al
   subirlo a otro, la app pone en su carpeta un enlace duro más, que no ocupa disco, y conserva el nombre de la primera
   subida. Borrar una subida no toca el fichero de las demás. Lo que subiste antes de que cada tracker tuviera su
   carpeta sigue en la raíz y no se mueve. Si no se puede enlazar, y en las copias de una subida hecha fuera de la
   app, las dos siembran desde el mismo sitio.
   Una subida lleva un fichero propio, y no el compartido, cuando corriges sus pistas, cuando vuelves a subir al mismo tracker
   con otro título, cuando reintentas con otro título una que no llegó a ningún tracker o cuando el nombre del
   release no se puede usar (ya lo ocupa otra cosa o es demasiado largo). Si solo cambias el título y subes a otro
   tracker, el fichero sigue siendo el mismo.
3. Uploadrr crea el torrent desde ahí, lo sube al tracker y se lo pasa a qBittorrent con esa carpeta como ruta
   de guardado. qBittorrent siembra desde la carpeta de subidas.

El enlace es **duro** siempre que se puede: otro nombre para los mismos datos, que no ocupa disco. Si no se puede,
la app crea uno **simbólico**. Pasa en estos casos:

- La carpeta de subidas está en otro sistema de ficheros que la media (`EXDEV`).
- La media está en un montaje CIFS o NFS que no admite enlaces duros (`EPERM`).
- `PUID:PGID` no es dueño del fichero de la media ni puede escribirlo: el kernel no deja enlazarlo
  (`fs.protected_hardlinks`, también `EPERM`).
- El fichero ha llegado a su límite de enlaces (`EMLINK`).

Un enlace simbólico no es lo mismo: Uploadrr lo resuelve, así que una película o un capítulo suelto se sube con
el nombre del fichero de la biblioteca y qBittorrent siembra el original (tiene que ver la biblioteca en la misma
ruta), y las pistas y el título interno no se editan. La comprobación de la subida lo avisa.

De ahí salen las reglas:

- **La carpeta de subidas va en el mismo sistema de ficheros que la media.** En el ejemplo, las dos cuelgan de
  `/srv/data`, montado como `/data`. Sin `UPLOADRR_UPLOADS_DIR`, la carpeta es `/config/Uploadrr/uploads`. Si
  está en otro disco que la media, que es lo normal, los enlaces duros fallan (`EXDEV`) y todos salen simbólicos.
- **qBittorrent ve la carpeta de subidas en la misma ruta que este contenedor.** Si corre en Docker, móntale el
  mismo `/srv/data:/data`. Si corre directamente en el host, donde la ruta es `/srv/data/uploads/emu`, monta la raíz
  con la misma ruta en los dos lados (`/srv/data:/srv/data` y `UPLOADRR_UPLOADS_DIR: /srv/data/uploads/emu`).
- **Si Radarr/Sonarr ven la media en otra ruta** que este contenedor, añade una regla en Configuración →
  Diagnóstico → *Mapeo de rutas (biblioteca remota)*. Traduce la ruta que reportan a la ruta donde la app alcanza
  el fichero, y se aplica al leer el MediaInfo, al verificar y al subir.
- **Rutas permitidas.** La app comprueba que lo que entrega a Uploadrr está dentro de Configuración → *Acceso a
  la biblioteca* → *Rutas permitidas*, que por defecto es `/data`. Si montas la raíz de datos en otra ruta,
  ponla ahí.
- **Carpetas manuales fuera de esas rutas.** En versiones posteriores a la 2.12.0 solo se escanean si están dentro
  de las *Rutas permitidas* o de *Carpetas adicionales de Biblioteca*, en la misma página. Las segundas no autorizan
  subidas. Si al actualizar una carpeta pide autorización en Instancias, añádela ahí: sus fichas se conservan.

### Películas y series en discos distintos

Funciona: monta cada disco por separado, con las mismas rutas que usan Radarr, Sonarr y qBittorrent.

```yaml
    environment:
      UPLOADRR_UPLOADS_DIR: /data/disco_b/uploads/emu
    volumes:
      - /srv/emuwarr/config:/config
      - /mnt/disco_a:/data/disco_a   # películas
      - /mnt/disco_b:/data/disco_b   # series
```

Las dos cuelgan de `/data`, así que las *Rutas permitidas* por defecto ya las cubren. Si Radarr o Sonarr las ven en
otra ruta, añade una regla de *Mapeo de rutas* para cada una.

Un enlace duro no cruza de disco, así que cada disco necesita su carpeta de subidas. `UPLOADRR_UPLOADS_DIR` es la del
primero; las de los demás van en `UPLOADRR_EXTRA_UPLOADS_DIRS`, separadas por `:`:

```yaml
      UPLOADRR_EXTRA_UPLOADS_DIRS: /data/disco_a/uploads/emu
```

Cada fichero va a la primera carpeta donde cabe un enlace duro, y un pack entero a la de su primer capítulo. Créala
tú, con `PUID:PGID` de dueño como la principal (`chown`, sección 3): tiene que ser una carpeta propia dentro del
disco, nunca el disco entero (`/data/disco_a`) ni una de Radarr o Sonarr. Una que no existe, un punto de montaje o una que contiene la biblioteca se ignoran, y Configuración →
Diagnóstico lo avisa. qBittorrent tiene que ver cada carpeta en la misma ruta. La primera subida deja en ella un
fichero `.emuwarr-uploads`: no lo borres, es como la app sabe que el disco está montado (si falta, Diagnóstico lo
avisa; con el disco montado, vuelve a crearlo vacío). Para dejar de usar una carpeta, no lances subidas nuevas, deja que acaben (o cancela) las que están en curso, quita de qBittorrent
los torrents que siembran de ella y luego sácala de la variable. Sin la variable, todo
va a la carpeta principal y lo del otro disco sale con un enlace simbólico, con lo que eso supone (arriba). Si puedes,
lo más cómodo sigue siendo un solo volumen con la media y la carpeta de subidas.

La app no borra los enlaces de una subida completada, porque qBittorrent siembra de ahí. Al borrar una subida en
Subidas solo se quitan los enlaces de los intentos fallidos o cancelados que no use otra subida. El nombre del fichero de la
biblioteca no se cambia; un MKV que no comparte ningún torrent (un solo enlace) recibe en su sitio el nombre de las
pistas, el título interno y el idioma elegido.

## 3. Preparar el host

```bash
# UID y GID del dueño de la media: son tu PUID y PGID (van también al .env)
PUID=$(id -u tu_usuario) PGID=$(id -g tu_usuario)

mkdir -p /srv/emuwarr/config /srv/data/uploads/emu
chown "$PUID:$PGID" /srv/emuwarr/config /srv/data/uploads/emu
```

El contenedor corre directamente como `PUID:PGID` (la clave `user:` del compose), sin pasar por root, así que no
puede crear ni cambiar de dueño nada dentro de una carpeta que no sea suya. Por eso las dos carpetas se crean antes
de arrancar y con ese dueño. El mismo usuario tiene que ser dueño de la media, o al menos poder escribir en ella: si no
puede, no edita las pistas de un MKV de la biblioteca (usa una copia o lo omite).

La base de datos (`/config/emuwarez_uploadrr.db` y sus `-wal`/`-shm`) solo la puede leer su dueño (permisos `0600`).
Una herramienta del host que la lea con otro usuario (una copia de seguridad del NAS, un visor de SQLite) pierde el
acceso: ejecútala como `PUID:PGID`. Si `/config` está en un recurso compartido que no deja cambiar permisos (SMB/CIFS),
la app abre igual y avisa una vez en el registro: los permisos los marcan entonces las opciones del montaje.

## 4. El compose

[`docker-compose.yml`](../docker-compose.yml) usa la imagen publicada en `ghcr.io/kisnov/emuwarr`, así que
no compila nada. Lo que hay que mirar:

| Clave | En el repo | Para qué |
|---|---|---|
| `image` | `ghcr.io/kisnov/emuwarr:${EMUWARR_TAG:-${EMUWAREZ_UPLOADRR_TAG:-latest}}` | `latest` es la última imagen publicada. Para quedarte en una versión o volver atrás, `EMUWARR_TAG` acepta también `X.Y.Z` o el SHA del commit de una versión: ver [Versiones y volver atrás](../README.md#versiones-y-volver-atrás). |
| `init` | `true` | Un init como proceso 1 recoge los procesos que quedan sueltos al cancelar una subida (ffmpeg, mkbrr...). |
| `ports` | `${EMUWARR_BIND_IP:-127.0.0.1}` y `${EMUWARR_PORT:-${EMUWAREZ_UPLOADRR_PORT:-9494}}` → `9494/tcp` | Interfaz web y API. |
| `user` | `${PUID:-1000}:${PGID:-1000}` | El usuario con el que corre todo (sección 3). |
| `cpus`, `mem_limit` | `"2"`, `"2g"` | Cada subida activa puede ocupar un núcleo entero (el hash del torrent) y unos 0,8 GB de RAM: con estos valores caben unas dos subidas en paralelo. Si subes *Máximo de subidas en paralelo* (Configuración → Subida), sube también estos dos. |
| `TZ` | `Europe/Madrid` | Zona horaria. |
| `CONFIG_DIR` | `/config` | Dónde vive la configuración. No lo cambies. |
| `UPLOADRR_UPLOADS_DIR` | `/data/uploads/emu` | Carpeta de subidas (sección 2). |
| `UPLOADRR_EXTRA_UPLOADS_DIRS` | (vacía) | Una carpeta de subidas más por cada disco de media, separadas por `:` (sección 2). |
| `EMUWARR_API_DOCS` | (no está) | Con `1`, la API publica su documentación interactiva en `/api/docs` y `/api/redoc` (y el esquema en `/api/openapi.json`). Apagada por defecto: cargan scripts de un CDN en el mismo origen que la sesión, así que actívala solo mientras la uses. |
| `UPLOADRR_PATH` | (no está) | Carpeta de Uploadrr. Sin ella vale la que guardó una versión anterior y, si no hay ninguna, `/opt/Uploadrr`, la que trae la imagen. Solo para instalaciones sin Docker o desarrollo. |
| `UPLOADRR_PYTHON` | (no está) | Intérprete de Python con el que se lanza Uploadrr. Sin ella vale el que guardó una versión anterior y, si no hay ninguno, el de la imagen. Solo para instalaciones sin Docker o desarrollo. |
| `EMUWAREZ_ADMIN_PASSWORD` | (no está) | No va en el compose. La leen `web create-admin` y `web reset-password` para no pedir la contraseña por teclado (ver [He olvidado la contraseña](#he-olvidado-la-contraseña)). |
| `volumes` | `/srv/emuwarr/config:/config` y `/srv/data:/data` | Cambia la parte del host por tus rutas. |

Si Radarr, Sonarr y qBittorrent corren en Docker, descomenta `networks` y pon el contenedor en su misma red: así
los alcanzas por el nombre del servicio (`http://radarr:7878`).

Ese nombre solo lo entiende el contenedor, no tu navegador. Para que el detalle de una subida completada enseñe
«Abrir en qBittorrent», rellena en Configuración → qBittorrent la *URL pública del WebUI* (la que escribes tú en el
navegador, p. ej. `https://qbittorrent.midominio.es`): es opcional, solo se usa para ese enlace, y no admite usuario ni
contraseña en la URL. La WebUI no tiene enlace directo a un torrent, así que junto al enlace hay «Copiar nombre», para
pegarlo en su filtro.

Para no editar el compose, copia [`.env.example`](../.env.example) a `.env` al lado y ajusta `PUID`, `PGID`, `TZ`,
`EMUWARR_BIND_IP`, `EMUWARR_PORT` y `EMUWARR_TAG`. Se siguen admitiendo `EMUWAREZ_UPLOADRR_PORT` y
`EMUWAREZ_UPLOADRR_TAG` como nombres antiguos; si están los dos nombres, manda el nuevo. Luego:

```bash
docker compose up -d
docker compose ps        # al cabo de unos segundos debe salir (healthy)
```

El estado `healthy` lo da el healthcheck de la imagen, que consulta `/api/health` dentro del contenedor.

### Acceso web

- **En el servidor:** el Compose general publica en `127.0.0.1` por defecto. Abre `http://127.0.0.1:9494`
  desde ese equipo, o usa un túnel SSH a ese puerto si el servidor no tiene navegador.
- **En la LAN o VPN:** configura `EMUWARR_BIND_IP=192.168.1.10` en `.env` (sustituye esa IP por la dirección
  privada del servidor en la red deseada), limita el acceso a clientes de confianza con el cortafuegos y usa
  `http://192.168.1.10:9494`. No abras el puerto en el router ni expongas directamente el panel y la API a Internet.
- **Al reemplazar un Compose anterior:** no cambia el puerto, solo la IP de escucha por defecto.
  Si usabas la IP del servidor, indica esa IP en `EMUWARR_BIND_IP` antes de recrear el servicio con el Compose nuevo.
  Las [plantillas de Unraid y Synology](INSTALAR_NAS.md#acceso-al-nas) conservan su acceso por LAN.

Con Docker Engine anterior a 28, no confíes solo en el enlace a localhost para aislar el puerto de la red local.
Actualiza el motor o aplica restricciones de red adicionales; consulta la
[documentación de Docker](https://docs.docker.com/engine/network/port-publishing/).

### Construir la imagen tú mismo

Clona el repositorio y, en [`docker-compose.yml`](../docker-compose.yml), sustituye la línea `image:` por las dos
que vienen comentadas debajo (`image: emuwarr:local` y `build: .`):

```bash
git clone https://github.com/Kisnov/eMuwarr.git
cd eMuwarr
cp .env.example .env
# edita docker-compose.yml como se indica arriba
docker compose up -d --build
```

Uploadrr sale de la carpeta `uploadrr/` del mismo código: la imagen lleva siempre la versión que va con la app.

## 5. Primer arranque

Abre la dirección de [Acceso web](#acceso-web) que corresponda a tu despliegue. El asistente de configuración se abre solo:

1. **Bienvenida.**
2. **Crear admin**: usuario y contraseña de al menos 12 caracteres, con mayúsculas, minúsculas, un número y un
   símbolo.
3. **Tu tracker**: el primero al que subirás (eMuwarez viene elegido), su API key y el tag del grupo de subida; con
   eMuwarez, también tu usuario. Para continuar hay que pulsar «Probar conexión» y que funcione. Los demás trackers se
   añaden después en Configuración.
4. **Instancias**: Radarr y/o Sonarr con nombre, URL y API key. La URL es la que alcanza este contenedor: dentro de
   él, `localhost` es el propio contenedor, no el host. «Probar conexión» también avisa si las carpetas raíz de la
   instancia no se ven desde aquí (sección 2).
5. **TMDb**: API key y región. Es obligatoria: traduce los títulos de las series, detecta el proveedor de los
   WEB-DL y la necesita Uploadrr para la ficha.
6. **qBittorrent**: URL del WebUI, tag, usuario y contraseña. Se puede omitir.
7. **Proveedores de vídeo**: el orden de preferencia cuando el contenido está en varias plataformas.
8. **Imágenes**: dónde se suben las capturas. De entrada va Pixhost, que no necesita key; se puede quitar o cambiar por otro.
9. **Completar.**

Todo se puede cambiar después en Configuración. Luego, en el Panel, pulsa ↻ Sincronizar todo (biblioteca,
catálogo y peticiones); desde Tareas se repiten solas cada cierto tiempo.

Para subir algo, pulsa **Subir** en la Biblioteca. El asistente comprueba el fichero (que se pueda leer y enlazar en
la carpeta de subidas), el directorio de salida de Uploadrr, qBittorrent, el host de imágenes y
eMuwarez (si es el destino); después genera el nombre y lanza la subida. El progreso y los logs están en Subidas.

## 6. Uploadrr

Va dentro de la imagen, en `/opt/Uploadrr`: no hay nada que montar ni configurar. Lo que guarda y tiene que
sobrevivir a recrear el contenedor está en `/config/Uploadrr`: `config.yaml` y `cookies/` en
`data/`, y los temporales de cada subida en `tmp/`. La imagen trae los enlaces de `/opt/Uploadrr/data/config.yaml`,
`cookies` y de `/opt/Uploadrr/tmp` a esos sitios, y `docker-entrypoint.sh` crea los destinos; la
primera vez, `config.yaml` sale del ejemplo de la imagen. El resto de `data/` (servicios, etiquetas, plantillas...)
se queda en la imagen, así que una versión nueva lo actualiza.

Si vienes de una versión anterior, las copias de esos ficheros que quedaron en `/config/Uploadrr/data` ya no se
usan, y no se borran solas. Si alguna vez editaste a mano `services.json`, `tags.json` o una plantilla, ese cambio ya
no se aplica.

Antes de cada subida, la app escribe un config solo para ella en `/config/config_uploadrr/` con las claves de TMDb y
eMuwarez, los hosts de imágenes y qBittorrent, y lo borra al terminar (y al arrancar, si quedó alguno). Lo saca de
`/config/Uploadrr/data/config.yaml` y no lo toca: si quieres cambiar algo a mano, edita `config.yaml`.

Las versiones anteriores escribían las claves en `config.yaml` y guardaban el de verdad en `config.yaml.bak`. La
primera vez que arranca esta versión, si hay un `.bak` distinto de `config.yaml`, el `.bak` pasa a ser `config.yaml`
(así no se pierde lo que editaste en él) y después se aparta como `config.yaml.migrado`, que puedes borrar.

Un Uploadrr anterior a esta versión (otra ruta en `UPLOADRR_PATH`) no admite el config por subida: la subida
falla con un aviso para que lo actualices, en vez de escribir en su `config.yaml`. Lo mismo si no es de la misma
versión que eMuwarr: actualiza los dos a la vez, o deja la ruta que trae la imagen. Los ficheros de tracker
(`data/trackers`) de ese Uploadrr no cuentan en una subida de eMuwarr: cada subida le pasa los que eMuwarr leyó al
arrancar.

## 7. Actualizar

```bash
docker compose pull
docker compose up -d
```

La base de datos se migra sola, después de guardar y comprobar una copia en `/config/backups/pre-migracion-*.db`.
Si no se puede guardar una copia válida, la aplicación no arranca y no cambia el esquema. Revisa el espacio y los
permisos del volumen de configuración y vuelve a arrancar. Si la versión nueva falla después de migrar, vuelve a
la anterior con `EMUWARR_TAG`; si cambió el esquema, hay que restaurar esa copia
([Versiones y volver atrás](../README.md#versiones-y-volver-atrás)). Si construyes la imagen tú, haz `git pull` y
repite los dos comandos de [Construir la imagen tú mismo](#construir-la-imagen-tú-mismo).

### Comprobar la firma de la imagen

Las imágenes publicadas van firmadas con [Sigstore](https://docs.sigstore.dev) desde la versión siguiente a la 2.12.0.
No hay una clave que descargar: la firma acredita que la imagen la construyó el flujo «Publicar versión» de este
repositorio. Con [cosign](https://docs.sigstore.dev/cosign/system_config/installation/) 3 o posterior:

```bash
cosign verify ghcr.io/kisnov/emuwarr:latest \
  --certificate-identity https://github.com/Kisnov/eMuwarr/.github/workflows/publicar.yml@refs/heads/dev \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

`:dev` se comprueba igual. No van firmadas `:multitracker`, las `:pr-<n>`, las que construyas tú ni una publicada
sin Actions con `scripts/desplegar.sh`.

`cosign verify` muestra el digest que ha comprobado (`sha256:…`). Para desplegar exactamente esa imagen, ponla en el
Compose como `ghcr.io/kisnov/emuwarr@sha256:…` en vez de una etiqueta, que puede cambiar con la siguiente versión.

## 8. Backup

En Configuración → Backup, «Crear backup ahora» genera un `.tar.gz` de `/config` en `/config/backups`, sin la
carpeta de subidas por defecto (`/config/Uploadrr/uploads`) ni los temporales de Uploadrr. La de
`UPLOADRR_UPLOADS_DIR` (`/data/uploads/emu`) está fuera de `/config`, así que tampoco entra: son enlaces, y para
seguir sembrando tras restaurar en otro disco hay que respaldarla aparte, igual que las de
`UPLOADRR_EXTRA_UPLOADS_DIRS`. En la misma pestaña se restaura. Como el
backup queda dentro de `/config`, bájalo con «Descargar» y guárdalo en otro disco; para restaurar en otra
instalación, súbelo con «Subir un backup…» y elígelo al restaurar. Si cambian los ajustes o la configuración de una
instancia guardados en la base de datos mientras se prepara la copia, la restauración se cancela antes de publicar la
base. Espera a que terminen los cambios y vuelve a intentarlo. Esta comprobación utiliza WAL, el modo normal de SQLite
en la aplicación.

Cada día a las 03:30 (hora de `TZ`, por defecto Europe/Madrid) la tarea «Copia de seguridad», en Tareas, guarda
una copia automática sin claves (`emuwarez_config_auto_*.tar.gz`) y deja las últimas 7; el número y la hora se
cambian en la propia tarea. Si falla, sale un aviso en la campana. Antes de restaurar, la app guarda lo que había,
con claves, en `emuwarez_config_antes_de_restaurar_*_with_secrets.tar.gz` (deja las últimas 5 y,
si una restauración falló y se repitió, la que tiene lo que había antes del primer intento, que es la más antigua de
esos intentos): restaurar esa copia deshace la restauración, y si no se puede crear no se restaura nada. Las de antes
del primer intento se guardan hasta que una restauración termina bien; entonces quedan las de las últimas 5 veces. De las `pre-migracion-*.db` deja las tres
últimas y conserva la primera copia válida del esquema que se está migrando si hay reintentos. Las manuales y las
que subes no se borran solas. Si un apagado brusco deja archivos ocultos `.pre-migracion-*.part`, son copias
no publicadas. Una restauración también puede dejar carpetas `/config/backups/.restore-*` o archivos
`/config/.restore-raw-*.part`. Retira solo esos temporales, con el contenedor y cualquier CLI que use la base
detenidos. Conserva los `.db` y `.tar.gz` definitivos de `/config/backups`.
Una copia que descomprimida pase de 10 GB o de 100.000 archivos, muy por encima de lo normal, no se restaura desde la
aplicación, aunque la hiciera una versión anterior. Si al deshacer una restauración lo que hay ahora pasa de ahí, se
guarda aparte en `emuwarez_no_restaurable_*` (deja las mismas que en el caso anterior). Esas se restauran a mano: con el contenedor detenido,
haz una copia de la carpeta de `/config`, borra de ella `emuwarez_uploadrr.db-wal` y `emuwarez_uploadrr.db-shm` y
descomprime el archivo dentro con `tar -xzf <archivo> -C <carpeta de /config>`. Así se sustituye la base entera: vuelven
las contraseñas de entonces y, si el archivo no lleva las claves, hay que ponerlas otra vez.
Todas las copias se guardan legibles solo por su dueño, en una
carpeta que solo él puede abrir. Con «Incluir las claves en las copias automáticas» (apagado por defecto) las
automáticas llevan también las claves y se llaman `…_with_secrets.tar.gz`.

La tarea «Mantenimiento» (04:00) borra del historial de tareas lo de más de 90 días, deja en las últimas 200 líneas
el registro de las subidas terminadas sin fallo de hace más de 30 días (el de las fallidas se conserva entero),
borra los avisos leídos de más de 30 días y optimiza la base. También borra las capturas y demás temporales que
Uploadrr deja de cada subida (`/config/Uploadrr/tmp`) cuando llevan 7 días sin tocarse: reintentar o reenviar a
qBittorrent una subida más antigua los vuelve a generar. Los días se cambian en la propia tarea. No toca las subidas
ni nada que enlacen.

El backup no lleva las claves. En la base de datos van vacías las API keys (TMDb, eMuwarez, N.O.B.S, Milnueve, Radarr/Sonarr, hosts
de imágenes), la contraseña de qBittorrent, el webhook de Discord, el token de Telegram y la clave del widget de Homepage, y de
`/config/Uploadrr/data` no entran `config.yaml`, `config.yaml.bak`, `config.yaml.migrado` ni `cookies/`, que pueden llevar claves de
cualquier tracker, ni las configuraciones antiguas de Uploadrr (`config.py`, `config.json`,
`backup/old_config.py`). Los config de las subidas en curso (`/config/config_uploadrr/`) no van en ninguna copia, tampoco
en la que lleva las claves, ni el estado de las subidas en marcha (`limitador/`, `eventos_uploadrr/`).
La contraseña de acceso a la app sí va, como hash. Al restaurarlo, las claves que tengas
puestas y esos ficheros se quedan como están; en una instalación nueva, vuelve a poner las claves en Configuración.
Restaurar una copia no recupera usuarios ni contraseñas antiguos: se mantienen los de ahora (en una instalación sin
administrador se usan los de la copia) y se cierran todas las sesiones, la tuya también, así que hay que volver a
iniciar sesión.

Desde la línea de comandos se crea el mismo backup. Con `--include-secrets` lleva también las claves y esos
ficheros, por ejemplo para pasar la instalación a otra máquina; al restaurarlo, sus claves sustituyen a las que
tengas. Guárdalo donde guardarías esas claves.

```bash
docker exec emuwarr emuwarr maintenance backup
docker exec emuwarr emuwarr maintenance backup --include-secrets --confirm RESTAURAR_CONFIG
```

## 9. Problemas frecuentes

### El contenedor se para nada más arrancar

```bash
docker logs emuwarr
```

Si sale `mkdir: cannot create directory ‘/config/Uploadrr’: Permission denied`, el `PUID:PGID` del contenedor no
puede escribir en `/config`. Arréglalo en el host y vuelve a arrancar:

```bash
chown -R "$PUID:$PGID" /srv/emuwarr/config   # los de la sección 3
docker compose up -d
```

### PUID/PGID no coinciden con el dueño de la media

Con otro usuario, la app no puede editar las pistas de un MKV de la biblioteca (usa una copia o lo omite). Y aunque pueda
leer la media, el enlace sale simbólico en vez de duro. Pon en el `.env` el UID y GID que da `id` para el dueño de
la media y recrea el contenedor con `docker compose up -d`.

### «No se puede preparar la carpeta de subida»

La carpeta de subidas no existe y el contenedor no ha podido crearla, normalmente porque la carpeta padre es de
root. En el log de arranque sale `No se pudo crear la carpeta de subidas`. Créala con el dueño correcto:

```bash
mkdir -p /srv/data/uploads/emu
chown "$PUID:$PGID" /srv/data/uploads/emu   # los de la sección 3
docker compose restart
```

### La comprobación dice «enlace simbólico»

Cuando todo va bien, el asistente muestra `/data/uploads/emu (enlace duro)`. Si dice `enlace simbólico`, mira los
casos de la sección 2: carpeta de subidas en otro sistema de ficheros, montaje sin enlaces duros, o media que no es
de `PUID:PGID`. Un fichero suelto se subiría con el nombre de la biblioteca y sembrando el original, así que hay
que arreglarlo: mueve la carpeta de subidas al sistema de ficheros de la media o corrige el dueño de la media.

### qBittorrent no siembra

Con qBittorrent 5.0 o posterior, eMuwarr lo mira antes: «Probar conexión» de qBittorrent y las comprobaciones de cada
subida avisan si no encuentra la carpeta de subidas en la misma ruta, y una carpeta de entrada no sube sola mientras
tanto. Con versiones anteriores no se puede preguntar.

Si el torrent sale en qBittorrent con ficheros que faltan, qBittorrent no ve la carpeta de subidas en la misma ruta
que este contenedor. Monta en los dos la misma raíz con la misma ruta (sección 2). El registro de la subida lo dice
justo después de subir («qBittorrent no encuentra los ficheros en …», con la ruta donde los busca qBittorrent). Cuando
lo corrijas, fuerza una comprobación del torrent en qBittorrent.

Si en cambio el asistente dice «qBittorrent no conectado», revisa la URL del WebUI en Configuración: tiene que ser
alcanzable desde el contenedor, así que usa la IP del host o el nombre del servicio, no `127.0.0.1`.

### «El archivo no es accesible», o la instancia no deja ver el contenido

El contenedor no ve la media en la ruta que reporta Radarr/Sonarr. O montas la media igual que en Radarr/Sonarr
(`/srv/data:/data` en todos), o añades una regla en Configuración → Diagnóstico → *Mapeo de rutas (biblioteca
remota)*.

### «Directorio de salida no escribible»

Es `/opt/Uploadrr/tmp`, que apunta a `/config/Uploadrr/tmp`. Comprueba que los enlaces existen y que `/config` es
del `PUID:PGID`:

```bash
docker exec emuwarr ls -la /opt/Uploadrr /opt/Uploadrr/data
ls -la /srv/emuwarr/config/Uploadrr
```

`tmp` tiene que verse como enlace a `/config/Uploadrr/tmp`, y `config.yaml` y `cookies` de `data`
como enlaces a `/config/Uploadrr/data/...`.

### Pantalla en blanco o 404 en la raíz

- Con la imagen publicada, vuelve a bajarla: `docker compose pull && docker compose up -d`.
- Si la construyes tú, comprueba que el frontend llegó a la imagen:
  `docker exec emuwarr ls /app/frontend/dist/` tiene que mostrar `index.html` y `assets`. Si no, la
  compilación del frontend falló: reconstruye y mira la salida de `npm run build`.
- Detrás de un proxy inverso, sírvela en la raíz de un dominio o subdominio. El frontend pide sus ficheros a
  `/assets/…`, así que en una subruta (`https://servidor/emuwarez/`) la página sale en blanco.

### Detrás de un proxy inverso, todos los accesos fallidos cuentan como uno

El bloqueo tras varios intentos de acceso fallidos va por IP. uvicorn solo se fía de la cabecera
`X-Forwarded-For` si la petición llega de una IP de `FORWARDED_ALLOW_IPS` (por defecto, solo `127.0.0.1`).
Con el proxy en otro contenedor o en otra máquina, la app ve la IP del proxy para todo el mundo: unos
cuantos fallos de cualquiera bloquean el acceso a todos durante un rato. Pon la IP del proxy (o su red de
Docker) en el `docker-compose.yml`:

```yaml
    environment:
      - FORWARDED_ALLOW_IPS=172.18.0.0/16   # la red del proxy; o su IP exacta
```

No pongas `*` si la app también es accesible sin pasar por el proxy: cualquiera podría inventarse la IP.

### Construida en Windows, el contenedor no arranca con «no such file or directory»

Git ha convertido `docker-entrypoint.sh` a finales de línea CRLF. Construye desde una copia con LF:

```bash
git -c core.autocrlf=false archive HEAD | docker build -t emuwarr:local -
# con `image: emuwarr:local` en docker-compose.yml
docker compose up -d
```

### He olvidado la contraseña

```bash
docker exec -it emuwarr emuwarr web reset-password --username admin
```

Sin terminal (un script), la contraseña nueva puede ir en la variable `EMUWAREZ_ADMIN_PASSWORD`, y entonces no se
pide; tiene que cumplir los mismos requisitos. Pásala con `docker exec -e EMUWAREZ_ADMIN_PASSWORD emuwarr ...` desde
una variable ya exportada en tu shell, no escrita en la orden, para que no quede en el historial. `web create-admin`
la lee igual.

## 10. Diagnóstico

```bash
docker logs emuwarr --tail 50
docker exec emuwarr emuwarr web doctor
docker exec emuwarr emuwarr web setup-status
```

`web doctor` revisa que `/config` sea escribible, la base de datos, el frontend, Uploadrr, las rutas permitidas,
las claves de TMDb y de algún tracker, las instancias de Radarr/Sonarr y las herramientas (versión de ffmpeg, mediainfo,
mkvmerge y mkbrr, y si las capturas de Dolby Vision perfil 5 funcionan con libplacebo y Vulkan). En la web,
Configuración → Diagnóstico muestra la versión, esas mismas comprobaciones, la base de datos y el inventario de
`/config`, y Logs, los registros de la app y de cada subida. La CLI
completa está en [`cli.md`](cli.md).

## 11. Widget para Homepage

[Homepage](https://gethomepage.dev) puede enseñar unos contadores de la app con su widget `customapi`. En
Configuración → «Widget para Homepage», «Generar clave» crea una clave de solo lectura y la enseña entera una sola
vez (después la app solo guarda su hash; si la pierdes, regenerarla invalida la anterior). Esa clave abre solo
`GET /api/widget`: no vale para ninguna otra ruta y no hace falta iniciar sesión. Sin clave, `/api/widget`
responde 404; con una clave ausente o incorrecta, 401.

La respuesta es un JSON plano:

| Clave | Qué cuenta |
|---|---|
| `peticiones_listas` | Peticiones «listas para subir» (el contador del Panel). |
| `subidas_hoy` | Subidas terminadas con éxito desde las 00:00 de la zona horaria del servidor (`TZ`). |
| `subidas_fallidas` | Subidas fallidas que siguen en Subidas (desaparecen al reintentarlas o borrarlas). |
| `en_cola` | Subidas esperando su turno o preparándose. |
| `subiendo` | Subidas en marcha. |

Homepage manda la clave en una cabecera (`headers` del widget); la app acepta `X-Api-Key` y `Authorization: Bearer`.
En el `services.yaml` de Homepage (cambia el host y el puerto por los de tu app y pega tu clave):

```yaml
- eMuwarr:
    icon: mdi-upload
    href: http://192.168.1.10:9494
    widget:
      type: customapi
      url: http://192.168.1.10:9494/api/widget
      refreshInterval: 30000
      headers:
        X-Api-Key: emuw_pega-aquí-tu-clave
      mappings:
        - field: peticiones_listas
          label: Listas para subir
          format: number
        - field: subidas_hoy
          label: Subidas hoy
          format: number
        - field: en_cola
          label: En cola
          format: number
        - field: subidas_fallidas
          label: Fallidas
          format: number
```

El `services.yaml` guarda la clave en claro: quien lea la carpeta de Homepage la verá, pero con ella solo puede leer
esos cinco números. Para quitar el acceso, «Quitar clave» (o regenerarla) en Configuración. Si Homepage llega a la
app a través de un proxy inverso, el proxy tiene que pasar la cabecera `X-Api-Key` (los habituales lo hacen).

## Firma por destino

En el bloque `SIGNATURES` de `/config/Uploadrr/data/config.yaml`, añade una línea
por destino con dos espacios de sangría, por ejemplo `  mode_NOBS: none`. Usa el código exacto de Uploadrr. Escribe el bloque en varias líneas, no como una lista entre llaves.
Solo activa una firma si las normas de ese tracker la permiten. Una prohibición tiene prioridad.

- `none` desactiva el crédito automático de eMuwarr. Es el valor predeterminado fuera de eMuwarez. En eMuwarez conserva la firma personalizada que seleccione tu configuración.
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
