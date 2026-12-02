# Motor de detección de source (`services/source_engine`)

Detector multi-herramienta del "source" (BluRay/WEB-DL/HDTV/...) de un
archivo de vídeo, integrado en el botón **Ver MediaInfo** / **Internal
Source Tool** ya existente en el asistente de subida. Sustituye a la
heurística anterior (un único umbral de bitrate, ya borrada) por un
sistema de evidencias ponderadas que siempre puntúa los 9 candidatos
oficiales de eMuwarez y nunca devuelve "unknown".

## Candidatos

Coinciden exactamente con la tabla "Formato (Source)" de la nomenclatura de eMuwarez:

```
FBD  FDVD  BDRemux  BluRay  MHD  WEB-DL  WEBRIP  HDTV  SD
```

Esto es un vocabulario **distinto** del campo Source seleccionable de la app
(`services/source_assistant.py::EMU_SOURCES`, que por compatibilidad con
datos ya guardados sigue usando `"Full BluRay"`/`"WEBRip"` en vez de
`"FBD"`/`"WEBRIP"`). El puente entre ambos vive en `integration.py`
(`ENGINE_TO_APP_SOURCE`) — es el único punto que conoce los dos vocabularios.

## Dependencias

Ninguna nueva: `mediainfo`, `ffmpeg`/`ffprobe` y `mkvtoolnix` (mkvmerge) ya
estaban instalados en la imagen Docker y en este entorno de desarrollo. No
se usa Bento4/GPAC/ExifTool en esta primera versión (ver "Limitaciones").

## Cómo se ejecuta

Automáticamente: cada vez que se pide **Ver MediaInfo** desde el asistente
de subida (`GET /api/library/{id}/mediainfo`, `media_info_service.py`).
También se puede invocar directamente:

```python
from emuwarez_uploadrr.services.source_engine import analyze
result = analyze("/ruta/al/archivo.mkv")
```

Benchmark:

```bash
python -m emuwarez_uploadrr.services.source_engine.benchmark /ruta/a/dataset
```

Tests:

```bash
pytest tests/test_source_engine.py tests/test_source_engine_realfiles.py -q
```

(el segundo archivo se salta solo si falta alguna de las 3 herramientas).

## Arquitectura

```
tools.py       — invoca mediainfo --Full / ffprobe / mkvmerge -J (vía proc.py)
proc.py        — subprocess con timeout, sin shell, captura acotada
budget.py      — presupuesto de tiempo global compartido
profile.py     — normaliza las 3 salidas a un esquema canónico (MediaProfile)
names.py       — etiqueta nombres de pista (commentary/forced/SDH/dub/...)
transcode.py   — señales de recodificación (encoder, CRF, resize, ...)
sampling.py    — muestreo acotado del bitstream (paquetes de ffprobe, sin decodificar)
evidence.py    — ~15 detectores, cada uno aporta puntos a los 9 candidatos
scoring.py     — combina evidencias, normaliza, elige ganador, explica
cache.py       — caché en sqlite (tabla source_engine_cache)
engine.py      — orquestador: ejecuta todo lo anterior con el presupuesto
integration.py — mapeo al vocabulario de la app + wrapper "nunca falla"
benchmark.py   — CLI de benchmark
```

Los 3 tools primarios (mediainfo/ffprobe/mkvmerge) se lanzan **en
paralelo** — su coste es I/O (leer cabeceras/índice), no CPU, así que el
tiempo total es aprox. el más lento de los tres, no la suma.

El muestreo de bitstream (`sampling.py`) es **best-effort**: solo se
ejecuta con el tiempo que quede del presupuesto global tras los 3 tools
primarios, y nunca bloquea el resultado — si no le queda tiempo, el
resultado sale igual, con `sample_coverage: 0`.

## Presupuesto de tiempo

`DEFAULT_BUDGET_S = 10.0` (constants.py) — pensado para "un ordenador
potente con almacenamiento local" (igual que pide la spec). Sobre un
montaje de red lento (SSHFS a un servidor saturado, por ejemplo) el propio
`mediainfo`/`ffprobe` pueden tardar más que eso — en ese caso el motor
**no se cuelga**: cada tool tiene su propio timeout derivado del
presupuesto, y si ninguno responde a tiempo se devuelve un resultado bien
formado (9 candidatos, todos en el suelo estructural, certeza "bajo") en
vez de colgar la petición. Puede pasarse un presupuesto mayor
explícitamente (`analyze(path, budget_s=30.0)`) para una validación puntual.

## Caché

`services/source_engine/cache.py`, tabla `source_engine_cache`
(migración `_migrate_source_engine_cache` en `database.py`, versión de
esquema 24). Clave: `(ruta real, tamaño, mtime, versión del motor)` — sin
hash de contenido. Cambiar el archivo, la versión del motor
(`ENGINE_VERSION`) o las reglas de scoring invalida automáticamente la
entrada correspondiente.

## Qué significa cada score

- **raw_score**: suma de todas las contribuciones de evidencia para ese
  candidato (positivas menos negativas), con un suelo de -60 para que
  ningún candidato desaparezca de la tabla.
- **normalized_score / confidence_score**: `raw_score` pasado por una
  softmax (temperatura 18) — siempre suma ~100% entre los 9 candidatos.
  Es una puntuación de confianza relativa entre estos 9 candidatos
  concretos, **no** una probabilidad estadística en sentido frecuentista
  estricto (no hay un dataset externo etiquetado por terceros contra el
  que calibrarla formalmente) — aunque sí está calibrada contra una
  muestra real grande (ver "Calibración realizada" abajo).
- **margin**: diferencia de `normalized_score` entre el 1º y el 2º,
  en puntos porcentuales.
- **certainty** ("alto"/"medio"/"bajo"): etiqueta puramente descriptiva
  del margen (umbrales en `constants.py::CERTAINTY_THRESHOLDS`); el
  ganador se decide siempre por `raw_score`, la certeza solo comunica
  cuán reñida estuvo la carrera.
- **evidence_strength**: cuánta evidencia (en cantidad × fuerza ×
  fiabilidad) se acumuló en total, independientemente de si el resultado
  fue reñido o no — un archivo con muy poca información (sin nombre, sin
  duración, sin audio) puede tener un ganador claro y aun así una
  `evidence_strength` baja.

## Cómo añadir una nueva regla de evidencia

1. Añadir una función en `evidence.py` que reciba el `MediaProfile` (y,
   si hace falta, las señales de `transcode.py`/`sampling.py`) y devuelva
   una lista de `Evidence(feature, value, contributions, strength,
   reliability, explanation)`.
2. `contributions` es un dict con las 9 claves de `CANDIDATES` — usa el
   helper `_c(**kwargs)` para no tener que enumerar las que quedan a 0.
3. Añadirla a la lista `detectors` de `collect_all_evidence()`.
4. Ningún detector debe decidir un candidato por sí solo — mantén los
   valores moderados (ver los tests `test_pgs_alone_does_not_dominate_*`
   como referencia de "cuánto es demasiado").
5. Añadir un test unitario en `test_source_engine.py` con un
   `MediaProfile` de ejemplo construido a mano (sin tocar subprocess).

## Calibración realizada (2026-07-23)

Se hizo una pasada de calibración real contra el informe de MediaInfo de
toda la biblioteca del usuario (`mediainfo_report_20260717_144848.txt`,
2802 archivos). Metodología: la "verdad" usada es el source que indica el
propio **nombre de archivo** (vía `media_probe._detect_source_by_name`, la misma
regex que ya usa el resto de la app como primera prioridad — no un dataset
etiquetado externamente, pero sí una base razonable dado que son releases
ya seleccionados/nombrados según la guía oficial). El script vive en
`/tmp/.../scratchpad/calibrate.py` de esa sesión (no forma parte del
repo — procesa un fichero privado del usuario fuera de él); se parseó el
texto de MediaInfo directamente (sin red, sin releer los archivos) y se
corrió `evidence.py`/`scoring.py` de forma "name-blind" (las evidencias
nunca ven el nombre del archivo, solo lo técnico) para comparar contra esa
etiqueta.

De 2802 archivos, 1410 tenían un source reconocible por nombre (el resto,
sin etiqueta, se ignoraron). Resultado **antes** de la calibración: 21.2%
de acierto top-1 (30.6% top-2). Hallazgo clave: la señal
`video_transcode_probability` (huella de encoder x264/x265) estaba
prácticamente siempre presente — tanto en WEB-DL genuinos de Netflix como
en re-encodes — porque **varias plataformas de streaming usan libx264/
libx265 internamente y dejan la misma cadena de `Encoded_Library_Settings`
que un encoder manual**, algo que la primera versión asumía que NO pasaba.
Eso hacía que casi cualquier WEB-DL real se puntuara como WEBRip/BluRay.

Corrección aplicada (`transcode.py` + `evidence.py::transcode_signal`):
solo el marcador **two-pass** (`pass=2` en los ajustes del encoder) se
trata ahora como señal fuerte de recodificación de mano — las plataformas
de streaming usan CRF/VBR de una sola pasada, no two-pass clásico. Un
fingerprint x264/x265 sin two-pass pasó de pesar como señal "fuerte" a
pesar como señal "débil" (nudge pequeño, no decisivo). También se
recalibraron los rangos de `bits_per_pixel_per_frame` por tier
(`evidence.py::_BPPF_RANGES`) con los percentiles p25/p75 reales
observados (MediaInfo ya calcula ese campo, no hubo que recalcularlo), y
se añadió una señal nueva y débil (`subtitle_language_breadth`): las
plataformas grandes tienden a empaquetar subtítulos de muchos idiomas en
su propio WEB-DL.

**Resultado después de la calibración: 76.6% de acierto top-1 (86.5%
top-2)** sobre los mismos 1410 archivos — sin haber tocado nunca el
nombre del archivo durante el análisis, solo evidencia técnica.
Confusiones que quedan (minoritarias): WEBRip clasificado como WEB-DL
(117 casos) y BluRay/WEB-DL confundidos entre sí con BDRemux en el rango
alto de bitrate (cuentan con muestra real pequeña o nula — ver
limitaciones). `BDRemux`/`FBD`/`FDVD`/`SD` no tenían ninguna muestra real
en esta biblioteca concreta (0 archivos con ese source en el nombre).

**Corrección conceptual adicional (misma fecha, sin datos reales de
respaldo — pura razón técnica)**: `SD` se quitó de `_BPPF_RANGES`. La
primera versión asumía "formato antiguo = bitrate bajo", pero normalizado
por resolución es al revés — MPEG-2 (el códec de DVD) es mucho menos
eficiente que AVC/HEVC, así que un DVD real normalizado da un bpppf
moderado-alto pese a su Mbps absoluto modesto (pocos píxeles). `FBD`/
`FDVD` tampoco tienen rango de bpppf: un Blu-ray/DVD completo no se
distingue de un BDRemux/DVD-SD por bitrate — la película en sí tiene el
mismo bitrate, la diferencia es la estructura de disco completa (menús,
varios streams) frente a un único archivo, y eso ya lo decide
`structural_single_file` con fuerza. La detección de SD queda enteramente
en manos de `resolution_signal` (altura SD) y `video_codec_signal`
(MPEG-2/DivX/Xvid), que no tienen ese problema de confusión con la
eficiencia del códec.

## Segunda pasada de calibración: catálogo completo de eMuwarez (2026-07-23)

Se repitió el mismo tipo de calibración contra el catálogo completo de
torrents de eMuwarez ya sincronizado (`emu_catalog`, 11338 filas — ver
`services/emu_catalog.py`), muchísimo más grande que la biblioteca personal
pero con mucha menos profundidad: solo nombre, resolución y tamaño, **sin
duración, sin audio/subtítulos/capítulos, sin encoder**. Se filtró a solo
películas (7816, sin patrón de serie `SxxEyy` ni `season_number`) porque
permiten asumir una duración razonable (110 min a 24 fps) para poder
estimar bpppf — el catálogo no trae la duración real, así que este bpppf
es una **estimación**, más ruidosa que la de MediaInfo real.

Aportó justo lo que faltaba: **BDRemux tenía 0 muestras** en la biblioteca
personal; aquí hay 199, con p25-p75 real de **0.401-0.716** — mucho más
alto que la estimación original sin validar (0.20-0.55), confirmando que
BDRemux es, junto con FBD, el tier de mayor bitrate normalizado de todos.
MHD pasó de 8 a 25 muestras combinadas; su rango se ensanchó para cubrir
ambas pasadas (0.07-0.13).

Validación cruzada con el pipeline completo (evidencia + scoring, sin ver
el nombre) sobre las 7816 películas: **75.8% de acierto top-1 (82.7%
top-2)** — consistente con el 77.6%/87.7% de la biblioteca personal, pero
es un **límite inferior**: al catálogo le faltan señales que si ayudan en
un análisis real (audio sin pérdida, PGS, capítulos, scan type), así que
la mayor confusión aquí (BluRay→WEB-DL, 1193 casos) es en buena parte un
artefacto de esta prueba reducida, no necesariamente del motor completo.

## Corrección adicional: BDRemux nunca debería llevar huella x264/x265

Detectado en un caso real (Geostorm, 2026-07-24): con `has_encoder_
fingerprint=True` pero sin two-pass, la rama "ambigua" de
`transcode_signal` no penalizaba BDRemux en absoluto (no estaba ni
mencionado en su dict de contribuciones). Eso es un error real, no solo de
calibración: un BDRemux es una copia byte a byte del stream de vídeo del
disco, y un Blu-ray comercial jamás se masteriza con un CLI abierto de
x264/x265 (eso deja una huella de ajustes que solo aparece en encodes de
mano o en algunas plataformas de streaming, nunca en un disco físico). Se
añadió una penalización moderada a BDRemux (y una pequeña a FBD) en esa
rama. Confirmado sin regresión en ambas pasadas de calibración (77.6%→
77.7% en la biblioteca personal; sin cambio en el catálogo, que no
modela encoder_settings).

## Corrección: la penalización de BDRemux del 2026-07-24 se diluía a casi nada

El mismo Geostorm volvió a puntuarse como BDRemux (2026-07-27) pese a la
corrección anterior. Motivo: la penalización moderada añadida entonces
(`BDRemux=-12*p`, `FBD=-6*p`) se metió DENTRO de la misma entrada de
`Evidence` que la señal ambigua de WEB-DL — con `strength="weak"` y
`reliability=0.3`. `Evidence.effective()` multiplica la contribución por
`STRENGTH_WEIGHT[strength] * reliability` antes de sumarla en el scoring
(`0.35 * 0.3 = 0.105` para "weak"), así que aquel `-12*p` (con p≈0.45, un
valor bruto de ≈-5.4) llegaba al scoring real como apenas ≈-0.57 — invisible
frente a señales "medium"/"strong" de otros detectores (p.ej. el bitrate
normalizado, que sobre su propio pico de 14 llega a ≈4.9 efectivo). El
número "moderado" mencionado en la corrección anterior nunca tuvo el peso
real que su propio razonamiento reclamaba.

Arreglado separando esta señal en su propia entrada de `Evidence`
(`disc_tier_encoder_fingerprint`) con `strength="strong"`, `reliability=0.75`
— contribución efectiva ≈-22.5 sobre `BDRemux=-30`, muy por encima de
cualquier señal de bitrate/audio/subtítulos individual, sin tocar la entrada
compartida con WEB-DL (que sigue tan ambigua/débil como la calibración de
2026-07-24 decidió con datos reales).

Nota sobre la pregunta "¿por qué no lo detectó el catálogo de 11338 torrents
de eMuwarez (`emu_catalog`)?": ese catálogo es name/resolución/tamaño
solamente — no trae MediaInfo real, así que no tiene ningún dato de
`encoder_settings`/huella de encoder. Ninguna calibración contra ese catálogo
puede validar (ni refutar) esta señal en absoluto; hace falta MediaInfo real
por archivo, que es justo lo que faltó (0 muestras BDRemux reales) en la
calibración de la biblioteca personal también.

## Profundidad del muestreo de bitstream

`SAMPLE_FRAMES_PER_WINDOW` subió de 96 a 180 frames por ventana (y el
presupuesto de muestreo de 4s a 5s) tras confirmar en el servidor de
producción del usuario que el análisis completo tarda solo ~2s de los 10s
de presupuesto por defecto sobre almacenamiento local real — hay margen de
sobra para una señal de muestreo más robusta sin arriesgar el límite de
tiempo. Sigue siendo opcional y se salta igual en una red lenta.

Desde la 1.8.0 cada ventana son 180 **paquetes**, no frames decodificados
(ver "Correcciones con archivos reales" abajo).

## Corrección: el regex de two-pass nunca detectaba nada real, y luego se
## descubrió que tampoco importa

Detectado en un caso real (One Piece S23E10, 2026-07-24): el regex original
de `two_pass` buscaba literalmente `pass=2`, un formato que x264 **no usa**
— su propio volcado de ajustes reporta el modo de control de tasa como
`rc=2pass`/`rc=1pass` (dígito ANTES de "pass", sin "="). El regex nunca
había detectado two-pass de verdad en ningún archivo real.

Al corregirlo para detectar el formato real (`\b(\d)[-\s]?pass\b`), la
precisión de la biblioteca personal **bajó** de 77.7% a 74.1% — porque
ahora sí detectaba two-pass en archivos reales, y el código lo trataba
como señal fuerte de recodificación (penalización dura a WEB-DL/BDRemux).
Investigando el porqué: uno de los archivos afectados era un **WEB-DL
confirmado de Netflix** (`Sirens.2025.S01E04...NF.WEB-DL...`) que reporta
literalmente `rc=2pass` en su propio volcado de ajustes. Es decir: Netflix
también usa two-pass en su propio pipeline de encoding, igual que ya se
había descubierto que usan CRF de una sola pasada. **No hay ninguna
combinación de ajustes de encoder que distinga de forma fiable un WEB-DL
genuino de plataforma de un re-encode de escena** con las herramientas
actuales — ambos pueden usar cualquier técnica de x264/x265.

Se revirtió el trato especial de two-pass (ahora pesa igual que cualquier
huella de encoder simple, señal débil), recuperando 77.7%/88.0%. El regex
sigue corregido (detecta two-pass correctamente), simplemente ya no se le
da peso extra por hacerlo.

## Limitación descubierta: sin calibración por tipo de contenido (anime)

El mismo caso (One Piece, anime, Crunchyroll WEB-DL re-encodeado a 8 Mbps
2-pass) reveló que el motor da un resultado muy reñido (HDTV/BluRay/WEB-DL
en un margen de menos de 1 punto, certeza "bajo") en vez de acertar
WEB-DL/WEBRIP. Motivo: el anime comprime de forma mucho más eficiente que
la imagen real (menos grano, colores planos, movimiento más simple), así
que el mismo bpppf que en un WEB-DL de imagen real sería normal, en anime
se lee como "demasiado alto para ser web" y empuja hacia BluRay/HDTV. Los
rangos de `_BPPF_RANGES` están calibrados casi enteramente con contenido
de imagen real (películas), sin una muestra de anime real para ajustarlos
por separado. El sistema al menos **no se equivoca con falsa confianza**:
un margen de 0.08 puntos con certeza "bajo" refleja honestamente que es un
caso ambiguo, no que WEB-DL esté descartado con seguridad.

Pendiente: recalibrar (o segmentar) `_BPPF_RANGES` con una muestra real de
anime cuando se pueda reunir una — el propio catálogo de eMuwarez
(`emu_catalog`) podría tener suficientes torrents de anime etiquetados por
nombre para repetir el mismo proceso de calibración usado con las
películas.

## Recalibración de MHD con duración real de TMDb (2026-07)

La segunda pasada de calibración (catálogo completo) asumía una duración
fija de 110 min/24fps para toda película, porque el catálogo no trae
duración real. Eso distorsiona el bpppf estimado para cualquier película
cuya duración real difiera mucho de 110 min — y, casualmente, hacía que el
rango de MHD (0.07-0.13) quedase ENTERO dentro del de BluRay (0.035-0.188),
sin aportar ninguna separación real entre ambos.

Se repitió el cálculo para 28 películas MHD (todas las que hay en el
catálogo, filtro por nombre corregido: "MicroHD" o "MHD" como palabra
suelta, sin packs de temporada) y 149 BluRay (muestra aleatoria de 150),
esta vez consultando la duración real de cada una vía TMDb (`tmdb_id`, que
el catálogo sí guarda) en vez de asumir 110 min. Resultado:

- MHD: min 0.069, mediana 0.101, máx 0.151 (n=28).
- BluRay: p25 0.116, mediana 0.128, p75 0.191, y bastante más alto en
  re-encodes grandes reales (hasta 0.3-0.48) — mucho más ancho y con una
  mediana claramente por encima de la de MHD.

Con duración real sí hay separación genuina (medianas ~21% distintas), a
diferencia de la estimación con duración asumida. Se actualizó
`_BPPF_RANGES["MHD"]` a `(0.065, 0.155)` — más estrecho y desplazado hacia
abajo respecto al `(0.07, 0.13)` anterior, y ya no completamente contenido
dentro del rango de BluRay. `BluRay` no se tocó: su calibración ya incluía
duración real de MediaInfo de la biblioteca personal en la primera pasada,
no depende solo de la estimación de 110 min.

Limitación: n=28 para MHD sigue siendo pequeño (es todo lo que hay en el
catálogo con ese patrón de nombre) — el rango podría ajustarse más si en
el futuro aparecen más muestras reales.

## Caso real: Chappie (2026-07-28) — PGS favorecía BluRay sobre MHD sin motivo

Con el detalle de evidencia real de una subida (Chappie, MicroHD confirmado
por el propio nombre del archivo), el motor dio BluRay 9.4 vs MHD 7.3
(margen 2.1 pts, certeza "bajo"). Desglosando evidencia por evidencia,
**toda la diferencia** venía de una sola señal: `pgs_subtitles` daba a
BluRay más del doble de crédito que a MHD (7 vs 3, en bruto) — el resto de
señales estaban prácticamente empatadas entre ambos.

Ese reparto 7/3 nunca tuvo datos de calibración detrás (la calibración de
MHD solo validó su rango de bpppf global, no el desglose por tipo de
evidencia) y no hay ninguna razón técnica que lo sostenga: un re-encode
MicroHD conserva la pista PGS original del disco con la misma facilidad
que un BluRay "normal" — los subtítulos apenas pesan, así que ni los
grupos más obsesionados con el tamaño del archivo suelen molestarse en
volver a autorarlos. Se estrechó a `BluRay=6, MHD=5` (sigue dando algo más
de crédito a BluRay, pero sin dominar la decisión). De paso se igualó
`video_transcode_probability` (BluRay=4x vs MHD=3x, mismo problema: ambos
son re-encodes por definición, esa señal no puede ni debe discriminar
entre ellos). Con ambos cambios, el margen del caso Chappie baja de 2.1 a
~0.6 puntos — sigue sin ganar MHD con esta única muestra, pero refleja
mucho mejor lo reñido que está de verdad, en vez de un margen inflado por
una asimetría sin respaldo.

## Caso real: Los Tudor S02 (2026-07-30) — WEB-DL empatado con WEBRIP por una huella de encoder ambigua

Con MediaInfo real de los 10 capítulos de la temporada 2, el motor daba a
WEB-DL y WEBRIP la misma puntuación. Los 10 capítulos comparten exactamente
esta cadena `Encoding settings`: `ref=1 / subme=2 / trellis=0 / 8x8dct=0 /
me=hex / mixed_ref=0 / weightp=1 / rc=2pass / mbtree=1 / bitrate=3500`.

Antes de este cambio, cualquier huella de encoder de mano (x264/x265) solo
daba un empate débil (`video_transcode_probability`, fuerza "weak") porque
la calibración de 2026-07 ya había comprobado que una huella de encoder por
sí sola (CRF o two-pass, cualquier bitrate) **no** distingue un WEB-DL
genuino de un re-encode — varias plataformas de streaming corren
libx264/libx265 internamente. Un WEB-DL confirmado real en el dataset de
calibración (Sirens S01, tag "NF") lo demuestra: usa `rc=2pass /
bitrate=5000` en dos de sus episodios, exactamente el mismo modo de
control de tasa que Los Tudor.

Pero mirando el PERFIL de codificación, no el modo de control de tasa, la
diferencia es total: Sirens usa `ref=3-4 / subme=10 / trellis=2 / me=umh`
(equivalente al preset `slow`/`veryslow` de x264) en **todos** sus
episodios, mientras que Los Tudor usa `ref=1 / subme=2 / trellis=0 /
8x8dct=0 / me=hex` — que coincide EXACTAMENTE con los valores por defecto
del preset `veryfast` de x264. Ninguna plataforma de streaming ni disco
original tiene motivo para codificar a un preset tan rápido/de bajo
esfuerzo — solo un re-encode de grupo/escena buscando velocidad sobre
calidad lo hace.

Se añadió una señal nueva, `fast_effort_preset_signature` (`ref<=1 y
subme<=2`, verificado contra la tabla de presets pública de x264),
verificada contra el propio WEB-DL confirmado del dataset (Sirens no la
dispara en ningún episodio) para no repetir el mismo error de la señal de
CRF/two-pass. Cuando salta, añade una entrada `strong` propia (WEB-DL=-30,
igual de decisiva que la que ya tenía BDRemux/FBD para cualquier huella),
sin tocar la calibración deliberadamente débil de la huella "a secas".

## Correcciones con archivos reales (2026-12-01, motor 1.7.0 y 1.8.0)

Revisión del motor contra las herramientas reales y 14 archivos locales (3
remux UHD de 58-63 GB, 2 BD-Remux 1080p, 2 BDRip x265 y 7 encodes
x264/x265). PRs #157 y #158.

Lo que leía mal el archivo:

- **Muestreo.** En `-read_intervals` el `%` separa inicio y final, no es un
  porcentaje: `50.00%+#180` era "segundo 50". Las 5 ventanas caían en los
  segundos 2, 25, 50, 75 y 95 de cualquier archivo. Ahora se pide el segundo
  que toca según la duración.
- **Capítulos.** `mkvmerge -J` da una entrada por edición con `num_entries`;
  se contaba la lista y en un MKV salía siempre 1. Con varias ediciones
  cuenta la más larga.
- **Resolución.** SD y UHD se decidían solo por la altura: un 720p en
  cinemascope (1280x534) salía como SD. Ahora usa
  `media_probe.resolution_code`, que mira también la anchura.
- **SRT.** MediaInfo lo llama `UTF-8` y quedaba como `unknown`.
- **MP4 fragmentado** se marcaba también cuando ffprobe no había contestado.
- **Relleno de anchura** de HEVC (1916 → 1920) contaba como redimensionado.

Lo que cambia de fondo:

- **Muestreo por paquetes.** Decodificar 180 frames por ventana no cabía en
  los 3 s con un remux UHD: las 5 ventanas se agotaban, el análisis quedaba
  parcial y no se guardaba nunca en caché. Ahora se lee el tamaño y la marca
  de keyframe de los paquetes, sin decodificar. Medido: remux UHD de 3,3-3,5 s
  (parcial) a 0,8-1,0 s (completo); el resto, de 1,6-3,9 s a 0,5-1,3 s.
- **GOP.** Se cuenta con su keyframe, y un GOP que no cabe en la ventana (el
  keyint 250 de x264) cuenta como mínimo. La evidencia estaba del revés:
  medido, los BD-Remux y UHD remux tienen GOP de 18-23 frames (el estándar
  Blu-ray lo limita a ~1 s) y los encodes x264/x265 de 100 a 170. Ahora el
  GOP corto suma para BDRemux/BluRay/HDTV y el largo resta a BDRemux.
- **Sin huella de encoder** suma también para BDRemux: ninguno de los 5
  remux reales la lleva.
- **Imágenes de disco (.iso)** no pasan por el motor: da por hecho un vídeo
  suelto y nunca puede decir Full BluRay ni FDVD.
- **Aviso de Source.** "MediaInfo indica X" solo con certeza alta del motor;
  con media o baja dice "sugiere".

La predicción no cambió en ninguno de los 14 archivos; cambian el tiempo,
que el análisis se completa y que los remux UHD suben a certeza media.

## Calibración con el motor real sobre la biblioteca (2026-12-01, motor 1.9.0)

Primera calibración hecha con el motor entero (muestreo incluido) y no con un
informe de MediaInfo en texto. Un script de un solo uso tomó de la base de
datos una muestra por source del nombre, analizó cada archivo en el NAS y
guardó el perfil completo (JSONL); las reglas se probaron después fuera de
línea, re-puntuando esos perfiles. Re-puntuar los perfiles guardados da la
misma predicción que el NAS en 208 de 208, así que el banco de pruebas es fiel.

Muestra: 208 archivos (BluRay 58, HDTV 60, SD 30, WEB-DL 30, WEBRip 30).

**La etiqueta HDTV del nombre no sirve como verdad.** Sonarr pone `HDTV-1080p`
a lo que no trae source en el nombre: entre los 60 hay anime antiguo, un
WEB-DL de Disney+ con E-AC-3 5.1 y un BluRay con DTS. HDTV queda fuera de la
medida y sus rangos no se han tocado. Tampoco es fiable del todo `Bluray`:
al menos 8 de los 58 son remux reales (sin huella de encoder, audio sin
pérdida, bpppf de 0,38 a 0,75) y el motor los da como BDRemux.

Cambios, cada uno medido por separado sobre los 148 de etiqueta fiable:

- **Bitrate en equivalente AVC.** HEVC y AV1 compartían rangos con AVC. Un
  WEB-DL en HEVC va a 0,033 de mediana y en AVC a 0,112. El bpppf se divide
  por lo que rinde el códec (HEVC 0,5; AV1 0,35) antes de compararlo.
- **Sin señal de bitrate en SD.** SD no tiene rango, pero los rangos de HD
  seguían puntuando y daban HDTV o BluRay a un DVDRip. SD pasa de 18 a 27
  de 30.
- **Rangos.** BluRay de (0,035, 0,188) a (0,115, 0,265); WEBRIP de
  (0,050, 0,090) a (0,034, 0,090). WEBRip pasa de 10 a 22 de 30.
- **Fuera la variabilidad de bitrate.** No separa nada: la tienen "alta" el
  64 % de los WEB-DL, el 41 % de los BluRay y el 53 % de los SD.
- **Contenedor escrito por ffmpeg (Lavf)**: 79 % de los WEBRip, 18 % de los
  WEB-DL, 4 % de los BluRay.
- **Fotogramas por segundo enteros** (24, 30 o 60 exactos): 52 % de los
  WEBRip, 7 % de los WEB-DL y ningún BluRay. Con las dos, WEBRip llega a 27
  de 30.
- **Certeza.** Los umbrales (40 y 15 puntos) no se alcanzaban nunca: el margen
  más alto visto es 19 y salía "bajo" en 207 de 208. Ahora 8 y 3: con 8 o más
  acierta 22 de 23, entre 3 y 8 en torno al 92 %, por debajo el 66 %.
- Un título de pista mal codificado (MediaInfo lo da como objeto) rompía el
  análisis con `TypeError`.

Resultado sobre los 148: de 83 aciertos (56 %) a 113 (76 %); contando como
acierto los remux mal etiquetados, 121 (82 %). WEB-DL baja de 20 a 18 de 30:
los dos que cambian son WEB-DL con contenedor de ffmpeg que ahora salen WEBRip.

**Comprobación con archivos no vistos.** Las reglas se ajustaron con esos
148; después se pasaron por otros 150 de la misma biblioteca que no habían
intervenido (120 de etiqueta fiable): de 59 aciertos (49 %) a 91 (76 %), 97
(81 %) contando los remux mal etiquetados. Por source: SD de 9 a 28 de 30,
WEBRip de 10 a 23, BluRay de 16 a 19 (más 6 remux), WEB-DL de 24 a 21. Por
certeza: alta 17 de 17, media 46 de 50, baja 34 de 53.

El GOP, medido en la primera pasada (117 archivos): ningún WEB-DL de 28 lo
tiene corto (mínimo 33 frames), lo que respalda que el GOP corto no sume para
WEB-DL; el largo (100 o más) aparece en todos los sources y discrimina poco.

## Cómo seguir calibrando

0. Falta una muestra de HDTV, MHD y BDRemux con etiqueta de fiar: la del
   nombre no lo es para HDTV (ver arriba) y la biblioteca no tiene ningún
   MHD ni BDRemux etiquetado. Hasta entonces sus rangos y señales siguen
   como estaban.

1. Recolectar (o pedir) archivos con `SD` reales (1 sola muestra en ambas
   pasadas de 2026-07) y repetir el mismo proceso — especialmente para
   confirmar o corregir el razonamiento anterior sobre SD con datos reales.
2. Para los fallos restantes (`result["evidence"]` trae la contribución de
   cada señal), ajustar `contributions`/`reliability` del detector que más
   pesó en el error.
3. Subir `ENGINE_VERSION` tras cualquier cambio de reglas — invalida la
   caché automáticamente.

## Limitaciones conocidas

- No usa Bento4 ni GPAC/MP4Box (parsing profundo de boxes MP4) — MediaInfo
  + ffprobe ya cubren fragmentación/brands para el nivel de detalle que
  necesita el scoring actual; impacto bajo (la mayoría de aportes de la
  guía son MKV, donde mkvmerge ya da todo esto). Mejora futura si algún
  día hace falta inspeccionar boxes concretas de MP4 sin decodificar
  (tabla de keyframes `stss`, fragmentación `moof` exacta) — especialmente
  útil para acelerar el muestreo de bitstream en redes lentas. GPAC
  (MP4Box) está en repos oficiales (Debian y Arch/CachyOS); Bento4 no.
- El muestreo de bitstream (`sampling.py`) depende del backend de
  almacenamiento — sobre un montaje de red lento (ej. SSHFS saturado)
  puede no completarse nunca; se salta con seguridad (ver "Presupuesto de
  tiempo"), nunca bloquea el resultado.
- `BDRemux` no tenía ninguna muestra real en la calibración de 2026-07 —
  su rango de bitrate sigue sin validar. `FBD`/`FDVD`/`SD` no usan bpppf
  en absoluto (ver "Corrección conceptual" arriba) por diseño, no por
  falta de datos.
- No distingue un WEBRip re-encodeado de un MicroHD re-encodeado por
  bitrate en el rango medio — ambos dejan la misma huella de encoder de
  mano (limitación también reconocida explícitamente en la spec original).

## Próximas mejoras recomendadas

- Calibración con dataset real (ver arriba).
- A resolución SD el motor dice SD o FDVD, aunque el source real sea otro
  (un WEB-DL a 480p, un BluRay a 576p): el source SD significa origen DVD,
  no resolución, y sin el nombre no hay con qué distinguirlos.
- Bento4/GPAC para inspección de boxes MP4 cuando el fragmentado/brand no
  sea suficiente.
- Persistir el resultado completo en `library_items` (hoy solo se cachea
  por archivo) para poder listarlo/filtrarlo en Biblioteca sin re-analizar.
