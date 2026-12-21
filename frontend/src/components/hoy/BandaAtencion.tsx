import { useId, useState } from 'react'
import type { AvisoHoy } from '../../utils/hoy'
import { HoverTitle } from '../Tooltip'
import { t } from '../../i18n'

const PUNTO: Record<AvisoHoy['tipo'], string> = {
  disco: 'panel-punto-mala',
  servicio: 'panel-punto-mala',
  instancia: 'panel-punto-aviso',
  subida: 'panel-punto-mala',
  version: 'panel-punto-aviso',
  mas: 'panel-punto-mala',
}

// Notices on view before unfolding; the rest, behind «y N más». Two, so the lists under the band keep their rows.
const VISIBLES = 2

// «Necesita atención»: a thin band, not a lane, above the two lists (what blocks an upload is read first). Without
// notices it is one quiet line; with them, one row per notice: what happened, then the whole reason (it wraps instead of
// being cut), and its action at the right edge. «y N más» is a disclosure button: it says whether the rest is shown.
export function BandaAtencion({ avisos, onVerSubida, onVerSubidas, onVerAjustes }: {
  avisos: AvisoHoy[]
  onVerSubida: (jobId: number) => void
  onVerSubidas: () => void
  /** `seccion`: the section of Configuración to open; without it, the page. */
  onVerAjustes: (seccion?: string) => void
}) {
  const [todos, setTodos] = useState(false)
  const listId = useId()

  if (avisos.length === 0) {
    return (
      <section className="panel-atencion panel-atencion-vacia" aria-label={t('Necesita atención')} aria-live="polite" data-tour="dashboard-attention">
        {t('Todo en orden')}
      </section>
    )
  }

  const vistos = todos ? avisos : avisos.slice(0, VISIBLES)
  const ocultos = avisos.length - vistos.length
  return (
    <section className="panel-atencion" aria-label={t('Necesita atención')} aria-live="polite" data-tour="dashboard-attention">
      <div className="panel-atencion-cabecera">
        <h2 className="panel-atencion-titulo">{t('Necesita atención')} <span className="panel-atencion-cuenta">{avisos.length}</span></h2>
        {(ocultos > 0 || todos) && (
          <button type="button" className="btn btn-ghost btn-sm panel-atencion-mas" aria-expanded={todos} aria-controls={listId} onClick={() => setTodos(v => !v)}>
            {todos ? t('Ver menos') : t('y {n} más', { n: ocultos })}
          </button>
        )}
      </div>
      <ul className="panel-atencion-lista" id={listId}>
        {vistos.map(a => (
          <li key={a.clave} className="panel-aviso">
            <span className={`panel-punto ${PUNTO[a.tipo]}`} aria-hidden="true" />
            <p className="panel-aviso-texto">
              <span className="panel-aviso-titulo">{a.titulo}</span>
              {a.detalle && <>{' '}<span className="panel-aviso-detalle">{a.detalle}</span></>}
            </p>
            {a.tipo === 'subida' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href={`/uploads/${a.jobId}`} onClick={() => onVerSubida(a.jobId)} tip={t('Abrir la subida y ver por qué falló')}>{t('Ver motivo')}</HoverTitle>
            )}
            {a.tipo === 'mas' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href="/uploads" onClick={onVerSubidas} tip={t('Abrir Subidas')}>{t('Ver todas')}</HoverTitle>
            )}
            {a.tipo === 'servicio' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href={`/settings/${a.ajustes}`} onClick={() => onVerAjustes(a.ajustes)} tip={t('Abrir Configuración para revisar la API key')}>{t('Revisar')}</HoverTitle>
            )}
            {a.tipo === 'version' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href="/settings" onClick={() => onVerAjustes()} tip={t('Abrir Configuración')}>{t('Ver')}</HoverTitle>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
