# Instalar eMuwarr en Unraid y Synology

Dos plantillas listas para la imagen `ghcr.io/kisnov/emuwarr`. Para cualquier otro servidor, mira
[DEPLOYMENT_DOCKER.md](DEPLOYMENT_DOCKER.md). Las plantillas del NAS ajustan las rutas y el usuario,
y mantienen el acceso web desde la red local.

## Lo único que tienes que acertar: las rutas

eMuwarr enlaza cada fichero que subes en una **carpeta de subidas** y se la pasa a qBittorrent. Para que ese enlace
sea **duro** (no ocupa disco y qBittorrent siembra el fichero de verdad), pasa todo esto:

1. La media y la carpeta de subidas están en **el mismo share / carpeta compartida**. Un enlace duro no cruza de
   uno a otro, aunque estén en el mismo disco. Lo normal es un solo share `data` con `data/media/...` y
   `data/uploads/emu`.
2. Radarr, Sonarr, qBittorrent y eMuwarr montan ese share en **la misma ruta** (`/data`).
3. eMuwarr corre con un usuario que es **dueño de la media**.

Si algo de esto falla, la app no se rompe: enlaza con un enlace simbólico y la comprobación de la subida te lo
avisa. Detalles y casos raros (varios discos, CIFS/NFS): [DEPLOYMENT_DOCKER.md](DEPLOYMENT_DOCKER.md#2-las-rutas).

## Unraid

Plantilla: [`deploy/unraid/emuwarr.xml`](../deploy/unraid/emuwarr.xml).

1. En el terminal de Unraid, crea las carpetas con el dueño habitual de Unraid (`nobody:users`, 99:100):

   ```bash
   mkdir -p /mnt/user/appdata/emuwarr /mnt/user/data/uploads/emu
   chown 99:100 /mnt/user/appdata/emuwarr /mnt/user/data/uploads/emu
   ```

   Si tu media está en otro share (no `data`), crea `uploads/emu` dentro de **ese** share y ajusta `Data` y
   `Uploads folder` en el paso 3.
2. Copia la plantilla al USB de Unraid:

   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-emuwarr.xml \
     https://raw.githubusercontent.com/Kisnov/eMuwarr/dev/deploy/unraid/emuwarr.xml
   ```

3. En **Docker → Add Container**, elige `emuwarr` en *Template*. Revisa:
   - **Config**: `/mnt/user/appdata/emuwarr`.
   - **Data**: tu share de datos, el mismo que montan Radarr, Sonarr y qBittorrent y en la misma ruta (`/data`).
   - **Uploads folder**: una carpeta dentro de `/data`.
   - La plantilla ya pone `--user 99:100`, `--init` y un límite de 2 núcleos y 2 GB (en *Extra Parameters*): sube
     los dos límites si subes *Subidas en paralelo* en Configuración.
4. **Apply**, y abre `http://<IP-de-Unraid>:9494`: el asistente de primer arranque te guía.
5. Actualizar: Docker → *Check for updates* → *apply update*.

Notas de Unraid:

- Si Radarr/Sonarr/qBittorrent usan otro usuario (por ejemplo 1000:1000), pon ese en `--user` para que sea dueño de
  la media.

## Synology (Container Manager)

Proyecto: [`deploy/synology/docker-compose.yml`](../deploy/synology/docker-compose.yml). Requiere DSM 7.2+ con
Container Manager.

1. En **File Station**, crea `docker/emuwarr/config` (en la carpeta compartida `docker`) y, dentro de tu carpeta
   compartida de datos (`data`), `uploads/emu`.
2. Averigua tu UID y GID por SSH: `id tu_usuario` (p. ej. `uid=1026 gid=100`). Tiene que ser el dueño de la media y
   de las dos carpetas anteriores; si no, dales permisos de lectura y escritura en *Propiedades → Permisos*.
3. En **Container Manager → Proyecto → Crear**: nombre `emuwarr`, ruta `/volume1/docker/emuwarr`, origen
   *Crear docker-compose.yml* y pega el contenido del fichero. Cambia `user:` y las dos rutas de `volumes`
   (`/volume1/...`) por las tuyas.
4. Siguiente, siguiente, **Hecho**. Abre `http://<IP-del-NAS>:9494`.
5. Actualizar: Proyecto `emuwarr` → *Acción → Detener*, *Construir* (descarga la imagen nueva) y *Iniciar*.

Notas de Synology:

- Los enlaces duros solo funcionan dentro de **una** carpeta compartida y de un mismo volumen: la media y las
  subidas, bajo `/volume1/data`.
- En volúmenes Btrfs también valen los enlaces duros; no uses carpetas cifradas ni montajes CIFS/NFS para la media.
- Radarr, Sonarr y qBittorrent tienen que montar esa misma carpeta como `/data`. Si en Radarr/Sonarr la ven con otra
  ruta, añade una regla en Configuración → Diagnóstico → *Mapeo de rutas*.

## Acceso al NAS

Las plantillas de Unraid y Synology publican el puerto 9494 en las interfaces del NAS para conservar el acceso
desde otro equipo y el enlace WebUI de Unraid. Usa una red local o VPN de confianza, limita el puerto con el
cortafuegos del NAS o de la red y no lo reenvíes en el router ni lo expongas directamente a Internet.

En Synology puedes restringir la publicación al cambiar `"9494:9494"` por `"192.168.1.10:9494:9494"` en el
Compose, usando la IP privada del NAS en la red deseada. En Unraid la plantilla no restringe la dirección:
limita el acceso con el cortafuegos de la red. El Compose general tiene
[otras opciones de acceso](DEPLOYMENT_DOCKER.md#acceso-web).

## Primer arranque

El asistente web pide, por este orden: el usuario administrador, la clave de un tracker (eMuwarez u otro), las instancias de Radarr y
Sonarr (la URL tiene que ser alcanzable desde el contenedor: la IP del NAS, no `localhost`), la clave de TMDb y
qBittorrent (opcional). Las claves **no** van en la plantilla ni en el compose. Al acabar, pulsa ↻ *Sincronizar todo*
en el Panel. Más detalle en [DEPLOYMENT_DOCKER.md](DEPLOYMENT_DOCKER.md#5-primer-arranque).

Si algo falla, `docker logs emuwarr` (o *Registro* del contenedor en Unraid/Synology) y la lista de problemas
frecuentes de [DEPLOYMENT_DOCKER.md](DEPLOYMENT_DOCKER.md#9-problemas-frecuentes).
