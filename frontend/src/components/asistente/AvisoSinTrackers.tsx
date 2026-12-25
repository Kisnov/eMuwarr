import { useLayoutEffect, useRef, type RefObject } from 'react'
import { t } from '../../i18n'

// The list of trackers couldn't be read (useDestinos): nothing can be uploaded until it is.
export function AvisoSinTrackers({ leyendo, onReintentar, pasoActual }: {
  leyendo: boolean; onReintentar: () => void; pasoActual: RefObject<HTMLElement | null>
}) {
  const aviso = useRef<HTMLDivElement>(null)
  // Once the list is read the notice goes, and its button with it: the focus moves to the step, not to the page's top.
  useLayoutEffect(() => {
    const suyo = aviso.current
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the step shown when the notice goes, not when it came
    return () => { if (suyo?.contains(document.activeElement)) pasoActual.current?.focus() }
  }, [pasoActual])
  return (
    <div ref={aviso} className="detail-card asist-tarjeta asist-sin-trackers" role="alert">
      <p className="asist-bloqueo">{t('✗ No se pudo leer a qué trackers puedes subir. Hasta entonces no se puede subir nada.')}</p>
      <button type="button" className="btn btn-secondary btn-sm asist-mt-12" onClick={() => { if (!leyendo) onReintentar() }}>
        {leyendo ? t('Actualizando…') : t('Reintentar')}
      </button>
    </div>
  )
}
