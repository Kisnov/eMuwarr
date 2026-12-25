"""Pre-upload checks for the "Subida a eMuwarez" step.

Runs a sequence of checks and STOPS at the first failure (fail-fast) so the
network services — especially eMuwarez, which goes last — are never hit until
everything local passes. Returns each check's result for a styled checklist,
plus a `ready` flag that's only true when every check passed.
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
from typing import Optional, Sequence

# Live progress of a running checks call, so the UI can reveal each check as
# it completes (some — qBittorrent, image hosts, eMuwarez — are real network
# calls; the whole sequence has been observed taking ~30s) instead of showing
# nothing until the whole POST resolves. Keyed by item_id: only one checks run
# per item makes sense at a time. Single-process app → an in-memory dict is
# enough, same pattern as services/library.py's sync progress.
_CHECKS_LOCK = threading.Lock()
_CHECKS_PROGRESS: dict[int, dict] = {}

from ..i18n import N_, t
from .events import EVENT_CHECKS, publish
from .trackers import POR_DEFECTO


def get_checks_progress(item_id: int) -> dict:
    with _CHECKS_LOCK:
        return dict(_CHECKS_PROGRESS.get(item_id, {"checks": [], "done": False, "ready": False}))


def _set_checks_progress(item_id: int, *, checks: list[dict], done: bool = False, ready: bool = False) -> None:
    with _CHECKS_LOCK:
        _CHECKS_PROGRESS[item_id] = {"checks": list(checks), "done": done, "ready": ready}
    # Único escritor del progreso, así que basta con avisar aquí. Sin agrupar:
    # cada comprobación tarda lo suyo (hay llamadas a eMuwarez, a qBittorrent,
    # al disco), así que esto no sale a chorro — son unas pocas por elemento.
    publish(EVENT_CHECKS, {"item_id": item_id, "done": done})


# Las comprobaciones se parten en dos grupos porque no todas dependen de lo
# mismo. Las de CONTENIDO miran el elemento concreto (¿se puede armar el pack?
# ¿se puede renombrar? ¿tiene castellano?) y hay que hacerlas una por
# elemento. Las de ENTORNO miran la máquina y los servicios (directorio de
# salida, qBittorrent, hosts de imágenes, eMuwarez) y dan lo mismo para todos:
# con 30 capítulos elegidos, preguntarle 30 veces a eMuwarez si está vivo no
# aporta nada y multiplica por 30 la espera.
CONTENT_CHECK_IDS = ("accesible", "season_pack", "idioma_audio", "capitulos_accesibles",
                     "carpeta_subida", "renameable", "formato", "subible", "spanish", "source", "tipo")
ENVIRONMENT_CHECK_IDS = ("output", "qbittorrent", "imghosts", "emuwarez")
# Another destination tracker's connection check is «tracker_<id>» (check_id_de), after eMuwarez's.
TRACKER_CHECK_PREFIX = "tracker_"


def copia_no_subible_de(conn: sqlite3.Connection, item_id: int) -> tuple[Optional[str], Optional[str]]:
    """tracker_rules.unuploadable_copy de un elemento; de una temporada, el primer capítulo con cada cosa."""
    from .tracker_rules import unuploadable_copy
    fila = conn.execute("SELECT item_type, quality, path FROM library_items WHERE id = ?", (item_id,)).fetchone()
    if not fila:
        return None, None
    if fila["item_type"] != "season":
        return unuploadable_copy(fila["quality"], fila["path"])
    motivo = aviso = None
    for ep in conn.execute("SELECT episode_number, quality, path FROM library_items WHERE parent_id = ? AND "
                           "item_type = 'episode' AND path IS NOT NULL ORDER BY episode_number", (item_id,)):
        m, a = unuploadable_copy(ep["quality"], ep["path"])
        motivo = motivo or (m and t("Capítulo {episode}: {reason}", episode=ep["episode_number"], reason=m))
        aviso = aviso or (a and t("Capítulo {episode}: {reason}", episode=ep["episode_number"], reason=a))
    return motivo, aviso


def _se_puede_leer(ruta: str | None) -> bool:
    """Si el fichero existe y se puede abrir para lectura.

    `os.access(R_OK)` no basta: con un montaje remoto caído puede decir que sí
    y fallar al abrirlo de verdad, que es justo el caso que se quiere pillar.
    """
    if not ruta:
        return False
    try:
        if not os.path.isfile(ruta):
            return False
        with open(ruta, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


# Con las pistas en «Ninguno», «Ver pistas» no deja elegir el idioma: lo que hay que cambiar para poder.
_EN_NINGUNO = N_(" Con «Renombrar/Ordenar pistas» en «Ninguno» (Configuración) no se puede poner: cámbialo para elegirlo.")
# Uploading a full disc (Full BluRay, FDVD) is in beta: tried on synthetic discs only, never on a real one.
_DISCO_BETA = N_("Subir un disco completo (Full BluRay o FDVD) es nuevo y solo se ha probado con discos de prueba, no con "
                 "uno real. Revisa el nombre antes de subirlo y, ya en el tracker, el BDInfo o el MediaInfo, las "
                 "capturas y el torrent. No renombres ni organices la carpeta del disco desde Radarr: cambiaría el "
                 "nombre de sus ficheros y el disco dejaría de valer.")


def _track_label(finding: dict) -> str:
    position = finding.get("position")
    if finding.get("track") == "audio":
        return t("la pista de audio {n}", n=position)
    if finding.get("track") == "subtitles":
        return t("el subtítulo {n}", n=position)
    return t("la pista de vídeo")


def _clip(text: str, limit: int = 80) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


_SPAM_FIX = N_("Preparar la subida no lo quita: límpialo con MKVToolNix en el original o en una copia, nunca en un "
              "archivo que se esté sembrando.")


def spam_notice(findings: list[dict], *, renames_tracks: bool, rewrites_title: bool,
                own_group: str | None = None) -> str:
    """The yellow check's text for services/spam_signatures.py's findings, or "" when nothing is left to say."""
    sentences = spam_sentences(findings, renames_tracks=renames_tracks, rewrites_title=rewrites_title,
                               own_group=own_group)
    return " ".join([*sentences, t(_SPAM_FIX)]) if sentences else ""


def spam_sentences(findings: list[dict], *, renames_tracks: bool, rewrites_title: bool,
                   own_group: str | None = None) -> list[str]:
    """One sentence per finding of services/spam_signatures.py that will still be there after preparing the upload.

    The internal title and the track names are rewritten when the file is prepared (unless «Pistas» says otherwise),
    so those findings only count when they would stay. An advert subtitle stays whatever its new name: its content
    is the advert. The user's own group in a credit («Encoded by GRUPO») is not someone else's signature; a site,
    channel or handle that happens to contain it still is."""
    group = (own_group or "").strip().lower()
    sentences: list[str] = []
    for f in findings:
        if (group and f.get("rule") == "credit" and f.get("kind") != "ad_subtitle"
                and re.search(r"(?<![a-z0-9])" + re.escape(group) + r"(?![a-z0-9])", str(f.get("match") or "").lower())):
            continue
        kind, value, match = f.get("kind"), _clip(f.get("value") or ""), _clip(f.get("match") or "")
        # MediaInfo joins the segment title and a global TITLE tag with " / "; preparation only rewrites the first.
        if kind == "title" and (not rewrites_title or " / " in str(f.get("value") or "")):
            sentences.append(t("El título interno «{value}» lleva «{match}».", value=value, match=match))
        elif kind == "track_name" and not renames_tracks:
            sentences.append(t("El nombre de {track}, «{value}», lleva «{match}».", track=_track_label(f),
                               value=value, match=match))
        elif kind == "tag":
            sentences.append(t("La etiqueta {name} lleva «{match}».", name=f.get("name"), match=match))
        elif kind == "attachment":
            sentences.append(t("El adjunto «{value}» lleva «{match}».", value=value, match=match))
        elif kind == "ad_subtitle":
            sentences.append(t("Parece un anuncio, no un subtítulo: {track} («{value}», una línea).",
                               track=_track_label(f), value=value) if f.get("lines") == 1 else
                             t("Parece un anuncio, no un subtítulo: {track} («{value}», {lines} líneas).",
                               track=_track_label(f), value=value, lines=f.get("lines")))
    return sentences


def _edits_apply(conn: sqlite3.Connection, path: str, link: dict) -> bool:
    """Whether preparing the upload will surely rewrite the internal title and track names: only on a file nobody
    else links to that can be written. Not through a symbolic link to another disk, and not on a shared file, whose
    edits go to a reflink copy that ext4 and most NAS disks can't make (or that «No hacer nunca copias reflink» rules
    out): there the notice keeps them, better a notice too many than a signature uploaded without one."""
    if link.get("tipo") == "simbólico":
        return False
    try:
        shared = os.stat(path).st_nlink > 1
    except OSError:
        return False
    return not shared and os.access(path, os.W_OK) and os.access(os.path.dirname(path) or ".", os.W_OK)


def _unwritable_tags(conn: sqlite3.Connection, path: str, tracks: list[int],
                     target: str | None = None) -> tuple[str, str] | None:
    """(message, `fix`) when the language of those untagged audio tracks could not be written in `path`, whether it is
    chosen or read from their names: the job would only find out after preparing it. None if it can. `target`: where it
    would be prepared (upload_queue.upload_target), if known."""
    from .upload_queue import why_tags_stay_unwritten
    why = why_tags_stay_unwritten(path, conn, target) if tracks else None
    return why and (t("La pista de audio {tracks} no tiene idioma (und) y no se puede escribir en el archivo: {reason}",
                      tracks=", ".join(map(str, tracks)), reason=why["reason"]), why["fix"])


def _single_file_target(conn: sqlite3.Connection, item_id: int, path: str, tracker: str,
                        chosen: dict | None) -> str | None:
    """Where preparing this movie or episode would leave it, by its current proposal; None without one."""
    from .nomenclature import get_latest_nomenclature_proposal
    from .upload_queue import planned_preparation
    proposal = get_latest_nomenclature_proposal(item_id, conn=conn) or {}
    if not (name := proposal.get("proposed_filename")):
        return None
    return planned_preparation(conn, item_id, tracker, [(item_id, path, name + os.path.splitext(path)[1])],
                               proposal=proposal, idiomas=chosen)[0]


def _pack_unwritable_tags(conn: sqlite3.Connection, plan: dict, item_id: int, tracker: str,
                          chosen: dict | None) -> tuple[str, str | None] | None:
    """_unwritable_tags for a pack's plan: each message once, with its episodes. If the pack another tracker's upload
    prepared is the one that would go, it is that one's tags that count. `chosen`: the languages picked, by position."""
    from .media_info_service import build_mediainfo_report
    from .season_pack import _numeros
    from .upload_queue import planned_preparation, shared_preparation
    episodes = [(ep, ep["source_path"]) for ep in plan.get("episodes") or [] if ep.get("source_path")]
    untagged = []
    for ep, path in episodes:
        if not path.lower().endswith(".mkv") or not _se_puede_leer(path):
            continue
        # The stored path: build_mediainfo_report applies the mappings itself.
        tracks = build_mediainfo_report(ep.get("raw_source_path") or path, conn=conn).get("untagged_audio") or []
        if tracks:
            untagged.append((ep.get("episode_number"), path, tracks))
    if not untagged:
        return None
    target, files = planned_preparation(conn, item_id, tracker,
                                        [(ep["episode_id"], path, ep.get("nombre")) for ep, path in episodes],
                                        pack=plan, idiomas=chosen)
    shared, reason = shared_preparation(conn, target, item_id, tracker, files, idiomas=chosen, is_season=True)
    if shared:
        return (reason, None) if reason else None
    found: dict[tuple[str, str], list] = {}
    for number, path, tracks in untagged:
        if why := _unwritable_tags(conn, path, tracks, target):
            found.setdefault(why, []).append(number)
    if not found:
        return None
    return (" ".join(t("Capítulo(s) {n}: {aviso}", n=_numeros(eps), aviso=message)
                     for (message, _fix), eps in found.items()), next(iter(found))[1])


def _track_notices(path: str, add_skip, conn: sqlite3.Connection, *, own_group: str | None = None,
                   edits_apply: bool = True) -> None:
    """Yellow checks for what MediaInfo shows in the file (services/track_notices.py, services/spam_signatures.py):
    forced subtitles marked wrong, an audio track that doesn't last as long as the video, someone else's signatures
    or ads. They never block, and they read nothing: they come from the report the wizard's or the batch's name
    already read for this file (none if it wasn't read)."""
    from .media_info_service import cached_track_notices
    notices = cached_track_notices(path)
    if notices.get("forced_subtitles"):
        add_skip("forced_subtitles", t("Revisa qué subtítulos van como forzados"), " ".join(notices["forced_subtitles"]))
    if notices.get("audio_duration"):
        add_skip("audio_duration", t("Una pista de audio no dura lo mismo que el vídeo"),
                 " ".join(notices["audio_duration"]))
    from .mkv_remux import modo_pistas, renombra, toca_el_fichero
    mode = modo_pistas(conn)
    # Only an MKV gets its title and track names rewritten when it is prepared, and only when the edit can be made.
    mkv = path.lower().endswith(".mkv") and edits_apply
    spam = spam_notice(notices.get("spam_signatures") or [], renames_tracks=mkv and renombra(mode),
                       rewrites_title=mkv and toca_el_fichero(mode), own_group=own_group)
    if spam:
        add_skip("spam_signatures", t("El archivo lleva firmas o publicidad de otros"), spam)


def _by_episodes(per_episode: dict[str, list], total: int) -> str:
    """Each sentence once, after the episodes it was found in: «Capítulos 1-3, 5: …»; «Todos los capítulos: …» when
    every episode of the pack has it."""
    from .season_pack import _numeros
    parts = []
    for sentence, episodes in per_episode.items():
        if len(episodes) == total and total > 1:
            parts.append(t("Todos los capítulos: {notice}", notice=sentence))
        elif len(episodes) == 1:
            parts.append(t("Capítulo {n}: {notice}", n=_numeros(episodes), notice=sentence))
        else:
            parts.append(t("Capítulos {n}: {notice}", n=_numeros(episodes), notice=sentence))
    return " ".join(parts)


def _pack_track_notices(episodes: list[dict], add_skip, conn: sqlite3.Connection, *, link: dict,
                        tag: str | None = None) -> None:
    """The same yellow checks as a single file's (_track_notices), for every episode of a season pack, each sentence
    once with the episodes that have it. Nothing is read: the pack's plan already built each episode's report.
    `tag`: the pack's Tag chosen in the wizard (None, each episode's own group)."""
    from .media_info_service import cached_track_notices
    from .mkv_remux import modo_pistas, renombra, toca_el_fichero
    mode = modo_pistas(conn)
    found: dict[str, dict[str, list]] = {"forced_subtitles": {}, "audio_duration": {}, "spam_signatures": {}}
    for ep in episodes:
        path = ep.get("source_path")
        number = ep.get("episode_number")
        if not path or number is None:
            continue
        notices = cached_track_notices(path)
        for key in ("forced_subtitles", "audio_duration"):
            for sentence in notices.get(key) or []:
                found[key].setdefault(sentence, []).append(number)
        mkv = path.lower().endswith(".mkv") and _edits_apply(conn, path, link)
        # Each episode keeps its own group at the end of its file name whatever the pack's Tag, so a credit for
        # either is not someone else's signature.
        def sentences(group: str | None) -> list[str]:
            return spam_sentences(notices.get("spam_signatures") or [], renames_tracks=mkv and renombra(mode),
                                  rewrites_title=mkv and toca_el_fichero(mode), own_group=group)
        kept = sentences(ep.get("release_group"))
        if tag is not None and kept:
            with_tag = set(sentences(tag))
            kept = [sentence for sentence in kept if sentence in with_tag]
        for sentence in kept:
            found["spam_signatures"].setdefault(sentence, []).append(number)
    total = len(episodes)
    if found["forced_subtitles"]:
        add_skip("forced_subtitles", t("Revisa qué subtítulos van como forzados"),
                 _by_episodes(found["forced_subtitles"], total))
    if found["audio_duration"]:
        add_skip("audio_duration", t("Una pista de audio no dura lo mismo que el vídeo"),
                 _by_episodes(found["audio_duration"], total))
    if found["spam_signatures"]:
        add_skip("spam_signatures", t("El archivo lleva firmas o publicidad de otros"),
                 " ".join([_by_episodes(found["spam_signatures"], total), t(_SPAM_FIX)]))


def run_upload_checks(conn: sqlite3.Connection, item_id: int, *, scope: str = "all",
                      provider_override: str | None = None, ajustes: dict | None = None,
                      tracker: str = POR_DEFECTO, destinos: Sequence[str] | None = None) -> dict:
    """`ajustes`: lo que el asistente editó a mano para el pack, con las claves de la cola (`source`, `tag`, `title`,
    `idiomas`), para que el plan y su `nombre` sean los que saldrán de verdad. El Proveedor va aparte, en
    `provider_override`. De un fichero suelto cuentan `idiomas` (los elegidos en «Ver pistas», por posición), `source` y
    `tag` (los `campos` de un lote, aún sin guardar).

    `tracker`: el de la subida (services/trackers.py). Sus normas de idioma (services/tracker_rules.py) deciden la
    comprobación «spanish» de un fichero y la de cada capítulo de un pack; eMuwarez, el de por defecto, las de siempre.

    `destinos`: the trackers the upload goes to (the ones ticked in the Resumen). Each gets its own connection check at the
    end (`check_id_de`); without them, only `tracker`'s.

    `scope`:

    - "all" (por defecto): contenido + entorno, el comportamiento de siempre,
      que es lo que usa una subida de un solo elemento.
    - "content": solo las del elemento. Para una selección de varias
      temporadas o capítulos, donde estas sí van una por una.
    - "environment": solo las compartidas, una vez para toda la tanda.
    """
    from .library import get_library_item
    from .integration_tests import UPLOADS_FOLDER_NOT_SEEN, test_qbit_connection
    from .image_hosts import fallback_order, get_host_key, test_image_host, host_meta
    from .uploadrr_contract import get_runtime_settings
    from ..database import get_setting_canonical
    from ..integrations.qbittorrent import qbit_configurado

    checks: list[dict] = []
    # El nombre del torrent de un pack listo (el `season_pack_title` del plan),
    # para quien comprueba varias temporadas sin abrir el asistente («Subir por
    # lotes»). None en lo demás: una película o un capítulo lo calculan aparte.
    nombre: Optional[str] = None
    # Y sus avisos (los del plan: proveedor, fuente, pista de audio sin idioma), que el asistente deja corregir y el
    # lote no; `sin_idioma` si uno de ellos es el del audio (el lote la deja desmarcada).
    avisos: list[str] = []
    sin_idioma = False
    _set_checks_progress(item_id, checks=[])  # reset — a previous run's leftovers shouldn't leak in

    # The label states the outcome: the positive phrase when the check passes,
    # the negative one when it fails (e.g. "Contenido accesible" / "Contenido no
    # accesible"). Published to _CHECKS_PROGRESS immediately after each one, so
    # a concurrent poller sees checks land one at a time as they actually
    # complete (some — qBittorrent/image hosts/eMuwarez — are real network
    # calls, not instant).
    # `fix`: what the wizard's «Ir a …» button offers (frontend arreglos.ts), as a code so it does not depend on the
    # language of `message`.
    # `link`: the kind of link the uploads folder got ("hard" / "symbolic"), for the wizard's summary.
    def add(cid: str, ok_label: str, fail_label: str, ok: bool, message: str = "", fix: str | None = None,
            link: str | None = None) -> bool:
        checks.append({"id": cid, "label": ok_label if ok else fail_label,
                       "status": "ok" if ok else "fail", "message": message, **({"fix": fix} if fix else {}),
                       **({"link": link} if link else {})})
        _set_checks_progress(item_id, checks=checks)
        return ok

    # A skipped check (yellow): an optional integration that isn't configured, so
    # it's not blocking — the upload can still go ahead.
    def add_skip(cid: str, label: str, message: str = "", link: str | None = None, fix: str | None = None) -> None:
        checks.append({"id": cid, "label": label, "status": "skip", "message": message,
                       **({"fix": fix} if fix else {}), **({"link": link} if link else {})})
        _set_checks_progress(item_id, checks=checks)

    # Si se puede enlazar `ruta` en la carpeta de subidas (upload_folder.check_link). Un enlace simbólico no
    # bloquea, pero avisa: la carpeta de subidas está en otro disco que la biblioteca.
    def carpeta_subida(prueba: dict, ruta: str | None) -> bool:
        from .upload_folder import UPLOADS_ROOT, covers_library, in_uploads_folder
        root = prueba.get("root") or UPLOADS_ROOT
        from .uploadrr_contract import get_allowed_roots
        amplia = ruta and in_uploads_folder(ruta) and covers_library(get_allowed_roots(conn))
        if amplia:
            return add("carpeta_subida", t("Se puede preparar la carpeta de subida"),
                       t("No se puede preparar la carpeta de subida"), False, amplia)
        if prueba["tipo"] == "simbólico":
            add_skip("carpeta_subida", t("La carpeta de subidas está en otro disco"),
                     t("{root} (enlace simbólico): está en otro disco que la biblioteca. Un archivo suelto se subiría "
                       "con el nombre de la biblioteca y qBittorrent sembraría el original, y las pistas y el título "
                       "interno no se editan. Pon UPLOADRR_UPLOADS_DIR en el mismo disco que la biblioteca, o añade "
                       "una carpeta en ese disco a UPLOADRR_EXTRA_UPLOADS_DIRS.",
                       root=root), link="symbolic")
            return True
        return add("carpeta_subida", t("Se puede preparar la carpeta de subida"),
                   t("No se puede preparar la carpeta de subida"), prueba["ok"],
                   t("{root} (enlace duro)", root=root) if prueba["ok"] else prueba["error"] or "",
                   link="hard" if prueba["ok"] else None)

    # Una calidad de Radarr/Sonarr que ningún tracker acepta bloquea; una marca en el nombre del archivo solo avisa.
    def subible() -> bool:
        motivo, aviso = copia_no_subible_de(conn, item_id)
        if aviso and not motivo:
            add_skip("subible", t("Revisa la copia antes de subirla"), aviso)
            return True
        return add("subible", t("El tipo de copia se puede subir"), t("Ningún tracker acepta este tipo de copia"),
                   not motivo, motivo or "")

    def done(complete: bool = False) -> dict:
        # Skips don't block: only a real failure (red) does. `complete` dice si
        # se llegó al final del grupo pedido — antes se deducía mirando que la
        # última comprobación fuera "emuwarez", que deja de valer en cuanto un
        # grupo puede acabar en otra.
        ready = complete and bool(checks) and all(c["status"] in ("ok", "skip") for c in checks)
        _set_checks_progress(item_id, checks=checks, done=True, ready=ready)
        return {"checks": checks, "ready": ready, "nombre": nombre, "avisos": avisos, "sin_idioma": sin_idioma}

    item = get_library_item(conn, item_id) if scope != "environment" else None
    if scope != "environment" and not item:
        add("renameable", t("Se puede renombrar"), t("No se puede renombrar"), False, t("Elemento no encontrado"))
        return done()

    # La INTEGRIDAD (que MediaInfo y mkvmerge puedan leer el fichero entero) se
    # comprueba al encolar, no aquí: es cara y ya se hace allí de todos modos.
    #
    # Pero que el fichero EXISTA y se pueda abrir sí se comprueba aquí, y esto
    # es una corrección: antes se dejaba también para el encolado, y para
    # entonces ya es tarde. La nomenclatura se calcula en el asistente leyendo
    # el fichero; si no puede, cae a las columnas de Radarr/Sonarr y propone un
    # nombre con los códigos crudos ("…AAC.cat.spa.jpn.cat.cat.spa.spa" en un
    # caso real). El asistente solo lo enseñaba como un aviso que se podía
    # ignorar, así que se llegaba a renombrar los ficheros con ese nombre.
    #
    # Es barata: existe y se puede abrir, sin leer el contenido.

    from .mkv_remux import modo_pistas, toca_el_fichero
    # Con las pistas en «Ninguno» el idioma elegido en «Ver pistas» no se escribe en el archivo: no cuenta.
    escribe = toca_el_fichero(modo_pistas(conn))

    if scope == "environment":
        pass                                     # solo entorno: nada del elemento
    elif item.get("item_type") == "season":
        # A season has no `path` of its own — only its episodes do — so the
        # generic single-file "renameable" check below doesn't
        # apply. build_season_pack_plan() already covers everything relevant
        # here in one pass — completeness, per-episode consistency, and
        # whether a shared pack folder is achievable (every available episode
        # must already live in the same folder) — so it's reused as the
        # single season check instead of re-deriving pieces of it.
        from .season_pack import build_season_pack_plan
        # El Proveedor elegido en el asistente, el mismo que el plan y la cola:
        # sin él, un pack con proveedores distintos seguía bloqueado aquí.
        aj = ajustes or {}
        plan = build_season_pack_plan(
            item_id, conn=conn, provider_override=provider_override,
            source_override=aj.get("source") or None, tag_override=aj.get("tag"),
            title_override=aj.get("title") or None, idiomas_audio=(aj.get("idiomas") if escribe else None) or None,
            **({} if tracker == POR_DEFECTO else {"tracker": tracker}))
        ok = plan["status"] == "valid"
        if ok:
            nombre = plan.get("season_pack_title") or None
            audio = plan.get("audio_warning")
            avisos = [*(plan.get("warnings") or []),
                      *(a for a in (plan.get("source_mismatch_warning"), audio) if a)]
            sin_idioma = bool(audio)
        msg = "; ".join(plan["errors"]) if not ok else (
            t("Pack listo: {n} episodio(s) → {folder}", n=len(plan["episodes"]), folder=plan.get("pack_folder"))
        )
        # el `-t` del pack (upload_queue._populate_ready); an empty Source in the wizard is none, not the plan's.
        formato = None if aj.get("source") == "" else plan.get("source")
        if not add("season_pack", t("Se puede preparar el pack de temporada"),
                   t("No se puede preparar el pack de temporada"), ok, msg, fix=plan.get("fix")):
            return done()
        bloqueo = _pack_unwritable_tags(conn, plan, item_id, tracker, aj.get("idiomas")) if escribe else None
        motivo, arreglo = bloqueo or (audio or "", None if escribe else "tracks_mode_none")
        if not add("idioma_audio", t("Todas las pistas de audio tienen idioma"), t("Hay pistas de audio sin idioma"),
                   not motivo, motivo, fix=arreglo if motivo else None):
            return done()

        # Y TODOS sus capítulos, uno a uno. Un pack se nombra leyendo cada
        # fichero: basta que uno no se pueda abrir para que su nombre se
        # calcule con las columnas de Radarr/Sonarr en vez de con el fichero,
        # y ese capítulo acabe renombrado con códigos crudos. Comprobar solo
        # "el pack se puede preparar" no lo pilla: eso mira que estén todos y
        # que compartan carpeta, no que se puedan leer.
        from .path_mapping import resolve_local_path
        ilegibles = []
        for ep in plan.get("episodes", []):
            ruta = ep.get("source_path") or resolve_local_path(ep.get("raw_source_path"), conn=conn)
            if not _se_puede_leer(ruta):
                ilegibles.append(t("capítulo {episode}", episode=ep.get("episode_number") or ep.get("episode_id")))
        cuantos = len(plan.get("episodes", []))
        if not add("capitulos_accesibles",
                   t("Los {n} capítulos son accesibles", n=cuantos),
                   t("Hay capítulos que no se pueden leer"),
                   not ilegibles,
                   ", ".join(ilegibles) if ilegibles else t("{n} capítulo(s) legibles", n=cuantos)):
            return done()

        from .uploadrr_contract import motivo_formato_no_subible
        no_subibles = [t("Capítulo {episode}: {reason}", episode=ep.get("episode_number") or ep.get("episode_id"),
                         reason=motivo)
                       for ep in plan.get("episodes", [])
                       if (motivo := motivo_formato_no_subible(ep.get("source_path") or ep.get("raw_source_path"), in_pack=True))]
        if not add("formato", t("El formato de los capítulos se puede subir"),
                   t("Hay capítulos en un formato que no se sube"), not no_subibles, " ".join(no_subibles)):
            return done()
        if not subible():
            return done()

        # Y que se pueda enlazar en la carpeta de subidas. Es lo que se le
        # entrega a Uploadrr para que el torrent se llame como el release sin
        # tocar la carpeta de Sonarr (ver services/upload_folder.py). Se
        # prueba haciendo un enlace de verdad y deshaciéndolo, no mirando
        # números de dispositivo: hay montajes donde coinciden y el enlace
        # falla igual.
        from .upload_folder import check_link
        muestra = next((ep.get("source_path") for ep in plan.get("episodes", [])
                        if ep.get("source_path")), None)
        prueba = check_link(muestra) if muestra else {
            "ok": False, "tipo": None, "error": t("El pack no tiene ningún capítulo con ruta.")}
        if not carpeta_subida(prueba, muestra):
            return done()
        _pack_track_notices(plan.get("episodes", []), add_skip, conn, link=prueba, tag=aj.get("tag"))
        # Falls through to the shared checks below (output dir/qBittorrent/
        # image hosts/eMuwarez) — those don't depend on item_type.
    else:
        path = item.get("path")
        # Translate the Radarr/Sonarr path to where the file is actually
        # reachable (remote path mapping) — same as MediaInfo. Otherwise a
        # remote-mounted library reads fine but the filesystem checks fail on
        # the raw /data path.
        from .path_mapping import resolve_local_path
        local_path = resolve_local_path(path) or path

        # 0. Accesible — el fichero existe y se puede abrir. Va ANTES de
        # "se puede renombrar", que solo mira la carpeta padre: con la carpeta
        # accesible y el fichero no, aquella pasaba y esto se colaba.
        if not add("accesible", t("El archivo es accesible"), t("El archivo no es accesible"),
                   _se_puede_leer(local_path),
                   local_path or (path or t("El elemento no tiene ruta de archivo"))):
            return done()

        # 0b. Y que se pueda enlazar en la carpeta de subidas, igual que un
        # pack: desde 2026-08-04 TODO lo que se sube se enlaza ahí, no solo los
        # packs, para que la biblioteca no aparezca en ninguna ruta de subida.
        from .upload_folder import check_link
        prueba = check_link(local_path)
        if not carpeta_subida(prueba, local_path):
            return done()

        # 1. Renameable — write permission on the file's directory. Solo cuenta
        # en la carpeta de subidas: un archivo de la biblioteca no se renombra.
        from .upload_folder import in_uploads_folder
        parent = os.path.dirname(local_path) if local_path else ""
        if not in_uploads_folder(local_path):
            add_skip("renameable", t("No se renombra"),
                     t("El archivo de la biblioteca conserva su nombre: el de eMuwarez lo lleva su enlace."))
        elif not add("renameable", t("Se puede renombrar"), t("No se puede renombrar"),
                     bool(parent) and os.access(parent, os.W_OK), parent):
            return done()

        from .media_info_service import with_file_languages
        item = with_file_languages(item)

        # 1b. Cada pista de audio con su idioma, contando los elegidos en «Ver pistas». Sin leer las pistas de un MKV,
        # lo que diga la biblioteca. A chosen language, or one the track's name says, is written when preparing: with the
        # tracks in «Ninguno», or in a file that can't be edited, it isn't, so there it is missing. Fuera de un MKV la
        # app no puede etiquetarlas: no bloquea (tracker_rules.non_mkv_notice).
        from .emu_format import audio_sin_idioma
        from .mkv_remux import idiomas_de_las_pistas, read_tracks_json
        from .tracker_rules import non_mkv_notice, untagged_audio_reason
        elegidos = (ajustes or {}).get("idiomas") if escribe else None
        leido = read_tracks_json(local_path) if (local_path or "").lower().endswith(".mkv") else None
        pistas = idiomas_de_las_pistas(local_path, idiomas=elegidos, only_tags=not escribe, read=leido)
        tags = idiomas_de_las_pistas(local_path, only_tags=True, read=leido) if escribe else None
        untagged = [i for i, c in enumerate(tags or [], 1) if c == "UND"]
        target = _single_file_target(conn, item_id, local_path, tracker, elegidos) if untagged else None
        shared, motivo = False, None
        if target:
            from .upload_queue import shared_preparation
            shared, motivo = shared_preparation(conn, target, item_id, tracker,
                                                [(item_id, local_path, os.path.basename(target))], idiomas=elegidos)
        # Another tracker's prepared file goes as it is: its own tags count, not whether the original can be written.
        bloqueo = ((motivo, None) if motivo else None) if shared else _unwritable_tags(conn, local_path, untagged, target)
        sin_lengua = [i for i, c in enumerate(pistas or [], 1) if c == "UND"]
        falta = bool(sin_lengua) or (pistas is None and audio_sin_idioma(item.get("audio_languages")))
        if falta and not (local_path or "").lower().endswith(".mkv"):
            aviso = non_mkv_notice(local_path)
            if aviso:
                add_skip("idioma_audio", t("Hay pistas de audio sin idioma (no es MKV)"), aviso)
        elif bloqueo:
            add("idioma_audio", "", t("Hay pistas de audio sin idioma"), False, bloqueo[0], fix=bloqueo[1])
            return done()
        elif not add("idioma_audio", t("Todas las pistas de audio tienen idioma"), t("Hay pistas de audio sin idioma"),
                     not falta, (untagged_audio_reason(sin_lengua) + ("" if escribe else t(_EN_NINGUNO)))
                     if falta else "", fix="tracks_mode_none" if falta and not escribe else None):
            return done()
        if elegidos and pistas:
            # Commentary and audio description don't count, like in the queue: it refused what was said ready here.
            principales = idiomas_de_las_pistas(local_path, idiomas=elegidos, read=leido, solo_principales=True)
            item = {**item, "audio_languages": " / ".join(dict.fromkeys(principales or pistas))}

        from .uploadrr_contract import motivo_formato_no_subible
        motivo = motivo_formato_no_subible(local_path)
        if not add("formato", t("El formato del archivo se puede subir"), t("El formato del archivo no se puede subir"),
                   not motivo, motivo or ""):
            return done()
        from .full_disc import is_full_disc
        if is_full_disc(local_path):
            # Full discs are new and were only tried on synthetic discs (Gabriel has none to test): said, not blocked.
            add_skip("disco_beta", t("Disco completo: subida en beta"), t(_DISCO_BETA))
        else:
            # A tag chosen in the wizard, even an empty one («Sin Tag»), wins over the library's group.
            group = (ajustes or {})["tag"] if "tag" in (ajustes or {}) else item.get("release_group")
            _track_notices(local_path, add_skip, conn, own_group=group,
                           edits_apply=_edits_apply(conn, local_path, prueba))
        if not subible():
            return done()

        # 1c. Idiomas — las normas del tracker (services/tracker_rules.py). eMuwarez: castellano en el audio o, si
        # no, en los subtítulos; sin MediaInfo leído no se puede confirmar y bloquea.
        from .tracker_rules import Rules, as_uploaded, is_anime, rules_for, tracker_reason
        from .trackers import EMU, obtener
        reglas = rules_for(tracker, item, anime=tracker != EMU.id and is_anime(conn, item))
        # Its group, series or resolution limits (banned group, films only, 1080 minimum) show up here too.
        subida = as_uploaded(conn, item)
        if (tag := (ajustes or {}).get("tag")) is not None:  # a batch's pending `campos`
            subida = {**subida, "release_group": tag}
        if reglas.permitido and (motivo := tracker_reason(obtener(tracker), subida)):
            reglas = Rules(False, motivo, None)
        if tracker == EMU.id:
            etiquetas = (t("Tiene castellano"), t("No tiene castellano"))
        else:
            nombre_tracker = obtener(tracker).nombre
            etiquetas = (t("Idiomas admitidos en {tracker}", tracker=nombre_tracker),
                         t("Idiomas no admitidos en {tracker}", tracker=nombre_tracker))
        if not add("spanish", *etiquetas, reglas.permitido, reglas.motivo):
            return done()

        # El formato del `-t` de la subida: el Source elegido en el asistente, el que leerá el comando de la propuesta
        # guardada o, sin ella, el que se le deducirá al encolar.
        from .nomenclature import _infer_source_from_item, get_latest_nomenclature_proposal
        from .upload_preflight import formato_de_subida
        propuesta = get_latest_nomenclature_proposal(item_id, conn=conn)
        if "source" in (ajustes or {}):
            formato = ajustes["source"] or None  # an empty Source in the wizard is none: the name goes without it
        else:
            formato = formato_de_subida(item, propuesta) if propuesta else _infer_source_from_item(item)

        # A BDRemux whose video carries a hand encoder's parameters is an encode: said with the reason and «Ir a Source»,
        # never blocking. Only for the sources that promise an untouched video, so most files never read MediaInfo here.
        from .source_assistant import SOURCES_SIN_TOCAR, aviso_source_encode
        if formato in SOURCES_SIN_TOCAR and not is_full_disc(local_path):
            from .media_info_service import read_encoder
            # The library path: read_encoder maps it itself, and mapping local_path again would miss the file.
            if aviso := aviso_source_encode({"encoder": read_encoder(path)}, formato):
                add_skip("source", t("Revisa el Source"), aviso, fix="source")

    # Sin tipo, Uploadrr lo adivina del nombre y eMuwarez puede recibir el tipo 0.
    if scope != "environment":
        from .trackers import obtener
        from .uploadrr_contract import motivo_sin_tipo, tipo_de_subida
        donde = (t("elígelo en el resumen") if scope == "all"
                 else t("elige su Source en el asistente de subida"))
        cual = t("Source «{format}»", format=formato) if formato else t("sin Source")
        sin_tipo = motivo_sin_tipo(tracker, formato)
        if not tipo_de_subida(formato):
            fallo, mensaje = (t("No se sabe el tipo de la copia"),
                              t("No se sabe el tipo de esta copia ({which}): {where}", which=cual, where=donde))
        else:
            destino = obtener(tracker)
            # N.O.B.S y Milnueve no tienen «SD»: allí va como «Encode», y se dice.
            suyo = tipo_de_subida(formato, destino.uploadrr)
            como = (t("{format} (en {tracker} va como «{type}»)", format=formato, tracker=destino.nombre,
                      type=suyo.capitalize()) if suyo != tipo_de_subida(formato) else formato)
            fallo, mensaje = t("{tracker} no tiene este tipo", tracker=destino.nombre), sin_tipo or como
        if not add("tipo", t("Se sabe el tipo de la copia"), fallo, bool(tipo_de_subida(formato)) and not sin_tipo,
                   mensaje):
            return done()

    if scope == "content":
        return done(complete=True)

    # 2. Output directory writable — where Uploadrr stages the .torrent +
    # images (torrents/screenshots/descriptions) is <uploadrr_path>/tmp, NOT
    # the top-level uploadrr_path itself: in the documented Docker deployment
    # (docker-compose.yml) the code root is mounted :ro on purpose and only
    # its data/ and tmp/ subdirs are mounted rw. Checking the top-level path
    # here always failed under that exact, recommended setup. Falls back to
    # the bundled runtime's own default (/opt/Uploadrr, or UPLOADRR_PATH) the
    # same way uploadrr_contract.py::get_runtime_settings already does — the
    # bundled runtime needs no configuration at all, so this check must not
    # require `uploadrr.path` to have been set by hand.
    base_dir = get_runtime_settings(conn)["uploadrr_path"]
    out_dir = os.path.join(base_dir, "tmp") if base_dir else None
    if not add("output", t("Directorio de salida escribible"), t("Directorio de salida no escribible"),
               bool(out_dir) and os.path.isdir(out_dir) and os.access(out_dir, os.W_OK),
               out_dir or t("uploadrr.path no configurado")):
        return done()

    # 3. qBittorrent — WebUI login; skipped (yellow) when it isn't configured.
    if not qbit_configurado(get_setting_canonical(conn, "qbit.url"), get_setting_canonical(conn, "qbit.qui_proxy_url")):
        add_skip("qbittorrent", t("qBittorrent sin configurar (se omite)"),
                 t("Configúralo en Ajustes para sembrar automáticamente tras subir"))
    else:
        # Con qui guardado se prueba qui, que es por donde irá la subida (Uploadrr lo antepone a la URL directa).
        r = test_qbit_connection(conn=conn)
        if r.get("ok") and r.get("status") == UPLOADS_FOLDER_NOT_SEEN:
            # A single file linked with a symlink is seeded from the library: there the uploads folder doesn't matter.
            if item and item.get("item_type") != "season" and any(c.get("link") == "symbolic" for c in checks):
                add("qbittorrent", t("qBittorrent conectado"), t("qBittorrent no conectado"), True)
            else:
                # A warning: the upload itself works, and only the user can fix the volumes.
                add_skip("qbittorrent", t("qBittorrent no ve la carpeta de subidas"), r.get("message", ""))
        elif not add("qbittorrent", t("qBittorrent conectado"), t("qBittorrent no conectado"),
                   bool(r.get("ok")), r.get("message", "")):
            return done()

    # 4. Image hosts — at least one reachable, in the user's order.
    reachable = None
    hosts = configurados = fallback_order(conn)
    from .trackers import obtener as _tracker
    permitidos = _tracker(tracker).hosts_imagen
    if permitidos and hosts:
        # The tracker takes images only from these hosts: Uploadrr rehosts the screenshots to one of them (yours in
        # order, then imgbox), so one of those must answer.
        hosts = [h for h in dict.fromkeys([*hosts, "imgbox"]) if h in permitidos]
    for host in hosts:
        if test_image_host(host, get_host_key(conn, host)).get("ok"):
            reachable = host
            break
    label = host_meta(reachable)["label"] if reachable else None
    if not add("imghosts", t("Repo de imágenes disponible"), t("Repo de imágenes no disponible"),
               reachable is not None,
               t("Responde: {host}", host=label) if reachable
               else t("Ningún host de imágenes responde") if hosts
               else t("No hay ningún proveedor de imágenes: añade uno en Configuración") if not configurados
               else t("{tracker} solo admite capturas de {hosts}: añade uno en Configuración.",
                      tracker=_tracker(tracker).nombre, hosts=", ".join(permitidos))):
        return done()

    # 5. Each destination tracker — last, so none is asked unless everything else passed. One probe each, in its own
    # limiter file (services/integration_tests.test_emuwarez_connection), so a bad N.O.B.S key or a Milnueve that is down
    # shows up here and not after Uploadrr has made the screenshots and the torrent. enforce_rate_limit=False: the
    # one-at-a-time guard is for Configuración's «Probar conexión» button, not for this automated precondition (two
    # uploads queued within the same minute would otherwise fail the second one's check).
    # All of them are asked, not fail-fast: one tracker failing says nothing about the next.
    for destino in _destinos(tracker, destinos):
        _probar_tracker(destino, add, add_skip, conn)
    return done(complete=True)


def check_id_de(tracker: str) -> str:
    """The check id of a destination tracker's probe: eMuwarez keeps «emuwarez» (stored snapshots and the job page read
    it), any other is «tracker_<id>»."""
    from .trackers import EMU
    return "emuwarez" if tracker == EMU.id else f"{TRACKER_CHECK_PREFIX}{tracker}"


def _destinos(tracker: str, destinos) -> list[str]:
    """The trackers to probe: the ones chosen in the Resumen, known and without repeats, in that order;
    without a list, the one whose rules the checks use."""
    from .trackers import obtener
    ids: list[str] = []
    for d in destinos or (tracker,):
        try:
            ids.append(obtener(d).id)
        except ValueError:
            continue
    return list(dict.fromkeys(ids)) or [tracker]


def _probar_tracker(tracker: str, add, add_skip, conn: sqlite3.Connection) -> None:
    """One destination's probe. A rate limit only says the tracker is busy, not that the key is wrong: the upload waits for
    its turn in the same limiter, so it doesn't block. A missing or rejected key offers «Ir a …» (`fix` api_key)."""
    from .integration_tests import test_emuwarez_connection
    from .trackers import obtener
    nombre = obtener(tracker).nombre
    cid = check_id_de(tracker)
    r = test_emuwarez_connection(conn=conn, enforce_rate_limit=False, tracker=tracker)
    if r.get("status") == "rate_limited":
        add_skip(cid, t("{tracker}: límite de llamadas", tracker=nombre),
                 t("{message} La subida esperará su turno; la API key no se ha podido probar.",
                   message=r.get("message", "")).strip())
        return
    add(cid, t("{tracker} disponible", tracker=nombre), t("{tracker} no disponible", tracker=nombre),
        bool(r.get("ok")), r.get("message", ""),
        fix="api_key" if r.get("status") in ("not_configured", "invalid_key") else None)
