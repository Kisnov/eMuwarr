"""Are the screenshots of past uploads still online?

Every finished upload keeps the hosted URLs of its screenshots (`upload_artifacts` of type `captura`,
upload_execution/capturas_alojadas.py). Image hosts close, purge old images or change domain, and the torrent page on
the tracker is left with broken images. A weekly task asks each URL once and keeps the dead ones as artifacts of type
`captura_caida` (url, and the reason as `value`), so that:

- the upload's detail page says how many no longer load;
- the bell names the uploads that lost screenshots since the last run;
- «Subir también a…» doesn't pass dead screenshots to another tracker (capturas_alojadas skips that upload's set and
  Uploadrr makes new ones).

A URL counts as dead only on a clear answer: 404 or 410, a direct image link that now answers a web page, or a host
that doesn't answer at all, asked twice, while the others do (a home connection that is down says nothing about the
hosts). A direct link that now redirects to another image (a host's «removed» placeholder) counts as not an image. A
timeout or a 5xx is left as it was.

A library can hold tens of thousands of screenshots and the scheduled tasks run one after another, so one run stops
after `TIME_BUDGET_S` and stores where it got to (`app_state` `CURSOR_KEY`); the next run goes on from there.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Optional
from urllib.parse import urlparse

from ..i18n import t

logger = logging.getLogger(__name__)

DEAD = "captura_caida"
# How many URLs are asked at once, and how long each may take.
WORKERS = 4
TIMEOUT_S = 15.0
# Only the start of the body is read: enough for the content type.
READ_LIMIT = 1024
# How long one run may ask before it stops and leaves the rest for the next one, and how many URLs go per round.
TIME_BUDGET_S = 10 * 60
ROUND = 40
CURSOR_KEY = "capturas_cursor"

OK, GONE, NOT_IMAGE, NO_ANSWER, UNKNOWN = "ok", "gone", "not_image", "no_answer", "unknown"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def probe(url: str, direct: bool) -> str:
    """One URL's state: ok, gone (404/410), not_image (a direct link that answers a web page), no_answer (no
    connection at all) or unknown (timeout, 5xx, anything else)."""
    from ..integrations.http_cliente import ErrorConexion, ErrorHTTP, pedir
    try:
        response = pedir("GET", url, timeout=TIMEOUT_S, limite=READ_LIMIT)
    except ErrorHTTP as exc:
        return GONE if exc.status in (404, 410) else UNKNOWN
    except ErrorConexion as exc:
        return UNKNOWN if exc.tiempo_agotado else NO_ANSWER
    except Exception:  # a malformed URL, anything odd: not a verdict
        return UNKNOWN
    kind = (response.headers.get("content-type") or "").lower()
    if direct and (kind.startswith("text/html") or _redirected_elsewhere(response, url)):
        return NOT_IMAGE
    return OK


def _redirected_elsewhere(response, url: str) -> bool:
    """True when the answer came from another path than the one asked: a deleted image sent to a placeholder."""
    try:
        final = str(response.url)
    except Exception:  # a response with no request: nothing to compare
        return False
    return bool(final) and urlparse(final).path.rstrip("/") != urlparse(url).path.rstrip("/")


def _screenshots(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT a.upload_job_id, a.url, a.raw_json FROM upload_artifacts a JOIN upload_jobs j ON j.id = a.upload_job_id "
        "WHERE a.artifact_type = 'captura' AND j.status = 'completed' AND a.url IS NOT NULL AND a.url != '' "
        "ORDER BY a.upload_job_id, a.id").fetchall()
    found = []
    for job_id, url, raw in rows:
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            data = {}
        # The stored URL is the direct image when there is one (img_url, raw_url), else the host's page (web_url).
        direct = url in (data.get("img_url"), data.get("raw_url"))
        found.append({"job_id": job_id, "url": url, "direct": direct})
    return found


def dead_reason(state: str) -> Optional[str]:
    return {GONE: t("El host la ha borrado."), NOT_IMAGE: t("El enlace ya no lleva a una imagen."),
            NO_ANSWER: t("El host no responde.")}.get(state)


def _ask(conn: sqlite3.Connection, urls: dict[str, bool], probe_fn: Callable[[str, bool], str], budget_s: float,
         clock: Callable[[], float]) -> dict[str, str]:
    """The state of each URL asked in this run: from where the last run stopped, in rounds, until all are asked or
    the time is up (then the cursor stays at the last one asked). A URL with no answer is asked once more."""
    from ..database import get_state, set_state
    ordered = sorted(urls)
    cursor = get_state(conn, CURSOR_KEY) or ""
    start = bisect_right(ordered, cursor) if cursor else 0
    ordered = ordered[start:] + ordered[:start]
    deadline = clock() + budget_s
    states: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i in range(0, len(ordered), ROUND):
            if clock() >= deadline:
                break
            part = ordered[i:i + ROUND]
            states.update(zip(part, pool.map(lambda u: probe_fn(u, urls[u]), part)))
        again = [u for u, s in states.items() if s == NO_ANSWER]
        states.update(zip(again, pool.map(lambda u: probe_fn(u, urls[u]), again)))
    asked = [u for u in ordered if u in states]
    set_state(conn, CURSOR_KEY, asked[-1] if len(asked) < len(ordered) else "")
    conn.commit()
    return states


def check(conn: sqlite3.Connection, *, probe_fn: Optional[Callable[[str, bool], str]] = None,
          budget_s: float = TIME_BUDGET_S, clock: Callable[[], float] = time.monotonic) -> dict:
    """Ask the screenshot URLs of the finished uploads once (as many as fit in `budget_s`) and store the dead ones.
    Returns `checked`, `dead` (URLs), `jobs` (uploads with a dead screenshot) and `new_jobs` (those that had none
    dead before this run)."""
    shots = _screenshots(conn)
    urls = {s["url"]: s["direct"] for s in shots}
    states = _ask(conn, urls, probe_fn or probe, budget_s, clock)
    shots = [s for s in shots if s["url"] in states]
    # A host that answers nothing counts as down only when some other host answered: otherwise it's our network.
    answered = {urlparse(u).hostname for u, s in states.items() if s in (OK, GONE, NOT_IMAGE)}
    if not answered:
        for url, state in states.items():
            if state == NO_ANSWER:
                states[url] = UNKNOWN
    else:
        by_host: dict[str, set[str]] = {}
        for url, state in states.items():
            by_host.setdefault(urlparse(url).hostname or "", set()).add(state)
        for url, state in states.items():
            host_states = by_host[urlparse(url).hostname or ""]
            if state == NO_ANSWER and (host_states - {NO_ANSWER, UNKNOWN}):
                # The host answered for other images: this one is a passing failure, not a dead host.
                states[url] = UNKNOWN

    before = {r[0] for r in conn.execute(f"SELECT DISTINCT upload_job_id FROM upload_artifacts "
                                         f"WHERE artifact_type = '{DEAD}'").fetchall()}
    now = _now()
    for shot in shots:
        state = states[shot["url"]]
        reason = dead_reason(state)
        if reason:
            exists = conn.execute(f"SELECT 1 FROM upload_artifacts WHERE artifact_type = '{DEAD}' "
                                  "AND upload_job_id = ? AND url = ?", (shot["job_id"], shot["url"])).fetchone()
            if not exists:
                conn.execute("INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, created_at) "
                             "VALUES (?, ?, ?, ?, ?)", (shot["job_id"], DEAD, shot["url"], reason, now))
        elif state == OK:
            conn.execute(f"DELETE FROM upload_artifacts WHERE artifact_type = '{DEAD}' AND upload_job_id = ? "
                         "AND url = ?", (shot["job_id"], shot["url"]))
    conn.commit()
    jobs = sorted(r[0] for r in conn.execute(f"SELECT DISTINCT upload_job_id FROM upload_artifacts "
                                             f"WHERE artifact_type = '{DEAD}'").fetchall())
    dead = sorted(u for u, s in states.items() if dead_reason(s))
    return {"checked": len(states), "dead": dead, "jobs": jobs, "new_jobs": [j for j in jobs if j not in before]}


def counts(conn: sqlite3.Connection, job_id: int) -> tuple[int, int]:
    """(dead, total) screenshots of one upload, for its detail page."""
    total = conn.execute("SELECT COUNT(*) FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = 'captura'",
                         (job_id,)).fetchone()[0]
    dead = conn.execute(f"SELECT COUNT(*) FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = '{DEAD}'",
                        (job_id,)).fetchone()[0]
    return int(dead), int(total)


def run_task(conn: sqlite3.Connection) -> tuple[str, str]:
    """The scheduled task: check, warn in the bell about uploads that lost screenshots since last time, summarise."""
    result = check(conn)
    if result["new_jobs"]:
        from .notification_center import emit
        new = result["new_jobs"]
        titles = [r[0] for r in conn.execute(
            f"SELECT COALESCE(title, '#' || id) FROM upload_jobs WHERE id IN ({','.join('?' * len(new))}) ORDER BY id",
            new).fetchall()]
        emit(conn, "capturas_caidas",
             t("Capturas caídas en {n} subidas", n=len(new)) if len(new) > 1 else t("Capturas caídas en una subida"),
             t("Ya no se ven algunas capturas de: {titles}. La página del torrent en el tracker las enseña rotas.",
               titles=", ".join(titles[:5]) + ("…" if len(titles) > 5 else "")),
             level="warning", entity_type="upload_job", entity_id=new[0])
    summary = t("{checked} capturas comprobadas, {dead} caídas en {jobs} subidas.", checked=result["checked"],
                dead=len(result["dead"]), jobs=len(result["jobs"]))
    return "completed", summary
