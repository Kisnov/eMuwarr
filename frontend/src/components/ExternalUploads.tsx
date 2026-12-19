import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  alsoUploadExternal, getExternalUploads, type ExternalAlsoUploadResponse, type ExternalUpload, type ExternalUploadsReport,
  type ExternalUploadState,
} from '../api/uploads'
import { FilasVirtuales } from './FilasVirtuales'
import { Modal } from './Modal'
import { t } from '../i18n'
import { formatBytes, formatNumero } from '../utils/format'
import { MAX_ELEMENTOS_LOTE, nuevoLoteId } from '../utils/lote'
import { enTandas } from '../utils/subirTambien'
import { addUp, countByState, filterRows, goesTo, rowKey, skippedByReason, STATES } from '../utils/externalUploads'

// «Subidas que podrías llevar a otros trackers» (services/external_uploads.py): your uploads made with other tools,
// each matched to its torrent in qBittorrent and to a library item, and where it could also go with the same file and
// pieces. Nothing goes on its own: the ones you mark go to the trackers you mark, as one batch («Subir también a…»).

const COLUMNS = 5
const ROW_HEIGHT = 64

const stateLabel = (s: ExternalUploadState): string => ({
  ready: t('Puede ir a otro tracker'),
  nowhere: t('No van a ningún otro'),
  no_item: t('Sin elemento en la biblioteca'),
  unreachable: t('eMuwarr no ve el fichero'),
  incomplete: t('Incompleta en qBittorrent'),
  ambiguous: t('Varios torrents posibles'),
  no_torrent: t('Sin torrent en qBittorrent'),
})[s]

const error = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback)

const toggle = <T,>(set: ReadonlySet<T>, value: T) => {
  const next = new Set(set)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

export function ExternalUploadsModal({ onClose, onQueued }: {
  onClose: () => void
  // With the batch created (null if only one went), so Subidas can show it.
  onQueued?: (loteId: string | null) => void
}) {
  const [report, setReport] = useState<ExternalUploadsReport | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [state, setState] = useState('')
  const [target, setTarget] = useState('')
  const boxRef = useRef<HTMLDivElement>(null)
  const headRef = useRef<HTMLTableSectionElement>(null)
  // Each «Reintentar» (and each send) reads it again; an answer to an earlier read is dropped.
  const [attempt, setAttempt] = useState(0)
  const [targets, setTargets] = useState<Set<string> | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [sending, setSending] = useState<{ done: number; total: number } | null>(null)
  const [result, setResult] = useState<ExternalAlsoUploadResponse | null>(null)
  const [sendFailure, setSendFailure] = useState<string | null>(null)
  const [names, setNames] = useState<Record<string, string>>({})

  // A new reading compares against what is on screen now, not against what the effect saw when it started.
  const shown = useRef<{ report: ExternalUploadsReport | null; targets: Set<string> | null }>({ report: null, targets: null })
  shown.current = { report, targets }
  const [refreshFailure, setRefreshFailure] = useState<string | null>(null)

  useEffect(() => {
    let current = true
    setFailure(null)
    setRefreshFailure(null)
    getExternalUploads().then(
      r => {
        if (!current) return
        const before = shown.current
        // qBittorrent not answering a re-read is a failed re-read: the report on screen stays, marks and all.
        if (before.report && !r.qbit_available) {
          setRefreshFailure(r.message || t('Sin respuesta de qBittorrent.'))
          return
        }
        // The first read marks the trackers something could go to; later ones keep what you chose that is still
        // offered (a tracker whose key went is dropped, a new one is not marked for you).
        const next = before.targets
          ? new Set([...before.targets].filter(id => r.targets.some(x => x.id === id)))
          : new Set(r.targets.filter(x => r.ready_by_target[x.id]).map(x => x.id))
        // A row that now needs a look first is confirmed again by hand, as when the trackers change.
        const wasReview = new Set((before.report?.rows ?? []).filter(x => before.targets && goesTo(x, before.targets) === 'review').map(rowKey))
        const nowToReview = new Set(r.rows.filter(x => goesTo(x, next) === 'review' && !wasReview.has(rowKey(x))).map(rowKey))
        setReport(r)
        setTargets(next)
        if (before.report && nowToReview.size) setPicked(p => new Set([...p].filter(k => !nowToReview.has(k))))
      },
      e => {
        if (!current) return
        // With a report on screen it stays, marks and all, with a note that it is not up to date.
        if (shown.current.report) setRefreshFailure(error(e, t('No se pudo leer el informe.')))
        else setFailure(error(e, t('No se pudo leer el informe.')))
      },
    )
    return () => { current = false }
  }, [attempt])

  const rows = useMemo(() => report?.rows ?? [], [report])
  // A stable number per row for the virtual list: its place in the whole report.
  const keys = useMemo(() => new Map(rows.map((r, i) => [r, i])), [rows])
  const key = useCallback((r: ExternalUpload) => keys.get(r) ?? -1, [keys])
  const counts = useMemo(() => countByState(rows), [rows])
  const visible = useMemo(() => filterRows(rows, search, state, target), [rows, search, state, target])
  const trackerNames = useMemo(() => Object.fromEntries([
    ...(report?.targets ?? []).map(x => [x.id, x.nombre]),
    ...(report?.sources ?? []).map(x => [x.tracker, x.name]),
  ]), [report])
  const chosen = useMemo(() => targets ?? new Set<string>(), [targets])
  // What «Marcar todas» marks: a row that needs a look first is marked one by one.
  const markable = useMemo(() => visible.filter(r => goesTo(r, chosen) === 'yes'), [visible, chosen])
  const toReview = useMemo(() => visible.filter(r => goesTo(r, chosen) === 'review').length, [visible, chosen])
  const allMarked = markable.length > 0 && markable.every(r => picked.has(rowKey(r)))
  // Only what still goes to a chosen tracker is sent.
  const toSend = useMemo(() => rows.filter(r => picked.has(rowKey(r)) && goesTo(r, chosen)), [rows, picked, chosen])
  const canSend = toSend.length > 0 && chosen.size > 0 && !sending

  const chooseTarget = (id: string) => {
    const next = toggle(chosen, id)
    // What becomes a «review» row with the new trackers (from «yes» or from going nowhere) is unmarked: it is
    // confirmed again by hand.
    const nowToReview = new Set(rows.filter(r => goesTo(r, chosen) !== 'review' && goesTo(r, next) === 'review').map(rowKey))
    setTargets(next)
    setPicked(p => new Set([...p].filter(k => !nowToReview.has(k))))
  }
  const markAll = (on: boolean) => setPicked(p => {
    const next = new Set(p)
    for (const r of on ? markable : visible) { if (on) next.add(rowKey(r)); else next.delete(rowKey(r)) }
    return next
  })

  const send = async () => {
    if (!canSend) return
    setResult(null); setSendFailure(null)
    setNames(Object.fromEntries(rows.map(r => [rowKey(r), r.item_title || r.name])))
    const picks = toSend.map(r => ({ source: r.source, torrent_id: r.torrent_id }))
    let sum: ExternalAlsoUploadResponse | null = null
    let sent = 0
    // Several requests share one batch, reserved here: the first may queue too little to get one from the server.
    const lote = picks.length > MAX_ELEMENTOS_LOTE ? nuevoLoteId() : undefined
    try {
      for (const batch of enTandas(picks, MAX_ELEMENTOS_LOTE)) {
        setSending({ done: sent, total: picks.length })
        sum = addUp(sum, await alsoUploadExternal(batch, [...chosen], lote ?? sum?.lote_id))
        sent += batch.length
      }
    } catch (e) {
      setSendFailure(error(e, t('No se pudo encolar.')))
    } finally {
      setSending(null)
    }
    if (!sum) return
    setResult(sum)
    if (sum.encolados) {
      // Only what went to some tracker: what you marked meanwhile, and what was skipped everywhere, stays marked.
      const queuedKeys = new Set(sum.resultados.filter(r => r.status === 'queued').map(rowKey))
      setPicked(p => new Set([...p].filter(k => !queuedKeys.has(k))))
      setAttempt(n => n + 1)
      onQueued?.(sum.lote_id)
    }
  }

  const paint = useCallback((r: ExternalUpload) => {
    const goes = goesTo(r, chosen)
    return (
    <tr>
      <td className="st-celda-casilla">
        {goes && (
          <input type="checkbox" checked={picked.has(rowKey(r))} disabled={!!sending}
            aria-label={t('Subir también «{title}»', { title: r.name })}
            onChange={() => setPicked(p => toggle(p, rowKey(r)))} />
        )}
      </td>
      <td className="ext-celda-subida">
        <a className="st-titulo" href={r.url} target="_blank" rel="noreferrer">{r.name}</a>
        <div className="st-nombre">{trackerNames[r.source] ?? r.source} · #{r.torrent_id}{r.size ? ` · ${formatBytes(r.size)}` : ''}</div>
      </td>
      <td>
        <div>{stateLabel(r.state)}</div>
        {r.reason && <div className="st-nota">{r.reason}</div>}
      </td>
      <td>
        {r.item_title ? <div>{r.item_title}</div> : <span className="sub-muted">—</span>}
        {r.path && <div className="st-nombre">{r.path}</div>}
      </td>
      <td>
        {r.destinations.length === 0 ? <span className="sub-muted">—</span> : r.destinations.map(d => (
          <div key={d.tracker} className={d.state === 'possible' ? 'ext-va' : d.state === 'review' ? 'st-revisar' : 'st-nota'}>
            {d.state === 'possible' ? t('✓ Puede ir a {tracker}', { tracker: trackerNames[d.tracker] ?? d.tracker }) : d.text}
          </div>
        ))}
      </td>
    </tr>
    )
  }, [trackerNames, chosen, picked, sending])
  const skipped = result ? skippedByReason(result) : []

  const ready = report?.targets.filter(x => report.ready_by_target[x.id]) ?? []
  return (
    <Modal titulo={t('Subidas que podrías llevar a otros trackers')} onClose={() => { if (!sending) onClose() }} className="modal-wide st-modal">
      <div className="modal-body">
        <p className="sub-muted sub-t12">
          {t('Tus subidas hechas con otras herramientas: cada una se busca en qBittorrent y en la biblioteca, y se mira si podría ir a otro tracker con el mismo fichero y las mismas piezas. Solo se suben las que marques, a los trackers que marques, en un lote y según «Subidas en paralelo»: con el fichero que ya siembra qBittorrent, sin moverlo ni tocarlo.')}
        </p>
        <p className="sub-muted sub-t12">
          {t('Las normas de idioma se miran con los idiomas que da la biblioteca; al encolar se vuelven a mirar con el fichero.')}
        </p>
        {failure ? (
          <div role="alert">
            <p>{failure}</p>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAttempt(n => n + 1)}>{t('Reintentar')}</button>
          </div>
        ) : !report ? <p className="sub-muted">{t('Cargando…')}</p>
          : !report.qbit_available ? <p role="alert">{t('Sin datos de qBittorrent: {reason}', { reason: report.message ?? '' })}</p>
          : (
            <>
              {report.sources.length > 0 && (
                <ul className="ext-resumen">
                  {report.sources.map(s => (
                    <li key={s.tracker}>
                      <strong>{s.name}</strong>{': '}
                      {t('{n} subidas · {app} hechas con eMuwarr · {qbit} en qBittorrent · {matched} con su elemento · {ready} pueden ir a otro tracker', {
                        n: formatNumero(s.uploads), app: formatNumero(s.made_with_app), qbit: formatNumero(s.in_qbit),
                        matched: formatNumero(s.matched), ready: formatNumero(s.ready),
                      })}
                    </li>
                  ))}
                </ul>
              )}
              {ready.length > 0 && (
                <p className="sub-t12">
                  {t('Podrían ir a: {list}', { list: ready.map(x => `${x.nombre} ${formatNumero(report.ready_by_target[x.id])}`).join(' · ') })}
                </p>
              )}
              {refreshFailure && (
                <div role="alert" className="sub-t12">
                  <p className="st-revisar">{t('No se pudo volver a leer el informe: lo que ves puede no estar al día. {reason}', { reason: refreshFailure })}</p>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={!!sending} onClick={() => setAttempt(n => n + 1)}>{t('Reintentar')}</button>
                </div>
              )}
              {report.notices.map(n => <p key={n} className="sub-muted sub-t12">{n}</p>)}
              {rows.length === 0 ? (
                <p>{t('No hay subidas hechas fuera de eMuwarr en tus lecturas de «Tus subidas».')}</p>
              ) : (
                <>
                  <div className="st-barra">
                    <fieldset className="subir-tambien-trackers">
                      <legend>{t('Subir a')}</legend>
                      {report.targets.map(x => (
                        <label key={x.id}>
                          <input type="checkbox" checked={chosen.has(x.id)} disabled={!!sending} onChange={() => chooseTarget(x.id)} />
                          {' '}{x.nombre}
                        </label>
                      ))}
                    </fieldset>
                    <input className="form-input st-buscar" type="search" aria-label={t('Buscar por título')} autoComplete="off"
                      placeholder={t('Buscar…')} value={search} onChange={e => setSearch(e.target.value)} />
                    <select className="form-input st-filtro" aria-label={t('Estado')} value={state} onChange={e => setState(e.target.value)}>
                      <option value="">{t('Todas ({n})', { n: formatNumero(rows.length) })}</option>
                      {STATES.filter(s => counts[s]).map(s => (
                        <option key={s} value={s}>{`${stateLabel(s)} (${formatNumero(counts[s])})`}</option>
                      ))}
                    </select>
                    <select className="form-input st-filtro" aria-label={t('Puede ir a')} value={target} onChange={e => setTarget(e.target.value)}>
                      <option value="">{t('A cualquier tracker')}</option>
                      {report.targets.map(x => <option key={x.id} value={x.id}>{t('Pueden ir a {tracker}', { tracker: x.nombre })}</option>)}
                    </select>
                  </div>
                  <div className="st-tabla-caja" ref={boxRef}>
                    <table className="data-table st-tabla ext-tabla">
                      <thead ref={headRef}>
                        <tr>
                          <th className="st-celda-casilla">
                            <input type="checkbox" aria-label={t('Marcar todas las que se ven')} disabled={!!sending || markable.length === 0}
                              checked={allMarked} onChange={e => markAll(e.target.checked)} />
                          </th>
                          <th>{t('Subida')}</th><th>{t('Estado')}</th><th>{t('Elemento')}</th><th>{t('Otros trackers')}</th>
                        </tr>
                      </thead>
                      {visible.length === 0 ? (
                        <tbody><tr><td colSpan={COLUMNS} className="sub-muted">{t('Ninguna con ese filtro.')}</td></tr></tbody>
                      ) : (
                        <FilasVirtuales items={visible} clave={key} alturaEstimada={ROW_HEIGHT} columnas={COLUMNS}
                          contenedor={boxRef} cabecera={headRef} pintar={paint} />
                      )}
                    </table>
                  </div>
                  <p className="sub-muted sub-t12" role="status">
                    {visible.length < rows.length ? t('{n} de {total} a la vista', { n: formatNumero(visible.length), total: formatNumero(rows.length) }) : t('{n} subidas', { n: formatNumero(rows.length) })}
                    {t(' · {n} marcadas', { n: formatNumero(toSend.length) })}
                    {toReview > 0 ? t(' · {n} por revisar, que se marcan una a una', { n: formatNumero(toReview) }) : ''}
                    {toSend.length > MAX_ELEMENTOS_LOTE ? t(' · se encolan de {n} en {m}, en un solo lote', { n: MAX_ELEMENTOS_LOTE, m: MAX_ELEMENTOS_LOTE }) : ''}
                  </p>
                </>
              )}
            </>
          )}
        <div aria-live="polite">
          {sending && <p className="sub-t12">{t('Encolando… {done} de {total}', { done: sending.done, total: sending.total })}</p>}
          {sendFailure && <p className="sub-t12 st-revisar" role="alert">✗ {sendFailure}</p>}
          {result && (
            <div className="detail-card st-resultado">
              <p className="st-titulo">
                {t('{n} en cola', { n: result.encolados })}{result.saltados ? (result.saltados === 1 ? t(' · {n} saltada', { n: result.saltados }) : t(' · {n} saltadas', { n: result.saltados })) : ''}
              </p>
              {skipped.length > 0 && (
                <ul className="st-saltadas">
                  {skipped.map(([reason, keys]) => (
                    <li key={reason}>{reason} <span className="sub-muted">({keys.map(k => names[k] ?? k).join(', ')})</span></li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
        <div className="sub-fila st-pie">
          <button type="button" className="btn btn-secondary" aria-disabled={!!sending} onClick={() => { if (!sending) onClose() }}>{t('Cerrar')}</button>
          {report?.qbit_available && rows.length > 0 && (
            <button type="button" className="btn btn-primary" aria-disabled={!canSend} onClick={send}>
              {sending ? t('Encolando…') : toSend.length ? (toSend.length === 1 ? t('Subir {n} subida', { n: toSend.length }) : t('Subir {n} subidas', { n: toSend.length })) : t('Subir')}
            </button>
          )}
        </div>
      </div>
    </Modal>
  )
}
