import type { ReactNode } from 'react'
import { IconoOrden } from './Iconos'
import { t } from '../i18n'

// Cabecera que ordena la tabla por su columna, con el mismo aspecto que los
// filtros (HeaderFilter). El primer clic pone arriba lo mayor —o lo más
// reciente— y los siguientes alternan, igual que las opciones del selector de
// orden, que comparte `sortBy` con ella.
export function HeaderSort(props: {
  label: ReactNode
  // Lo que lee el lector de pantalla cuando `label` es solo un icono.
  nombre?: string
  desc: string
  asc: string
  sortBy: string
  onSort: (v: string) => void
  align?: 'center'
}) {
  const { desc, asc, sortBy } = props
  const sentido = sortBy === desc ? 'desc' : sortBy === asc ? 'asc' : null
  return (
    <th aria-sort={sentido === 'desc' ? 'descending' : sentido === 'asc' ? 'ascending' : 'none'}>
      <SortButton {...props} />
    </th>
  )
}

/** The button of HeaderSort without its cell, for a header that holds several columns' controls. */
export function SortButton({ label, nombre, desc, asc, sortBy, onSort, align, className }: {
  label: ReactNode
  nombre?: string
  desc: string
  asc: string
  sortBy: string
  onSort: (v: string) => void
  align?: 'center'
  className?: string
}) {
  const sentido = sortBy === desc ? 'desc' : sortBy === asc ? 'asc' : null
  const color = sentido ? 'var(--text-accent)' : undefined
  return (
    <button
      type="button"
      className={['hf-trigger', sentido && 'active', className].filter(Boolean).join(' ')}
      onClick={() => onSort(sentido === 'desc' ? asc : desc)}
      title={sentido === 'desc' ? t('Ordenar de menor a mayor') : t('Ordenar de mayor a menor')}
      aria-label={nombre}
      style={{ color, justifyContent: align }}
    >
      <span>{label}</span>
      <span aria-hidden className="hf-caret" style={{ color }}>
        <IconoOrden sentido={sentido} size="1.4em" />
      </span>
    </button>
  )
}
