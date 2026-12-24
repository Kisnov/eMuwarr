"""The source assistant's warnings, and those of the readers it relies on."""

sources: dict[str, str] = {
    # services/media_probe.py
    "mediainfo no respondió en {seconds} s": "mediainfo did not respond within {seconds} s",
    "mediainfo falló": "mediainfo failed",
    # services/source_assistant.py
    "Radarr/Sonarr dice {source}": "Radarr/Sonarr says {source}",
    "El nombre del archivo dice {source}": "The file name says {source}",
    "El Source es {source}": "The Source is {source}",
    "el vídeo lleva los parámetros de {encoder}": "the video carries {encoder}'s parameters",
    "el vídeo lleva los parámetros de un encoder": "the video carries an encoder's parameters",
    "{who}, pero {what}: es un encode, no una copia sin tocar. Cámbialo en Source (BluRay, o MHD si es un MicroHD). No bloquea la subida.":
        "{who}, but {what}: it is an encode, not an untouched copy. Change it in Source (BluRay, or MHD if it is a "
        "MicroHD). It does not block the upload.",
    "Item no encontrado": "Item not found",
    "Archivo no accesible desde la app: {path}. Los campos técnicos (códec, audio, HDR) se leen con MediaInfo del archivo real; sin acceso al archivo no se puede generar la nomenclatura.":
        "File not accessible from the app: {path}. The technical fields (codec, audio, HDR) are read with MediaInfo "
        "from the real file; without access to the file the naming cannot be generated.",
    "El archivo es accesible, pero ni MediaInfo ni mkvtoolnix han podido leerlo (probable corrupción).":
        "The file is accessible, but neither MediaInfo nor mkvtoolnix was able to read it (probably corrupt).",
    "El archivo es accesible, pero MediaInfo no ha podido leerlo.":
        "The file is accessible, but MediaInfo was unable to read it.",
    "El archivo es accesible y MediaInfo lo lee correctamente, pero mkvtoolnix no ha podido leerlo (probable corrupción) — hace falta para reordenar/renombrar las pistas.":
        "The file is accessible and MediaInfo reads it fine, but mkvtoolnix was unable to read it (probably "
        "corrupt) — it is needed to reorder/rename the tracks.",
    "Source estimado por MediaInfo (bitrate y audio): ni el nombre del archivo ni Radarr/Sonarr dieron un source válido. Revísalo.":
        "Source estimated by MediaInfo (bitrate and audio): neither the file name nor Radarr/Sonarr gave a valid "
        "source. Check it.",
    # services/tmdb_titles.py
    "TMDb no está configurado: el título no se ha traducido al español; revísalo y ponlo en español manualmente.":
        "TMDb is not configured: the title has not been translated into Spanish; check it and set it in Spanish "
        "by hand.",
    "Sin ID de TMDb: no se ha podido traducir el título al español; revísalo manualmente.":
        "No TMDb ID: the title could not be translated into Spanish; check it by hand.",
}
