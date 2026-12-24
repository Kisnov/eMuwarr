import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  alsoUploadExternal, getExternalUploads, type ExternalAlsoUploadResponse, type ExternalDestination, type ExternalUpload, type ExternalUploadsReport,
} from '../api/uploads'
import { ExternalLinkButtonIcon } from './DetailCard'
import { FilasVirtuales } from './FilasVirtuales'
import { IconoDesplegar } from './Iconos'
import { LogoTracker } from './LogoTracker'
import { useCoincide } from '../hooks/useCoincide'
import { t } from '../i18n'
import { formatBytes, formatDate, formatNumero } from '../utils/format'
import { posterUrl } from '../utils/libraryItem'
import { MAX_ELEMENTOS_LOTE, nuevoLoteId } from '../utils/lote'
import { UMBRAL_VIRTUAL } from '../utils/ventana'
import {
  addUp, BLOCKED_GROUPS, blockedGroup, copyKey, isClear, keepTicks, offersOf, planRequests, rowCopies, rowKey, searchRows,
  skippedByReason, type BlockedGroup,
} from '../utils/externalUploads'

// «Subidas hechas fuera» (services/external_uploads.py), a view of Subidas: your uploads made with other tools, each
// matched to its torrent in qBittorrent and to a library item, and where it could also go with the same file and
// pieces. Nothing goes on its own: each upload goes to the trackers ticked on it, all as one batch.

const COLUMNS = 3
const ROW_HEIGHT = 100

const error = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback)

const toggled = <T,>(set: ReadonlySet<T>, values: readonly T[], on: boolean) => {
  const next = new Set(set)
  for (const v of values) { if (on) next.add(v); else next.delete(v) }
  return next
}

// What each group of uploads that can't go needs. `fix`: something can be done about it.
const groupText = (g: BlockedGroup): { title: string; help: string; fix?: boolean } => ({
  no_target: { title: t('Sin otro tracker configurado'), fix: true, help: t('Añade la clave de otro tracker en Configuración para poder llevarlas.') },
  no_torrent: { title: t('Sin torrent en qBittorrent'), fix: true, help: t('Si aún tienes el contenido, añade a qBittorrent el .torrent descargado de la página de esa subida.') },
  incomplete: { title: t('Incompletas en qBittorrent'), fix: true, help: t('Espera a que su torrent esté al 100 %.') },
  unreachable: { title: t('eMuwarr no ve el fichero'), fix: true, help: t('Revisa las carpetas montadas: eMuwarr tiene que ver el contenido en la misma ruta que qBittorrent.') },
  no_item: { title: t('Sin elemento en la biblioteca'), fix: true, help: t('Añádelas a Radarr, a Sonarr o a una carpeta manual: de ahí salen su ficha y sus idiomas.') },
  ambiguous: { title: t('Varios torrents posibles'), help: t('Hay varios torrents que encajan y no se adivina cuál es.') },
  movie_folder: { title: t('Películas dentro de una carpeta'), help: t('De momento solo se llevan películas de un solo fichero, discos completos y temporadas.') },
  rules: { title: t('Sin ningún tracker posible'), help: t('Unos ya las tienen y otros no las admiten.') },
  taken: { title: t('Ya están en los demás trackers'), help: t('Ya las tienes subidas, o hay una igual o mejor. No hay nada que hacer.') },
})[g]

// The last report, kept by Subidas so the view opens at once and refreshes behind it. The newest read wins; one that
// fails, or finds qBittorrent not answering, leaves the report on screen.
export function useExternalUploads() {
  const [report, setReport] = useState<ExternalUploadsReport | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  // How many reads have arrived: sending waits for one since the view opened.
  const [loads, setLoads] = useState(0)
  const latest = useRef(0)
  const refresh = useCallback(() => {
    const mine = ++latest.current
    setLoading(true)
    getExternalUploads().then(
      r => {
        if (mine !== latest.current) return
        setLoading(false)
        if (!r.qbit_available) {
          setFailure(t('Sin datos de qBittorrent: {reason}', { reason: r.message || t('Sin respuesta de qBittorrent.') }))
          return
        }
        setFailure(null)
        setReport(r)
        setLoads(n => n + 1)
      },
      e => {
        if (mine !== latest.current) return
        setLoading(false)
        setFailure(error(e, t('No se pudo leer la lista.')))
      },
    )
  }, [])
  return { report, failure, loading, loads, refresh }
}

type Report = ReturnType<typeof useExternalUploads>

// Sending what is ticked. It belongs to Subidas and not to the view: leaving the view neither stops the remaining
// requests nor loses what they answered. A long selection goes in several, one after another, all in one batch.
export function useExternalSend(refresh: () => void, onQueued: () => void) {
  const [sending, setSending] = useState<{ done: number; total: number } | null>(null)
  const [result, setResult] = useState<ExternalAlsoUploadResponse | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  // What was sent: once queued it no longer comes in the list.
  const [sent, setSent] = useState<ReadonlyMap<string, ExternalUpload>>(new Map())
  const busy = useRef(false)
  // The current ones: a send can outlast the list it was started from.
  const latest = useRef({ refresh, onQueued })
  latest.current = { refresh, onQueued }
  // The keys of the uploads with some copy queued.
  const send = async (rows: readonly ExternalUpload[], ticked: ReadonlySet<string>): Promise<Set<string>> => {
    const queued = new Set<string>()
    const requests = planRequests(rows, ticked, MAX_ELEMENTOS_LOTE)
    if (busy.current || !requests.length) return queued
    busy.current = true
    setResult(null); setFailure(null)
    const going = new Set(requests.flat().map(rowKey))
    setSent(new Map(rows.filter(r => going.has(rowKey(r))).map(r => [rowKey(r), r])))
    // Several requests share one batch, reserved here: the first may queue too little to get one from the server.
    const lote = requests.length > 1 ? nuevoLoteId() : undefined
    const total = going.size
    let sum: ExternalAlsoUploadResponse | null = null
    let done = 0
    try {
      for (const picks of requests) {
        setSending({ done, total })
        const answer = await alsoUploadExternal(picks, lote)
        sum = addUp(sum, answer)
        done += picks.length
        for (const x of answer.resultados) if (x.status === 'queued') queued.add(rowKey(x))
      }
    } catch (e) {
      setFailure(error(e, t('No se pudo encolar.')))
    } finally {
      busy.current = false
      setSending(null)
    }
    setResult(sum)
    // Also after a failure: a request whose answer got lost may have queued its uploads.
    latest.current.refresh()
    if (sum?.encolados) latest.current.onQueued()
    return queued
  }
  // Closing the view with everything answered: seen.
  const clear = useCallback(() => {
    if (busy.current) return
    setResult(null); setFailure(null)
  }, [])
  return { sending, result, failure, sent, send, clear }
}

type Send = ReturnType<typeof useExternalSend>

// A checkbox that also shows «some of them».
function TickBox({ all, some, label, disabled, onChange }: {
  all: boolean; some: boolean; label: string; disabled: boolean; onChange: (on: boolean) => void
}) {
  const box = useRef<HTMLInputElement>(null)
  useEffect(() => { if (box.current) box.current.indeterminate = some && !all })
  return <input type="checkbox" ref={box} checked={all} disabled={disabled} aria-label={label} onChange={() => onChange(!all)} />
}

type Line =
  | { key: number; group: BlockedGroup; count: number; reason: string | null }
  | { key: number; row: ExternalUpload; reason: string | null }

const lineKey = (l: Line) => l.key

type Tab = 'clear' | 'review' | 'blocked'

export function ExternalUploadsView({ data, send, onClose, onVerLote }: {
  data: Report
  send: Send
  onClose: () => void
  onVerLote?: (loteId: string) => void
}) {
  const { report, failure, loading, loads, refresh } = data
  const { sending, result, failure: sendFailure, sent } = send
  const [loadsAtOpening] = useState(loads)
  // Until one is picked: the first with something to do.
  const [pickedTab, setTab] = useState<Tab | null>(null)
  const [target, setTarget] = useState('')
  const [search, setSearch] = useState('')
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const [unfolded, setUnfolded] = useState<Set<string>>(new Set())
  const [explained, setExplained] = useState(false)
  const [groupsToggled, setGroupsToggled] = useState<Set<BlockedGroup>>(new Set())
  const [applied, setApplied] = useState<ExternalUploadsReport | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const page = useRef<HTMLElement>(null)
  const sendButton = useRef<HTMLButtonElement>(null)
  const box = useRef<HTMLDivElement>(null)
  // On a phone the whole view scrolls and the list has no box of its own (subidas.css).
  const narrow = useCoincide('(max-width: 760px)')
  const scroll = narrow ? page : box
  const header = useRef<HTMLTableSectionElement>(null)

  useEffect(() => { heading.current?.focus() }, [])
  // «Reintentar» goes away once the list arrives: the focus it had moves to the heading.
  const retried = useRef(false)
  useEffect(() => {
    if (failure || !retried.current) return
    retried.current = false
    heading.current?.focus()
  }, [failure])
  useEffect(() => {
    if (!report || applied === report) return
    if (applied) setTicked(k => keepTicks(k, applied.rows, report.rows))
    setTarget(id => (report.ready_by_target[id] ? id : ''))
    setApplied(report)
  }, [report, applied])

  const rows = useMemo(() => report?.rows ?? [], [report])
  const notReadNow = !!report?.not_read_now?.length && (
    <p className="sub-muted sub-t12">{t('No se lee ahora: {trackers}. Sus subidas son las de la última lectura.', { trackers: report.not_read_now.join(', ') })}</p>
  )
  // A stable number per row for the virtual list: its place in the whole report.
  const places = useMemo(() => new Map(rows.map((r, i) => [r, i])), [rows])
  const trackerNames = useMemo(() => new Map([
    ...(report?.sources ?? []).map((x): [string, string] => [x.tracker, x.name]),
    ...(report?.targets ?? []).map((x): [string, string] => [x.id, x.nombre]),
  ]), [report])
  const nameOf = (id: string) => trackerNames.get(id) ?? id
  const ready = useMemo(() => rows.filter(r => offersOf(r).length > 0), [rows])
  const blocked = useMemo(() => rows.filter(r => blockedGroup(r, report?.targets ?? []) !== null), [rows, report])
  const targets = (report?.targets ?? []).filter(x => report?.ready_by_target[x.id])

  const inTarget = useMemo(() => ready.filter(r => offersOf(r, target).length > 0), [ready, target])
  const lists = useMemo(() => ({
    clear: searchRows(inTarget.filter(r => isClear(r, target)), search),
    review: searchRows(inTarget.filter(r => !isClear(r, target)), search),
    blocked: searchRows(blocked, search),
  }), [inTarget, blocked, target, search])
  const tab: Tab = pickedTab ?? (ready.some(r => isClear(r)) || !ready.length ? 'clear' : 'review')
  const shown = lists[tab]
  const clearCopies = useMemo(() => lists.clear.flatMap(r => rowCopies(r, target)), [lists, target])
  // Another tab or tracker is another list: from its start.
  useEffect(() => { if (box.current) box.current.scrollTop = 0 }, [tab, target])
  // With few of them every group starts open; with many, folded, so their titles say what there is.
  const openByDefault = blocked.length <= UMBRAL_VIRTUAL
  const lines = useMemo<Line[]>(() => {
    const line = (row: ExternalUpload, reason: string | null = null): Line => ({ key: places.get(row) ?? -1, row, reason })
    if (tab !== 'blocked') return shown.map(r => line(r))
    return BLOCKED_GROUPS.flatMap((group, i) => {
      const mine = shown.filter(r => blockedGroup(r, report?.targets ?? []) === group)
      if (!mine.length) return []
      const open = openByDefault !== groupsToggled.has(group)
      // The same reason on every row is said once, in the title.
      const reasons = new Set(mine.map(r => (r.state === 'nowhere' ? null : r.reason)))
      const shared = reasons.size === 1 ? [...reasons][0] : null
      return [{ key: -10 - i, group, count: mine.length, reason: shared },
        ...(open ? mine.map(r => line(r, shared || r.state === 'nowhere' ? null : r.reason)) : [])]
    })
  }, [tab, shown, places, groupsToggled, openByDefault, report])

  // What would go: the uploads with some copy ticked, and how many copies to each tracker.
  const chosen = useMemo(() => ready.filter(r => offersOf(r).some(d => ticked.has(copyKey(r, d.tracker)))), [ready, ticked])
  const perTracker = useMemo(() => {
    const counts = new Map<string, number>()
    for (const r of chosen) for (const d of offersOf(r)) if (ticked.has(copyKey(r, d.tracker))) counts.set(d.tracker, (counts.get(d.tracker) ?? 0) + 1)
    return counts
  }, [chosen, ticked])
  const doubtful = useMemo(() => chosen.reduce((n, r) => n + offersOf(r).filter(d => d.state === 'review' && ticked.has(copyKey(r, d.tracker))).length, 0), [chosen, ticked])
  const copies = [...perTracker.values()].reduce((a, b) => a + b, 0)
  // The ticked ones not in the list on screen (another tab, tracker or search): they go too.
  const elsewhere = useMemo(() => { const here = new Set(shown); return chosen.filter(r => !here.has(r)) }, [chosen, shown])
  const showElsewhere = () => {
    setTarget(''); setSearch('')
    setTab(elsewhere.some(r => isClear(r)) ? 'clear' : 'review')
    // Its button is gone: from the start of that list.
    heading.current?.focus()
  }
  const clearAll = () => {
    setTicked(new Set())
    // This button goes away, and on a phone the send one too.
    ;(narrow ? heading : sendButton).current?.focus({ preventScroll: true })
  }
  // The report the view opened with may be old: it can be picked from, but sending waits for one read since then.
  const canSend = chosen.length > 0 && !sending && loads > loadsAtOpening && !failure && applied === report
  const outcome = useRef<HTMLDivElement>(null)
  const submit = async () => {
    if (!canSend) return
    const queued = await send.send(chosen, ticked)
    // On a phone the button is far from what it did, and gone (null: the view was closed meanwhile). Whoever moved on
    // to another control while it was sending stays there.
    if (!document.activeElement || document.activeElement === document.body || document.activeElement === sendButton.current) outcome.current?.focus({ preventScroll: true })
    outcome.current?.scrollIntoView?.({ block: 'nearest' })
    // One with some copy queued leaves the list; one skipped everywhere stays ticked.
    setTicked(k => new Set([...k].filter(x => !queued.has(x.slice(0, x.lastIndexOf('>'))))))
  }

  const poster = (r: ExternalUpload) => (
    <div className="poster-thumb st-poster">
      {r.poster_url && <img src={posterUrl(r.poster_url, 'w92')} alt="" loading="lazy" decoding="async" />}
    </div>
  )
  const identity = (r: ExternalUpload) => (
    <>
      <div className="st-titulo">{r.item_title || r.name}{r.item_title && r.item_type === 'movie' && r.item_year ? <span className="sub-muted"> ({r.item_year})</span> : null}</div>
      {r.item_title && <div className="st-nombre">{r.name}</div>}
      <div className="ext-origen">
        <LogoTracker tracker={r.source} nombre={nameOf(r.source)} size={14} conNombre />
        {r.size ? <span>{formatBytes(r.size)}</span> : null}
        <a href={r.url} target="_blank" rel="noreferrer" aria-label={t('Abrir «{title}» en {tracker}', { title: r.name, tracker: nameOf(r.source) })}>
          {t('Ver ficha')} <ExternalLinkButtonIcon />
        </a>
      </div>
    </>
  )
  // What to know before ticking it, with the search on the tracker for the ones that need it.
  const doubt = (d: ExternalDestination) => (
    <div key={d.tracker} className="st-revisar">
      {d.text}
      {d.search_url && (
        <> <a className="ext-enlace" href={d.search_url} target="_blank" rel="noreferrer">{t('Buscar en {tracker}', { tracker: nameOf(d.tracker) })} <ExternalLinkButtonIcon /></a></>
      )}
    </div>
  )
  // Matched by size: the two paths to compare.
  const paths = (r: ExternalUpload) => r.library_path && r.path && (
    <dl className="ext-rutas">
      <dt>{t('Se siembra')}</dt><dd>{r.path}</dd>
      <dt>{t('Biblioteca')}</dt><dd>{r.library_path}</dd>
    </dl>
  )
  const chip = (r: ExternalUpload, d: ExternalDestination) => {
    const k = copyKey(r, d.tracker)
    const review = d.state === 'review'
    return (
      <label key={d.tracker} className={`ext-destino${review ? ' ext-destino-dudoso' : ''}`} title={review ? d.text ?? undefined : undefined}>
        <input type="checkbox" checked={ticked.has(k)} disabled={!!sending} onChange={e => setTicked(s => toggled(s, [k], e.target.checked))} />
        <LogoTracker tracker={d.tracker} nombre={nameOf(d.tracker)} size={14} conNombre />
        {review && <span className="ext-duda" aria-hidden="true">?</span>}
        {review && <span className="solo-lector">{t('(por revisar)')}</span>}
      </label>
    )
  }

  const paintReady = (r: ExternalUpload) => {
    const mine = rowCopies(r, target)
    const offers = offersOf(r)
    const key = rowKey(r)
    const open = unfolded.has(key)
    const clear = isClear(r, target)
    const review = offers.filter(d => d.state === 'review')
    const others = r.destinations.filter(d => d.text && !offers.includes(d))
    // With some tracker without doubts, the others' notes stay folded until one of them is ticked. When all have some,
    // each doubt goes first and under it the trackers it is about.
    const said = clear ? review.filter(d => ticked.has(copyKey(r, d.tracker))) : []
    const folded = clear ? review.filter(d => !said.includes(d)) : []
    const byDoubt = clear ? [] : [...new Set(offers.map(d => d.text))].map(text => offers.filter(d => d.text === text))
    const label = [
      ...(folded.length ? [t('{n} por revisar', { n: folded.length })] : []),
      ...(others.length ? [others.length === 1 ? t('{n} no disponible', { n: others.length }) : t('{n} no disponibles', { n: others.length })] : []),
    ].join(' · ')
    const more = label && (
      <button type="button" className="st-notas-boton ext-mas" aria-expanded={open} onClick={() => setUnfolded(s => toggled(s, [key], !open))}>
        <IconoDesplegar abierto={open} size={10} />
        {label}
      </button>
    )
    return (
      <tr className={offers.some(d => ticked.has(copyKey(r, d.tracker))) ? 'ext-fila ext-marcada' : 'ext-fila'}>
        <td className="st-celda-casilla">
          <label className="ext-toque">
            <TickBox all={mine.every(k => ticked.has(k))} some={mine.some(k => ticked.has(k))} disabled={!!sending}
              label={t('Subir también «{title}»', { title: r.name })} onChange={on => setTicked(s => toggled(s, mine, on))} />
          </label>
        </td>
        <td className="ext-celda-contenido"><div className="st-title-row">{poster(r)}<div className="st-title-copy">{identity(r)}</div></div></td>
        <td className="ext-celda-destinos">
          <div role="group" aria-label={t('Llevar «{title}» a', { title: r.item_title || r.name })}>
            {clear ? <div className="ext-destinos">{offers.map(d => chip(r, d))}{more}</div> : (
              <>
                {byDoubt.map((list, i) => (
                  <div key={list[0].tracker} className="ext-por-duda">
                    {doubt(list[0])}
                    {i === 0 && paths(r)}
                    <div className="ext-destinos">{list.map(d => chip(r, d))}{i === byDoubt.length - 1 && more}</div>
                  </div>
                ))}
              </>
            )}
          </div>
          {said.map(doubt)}
          {open && folded.map(doubt)}
          {open && others.map(d => <div key={d.tracker} className="st-nota">{d.text}</div>)}
        </td>
      </tr>
    )
  }
  const paintBlocked = (r: ExternalUpload, reason: string | null) => (
    <tr>
      <td colSpan={COLUMNS} className="ext-celda-contenido">
        <div className="st-title-row">
          {r.item_title && poster(r)}
          <div className="st-title-copy">
            {identity(r)}
            {reason && <div className="st-nota">{reason}</div>}
            {r.destinations.map(d => d.text && <div key={d.tracker} className="st-nota">{d.text}</div>)}
          </div>
        </div>
      </td>
    </tr>
  )
  const paint = (l: Line) => {
    if ('row' in l) return l.row.state === 'ready' ? paintReady(l.row) : paintBlocked(l.row, l.reason)
    const { title, help, fix } = groupText(l.group)
    const open = openByDefault !== groupsToggled.has(l.group)
    return (
      <tr className="ext-seccion">
        <td colSpan={COLUMNS}>
          <button type="button" className="st-serie-boton" aria-expanded={open} onClick={() => setGroupsToggled(s => toggled(s, [l.group], !s.has(l.group)))}>
            <IconoDesplegar abierto={open} size={12} />
            <strong>{title}</strong> <span className="ext-cuenta">{formatNumero(l.count)}</span>
            {fix && <span className="ext-arreglo">{t('Se puede arreglar')}</span>}
          </button>
          <div className="ext-ayuda">{help}</div>
          {l.reason && l.group !== 'no_torrent' && <div className="st-nota">{l.reason}</div>}
        </td>
      </tr>
    )
  }
  const allTicked = clearCopies.every(k => ticked.has(k))
  const skipped = result ? skippedByReason(result) : []
  // With some copy queued it has left this list: the rest is done from the other view.
  const someQueued = new Set(result?.resultados.filter(x => x.status === 'queued').map(rowKey))

  return (
    <section ref={page} className="st-view ext-view" aria-labelledby="ext-view-title">
      <div className="page-header sub-no-encoge">
        <div>
          <h1 className="page-title" id="ext-view-title" ref={heading} tabIndex={-1}>{t('Subidas hechas fuera')}</h1>
          <p className="page-subtitle">{t('Llévalas a otros trackers con el mismo fichero que ya siembras, sin moverlo.')}
            {report && rows.length > 0 && <> <button type="button" className="ext-como" aria-expanded={explained} onClick={() => setExplained(x => !x)}>{t('Cómo se comprueba')}</button></>}
          </p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={onClose}>{t('Volver a Subidas')}</button>
      </div>
      {(failure || (report && loading)) && (
        <div className="sub-fila">
          {failure ? <p role="alert">{report ? t('No se pudo actualizar la lista. Puede no estar al día: {reason}', { reason: failure }) : failure}</p>
            : <p className="st-refresh-status sub-muted sub-t12" role="status">{t('Actualizando…')}</p>}
          {failure && (
            <button type="button" className="btn btn-secondary btn-sm" aria-disabled={loading}
              onClick={() => { if (!loading) { retried.current = true; refresh() } }}>{loading ? t('Actualizando…') : t('Reintentar')}</button>
          )}
        </div>
      )}
      <div aria-live="polite" ref={outcome} tabIndex={-1} className="ext-salida" data-testid="external-result">
        {sending && <p className="sub-t12">{t('Encolando… {done} de {total}', { done: sending.done, total: sending.total })}</p>}
        {sendFailure && <p className="sub-t12 st-revisar" role="alert">✗ {sendFailure}</p>}
        {result && (
          <div className="ext-resultado">
            <div>
              {result.encolados > 0 && (
                <>
                  <p className="st-titulo"><span className="ext-bien" aria-hidden="true">✓</span> {result.encolados === 1 ? t('{n} subida en cola', { n: result.encolados }) : t('{n} subidas en cola', { n: formatNumero(result.encolados) })}</p>
                  {!skipped.length && <p className="ext-ayuda">{t('Si quieres llevarlas a más trackers después, están en «Subir también a otros trackers».')}</p>}
                </>
              )}
              {skipped.length > 0 && (
                <div className="ext-mal">
                  <p className="st-titulo"><span className="ext-duda" aria-hidden="true">!</span> {result.saltados === 1 ? t('{n} no se ha podido encolar', { n: result.saltados }) : t('{n} no se han podido encolar', { n: formatNumero(result.saltados) })}</p>
                  <ul>
                    {skipped.flatMap(([reason, pairs]) => pairs.map(([k, id]) => {
                      const row = sent.get(k)
                      return (
                        <li key={`${k}>${id}`}>
                          <strong>{row?.item_title || row?.name || k} → {nameOf(id)}</strong>: {reason}
                          {row?.item_id != null && (
                            <> <a className="ext-enlace" href={`/library/${row.item_id}`} target="_blank" rel="noreferrer">{t('Ver en la biblioteca')} <ExternalLinkButtonIcon /></a></>
                          )}
                          <div className="ext-ayuda">{someQueued.has(k) ? t('Cuando esté arreglado, inténtalo desde «Subir también a otros trackers».')
                            : ticked.has(`${k}>${id}`) ? t('Sigue marcada aquí, para volver a intentarlo cuando esté arreglado.')
                              : t('Cuando esté arreglado, vuelve a marcarla aquí.')}</div>
                        </li>
                      )
                    }))}
                  </ul>
                </div>
              )}
            </div>
            {result.lote_id && result.encolados > 0 && onVerLote && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => onVerLote(result.lote_id!)}>{t('Ver el lote')}</button>
            )}
            {!sending && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { send.clear(); heading.current?.focus() }}>{t('Cerrar')}</button>}
          </div>
        )}
      </div>
      {!report ? (!failure && <p className="sub-muted" role="status">{t('Buscando tus subidas en qBittorrent y en la biblioteca…')}</p>)
        : rows.length === 0 ? (
          <div className="st-empty">
            <p>{t('No hay subidas hechas fuera de eMuwarr en tus lecturas de «Tus subidas».')}</p>
            {report.notices.map(n => <p key={n} className="sub-muted sub-t12">{n}</p>)}
          </div>
        ) : (
          <>
            {notReadNow}
            {explained && <div className="ext-detalles">
              <p>{t('Cada subida se busca en qBittorrent y en la biblioteca, y se mira si cada tracker la admite y si ya la tiene. Los idiomas son los que da la biblioteca; al encolar se vuelven a mirar con el fichero.')}</p>
              <ul>
                {report.sources.filter(s => s.uploads > 0).map(s => (
                  <li key={s.tracker}>
                    <strong>{s.name}</strong>{': '}
                    {t('{n} subidas, {app} hechas con eMuwarr. De las demás, {qbit} están en qBittorrent y {ready} pueden ir a otro tracker.', {
                      n: formatNumero(s.uploads), app: formatNumero(s.made_with_app), qbit: formatNumero(s.in_qbit), ready: formatNumero(s.ready),
                    })}
                    {s.read_at && <span className="sub-muted"> {t('Leídas el {date}.', { date: formatDate(s.read_at) })}</span>}
                  </li>
                ))}
              </ul>
              {report.notices.map(n => <p key={n}>{n}</p>)}
            </div>}
            <div className="ext-barra">
              <div className="segmented segmented-text" role="group" aria-label={t('Qué subidas ver')}>
                {([['clear', t('Para subir')], ['review', t('Por revisar')], ['blocked', t('De momento no')]] as const).map(([id, label]) => (
                  <button key={id} type="button" className="segmented-option" aria-pressed={tab === id} onClick={() => setTab(id)}>
                    {label} <span className="ext-cuenta">{formatNumero(lists[id].length)}</span>
                  </button>
                ))}
              </div>
              {tab !== 'blocked' && targets.length > 1 && (
                <select className="form-input st-filtro" aria-label={t('Las que pueden ir a')} value={target} onChange={e => setTarget(e.target.value)}>
                  <option value="">{t('Cualquier tracker')}</option>
                  {targets.map(x => <option key={x.id} value={x.id}>{x.nombre}</option>)}
                </select>
              )}
              {tab === 'clear' && lists.clear.length > 1 && (
                <button type="button" className="btn btn-secondary ext-todas" disabled={!!sending} onClick={() => setTicked(s => toggled(s, clearCopies, !allTicked))}>
                  {allTicked ? t('Desmarcar estas') : t('Marcar las {n} ({uploads} subidas)', { n: formatNumero(lists.clear.length), uploads: formatNumero(clearCopies.length) })}
                </button>
              )}
              <input className="form-input st-buscar" type="search" aria-label={t('Buscar por título')} autoComplete="off"
                placeholder={t('Buscar…')} value={search} onChange={e => setSearch(e.target.value)} />
            </div>
            {tab === 'review' && shown.length > 0 && <p className="ext-consejo ext-ayuda">{t('Hay una duda con cada una. Lee el aviso y, si está bien, marca sus trackers.')}</p>}
            <div className="st-tabla-caja" ref={box}>
              <table className="data-table st-tabla ext-tabla">
                <thead ref={header} className={tab === 'blocked' ? 'solo-lector' : undefined}>
                  <tr>
                    {tab === 'blocked' ? <th colSpan={COLUMNS}>{t('Contenido')}</th> : (
                      <><th className="st-celda-casilla"><span className="solo-lector">{t('Marcar')}</span></th><th>{t('Contenido')}</th><th>{t('Llevar a')}</th></>
                    )}
                  </tr>
                </thead>
                {lines.length > UMBRAL_VIRTUAL ? (
                  <FilasVirtuales items={lines} clave={lineKey} alturaEstimada={ROW_HEIGHT} columnas={COLUMNS}
                    contenedor={scroll} cabecera={header} pintar={paint} />
                ) : (
                  <tbody>
                    {lines.length === 0 && (
                      <tr><td colSpan={COLUMNS} className="sub-muted">
                        {search || (target && tab !== 'blocked') ? t('Ninguna con ese filtro.')
                          : tab === 'blocked' ? t('Todas pueden ir a otro tracker.')
                            : tab === 'review' ? t('Ninguna por revisar.')
                              : t('Ahora mismo no hay ninguna sin dudas. Mira «Por revisar», o el motivo de cada una en «De momento no».')}
                      </td></tr>
                    )}
                    {lines.map(l => <Fragment key={l.key}>{paint(l)}</Fragment>)}
                  </tbody>
                )}
              </table>
            </div>
          </>
        )}
      {(copies > 0 || (ready.length > 0 && tab !== 'blocked')) && (
        <div className={`sub-fila st-pie ext-pie${copies === 0 ? ' ext-pie-vacio' : ''}`}>
          <p className="ext-resumen" role="status">
            {copies === 0 ? t('Marca las que quieras llevar.')
              : <span className="ext-iran">{t('Irán a: {list}', { list: [...perTracker].map(([id, n]) => `${nameOf(id)} (${formatNumero(n)})`).join(', ') })}</span>}
            {doubtful > 0 && <span className="ext-con-dudas">{t('{n} con dudas', { n: formatNumero(doubtful) })}</span>}
          </p>
          {elsewhere.length > 0 && !sending && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={showElsewhere}>
              {elsewhere.length === 1 ? t('Ver la marcada') : t('Ver las {n} marcadas', { n: formatNumero(elsewhere.length) })}
            </button>
          )}
          {copies > 0 && !elsewhere.length && !sending && <button type="button" className="btn btn-ghost btn-sm" onClick={clearAll}>{t('Desmarcar todas')}</button>}
          <button type="button" ref={sendButton} className="btn btn-primary" aria-disabled={!canSend} onClick={submit}>
            {sending ? t('Encolando…') : copies === 0 ? t('Subir') : copies === 1 ? t('Hacer {n} subida', { n: copies }) : t('Hacer {n} subidas', { n: formatNumero(copies) })}
          </button>
        </div>
      )}
    </section>
  )
}
