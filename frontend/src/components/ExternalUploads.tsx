import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getExternalUploads, type ExternalUpload, type ExternalUploadsReport, type ExternalUploadState } from '../api/uploads'
import { FilasVirtuales } from './FilasVirtuales'
import { Modal } from './Modal'
import { t } from '../i18n'
import { formatBytes, formatNumero } from '../utils/format'
import { countByState, filterRows, STATES } from '../utils/externalUploads'

// «Subidas que podrías llevar a otros trackers» (services/external_uploads.py): your uploads made with other tools,
// each matched to its torrent in qBittorrent and to a library item, and where it could also go with the same file and
// pieces. Read-only: it looks, it changes and uploads nothing.

const COLUMNS = 4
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

export function ExternalUploadsModal({ onClose }: { onClose: () => void }) {
  const [report, setReport] = useState<ExternalUploadsReport | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [state, setState] = useState('')
  const [target, setTarget] = useState('')
  const boxRef = useRef<HTMLDivElement>(null)
  const headRef = useRef<HTMLTableSectionElement>(null)
  // Each «Reintentar» reads it again; an answer to an earlier read is dropped.
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let current = true
    setFailure(null)
    getExternalUploads().then(
      r => { if (current) setReport(r) },
      e => { if (current) setFailure(error(e, t('No se pudo leer el informe.'))) },
    )
    return () => { current = false }
  }, [attempt])

  const rows = useMemo(() => report?.rows ?? [], [report])
  // A stable number per row for the virtual list: its place in the whole report.
  const keys = useMemo(() => new Map(rows.map((r, i) => [r, i])), [rows])
  const key = useCallback((r: ExternalUpload) => keys.get(r) ?? -1, [keys])
  const counts = useMemo(() => countByState(rows), [rows])
  const visible = useMemo(() => filterRows(rows, search, state, target), [rows, search, state, target])
  const names = useMemo(() => Object.fromEntries([
    ...(report?.targets ?? []).map(x => [x.id, x.nombre]),
    ...(report?.sources ?? []).map(x => [x.tracker, x.name]),
  ]), [report])

  const paint = useCallback((r: ExternalUpload) => (
    <tr>
      <td className="ext-celda-subida">
        <a className="st-titulo" href={r.url} target="_blank" rel="noreferrer">{r.name}</a>
        <div className="st-nombre">{names[r.source] ?? r.source} · #{r.torrent_id}{r.size ? ` · ${formatBytes(r.size)}` : ''}</div>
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
            {d.state === 'possible' ? t('✓ Puede ir a {tracker}', { tracker: names[d.tracker] ?? d.tracker }) : d.text}
          </div>
        ))}
      </td>
    </tr>
  ), [names])

  const ready = report?.targets.filter(x => report.ready_by_target[x.id]) ?? []
  return (
    <Modal titulo={t('Subidas que podrías llevar a otros trackers')} onClose={onClose} className="modal-wide st-modal">
      <div className="modal-body">
        <p className="sub-muted sub-t12">
          {t('Tus subidas hechas con otras herramientas: cada una se busca en qBittorrent y en la biblioteca, y se mira si podría ir a otro tracker con el mismo fichero y las mismas piezas. Solo se mira: no se cambia ni se sube nada.')}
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
              {report.notices.map(n => <p key={n} className="sub-muted sub-t12">{n}</p>)}
              {rows.length === 0 ? (
                <p>{t('No hay subidas hechas fuera de eMuwarr en tus lecturas de «Tus subidas».')}</p>
              ) : (
                <>
                  <div className="st-barra">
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
                        <tr><th>{t('Subida')}</th><th>{t('Estado')}</th><th>{t('Elemento')}</th><th>{t('Otros trackers')}</th></tr>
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
                  </p>
                </>
              )}
            </>
          )}
        <div className="sub-fila st-pie">
          <button type="button" className="btn btn-secondary" onClick={onClose}>{t('Cerrar')}</button>
        </div>
      </div>
    </Modal>
  )
}
