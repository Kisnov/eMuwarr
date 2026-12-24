import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { getIntakeRules, saveIntakeRules, type IntakeRules as Rules, type IntakeRulesResponse } from '../api/instances'
import { ApiClientError } from '../api/client'
import { t } from '../i18n'

// A manual folder's intake rules: new files are prepared and announced, and with «Subir sola» (beta) queued.
export function IntakeRules({ instanceId }: { instanceId: number }) {
  const titleId = useId()
  const tagId = useId()
  const [loaded, setLoaded] = useState<IntakeRulesResponse | null>(null)
  const [form, setForm] = useState<Rules | null>(null)
  // The trackers offered before the last save, for the ones it no longer offers.
  const [offeredBefore, setOfferedBefore] = useState<IntakeRulesResponse['available_trackers']>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null)
  // The folder shown now: an answer (a read or a save) for another one is dropped.
  const current = useRef(instanceId)
  current.current = instanceId

  const load = useCallback(() => {
    const id = instanceId
    setLoaded(null)
    setForm(null)
    setLoadError(null)
    setResult(null)
    getIntakeRules(id)
      .then(r => { if (current.current === id) { setLoaded(r); setForm(soloReglas(r)) } })
      .catch(e => { if (current.current === id) setLoadError(e instanceof ApiClientError ? e.message : t('No se pudo cargar')) })
  }, [instanceId])

  useEffect(load, [load])

  if (loadError) {
    return (
      <div className="inst-intake__actions">
        <span className="form-error" role="alert">{loadError}</span>
        <button type="button" className="btn btn-secondary btn-sm" onClick={load}>{t('Reintentar')}</button>
      </div>
    )
  }
  if (!loaded || !form) return null

  const changed = JSON.stringify(form) !== JSON.stringify(soloReglas(loaded))
  const set = (patch: Partial<Rules>) => { setForm(p => p && ({ ...p, ...patch })); setResult(null) }
  const toggleTracker = (id: string, on: boolean) =>
    set({ trackers: on ? [...form.trackers.filter(x => x !== id), id] : form.trackers.filter(x => x !== id) })
  // It also brings a tracker chosen before that can't be uploaded to now (its key was removed), to untick it.
  // One ticked again while it saved is not in that answer: it stays, or it would be saved without being seen.
  const choices = [...loaded.available_trackers, ...offeredBefore.filter(tr =>
    form.trackers.includes(tr.id) && !loaded.available_trackers.some(x => x.id === tr.id))]

  async function save() {
    if (saving || !form || !changed) return
    const id = instanceId
    const sent = form
    setSaving(true)
    setResult(null)
    try {
      const saved = await saveIntakeRules(id, { ...sent, tag: sent.tag.trim() })
      if (current.current !== id) return
      setOfferedBefore(choices)
      setLoaded(saved)
      // What was changed while it saved stays, still to be saved.
      setForm(p => (p && JSON.stringify(p) !== JSON.stringify(sent) ? p : soloReglas(saved)))
      setResult({ ok: true, text: t('Guardado') })
    } catch (e) {
      if (current.current !== id) return
      setResult({ ok: false, text: e instanceof ApiClientError ? e.message : t('No se pudo guardar') })
    } finally {
      if (current.current === id) setSaving(false)
    }
  }

  return (
    <section className="inst-intake" aria-labelledby={titleId}>
      <h3 className="inst-intake__title" id={titleId}>{t('Carpeta de entrada')}</h3>
      <label className="checkbox-label">
        <input type="checkbox" checked={form.enabled} onChange={e => set({ enabled: e.target.checked })} />
        {' '}{t('Preparar lo que llegue y avisarme cuando esté listo para subir')}
      </label>
      <p className="form-hint inst-intake__hint">
        {t('Cada pocos minutos se mira si ha llegado algo. Un fichero se toma cuando deja de cambiar de tamaño; se identifica (mejor si el nombre lleva el id, {tmdb-…}) y se comprueba para cada tracker. Lo que ya está en la carpeta al activarla no se anuncia.')}
      </p>
      {form.enabled && (
        <div className="inst-intake__rules">
          <fieldset className="inst-intake__trackers">
            <legend className="form-label">{t('Trackers')}</legend>
            {choices.map(tr => (
              <label key={tr.id} className="checkbox-label">
                <input type="checkbox" checked={form.trackers.includes(tr.id)}
                  onChange={e => toggleTracker(tr.id, e.target.checked)} />
                {' '}{tr.name}
              </label>
            ))}
          </fieldset>
          <div className="form-group">
            <label className="form-label" htmlFor={tagId}>{t('Grupo')}</label>
            <input id={tagId} className="form-input inst-intake__tag" value={form.tag} maxLength={64}
              placeholder={t('el del nombre del fichero')} autoComplete="off" spellCheck={false}
              onChange={e => set({ tag: e.target.value })} />
          </div>
          <label className="checkbox-label">
            <input type="checkbox" checked={form.anonymous} onChange={e => set({ anonymous: e.target.checked })} />
            {' '}{t('Anónima')}
          </label>
          <label className="checkbox-label">
            <input type="checkbox" checked={form.auto_upload} onChange={e => set({ auto_upload: e.target.checked })} />
            {' '}{t('Subir sola')} <span className="badge inst-intake__beta">{t('beta')}</span>
          </label>
          {form.auto_upload && (
            <p className="form-hint inst-intake__hint">
              {t('Solo la encola si todas las comprobaciones están en verde y sin avisos, ningún catálogo de esos trackers tiene nada de ese título y se identificó por su id o la confirmaste tú. Una subida es pública: si dudas, déjalo en avisar.')}
            </p>
          )}
        </div>
      )}
      <div className="inst-intake__actions">
        {/* aria-disabled, never disabled: focus stays on it after saving. */}
        <button type="button" className="btn btn-primary btn-sm" onClick={() => void save()}
          aria-disabled={saving || !changed || undefined}>
          {saving ? t('Guardando…') : t('Guardar')}
        </button>
        <span role="status" className={result ? (result.ok ? 'inst-intake__ok' : 'form-error') : undefined}>
          {result?.text}
        </span>
      </div>
    </section>
  )
}

function soloReglas(r: IntakeRulesResponse): Rules {
  return { enabled: r.enabled, trackers: r.trackers, tag: r.tag, anonymous: r.anonymous, auto_upload: r.auto_upload }
}
