# Política de seguridad

## Versiones con soporte

Solo la última: la imagen `ghcr.io/kisnov/emuwarr:latest`, construida desde `main`, que es siempre la última versión publicada (el desarrollo va en `dev`). No se mantienen
versiones antiguas.

## Qué puedes esperar y qué no

eMuwarr está pensada para una persona, en su propio servidor y en una red de confianza. Lo que hace:

- El panel y sus datos piden iniciar sesión; el widget y la conexión MCP usan cada uno su propia clave.
- La contraseña se guarda con hash y sal (PBKDF2), y varios intentos fallidos seguidos bloquean el inicio de sesión
  durante un rato.
- Cada clave se envía solo al servicio al que pertenece y no debe aparecer en los registros ni en la API.
- Las conexiones HTTPS comprueban el certificado.
- El Compose del repositorio publica el puerto solo en `127.0.0.1` y el contenedor no corre como root.
- La copia diaria no lleva las claves salvo que lo actives. La copia de antes de migrar o de restaurar sí las lleva.
- Las imágenes publicadas a partir de la versión siguiente a la 2.12.0 van firmadas:
  [cómo comprobarlo](../docs/DEPLOYMENT_DOCKER.md#comprobar-la-firma-de-la-imagen).

Lo que **no** hace, y queda de tu parte:

- **No sirve HTTPS.** No abras el puerto a Internet: úsala en local, en tu LAN o por VPN, o detrás de un proxy con
  HTTPS que administres tú. Ver [Acceso web](../docs/DEPLOYMENT_DOCKER.md#acceso-web).
- **No cifra las claves guardadas.** Quien pueda leer `/config`, o una copia hecha con claves, puede leerlas.
- **No separa permisos entre usuarios.** Quien inicia sesión puede hacerlo todo, incluido subir y cambiar ajustes.
- **No protege de los servicios que le conectes.** Radarr, Sonarr, qBittorrent y los trackers son los que tú
  configuras: usa los tuyos o de confianza.

## Cómo avisar de un fallo de seguridad

No abras un issue público con un fallo de seguridad. Usa el aviso privado de GitHub:
[Security → Report a vulnerability](https://github.com/Kisnov/eMuwarr/security/advisories/new). Cuenta qué has
visto, qué impacto crees que tiene y cómo reproducirlo, y la versión de la imagen.

Si el fallo está en la subida en sí (el programa que se lanza para subir a eMuwarez, `uploadrr/`), vale el mismo
aviso: su código vive en este repositorio.

## Qué cuenta

- Entrar o usar la API sin haber iniciado sesión, o con una sesión que ya no debería valer.
- Que una clave salga donde no debe: las de eMuwarez u otro tracker, TMDb, qBittorrent,
  Radarr/Sonarr o la del widget, en un registro, en la salida o un fichero temporal de una subida, o en una respuesta
  de la API.
- Leer o escribir ficheros fuera de las carpetas que la aplicación gestiona (biblioteca, carpeta de subidas y los
  temporales de `uploadrr/`).
- Subir algo distinto de lo que se pidió (por ejemplo, un `.torrent` o unas capturas de otro fichero).
- Ejecutar comandos o acciones no previstas a través de un dato que llega de fuera (un nombre de fichero, un título,
  una respuesta de otro servicio).

En `uploadrr/` solo se mantienen los trackers con tabla en `data/trackers/`; lo demás heredado del Uploadrr original no se
revisa salvo que el fallo afecte a una subida. Los fallos exclusivos de otros programas (qBittorrent, el
propio tracker, ffmpeg…) repórtalos a sus responsables; los de la integración con ellos, aquí.

## Claves y datos personales

Nunca pegues una clave, el contenido de la base de datos ni una copia de seguridad en un issue, un mensaje o un
registro. Si crees que una clave se ha filtrado, cámbiala primero en el servicio al que pertenece (eMuwarez, TMDb,
qBittorrent…) y avísame después.

## Qué esperar

El mantenimiento lo lleva una sola persona, sin plazos garantizados. Se confirmará el aviso en cuanto se vea y se
arreglará en la siguiente versión que se publique.
