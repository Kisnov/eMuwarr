# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Uploaders de trackers privados UNIT3D, sobre todo hispanohablantes (eMuwarez, https://emu-warez.com, es el primero),
con Radarr y Sonarr en un NAS doméstico. Saben lo que es
un release, un pack, un trump o el seeding; quieren subir contenido de su biblioteca, a menudo para cubrir peticiones con
recompensa, sin hacerlo a mano. Trabajan sobre todo en escritorio (1280-1440 px); el móvil sirve para mirar el estado y
alguna acción suelta.

## Product Purpose

Convierte la biblioteca de Radarr/Sonarr en subidas correctas a cada tracker configurado sin cambiar los nombres de la biblioteca: sincroniza, cruza con
las peticiones abiertas y con lo que ya hay en el tracker, genera el nombre con la nomenclatura del tracker, enlaza los
ficheros en una carpeta de subidas aparte (para seguir sembrando) y lanza la subida con Uploadrr, que va dentro de la
imagen. El éxito es subir más y bien (sin rechazos ni duplicados) con menos trabajo manual.

## Positioning

Una herramienta hecha para una lista cerrada de trackers UNIT3D, no para cualquiera: cada uno tiene su definición en
`uploadrr/data/trackers/` (categorías, normas, nomenclatura y límite de API; ver [trackers](trackers.md)). Trabaja sobre la biblioteca real del NAS sin cambiar el nombre de sus ficheros.

## Operating Context

- Autoalojada en Docker en el NAS, junto a Radarr, Sonarr, qBittorrent y Jellyfin; se abre en el navegador del PC.
- Flujos principales: Panel (qué se puede subir hoy), Biblioteca y su ficha, Peticiones, el asistente de subida y «Subir por
  lotes», Subidas y su detalle, Estadísticas del perfil; además Configuración, Tareas, Instancias y Logs.
- La CLI (`emuwarez_uploader.py`) arranca el servidor y hace el mantenimiento; subir y sincronizar es cosa de la web.

## Capabilities and Constraints

- Interfaz en castellano (por defecto), inglés y catalán. README y docs de usuario en castellano primero.
- Nunca se renombra un fichero de la biblioteca ni se escribe en uno que comparta inodo con un torrent que se siembra:
  Jellyfin usa los nombres de Sonarr/Radarr. Un MKV con un solo enlace recibe en su sitio el nombre de las pistas y el
  título interno.
- Autoalojado y de un solo proceso: SQLite, un uvicorn, bus de eventos en memoria; sin servicios externos propios. El
  servidor avisa por `/api/eventos` en vez de que la interfaz sondee.
- Ningún secreto a la vista: las claves de los trackers y TMDb nunca salen en logs, respuestas ni pantallas.
- Cada tracker tiene su límite de API (eMuwarez, 30 llamadas por minuto), compartido con Uploadrr.

## Brand Commitments

- Nombre: eMuwarr.
- Voz: directa y técnica, de tú, frases cortas, con la jerga del tracker (release, pack, trump, seeding) sin explicarla.

## Evidence on Hand

- Capturas de la interfaz: las del README en `docs/readme/` (castellano e inglés) y las de la web en `docs/capturas/` (Panel, Biblioteca, Subidas, ficha de petición, pistas, Configuración).
- Datos de prueba: `python emuwarez_uploader.py demo seed` siembra una biblioteca ficticia. No hay testimonios, cifras de
  uso ni usuarios externos que citar.

## Product Principles

1. La biblioteca es intocable: cualquier acción que pueda afectarla se hace en la carpeta de subidas o no se hace.
2. Decir la verdad sobre el estado: si algo no se pudo cargar o una instancia no responde, se dice; nunca un vacío que
   parezca «no hay nada».
3. Lo que se puede subir hoy, primero: cada pantalla lleva a la siguiente subida útil con el menor número de pasos.
4. Evitar el rechazo antes de subir: nombre, pistas, castellano y duplicados se comprueban antes del botón «Subir».

## Accessibility & Inclusion

Buenas prácticas, sin un estándar certificado: todo se puede hacer con teclado, foco visible, contraste AA en el texto,
nombres accesibles en los controles y nada que dependa solo del hover.
