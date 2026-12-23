"""web/api/settings.py and services/ajustes_registro.py: the validation errors of PUT /api/settings."""

settings_api: dict[str, str] = {
    "El puerto debe ser un número entre 1 y 65535": "The port must be a number from 1 to 65535",
    "La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido":
        "The qBittorrent URL must start with http:// or https:// and include a valid host",
    "La URL pública de qBittorrent debe empezar por http:// o https://, incluir un host válido y no llevar usuario ni contraseña":
        "The public qBittorrent URL must start with http:// or https://, include a valid host and carry no username "
        "or password",
    "La URL de qBittorrent no puede llevar usuario ni contraseña: escríbelos en sus campos":
        "The qBittorrent URL cannot carry a username or password: type them in their own fields",
    "uploadrr_runtime_type inválido: '{valor}'. Debe ser uno de: {opciones}":
        "Invalid uploadrr_runtime_type: '{valor}'. It must be one of: {opciones}",
    "{campo} debe ser un entero positivo": "{campo} must be a positive integer",
    "{campo} debe ser un entero mayor o igual que {minimo}": "{campo} must be an integer greater than or equal to {minimo}",
    "{campo} debe ser uno de {opciones}": "{campo} must be one of {opciones}",
    "default_release_tag no puede estar vacío": "default_release_tag cannot be empty",
    "default_release_tag no puede tener / ni \\": "default_release_tag cannot contain / or \\",
    "upload_tags no puede tener tags vacíos": "upload_tags cannot contain empty tags",
    "upload_tags no puede tener / ni \\": "upload_tags cannot contain / or \\",
    "Códigos de provider inválidos: {codigos}": "Invalid provider codes: {codigos}",
    "provider_priority_order contiene duplicados": "provider_priority_order contains duplicates",
    "marcas_por_tracker: trackers desconocidos: {trackers}": "marcas_por_tracker: unknown trackers: {trackers}",
    "La API key de TMDb es obligatoria: no se puede guardar vacía":
        "The TMDb API key is required: it cannot be saved empty",
    "La API key de eMuwarez es obligatoria: no se puede guardar vacía":
        "The eMuwarez API key is required: it cannot be saved empty",
    "tracker_api_keys: trackers desconocidos: {trackers}": "tracker_api_keys: unknown trackers: {trackers}",
    "No se puede quitar: {nombres}": "Cannot remove: {nombres}",
    "API key de TMDb inválida: {motivo}": "Invalid TMDb API key: {motivo}",
    "No se ha guardado la API key de eMuwarez: {motivo}": "The eMuwarez API key was not saved: {motivo}",
    "La dirección de eMuwarr debe empezar por http:// o https://, incluir un host válido y no llevar usuario, contraseña, «?» ni «#»":
        "eMuwarr's address must start with http:// or https://, include a valid host and carry no username, password, "
        "«?» or «#»",
}
