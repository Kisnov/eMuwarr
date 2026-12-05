"""services/mkv_remux.py and mkv_title.py: the track remux plan and the internal MKV title (messages, reasons and errors
shown in the UI or stored with the job). The track names written into the file (“Español (Castellano)”, “Forzado”…) are
product data and stay as they are; trailer_check.py has no user-facing text. “The file … is not accessible” has to keep
the batch brake's marker (batches._APP_MARKERS); test_i18n.py checks it."""

checks_mkv: dict[str, str] = {
    # mkv_remux.py: availability and reading
    "mkvmerge no encontrado en PATH (instala mkvtoolnix)": "mkvmerge not found in PATH (install mkvtoolnix)",
    "mkvmerge no encontrado al ejecutar.": "mkvmerge not found when running it.",
    "mkvmerge -J agotó el timeout de 60s.": "mkvmerge -J timed out after 60s.",
    "Salida de mkvmerge -J no es JSON válido.": "The output of mkvmerge -J is not valid JSON.",
    "mkvmerge no reconoce el archivo o no tiene pistas (¿vacío o dañado?).":
        "mkvmerge does not recognise the file or it has no tracks (empty or damaged?).",
    # mkv_remux.py: the plan
    "El elemento no tiene ningún archivo (ni preparado ni original) para operar.":
        "The item has no file (neither prepared nor original) to work on.",
    "El archivo no es .mkv: {suffix}": "The file is not .mkv: {suffix}",
    "El archivo no existe o no es accesible: {path}": "The file does not exist or is not accessible: {path}",
    "mkvmerge no está instalado. Instala mkvtoolnix para reordenar/renombrar pistas.":
        "mkvmerge is not installed. Install mkvtoolnix to reorder/rename tracks.",
    "mkvmerge -J falló: {error}": "mkvmerge -J failed: {error}",
    "mkvmerge no encontró pistas en el archivo.": "mkvmerge found no tracks in the file.",
    "El archivo no tiene pistas de audio.": "The file has no audio tracks.",
    "Las pistas ya están en el orden y con los nombres correctos; no hay nada que aplicar.":
        "The tracks are already in the right order with the right names; there is nothing to apply.",
    # mkv_remux.py: applying it
    "Para reordenar/renombrar pistas debes confirmar escribiendo: {token}":
        "To reorder/rename tracks you must confirm by typing: {token}",
    "Renombrar/Ordenar pistas está en Ninguno: el archivo se sube sin tocar.":
        "Rename/Sort tracks is set to None: the file is uploaded untouched.",
    "El archivo no existe: {path}": "The file does not exist: {path}",
    "No se edita {name}: {reason}.": "{name} is not edited: {reason}.",
    "mkvpropedit no encontrado al ejecutar (instala mkvtoolnix).":
        "mkvpropedit not found when running it (install mkvtoolnix).",
    "mkvpropedit agotó el timeout de 300s.": "mkvpropedit timed out after 300s.",
    "mkvpropedit falló: {output}": "mkvpropedit failed: {output}",
    "El servidor se está apagando; no se lanza mkvmerge.": "The server is shutting down; mkvmerge is not launched.",
    "mkvmerge agotó el timeout (30 min).": "mkvmerge timed out (30 min).",
    "{name} cambió mientras se reordenaba; no se sustituye.":
        "{name} changed while it was being reordered; it is not replaced.",
    "No hay espacio para reordenar {name}: hacen falta {needed} y quedan {free} libres en {folder}.":
        "There is not enough space to reorder {name}: {needed} needed and {free} free in {folder}.",
    # mkv_title.py
    "mkvpropedit no encontrado en PATH": "mkvpropedit not found in PATH",
    "Renombrar/Ordenar pistas está en Ninguno: no se toca el título interno.":
        "Rename/Sort tracks is set to None: the internal title is not touched.",
    "No hay prepared_path disponible. Aplica la nomenclatura primero.":
        "No prepared_path available. Apply the naming first.",
    "mkvpropedit no está instalado. Instala mkvtoolnix para aplicar el título interno.":
        "mkvpropedit is not installed. Install mkvtoolnix to apply the internal title.",
    "El archivo preparado no existe todavía en disco: {path}":
        "The prepared file does not exist on disk yet: {path}",
    "Para aplicar el título MKV debes confirmar escribiendo: {token}":
        "To apply the MKV title you must confirm by typing: {token}",
    "mkvpropedit no disponible en el sistema.": "mkvpropedit is not available on the system.",
    "mkvpropedit no encontrado al ejecutar.": "mkvpropedit not found when running it.",
    "mkvpropedit agotó el timeout de 60s.": "mkvpropedit timed out after 60s.",
    "mkvpropedit salió con código {code}": "mkvpropedit exited with code {code}",
}
