# Plan: lo que queda pendiente

Solo lo que falta. Lo que ya está hecho (la revisión de octubre de 2026, las oleadas 3 y 4, la subida por lotes, el
rediseño de la interfaz…) se puede ver en el historial de commits y de PRs, y no se repite aquí. **Actualiza este
fichero en el mismo PR que cierra un punto: bórralo.**

## Por decidir

- **Subida por lotes:** si guardar los `campos` de un elemento y crear su trabajo van en una sola transacción. Se
  decide al probarla en el NAS.
- **Editar el original con un enlace simbólico sin registrar (#107):** `upload_folder.reason_not_to_edit` veta la
  edición si el original lo siembra un enlace simbólico de una subida registrada (`prepared_path` o
  `enlaces_sembrados_sin_fila`). No ve uno que no tenga fila ni rastro (hecho a mano, o de una subida posterior a la
  copia que se restauró), y solo importa con la carpeta ya en el disco del original: en otro disco no se edita nunca.
  Recorrer la carpeta de subidas lo cubriría a medias (no ve una carpeta anterior) y haría que el enlace suelto de
  una subida fallida vetara la edición. Hoy queda como límite conocido. Con `UPLOADRR_EXTRA_UPLOADS_DIRS` sí se recorren
  todas las carpetas de subidas: ahí un fichero que antes salía como simbólico pasa a tener enlace duro.

- **Peticiones automáticas: enviarlas solas.** «Para pedir» (Peticiones) ya lista lo que Radarr/Sonarr llevan N días
  sin encontrar y el tracker no tiene, con su formulario rellenado. La API de UNIT3D no crea peticiones (solo
  `GET /api/requests/filter` y `/{id}`): enviarlas sin abrir el navegador pide al staff de eMuwarez una ruta
  `POST /api/requests` o permiso para usar la sesión web (cookie + CSRF), con un máximo por semana. Gabriel lo pregunta.

## Por probar en el NAS: carpeta de entrada

- Verificar «Subir sola» con una edición MKV en la copia reflink. La aprobación comprueba la
  identidad y los metadatos del fichero al preparar el trabajo, pero no congela el contenido de un enlace duro.
  Si el original se modifica mientras Uploadrr lo lee, no hay una instantánea del contenido. Tampoco si lo que se sube
  es un enlace simbólico (la carpeta de subidas en otro disco) y otro fichero sustituye al original tras lanzar Uploadrr.

## Por hacer: descripciones y prevalidación

- **Subtítulos forzados: distinguir No de desconocido.** En los avisos previos, tratar como desconocido el indicador
  ausente en MediaInfo sin cambiar las reglas de marcado ni la edición del fichero. Cubrir los tres estados en pruebas.
- **Informe MediaInfo incompleto.** Detectar pistas ausentes o bitrates no disponibles en el informe respecto a los
  datos disponibles, sin inventar valores, exigir campos no aplicables ni bloquear la subida.

## Por hacer: fallos conocidos que las pruebas dejan en `xfail`

Cada uno tiene una prueba `xfail(strict=True)`: al arreglarlo, quita la marca y borra el punto.

- **Una línea `Torrent URL:` cortada con salida no cero** (`tests/test_costura_uploadrr_guion.py`,
  `test_url_cortada_a_medias_no_se_da_por_la_ficha`). Por la lectura del texto de la salida (sin eventos), si el
  proceso muere a mitad de esa línea, sin salto de línea y con un código de salida distinto de cero, la app la da por
  completa: guarda un id de torrent truncado y marca `torrent_subido`, que habilita «Reenviar a qBittorrent». Una línea
  sin terminar no debería contar como prueba de subida.
- **Reconciliar al arrancar con el Uploadrr anterior aún vivo** (`tests/test_reinicio_con_subproceso_vivo.py`,
  `test_reconciliar_no_deja_un_uploadrr_huerfano_vivo`). En una instalación sin Docker, si el servidor se reinicia y
  el proceso de Uploadrr (con sesión propia) sigue en marcha, la subida se da por fallida con «Puedes reintentar»; un
  reintento lanzaría un segundo Uploadrr sobre el mismo `tmp/` y podría duplicar la subida. Al arrancar no se mira
  `process_id`. Falta decidir si se espera a ese proceso, se termina o se marca la subida como incierta.

## Por hacer: copias de seguridad con enlaces simbólicos

- Si un fichero de la carpeta de configuración es un enlace simbólico a otro sitio (por ejemplo, el `config.yaml` de
  Uploadrr), la copia con claves guarda el enlace, no su contenido, y al restaurarla se rechaza. Tampoco sirve la
  copia que se hace antes de restaurar. Guardar el contenido del fichero enlazado, o dejarlo fuera y avisar.

## Por hacer: subir a más trackers

Ya se sube a eMuwarez, N.O.B.S, Milnueve, Torrenteros, DarkPeers, OnlyEncodes+, ReelFliX e InfinityHD; de Lat-Team solo
se leen el catálogo y el perfil (cómo se añade un UNIT3D: [guía de trackers](trackers.md#adding-a-unit3d-tracker) y
[su fichero](trackers-ids.md#cómo-escribir-el-fichero-de-un-tracker)). Queda:

- **Por probar en el NAS:**
  - La primera lectura del catálogo de N.O.B.S y Milnueve: los nombres de sus categorías de series
    (`emu_catalog._CATEGORIAS_SERIE`) salen de sus formularios, no de lo que devuelve su API.
  - «Subir también a…» de una subida vieja a N.O.B.S: los dos torrents sembrando el mismo fichero sin comprobar datos.
  - «Subir también a…» de una subida cuyo `tmp/<nombre>` ya se borró reutiliza las capturas alojadas (el registro dice
    «Capturas: se pasan a Uploadrr…» y la descripción en el tracker lleva las mismas URL), también con un pack.
  - Un lote y una tanda con lo que solo admite Milnueve (una temporada de anime solo en catalán y una en castellano, a
    eMuwarez y Milnueve).
  - Los internacionales (DarkPeers, OnlyEncodes+, ReelFliX, InfinityHD).
- **Lat-Team** sin subida real (`ids_checked` sigue en `false`, así que no se le sube): la cuenta de Gabriel no puede
  subir. Cuando pueda, releer los ids de `/torrents/create`, poner `ids_checked` a `true` y hacer una subida real.
- **seedpool** queda fuera hasta que la cuenta de Gabriel llegue: solo suben MegaPool (12 meses y 25 TiB sembrando) y
  grupos por invitación.
- **Panel con muchos trackers** (se espera a tener 20; decidido el 10/12): entonces no caben todos: elegir qué
  trackers salen en el Panel (`Cuentas` ya recibe la lista a pintar). El resto, en Estadísticas, en tarjetas con más información; al abrir una, el detalle
  completo de ese tracker: todas sus estadísticas y las subidas hechas a él, con póster.
- **Por estudiar: nekoBT (nekobt.to; añadido y estudiado el 22/11).** Tracker público de anime centrado en fansubs y
  grupos, en open beta y en pie (≈ 9.500 usuarios y 47.000 torrents). Necesita un adaptador propio:
  - **No es UNIT3D:** `/api/torrents/filter` da un 404 HTML; tiene su propia API JSON en `https://nekobt.to/api/v1`
    ([documentación](https://wiki.nekobt.to/technical-details/json/)) y Torznab (`/api/torznab/api`). No sirven ni
    `cliente_unit3d.py` ni `Unit3dConTabla`: hace falta un cliente nuevo, con su propio límite de llamadas (no es
    público; un 429 trae `retry_after`).
  - **Autenticación:** una clave de API generada en los ajustes de la cuenta, enviada como cookie `ssid` con la clave
    como valor ([API Keys](https://wiki.nekobt.to/technical-details/api-keys/)). Usar la cookie de la sesión en vez de
    una clave está castigado. Sin clave, `POST /api/v1/upload` → 401 JSON `{"message":"Unauthorized.","error":true}`.
  - **Subida:** `PUT /api/v1/upload/checks` (recomendado: corrige y analiza el título, devuelve avisos y fallos) y
    `POST /api/v1/upload` con JSON: `torrent` (el .torrent en base64), `title` (≤ 512), `category` (solo 1),
    `video_type`, `video_codec`, `level` (nivel de subtítulos, −1 a 3), `mtl`, `otl`, `hardsub`, `anonymous`, `hidden`,
    `primary_group` (id y miembros con su rol), `secondary_groups`, `audio_langs`, `sub_langs`, `fansub_langs` (códigos
    separados por comas, de `GET /api/v1/langs`: hay `es-es`, `es-419`, `ca`, `eu`, `gl`), `description` (Markdown,
    ≤ 8192), `mediainfo` e `ignore_warnings`. Responde `data.id`, o `fails`/`warns`. Los ids de tipo de vídeo (14 BD
    Remux, 13 BD Encode, 9 WEB-DL, 8 WEB Encode…) y de códec (1 H264, 2 H265, 3 AV1…) están en
    [Metadata](https://wiki.nekobt.to/info/metadata/).
  - **El .torrent es otro:** tiene que llevar su tracker público (`https://tracker.nekobt.to/api/tracker/public/announce`)
    y al menos uno de respaldo ([Uploading](https://wiki.nekobt.to/info/uploading/)), nunca el anuncio privado de otro
    tracker. La primera subida de la cuenta, o una cuyo título no reconoce, espera a que la apruebe el staff (hasta 24 h).
  - **Normas** ([Rules](https://wiki.nekobt.to/rules/)): solo anime (con ficha en AniDB, AniList o MAL; nada de imagen
    real); títulos en inglés o romaji; metadatos correctos (tipo, códec, nivel de subtítulos, idiomas); nada de
    codificación por hardware (NVENC, QuickSync); automatizar solo con clave de API y sin spam (no piden permiso previo,
    pero conviene avisar al staff); para subir hay que aprobar antes un examen. No prohíben el audio ni los subtítulos
    en español: se declaran con sus códigos de idioma.
  - **Identificación y nombre:** no pide ids de TMDb, IMDb, AniDB ni MAL. Deduce la serie o película del título con
    Sonarr/Radarr/AniList, así que el nombre tiene que seguir la nomenclatura de anime (`[Grupo] Título - 01 [...]`), y la
    etiqueta del título tiene que ser un grupo registrado en nekoBT, enviado como `primary_group`
    ([Groups](https://wiki.nekobt.to/info/groups/)).
  - **Encaje con eMuwarr:** peor que los UNIT3D: solo la parte de anime de la biblioteca, una nomenclatura propia, un
    .torrent público aparte y campos que eMuwarr hoy no conoce (nivel de subtítulos, MTL/OTL, grupos con roles).

## En beta: Blu-ray y DVD completos

Se suben un ISO de Blu-ray, una carpeta `BDMV` y una carpeta de DVD (`VIDEO_TS`) como `Full BluRay` / `FDVD` (tipo
«Full Disc»); la comprobación «Disco completo: subida en beta» lo avisa sin bloquear. Probado solo con discos de prueba
(2026-12-11): un Blu-ray sintético en carpeta y en ISO UDF y un DVD PAL hecho con dvdauthor, por la app (nombre,
tamaño, idiomas) y por el código de Uploadrr (go-bdinfo, `get_dvdinfo`, capturas, torrent con mkbrr). Un ISO de Blu-ray
con puente ISO 9660 no se sube: go-bdinfo 0.4.2 solo lee UDF puro (se podría arreglar en go-bdinfo). Falta, con un
disco real:

- El nombre (resolución, códecs, HDR e idiomas) frente al BDInfo de la subida, sobre todo un UHD con Dolby Vision (la
  capa de mejora va en otra pista) y el audio Atmos o DTS:X; y el nombre que pone Uploadrr en N.O.B.S y Milnueve.
- Radarr: qué fichero guarda al reescanear una carpeta `BDMV` (un `.m2ts` de `BDMV/STREAM`) o `VIDEO_TS` (un `.VOB`), y
  si la importación de una **descarga** BR-DISK mueve solo el `.m2ts`. «Organizar/Renombrar» o una mejora en Radarr
  rompen el disco: el aviso de beta del asistente lo dice.
- Que qBittorrent siembre la carpeta enlazada. «Subir también a…» de un disco sin su `tmp/<nombre>` rehace las
  capturas (`capturas_alojadas.huellas` solo mira ficheros sueltos).

## Por decidir: buscar el tráiler en YouTube

El tráiler sale de TMDb (en castellano, luego en otros idiomas, el original y el de la temporada), de AniList para el
anime si TMDb no tiene, o del enlace pegado en el Resumen. Si no hay ninguno, la subida va sin él y el aviso «Falta el
trailer» manda a editarla a mano en el tracker.

- **Buscar en YouTube.** Es donde más resultados habría, pero pide una clave de la API de YouTube
  (gratuita, con un cupo diario que da para unas cien búsquedas) y el primer resultado puede ser un vídeo de un fan o
  de otra versión: serían sugerencias que se confirman, nunca automático.

## Por hacer: el asistente de subida como pantalla (pedido el 27/11)

El asistente ya es una pantalla (`/subir/<id>`): sigue montada al cambiar de sección, el menú ofrece volver a la
«Subida en preparación» y dice cómo va, y una tanda enseña todas sus temporadas o capítulos en una lista que elige cuál
se edita o de cuál se ven las comprobaciones. Solo hay una subida en preparación a la vez; recargar la pestaña conserva
el contenido y la petición, no lo editado. «Subir todas» manda la tanda entera al servidor en una petición
(`POST /uploads/tanda`, como un lote): se encola aunque se deje la pantalla o se recargue. Las comprobaciones de una
tanda van de tres en tres. Queda:

- Medir en el NAS una tanda real (Detective Conan, 31 temporadas): el cálculo ya no se repite (planes, lecturas de
  MediaInfo, conexiones y TMDb: `tests/test_tanda_rapida.py`) y las temporadas se comprueban de tres en tres, pero la
  primera pasada sigue leyendo cada fichero una vez con MediaInfo, y cuánto tarda eso con ficheros reales (y si tres a
  la vez ayuda o estorba en discos de plato) solo se mide allí: el número es `A_LA_VEZ` en `useComprobaciones.ts`.
- La tabla de una tanda con el Source y el Tag editables en cada fila, si hace falta: hoy se edita la temporada
  elegida y «Usar este Source y Tag en todas» lleva lo suyo a las demás.

## Por probar en el NAS

- La carpeta manual: escanear una carpeta real con WEB-DL de películas y de series, identificar en TMDb (una a
  una y las sugeridas de una vez) y subir una película y un pack de temporada.
- El límite de peticiones a eMuwarez compartido entre el servidor y cada Uploadrr (`flock` sobre
  `CONFIG_DIR/limitador`): con un catálogo largo en marcha y dos subidas a la vez no debería llegar ningún 429, y una
  espera larga sale en el registro de la subida («límite de peticiones por minuto de la API; espera de N s»). Si el
  registro de la subida o `app.log` dicen que el límite compartido «no está disponible», `flock` no funciona en ese volumen.
  Que eMuwarez manda `X-RateLimit-Limit`/`X-RateLimit-Remaining` en cada respuesta (el fichero de `CONFIG_DIR/limitador`
  guarda `limite_servidor` tras la primera llamada) y que, con Prowlarr buscando durante un catálogo, tampoco llega un 429.
- El campo y el enlace de qBittorrent.
- La subida por lotes: un duplicado real en Uploadrr, 50 hilos en el NAS y la rejilla con 200 seleccionadas.
- «Reenviar a qBittorrent».
- Las estadísticas del tracker por subida: los nombres de los atributos son los de UNIT3D y no se han probado contra
  el eMuwarez real.

## Por ver con dispositivos reales

Todo lo de interfaz se ha comprobado en Chromium (con emulación táctil), no en dispositivos:

- Lector de pantalla.
- iOS/Safari, Android, tableta y Firefox.
- El Panel a 2000 px.
- La banda del Panel con más de cuatro instancias caídas y el tour abierto.

## Descartado (para no volver a proponerlo)

- Comprobar si ya hay otro encode para admitir iVy en OnlyEncodes+ y vetar un pack por el grupo original de un
  capítulo cuando se le elige un Tag: se acepta el límite (11/12). Se comprueba el Tag elegido.
- Cambiar el nombre de la app: se queda eMuwarr (10/12); rompería la imagen, los enlaces y el contador de descargas.
- Torrentland y HDZero: sin permiso para usar su API, ni se espera.
- Una etiqueta de qBittorrent por tracker: qBittorrent ya filtra por tracker (el dominio del anuncio), y con la
  etiqueta general basta.
- Que el filtro «Petición» de Biblioteca cuente la petición heredada: una serie pedida entera se sube en season
  packs, nunca por capítulos.
- Detectar el toque real con `pointerType` para los objetivos táctiles.
- Subir los documentales a la categoría Documentales (4) de eMuwarez: Prowlarr la mapea a TV/Documentary (5080), así
  que Radarr y Sonarr no la buscan por defecto, y mezcla películas y series. Siguen yendo a Películas o Series (en
  eMuwarez hay muy pocos en Documentales, y una serie documental subida como serie no tuvo pegas; decidido el 18/11).

## Criterios de diseño

- Se mantiene el diseño original; solo se mejora para ver mejor el contenido nuevo.
- Esquinas redondeadas (la esquina cortada, demasiado contrastada, no).
- Compacto, pero solo un poco y sin regla fija: si dar aire mejora la lectura, se da. Se queda Inter.
- Cada pantalla nueva pasa por la skill `frontend-design`.

## Datos útiles

- `/data` del NAS es btrfs y reflink funciona.
- Los nombres de la biblioteca no cambian fuera de la carpeta de subidas. Las subidas van a `UPLOADRR_UPLOADS_DIR`
  con el nombre del release, o uno generado en inglés, igual para todos los trackers (excepciones en el paso 2 de
  «Qué pasa al subir», `docs/DEPLOYMENT_DOCKER.md`): enlace duro, o copia reflink cuando hay que editar un fichero
  compartido (salvo que el ajuste lo prohíba).
- Cleanuparr «unlinked» solo vigila las categorías de radarr y sonarr.
