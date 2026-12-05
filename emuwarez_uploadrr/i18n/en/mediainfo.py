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
    "Herramienta de Source: no ha podido analizar el archivo; se usa la estimación simple por bitrate.":
        "Source tool: it could not analyse the file; the simple bitrate estimate is used.",
    "Herramienta de Source: análisis parcial (falta {partial}); se repetirá la próxima vez.":
        "Source tool: partial analysis ({partial} missing); it will be repeated next time.",
    "Solo se detecta por el nombre del archivo; no hay heurística de bitrate que lo distinga de un BDRemux/BluRay normal.":
        "Only detected from the file name; there is no bitrate heuristic that tells it apart from a regular "
        "BDRemux/BluRay.",
    "≥ {mbps} Mbps, con audio sin pérdida (DTS-HD MA, TrueHD, PCM…)":
        "≥ {mbps} Mbps, with lossless audio (DTS-HD MA, TrueHD, PCM…)",
    "Bitrate cercano al disco original, prácticamente sin recomprimir.":
        "Bitrate close to the original disc, practically not recompressed.",
    "< {mbps} Mbps, con audio sin pérdida": "< {mbps} Mbps, with lossless audio",
    "Audio sin pérdida pero bitrate menor que un remux: recompresión del disco.":
        "Lossless audio but a lower bitrate than a remux: a recompression of the disc.",
    "Solo se detecta por el nombre del archivo (MicroHD); con audio normal y re-encode es indistinguible de un WEBRip por bitrate.":
        "Only detected from the file name (MicroHD); with normal audio and a re-encode it cannot be told apart from "
        "a WEBRip by bitrate.",
    "≥ {mbps} Mbps con audio con pérdida, o cualquier bitrate si el archivo NO está re-encodeado":
        "≥ {mbps} Mbps with lossy audio, or any bitrate if the file is NOT re-encoded",
    "Si el archivo no está re-encodeado y el bitrate cae aquí, es un WEB-DL confirmado (rip directo de la plataforma).":
        "If the file is not re-encoded and the bitrate falls here, it is a confirmed WEB-DL (a direct rip from the "
        "platform).",
    "≥ {mbps} Mbps con audio con pérdida, con el archivo re-encodeado":
        "≥ {mbps} Mbps with lossy audio, with the file re-encoded",
    "Mismo rango que un WEB-DL re-encodeado, indistinguible por bitrate de un WEB-DL recomprimido o de un MicroHD.":
        "Same range as a re-encoded WEB-DL, impossible to tell apart by bitrate from a recompressed WEB-DL or a "
        "MicroHD.",
    "< {mbps} Mbps con audio con pérdida": "< {mbps} Mbps with lossy audio",
    "Bitrate bajo, típico de una captura de TV o una recompresión agresiva.":
        "Low bitrate, typical of a TV capture or an aggressive recompression.",
}
