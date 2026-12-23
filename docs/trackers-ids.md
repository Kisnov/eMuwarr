# Ids de UNIT3D de NOBS y Milnueve (fase B)

Recogidos el 22/11/2026 de los formularios de subida (`/torrents/create`) con la sesión de Gabriel. Comparados con la
tabla de eMuwarez (`uploadrr/data/trackers/EMU.json`, que lee `src/utils/tracker_definition.py`) y con la tabla genérica de
`uploadrr/src/trackers/UNIT3D.py` (la base de `Unit3dConTabla`). Los dos son UNIT3D: `/api/torrents/filter`
sin clave → 401 JSON `{"message":"Unauthenticated."}`.

Si el formulario cambia, estos ids dejan de valer: se vuelven a leer de las opciones de `category_id`, `type_id` y
`resolution_id` (y del objeto `cats` de Alpine para saber de qué clase es cada categoría).

## Cómo escribir el fichero de un tracker

1. Copia el JSON de un tracker similar en `uploadrr/data/trackers/ABC.json`. Mantén `version: 2`, pon
   `"tracker": "ABC"` y cambia `site.id` (único, en minúsculas), `name`, `url` (origen HTTPS sin barra final)
   y `order`. Pon `site.ids_checked: false` ya al copiar (el original suele llevar `true`) y
   cámbialo a `true` solo tras contrastar los ids con el formulario: si falta o es `false`, se bloquean las subidas. Si la API no ofrece peticiones, pon `site.requests_api: false`.
2. Rellena `categories`, `types` y `resolutions` con los ids reales. Cada entrada relaciona el `id` con su
   etiqueta `label` y los `tokens` que envía Uploadrr. Revisa también los ids de `defaults` y los grupos de
   `search`. Un valor por defecto de 0 impide enviar un tipo desconocido. No copies los ids de otro sitio.
3. Para una categoría exclusiva de series usa solo tokens que empiecen por `tv`. Si admite películas y
   series, incluye ambos tipos de token. Por ejemplo, «Anime» solo es de series en InfinityHD y es mixta en
   Lat-Team. Con `tokens: []` se puede mostrar la etiqueta sin enviar la categoría.
4. Ajusta `rules`. Este fragmento muestra un presupuesto de 28 llamadas por minuto, un grupo que solo se
   admite en WEB-DL y un tipo que exige llevar grupo.

   ```json
   {
     "requests_per_minute": 28,
     "group_only_types": {"GRUPO": ["webdl"]},
     "group_required_types": ["encode"]
   }
   ```

   El presupuesto es compartido por la app y Uploadrr para esa clave. Admite enteros de 1 a 1000 y por
   defecto es 28. Deja margen para otras herramientas. Usa tipos de la tabla en minúsculas sin guiones.
   Los grupos se comparan sin distinguir mayúsculas. Reserva `banned_groups` para vetos sin excepciones.
5. Revisa `naming`, `image_hosts` y `upload` según las normas del sitio. Añade el logo en
   `frontend/src/assets/trackers/<id>.png`. Reinicia la app para que vuelva a leer los ficheros.
   Desde la raíz, ejecuta `python -m pytest tests/test_tracker_definition.py tests/test_complete_trackers.py`
   y desde `uploadrr/`, `python -m pytest tests/test_app_trackers.py`. Comprueba en la vista previa una
   película y una serie antes de habilitar subidas.

## El nombre de los trackers en inglés

DarkPeers, OnlyEncodes+, InfinityHD y ReelFliX comparten casi la misma guía, y `naming.format: english` la sigue
(`uploadrr/src/utils/english_names.py`): el AKA antes del año, la edición detrás de la resolución, `DD+` y no `DDP`, y la
etiqueta de idioma sobre el doblaje inglés, nunca en un disco. El año de una serie solo se queda si TMDb tiene otra con el
mismo nombre, o si no se sabe. Si una pista no dice su idioma, el nombre sale sin etiqueta de idioma. `naming.dub` elige las etiquetas y `naming.language` añade el idioma en mayúsculas cuando
no hay audio en inglés. No se añade el país (LOCALE) para distinguir dos series del mismo nombre.

## Revisar el nombre y la descripción en el Resumen

«Nombre y descripción» enseña lo que se sabe de cada tracker elegido que tenga algo que comprobar: `⚠` lo que ya
incumple una norma suya, sin marca lo que no se puede saber hasta subir y `✓` lo que está bien. En una tanda, selecciona
una temporada o capítulo para ver su nombre y los destinos que lo admiten. La revisión es orientativa y no impide
encolar. Cuando Uploadrr pone el nombre, el asistente no evalúa el de eMuwarez en su lugar.

El bloque opcional `validation` de cada fichero define qué revisar. Por ejemplo, N.O.B.S usa
`"name_fields": ["year", "resolution", "season"]`, `"min_screens": 4` y `"movie_trailer": true`.
El asistente busca el año, la resolución y, cuando corresponde, la temporada o el capítulo en el nombre.

- **Capturas** (`min_screens`, `max_screens`; cero, sin límite): las que hará Uploadrr (`SCREENS.screen_count` de su
  `config.yaml`) más las imágenes distintas del BBCode, también las de las filas completas de un `[comparison]`. Una
  imagen puede ser un logotipo, así que las del texto cuentan para el mínimo pero no para el máximo. Con las capturas de
  todos los capítulos activadas (y `SCREENS.per_episode` distinto de 0), las de un pack no se saben hasta subir.
- **Tráiler** (`movie_trailer`): un enlace de YouTube solo se añade si la configuración de Uploadrr lo permite, y el de
  TMDb aún no se conoce en el Resumen.
- **Sinopsis** (`synopsis`): avisa si la descripción no tiene texto. Si lo tiene, se revisa a mano, igual que el idioma
  inglés (`english_description`).

El bloque `upload` guarda lo que la descripción de un tracker no admite, mande lo que mande Configuración: `"logo": false`
(sin el logo del título), `"episode_screens": false` (las capturas de un pack, solo del primer capítulo) y
`"thumbnail_width": 350` (el ancho de las miniaturas). La app lo escribe en el `config.yaml` de cada subida. El marcador `no-imgsize` del texto sí quita el ancho.

Un marcador `# USE:` en el texto puede desactivar las capturas o el tráiler automáticos, y se tiene en cuenta.

Antes de enviar el formulario, Uploadrr repasa el nombre definitivo, aunque lo haya puesto él, y las capturas de la
descripción final. Si falta algo, sube igual, y el aviso queda en el registro de la subida y en su notificación (con
«Una por lote», solo en el registro).

## Categorías

La «clase» es la que el formulario usa para mostrar campos (`cats[cat].type`): `movie` y `tv` piden resolución,
`tv` además temporada y episodio.

| Id | eMuwarez | NOBS | Milnueve |
|---:|---|---|---|
| 1 | Películas (movie) | Movies (movie) | Películas (movie) |
| 2 | Series (tv) | TV (tv) | Series (tv) |
| 3 | music (heredado, no se usa) | Arcade (game) | Películas Anime (movie) |
| 4 | Documentales (solo etiqueta) | Anime Movies (movie) | Series Anime (tv) |
| 5 | — | Anime TV Shows (tv) | Música (no) |
| 6 | — | — | Manga (no) |
| 7 | — | E-Books (book) | VHS / Retro (movie) |
| 8 | — | Audiobooks (audiobook) | Anime en Catalan (tv) |
| 9 | — | Consolas (game) | Zona Documentales (movie) |
| 10 | — | PC (game) | Peliculas Latino (movie) |
| 11 | — | — | Libros (no) |
| 12 | — | — | Cómics (no) |
| 13 | — | — | Juegos/ROMSets (game) |
| 14 | — | — | Series latino (tv) |

Diferencias que importan:

- 1 y 2 coinciden en los tres. eMuwarez no tiene categoría de anime; NOBS (4, 5) y Milnueve (3, 4) sí: hará falta
  decidir el anime por ítem (Sonarr/Radarr ya saben si una biblioteca es de anime: `instances.is_anime`).
- Milnueve tiene categorías por idioma u origen: «Anime en Catalan» (8, clase tv: una película enviada allí se
  rechaza por no llevar temporada ni capítulo, así que las películas solo en catalán no se suben), «Peliculas Latino» (10), «Series latino» (14), «VHS / Retro» (7) y «Zona Documentales» (9). Cuál toca
  depende del audio y del origen, no solo de película/serie: preguntar al staff cuándo se usa cada una.
- El 3 de la tabla genérica (`music`) en NOBS es Arcade y en Milnueve Películas Anime: el adaptador no puede heredar
  ese token.

## Tipos

| Id | eMuwarez | NOBS | Milnueve |
|---:|---|---|---|
| 1 | Full Disc | Full Disc | Full Disc |
| 2 | Remux | Remux | Remux |
| 3 | Encode | Encode | Encode |
| 4 | WEB-DL | WEB-DL | WEB-DL |
| 5 | WEBRIP | WEBRip | WEBRip |
| 6 | HDTV | HDTV | HDTV |
| 7 | SD | EPUB (libro) | — |
| 8 | STEAMRIP | PDF (libro) | — |

Los tipos de vídeo (1-6) coinciden en los tres. NOBS sigue con tipos de libro (7-11: EPUB, PDF, MOBI, AZW3,
CBZ/CBR), audiolibro (12 M4B, 13 MP3) y juego (14-49: ScummVM, ROM, PC, PS1… Atari 2600), que el formulario solo
ofrece con su categoría (`data-meta`). eMuwarez tiene un tipo SD (7) que no existe en ninguno de los dos: allí el SD
va como Encode/WEB-DL/… con su resolución.

## Resoluciones

| Id | eMuwarez | NOBS y Milnueve (iguales) | Tabla genérica `UNIT3D.py` |
|---:|---|---|---|
| 1 | 4320p | 4320p | 4320p |
| 2 | 2160p | 2160p | 2160p |
| 3 | 1080p (y 1440p) | 1080p | 1080p, 1440p |
| 4 | 1080i | 1080i | 1080i |
| 5 | 720p | 720p | 720p |
| 6 | 576p (y 576i) | 576p | 576p |
| 7 | 540p | 576i | 576i |
| 8 | 480p (y 480i) | 480p | 480p |
| 9 | — | 480i | 480i |
| 10 | Otras | Other | 8640p y por defecto |

NOBS y Milnueve siguen la tabla de UNIT3D de serie: 576i y 480i tienen id propio (7 y 9) y no hay 540p. Con la tabla
de eMuwarez un 576i iría como 576p y un 540p como 576i: cada tracker necesita su `data/trackers/<TRACKER>.json`. El
1440p no tiene id en ninguno de los dos (la tabla genérica lo manda al 3, 1080p).

## Campos del formulario

Los dos formularios tienen los mismos campos, los de UNIT3D de serie. Obligatorios: `torrent`, `name`, `category_id`,
`type_id`, `description`; `resolution_id` si la categoría es movie o tv; `season_number` y `episode_number` si es tv.
Opcionales: `nfo`, portada y banner (solo categorías sin TMDb), `distributor_id` y `region_id` (solo Full Disc),
`tmdb`, `imdb`, `tvdb`, `mal`, `igdb`, `keywords`, `mediainfo`, `bdinfo`, anónimo y `personal_release`. NOBS añade
`isbn13` y `asin` para libros y audiolibros.

No hay ningún campo obligatorio que el payload de `UNIT3D.py` no envíe ya (`name`, `description`, `mediainfo`,
`category_id`, `type_id`, `resolution_id`, `tmdb`, `imdb`, `tvdb`, `mal`, `keywords`, `season_number`,
`episode_number`, `region_id`/`distributor_id` si los hay). Lo que eMuwarez no tiene y estos dos sí:

- **`mal`** (id de MyAnimeList): el formulario lo ofrece en los dos; para las categorías de anime convendría
  enviarlo. eMuwarr hoy no lo guarda.
- **Las categorías de anime y las de Milnueve por idioma/origen** (arriba): la categoría ya no sale solo de
  película/serie.
- **`isbn13`/`asin`** (NOBS, libros y audiolibros): fuera del alcance de eMuwarr.

## Normas de subida que afectan a eMuwarr

Resumen de sus guías (las pasó Gabriel el 22/11; NOBS: [Normas](https://nobs.rawsmoke.net/pages/1),
[FAQ](https://nobs.rawsmoke.net/pages/2), [Guía de subida](https://nobs.rawsmoke.net/wikis/2),
[Nombrado](https://nobs.rawsmoke.net/wikis/3); Milnueve: su guía de subida y nombrado y sus normas).

- **Nombre:** los dos piden `Título Año [SXX[EXX]] Fuente Resolución [Códec] [Bits] [HDR] Idiomas Códec_audio [SUB]`,
  con el título de distribución en España, idiomas con tres letras (`ESP`, `LAT`, `ING`, `JAP`…), `DUAL` si el
  castellano y la VO van con el mismo códec, `VOSE`/`VO` sin doblaje. Decisión del 22/11: se sube con la nomenclatura
  de eMuwarez, porque en la práctica nadie sigue una norma fija. Solo cuenta el nombre del torrent: no el del fichero
  ni el de la carpeta (FAQ de NOBS).
- **Audio:** las guías piden el castellano cuando existe el doblaje (mínimo recomendado castellano + VO). Sin doblaje
  castellano se acepta el latino (en Milnueve, en sus categorías Latino, 10 y 14) y la VOSE. Milnueve acepta además
  contenido solo en catalán (categoría «Anime en Catalan», 8; Gabriel, 22/11): allí no se exige el castellano. Solo
  para series de anime: el staff no acepta una serie que no sea anime con solo audio en catalán (Gabriel, 9/12).
- **Calidad:** Milnueve recomienda 1080p, 720p solo si no hay 1080p y SD solo para DVD o casos justificados. NOBS no
  pone mínimo en películas, pero en series pide 720p (1080p si existe). Ninguno acepta CAM/TS/TC ni reescalados.
- **Duplicados:** Milnueve rechaza la misma calidad y fuente si no mejora nada; en NOBS es duplicado la misma obra con
  el mismo tipo y la misma resolución ([Missing](https://nobs.rawsmoke.net/missing)), salvo que mejore claramente.
- **Tipo en NOBS:** sale del MediaInfo, no del nombre. WEB-DL = el flujo del servicio sin recodificar (reempaquetar
  con mkvmerge sigue siéndolo); WEBRip = cualquier recodificación de una fuente web, incluido un WEB-DL que pasó por
  Tdarr, HandBrake o ffmpeg (firma de encoder en la pista de vídeo). En octubre corrigieron 327 torrents por esto.
- **Descripción:** Milnueve, sinopsis/formato/calidad y capturas, nunca vacía. NOBS, MediaInfo completo, mínimo 4
  capturas (≥ 1280×720), la configuración del encode si es un encode y el tráiler en películas; el id de TMDb.
- **Torrent:** NOBS pide usar el torrent que devuelve el tracker (con su entropía), no el propio, y no distribuirlo
  fuera. Milnueve: ningún requisito sobre el fichero; el nombre del `.torrent` con puntos es solo una convención.
- **Seeding:** los dos con H&R de 96 h en 14 días (a partir del 50 % descargado); NOBS, ratio mínimo 0,4.

## Torrenteros (03/12/2026)

Ids leídos de su formulario [/torrents/create](https://torrenteros.org/torrents/create) el 03/12/2026. Datos en
`uploadrr/data/trackers/TTR.json`.

| Id | Categoría | Token |
|---|---|---|
| 1 | Movies | `movie` |
| 2 | TV | `tv` |
| 3 | Musica | (ninguno: eMuwarr no sube música) |
| 4 | Conciertos | (ninguno) |

No tiene categorías de anime: con `--variante anime` la tabla cae a Movies/TV.

| Id | Tipo |
|---|---|
| 1 | Full Disc |
| 2 | Remux |
| 3 | Encode |
| 4 | WEB-DL |
| 5 | WEBRip |
| 6 | HDTV |

Sin tipo SD. Las resoluciones son las de UNIT3D de serie, iguales a las de NOBS: 1 4320p, 2 2160p, 3 1080p, 4 1080i,
5 720p, 6 576p, 7 576i, 8 480p, 9 480i, 10 Other.

Normas ([Reglas](https://torrenteros.org/pages/1) y [Guía para subir](https://torrenteros.org/pages/4)):

- **Audio:** el idioma (Cast/Lat) debe constar en el nombre o en el MediaInfo; se distinguen castellano y latino. La
  VOSE no se menciona: eMuwarr exige audio castellano o latino (decidido el 03/12), sin subtítulos como alternativa.
- **Título:** el de TMDb, «preferentemente» en inglés para producciones extranjeras y en español para las españolas.
  eMuwarr envía el nombre de eMuwarez (decidido el 03/12): dice el idioma, y el título inglés solo es preferente.
- **Estructura:** películas una a una y series por temporada, sin colecciones. No se admite XXX.
- **MediaInfo:** en inglés.
- **Duplicados:** es duplicado el contenido idéntico; conviven las versiones con una diferencia real de calidad,
  resolución, formato, fuente o idioma.
- **Moderación y seeding:** las subidas esperan la aprobación del staff; quien sube siembra 170 h o hasta 3 seeders.

## Lat-Team (03/12/2026)

[lat-team.com](https://lat-team.com), UNIT3D. **Ids sin comprobar contra el formulario**: la cuenta de Gabriel no puede
subir ahora (`/torrents/create` da 403), así que salen de los filtros de búsqueda de `/torrents`. Hasta entonces la app no sube
a Lat-Team (`site.ids_checked: false` en su fichero: no se ofrece y no se encola). Cuando el staff
reactive las subidas hay que releerlos de `/torrents/create` (opciones de `category_id`, `type_id`, `resolution_id`) y
corregir `uploadrr/data/trackers/LT.json` si algo no coincide, y poner `ids_checked: true`. Normas leídas de sus wikis «Reglas de Subida» y «Titulo
Torrent».

### Categorías

| Id | Nombre | Token |
|---:|---|---|
| 1 | Peliculas | movie |
| 2 | TV Series | tv |
| 5 | Anime | movie_anime, tv_anime |
| 8 | Telenovelas | — |
| 20 | Asiáticas / Turcas | — |
| 3 | Musica | — |
| 9 | Conciertos | — |
| 16 | Eventos Deportivos | — |
| 22 | Playlists / Others | — |
| 17 | Categ PROHIBIDA | — |
| 12 | XXX | — |
| 18 | E-Books | — |
| 11 | Audiolibros | — |
| 4 | Juegos | — |
| 24 | Cursos | — |
| 29 | Revistas / Periódicos | — |
| 30 | Comics / Manga | — |

El anime es una sola categoría (5) para películas y series. Las telenovelas (8) y las asiáticas/turcas (20) no se eligen
solas.

### Tipos y resoluciones

Tipos 1-6 como NOBS y Milnueve (Full Disc, Remux, Encode, WEB-DL, WEBRip, HDTV), sin tipo SD. Resoluciones: 1 4320p,
2 2160p, 3 1080p (también 1440p), 4 1080i, 5 720p, 6 576p (también 576i: no tiene id propio, como en eMuwarez), 7 540p,
8 480p, 9 480i, 10 Other, 11 No Res (solo etiqueta).

### Normas que afectan a eMuwarr

- **Nombre:** título en inglés de TMDb para producciones extranjeras y en español para las de habla hispana, sin AKA,
  año sin paréntesis, orden de scene (`Leave the World Behind 2023 1080p NF WEB-DL DD+ 5.1 Atmos DV HDR H.265-Kitsune`).
  `[SUBS]` antes del grupo si el único español son subtítulos; `[CAST]` si el doblaje es castellano (no si el idioma
  original es el castellano); sin marca, lleva doblaje latino. Lo pone la clase `LT` de Uploadrr (`naming: uploadrr`, sin
  `-mt`) a partir del MediaInfo.
- **Idioma:** toda subida lleva el audio original y el doblaje latino; sin latino, subtítulos en español (`[SUBS]`).
  Solo castellano (`[CAST]`) únicamente cuando no existe el doblaje latino. Lo original en español pasa solo. Las reglas
  de eMuwarr son `latin` (`services/tracker_rules.py`): sin idioma original conocido bloquea; sin el audio original
  bloquea; el castellano sin latino ni subtítulos pasa con un aviso, porque la app no sabe si existe el doblaje latino.
  El audio en castellano no cuenta como trump en Lat-Team.
- **Calidad:** una temporada por torrent, sin colecciones, sin recodificaciones, 60 fps, HDRip ni reescalados; bitrate
  mínimo de un encode 4000 kbps en 1080p y 10000 kbps en 2160p (salvo SD, anime, series de TV…); al menos 3 capturas;
  grupos prohibidos EVO, BTM y ZAX.
- **Lo que eMuwarr aún no comprueba:** los 60 fps, los mínimos de bitrate, las recodificaciones y el «no subir CAST ni
  solo subtítulos si existe una versión latina».
## DarkPeers (DARK)

Leído el 03/12/2026 de su formulario `/torrents/create` y de sus normas (`pages/1` §4, `pages/9`). UNIT3D; su
fichero `uploadrr/data/trackers/DARK.json` (de él salen su fila `dark` en la app y su clase de Uploadrr). Reglas de idioma inglesas (`ENGLISH_RULES`) y nombre de Uploadrr (sin `-mt`): se sube a
mano, con la clave puesta.

| Categoría | Id | Token |
|---|---:|---|
| Movies (movie) | 1 | `movie` |
| TV (tv) | 2 | `tv` |
| Music, Games, Software, Assorted, Books | 3, 4, 5, 7, 8 | — |

Tipos: 1 Full Disc (`disc`), 2 Remux, 3 Encode, 4 WEB-DL, 5 WEBRip, 6 HDTV (como NOBS); 7 MP3, 8 FLAC, 9 Windows,
10 Console, 11 MAC, 14 Linux, 15 AudioBooks, 17 Comics, 18 eBooks solo con etiqueta (no se suben). Resoluciones: las
mismas que NOBS (576i y 480i con id propio, sin 540p). Búsqueda de duplicados: resolución [[3, 4]], movie [1], tv [2].

Normas del tracker:

- Los releases conservan el nombre original; renombrarlos (re-tag) es motivo de ban.
- Películas y series con audio en inglés o nórdico, o el original; sin audio en inglés o nórdico, subtítulos en inglés
  o nórdico (`pages/1` §4.13, releída el 23/12/2026).
- Nada de trackers públicos ni de sitios DDL; entre 3 y 6 capturas; sin subtítulos incrustados; solo temporadas
  sueltas o episodios.
- Grupos prohibidos (`pages/9`), 70 en `rules.banned_groups` de su fichero.

Qué hace eMuwarr: aplica la regla de idioma inglesa con `accepts_nordic` y `original_audio: required` (audio en
inglés o nórdico, o el original con subtítulos en inglés o nórdico), rechaza los grupos prohibidos (`tracker_rules.tracker_reason`)
y los formatos sin tipo, y nombra con el de Uploadrr. El grupo del nombre lo manda la app (`-g`, o `-g0` sin grupo):
el tag por defecto `EMUWAREZ` en un fichero que no lo lleva sale sin grupo, porque ponérselo sería un retag
(`tracker_rules.uploadrr_group`). Vale para todos los trackers con el nombre de Uploadrr. EVO solo se admite en WEB-DL.
Avisa si las capturas no están entre 3 y 6, con miniaturas de 350 px (`thumbnail_width`, su guía de descripción). No se distinguen los remuxes automáticos de HDT. Tampoco se miran el
nombre original del release ni los subtítulos incrustados. El nombre sigue su guía
(`wikis/13`, leída el 23/12/2026) con `naming.format: english` y `dub: matrix`, su tabla de etiquetas de idioma.

## OnlyEncodes+ (OE)

Leído el 03/12/2026 de su formulario `/torrents/create` y de sus normas (`wikis/2`). UNIT3D; su fichero
`uploadrr/data/trackers/OE.json` (de él salen su fila `oe` en la app y su clase de Uploadrr).
Reglas de idioma inglesas (`ENGLISH_RULES`) y nombre de Uploadrr (sin `-mt`).

| Categoría | Id | Token |
|---|---:|---|
| Movie | 1 | `movie` |
| TV Show | 2 | `tv` |

| Tipo | Id | Token |
|---|---:|---|
| x265 Encode | 10 | `encode` |
| AV1 Encode | 14 | — |
| x264 Encode | 15 | — |
| Other/Unknown | 16 | — |
| Full Disks | 19 | `disc` |
| Remux | 20 | `remux` |
| WEB-DL | 21 | `webdl`, `web-dl` |

El tipo de un encode lo elige `type_by_codec` de su fichero por el códec de vídeo: AVC (x264) al 15, AV1 al 14, HEVC
(x265) al 10 y cualquier otro códec, al 16 (Other/Unknown); el token `encode` del 10 solo sirve para que la app sepa
que OE admite encodes. No hay WEBRip ni HDTV: esas copias se rechazan antes de subir
(`uploadrr_contract.motivo_sin_tipo`). Resoluciones: las mismas que NOBS. Búsqueda de duplicados: resolución [[3, 4]],
movie [1], tv [2].

Normas del tracker: los encodes llevan grupo o tag personal (NOGRP solo con permiso del staff); al menos 3 capturas,
nunca en Imgur, Postimg ni PixHost; el contenido que no es inglés necesita subtítulos en inglés o doblaje al inglés (releído el 23/12/2026);
el contenido re-etiquetado está prohibido; grupos prohibidos en `wikis/1`.

Qué hace eMuwarr: la regla de idioma inglesa (audio o subtítulos en inglés; si falta el audio original, solo avisa),
el tipo por códec, el rechazo de WEBRip y HDTV, el grupo obligatorio
de los encodes (`group_required_types`: un encode sin grupo no se sube ahí) y la comprobación de alojadores, que solo
cuenta los permitidos (`hosts_imagen`; Uploadrr vuelve a alojar las capturas en uno de ellos). Del mínimo de capturas
solo avisa. Sin logo del título en la descripción y con las capturas de un pack solo del primer capítulo (`upload` de su
fichero, de su guía de subida). Los grupos
prohibidos (`banned_groups`) son los de su `wikis/1` (leída el 11/12/2026). EVO solo se admite en WEB-DL.
Para iVy queda sin comprobar si ya hay otro encode. El nombre sigue su guía (`wikis/18`, leída el 23/12/2026) con
`naming.format: english` y `language: true`: sin audio en inglés, el idioma en mayúsculas tras el año o el capítulo.

## ReelFliX (RF)

[reelflix.cc](https://reelflix.cc), leído de su `/torrents/create` y de sus normas (páginas/5) el 03/12/2026. Tabla:
`uploadrr/data/trackers/RF.json`. Tracker en inglés: `language_rules=ENGLISH_RULES` con
`english_subtitles: advisory` y `original_audio: none` (lo no inglés sin subtítulos en inglés solo se puede sustituir:
avisa, no bloquea) y `naming=NAMING_UPLOADRR` (sin `-mt`).

- **Categorías:** solo 1 Movie (`movie`). No hay series: `movies_only=True`, y eMuwarr no deja crear una subida de
  temporada o capítulo.
- **Tipos:** 43 Full Disc (`disc`), 40 Remux, 41 Encode, 42 WEB-DL (`webdl`, `web-dl`), 45 WEBRip, 35 HDTV.
- **Resoluciones:** 1 4320p, 2 2160p, 3 1080p (+ 1440p), 4 1080i, 5 720p, 6 576p, 7 576i, 11 540p, 8 480p, 9 480i,
  10 Other. Duplicados: resoluciones [3, 4], categoría movie [1].
- **Normas:** no se altera el nombre de fichero ni de carpeta del release original, y los retags y renombrados están
  prohibidos (Gabriel sube releases propios); una película por subida, y los boxsets solo de un disco intacto; una sola
  pista de vídeo; subtítulos ingleses blandos en las no inglesas; reescalados solo si nunca salió en HD; subtítulos
  incrustados son «trumpables»; descripción en inglés; elementos del título según su «Title Naming Convention». No tiene
  lista de grupos prohibidos.
- **Lo que hace eMuwarr:** solo películas, regla del inglés (avisa si lo no inglés no lleva subtítulos en inglés), aviso
  con menos de 3 capturas y el nombre de su guía (`wikis/26`, leída el 23/12/2026; `naming.format: english`). **Lo que no:** una pista de vídeo, si los subtítulos son blandos, reescalados, boxsets ni la descripción en inglés (a mano).

## InfinityHD (IHD)

[infinityhd.net](https://infinityhd.net), leído de su `/torrents/create` y de sus normas (páginas/4) el 03/12/2026.
Tabla: `uploadrr/data/trackers/IHD.json`. Regla del inglés con `english_subtitles: required` (subtítulos en inglés
en todo lo que no es inglés, releído el 23/12/2026: «must»; el audio original es «should» y solo avisa) y el nombre
de Uploadrr, como ReelFliX.

- **Categorías:** 1 Movies (`movie`), 2 TV (`tv`), 3 Anime (`tv_anime`), 4 Anime Movie (`movie_anime`), 5 Music (sin
  token). `--variante anime` elige 3 y 4 por la tabla.
- **Tipos:** 1 Full Disc, 2 Remux, 3 Encode, 4 WEB-DL, 5 WEBRip, 6 HDTV (7 FLAC, solo etiqueta).
- **Resoluciones:** solo 1 4320p, 2 2160p, 3 1080p (+ 1440p), 4 1080i y 10 Other. Duplicados: resoluciones [3, 4],
  películas [1, 4], series [2, 3].
- **Normas:** solo 1080i/1080p o más (720p y SD prohibidos: `min_resolution=1080`); sin ficheros extra; nada de grupos
  prohibidos ni que publiquen sobre todo en trackers públicos; audio principal en el idioma original y subtítulos
  ingleses en lo no inglés; encodes con CRF o multipaso y barras negras recortadas; audio principal de 1080p sin pérdida
  o DD+/DD/DTS/DTS-HD HRA/AAC/Opus, sin FLAC/AAC multicanal por encima de 2.0 ni OGG; temporadas en emisión capítulo a
  capítulo hasta 72 h después del final; multitemporada solo de cajas retail; nombres Scene/P2P devueltos al original;
  estándares de título en su web (`wikis/2`).
- **Nombre:** el de su guía (`wikis/2`, leída el 23/12/2026): `naming.format: english` con `dub: multi`, que además de
  `Dual-Audio` (original y doblaje inglés) y `Dubbed` (solo el doblaje inglés) pone `Multi` con cualquier otra segunda lengua.
- **Grupos prohibidos:** los de su `wikis/5` (leída el 11/12/2026), en `rules.banned_groups` de su fichero, sin EVO (solo admitido en
  WEB-DL) ni MT/MTeam (solo en Full Disc). Esas excepciones se comprueban con `rules.group_only_types`.
- **Lo que hace eMuwarr:** mínimo 1080, grupos prohibidos, regla del inglés (con los subtítulos en inglés), aviso con menos de 3 capturas y el nombre.
  **Lo que no:** ficheros extra, códecs y canales de audio, el HDTV en TS, CRF/multipaso, ni las reglas de series en emisión o cajas.
