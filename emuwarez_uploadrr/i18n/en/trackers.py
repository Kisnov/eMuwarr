"""The trackers and seeding: services/trackers.py, emu_catalog.py (the local catalogue and «Ya hay»), my_torrents.py
(«Tus subidas»), emu_torrent_stats.py, also_upload.py («Subir también a…») and seeding_qbit.py."""

trackers: dict[str, str] = {
    # trackers.py
    "El .torrent de la subida anterior solo está en {trackers}, en pausa o sin su clave: míralo en Configuración.":
        "The previous upload's .torrent is only on {trackers}, paused or without its key: check it in Settings.",
    "{nombre} está en pausa: reanúdalo en Configuración.": "{nombre} is paused: resume it in Settings.",
    "Los trackers con clave están en pausa en Configuración": "The trackers with a key are paused in Settings",
    "{nombre} ha cerrado: ya no se lee ni se le sube nada. Lo que tenías allí se conserva.":
        "{nombre} has closed: nothing is read from it or uploaded to it any more. What you had there is kept.",
    "El tracker de la clave guardada ha cerrado: pon la de otro en Configuración":
        "The tracker of the saved key has closed: set another one's in Settings",
    "{nombre} ha cerrado: no se guarda ninguna clave suya.": "{nombre} has closed: the new key has not been saved.",
    "Tracker desconocido: {tracker}.": "Unknown tracker: {tracker}.",
    "Todavía no se sube a {nombre}: faltan por comprobar los ids de su formulario de subida.":
        "Uploads to {nombre} are not enabled yet: the ids of its upload form still have to be checked.",
    "Falta la clave de API de {nombre}: ponla en Configuración → Otros trackers.":
        "The {nombre} API key is missing: set it in Settings → Other trackers.",
    # emu_catalog.py: the catalogue sync
    "Iniciando…": "Starting…",
    "Error": "Error",
    "No hay API key de {nombre} configurada": "No {nombre} API key configured",
    "Comprobando conexión con {nombre}…": "Checking the connection with {nombre}…",
    "Buscando torrents nuevos en {nombre}…": "Looking for new torrents on {nombre}…",
    "Descargando catálogo de {nombre}…": "Downloading the {nombre} catalogue…",
    "Guardando torrents nuevos…": "Saving new torrents…",
    "Guardando catálogo…": "Saving the catalogue…",
    "Calculando comparaciones con tu biblioteca…": "Comparing against your library…",
    "Listo": "Done",
    "La descarga del catálogo está incompleta ({got} de unos {expected} torrents); se conserva el anterior":
        "The catalogue download is incomplete ({got} of about {expected} torrents); the previous one is kept",
    # emu_catalog.py: what the local catalogue already has («Ya hay»)
    "Elemento no encontrado": "Item not found",
    "Sincroniza el catálogo de {tracker} para ver la comparación.":
        "Sync the {tracker} catalogue to see the comparison.",
    "La comparación es a nivel de película, temporada o capítulo":
        "The comparison is done per movie, season or episode",
    "Pack de temporada": "Season pack",
    " Alguna comparación falta: la conclusión es parcial.": " Some comparison is missing: the conclusion is partial.",
    "Ya está el pack de la temporada: un capítulo suelto no se puede subir.":
        "The season pack is already there: a single episode cannot be uploaded.",
    ", aunque tu copia empeora {peor} de lo que hay": ", although your copy is worse than {peor} of what is there",
    "Aportas audio ESP que no tiene ninguno{aunque}: puede ser un trump. Revisa las reglas de trumps antes de subir.":
        "You add Spanish audio that none of them has{aunque}: it may be an upgrade. Check the upgrade rules before "
        "uploading.",
    "Solo hay otras resoluciones ({resoluciones}): la tuya convive con ellas, así que no es un trump ni un duplicado.":
        "Only other resolutions are there ({resoluciones}): yours lives beside them, so it is neither an upgrade nor a "
        "duplicate.",
    "Solo hay capítulos sueltos de la temporada, no el pack. Revisa las reglas del tracker antes de subirlo.":
        "There are only loose episodes of the season, not the pack. Check the tracker's rules before uploading it.",
    "No se pudo comparar la calidad con lo que ya hay: revisa a mano si sería un duplicado.":
        "The quality could not be compared with what is there: check by hand whether it would be a duplicate.",
    "Ya hay 1 torrent con tu misma calidad: la subida sería un duplicado.":
        "There is already 1 torrent with your same quality: the upload would be a duplicate.",
    "Ya hay {n} torrents con tu misma calidad: la subida sería un duplicado.":
        "There are already {n} torrents with your same quality: the upload would be a duplicate.",
    "Tu copia mejora el torrent que hay: puede ser un trump. Revisa las reglas de trumps antes de subir.{nota}":
        "Your copy improves on the torrent that is there: it may be an upgrade. Check the upgrade rules before "
        "uploading.{nota}",
    "Tu copia mejora los {n} torrents que hay: puede ser un trump. Revisa las reglas de trumps antes de subir.{nota}":
        "Your copy improves on the {n} torrents that are there: it may be an upgrade. Check the upgrade rules before "
        "uploading.{nota}",
    "Tu copia mejora {mejor} y empeora {peor} de lo que hay: no es un trump claro.{nota}":
        "Your copy is better than {mejor} and worse than {peor} of what is there: not a clear upgrade.{nota}",
    "Tu copia es peor que todo lo comparado: {tracker} probablemente la rechace.{nota}":
        "Your copy is worse than everything compared: {tracker} will probably reject it.{nota}",
    "Tu copia es peor que todo lo que ya hay: {tracker} probablemente la rechace.{nota}":
        "Your copy is worse than everything that is there: {tracker} will probably reject it.{nota}",
    "Ya hay uno igual o mejor en {tracker} (catálogo local).":
        "There is already one as good or better on {tracker} (local catalogue).",
    # my_torrents.py (the «Leer tus subidas» task)
    "Ya hay una lectura de tus subidas en marcha": "Your uploads are already being read",
    "No se pudieron leer tus subidas": "Could not read your uploads",
    "Sin API key de {nombre} en Configuración": "No {nombre} API key in Settings",
    "Aún no se sabe tu usuario de {nombre}: sale de la primera lectura de tu cuenta":
        "Your {nombre} username is not known yet: it comes from the first reading of your account",
    "Tienes {n} subidas o más y la lectura se corta ahí: no se guarda, para no borrar las que faltan":
        "You have {n} uploads or more and the reading stops there: it is not saved, so as not to delete the missing ones",
    "La lectura está incompleta ({n} de {total} subidas): se conserva la anterior":
        "The reading is incomplete ({n} of {total} uploads): the previous one is kept",
    "El tracker no ha devuelto ninguna de tus {n} subidas: se conserva la lista anterior":
        "The tracker returned none of your {n} uploads: the previous list is kept",
    "No se pudieron guardar: {error}": "Could not save them: {error}",
    "{n} subidas, {sin} sin seeders": "{n} uploads, {sin} without seeders",
    # emu_torrent_stats.py and web/api/tracker_stats.py (the tracker figures of an upload)
    "Falta la API key de {nombre} en Configuración.": "The {nombre} API key is missing in Settings.",
    "{nombre} aún no enseña este torrent: estará pendiente de moderación (o lo han retirado). "
    "Las cifras salen cuando lo aprueben.":
        "{nombre} does not show this torrent yet: it is probably pending moderation (or it was removed). The figures "
        "show up once it is approved.",
    "{nombre} ya no enseña este torrent, que antes salía: lo habrán retirado o sustituido. Mira tus mensajes allí.":
        "{nombre} no longer shows this torrent, which it used to: it was probably removed or replaced. Check your "
        "messages there.",
    "{nombre} no enseña este torrent más de {days} días después de subirlo: puede seguir pendiente de moderación o haber "
    "sido rechazado. Mira tus mensajes allí.":
        "{nombre} still does not show this torrent more than {days} days after uploading it: it may be pending "
        "moderation or rejected. Check your messages there.",
    # upload_followup.py (what becomes of an upload on its tracker)
    "Subida aprobada en {tracker}": "Upload approved on {tracker}",
    "{n} subidas aprobadas en {tracker}": "{n} uploads approved on {tracker}",
    "Ya sale en tus subidas del tracker.": "It is now listed in your uploads on the tracker.",
    "Ya salen en tus subidas del tracker.": "They are now listed in your uploads on the tracker.",
    "Una subida ya no aparece en {tracker}": "An upload is no longer on {tracker}",
    "{n} subidas ya no aparecen en {tracker}": "{n} uploads are no longer on {tracker}",
    "Antes salía y ahora el tracker no la encuentra: la habrán retirado o sustituido. Si no has sido tú, mira tus "
    "mensajes allí.":
        "It used to be listed and now the tracker cannot find it: it was probably removed or replaced. If it was not "
        "you, check your messages there.",
    "Una subida sigue sin aparecer en {tracker}": "An upload is still not listed on {tracker}",
    "{n} subidas siguen sin aparecer en {tracker}": "{n} uploads are still not listed on {tracker}",
    "Hace más de {days} días que se subió y el tracker aún no la enseña: puede seguir pendiente de moderación o haber "
    "sido rechazada. Mira tus mensajes allí.":
        "It was uploaded more than {days} days ago and the tracker still does not show it: it may be pending moderation "
        "or rejected. Check your messages there.",
    "Esta subida no tiene ficha en eMuwarez": "This upload has no page on eMuwarez",
    # also_upload.py («Subir también a…»)
    "Falta la clave de API de {nombre}: ponla en Configuración.": "The {nombre} API key is missing: set it in Settings.",
    "Subida no encontrada.": "Upload not found.",
    "La subida #{id} no está completada.": "Upload #{id} is not completed.",
    "La subida #{id} no tiene apuntado el id de su torrent en {tracker}.":
        "Upload #{id} has no record of its torrent id on {tracker}.",
    "La subida #{id} ya no tiene su elemento en la biblioteca.": "Upload #{id} no longer has its item in the library.",
    "El fichero de la subida #{id} ya no está en la carpeta de subidas.":
        "The file of upload #{id} is no longer in the uploads folder.",
    "Ya hay una subida de este contenido a {tracker} (#{id}).": "There is already an upload of this to {tracker} (#{id}).",
    "Sin catálogo local de {tracker}: no se ha mirado si ya lo tiene.":
        "No local catalogue for {tracker}: whether it already has it was not checked.",
    "No va a {tracker}: {motivo}": "Not going to {tracker}: {motivo}",
    "En {tracker}: {texto}": "On {tracker}: {texto}",
    "Elige al menos una subida y un tracker.": "Choose at least one upload and one tracker.",
    "Como mucho {n} subidas a la vez.": "At most {n} uploads at a time.",
    "Elige un tracker distinto del de esas subidas.": "Choose a tracker other than the one of those uploads.",
    "No se pudo encolar.": "Could not queue it.",
    # seeding_qbit.py (the torrent of each upload in qBittorrent)
    "Sembrando": "Seeding",
    "En cola": "Queued",
    "Pausado": "Paused",
    "Comprobando": "Checking",
    "Moviendo": "Moving",
    "Incompleto": "Incomplete",
    "Faltan ficheros": "Files missing",
    "No se encuentra": "Not found",
    "Desconocido": "Unknown",
    "qBittorrent no está configurado": "qBittorrent is not configured",
    "No se pudo conectar con qBittorrent": "Could not connect to qBittorrent",
    "{motivo}: no se puede comprobar que el torrent de {tracker} se siembra entero.":
        "{motivo}: cannot check that the {tracker} torrent is seeded in full.",
    "qBittorrent no tiene ningún torrent con «{nombre}» de la carpeta de subidas como contenido.":
        "qBittorrent has no torrent with “{nombre}” from the uploads folder as its content.",
    "El torrent de «{nombre}» no está entero en qBittorrent ({estado}, {pct} %).":
        "The torrent of “{nombre}” is not complete in qBittorrent ({estado}, {pct} %).",
}
