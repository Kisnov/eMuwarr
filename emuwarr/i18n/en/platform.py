"""Platform texts: session and widget-key errors, the generic 500, form validation, Maintenance, image hosts, the
version check and the "Test connection" request errors."""

platform: dict[str, str] = {
    # web/dependencies.py and web/errors.py
    "La base de datos no responde. Inténtalo de nuevo en unos segundos.":
        "The database is not responding. Try again in a few seconds.",
    "Autenticación requerida. Incluye el token en Authorization: Bearer <token>":
        "Authentication required. Include the token in Authorization: Bearer <token>",
    "Token inválido o expirado": "Invalid or expired token",
    "El widget no está activado. Genera su clave en Configuración.":
        "The widget is not enabled. Generate its key in Settings.",
    "Clave del widget ausente o no válida. Envíala en X-Api-Key o en Authorization: Bearer.":
        "Widget key missing or invalid. Send it in X-Api-Key or in Authorization: Bearer.",
    "Error interno: el detalle está en los logs": "Internal error: the details are in the logs",
    # web/schemas.py
    "La API key no puede estar vacía": "The API key cannot be empty",
    "El tipo debe ser uno de: {tipos}": "The type must be one of: {tipos}",
    "El nombre no puede estar vacío": "The name cannot be empty",
    "El nombre no puede superar los 15 caracteres": "The name cannot be longer than 15 characters",
    "La ruta de la carpeta debe ser absoluta (empieza por /)": "The folder path must be absolute (start with /)",
    "La fecha de alta debe ser YYYY-MM-DD": "The join date must be YYYY-MM-DD",
    "La fecha de alta no puede ser futura": "The join date cannot be in the future",
    "Solo un objetivo de cada tipo": "Only one goal of each type",
    # web/api/diagnostics.py, notifications.py and integration_tests.py
    "Job no encontrado.": "Upload not found.",
    "No puede haber más bloqueadas que elementos.": "There cannot be more blocked items than items.",
    "Tracker desconocido: {tracker}": "Unknown tracker: {tracker}",
    "kind debe ser 'radarr' o 'sonarr'": "kind must be 'radarr' or 'sonarr'",
    "base_url y api_key son obligatorios si no se especifica instance_id":
        "base_url and api_key are required when instance_id is not given",
    # web/api/maintenance.py and services/maintenance_service.py
    "No hay ningún backup con ese nombre": "There is no backup with that name",
    "Backup no encontrado: {name}": "Backup not found: {name}",
    "BD no encontrada: {db}": "Database not found: {db}",
    "No se pudo leer el estado de la base": "Could not read the database status",
    "Integridad OK": "Integrity OK",
    "Problemas encontrados: {results}": "Problems found: {results}",
    "No se pudo comprobar la integridad de la base": "Could not check the database integrity",
    "Confirmación requerida: pasa confirmation='{confirmation}'":
        "Confirmation required: pass confirmation='{confirmation}'",
    "Previsualización — ~{bytes} bytes liberables ({pages} páginas libres). VACUUM no ejecutado.":
        "Preview — ~{bytes} bytes can be freed ({pages} free pages). VACUUM not run.",
    "No se pudo compactar la base": "Could not compact the database",
    "VACUUM completado, pero una lectura en curso no ha dejado liberar el espacio. Vuelve a ejecutarlo en un momento":
        "VACUUM completed, but a read in progress kept the space from being freed. Run it again in a moment",
    "VACUUM completado. Liberados {bytes} bytes": "VACUUM completed. Freed {bytes} bytes",
    # services/image_hosts.py
    "No se pudo comprobar: {error}": "Could not check: {error}",
    "Respuesta inesperada (HTTP {status})": "Unexpected response (HTTP {status})",
    "API key no válida": "Invalid API key",
    "No se pudo comprobar (HTTP {status})": "Could not check (HTTP {status})",
    "Host desconocido: {host}": "Unknown host: {host}",
    "{label} necesita una API key": "{label} needs an API key",
    "API key no válida: {error}": "Invalid API key: {error}",
    "No responde: {error}": "Not responding: {error}",
    # services/version_info.py
    "El manifiesto de versiones no existe todavía.": "The version manifest does not exist yet.",
    "El manifiesto respondió {status}.": "The manifest returned {status}.",
    "No se pudo consultar el manifiesto: {motivo}": "Could not query the manifest: {motivo}",
    "No se pudo leer el manifiesto: {error}": "Could not read the manifest: {error}",
    "Esta build no lleva sellado el commit, así que no hay con qué comparar "
    "(pasa al ejecutar desde el código fuente en vez de desde la imagen).":
        "This build does not have its commit stamped, so there is nothing to compare against "
        "(this happens when running from the source code instead of the image).",
    "El manifiesto no dice qué commit es el último.": "The manifest does not say which commit is the latest.",
    # services/uploadrr_yaml.py
    "No se entiende la forma de TRACKERS.{tracker} del config.yaml: tiene que ir como en el de ejemplo, "
    "«{tracker}:» con dos espacios delante y sus claves debajo, con cuatro":
        "The shape of TRACKERS.{tracker} in config.yaml is not understood: it has to be like the example one, "
        "«{tracker}:» with two spaces in front and its keys below, with four",
    # web/api/mcp.py
    "No es un host válido: {host}.": "Not a valid host: {host}.",
    "Permiso desconocido: {scope}.": "Unknown permission: {scope}.",
    "Ponle un nombre de 1 a {n} caracteres (el cliente que lo usará).":
        "Give it a name of 1 to {n} characters (the client that will use it).",
    "Ese token ya no existe.": "That token no longer exists.",
}
