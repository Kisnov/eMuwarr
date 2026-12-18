import { useCallback, useEffect, useRef, useState } from 'react'
import type { LibraryItemResponse } from '../types/api'
import { cancelDecodeCheck, getDecodeCheck, startDecodeCheck, type DecodeCheckState } from '../api/library'
import { seguirProgreso } from '../api/eventos'
import { Card, IntegrityCardIcon } from './DetailCard'
import { TARJETA } from './TarjetaInfoTecnica'
import { t } from '../i18n'

// Whether a film's or an episode's file decodes end to end (services/decode_check.py). MediaInfo only reads the
// headers, so a damaged stretch in the middle passes every other check. It takes minutes, so it is a button here and
// never part of an upload. The server pushes `comprobacion-descodificacion` as it moves; without the event channel it
// is asked every few seconds while it runs.
export function TarjetaIntegridad({ item }: { item: LibraryItemResponse }) {
  const [state, setState] = useState<DecodeCheckState | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const current = useRef(item.id)
  current.current = item.id

  const load = useCallback(async () => {
    const id = item.id
    try {
      const s = await getDecodeCheck(id)
      if (current.current === id) setState(s)
    } catch { /* a passing failure: the next event or tick asks again */ }
  }, [item.id])

  useEffect(() => {
    setState(null)
    setError(null)
    load()
  }, [load])

  const running = state?.status === 'running'
  useEffect(() => {
    if (!running) return
    return seguirProgreso('comprobacion-descodificacion', a => a.item_id === item.id, load, 3000)
  }, [running, item.id, load])

  const start = async () => {
    const id = item.id
    setBusy(true)
    setError(null)
    try {
      const s = await startDecodeCheck(id)
      if (current.current === id) setState(s)  // the page may have moved to another item meanwhile
    } catch (e: unknown) {
      if (current.current === id) setError(e instanceof Error ? e.message : t('No se pudo empezar la comprobación'))
    } finally { setBusy(false) }
  }
  const cancel = async () => {
    setBusy(true)
    try { await cancelDecodeCheck(item.id); await load() }
    catch (e: unknown) { setError(e instanceof Error ? e.message : t('No se pudo cancelar')) }
    finally { setBusy(false) }
  }

  const percent = state?.percent ?? 0
  return (
    <Card title={t('Archivo entero')} icon={<IntegrityCardIcon />} {...TARJETA}>
      <div className="integridad">
        <p className="muted integridad-ayuda">
          {t('Descodifica todo el vídeo y el audio para encontrar tramos dañados que MediaInfo no ve. Tarda unos minutos.')}
        </p>
        {running && (
          <>
            <div className="progress-bar" role="progressbar" aria-label={t('Comprobando el archivo')}
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}>
              <div className="progress-fill" style={{ transform: `scaleX(${percent / 100})` }} />
            </div>
            <p className="integridad-estado">{t('Comprobando… {percent} %', { percent })}</p>
          </>
        )}
        {state && !running && state.status !== 'idle' && state.message && (
          <p className={state.status === 'ok' ? 'integridad-estado integridad-ok' : 'integridad-estado error-text'}
             role="status">{state.message}</p>
        )}
        {state?.status === 'errors' && !!state.error_lines?.length && (
          <details className="integridad-errores">
            <summary>{t('{n} errores de ffmpeg', { n: state.error_count ?? state.error_lines.length })}</summary>
            <pre>{state.error_lines.join('\n')}</pre>
          </details>
        )}
        {error && <p className="error-text" role="alert">{error}</p>}
        <div>
          {running
            ? <button className="btn btn-secondary btn-sm" onClick={cancel} disabled={busy}>{t('Cancelar')}</button>
            : <button className="btn btn-secondary btn-sm" onClick={start} disabled={busy || !state}>
                {state && state.status !== 'idle' ? t('Volver a comprobar') : t('Comprobar el archivo entero')}
              </button>}
        </div>
      </div>
    </Card>
  )
}
