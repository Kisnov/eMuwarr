"""services/nomenclature.py and season_pack.py (and web/api/season_pack.py): naming proposal and season pack plan
errors and warnings. Some keys carry a batch-brake marker (batches._APP_MARKERS), so their English has to keep the
English marker; test_i18n.py checks it."""

checks_naming: dict[str, str] = {
    # nomenclature.py
    "La pista de audio {cuales} no tiene idioma (und) y el nombre no la incluye":
        "Audio track {cuales} has no language (und) and the name does not include it",
    "Las pistas de audio {cuales} no tienen idioma (und) y el nombre no las incluye":
        "Audio tracks {cuales} have no language (und) and the name does not include them",
    "{base}: elige su idioma en Ver Pistas, que sin él no se puede subir.":
        "{base}: choose its language in View tracks, as it cannot be uploaded without it.",
    "El nombre ocupa {n} bytes y un nombre de archivo admite {maximo}: acorta el título. ({nombre}…)":
        "The name takes {n} bytes and a file name allows {maximo}: shorten the title. ({nombre}…)",
    "Resolución no detectada. Se usará campo vacío.": "Resolution not detected. An empty field will be used.",
    "Item no encontrado.": "Item not found.",
    "El ítem no está disponible localmente (faltante).": "The item is not available locally (missing).",
    "El ítem no tiene ruta de archivo registrada.": "The item has no file path recorded.",
    "La ruta registrada no existe en disco: {path}": "The recorded path does not exist on disk: {path}",
    "La carpeta del archivo no es escribible: {parent}": "The file’s folder is not writable: {parent}",
    "El ítem no tiene título.": "The item has no title.",
    "Source/medio no detectado. Se usará campo vacío.": "Source/medium not detected. An empty field will be used.",
    "Codec de vídeo no detectado. Sincroniza de nuevo la biblioteca o invoca MediaInfo desde 'Adaptar nomenclatura'.":
        "Video codec not detected. Sync the library again or run MediaInfo from 'Adapt naming'.",
    "Sin MediaInfo del archivo: el audio y los subtítulos del nombre salen de Radarr/Sonarr y pueden no ser exactos.":
        "No MediaInfo for the file: the audio and subtitles in the name come from Radarr/Sonarr and may not be exact.",
    "El proveedor {provider} solo aparece en una carpeta de la ruta, no en el nombre del archivo: no se añade. "
    "Elígelo en Proveedor si es correcto.":
        "The provider {provider} only appears in a folder of the path, not in the file name: it is not added. "
        "Choose it in Provider if it is correct.",
    "La propuesta de nomenclatura está bloqueada.": "The naming proposal is blocked.",
    "El elemento no tiene ruta de archivo.": "The item has no file path.",
    "El archivo se renombró a {destino}, pero no se pudo anotar en la base de datos: {error}":
        "The file was renamed to {destino}, but it could not be recorded in the database: {error}",
    "Plan bloqueado. Ver errors.": "Plan blocked. See errors.",
    "Para aplicar cambios reales debes confirmar escribiendo {token}.":
        "To apply real changes you must confirm by typing {token}.",
    "Confirmación requerida: {token}": "Confirmation required: {token}",
    # season_pack.py
    "sin HDR": "no HDR",
    "El capítulo {n} tiene {label} distinto ({value}) al del capítulo {base_n} ({base}).":
        "Episode {n} has a different {label} ({value}) from episode {base_n} ({base}).",
    "el primero de los que empatan": "the first of those tied",
    "el de más capítulos": "the one in most episodes",
    "la primera de las que empatan": "the first of those tied",
    "la de más capítulos": "the one in most episodes",
    "sin fuente": "no source",
    "Los capítulos no vienen todos de la misma fuente: {detalle}. El nombre del pack lleva {fuente}.":
        "The episodes do not all come from the same source: {detalle}. The pack name uses {fuente}.",
    "Los capítulos no vienen todos de la misma fuente: {detalle}. Se propone {fuente}, {motivo}; "
    "si no es esa, cámbiala en Source.":
        "The episodes do not all come from the same source: {detalle}. {fuente} is proposed, {motivo}; "
        "if it is not that one, change it in Source.",
    "desconocida": "unknown",
    "Los capítulos no tienen todos la misma resolución: {detalle}. El nombre del pack lleva {resolucion}, {motivo}.":
        "The episodes do not all have the same resolution: {detalle}. The pack name uses {resolucion}, {motivo}.",
    "desconocido": "unknown",
    "Los capítulos no tienen todos el mismo códec de vídeo: {detalle}. El nombre del pack lleva {codec}, {motivo}.":
        "The episodes do not all have the same video codec: {detalle}. The pack name uses {codec}, {motivo}.",
    "Capítulo(s) {n}: {aviso}": "Episode(s) {n}: {aviso}",
    "Capítulo(s) {n}: una pista de audio no tiene idioma (und) y el nombre del pack no la incluye. "
    "Elige su idioma junto al campo Audio: sin él no se puede subir.":
        "Episode(s) {n}: an audio track has no language (und) and the pack name does not include it. "
        "Choose its language next to the Audio field: it cannot be uploaded without it.",
    "Capítulo(s) {n}: una pista de audio no tiene idioma (und). Su nombre dice cuál es, pero con «Renombrar/Ordenar "
    "pistas» en «Ninguno» (Configuración) no se escribe en el archivo, y sin él no se puede subir: cámbialo para que se "
    "ponga.":
        "Episode(s) {n}: an audio track has no language (und). Its name says which one it is, but with “Rename/Sort "
        "tracks” set to “None” (Settings) it is not written to the file, and it cannot be uploaded without it: change "
        "it so that it gets set.",
    "Capítulo {n}: {motivo}": "Episode {n}: {motivo}",
    "Capítulos {n}: {motivo}": "Episodes {n}: {motivo}",
    "castellano ni en el audio ({audio}) ni en los subtítulos ({subtitulos}).":
        "Castilian Spanish in the audio ({audio}) or in the subtitles ({subtitulos}).",
    "sin audio detectado": "no audio detected",
    "sin subtítulos detectados": "no subtitles detected",
    "El capítulo {n} no tiene {motivo}": "Episode {n} has no {motivo}",
    "Los capítulos {n} no tienen {motivo}": "Episodes {n} have no {motivo}",
    "Todos los capítulos tienen idiomas admitidos.": "All the episodes have supported languages.",
    "elegido a mano": "chosen by hand",
    "sin proveedor, elegido a mano": "no provider, chosen by hand",
    "el capítulo {n}": "episode {n}",
    "los capítulos {n}": "episodes {n}",
    "En {capitulos}, el proveedor {codigo} solo aparece en una carpeta de la ruta, no en el nombre del archivo: "
    "esa coincidencia no cuenta.":
        "In {capitulos}, the provider {codigo} only appears in a folder of the path, not in the file name: "
        "that match does not count.",
    "Elígelo en Proveedor si es correcto.": "Choose it in Provider if it is correct.",
    "El pack lleva {codigo} igualmente porque otro capítulo lo trae en el nombre.":
        "The pack uses {codigo} anyway because another episode has it in its name.",
    "Los capítulos vienen de proveedores distintos ({proveedores}): elige uno en Proveedor.":
        "The episodes come from different providers ({proveedores}): choose one in Provider.",
    "detectado en el nombre del archivo del capítulo {n}": "detected in the file name of episode {n}",
    "; lo traen {con} de {total} capítulos y se aplica a todos":
        "; {con} of {total} episodes have it and it is applied to all",
    "sugerido por TMDb (plataformas donde se emite la serie)": "suggested by TMDb (platforms where the series airs)",
    "Temporada no encontrada.": "Season not found.",
    "La temporada no tiene ningún episodio disponible.": "The season has no episode available.",
    "Temporada incompleta: faltan {n} episodio(s) por estar Disponible(s) (capítulo(s) {lista}).":
        "Incomplete season: {n} episode(s) are not Available (episode(s) {lista}).",
    "Temporada incompleta: faltan {n} episodio(s) por estar Disponible(s).":
        "Incomplete season: {n} episode(s) are not Available.",
    "Los capítulos {lista} comparten fichero (varios capítulos en uno): un pack todavía no puede llevar ficheros con "
    "varios capítulos.":
        "Episodes {lista} share a file (several episodes in one): a pack cannot carry multi-episode files yet.",
    "Los episodios de esta temporada no están todos en la misma carpeta, así que no se puede unificar el pack. "
    "Muévelos a una carpeta común.":
        "The episodes of this season are not all in the same folder, so the pack cannot be unified. "
        "Move them to a common folder.",
    "Capítulo {n}: {aviso}": "Episode {n}: {aviso}",
    # web/api/season_pack.py
    "Tracker desconocido: {tracker}.": "Unknown tracker: {tracker}.",
    'sin subtítulos': 'no subtitles',
    'sin grupo': 'no group',
    'Los capítulos no llevan todos los mismos subtítulos: {detalle}. Revisa que no falten en ninguno.': "Not all episodes have the same subtitles: {detalle}. Check that no episode is missing any.",
    'Los capítulos no son todos del mismo grupo: {detalle}. El pack va con el Tag {tag}.': 'Not all episodes are from the same group: {detalle}. The pack goes with the Tag {tag}.',
    'Los capítulos no son todos del mismo grupo: {detalle}. El pack va sin Tag.': 'Not all episodes are from the same group: {detalle}. The pack goes without a Tag.',
}
