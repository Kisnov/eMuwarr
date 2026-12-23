"""services/runtime_diagnostics.py: what the Diagnostics page (and the report for an issue) shows."""

diagnostics: dict[str, str] = {
    "{dir} no existe (se creará al arrancar)": "{dir} does not exist (it will be created on startup)",
    "{dir} existe pero no es directorio": "{dir} exists but is not a directory",
    "{dir} no es escribible": "{dir} is not writable",
    "{dir} existe y es escribible": "{dir} exists and is writable",
    "BD accesible en {path}": "Database accessible at {path}",
    "BD no accesible: {motivo}": "Database not accessible: {motivo}",
    "BD no existe aún en {path} (se creará en db init)": "Database does not exist yet at {path} (it will be created on db init)",
    "frontend/dist encontrado en {path}": "frontend/dist found at {path}",
    "frontend/dist no encontrado (API sigue disponible)": "frontend/dist not found (the API is still available)",
    "Uploadrr encontrado en {path}": "Uploadrr found at {path}",
    "Uploadrr no montado en /opt/Uploadrr (configurable en setup)":
        "Uploadrr not mounted at /opt/Uploadrr (configurable in setup)",
    "por defecto|origen": "default",
    "configurado|origen": "configured",
    "uploadrr.allowed_roots configurado como vacío — las subidas reales se bloquearán hasta configurarlo en Ajustes":
        "uploadrr.allowed_roots is set to empty — real uploads will be blocked until you set it in Settings",
    "uploadrr.allowed_roots ({source}), pero no existe: {rutas}":
        "uploadrr.allowed_roots ({source}), but it does not exist: {rutas}",
    "uploadrr.allowed_roots ({source}): {rutas}": "uploadrr.allowed_roots ({source}): {rutas}",
    "{path} no se usa como carpeta de subidas: {motivo}": "{path} is not used as an uploads folder: {motivo}",
    "Falta {marca} en {path}: sin él, lo que se borre de ahí no se da por borrado. Con el disco montado, créalo vacío":
        "{marca} is missing from {path}: without it, what is deleted there is not taken as deleted. With the disk "
        "mounted, create it empty",
    "No existe la carpeta de subidas: {rutas}": "The uploads folder does not exist: {rutas}",
    "Carpetas de subidas: {rutas}": "Uploads folders: {rutas}",
    "«{entry}» no es una ruta absoluta": "“{entry}” is not an absolute path",
    "No se pudo leer uploadrr.allowed_roots de la BD": "Could not read uploadrr.allowed_roots from the database",
    "Variables de entorno leídas": "Environment variables read",
    "BD no existe aún, secretos sin verificar": "Database does not exist yet, secrets not checked",
    "Secretos de TMDb y de algún tracker configurados": "TMDb and tracker secrets configured",
    "un tracker": "a tracker",
    "Secretos sin configurar: {servicios}": "Secrets not configured: {servicios}",
    " y ": " and ",
    "No se pudieron verificar los secretos": "Could not check the secrets",
    "BD no existe, configuración ARR sin verificar": "Database does not exist, ARR configuration not checked",
    "Radarr: {radarr_on}/{radarr_total} habilitadas, Sonarr: {sonarr_on}/{sonarr_total} habilitadas":
        "Radarr: {radarr_on}/{radarr_total} enabled, Sonarr: {sonarr_on}/{sonarr_total} enabled",
    "No se pudo verificar configuración ARR: {motivo}": "Could not check the ARR configuration: {motivo}",
    "no se pueden sacar las capturas": "screenshots cannot be taken",
    "no se puede leer la información técnica del vídeo": "the video's technical information cannot be read",
    "no se pueden corregir las pistas de un MKV": "the tracks of an MKV cannot be fixed",
    "el .torrent se crea con torf, más lento": "the .torrent is created with torf, which is slower",
    "{tool} no está instalado: {consecuencia}": "{tool} is not installed: {consecuencia}",
    "{tool} no responde: {consecuencia}": "{tool} does not respond: {consecuencia}",
    "{tool} instalado (versión desconocida)": "{tool} installed (unknown version)",
    "no se pueden sacar las capturas de un Dolby Vision perfil 5": "screenshots of a Dolby Vision profile 5 cannot be taken",
    "ffmpeg no responde: {consecuencia}": "ffmpeg does not respond: {consecuencia}",
    "ffmpeg sin libplacebo: {consecuencia}": "ffmpeg without libplacebo: {consecuencia}",
    "Vulkan no funciona con libplacebo: {consecuencia}": "Vulkan does not work with libplacebo: {consecuencia}",
    "Capturas de Dolby Vision perfil 5: libplacebo y Vulkan funcionan":
        "Dolby Vision profile 5 screenshots: libplacebo and Vulkan work",
}
