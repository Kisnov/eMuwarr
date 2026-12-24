import { useCallback, useEffect, useRef, useState } from 'react'
import { Modal } from './Modal'
import {
  getAutoRequestCandidates, getAutoRequestTrackers, getAutoRequestsConfig, saveAutoRequestsConfig,
  type AutoRequestCandidate, type AutoRequestCandidates, type AutoRequestTracker, type AutoRequestsConfig,
} from '../api/autoRequests'
import { t } from '../i18n'

// «Para pedir»: what Radarr/Sonarr have been missing for longer than the chosen days and the chosen tracker doesn't
// have, each with its request form already filled. UNIT3D's API can't create requests, so each one is sent from the
// tracker's own page; the settings say what to type there (type, resolution, bounty).

function daysText(n: number): string {
  return n === 1 ? t('hace 1 día') : t('hace {n} días', { n })
}

function dueText(dueAt: string, now: number): string {
  const days = Math.max(1, Math.ceil((new Date(dueAt).getTime() - now) / 86_400_000))
  return days === 1 ? t('en 1 día') : t('en {n} días', { n: days })
}

// Saves of every opening of the window go one after another: a change queued in a window already closed must not land
// after one made in the next opening.
let saveQueue: Promise<void> = Promise.resolve()

export function AutoRequestsModal({ onClose, onChanged, refreshKey }: {
  onClose: () => void
  onChanged?: (due: number) => void
  // Changes when the page learns the data behind the list changed (a requests or library sync): the list is read again.
  refreshKey?: string
}) {
  const [config, setConfig] = useState<AutoRequestsConfig | null>(null)
  const [trackers, setTrackers] = useState<AutoRequestTracker[]>([])
  const [result, setResult] = useState<AutoRequestCandidates | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [showWaiting, setShowWaiting] = useState(false)
  // The bounty and days are typed: they are saved when the field is left, not on every key.
  const [draft, setDraft] = useState<{ days: string; bounty: string }>({ days: '', bounty: '' })
  const draftRef = useRef(draft)
  draftRef.current = draft
  const configRef = useRef(config)
  configRef.current = config

  // Only the latest list read counts: a save or a sync makes any read still in flight stale, so the list never shows
  // a tracker or variant no longer chosen. While a save is pending (even queued) no read is shown: the one after the
  // last save brings the list back.
  const lastRead = useRef(0)
  const pendingSaves = useRef(0)
  // Once closed, nothing this window still has in flight may touch the page's count.
  const open = useRef(true)
  useEffect(() => {
    open.current = true
    return () => { open.current = false }
  }, [])
  // What each typed field last sent: going back to the stored value while another one is still on its way is a change.
  const lastSent = useRef<{ days?: number; bounty?: number }>({})
  const loadCandidates = useCallback(async () => {
    if (!open.current) return
    const id = ++lastRead.current
    try {
      const found = await getAutoRequestCandidates()
      if (id !== lastRead.current || pendingSaves.current > 0 || !open.current) return
      setResult(found)
      onChanged?.(found.candidates.length)
    } catch (e) {
      if (id === lastRead.current) setError(e instanceof Error ? e.message : String(e))
    }
  }, [onChanged])

  useEffect(() => {
    Promise.all([getAutoRequestsConfig(), getAutoRequestTrackers()])
      .then(([c, list]) => {
        setConfig(c)
        setTrackers(list)
        setDraft({ days: String(c.days), bounty: String(c.bounty) })
      })
      .catch(e => setError(e instanceof Error ? e.message : String(e)))
  }, [])

  useEffect(() => { void loadCandidates() }, [loadCandidates, refreshKey])

  // Saves go one after another, each on top of what the previous one stored, so two quick changes both stay. The list
  // read after the last one runs outside the queue, so a slow read never holds back the next change.
  const save = (changes: Partial<AutoRequestsConfig>) => {
    setError(null)
    // The list on screen no longer matches: hide it, and drop any read still in flight.
    ++lastRead.current
    ++pendingSaves.current
    setResult(null)
    // The drafts as they are now, when this change was made: a save waiting in the queue must not take later typing
    // as what it sent.
    const sent = draftRef.current
    if (changes.days !== undefined) lastSent.current.days = changes.days
    if (changes.bounty !== undefined) lastSent.current.bounty = changes.bounty
    const run = async () => {
      // A field typed again while this save was out keeps what was typed.
      const keep = (saved: AutoRequestsConfig) => setDraft(d => ({
        days: d.days === sent.days ? String(saved.days) : d.days,
        bounty: d.bounty === sent.bounty ? String(saved.bounty) : d.bounty,
      }))
      try {
        const saved = await saveAutoRequestsConfig(changes)
        setConfig(saved)
        keep(saved)
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
        if (changes.days !== undefined) lastSent.current.days = undefined
        if (changes.bounty !== undefined) lastSent.current.bounty = undefined
        if (configRef.current) keep(configRef.current)
      }
      if (--pendingSaves.current === 0) void loadCandidates()
    }
    saveQueue = saveQueue.then(run)
    return saveQueue
  }
  const changed = (field: 'days' | 'bounty') =>
    config !== null && Number(draft[field]) !== (lastSent.current[field] ?? config[field])

  const tracker = trackers.find(x => x.id === config?.tracker)
  // Another tracker keeps the chosen resolution when it has it, else the default 1080p, else any.
  const resolutionFor = (id: string) => {
    const options = trackers.find(x => x.id === id)?.resolutions ?? []
    const current = config?.resolution ?? ''
    if (current === '' || options.includes(current)) return current
    return options.includes('1080p') ? '1080p' : ''
  }
  const trackerName = tracker?.name ?? result?.tracker_name ?? ''
  const now = Date.now()
  const asks = config ? [
    config.type ? t('tipo {valor}', { valor: config.type }) : null,
    config.resolution ? t('resolución {valor}', { valor: config.resolution }) : null,
    t('recompensa {n}', { n: config.bounty }),
  ].filter(Boolean).join(', ') : ''

  return (
    <Modal titulo={t('Contenido para pedir')} onClose={onClose} className="modal-wide autopet-modal">
      <div className="modal-body">
        <p className="text-muted autopet-nota">
          {t('Lo que Radarr y Sonarr vigilan, ya ha salido y sigue sin encontrarse pasados los días que elijas, si el tracker no lo tiene ni hay ya una petición abierta. Cada botón abre el formulario del tracker rellenado; allí lo envías.')}
        </p>

        {config && (
          <fieldset className="autopet-ajustes" aria-label={t('Ajustes de las peticiones')}>
            <label>
              <span className="reqform-etiqueta">{t('Tracker')}</span>
              <select className="form-input form-select" value={config.tracker}
                onChange={e => void save({ tracker: e.target.value, type: '', resolution: resolutionFor(e.target.value) })}>
                {trackers.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            </label>
            <label>
              <span className="reqform-etiqueta">{t('Sin encontrarse desde hace (días)')}</span>
              <input className="form-input" type="number" min={1} max={365} value={draft.days}
                onChange={e => setDraft(d => ({ ...d, days: e.target.value }))}
                onBlur={() => { if (changed('days')) void save({ days: Number(draft.days) }) }} />
            </label>
            <label>
              <span className="reqform-etiqueta">{t('Tipo')}</span>
              <select className="form-input form-select" value={config.type} onChange={e => void save({ type: e.target.value })}>
                <option value="">{t('Cualquiera')}</option>
                {(tracker?.types ?? []).map(v => <option key={v} value={v}>{v}</option>)}
              </select>
            </label>
            <label>
              <span className="reqform-etiqueta">{t('Resolución')}</span>
              <select className="form-input form-select" value={config.resolution} onChange={e => void save({ resolution: e.target.value })}>
                <option value="">{t('Cualquiera')}</option>
                {(tracker?.resolutions ?? []).map(v => <option key={v} value={v}>{v}</option>)}
              </select>
            </label>
            <label>
              <span className="reqform-etiqueta">{t('Recompensa (bonus)')}</span>
              <input className="form-input" type="number" min={100} step={100} value={draft.bounty}
                onChange={e => setDraft(d => ({ ...d, bounty: e.target.value }))}
                onBlur={() => { if (changed('bounty')) void save({ bounty: Number(draft.bounty) }) }} />
            </label>
            <div className="autopet-casillas">
              <label><input type="checkbox" checked={config.movies} onChange={e => void save({ movies: e.target.checked })} /> {t('Películas')}</label>
              <label><input type="checkbox" checked={config.seasons} disabled={tracker ? !tracker.series : false}
                onChange={e => void save({ seasons: e.target.checked })} /> {t('Temporadas')}</label>
            </div>
          </fieldset>
        )}

        {error && <div className="alert alert-error" role="alert">{error}</div>}

        {result?.blocked === 'paused' ? (
          <p className="autopet-vacio">{t('{tracker} está en pausa: reanúdalo en Configuración o elige otro.', { tracker: trackerName })}</p>
        ) : result?.blocked === 'closed' ? (
          <p className="autopet-vacio">{t('{tracker} ha cerrado: ya no se le puede pedir nada.', { tracker: trackerName })}</p>
        ) : result?.blocked === 'catalog_not_read' ? (
          <p className="autopet-vacio">{t('Aún no se ha leído el catálogo de {tracker}: sincronízalo para saber qué tiene ya.', { tracker: trackerName })}</p>
        ) : result?.blocked === 'requests_not_read' ? (
          <p className="autopet-vacio">{t('Aún no se han leído enteras las peticiones de {tracker}: sincronízalas para no pedir algo que ya está pedido.', { tracker: trackerName })}</p>
        ) : result && (
          <>
            {result.candidates.length === 0 ? (
              <p className="autopet-vacio">{t('Nada para pedir ahora.')}</p>
            ) : (
              <>
                <p className="text-muted autopet-pon">{t('En el formulario pon: {lista}.', { lista: asks })}</p>
                <ul className="autopet-lista">
                  {result.candidates.map(c => (
                    <CandidateRow key={c.library_item_id} c={c} detail={t('Sin encontrarse {cuando}', { cuando: daysText(c.days_waiting) })}
                      action={<a href={c.create_url} target="_blank" rel="noreferrer" className="btn btn-primary btn-sm">
                        {t('Pedir en {tracker}', { tracker: trackerName })}</a>} />
                  ))}
                </ul>
              </>
            )}
            {result.waiting.length > 0 && (
              <div className="autopet-espera">
                <button type="button" className="btn btn-ghost btn-sm" aria-expanded={showWaiting} onClick={() => setShowWaiting(v => !v)}>
                  {showWaiting ? '▾' : '▸'} {t('Aún dentro del plazo ({n})', { n: result.waiting.length })}
                </button>
                {showWaiting && (
                  <ul className="autopet-lista">
                    {result.waiting.map(c => (
                      <CandidateRow key={c.library_item_id} c={c} detail={t('Se podrá pedir {cuando}', { cuando: dueText(c.due_at, now) })} />
                    ))}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  )
}

function CandidateRow({ c, detail, action }: { c: AutoRequestCandidate; detail: string; action?: React.ReactNode }) {
  return (
    <li className="autopet-fila">
      <div className="autopet-texto">
        <span className="autopet-nombre">{c.name}</span>
        <span className="text-muted autopet-detalle">{detail}</span>
      </div>
      {action}
    </li>
  )
}
