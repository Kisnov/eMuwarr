"""services/upload_execution, uploadrr_events, upload_steps and upload_result_parser: running an upload (its log,
errors, notifications and steps). «eMuwarez» stays where the Spanish has it (for_tracker swaps in the upload's
tracker) and so do Uploadrr's English fragments in brackets (the batch brake looks for them)."""

uploads: dict[str, str] = {
    # uploadrr_events: why qBittorrent didn't take the torrent, and what Uploadrr's result means.
    "credenciales incorrectas": "wrong credentials",
    "el torrent ya estaba en qBittorrent": "the torrent was already in qBittorrent",
    "qBittorrent no aceptó el torrent": "qBittorrent did not accept the torrent",
    "no se pudo dejar el torrent parado": "the torrent could not be left stopped",
    "no se pudo arrancar el torrent": "the torrent could not be started",
    "Uploadrr no pudo confirmar que se añadiera": "Uploadrr could not confirm it was added",
    "no hay nada que sembrar": "there is nothing to seed",
    "no se pudo descargar el .torrent firmado desde eMuwarez": "the signed .torrent could not be downloaded from eMuwarez",
    "eMuwarez no enseña el torrent: estará pendiente de moderación (o lo han retirado)":
        "eMuwarez does not show the torrent: it is probably pending moderation (or it was removed)",
    "Uploadrr no tiene cliente de torrents configurado": "Uploadrr has no torrent client configured",
    "el cliente de Uploadrr no es qBittorrent": "Uploadrr's client is not qBittorrent",
    "el cliente de torrents no está soportado": "the torrent client is not supported",
    "Uploadrr no tiene ese tracker configurado": "Uploadrr does not have that tracker configured",
    "el .torrent de eMuwarez no coincide con los ficheros": "the eMuwarez .torrent does not match the files",
    "error al hablar con qBittorrent": "error talking to qBittorrent",
    "qBittorrent no encuentra los ficheros": "qBittorrent cannot find the files",
    "qBittorrent da error al leer los ficheros": "qBittorrent fails to read the files",
    "Ya hay un torrent igual en eMuwarez (Potential duplicate on EMU)":
        "There is already a matching torrent on eMuwarez (Potential duplicate on EMU)",
    "No se pudo buscar duplicados en eMuwarez (Dupe search failed on EMU)":
        "Could not search for duplicates on eMuwarez (Dupe search failed on EMU)",
    "eMuwarez rechazó la subida": "eMuwarez rejected the upload",
    "eMuwarez no ha respondido: estará caído o inaccesible, prueba más tarde":
        "eMuwarez did not respond: it is probably down or unreachable, try again later",
    "No se encontró en TMDb (TMDb ID not found)": "Not found on TMDb (TMDb ID not found)",
    "No hay ningún vídeo en la ruta preparada": "There is no video in the prepared path",
    "No se pudo añadir el torrent a qBittorrent": "Could not add the torrent to qBittorrent",
    "Error inesperado de Uploadrr": "Unexpected Uploadrr error",
    "Grupo vetado en eMuwarez (Banned group on EMU)": "Group banned on eMuwarez (Banned group on EMU)",
    "Contenido vetado en eMuwarez (Banned content on EMU)": "Content banned on eMuwarez (Banned content on EMU)",
    "Uploadrr no reconoce el tracker": "Uploadrr does not recognise the tracker",
    "Uploadrr no pasó las comprobaciones previas": "Uploadrr did not pass its pre-upload checks",
    "Uploadrr canceló la subida": "Uploadrr cancelled the upload",
    "El .torrent que había en el tmp de Uploadrr es de otra versión del fichero":
        "The .torrent in Uploadrr's tmp folder is from another version of the file",
    "Uploadrr no pudo limpiar su carpeta tmp": "Uploadrr could not clean its tmp folder",
    "Falló la preparación de la subida en Uploadrr": "Uploadrr failed to prepare the upload",
    "Uploadrr rechazó los argumentos de la subida": "Uploadrr rejected the upload's arguments",
    "Uploadrr salió con error sin explicar por qué": "Uploadrr exited with an error without saying why",
    "Uploadrr no recibió ninguna ruta que subir": "Uploadrr received no path to upload",
    "Uploadrr no tiene ningún tracker válido": "Uploadrr has no valid tracker",
    "Uploadrr no encuentra su config.yaml": "Uploadrr cannot find its config.yaml",
    "El config.yaml de Uploadrr no es válido": "Uploadrr's config.yaml is not valid",
    "El bloque SIGNATURES de config.yaml debe estar en varias líneas para aplicar la firma por destino":
        "Write the SIGNATURES block in config.yaml on separate lines to use per-tracker signatures",
    "Uploadrr fue interrumpido": "Uploadrr was interrupted",
    "eMuwarez no tiene el tipo de esta copia (Unknown type on EMU)":
        "eMuwarez does not have this copy's type (Unknown type on EMU)",
    "No se pudo conseguir el torrent de la otra subida (ni de qBittorrent ni de los otros trackers) para hacer el de "
    "esta con las mismas piezas":
        "Could not get the other upload's torrent (neither from qBittorrent nor from the other trackers) to make this "
        "one's with the same pieces",
    "El torrent del otro tracker no coincide con el fichero de la carpeta de subidas: no se sube para no crear un "
    "torrent que no se pueda sembrar junto al otro":
        "The other tracker's torrent does not match the file in the uploads folder: it is not uploaded, so as not to "
        "create a torrent that cannot be seeded alongside the other one",
    " El torrent sí llegó a subirse a {name}.": " The torrent did reach {name}.",
    "Uploadrr terminó con el resultado «{code}»": "Uploadrr finished with the result “{code}”",
    "Uploadrr terminó con {output} sin dar un resultado: no se sabe si la subida llegó a hacerse.":
        "Uploadrr finished with {output} without giving a result: it is unknown whether the upload went through.",
    "Uploadrr murió a mitad de la subida ({output}) sin dar un resultado.":
        "Uploadrr died in the middle of the upload ({output}) without giving a result.",
    "Uploadrr dijo que la subida fue bien, pero salió con {output}: se da por fallida.":
        "Uploadrr said the upload went well, but exited with {output}: it counts as failed.",
    # upload_result_parser
    "Pack de temporada posiblemente incompleto (temporada {season})": "Season pack possibly incomplete (season {season})",
    ": falta el episodio {episode}": ": episode {episode} is missing",
    ": faltan los episodios {episodes} y {last}": ": episodes {episodes} and {last} are missing",
    "el año": "the year",
    "la resolución": "the resolution",
    "la temporada (S01)": "the season (S01)",
    "el capítulo (S01E01)": "the episode (S01E01)",
    "En el nombre subido no se reconoce: {fields}. Revísalo en el tracker.":
        "Not recognised in the uploaded name: {fields}. Check it on the tracker.",
    "Capturas en la descripción: {n}, y el tracker pide {min} como mínimo. Añade las que faltan en su ficha.":
        "Screenshots in the description: {n}, and the tracker asks for at least {min}. Add the missing ones on its page.",
    "Capturas añadidas por Uploadrr: {n}, y el tracker admite {max} como máximo. Quita las que sobran en su ficha.":
        "Screenshots added by Uploadrr: {n}, and the tracker takes {max} at most. Remove the extra ones on its page.",
    # upload_steps
    "Comprobar y poner el nombre": "Check and set the name",
    "Preparar los ficheros": "Prepare the files",
    "Verificar antes de subir": "Verify before uploading",
    "Subir con Uploadrr": "Upload with Uploadrr",
    "Capturas": "Screenshots",
    "Torrent": "Torrent",
    "Subida a eMuwarez": "Upload to eMuwarez",
    "Subida a {tracker}": "Upload to {tracker}",
    # upload_execution: the run itself
    "Capturas: se pasan a Uploadrr las {n} que la subida #{job_id} dejó alojadas (su carpeta temporal ya no estaba), "
    "para no volver a hacerlas ni a subirlas.":
        "Screenshots: Uploadrr is given the {n} that upload #{job_id} left hosted (its temporary folder was gone), so "
        "they are not taken or uploaded again.",
    "Capturas: {n} de la preparación anterior ya no cargan; Uploadrr las vuelve a subir.":
        "Screenshots: {n} from the earlier preparation no longer load; Uploadrr uploads them again.",
    "No se pudieron quitar de la preparación anterior las capturas que ya no cargan ({error}). No se lanza "
    "Uploadrr, para no publicar enlaces rotos: reinténtalo.":
        "The screenshots that no longer load couldn't be removed from the earlier preparation ({error}). Uploadrr "
        "isn't launched, so no broken links get published: try again.",
    "Otra subida está usando la carpeta temporal de este archivo y en ella hay capturas que ya no cargan. No "
    "se lanza Uploadrr, para no publicar enlaces rotos: reinténtalo cuando termine.":
        "Another upload is using this file's temporary folder, and it holds screenshots that no longer load. "
        "Uploadrr isn't launched, so no broken links get published: try again once it finishes.",
    "No se pudo comprobar qué capturas de la preparación anterior ya no cargan ({error}). No se lanza "
    "Uploadrr, para no publicar enlaces rotos: reinténtalo.":
        "Couldn't check which screenshots of the earlier preparation no longer load ({error}). Uploadrr isn't "
        "launched, so no broken links get published: try again.",
    "Retry del job {job_id} (intento {n}).": "Retry of job {job_id} (attempt {n}).",
    "Job marcado como cancelado.": "Job marked as cancelled.",
    "Subida eliminada.": "Upload deleted.",
    "Subida eliminada, con sus {n} reintento(s).": "Upload deleted, with its {n} retry(ies).",
    "Job {job_id} no encontrado.": "Job {job_id} not found.",
    "Solo se puede reintentar un job en estado failed/cancelled. Estado actual: {status}":
        "Only a failed/cancelled job can be retried. Current status: {status}",
    "Dry-run: no se ha creado ni ejecutado ningún job nuevo.": "Dry run: no new job was created or run.",
    "Se requiere start=true para reintentar.": "start=true is required to retry.",
    'Se requiere confirmación exacta: "{token}".': 'Exact confirmation required: "{token}".',
    "Ya hay una subida en curso para este contenido (job {job_id}).":
        "There is already an upload in progress for this content (job {job_id}).",
    "No consta con qué archivo se preparó esta subida: vuelve a crearla.":
        "There is no record of which file this upload was prepared with: create it again.",
    "Subida cancelada mientras esperaba turno en la cola.": "Upload cancelled while waiting for its turn in the queue.",
    "Subida cancelada.": "Upload cancelled.",
    "Subida cancelada mientras esperaba turno; no se lanza.": "Upload cancelled while waiting for its turn; not launched.",
    "Subida automática cancelada mientras se preparaba.": "Automatic upload cancelled while it was being prepared.",
    "Cancelación solicitada durante la preparación. Si el proceso sigue vivo, terminará el paso en curso y se "
    "detendrá; si ya no existe, el job queda cancelado y se puede reintentar.":
        "Cancellation requested during preparation. If the process is still alive, it will finish the current step "
        "and stop; if it no longer exists, the job is left cancelled and can be retried.",
    "Subida cancelada. Se detendrá al terminar el paso en curso.":
        "Upload cancelled. It will stop when the current step finishes.",
    "El job no está en ejecución (status={status}). No hay proceso que cancelar.":
        "The job is not running (status={status}). There is no process to cancel.",
    "Se está enviando a {name}: se espera su respuesta antes de parar.":
        "It is being sent to {name}: waiting for its answer before stopping.",
    "Job cancelado. Señal enviada al proceso.": "Job cancelled. Signal sent to the process.",
    "Job cancelado. El proceso puede no estar activo.": "Job cancelled. The process may not be running.",
    "Confirmación requerida: {token}": "Confirmation required: {token}",
    "Solo se pueden borrar subidas terminadas: completadas, canceladas o fallidas (status={status}).":
        "Only finished uploads can be deleted: completed, cancelled or failed (status={status}).",
    "La subida aún está terminando el paso en curso; bórrala en un momento.":
        "The upload is still finishing the current step; delete it in a moment.",
    "Se está reenviando a qBittorrent; espera a que termine para borrarla.":
        "It is being resent to qBittorrent; wait for it to finish before deleting it.",
    "La subida ha cambiado mientras se borraba; vuelve a intentarlo.":
        "The upload changed while it was being deleted; try again.",
    " Se conserva la subida #{job_id}, que llegó a su tracker.": " Upload #{job_id} is kept, as it reached its tracker.",
    " Se conservan {n} subidas que llegaron a su tracker.": " {n} uploads that reached their tracker are kept.",
    "SIGTERM enviado al grupo del proceso {pid}.": "SIGTERM sent to the process group {pid}.",
    "No se señala el PID {pid}: no se puede comprobar que siga siendo el Uploadrr de este job.":
        "PID {pid} is not signalled: it cannot be confirmed it is still this job's Uploadrr.",
    "No se pudo enviar SIGTERM al PID {pid}: {error}": "Could not send SIGTERM to PID {pid}: {error}",
    "qBittorrent: torrent añadido correctamente.": "qBittorrent: torrent added successfully.",
    'qBittorrent: no se añadió ningún torrent porque no se pudo descargar el .torrent firmado desde eMuwarez justo '
    'después de subir (ver la línea "Torrent upload succeeded, but failed to..." más arriba). La subida a eMuwarez sí '
    'se completó.':
        'qBittorrent: no torrent was added because the signed .torrent could not be downloaded from eMuwarez right '
        'after uploading (see the line "Torrent upload succeeded, but failed to..." above). The upload to eMuwarez did '
        'complete.',
    "qBittorrent: no se pudo añadir el torrent (credenciales incorrectas). Revisa la configuración de qBittorrent en "
    "Ajustes.":
        "qBittorrent: the torrent could not be added (wrong credentials). Check the qBittorrent settings in Settings.",
    "qBittorrent: el torrent ya estaba (de un intento anterior de esta subida); no se ha vuelto a añadir.":
        "qBittorrent: the torrent was already there (from an earlier attempt of this upload); it was not added again.",
    "qBittorrent: el torrent está añadido, pero qBittorrent no encuentra los ficheros{en}. qBittorrent tiene que ver "
    "la carpeta de subidas en la misma ruta que eMuwarr; cuando lo corrijas, fuerza una comprobación del torrent en "
    "qBittorrent.":
        "qBittorrent: the torrent is added, but qBittorrent cannot find the files{en}. qBittorrent has to see the "
        "uploads folder at the same path as eMuwarr; once you fix it, force a recheck of the torrent in qBittorrent.",
    "qBittorrent: el torrent está añadido, pero qBittorrent da error al leer los ficheros{en} (¿permisos?). Revísalo "
    "en qBittorrent y fuerza una comprobación del torrent.":
        "qBittorrent: the torrent is added, but qBittorrent fails to read the files{en} (permissions?). Check it in "
        "qBittorrent and force a recheck of the torrent.",
    "qBittorrent: no se añadió el torrent porque eMuwarez no lo enseña: estará pendiente de moderación (o lo han "
    "retirado). Si está pendiente, vuelve a reenviarlo cuando lo aprueben.":
        "qBittorrent: the torrent was not added because eMuwarez does not show it: it is probably pending moderation "
        "(or it was removed). If it is pending, resend it once it is approved.",
    "qBittorrent: no se añadió el torrent porque no se pudo descargar de eMuwarez el .torrent firmado o guardarlo.":
        "qBittorrent: the torrent was not added because the signed .torrent could not be downloaded from eMuwarez or "
        "saved.",
    "qBittorrent ya tiene este torrent y no se ha tocado. Si se quedó parado en un reenvío anterior, arráncalo en "
    "qBittorrent si está completo, o quítalo de qBittorrent (sin borrar los ficheros) y vuelve a reenviar.":
        "qBittorrent already has this torrent and it was left alone. If an earlier resend left it stopped, start it in "
        "qBittorrent if it is complete, or remove it from qBittorrent (without deleting the files) and resend again.",
    "qBittorrent no ha arrancado el torrent: no estaba completo, la comprobación no terminó a tiempo o desapareció de "
    "qBittorrent mientras se comprobaba. Si sigue en qBittorrent, está parado para no descargar encima de los "
    "ficheros: revísalos y quítalo de qBittorrent (sin borrar los ficheros) antes de volver a reenviar.":
        "qBittorrent did not start the torrent: it was not complete, the check did not finish in time, or it disappeared "
        "from qBittorrent during the check. If it is still in qBittorrent, it is stopped so nothing is downloaded over "
        "the files: check them and remove it from qBittorrent (without deleting the files) before resending again.",
    "qBittorrent: falló al añadir el torrent ({reason}). Revisa qBittorrent.":
        "qBittorrent: adding the torrent failed ({reason}). Check qBittorrent.",
    "La subida #{job_id} ({tracker}) del mismo contenido está en marcha y usa el mismo fichero; reenvía cuando termine.":
        "Upload #{job_id} ({tracker}) of the same content is running and uses the same file; resend when it finishes.",
    "La subida #{job_id} del mismo contenido se está reenviando a qBittorrent; empieza cuando termine.":
        "Upload #{job_id} of the same content is being resent to qBittorrent; start it when that finishes.",
    "La subida #{job_id} del mismo contenido se está reenviando a qBittorrent; reinténtala cuando termine.":
        "Upload #{job_id} of the same content is being resent to qBittorrent; retry it when that finishes.",
    "La subida #{job_id} ya está esperando plaza.":
        "Upload #{job_id} is already waiting for a slot.",
    "No se pudo arrancar el reenvío: el sistema no admite más hilos. Inténtalo de nuevo.":
        "The resend could not start: the system cannot take more threads. Try again.",
    "qBittorrent: falló al añadir o etiquetar el torrent ({reason}). Revisa qBittorrent. {done}":
        "qBittorrent: adding or tagging the torrent failed ({reason}). Check qBittorrent. {done}",
    "La subida a {name} sí se completó.": "The upload to {name} did complete.",
    "Se cortó mientras se enviaba a {name}: puede haberse subido; compruébalo en {name} antes de reintentar (una "
    "subida pendiente de moderación no sale en la búsqueda).":
        "It was cut off while being sent to {name}: it may have been uploaded; check on {name} before retrying (an "
        "upload pending moderation does not show up in search).",
    "Se cortó mientras se enviaba a {name}: puede haberse subido; compruébalo en {name} antes de volver a subirlo "
    "(una subida pendiente de moderación no sale en la búsqueda).":
        "It was cut off while being sent to {name}: it may have been uploaded; check on {name} before uploading it "
        "again (an upload pending moderation does not show up in search).",
    "La última subida a {name} ya subió su torrent aunque no terminó: usa «Reenviar a qBittorrent» en ella en vez "
    "de volver a subirlo.":
        "The last upload to {name} already uploaded its torrent even though it did not finish: use “Resend to "
        "qBittorrent” on it instead of uploading it again.",
    "El torrent de esta subida ya está en {name}: no se reintenta. Usa «Reenviar a qBittorrent» para sembrarlo.":
        "This upload's torrent is already on {name}: it is not retried. Use “Resend to qBittorrent” to seed it.",
    "La última subida a {name} ya subió su torrent aunque no terminó. Comprueba en {name} que el torrent está; si "
    "lo han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de subidas, solo si ningún otro torrent los siembra) y borra esa subida de la lista antes de volver a subirlo con «Subir».":
        "The last upload to {name} already uploaded its torrent even though it did not finish. Check on {name} that "
        "the torrent is there; if it was deleted, remove its torrent from qBittorrent (with its data, or its file from the uploads folder, only if no other torrent seeds them) and delete that upload from the list before uploading it again with “Upload”.",
    "El torrent de esta subida ya llegó a {name}: no se reintenta. Comprueba en {name} que el torrent está; si lo "
    "han borrado, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de subidas, solo si ningún otro torrent los siembra) y borra esta subida de la lista antes de volver a subirlo con «Subir».":
        "This upload's torrent already reached {name}: it is not retried. Check on {name} that the torrent is there; "
        "if it was deleted, remove its torrent from qBittorrent (with its data, or its file from the uploads folder, only if no other torrent seeds them) and delete this upload from the list before uploading it again with “Upload”.",
    "motivo «{reason}»": "reason “{reason}”",
    " en «{path}»": " in “{path}”",
    "Esperando turno para empezar la subida real: {active} en curso, límite {limit}.":
        "Waiting for a turn to start the actual upload: {active} in progress, limit {limit}.",
    "No se pudo preparar el config.yaml de Uploadrr ({error}). No se lanza la subida: con el config sin preparar "
    "fallaría.":
        "Could not prepare Uploadrr's config.yaml ({error}). The upload is not launched: without the prepared config "
        "it would fail.",
    "El Uploadrr de {path} es anterior a esta versión de eMuwarr: no admite el config por subida (--config). No se "
    "lanza: actualízalo o deja la ruta de Uploadrr que trae la imagen.":
        "The Uploadrr at {path} is older than this version of eMuwarr: it does not support a per-upload config "
        "(--config). Not launched: update it or keep the Uploadrr path the image comes with.",
    "El Uploadrr de {path} no es de esta versión de eMuwarr: no trata los ficheros de tracker (data/trackers) como "
    "ella. No se lanza: actualízalo o deja la ruta de Uploadrr que trae la imagen.":
        "The Uploadrr at {path} is not from this version of eMuwarr: it does not handle the tracker files "
        "(data/trackers) the way this one does. Not launched: update it or keep the Uploadrr path the image comes with.",
    "No se pudieron preparar los ficheros de tracker de la subida ({error}). No se lanza: Uploadrr no tendría los que "
    "leyó eMuwarr.":
        "Could not prepare the upload's tracker files ({error}). Not launched: Uploadrr would not have the ones "
        "eMuwarr read.",
    "Config de Uploadrr preparado para esta subida (DEFAULT.tmdb / TRACKERS.{tracker}.api_key / SCREENS.img_hosts / "
    "TORRENT_CLIENTS.qbit).":
        "Uploadrr config prepared for this upload (DEFAULT.tmdb / TRACKERS.{tracker}.api_key / SCREENS.img_hosts / "
        "TORRENT_CLIENTS.qbit).",
    "config.yaml no encontrado en {path}; no se prepara el config de la subida.":
        "config.yaml not found at {path}; the upload's config is not prepared.",
    "No hay ningún proveedor de imágenes en Configuración. No se lanza la subida: añade uno y reinténtala.":
        "There is no image provider in Settings. The upload is not launched: add one and retry it.",
    "Sin tmdb.api_key/emu.api_key configuradas; config.yaml no se modifica.":
        "No tmdb.api_key/emu.api_key configured; config.yaml is not changed.",
    "No se pudo preparar la descripción de la subida ({error}). No se lanza: saldría sin ella.":
        "Could not prepare the upload's description ({error}). Not launched: it would go out without one.",
    "El job ya está en ejecución (status={status}).": "The job is already running (status={status}).",
    "No hay ruta de archivo registrada en el job.": "The job has no file path recorded.",
    "La biblioteca tiene otro archivo desde que se preparó esta subida: vuelve a crearla.":
        "The library has another file since this upload was prepared: create it again.",
    "Ruta de Uploadrr no configurada (uploadrr.path).": "Uploadrr path not configured (uploadrr.path).",
    "API key de {tracker} no configurada.": "{tracker} API key not configured.",
    "API key de TMDb no configurada.": "TMDb API key not configured.",
    "El job ya está completado. Crea un nuevo preflight para reintentar.":
        "The job is already completed. Create a new preflight to retry.",
    "El archivo no existe en disco: {path}": "The file does not exist on disk: {path}",
    "Script de Uploadrr no encontrado: {script}": "Uploadrr script not found: {script}",
    "Nomenclatura no aplicada: se usaría el archivo original.": "Naming not applied: the original file would be used.",
    "El job está en estado {status}. Crea un nuevo preflight.": "The job is in status {status}. Create a new preflight.",
    "El archivo es un symlink y no puede usarse: {path}": "The file is a symlink and cannot be used: {path}",
    "El job fue cancelado. Crea un nuevo preflight para reintentar.": "The job was cancelled. Create a new preflight to retry.",
    "El job no está listo (status={status}). Solo se puede iniciar desde 'ready'.":
        "The job is not ready (status={status}). It can only be started from 'ready'.",
    "La ruta no es un archivo regular: {path}": "The path is not a regular file: {path}",
    "Iniciando proceso Uploadrr…": "Starting the Uploadrr process…",
    "Proceso cancelado por timeout ({seconds}s).": "Process cancelled by timeout ({seconds}s).",
    "Ejecutable no encontrado: {error}": "Executable not found: {error}",
    "Subida cancelada antes de lanzar Uploadrr; no se lanza.": "Upload cancelled before launching Uploadrr; not launched.",
    "Sin buscar duplicados en {tracker} (-sdc): lo pidió el usuario con «Subir igualmente».":
        "Without searching for duplicates on {tracker} (-sdc): the user asked for it with “Upload anyway”.",
    "No se puede preparar el fichero de eventos de Uploadrr; el resultado se decide por su texto.":
        "Uploadrr's events file cannot be prepared; the result is decided from its text.",
    "Subida cancelada al arrancar; se detiene Uploadrr.": "Upload cancelled at start; Uploadrr is being stopped.",
    "Proceso finalizado correctamente (exit code 0). Duración: {seconds}s":
        "Process finished successfully (exit code 0). Duration: {seconds}s",
    "Proceso fallido (exit code {code}). Duración: {seconds}s": "Process failed (exit code {code}). Duration: {seconds}s",
    "Dry-run: no se ha ejecutado Uploadrr.": "Dry run: Uploadrr was not run.",
    "Uploadrr ha terminado.": "Uploadrr has finished.",
    "Uploadrr iniciado en background. Consulta los logs para el progreso.":
        "Uploadrr started in the background. Check the logs for progress.",
    "Excepción inesperada: {error}": "Unexpected exception: {error}",
    "Se requiere start=true para iniciar la ejecución.": "start=true is required to start the run.",
    "Ejecución controlada solo soportada para runtime_type={runtime} (actual: {current}).":
        "Controlled run only supported for runtime_type={runtime} (current: {current}).",
    "qBittorrent: Uploadrr terminó sin confirmar que el torrent se añadiera. Revisa qBittorrent. {done}":
        "qBittorrent: Uploadrr finished without confirming the torrent was added. Check qBittorrent. {done}",
    # The upload notifications
    "Se ha subido a {tracker} correctamente.": "Uploaded to {tracker} successfully.",
    "Ha fallado al subirse a {tracker}.": "Uploading to {tracker} failed.",
    "Subida": "Upload",
    " Petición: «{title}».": " Request: “{title}”.",
    " Requiere Trailer.": " Requires a trailer.",
    "Subida completada": "Upload completed",
    " El torrent sí llegó a subirse.": " The torrent did get uploaded.",
    "Subida fallida": "Upload failed",
    "Trailer incluido en la descripción: {url}": "Trailer included in the description: {url}",
    "No se encontró un trailer en la descripción generada por Uploadrr (TMDb podría no tener uno para este "
    "contenido).":
        "No trailer was found in the description Uploadrr generated (TMDb may not have one for this content).",
    "No se pudo localizar el archivo de descripción de Uploadrr para comprobar el trailer.":
        "Could not find Uploadrr's description file to check the trailer.",
    # Resend to qBittorrent
    "Reenviando a qBittorrent.": "Resending to qBittorrent.",
    "Reenvío a qBittorrent: se vuelve a añadir el torrent {torrent_id} de {tracker}, sin subir nada.":
        "Resend to qBittorrent: torrent {torrent_id} from {tracker} is added again, without uploading anything.",
    "Reenvío a qBittorrent hecho: qBittorrent ha comprobado los ficheros y lo siembra.":
        "Resend to qBittorrent done: qBittorrent has checked the files and is seeding it.",
    "Subida no encontrada.": "Upload not found.",
    "Solo se reenvía a qBittorrent una subida que ya está en {tracker}.":
        "Only an upload that is already on {tracker} can be resent to qBittorrent.",
    "La subida no tiene apuntado el id de su torrent en {tracker}.":
        "The upload has no record of its torrent id on {tracker}.",
    "Los ficheros de la subida ya no están en la carpeta de subidas.":
        "The upload's files are no longer in the uploads folder.",
    "Ya se está reenviando a qBittorrent.": "It is already being resent to qBittorrent.",
    "Reenvío a qBittorrent fallido: no terminó en {seconds} s. El torrent puede haberse quedado parado en qBittorrent.":
        "Resend to qBittorrent failed: it did not finish in {seconds} s. The torrent may have been left stopped in "
        "qBittorrent.",
    "Reenvío a qBittorrent fallido: {reason}. La subida a {tracker} sigue igual.":
        "Resend to qBittorrent failed: {reason}. The upload to {tracker} is unchanged.",
    "Reenvío a qBittorrent fallido (exit code {code}). La subida a {tracker} sigue igual.":
        "Resend to qBittorrent failed (exit code {code}). The upload to {tracker} is unchanged.",
    "Reenvío a qBittorrent fallido: {error}": "Resend to qBittorrent failed: {error}",
    "Reenviar a qBittorrent necesita runtime_type={runtime}.": "Resend to qBittorrent needs runtime_type={runtime}.",
    "Reenvío a qBittorrent fallido (exit code {code}): Uploadrr dijo que fue bien pero salió con error. La subida a "
    "{tracker} sigue igual.":
        "Resend to qBittorrent failed (exit code {code}): Uploadrr said it went well but exited with an error. The "
        "upload to {tracker} is unchanged.",
    "Reenvío a qBittorrent fallido (exit code {code}): Uploadrr murió sin dar un resultado. La subida a {tracker} "
    "sigue igual.":
        "Resend to qBittorrent failed (exit code {code}): Uploadrr died without giving a result. The upload to "
        "{tracker} is unchanged.",
    "qBittorrent: falló al añadir el torrent ({reason}).": "qBittorrent: adding the torrent failed ({reason}).",
    "qBittorrent: credenciales incorrectas. Revisa la configuración de qBittorrent en Ajustes.":
        "qBittorrent: wrong credentials. Check the qBittorrent settings in Settings.",
    # web/api/uploads.py and upload_execution: the rest of the Uploads screen
    "Lote no encontrado.": "Batch not found.",
    "Bloqueado": "Blocked",
    "Job no encontrado.": "Upload not found.",
    "No se pudo reintentar.": "Could not retry.",
    "Esta subida no tiene ningún aviso de tráiler que marcar.": "This upload has no trailer warning to mark.",
    "No se pudo borrar la subida.": "Could not delete the upload.",
    "El servidor se está apagando; no se lanza Uploadrr.": "The server is shutting down; Uploadrr is not launched.",
    "El servidor se está apagando; no se encola la subida.": "The server is shutting down; the upload was not queued.",
    "La subida #{copy_id} es una copia de esta a otro tracker y sale de una subida hecha fuera de eMuwarr, que se "
    "comprueba con este registro: bórrala antes.":
        "Upload #{copy_id} is a copy of this one to another tracker and comes from an upload made outside eMuwarr, "
        "which is checked against this record: delete that one first.",
}
