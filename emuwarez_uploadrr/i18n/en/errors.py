"""Error texts that reach the UI: the integrations, "Test connection" in Settings, and the setup and login screens."""

errors: dict[str, str] = {
    # integrations/base.py and arr_base.py (the HTTP clients)
    "URL vacía": "Empty URL",
    "Error con {url}: {tipo}": "Error with {url}: {tipo}",
    "{que}: error inesperado (el detalle está en los logs)": "{que}: unexpected error (the details are in the logs)",
    "{que} no ha devuelto una lista de registros": "{que} did not return a list of records",
    "{que} ha devuelto {n} de {total} registros": "{que} returned {n} of {total} records",
    # integrations/error_messages.py: the short sentences the UI shows for an HTTP or network failure
    "{sitio} no responde (error {status} de Cloudflare). Vuelve a probar más tarde.":
        "{sitio} is not responding (Cloudflare error {status}). Try again later.",
    "{sitio} no está disponible ahora mismo (HTTP {status}). Vuelve a probar más tarde.":
        "{sitio} is not available right now (HTTP {status}). Try again later.",
    "{sitio} ha tenido un error interno (HTTP {status}). Vuelve a probar más tarde.":
        "{sitio} had an internal error (HTTP {status}). Try again later.",
    "{sitio} no acepta la API key (HTTP 401). Revísala en Configuración.":
        "{sitio} does not accept the API key (HTTP 401). Check it in Settings.",
    "{sitio} deniega el acceso (HTTP 403).": "{sitio} denies access (HTTP 403).",
    "{sitio} no encuentra lo pedido (HTTP 404).": "{sitio} cannot find what was asked for (HTTP 404).",
    "{sitio} ha limitado las peticiones (HTTP 429). Prueba en unos minutos.":
        "{sitio} is rate-limiting requests (HTTP 429). Try again in a few minutes.",
    "{sitio} ha rechazado la petición (HTTP {status}).": "{sitio} rejected the request (HTTP {status}).",
    "{sitio} no responde: tiempo de espera agotado.": "{sitio} is not responding: timed out.",
    "No se encuentra {sitio}: revisa la dirección.": "{sitio} cannot be found: check the address.",
    "{sitio} rechaza la conexión: ¿está encendido y en ese puerto?":
        "{sitio} refuses the connection: is it running and on that port?",
    "Falla la conexión segura con {sitio} (certificado o TLS).":
        "The secure connection to {sitio} fails (certificate or TLS).",
    "No se pudo conectar con {sitio}.": "Could not connect to {sitio}.",
    "No se pudo conectar con {sitio}: {motivo}.": "Could not connect to {sitio}: {motivo}.",
    "Si coincide con un partido de fútbol, puede ser el bloqueo de LaLiga en tu operador.":
        "If it coincides with a football match, it may be your ISP's LaLiga block.",
    "{sitio} ha devuelto una respuesta que no se entiende.": "{sitio} returned a response that cannot be understood.",
    "{sitio} rechaza la API key (HTTP {status}). Revísala en Configuración.":
        "{sitio} rejects the API key (HTTP {status}). Check it in Settings.",
    "redirección a una dirección sin https": "redirect to an address without https",
    "redirección a otro servidor ({host})": "redirect to another server ({host})",
    "el servidor ha respondido con una redirección": "the server answered with a redirect",
    "demasiadas redirecciones": "too many redirects",
    # integrations/emu.py and emu_limitador.py (the trackers)
    "No se puede leer la tabla de ids de {tracker}: no se leen sus peticiones":
        "Cannot read the id table of {tracker}: its requests are not read",
    "{nombre} ha devuelto el torrent en un formato que no se reconoce":
        "{nombre} returned the torrent in a format that is not recognised",
    "{nombre} ha devuelto tu perfil en un formato que no se reconoce":
        "{nombre} returned your profile in a format that is not recognised",
    "{nombre} ha devuelto las peticiones en un formato que no se reconoce":
        "{nombre} returned the requests in a format that is not recognised",
    "{nombre} tiene más de {max} páginas de peticiones abiertas; no se sincronizan":
        "{nombre} has more than {max} pages of open requests; they are not synced",
    "{nombre} ha devuelto la página {page} en un formato que no se reconoce":
        "{nombre} returned page {page} in a format that is not recognised",
    "{nombre} ha devuelto en la página {page} una que ya había dado: no avanza, y el recorrido se para sin "
    "guardar una lectura a medias":
        "{nombre} returned, as page {page}, one it had already sent: it does not advance, so the walk stops without "
        "saving a partial read",
    "El catálogo tiene más de {max_pages} páginas: no se guarda una lectura a medias":
        "The catalogue has more than {max_pages} pages: a partial read is not saved",
    "{nombre} pide una comprobación anti-bot desde esta IP; la API key no se ha llegado a probar":
        "{nombre} is asking for an anti-bot check from this IP; the API key was never tested",
    "{nombre} rechazó la API key en la última llamada: no se vuelve a probar sola hasta que la cambies o pruebes "
    "la conexión en Configuración":
        "{nombre} rejected the API key on the last call: it isn't tried again on its own until you change it or test "
        "the connection in Settings",
    "{nombre} no acepta la API key: no es válida o ha caducado":
        "{nombre} does not accept the API key: it is invalid or has expired",
    "{nombre} ha respondido 401 sin pasar por la API (¿un proxy que pide su propia autenticación?)":
        "{nombre} answered 401 without going through the API (a proxy asking for its own authentication?)",
    "{nombre} rechaza la petición: la cuenta no tiene permiso (¿ratio por debajo de 1?)":
        "{nombre} rejects the request: the account has no permission (ratio below 1?)",
    "{nombre} ha bloqueado la petición antes de llegar a la API (¿bloqueo de red o de la IP?)":
        "{nombre} blocked the request before it reached the API (a network or IP block?)",
    "{nombre} ha limitado las peticiones; prueba en unos minutos":
        "{nombre} has rate-limited the requests; try again in a few minutes",
    "{nombre}: se ha llegado al límite de peticiones por minuto de la API key; prueba dentro de {s} s":
        "{nombre}: the API key's per-minute request limit has been reached; try again in {s} s",
    # integrations/qbittorrent.py
    "Usuario o contraseña de qBittorrent incorrectos, o el puerto de la URL no coincide con el puerto en el que escucha su WebUI":
        "Wrong qBittorrent username or password, or the port in the URL is not the port its WebUI listens on",
    "qBittorrent rechazó la petición (403). ¿WebUI/host bien?":
        "qBittorrent rejected the request (403). Are the WebUI and host right?",
    "No se pudo conectar con qBittorrent: {motivo}": "Could not connect to qBittorrent: {motivo}",
    "Respuesta inesperada de qBittorrent: {cuerpo}": "Unexpected response from qBittorrent: {cuerpo}",
    "(vacía)": "(empty)",
    "URL de qBittorrent vacía": "The qBittorrent URL is empty",
    "La URL de qBittorrent no es válida": "The qBittorrent URL is not valid",
    "qBittorrent no está configurado": "qBittorrent is not configured",
    "Usuario o contraseña de qBittorrent incorrectos": "Wrong qBittorrent username or password",
    "No se pudo conectar con qBittorrent": "Could not connect to qBittorrent",
    "qBittorrent no devolvió la lista de torrents": "qBittorrent did not return the torrent list",
    # integrations/radarr.py, sonarr.py and tmdb.py
    "Radarr no ha devuelto la película {id}": "Radarr did not return movie {id}",
    "Radarr no ha devuelto la lista de películas": "Radarr did not return the movie list",
    "La cola de Radarr": "Radarr's queue",
    "El historial de Radarr": "Radarr's history",
    "Sonarr no ha devuelto la lista de series": "Sonarr did not return the series list",
    "Sonarr no ha devuelto la serie {id}": "Sonarr did not return series {id}",
    "Sonarr no ha devuelto los capítulos de la serie {id}": "Sonarr did not return the episodes of series {id}",
    "Sonarr no ha devuelto los archivos de la serie {id}": "Sonarr did not return the files of series {id}",
    "La cola de Sonarr": "Sonarr's queue",
    "El historial de Sonarr": "Sonarr's history",
    "API key incorrecta o permisos insuficientes": "Wrong API key or insufficient permissions",
    "TMDb API key no configurada": "TMDb API key not configured",
    "TMDb no tiene la ficha {kind}/{id}": "TMDb has no entry for {kind}/{id}",
    # services/integration_tests.py ("Test connection" in Settings)
    "Conexión correcta": "Connection successful",
    "Conexión correcta ({version})": "Connection successful ({version})",
    "Conecta, pero qBittorrent no encuentra la carpeta de subidas {rutas}: lo que tenga que sembrar desde ella no se "
    "sembrará. Los dos contenedores tienen que verla en la misma ruta (UPLOADRR_UPLOADS_DIR) y con permisos para leerla.":
        "It connects, but qBittorrent can't find the uploads folder {rutas}: whatever it should seed from there won't "
        "seed. Both containers must see it at the same path (UPLOADRR_UPLOADS_DIR) and be allowed to read it.",
    "qBittorrent no configurado": "qBittorrent is not configured",
    "Escribe la contraseña de qBittorrent: la guardada es de otra URL":
        "Type the qBittorrent password: the saved one is for another URL",
    "Escribe la API key: la guardada es de otra URL": "Type the API key: the saved one is for another URL",
    "No se pudo conectar": "Could not connect",
    "{label} responde, pero no se ha podido comprobar la API key":
        "{label} is responding, but the API key could not be checked",
    "{label} responde": "{label} is responding",
    "{label} no responde": "{label} is not responding",
    "API key de TMDb inválida o no autorizada": "The TMDb API key is invalid or not authorised",
    "Timeout al conectar con {nombre}": "Timeout connecting to {nombre}",
    "Error inesperado: {tipo}": "Unexpected error: {tipo}",
    "API key de {nombre} no configurada": "{nombre} API key not configured",
    "Ya hay una prueba de {nombre} en curso.": "A {nombre} test is already running.",
    "{nombre} ha respondido, pero no la API (¿mantenimiento o una comprobación anti-bot?)":
        "{nombre} responded, but not the API (maintenance or an anti-bot check?)",
    "Lectura correcta; el permiso de subida no se comprueba": "Read succeeded; the upload permission is not checked",
    "Se requiere conexión a BD para probar instancia guardada":
        "A database connection is required to test a saved instance",
    "Instancia {id} no encontrada o deshabilitada": "Instance {id} not found or disabled",
    "Tipo de instancia inválido: '{tipo}'. Debe ser 'radarr' o 'sonarr'":
        "Invalid instance type: '{tipo}'. It must be 'radarr' or 'sonarr'",
    "URL de la instancia no configurada": "Instance URL not configured",
    "API key de la instancia no configurada": "Instance API key not configured",
    "API key de {nombre} inválida o permisos insuficientes":
        "{nombre} API key is invalid or has insufficient permissions",
    "Ruta de Uploadrr (uploadrr.path) no configurada": "Uploadrr path (uploadrr.path) not configured",
    "Ruta de Uploadrr no existe o no es un directorio: {ruta}":
        "The Uploadrr path does not exist or is not a directory: {ruta}",
    "Script upload.py no encontrado en {ruta}": "Script upload.py not found in {ruta}",
    "uploadrr.python_path no existe: {ruta}": "uploadrr.python_path does not exist: {ruta}",
    "Ruta y script de Uploadrr encontrados, pero config.yaml no existe todavía":
        "Uploadrr path and script found, but config.yaml does not exist yet",
    "Ruta, script y config.yaml de Uploadrr encontrados": "Uploadrr path, script and config.yaml found",
    # web/api/setup.py and web/services/setup_service.py (setup wizard)
    "Ya existe un usuario administrador. Inicia sesión para continuar el setup.":
        "An administrator already exists. Log in to continue the setup.",
    "Usuario administrador '{usuario}' creado correctamente": "Administrator '{usuario}' created successfully",
    "API key de TMDb guardada correctamente": "TMDb API key saved successfully",
    "Configuración de qBittorrent guardada correctamente": "qBittorrent configuration saved successfully",
    "Paso de proveedores guardado correctamente": "Providers step saved successfully",
    "Proveedores de imágenes guardados correctamente": "Image providers saved successfully",
    "Configuración de eMuwarez guardada correctamente": "eMuwarez configuration saved successfully",
    "Instancia {tipo} '{nombre}' añadida con ID {id}": "{tipo} instance '{nombre}' added with ID {id}",
    "Setup completado. La aplicación está lista para usar.": "Setup complete. The application is ready to use.",
    "Ya existe un usuario administrador": "An administrator already exists",
    "La API key de TMDb no puede estar vacía": "The TMDb API key cannot be empty",
    "API key de TMDb inválida": "Invalid TMDb API key",
    "La API key de eMuwarez no puede estar vacía": "The eMuwarez API key cannot be empty",
    "API key de eMuwarez inválida": "Invalid eMuwarez API key",
    "Pasos pendientes: {pasos}": "Pending steps: {pasos}",
    # web/api/auth.py (login and change of credentials)
    "Demasiados intentos fallidos. Prueba de nuevo en {min} min.": "Too many failed attempts. Try again in {min} min.",
    "Usuario o contraseña incorrectos": "Wrong username or password",
    "No hay ningún cambio que aplicar.": "There is no change to apply.",
    "Otro cambio ha guardado otra URL mientras tanto: no se ha cambiado nada. Vuelve a abrir la instancia.":
        "Another change saved a different URL meanwhile: nothing was changed. Open the instance again.",
    "Otro cambio ha guardado otra URL de qBittorrent mientras tanto: no se ha guardado nada. Recarga la página y "
    "vuelve a intentarlo.":
        "Another change saved a different qBittorrent URL meanwhile: nothing was saved. Reload the page and try again.",
    "La contraseña ha cambiado mientras se guardaba: no se ha cambiado nada. Vuelve a intentarlo.":
        "The password changed while saving: nothing was changed. Try again.",
    "La contraseña actual no es correcta.": "The current password is not correct.",
    "Ese nombre de usuario ya está en uso.": "That username is already in use.",
    # web/schemas.py and web/security.py (form validators of setup and login)
    "El nombre de usuario no puede estar vacío": "The username cannot be empty",
    "El nombre de usuario debe tener al menos 3 caracteres": "The username must be at least 3 characters long",
    "La contraseña debe tener al menos 12 caracteres": "The password must be at least 12 characters long",
    "La contraseña debe contener al menos una letra minúscula": "The password must contain at least one lowercase letter",
    "La contraseña debe contener al menos una letra mayúscula": "The password must contain at least one uppercase letter",
    "La contraseña debe contener al menos un número": "The password must contain at least one digit",
    "La contraseña debe contener al menos un símbolo": "The password must contain at least one symbol",
    "El tipo debe ser 'radarr' o 'sonarr'": "The type must be 'radarr' or 'sonarr'",
    "La URL no puede estar vacía": "The URL cannot be empty",
    # web/schemas.py: the trailer pasted in the wizard's Resumen
    "El tráiler tiene que ser un enlace de YouTube.": "The trailer has to be a YouTube link.",
    "La URL debe empezar por http:// o https:// e incluir un host válido":
        "The URL must start with http:// or https:// and include a valid host",
    "La URL no puede llevar usuario ni contraseña (usuario:clave@)":
        "The URL cannot carry a username or password (user:password@)",
    "La URL no puede llevar parámetros (?) ni fragmento (#)":
        "The URL cannot carry parameters (?) or a fragment (#)",
    # web/body_limit.py
    "La petición pasa de {mb} MB": "The request is over {mb} MB",
}
