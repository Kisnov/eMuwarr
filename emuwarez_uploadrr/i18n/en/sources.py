"""Source detection: the Internal Source Tool's evidence and explanation, and the source assistant's warnings."""

sources: dict[str, str] = {
    # services/source_engine: evidence
    "Un único archivo .mkv/.mp4 no puede representar una imagen completa de disco Blu-ray o DVD.":
        "A single .mkv/.mp4 file cannot represent a full Blu-ray or DVD disc image.",
    "Matroska es el contenedor habitual para cualquier tier de encode/remux; aporta poco por sí solo.":
        "Matroska is the usual container for any encode/remux tier; it says little on its own.",
    "MP4/MOV es el empaquetado nativo de la mayoría de plataformas de streaming.":
        "MP4/MOV is the native packaging of most streaming platforms.",
    "MP4 fragmentado (fMP4) es la forma nativa en que la mayoría de plataformas de streaming sirven vídeo.":
        "Fragmented MP4 (fMP4) is the native way most streaming platforms serve video.",
    "El contenedor lo escribió ffmpeg (Lavf): es lo habitual en una captura o un rip web, y raro en un encode o remux de disco, que suelen salir de mkvmerge o MakeMKV.":
        "The container was written by ffmpeg (Lavf): usual for a capture or a web rip, and rare for a disc encode "
        "or remux, which usually come out of mkvmerge or MakeMKV.",
    "{n} capítulos es típico de una fuente de disco (Blu-ray/DVD conservan su propia estructura de capítulos).":
        "{n} chapters is typical of a disc source (Blu-ray/DVD keep their own chapter structure).",
    "Sin capítulos, más habitual en rips web o de emisión que en fuentes de disco.":
        "No chapters, more usual in web or broadcast rips than in disc sources.",
    "Resolución SD ({w}x{h}) es compatible con DVD/HDTV de definición estándar; incompatible con un BDRemux/MicroHD real.":
        "SD resolution ({w}x{h}) is compatible with standard-definition DVD/HDTV; incompatible with a real "
        "BDRemux/MicroHD.",
    "Resolución UHD ({w}x{h}) descarta fuentes DVD/HDTV de definición estándar.":
        "UHD resolution ({w}x{h}) rules out standard-definition DVD/HDTV sources.",
    "Vídeo entrelazado es mucho más habitual en emisión de TV que en discos o streaming actuales.":
        "Interlaced video is far more common in TV broadcast than on current discs or streaming.",
    "{fps} fps exactos: los discos y la emisión de TV van a 23,976, 25 o 29,97; un valor entero es propio de vídeo capturado o nacido en la web.":
        "Exactly {fps} fps: discs and TV broadcast run at 23.976, 25 or 29.97; a whole number is typical of video "
        "captured from or born on the web.",
    "{label} es propio de masters 4K/premium modernos, incompatible con SD/HDTV/DVD.":
        "{label} is typical of modern 4K/premium masters, incompatible with SD/HDTV/DVD.",
    "MPEG-2 es el códec habitual de DVD y emisión de TV; raro en encodes/rips modernos.":
        "MPEG-2 is the usual codec of DVD and TV broadcast; rare in modern encodes/rips.",
    "VC-1 se usó en algunos masters de Blu-ray; poco habitual en DVD o emisión.":
        "VC-1 was used on some Blu-ray masters; uncommon on DVD or broadcast.",
    "{codec} es un códec moderno de distribución web; prácticamente inexistente en discos físicos o emisión.":
        "{codec} is a modern web distribution codec; practically non-existent on physical discs or broadcast.",
    "El propio encoder x264 marca `bluray_compat=1`: el encode se generó explícitamente para cumplir el estándar Blu-ray.":
        "The x264 encoder itself sets `bluray_compat=1`: the encode was made explicitly to meet the Blu-ray standard.",
    "Bitrate de vídeo normalizado a {bpppf} bits/píxel/frame (en equivalente AVC), comparado contra el rango típico de cada tier a esta resolución y framerate (calibrado con archivos reales), no contra un umbral fijo de Mbps. Los rangos se solapan bastante entre tiers, así que esta señal por sí sola no decide: se combina con el resto.":
        "Video bitrate normalised to {bpppf} bits/pixel/frame (AVC equivalent), compared against each tier's typical "
        "range at this resolution and frame rate (calibrated with real files), not against a fixed Mbps threshold. "
        "The ranges overlap a lot between tiers, so this signal does not decide on its own: it is combined with the "
        "rest.",
    "El vídeo es solo el {share}% del bitrate total, el tamaño del archivo puede estar inflado por el audio, no por un vídeo de bitrate real alto.":
        "The video is only {share}% of the total bitrate; the file size may be inflated by the audio, not by a "
        "genuinely high-bitrate video.",
    "{n} pista(s) de audio sin pérdida (TrueHD/DTS-HD MA/FLAC/PCM) son casi siempre de origen disco, nunca de streaming.":
        "{n} lossless audio track(s) (TrueHD/DTS-HD MA/FLAC/PCM) almost always come from a disc, never from "
        "streaming.",
    "Atmos/DTS:X aparece tanto en discos UHD como en algunos WEB-DL premium, orienta hacia fuentes de gama alta sin decidir entre ellas.":
        "Atmos/DTS:X appears both on UHD discs and on some premium WEB-DLs; it points to high-end sources without "
        "deciding between them.",
    "E-AC-3/DD+ es habitual en streaming, pero también aparece remultiplexado desde disco: señal débil por sí sola.":
        "E-AC-3/DD+ is common in streaming, but it also shows up remuxed from discs: a weak signal on its own.",
    "Audio MPEG/AC-3 simple a resolución SD es compatible con emisión de TV o DVD.":
        "Plain MPEG/AC-3 audio at SD resolution is compatible with TV broadcast or DVD.",
    "{n} idiomas de subtítulos, las plataformas grandes suelen empaquetar muchas regiones en su propio WEB-DL.":
        "{n} subtitle languages; big platforms usually bundle many regions in their own WEB-DL.",
    "Solo 1 idioma de subtítulos, más típico de un disco o una emisión que de un WEB-DL de plataforma grande.":
        "Only 1 subtitle language, more typical of a disc or a broadcast than of a big platform's WEB-DL.",
    "{n} pista(s) PGS (subtítulo de imagen HDMV) son compatibles con un origen Blu-ray, no concluyentes en solitario.":
        "{n} PGS track(s) (HDMV image subtitles) are compatible with a Blu-ray source, not conclusive on their own.",
    "{n} pista(s) VobSub son el formato de subtítulo de imagen propio de DVD.":
        "{n} VobSub track(s): the image subtitle format of DVDs.",
    "Solo subtítulos de texto (sin PGS/VobSub) es más habitual en rips web que en discos.":
        "Text-only subtitles (no PGS/VobSub) are more common in web rips than on discs.",
    "Señales de recodificación evaluadas sobre el propio stream.":
        "Re-encode signals evaluated on the stream itself.",
    "Huella de encoder de mano ({encoder}) detectada: un remux o disco completo genuino no debería llevarla nunca, así que descarta con fuerza que sea un remux real, con independencia de lo cerca que esté el bitrate.":
        "Hand-encoder fingerprint ({encoder}) detected: a genuine remux or full disc should never carry one, so it "
        "strongly rules out a real remux, however close the bitrate is.",
    "Perfil de codificación rápido/de bajo esfuerzo (equivalente a 'veryfast' o más rápido de x264): ninguna plataforma de streaming codifica así para entregar contenido, así que descarta con fuerza que sea un WEB-DL genuino.":
        "Fast/low-effort encoding profile (equivalent to x264's 'veryfast' or faster): no streaming platform encodes "
        "like this to deliver content, so it strongly rules out a genuine WEB-DL.",
    "Redimensionado sin huella de encoder: leve indicio de una captura de pantalla en vez de un rip directo.":
        "Resized with no encoder fingerprint: a slight hint of a screen capture rather than a direct rip.",
    "GOP muestreado corto (~{gop} frames, en torno a 1 s), el límite que impone el estándar Blu-ray y habitual también en emisión de TV.":
        "Short sampled GOP (~{gop} frames, around 1 s), the limit the Blu-ray standard sets and also common in TV "
        "broadcast.",
    "GOP muestreado largo (~{gop} frames o más), que un disco Blu-ray no permite: propio de un re-encode con x264/x265.":
        "Long sampled GOP (~{gop} frames or more), which a Blu-ray disc does not allow: typical of an x264/x265 "
        "re-encode.",
    # services/source_engine: re-encode notes (shown as the evidence's explanation)
    "Encoder de mano detectado ({encoder}){details}, por sí solo no distingue un WEB-DL genuino de un re-encode (varias plataformas de streaming usan x264/x265 internamente, con o sin two-pass)":
        "Hand encoder detected ({encoder}){details}; on its own it does not tell a genuine WEB-DL from a re-encode "
        "(several streaming platforms use x264/x265 internally, with or without two-pass)",
    "Perfil de codificación rápido/de bajo esfuerzo (ref={ref}, subme={subme}, equivalente al preset 'veryfast' o más rápido de x264) — ninguna plataforma de streaming ni disco original codifica así, es propio de un re-encode rápido de grupo/escena.":
        "Fast/low-effort encoding profile (ref={ref}, subme={subme}, equivalent to x264's 'veryfast' preset or "
        "faster) — no streaming platform or original disc encodes like this; it is typical of a quick group/scene "
        "re-encode.",
    "Sin huella de encoder de mano en los metadatos (no concluyente por sí solo)":
        "No hand-encoder fingerprint in the metadata (not conclusive on its own)",
    "Redimensionado sin huella de encoder, señal débil de captura":
        "Resized with no encoder fingerprint, a weak sign of a capture",
    # services/source_engine: the verdict
    "{winner} obtiene la puntuación más alta porque {reasons}.": "{winner} gets the highest score because {reasons}.",
    "{winner} queda primero por descarte: ningún candidato acumula evidencia fuerte, y es el que menos contradicciones estructurales presenta.":
        "{winner} comes first by elimination: no candidate gathers strong evidence, and it is the one with the fewest "
        "structural contradictions.",
    "Supera a {runner_up} principalmente porque {reasons}.": "It beats {runner_up} mainly because {reasons}.",
    "El margen sobre {runner_up} es pequeño ({margin} puntos): la evidencia disponible no distingue con claridad entre ambos.":
        "The margin over {runner_up} is small ({margin} points): the available evidence does not clearly tell the "
        "two apart.",
    "{explanation} (favorece más a {other} que a {winner})": "{explanation} (favours {other} more than {winner})",
    "muestreo al {pct} %": "sampling at {pct} %",
    # services/media_probe.py
    "mediainfo no respondió en {seconds} s": "mediainfo did not respond within {seconds} s",
    "mediainfo falló": "mediainfo failed",
    # services/source_assistant.py
    "el nombre del archivo dice {source}": "the file name says {source}",
    "Radarr/Sonarr dice {source}": "Radarr/Sonarr says {source}",
    "MediaInfo indica": "MediaInfo indicates",
    "El nombre del archivo dice {source}": "The file name says {source}",
    "El Source es {source}": "The Source is {source}",
    "el vídeo lleva los parámetros de {encoder}": "the video carries {encoder}'s parameters",
    "el vídeo lleva los parámetros de un encoder": "the video carries an encoder's parameters",
    "{who}, pero {what}: es un encode, no una copia sin tocar. Cámbialo en Source (BluRay, o MHD si es un MicroHD). No bloquea la subida.":
        "{who}, but {what}: it is an encode, not an untouched copy. Change it in Source (BluRay, or MHD if it is a "
        "MicroHD). It does not block the upload.",
    "MediaInfo (por el bitrate y el audio) sugiere": "MediaInfo (from the bitrate and the audio) suggests",
    "{according} {source}, pero {sides}. Si el bueno es {source}, cámbialo en Source; si no, déjalo como está. No bloquea la subida.":
        "{according} {source}, but {sides}. If {source} is the right one, change it in Source; otherwise leave it "
        "as it is. It does not block the upload.",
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
