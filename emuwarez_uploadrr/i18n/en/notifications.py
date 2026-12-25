"""The notification feed and its channels: event types, account alerts, library and catalogue notices, the
Discord/Telegram sender and the backup messages (notification_center.py, account_alerts.py, notifications.py,
emu_catalog.py, library/sync.py, backup_service.py)."""

notifications: dict[str, str] = {
    # Event types (the Settings checkbox matrix)
    "Petición publicada": "Request published",
    "Subida completada": "Upload completed",
    "Subida fallida": "Upload failed",
    "Lote de subidas terminado": "Upload batch finished",
    "Contenido compatible": "Matching content",
    "Petición nueva lista para subir": "New request ready to upload",
    "Contenido nuevo faltante": "New missing content",
    "Nuevo contenido único": "New unique content",
    "Versión nueva disponible": "New version available",
    "Subida preparada en el asistente": "Upload prepared in the wizard",
    "H&R nuevo en eMuwarez": "New H&R on eMuwarez",
    "Cambio de grupo en eMuwarez": "Group change on eMuwarez",
    "Buffer negativo en eMuwarez": "Negative buffer on eMuwarez",
    "Bajón de seeding en eMuwarez": "Seeding drop on eMuwarez",

    # The wizard finished checking an upload
    "Subida sin comprobar": "Upload not checked",
    "No se pudieron completar las comprobaciones: vuelve al asistente para repetirlas.":
        "The checks could not be completed: go back to the wizard to run them again.",
    "Subida preparada": "Upload prepared",
    "Subida bloqueada": "Upload blocked",
    "Ya se puede subir.": "It can be uploaded now.",
    "No se puede subir: revisa sus comprobaciones.": "It cannot be uploaded: review its checks.",
    "Ninguna de las {total} se puede subir: revisa sus comprobaciones.":
        "None of the {total} can be uploaded: review their checks.",
    "{listas} de {total} listas para subir.": "{listas} of {total} ready to upload.",
    "1 no se puede subir.": "1 cannot be uploaded.",
    "{bloqueadas} no se pueden subir.": "{bloqueadas} cannot be uploaded.",

    # Account alerts
    "Tienes un H&R nuevo en eMuwarez": "You have a new H&R on eMuwarez",
    "Tienes {n} H&R nuevos en eMuwarez": "You have {n} new H&Rs on eMuwarez",
    "Ahora tienes {n}. Mira en eMuwarez de qué torrent es y siémbralo hasta cumplir el tiempo mínimo.":
        "You now have {n}. Check on eMuwarez which torrent it is and seed it until the minimum time is met.",
    "Tu grupo en eMuwarez ha cambiado": "Your group on eMuwarez has changed",
    "De {antes} a {ahora}.": "From {antes} to {ahora}.",
    "Tu buffer en eMuwarez es negativo": "Your buffer on eMuwarez is negative",
    "Estás por debajo del ratio mínimo del tracker ({buffer}). Sube o siembra antes de bajar nada más.":
        "You are below the tracker's minimum ratio ({buffer}). Upload or seed before downloading anything else.",
    "Siembras menos torrents en eMuwarez": "You are seeding fewer torrents on eMuwarez",
    "{ahora} ahora, {antes} en la lectura anterior. ¿Se ha parado qBittorrent o ha perdido torrents?":
        "{ahora} now, {antes} on the previous reading. Has qBittorrent stopped or lost torrents?",

    # Catalogue and library notices
    "Tu biblioteca tiene {movies} películas, {seasons} temporadas y {episodes} episodios que todavía no están en eMuwarez.":
        "Your library has {movies} movies, {seasons} seasons and {episodes} episodes that are not on eMuwarez yet.",
    "Contenido|titulo": "Content",
    "Serie|titulo": "Series",
    "No está disponible. Puede que quieras crear una petición en eMuwarez.":
        "It is not available. You may want to create a request on eMuwarez.",
    "Todavía no se ha estrenado (según Radarr) — no se puede pedir en eMuwarez hasta que salga.":
        "It has not been released yet (according to Radarr) — it cannot be requested on eMuwarez until it comes out.",
    "Serie nueva faltante": "New missing series",
    "No tienes ningún capítulo de sus {temporadas} temporadas ({capitulos} capítulos en total). Puede que quieras crear una petición en eMuwarez.":
        "You have none of its {temporadas} seasons ({capitulos} episodes in total). You may want to create a "
        "request on eMuwarez.",
    "Temporada nueva faltante": "New missing season",
    "No tienes ninguno de sus {capitulos} capítulos. Puede que quieras crear una petición en eMuwarez.":
        "You have none of its {capitulos} episodes. You may want to create a request on eMuwarez.",
    "{titulo} - Temporada {n}": "{titulo} - Season {n}",

    # Discord and Telegram
    "eMuwarr — notificación de prueba. Si ves esto, la configuración es correcta.":
        "eMuwarr — test notification. If you see this, the configuration is correct.",
    "Notificación enviada correctamente": "Notification sent successfully",
    "Webhook de Discord no configurado": "Discord webhook not configured",
    "URL de webhook de Discord inválida": "Invalid Discord webhook URL",
    "Discord respondió HTTP {status}": "Discord responded with HTTP {status}",
    "Webhook de Discord inválido o eliminado": "Discord webhook invalid or deleted",
    "Bot token de Telegram no configurado": "Telegram bot token not configured",
    "Chat ID de Telegram no configurado": "Telegram chat ID not configured",
    "Error desconocido de Telegram": "Unknown Telegram error",
    "Bot token de Telegram inválido": "Invalid Telegram bot token",
    "Chat ID de Telegram inválido o el bot no tiene acceso":
        "Invalid Telegram chat ID, or the bot has no access to it",
    "Error inesperado: {tipo}": "Unexpected error: {tipo}",

    # Backups
    "La base de datos se actualizó sin copia previa": "The database was updated without a prior backup",
    "No se pudo guardar la copia de antes de actualizar (esquema {version} → {actual}); comprueba el espacio libre en el disco. Para volver a la versión anterior solo vale una copia de seguridad de antes.":
        "The backup from before the update could not be saved (schema {version} → {actual}); check the free disk "
        "space. To go back to the previous version only a backup from before it will do.",
    "Para incluir secretos, pasa confirmation='{token}'": "To include secrets, pass confirmation='{token}'",
    "CONFIG_DIR no existe: {dir}": "CONFIG_DIR does not exist: {dir}",
    "La copia no es segura ({name}): {motivo}": "The backup is not safe ({name}): {motivo}",
    "La copia no es válida: nombre no canónico «{name}»": "The backup is not valid: non-canonical name “{name}”",
    "La copia no es válida: tiene demasiados archivos": "The backup is not valid: it has too many files",
    "La copia no es válida: descomprimida es demasiado grande": "The backup is not valid: it is too large once decompressed",
    "La copia no cabe en el disco: descomprimida ocupa más que los {mb} MB libres":
        "The backup does not fit on the disk: decompressed it takes more than the {mb} MB free",
    "La copia no es válida: repite «{name}»": "The backup is not valid: it repeats “{name}”",
    "La copia no es válida: «{name}» es a la vez un fichero y una carpeta":
        "The backup is not valid: “{name}” is both a file and a folder",
    "La copia no es válida: su base de datos no es un fichero normal":
        "The backup is not valid: its database is not a regular file",
    "La copia no es válida: su base de datos está dañada o incompleta":
        "The backup is not valid: its database is damaged or incomplete",
    "El archivo no es un backup de esta aplicación: su base de datos es de otra aplicación":
        "The file is not a backup of this application: its database belongs to another application",
    "La copia no es válida: su base de datos no es una base SQLite y la actual sí":
        "The backup is not valid: its database is not a SQLite database and the current one is",
    "La copia es de una versión más nueva (esquema {version}) que esta aplicación (esquema {actual}): restaurarla dejaría la aplicación sin arrancar. Actualiza la imagen y restaura entonces.":
        "The backup is from a newer version (schema {version}) than this application (schema {actual}): restoring "
        "it would leave the application unable to start. Update the image and restore then.",
    "El archivo no es un backup de esta aplicación: no lleva la base de datos":
        "The file is not a backup of this application: it does not contain the database",
    "El archivo no es un backup (.tar.gz) válido": "The file is not a valid backup (.tar.gz)",
    "El archivo no es un backup (.tar.gz) válido: está incompleto o dañado":
        "The file is not a valid backup (.tar.gz): it is incomplete or damaged",
    "El archivo pasa de {mb} MB": "The file is over {mb} MB",
    "Archivo no encontrado: {path}": "File not found: {path}",
    "Confirmación requerida: pasa confirmation='{token}'": "Confirmation required: pass confirmation='{token}'",
    "Previsualización — no se han restaurado archivos": "Preview — no files have been restored",
    "No se ha restaurado nada: no se pudo comprobar si hay subidas en marcha ({motivo})":
        "Nothing has been restored: could not check whether uploads are in progress ({motivo})",
    "No se ha restaurado nada: hay una sincronización, una tarea programada o una operación de mantenimiento en marcha. Espera a que termine y vuelve a restaurar.":
        "Nothing has been restored: a sync, a scheduled task or a maintenance operation is running. Wait for it to "
        "finish and restore again.",
    "No se ha restaurado nada: hay subidas en marcha (o un reenvío a qBittorrent). Espera a que terminen o cancélalas en Subidas, y vuelve a restaurar.":
        "Nothing has been restored: uploads are in progress (or a resend to qBittorrent). Wait for them to finish "
        "or cancel them in Uploads, and restore again.",
    "No se ha restaurado nada: no se pudo guardar antes la configuración actual ({motivo})":
        "Nothing has been restored: the current settings could not be saved first ({motivo})",
    "La restauración no se completó ({motivo})": "The restore did not complete ({motivo})",
    "No se ha restaurado nada: un usuario cambió durante la restauración (por ejemplo, su contraseña). "
    "Vuelve a intentarlo.":
        "Nothing was restored: a user changed during the restore (for example, their password). Please try again.",
    "No se ha restaurado nada: los ajustes cambiaron durante la restauración. Vuelve a intentarlo.":
        "Nothing was restored: settings changed during the restore. Please try again.",
    ". Lo que había antes está en {name}: restáurala para deshacerlo":
        ". What was there before is in {name}: restore it to undo this",
    ". Lo que había antes está en {name}, pero supera los límites para restaurarla desde la aplicación":
        ". What was there before is in {name}, but it is over the limits to restore it from the app",
    "Restauración completada: {n} archivos": "Restore completed: {n} files",
    ". Se han conservado {n} claves de la instalación actual que el backup no llevaba":
        ". {n} keys from the current installation that the backup did not carry have been kept",
    ". Se han cerrado todas las sesiones: vuelve a iniciar sesión": ". Every session has been closed: log in again",
    # services/screenshot_health.py
    "Capturas caídas en tus subidas": "Dead screenshots in your uploads",
    "Subida aprobada en el tracker": "Upload approved on the tracker",
    "Subida que no aparece en el tracker": "Upload missing from the tracker",
    # services/seeding_watch.py
    "Subidas que han dejado de sembrarse": "Uploads that stopped seeding",
    "Una subida ha dejado de sembrarse": "An upload stopped seeding",
    "{n} subidas han dejado de sembrarse": "{n} uploads stopped seeding",
    "qBittorrent no encuentra sus archivos o no puede leerlos. Mira que el disco esté montado y que no se hayan "
    "borrado, y fuerza una comprobación en qBittorrent.":
        "qBittorrent can't find their files or can't read them. Check that the disk is mounted and that they weren't "
        "deleted, and force a recheck in qBittorrent.",
    "Capturas caídas en {n} subidas": "Dead screenshots in {n} uploads",
    "Capturas caídas en una subida": "Dead screenshots in one upload",
    "Ya no se ven algunas capturas de: {titles}. La página del torrent en el tracker las enseña rotas.":
        "Some screenshots no longer load in: {titles}. The torrent page on the tracker shows them broken.",
}
