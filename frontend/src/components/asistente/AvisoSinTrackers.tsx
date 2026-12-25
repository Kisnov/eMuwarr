import { t } from '../../i18n'

// The list of trackers couldn't be read (useDestinos): nothing can be uploaded until it is.
export function AvisoSinTrackers({ leyendo, onReintentar }: { leyendo: boolean; onReintentar: () => void }) {
  return (
    <div className="detail-card asist-tarjeta asist-sin-trackers" role="alert">
      <p className="asist-bloqueo">{t('✗ No se pudo leer a qué trackers puedes subir. Hasta entonces no se puede subir nada.')}</p>
      <button type="button" className="btn btn-secondary btn-sm asist-mt-12" onClick={() => { if (!leyendo) onReintentar() }}>
        {leyendo ? t('Actualizando…') : t('Reintentar')}
      </button>
    </div>
  )
}
