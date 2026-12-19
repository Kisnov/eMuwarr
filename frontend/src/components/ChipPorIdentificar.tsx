import type { LibraryItemResponse } from '../types/api'
import { Tooltip } from './Tooltip'
import { t } from '../i18n'

// La chapa «Por identificar» de una fila de carpeta manual sin ficha de TMDb: abre el diálogo que la confirma.
export function ChipPorIdentificar({ item, onIdentificar, className }: {
  item: LibraryItemResponse
  onIdentificar: (item: LibraryItemResponse) => void
  className?: string
}) {
  const s = item.sugerencia_tmdb
  const titulo = s ? `${s.titulo}${s.anio ? ` (${s.anio})` : ''}` : ''
  const ayuda = !s
    ? t('Busca su ficha en TMDb y confírmala para poder subirlo.')
    : s.origen === 'ia'
      ? t('Sugerencia de IA: ¿es {title}? Compruébalo y confírmalo para poder subirlo.', { title: titulo })
      : t('¿Es {title}? Confírmalo para poder subirlo.', { title: titulo })
  return (
    <Tooltip content={ayuda}>
      <button
        type="button"
        className={`badge status-pending bib-chip-identificar${className ? ` ${className}` : ''}`}
        onClick={e => { e.stopPropagation(); onIdentificar(item) }}
      >
        {t('Por identificar')}
      </button>
    </Tooltip>
  )
}
