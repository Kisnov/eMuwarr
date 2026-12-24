"""services/upload_queue.py, batches.py and upload_folder.py: preparing an upload, the queue and batches. The batch
brake's markers (batches._APP_MARKERS) have to appear in the English too; test_i18n.py checks it."""

queue: dict[str, str] = {
    # batches.py
    "Lote parado: {n} fallos seguidos por «{reason}»": "Batch stopped: {n} failures in a row from “{reason}”",
    "«{title}»": "“{title}”",
    "Lote {batch_id}.": "Batch {batch_id}.",
    "Lote terminado": "Batch finished",
    "{text}. 1 subida no llegó a empezar; «Reintentar fallidas» la relanza.":
        "{text}. 1 upload did not start; “Retry failed” relaunches it.",
    "{text}. {n} subidas no llegaron a empezar; «Reintentar fallidas» las relanza.":
        "{text}. {n} uploads did not start; “Retry failed” relaunches them.",
    "Lote parado": "Batch stopped",
    "Subida cancelada con el resto del lote mientras esperaba turno.":
        "Upload cancelled with the rest of the batch while waiting for its turn.",
    "Fallidas: {titles} y {n} más.": "Failed: {titles} and {n} more.",
    "Fallidas: {titles}.": "Failed: {titles}.",
    "{text}. No llegó a empezar: «Reintentar fallidas» en el lote la relanza.":
        "{text}. It did not start: “Retry failed” on the batch relaunches it.",
    "{n} subida": "{n} upload",
    "{n} subidas": "{n} uploads",
    "{n} completada": "{n} completed",
    "{n} completadas": "{n} completed",
    "{n} fallida": "{n} failed",
    "{n} fallidas": "{n} failed",
    "{n} cancelada": "{n} cancelled",
    "{n} canceladas": "{n} cancelled",
    "No se pudo reintentar.": "Could not retry.",
    "Error inesperado al encolarlo; mira el registro.": "Unexpected error while queueing it; check the log.",
    "No pasó las comprobaciones previas.": "It did not pass the pre-upload checks.",
    "Repetido en el lote.": "Repeated in the batch.",
    "El elemento ya no está en la biblioteca.": "The item is no longer in the library.",
    "Elige sus temporadas.": "Choose its seasons.",
    "No se sube por lotes ({kind}).": "Not uploaded in batches ({kind}).",
    "Su temporada ya va en el lote.": "Its season is already in the batch.",
    "No se pudo encolar.": "Could not queue it.",
    "Un lote lleva entre 1 y {maximum} elementos.": "A batch has between 1 and {maximum} items.",
    # upload_folder.py
    "enlace duro": "hard link",
    "enlace simbólico": "symbolic link",
    "No se pudo preparar {path}: {error}": "Could not prepare {path}: {error}",
    "No se pudieron enlazar los capítulos: {error}": "Could not link the episodes: {error}",
    "No se pudo enlazar en {path}: {error}": "Could not link in {path}: {error}",
    # upload_queue.py
    "«{file}»: no se pudo comprobar el idioma de las pistas ({error}).":
        "“{file}”: the track languages could not be checked ({error}).",
    "Renombrado en la carpeta de subidas: «{name}».": "Renamed in the uploads folder: “{name}”.",
    # The reasons not to edit an original read after "the original …" ("el original {reason}").
    "no se puede escribir en él": "cannot be written to",
    "lo comparten {n} enlaces duros (un torrent que siembra o una subida anterior)":
        "is shared by {n} hard links (a seeding torrent or an earlier upload)",
    "no se puede comprobar el enlace en la carpeta de subidas ({error})":
        "cannot be checked for links in the uploads folder ({error})",
    "se enlaza con un enlace simbólico (la carpeta de subidas está en otro disco), que no cuenta como enlace: puede "
    "sembrarlo un torrent":
        "is linked with a symbolic link (the uploads folder is on another disk), which does not count as a link: a "
        "torrent may be seeding it",
    "lo siembra una subida a través de un enlace simbólico": "is seeded by an upload through a symbolic link",
    "no se pudo mirar si {path} lo siembra con un enlace simbólico ({error})":
        "could not be checked for being seeded from {path} through a symbolic link ({error})",
    "La carpeta de subidas ({root}) es o contiene la ruta permitida {inside}, donde está la biblioteca: sus archivos se "
    "tomarían por enlaces de subida y se renombrarían. Pon UPLOADRR_UPLOADS_DIR en una carpeta propia, p. ej. "
    "/data/uploads/emu.":
        "The uploads folder ({root}) is or contains the allowed path {inside}, where the library is: its files would "
        "be taken for upload links and renamed. Set UPLOADRR_UPLOADS_DIR to a folder of its own, e.g. "
        "/data/uploads/emu.",
    "No se pudo crear la carpeta de subidas: {path}": "Could not create the uploads folder: {path}",
    "No existe el archivo con el que probar: {path}": "The file to test with does not exist: {path}",
    "es un punto de montaje (el disco entero): usa una carpeta propia dentro, p. ej. {path}":
        "it is a mount point (the whole disk): use a folder of its own inside it, e.g. {path}",
    "no existe: créala en el disco que le toca":
        "it does not exist: create it on the disk it belongs to",
    "contiene la biblioteca ({path}): usa una carpeta propia, fuera de las de Radarr y Sonarr":
        "it holds the library ({path}): use a folder of its own, outside Radarr's and Sonarr's",
    "no se puede mirar {path}: su carpeta de subidas no está disponible ahora":
        "can't look at {path}: its uploads folder is not available right now",
    "no se pudo comprobar que no contiene la biblioteca ({error})":
        "could not check that it does not hold the library ({error})",
    "El título del pack no vale como carpeta: «{name}»": "The pack title is not valid as a folder: “{name}”",
    "No hay ficheros que enlazar.": "There are no files to link.",
    "El título del disco no vale como carpeta: «{name}»": "The disc title is not valid as a folder: “{name}”",
    "No hay ficheros del disco (BDMV) en {path}": "There are no disc files (BDMV) in {path}",
    "El disco ya está en {path}: no se puede preparar encima de él":
        "The disc is already in {path}: it cannot be prepared on top of itself",
    "No se pudo leer el disco en {path}: {error}": "Could not read the disc in {path}: {error}",
    "el disco de la carpeta de subidas ya no es el de la biblioteca":
        "the disc in the uploads folder is no longer the library's",
    "No se pudo enlazar el disco en {path}: {error}": "Could not link the disc in {path}: {error}",
    "No existe: {path}": "Does not exist: {path}",
    "Nombre de capítulo no válido: «{name}»": "Invalid episode name: “{name}”",
    "Nombre no válido: «{name}»": "Invalid name: “{name}”",
    "La carpeta de destino no está bajo {root}: {path}": "The target folder is not under {root}: {path}",
    "no se leyeron las pistas": "the tracks were not read",
    "el nombre o el sitio en la carpeta de subidas ha cambiado": "the name or the place in the uploads folder has changed",
    "no quedó apuntado qué pistas se prepararon": "there is no record of which tracks were prepared",
    "no quedó apuntada la huella de los originales con que se preparó":
        "there is no record of the fingerprint of the originals it was prepared with",
    "Se reutiliza la preparación de la subida #{job_id} ({tracker}): «{file}» es el mismo fichero, así que el torrent "
    "tendrá las mismas piezas. Uploadrr reutilizará sus capturas y su torrent si siguen ahí.":
        "The preparation of upload #{job_id} ({tracker}) is reused: “{file}” is the same file, so the torrent will have "
        "the same pieces. Uploadrr will reuse its screenshots and its torrent if they are still there.",
    "{n} capítulo(s)": "{n} episode(s)",
    "el archivo": "the file",
    "el disco": "the disc",
    "es un disco completo": "it is a full disc",
    "El disco ya está en la carpeta de subidas ({path}): la app prepara un disco desde la biblioteca. Déjalo fuera "
    "de {folder} y vuelve a intentarlo.":
        "The disc is already in the uploads folder ({path}): the app prepares a disc from the library. Keep it outside "
        "{folder} and try again.",
    "Comprobando integridad del archivo…": "Checking the file's integrity…",
    "Comprobando configuración y requisitos previos…": "Checking the settings and prerequisites…",
    "Aplicando nomenclatura…": "Applying the naming…",
    "Preparando la subida…": "Preparing the upload…",
    "El elemento ya no existe en la biblioteca.": "The item is no longer in the library.",
    "No se pudo preparar el pack de temporada.": "The season pack could not be prepared.",
    "Una pista de audio no tiene idioma (und). {notice}": "An audio track has no language (und). {notice}",
    "La temporada no tiene ningún episodio disponible.": "The season has no episode available.",
    "Comprobando integridad: capítulo {episode} ({n}/{total})…": "Checking integrity: episode {episode} ({n}/{total})…",
    "No se renombra «{file}»: la subida #{job_id} siembra desde ahí. Se enlaza con otro nombre.":
        "“{file}” is not renamed: upload #{job_id} seeds from there. It is linked under another name.",
    "No se renombra «{file}»: una subida borrada de la lista siembra desde ahí. Se enlaza con otro nombre.":
        "“{file}” is not renamed: an upload deleted from the list seeds from there. It is linked under another "
        "name.",
    "Se conserva el nombre que ya tiene en la carpeta de subidas: «{name}».":
        "The name it already has in the uploads folder is kept: “{name}”.",
    "No se pudo enlazar «{file}» en la carpeta de {tracker}: se siembra desde la de la otra subida.":
        "“{file}” could not be linked in {tracker}'s folder: it seeds from the other upload's.",
    "Nombre en la carpeta de subidas: «{name}», el de la release.":
        "Name in the uploads folder: “{name}”, the release's own.",
    "Nombre en la carpeta de subidas: «{name}», generado en inglés: el encode es tuyo o el nombre de la release no se "
    "sabe o no vale para este contenido.":
        "Name in the uploads folder: “{name}”, made in English: the encode is yours, or the release's name is unknown "
        "or doesn't fit this content.",
    "el título ha cambiado": "the title has changed",
    "No se pudo aplicar la nomenclatura: {reason}": "Could not apply the naming: {reason}",
    "No se pudo leer el MediaInfo del archivo y el nombre sacaría el audio y los subtítulos de Radarr/Sonarr: "
    "reintenta la subida cuando el archivo responda, o edita el nombre a mano.":
        "The file's MediaInfo could not be read and the name would take its audio and subtitles from Radarr/Sonarr: "
        "retry the upload when the file responds, or edit the name by hand.",
    "«{file}»: {text}": "“{file}”: {text}",
    "Ninguno": "None",
    "no es MKV": "not an MKV",
    "no se tocan las pistas: {errors}": "the tracks are not touched: {errors}",
    "no se reordenan las pistas: el original {reason}, y reordenar lo reescribe entero.":
        "the tracks are not reordered: the original {reason}, and reordering rewrites it entirely.",
    "{reason}: se omite {what}.": "{reason}: {what} is skipped.",
    "«{file}»: otra subida está preparando el mismo archivo; se espera a que termine.":
        "“{file}”: another upload is preparing the same file; waiting for it to finish.",
    "«{file}»: sus pistas ya no son las que se vieron al encolar la subida, así que no se aplican los nombres e idiomas elegidos. Abre «Subir» otra vez desde la Biblioteca y revisa «Ver Pistas».":
        "“{file}”: its tracks are no longer the ones seen when the upload was queued, so the chosen names and "
        "languages are not applied. Open “Upload” again from the Library and check “View tracks”.",
    "«{file}»: la subida se encoló sin guardar a qué pista corresponde cada nombre o idioma elegido, así que no se aplican. Abre «Subir» otra vez desde la Biblioteca y revisa «Ver Pistas».":
        "“{file}”: the upload was queued without saving which track each chosen name or language belongs to, so "
        "they are not applied. Open “Upload” again from the Library and check “View tracks”.",
    "no cabe una copia donde ya está el archivo": "a copy does not fit where the file already is",
    "sin copia": "no copy",
    "el original {reason}, y el ajuste «No hacer nunca copias reflink» está activado":
        "the original {reason}, and the “Never make reflink copies” setting is on",
    "sin reflink por el ajuste": "no reflink because of the setting",
    "falló la edición de la copia ({error}) y se borra": "editing the copy failed ({error}) and it is deleted",
    "falló la edición": "editing failed",
    "copia por reflink con {what}": "reflink copy with {what}",
    "la subida anterior ya no existe": "the previous upload no longer exists",
    "la subida anterior no llegó a terminar la preparación de los ficheros":
        "the previous upload did not finish preparing the files",
    "el original de «{name}» ha cambiado desde que se preparó": "the original of “{name}” has changed since it was prepared",
    "faltan ficheros en la carpeta del pack": "files are missing from the pack folder",
    "La biblioteca ya no tiene el release de la subida #{job_id}: ahora es de {now} y se subió el de {before}. "
    "«Subir también a…» solo sube ese mismo fichero; para subir el de ahora, créala como una subida nueva.":
        "The library no longer has the release of upload #{job_id}: it now has {now}'s and the one uploaded was "
        "{before}'s. “Also upload to…” only uploads that same file; to upload the current one, create it as a new "
        "upload.",
    "La biblioteca tiene otro archivo desde la subida #{job_id}. «Subir también a…» solo sube ese mismo fichero; para "
    "subir el de ahora, créala como una subida nueva.":
        "The library has another file since upload #{job_id}. “Also upload to…” only uploads that same file; to upload "
        "the current one, create it as a new upload.",
    "el fichero ya no está en la carpeta de subidas": "the file is no longer in the uploads folder",
    "«{file}» ya está preparado para la subida #{job_id} ({tracker}), pero {reason}: no se rehace para no romper ese "
    "torrent.":
        "“{file}” is already prepared for upload #{job_id} ({tracker}), but {reason}: it is not redone so as not to "
        "break that torrent.",
    "reutilizada": "reused",
    "El job no tiene un elemento de biblioteca asociado.": "The job has no library item.",
    "estado desconocido": "unknown status",
    "Renombrar/Ordenar pistas está en Ninguno: no se tocan las pistas ni el título interno.":
        "Rename/Sort tracks is set to None: neither the tracks nor the internal title are touched.",
    "El archivo está fuera de los allowed_roots configurados: {path}":
        "The file is outside the configured allowed_roots: {path}",
    "«{file}» ya no lo siembra la subida #{job_id}: «Subir también a…» solo reutiliza un fichero que sigue en la "
    "carpeta de subidas.":
        "Upload #{job_id} no longer seeds “{file}”: “Also upload to…” only reuses a file that is still in the uploads "
        "folder.",
    "«{file}» es de la subida #{job_id}, que lo siembra o lo tiene en qBittorrent: no se rehace para no romper ese "
    "torrent. Abre la subida #{job_id} para ver su estado: si ya está en su tracker, no hace falta volver a subirlo.":
        "“{file}” belongs to upload #{job_id}, which seeds it or has it in qBittorrent: it is not redone so as not to "
        "break that torrent. Open upload #{job_id} to see its status: if it is already on its tracker, there is no need "
        "to upload it again.",
    "«{file}» ya existe en la carpeta de subidas y puede estar sembrándose (de una subida que se borró de la lista, por "
    "ejemplo): no se rehace para no romper ese torrent. Si qBittorrent ya no lo siembra, bórralo a mano de {folder} y "
    "vuelve a intentarlo; si lo siembra, no se puede preparar otra subida de este contenido mientras siga ahí.":
        "“{file}” already exists in the uploads folder and may be seeding (from an upload that was deleted from the "
        "list, for example): it is not redone so as not to break that torrent. If qBittorrent no longer seeds it, "
        "delete it by hand from {folder} and try again; if it does, no other upload of this content can be prepared "
        "while it is there.",
    "No se pudo preparar la subida en la carpeta de subidas: {errors}":
        "Could not prepare the upload in the uploads folder: {errors}",
    "No se pudo arrancar la subida: el sistema no admite más hilos. Reinténtala.":
        "Could not start the upload: the system allows no more threads. Retry it.",
    "El torrent ya está en {tracker}: usa «Reenviar a qBittorrent».":
        "The torrent is already on {tracker}: use “Resend to qBittorrent”.",
    "Error posterior a la cancelación: {error}": "Error after the cancellation: {error}",
    "Ruta de Uploadrr no existe: {path}": "Uploadrr path does not exist: {path}",
    "Hay errores en la propuesta de nomenclatura que bloquean la subida.":
        "There are errors in the naming proposal that block the upload.",
    "«{file}»: {reason} Si ya lo elegiste, no se pudo escribir en el archivo preparado: mira el registro de la "
    "preparación.":
        "“{file}”: {reason} If you already chose it, it could not be written to the prepared file: check the "
        "preparation log.",
    "El archivo del capítulo {episode} no es accesible: {path}": "The file of episode {episode} is not accessible: {path}",
    "El archivo del capítulo {episode} está fuera de los allowed_roots configurados: {path}":
        "The file of episode {episode} is outside the configured allowed_roots: {path}",
    "Capítulo {episode}: {reason}": "Episode {episode}: {reason}",
    "sin enlace: ya está en la carpeta de subidas": "no link: it is already in the uploads folder",
    "el original no se ha tocado": "the original was not touched",
    "«{file}»: no se pudieron reordenar/renombrar las pistas: {reason}":
        "“{file}”: the tracks could not be reordered/renamed: {reason}",
    "pistas editadas en el original, que no comparte nadie": "tracks edited in the original, which nobody shares",
    "no se pudo poner el título interno: {error}": "the internal title could not be set: {error}",
    "título interno puesto en el archivo, que no comparte nadie": "internal title set in the file, which nobody shares",
    "sin reflink en este sistema de ficheros ({error})": "no reflink on this file system ({error})",
    "sin reflink": "no reflink",
    "El archivo no es accesible: {path}": "The file is not accessible: {path}",
    "No se pudo aplicar la nomenclatura del pack de temporada: {reason}":
        "Could not apply the naming of the season pack: {reason}",
    "Error aplicando la nomenclatura: {error}": "Error applying the naming: {error}",
    "La subida #{job_id} ya no tiene fichero en la carpeta de subidas: no hay qué subir también.":
        "Upload #{job_id} no longer has a file in the uploads folder: there is nothing to also upload.",
    "No se reutiliza la preparación anterior: {reason}. Se prepara de nuevo.":
        "The previous preparation is not reused: {reason}. It is prepared again.",
    "Preparado para subir: {what} en «{file}» ({methods}).": "Ready to upload: {what} in “{file}” ({methods}).",
    "Se editaron {n} original(es) que no compartía nadie.": "{n} original(s) that nobody shared were edited.",
    "Los originales no se han tocado.": "The originals were not touched.",
    "No se pudo iniciar la subida.": "Could not start the upload.",
    "Error inesperado: {error}": "Unexpected error: {error}",
    "Espera a que termine la subida #{job_id} ({tracker}): las dos usan el mismo fichero preparado.":
        "Waiting for upload #{job_id} ({tracker}) to finish: both use the same prepared file.",
    "Item no encontrado.": "Item not found.",
    "Job original no encontrado.": "Original job not found.",
    "Solo se puede reintentar un job fallido o cancelado.": "Only a failed or cancelled job can be retried.",
    "Solo se puede subir igualmente una subida que falló por duplicado.":
        "Only an upload that failed as a duplicate can be uploaded anyway.",
    "El job original no tiene un elemento de biblioteca asociado.": "The original job has no library item.",
    "Ya se reintentó (subida #{job_id}): reintenta el último intento de la cadena.":
        "It was already retried (upload #{job_id}): retry the latest attempt in the chain.",
    "«{file}» ya está preparado para la subida #{job_id} con el audio en {there}, no en {wanted}, y retocarlo rompería "
    "ese torrent. Elige los mismos idiomas.":
        "“{file}” is already prepared for upload #{job_id} with its audio in {there}, not in {wanted}, and changing it "
        "would break that torrent. Choose the same languages.",
    "{reason} Es el archivo que siembra la subida #{job_id}: no se sube a otro tracker.":
        "{reason} It is the file upload #{job_id} seeds: it is not uploaded to another tracker.",
    "«{file}»: la pista de audio {tracks} no tiene idioma (und) en el archivo que siembra la subida #{job_id}, y "
    "retocarlo rompería ese torrent: no se sube a otro tracker.":
        "“{file}”: audio track {tracks} has no language (und) in the file upload #{job_id} seeds, and changing it "
        "would break that torrent: it is not uploaded to another tracker.",
    "Puedes reintentar la subida.": "You can retry the upload.",
    "Interrumpido al pararse la aplicación. {next}": "Interrupted when the application stopped. {next}",
    "La aplicación se detuvo mientras esta subida estaba en marcha, con su torrent ya en {tracker}. Marcada como "
    "fallida; no se reintenta: usa «Reenviar a qBittorrent» para sembrarla.":
        "The application stopped while this upload was in progress, with its torrent already on {tracker}. Marked as "
        "failed; it is not retried: use “Resend to qBittorrent” to seed it.",
    "La aplicación se detuvo mientras esta subida estaba en marcha. Marcada como fallida para poder reintentarla. "
    "Revisa el archivo antes: pudo quedarse a medio renombrar.":
        "The application stopped while this upload was in progress. Marked as failed so it can be retried. Check the "
        "file first: it may have been left half renamed.",
    "La aplicación se detuvo con esta subida en cola, antes de empezarla. Marcada como fallida para poder reintentarla.":
        "The application stopped with this upload in the queue, before starting it. Marked as failed so it can be "
        "retried.",
    "La aplicación se detuvo con esta subida preparada y antes de lanzar Uploadrr. Marcada como fallida para poder "
    "reintentarla.":
        "The application stopped with this upload prepared and before launching Uploadrr. Marked as failed so it can "
        "be retried.",
    "La aplicación se detuvo durante el reenvío a qBittorrent; queda como fallido.":
        "The application stopped during the resend to qBittorrent; it is left as failed.",
    "MediaInfo no pudo leer el archivo del capítulo {episode} (posible corrupción).":
        "MediaInfo could not read the file of episode {episode} (possible corruption).",
    "mkvtoolnix no pudo leer el archivo del capítulo {episode}: {error}":
        "mkvtoolnix could not read the file of episode {episode}: {error}",
    "los nombres de las pistas": "the track names",
    "el título interno": "the internal title",
    "MediaInfo no pudo leer el fichero (posible corrupción).": "MediaInfo could not read the file (possible corruption).",
    "mkvtoolnix no pudo leer el fichero: {error}": "mkvtoolnix could not read the file: {error}",
    "Error aplicando la nomenclatura del pack de temporada: {error}": "Error applying the naming of the season pack: {error}",
    "Se reutiliza la preparación de la subida #{job_id}: «{file}» ya está lista en la carpeta de subidas.":
        "The preparation of upload #{job_id} is reused: “{file}” is already ready in the uploads folder.",
    "Subida cancelada; se detiene la preparación.": "Upload cancelled; the preparation is being stopped.",
    "La subida cancelada aún está terminando el paso en curso; reintenta en un momento.":
        "The cancelled upload is still finishing the current step; retry in a moment.",
    "Ya hay una subida en curso para este contenido.": "There is already an upload in progress for this content.",
    " Uploadrr no repetirá: {steps}.": " Uploadrr will not repeat: {steps}.",
    "(sin ruta)": "(no path)",
    " y ": " and ",
    "error desconocido": "unknown error",
    "La subida #{job_id} cambió mientras se encolaba: vuelve a intentarlo.":
        "Upload #{job_id} changed while it was being queued: try again.",
    'El torrent ya llegó a {tracker}: comprueba que sigue ahí; si lo han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de subidas, solo si ningún otro torrent los siembra) y borra esta subida de la lista antes de volver a subirlo con «Subir».':
        'The torrent already reached {tracker}: check it is still there; if it was deleted, remove its torrent from qBittorrent (with its data, or its file from the uploads folder, only if no other torrent seeds them) and delete this upload from the list before uploading it again with “Upload”.',
    'La aplicación se detuvo mientras esta subida estaba en marcha, con su torrent ya en {tracker}. Marcada como fallida; no se reintenta: comprueba en {tracker} que el torrent sigue ahí; si lo han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de subidas, solo si ningún otro torrent los siembra) y borra esta subida de la lista antes de volver a subirlo con «Subir».':
        'The application stopped while this upload was in progress, with its torrent already on {tracker}. Marked as failed; it is not retried: check on {tracker} that the torrent is still there; if it was deleted, remove its torrent from qBittorrent (with its data, or its file from the uploads folder, only if no other torrent seeds them) and delete this upload from the list before uploading it again with “Upload”.',
}
