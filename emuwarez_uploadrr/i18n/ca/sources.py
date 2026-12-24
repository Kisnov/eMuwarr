"""Catalan texts for this area, mirroring en/sources.py, keyed by the Spanish text."""

sources: dict[str, str] = {
    'mediainfo no respondió en {seconds} s': 'mediainfo no ha respost en {seconds} s',
    'mediainfo falló': 'mediainfo ha fallat',
    'Radarr/Sonarr dice {source}': 'Radarr/Sonarr diu {source}',
    'El nombre del archivo dice {source}': 'El nom del fitxer diu {source}',
    'El Source es {source}': 'El Source és {source}',
    'el vídeo lleva los parámetros de {encoder}': "el vídeo porta els paràmetres d'{encoder}",
    'el vídeo lleva los parámetros de un encoder': "el vídeo porta els paràmetres d'un encoder",
    '{who}, pero {what}: es un encode, no una copia sin tocar. Cámbialo en Source (BluRay, o MHD si es un MicroHD). No bloquea la subida.': '{who}, però {what}: és un encode, no una còpia sense tocar. Canvia-ho a Source (BluRay, o MHD si és un MicroHD). No bloqueja la pujada.',
    'Item no encontrado': 'Element no trobat',
    'Archivo no accesible desde la app: {path}. Los campos técnicos (códec, audio, HDR) se leen con MediaInfo del archivo real; sin acceso al archivo no se puede generar la nomenclatura.': "Fitxer no accessible des de l'app: {path}. Els camps tècnics (còdec, àudio, HDR) es llegeixen amb MediaInfo del fitxer real; sense accés al fitxer no es pot generar la nomenclatura.",
    'El archivo es accesible, pero ni MediaInfo ni mkvtoolnix han podido leerlo (probable corrupción).': 'El fitxer és accessible, però ni MediaInfo ni mkvtoolnix no han pogut llegir-lo (probablement està corromput).',
    'El archivo es accesible, pero MediaInfo no ha podido leerlo.': 'El fitxer és accessible, però MediaInfo no ha pogut llegir-lo.',
    'El archivo es accesible y MediaInfo lo lee correctamente, pero mkvtoolnix no ha podido leerlo (probable corrupción) — hace falta para reordenar/renombrar las pistas.': 'El fitxer és accessible i MediaInfo el llegeix correctament, però mkvtoolnix no ha pogut llegir-lo (probablement està corromput) — cal per reordenar/reanomenar les pistes.',
    'Source estimado por MediaInfo (bitrate y audio): ni el nombre del archivo ni Radarr/Sonarr dieron un source válido. Revísalo.': "Source estimat per MediaInfo (bitrate i àudio): ni el nom del fitxer ni Radarr/Sonarr no han donat un source vàlid. Revisa'l.",
    'TMDb no está configurado: el título no se ha traducido al español; revísalo y ponlo en español manualmente.': "TMDb no està configurat: el títol no s'ha traduït al castellà; revisa'l i posa'l en castellà manualment.",
    'Sin ID de TMDb: no se ha podido traducir el título al español; revísalo manualmente.': "Sense ID de TMDb: no s'ha pogut traduir el títol al castellà; revisa'l manualment.",
}
