"""services/scheduler.py, tasks.py and maintenance_service.py: the Tasks page (names, options, run summaries)."""

tasks: dict[str, str] = {
    "Sincronizar bibliotecas": "Sync libraries",
    "Sincroniza las bibliotecas desde las instancias Radarr/Sonarr configuradas.":
        "Syncs the libraries from the configured Radarr/Sonarr instances.",
    "Sincronizar peticiones": "Sync requests",
    "Descarga las peticiones abiertas de eMuwarez y de cada otro tracker con clave, y las cruza con tu biblioteca. Una vez al día, para gastar pocas llamadas de la API.":
        "Downloads the open requests from eMuwarez and from every other tracker with a key, and matches them against "
        "your library. Once a day, to use few API calls.",
    "Sincronizar catálogo (completo)": "Sync catalogue (full)",
    "Vuelve a descargar todo el catálogo de eMuwarez y de cada otro tracker con clave, lo único que detecta los torrents borrados del tracker. Una vez al mes: los nuevos ya entran cada día.":
        "Downloads the whole catalogue of eMuwarez and of every other tracker with a key again, the only thing that "
        "detects torrents deleted from the tracker. Once a month: new ones already come in every day.",
    "Sincronizar catálogo (nuevo)": "Sync catalogue (new)",
    "Lee solo los torrents nuevos del catálogo de eMuwarez y de cada otro tracker con clave, y los que un moderador aprobó tarde: unas pocas llamadas de la API por tracker. Los borrados los ve la completa.":
        "Reads only the new torrents in the catalogue of eMuwarez and of every other tracker with a key, and the ones a "
        "moderator approved late: a few API calls per tracker. Deleted ones are seen by the full sync.",
    "Vigilar instancias": "Watch instances",
    "Comprueba cada pocos minutos si Radarr y Sonarr responden y sincroniza la instancia que vuelve tras estar apagada.":
        "Checks every few minutes whether Radarr and Sonarr respond, and syncs an instance that comes back after "
        "being down.",
    "Identificar carpetas manuales": "Identify manual folders",
    "Identifica en TMDb lo que hay en tus carpetas manuales: por el id que lleve el nombre o el .nfo ({tmdb-…}, [imdbid-tt…]), y si no, buscando el título para que confirmes la propuesta. Con miles de títulos lo reparte en pasadas de dos minutos seguidas, y arranca sola al escanear una carpeta con títulos nuevos.":
        "Identifies on TMDb what is in your manual folders: by the id in the name or the .nfo ({tmdb-…}, "
        "[imdbid-tt…]), or else by searching the title so you confirm the proposal. With thousands of titles it "
        "spreads them over back-to-back two-minute passes, and it starts by itself when a scanned folder has new "
        "titles.",
    "No hay nada por identificar en las carpetas manuales": "Nothing to identify in the manual folders",
    "Falta la clave de TMDb: {n} títulos de carpetas manuales esperan":
        "The TMDb key is missing: {n} titles of manual folders are waiting",
    "Ya hay una identificación de carpetas manuales en marcha": "Manual folders are already being identified",
    "{identificadas} identificados por su id, {propuestas} con propuesta de TMDb; quedan {quedan} por buscar":
        "{identificadas} identified by their id, {propuestas} with a TMDb proposal; {quedan} left to search",
    "(se paró: {motivo})": "(stopped: {motivo})",
    "Vigilar carpetas de entrada": "Watch intake folders",
    "Mira cada pocos minutos las carpetas manuales marcadas como de entrada. Un fichero nuevo, cuando ya no cambia de tamaño, se escanea, se identifica y se comprueba para sus trackers, y te avisa cuando está listo para subir (o lo encola, si la carpeta sube sola).":
        "Every few minutes, looks at the manual folders marked as intake folders. A new file, once its size stops "
        "changing, is scanned, identified and checked for its trackers, and you get a notice when it is ready to "
        "upload (or it is queued, if the folder uploads by itself).",
    "Leer tu cuenta": "Read your account",
    "Lee tu perfil de eMuwarez y de cada otro tracker con clave (una llamada a la API por tracker) para que Estadísticas tenga el dato de cada día aunque no abras la interfaz. Si el Panel ya lo leyó hace menos de una hora, no vuelve a llamar.":
        "Reads your profile on eMuwarez and on every other tracker with a key (one API call per tracker) so Stats has "
        "each day's figures even if you don't open the interface. If the Dashboard read it less than an hour ago, it "
        "doesn't call again.",
    "Leer tus subidas": "Read your uploads",
    "Lee los seeders, leechers y veces completada de tus subidas en eMuwarez y en cada otro tracker con clave, para Estadísticas: una llamada a la API por cada 100 subidas. No corre con una subida en marcha.":
        "Reads the seeders, leechers and times completed of your uploads on eMuwarez and on every other tracker with "
        "a key, for Stats: one API call per 100 uploads. It doesn't run while an upload is in progress.",
    "Comprobar versión": "Check version",
    "Consulta si hay una imagen más nueva publicada y avisa una sola vez por versión.":
        "Checks whether a newer image has been published and notifies only once per version.",
    "Copia de seguridad": "Backup",
    "Guarda una copia de la configuración y la base de datos (sin claves, salvo que lo actives aquí) y retira las automáticas más antiguas. Las manuales y las subidas no se tocan.":
        "Saves a copy of the settings and the database (without keys, unless you turn that on here) and removes the "
        "oldest automatic ones. Manual backups and uploads are not touched.",
    "Mantenimiento": "Maintenance",
    "Limpia lo antiguo (historial de tareas, registro de subidas ya terminadas, avisos leídos, capturas y temporales de subidas) y optimiza la base de datos. No toca las subidas ni lo que enlazan.":
        "Cleans up old data (task history, logs of finished uploads, read notices, screenshots and upload temporary "
        "files) and optimises the database. It doesn't touch the uploads or what they link to.",
    "Tarea desconocida: {task}": "Unknown task: {task}",
    "La hora debe tener el formato HH:MM (de 00:00 a 23:59)": "The time must be in HH:MM format (from 00:00 to 23:59)",
    "Indica un intervalo o una hora fija": "Set an interval or a fixed time",
    "El intervalo mínimo para esta tarea es {n} minutos": "The minimum interval for this task is {n} minutes",
    "Esta tarea no tiene la opción: {option}": "This task has no option: {option}",
    "Esta tarea ya se está ejecutando.": "This task is already running.",
    "Terminó sin decir cómo: mira el registro.": "It ended without saying how: check the log.",
    "Ya hay una operación de mantenimiento en marcha. Espera a que termine.":
        "Another maintenance operation is running. Wait for it to finish.",
    "Esta tarea no admite ejecución manual, para no saturar el servicio.":
        "This task can't be run manually, so as not to overload the service.",
    "Sin ejecutor registrado para: {task}": "No runner registered for: {task}",
    "Interrumpida al reiniciarse la aplicación": "Interrupted when the application restarted",
    "En marcha…": "Running…",
    "Ya hay una sincronización de biblioteca en marcha": "A library sync is already running",
    "{imported} elementos importados, {missing} no disponibles": "{imported} items imported, {missing} not available",
    "(1 instancia con error)": "(1 instance with an error)",
    "({n} instancias con error)": "({n} instances with an error)",
    "(1 instancia leída en parte)": "(1 instance read in part)",
    "({n} instancias leídas en parte)": "({n} instances read in part)",
    "Esperando {s}s (mínimo 1 hora entre sincronizaciones)": "Waiting {s}s (at least 1 hour between syncs)",
    "{imported} peticiones importadas, {matched} cruces": "{imported} requests imported, {matched} matches",
    "Ya hay una sincronización del catálogo en marcha": "A catalogue sync is already running",
    "Esperando {s}s (mínimo 1 día entre descargas completas)": "Waiting {s}s (at least 1 day between full downloads)",
    "Descarga completa del catálogo lanzada en segundo plano": "Full catalogue download started in the background",
    "Lectura de lo nuevo del catálogo lanzada en segundo plano": "Reading of the catalogue's new torrents started in the background",
    "Sin API key de eMuwarez en Configuración": "No eMuwarez API key in Settings",
    "Sin ninguna API key de tracker en Configuración": "No tracker API key in Settings",
    "No hay instancias activas que sincronizar": "No active instances to sync",
    "No hay instancias de Radarr o Sonarr activas": "No active Radarr or Sonarr instances",
    "Comprobando versión…": "Checking version…",
    "No se pudo comprobar la versión.": "Could not check the version.",
    "Al día ({version})": "Up to date ({version})",
    "Hay una versión más nueva (ya avisado)": "A newer version is available (already notified)",
    "Hay una versión más nueva: v{version}": "A newer version is available: v{version}",
    "Hay una versión más nueva: avisado": "A newer version is available: notified",
    "Copia {name} ({size})": "Backup {name} ({size})",
    " con claves": " with keys",
    "; 1 automática antigua retirada": "; 1 old automatic backup removed",
    "; {n} automáticas antiguas retiradas": "; {n} old automatic backups removed",
    "La copia de seguridad programada ha fallado": "The scheduled backup failed",
    "Historial de tareas: conservar (días)": "Task history: keep (days)",
    "Registro de subidas terminadas: recortar pasados (días)": "Log of finished uploads: trim after (days)",
    "Registro recortado: líneas que se dejan": "Trimmed log: lines kept",
    "Avisos leídos: conservar (días)": "Read notices: keep (days)",
    "Capturas y temporales de cada subida: borrar pasados (días)":
        "Screenshots and temporary files of each upload: delete after (days)",
    "Reintentar o reenviar a qBittorrent una subida más antigua los vuelve a generar.":
        "Retrying an older upload or resending it to qBittorrent generates them again.",
    "Copias automáticas que se guardan": "Automatic backups kept",
    "Incluir las claves en las copias automáticas": "Include the keys in automatic backups",
    "Quien pueda leer la carpeta de backups verá las claves (los archivos son solo legibles por su dueño).":
        "Anyone who can read the backups folder will see the keys (the files are readable only by their owner).",
    "Opción desconocida: {option}": "Unknown option: {option}",
    "{label}: tiene que estar entre {min} y {max}": "{label}: must be between {min} and {max}",
    "ejecuciones de tareas": "task runs",
    "líneas de registro de subidas": "upload log lines",
    "avisos leídos": "read notices",
    "carpetas temporales de subidas": "upload temporary folders",
    "propuestas de nombre caducadas": "expired name proposals",
    "restos sin uso": "unused leftovers",
    "temporales de remux abandonados": "abandoned remux temporary files",
    "Borradas {list}": "Deleted {list}",
    "No se ha borrado nada": "Nothing was deleted",
    ". WAL pendiente de vaciar: hay lecturas en curso": ". WAL not emptied yet: reads in progress",
    "optimizar": "optimise",
    "{summary}. Fallos: {failures}": "{summary}. Failures: {failures}",
    "Sincronizando Radarr/Sonarr": "Syncing Radarr/Sonarr",
    "{total} elementos sincronizados; {missing} no disponibles": "{total} items synced; {missing} not available",
    "No se pudo leer ninguna instancia ({n} con error)": "Could not read any instance ({n} with an error)",
    "Sincronizando peticiones EMU": "Syncing EMU requests",
    "No hay API key de eMuwarez configurada": "No eMuwarez API key configured",
    ", {n} retiradas": ", {n} removed",
    ", preparación sin calcular (ver el log)": ", readiness not calculated (see the log)",
    ", {n} sin preparación (ver el log)": ", {n} without readiness (see the log)",
    "Ya hay una sincronización de peticiones en marcha.": "A requests sync is already running.",
    "Se está sincronizando el catálogo de eMuwarez; vuelve a probar cuando termine.":
        "The eMuwarez catalogue is syncing; try again when it finishes.",
    "Hay una subida en marcha; vuelve a probar cuando termine.": "An upload is in progress; try again when it finishes.",
    "Sincronizando catálogo {name} (completo)": "Syncing {name} catalogue (full)",
    "Sincronizando catálogo {name} (nuevo)": "Syncing {name} catalogue (new)",
    "{n} torrents nuevos, {total} en catálogo": "{n} new torrents, {total} in the catalogue",
    "{n} torrents descargados, {total} en catálogo": "{n} torrents downloaded, {total} in the catalogue",
    ", {n} elementos comparados": ", {n} items compared",
    # services/seeding_watch.py
    "Vigilar el seeding": "Watch the seeding",
    "Mira en qBittorrent si alguna subida tuya ha dejado de sembrarse porque faltan sus archivos o dan error, y avisa una sola vez si sigue así en la lectura siguiente. No llama a ningún tracker.":
        "Checks in qBittorrent whether any upload of yours stopped seeding because its files are missing or give errors, "
        "and warns once if it is still so in the next reading. It doesn't call any tracker.",
    "Ya hay una lectura de qBittorrent en marcha.": "qBittorrent is already being read.",
    "Aún no has subido nada": "You haven't uploaded anything yet",
    "Subidas en qBittorrent: {total}. Con archivos perdidos o en error: {n}.":
        "Uploads in qBittorrent: {total}. With missing files or errors: {n}.",
    "Subidas en qBittorrent: {total}. Ninguna con errores.": "Uploads in qBittorrent: {total}. None with errors.",
    # services/screenshot_health.py (the «Comprobar capturas» task)
    "Comprobar capturas": "Check screenshots",
    "Pide una vez cada captura alojada de tus subidas terminadas y avisa de las que ya no se ven (el host la borró o cerró). «Subir también a…» no reutiliza capturas caídas.":
        "Asks once for each hosted screenshot of your finished uploads and warns about the ones that no longer load "
        "(the host deleted it or closed). «Upload also to…» doesn't reuse dead screenshots.",
    "{checked} capturas comprobadas, {dead} caídas en {jobs} subidas.":
        "{checked} screenshots checked, {dead} dead in {jobs} uploads.",
    "{checked} capturas comprobadas, {dead} caídas en una subida.":
        "{checked} screenshots checked, {dead} dead in one upload.",
    "El host la ha borrado.": "The host deleted it.",
    "El enlace ya no lleva a una imagen.": "The link no longer leads to an image.",
    "El host no responde.": "The host does not answer.",
    "Ya hay una comprobación de capturas en marcha.": "A screenshot check is already running.",
    "Con «Un resumen al día» en Ajustes → Notificaciones, manda a Discord y Telegram un solo mensaje con las peticiones que ya puedes rellenar, cada una con su enlace para subirla. No llama a ningún tracker.":
        "With «One daily digest» in Settings → Notifications, sends Discord and Telegram a single message with the "
        "requests you can fill, each with its link to upload it. It calls no tracker.",
}
