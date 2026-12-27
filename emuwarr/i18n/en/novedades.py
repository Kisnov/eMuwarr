"""services/novedades.py: the «what's new» pop-up shown after an update."""

novedades: dict[str, str] = {
    "Asistente de IA opcional": "Optional AI assistant",
    "Sugiere el título de los ficheros difíciles de las carpetas manuales.":
        "Suggests the title of the hard files in manual folders.",
    "Avisos de peticiones con enlace para subir": "Request notices with an upload link",
    "En Discord y Telegram, y también en un resumen diario.": "On Discord and Telegram, and also in a daily digest.",
    "Servidor MCP": "MCP server",
    "Pregúntale a una IA por tu biblioteca, tus peticiones y tus subidas.":
        "Ask an AI about your library, your requests and your uploads.",
    "Carpeta de entrada": "Intake folder",
    "Prepara lo nuevo y avisa cuando está listo para subir.": "Prepares what is new and tells you when it is ready to upload.",
    "Novedades al actualizar": "What's new after updating",
    "Esta ventana: la primera vez que abres la web tras actualizar, te cuenta qué ha cambiado.":
        "This window: the first time you open the web UI after updating, it tells you what changed.",
    "Subir a otros trackers lo subido fuera": "Upload to other trackers what was uploaded elsewhere",
    "En «Subidas hechas fuera» marcas las que quieras y se suben a otros trackers con el mismo fichero, en un lote.":
        "In «Subidas hechas fuera» tick the ones you want and they are uploaded to other trackers with the same file, in one batch.",
    "Aviso de capturas que ya no cargan": "Notice of screenshots that no longer load",
    "Una tarea semanal te avisa de las capturas de subidas antiguas que han dejado de funcionar.":
        "A weekly task warns you about screenshots of old uploads that stopped working.",
    "Menos fallos": "Fewer bugs",
    "Las tareas sin nada que hacer ya no se ejecutan, el Panel no falla con el perfil de algunos trackers e Ideas muestra el grupo de release de las temporadas.":
        "Tasks with nothing to do no longer run, the Panel no longer fails on some trackers' profile and Ideas shows the release group of seasons.",
    "Interfaz en catalán": "Interface in Catalan",
    "Elige el idioma en Ajustes: castellano, inglés o catalán.": "Pick the language in Settings: Spanish, English or Catalan.",
    "Subir también a otros trackers": "Upload also to other trackers",
    "En Subidas, la vista «Subidas hechas fuera» lleva cada subida a otros trackers con el mismo fichero.":
        "In Uploads, the «Subidas hechas fuera» view takes each upload to other trackers with the same file.",
    "Avisos de tus subidas": "Notices about your uploads",
    "Te avisa cuando el tracker aprueba una subida o la quita, y si qBittorrent no ve la carpeta de subidas.":
        "Tells you when the tracker approves or removes an upload, and if qBittorrent cannot see the uploads folder.",
    "Resumen más claro": "Clearer summary",
    "Antes de subir ves qué incumple cada tracker y puedes revisar el nombre y la descripción de cada uno.":
        "Before uploading you see what each tracker's rules are broken by, and you can review the name and description for each one.",
    "Nombres rehechos sin MediaInfo, capturas de archivos enlazados y una subida ya publicada no se reintenta.":
        "Names rebuilt without MediaInfo, screenshots of linked files, and an upload already published is not retried.",
    "Pausar un tracker": "Pause a tracker",
    "En Configuración, un tracker en pausa no se lee ni recibe subidas, y no hay que quitarlo ni volver a configurarlo.":
        "In Settings, a paused tracker is not read and gets no uploads, with no need to remove it and set it up again.",
    "Ningún tracker es obligatorio": "No tracker is mandatory",
    "La aplicación funciona con cualquiera de ellos, también al instalarla.":
        "The app works with any of them, from setup on.",
    "Trackers en inglés": "English-language trackers",
    "Cada uno recibe el nombre y la descripción que pide su guía, y sigue su propia norma de idioma.":
        "Each one gets the name and description its guide asks for, and follows its own language rule.",
    "Una carpeta por tracker": "One folder per tracker",
    "En la carpeta de subidas cada tracker tiene la suya, con enlaces duros que no ocupan más disco.":
        "Each tracker has its own in the uploads folder, with hard links that take no extra disk space.",
    "Mejores capturas en vídeo entrelazado u oscuro, la Biblioteca filtra mejor y una subida completada ya no se da por fallida.":
        "Better screenshots on interlaced or dark video, the Library filters better and a completed upload is no longer marked as failed.",
    "Tracker principal": "Main tracker",
    "Elígelo en Configuración → Subida. Todos los trackers están además en una sola lista.": "Choose it in Settings → Upload. All trackers are also in a single list.",
    "Tres temas nuevos": "Three new themes",
    "Lavanda, Café y Claro (beta), para elegir en Configuración.": "Lavender, Coffee and Light (beta), to pick in Settings.",
    "Cómo va cada subida": "How each upload is doing",
    "El detalle enseña seeders, leechers y descargas en su tracker, también en las subidas que ya tenías.": "The detail shows seeders, leechers and downloads on its tracker, also for uploads you already had.",
    "Carpetas manuales": "Manual folders",
    "Las que están fuera de las rutas permitidas (por defecto /data) ya no se escanean hasta que las añadas en Configuración → Acceso a la biblioteca. No se pierde ningún título.": "Those outside the allowed paths (/data by default) are no longer scanned until you add them in Settings → Library access. No title is lost.",
    "Si un tracker desaparece": "If a tracker disappears",
    "Figura como cerrado: no se le vuelve a llamar y lo que tenías allí se conserva.": "It shows as closed: it is not called again and what you had there is kept.",
    "Más seguridad": "More security",
    "Las imágenes de Docker van firmadas, para comprobar su origen, con mejoras de seguridad y arreglos.": "Docker images are signed, so you can check where they come from, with security improvements and fixes.",
}
