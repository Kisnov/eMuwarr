"""services/requests.py, request_readiness.py, compatibility.py and web/api/requests*.py: the Requests area."""

requests: dict[str, str] = {
    "Iniciando…": "Starting…",
    "Error": "Error",
    "{imported} peticiones importadas, {matched} cruces actualizados.":
        "{imported} requests imported, {matched} matches updated.",
    " {n} retiradas.": " {n} removed.",
    "Descargando peticiones…": "Downloading requests…",
    "Descargando peticiones de {nombre}…": "Downloading requests from {nombre}…",
    "Guardando peticiones…": "Saving requests…",
    "Cruzando con tu biblioteca…": "Matching against your library…",
    "Calculando qué está listo para subir…": "Working out what is ready to upload…",
    "Trayendo los pósters…": "Fetching the posters…",
    "Peticiones nuevas listas para subir": "New requests ready to upload",
    "Hay una petición nueva que ya puedes rellenar: {primeros}.":
        "There is a new request you can fill now: {primeros}.",
    "Hay {n} peticiones nuevas que ya puedes rellenar: {primeros}":
        "There are {n} new requests you can fill now: {primeros}",
    " y {resto} más.": " and {resto} more.",
    "La temporada no puede subirse como pack: algún capítulo no tiene castellano. "
    "Sus capítulos sí se pueden subir uno a uno.":
        "The season can't be uploaded as a pack: some episode has no Spanish. Its episodes can still be uploaded "
        "one by one.",
    "Copia de un grupo de otro tracker que no permite resubirla: {grupos}":
        "Copy from another tracker's group that forbids re-uploading it: {grupos}",
    "Tienes contenido compatible con {n} peticiones.": "You have content that is compatible with {n} requests.",
    "Tienes contenido compatible con esta petición de {otro}.":
        "You have content that is compatible with this request from {otro}.",
    "Tienes contenido compatible con esta petición.": "You have content that is compatible with this request.",
    "Petición #{rid}": "Request #{rid}",
    # request_readiness.py
    "disponible": "available",
    "archivo en disco": "file on disk",
    "sin bloqueo de cola": "no queue blockage",
    "sin error historial": "no history error",
    "nomenclatura ok": "naming OK",
    "preflight listo": "preflight ready",
    "petición reclamada por otro usuario en {tracker}": "request claimed by another user on {tracker}",
    "petición reclamada en {tracker}; no se sabe por quién y se trata como de otro":
        "request claimed on {tracker}; it is not known by whom and it is treated as another user's",
    "petición pendiente de aprobación en {tracker}": "request pending approval on {tracker}",
    "petición ya llena en {tracker}": "request already filled on {tracker}",
    "petición reclamada por ti": "request claimed by you",
    "ya existe en {tracker}": "already exists on {tracker}",
    "pendiente de importación ARR": "pending ARR import",
    "error de importación ARR": "ARR import error",
    "archivo no encontrado en disco": "file not found on disk",
    "error historial ARR: {error}": "ARR history error: {error}",
    "serie/temporada parcialmente disponible": "series/season partially available",
    "resolución": "resolution",
    "fuente": "source",
    "la copia no cumple lo pedido ({faltan})": "the copy does not meet the request ({faltan})",
    "sin castellano: ni el audio ni los subtítulos están en castellano":
        "no Spanish: neither the audio nor the subtitles are in Spanish",
    "copia de un grupo de otro tracker que no permite resubirla: {grupos}":
        "copy from another tracker's group that forbids re-uploading it: {grupos}",
    "Petición {id} no encontrada": "Request {id} not found",
    "sin candidato local": "no local candidate",
    "sin candidato local en biblioteca": "no local candidate in the library",
    # compatibility.py
    "Coincidencia por ID (TMDb/IMDb)": "Matched by ID (TMDb/IMDb)",
    "Coincidencia por título": "Matched by title",
    "Sin restricción de resolución": "No resolution restriction",
    "Sin restricción de source": "No source restriction",
    "N/D": "N/A",
    "Resolución satisface: local={local} ≥ pedido={pedido}": "Resolution satisfied: local={local} ≥ requested={pedido}",
    "Resolución no satisface: local={local} < pedido={pedido}":
        "Resolution not satisfied: local={local} < requested={pedido}",
    "Source satisface: local={local} ≥ pedido={pedido}": "Source satisfied: local={local} ≥ requested={pedido}",
    "Source no satisface: local={local} < pedido={pedido}": "Source not satisfied: local={local} < requested={pedido}",
    # web/api
    "Peticiones actualizadas recientemente. Disponible en {mins}m {secs}s.":
        "Requests were updated recently. Available in {mins}m {secs}s.",
    "Sincronizando las peticiones…": "Syncing the requests…",
    "Petición no encontrada": "Request not found",
    "Petición {id} marcada como revisada": "Request {id} marked as reviewed",
    "Readiness recalculado: {n} peticiones, {errors} errores": "Readiness recalculated: {n} requests, {errors} errors",
    "Readiness no calculado para esta petición": "Readiness not calculated for this request",
    "No encontrada": "Not found",
    # web/api/auto_requests.py
    "Elige eMuwarez o un tracker con su clave de API puesta en Configuración.":
        "Choose eMuwarez or a tracker whose API key is set in Settings.",
    "Los días deben estar entre 1 y 365.": "Days must be between 1 and 365.",
    "La recompensa mínima es de 100 de bonus.": "The minimum bounty is 100 bonus points.",
    "Ese tracker no da sus peticiones por la API, así que no se sabe qué hay ya pedido: elige otro.":
        "That tracker's API doesn't list its requests, so there is no telling what is already asked: choose another.",
    "Ese tracker no tiene ese tipo.": "That tracker has no such type.",
    "Ese tracker no tiene esa resolución.": "That tracker has no such resolution.",
    "Valor no válido en las peticiones automáticas: {campo}.": "Invalid value in automatic requests: {campo}.",
    "⬆️ Subir: {url}": "⬆️ Upload: {url}",
    "No hay peticiones nuevas que resumir": "No new requests to summarise",
    "Ninguna de las peticiones apuntadas se puede rellenar ya": "None of the noted requests can be filled any more",
    "Resumen de peticiones": "Requests digest",
    "Puedes rellenar una petición:": "You can fill one request:",
    "Puedes rellenar {n} peticiones:": "You can fill {n} requests:",
    "Y {resto} más.": "And {resto} more.",
    "Todas en Peticiones: {url}": "All of them in Requests: {url}",
    "Resumen enviado con {n} peticiones": "Digest sent with {n} requests",
    "El resumen diario está desactivado (Ajustes → Notificaciones)":
        "The daily digest is off (Settings → Notifications)",
    "Ningún canal tiene marcado un aviso de peticiones: no se ha enviado":
        "No channel has a request notice ticked: nothing was sent",
    "Discord y Telegram no aceptaron el resumen: se reintentará en el siguiente":
        "Discord and Telegram did not take the digest: it will be retried with the next one",
    'te falta 1 capítulo: {lista}': 'you are missing 1 episode: {lista}',
    'te faltan {n} capítulos: {lista}': 'you are missing {n} episodes: {lista}',
    'temporada {season}: {episodes}': 'season {season}: {episodes}',
}
