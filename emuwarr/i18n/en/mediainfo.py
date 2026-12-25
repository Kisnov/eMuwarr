"""services/media_info_service.py: the MediaInfo report (row labels, help texts, source bitrate table, unavailable messages)."""

mediainfo: dict[str, str] = {
    "El item no tiene ruta de archivo.": "The item has no file path.",
    "El binario `mediainfo` no está instalado en este entorno.":
        "The `mediainfo` binary is not installed in this environment.",
    "Archivo no accesible desde la app: {path}": "File not accessible from the app: {path}",
    "MediaInfo falló: {error}": "MediaInfo failed: {error}",
    "Resolución": "Resolution",
    "Códec de vídeo": "Video codec",
    "Subtítulos": "Subtitles",
    "{n} pista(s)": "{n} track(s)",
    "MediaInfo: se calcula a través de una tool interna de la aplicación (analiza audio y bitrate del archivo), sin mirar el nombre del archivo. eMuwarez: nombre del archivo → Radarr/Sonarr → tool interna de la aplicación.":
        "MediaInfo: calculated by an internal tool of the app (it analyses the file's audio and bitrate), without "
        "looking at the file name. eMuwarez: file name → Radarr/Sonarr → the app's internal tool.",
}
