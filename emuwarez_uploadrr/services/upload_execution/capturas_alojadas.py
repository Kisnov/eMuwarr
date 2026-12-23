"""Las capturas que una subida dejó alojadas, para que otra del mismo fichero a otro tracker no las rehaga.

Al terminar, cada subida apunta como artefactos (`captura`, una por imagen, y `huella_capturas`) las URL del
`image_list` de su `tmp/<nombre>/meta.json` y la huella del fichero. Una subida que reutiliza la preparación de
otra (`--resume`) cuando el mantenimiento ya borró ese `tmp/<nombre>` recibe las de la última que subió ese mismo
fichero en un meta.json nuevo: Uploadrr da
por hechas las capturas que ya tienen URL (`screenshots/manager.py`, `_missing_urls`). Solo con el mismo fichero y con
hosts que admite el tracker de destino; si no, se rehacen como siempre.
"""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from ...database import db, rows_to_dicts
from ...integrations.base import texto_de_error
from ...i18n import t
from ..trackers import Tracker
from .comun import _now
from .config import ConfigNoPreparada
from .consultas import nombre_en_tmp, paths_with_same_content, tmp_es_del_fichero, tmp_libre, tracker_del_trabajo

# Copia de IMGHOST_DOMAINS de Uploadrr (uploadrr/src/screenshots/rehoster.py): el dominio de las imágenes de cada id.
IMGHOST_DOMAINS = {
    "imgbox": "imgbox.com", "fastpic": "fastpic.org", "imgbb": "ibb.co", "lensdump": "lensdump.com",
    "ptscreens": "ptscreens.com", "onlyimage": "onlyimage.org", "imghost": "imghost.dev", "pixhost": "pixhost.to",
    "ptpimg": "ptpimg.me",
}

_URLS = ("img_url", "raw_url", "web_url")


class CapturasSinQuitar(ConfigNoPreparada):
    """The screenshots found dead couldn't be dropped from the kept preparation: launching would hand Uploadrr their
    broken links again, so the job fails with this (shown as is) and its retry tries again."""
_SUYOS = "artifact_type IN ('captura', 'huella_capturas')"


def _meta_json(uploadrr_path: str, prepared_path: str) -> Path:
    return Path(uploadrr_path) / "tmp" / nombre_en_tmp(prepared_path) / "meta.json"


def huellas(prepared_path: str) -> dict | None:
    """La huella de cada fichero que se sube (el de una película o los de la carpeta de un pack); None si falta uno."""
    from ..upload_queue import _huella_de
    ruta = Path(prepared_path)
    ficheros = sorted(p for p in ruta.iterdir() if p.is_file()) if ruta.is_dir() else [ruta]
    huellas = {p.name: _huella_de(str(p)) for p in ficheros}
    return huellas if huellas and None not in huellas.values() else None


def admite_host(tracker: Tracker, url: str) -> bool:
    """Si el tracker acepta imágenes de ese host; la misma regla que `RehostManager._extract_host` de Uploadrr."""
    host = urlparse(url).hostname or ""
    return not tracker.hosts_imagen or any(
        host == (d := IMGHOST_DOMAINS.get(h, h)) or host.endswith("." + d)
        for h in tracker.hosts_imagen)


def guardar(job_id: int, uploadrr_path: str, prepared_path: str, al_lanzar: dict | None) -> int:
    """Apunta las capturas que dejó la subida y la huella de su fichero; devuelve cuántas. Solo si Uploadrr marcó
    el paso `screenshots`, todas (también las de cada capítulo de un pack) tienen URL y el fichero sigue siendo el que
    había al lanzarla (`al_lanzar`, de `huellas`)."""
    try:
        meta = json.loads(_meta_json(uploadrr_path, prepared_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(meta, dict):
        return 0
    lista = meta.get("image_list")
    if "screenshots" not in (meta.get("pasos_hechos") or []) or not isinstance(lista, dict):
        return 0
    # Another library file of the same name shares a symlink's tmp/<nombre>: only this file's screenshots are kept.
    if not tmp_es_del_fichero(meta, prepared_path):
        return 0
    # Las principales sin capítulo; las de un pack, con el suyo (SxxEyy).
    secciones = [(None, lista.get("main") or []), *(lista.get("episodes") or {}).items()]
    if any(not isinstance(img, dict) or not any(img.get(k) for k in _URLS) for _c, imgs in secciones for img in imgs):
        return 0
    if al_lanzar is None or al_lanzar != huellas(prepared_path):
        return 0
    filas = [(job_id, "captura", capitulo, img.get("local_file"), url, urlparse(url).hostname, _now(),
              json.dumps({"capitulo": capitulo, "indice": indice, **{k: img.get(k) or "" for k in _URLS}}))
             for capitulo, imgs in secciones for indice, img in enumerate(imgs)
             for url in [img.get("img_url") or img.get("raw_url") or img.get("web_url")]]
    with db() as conn:
        conn.execute(f"DELETE FROM upload_artifacts WHERE upload_job_id = ? AND {_SUYOS}", (job_id,))
        conn.executemany("INSERT INTO upload_artifacts (upload_job_id, artifact_type, name, path, url, value, "
                         "created_at, raw_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", filas)
        if filas:
            conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, value, created_at) "
                         "VALUES (?, 'huella_capturas', ?, ?)", (job_id, json.dumps(al_lanzar), _now()))
    return len(filas)


def sembrar(job: dict, uploadrr_path: str) -> str | None:
    """When `job` resumes a preparation (`--resume`) and its `tmp/<nombre>` is gone, writes there a meta.json with the
    screenshots an earlier upload of that same file left hosted: the newest one whose screenshots are all on hosts the
    target tracker takes (an older upload to another tracker still serves when the newest can't). When `tmp/<nombre>`
    is still there, only the screenshots found dead are dropped from its meta.json (`_quitar_caidas`). Returns the line
    for the log, or None when nothing is reused or changed (Uploadrr makes them again, or reuses its own)."""
    prepared = job.get("prepared_path")
    if not job.get("reanuda_uploadrr") or not uploadrr_path or not prepared:
        return None
    with tmp_libre(uploadrr_path, prepared) as libre:
        if libre:
            return _sembrar(job, uploadrr_path, prepared)
    # Busy: another upload may be using tmp/<nombre> (a different file with the same name: this upload's Uploadrr waits
    # for it and then starts from scratch), or just another name sharing the lock file. Nothing is written there then.
    # If this file's own state there has screenshots found dead, its Uploadrr would publish them after the wait: the
    # job stops and its retry drops them under the lock.
    meta_previo = _meta_json(uploadrr_path, prepared)
    return _quitar_caidas(meta_previo, prepared, escribir=False) if meta_previo.exists() else None


def _sembrar(job: dict, uploadrr_path: str, prepared: str) -> str | None:
    meta_previo = _meta_json(uploadrr_path, prepared)
    if meta_previo.exists():
        return _quitar_caidas(meta_previo, prepared)
    with db() as conn:
        rutas = paths_with_same_content(job, conn)
        anteriores = [f["id"] for f in conn.execute(
            "SELECT DISTINCT j.id FROM upload_jobs j JOIN upload_artifacts h ON h.upload_job_id = j.id "
            f"WHERE h.artifact_type = 'huella_capturas' AND j.prepared_path IN ({','.join('?' * len(rutas))}) "
            "AND j.id != ? ORDER BY j.id DESC", (*rutas, job.get("id") or 0)).fetchall()]
        # A screenshot found dead under any upload (the weekly check only reads completed ones, and a failed job
        # can carry the same URLs) rules out every set that has it.
        por_subida = [rows_to_dicts(conn.execute(
            "SELECT * FROM upload_artifacts WHERE artifact_type IN ('captura', 'huella_capturas', 'captura_caida') "
            "AND upload_job_id = ? "
            "UNION ALL SELECT * FROM upload_artifacts WHERE artifact_type = 'captura_caida' AND upload_job_id != ? "
            "AND url IN (SELECT url FROM upload_artifacts WHERE artifact_type = 'captura' AND upload_job_id = ?) "
            "ORDER BY id", (job_id, job_id, job_id)).fetchall())
            for job_id in anteriores]
        # A dead mark is stored under one upload's main URL, but a set hands Uploadrr all three fields: any of them
        # found dead under any upload rules the set out.
        todas = {u for filas in por_subida for f in filas if f["artifact_type"] == "captura"
                 for u in _urls_de_la_fila(f)}
        caidas = _caidas_entre(conn, todas)
    por_subida = [filas for filas in por_subida
                  if not any(set(_urls_de_la_fila(f)) & caidas for f in filas if f["artifact_type"] == "captura")]
    if not por_subida:
        return None
    actuales = huellas(prepared)
    destino = tracker_del_trabajo(job)
    elegida = next(((filas, *lista) for filas in por_subida
                    if (lista := _image_list_from(filas, actuales, destino)) is not None), None)
    if elegida is None:
        return None
    filas, lista, distintas = elegida
    meta = _meta_json(uploadrr_path, prepared)
    try:
        meta.parent.mkdir(parents=True)  # falla si sigue ahí: Uploadrr reutiliza lo suyo, como siempre
        # With the file it belongs to: another file of the same name that runs first with --resume starts from
        # scratch instead of taking these screenshots (Uploadrr's tmp_de_otro_fichero).
        meta.write_text(json.dumps({"image_list": lista, "path": os.path.realpath(prepared)}, ensure_ascii=False),
                        encoding="utf-8")
    except OSError:
        return None
    return t("Capturas: se pasan a Uploadrr las {n} que la subida #{job_id} dejó alojadas (su carpeta temporal ya no "
             "estaba), para no volver a hacerlas ni a subirlas.", n=len(distintas), job_id=filas[0]["upload_job_id"])


def _caidas_entre(conn, urls: set) -> set[str]:
    """Which of `urls` the weekly check found dead. The dead marks are few (only screenshots that stopped loading), so
    they are read once and matched here: a 1,000-episode pack's thousands of URLs never become SQL variables."""
    muertas: set[str] = set()
    for url, raw in conn.execute(
            "SELECT url, raw_json FROM upload_artifacts WHERE artifact_type = 'captura_caida'").fetchall():
        muertas.add(url)
        # Under its stored URL, or under one of the links that failed (another upload's raw_url can be one of them).
        try:
            enlaces = json.loads(raw or "{}").get("links") or []
        except (ValueError, AttributeError):
            continue
        if isinstance(enlaces, list):
            muertas.update(e for e in enlaces if isinstance(e, str))
    return muertas & set(urls)


def _urls_de_la_fila(captura: dict) -> list[str]:
    """Every URL a stored screenshot hands Uploadrr (its three fields), plus the one it is stored under."""
    try:
        datos = json.loads(captura.get("raw_json") or "{}")
    except (TypeError, ValueError):
        datos = {}
    urls = [datos.get(k) for k in _URLS] if isinstance(datos, dict) else []
    return [u for u in [captura.get("url"), *urls] if isinstance(u, str) and u]


def _quitar_caidas(meta_path: Path, prepared: str | None = None, escribir: bool = True) -> str | None:
    """The preparation's own meta.json is still there and Uploadrr will reuse its `image_list`: drop the hosted URLs
    of the screenshots the weekly check found dead (services/screenshot_health.py), so Uploadrr uploads those again
    from its local copy (or takes them again) and keeps the healthy ones. Returns the line for the log, or None."""
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None  # gone since: Uploadrr makes the screenshots again
    except ValueError:
        return None  # not ours to fix: Uploadrr reads it the same way
    except OSError as exc:
        # A passing read failure: launching with --resume could hand Uploadrr the dead links once it reads again.
        raise CapturasSinQuitar(t(
            "No se pudo comprobar qué capturas de la preparación anterior ya no cargan ({error}). No se lanza "
            "Uploadrr, para no publicar enlaces rotos: reinténtalo.", error=texto_de_error(exc))) from None
    if not isinstance(meta, dict) or (prepared is not None and not tmp_es_del_fichero(meta, prepared)):
        return None  # not readable as Uploadrr's state, or another file's: Uploadrr starts from scratch
    lista = meta.get("image_list")
    if isinstance(lista, list):  # the old shape: only main screenshots
        secciones = [lista]
    elif isinstance(lista, dict):
        episodios = lista.get("episodes")
        secciones = [lista.get("main") or [], *(episodios.values() if isinstance(episodios, dict) else [])]
    else:
        return None
    urls = {img.get(k) for imgs in secciones if isinstance(imgs, list) for img in imgs if isinstance(img, dict)
            for k in _URLS if img.get(k)}
    if not urls:
        return None
    try:
        with db() as conn:
            caidas = _caidas_entre(conn, urls)
    except Exception as exc:  # without the marks, a dead link could be published again
        raise CapturasSinQuitar(t(
            "No se pudo comprobar qué capturas de la preparación anterior ya no cargan ({error}). No se lanza "
            "Uploadrr, para no publicar enlaces rotos: reinténtalo.", error=texto_de_error(exc))) from None
    quitadas = 0
    for imgs in secciones:
        for img in imgs if isinstance(imgs, list) else []:
            if isinstance(img, dict) and any(img.get(k) in caidas for k in _URLS):
                # Without any URL key Uploadrr counts it as missing (manager._missing_urls) and uploads it again.
                for k in _URLS:
                    img.pop(k, None)
                quitadas += 1
    if not quitadas:
        return None
    if not escribir:
        raise CapturasSinQuitar(t(
            "Otra subida está usando la carpeta temporal de este archivo y en ella hay capturas que ya no cargan. No "
            "se lanza Uploadrr, para no publicar enlaces rotos: reinténtalo cuando termine."))
    # Into a file beside it, then renamed over it: a write cut halfway never leaves the preparation's meta.json
    # broken (Uploadrr would lose its resume state, BASE.torrent included).
    nuevo = meta_path.with_name(meta_path.name + ".nuevo")
    try:
        nuevo.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        os.replace(nuevo, meta_path)
    except OSError as exc:
        with contextlib.suppress(OSError):  # a cleanup that fails too must not hide why the upload stops
            nuevo.unlink(missing_ok=True)
        raise CapturasSinQuitar(t(
            "No se pudieron quitar de la preparación anterior las capturas que ya no cargan ({error}). No se lanza "
            "Uploadrr, para no publicar enlaces rotos: reinténtalo.", error=texto_de_error(exc))) from None
    return t("Capturas: {n} de la preparación anterior ya no cargan; Uploadrr las vuelve a subir.", n=quitadas)


def _image_list_from(filas: list[dict], actuales: dict | None, destino: Tracker) -> tuple[dict, set] | None:
    """The `image_list` for Uploadrr from one earlier upload's artifacts, and its distinct URLs; None if its file
    fingerprint is not the current one, a host is not taken by `destino`, a row is unreadable or it has no main
    screenshots."""
    try:
        return _image_list_or_none(filas, actuales, destino)
    except (TypeError, ValueError, KeyError, AttributeError):  # a damaged row: that upload's screenshots don't serve
        return None


def _image_list_or_none(filas: list[dict], actuales: dict | None, destino: Tracker) -> tuple[dict, set] | None:
    huella = next((json.loads(f["value"]) for f in filas if f["artifact_type"] == "huella_capturas"), None)
    if huella is None or actuales is None or huella != actuales:
        return None
    # A screenshot the weekly check found dead (services/screenshot_health.py): that set no longer serves.
    if any(f["artifact_type"] == "captura_caida" for f in filas):
        return None
    lista: dict = {"main": [], "episodes": {}}
    distintas = set()  # en un pack, las principales también están en su capítulo
    for captura in filas:
        if captura["artifact_type"] != "captura":
            continue
        datos = json.loads(captura.get("raw_json"))
        urls = {k: datos.get(k) or "" for k in _URLS}
        if not all(admite_host(destino, u) for u in urls.values() if u):
            return None
        seccion = lista["main"] if datos["capitulo"] is None else lista["episodes"].setdefault(datos["capitulo"], [])
        seccion.append({**urls, "local_file": captura["path"] or ""})
        distintas.add(captura["url"])
    return (lista, distintas) if lista["main"] else None
