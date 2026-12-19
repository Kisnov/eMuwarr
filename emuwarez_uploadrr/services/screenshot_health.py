"""Are the screenshots of past uploads still online?

Every finished upload keeps the hosted URLs of its screenshots (`upload_artifacts` of type `captura`,
upload_execution/capturas_alojadas.py). Image hosts close, purge old images or change domain, and the torrent page on
the tracker is left with broken images. A weekly task asks each URL once and keeps the dead ones as artifacts of type
`captura_caida` (url, and the reason as `value`), so that:

- the upload's detail page says how many no longer load;
- the bell names the uploads that lost screenshots since the last run;
- «Subir también a…» doesn't pass dead screenshots to another tracker (capturas_alojadas skips that upload's set and
  Uploadrr makes new ones).

A URL counts as dead only on a clear answer: 404 or 410, a direct image link that now redirects to a web page or to a
host's «removed» placeholder image, or a host that doesn't answer at all, asked twice, while the others do (a home
connection that is down says nothing about the hosts). A timeout, a 5xx, a TLS failure or a web page answered in place
of the image (a maintenance or anti-bot page) is left as it was. Only public addresses are asked, on every redirect
too (`http_cliente.pedir_publica`): the URLs come from image hosts.

A library can hold tens of thousands of screenshots and the scheduled tasks run one after another, so one run stops
after `TIME_BUDGET_S` and stores where it got to (`app_state` `CURSOR_KEY`); the next run goes on from there.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from bisect import bisect_right
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Optional
from urllib.parse import unquote, urlparse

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

_SLOTS = threading.BoundedSemaphore(WORKERS)

OK, GONE, NOT_IMAGE, NO_ANSWER, UNKNOWN = "ok", "gone", "not_image", "no_answer", "unknown"
# The host answered but the screenshot can't be judged (a 5xx, a web page at its own address, a body that isn't an
# image): stored like `unknown`, but it still shows the host is up, so another URL of it that got no answer isn't dead.
ANSWERED = "answered"

# The first bytes of the image formats the hosts serve (WEBP and AVIF/HEIF are checked apart: their mark isn't first).
_IMAGE_MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"BM")
_ISO_IMAGE_BRANDS = (b"avif", b"avis", b"heic", b"heix", b"mif1")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def probe(url: str, direct: bool, limit: Optional[float] = None) -> Optional[str]:
    """One URL's state: ok, gone (404/410), not_image (a direct link that answers a web page or another image),
    no_answer (the host can't be reached at all), answered (the host answered, but not with something to judge:
    5xx, a web page or a body that isn't an image at a direct link's own address) or unknown (timeout, TLS, too many
    redirects, anything else); None when it wasn't asked at all (no free slot in time). `limit` caps the seconds the
    whole call may take, the wait for a slot included (the run's own time left)."""
    from ..integrations.http_cliente import ErrorConexion, ErrorHTTP, PlazoAgotado, con_plazo, pedir_publica
    # A request the clock limit leaves behind keeps running in its thread: it keeps its slot until it really ends,
    # so no more than WORKERS requests are ever out at once, abandoned ones included.
    # One clock limit covers both the wait for a slot and the request itself.
    slots = _SLOTS  # taken once: a request left behind gives its slot back to the semaphore it took it from
    limit = TIMEOUT_S * 2 if limit is None else min(limit, TIMEOUT_S * 2)
    deadline = time.monotonic() + limit
    # No free slot in time (requests left behind still hold them) is None: not asked, so the run stops there and
    # the next one starts from this URL instead of counting it as checked.
    if limit <= 0 or not slots.acquire(timeout=limit):
        return None
    left = deadline - time.monotonic()
    if left <= 0:
        slots.release()
        return None
    started = threading.Event()

    def ask() -> object:
        started.set()
        try:
            return pedir_publica(url, timeout=TIMEOUT_S, limite=READ_LIMIT, plazo=deadline)
        finally:
            slots.release()

    try:
        # The whole call has a clock limit too: the client's timeout doesn't cover a DNS lookup that hangs.
        response = con_plazo(ask, left)
    except ErrorHTTP as exc:
        return GONE if exc.status in (404, 410) else ANSWERED
    except ErrorConexion as exc:
        if exc.respondio:
            return ANSWERED  # a redirect came back before the next hop failed: the host is up, nothing to judge
        # Only a failed connection (DNS, refused, unreachable) says the host is gone; a host that answered with a
        # redirect loop, a broken TLS handshake or a cut response did answer, and a private address isn't asked.
        if exc.tiempo_agotado or not exc.sin_conexion:
            return UNKNOWN
        return NO_ANSWER
    except PlazoAgotado:
        return UNKNOWN  # the request may still start or run: its own thread gives the slot back
    except Exception:  # a malformed URL, anything odd: not a verdict
        if not started.is_set():
            slots.release()  # the thread never ran (it couldn't start): its slot is free again
        return UNKNOWN
    if not direct:
        return OK
    if _redirected(response, url) and _placeholder_name(response):
        # Sent to a «removed» page or image (Imgur's removed.png): the host says it's gone. A redirect to any other
        # page (maintenance, a login) is no verdict.
        return NOT_IMAGE
    # Only a body that starts like an image says it loads again (a 200 with a JSON error, a 204 or an error sent as
    # `image/png` doesn't). A web page at the image's own address is most likely a passing maintenance or anti-bot
    # page: no verdict either.
    return OK if _is_image(response.content) else ANSWERED


_REAL_PROBE = probe


def _is_image(body: bytes) -> bool:
    """Whether the body starts like an image. The content type alone isn't enough: a host can send its error page
    as `image/png`."""
    return (body.startswith(_IMAGE_MAGIC) or (body[:4] == b"RIFF" and body[8:12] == b"WEBP")
            or (body[4:8] == b"ftyp" and body[8:12] in _ISO_IMAGE_BRANDS))


# Whole words in the name of the image a host sends a deleted one to (Imgur's removed.png and the like).
_PLACEHOLDER_WORDS = frozenset({"removed", "deleted", "notfound", "missing", "unavailable", "404"})


def _final_url(response) -> str:
    try:
        return str(response.url)
    except Exception:  # a response with no request: nothing to compare
        return ""


def _redirected(response, url: str) -> bool:
    final = _final_url(response)
    if not final:
        return False
    a, b = urlparse(final), urlparse(url)
    # The client writes the host in lower case and may quote the path: compare what they mean.
    return ((a.hostname, unquote(a.path).rstrip("/"), a.query) != (b.hostname, unquote(b.path).rstrip("/"), b.query))


def _placeholder_name(response) -> bool:
    """True when the final file name says the image is gone (`removed.png`, `image_not_found.gif`). A redirect to
    a CDN or a new name for the same image is fine, even one that happens to hold such letters (`a404b.png`)."""
    name = urlparse(_final_url(response)).path.rstrip("/").rsplit("/", 1)[-1].lower()
    words = {w for w in re.split(r"[^a-z0-9]+", name.rsplit(".", 1)[0]) if w}
    return bool(words & _PLACEHOLDER_WORDS) or {"not", "found"} <= words


def _screenshots(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT a.upload_job_id, a.url, a.raw_json FROM upload_artifacts a JOIN upload_jobs j ON j.id = a.upload_job_id "
        "WHERE a.artifact_type = 'captura' AND j.status = 'completed' AND a.url IS NOT NULL AND a.url != '' "
        "ORDER BY a.upload_job_id, a.id").fetchall()
    found: dict[tuple[int, str], dict] = {}
    for job_id, url, raw in rows:
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        # The stored URL is the direct image when there is one (img_url, raw_url), else the host's page (web_url).
        direct = url in (data.get("img_url"), data.get("raw_url"))
        # A pack can list one hosted screenshot twice (main set and an episode): one entry per upload and URL, with
        # every URL its rows hand Uploadrr, since its dead mark is keyed that way.
        shot = found.setdefault((job_id, url), {"job_id": job_id, "url": url, "direct": direct, "probes": {}})
        probes = shot["probes"]
        probes[url] = probes.get(url, False) or direct
        # Uploadrr's description links and shows `raw_url` (uploadrr/src/utils/descgen.py), which can differ from
        # the stored one (a host's thumbnail as img_url): ask it too, since that's what the tracker page shows.
        raw_url = data.get("raw_url")
        if isinstance(raw_url, str) and raw_url.startswith(("http://", "https://")):
            probes[raw_url] = True
    return list(found.values())


def dead_reason(state: str) -> Optional[str]:
    return {GONE: t("El host la ha borrado."), NOT_IMAGE: t("El enlace ya no lleva a una imagen."),
            NO_ANSWER: t("El host no responde.")}.get(state)


def _ask(conn: sqlite3.Connection, groups: dict[str, dict[str, bool]],
         probe_fn: Callable[[str, bool], Optional[str]], budget_s: float, clock: Callable[[], float]) -> dict[str, str]:
    """The state of each URL asked in this run: from where the last run stopped, in rounds, until all are asked or
    the time is up (then the cursor stays at the last one asked). A screenshot's URLs (`groups`: stored URL -> every
    URL to ask for it) are asked together, so one cut by the time is judged whole in a later run. A URL with no answer
    is asked once more if there is time left; one that isn't stays unknown (one failure isn't a dead host)."""
    from ..database import get_state, set_state
    ordered = sorted(groups)
    cursor = get_state(conn, CURSOR_KEY) or ""
    start = bisect_right(ordered, cursor) if cursor else 0
    ordered = ordered[start:] + ordered[:start]
    deadline = clock() + budget_s
    direct: dict[str, bool] = {}
    for probes in groups.values():
        for url, is_direct in probes.items():
            # A URL that is one screenshot's image and another's page is judged as an image (the stricter check).
            direct[url] = direct.get(url, False) or is_direct
    states: dict[str, str] = {}
    # One request per URL in a run: the first group to need it asks, the others wait for that answer, so a URL two
    # screenshots share gets one verdict (no second request racing it and overwriting a passing failure or success).
    in_flight: dict[str, Future] = {}
    in_flight_lock = threading.Lock()

    def ask_one(url: str) -> Optional[str]:
        # Checked as each request starts, not per round: a round already handed to the pool can't run past the time.
        left = deadline - clock()
        if left <= 0:
            return None
        # The real probe also gets the run's time left, so one that starts near the end can't run past it.
        return probe_fn(url, direct[url], left) if probe_fn is _REAL_PROBE else probe_fn(url, direct[url])

    def ask(key: str) -> Optional[dict[str, str]]:
        found: dict[str, str] = {}
        for url in groups[key]:
            with in_flight_lock:
                answer = in_flight.get(url)
                mine = answer is None
                if mine:
                    answer = in_flight[url] = Future()
            if mine:
                try:
                    answer.set_result(ask_one(url))
                except BaseException as exc:
                    answer.set_exception(exc)
                    raise
            state = answer.result()  # the owner's ask is bounded by the run's deadline
            if state is None:
                return None  # out of time partway: the whole screenshot waits for the next run
            found[url] = state
        return found

    done: list[str] = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for i in range(0, len(ordered), ROUND):
            part = ordered[i:i + ROUND]
            answers = [(k, a) for k, a in zip(part, pool.map(ask, part)) if a is not None]
            for key, found in answers:
                states.update(found)
                done.append(key)
            if len(answers) < len(part):
                break
        again = [u for u, s in states.items() if s == NO_ANSWER]
        # One that isn't asked again in time stays unknown: one failure isn't a dead host.
        states.update((u, UNKNOWN if a is None else a) for u, a in zip(again, pool.map(ask_one, again)))
    # The next run starts at the first screenshot not asked (the pool may have started a later one first).
    finished = set(done)
    first_left = next((i for i, k in enumerate(ordered) if k not in finished), None)
    if first_left is None:
        set_state(conn, CURSOR_KEY, "")
    elif first_left:
        set_state(conn, CURSOR_KEY, ordered[first_left - 1])
    # Not committed here: `check` commits the cursor with the marks and the note, so a pass that fails keeps neither.
    return states


def check(conn: sqlite3.Connection, *, probe_fn: Optional[Callable[[str, bool], Optional[str]]] = None,
          budget_s: float = TIME_BUDGET_S, clock: Callable[[], float] = time.monotonic) -> dict:
    """Ask the screenshot URLs of the finished uploads once (as many as fit in `budget_s`), store the dead ones and
    put a note in the bell, in the same transaction, for the uploads that lost one.
    Returns `checked`, `dead` (URLs found dead in this run), `jobs` (the uploads they belong to) and `new_jobs`
    (those that got a newly dead one in this run)."""
    shots = _screenshots(conn)
    groups: dict[str, dict[str, bool]] = {}
    for shot in shots:
        group = groups.setdefault(shot["url"], {})
        for url, direct in shot["probes"].items():
            group[url] = group.get(url, False) or direct
    states = _ask(conn, groups, probe_fn or probe, budget_s, clock)
    # A screenshot is judged only once all its URLs were asked in this run.
    shots = [s for s in shots if all(u in states for u in s["probes"])]
    # A host that answers nothing counts as down only when some other host answered: otherwise it's our network.
    answered = {urlparse(u).hostname for u, s in states.items() if s in (OK, GONE, NOT_IMAGE, ANSWERED)}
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

    def shot_state(shot: dict) -> str:
        # Dead when any of its URLs is (the tracker page shows that one broken); healthy only when all load.
        mine = [states[u] for u in shot["probes"]]
        return next((s for s in mine if dead_reason(s)), OK if all(s == OK for s in mine) else UNKNOWN)

    newly_dead: set[int] = set()
    changed: set[int] = set()
    stored = 0
    now = _now()
    try:
        # The marks already there, read once (not one lookup per new mark while the write transaction is open): pair ->
        # (row id, the links it holds).
        marked: dict[tuple[int, str], tuple[int, list]] = {}
        for row_id, job_id, url, raw in conn.execute(
                f"SELECT id, upload_job_id, url, raw_json FROM upload_artifacts WHERE artifact_type = '{DEAD}'"):
            try:
                held = json.loads(raw or "{}").get("links") or []
            except (ValueError, AttributeError):
                held = []
            marked[(job_id, url)] = (row_id, held if isinstance(held, list) else [])
        for shot in shots:
            state = shot_state(shot)
            reason = dead_reason(state)
            pair = (shot["job_id"], shot["url"])
            if reason:
                # The links that failed go with the mark: another upload can share one of them (its raw_url) under
                # a different stored URL, and the reuse at upload time rules that one out too.
                links = sorted(u for u in shot["probes"] if dead_reason(states[u]))
                if pair in marked:
                    row_id, held = marked[pair]
                    # Already marked: a link that fails now (the raw one after the stored one) joins those it holds.
                    merged = sorted(set(held) | set(links))
                    if merged != sorted(held):
                        conn.execute("UPDATE upload_artifacts SET raw_json = ? WHERE id = ?",
                                     (json.dumps({"links": merged}), row_id))
                        marked[pair] = (row_id, merged)
                    continue
                # Only for an upload that still exists: one deleted while the URLs were asked is skipped.
                cursor = conn.execute(
                    "INSERT INTO upload_artifacts (upload_job_id, artifact_type, url, value, raw_json, created_at) "
                    "SELECT ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM upload_jobs WHERE id = ?)",
                    (shot["job_id"], DEAD, shot["url"], reason, json.dumps({"links": links}), now, shot["job_id"]))
                if cursor.rowcount:
                    marked[pair] = (cursor.lastrowid, links)
                    newly_dead.add(shot["job_id"])
            elif state == OK and pair in marked:
                # Only a pair that has a mark: a DELETE per healthy screenshot would scan the table each time.
                conn.execute(f"DELETE FROM upload_artifacts WHERE artifact_type = '{DEAD}' AND upload_job_id = ? "
                             "AND url = ?", (shot["job_id"], shot["url"]))
                marked.pop(pair, None)
                changed.add(shot["job_id"])
        note = _note(conn, sorted(newly_dead))
        if note:
            # In the same transaction as the rows: a restart in between can't mark them without the bell knowing.
            from .notification_center import emit
            stored = emit(conn, "capturas_caidas", note[0], note[1], level="warning", entity_type="upload_job",
                          entity_id=min(newly_dead), commit=False, dispatch=False, announce=False)
        # The summary is read before the commit too: a query that fails undoes the pass (cursor, marks, note).
        # Both counted over this run's URLs of the uploads that still exist, so the summary's two numbers speak of the
        # same thing and a deleted upload isn't counted.
        dead_shots = [shot for shot in shots if dead_reason(shot_state(shot))]
        candidates = sorted({shot["job_id"] for shot in dead_shots})
        left: set[int] = set()
        for i in range(0, len(candidates), 500):  # in batches: SQLite caps the parameters of one query
            part = candidates[i:i + 500]
            left.update(r[0] for r in conn.execute(
                f"SELECT id FROM upload_jobs WHERE id IN ({','.join('?' * len(part))})", part))
        kept = [shot for shot in dead_shots if shot["job_id"] in left]
        dead = sorted({shot["url"] for shot in kept})
        jobs = sorted({shot["job_id"] for shot in kept})
        conn.commit()
    except Exception:
        # All of the pass or none: marks kept without their note would never count as new again.
        conn.rollback()
        raise
    if note:
        from .notification_center import forward
        forward(conn, "capturas_caidas", note[0], note[1], stored=bool(stored), level="warning")
    changed |= newly_dead
    if changed:
        from .events import EVENT_SCREENSHOTS, publish
        publish(EVENT_SCREENSHOTS, {"job_ids": sorted(changed)})
    return {"checked": len({s["url"] for s in shots}), "dead": dead, "jobs": jobs, "new_jobs": sorted(newly_dead)}


def _note(conn: sqlite3.Connection, new: list[int]) -> Optional[tuple[str, str]]:
    """The bell's title and text for the uploads that lost a screenshot in this run, or None."""
    if not new:
        return None
    shown = sorted(new)[:6]  # the text names five; a sixth only says there are more
    titles = [r[0] for r in conn.execute(
        f"SELECT COALESCE(title, '#' || id) FROM upload_jobs WHERE id IN ({','.join('?' * len(shown))}) ORDER BY id",
        shown).fetchall()]
    title = t("Capturas caídas en {n} subidas", n=len(new)) if len(new) > 1 else t("Capturas caídas en una subida")
    return title, t("Ya no se ven algunas capturas de: {titles}. La página del torrent en el tracker las enseña rotas.",
                    titles=", ".join(titles[:5]) + ("…" if len(new) > 5 else ""))


def counts(conn: sqlite3.Connection, job_id: int) -> tuple[int, int]:
    """(dead, total) screenshots of one upload, for its detail page."""
    # By URL on both sides: a pack can list the same hosted screenshot in its main set and in an episode.
    total = conn.execute("SELECT COUNT(DISTINCT url) FROM upload_artifacts WHERE upload_job_id = ? "
                         "AND artifact_type = 'captura'",
                         (job_id,)).fetchone()[0]
    dead = conn.execute(f"SELECT COUNT(*) FROM upload_artifacts WHERE upload_job_id = ? AND artifact_type = '{DEAD}'",
                        (job_id,)).fetchone()[0]
    return int(dead), int(total)


_RUNNING = threading.Lock()


_BELL_KEY = "capturas_caidas_en_campana"


def bell_takes_the_note_once(conn: sqlite3.Connection) -> None:
    """A bell whose events were already chosen has a closed list without this new one: add it once, at startup
    before Settings can save anything (web/app.py), as the migrations do for the bell's other new events (the chats
    stay opt-in). Once only, so a user who later takes it out keeps it out."""
    from ..database import activar_evento_en_la_campana, get_state, set_state
    if get_state(conn, _BELL_KEY):
        return
    activar_evento_en_la_campana(conn, "capturas_caidas")
    set_state(conn, _BELL_KEY, "1")
    conn.commit()


def run_task(conn: sqlite3.Connection) -> tuple[str, str]:
    """The scheduled task: check (which warns in the bell about uploads that lost a screenshot), summarise. A
    second run while one is still asking (a tick after the claim's grace) skips."""
    if not _RUNNING.acquire(blocking=False):
        from .scheduler import ALREADY_RUNNING
        return ALREADY_RUNNING, t("Ya hay una comprobación de capturas en marcha.")
    try:
        result = check(conn)
    finally:
        _RUNNING.release()
    if len(result["jobs"]) == 1:
        summary = t("{checked} capturas comprobadas, {dead} caídas en una subida.", checked=result["checked"],
                    dead=len(result["dead"]))
    else:
        summary = t("{checked} capturas comprobadas, {dead} caídas en {jobs} subidas.", checked=result["checked"],
                    dead=len(result["dead"]), jobs=len(result["jobs"]))
    return "completed", summary
