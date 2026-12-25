"""Catalan texts for this area, mirroring en/settings_api.py, keyed by the Spanish text."""

settings_api: dict[str, str] = {
    'La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido': "L'URL de qBittorrent ha de començar per http:// o https:// i incloure un host vàlid",
    'La URL pública de qBittorrent debe empezar por http:// o https://, incluir un host válido y no llevar usuario ni contraseña': "L'URL pública de qBittorrent ha de començar per http:// o https://, incloure un host vàlid i no portar usuari ni contrasenya",
    'La URL de qBittorrent no puede llevar usuario ni contraseña: escríbelos en sus campos': "L'URL de qBittorrent no pot portar usuari ni contrasenya: escriu-los als seus camps",
    '{campo} debe ser un entero positivo': '{campo} ha de ser un enter positiu',
    '{campo} debe ser un entero mayor o igual que {minimo}': '{campo} ha de ser un enter més gran o igual que {minimo}',
    '{campo} debe ser uno de {opciones}': "{campo} ha de ser un d'aquests: {opciones}",
    'default_release_tag no puede estar vacío': 'default_release_tag no pot estar buit',
    'default_release_tag no puede tener / ni \\': 'default_release_tag no pot contenir / ni \\',
    'upload_tags no puede tener tags vacíos': 'upload_tags no pot contenir tags buits',
    'upload_tags no puede tener / ni \\': 'upload_tags no pot contenir / ni \\',
    'Códigos de provider inválidos: {codigos}': 'Codis de proveïdor no vàlids: {codigos}',
    'provider_priority_order contiene duplicados': 'provider_priority_order conté duplicats',
    'marcas_por_tracker: trackers desconocidos: {trackers}': 'marcas_por_tracker: trackers desconeguts: {trackers}',
    'La API key de TMDb es obligatoria: no se puede guardar vacía': "L'API key de TMDb és obligatòria: no es pot desar buida",
    'tracker_paused: trackers desconocidos: {trackers}': 'tracker_paused: trackers desconeguts: {trackers}',
    '{nombre} no puede ser el tracker principal: hace falta su clave y que se pueda subir allí.':
        "{nombre} no pot ser el tracker principal: cal la seva clau i que s'hi pugui pujar.",
    'tracker_api_keys: trackers desconocidos: {trackers}': 'tracker_api_keys: trackers desconeguts: {trackers}',
    'No se puede quitar: {nombres}': 'No es pot treure: {nombres}',
    'API key de TMDb inválida: {motivo}': 'API key de TMDb no vàlida: {motivo}',
    'No se ha guardado la API key de eMuwarez: {motivo}': "No s'ha desat l'API key d'eMuwarez: {motivo}",
    'La dirección de eMuwarr debe empezar por http:// o https://, incluir un host válido y no llevar usuario, contraseña, «?» ni «#»': "L'adreça d'eMuwarr ha de començar per http:// o https://, incloure un host vàlid i no portar usuari, contrasenya, «?» ni «#»",
    'El puerto debe ser un número entre 1 y 65535': 'El port ha de ser un nombre entre 1 i 65535',
}
