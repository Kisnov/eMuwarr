import { useState } from 'react'
import type { AvisoHoy } from '../../utils/hoy'
import { HoverTitle } from '../Tooltip'
import { t } from '../../i18n'

const PUNTO: Record<AvisoHoy['tipo'], string> = {
  servicio: 'panel-punto-mala',
  instancia: 'panel-punto-aviso',
  subida: 'panel-punto-mala',
  version: 'panel-punto-aviso',
  mas: 'panel-punto-mala',
}

// Avisos a la vista sin desplegar: dos filas de dos columnas. El resto, tras «y N más».
const VISIBLES = 4

// «Necesita atención»: una banda fina, no un carril. Sin avisos es una sola línea; con avisos, filas compactas.
export function BandaAtencion({ avisos, onVerSubida, onVerSubidas, onVerAjustes }: {
  avisos: AvisoHoy[]
  onVerSubida: (jobId: number) => void
  onVerSubidas: () => void
  onVerAjustes: () => void
}) {
  const [todos, setTodos] = useState(false)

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
          <button type="button" className="btn btn-ghost btn-sm panel-atencion-mas" onClick={() => setTodos(v => !v)}>
            {todos ? t('Ver menos') : t('y {n} más', { n: ocultos })}
          </button>
        )}
      </div>
      <ul className="panel-atencion-lista">
        {/* Un último aviso sin pareja ocupa las dos columnas, para que su acción quede a la borde derecho. */}
        {vistos.map((a, i) => (
          <li key={a.clave} className={`panel-aviso${i === vistos.length - 1 && vistos.length % 2 === 1 ? ' panel-aviso-ancho' : ''}`}>
            <span className={`panel-punto ${PUNTO[a.tipo]}`} aria-hidden="true" />
            <div className="panel-item-texto">
              <div className="panel-aviso-titulo" title={a.titulo}>{a.titulo}</div>
              {a.detalle && <div className="panel-aviso-detalle" title={a.detalle}>{a.detalle}</div>}
            </div>
            {a.tipo === 'subida' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href={`/uploads/${a.jobId}`} onClick={() => onVerSubida(a.jobId)} tip={t('Abrir la subida y ver por qué falló')}>{t('Ver motivo')}</HoverTitle>
            )}
            {a.tipo === 'mas' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href="/uploads" onClick={onVerSubidas} tip={t('Abrir Subidas')}>{t('Ver todas')}</HoverTitle>
            )}
            {a.tipo === 'servicio' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href="/settings" onClick={onVerAjustes} tip={t('Abrir Configuración para revisar la API key')}>{t('Revisar')}</HoverTitle>
            )}
            {a.tipo === 'version' && (
              <HoverTitle as="span" className="hover-link panel-aviso-accion" href="/settings" onClick={onVerAjustes} tip={t('Abrir Configuración')}>{t('Ver')}</HoverTitle>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
