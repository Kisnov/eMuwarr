"""Library and Instances texts: syncing, manual folders, renaming in the uploads folder and the instance endpoints."""

library: dict[str, str] = {
    # services/instances.py (also the setup wizard's errors when adding an instance)
    "Tipo de instancia inválido. Usa radarr, sonarr o carpeta.": "Invalid instance type. Use radarr, sonarr or carpeta.",
    "Ya existe una instancia con el nombre '{name}'.": "An instance named '{name}' already exists.",
    "No se pudo conectar con la instancia {tipo}: {error}": "Could not connect to the {tipo} instance: {error}",
    "Guardado, pero la instancia no responde: no se ha podido comprobar que sea el mismo servidor. "
    "Si apunta a otro, sincronizar mezclará elementos.":
        "Saved, but the instance does not respond: it could not be checked that it is the same server. "
        "If it points to another one, syncing will mix items.",
    "Guardada, pero {error}": "Saved, but {error}",
    "No se puede leer la carpeta": "Cannot read the folder",
    "Tipo de instancia no soportado: {tipo}": "Unsupported instance type: {tipo}",
    "Tipo desconocido: {tipo}": "Unknown type: {tipo}",
    # services/library/carpeta.py (manual folders)
    "La ruta de la carpeta debe ser absoluta (empieza por /)": "The folder path must be absolute (start with /)",
    "La carpeta manual no puede ser la carpeta de subidas ({ruta})":
        "The manual folder cannot be the uploads folder ({ruta})",
    "No se puede leer {ruta}: {motivo}": "Cannot read {ruta}: {motivo}",
    "No existe o no se puede leer la carpeta {ruta} dentro del contenedor":
        "The folder {ruta} does not exist or cannot be read inside the container",
    "no se puede escribir en ella, así que al preparar las pistas y el título no se editan en el original":
        "cannot be written to, so preparing does not edit the tracks and the title in the original",
    "está fuera de las rutas permitidas para subir (Ajustes)": "is outside the allowed upload paths (Settings)",
    "La carpeta {avisos}": "The folder {avisos}",
    "1 vídeo en la carpeta": "1 video in the folder",
    "{n} vídeos en la carpeta": "{n} videos in the folder",
    "No existe o no se puede leer la carpeta {ruta}": "The folder {ruta} does not exist or cannot be read",
    "No se ve ningún vídeo en la carpeta «{nombre}» y su biblioteca tiene {n}: no se ha borrado nada, por si el disco "
    "no está montado, y no se suben mientras. Si la has vaciado a propósito, quítalos desde Instancias.":
        "No video can be seen in the folder “{nombre}” and its library has {n}: nothing was deleted, in case the disk "
        "is not mounted, and they are not uploaded meanwhile. If you emptied it on purpose, remove them from Instances.",
    "{n} vídeo(s) de la carpeta «{nombre}» no se ven, quizá porque su disco no está montado o ha cambiado: no se ha "
    "borrado ninguno y no se suben mientras. Si ya no están, quítalos desde Instancias.":
        "{n} video(s) in the folder “{nombre}” can't be seen, perhaps because their disk is not mounted or has changed: "
        "none was deleted and they are not uploaded meanwhile. If they are really gone, remove them from Instances.",
    "Se han quitado los vídeos que confirmaste ({quitados}). Hay otros {n} de la carpeta «{nombre}» que tampoco se "
    "ven, quizá porque su disco no está montado o ha cambiado: esos no se han borrado y no se suben mientras. Si ya no "
    "están, quítalos desde Instancias.":
        "The videos you confirmed were removed ({quitados}). Another {n} in the folder “{nombre}” can't be seen either, "
        "perhaps because their disk is not mounted or has changed: those were not deleted and are not uploaded "
        "meanwhile. If they are really gone, remove them from Instances.",
    "La carpeta «{nombre}» ha cambiado de ruta mientras se sincronizaba: no se ha quitado nada. Vuelve a "
    "sincronizarla.":
        "The folder “{nombre}” was moved to another path while it was syncing: nothing was removed. Sync it again.",
    "Los vídeos retenidos ya no son los que confirmaste quitar: no se ha quitado ninguno de ellos; vuelve a "
    "confirmarlo en Instancias.":
        "The held videos are no longer the ones you confirmed removing: none of them was removed; confirm it "
        "again in Instances.",
    "El elemento {item_id} no es de una carpeta manual": "Item {item_id} is not from a manual folder",
    "Esta ficha es una película: elige una película de TMDb": "This entry is a movie: choose a movie from TMDb",
    "Esta ficha es una serie: elige una serie de TMDb": "This entry is a series: choose a series from TMDb",
    "El id de TMDb es un número": "The TMDb id is a number",
    # services/library/sync.py
    "Sonarr no ha devuelto los capítulos de la serie {nombre}": "Sonarr did not return the episodes of the series {nombre}",
    "Sonarr no ha devuelto todos los archivos de la serie {nombre}":
        "Sonarr did not return all the files of the series {nombre}",
    "{tipo} «{nombre}» ha devuelto 0 {que} y su biblioteca ya tiene elementos: no se borra nada. Si la has vaciado a "
    "propósito, quita la instancia.":
        "{tipo} “{nombre}” returned 0 {que} and its library already has items: nothing is deleted. If you emptied it "
        "on purpose, remove the instance.",
    "{tipo} «{nombre}» ya no lista {n} de los {total} títulos que tenía: no se ha quitado ninguno, por si su respuesta no "
    "era completa. Míralo en {tipo} y, si es correcto, quítalos desde Instancias.":
        "{tipo} “{nombre}” no longer lists {n} of the {total} titles it had: none was removed, in case its answer was "
        "not complete. Check it in {tipo} and, if it is right, remove them from Instances.",
    "películas": "movies",
    "series": "series",
    "{n} serie(s) sin sincronizar, siguen como estaban: {fallos}": "{n} series not synced, left as they were: {fallos}",
    "{instancia}: {imported} importados, {missing} faltantes": "{instancia}: {imported} imported, {missing} missing",
    # services/library/resync.py (the upload's log after renaming)
    "No se encontró la película/serie asociada.": "The linked movie/series was not found.",
    "El elemento no tiene instancia/ID externo de Radarr/Sonarr.": "The item has no Radarr/Sonarr instance/external ID.",
    "Instancia no encontrada.": "Instance not found.",
    "sincronización en marcha": "sync running",
    "carpeta escaneada": "folder scanned",
    "Hay una sincronización de biblioteca en marcha: la carpeta se relee en el próximo escaneo.":
        "A library sync is running: the folder is read again on the next scan.",
    "No se pudo volver a escanear la carpeta: {error}": "Could not scan the folder again: {error}",
    "Carpeta escaneada de nuevo con el fichero preparado.": "Folder scanned again with the prepared file.",
    "No se pudo localizar la instancia de Radarr/Sonarr: {motivo}": "Could not find the Radarr/Sonarr instance: {motivo}",
    "Avisando a {service} para que actualice y escanee la ficha…": "Asking {service} to refresh and scan the entry…",
    "{service} no devolvió un id de comando; no se puede esperar a que termine.":
        "{service} did not return a command id; cannot wait for it to finish.",
    "No se pudo consultar el estado del comando en {service}: {error}":
        "Could not check the command status in {service}: {error}",
    "{service} ha terminado de actualizar y escanear.": "{service} has finished refreshing and scanning.",
    "{service} no pudo completar la actualización (estado: {status}).":
        "{service} could not complete the refresh (status: {status}).",
    "{service} no confirmó haber terminado a tiempo; se continúa de todas formas.":
        "{service} did not confirm it finished in time; continuing anyway.",
    "Sincronizando la ficha con los datos actualizados de {service}…":
        "Syncing the entry with the updated data from {service}…",
    "Ficha sincronizada correctamente.": "Entry synced successfully.",
    "No se pudo sincronizar la ficha: {motivo}": "Could not sync the entry: {motivo}",
    "No se pudo completar la actualización con Radarr/Sonarr tras el renombrado: {error}":
        "Could not complete the Radarr/Sonarr refresh after the rename: {error}",
    # services/instance_watch.py (the "watch instances" task)
    "Desactivado en Configuración": "Disabled in Settings",
    "1 instancia comprobada, {down} sin responder": "1 instance checked, {down} not responding",
    "{n} instancias comprobadas, {down} sin responder": "{n} instances checked, {down} not responding",
    "; sincronizada al volver: {nombres}": "; synced when it came back: {nombres}",
    # services/arr_health.py (instance health, queue and history) and library_verification.py
    "No se pudo consultar la instancia": "Could not query the instance",
    "No se pudo leer la cola": "Could not read the queue",
    "No se pudo leer el historial": "Could not read the history",
    "conexión fallida": "connection failed",
    "tipo desconocido: {tipo}": "unknown type: {tipo}",
    "error al inspeccionar": "error while inspecting",
    # services/filesystem_apply.py (renaming in the uploads folder)
    "Los archivos de la biblioteca no se renombran: conservan el nombre de Radarr/Sonarr y el de eMuwarez lo lleva el "
    "enlace de la carpeta de subidas.":
        "Library files are not renamed: they keep the Radarr/Sonarr name, and the link in the uploads folder carries "
        "the eMuwarez one.",
    "source_path no proporcionado.": "source_path not provided.",
    "El archivo origen no existe: {ruta}": "The source file does not exist: {ruta}",
    "El archivo origen es un symlink. No se permite renombrar symlinks.":
        "The source file is a symlink. Renaming symlinks is not allowed.",
    "El origen no es un archivo regular: {ruta}": "The source is not a regular file: {ruta}",
    "El archivo origen no parece un vídeo ({ext}). Continuando con precaución.":
        "The source file does not look like a video ({ext}). Continuing with caution.",
    "destination_path no proporcionado.": "destination_path not provided.",
    "El destino debe estar en la misma carpeta que el origen.": "The destination must be in the same folder as the source.",
    "El archivo ya tiene la nomenclatura correcta; no hay nada que renombrar.":
        "The file already has the correct naming; there is nothing to rename.",
    "El destino ya existe: {ruta}.": "The destination already exists: {ruta}.",
    "La carpeta del origen no es escribible: {ruta}": "The source folder is not writable: {ruta}",
    "Faltan las rutas de origen o destino.": "The source or destination path is missing.",
    "El destino no puede contener '..': {ruta}": "The destination cannot contain '..': {ruta}",
    "No se pudo resolver la ruta: {error}": "Could not resolve the path: {error}",
    "El archivo ya tiene la nomenclatura correcta.": "The file already has the correct naming.",
    "Plan bloqueado. Ver errors para más detalles.": "Plan blocked. See errors for details.",
    "Dry-run: se renombraría '{origen}' → '{destino}'. No se ha escrito nada.":
        "Dry run: '{origen}' would be renamed → '{destino}'. Nothing was written.",
    "Renombrado bloqueado: {motivo}": "Rename blocked: {motivo}",
    "Renombrado bloqueado: el destino ya existe.": "Rename blocked: the destination already exists.",
    "Archivo renombrado correctamente: '{ruta}'.": "File renamed successfully: '{ruta}'.",
    "Error de sistema: {error}": "System error: {error}",
    "Falló el renombrado: {error}": "The rename failed: {error}",
    # web/api/instances.py
    "Instancia '{nombre}' ({tipo}) creada con ID {id}": "Instance '{nombre}' ({tipo}) created with ID {id}",
    "Instancia no encontrada": "Instance not found",
    "Hay una sincronización de biblioteca en marcha; borra la instancia cuando termine":
        "A library sync is running; delete the instance when it finishes",
    "Instancia '{nombre}' eliminada": "Instance '{nombre}' deleted",
    "Sincronización de biblioteca no soportada para el tipo '{tipo}'.":
        "Library sync is not supported for the type '{tipo}'.",
    "Instancia '{nombre}' sincronizada con errores: {error}": "Instance '{nombre}' synced with errors: {error}",
    "Error en sync: {error}": "Sync error: {error}",
    "ha empezado una sincronización de biblioteca": "a library sync started",
    "{n} esperan a que pongas la clave de TMDb en Configuración para buscarse.":
        "{n} are waiting for a TMDb key in Settings to be searched.",
    "La tarea «Identificar carpetas manuales» sigue en segundo plano con {n} (por su id o buscando el título).":
        "The «Identify manual folders» task carries on in the background with {n} (by their id or by searching the "
        "title).",
    "Carpeta '{nombre}' escaneada: {imported} vídeos, {pendientes} por identificar en TMDb":
        "Folder '{nombre}' scanned: {imported} videos, {pendientes} to identify on TMDb",
    "Instancia '{nombre}' sincronizada: {imported} elementos, {missing} no disponibles":
        "Instance '{nombre}' synced: {imported} items, {missing} not available",
    # web/api/library.py
    "Sincronizada 1 instancia: {imported} elementos, {missing} no disponibles":
        "Synced 1 instance: {imported} items, {missing} not available",
    "Sincronizadas {n} instancias: {imported} elementos, {missing} no disponibles":
        "Synced {n} instances: {imported} items, {missing} not available",
    "Hay una sincronización de biblioteca en marcha: confírmala cuando termine":
        "A library sync is running: confirm it when it finishes",
    "1 ficha confirmada": "1 entry confirmed",
    "{n} fichas confirmadas": "{n} entries confirmed",
    "Ficha de TMDb confirmada": "TMDb entry confirmed",
    "Espera {s}s antes de volver a sincronizar el catálogo": "Wait {s}s before syncing the catalogue again",
    "Item {item_id} no encontrado": "Item {item_id} not found",
    # services/decode_check.py
    "El archivo tiene errores al descodificarse: puede verse o oírse mal en algún punto. Conviene conseguir otra "
    "copia antes de subirlo.":
        "The file has decoding errors: it may look or sound wrong somewhere. Better get another copy before "
        "uploading it.",
    "La descodificación se paró en {at} de {total}: el archivo parece cortado.":
        "Decoding stopped at {at} of {total}: the file looks cut short.",
    "Se ha descodificado entero sin errores.": "It decoded all the way through without errors.",
    "Se ha descodificado sin errores, pero ffmpeg no ha dicho hasta dónde: no se sabe si el archivo está cortado.":
        "It decoded without errors, but ffmpeg did not say how far it got: whether the file is cut short is unknown.",
    "ffmpeg no está instalado.": "ffmpeg is not installed.",
    "No se encuentra el archivo en el disco.": "The file is not on the disk.",
    "Ya se está comprobando otro archivo. Espera a que acabe.": "Another file is being checked. Wait until it ends.",
    "Comprobación cancelada.": "Check cancelled.",
    "No se pudo comprobar el archivo: {error}": "The file could not be checked: {error}",
    "Solo se comprueba el archivo de una película o de un capítulo.": "Only a film's or an episode's file is checked.",
    "Un disco completo no se comprueba así.": "A full disc is not checked this way.",
    # services/intake_folder.py and its endpoints (intake folders)
    "Carpeta manual no encontrada": "Manual folder not found",
    "el catálogo del tracker tiene algo de este título desde que se comprobó":
        "the tracker's catalog has something of this title since it was checked",
    "se cortó antes de encolarlo": "it was cut off before it was queued",
    "Cancelada: la carpeta de entrada cambió de ruta o se borró antes de que empezara.":
        "Cancelled: the intake folder moved to another path or was deleted before it started.",
    "la subida leería otro archivo (una copia preparada o una ruta asignada): súbelo tú":
        "the upload would read another file (a prepared copy or a mapped path): upload it yourself",
    "es de antes de activar la carpeta de entrada: súbelo tú":
        "it dates from before the intake folder was turned on: upload it yourself",
    "no hay forma de saber si ya estaba al activar la carpeta (vacía, ilegible o en otro disco): súbelo tú":
        "there's no telling whether it was already there when the folder was turned on (empty, unreadable or on another "
        "disk): "
        "upload it yourself",
    "ya se subió (o se está subiendo) a ese tracker": "it was already uploaded (or is uploading) to that tracker",
    "Subir sola no pudo preparar una copia independiente para editar las pistas o el título. Revisa los ajustes de reflink o súbelo tú.":
        "Automatic upload could not prepare a separate copy to edit tracks or the title. Check the reflink settings or upload manually.",
    "No se pudo verificar el archivo aprobado en la carpeta de entrada. Revisa el archivo y súbelo tú.":
        "Could not verify the approved intake file. Check the file and upload it manually.",
    "el archivo cambió mientras se comprobaba": "the file changed while it was being checked",
    "Ya se están vigilando las carpetas de entrada": "The intake folders are already being checked",
    "El grupo no puede tener / ni \\ ni pasar de {n} caracteres": "The group can't have / or \\ or be longer than {n} characters",
    "Elige al menos un tracker para la carpeta de entrada": "Choose at least one tracker for the intake folder",
    "Falta identificarlo": "It needs identifying",
    "Hay una sincronización de biblioteca en marcha": "A library sync is running",
    "Hay una sincronización de biblioteca en marcha: actívala cuando termine":
        "A library sync is running: turn it on when it finishes",
    "La carpeta de entrada solo se puede activar en una carpeta manual": "Only a manual folder can be an intake folder",
    "Listo para subir": "Ready to upload",
    "No hay carpetas de entrada": "No intake folders",
    "No se ha subido solo: {motivo}.": "It wasn't uploaded by itself: {motivo}.",
    "No se ha subido solo a {trackers}: {motivo}.": "It wasn't uploaded by itself to {trackers}: {motivo}.",
    "No se puede subir": "Can't be uploaded",
    "Nuevo en una carpeta de entrada": "New in an intake folder",
    "Nuevo en «{carpeta}»: confirma su ficha de TMDb en Biblioteca para poder subirlo.":
        "New in «{carpeta}»: confirm its TMDb entry in Library to be able to upload it.",
    "Nuevo en «{carpeta}»: se ha encolado solo para {trackers} (beta).":
        "New in «{carpeta}»: it was queued by itself for {trackers} (beta).",
    "Nuevo en «{carpeta}»: se puede subir a {trackers}.": "New in «{carpeta}»: it can be uploaded to {trackers}.",
    "Nuevo en «{carpeta}»: {motivo}": "New in «{carpeta}»: {motivo}",
    "Subida encolada": "Upload queued",
    "Ya no está en cola": "No longer queued",
    "Nuevo en «{carpeta}»: se encoló solo, pero esa subida ya no sigue en cola (se canceló o falló).":
        "New in «{carpeta}»: it was queued on its own, but that upload is no longer queued (it was cancelled or failed).",
    "no se pudo preparar el nombre": "the name couldn't be prepared",
    "el nombre tiene avisos (título, fuente o audio)": "the name has warnings (title, source or audio)",
    "falla una comprobación del entorno (qBittorrent, hosts de imágenes o el tracker)":
        "an environment check fails (qBittorrent, image hosts or the tracker)",
    "se identificó con una propuesta de TMDb, no por su id: confírmala tú":
        "it was identified with a TMDb proposal, not by its id: confirm it yourself",
    "tomó la ficha de otra copia con el mismo título y año: confírmala tú":
        "it took the record of another copy with the same title and year: confirm it yourself",
    "tiene avisos en las comprobaciones, falta leer el catálogo del tracker o ya hay algo de este título":
        "it has warnings in its checks, the tracker's catalog hasn't been read, or there is already something of this title",
    "falló al encolarlo (mira el registro)": "queuing it failed (see the log)",
    "es un enlace a un archivo de fuera de la carpeta de entrada: súbelo tú":
        "it's a link to a file outside the intake folder: upload it yourself",
    "no se pudo leer la tabla de montajes para descartar un disco montado dentro: súbelo tú":
        "the mount table couldn't be read to rule out a disk mounted inside: upload it yourself",
    "el archivo no es el que se identificó (otro ocupa su ruta): confirma su ficha tú":
        "the file isn't the one that was identified (another took its path): confirm its record yourself",
    "su nombre lleva un id de otro título que el de su serie: confirma su ficha tú":
        "its name carries an id of another title than its series': confirm its record yourself",
    "la carpeta de entrada necesita volver a tomar su lista inicial: súbelo tú":
        "the intake folder needs a fresh baseline: upload the file manually",
    "la carpeta de entrada cambió de recurso mientras se comprobaba: súbelo tú":
        "the intake folder switched to another share while it was checked: upload it yourself",
    "está en otro disco montado dentro de la carpeta de entrada: súbelo tú":
        "it's on another disk mounted inside the intake folder: upload it yourself",
    "{listos} listos para subir y {encolados} encolados solos; el resto, por revisar.":
        "{listos} ready to upload and {encolados} queued on their own; the rest, to review.",
    "{n} no se han podido subir solos: {motivos}.": "{n} couldn't be uploaded on their own: {motivos}.",
    "{nuevos} nuevos ({listos} listos para subir, {encolados} encolados) en {carpetas} carpetas de entrada":
        "{nuevos} new ({listos} ready to upload, {encolados} queued) in {carpetas} intake folders",
    "{n} nuevos en «{carpeta}»": "{n} new in «{carpeta}»",
}
