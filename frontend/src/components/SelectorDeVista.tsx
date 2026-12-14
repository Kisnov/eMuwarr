import { Tooltip } from './Tooltip'
import { t } from '../i18n'

export type ModoDeVista = 'grid' | 'list'

const OPCIONES: { modo: ModoDeVista; nombre: string; icono: React.ReactNode }[] = [
  {
    modo: 'grid', nombre: t('Vista de pósters'),
    icono: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></>,
  },
  {
    modo: 'list', nombre: t('Vista de lista'),
    icono: <><path d="M8 6h13M8 12h13M8 18h13" /><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01" /></>,
  },
]

/** Biblioteca's two views as one segmented control (segmented.css): the one in use shows lit and the other one dimmed. */
export function SelectorDeVista({ modo, onCambiar }: { modo: ModoDeVista; onCambiar: (m: ModoDeVista) => void }) {
  return (
    <div className="segmented bib-vistas" role="group" aria-label={t('Cómo ver la biblioteca')}>
      {OPCIONES.map(o => (
        <Tooltip key={o.modo} content={o.nombre}>
          <button
            type="button"
            className="segmented-option bib-vista-boton"
            onClick={() => onCambiar(o.modo)}
            aria-label={o.nombre}
            aria-pressed={modo === o.modo}
          >
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
              {o.icono}
            </svg>
          </button>
        </Tooltip>
      ))}
    </div>
  )
}
