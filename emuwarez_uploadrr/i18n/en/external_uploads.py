"""services/external_uploads.py: the read-only report of uploads made outside eMuwarr that could go to other trackers."""

external_uploads: dict[str, str] = {
    "Aún no se han leído tus subidas de {tracker}: lo hace la tarea «Leer tus subidas».":
        "Your uploads on {tracker} haven't been read yet: the «Read your uploads» task does it.",
    "Ningún elemento de la biblioteca tiene este fichero.": "No library item has this file.",
    "No va a ningún otro tracker.": "It goes to no other tracker.",
    "Su torrent no está entero en qBittorrent ({status}, {pct} %).":
        "Its torrent is not whole in qBittorrent ({status}, {pct} %).",
    "Varios torrents de qBittorrent casan con esta subida: no se adivina cuál es.":
        "Several qBittorrent torrents match this upload: none is guessed.",
    "Ya hay una subida de esto a {tracker} (#{id}).": "There is already an upload of this to {tracker} (#{id}).",
    "Ya lo tienes subido a {tracker}.": "You already have it uploaded to {tracker}.",
    "qBittorrent lo siembra desde {path}, y eMuwarr no lo ve en esa ruta.":
        "qBittorrent seeds it from {path}, and eMuwarr can't see it at that path.",
    "qBittorrent no tiene ningún torrent que case con esta subida (por enlace, tamaño o nombre).":
        "qBittorrent has no torrent that matches this upload (by link, size or name).",
    "Reconocida solo por el tamaño: comprueba que es el mismo release que el de la biblioteca.":
        "Recognised by its size only: check that it is the same release as the library's.",
    "Reconocida solo por el tamaño y el nombre: comprueba que es el mismo release que el de la biblioteca.":
        "Recognised by its size and name only: check that it is the same release as the library's.",
    "Varios elementos de la biblioteca casan con este fichero: no se adivina cuál es.":
        "Several library items match this file: none is guessed.",
    "No se sabe si {tracker} ya la tiene: búscala antes de subirla.":
        "It isn't known whether {tracker} has it already: look it up before uploading it.",
    "Subida hecha fuera de eMuwarr ({tracker}, torrent {id}): se añade para subirla también a otros trackers con el "
    "contenido que siembra qBittorrent ({path}), sin tocarlo.":
        "Upload made outside eMuwarr ({tracker}, torrent {id}): added to upload it to other trackers too with the content "
        "qBittorrent seeds ({path}), without touching it.",
    "Ya no está entre tus subidas leídas de {tracker}, o qBittorrent no responde.":
        "It is no longer among your read uploads of {tracker}, or qBittorrent doesn't answer.",
    "Su contenido ({path}) está fuera de los allowed_roots configurados.":
        "Its content ({path}) is outside the configured allowed_roots.",
    "No va a {tracker}.": "It doesn't go to {tracker}.",
    "En la carpeta no se reconoce por su SxxEyy: {files}.": "Not recognised in the folder by its SxxEyy: {files}.",
    "Es una película en una carpeta: de momento solo se llevan a otros trackers las de un fichero, los discos "
    "completos y las temporadas.":
        "It is a movie in a folder: for now only single-file movies, full discs and seasons go to other trackers.",
    "Ya está en Subidas (#{id}): llévala a otros trackers desde allí, con «Subir también a…».":
        "It is already in Uploads (#{id}): take it to other trackers from there, with “Also upload to…”.",
    "Ha cambiado desde que la marcaste: mírala otra vez en la lista y vuelve a marcarla.":
        "It has changed since you ticked it: look at it again in the list and tick it again.",
    "La biblioteca ya no tiene lo que siembra qBittorrent ({files}): vuelve a abrir el informe.":
        "The library no longer has what qBittorrent seeds ({files}): open the report again.",
    "qBittorrent ya no siembra entero el torrent {hash}… de la subida hecha fuera de eMuwarr con «{name}»: "
    "la copia necesita sus mismas piezas.":
        "qBittorrent no longer seeds the whole torrent {hash}… of the upload made outside eMuwarr with “{name}”: "
        "the copy needs its very pieces.",
    "No se pudo encolar por un error inesperado: {error}": "It could not be queued because of an unexpected error: {error}",
    "qBittorrent lo siembra desde un enlace simbólico ({path}) fuera de la carpeta de subidas, y una subida no "
    "arranca desde ahí.":
        "qBittorrent seeds it from a symbolic link ({path}) outside the uploads folder, and an upload doesn't start "
        "from there.",
    "Hay una subida repetida: envía cada una una sola vez, con todos sus trackers.":
        "An upload is repeated: send each one only once, with all its trackers.",
}
