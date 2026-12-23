import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  getSubirTambien, subirTambien, type SubirTambienCandidata, type SubirTambienCandidatas, type SubirTambienRespuesta,
} from '../api/uploads'
import type { UploadJob } from '../types/api'
import { IconoDesplegar } from './Iconos'
import { FilasVirtuales } from './FilasVirtuales'
import { posterUrl } from '../utils/libraryItem'
import { UMBRAL_VIRTUAL } from '../utils/ventana'
import { t } from '../i18n'
import { formatDate } from '../utils/format'
import { MAX_ELEMENTOS_LOTE } from '../utils/lote'
import { agrupar, enTandas, filtrar, hayQueRevisar, leFaltaEn, saltadasPorMotivo, sumar } from '../utils/subirTambien'

// «Subir también a…» (services/also_upload.py): lo que ya está en un tracker se sube a otro con el mismo fichero de la
// carpeta de subidas, el mismo nombre y las mismas piezas. Antes de encolar, el servidor mira en qBittorrent que el
// torrent de origen está entero desde ese fichero.
export const ayudaSubirTambien = (origen: string) => t('Con el mismo fichero, el mismo nombre y las mismas piezas que en {source}: no se prepara ni se hashea de nuevo, y qBittorrent siembra los dos torrents desde el mismo fichero.', { source: origen })

const error = (e: unknown, porDefecto: string) => (e instanceof Error && e.message ? e.message : porDefecto)

const rowKey = (row: { key: number }) => row.key

function textoResultado(r: SubirTambienRespuesta, nombres: Record<string, string>): string[] {
  return r.resultados.map(x => {
    const tracker = nombres[x.tracker] ?? x.tracker
    return x.status === 'queued'
      ? t('Subida #{id} a {tracker} en cola.', { id: x.nuevo_job_id ?? '', tracker })
      : t('No se sube #{id} a {tracker}: {reason}', { id: x.job_id, tracker, reason: x.motivo ?? t('no se pudo encolar') })
  })
}

// En el detalle de una subida completada: un botón por cada otro tracker que la acepta.
export function SubirTambienBloque({ job, onEncolado }: { job: UploadJob; onEncolado?: () => void }) {
  const destinos = job.subir_tambien_a ?? []
  const avisos = job.subir_tambien_avisos ?? []
  const [enviando, setEnviando] = useState<string | null>(null)
  const [mensajes, setMensajes] = useState<string[]>([])
  useEffect(() => { setMensajes([]); setEnviando(null) }, [job.id])
  if (destinos.length === 0 && avisos.length === 0 && mensajes.length === 0) return null
  const nombres = Object.fromEntries(destinos.map(d => [d.id, d.nombre]))
  const subir = async (tracker: string) => {
    setEnviando(tracker)
    try {
      const r = await subirTambien([job.id!], [tracker])
      setMensajes(textoResultado(r, nombres))
      if (r.encolados) onEncolado?.()
    } catch (e) {
      setMensajes([error(e, t('No se pudo encolar la subida.'))])
    } finally {
      setEnviando(null)
    }
  }
  return (
    <div className="dsub-panel" data-testid="subir-tambien">
      <h2 className="dsub-panel-titulo">{t('Subir también a otros trackers')}</h2>
      <div className="detail-card dsub-caja">
        <p className="sub-muted sub-t12" id={`subir-tambien-${job.id}`}>{ayudaSubirTambien(job.tracker_nombre || 'eMuwarez')}</p>
        <div className="sub-fila">
          {destinos.map(d => (
            <button key={d.id} type="button" className="btn btn-secondary btn-sm" aria-describedby={`subir-tambien-${job.id}`}
              aria-disabled={enviando !== null} onClick={() => { if (enviando === null) subir(d.id) }}>
              {enviando === d.id ? t('Encolando…') : t('Subir también a {tracker}', { tracker: d.nombre })}
            </button>
          ))}
        </div>
        {avisos.map(a => <p key={a} className="sub-muted sub-t12">{a}</p>)}
        <div aria-live="polite" data-testid="subir-tambien-resultado">
          {mensajes.map(m => <p key={m} className="sub-t12">{m}</p>)}
        </div>
      </div>
    </div>
  )
}

// The uploads that can also go to another tracker. Subidas keeps the last list, so the view opens at once and refreshes
// behind it. The server works through every completed upload for each request: only one runs at a time, and whatever
// asks meanwhile (`version` changing, a send) gets one more after it.
export function useAlsoUploadCandidates(enabled: boolean, version = '') {
  const [data, setData] = useState<SubirTambienCandidatas | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  // How many reads have arrived: the view tells one made for it from the list it opened with.
  const [loads, setLoads] = useState(0)
  const active = useRef(false)
  // `outdated`: something was queued since it left (its answer could offer it again), or Subidas was hidden meanwhile.
  const request = useRef<{ again: boolean; outdated: boolean } | null>(null)
  const refresh = useCallback(() => {
    if (request.current) { request.current.again = true; return }
    if (!active.current) return
    const mine = { again: false, outdated: false }
    request.current = mine
    setLoading(true)
    getSubirTambien().then(
      result => {
        if (mine.outdated) return
        setFailure(null)
        setData(result)
        setLoads(n => n + 1)
      },
      e => { if (!mine.outdated) setFailure(error(e, t('No se pudieron cargar las subidas.'))) },
    ).then(() => {
      request.current = null
      if (mine.again && active.current) refresh()
      else setLoading(false)
    })
  }, [])
  useEffect(() => {
    active.current = enabled
    if (enabled) refresh()
    else if (request.current) request.current.outdated = true
    return () => { active.current = false }
  }, [enabled, version, refresh])
  // On opening the view: a read already on its way is recent enough.
  const refreshIfIdle = useCallback(() => { if (!request.current || request.current.outdated) refresh() }, [refresh])
  const removeQueued = useCallback((result: SubirTambienRespuesta) => {
    const queued = new Map<number, Set<string>>()
    for (const pair of result.resultados) {
      if (pair.status !== 'queued') continue
      const targets = queued.get(pair.job_id) ?? new Set<string>()
      targets.add(pair.tracker)
      queued.set(pair.job_id, targets)
    }
    if (request.current) request.current.outdated = true
    setData(current => current && ({
      ...current,
      subidas: current.subidas.flatMap(row => {
        const sent = queued.get(row.job_id)
        if (!sent) return [row]
        const trackers = row.trackers.filter(target => !sent.has(target.id))
        const notas = row.notas?.filter(note => !sent.has(note.tracker))
        return trackers.length ? [{ ...row, trackers, notas }] : []
      }),
    }))
  }, [])
  return { data, failure, loading, loads, refresh, refreshIfIdle, removeQueued }
}

type Candidates = ReturnType<typeof useAlsoUploadCandidates>

// Sending the chosen ones. It belongs to Subidas and not to the view: leaving the view (Back, another section) neither
// stops the remaining requests nor loses what they answered. The server takes one batch per request: a longer selection
// goes in several, one after another, all into the same batch.
export function useAlsoUploadSend({ removeQueued, refresh }: Pick<Candidates, 'removeQueued' | 'refresh'>, onQueued: () => void) {
  const [sending, setSending] = useState<{ done: number; total: number } | null>(null)
  const [result, setResult] = useState<SubirTambienRespuesta | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  // Titles of what was sent: once queued they no longer come in the list.
  const [titles, setTitles] = useState<Record<number, string>>({})
  const busy = useRef(false)
  // The current one: a send can outlast the list (and its filter) it was started from.
  const latestOnQueued = useRef(onQueued)
  latestOnQueued.current = onQueued
  // The ids with nothing left to send, even when a later request failed: one skipped for some tracker stays ticked.
  const send = async (rows: readonly SubirTambienCandidata[], trackers: string[]): Promise<number[]> => {
    if (busy.current) return []
    busy.current = true
    setResult(null); setFailure(null)
    setTitles(Object.fromEntries(rows.map(s => [s.job_id, s.title || s.nombre])))
    let sum: SubirTambienRespuesta | null = null
    const offered = new Map(rows.map(s => [s.job_id, new Set(s.trackers.map(x => x.id))]))
    const sent: number[] = []
    let done = 0
    try {
      for (const ids of enTandas(rows.map(s => s.job_id), MAX_ELEMENTOS_LOTE)) {
        setSending({ done, total: rows.length })
        const answer = await (sum?.lote_id ? subirTambien(ids, trackers, sum.lote_id) : subirTambien(ids, trackers))
        sum = sumar(sum, answer)
        done += ids.length
        // Trackers the row never offered come back skipped too: nothing is left to send there.
        const skipped = new Set(answer.resultados
          .filter(r => r.status !== 'queued' && offered.get(r.job_id)?.has(r.tracker)).map(r => r.job_id))
        sent.push(...ids.filter(id => !skipped.has(id)))
        if (answer.encolados) removeQueued(answer)
      }
    } catch (e) {
      setFailure(error(e, t('No se pudo encolar.')))
    } finally {
      busy.current = false
      setSending(null)
    }
    setResult(sum)
    // Also after a failure: a request whose answer got lost may have queued its uploads.
    refresh()
    if (sum?.encolados) latestOnQueued.current()
    return sent
  }
  // Closing the view with everything answered: seen.
  const clear = useCallback(() => {
    if (busy.current) return
    setResult(null); setFailure(null)
  }, [])
  return { sending, result, failure, titles, send, clear }
}

type Send = ReturnType<typeof useAlsoUploadSend>

const queuedSummary = (r: { encolados: number; saltados: number }) =>
  t('{n} en cola', { n: r.encolados }) + (r.saltados ? (r.saltados === 1 ? t(' · {n} saltada', { n: r.saltados }) : t(' · {n} saltadas', { n: r.saltados })) : '')

// Over the Subidas table while a send started in the view goes on, or ended, with the view closed.
export function AlsoUploadNotice({ title, send, onOpen, onVerLote }: {
  title: string
  send: {
    sending: Send['sending']; failure: string | null; clear: () => void
    result: Pick<SubirTambienRespuesta, 'lote_id' | 'encolados' | 'saltados'> | null
  }
  onOpen: () => void
  onVerLote: (loteId: string) => void
}) {
  const { sending, result, failure, clear } = send
  if (!sending && !result && !failure) return null
  return (
    <div className="detail-card sub-fila st-aviso" data-testid="also-upload-notice">
      <div role="status">
        <strong>{title}</strong>
        {sending && <div className="sub-t12">{t('Encolando… {done} de {total}', { done: sending.done, total: sending.total })}</div>}
        {failure && <div className="sub-t12 st-revisar">✗ {failure}</div>}
        {result && <div className="sub-t12">{queuedSummary(result)}</div>}
      </div>
      <button type="button" className="btn btn-secondary btn-sm" onClick={onOpen}>{t('Ver el resultado')}</button>
      {!sending && result?.lote_id && result.encolados > 0 && (
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => { const id = result.lote_id!; clear(); onVerLote(id) }}>{t('Ver el lote')}</button>
      )}
      {!sending && <button type="button" className="btn btn-ghost btn-sm" onClick={clear}>{t('Cerrar')}</button>}
    </div>
  )
}

// In Subidas: choose several completed uploads and the trackers (never its own). Only what is picked by hand; each pair
// is one upload in the queue, all in one batch, and they go out as «Subidas en paralelo» allows.
export function SubirTambienView({ inicial, onClose, onVerLote, candidates, send }: {
  // Abierto desde una fila: esa subida ya marcada, y solo los trackers donde le falta.
  inicial?: number
  onClose: () => void
  onVerLote?: (loteId: string) => void
  candidates: Candidates
  send: Send
}) {
  const { data: datos, failure: fallo, loading, loads, refresh } = candidates
  const { sending: enviando, result: resultado, failure: falloEnvio, titles: titulos } = send
  const [loadsAtOpening] = useState(loads)
  const [elegidas, setElegidas] = useState<Set<number>>(new Set())
  const [trackers, setTrackers] = useState<Set<string>>(new Set())
  const [busca, setBusca] = useState('')
  const [faltaEn, setFaltaEn] = useState('')
  const [plegadas, setPlegadas] = useState<Set<number>>(new Set())
  const [conMotivos, setConMotivos] = useState<Set<number>>(new Set())
  const [appliedData, setAppliedData] = useState<SubirTambienCandidatas | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const header = useRef<HTMLTableSectionElement>(null)

  useEffect(() => { heading.current?.focus() }, [])
  // «Reintentar» goes away once the list arrives: the focus it had moves to the heading.
  const retried = useRef(false)
  useEffect(() => {
    if (fallo || !retried.current) return
    retried.current = false
    heading.current?.focus()
  }, [fallo])
  useEffect(() => {
    if (!datos || appliedData === datos) return
    setAppliedData(datos)
    if (!appliedData) {
      const row = datos.subidas.find(s => s.job_id === inicial)
      // A review required by the server always needs its own explicit checkbox.
      setElegidas(new Set(row && !hayQueRevisar(row, new Set(row.trackers.map(x => x.id))) ? [row.job_id] : []))
      setTrackers(new Set((row?.trackers ?? datos.trackers).map(x => x.id)))
      return
    }
    const available = new Set(datos.trackers.map(x => x.id))
    setTrackers(current => new Set([...current].filter(id => available.has(id))))
    const old = new Map(appliedData.subidas.map(s => [s.job_id, s]))
    const next = new Map(datos.subidas.map(s => [s.job_id, s]))
    setElegidas(current => new Set([...current].filter(id => {
      const row = next.get(id)
      if (!row) return false
      const reviews = new Set(old.get(id)?.notas?.filter(n => n.tipo === 'revisar').map(n => n.tracker))
      return !(row.notas ?? []).some(n => n.tipo === 'revisar' && !reviews.has(n.tracker))
    })))
  }, [datos, appliedData, inicial])

  const alternar = <T,>(conjunto: Set<T>, valor: T) => {
    const nuevo = new Set(conjunto)
    if (nuevo.has(valor)) nuevo.delete(valor)
    else nuevo.add(valor)
    return nuevo
  }
  const subidas = datos?.subidas ?? []
  const nombres = useMemo(() => new Map(datos?.trackers.map(x => [x.id, x.nombre])), [datos])
  // Al cambiar los trackers, lo marcado que pasa a ser de revisar se desmarca: se confirma otra vez a mano.
  const cambiarTracker = (id: string) => {
    const nuevos = alternar(trackers, id)
    const pasanARevisar = subidas.filter(s => !hayQueRevisar(s, trackers) && hayQueRevisar(s, nuevos)).map(s => s.job_id)
    setTrackers(nuevos)
    setElegidas(e => new Set([...e].filter(j => !pasanARevisar.includes(j))))
  }
  const visibles = useMemo(() => filtrar(datos?.subidas ?? [], busca, faltaEn), [datos, busca, faltaEn])
  const grupos = useMemo(() => agrupar(visibles), [visibles])
  const rows = useMemo(() => grupos.flatMap<{ key: number; group: typeof grupos[number] } | { key: number; candidate: SubirTambienCandidata; nested: boolean }>(g => g.serie ? [
    { key: -g.serie.id, group: g },
    ...(plegadas.has(g.serie.id) ? [] : g.subidas.map(s => ({ key: s.job_id, candidate: s, nested: true }))),
  ] : g.subidas.map(s => ({ key: s.job_id, candidate: s, nested: false }))), [grupos, plegadas])
  // Lo que marca «Marcar todas» o la casilla de una serie: lo que revisar se marca una a una.
  const deUnaVez = (lista: readonly SubirTambienCandidata[]) => lista.filter(s => leFaltaEn(s, trackers) && !hayQueRevisar(s, trackers))
  const marcar = (lista: readonly SubirTambienCandidata[], si: boolean) => setElegidas(e => {
    const nuevo = new Set(e)
    for (const s of si ? deUnaVez(lista) : lista) { if (si) nuevo.add(s.job_id); else nuevo.delete(s.job_id) }
    return nuevo
  })
  const todasMarcadas = (lista: readonly SubirTambienCandidata[]) => {
    const marcables = deUnaVez(lista)
    return marcables.length > 0 && marcables.every(s => elegidas.has(s.job_id))
  }
  // Solo se manda lo que le falta a algún tracker marcado.
  const chosen = subidas.filter(s => elegidas.has(s.job_id) && leFaltaEn(s, trackers))
  // Each one goes to every ticked tracker it is missing from: that is what the queue gets.
  const copies = chosen.reduce((n, s) => n + s.trackers.filter(x => trackers.has(x.id)).length, 0)
  const porRevisar = visibles.filter(s => leFaltaEn(s, trackers) && hayQueRevisar(s, trackers)).length
  // The list the view opened with may be old: it can be read and picked from, but sending waits for one read since then,
  // which says what needs a review now. Later refreshes don't hold it back; a failed one does.
  const puede = chosen.length > 0 && !enviando && loads > loadsAtOpening && !fallo && appliedData === datos
  const enviar = async () => {
    if (!puede) return
    const sent = new Set(await send.send(chosen, [...trackers]))
    // Only what was sent.
    setElegidas(e => new Set([...e].filter(id => !sent.has(id))))
  }

  const fila = (s: SubirTambienCandidata, deSerie: boolean) => {
    const falta = leFaltaEn(s, trackers)
    const revisar = falta && hayQueRevisar(s, trackers)
    const reviews = (s.notas ?? []).filter(n => n.tipo === 'revisar')
    // Why it isn't offered on the others: with several, in one line that unfolds.
    const reasons = (s.notas ?? []).filter(n => n.tipo !== 'revisar')
    const folded = reasons.length > 1 && !conMotivos.has(s.job_id)
    return (
      <tr key={s.job_id} className={[deSerie && 'st-de-serie', !falta && 'st-apagada'].filter(Boolean).join(' ') || undefined}>
        <td className="st-celda-casilla">
          <input type="checkbox" checked={elegidas.has(s.job_id) && falta} disabled={!falta || !!enviando}
            aria-label={t('Subir también «{title}»', { title: s.title || s.nombre })}
            onChange={() => setElegidas(c => alternar(c, s.job_id))} />
        </td>
        <td className="st-celda-titulo">
          <div className="st-title-row">
            <div className="poster-thumb st-poster">
              {s.poster_url && <img src={posterUrl(s.poster_url, 'w92')} alt="" loading="lazy" decoding="async" />}
            </div>
            <div className="st-title-copy">
              <div className="st-titulo">{s.title || s.nombre}</div>
              <div className="st-nombre">{s.nombre} · #{s.job_id}</div>
              <div className="st-mobile-meta sub-muted sub-t12">
                {s.calidad && <span>{s.calidad}</span>}
                <span>{t('Está en')}: {s.origen.nombre}</span>
                <span>{t('Falta en')}: {s.trackers.map(x => x.nombre).join(', ')}</span>
                {s.finished_at && <span>{t('Subida')}: {formatDate(s.finished_at)}</span>}
              </div>
              {revisar && <div className="st-revisar">{t('⚠ Revísala antes de marcarla: no está claro que mejore lo que ya hay.')}</div>}
              {reviews.map(n => <div key={n.tracker} className="st-revisar">{n.texto}</div>)}
              {reasons.length > 1 && (
                <button type="button" className="st-notas-boton" aria-expanded={!folded} onClick={() => setConMotivos(c => alternar(c, s.job_id))}>
                  <IconoDesplegar abierto={!folded} size={10} />
                  {t('No se ofrece en {trackers}', { trackers: reasons.map(n => nombres.get(n.tracker) ?? n.tracker).join(', ') })}
                </button>
              )}
              {!folded && reasons.map(n => <div key={n.tracker} className="st-nota">{n.texto}</div>)}
            </div>
          </div>
        </td>
        <td className="st-celda-fecha">{s.calidad ?? '—'}</td>
        <td>{s.origen.nombre}</td>
        <td>{s.trackers.map(x => x.nombre).join(', ')}</td>
        <td className="st-celda-fecha">{s.finished_at ? formatDate(s.finished_at) : '—'}</td>
      </tr>
    )
  }
  const saltadas = resultado ? saltadasPorMotivo(resultado) : []

  const paint = (row: typeof rows[number]) => {
    if ('candidate' in row) return fila(row.candidate, row.nested)
    const { group: g } = row
    if (!g.serie) return null
    const { id, titulo } = g.serie
    const abierta = !plegadas.has(id)
    return (
      <tr className="st-serie">
        <td className="st-celda-casilla">
          <input type="checkbox" aria-label={t('Marcar las de «{title}»', { title: titulo })} disabled={!!enviando || deUnaVez(g.subidas).length === 0}
            checked={todasMarcadas(g.subidas)} onChange={e => marcar(g.subidas, e.target.checked)} />
        </td>
        <td colSpan={5}>
          <button type="button" className="st-serie-boton" aria-expanded={abierta} onClick={() => setPlegadas(p => alternar(p, id))}>
            <IconoDesplegar abierto={abierta} size={12} />
            <span className="st-titulo">{titulo}</span>
            <span className="sub-muted sub-t12">
              {t('{n} de {total} marcadas', { n: g.subidas.filter(s => elegidas.has(s.job_id)).length, total: g.subidas.length })}
            </span>
          </button>
        </td>
      </tr>
    )
  }

  return (
    <section className="st-view" aria-labelledby="st-view-title">
      <div className="page-header sub-no-encoge">
        <div>
          <h1 className="page-title" id="st-view-title" ref={heading} tabIndex={-1}>{t('Subir también a otros trackers')}</h1>
          <p className="page-subtitle">{ayudaSubirTambien(t('el tracker donde ya está'))} {t('Elige las subidas: se suben de pocas en pocas, según «Subidas en paralelo».')}</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={onClose}>{t('Volver a Subidas')}</button>
      </div>
      {(fallo || (datos && loading)) && (
        <div className="sub-fila">
          {fallo ? <p role="alert">{datos ? t('No se pudo actualizar la lista. Puede no estar al día: {reason}', { reason: fallo }) : fallo}</p>
            : <p className="st-refresh-status sub-muted sub-t12" role="status">{t('Actualizando…')}</p>}
          {fallo && (
            <button type="button" className="btn btn-secondary btn-sm" aria-disabled={loading}
              onClick={() => { if (!loading) { retried.current = true; refresh() } }}>{loading ? t('Actualizando…') : t('Reintentar')}</button>
          )}
        </div>
      )}
      {!datos ? (!fallo && <p className="sub-muted" role="status">{t('Cargando…')}</p>)
        : datos.trackers.length === 0 ? (
          <p>{t('Pon la clave de otro tracker en Configuración, o reanuda el que tengas en pausa, para subir también a él.')}</p>
        ) : subidas.length === 0 ? (
          <p className="st-empty">{t('No hay subidas completadas que falten en otro tracker.')}</p>
        ) : (
          <>
            <div className="st-barra">
              <fieldset className="subir-tambien-trackers">
                <legend>{t('Subir a')}</legend>
                {datos.trackers.map(x => (
                  <label key={x.id}>
                    <input type="checkbox" checked={trackers.has(x.id)} disabled={!!enviando}
                      onChange={() => cambiarTracker(x.id)} />
                    {' '}{x.nombre}
                  </label>
                ))}
              </fieldset>
              <input className="form-input st-buscar" type="search" aria-label={t('Buscar por título')} autoComplete="off"
                placeholder={t('Buscar…')} value={busca} onChange={e => setBusca(e.target.value)} />
              <select className="form-input st-filtro" aria-label={t('Las que faltan en')} value={faltaEn} onChange={e => setFaltaEn(e.target.value)}>
                <option value="">{t('Faltan en cualquiera')}</option>
                {datos.trackers.map(x => <option key={x.id} value={x.id}>{t('Faltan en {tracker}', { tracker: x.nombre })}</option>)}
              </select>
            </div>
            {datos.avisos?.map(a => <p key={a} className="sub-muted sub-t12">{a}</p>)}
            <div className="st-tabla-caja" ref={scroll}>
              <table className="data-table st-tabla">
                <thead ref={header}>
                  <tr>
                    <th className="st-celda-casilla">
                      <input type="checkbox" aria-label={t('Marcar todas las que se ven')} disabled={!!enviando || deUnaVez(visibles).length === 0}
                        checked={todasMarcadas(visibles)} onChange={e => marcar(visibles, e.target.checked)} />
                    </th>
                    <th>{t('Contenido')}</th><th>{t('Calidad')}</th><th>{t('Está en')}</th><th>{t('Falta en')}</th><th className="st-celda-fecha">{t('Subida')}</th>
                  </tr>
                </thead>
                {rows.length > UMBRAL_VIRTUAL ? (
                  <FilasVirtuales items={rows} clave={rowKey} alturaEstimada={90} columnas={6}
                    contenedor={scroll} cabecera={header} pintar={paint} />
                ) : (
                  <tbody>
                    {rows.length === 0 && <tr><td colSpan={6} className="sub-muted">{t('Ninguna con ese filtro.')}</td></tr>}
                    {rows.map(row => <Fragment key={row.key}>{paint(row)}</Fragment>)}
                  </tbody>
                )}
              </table>
            </div>
            <p className="sub-muted sub-t12" role="status">
              {t('{n} de {total} marcadas', { n: chosen.length, total: subidas.length })}
              {visibles.length < subidas.length ? t(' · {n} a la vista', { n: visibles.length }) : ''}
              {porRevisar > 0 ? t(' · {n} por revisar, que se marcan una a una', { n: porRevisar }) : ''}
              {chosen.length > MAX_ELEMENTOS_LOTE ? t(' · se encolan de {n} en {m}, en un solo lote', { n: MAX_ELEMENTOS_LOTE, m: MAX_ELEMENTOS_LOTE }) : ''}
            </p>
          </>
        )}
      <div aria-live="polite" data-testid="subir-tambien-resultado">
        {enviando && <p className="sub-t12">{t('Encolando… {done} de {total}', { done: enviando.done, total: enviando.total })}</p>}
        {falloEnvio && <p className="sub-t12 st-revisar" role="alert">✗ {falloEnvio}</p>}
        {resultado && (
          <div className="detail-card st-resultado">
            <p className="st-titulo">
              {queuedSummary(resultado)}
            </p>
            {saltadas.length > 0 && (
              <ul className="st-saltadas">
                {saltadas.map(([motivo, ids]) => (
                  <li key={motivo}>
                    {motivo} <span className="sub-muted">({[...new Set(ids)].map(id => titulos[id] ?? `#${id}`).join(', ')})</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
      <div className="sub-fila st-pie">
        {resultado?.lote_id && resultado.encolados > 0 && onVerLote && (
          <button type="button" className="btn btn-secondary" onClick={() => onVerLote(resultado.lote_id!)}>{t('Ver el lote')}</button>
        )}
        <button type="button" className="btn btn-primary" aria-disabled={!puede} onClick={enviar}>
          {enviando ? t('Encolando…') : chosen.length ? (chosen.length === 1 ? t('Subir {n} subida', { n: chosen.length }) : t('Subir {n} subidas', { n: chosen.length })) + (copies > chosen.length ? t(' · {n} copias', { n: copies }) : '') : t('Subir')}
        </button>
      </div>
    </section>
  )
}
