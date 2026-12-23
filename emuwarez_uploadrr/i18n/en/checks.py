"""services/upload_checks.py, upload_preflight.py, tracker_rules.py and uploadrr_contract.py, and the checks routes of
web/api/uploads.py: the pre-upload checks (labels and messages), the preflight and the tracker rules. The batch brake's
markers (batches._APP_MARKERS) have to appear in the English too; test_i18n.py checks it."""

checks: dict[str, str] = {
    # upload_checks.py: labels (positive / negative) and messages of each check
    "Se puede preparar la carpeta de subida": "The upload folder can be prepared",
    "No se puede preparar la carpeta de subida": "The upload folder cannot be prepared",
    "La carpeta de subidas está en otro disco": "The uploads folder is on another disk",
    "{root} (enlace simbólico): está en otro disco que la biblioteca. Un archivo suelto se subiría con el nombre de la "
    "biblioteca y qBittorrent sembraría el original, y las pistas y el título interno no se editan. Pon "
    "UPLOADRR_UPLOADS_DIR en el mismo disco que la biblioteca, o añade una carpeta en ese disco a "
    "UPLOADRR_EXTRA_UPLOADS_DIRS.":
        "{root} (symbolic link): it is on a different disk from the library. A loose file would be uploaded under the "
        "library's name and qBittorrent would seed the original, and the tracks and the internal title are not edited. "
        "Put UPLOADRR_UPLOADS_DIR on the same disk as the library, or add a folder on that disk to "
        "UPLOADRR_EXTRA_UPLOADS_DIRS.",
    "{root} (enlace duro)": "{root} (hard link)",
    "Revisa la copia antes de subirla": "Check the copy before uploading it",
    "El tipo de copia se puede subir": "The type of copy can be uploaded",
    "Ningún tracker acepta este tipo de copia": "No tracker accepts this type of copy",
    "Se puede renombrar": "It can be renamed",
    "No se puede renombrar": "It cannot be renamed",
    "Elemento no encontrado": "Item not found",
    "Disco completo: subida en beta": "Full disc: upload in beta",
    "Subir un disco completo (Full BluRay o FDVD) es nuevo y solo se ha probado con discos de prueba, no con uno real. "
    "Revisa el nombre antes de subirlo y, ya en el tracker, el BDInfo o el MediaInfo, las capturas y el torrent. "
    "No renombres ni organices la carpeta del disco desde Radarr: cambiaría el nombre de sus ficheros y el disco "
    "dejaría de valer.":
        "Uploading a full disc (Full BluRay or FDVD) is new and has only been tried on test discs, not on a real one. "
        "Check the name before uploading it and, once on the tracker, the BDInfo or MediaInfo, the screenshots and the "
        "torrent. Do not rename or organise the disc folder from Radarr: it would change the names of its files and "
        "the disc would stop being valid.",
    " Con «Renombrar/Ordenar pistas» en «Ninguno» (Configuración) no se puede poner: cámbialo para elegirlo.":
        " With “Rename/Sort tracks” set to “None” (Settings) it cannot be set: change it to choose it.",
    "La pista de audio {tracks} no tiene idioma (und) y no se puede escribir en el archivo: {reason}":
        "Audio track {tracks} has no language (und) and it cannot be written to the file: {reason}",
    "Desactiva «No hacer nunca copias reflink» en Configuración y se escribirá en una copia.":
        "Turn off “Never make reflink copies” in Settings and it will be written to a copy.",
    "Dale a la aplicación permiso de escritura en el archivo y en su carpeta.":
        "Give the app write permission on the file and its folder.",
    "Pon UPLOADRR_UPLOADS_DIR en el mismo disco que la biblioteca, o añade una carpeta en ese disco a "
    "UPLOADRR_EXTRA_UPLOADS_DIRS.":
        "Put UPLOADRR_UPLOADS_DIR on the same disk as the library, or add a folder on that disk to "
        "UPLOADRR_EXTRA_UPLOADS_DIRS.",
    "Borra «{path}», que dejó un intento anterior: se preparará en la carpeta de subidas de su disco.":
        'Delete "{path}", left by an earlier try: it will be prepared in the uploads folder on its own disk.',
    "Ponle el idioma con MKVToolNix a una copia y deja esa copia en la biblioteca, o quita antes lo que lo comparte.":
        "Set the language with MKVToolNix on a copy and leave that copy in the library, or first remove what shares it.",
    "Se puede preparar el pack de temporada": "The season pack can be prepared",
    "No se puede preparar el pack de temporada": "The season pack cannot be prepared",
    "Pack listo: {n} episodio(s) → {folder}": "Pack ready: {n} episode(s) → {folder}",
    "Todas las pistas de audio tienen idioma": "All audio tracks have a language",
    "Hay pistas de audio sin idioma": "There are audio tracks without a language",
    "capítulo {episode}": "episode {episode}",
    "Los {n} capítulos son accesibles": "All {n} episodes are accessible",
    "Hay capítulos que no se pueden leer": "Some episodes cannot be read",
    "{n} capítulo(s) legibles": "{n} episode(s) readable",
    "El formato de los capítulos se puede subir": "The format of the episodes can be uploaded",
    "Hay capítulos en un formato que no se sube": "Some episodes are in a format that is not uploaded",
    "El pack no tiene ningún capítulo con ruta.": "The pack has no episode with a path.",
    "El archivo es accesible": "The file is accessible",
    "El archivo no es accesible": "The file is not accessible",
    "El elemento no tiene ruta de archivo": "The item has no file path",
    "No se renombra": "Not renamed",
    "El archivo de la biblioteca conserva su nombre: el de eMuwarez lo lleva su enlace.":
        "The library file keeps its name: the eMuwarez one is carried by its link.",
    "Hay pistas de audio sin idioma (no es MKV)": "There are audio tracks without a language (not an MKV)",
    "El formato del archivo se puede subir": "The format of the file can be uploaded",
    "El formato del archivo no se puede subir": "The format of the file cannot be uploaded",
    "Tiene castellano": "Has Castilian Spanish",
    "No tiene castellano": "Has no Castilian Spanish",
    "Idiomas admitidos en {tracker}": "Languages accepted on {tracker}",
    "Idiomas no admitidos en {tracker}": "Languages not accepted on {tracker}",
    "elígelo en el resumen": "choose it in the summary",
    "elige su Source en el asistente de subida": "choose its Source in the upload wizard",
    "Source «{format}»": "Source “{format}”",
    "sin Source": "no Source",
    "No se sabe el tipo de la copia": "The type of the copy is unknown",
    "No se sabe el tipo de esta copia ({which}): {where}": "The type of this copy is unknown ({which}): {where}",
    "{format} (en {tracker} va como «{type}»)": "{format} (on {tracker} it goes as “{type}”)",
    "{tracker} no tiene este tipo": "{tracker} does not have this type",
    "Se sabe el tipo de la copia": "The type of the copy is known",
    "Directorio de salida escribible": "Output directory writable",
    "Directorio de salida no escribible": "Output directory not writable",
    "uploadrr.path no configurado": "uploadrr.path not configured",
    "qBittorrent sin configurar (se omite)": "qBittorrent not configured (skipped)",
    "Configúralo en Ajustes para sembrar automáticamente tras subir":
        "Configure it in Settings to seed automatically after uploading",
    "qBittorrent conectado": "qBittorrent connected",
    "qBittorrent no ve la carpeta de subidas": "qBittorrent can't see the uploads folder",
    "qBittorrent no conectado": "qBittorrent not connected",
    "Repo de imágenes disponible": "Image host available",
    "Repo de imágenes no disponible": "Image host unavailable",
    "Responde: {host}": "Responding: {host}",
    "Ningún host de imágenes responde": "No image host responds",
    "No hay ningún proveedor de imágenes: añade uno en Configuración":
        "There is no image provider: add one in Settings",
    "{tracker} solo admite capturas de {hosts}: añade uno en Configuración.":
        "{tracker} only accepts screenshots from {hosts}: add one in Settings.",
    "Revisa el Source": "Check the Source",
    "{tracker} disponible": "{tracker} available",
    "{tracker} no disponible": "{tracker} unavailable",
    "{tracker}: límite de llamadas": "{tracker}: rate limit reached",
    "{message} La subida esperará su turno; la API key no se ha podido probar.":
        "{message} The upload will wait for its turn; the API key could not be tested.",
    # upload_preflight.py
    "El ítem no está disponible localmente.": "The item is not available locally.",
    "El ítem no tiene ruta de archivo registrada.": "The item has no file path recorded.",
    "La ruta no existe actualmente en disco: {path}": "The path does not currently exist on disk: {path}",
    "Identifica la ficha en TMDb antes de subirla (viene de una carpeta manual).":
        "Identify the entry on TMDb before uploading it (it comes from a manual folder).",
    "No hay TMDb ID asociado. Se recomienda para la subida.": "There is no TMDb ID. It is recommended for the upload.",
    "config.yaml de Uploadrr no encontrado en {path}; Uploadrr no podrá arrancar.":
        "Uploadrr's config.yaml was not found in {path}; Uploadrr will not be able to start.",
    "Esta es una previsualización. El comando NO ha sido ejecutado.":
        "This is a preview. The command has NOT been run.",
    # tracker_rules.py
    "sin detectar": "not detected",
    "{langs} y {n} más": "{langs} and {n} more",
    "desconocido": "unknown",
    "Audio en castellano. No son obligatorios subtítulos en castellano.":
        "Castilian Spanish audio. Castilian Spanish subtitles are not required.",
    "Sin audio en castellano ({audio}), pero subtítulos en español.":
        "No Castilian Spanish audio ({audio}), but Spanish subtitles.",
    "Ni el audio ({audio}) ni los subtítulos ({subs}) están en castellano.":
        "Neither the audio ({audio}) nor the subtitles ({subs}) are in Castilian Spanish.",
    "{tracker} solo admite el catalán sin castellano en series de anime (su categoría «Anime en Catalan»).":
        "{tracker} only accepts Catalan without Castilian Spanish in anime series (its “Anime en Catalan” category).",
    "castellano, latino ni catalán": "Castilian Spanish, Latin American Spanish or Catalan",
    "castellano ni latino": "Castilian Spanish or Latin American Spanish",
    "{tracker} no lo admite: el audio ({audio}) no está en {idiomas}.":
        "{tracker} does not accept it: the audio ({audio}) is not in {idiomas}.",
    "{tracker} no lo admite: el audio ({audio}) no está en {idiomas}, y los subtítulos ({subs}) no están en "
    "español.":
        "{tracker} does not accept it: the audio ({audio}) is not in {idiomas}, and the subtitles ({subs}) are not in "
        "Spanish.",
    "Audio en castellano.": "Castilian Spanish audio.",
    "Audio en latino, sin castellano.": "Latin American Spanish audio, without Castilian Spanish.",
    "Audio en catalán, sin castellano.": "Catalan audio, without Castilian Spanish.",
    "Sin audio en español ({audio}), pero subtítulos en español (VOSE).":
        "No Spanish audio ({audio}), but Spanish subtitles (VOSE).",
    "Sin diálogo (zxx): no hacen falta audio ni subtítulos en inglés.":
        "No dialogue (zxx): no English audio or subtitles are needed.",
    "inglés o nórdico":
        "English or Nordic",
    "inglés":
        "English",
    "{tracker} pide audio o subtítulos en {lengua}: ni el audio ({audio}) ni los subtítulos ({subs}) lo están.":
        "{tracker} requires audio or subtitles in {lengua}: neither the audio ({audio}) nor the subtitles ({subs}) are.",
    "Sin subtítulos en inglés: en {tracker} se puede sustituir por una copia que los lleve.":
        "No English subtitles: on {tracker} it can be replaced by a copy that has them.",
    "{tracker} pide subtítulos en inglés en lo que no está en inglés, y no se sabe el idioma original de esta ficha (lo da Radarr/Sonarr al sincronizar la biblioteca).":
        "{tracker} requires English subtitles on anything not in English, and the original language of this entry is not known (Radarr/Sonarr provide it when the library is synced).",
    "{tracker} pide subtítulos en inglés en lo que no está en inglés (el original es {original}), y los subtítulos ({subs}) no los llevan.":
        "{tracker} requires English subtitles on anything not in English (the original is {original}), and the subtitles ({subs}) do not include them.",
    "{tracker} pide el audio original si no hay audio en {lengua}, y no se sabe el idioma original de esta ficha (lo da Radarr/Sonarr al sincronizar la biblioteca).":
        "{tracker} requires the original audio when there is no {lengua} audio, and the original language of this entry is not known (Radarr/Sonarr provide it when the library is synced).",
    "{tracker} pide el audio original ({original}) si no hay audio en {lengua}, y el audio ({audio}) no lo lleva.":
        "{tracker} requires the original audio ({original}) when there is no {lengua} audio, and the audio ({audio}) does not have it.",
    "{tracker} recomienda el audio original ({original}), y este no lo lleva.":
        "{tracker} recommends the original audio ({original}), and this one does not have it.",
    "Audio en {lengua}.":
        "{lengua} audio.",
    "Subtítulos en {lengua}, sin audio en {lengua} ({audio}).":
        "{lengua} subtitles, without {lengua} audio ({audio}).",
    "Sin audio ni subtítulos en inglés, y {tracker} no lo prohíbe.":
        "No English audio or subtitles, and {tracker} does not forbid it.",
    "Sin diálogo (zxx): no hay nada que doblar.": "No dialogue (zxx): there is nothing to dub.",
    "La pista de audio {tracks} no tiene idioma (und): falta el dato, ponlo en el asistente de subida («Ver pistas»; en "
    "un pack, junto al campo Audio), o «Sin diálogo (zxx)» si de verdad no tiene diálogo.":
        "Audio track {tracks} has no language (und): the data is missing, set it in the upload wizard (“View tracks”; "
        "for a pack, next to the Audio field), or “No dialogue (zxx)” if it really has no dialogue.",
    "La pista de audio no tiene idioma (und): falta el dato, ponlo en el asistente de subida («Ver pistas»; en un "
    "pack, junto al campo Audio), o «Sin diálogo (zxx)» si de verdad no tiene diálogo.":
        "An audio track has no language (und): the data is missing, set it in the upload wizard (“View tracks”; for a "
        "pack, next to the Audio field), or “No dialogue (zxx)” if it really has no dialogue.",
    "Es un {format}: la mayoría de trackers piden MKV. Conviértelo a MKV (mkvmerge lo hace sin recodificar) y podrás "
    "ponerles el idioma a las pistas en el asistente.":
        "It is a {format}: most trackers require MKV. Convert it to MKV (mkvmerge does it without re-encoding) and you "
        "will be able to set the tracks' language in the wizard.",
    "Es un Blu-ray completo: la app no puede ponerles idioma a sus pistas. Comprueba en el BDInfo de la subida que "
    "todas lo tienen.":
        "It is a full Blu-ray: the app cannot set its tracks' language. Check in the upload's BDInfo that they all have "
        "one.",
    "Es un DVD completo: la app no puede ponerles idioma a sus pistas. Comprueba en el MediaInfo de la subida que "
    "todas lo tienen.":
        "It is a full DVD: the app cannot set its tracks' language. Check in the upload's MediaInfo that they all have "
        "one.",
    "Es una imagen de disco: la app no puede ponerles idioma a sus pistas. Comprueba en el BDInfo de la subida que "
    "todas lo tienen.":
        "It is a disc image: the app cannot set its tracks' language. Check in the upload's BDInfo that they all have "
        "one.",
    "archivo sin extensión": "file without an extension",
    "una grabación de cine (CAM)": "a cinema recording (CAM)",
    "una grabación de cine con el audio directo (telesync, TS)": "a cinema recording with direct audio (telesync, TS)",
    "un telecine (TC)": "a telecine (TC)",
    "un screener (SCR), una copia promocional": "a screener (SCR), a promotional copy",
    "un workprint, un montaje sin terminar": "a workprint, an unfinished cut",
    "si es un reescalado, ningún tracker acepta reescalados": "if it is an upscale, no tracker accepts upscales",
    "si lleva los subtítulos incrustados en la imagen, no se pueden quitar: compruébalo antes de subirlo":
        "if it has the subtitles burnt into the picture, they cannot be removed: check it before uploading it",
    "Radarr/Sonarr lo tienen como {tipo} («{mark}»): ningún tracker acepta ese tipo de copia.":
        "Radarr/Sonarr have it as {tipo} (“{mark}”): no tracker accepts that type of copy.",
    "si es {tipo}, ningún tracker acepta ese tipo de copia": "if it is {tipo}, no tracker accepts that type of copy",
    "El nombre del archivo dice «{mark}»: {phrase}.": "The file name says “{mark}”: {phrase}.",
    # uploadrr_contract.py
    "{tracker} no tiene el tipo «{format}»: esta copia no se puede subir ahí":
        "{tracker} does not have the type “{format}”: this copy cannot be uploaded there",
    "Es un ISO: una imagen de disco se sube sola, no dentro de un pack.":
        "It is an ISO: a disc image is uploaded on its own, not inside a pack.",
    "Es un DVD en ISO: Uploadrr solo sube un DVD como carpeta (VIDEO_TS). Extrae la imagen en una carpeta y súbela "
    "desde ahí.":
        "It is a DVD as an ISO: Uploadrr only uploads a DVD as a folder (VIDEO_TS). Extract the image to a folder and "
        "upload it from there.",
    "Este ISO de Blu-ray lleva también un sistema de archivos ISO 9660, y BDInfo, que hace el informe del disco para "
    "el tracker, solo lee una imagen UDF pura. Extrae la imagen en una carpeta (la que tiene BDMV) y súbela desde ahí.":
        "This Blu-ray ISO also carries an ISO 9660 file system, and BDInfo, which writes the disc's report for the "
        "tracker, only reads a pure UDF image. Extract the image to a folder (the one holding BDMV) and upload it from "
        "there.",
    "Este DVD tiene ficheros con el nombre en minúsculas ({files}): Uploadrr busca los de VIDEO_TS en mayúsculas, "
    "como en el disco. Renómbralos en mayúsculas antes de subirlo.":
        "This DVD has files with lower-case names ({files}): Uploadrr looks for the VIDEO_TS ones in capitals, as on "
        "the disc. Rename them in capitals before uploading it.",
    "Es un DVD completo (carpeta VIDEO_TS): un disco se sube solo, no dentro de un pack.":
        "It is a full DVD (VIDEO_TS folder): a disc is uploaded on its own, not inside a pack.",
    "Es un Blu-ray completo (carpeta BDMV): un disco se sube solo, no dentro de un pack.":
        "It is a full Blu-ray (BDMV folder): a disc is uploaded on its own, not inside a pack.",
    "Es un {format}: Uploadrr solo sube MKV, MP4 y TS. Conviértelo a MKV antes de subirlo.":
        "It is a {format}: Uploadrr only uploads MKV, MP4 and TS. Convert it to MKV before uploading it.",
    "No hay una ruta preparada (prepared_path/applied_path) para Uploadrr.":
        "There is no prepared path (prepared_path/applied_path) for Uploadrr.",
    "La ruta preparada está fuera de los allowed_roots configurados: {path}":
        "The prepared path is outside the configured allowed_roots: {path}",
    "Falta el título (torrent_name) requerido para -mt.": "The title (torrent_name) required for -mt is missing.",
    "No hay tmdb_id asociado; el comando real no incluirá -tmdb.":
        "There is no tmdb_id; the real command will not include -tmdb.",
    "category inválida para Uploadrr: {category} (debe ser movie|tv).":
        "Invalid category for Uploadrr: {category} (must be movie|tv).",
    "No hay resolución configurada; el comando real no incluirá -res.":
        "No resolution is set; the real command will not include -res.",
    "uploadrr.python_path no configurado.": "uploadrr.python_path not configured.",
    "uploadrr.python_path no existe: {path}": "uploadrr.python_path does not exist: {path}",
    "uploadrr.path no configurado.": "uploadrr.path not configured.",
    "Script de Uploadrr no encontrado: {path}": "Uploadrr script not found: {path}",
    # services/library/carpeta.py: the season pack errors of a manual folder
    "«{title}» lleva varios capítulos en un fichero y el nombre solo tendría el primero: todavía no se puede subir.":
        "“{title}” has several episodes in one file and the name would only have the first: it cannot be uploaded yet.",
    "Identifica la serie en TMDb antes de subir la temporada (viene de una carpeta manual).":
        "Identify the series on TMDb before uploading the season (it comes from a manual folder).",
    "Temporada incompleta: hay {n} de {total} capítulos según TMDb (faltan {missing}).":
        "Incomplete season: {n} of {total} episodes according to TMDb are present (missing: {missing}).",
    # services/tracker_rules.py: Lat-Team's language rules and each tracker's own limits
    "{tracker} pide el audio original y no se sabe el idioma original de esta ficha "
    "(lo da Radarr/Sonarr al sincronizar la biblioteca).":
        "{tracker} requires the original audio and the original language of this entry is not known "
        "(Radarr/Sonarr provide it when the library is synced).",
    "Producción en español.": "Spanish-language production.",
    "{tracker} pide el audio original (en español), y el audio ({audio}) no lo lleva.":
        "{tracker} requires the original audio (Spanish), and the audio ({audio}) does not have it.",
    "{tracker} pide el audio original ({original}), y el audio ({audio}) no lo lleva.":
        "{tracker} requires the original audio ({original}), and the audio ({audio}) does not have it.",
    "Audio original y doblaje latino.": "Original audio and Latin American Spanish dub.",
    "Audio original con doblaje en castellano y sin latino: va con [CAST], y Lat-Team solo lo acepta si no "
    "existe el doblaje latino (la app no puede saberlo).":
        "Original audio with a Castilian Spanish dub and no Latin American one: it goes with [CAST], and Lat-Team "
        "only accepts it if there is no Latin American dub (the app cannot know that).",
    "Audio original sin doblaje latino, con subtítulos en español: va con [SUBS].":
        "Original audio without a Latin American Spanish dub, with Spanish subtitles: it goes with [SUBS].",
    "{tracker} pide el doblaje latino o, si no, subtítulos en español: el audio ({audio}) no lo lleva y los "
    "subtítulos ({subs}) no están en español.":
        "{tracker} requires the Latin American Spanish dub or, failing that, Spanish subtitles: the audio ({audio}) "
        "does not have it and the subtitles ({subs}) are not in Spanish.",
    "{tracker} solo admite películas.": "{tracker} only accepts movies.",
    "{tracker} pide el grupo de release en este tipo de copia ({type}), y esta subida va sin grupo.":
        "{tracker} requires a release group for this type of copy ({type}), and this upload has none.",
    "{tracker} no admite releases del grupo {group}.": "{tracker} does not accept releases from the {group} group.",
    "{tracker} solo admite releases del grupo {group} de estos tipos: {types}.":
        "{tracker} only accepts releases from the {group} group for these types: {types}.",
    "{tracker} solo admite {min}p o más, y esta copia es {resolution}.":
        "{tracker} only accepts {min}p or higher, and this copy is {resolution}.",
    # services/track_notices.py and its yellow checks in upload_checks.py
    "Revisa qué subtítulos van como forzados": "Check which subtitles are marked forced",
    "Una pista de audio no dura lo mismo que el vídeo": "An audio track is not as long as the video",
    "El subtítulo {n} ({language}) está marcado como forzado, pero parece completo: tiene {count} líneas y el forzado "
    "de ese idioma muchas menos. Un reproductor lo activaría solo en lugar del forzado.":
        "Subtitle {n} ({language}) is marked forced, but it looks full: it has {count} lines and the forced one of "
        "that language far fewer. A player would turn it on by itself instead of the forced one.",
    "El subtítulo {n} ({language}) parece forzado ({count} líneas frente a {longest} del completo), pero no está "
    "marcado como forzado ni lo dice su nombre.":
        "Subtitle {n} ({language}) looks forced ({count} lines against {longest} in the full one), but it is not "
        "marked forced and its name does not say so.",
    "La pista de audio {n} ({language}) dura {audio} y el vídeo {video}: un {percent} % menos.":
        "Audio track {n} ({language}) lasts {audio} and the video {video}: {percent} % shorter.",
    "La pista de audio {n} ({language}) dura {audio} y el vídeo {video}: un {percent} % más.":
        "Audio track {n} ({language}) lasts {audio} and the video {video}: {percent} % longer.",
    "Suele ser un doblaje de una copia PAL (25 fps) sin ajustar, que se va desincronizando.":
        "It is usually a dub from a PAL (25 fps) copy that was not adjusted, and it drifts out of sync.",
    "Puede estar desincronizada o faltarle un trozo.": "It may be out of sync or missing a part.",
    # services/spam_signatures.py and its yellow check in upload_checks.py
    "El archivo lleva firmas o publicidad de otros": "The file carries someone else's signatures or ads",
    "la pista de audio {n}": "audio track {n}",
    "el subtítulo {n}": "subtitle {n}",
    "la pista de vídeo": "the video track",
    "El título interno «{value}» lleva «{match}».": "The internal title «{value}» carries «{match}».",
    "El nombre de {track}, «{value}», lleva «{match}».": "The name of {track}, «{value}», carries «{match}».",
    "La etiqueta {name} lleva «{match}».": "The {name} tag carries «{match}».",
    "El adjunto «{value}» lleva «{match}».": "The attachment «{value}» carries «{match}».",
    "Parece un anuncio, no un subtítulo: {track} («{value}», una línea).":
        "It looks like an ad, not a subtitle: {track} («{value}», one line).",
    "Parece un anuncio, no un subtítulo: {track} («{value}», {lines} líneas).":
        "It looks like an ad, not a subtitle: {track} («{value}», {lines} lines).",
    "Preparar la subida no lo quita: límpialo con MKVToolNix en el original o en una copia, nunca en un archivo que "
    "se esté sembrando.":
        "Preparing the upload does not remove it: clean it with MKVToolNix in the original or in a copy, never in a "
        "file that is being seeded.",
    # web/api/uploads.py (the checks routes)
    "Elemento no encontrado.": "Item not found.",
    "Tracker desconocido: {tracker}.": "Unknown tracker: {tracker}.",
    'Todos los capítulos: {notice}': 'All episodes: {notice}',
    'Capítulo {n}: {notice}': 'Episode {n}: {notice}',
    'Capítulos {n}: {notice}': 'Episodes {n}: {notice}',
}
