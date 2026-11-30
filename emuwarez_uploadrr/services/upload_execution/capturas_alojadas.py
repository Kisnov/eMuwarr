"""Las capturas que una subida dejó alojadas, para que otra del mismo fichero a otro tracker no las rehaga.

Al terminar, cada subida apunta como artefactos (`captura`, una por imagen, y `huella_capturas`) las URL del
`image_list` de su `tmp/<nombre>/meta.json` y la huella del fichero. Una subida que reutiliza la preparación de otra
(`--resume`) cuando el mantenimiento ya borró ese `tmp/<nombre>` recibe esas URL en un meta.json nuevo: Uploadrr-EMU da
por hechas las capturas que ya tienen URL (`screenshots/manager.py`, `_missing_urls`). Solo con el mismo fichero y con
hosts que admite el tracker de destino; si no, se rehacen como siempre.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from ...database import rows_to_dicts
from ..trackers import Tracker
from .comun import _get_db_conn
from .consultas import subida_con_el_mismo_fichero, tracker_del_trabajo
from .registro import create_upload_artifact

_URLS = ("img_url", "raw_url", "web_url")
_SUYOS = "artifact_type IN ('captura', 'huella_capturas')"


def _meta_json(uploadrr_path: str, prepared_path: str) -> Path:
    return Path(uploadrr_path) / "tmp" / Path(prepared_path).name / "meta.json"


def _huellas(prepared_path: str) -> dict | None:
    """La huella de cada fichero que se sube (el de una película o los de la carpeta de un pack); None si falta uno."""
    from ..upload_queue import _huella_de
    ruta = Path(prepared_path)
    ficheros = sorted(p for p in ruta.iterdir() if p.is_file()) if ruta.is_dir() else [ruta]
    huellas = {p.name: _huella_de(str(p)) for p in ficheros}
    return huellas if huellas and None not in huellas.values() else None


def admite_host(tracker: Tracker, url: str) -> bool:
    """Si el tracker acepta imágenes de ese host; la misma regla que `RehostManager._extract_host` de Uploadrr-EMU."""
    host = urlparse(url).hostname or ""
    return not tracker.hosts_imagen or any(
        host == h or host.endswith("." + h) or host == h.split(".")[0] for h in tracker.hosts_imagen)


def guardar(job_id: int, uploadrr_path: str, prepared_path: str) -> int:
    """Apunta las capturas con URL que dejó la subida y la huella de su fichero; devuelve cuántas. Solo si
    Uploadrr-EMU marcó el paso `screenshots`: sin él, alguna se quedó sin subir."""
    try:
        meta = json.loads(_meta_json(uploadrr_path, prepared_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    lista = meta.get("image_list")
    huellas = _huellas(prepared_path)
    if "screenshots" not in (meta.get("pasos_hechos") or []) or not isinstance(lista, dict) or huellas is None:
        return 0
    # Las principales sin capítulo; las de un pack, con el suyo (SxxEyy).
    secciones = [(None, lista.get("main") or []), *(lista.get("episodes") or {}).items()]
    conn = _get_db_conn()
    try:
        conn.execute(f"DELETE FROM upload_artifacts WHERE upload_job_id = ? AND {_SUYOS}", (job_id,))
        total = 0
        for capitulo, imagenes in secciones:
            for indice, img in enumerate(imagenes):
                urls = {k: img.get(k) or "" for k in _URLS}
                if not any(urls.values()):
                    continue
                url = urls["img_url"] or urls["raw_url"] or urls["web_url"]
                create_upload_artifact(job_id, "captura", name=capitulo, path=img.get("local_file"), url=url,
                                       value=urlparse(url).hostname, conn=conn,
                                       raw={"capitulo": capitulo, "indice": indice, **urls})
                total += 1
        if total:
            create_upload_artifact(job_id, "huella_capturas", value=json.dumps(huellas), conn=conn)
        conn.commit()
        return total
    finally:
        conn.close()


def sembrar(job: dict, uploadrr_path: str) -> str | None:
    """Si `job` reanuda la preparación de una subida a otro tracker y su `tmp/<nombre>` ya no está, escribe en él un
    meta.json con las capturas que esa subida dejó alojadas. Devuelve la línea para el registro, o None si no se
    reutiliza nada (Uploadrr-EMU las hace de nuevo)."""
    prepared = job.get("prepared_path")
    if not job.get("reanuda_uploadrr") or not uploadrr_path or not prepared:
        return None
    conn = _get_db_conn()
    try:
        otra = subida_con_el_mismo_fichero(job, conn)
        filas = rows_to_dicts(conn.execute(
            f"SELECT * FROM upload_artifacts WHERE upload_job_id = ? AND {_SUYOS} ORDER BY id",
            (otra["id"],)).fetchall()) if otra else []
    finally:
        conn.close()
    huella = next((json.loads(f["value"]) for f in filas if f["artifact_type"] == "huella_capturas"), None)
    if huella is None or huella != _huellas(prepared):
        return None
    destino = tracker_del_trabajo(job)
    lista: dict = {"main": [], "episodes": {}}
    distintas = set()  # en un pack, las principales también están en su capítulo
    for f in filas:
        if f["artifact_type"] != "captura":
            continue
        datos = json.loads(f["raw_json"])
        urls = {k: datos.get(k) or "" for k in _URLS}
        if not all(admite_host(destino, u) for u in urls.values() if u):
            return None
        seccion = lista["main"] if datos["capitulo"] is None else lista["episodes"].setdefault(datos["capitulo"], [])
        seccion.append({**urls, "local_file": f["path"] or ""})
        distintas.add(f["url"])
    if not lista["main"]:
        return None
    meta = _meta_json(uploadrr_path, prepared)
    try:
        meta.parent.mkdir(parents=True)  # falla si sigue ahí: Uploadrr-EMU reutiliza lo suyo, como siempre
        meta.write_text(json.dumps({"image_list": lista}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        return None
    return (f"Capturas: se pasan a Uploadrr-EMU las {len(distintas)} que la subida #{otra['id']} dejó alojadas "
            "(su carpeta temporal ya no estaba), para no volver a hacerlas ni a subirlas.")
